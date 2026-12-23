"""In nhãn tự động theo đơn thật (bản 0.8, giai đoạn 4).

Flow anh Huy chốt ngày 18/12/2026:
1. In bằng mẫu nhãn của app (printing/order_label.py), dữ liệu lấy từ kho đơn của app (file eHospital) cộng STT pha
   chế và dịch vụ/BHYT nếu khoa dược đã nhập trong trang "In nhãn". Bản 0.9 (anh chốt 23/12): không chờ nhập hai ô
   này, có đơn là in, ô chưa nhập để trống trên nhãn.
2. Trước khi in, tra app web (POST /integrations/automation/orders/lookup). Đơn đã in nhãn trên web thì không in.
   Đơn chưa có trên web thì chờ (không in được mà không tra).
3. Đơn chưa in thì in, rồi báo worker là đã in từ app auto (POST /integrations/automation/printed).

Quy tắc chặn (anh chốt): một đơn có hai thuốc cùng hoạt chất khác biệt dược thì không in, ghi "bị chặn" và nhờ worker
báo Telegram ngay. Chỉ in đơn của ngày hôm nay, của khoa đang bật "In tự động" trong trang Cài đặt.

QUY TẮC SỐ 1 (anh Huy 23/12): KHÔNG BAO GIỜ IN DƯ NHÃN. In dư thì pha hai lần, mất thuốc. Thà không in (DS in tay
trên web) còn hơn in hai lần. Cụ thể:
- Chỉ in khi app web vừa trả lời rõ ràng, ngay trước lúc in đơn đó: đơn có trên web, trạng thái "Đợi", số lần in = 0,
  chưa có giờ in. Mất mạng, hết thời gian, lỗi, trả lời thiếu hay lạ: không in.
- Chỉ in đơn của khoa đang bật in tự động trong trang Cài đặt (khoa lạ, khoa trống: không in). Xét lại khoa và công tắc
  in ngay trước khi in từng đơn.
- Sổ in nhãn (bảng label_jobs trong kho đơn, nằm trên đĩa) giữ mỗi đơn đã in để không in lại, kể cả khi app tắt mở
  lại, chạy lại theo lịch, gửi lại cùng file, hay worker chưa ghi được lần in (app báo lại sau, không in lại).
- Trước khi gửi lệnh in, app ghi "đang in"; app tắt ngang lúc đó thì đơn thành "chưa rõ đã in chưa", không tự in lại.
- Máy in lỗi: chỉ tự thử lại khi chắc chắn chưa có gì gửi xuống máy in (lỗi trước StartDoc của nhãn đầu tiên). Lỗi
  giữa chừng thì đơn thành "chưa rõ", DS kiểm tra rồi mới xét lại.
- Một lượt in một lúc (khóa trong app), một app một máy (instance_lock).
- Chỉ in đơn đã có trong file Đã pha (only_da_pha, anh chốt 23/12): nhãn có số lô, hạn dùng. Đơn mới có trong Yêu cầu
  pha thì chờ, không ghi gì vào sổ in nhãn.
- Giữ đơn trên worker ngay trước khi in (require_claim, mặc định bật): chỉ in khi worker trả 200, allowed true, đúng
  holdId app gửi. Worker chưa có bước giữ đơn (404), từ chối, lỗi, trả lời lạ: không in. Báo đã in thì worker tự nhả;
  lỗi trước khi gửi xuống máy in thì app nhả; lỗi giữa chừng thì để hết hạn (worker ghi "chưa rõ", web hỏi DS).

In tự động tắt ([label_printer] enabled = false, hoặc DS bấm "Tạm dừng" trong trang In nhãn): vẫn dựng nhãn để xem
trước, không in, không báo web. Máy in DS chọn trong app và công tắc trong app được ưu tiên hơn config.toml.
Trước mỗi lượt in, app hỏi Windows trạng thái máy in: mất kết nối, hết giấy, kẹt giấy, hàng đợi kẹt... thì chưa in,
vì lệnh in vẫn vào hàng đợi Windows mà nhãn không ra, app sẽ tưởng là đã in.
Log kỹ thuật chỉ ghi số đếm, không ghi mã đơn hay tên bệnh nhân; nhật ký dược sĩ ghi mã đơn, không ghi tên bệnh nhân.
"""

