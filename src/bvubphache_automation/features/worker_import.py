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
        self.state = StateStore(data_dir / "worker_import.json")
        self._client_factory = client_factory or self._default_client
        self._now = now
        self._sleep = sleep
        self._spec_verified = ehos_rows.SPEC_VERIFIED if spec_verified is None else spec_verified

    # ------------------------------------------------------------------ chạy
    def run(self) -> FeatureResult:
        if not self.cfg.formats:
            return FeatureResult(False, "chưa khai báo loại file cần gửi", not_configured=True)
        sending = self.cfg.mode == "send"
        client = None
        if sending:
            problem = self._send_problem()
            if problem:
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
            try:
                results[key] = self._handle_target(target, fmt, client)
            except WorkerError as exc:
                results[key] = FileResult(False, f"worker lỗi: {exc}")
            except ehos_rows.ExcelReadError as exc:
                results[key] = FileResult(False, f"không đọc được file: {exc}")

        self._cleanup_sent()
        prefix = "Chạy thử. " if not sending else ""
        parts = [f"{names[k]}: {r.message}" for k, r in results.items()]
        return FeatureResult(
            ok=all(r.ok for r in results.values()),
            message=prefix + " | ".join(parts),
            not_configured=all(r.not_configured for r in results.values()),
        )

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
            return FileResult(True, earlier or f"{path.name} đã xử lý, không có gì mới")

        parsed = ehos_rows.parse_export(path, fmt)
        summary = parsed.summary()
        if client is None:
            log.info("Chạy thử %s (%s): %s", target.name, path.name, json.dumps(summary, ensure_ascii=False))
            self.state.update(target.key, last_fingerprint=fingerprint, last_dry_run=self._now().isoformat())
            return FileResult(True, f"đọc được {len(parsed.rows)} dòng từ {path.name}{_warn(summary)}")

        if not parsed.rows:
            self.state.update(target.key, last_fingerprint=fingerprint)
            self._move_sent(path)
            return FileResult(True, f"{path.name} không có dòng nào để gửi")

        payload = ehos_rows.build_payload(parsed)
        resp = client.create_import_job(payload)
        job = resp.get("job") or {}
        duplicate = resp.get("duplicate")
        job_id = job.get("id")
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
            self._record(target, pending, status="trung", summary=None, new_ma_don=[])
            self._finish(target, pending)
            return FileResult(True, f"{path.name} worker đã import file này rồi")

        self.state.update(target.key, pending_job=pending)
        done, msg = self._wait_job(client, target, pending)
        return FileResult(True, msg) if done or "đang xử lý" in msg else FileResult(False, msg)

    def _wait_job(self, client: WorkerClient, target: ExportTarget, pending: dict) -> tuple[bool, str]:
        """Chờ worker xử lý xong job. Trả về (xong chưa, thông báo)."""
        deadline = self._now() + timedelta(seconds=self.cfg.poll_timeout_seconds)
        while True:
            resp = client.get_import_job(str(pending["id"]))
            job = resp.get("job") or {}
            status = str(job.get("status") or "")
            if status in DONE_STATUSES:
                summary = job.get("summary") or (resp.get("result") or {}).get("summary")
                new_ma_don = resp.get("newMaDon") or []
                self._record(target, pending, status="xong", summary=summary, new_ma_don=new_ma_don)
                self._finish(target, pending)
                return True, f"{pending['file']}: {_describe(summary)}"
            if status in FAILED_STATUSES:
                error = job.get("errorText") or status
                self._record(target, pending, status="loi", summary=None, new_ma_don=[], error=error)
                # Bỏ job lỗi để lần sau gửi lại (worker tự bỏ dòng đã có).
                self.state.update(target.key, pending_job=None)
                return True, f"{pending['file']}: worker báo lỗi ({error})"
            if self._now() >= deadline:
                processed = job.get("processedRows")
                return False, f"{pending['file']}: worker đang xử lý ({processed or 0}/{pending['rows']} dòng)"
            self._sleep(self.cfg.poll_interval_seconds)

    def _finish(self, target: ExportTarget, pending: dict) -> None:
        self.state.update(target.key, pending_job=None, last_fingerprint=pending["fingerprint"])
        self._move_sent(Path(pending["path"]))

    # ------------------------------------------------------------- tiện ích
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


def _warn(summary: dict) -> str:
    notes = []
    invalid = sum(summary.get("invalid", {}).values())
    if invalid:
        notes.append(f"bỏ {invalid} dòng thiếu dữ liệu")
    if summary.get("duplicate_excel_rows"):
        notes.append(f"bỏ {len(summary['duplicate_excel_rows'])} dòng trùng")
    return f" ({'; '.join(notes)})" if notes else ""
