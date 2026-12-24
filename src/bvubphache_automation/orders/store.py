"""Kho lưu các đơn pha chế app đã đọc từ file eHospital: data/don-pha-che.sqlite3.

SQLite có sẵn trong Python (bản .exe cũng có), không cần cài gì thêm trên máy treo. File nằm trong thư mục
data cạnh .exe nên cài bản mới đè lên vẫn giữ. File này có thông tin bệnh nhân giống file Excel trong exports,
chỉ nằm trên máy treo, app không gửi nó đi đâu.

Mỗi dòng thuốc lưu một lần theo (loại file, khóa dòng của trang web). File sau có lại dòng đó thì chỉ cập nhật
lần cuối thấy. Mỗi file đã đọc ghi một dòng trong bảng files (theo dấu vân tay nội dung) để không đọc lại.

Quy tắc Yêu cầu / Đã pha (anh Huy 23/12): đơn Yêu cầu pha (1903) là hàng đợi; đơn Đã pha (1902) cập nhật chính đơn
yêu cầu cùng mã đơn (chưa có thì thành đơn mới). Vì vậy:
  - thông tin đơn (khoa, bệnh nhân, ngày y lệnh) lấy từ dòng Đã pha nếu có, không có mới lấy từ Yêu cầu pha;
  - nhập lại file Yêu cầu pha mà đơn đó đã có Đã pha thì không cập nhật, không thêm dòng (đếm vào kept_da_pha);
  - thuốc có trong Yêu cầu pha mà không có trong Đã pha của cùng đơn thì bỏ dòng Yêu cầu đó (Đã pha là chuẩn, đã
    online trên eHospital), đếm vào removed_yc.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)

DB_NAME = "don-pha-che.sqlite3"
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS seen_paths (path TEXT PRIMARY KEY, mtime REAL NOT NULL, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    file_time TEXT NOT NULL DEFAULT '',
    read_at TEXT NOT NULL,
    status TEXT NOT NULL,            -- da_doc | bo_qua (file cũ hơn cùng ngày) | loi
    rows INTEGER NOT NULL DEFAULT 0,
    new_lines INTEGER NOT NULL DEFAULT 0,
    invalid_rows INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    sent_at TEXT, sent_status TEXT, sent_job_id TEXT, sent_worker TEXT
);
CREATE INDEX IF NOT EXISTS files_name ON files(file_name);
CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY,
    format TEXT NOT NULL,
    row_key TEXT NOT NULL,
    order_key TEXT NOT NULL,
    ma_don TEXT NOT NULL DEFAULT '',
    ma_bn TEXT NOT NULL DEFAULT '',
    ten_bn TEXT NOT NULL DEFAULT '',
    khoa TEXT NOT NULL DEFAULT '',
    ngay_y_lenh TEXT NOT NULL DEFAULT '',
    ngay_y_lenh_text TEXT NOT NULL DEFAULT '',
    ngay_pha TEXT NOT NULL DEFAULT '',
    ma_thuoc TEXT NOT NULL DEFAULT '',
    ten_thuoc TEXT NOT NULL DEFAULT '',
    ten_thuoc_goc TEXT NOT NULL DEFAULT '',
    hoat_chat_goc TEXT NOT NULL DEFAULT '',
    don_vi TEXT NOT NULL DEFAULT '',
    lieu_dung REAL,
    so_lo TEXT NOT NULL DEFAULT '',
    han_dung TEXT NOT NULL DEFAULT '',
    row_json TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    issues_json TEXT NOT NULL DEFAULT '[]',
    first_file_id INTEGER, last_file_id INTEGER,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    seen_count INTEGER NOT NULL DEFAULT 1,
    sent_at TEXT, sent_worker TEXT, sent_job_id TEXT,
    web_created INTEGER NOT NULL DEFAULT 0,
    printed_at TEXT,
    UNIQUE(format, row_key)
);
CREATE INDEX IF NOT EXISTS lines_order ON lines(order_key);
CREATE INDEX IF NOT EXISTS lines_day ON lines(ngay_y_lenh);
CREATE INDEX IF NOT EXISTS lines_khoa ON lines(khoa);
CREATE INDEX IF NOT EXISTS lines_drug ON lines(ma_thuoc, ten_thuoc);
-- Kết quả tra trên app web (bản 0.7.3): mỗi mã đơn một dòng, lần tra sau ghi đè.
CREATE TABLE IF NOT EXISTS web_status (
    ma_don TEXT PRIMARY KEY,
    found INTEGER NOT NULL,
    trang_thai TEXT NOT NULL DEFAULT '',
    so_thuoc INTEGER,
    so_lan_in INTEGER NOT NULL DEFAULT 0,
    thoi_gian_in TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL,
    worker TEXT NOT NULL DEFAULT ''
);
-- In nhãn (bản 0.8). STT pha chế và dịch vụ/BHYT do khoa dược nhập trong app, mỗi mã đơn một dòng.
CREATE TABLE IF NOT EXISTS label_input (
    ma_don TEXT PRIMARY KEY,
    stt TEXT NOT NULL DEFAULT '',
    dich_vu INTEGER,                 -- 1 dịch vụ, 0 BHYT, NULL chưa chọn
    updated_at TEXT NOT NULL
);
-- Cách web chia nhãn / ghép dung môi cho đơn nhiều thuốc kèm dung môi (bản 0.9.3). Mỗi mã đơn một dòng.
CREATE TABLE IF NOT EXISTS web_labels (
    ma_don TEXT PRIMARY KEY,
    labels_json TEXT NOT NULL,       -- danh sách nhãn worker trả ([] = worker chưa có / chưa ghép)
    checked_at TEXT NOT NULL
);
-- Sổ in nhãn của app: chống in lại một đơn, ghi đơn bị chặn / cần in tay. Mỗi mã đơn một dòng.
CREATE TABLE IF NOT EXISTS label_jobs (
    ma_don TEXT PRIMARY KEY,
    state TEXT NOT NULL,             -- printed | blocked | manual | web_printed | failed | preview
    reason TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    labels INTEGER NOT NULL DEFAULT 0,
    printed_at TEXT,
    reported_at TEXT,                -- đã báo worker "đã in" lúc nào (NULL = chưa báo được)
    alerted_at TEXT,                 -- đã nhờ worker báo Telegram lúc nào (đơn bị chặn)
    attempts INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


def order_key(row: dict[str, Any]) -> str:
    """Khóa đơn: mã đơn; dòng không có mã đơn thì gom theo mã BN + ngày y lệnh (như trang web)."""
    ma_don = str(row.get("MaDon") or "").strip()
    if ma_don:
        return ma_don
    return f"BN:{row.get('MaBN') or ''}|{row.get('NgayYLenh') or ''}"


@dataclass
class OrderSummary:
    order_key: str
    ma_don: str
    ma_bn: str
    ten_bn: str
    khoa: str
    ngay_y_lenh: str
    ngay_y_lenh_text: str
    lines: int
    yc_lines: int
    dp_lines: int
    sent_lines: int
    sent_worker: str
    unknown_worker: int
    web_created: bool
    printed_lines: int
    issue_lines: int
    first_seen: str
    last_seen: str
    qty_lines: int = 0  # dòng có chỗ có thể sai số lượng (bản 0.7)
    # Tra trên app web (bản 0.7.3). web_found None = chưa tra.
    web_found: bool | None = None
    web_trang_thai: str = ""
    web_so_lan_in: int = 0
    web_checked_at: str = ""
    web_worker: str = ""


@dataclass
class LineRecord:
    id: int
    format: str
    row_key: str
    order_key: str
    ma_don: str
    ten_thuoc: str
    ten_thuoc_goc: str
    hoat_chat_goc: str
    ma_thuoc: str
    don_vi: str
    lieu_dung: float | None
    so_lo: str
    han_dung: str
    ngay_pha: str
    raw: list[tuple[str, str]]
    issues: list[str]
    first_seen: str
    last_seen: str
    seen_count: int
    sent_at: str | None
    sent_worker: str | None
    sent_job_id: str | None
    web_created: bool
    printed_at: str | None
    file_name: str = ""


@dataclass
class DrugSummary:
    key: str
    ma_thuoc: str
    ten_thuoc: str
    hoat_chat: str
    don_vi: str
    orders: int
    lines: int
    yc_total: float
    dp_total: float
    lots: int
    khoa_count: int
    first_day: str
    last_day: str
    names: list[str] = field(default_factory=list)


@dataclass
class UpsertResult:
    new_lines: int = 0
    updated_lines: int = 0
    new_orders: int = 0
    kept_da_pha: int = 0  # dòng Yêu cầu pha bỏ qua vì đơn đã có Đã pha
    removed_yc: int = 0  # dòng Yêu cầu pha đã bỏ vì thuốc không có trong Đã pha của đơn
    new_raw_indexes: list[int] = field(default_factory=list)  # số dòng Excel của dòng thuốc mới thêm


def _drug_key(r: Any) -> str:
    """Khóa thuốc giống _drug_key_sql: mã thuốc, không có thì tên thuốc viết hoa."""
    return f"M:{r['ma_thuoc']}" if r["ma_thuoc"] else f"T:{str(r['ten_thuoc'] or '').upper()}"


def _drug_key_sql() -> str:
    return "CASE WHEN ma_thuoc <> '' THEN 'M:' || ma_thuoc ELSE 'T:' || UPPER(ten_thuoc) END"


class OrderStore:
    """Kho SQLite dùng chung cho luồng đọc file và màn hình. Mọi lệnh đi qua một khóa."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.revision = 0  # tăng mỗi lần dữ liệu đổi, màn hình so để biết cần vẽ lại
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._conn = self._open()
        except sqlite3.DatabaseError as exc:
            broken = path.with_name(f"{path.stem}.hong-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}")
            log.error("File %s hỏng (%s), đổi tên thành %s và tạo file mới", path.name, exc, broken.name)
            path.replace(broken)
            self._conn = self._open()

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.commit()
        conn.execute("SELECT COUNT(*) FROM lines").fetchone()  # kiểm tra file đọc được
        return conn

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    # ------------------------------------------------------------------ files
    def seen_path(self, path: str, mtime: float, size: int) -> bool:
        """File ở đúng chỗ này, cùng giờ sửa và cỡ, đã xét rồi (khỏi băm lại sau khi mở lại app)."""
        with self._lock:
            row = self._conn.execute("SELECT mtime, size FROM seen_paths WHERE path = ?", (path,)).fetchone()
        return row is not None and abs(row[0] - mtime) < 0.001 and row[1] == size

    def remember_path(self, path: str, mtime: float, size: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO seen_paths(path, mtime, size) VALUES (?, ?, ?)"
                " ON CONFLICT(path) DO UPDATE SET mtime = excluded.mtime, size = excluded.size",
                (path, mtime, size),
            )

    def has_file(self, fingerprint: str) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM files WHERE fingerprint = ?", (fingerprint,)).fetchone() is not None

    def file_count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])

    def add_file(
        self,
        fingerprint: str,
        file_name: str,
        status: str,
        *,
        fmt: str = "",
        target: str = "",
        path: str = "",
        file_time: str = "",
        rows: int = 0,
        new_lines: int = 0,
        invalid_rows: int = 0,
        note: str = "",
        now: datetime | None = None,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT OR REPLACE INTO files(fingerprint, file_name, format, target, path, file_time, read_at, status, rows,"
                " new_lines, invalid_rows, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    fingerprint, file_name, fmt, target, path, file_time,
                    (now or datetime.now()).isoformat(timespec="seconds"), status, rows, new_lines, invalid_rows, note,
                ),
            )
            self.revision += 1
            return int(cur.lastrowid)

    def update_file_counts(self, file_id: int, new_lines: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE files SET new_lines = ? WHERE id = ?", (new_lines, file_id))

    def files_named(self, file_name: str) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute("SELECT * FROM files WHERE file_name = ? ORDER BY id", (file_name,)).fetchall()

    def mark_file_sent(self, file_name: str, status: str, job_id: str | None, worker: str, when: str) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE files SET sent_at = ?, sent_status = ?, sent_job_id = ?, sent_worker = ? WHERE file_name = ?",
                (when, status, job_id, worker, file_name),
            )
            self.revision += 1
            return cur.rowcount

    # ------------------------------------------------------------------ lines
    def upsert_lines(
        self,
        file_id: int,
        rows: Iterable[dict[str, Any]],
        raw: dict[int, list[tuple[str, str]]],
        issues: dict[int, list[str]],
        now: datetime | None = None,
    ) -> UpsertResult:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        result = UpsertResult()
        with self._lock, self._conn:
            known_orders = {
                r[0] for r in self._conn.execute("SELECT DISTINCT order_key FROM lines").fetchall()
            }
            da_pha_orders = {
                r[0] for r in self._conn.execute("SELECT DISTINCT order_key FROM lines WHERE format = 'DA_PHA'")
            }
            new_orders: set[str] = set()
            for row in rows:
                raw_values = raw.get(int(row.get("rawIndex") or 0), [])
                values = _line_values(row, raw_values)
                okey = order_key(row)
                if row["sourceFormat"] == "YEU_CAU_PHA" and okey in da_pha_orders and not okey.startswith("BN:"):
                    result.kept_da_pha += 1  # đơn đã pha: Yêu cầu pha không cập nhật đơn nữa
                    continue
                params = {
                    **values,
                    "order_key": okey,
                    "row_json": json.dumps(row, ensure_ascii=False),
                    "raw_json": json.dumps(raw_values, ensure_ascii=False),
                    "issues_json": json.dumps(issues.get(int(row.get("rawIndex") or 0), []), ensure_ascii=False),
                    "file_id": file_id,
                    "stamp": stamp,
                }
                existing = self._conn.execute(
                    "SELECT id FROM lines WHERE format = ? AND row_key = ?", (row["sourceFormat"], row["rowKey"])
                ).fetchone()
                if existing is None:
                    self._conn.execute(
                        "INSERT INTO lines(format, row_key, order_key, ma_don, ma_bn, ten_bn, khoa, ngay_y_lenh,"
                        " ngay_y_lenh_text, ngay_pha, ma_thuoc, ten_thuoc, ten_thuoc_goc, hoat_chat_goc, don_vi, lieu_dung,"
                        " so_lo, han_dung, row_json, raw_json, issues_json, first_file_id, last_file_id, first_seen,"
                        " last_seen) VALUES (:format, :row_key, :order_key, :ma_don, :ma_bn, :ten_bn, :khoa, :ngay_y_lenh,"
                        " :ngay_y_lenh_text, :ngay_pha, :ma_thuoc, :ten_thuoc, :ten_thuoc_goc, :hoat_chat_goc, :don_vi,"
                        " :lieu_dung, :so_lo, :han_dung, :row_json, :raw_json, :issues_json, :file_id, :file_id, :stamp,"
                        " :stamp)",
                        params,
                    )
                    result.new_lines += 1
                    result.new_raw_indexes.append(int(row.get("rawIndex") or 0))
                    if okey not in known_orders:
                        new_orders.add(okey)
                else:
                    self._conn.execute(
                        "UPDATE lines SET ma_bn = :ma_bn, ten_bn = :ten_bn, khoa = :khoa, ngay_y_lenh_text = :ngay_y_lenh_text,"
                        " ten_thuoc_goc = :ten_thuoc_goc, hoat_chat_goc = :hoat_chat_goc, han_dung = :han_dung,"
                        " row_json = :row_json, raw_json = :raw_json, issues_json = :issues_json,"
                        " last_file_id = :file_id, last_seen = :stamp, seen_count = seen_count + 1 WHERE id = :id",
                        {**params, "id": existing["id"]},
                    )
                    result.updated_lines += 1
            result.new_orders = len(new_orders)
            result.removed_yc = self._drop_request_lines_missing_from_da_pha()
            self.revision += 1
        return result

    def _drop_request_lines_missing_from_da_pha(self) -> int:
        """Bỏ dòng Yêu cầu pha của đơn đã có Đã pha mà thuốc (mã thuốc, không có mã thì tên) không có trong Đã pha.
        Gọi trong cùng giao dịch với upsert_lines."""
        key = _drug_key_sql()
        cur = self._conn.execute(
            f"DELETE FROM lines WHERE format = 'YEU_CAU_PHA' AND order_key NOT LIKE 'BN:%'"
            f" AND order_key IN (SELECT order_key FROM lines WHERE format = 'DA_PHA')"
            f" AND NOT EXISTS (SELECT 1 FROM lines AS d WHERE d.format = 'DA_PHA' AND d.order_key = lines.order_key"
            f" AND {key.replace('ma_thuoc', 'd.ma_thuoc').replace('ten_thuoc', 'd.ten_thuoc')}"
            f" = {key.replace('ma_thuoc', 'lines.ma_thuoc').replace('ten_thuoc', 'lines.ten_thuoc')})"
        )
        return int(cur.rowcount or 0)

    def mark_lines_sent(self, keys: Iterable[tuple[str, str]], when: str, worker: str, job_id: str | None) -> int:
        """Đánh dấu dòng (loại file, khóa dòng) đã gửi lên app web. Giữ lần gửi đầu tiên."""
        count = 0
        with self._lock, self._conn:
            for fmt, row_key in keys:
                cur = self._conn.execute(
                    "UPDATE lines SET sent_at = ?, sent_worker = ?, sent_job_id = ? "
                    "WHERE format = ? AND row_key = ? AND sent_at IS NULL",
                    (when, worker, job_id, fmt, row_key),
                )
                count += cur.rowcount
            self.revision += 1
        return count

    def mark_web_created(self, ma_don_list: Iterable[str]) -> int:
        count = 0
        with self._lock, self._conn:
            for ma_don in ma_don_list:
                cur = self._conn.execute("UPDATE lines SET web_created = 1 WHERE ma_don = ?", (str(ma_don),))
                count += cur.rowcount
            self.revision += 1
        return count

    # ------------------------------------------------------------------ tra trên app web
    def ma_don_recent(self, days: int) -> list[str]:
        """Mã đơn của `days` ngày y lệnh gần nhất (bỏ dòng không có mã đơn), mới trước."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ma_don, MAX(ngay_y_lenh) AS d FROM lines WHERE ma_don <> '' AND ngay_y_lenh IN"
                " (SELECT DISTINCT ngay_y_lenh FROM lines WHERE ngay_y_lenh <> '' ORDER BY ngay_y_lenh DESC LIMIT ?)"
                " GROUP BY ma_don ORDER BY d DESC, ma_don DESC",
                (max(1, days),),
            ).fetchall()
        return [r["ma_don"] for r in rows]

    def save_web_status(
        self, found: dict[str, dict], missing: Iterable[str], worker: str, now: datetime | None = None
    ) -> tuple[int, int]:
        """Ghi kết quả tra. Trả về (số đơn có, số đơn chưa có)."""
        at = (now or datetime.now()).isoformat(timespec="seconds")
        missing = [m for m in missing if m not in found]
        with self._lock, self._conn:
            for ma_don, info in found.items():
                self._conn.execute(
                    "INSERT OR REPLACE INTO web_status(ma_don, found, trang_thai, so_thuoc, so_lan_in, thoi_gian_in,"
                    " checked_at, worker) VALUES (?, 1, ?, ?, ?, ?, ?, ?)",
                    (
                        str(ma_don), str(info.get("trangThai") or ""), _int_or_none(info.get("soThuoc")),
                        _int_or_none(info.get("soLanInNhan")) or 0, str(info.get("thoiGianIn") or ""), at, worker,
                    ),
                )
            for ma_don in missing:
                self._conn.execute(
                    "INSERT OR REPLACE INTO web_status(ma_don, found, checked_at, worker) VALUES (?, 0, ?, ?)",
                    (str(ma_don), at, worker),
                )
            self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('web_checked_at', ?)", (at,))
            self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('web_worker', ?)", (worker,))
            self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('web_error', '')")
            self.revision += 1
        return len(found), len(missing)

    def note_web_error(self, text: str, now: datetime | None = None) -> None:
        at = (now or datetime.now()).isoformat(timespec="seconds")
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('web_error', ?)", (f"{at}|{text}",))
            self.revision += 1

    def web_status(self, ma_dons: Iterable[str]) -> dict[str, sqlite3.Row]:
        codes = [m for m in dict.fromkeys(ma_dons) if m]
        out: dict[str, sqlite3.Row] = {}
        with self._lock:
            for start in range(0, len(codes), 500):
                chunk = codes[start : start + 500]
                marks = ",".join("?" * len(chunk))
                for r in self._conn.execute(f"SELECT * FROM web_status WHERE ma_don IN ({marks})", chunk):
                    out[r["ma_don"]] = r
        return out

    # ------------------------------------------------------------------ in nhãn (bản 0.8)
    def set_label_input(self, ma_don: str, stt: str, dich_vu: bool | None, now: datetime | None = None) -> None:
        at = (now or datetime.now()).isoformat(timespec="seconds")
        dv = None if dich_vu is None else int(bool(dich_vu))
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO label_input(ma_don, stt, dich_vu, updated_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(ma_don) DO UPDATE SET stt = excluded.stt, dich_vu = excluded.dich_vu,"
                " updated_at = excluded.updated_at",
                (str(ma_don), str(stt or "").strip(), dv, at),
            )
            self.revision += 1

    def label_inputs(self, ma_dons: Iterable[str]) -> dict[str, tuple[str, bool | None]]:
        codes = [m for m in dict.fromkeys(ma_dons) if m]
        out: dict[str, tuple[str, bool | None]] = {}
        with self._lock:
            for start in range(0, len(codes), 500):
                chunk = codes[start : start + 500]
                marks = ",".join("?" * len(chunk))
                for r in self._conn.execute(f"SELECT * FROM label_input WHERE ma_don IN ({marks})", chunk):
                    out[r["ma_don"]] = (r["stt"], None if r["dich_vu"] is None else bool(r["dich_vu"]))
        return out

    def save_web_labels(self, ma_don: str, labels: list[Any], now: datetime | None = None) -> None:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO web_labels(ma_don, labels_json, checked_at) VALUES (?, ?, ?)"
                " ON CONFLICT(ma_don) DO UPDATE SET labels_json = excluded.labels_json, checked_at = excluded.checked_at",
                (str(ma_don), json.dumps(labels, ensure_ascii=False), stamp),
            )
            self.revision += 1

    def web_labels(self, ma_don: str) -> tuple[list[Any], str] | None:
        """(danh sách nhãn worker trả, lúc tra) hoặc None nếu chưa tra."""
        with self._lock:
            row = self._conn.execute(
                "SELECT labels_json, checked_at FROM web_labels WHERE ma_don = ?", (str(ma_don),)
            ).fetchone()
        if row is None:
            return None
        try:
            labels = json.loads(row["labels_json"] or "[]")
        except ValueError:
            labels = []
        return (labels if isinstance(labels, list) else []), row["checked_at"]

    def label_jobs(self, ma_dons: Iterable[str]) -> dict[str, sqlite3.Row]:
        codes = [m for m in dict.fromkeys(ma_dons) if m]
        out: dict[str, sqlite3.Row] = {}
        with self._lock:
            for start in range(0, len(codes), 500):
                chunk = codes[start : start + 500]
                marks = ",".join("?" * len(chunk))
                for r in self._conn.execute(f"SELECT * FROM label_jobs WHERE ma_don IN ({marks})", chunk):
                    out[r["ma_don"]] = r
        return out

    def label_job(self, ma_don: str) -> sqlite3.Row | None:
        return self.label_jobs([ma_don]).get(ma_don)

    def set_label_job(self, ma_don: str, state: str, now: datetime | None = None, **fields: Any) -> None:
        """Ghi trạng thái in nhãn của một đơn. fields: reason, detail, labels, printed_at, reported_at, alerted_at,
        attempts (số) hoặc add_attempt=True."""
        at = (now or datetime.now()).isoformat(timespec="seconds")
        allowed = ("reason", "detail", "labels", "printed_at", "reported_at", "alerted_at", "attempts")
        add_attempt = bool(fields.pop("add_attempt", False))
        unknown = set(fields) - set(allowed)
        if unknown:
            raise ValueError(f"không có cột {sorted(unknown)}")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO label_jobs(ma_don, state, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(ma_don) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
                (str(ma_don), state, at),
            )
            for key, value in fields.items():
                self._conn.execute(f"UPDATE label_jobs SET {key} = ? WHERE ma_don = ?", (value, str(ma_don)))
            if add_attempt:
                self._conn.execute("UPDATE label_jobs SET attempts = attempts + 1 WHERE ma_don = ?", (str(ma_don),))
            if state == "printed" and fields.get("printed_at"):
                self._conn.execute(
                    "UPDATE lines SET printed_at = ? WHERE ma_don = ? AND printed_at IS NULL",
                    (fields["printed_at"], str(ma_don)),
                )
            self.revision += 1

    def clear_label_job(self, ma_don: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM label_jobs WHERE ma_don = ?", (str(ma_don),))
            self.revision += 1

    def unreported_prints(self) -> list[sqlite3.Row]:
        """Đơn app đã in mà chưa báo được worker (để báo lại)."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM label_jobs WHERE state = 'printed' AND reported_at IS NULL ORDER BY printed_at"
            ).fetchall()

    def label_orders(self, day: str) -> list[dict[str, Any]]:
        """Các đơn có mã đơn của một ngày (ngày y lệnh hoặc ngày pha), để in nhãn: [{ma_don, order_key, khoa,
        ten_bn, ma_bn, ngay_y_lenh_text, dp_lines, first_seen}], mới trước. Thông tin đơn lấy từ dòng Đã pha nếu có."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ma_don, MAX(order_key) AS order_key, COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(khoa, '') END), MAX(NULLIF(khoa, ''))) AS khoa,"
                " COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(ten_bn, '') END), MAX(NULLIF(ten_bn, ''))) AS ten_bn, COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(ma_bn, '') END), MAX(NULLIF(ma_bn, ''))) AS ma_bn,"
                " COALESCE(MIN(CASE WHEN format = 'DA_PHA' THEN NULLIF(ngay_y_lenh_text, '') END), MIN(NULLIF(ngay_y_lenh_text, ''))) AS ngay_y_lenh_text,"
                " SUM(format = 'DA_PHA') AS dp_lines, MIN(first_seen) AS first_seen FROM lines"
                " WHERE ma_don <> '' AND (ngay_y_lenh = ? OR ngay_pha = ?)"
                " GROUP BY ma_don ORDER BY first_seen DESC, ma_don DESC",
                (day, day),
            ).fetchall()
        return [dict(r) for r in rows]

    def label_lines(self, ma_don: str) -> list[Any]:
        """Các dòng thuốc của một đơn, dạng printing.label_rules.LabelLine.

        Đã pha bị sửa giữa hai lần xuất (lỗi tìm ra 23/12, anh Huy đồng ý sửa 24/12): kho giữ mỗi dòng theo khóa có
        liều và số lô, nên sửa liều hoặc lô ở eHospital thì file sau có dòng mới mà dòng cũ vẫn nằm trong kho.
        Đã pha là chuẩn nhất, nên lấy theo file Đã pha mới nhất có đơn này:
          - dòng Đã pha có trong file mới nhất: dùng;
          - dòng cũ mà thuốc đó (cùng mã thuốc) có trong file mới nhất: đã bị thay (sửa liều, đổi lô), bỏ;
          - dòng cũ mà thuốc đó không có trong file mới nhất: không biết thuốc bị rút hay Đã pha của đơn đến làm hai
            lần, nên giữ lại và đánh dấu stale; dựng nhãn sẽ để DS in tay (nghi ngờ thì không in).
        Áp dụng lúc đọc, nên dữ liệu cũ đã nằm trong kho cũng được tính đúng, không cần sửa kho."""
        from ..printing.label_rules import LabelLine

        with self._lock:
            rows = self._conn.execute(
                "SELECT l.*, COALESCE(f.file_time, '') AS f_time, COALESCE(l.last_file_id, 0) AS f_id"
                " FROM lines AS l LEFT JOIN files AS f ON f.id = l.last_file_id"
                " WHERE l.ma_don = ? ORDER BY l.format DESC, l.id",
                (str(ma_don),),
            ).fetchall()
        dp = [r for r in rows if r["format"] == "DA_PHA"]
        latest = max(((r["f_time"], r["f_id"]) for r in dp), default=None)
        current = [r for r in dp if (r["f_time"], r["f_id"]) == latest]
        current_drugs = {_drug_key(r) for r in current}
        stale_ids = set()
        skip_ids = set()
        for r in dp:
            if (r["f_time"], r["f_id"]) == latest:
                continue
            if _drug_key(r) in current_drugs:
                skip_ids.add(r["id"])  # đã bị dòng mới của cùng thuốc thay
            else:
                stale_ids.add(r["id"])
        out = []
        for r in rows:
            if r["id"] in skip_ids:
                continue
            try:
                row = json.loads(r["row_json"] or "{}")
            except ValueError:
                row = {}
            out.append(
                LabelLine(
                    format=r["format"], ma_don=r["ma_don"], khoa=r["khoa"], ten_bn=r["ten_bn"], ma_bn=r["ma_bn"],
                    ngay_sinh=str(row.get("NgaySinh") or ""), ma_thuoc=r["ma_thuoc"], ten_thuoc=r["ten_thuoc"],
                    hoat_chat=str(row.get("HoatChat") or ""), ham_luong=str(row.get("HamLuong") or ""),
                    don_vi=r["don_vi"], so_luong=r["lieu_dung"], so_lo=r["so_lo"], han_dung=r["han_dung"],
                    ngay_pha=r["ngay_pha"], stale=r["id"] in stale_ids,
                )
            )
        return out

    # ------------------------------------------------------------------ đọc cho màn hình
    def stats(self) -> dict[str, int]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS lines, COUNT(DISTINCT order_key) AS orders FROM lines"
            ).fetchone()
            files = self._conn.execute("SELECT COUNT(*) FROM files WHERE status = 'da_doc'").fetchone()[0]
        return {"lines": int(row["lines"]), "orders": int(row["orders"]), "files": int(files)}

    def days(self) -> list[tuple[str, int]]:
        """Các ngày y lệnh có đơn, mới nhất trước: [(YYYY-MM-DD, số đơn)]."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ngay_y_lenh, COUNT(DISTINCT order_key) FROM lines GROUP BY ngay_y_lenh ORDER BY ngay_y_lenh DESC"
            ).fetchall()
        return [(r[0], int(r[1])) for r in rows]

    def khoa_names(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute("SELECT DISTINCT khoa FROM lines ORDER BY khoa").fetchall()
        return [r[0] for r in rows]

    @staticmethod
    def _filters(day: str | None, khoa: str | None, search: str | None) -> tuple[str, list[Any]]:
        where, params = [], []
        if day is not None:
            where.append("ngay_y_lenh = ?")
            params.append(day)
        if khoa is not None:
            where.append("khoa = ?")
            params.append(khoa)
        if search:
            like = f"%{search.strip()}%"
            where.append(
                "(ma_don LIKE ? OR ma_bn LIKE ? OR ten_bn LIKE ? OR ten_thuoc LIKE ? OR ten_thuoc_goc LIKE ?"
                " OR hoat_chat_goc LIKE ? OR ma_thuoc LIKE ?)"
            )
            params += [like] * 7
        return (" WHERE " + " AND ".join(where)) if where else "", params

    def orders(
        self, day: str | None = None, khoa: str | None = None, search: str | None = None, limit: int = 2000
    ) -> list[OrderSummary]:
        where, params = self._filters(day, khoa, search)
        sql = (
            "SELECT order_key, MAX(ma_don) AS ma_don, COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(ma_bn, '') END), MAX(NULLIF(ma_bn, ''))) AS ma_bn, COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(ten_bn, '') END), MAX(NULLIF(ten_bn, ''))) AS ten_bn,"
            " COALESCE(MAX(CASE WHEN format = 'DA_PHA' THEN NULLIF(khoa, '') END), MAX(NULLIF(khoa, ''))) AS khoa, COALESCE(MIN(CASE WHEN format = 'DA_PHA' THEN NULLIF(ngay_y_lenh, '') END), MIN(NULLIF(ngay_y_lenh, ''))) AS ngay_y_lenh,"
            " COALESCE(MIN(CASE WHEN format = 'DA_PHA' THEN NULLIF(ngay_y_lenh_text, '') END), MIN(NULLIF(ngay_y_lenh_text, ''))) AS ngay_y_lenh_text,"
            " COUNT(*) AS n, SUM(format = 'YEU_CAU_PHA') AS yc, SUM(format = 'DA_PHA') AS dp,"
            " SUM(sent_at IS NOT NULL) AS sent, MAX(sent_worker) AS worker,"
            " SUM(sent_at IS NOT NULL AND COALESCE(sent_worker, '') = '') AS unknown_worker,"
            " MAX(web_created) AS web_created, SUM(printed_at IS NOT NULL) AS printed,"
            " SUM(issues_json <> '[]' AND issues_json NOT LIKE '%\"Số lượng:%') AS issues,"
            " SUM(issues_json LIKE '%\"Số lượng:%') AS qty, MIN(first_seen) AS first_seen, MAX(last_seen) AS last_seen"
            f" FROM lines{where} GROUP BY order_key"
            " ORDER BY ngay_y_lenh DESC, ngay_y_lenh_text DESC, ma_don DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, [*params, limit]).fetchall()
        web = self.web_status(r["ma_don"] for r in rows if r["ma_don"])
        return [
            OrderSummary(
                order_key=r["order_key"], ma_don=r["ma_don"] or "", ma_bn=r["ma_bn"] or "", ten_bn=r["ten_bn"] or "",
                khoa=r["khoa"] or "", ngay_y_lenh=r["ngay_y_lenh"] or "", ngay_y_lenh_text=r["ngay_y_lenh_text"] or "",
                lines=int(r["n"]), yc_lines=int(r["yc"] or 0), dp_lines=int(r["dp"] or 0),
                sent_lines=int(r["sent"] or 0), sent_worker=r["worker"] or "", unknown_worker=int(r["unknown_worker"] or 0),
                web_created=bool(r["web_created"]), printed_lines=int(r["printed"] or 0),
                issue_lines=int(r["issues"] or 0), first_seen=r["first_seen"] or "", last_seen=r["last_seen"] or "",
                qty_lines=int(r["qty"] or 0),
                **_web_fields(web.get(r["ma_don"] or "")),
            )
            for r in rows
        ]

    def lines_for(self, order_keys: Iterable[str]) -> dict[str, list[LineRecord]]:
        keys = list(order_keys)
        out: dict[str, list[LineRecord]] = {k: [] for k in keys}
        if not keys:
            return out
        with self._lock:
            for start in range(0, len(keys), 500):
                chunk = keys[start : start + 500]
                marks = ",".join("?" * len(chunk))
                rows = self._conn.execute(
                    "SELECT l.*, f.file_name FROM lines l LEFT JOIN files f ON f.id = l.last_file_id"
                    f" WHERE l.order_key IN ({marks}) ORDER BY l.format DESC, l.ten_thuoc, l.so_lo, l.id",
                    chunk,
                ).fetchall()
                for r in rows:
                    out[r["order_key"]].append(_line_record(r))
        return out

    def drugs(self, day: str | None = None, khoa: str | None = None, search: str | None = None) -> list[DrugSummary]:
        where, params = self._filters(day, khoa, search)
        key = _drug_key_sql()
        sql = (
            f"SELECT {key} AS k, MAX(ma_thuoc) AS ma_thuoc, COUNT(*) AS n, COUNT(DISTINCT order_key) AS orders,"
            " SUM(CASE WHEN format = 'YEU_CAU_PHA' THEN COALESCE(lieu_dung, 0) ELSE 0 END) AS yc,"
            " SUM(CASE WHEN format = 'DA_PHA' THEN COALESCE(lieu_dung, 0) ELSE 0 END) AS dp,"
            " COUNT(DISTINCT NULLIF(so_lo, '')) AS lots, COUNT(DISTINCT NULLIF(khoa, '')) AS khoa_count,"
            " MIN(NULLIF(ngay_y_lenh, '')) AS first_day, MAX(ngay_y_lenh) AS last_day"
            f" FROM lines{where} GROUP BY k"
        )
        with self._lock:
            groups = self._conn.execute(sql, params).fetchall()
            names_rows = self._conn.execute(
                f"SELECT {key} AS k, ten_thuoc, hoat_chat_goc, don_vi, ten_thuoc_goc, COUNT(*) AS c"
                f" FROM lines{where} GROUP BY k, ten_thuoc, hoat_chat_goc, don_vi, ten_thuoc_goc ORDER BY c DESC",
                params,
            ).fetchall()
        best: dict[str, dict[str, str]] = {}
        names: dict[str, list[str]] = {}
        for r in names_rows:
            b = best.setdefault(r["k"], {"ten": r["ten_thuoc"], "hc": r["hoat_chat_goc"], "dv": r["don_vi"]})
            if not b["hc"] and r["hoat_chat_goc"]:
                b["hc"] = r["hoat_chat_goc"]
            lst = names.setdefault(r["k"], [])
            if r["ten_thuoc_goc"] and r["ten_thuoc_goc"] not in lst:
                lst.append(r["ten_thuoc_goc"])
        out = []
        for g in groups:
            b = best.get(g["k"], {"ten": "", "hc": "", "dv": ""})
            out.append(
                DrugSummary(
                    key=g["k"], ma_thuoc=g["ma_thuoc"] or "", ten_thuoc=b["ten"] or "", hoat_chat=b["hc"] or "",
                    don_vi=b["dv"] or "", orders=int(g["orders"]), lines=int(g["n"]), yc_total=float(g["yc"] or 0),
                    dp_total=float(g["dp"] or 0), lots=int(g["lots"] or 0), khoa_count=int(g["khoa_count"] or 0),
                    first_day=g["first_day"] or "", last_day=g["last_day"] or "", names=names.get(g["k"], []),
                )
            )
        out.sort(key=lambda d: (d.ten_thuoc.casefold(), d.ma_thuoc))
        return out

    def drug_detail(self, key: str, day: str | None = None, khoa: str | None = None) -> dict[str, Any]:
        """Chi tiết một thuốc: các lô (file Đã pha) và số đơn theo khoa."""
        where, params = self._filters(day, khoa, None)
        cond = f"{_drug_key_sql()} = ?"
        where = f"{where} AND {cond}" if where else f" WHERE {cond}"
        params = [*params, key]
        with self._lock:
            lots = self._conn.execute(
                f"SELECT so_lo, MAX(han_dung) AS han_dung, COUNT(DISTINCT order_key) AS orders, SUM(COALESCE(lieu_dung,0)) AS sl"
                f" FROM lines{where} AND format = 'DA_PHA' AND so_lo <> '' GROUP BY so_lo ORDER BY so_lo",
                params,
            ).fetchall()
            khoa_rows = self._conn.execute(
                f"SELECT khoa, COUNT(DISTINCT order_key) AS orders FROM lines{where} GROUP BY khoa ORDER BY orders DESC",
                params,
            ).fetchall()
        return {
            "lots": [(r["so_lo"], r["han_dung"] or "", int(r["orders"]), float(r["sl"] or 0)) for r in lots],
            "khoa": [(r["khoa"], int(r["orders"])) for r in khoa_rows],
        }


def _line_values(row: dict[str, Any], raw_values: list[tuple[str, str]]) -> dict[str, Any]:
    raw_map: dict[str, str] = {}
    for header, value in raw_values:
        raw_map.setdefault(header.casefold(), value)

    def raw_get(*names: str) -> str:
        for name in names:
            for header, value in raw_map.items():
                if name.casefold() in header:
                    return value
        return ""

    hoat_chat_goc = raw_get("Tên hoạt chất")
    if not hoat_chat_goc:
        hoat_chat_goc = " - ".join(p for p in (row.get("HoatChat") or "", row.get("HamLuong") or "") if p)
    return {
        "format": row["sourceFormat"],
        "row_key": row["rowKey"],
        "ma_don": str(row.get("MaDon") or ""),
        "ma_bn": str(row.get("MaBN") or ""),
        "ten_bn": str(row.get("TenBenhNhan") or ""),
        "khoa": str(row.get("Khoa") or ""),
        "ngay_y_lenh": _iso_day(row.get("NgayYLenh")),
        "ngay_y_lenh_text": raw_get("Ngày y lệnh"),
        "ngay_pha": str(row.get("NgayPha") or ""),
        "ma_thuoc": str(row.get("MaThuoc") or ""),
        "ten_thuoc": " ".join(str(row.get("TenThuoc") or "").split()),
        "ten_thuoc_goc": raw_get("Tên thuốc"),
        "hoat_chat_goc": hoat_chat_goc,
        "don_vi": str(row.get("DonVi") or ""),
        "lieu_dung": row.get("LieuDung"),
        "so_lo": str(row.get("SoLo") or ""),
        "han_dung": str(row.get("HanDung") or ""),
    }


_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _iso_day(value) -> str:
    """Chỉ giữ ngày dạng YYYY-MM-DD; ngày đọc không được để trống (chữ gốc vẫn có ở ngay_y_lenh_text)."""
    text = str(value or "")[:10]
    return text if _ISO_DAY.fullmatch(text) else ""


def _line_record(r: sqlite3.Row) -> LineRecord:
    return LineRecord(
        id=r["id"], format=r["format"], row_key=r["row_key"], order_key=r["order_key"], ma_don=r["ma_don"],
        ten_thuoc=r["ten_thuoc"], ten_thuoc_goc=r["ten_thuoc_goc"], hoat_chat_goc=r["hoat_chat_goc"],
        ma_thuoc=r["ma_thuoc"], don_vi=r["don_vi"], lieu_dung=r["lieu_dung"], so_lo=r["so_lo"], han_dung=r["han_dung"],
        ngay_pha=r["ngay_pha"], raw=[tuple(x) for x in json.loads(r["raw_json"] or "[]")],
        issues=list(json.loads(r["issues_json"] or "[]")), first_seen=r["first_seen"], last_seen=r["last_seen"],
        seen_count=int(r["seen_count"]), sent_at=r["sent_at"], sent_worker=r["sent_worker"], sent_job_id=r["sent_job_id"],
        web_created=bool(r["web_created"]), printed_at=r["printed_at"], file_name=r["file_name"] or "",
    )


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _web_fields(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return {}
    return {
        "web_found": bool(row["found"]),
        "web_trang_thai": row["trang_thai"] or "",
        "web_so_lan_in": int(row["so_lan_in"] or 0),
        "web_checked_at": row["checked_at"] or "",
        "web_worker": row["worker"] or "",
    }
