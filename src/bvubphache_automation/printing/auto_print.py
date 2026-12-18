"""In nhãn tự động theo đơn thật (bản 0.8, giai đoạn 4).

Flow anh Huy chốt ngày 18/12/2026:
1. In bằng mẫu nhãn của app (printing/order_label.py), dữ liệu lấy từ kho đơn của app (file eHospital) cộng STT pha
   chế và dịch vụ/BHYT do khoa dược nhập trong trang "In nhãn".
2. Trước khi in, tra app web (POST /integrations/automation/orders/lookup). Đơn đã in nhãn trên web thì không in.
   Đơn chưa có trên web thì chờ (không in được mà không tra).
3. Đơn chưa in thì in, rồi báo worker là đã in từ app auto (POST /integrations/automation/printed).

Quy tắc chặn (anh chốt): một đơn có hai thuốc cùng hoạt chất khác biệt dược thì không in, ghi "bị chặn" và nhờ worker
báo Telegram ngay. Chỉ in đơn của ngày hôm nay, của khoa đang bật "In tự động" trong trang Cài đặt.

Sổ in nhãn (bảng label_jobs trong kho đơn) giữ mỗi đơn đã in để không in lại, kể cả khi worker chưa ghi được lần in.
Trước khi gửi lệnh in, app ghi "đang in"; nếu app tắt ngang lúc đó thì lần sau đơn chuyển sang "cần kiểm tra", không
tự in lại.

[label_printer] enabled = false: vẫn dựng nhãn để xem trước, không in, không báo web.
Log kỹ thuật chỉ ghi số đếm, không ghi mã đơn hay tên bệnh nhân; nhật ký dược sĩ ghi mã đơn, không ghi tên bệnh nhân.
"""

from __future__ import annotations

import logging
import socket
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Protocol

from ..config import LabelPrinterSection
from ..userlog import ERROR, OK, WARN, progress, user_event
from ..worker.client import WorkerClient, WorkerError
from .label_rules import LabelPlan, plan_label
from .order_label import OrderLabel

log = logging.getLogger(__name__)

# Trạng thái trong sổ in nhãn
PRINTED = "printed"  # app đã in
WEB_PRINTED = "web_printed"  # web báo đã in (in tay hoặc nơi khác), app không in
BLOCKED = "blocked"  # trùng hoạt chất khác biệt dược
MANUAL = "manual"  # app không dựng được nhãn chắc chắn, DS in tay trên web
FAILED = "failed"  # máy in lỗi nhiều lần
PRINTING = "printing"  # đang gửi lệnh in (app tắt ngang thì thành UNSURE)
UNSURE = "unsure"  # không rõ đã in chưa, DS kiểm tra
STICKY = {PRINTED, WEB_PRINTED, BLOCKED, FAILED, UNSURE}
MAX_ATTEMPTS = 3


class LabelSink(Protocol):
    def print_labels(self, labels: list[OrderLabel]) -> None:
        """In các nhãn của một đơn. Lỗi thì raise (PrinterError)."""


class GdiSink:
    """In ra máy in Windows theo [label_printer]."""

    def __init__(self, cfg: LabelPrinterSection):
        self.cfg = cfg

    def print_labels(self, labels: list[OrderLabel]) -> None:
        from .gdi import GdiLabelPrinter
        from .layout import LabelGeometry
        from .order_label import order_label_ops

        geo = LabelGeometry(self.cfg.width_mm, self.cfg.height_mm, self.cfg.margin_mm)
        printer = GdiLabelPrinter(
            self.cfg.printer_name, self.cfg.paper_name, self.cfg.font_name, self.cfg.offset_x_mm, self.cfg.offset_y_mm
        )
        for label in labels:
            printer.print_label(order_label_ops(geo, label), geo, "BVUBphache nhan pha che", copies=self.cfg.copies)


@dataclass
class RoundResult:
    printed: int = 0
    web_printed: int = 0
    blocked: int = 0
    manual: int = 0
    waiting_input: int = 0
    waiting_web: int = 0
    ready_preview: int = 0
    failed: int = 0
    reported: int = 0
    skipped_khoa: int = 0
    error: str = ""
    notes: list[str] = field(default_factory=list)

    def counts(self) -> str:
        parts = [f"{k}={v}" for k, v in vars(self).items() if isinstance(v, int) and v]
        return ", ".join(parts) or "không có gì"


