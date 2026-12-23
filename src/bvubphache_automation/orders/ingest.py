"""Nạp file eHospital vào danh sách đơn của app (data/don-pha-che.sqlite3).

Chạy trong một luồng riêng, độc lập với lịch chạy (app đang tạm dừng vẫn đọc file có sẵn), chỉ đọc file trong
thư mục exports trên máy, không gửi gì đi đâu:
  - mỗi phút tìm file Yêu cầu pha / Đã pha mới trong exports và exports/da-gui/<ngày>/;
  - lần đầu (kho trống) hoặc khi có nhiều file dồn lại: chỉ đọc file mới nhất của mỗi ngày cho mỗi màn hình
    (mỗi lần xuất eHospital đều có đủ đơn trong ngày đến lúc đó), file cũ hơn ghi là "bỏ qua";
  - đọc data/import-history.jsonl (lịch sử gửi lên app web) để đánh dấu đơn nào đã gửi, gửi lên máy chủ nào.

Trường nào trống hay không đọc được thì ghi nhật ký dược sĩ (chỉ số dòng, tên cột, không ghi tên bệnh nhân
hay mã đơn) và log kỹ thuật (số dòng Excel từng trường).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..config import EhosExportSection, WorkerImportSection
from ..fileutils import content_fingerprint
from ..userlog import ERROR, OK, WARN, user_event
from ..worker import quantity_checks
from . import excel, view
from .store import OrderStore

log = logging.getLogger(__name__)

SENT_DIR_NAME = "da-gui"
SCAN_SECONDS = 60
SETTLE_SECONDS = 10  # file mới sửa chưa tới 10 giây thì chờ lượt sau (có thể eHospital đang ghi)
BACKFILL_THRESHOLD = 12  # nhiều file chưa đọc hơn số này thì chỉ đọc file mới nhất mỗi ngày
MAX_READ_ATTEMPTS = 3
SENT_STATUSES = ("xong", "trung")
FORMAT_NAMES = {"YEU_CAU_PHA": "Yêu cầu pha", "DA_PHA": "Đã pha"}


@dataclass
class Candidate:
    path: Path
    target: str
    target_name: str
    fmt: str
    mtime: float
    size: int


@dataclass
class ScanResult:
    files_read: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    new_lines: int = 0
    new_orders: int = 0
    sent_marked: int = 0


def worker_host(base_url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(base_url).netloc if base_url else ""


class OrderIngestor:
    def __init__(
        self,
        store: OrderStore,
        export_dir: Path,
        export_cfg: EhosExportSection,
        worker_cfg: WorkerImportSection,
        history_file: Path,
        now: Callable[[], datetime] = datetime.now,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.export_dir = export_dir
        self.export_cfg = export_cfg
        self.worker_cfg = worker_cfg
        self.history_file = history_file
        self._now = now
        self._clock = clock
        self._seen: dict[str, tuple[float, int]] = {}  # đường dẫn -> (mtime, size) đã xử lý
        self._attempts: Counter[str] = Counter()
        self._lock = threading.Lock()
        self.last_scan: datetime | None = None
        self.last_result: ScanResult | None = None
        self.last_error = ""

    # ------------------------------------------------------------------ tìm file
    def candidates(self) -> list[Candidate]:
        found: list[Candidate] = []
        if not self.export_dir.exists():
            return found
        for key, fmt in self.worker_cfg.formats:
            target = next((t for t in self.export_cfg.targets if t.key == key), None)
            if target is None:
                continue
            pattern = f"{target.file_prefix}_*{target.file_ext}"
            files = list(self.export_dir.glob(pattern))
            sent = self.export_dir / SENT_DIR_NAME
            if sent.exists():
                files += list(sent.glob(f"*/{pattern}"))
            for f in files:
                try:
                    st = f.stat()
                except OSError:
                    continue
                if f.is_file():
                    found.append(Candidate(f, key, target.name, fmt, st.st_mtime, st.st_size))
        found.sort(key=lambda c: c.mtime)
        return found

    # ------------------------------------------------------------------ một lượt
    def scan(self) -> ScanResult:
        """Đọc file mới và lịch sử gửi. Không ném lỗi ra ngoài (lỗi từng file ghi log)."""
        with self._lock:
            result = ScanResult()
            try:
                self._scan_files(result)
                result.sent_marked = self.sync_history()
                self.last_error = ""
            except Exception as exc:  # noqa: BLE001 - luồng nền không được chết
                log.exception("Lỗi khi nạp danh sách đơn")
                self.last_error = str(exc)
            self.last_scan = self._now()
            self.last_result = result
            return result

    def _mark_seen(self, c: Candidate) -> None:
        self._seen[str(c.path)] = (c.mtime, c.size)
        self.store.remember_path(str(c.path), c.mtime, c.size)

    def _scan_files(self, result: ScanResult) -> None:
        now_ts = self._clock()
        pending: list[tuple[Candidate, str]] = []
        for c in self.candidates():
            ident = str(c.path)
            if self._seen.get(ident) == (c.mtime, c.size):
                continue
            if self.store.seen_path(ident, c.mtime, c.size):
                self._seen[ident] = (c.mtime, c.size)
                continue
            if now_ts - c.mtime < SETTLE_SECONDS:
                continue
            try:
                fp = content_fingerprint(c.path)
            except OSError:
                continue
            if self.store.has_file(fp):
                self._mark_seen(c)
                continue
            pending.append((c, fp))
        if not pending:
            return

        # Trùng nội dung trong cùng lượt (vd. file vừa chuyển sang da-gui): chỉ giữ một.
        by_fp: dict[str, tuple[Candidate, str]] = {}
        for c, fp in pending:
            by_fp[fp] = (c, fp)
        pending = sorted(by_fp.values(), key=lambda x: x[0].mtime)

        if self.store.file_count() == 0 or len(pending) > BACKFILL_THRESHOLD:
            newest: dict[tuple[str, str], tuple[Candidate, str]] = {}
            for c, fp in pending:
                day = datetime.fromtimestamp(c.mtime).strftime("%Y-%m-%d")
                newest[(c.target, day)] = (c, fp)  # đã sắp theo giờ: cái sau là mới nhất
            keep = {id(v[0]) for v in newest.values()}
            for c, fp in pending:
                if id(c) not in keep:
                    self.store.add_file(
                        fp, c.path.name, "bo_qua", fmt=c.fmt, target=c.target, path=str(c.path),
                        file_time=_ts(c.mtime), note="có file mới hơn cùng ngày", now=self._now(),
                    )
                    self._mark_seen(c)
                    result.files_skipped += 1
            pending = [p for p in pending if id(p[0]) in keep]
            if result.files_skipped:
                log.info("Danh sách đơn: %d file cũ hơn cùng ngày được bỏ qua, đọc %d file mới nhất mỗi ngày",
                         result.files_skipped, len(pending))

        for c, fp in pending:
            self._ingest(c, fp, result)

    def _ingest(self, c: Candidate, fp: str, result: ScanResult) -> None:
        ident = str(c.path)
        started = time.monotonic()
        try:
            data = excel.read_export(c.path)
        except Exception as exc:  # noqa: BLE001 - file hỏng, đang ghi, bị chuyển chỗ...
            if not c.path.exists():
                return  # file vừa bị chuyển (vd. sang da-gui), lượt sau đọc ở chỗ mới
            self._attempts[ident] += 1
            log.warning("Danh sách đơn: không đọc được %s (lần %d): %s", c.path.name, self._attempts[ident], exc)
            if self._attempts[ident] >= MAX_READ_ATTEMPTS:
                self.store.add_file(
                    fp, c.path.name, "loi", fmt=c.fmt, target=c.target, path=ident, file_time=_ts(c.mtime),
                    note=str(exc)[:300], now=self._now(),
                )
                self._mark_seen(c)
                result.files_failed += 1
                user_event(
                    ERROR,
                    f"Danh sách đơn: không đọc được file {c.target_name} vừa xuất",
                    advice="File có thể bị hỏng khi xuất. Lần xuất sau app sẽ đọc file mới; nếu lặp lại thì báo người phụ trách app.",
                )
            return
        if data.format != c.fmt:
            note = f"file là loại {data.format}, màn hình {c.target_name} cấu hình {c.fmt}"
            log.warning("Danh sách đơn: %s: %s", c.path.name, note)
            self.store.add_file(fp, c.path.name, "loi", fmt=data.format, target=c.target, path=ident,
                                file_time=_ts(c.mtime), note=note, now=self._now())
            self._mark_seen(c)
            result.files_failed += 1
            return

        issues = {int(r["rawIndex"]): excel.row_issues(r) for r in data.rows}
        # Chỗ có thể sai số lượng (bản 0.7): gắn vào dòng còn giữ để trang Danh sách đơn hiện "⚠ Số lượng".
        for q in quantity_checks.find_issues(data.rows, data.duplicate_rows):
            text = view.quantity_issue_text(q.kind, q.raw_indexes, q.detail)
            for idx in q.raw_indexes:
                if idx in issues:
                    issues[idx].append(text)
        file_id = self.store.add_file(
            fp, c.path.name, "da_doc", fmt=data.format, target=c.target, path=ident, file_time=_ts(c.mtime),
            rows=len(data.rows), invalid_rows=len(data.invalid_rows), now=self._now(),
        )
        up = self.store.upsert_lines(file_id, data.rows, data.raw, issues, now=self._now())
        self.store.update_file_counts(file_id, up.new_lines)
        self._mark_seen(c)
        self._attempts.pop(ident, None)
        result.files_read += 1
        result.new_lines += up.new_lines
        result.new_orders += up.new_orders
        log.info(
            "Danh sách đơn: đọc %s (%s) %d dòng, %d dòng mới, %d đơn mới, %d dòng bỏ, %d dòng giữ theo Đã pha, %d dòng yêu cầu bỏ"
            " (không có trong Đã pha), %.2fs",
            c.path.name, c.fmt, len(data.rows), up.new_lines, up.new_orders, len(data.invalid_rows), up.kept_da_pha,
            up.removed_yc,
            time.monotonic() - started,
        )
        new_issues = {i: issues.get(i, []) for i in up.new_raw_indexes}
        self._report_issues(c, data, new_issues, up.new_orders)

    def _report_issues(self, c: Candidate, data: excel.ExcelFile, issues: dict[int, list[str]], new_orders: int) -> None:
        """Ghi log trường trống / không đọc được của dòng MỚI (file sau có lại dòng cũ thì không ghi lại).

        Nhật ký DS: số dòng theo từng loại; log kỹ thuật: số dòng Excel từng trường."""
        counter: Counter[str] = Counter()
        rows_by_issue: dict[str, list[int]] = {}
        for raw_index, items in issues.items():
            for item in items:
                counter[item] += 1
                rows_by_issue.setdefault(item, []).append(raw_index)
        for item, rows in rows_by_issue.items():
            log.warning("Danh sách đơn: %s: %s ở dòng Excel %s", c.path.name, item, _short_list(rows))
        invalid_rows = self._new_invalid(c, data)
        for bad in invalid_rows:
            log.warning("Danh sách đơn: %s: dòng Excel %s bị bỏ (%s), trang web cũng bỏ dòng này",
                        c.path.name, bad["rawIndex"], bad["reason"])
        if data.missing_columns:
            log.warning("Danh sách đơn: %s thiếu cột %s", c.path.name, ", ".join(data.missing_columns))
        if data.unused_columns:
            log.debug("Danh sách đơn: %s có cột trang web không dùng (vẫn lưu để xem): %s",
                      c.path.name, ", ".join(data.unused_columns))

        qty_spots = sum(1 for item in counter if item.startswith(view.QTY_PREFIX))
        parts = []
        if qty_spots:
            parts.append(f"{qty_spots} chỗ có thể sai số lượng khi gửi app web (hai dòng thuốc giống hệt nhau, "
                         "hoặc cùng mã thuốc khác liều)")
        parts += [f"{n} dòng {item}" for item, n in counter.most_common() if not item.startswith(view.QTY_PREFIX)]
        invalid = Counter(b["reason"] for b in invalid_rows)
        parts += [f"{n} dòng bị bỏ vì {reason.lower()}" for reason, n in invalid.most_common()]
        missing_key = f"{c.fmt}:" + ",".join(data.missing_columns)
        if data.missing_columns and self.store.get_meta("missing_columns_reported") != missing_key:
            parts.insert(0, "file thiếu cột " + ", ".join(data.missing_columns))
            self.store.set_meta("missing_columns_reported", missing_key)
        if parts:
            advice = ("Các trường này hiển thị trống trên trang Danh sách đơn pha chế. Bật \"Chỉ đơn cần xem lại\" "
                      "để thấy các đơn đó, rồi xem lại trên eHospital nếu cần.")
            if qty_spots:
                advice = ("Mở trang Danh sách đơn pha chế, bật \"Chỉ đơn cần xem lại\", đơn có nhãn ⚠ Số lượng là đơn "
                          "cần sửa trong eHospital rồi xuất lại. " + advice)
            user_event(WARN, f"Danh sách đơn, file {c.target_name} {_when(c.mtime)}: " + "; ".join(parts), advice=advice)
        elif new_orders:
            user_event(OK, f"Danh sách đơn: thêm {new_orders} đơn mới từ file {c.target_name} {_when(c.mtime)}")

    def _new_invalid(self, c: Candidate, data: excel.ExcelFile) -> list[dict]:
        """Dòng bị bỏ chưa báo lần nào (cùng nội dung dòng thì chỉ báo một lần)."""
        if not data.invalid_rows:
            return []
        import hashlib

        try:
            reported = set(json.loads(self.store.get_meta("invalid_reported", "[]")))
        except ValueError:
            reported = set()
        fresh = []
        for bad in data.invalid_rows:
            values = "|".join(v for _, v in data.raw.get(int(bad["rawIndex"]), []))
            sig = hashlib.sha256(f"{c.fmt}|{bad['reason']}|{values}".encode("utf-8")).hexdigest()[:16]
            if sig not in reported:
                reported.add(sig)
                fresh.append(bad)
        if fresh:
            self.store.set_meta("invalid_reported", json.dumps(sorted(reported)[-3000:]))
        return fresh

    # ------------------------------------------------------------------ lịch sử gửi lên app web
    def sync_history(self) -> int:
        """Đánh dấu đơn đã gửi theo data/import-history.jsonl. Trả về số dòng thuốc vừa đánh dấu."""
        if not self.history_file.exists():
            return 0
        try:
            lines = self.history_file.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            log.warning("Không đọc được %s: %s", self.history_file.name, exc)
            return 0
        done = int(self.store.get_meta("history_lines_applied", "0") or 0)
        if done > len(lines):  # file bị làm mới
            done = 0
        marked = 0
        for i in range(done, len(lines)):
            try:
                entry = json.loads(lines[i])
            except ValueError:
                continue
            if entry.get("status") not in SENT_STATUSES:
                continue
            file_name = str(entry.get("file") or "")
            when = str(entry.get("time") or "")
            worker = str(entry.get("worker") or "")
            job_id = entry.get("job_id")
            if not file_name:
                continue
            path = self._find_file(file_name)
            if path is not None and not self.store.files_named(file_name):
                self._ingest_path(path, entry.get("format") or "")
            self.store.mark_file_sent(file_name, entry["status"], str(job_id) if job_id else None, worker, when)
            if path is not None:
                try:
                    data = excel.read_export(path)
                    marked += self.store.mark_lines_sent(
                        ((r["sourceFormat"], r["rowKey"]) for r in data.rows), when, worker,
                        str(job_id) if job_id else None,
                    )
                except Exception as exc:  # noqa: BLE001
                    log.warning("Không đọc lại được %s để đánh dấu đã gửi: %s", file_name, exc)
            else:
                log.info("Lịch sử gửi có %s nhưng file không còn trên máy, chỉ đánh dấu ở danh sách file", file_name)
            if entry.get("new_ma_don"):
                self.store.mark_web_created(entry["new_ma_don"])
        self.store.set_meta("history_lines_applied", str(len(lines)))
        if marked:
            log.info("Danh sách đơn: đánh dấu %d dòng thuốc đã gửi lên app web", marked)
        return marked

    def _find_file(self, file_name: str) -> Path | None:
        direct = self.export_dir / file_name
        if direct.is_file():
            return direct
        sent = self.export_dir / SENT_DIR_NAME
        if sent.exists():
            for p in sorted(sent.glob(f"*/{file_name}"), reverse=True):
                if p.is_file():
                    return p
        return None

    def _ingest_path(self, path: Path, fmt: str) -> None:
        for c in self.candidates():
            if c.path == path:
                try:
                    fp = content_fingerprint(path)
                except OSError:
                    return
                if not self.store.has_file(fp):
                    self._ingest(c, fp, ScanResult())
                return


class OrderSync:
    """Luồng nền: nạp ngay khi mở app, sau đó mỗi phút; nút "Đọc file mới" gọi request()."""

    def __init__(self, ingestor: OrderIngestor, interval: float = SCAN_SECONDS):
        self.ingestor = ingestor
        self.interval = interval
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.busy = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="order-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(5)

    def request(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.busy = True
            try:
                self.ingestor.scan()
            finally:
                self.busy = False
            self._wake.wait(self.interval)
            self._wake.clear()


def _ts(mtime: float) -> str:
    return datetime.fromtimestamp(mtime).isoformat(timespec="seconds")


def _when(mtime: float) -> str:
    """Giờ xuất file cho dược sĩ, ví dụ "xuất lúc 08:00 18/12", để hai file khác ngày không trông như lặp."""
    return datetime.fromtimestamp(mtime).strftime("xuất lúc %H:%M %d/%m")


def _short_list(items: list[int], limit: int = 30) -> str:
    text = ", ".join(str(i) for i in items[:limit])
    return text + (f" ... (+{len(items) - limit})" if len(items) > limit else "")
