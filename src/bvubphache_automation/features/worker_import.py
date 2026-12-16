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
from typing import Callable

from ..config import EhosExportSection, ExportTarget, WorkerImportSection
from ..core.feature import Feature, FeatureResult
from ..core.schedule import Schedule
from ..fileutils import content_fingerprint
from ..state import StateStore
from ..worker import ehos_rows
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


class WorkerImport(Feature):
    key = "worker_import"
    name = "Tự import lên worker"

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
        self._acted = False  # lượt này có đọc / gửi file nào không (để không ghi log mỗi phút khi rảnh)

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
                call = getattr(client, "last_call", None) or {}
                self._event(
                    "loi_goi_worker",
                    "loi",
                    http=exc.status,
                    ly_do=str(exc),
                    goi=f"{call.get('method', '')} {call.get('path', '')}".strip() or None,
                    giay=call.get("seconds"),
                )
                results[key] = FileResult(False, f"worker lỗi: {exc}")
            except ehos_rows.ExcelReadError as exc:
                self._event("loi_doc_file", "loi", ly_do=str(exc))
                results[key] = FileResult(False, f"không đọc được file: {exc}")
            finally:
                self._current = {}

        self._cleanup_sent()
        prefix = "Chạy thử. " if not sending else ""
        parts = [f"{names[k]}: {r.message}" for k, r in results.items()]
        result = FeatureResult(
            ok=all(r.ok for r in results.values()),
            message=prefix + " | ".join(parts),
            not_configured=all(r.not_configured for r in results.values()),
        )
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

    def _send_problem(self) -> str:
        if not self._spec_verified:
            return "cách đọc Excel chưa đối chiếu với trang web, đang để chạy thử (mode = \"dry_run\")"
        if not self.cfg.base_url:
            return "chưa điền base_url của worker"
        if not self._agent_key():
            return f"chưa có agent key (file {self.cfg.agent_key_file} hoặc biến BVUB_AGENT_KEY)"
        return ""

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
                return FileResult(True, earlier)
            st = self.state.get(target.key)

        path = newest_export(self.export_dir, target)
        if path is None:
            return FileResult(True, earlier or "chưa có file xuất")
        fingerprint = content_fingerprint(path)
        if fingerprint == st.get("last_fingerprint"):
            log.debug("%s: %s đã xử lý, bỏ qua", target.name, path.name)
            return FileResult(True, earlier or f"{path.name} đã xử lý, không có gì mới")

        self._acted = True
        self._current["file"] = path.name
        read_started = time.monotonic()
        parsed = ehos_rows.parse_export(path, fmt)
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
        if client is None:
            log.info("Chạy thử %s (%s): %s", target.name, path.name, json.dumps(summary, ensure_ascii=False))
            self.state.update(target.key, last_fingerprint=fingerprint, last_dry_run=self._now().isoformat())
            return FileResult(True, f"đọc được {len(parsed.rows)} dòng từ {path.name}{_warn(summary)}")

        if not parsed.rows:
            self.state.update(target.key, last_fingerprint=fingerprint)
            self._move_sent(path)
            return FileResult(True, f"{path.name} không có dòng nào để gửi")

        payload = ehos_rows.build_payload(parsed)
        self._event("gui", "info", dong=len(parsed.rows), lo=len(payload.get("lots") or []))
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
        }
        if duplicate == "done" or not job_id:
            self._event("trung_file", "info", job_id=job_id, ly_do="worker đã import file này rồi")
            self._record(target, pending, status="trung", summary=None, new_ma_don=[])
            self._finish(target, pending)
            return FileResult(True, f"{path.name} worker đã import file này rồi")

        self.state.update(target.key, pending_job=pending)
        done, msg = self._wait_job(client, target, pending)
        return FileResult(True, msg) if done or "đang xử lý" in msg else FileResult(False, msg)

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

    def _finish(self, target: ExportTarget, pending: dict) -> None:
        self.state.update(target.key, pending_job=None, last_fingerprint=pending["fingerprint"])
        self._move_sent(Path(pending["path"]))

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


def _warn(summary: dict) -> str:
    notes = []
    invalid = sum(summary.get("invalid", {}).values())
    if invalid:
        notes.append(f"bỏ {invalid} dòng thiếu dữ liệu")
    if summary.get("duplicate_excel_rows"):
        notes.append(f"bỏ {len(summary['duplicate_excel_rows'])} dòng trùng")
    return f" ({'; '.join(notes)})" if notes else ""