class AutoPrinter:
    def __init__(
        self,
        store: Any,
        settings: Any,
        cfg: LabelPrinterSection,
        client_factory: Callable[[], WorkerClient | None],
        sink: LabelSink | None = None,
        now: Callable[[], datetime] = datetime.now,
        worker_host: str = "",
    ):
        self.store = store
        self.settings = settings
        self.cfg = cfg
        self._client_factory = client_factory
        self.sink = sink if sink is not None else GdiSink(cfg)
        self._now = now
        self.worker_host = worker_host
        self.agent = cfg.agent_name or _computer_name()
        self.last_result: RoundResult | None = None
        self.last_run: datetime | None = None
        self._lock = threading.Lock()
        self._recover_done = False

    @property
    def printing_on(self) -> bool:
        return bool(self.cfg.enabled and self.cfg.printer_name)

    # ------------------------------------------------------------------ một lượt
    def run_once(self) -> RoundResult:
        with self._lock:
            res = RoundResult()
            now = self._now()
            self.last_run = now
            if not self._recover_done:
                self._recover(now)
                self._recover_done = True
            client = None
            if self.printing_on:
                try:
                    client = self._client_factory()
                except Exception as exc:  # noqa: BLE001
                    res.error = f"không tạo được kết nối worker: {exc}"
            if client is not None:
                self._report_pending(client, res, now)

            day = now.strftime("%Y-%m-%d")
            orders = self.store.label_orders(day)
            codes = [o["ma_don"] for o in orders]
            jobs = self.store.label_jobs(codes)
            inputs = self.store.label_inputs(codes)
            to_check: list[tuple[str, LabelPlan, dict]] = []
            for o in orders:
                ma_don = o["ma_don"]
                job = jobs.get(ma_don)
                if job is not None and job["state"] in STICKY:
                    continue
                if not self.settings.should_auto_print(o["khoa"] or ""):
                    res.skipped_khoa += 1
                    continue
                stt, dv = inputs.get(ma_don, ("", None))
                if (self.cfg.require_stt and not stt) or (self.cfg.require_dich_vu and dv is None):
                    res.waiting_input += 1
                    continue
                plan = plan_label(self.store.label_lines(ma_don), stt, dv, now)
                if plan.blocked:
                    self._block(ma_don, o, plan, client, res, now)
                    continue
                if not plan.ok:
                    if job is None or job["state"] != MANUAL or job["reason"] != plan.reason:
                        self.store.set_label_job(ma_don, MANUAL, now, reason=plan.reason, detail=plan.detail)
                        user_event(WARN, f"Đơn {ma_don} cần in nhãn tay trên web: {plan.reason}", feature="in_nhan")
                    res.manual += 1
                    continue
                if job is not None and job["state"] == MANUAL:
                    self.store.clear_label_job(ma_don)
                if not self.printing_on:
                    res.ready_preview += 1
                    continue
                to_check.append((ma_don, plan, {"stt": stt, "dv": dv}))

            if to_check and client is None:
                res.waiting_web += len(to_check)
                if not res.error:
                    res.error = "chưa kết nối được app web nên chưa in (app phải tra web trước khi in)"
            elif to_check:
                self._check_and_print(client, to_check, res, now)

            self.last_result = res
            if res.printed or res.blocked or res.failed or res.error:
                log.info("In nhãn tự động: %s%s", res.counts(), f" ({res.error})" if res.error else "")
            return res

    # ------------------------------------------------------------------ tra web rồi in
    def _check_and_print(self, client: WorkerClient, items: list[tuple[str, LabelPlan, dict]], res: RoundResult,
                         now: datetime) -> None:
        try:
            found, _missing = client.lookup_orders([m for m, _, _ in items])
        except WorkerError as exc:
            res.error = f"không tra được app web: {exc}"
            res.waiting_web += len(items)
            return
        if found:
            self.store.save_web_status(found, [], self.worker_host, now=now)
        for ma_don, plan, extra in items:
            info = found.get(ma_don)
            if info is None:
                res.waiting_web += 1  # chưa có trên web: chờ lượt gửi đơn sau
                continue
            if int(info.get("soLanInNhan") or 0) > 0:
                self.store.set_label_job(ma_don, WEB_PRINTED, now, reason="Web báo đã in nhãn",
                                         detail=str(info.get("thoiGianIn") or ""))
                res.web_printed += 1
                continue
            if not self._print_one(client, ma_don, plan, extra, res, now):
                break  # máy in lỗi: dừng lượt này, lượt sau thử lại

    def _print_one(self, client: WorkerClient, ma_don: str, plan: LabelPlan, extra: dict, res: RoundResult,
                   now: datetime) -> bool:
        job = self.store.label_job(ma_don)
        attempts = int(job["attempts"]) if job is not None else 0
        self.store.set_label_job(ma_don, PRINTING, now, labels=len(plan.labels))
        progress(f"Đang in nhãn đơn {ma_don}")
        try:
            self.sink.print_labels(plan.labels)
        except Exception as exc:  # noqa: BLE001 - lỗi máy in, driver
            attempts += 1
            state = FAILED if attempts >= MAX_ATTEMPTS else "retry"
            self.store.set_label_job(ma_don, state, now, reason="Máy in lỗi", detail=str(exc)[:300], attempts=attempts)
            res.failed += 1
            log.warning("In nhãn lỗi (lần %d): %s", attempts, exc)
            if state == FAILED:
                user_event(ERROR, f"Chưa in được nhãn đơn {ma_don} sau {attempts} lần", step="Gửi lệnh in",
                           advice="Kiểm tra máy in nhãn (giấy, cáp, đèn báo), rồi in đơn này trên web hoặc bấm In lại.",
                           feature="in_nhan")
                self._alert(client, "label_print_failed", "Máy treo chưa in được nhãn",
                            f"Đơn {ma_don}: máy in lỗi {attempts} lần, DS in lại trên web", ma_don)
            return False
        printed_at = self._now().astimezone().isoformat(timespec="seconds")
        self.store.set_label_job(ma_don, PRINTED, now, printed_at=printed_at, reason="", detail="")
        res.printed += 1
        user_event(OK, f"Đã in nhãn đơn {ma_don}", feature="in_nhan")
        self._report(client, [(ma_don, printed_at, len(plan.labels), extra)], res, now)
        return True

    # ------------------------------------------------------------------ báo worker
    def _report(self, client: WorkerClient, rows: list[tuple[str, str, int, dict]], res: RoundResult,
                now: datetime) -> None:
        items = []
        for ma_don, printed_at, n, extra in rows:
            item: dict[str, Any] = {"maDon": ma_don, "printedAt": printed_at, "labelCount": n}
            if extra.get("stt"):
                item["ttPhaChe"] = extra["stt"]
            if extra.get("dv") is not None:
                item["dichVu"] = bool(extra["dv"])
            items.append(item)
        try:
            client.report_printed(items, self.agent)
        except WorkerError as exc:
            # Sổ in nhãn đã ghi nên không in lại; lượt sau báo lại.
            res.error = res.error or f"chưa báo được app web là đã in: {exc}"
            return
        stamp = now.isoformat(timespec="seconds")
        for ma_don, *_ in rows:
            self.store.set_label_job(ma_don, PRINTED, now, reported_at=stamp)
        res.reported += len(rows)

    def _report_pending(self, client: WorkerClient, res: RoundResult, now: datetime) -> None:
        pending = self.store.unreported_prints()
        if not pending:
            return
        codes = [r["ma_don"] for r in pending]
        inputs = self.store.label_inputs(codes)
        rows = []
        for r in pending[:200]:
            stt, dv = inputs.get(r["ma_don"], ("", None))
            rows.append((r["ma_don"], r["printed_at"] or now.astimezone().isoformat(timespec="seconds"),
                         int(r["labels"] or 1), {"stt": stt, "dv": dv}))
        self._report(client, rows, res, now)

    def _block(self, ma_don: str, order: dict, plan: LabelPlan, client: WorkerClient | None, res: RoundResult,
               now: datetime) -> None:
        self.store.set_label_job(ma_don, BLOCKED, now, reason=plan.reason, detail=plan.detail)
        res.blocked += 1
        user_event(WARN, f"Không in nhãn đơn {ma_don}: trùng hoạt chất khác biệt dược ({plan.detail})",
                   advice="DS kiểm tra lại đơn với khoa, rồi in tay trên web.", feature="in_nhan")
        if client is not None and self._alert(
            client, "label_blocked", "Chặn in nhãn: trùng hoạt chất",
            f"Đơn {ma_don}, khoa {order.get('khoa') or '?'}: {plan.detail}", ma_don,
        ):
            self.store.set_label_job(ma_don, BLOCKED, now, alerted_at=now.isoformat(timespec="seconds"))

    def _alert(self, client: WorkerClient | None, kind: str, title: str, detail: str, ma_don: str) -> bool:
        if client is None:
            return False
        try:
            client.send_alert({"kind": kind, "title": title, "detail": detail, "maDon": ma_don})
            return True
        except WorkerError as exc:
            log.warning("Không nhờ được worker báo Telegram (%s): %s", kind, exc)
            return False

    def _recover(self, now: datetime) -> None:
        """App tắt ngang lúc đang in: không biết nhãn đã ra chưa, để DS kiểm tra, không tự in lại."""
        orders = self.store.label_orders(now.strftime("%Y-%m-%d"))
        jobs = self.store.label_jobs(o["ma_don"] for o in orders)
        for ma_don, job in jobs.items():
            if job["state"] == PRINTING:
                self.store.set_label_job(ma_don, UNSURE, now, reason="App tắt lúc đang in, chưa rõ đã in chưa")
                user_event(WARN, f"Đơn {ma_don}: app tắt lúc đang in nhãn, chưa rõ nhãn đã ra chưa",
                           advice="Kiểm tra máy in. Nếu chưa có nhãn thì bấm In lại trong trang In nhãn.",
                           feature="in_nhan")

    # ------------------------------------------------------------------ thao tác của DS
    def reprint(self, ma_don: str) -> None:
        """DS bấm "In lại" / "Xét lại": bỏ dòng trong sổ, lượt sau xét lại từ đầu (vẫn tra web trước khi in)."""
        self.store.clear_label_job(ma_don)


class AutoPrintLoop:
    """Chạy AutoPrinter.run_once mỗi poll_seconds giây trong một luồng riêng (không chung hàng việc với eHospital)."""

    def __init__(self, printer: AutoPrinter, seconds: float):
        self.printer = printer
        self.interval = max(3.0, float(seconds))
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="in-nhan", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.printer.run_once()
            except Exception:  # noqa: BLE001
                log.exception("Lượt in nhãn tự động bị lỗi")
            self._wake.wait(self.interval)
            self._wake.clear()


def _computer_name() -> str:
    try:
        return socket.gethostname()[:40]
    except OSError:
        return ""
