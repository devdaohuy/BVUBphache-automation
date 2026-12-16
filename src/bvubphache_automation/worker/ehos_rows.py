"""Đọc file Excel eHospital thành các dòng gửi lên worker, giống trang Nhập liệu Excel.

Worker không tự đọc Excel: trang web đọc file, gửi các dòng kèm "rowKey" (khóa theo nội dung),
worker bỏ qua dòng có rowKey đã nhập. Muốn import tự động không tạo trùng với import tay thì
app phải đọc file và tạo rowKey GIỐNG HỆT trang web.

CHƯA ĐỐI CHIẾU HẾT: tên cột 1902 (Đã pha) đã khớp file mẫu cấu trúc anh gửi 16/12; 1903 chưa có mẫu.
Cách tạo rowKey là bản tạm, suy ra từ dữ liệu trên worker (xem row_key). Khi có mã nguồn trang web
và bộ dữ liệu mẫu đối chiếu thì sửa ở đây và đặt SPEC_VERIFIED = True. Trước đó app chỉ chạy thử
(đọc file, ghi log), không gửi lên worker.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

SPEC_VERIFIED = False

FORMATS = ("YEU_CAU_PHA", "DA_PHA")

# Các trường worker đọc (normalizeRow trong worker).
ROW_FIELDS = (
    "MaDon", "MaBN", "TenBenhNhan", "DoiTuongBHYT", "NgaySinh", "GioiTinh", "Khoa", "NgayYLenh", "NgayPha",
    "DichVu", "MaDuoc", "MaThuoc", "TenThuoc", "LieuDung", "DonVi", "SoLo", "HanDung", "BacSi", "HamLuong",
    "HoatChat", "TrangThai", "DuongDung",
)
REQUIRED_FIELDS = ("MaDon", "MaBN", "TenBenhNhan", "TenThuoc", "LieuDung", "DonVi")

# Tên cột trên file eHospital (viết thường, bỏ dấu) cho từng trường. BẢN TẠM, chờ đối chiếu.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "MaDon": ("ma don thuoc", "ma don", "ma phieu", "so phieu", "ma y lenh"),
    "MaBN": ("ma bn", "ma benh nhan", "ma nguoi benh"),
    "TenBenhNhan": ("ten benh nhan", "ho ten", "ho va ten", "ho ten benh nhan", "ten nguoi benh"),
    "DoiTuongBHYT": ("doi tuong bhyt", "doi tuong"),
    "NgaySinh": ("ngay sinh", "nam sinh"),
    "GioiTinh": ("gioi tinh", "gioi"),
    "Khoa": ("khoa", "khoa phong", "khoa chi dinh"),
    "NgayYLenh": ("ngay y lenh", "ngay chi dinh", "ngay ke"),
    "NgayPha": ("ngay pha thuoc", "ngay pha", "ngay thuc hien", "ngay thuc hien pha"),
    "DichVu": ("dich vu", "ten dich vu"),
    "MaDuoc": ("ma duoc",),
    "MaThuoc": ("ma thuoc",),
    "TenThuoc": ("ten thuoc", "ten biet duoc", "ten thuong mai"),
    "LieuDung": ("lieu dung", "lieu", "so luong xuat", "so luong", "sl"),
    "DonVi": ("don vi", "dvt", "don vi tinh"),
    "SoLo": ("so lo", "lo"),
    "HanDung": ("han dung", "han su dung", "hsd"),
    "BacSi": ("bac si ke don", "bac si", "bac si chi dinh", "nguoi chi dinh"),
    "HamLuong": ("ham luong", "nong do ham luong"),
    "HoatChat": ("ten hoat chat - ham luong", "hoat chat", "ten hoat chat"),
    "TrangThai": ("trang thai",),
    "DuongDung": ("duong dung",),
}

HEADER_SCAN_ROWS = 30


class ExcelReadError(Exception):
    """File không đọc được hoặc không đúng mẫu báo cáo eHospital."""


@dataclass
class ParsedFile:
    format: str
    file_name: str
    content_hash: str
    rows: list[dict[str, Any]]
    header_row: int  # số dòng (đếm từ 1) của dòng tiêu đề
    columns: dict[str, str]  # trường -> tên cột thật trên file
    unmapped_headers: list[str] = field(default_factory=list)
    skipped_rows: int = 0  # dòng trống hoặc thiếu trường bắt buộc

    @property
    def missing_required(self) -> list[str]:
        return [f for f in REQUIRED_FIELDS if f not in self.columns]

    def summary(self) -> dict[str, Any]:
        """Tóm tắt để ghi log khi chạy thử: chỉ tên cột và số đếm, không có dữ liệu bệnh nhân."""
        return {
            "format": self.format,
            "file": self.file_name,
            "rows": len(self.rows),
            "skipped_rows": self.skipped_rows,
            "header_row": self.header_row,
            "columns": self.columns,
            "unmapped_headers": self.unmapped_headers,
            "missing_required": self.missing_required,
        }


# ---------------------------------------------------------------- chuẩn hóa


def fold_text(value: Any) -> str:
    """Viết thường, bỏ dấu tiếng Việt, gộp khoảng trắng (giống normalizeVietnameseText của worker)."""
    text = unicodedata.normalize("NFD", str(value if value is not None else ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("đ", "d").replace("Đ", "D").lower()
    return re.sub(r"\s+", " ", text).strip()


def js_number(value: float | int) -> str:
    """In số giống String(number) của JavaScript: 1 -> "1", 0.5 -> "0.5"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if math.isfinite(value) and value == int(value) and abs(value) < 1e21:
        return str(int(value))
    return repr(value)


