"""Đọc một file xuất eHospital để lưu vào danh sách đơn của app.

Dùng đúng cách đọc của trang Nhập liệu Excel (worker/fe_parser.py) để ra các dòng đơn giống app web,
và đọc thêm MỌI cột có tiêu đề ở dòng 12 (kể cả cột trang web không dùng như "Người duyệt đơn")
để trang Danh sách đơn pha chế xem được đầy đủ như trong file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..worker import fe_parser

_EPOCH = datetime(1899, 12, 30)
_DATE_HEADER = re.compile(r"^(ngày|hạn dùng)", re.IGNORECASE)

# Trường cần thấy trên trang (khóa dòng đã chuẩn hóa -> tên cột trong file eHospital).
CHECK_FIELDS_COMMON = (
    ("MaDon", "Mã đơn thuốc"),
    ("TenBenhNhan", "Tên bệnh nhân"),
    ("MaBN", "Mã bệnh nhân"),
    ("Khoa", "Khoa"),
    ("NgayYLenh", "Ngày y lệnh"),
    ("MaThuoc", "Mã dược"),
    ("TenThuoc", "Tên thuốc"),
    ("HoatChat", "Tên hoạt chất - hàm lượng"),
    ("DonVi", "Đơn vị tính"),
)
CHECK_FIELDS_DA_PHA = (
    ("SoLo", "Số lô"),
    ("HanDung", "Hạn dùng"),
    ("NgayPha", "Ngày pha thuốc"),
)
DATE_FIELDS = ("NgayYLenh", "NgayPha", "HanDung")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class ExcelFile:
    format: str
    headers: list[str]  # tiêu đề cột theo thứ tự trong file
    rows: list[dict[str, Any]]  # dòng đã chuẩn hóa như trang web (có rawIndex, rowKey)
    raw: dict[int, list[tuple[str, str]]]  # số dòng Excel -> [(tên cột, giá trị hiển thị)]
    missing_columns: list[str] = field(default_factory=list)  # cột trang web cần mà file không có
    unused_columns: list[str] = field(default_factory=list)  # cột có trong file mà trang web không dùng
    invalid_rows: list[dict[str, Any]] = field(default_factory=list)  # {rawIndex, reason}
    duplicate_rows: list[dict[str, Any]] = field(default_factory=list)
    raw_count: int = 0


def display_value(value: Any, header: str) -> str:
    """Giá trị ô như người đọc thấy trong Excel: ngày dạng dd/mm/yyyy (kèm giờ nếu có), số không đuôi .0000001."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Có" if value else "Không"
    if isinstance(value, (int, float)):
        if _DATE_HEADER.match(header.strip()) and 1 < value < 2958466:
            moment = _EPOCH + timedelta(days=float(value))
            moment = (moment + timedelta(microseconds=500_000)).replace(microsecond=0)
            if moment.hour or moment.minute or moment.second:
                return moment.strftime("%d/%m/%Y %H:%M:%S")
            return moment.strftime("%d/%m/%Y")
        return fe_parser.js_num_str(value)
    return " ".join(str(value).split())


def read_export(path: Path) -> ExcelFile:
    """Đọc một file. Lỗi (file hỏng, không đúng mẫu) thì ném ValueError hoặc lỗi của openpyxl."""
    grid = fe_parser.read_grid(path)
    fmt = fe_parser.detect_format(grid)
    if fmt == "UNKNOWN":
        raise ValueError("không nhận ra loại báo cáo (ô E6 không phải tiêu đề Yêu cầu pha / Đã pha)")
    header_cols: list[tuple[int, str]] = []
    for c in range(1, fe_parser.LAST_COL + 1):
        text = fe_parser.js_trim(fe_parser.header_text(grid.get((fe_parser.HEADER_ROW, c))))
        if text:
            header_cols.append((c, " ".join(text.split())))
    raw: dict[int, list[tuple[str, str]]] = {}
    for r in range(fe_parser.START_ROW, fe_parser.LAST_ROW + 1):
        if fe_parser.STOP_TEXT in fe_parser.header_text(grid.get((r, fe_parser.STOP_COL))):
            break
        values = [(h, display_value(grid.get((r, c)), h)) for c, h in header_cols]
        if any(v for _, v in values):
            raw[r] = values

    parsed = fe_parser.parse_file(path)
    used_cols = set(parsed["headerMap"].values())
    missing = [
        headers[0] for key, headers, _ in fe_parser.COLUMNS[fmt] if key not in parsed["headerMap"]
    ]
    unused = [h for c, h in header_cols if c not in used_cols and h.upper() != "STT"]
    return ExcelFile(
        format=fmt,
        headers=[h for _, h in header_cols],
        rows=parsed["rows"],
        raw=raw,
        missing_columns=missing,
        unused_columns=unused,
        invalid_rows=parsed["invalidRows"],
        duplicate_rows=parsed["duplicateRows"],
        raw_count=parsed["rawCount"],
    )


def row_issues(row: dict[str, Any]) -> list[str]:
    """Trường còn trống hoặc không đọc được của một dòng (tên cột như trong file eHospital)."""
    fields = CHECK_FIELDS_COMMON + (CHECK_FIELDS_DA_PHA if row.get("sourceFormat") == "DA_PHA" else ())
    issues: list[str] = []
    for key, label in fields:
        value = row.get(key)
        text = "" if value is None else str(value).strip()
        if not text:
            if key == "HoatChat" and str(row.get("HamLuong") or "").strip():
                continue
            issues.append(f"thiếu {label}")
        elif key in DATE_FIELDS and not _ISO.match(text):
            issues.append(f"{label} không đọc được ngày")
    return issues