from __future__ import annotations

import logging
import re
import secrets
import socket
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Protocol

from ..config import LabelPrinterSection
from ..userlog import ERROR, OK, WARN, progress, user_event
from ..worker.client import WorkerClient, WorkerError
from .label_rules import MULTI_VEHICLE_REASON, LabelPlan, WebLabel, plan_label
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
WEB_OTHER = "web_other"  # web không ở trạng thái "Đợi" (Chuẩn bị, Đang pha, Hủy...): app không in, xét lại lượt sau
STICKY = {PRINTED, WEB_PRINTED, BLOCKED, FAILED, UNSURE}
WEB_LABELS_SECONDS = 300  # tra lại cách web chia nhãn của một đơn sau 5 phút (web có thể vừa sửa dung môi)
MAX_ATTEMPTS = 3
WEB_WAITING = "Đợi"  # trạng thái duy nhất app được in


def web_verdict(info: Any) -> tuple[str, str]:
    """Đọc câu trả lời của app web cho một đơn. Trả về (kết luận, lý do):
    "print" = web xác nhận chưa in, được in; "printed" = web đã in; "other" = web ở trạng thái khác "Đợi";
    "unclear" = trả lời thiếu / lạ, không in."""
    import unicodedata

    if not isinstance(info, dict):
        return "unclear", "web trả lời không rõ"
    n = info.get("soLanInNhan")
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        if isinstance(n, str) and n.strip().isdigit():
            n = int(n.strip())
        else:
            return "unclear", "web không trả về số lần in nhãn"
    if n > 0 or str(info.get("thoiGianIn") or "").strip():
        return "printed", str(info.get("thoiGianIn") or "")
    state = unicodedata.normalize("NFC", str(info.get("trangThai") or "")).strip()
    if not state:
        return "unclear", "web không trả về trạng thái đơn"
    if state != unicodedata.normalize("NFC", WEB_WAITING):
        return "other", state
    return "print", ""


class LabelSink(Protocol):
    def print_labels(self, labels: list[OrderLabel]) -> None:
        """In các nhãn của một đơn. Lỗi thì raise (PrinterError)."""


class GdiSink:
    """In ra máy in Windows theo [label_printer] (cfg là hàm trả về cấu hình đang dùng, kể cả máy in chọn trong app)."""

    def __init__(self, cfg: LabelPrinterSection | Callable[[], LabelPrinterSection]):
        self._cfg = cfg

    @property
    def cfg(self) -> LabelPrinterSection:
        return self._cfg() if callable(self._cfg) else self._cfg

    def print_labels(self, labels: list[OrderLabel]) -> None:
        from .gdi import NothingPrintedError, PrinterError

        cfg = self.cfg
        for i, label in enumerate(labels):
            try:
                print_order_label(cfg, label, "BVUBphache nhan pha che", cfg.copies)
            except NothingPrintedError:
                if i == 0:
                    raise
                # nhãn trước đã ra: không được coi là "chưa in gì"
                raise PrinterError(f"Lỗi ở nhãn {i + 1}/{len(labels)}, các nhãn trước đã gửi in") from None


def print_order_label(cfg: LabelPrinterSection, label: OrderLabel, doc_name: str, copies: int = 1):
    from .gdi import GdiLabelPrinter
    from .layout import LabelGeometry
    from .order_label import order_label_ops

    geo = LabelGeometry(cfg.width_mm, cfg.height_mm, cfg.margin_mm)
    printer = GdiLabelPrinter(cfg.printer_name, cfg.paper_name, cfg.font_name, cfg.offset_x_mm, cfg.offset_y_mm)
    return printer.print_label(order_label_ops(geo, label), geo, doc_name, copies=copies)


def default_probe(name: str):
    from .gdi import printer_status

    return printer_status(name)


