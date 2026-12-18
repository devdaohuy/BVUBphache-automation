"""Chức năng 2: tự import file Excel eHospital lên worker BVUBphache.

Sau mỗi lần xuất, lấy file mới nhất của từng màn hình (Yêu cầu pha, Đã pha), đọc thành các
dòng giống như trang web đang làm khi DS bấm import, rồi gửi lên worker. Worker tự bỏ qua
dòng đã có (theo khóa nội dung từng dòng), nên gửi lại cùng một file cũng không tạo đơn trùng.

Hai chế độ:
- "dry_run" (chạy thử): chỉ đọc file, ghi tóm tắt vào log (tên cột, số dòng), không gửi.
- "send" (gửi thật): gửi lên worker, chờ kết quả, ghi lịch sử, chuyển file đã gửi vào
  exports/da-gui/<ngày>/.

Cách đọc file nằm ở worker/fe_parser.py, giống hệt trang Nhập liệu Excel, nên file app gửi và file DS
import tay có cùng khóa: worker không tạo trùng.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from ..config import EhosExportSection, ExportTarget, WorkerImportSection
from ..core.feature import Feature, FeatureResult
from ..core.schedule import Schedule
from ..fileutils import content_fingerprint
from ..state import StateStore
from ..userlog import explain_error, progress
from ..worker import ehos_rows, quantity_checks
from ..worker.client import WorkerClient, WorkerError, read_agent_key

log = logging.getLogger(__name__)

SENT_DIR_NAME = "da-gui"
EVENT_LOG_NAME = "worker-upload-log.jsonl"
EVENT_LOG_MAX_BYTES = 5 * 1024 * 1024
DONE_STATUSES = {"done"}
FAILED_STATUSES = {"failed", "canceled", "error"}


@dataclass
class FileResult:
    ok: bool
    message: str
    not_configured: bool = False
    summary: str = ""  # lời dễ hiểu cho nhật ký dược sĩ; trống = không có gì đáng ghi
    failed_step: str = ""


class WorkerImport(Feature):
    key = "worker_import"
    name = "Tự import lên worker"
    friendly_name = "Gửi đơn lên app BVUBphache"

    def __init__(
        self,
        cfg: WorkerImportSection,
        export_cfg: EhosExportSection,
        export_dir: Path,
        data_dir: Path,
        base_dir: Path,
        client_factory: Callable[[], WorkerClient] | None = None,
        now: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], None] = time.sleep,
        spec_verified: bool | None = None,
        on_khoa: Callable[[Iterable[str]], Any] | None = None,
        order_store: Any = None,
    ):
        super().__init__(Schedule.from_config(cfg.schedule), cfg.enabled, cfg.max_failures_before_alert)
        self.cfg = cfg
        self.export_cfg = export_cfg
        self.export_dir = export_dir
        self.sent_dir = export_dir / SENT_DIR_NAME
        self.base_dir = base_dir
        self.history_file = data_dir / "import-history.jsonl"
        self.event_file = data_dir / EVENT_LOG_NAME
        self.state = StateStore(data_dir / "worker_import.json")
        self._client_factory = client_factory or self._default_client
        self._now = now
        self._sleep = sleep
        self._spec_verified = ehos_rows.SPEC_VERIFIED if spec_verified is None else spec_verified
        self._current: dict = {}
        self._on_khoa = on_khoa  # nhận tên khoa trong file vừa đọc (cho trang Cài đặt)
        self._acted = False  # lượt này có đọc / gửi file nào không (để không ghi log mỗi phút khi rảnh)
        self._order_store = order_store  # kho đơn của app (orders.store.OrderStore), để tra đơn trên app web
        self._web_lookup = None
        self._new_orders_sent = 0

    # ------------------------------------------------------------------ chạy
    def run(self) -> FeatureResult:
        if not self.cfg.formats:
            return FeatureResult(False, "chưa khai báo loại file cần gửi", not_configured=True)
        sending = self.cfg.mode == "send"
        started = time.monotonic()
        client = None
        if sending:
            problem = self._send_problem()
            if problem:
                self._event("chua_cau_hinh", "canh_bao", ly_do=problem)
                return FeatureResult(False, problem, not_configured=True)
            client = self._client_factory()

        results: dict[str, FileResult] = {}
        names: dict[str, str] = {}
        for key, fmt in self.cfg.formats:
            target = self._target(key)
            names[key] = target.name if target else key
            if target is None:
                results[key] = FileResult(False, f"không có màn hình {key!r} bên phần xuất Excel", not_configured=True)
                continue
            self._current = {"target": key, "format": fmt}
            try:
                results[key] = self._handle_target(target, fmt, client)
            except WorkerError as exc:
                failed_step = f"{names[key]} - gửi file lên app web"
                call = getattr(client, "last_call", None) or {}
                self._event(
                    "loi_goi_worker",
                    "loi",
                    http=exc.status,
                    ly_do=str(exc),
                    goi=f"{call.get('method', '')} {call.get('path', '')}".strip() or None,
                    giay=call.get("seconds"),
                )
                results[key] = FileResult(False, f"worker lỗi: {exc}", failed_step=failed_step)
            except ehos_rows.ExcelReadError as exc:
                self._event("loi_doc_file", "loi", ly_do=str(exc))
                results[key] = FileResult(
                    False, f"không đọc được file: {exc}", failed_step=f"{names[key]} - đọc file Excel"
                )
            finally:
                self._current = {}

        self._cleanup_sent()
        if client is not None:
            self._lookup_web(client)
        prefix = "Chạy thử. " if not sending else ""
        parts = [f"{names[k]}: {r.message}" for k, r in results.items()]
        result = FeatureResult(
            ok=all(r.ok for r in results.values()),
            message=prefix + " | ".join(parts),
            not_configured=all(r.not_configured for r in results.values()),
        )
        self._describe_for_user(result, results, names, sending, "staging" in self.cfg.base_url.lower())
        if self._acted:
            self._event(
                "ket_qua_luot",
                "info" if result.ok else "loi",
                ok=result.ok,
                che_do=self.cfg.mode,
                giay=round(time.monotonic() - started, 2),
                ket_qua={k: r.message for k, r in results.items()},
            )
        self._acted = False
        return result

    @staticmethod
    def _describe_for_user(
        result: FeatureResult, results: dict[str, FileResult], names: dict[str, str], sending: bool,
        staging: bool = False,
    ) -> None:
        """Viết kết quả bằng lời dễ hiểu cho nhật ký dược sĩ."""
        failed = [(k, r) for k, r in results.items() if not r.ok and not r.not_configured]
        if failed:
            key, first = failed[0]
            reason, advice = explain_error(first.message)
            result.summary = f"{names[key]}: {reason}"
            result.failed_step = first.failed_step
            result.advice = advice
            return
        if result.not_configured:
            result.advice = "Phần gửi lên app web chưa cài đặt xong (địa chỉ app web hoặc mã kết nối). Báo người phụ trách app."
            return
        said = [r.summary for r in results.values() if r.summary]
        if not said:
            result.quiet = True
            result.summary = "không có file mới"
            return
        result.summary = ("chạy thử, chưa gửi. " if not sending else "") + "; ".join(said)
        if sending and staging:
            result.summary += " (gửi lên app web bản thử)"

    def _send_problem(self) -> str:
        if not self._spec_verified:
            return "cách đọc Excel chưa đối chiếu với trang web, đang để chạy thử (mode = \"dry_run\")"
        if not self.cfg.base_url:
            return "chưa điền base_url của worker"
        if not self._agent_key():
            return f"chưa có agent key (file {self.cfg.agent_key_file} hoặc biến BVUB_AGENT_KEY)"
        return ""

    def _lookup_web(self, client: WorkerClient) -> None:
        """Tra trên app web xem đơn nào đã có (cho nhãn ở trang Danh sách đơn). Lỗi không làm hỏng lượt gửi."""
        if not self.cfg.lookup_web or self._order_store is None:
            return
        try:
            if self._web_lookup is None:
                from ..orders.web_lookup import WebLookup

                self._web_lookup = WebLookup(
                    self._order_store, urlparse(self.cfg.base_url).netloc,
                    minutes=self.cfg.lookup_minutes, days=self.cfg.lookup_days, now=self._now,
                )
            if self._new_orders_sent > 0 or self._web_lookup.due():
                progress(f"Đang xem đơn nào đã có trên {self._web_name()}")
            self._web_lookup.run(client, force=self._new_orders_sent > 0)
        except Exception:  # noqa: BLE001
            log.exception("Tra đơn trên app web bị lỗi")
        finally:
            self._new_orders_sent = 0

    def _web_name(self) -> str:
        return "app web bản thử" if "staging" in self.cfg.base_url.lower() else "app web"

    def _target(self, key: str) -> ExportTarget | None:
        return next((t for t in self.export_cfg.targets if t.key == key), None)

    def _handle_target(self, target: ExportTarget, fmt: str, client: WorkerClient | None) -> FileResult:
        st = self.state.get(target.key)

        # Lần trước gửi rồi nhưng worker chưa xử lý xong: hỏi tiếp trước khi gửi file mới.
        pending = st.get("pending_job")
        earlier = ""
        if client is not None and pending:
            done, earlier = self._wait_job(client, target, pending)
            if not done:
                return FileResult(True, earlier, summary=f"{target.name} đã gửi, app web đang nhận, lượt sau app xem lại kết quả")
            st = self.state.get(target.key)

        path = newest_export(self.export_dir, target)
        if path is None:
            return FileResult(True, earlier or "chưa có file xuất")
        sending = client is not None
        if sending:
            # Không gửi file cũ hơn file đã gửi: sau khi gửi, file mới nhất được chuyển vào exports/da-gui,
            # nên file "mới nhất" còn lại là bản xuất cũ hơn. Gửi nó sẽ ghi dữ liệu cũ đè lên app web
            # (lỗi thấy trên máy Q9BH1 ngày 18/12, bản 0.6).
            last_sent = st.get("last_sent_mtime")
            if last_sent is None:
                last_sent = self._newest_sent_mtime(target)
                if last_sent is not None:
                    self.state.update(target.key, last_sent_mtime=last_sent)
            if last_sent is not None and path.stat().st_mtime <= float(last_sent):
                log.debug("%s: %s cũ hơn file đã gửi, bỏ qua", target.name, path.name)
                return FileResult(True, earlier or f"{path.name} cũ hơn file đã gửi, không gửi")
        fingerprint = content_fingerprint(path)
        # Chạy thử và gửi thật nhớ riêng: file đã đọc thử vẫn được gửi khi chuyển sang gửi thật.
        seen_key = "last_fingerprint" if sending else "last_dry_fingerprint"
        if fingerprint == st.get(seen_key):
            log.debug("%s: %s đã xử lý, bỏ qua", target.name, path.name)
            return FileResult(True, earlier or f"{path.name} đã xử lý, không có gì mới")
        if sending and fingerprint == st.get("blocked_fingerprint"):
            # Đã báo một lần; chờ file xuất mới (đã sửa trên eHospital) chứ không báo lại mỗi phút.
            return FileResult(True, earlier or f"{path.name} vẫn chưa gửi vì số lượng (đã báo)")

        self._acted = True
        self._current["file"] = path.name
        progress(f"Đang đọc file {target.name}")
        read_started = time.monotonic()
        parsed = ehos_rows.parse_export(path, fmt)
        self._note_khoa(parsed.rows)
        summary = parsed.summary()
        invalid = summary.get("invalid", {}) or {}
        self._event(
            "doc_file",
            "canh_bao" if sum(invalid.values()) or summary.get("duplicate_excel_rows") else "info",
            dong=len(parsed.rows),
            dong_tieu_de=parsed.header_row,
            dong_thieu_du_lieu=sum(invalid.values()),
            dong_trung_trong_file=len(summary.get("duplicate_excel_rows") or []),
            content_hash=parsed.content_hash[:12],
            kich_thuoc=path.stat().st_size,
            giay=round(time.monotonic() - read_started, 2),
        )
        if sending and parsed.content_hash and parsed.content_hash == st.get("last_content_hash"):
            # Cùng dữ liệu với file đã gửi lần trước. Mỗi lần eHospital xuất lại, phần đầu báo cáo
            # (giờ in) đổi nên dấu vân tay file khác, nhưng các dòng thuốc y hệt: không gửi lại,
            # đỡ tốn đường truyền (bản 0.7.0 gửi lại file Đã pha mỗi 5 phút trên Q9BH1).
            self._event("khong_doi", "info", dong=len(parsed.rows), content_hash=parsed.content_hash[:12])
            self.state.update(
                target.key,
                last_fingerprint=fingerprint,
                last_sent_mtime=max(path.stat().st_mtime, float(st.get("last_sent_mtime") or 0)),
            )
            self._move_sent(path)
            # Không có gì mới: không ghi nhật ký dược sĩ (trước đây ghi "không có dòng mới" mỗi lượt).
            return FileResult(True, f"{path.name} giống dữ liệu đã gửi, không gửi lại")
        issues = quantity_checks.find_issues(parsed.rows, parsed.duplicate_rows)
        if issues:
            # Chỉ số đếm và số dòng Excel; không ghi mã đơn hay tên bệnh nhân.
            self._event(
                "kiem_tra_so_luong",
                "loi" if (client is not None and self.cfg.block_quantity_issues) else "canh_bao",
                so_don=len({i.ma_don for i in issues}),
                dem=quantity_checks.count_by_kind(issues),
                dong_excel=sorted({n for i in issues for n in i.raw_indexes})[:50],
            )
        if client is None:
            log.info("Chạy thử %s (%s): %s", target.name, path.name, json.dumps(summary, ensure_ascii=False))
            self.state.update(target.key, last_dry_fingerprint=fingerprint, last_dry_run=self._now().isoformat())
            note = f"; {quantity_checks.describe_counts(issues)}" if issues else ""
            return FileResult(
                True,
                f"đọc được {len(parsed.rows)} dòng từ {path.name}{_warn(summary)}{note}",
                summary=f"{target.name} đọc được {len(parsed.rows)} dòng thuốc{note}",
            )

        if issues and self.cfg.block_quantity_issues:
            return self._block_file(target, fmt, path, fingerprint, issues, client)

        if not parsed.rows:
            self.state.update(target.key, last_fingerprint=fingerprint, last_sent_mtime=path.stat().st_mtime)
            self._move_sent(path)
            return FileResult(True, f"{path.name} không có dòng nào để gửi", summary=f"File {target.name} không có đơn nào")

        payload = ehos_rows.build_payload(parsed)
        self._event("gui", "info", dong=len(parsed.rows), lo=len(payload.get("lots") or []))
        progress(f"Đang gửi file {target.name} lên {self._web_name()}")
        resp = client.create_import_job(payload)
        job = resp.get("job") or {}
        duplicate = resp.get("duplicate")
        job_id = job.get("id")
        call = getattr(client, "last_call", None) or {}
        self._event(
            "worker_nhan",
            "info",
            job_id=job_id,
            trung=duplicate,
            trang_thai=job.get("status"),
            http=call.get("status"),
            gui_byte=call.get("sent_bytes"),
            giay=call.get("seconds"),
        )
        pending = {
            "id": job_id,
            "file": path.name,
            "path": str(path),
            "fingerprint": fingerprint,
            "content_hash": parsed.content_hash,
            "format": fmt,
            "rows": len(parsed.rows),
            "sent_at": self._now().isoformat(),
            "mtime": path.stat().st_mtime,
        }
        if duplicate == "done" or not job_id:
            self._event("trung_file", "info", job_id=job_id, ly_do="worker đã import file này rồi")
            self._record(target, pending, status="trung", summary=None, new_ma_don=[])
            self._finish(target, pending)
            return FileResult(True, f"{path.name} worker đã import file này rồi")

        self.state.update(target.key, pending_job=pending)
        done, msg = self._wait_job(client, target, pending)
        if done and "worker báo lỗi" not in msg:
            said = f"{target.name} {self._last_summary}" if self._last_summary else ""
            return FileResult(True, msg, summary=said)
        if not done:
            return FileResult(True, msg, summary=f"{target.name} đã gửi, app web đang nhận, lượt sau app xem lại kết quả")
        return FileResult(False, msg, failed_step=f"{target.name} - app web xử lý file")

    def _block_file(self, target: ExportTarget, fmt: str, path: Path, fingerprint: str,
                    issues: list, client: WorkerClient) -> FileResult:
        """Không gửi file có chỗ có thể sai số lượng: ghi nhật ký, nhờ worker báo Telegram."""
        counts = quantity_checks.describe_counts(issues)
        self.state.update(target.key, blocked_fingerprint=fingerprint, blocked_file=path.name,
                          blocked_at=self._now().isoformat())
        self._record_blocked(target, fmt, path, issues)
        alert = {
            "kind": "file_blocked",
            "title": f"App máy pha chế không gửi file {target.name}",
            "detail": f"{counts}. Kiểm tra trên eHospital rồi xuất lại file.",
            "fileName": path.name,
            "format": fmt,
        }
        try:
            client.send_alert(alert)
            self._event("bao_telegram", "info", loai="file_blocked")
        except WorkerError as exc:
            self._event("bao_telegram_loi", "canh_bao", http=exc.status, ly_do=str(exc)[:200])
        return FileResult(
            False,
            f"không gửi file vì số lượng: {path.name} có {counts}",
            failed_step=f"{target.name} - kiểm tra số lượng trước khi gửi",
        )

    def _record_blocked(self, target: ExportTarget, fmt: str, path: Path, issues: list) -> None:
        """Ghi file bị chặn vào lịch sử (chỉ số đếm) để trang Danh sách đơn biết."""
        entry = {
            "time": self._now().isoformat(timespec="seconds"),
            "target": target.key,
            "format": fmt,
            "file": path.name,
            "status": "chan",
            "issues": quantity_checks.count_by_kind(issues),
            "worker": urlparse(self.cfg.base_url).netloc,
        }
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.history_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _wait_job(self, client: WorkerClient, target: ExportTarget, pending: dict) -> tuple[bool, str]:
        """Chờ worker xử lý xong job. Trả về (xong chưa, thông báo)."""
        self._acted = True
        self._current.setdefault("file", pending.get("file"))
        deadline = self._now() + timedelta(seconds=self.cfg.poll_timeout_seconds)
        last_status = None
        polls = 0
        while True:
            resp = client.get_import_job(str(pending["id"]))
            polls += 1
            job = resp.get("job") or {}
            status = str(job.get("status") or "")
            if status != last_status:
                log.info(
                    "%s: job %s trạng thái %s (%s/%s dòng)",
                    target.name,
                    pending["id"],
                    status or "?",
                    job.get("processedRows") or 0,
                    pending["rows"],
                )
                last_status = status
            if status in DONE_STATUSES:
                result = resp.get("result") or {}
                summary = job.get("summary") or result.get("summary")
                new_ma_don = resp.get("newMaDon") or []
                self._event(
                    "xong",
                    "info",
                    job_id=pending["id"],
                    dong=pending["rows"],
                    ket_qua=_numbers(summary),
                    ket_qua_them=_numbers(result, skip=("summary",)),
                    don_moi=len(new_ma_don),
                    lan_hoi=polls,
                    giay_tu_luc_gui=_seconds_since(pending.get("sent_at"), self._now()),
                )
                self._record(target, pending, status="xong", summary=summary, new_ma_don=new_ma_don)
                self._finish(target, pending)
                self._new_orders_sent += len(new_ma_don)
                self._last_summary = _describe_plain(summary, len(new_ma_don))
                warnings = _worker_warnings(result, summary)
                if warnings:
                    # Cảnh báo worker trả về (đề xuất: result.warnings hoặc summary.warnings, mỗi cái {code, message}).
                    # Nhật ký dược sĩ và file sự kiện chỉ ghi số đếm và mã cảnh báo; lời đầy đủ ở log kỹ thuật.
                    codes: dict[str, int] = {}
                    for w in warnings:
                        code = str(w.get("code") or "khac") if isinstance(w, dict) else "khac"
                        codes[code] = codes.get(code, 0) + 1
                    self._event("worker_canh_bao", "canh_bao", job_id=pending["id"], so_canh_bao=len(warnings), ma=codes)
                    for w in warnings[:20]:
                        log.warning("%s: app web cảnh báo: %s", target.name,
                                    w.get("message") if isinstance(w, dict) else w)
                    note = _warnings_plain(codes)
                    self._last_summary = "; ".join(x for x in (self._last_summary, note) if x)
                return True, f"{pending['file']}: {_describe(summary)}"
            if status in FAILED_STATUSES:
                error = job.get("errorText") or status
                self._event("worker_bao_loi", "loi", job_id=pending["id"], trang_thai=status, ly_do=str(error)[:300])
                self._record(target, pending, status="loi", summary=None, new_ma_don=[], error=error)
                # Bỏ job lỗi để lần sau gửi lại (worker tự bỏ dòng đã có).
                self.state.update(target.key, pending_job=None)
                return True, f"{pending['file']}: worker báo lỗi ({error})"
            if self._now() >= deadline:
                processed = job.get("processedRows")
                self._event(
                    "con_xu_ly",
                    "canh_bao",
                    job_id=pending["id"],
                    trang_thai=status,
                    da_xu_ly=processed or 0,
                    dong=pending["rows"],
                    giay_tu_luc_gui=_seconds_since(pending.get("sent_at"), self._now()),
                )
                return False, f"{pending['file']}: worker đang xử lý ({processed or 0}/{pending['rows']} dòng)"
            self._sleep(self.cfg.poll_interval_seconds)

    _last_summary = ""

    def _note_khoa(self, rows: list[dict]) -> None:
        if self._on_khoa is None:
            return
        try:
            self._on_khoa(str(r.get("Khoa") or "") for r in rows)
        except Exception:  # noqa: BLE001 - ghi danh sách khoa lỗi không được chặn việc gửi
            log.exception("Không ghi được danh sách khoa")

    def _finish(self, target: ExportTarget, pending: dict) -> None:
        update = {"pending_job": None, "last_fingerprint": pending["fingerprint"]}
        if pending.get("content_hash"):
            update["last_content_hash"] = pending["content_hash"]
        mtime = pending.get("mtime")
        if mtime is None:  # job gửi từ bản cũ chưa ghi mtime
            try:
                mtime = Path(pending["path"]).stat().st_mtime
            except OSError:
                mtime = None
        if mtime is not None:
            update["last_sent_mtime"] = max(float(mtime), float(self.state.get(target.key).get("last_sent_mtime") or 0))
        self.state.update(target.key, **update)
        self._move_sent(Path(pending["path"]))

    def _newest_sent_mtime(self, target: ExportTarget) -> float | None:
        """Giờ sửa của file mới nhất đã gửi (trong exports/da-gui/<ngày>/), cho máy nâng cấp từ bản cũ
        chưa nhớ giờ này. Chuyển file giữ nguyên giờ sửa, nên đây là giờ của bản xuất đã gửi."""
        if not self.sent_dir.exists():
            return None
        times = [
            f.stat().st_mtime
            for f in self.sent_dir.glob(f"*/{target.file_prefix}_*{target.file_ext}")
            if f.is_file()
        ]
        return max(times, default=None)

    # ------------------------------------------------------------- tiện ích
    def _event(self, name: str, level: str, **fields) -> None:
        """Ghi một sự kiện gửi lên worker: một dòng log dễ đọc và một dòng JSON trong
        data/worker-upload-log.jsonl để sau này báo Telegram. Chỉ số đếm, tên file, thời gian, mã HTTP
        và lý do lỗi; không bao giờ ghi agent key hay thông tin bệnh nhân.
        level: "info", "canh_bao" (cần để ý) hoặc "loi" (nên báo ngay)."""
        entry = {"time": self._now().isoformat(timespec="seconds"), "su_kien": name, "muc": level}
        entry.update({k: v for k, v in self._current.items() if v is not None})
        entry.update({k: v for k, v in fields.items() if v is not None and v != {}})
        text = json.dumps(entry, ensure_ascii=False)
        py_level = {"loi": logging.ERROR, "canh_bao": logging.WARNING}.get(level, logging.INFO)
        log.log(py_level, "[gui-worker] %s", text)
        try:
            self.event_file.parent.mkdir(parents=True, exist_ok=True)
            if self.event_file.exists() and self.event_file.stat().st_size > EVENT_LOG_MAX_BYTES:
                self.event_file.replace(self.event_file.with_suffix(".jsonl.1"))
            with open(self.event_file, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError as exc:
            log.warning("Không ghi được %s: %s", self.event_file.name, exc)

    def _record(self, target: ExportTarget, pending: dict, status: str, summary, new_ma_don, error: str = "") -> None:
        """Ghi lịch sử import: chỉ tên file, số dòng, mã đơn mới; không ghi thông tin bệnh nhân."""
        entry = {
            "time": self._now().isoformat(timespec="seconds"),
            "target": target.key,
            "format": pending["format"],
            "file": pending["file"],
            "rows": pending["rows"],
            "job_id": pending.get("id"),
            "status": status,
            "summary": summary,
            "new_ma_don": list(new_ma_don)[:500],
            "worker": urlparse(self.cfg.base_url).netloc,  # máy chủ đã gửi lên (bản thật hay bản thử)
        }
        if error:
            entry["error"] = error
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.history_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _move_sent(self, path: Path) -> None:
        if not path.exists():
            return
        day_dir = self.sent_dir / self._now().strftime("%Y-%m-%d")
        try:
            day_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(day_dir / path.name))
        except OSError as exc:
            log.warning("Không chuyển được %s vào %s: %s", path.name, day_dir, exc)

    def _cleanup_sent(self) -> None:
        if self.cfg.keep_days <= 0 or not self.sent_dir.exists():
            return
        cutoff = (self._now() - timedelta(days=self.cfg.keep_days)).date()
        for day_dir in self.sent_dir.iterdir():
            try:
                day = datetime.strptime(day_dir.name, "%Y-%m-%d").date()
            except ValueError:
                continue
            if day_dir.is_dir() and day < cutoff:
                shutil.rmtree(day_dir, ignore_errors=True)

    def _agent_key(self) -> str:
        key_file = Path(self.cfg.agent_key_file)
        if not key_file.is_absolute():
            key_file = self.base_dir / key_file
        return read_agent_key(key_file)

    def _default_client(self) -> WorkerClient:
        return WorkerClient(self.cfg.base_url, self._agent_key(), timeout=self.cfg.request_timeout_seconds)


def newest_export(export_dir: Path, target: ExportTarget) -> Path | None:
    """File xuất mới nhất của một màn hình (chỉ thư mục exports, không tính thư mục con)."""
    if not export_dir.exists():
        return None
    files = [f for f in export_dir.glob(f"{target.file_prefix}_*{target.file_ext}") if f.is_file()]
    return max(files, key=lambda f: f.stat().st_mtime, default=None)


def _describe(summary) -> str:
    if not isinstance(summary, dict):
        return "đã import xong"
    return (
        f"mới {summary.get('created', 0)}, cập nhật {summary.get('updated', 0)}, "
        f"trùng {summary.get('unchanged', 0)}, lỗi {summary.get('error', 0)}"
    )


def _describe_plain(summary, new_orders: int) -> str:
    """Kết quả gửi bằng lời dễ hiểu cho dược sĩ, tính theo đơn. Không có gì mới thì trả "" (không ghi nhật ký)."""
    if not isinstance(summary, dict):
        return f"có {new_orders} đơn mới" if new_orders else ""
    created = int(summary.get("created") or 0)
    updated = int(summary.get("updated") or 0)
    errors = int(summary.get("error") or 0)
    parts = []
    if new_orders:
        parts.append(f"có {new_orders} đơn mới")
    elif created:
        parts.append(f"thêm {created} thuốc vào đơn đã có")
    if updated:
        parts.append(f"sửa {updated} thuốc")
    if errors:
        parts.append(f"{errors} thuốc app web không nhận")
    return ", ".join(parts)


# Mã cảnh báo app web trả về (worker staging 2b272f3) -> lời cho dược sĩ.
_WARNING_TEXT = {
    "trungThuocTrongDon": "{n} chỗ một đơn có cùng thuốc khác liều, app web giữ liều đầu",
    "dongGiongHetTrongFile": "{n} dòng thuốc lặp lại trong file, app web chỉ lấy một",
    "dsDaSuaTay": "{n} thuốc dược sĩ đã sửa số lượng trên web, app web giữ số đã sửa",
}


def _warnings_plain(codes: dict[str, int]) -> str:
    parts = [_WARNING_TEXT[c].format(n=n) for c, n in codes.items() if c in _WARNING_TEXT]
    other = sum(n for c, n in codes.items() if c not in _WARNING_TEXT)
    if other:
        parts.append(f"{other} lưu ý khác của app web")
    return "app web lưu ý: " + ", ".join(parts) if parts else ""


def _numbers(data, skip: tuple[str, ...] = ()) -> dict:
    """Chỉ giữ các số đếm (không lấy chuỗi hay danh sách, để không lọt dữ liệu bệnh nhân vào log)."""
    if not isinstance(data, dict):
        return {}
    return {
        k: v
        for k, v in data.items()
        if k not in skip and isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def _seconds_since(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    try:
        return round((now - datetime.fromisoformat(iso)).total_seconds(), 1)
    except ValueError:
        return None


def _worker_warnings(result, summary) -> list:
    for source in (result, summary):
        if isinstance(source, dict) and isinstance(source.get("warnings"), list):
            return source["warnings"]
    return []


def _warn(summary: dict) -> str:
    notes = []
    invalid = sum(summary.get("invalid", {}).values())
    if invalid:
        notes.append(f"bỏ {invalid} dòng thiếu dữ liệu")
    if summary.get("duplicate_excel_rows"):
        notes.append(f"bỏ {len(summary['duplicate_excel_rows'])} dòng trùng")
    return f" ({'; '.join(notes)})" if notes else ""
