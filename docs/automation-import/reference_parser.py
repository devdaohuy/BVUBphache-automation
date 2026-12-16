"""Bản Python THAM CHIẾU của cách trang Nhập liệu Excel (FE) đọc file eHospital.

Mục đích: kiểm đặc tả trong README.md là đủ và đúng. Chạy
    python3 docs/automation-import/reference_parser.py --check
để đọc hai file giả trong vectors/ bằng openpyxl và so từng dòng, rowKey, contentHash, lô với JSON do code FE sinh ra.
App tự động (ehos_rows.py) có thể chép các hàm ở đây; mọi chỗ khác FE đều phải theo FE (FE là chuẩn).

Chỉ dùng thư viện chuẩn + openpyxl. Không in dữ liệu bệnh nhân khi chạy --check (chỉ báo vị trí lệch).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

# ------------------------------------------------------------------ hằng số giống FE

TITLE_YEU_CAU_PHA = "BÁO CÁO DANH SÁCH BỆNH NHÂN YÊU CẦU PHA THUỐC"  # E6 phải BẰNG (sau trim)
TITLE_DA_PHA = "BÁO CÁO DANH SÁCH THUỐC ĐÃ THỰC HIỆN PHA"  # E6 CHỨA chuỗi này
HEADER_ROW = 12  # dòng tiêu đề (đếm từ 1)
START_ROW = 13  # dòng dữ liệu đầu tiên
LAST_ROW = 2000  # FE chỉ quét A1:AD2000
LAST_COL = 30  # A..AD
STOP_COL = 3  # cột C: gặp ô chứa "Tổng cộng" thì dừng
STOP_TEXT = "Tổng cộng"
LOT_SIZE = 50

# (khóa, các tiêu đề, kiểu). Tiêu đề so bằng "ô tiêu đề viết thường CHỨA tiêu đề viết thường".
_COMMON = [
    ("NgayYLenh", ("Ngày y lệnh",), "date"),
    ("MaDon", ("Mã đơn thuốc", "Mã đơn"), "text"),
    ("BacSi", ("Bác sĩ kê đơn",), "text"),
    ("Khoa", ("Khoa",), "text"),
    ("HoTen", ("Tên bệnh nhân", "Họ tên"), "text"),
    ("MaBN", ("Mã bệnh nhân", "Mã BN"), "text"),
    ("DoiTuongBHYT", ("Đối tương BHYT",), "text"),
    ("NgaySinh", ("Năm sinh", "Ngày sinh"), "text"),
    ("GioiTinh", ("Giới tính",), "text"),
    ("MaThuoc", ("Mã dược", "Mã thuốc"), "text"),
    ("TenThuoc", ("Tên thuốc",), "text"),
    ("HoatChat", ("Tên hoạt chất", "Tên hoạt chất - hàm lượng"), "text"),
    ("DonViTinh", ("Đơn vị tính", "ĐVT"), "text"),
]
COLUMNS = {
    "YEU_CAU_PHA": _COMMON + [("SoLuong", ("Số lượng",), "number")],
    "DA_PHA": _COMMON + [
        ("SoLo", ("Số lô", "Số LO"), "text"),
        ("HanDung", ("Hạn dùng",), "date"),
        ("SoLuong", ("Số lượng",), "number"),
        ("NgayPha", ("Ngày pha thuốc",), "date"),
    ],
}

# ------------------------------------------------------------------ ngữ nghĩa JavaScript

# String.prototype.trim của JS (khác str.strip của Python ở \x1c-\x1f, \x85, ﻿).
_JS_SPACE = "\t\n\v\f\r                  　﻿"


def js_trim(text: str) -> str:
    return text.strip(_JS_SPACE)


def js_num_str(x: float | int) -> str:
    """String(number) của JS: 2 -> "2", 1.5 -> "1.5", 40.10 -> "40.1", 1e-7 -> "1e-7"."""
    x = float(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    _, digits, exp = Decimal(repr(abs(x))).as_tuple()
    ds = "".join(map(str, digits)).rstrip("0") or "0"
    exp += len(digits) - len(ds)
    k, n = len(ds), exp + len(ds)
    if k <= n <= 21:
        return sign + ds + "0" * (n - k)
    if 0 < n <= 21:
        return sign + ds[:n] + "." + ds[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + ds
    e = n - 1
    mant = ds if k == 1 else ds[0] + "." + ds[1:]
    return f"{sign}{mant}e{'+' if e > 0 else '-'}{abs(e)}"


def js_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return js_num_str(value)
    return str(value)


_JS_DEC = re.compile(r"^[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")


def js_number(value: Any) -> float:
    """Number(value) của JS (chỉ các kiểu gặp trong file Excel)."""
    if value is None:
        return 0.0  # Number(null) = 0 (FE không gọi với undefined)
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = js_trim(str(value))
    if text == "":
        return 0.0
    if _JS_DEC.match(text):
        return float(text)
    if re.fullmatch(r"[+-]?Infinity", text):
        return math.inf if not text.startswith("-") else -math.inf
    for prefix, base in (("0x", 16), ("0o", 8), ("0b", 2)):
        if text.lower().startswith(prefix):
            try:
                return float(int(text[2:], base))
            except ValueError:
                return math.nan
    return math.nan


def js_truthy(value: Any) -> bool:
    if value is None or value is False or value == "":
        return False
    if isinstance(value, (int, float)) and (value == 0 or math.isnan(value)):
        return False
    return True


def js_or(*values: Any) -> Any:
    """a || b || ... của JS."""
    for value in values[:-1]:
        if js_truthy(value):
            return value
    return values[-1]


# ------------------------------------------------------------------ đọc ô như SheetJS

_EXCEL_EPOCH = datetime(1899, 12, 30)


def cell_value(value: Any) -> Any:
    """SheetJS (FE) đọc ô ngày thành SỐ serial; openpyxl trả datetime nên đổi ngược lại thành serial."""
    if isinstance(value, datetime):
        return (value - _EXCEL_EPOCH) / timedelta(days=1)
    if isinstance(value, date):
        return float((value - _EXCEL_EPOCH.date()).days)
    if isinstance(value, time):
        return (value.hour * 3600 + value.minute * 60 + value.second + value.microsecond / 1e6) / 86400
    return value


def header_text(value: Any) -> str:
    """(cell.v || cell.w || '').toString() của FE."""
    return js_string(value) if js_truthy(value) else ""


# ------------------------------------------------------------------ chuẩn hóa (importExcel.utils.js)


def to_iso_date(value: Any) -> str:
    if value is None or value == "":
        return ""
    num = js_number(value)
    if math.isfinite(num) and num > 60:
        # new Date(Date.UTC(1899,11,30) + num*86400000).toISOString().slice(0,10); Date cắt phần lẻ ms về 0.
        ms = math.trunc(-2209161600000.0 + num * 86400000.0)
        return (datetime(1970, 1, 1) + timedelta(milliseconds=ms)).strftime("%Y-%m-%d")
    text = js_trim(js_string(value))
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return text
    m = re.fullmatch(r"([0-9]{1,2})[/-]([0-9]{1,2})[/-]([0-9]{2,4})", text)
    if m:
        d, mo, y = m.groups()
        y = f"20{y}" if len(y) == 2 else y.rjust(4, "0")
        return f"{y}-{mo.rjust(2, '0')}-{d.rjust(2, '0')}"
    return text


def parse_number(value: Any) -> float | None:
    """parseNumber của formats.js: Number(String(v ?? '').replace(',', '.')); ô rỗng ra 0."""
    num = js_number(js_string(value).replace(",", ".", 1))
    return num if math.isfinite(num) else None


def parse_by_type(value: Any, kind: str) -> Any:
    if kind == "date":
        return to_iso_date(value)
    if kind == "number":
        return parse_number(value)
    return "" if value is None else value


def safe_text(value: Any) -> str:
    return "" if value is None else js_trim(js_string(value))


def parse_lieu_dung(value: Any) -> float | None:
    if value is None or value == "":
        return None
    num = js_number(js_string(value).replace(",", ".", 1))
    return num if math.isfinite(num) else None


_PAREN = re.compile(r"\(([^()]*)\)")


def _legacy_drug_name(value: str) -> str:
    text = js_trim(value)
    text = re.sub(r"\s*(\([^()]*\)\s*)+$", "", text)
    return js_trim(re.sub(r"\s+", " ", text))


def normalize_drug_name(name: Any, don_vi: str, hoat_chat: Any) -> str:
    if name is None:
        return ""
    raw = js_string(name)
    value = js_trim(raw)
    if js_trim(don_vi or "").lower() in ("chai", "túi"):
        return raw  # giữ nguyên, KHÔNG trim
    hc_text = js_trim(js_string(hoat_chat) if js_truthy(hoat_chat) else "")
    if not hc_text:
        return _legacy_drug_name(value)
    anchor = js_trim(hc_text.split("-", 1)[0])
    if not anchor:
        return _legacy_drug_name(value)
    groups = [js_trim(g) for g in _PAREN.findall(value)]
    groups = [g for g in groups if g]
    extracted = value
    if groups:
        without_anchor = next((g for g in groups if anchor.lower() not in g.lower()), None)
        with_digit = next((g for g in groups if re.search(r"[0-9]", g)), None)
        if without_anchor:
            extracted = without_anchor
        elif with_digit:
            extracted = with_digit
        else:
            extracted = js_trim(_PAREN.sub(" ", value)) or value
    normalized = js_trim(re.sub(r"\s+", " ", extracted.replace(";", " ")))
    return normalized or _legacy_drug_name(value)


def split_hoat_chat(value: Any) -> tuple[str, str]:
    if not isinstance(value, str) or not value:
        return "", ""
    if "-" not in value:
        return js_trim(value), ""
    head, tail = value.split("-", 1)
    return js_trim(head), js_trim(tail)


def normalize_row(src: dict[str, Any], raw_index: int, fmt: str) -> dict[str, Any]:
    don_vi = safe_text(js_or(src.get("DonViTinh"), src.get("DonVi")))
    hoat_chat_raw = src.get("HoatChat")
    hc, hl = split_hoat_chat(hoat_chat_raw if js_truthy(hoat_chat_raw) else None)
    row = {
        "rowKey": "",
        "sourceFormat": fmt,
        "rawIndex": raw_index,
        "MaDon": safe_text(js_or(src.get("MaDon"), None)),
        "MaBN": safe_text(js_or(src.get("MaBN"), None)),
        "TenBenhNhan": safe_text(js_or(src.get("HoTen"), None)),
        "DoiTuongBHYT": safe_text(js_or(src.get("DoiTuongBHYT"), None)),
        "Khoa": safe_text(js_or(src.get("Khoa"), None)),
        "NgayYLenh": to_iso_date(src.get("NgayYLenh")),
        "NgayPha": to_iso_date(src.get("NgayPha")) if fmt == "DA_PHA" else "",
        "DichVu": None,
        "TenThuoc": normalize_drug_name(src.get("TenThuoc"), don_vi, hoat_chat_raw),
        "LieuDung": parse_lieu_dung(src.get("SoLuong")),
        "DonVi": don_vi,
        "MaThuoc": safe_text(js_or(src.get("MaThuoc"), None)),
        "BacSi": safe_text(js_or(src.get("BacSi"), None)),
        "NgaySinh": safe_text(js_or(src.get("NgaySinh"), None)),
        "TrangThai": "Đợi",
        "HoatChat": hc,
        "HamLuong": hl,
        "DuongDung": "IV",
        "GioiTinh": safe_text(js_or(src.get("GioiTinh"), None)),
    }
    if fmt == "DA_PHA":
        so_lo = src.get("SoLo")
        row["SoLo"] = "" if so_lo is None else re.sub(r"\s+", " ", js_trim(js_string(so_lo)))
        row["HanDung"] = to_iso_date(src.get("HanDung"))
    return row


def validate(row: dict[str, Any]) -> str | None:
    if not row["TenThuoc"]:
        return "Thiếu tên thuốc"
    if row["LieuDung"] is None:
        return "Liều dùng không hợp lệ"
    if not row["MaDon"] and not row["MaBN"]:
        return "Thiếu MaDon hoặc MaBN"
    if not row["NgayPha"] and not row["NgayYLenh"]:
        return "Thiếu ngày pha / ngày y lệnh"
    return None


def build_row_key(row: dict[str, Any]) -> str:
    thuoc = js_trim(row["TenThuoc"] or "").upper()
    lieu = js_num_str(row["LieuDung"]) if row["LieuDung"] is not None else ""
    don_vi = js_trim(row["DonVi"] or "").upper()
    ngay_pha, ngay_lenh = to_iso_date(row["NgayPha"]), to_iso_date(row["NgayYLenh"])
    fmt = js_trim(row["sourceFormat"] or "").upper()
    if row["MaDon"]:
        parts = [fmt, row["MaDon"], thuoc, lieu, don_vi, ngay_pha or ngay_lenh]
        if fmt == "DA_PHA" and row.get("SoLo"):
            parts.append(js_trim(str(row["SoLo"])).upper())
        return "|".join(parts)
    return "|".join([fmt, row["MaBN"] or "", ngay_lenh or "", thuoc, lieu, don_vi])


# ------------------------------------------------------------------ đọc file, gói gửi worker


def read_grid(path: Path) -> dict[tuple[int, int], Any]:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb.worksheets[0]
        grid: dict[tuple[int, int], Any] = {}
        for r, row in enumerate(ws.iter_rows(min_row=1, max_row=LAST_ROW, max_col=LAST_COL, values_only=True), start=1):
            for c, value in enumerate(row, start=1):
                if value is not None:
                    grid[(r, c)] = cell_value(value)
        return grid
    finally:
        wb.close()


def detect_format(grid: dict[tuple[int, int], Any]) -> str:
    title = js_trim(header_text(grid.get((6, 5))))
    if title == TITLE_YEU_CAU_PHA:
        return "YEU_CAU_PHA"
    if TITLE_DA_PHA in title:
        return "DA_PHA"
    return "UNKNOWN"


def parse_file(path: Path) -> dict[str, Any]:
    grid = read_grid(path)
    fmt = detect_format(grid)
    if fmt == "UNKNOWN":
        raise ValueError("Không nhận diện được loại file (ô E6)")
    columns = COLUMNS[fmt]
    header_map: dict[str, int] = {}
    for c in range(1, LAST_COL + 1):
        text = js_trim(header_text(grid.get((HEADER_ROW, c)))).lower()
        if not text:
            continue
        for key, headers, _ in columns:
            if any(h.lower() in text for h in headers):
                header_map[key] = c  # cột sau ghi đè cột trước, như FE
    # Khác FE ở chỗ an toàn hơn: FE không báo lỗi, chỉ ra toàn dòng thiếu dữ liệu. App tự động nên dừng và báo.
    missing = [key for key in ("MaDon", "TenThuoc", "DonViTinh", "SoLuong") if key not in header_map]
    if missing:
        raise ValueError(f"Dòng {HEADER_ROW} không có cột {missing}: file không đúng mẫu trang Nhập liệu Excel đọc")
    raw_rows = []
    for r in range(START_ROW, LAST_ROW + 1):
        if STOP_TEXT in header_text(grid.get((r, STOP_COL))):
            break
        src: dict[str, Any] = {}
        has_data = False
        for key, _, kind in columns:
            if key not in header_map:
                continue
            value = grid.get((r, header_map[key]))
            src[key] = parse_by_type(value, kind)
            if value not in (None, ""):
                has_data = True
        if has_data:
            raw_rows.append((r, src))

    unique: dict[str, dict[str, Any]] = {}
    invalid, duplicates = [], []
    for r, src in raw_rows:
        row = normalize_row(src, r, fmt)
        reason = validate(row)
        if reason:
            invalid.append({"rawIndex": r, "reason": reason})
            continue
        row["rowKey"] = build_row_key(row)
        if row["rowKey"] in unique:
            duplicates.append({"rawIndex": r, "rowKey": row["rowKey"]})
        else:
            unique[row["rowKey"]] = row
    return {"format": fmt, "headerMap": header_map, "rawCount": len(raw_rows), "rows": list(unique.values()),
            "invalidRows": invalid, "duplicateRows": duplicates}


def json_compact(value: Any) -> str:
    """JSON.stringify của JS cho dữ liệu ở đây: không khoảng trắng, giữ nguyên tiếng Việt, số nguyên không có .0."""
    def fix(v: Any) -> Any:
        if isinstance(v, float) and v.is_integer() and abs(v) < 2**53:
            return int(v)
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fix(x) for x in v]
        return v
    return json.dumps(fix(value), ensure_ascii=False, separators=(",", ":"))


def content_hash(rows: list[dict[str, Any]], fmt: str) -> str:
    keys = sorted((row["rowKey"] for row in rows), key=lambda k: k.encode("utf-16-be"))  # sort() mặc định của JS
    return hashlib.sha256(json_compact([fmt, keys]).encode("utf-8")).hexdigest()


def build_lots(rows: list[dict[str, Any]], lot_size: int = LOT_SIZE) -> list[list[dict[str, Any]]]:
    orders: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        orders.setdefault(row["MaDon"] or row["rowKey"], []).append(row)
    lots, current = [], []
    for order_rows in orders.values():
        if current and len(current) + len(order_rows) > lot_size:
            lots.append(current)
            current = []
        current.extend(order_rows)
    if current:
        lots.append(current)
    return lots


def build_body(path: Path, file_name: str | None = None) -> dict[str, Any]:
    parsed = parse_file(path)
    rows = parsed["rows"]
    return {
        "meta": {"fileName": file_name or path.name, "format": parsed["format"], "totalRows": len(rows),
                 "contentHash": content_hash(rows, parsed["format"])},
        "lots": [json_compact(lot) for lot in build_lots(rows)],
    }


# ------------------------------------------------------------------ đối chiếu với vector FE


def _check(slug: str) -> list[str]:
    folder = Path(__file__).parent / "vectors"
    vector = json.loads((folder / f"{slug}.json").read_text(encoding="utf-8"))
    parsed = parse_file(folder / f"{slug}.xlsx")
    errors = []
    if parsed["format"] != vector["format"]:
        errors.append("format")
    if parsed["rawCount"] != vector["parse"]["rawRowCount"]:
        errors.append(f"số dòng đọc {parsed['rawCount']} != {vector['parse']['rawRowCount']}")
    if parsed["invalidRows"] != vector["invalidRows"]:
        errors.append("invalidRows")
    if parsed["duplicateRows"] != vector["duplicateRows"]:
        errors.append("duplicateRows")
    expected = vector["rows"]
    if len(parsed["rows"]) != len(expected):
        errors.append(f"số dòng gửi {len(parsed['rows'])} != {len(expected)}")
    for mine, theirs in zip(parsed["rows"], expected):
        mine = json.loads(json_compact(mine))
        for key in sorted(set(mine) | set(theirs)):
            if mine.get(key) != theirs.get(key):
                errors.append(f"dòng Excel {theirs.get('rawIndex')}: trường {key} lệch")
    body = build_body(folder / f"{slug}.xlsx", vector["fileName"])
    if body["meta"] != vector["requestBody"]["meta"]:
        errors.append("meta/contentHash lệch")
    if [json.loads(lot) for lot in body["lots"]] != [json.loads(lot) for lot in vector["requestBody"]["lots"]]:
        errors.append("lô lệch")
    if body["lots"] != vector["requestBody"]["lots"]:
        errors.append("chuỗi JSON của lô lệch (thứ tự khóa/định dạng số)")
    return errors


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        failed = False
        for slug in ("yeu-cau-pha", "da-pha"):
            errors = _check(slug)
            failed = failed or bool(errors)
            print(f"{slug}: {'KHỚP' if not errors else 'LỆCH'}")
            for error in errors:
                print("  -", error)
        sys.exit(1 if failed else 0)
    elif len(sys.argv) == 2:
        print(json.dumps(build_body(Path(sys.argv[1]))["meta"], ensure_ascii=False, indent=2))
    else:
        print("Dùng: reference_parser.py --check | reference_parser.py <file.xlsx>")
        sys.exit(2)