def cell_text(value: Any) -> str | None:
    """Giá trị ô thành chữ đã cắt khoảng trắng; None nếu trống."""
    if value is None:
        return None
    if isinstance(value, datetime):
        text = value.strftime("%Y-%m-%d %H:%M:%S") if (value.hour or value.minute or value.second) else value.strftime("%Y-%m-%d")
    elif isinstance(value, date):
        text = value.strftime("%Y-%m-%d")
    elif isinstance(value, float):
        text = js_number(value)
    else:
        text = str(value)
    text = text.strip()
    return text or None


def to_number(value: Any) -> float | int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    text = str(value).strip().replace(",", ".")
    try:
        num = float(text)
    except ValueError:
        return None
    return int(num) if num == int(num) else num


_DATE_PATTERNS = (
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})"), (1, 2, 3)),
    (re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})"), (3, 2, 1)),
)


def iso_day(value: Any) -> str | None:
    """Ngày dạng YYYY-MM-DD (từ ô ngày của Excel, "dd/mm/yyyy" hoặc "yyyy-mm-dd ...")."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = cell_text(value)
    if not text:
        return None
    for pattern, (yi, mi, di) in _DATE_PATTERNS:
        m = pattern.match(text)
        if m:
            y, mo, d = int(m.group(yi)), int(m.group(mi)), int(m.group(di))
            try:
                return date(y, mo, d).strftime("%Y-%m-%d")
            except ValueError:
                return None
    return None


# ---------------------------------------------------------------- đọc file


def sha256_bytes(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_sheet(path: Path) -> list[list[Any]]:
    """Đọc trang tính đầu tiên của file .xlsx thành danh sách dòng."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - thư viện có sẵn trong bản .exe
        raise ExcelReadError("thiếu thư viện openpyxl") from exc
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl ném nhiều loại lỗi
        raise ExcelReadError(f"không mở được file Excel ({exc})") from exc
    try:
        ws = wb.worksheets[0]
        return [list(row) for row in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def find_header(table: list[list[Any]]) -> tuple[int, dict[str, int], list[str]]:
    """Tìm dòng tiêu đề: dòng trong 30 dòng đầu nhận được nhiều trường bắt buộc nhất."""
    alias_to_field = {alias: f for f, aliases in HEADER_ALIASES.items() for alias in aliases}
    best: tuple[int, dict[str, int], list[str]] | None = None
    best_score = 0
    for index, row in enumerate(table[:HEADER_SCAN_ROWS]):
        mapping: dict[str, int] = {}
        unmapped: list[str] = []
        for col, value in enumerate(row):
            name = fold_text(value)
            if not name:
                continue
            field_name = alias_to_field.get(name)
            if field_name and field_name not in mapping:
                mapping[field_name] = col
            else:
                unmapped.append(str(value).strip())
        score = sum(1 for f in REQUIRED_FIELDS if f in mapping)
        if score > best_score:
            best, best_score = (index, mapping, unmapped), score
    if best is None or best_score < 3:
        raise ExcelReadError("không tìm thấy dòng tiêu đề (thiếu các cột Mã đơn, Tên thuốc, Liều...)")
    return best


def key_text(value: Any) -> str:
    """Chữ trong rowKey: viết HOA, giữ dấu, gộp khoảng trắng (thấy trên worker: "TAXOTERE 80MG/4ML", "LỌ")."""
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip().upper()


def row_key(fmt: str, row: dict[str, Any]) -> str | None:
    """Khóa chống trùng của một dòng. BẢN TẠM, chờ đối chiếu với trang web.

    Đã biết từ dữ liệu worker (16/12):
    - YEU_CAU_PHA|MaDon|TÊN THUỐC|liều|ĐƠN VỊ|ngày y lệnh
    - DA_PHA|MaDon|TÊN THUỐC|số lượng xuất|ĐƠN VỊ|ngày pha|số lô
    - TÊN THUỐC là cột Tên thuốc đã bỏ phần hoạt chất trong/ngoài ngoặc rồi viết hoa, ví dụ
      "X 20mg/2ml (Hoạt chất)" -> "X 20MG/2ML", "Hoạt chất (X 80mg/4ml)" -> "X 80MG/4ML", nhưng dịch
      truyền như "Natri clorid (Sodium Chloride ...)" giữ nguyên cả chuỗi. Quy tắc chính xác nằm ở
      trang web (và đã đổi theo thời gian), nên lấy thẳng cột Tên thuốc sẽ KHÔNG khớp và chưa bật gửi thật.
      Hướng làm: worker tự tính rowKey cho dòng app gửi lên.
    """
    day_field = "NgayPha" if fmt == "DA_PHA" else "NgayYLenh"
    ngay = iso_day(row.get(day_field)) or ""
    lieu = row.get("LieuDung")
    parts = [
        fmt,
        row.get("MaDon") or "",
        key_text(row.get("TenThuoc")),
        js_number(lieu) if lieu is not None else "",
        key_text(row.get("DonVi")),
        ngay,
    ]
    if fmt == "DA_PHA":
        parts.append(key_text(row.get("SoLo")))
    if not parts[1] or not parts[2]:
        return None
    return "|".join(parts)


def build_rows(fmt: str, table: list[list[Any]]) -> tuple[int, dict[str, int], list[str], list[dict[str, Any]], int]:
    header_index, mapping, unmapped = find_header(table)
    rows: list[dict[str, Any]] = []
    skipped = 0
    for raw in table[header_index + 1 :]:
        if not any(v not in (None, "") for v in raw):
            continue
        row: dict[str, Any] = {"sourceFormat": fmt}
        for field_name, col in mapping.items():
            value = raw[col] if col < len(raw) else None
            row[field_name] = to_number(value) if field_name == "LieuDung" else cell_text(value)
        if any(row.get(f) in (None, "") for f in REQUIRED_FIELDS):
            skipped += 1
            continue
        key = row_key(fmt, row)
        if not key:
            skipped += 1
            continue
        row["rowKey"] = key
        rows.append(row)
    return header_index, mapping, unmapped, rows, skipped


def parse_export(path: Path, fmt: str) -> ParsedFile:
    if fmt not in FORMATS:
        raise ExcelReadError(f"loại file không hỗ trợ: {fmt}")
    table = read_sheet(path)
    header_index, mapping, unmapped, rows, skipped = build_rows(fmt, table)
    header_cells = table[header_index]
    columns = {f: str(header_cells[c]).strip() for f, c in mapping.items()}
    return ParsedFile(
        format=fmt,
        file_name=path.name,
        content_hash=sha256_bytes(path),
        rows=rows,
        header_row=header_index + 1,
        columns=columns,
        unmapped_headers=unmapped,
        skipped_rows=skipped,
    )


# ---------------------------------------------------------------- gói gửi lên worker

MAX_LOT_CHARS = 1_000_000  # giới hạn của worker
MAX_LOTS = 400
MAX_ROWS = 5000


def split_lots(rows: Iterable[dict[str, Any]], lot_rows: int) -> list[str]:
    """Chia dòng thành các lô JSON, mỗi lô tối đa lot_rows dòng và dưới giới hạn ký tự của worker."""
    lots: list[str] = []
    current: list[dict[str, Any]] = []

    def flush() -> None:
        if current:
            lots.append(json.dumps(current, ensure_ascii=False, separators=(",", ":")))
            current.clear()

    for row in rows:
        current.append(row)
        if len(current) >= lot_rows or len(json.dumps(current, ensure_ascii=False)) > MAX_LOT_CHARS * 0.8:
            flush()
    flush()
    return lots


def build_payload(parsed: ParsedFile, lot_rows: int = 50) -> dict[str, Any]:
    if not parsed.rows:
        raise ExcelReadError("file không có dòng hợp lệ nào")
    if len(parsed.rows) > MAX_ROWS:
        raise ExcelReadError(f"file có {len(parsed.rows)} dòng, vượt giới hạn {MAX_ROWS} dòng của worker")
    lots = split_lots(parsed.rows, max(1, lot_rows))
    if len(lots) > MAX_LOTS:
        raise ExcelReadError(f"chia ra {len(lots)} lô, vượt giới hạn {MAX_LOTS}")
    return {
        "meta": {
            "format": parsed.format,
            "contentHash": parsed.content_hash,
            "totalRows": len(parsed.rows),
            "fileName": parsed.file_name,
        },
        "lots": lots,
    }