@dataclass
class RoundResult:
    printed: int = 0
    web_printed: int = 0
    blocked: int = 0
    manual: int = 0
    waiting_da_pha: int = 0
    web_other: int = 0
    unsure: int = 0
    waiting_web: int = 0
    waiting_printer: int = 0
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
        probe: Callable[[str], Any] | None = None,
        catalog: Any = None,
        catalog_sync: Any = None,
    ):
        self.store = store
        self.settings = settings
        self.base_cfg = cfg
        self._client_factory = client_factory
        self.sink = sink if sink is not None else GdiSink(lambda: self.cfg)
        # Hỏi Windows trạng thái máy in. Tự in bằng máy in thật (không truyền sink) thì mặc định hỏi Windows.
        self.probe = probe if probe is not None else (default_probe if sink is None else None)
        self.printer_state: Any = None  # gdi.PrinterStatus của lượt gần nhất
        self.catalog_file = catalog  # catalog.CatalogFile (danh mục pha thuốc để tính ml), có thể None
        self.catalog_sync = catalog_sync  # catalog.CatalogSync: tải danh mục từ worker
        self._last_problem = ""
        self._now = now
        self.worker_host = worker_host
        # Worker chỉ nhận tên máy gồm chữ không dấu, số, "_", ".", "-" (tối đa 64); cùng tên cho giữ đơn và báo in.
        self.agent = re.sub(r"[^A-Za-z0-9_.-]", "-", cfg.agent_name or _computer_name())[:64] or "may-treo"
        self.last_result: RoundResult | None = None
        self.last_run: datetime | None = None
        self._lock = threading.Lock()
        self._recover_done = False
        self._info_client: Any = None
        self._info_client_tried = False

    @property
    def cfg(self) -> LabelPrinterSection:
        """Cấu hình đang dùng: config.toml, đè bằng máy in và công tắc DS chọn trong app."""
        cfg = self.base_cfg
        name = getattr(self.settings, "printer_name", "") or ""
        on = getattr(self.settings, "auto_print_on", None)
        changes: dict[str, Any] = {}
        if isinstance(name, str) and name:
            changes["printer_name"] = name
        if isinstance(on, bool):
            changes["enabled"] = on
        return replace(cfg, **changes) if changes else cfg

    def catalog(self) -> Any:
        """Danh mục pha thuốc hiện có (DrugCatalog) hoặc None: ô ml để trống."""
        if self.catalog_file is None:
            return None
        try:
            return self.catalog_file.get()
        except Exception as exc:  # noqa: BLE001
            log.warning("Không đọc được danh mục pha thuốc: %s", exc)
            return None

    @property
    def printing_on(self) -> bool:
        cfg = self.cfg
        return bool(cfg.enabled and cfg.printer_name)

    @property
    def printer_ready(self) -> bool:
        state = self.printer_state
        return state is None or bool(getattr(state, "ready", True))

    def check_printer(self) -> Any:
        """Hỏi Windows trạng thái máy in đang chọn (không có probe thì bỏ qua)."""
        if self.probe is None:
            self.printer_state = None
            return None
        try:
            self.printer_state = self.probe(self.cfg.printer_name)
        except Exception as exc:  # noqa: BLE001
            log.warning("Không hỏi được trạng thái máy in: %s", exc)
            self.printer_state = None
        return self.printer_state

    # ------------------------------------------------------------------ một lượt
    def cached_web_labels(self, ma_don: str) -> list[WebLabel] | None:
        """Nhãn web đã tra của đơn (để ghép dung môi), None nếu chưa tra hoặc worker chưa trả."""
        got = self.store.web_labels(ma_don)
        if not got or not got[0]:
            return None
        labels = [WebLabel.from_worker(x) for x in got[0]]
        return None if any(x is None for x in labels) else labels

    def _refresh_web_labels(self, ma_don: str, now: datetime) -> bool:
        """Hỏi worker cách web chia nhãn của đơn (đơn nhiều thuốc kèm dung môi). Tra lại sau WEB_LABELS_SECONDS.
        Trả True nếu vừa lưu kết quả mới. Lỗi thì giữ nguyên, đơn vẫn để DS in tay."""
        got = self.store.web_labels(ma_don)
        if got is not None:
            try:
                age = (now - datetime.fromisoformat(got[1])).total_seconds()
            except ValueError:
                age = WEB_LABELS_SECONDS
            if 0 <= age < WEB_LABELS_SECONDS:
                return False
        client = self._info_client
        if client is None and not self._info_client_tried:
            self._info_client_tried = True
            try:
                client = self._info_client = self._client_factory()
            except Exception:  # noqa: BLE001
                client = None
        if client is None or not hasattr(client, "get_order_labels"):
            return False
        try:
            data = client.get_order_labels(ma_don)
        except WorkerError as exc:
            if exc.status in (404, 503):
                self.store.save_web_labels(ma_don, [], now)  # không thấy đơn / worker chưa đọc được: tra lại sau
            log.info("Nhãn web: chưa lấy được (%s)", exc.status or exc)
            return False
        except Exception as exc:  # noqa: BLE001
            log.info("Nhãn web: chưa lấy được (%s)", type(exc).__name__)
            return False
        labels = data.get("labels") if isinstance(data, dict) else None
        if not isinstance(labels, list) or str(data.get("maDon") or "") != str(ma_don):
            log.warning("Nhãn web: worker trả dữ liệu lạ, bỏ qua")
            return False
        self.store.save_web_labels(ma_don, labels, now)
        return True

    def run_once(self) -> RoundResult:
        with self._lock:
            res = RoundResult()
            now = self._now()
            self.last_run = now
            self.check_printer()
            if not self._recover_done:
                self._recover(now)
                self._recover_done = True
            client = None
            if self.printing_on:
                try:
                    client = self._client_factory()
                except Exception as exc:  # noqa: BLE001
                    res.error = f"không tạo được kết nối worker: {exc}"
            if self.catalog_sync is not None:
                # Tải danh mục pha thuốc từ worker, cả khi in tự động đang tạm dừng (xem trước nhãn có số ml).
                sync_client = client
                if sync_client is None:
                    try:
                        sync_client = self._client_factory()
                    except Exception:  # noqa: BLE001
                        sync_client = None
                self.catalog_sync.maybe_sync(sync_client)
            self._info_client = client  # dùng để hỏi nhãn web (cả khi tạm dừng, để xem trước)
            self._info_client_tried = client is not None
            if client is not None:
                self._report_pending(client, res, now)

            day = now.strftime("%Y-%m-%d")
            orders = self.store.label_orders(day)
            codes = [o["ma_don"] for o in orders]
            jobs = self.store.label_jobs(codes)
            inputs = self.store.label_inputs(codes)
            to_check: list[tuple[str, LabelPlan, dict]] = []
            catalog = self.catalog()
            for o in orders:
                ma_don = o["ma_don"]
                job = jobs.get(ma_don)
                if job is not None and job["state"] in STICKY:
                    continue
                if not self.settings.should_auto_print(o["khoa"] or ""):
                    res.skipped_khoa += 1
                    continue
                stt, dv = inputs.get(ma_don, ("", None))
                lines = self.store.label_lines(ma_don)
                if self.cfg.only_da_pha and not any(ln.format == "DA_PHA" for ln in lines):
                    res.waiting_da_pha += 1
                    continue
                plan = plan_label(lines, stt, dv, now, catalog, self.cached_web_labels(ma_don))
                if not plan.ok and plan.reason == MULTI_VEHICLE_REASON and self._refresh_web_labels(ma_don, now):
                    plan = plan_label(lines, stt, dv, now, catalog, self.cached_web_labels(ma_don))
                if plan.blocked:
                    self._block(ma_don, o, plan, client, res, now)
                    continue
                if not plan.ok:
                    if job is None or job["state"] != MANUAL or job["reason"] != plan.reason:
                        self.store.set_label_job(ma_don, MANUAL, now, reason=plan.reason, detail=plan.detail)
                        user_event(WARN, f"Một đơn cần in nhãn tay trên web: {plan.reason}. Mã đơn xem ở trang In nhãn", feature="in_nhan")
                    res.manual += 1
                    continue
                if job is not None and job["state"] == MANUAL:
                    self.store.clear_label_job(ma_don)
                if not self.printing_on:
                    res.ready_preview += 1
                    continue
                to_check.append((ma_don, plan, {"stt": stt, "dv": dv}))

            if to_check and not self.printer_ready:
                res.waiting_printer += len(to_check)
                problem = getattr(self.printer_state, "text", "") or "máy in chưa sẵn sàng"
                res.error = f"Máy in: {problem}, chưa in {len(to_check)} đơn"
                if problem != self._last_problem:
                    user_event(WARN, f"Chưa in nhãn: máy in {problem.lower()}",
                               advice="Kiểm tra cáp, giấy và đèn báo của máy in nhãn. Máy in sẵn sàng lại thì app tự in.",
                               feature="in_nhan")
                self._last_problem = problem
                to_check = []
            elif to_check and self._last_problem:
                user_event(OK, "Máy in nhãn sẵn sàng lại, app in tiếp", feature="in_nhan")
                self._last_problem = ""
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
        # Tra cả lượt một lần để lọc nhanh, rồi tra lại từng đơn ngay trước khi in đơn đó (giảm khoảng hở với web).
        try:
            found, _missing = client.lookup_orders([m for m, _, _ in items])
        except Exception as exc:  # noqa: BLE001 - mọi lỗi khi tra: không in
            res.error = f"không tra được app web, chưa in: {exc}"
            res.waiting_web += len(items)
            return
        if not isinstance(found, dict):
            found = {}
        clean = {k: v for k, v in found.items() if isinstance(v, dict)}
        if clean:
            self.store.save_web_status(clean, [], self.worker_host, now=now)
        orders = {o["ma_don"]: o for o in self.store.label_orders(now.strftime("%Y-%m-%d"))}
        for ma_don, plan, extra in items:
            if not self._judge(ma_don, found.get(ma_don), res, now):
                continue
            # Ngay trước khi in: xét lại công tắc in, khoa, sổ in nhãn và hỏi lại web riêng đơn này.
            order = orders.get(ma_don) or {}
            job = self.store.label_job(ma_don)
            if not self.printing_on or not self.settings.should_auto_print(order.get("khoa") or ""):
                res.skipped_khoa += 1
                continue
            if job is not None and job["state"] in STICKY:
                continue
            try:
                fresh, _ = client.lookup_orders([ma_don])
            except Exception as exc:  # noqa: BLE001
                res.error = f"không tra lại được app web ngay trước khi in, chưa in: {exc}"
                res.waiting_web += 1
                break
            if not self._judge(ma_don, fresh.get(ma_don) if isinstance(fresh, dict) else None, res, now):
                continue
            if self.cfg.only_da_pha and plan.source != "DA_PHA":
                res.waiting_da_pha += 1  # chốt chặn thứ hai: nhãn phải dựng từ file Đã pha
                continue
            token = ""
            if self.cfg.require_claim:
                token = self._claim(client, ma_don, res, now)
                if not token:
                    continue
            extra = dict(extra, claim=token)
            if plan.from_web:
                # Đơn nhiều nhãn: đã giữ đơn, hỏi lại web cách ghép ngay lúc này (không in theo bản tra cũ).
                fresh_plan = self._fresh_web_plan(client, ma_don, extra, now)
                if fresh_plan is None:
                    self._release(client, ma_don, token)
                    self.store.set_label_job(ma_don, MANUAL, now, reason=MULTI_VEHICLE_REASON,
                                             detail="web chưa ghép chắc chắn dung môi lúc giữ đơn")
                    res.manual += 1
                    continue
                plan = fresh_plan
            if not self._print_one(client, ma_don, plan, extra, res, now):
                break  # máy in lỗi: dừng lượt này

    def _release(self, client: WorkerClient, ma_don: str, token: str) -> None:
        if not token:
            return
        try:
            client.release_claim(ma_don, self.agent, token)
        except Exception as exc:  # noqa: BLE001 - để worker tự hết hạn
            log.warning("Không bỏ giữ đơn được: %s", exc)

    def _fresh_web_plan(self, client: WorkerClient, ma_don: str, extra: dict, now: datetime) -> LabelPlan | None:
        """Sau khi giữ đơn: hỏi lại worker cách web chia nhãn, dựng lại nhãn. Chỉ trả về khi mọi nhãn đều ghép chắc
        chắn; còn lại None (không in, nhả giữ)."""
        try:
            data = client.get_order_labels(ma_don)
        except Exception as exc:  # noqa: BLE001
            log.info("Nhãn web lúc giữ đơn: chưa lấy được (%s)", type(exc).__name__)
            return None
        labels = data.get("labels") if isinstance(data, dict) else None
        if not isinstance(labels, list) or not labels or str(data.get("maDon") or "") != str(ma_don):
            return None
        self.store.save_web_labels(ma_don, labels, now)
        web = self.cached_web_labels(ma_don)
        plan = plan_label(self.store.label_lines(ma_don), extra.get("stt") or "", extra.get("dv"), now,
                          self.catalog(), web)
        return plan if plan.ok and plan.from_web and plan.source == "DA_PHA" else None

    def _claim(self, client: WorkerClient, ma_don: str, res: RoundResult, now: datetime) -> str:
        """Giữ đơn trên worker. Trả về holdId khi worker trả lời rõ ràng là đã giữ (allowed true, đúng holdId);
        còn lại "" (không in)."""
        hold_id = secrets.token_urlsafe(24)
        try:
            ans = client.claim_order(ma_don, self.agent, hold_id)
        except WorkerError as exc:
            reason = str(exc.data.get("reason") or "") if isinstance(getattr(exc, "data", None), dict) else ""
            if reason == "printed":
                self.store.set_label_job(ma_don, WEB_PRINTED, now, reason="Web báo đã in nhãn", detail="khi giữ đơn")
                res.web_printed += 1
            elif reason == "not_printable":
                self.store.set_label_job(ma_don, WEB_OTHER, now, reason="Web không ở trạng thái chờ in",
                                         detail="khi giữ đơn")
                res.web_other += 1
            else:
                # held (đang có lần giữ khác), unknown_result (lần giữ trước chưa báo kết quả), disabled, 404, lỗi:
                # không in, lượt sau xét lại.
                res.waiting_web += 1
                if exc.status == 404 and not reason:
                    res.error = "worker chưa có bước giữ đơn nên app chưa in (an toàn: không in khi chưa giữ được đơn)"
                elif reason == "unknown_result":
                    res.error = res.error or "lần giữ trước chưa báo kết quả, DS kiểm tra máy in rồi in trên web"
                else:
                    res.error = res.error or f"không giữ được đơn trên worker, chưa in: {exc}"
            return ""
        except Exception as exc:  # noqa: BLE001
            res.waiting_web += 1
            res.error = res.error or f"không giữ được đơn trên worker, chưa in: {exc}"
            return ""
        if isinstance(ans, dict) and ans.get("allowed") is True and ans.get("holdId") == hold_id:
            return hold_id
        res.waiting_web += 1
        res.error = res.error or "worker trả lời giữ đơn không rõ, chưa in"
        return ""

    def _judge(self, ma_don: str, info: Any, res: RoundResult, now: datetime) -> bool:
        """True khi web xác nhận rõ ràng đơn chưa in và đang "Đợi". Ngoài ra ghi sổ / đếm và trả False."""
        if info is None:
            res.waiting_web += 1  # chưa có trên web: chờ lượt gửi đơn sau
            return False
        verdict, reason = web_verdict(info)
        if verdict == "print":
            return True
        if verdict == "printed":
            self.store.set_label_job(ma_don, WEB_PRINTED, now, reason="Web báo đã in nhãn", detail=reason)
            res.web_printed += 1
        elif verdict == "other":
            job = self.store.label_job(ma_don)
            if job is None or job["state"] != WEB_OTHER or job["detail"] != reason:
                self.store.set_label_job(ma_don, WEB_OTHER, now, reason="Web không ở trạng thái Đợi", detail=reason)
            res.web_other += 1
        else:
            res.waiting_web += 1
            res.error = res.error or f"chưa in: {reason}"
        return False

    def _print_one(self, client: WorkerClient, ma_don: str, plan: LabelPlan, extra: dict, res: RoundResult,
                   now: datetime) -> bool:
        from .gdi import NothingPrintedError

        job = self.store.label_job(ma_don)
        attempts = int(job["attempts"]) if job is not None else 0
        self.store.set_label_job(ma_don, PRINTING, now, labels=len(plan.labels))
        progress("Đang in nhãn một đơn")
        try:
            self.sink.print_labels(plan.labels)
        except NothingPrintedError as exc:
            # Chắc chắn chưa có gì xuống máy in: bỏ giữ đơn, được thử lại, tối đa MAX_ATTEMPTS lần.
            if extra.get("claim"):
                try:
                    client.release_claim(ma_don, self.agent, extra["claim"])
                except Exception as rel_exc:  # noqa: BLE001 - để worker tự hết hạn
                    log.warning("Không bỏ giữ đơn được: %s", rel_exc)
            attempts += 1
            state = FAILED if attempts >= MAX_ATTEMPTS else "retry"
            self.store.set_label_job(ma_don, state, now, reason="Máy in lỗi", detail=str(exc)[:300], attempts=attempts)
            res.failed += 1
            log.warning("In nhãn lỗi trước khi gửi xuống máy in (lần %d): %s", attempts, exc)
            if state == FAILED:
                user_event(ERROR, f"Một đơn chưa in được nhãn sau {attempts} lần (mã đơn xem ở trang In nhãn)", step="Gửi lệnh in",
                           advice="Kiểm tra máy in nhãn (giấy, cáp, đèn báo), rồi in đơn này trên web hoặc bấm Xét lại.",
                           feature="in_nhan")
                self._alert(client, "label_print_failed", "Máy treo chưa in được nhãn",
                            f"Đơn {ma_don}: máy in lỗi {attempts} lần, DS in lại trên web", ma_don)
            return False
        except Exception as exc:  # noqa: BLE001 - lỗi giữa chừng: không biết nhãn đã ra chưa, KHÔNG tự in lại
            self.store.set_label_job(ma_don, UNSURE, now, reason="Máy in lỗi giữa chừng, chưa rõ nhãn đã ra chưa",
                                     detail=str(exc)[:300], attempts=attempts + 1)
            res.unsure += 1
            log.warning("In nhãn lỗi giữa chừng: %s", exc)
            user_event(WARN, "Máy in lỗi giữa chừng một đơn, chưa rõ nhãn đã ra chưa (mã đơn xem ở trang In nhãn)", step="Gửi lệnh in",
                       advice="Xem máy in. Chưa có nhãn thì in trên web hoặc bấm Xét lại. Có nhãn rồi thì không in nữa.",
                       feature="in_nhan")
            self._alert(client, "label_print_failed", "Máy treo in nhãn lỗi giữa chừng",
                        f"Đơn {ma_don}: chưa rõ nhãn đã ra chưa, DS kiểm tra máy in trước khi in lại", ma_don)
            return False
        printed_at = self._now().astimezone().isoformat(timespec="seconds")
        self.store.set_label_job(ma_don, PRINTED, now, printed_at=printed_at, reason="", detail="")
        res.printed += 1
        user_event(OK, "Đã in nhãn một đơn", feature="in_nhan")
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
        user_event(WARN, f"Không in nhãn một đơn: trùng hoạt chất khác biệt dược ({plan.detail}). Mã đơn xem ở trang In nhãn",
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
                user_event(WARN, "App tắt lúc đang in nhãn một đơn, chưa rõ nhãn đã ra chưa (mã đơn xem ở trang In nhãn)",
                           advice="Kiểm tra máy in. Nếu chưa có nhãn thì bấm In lại trong trang In nhãn.",
                           feature="in_nhan")

    # ------------------------------------------------------------------ thao tác của DS
    def print_test(self) -> None:
        """In một nhãn mẫu (dữ liệu giả) ra máy in đang chọn. Chạy được cả khi in tự động đang tạm dừng."""
        from .order_label import sample_label

        if not self.cfg.printer_name:
            raise ValueError("Chưa chọn máy in")
        label = sample_label(self._now())
        if isinstance(self.sink, GdiSink):
            print_order_label(self.cfg, label, "BVUBphache nhan in thu", 1)
        else:
            self.sink.print_labels([label])
        log.info("Đã gửi nhãn in thử")

    def reprint(self, ma_don: str) -> None:
        """DS bấm "Xét lại": bỏ dòng trong sổ, lượt sau xét lại từ đầu (vẫn tra web trước khi in).

        Đơn app đã in thì không xét lại (chống in dư): cần thêm nhãn thì DS in trên web."""
        job = self.store.label_job(ma_don)
        if job is not None and job["state"] == PRINTED:
            raise ValueError("Đơn này app đã in nhãn. App không in lại; cần thêm nhãn thì in trên web.")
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
