"""Kiểm tra số lượng trong một file trước khi gửi lên app web.

Hai chỗ có thể làm sai số lượng trên app web (cách đọc giống trang Nhập liệu Excel, fe_parser.py):

1. Hai dòng giống hệt nhau trong cùng một đơn (cùng thuốc, cùng liều, cùng đơn vị, cùng ngày; file Đã pha
   thêm cùng số lô). Cách đọc của trang web coi dòng sau là dòng trùng và bỏ đi, nên nếu đơn thật sự cần
   hai dòng đó thì app web chỉ còn một.
2. Cùng một mã thuốc nhưng khác liều trong cùng một đơn (file Đã pha: cùng số lô). Mỗi liều thành một dòng
   riêng trên app web; nếu eHospital sửa liều giữa hai lần xuất thì app web còn cả dòng cũ lẫn dòng mới.
   File Đã pha chia hai số lô khác nhau với hai số lượng khác nhau là bình thường, không tính.

Module này không cần tkinter, không ghi mã đơn hay tên bệnh nhân ra log: kết quả chỉ để đếm và để hiện
trên màn hình của chính máy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .fe_parser import js_num_str

SAME_LINES = "dong_giong_het"
DIFFERENT_DOSE = "cung_ma_khac_lieu"

KIND_TEXT = {
    SAME_LINES: "hai dòng thuốc giống hệt nhau",
    DIFFERENT_DOSE: "cùng mã thuốc khác liều",
}


@dataclass
class QuantityIssue:
    kind: str
    ma_don: str  # chỉ dùng trên màn hình, không ghi ra log / nhật ký
    raw_indexes: list[int] = field(default_factory=list)  # số dòng Excel
    detail: str = ""  # ví dụ "mã dược 25.00943: 1 · 2" (không có tên bệnh nhân)


def find_issues(rows: list[dict[str, Any]], duplicate_rows: list[dict[str, Any]]) -> list[QuantityIssue]:
    """rows: các dòng đã đọc (đã bỏ dòng trùng), duplicate_rows: các dòng trang web bỏ vì trùng {rawIndex, rowKey}."""
    issues: list[QuantityIssue] = []
    by_key = {r["rowKey"]: r for r in rows}

    # 1. Dòng giống hệt: rowKey có mã đơn nên trùng rowKey là trùng trong cùng đơn.
    seen: dict[str, QuantityIssue] = {}
    for dup in duplicate_rows:
        first = by_key.get(dup.get("rowKey"))
        if first is None or not first.get("MaDon"):
            continue
        issue = seen.get(dup["rowKey"])
        if issue is None:
            issue = QuantityIssue(SAME_LINES, first["MaDon"], [first["rawIndex"]], _drug_text(first))
            seen[dup["rowKey"]] = issue
            issues.append(issue)
        issue.raw_indexes.append(dup["rawIndex"])

    # 2. Cùng mã thuốc (và cùng số lô với file Đã pha), khác liều, trong cùng đơn.
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for r in rows:
        if not r.get("MaDon") or not r.get("MaThuoc"):
            continue
        key = (r["sourceFormat"], r["MaDon"], r["MaThuoc"], (r.get("SoLo") or "").upper(),
               r.get("NgayPha") or r.get("NgayYLenh") or "")
        groups.setdefault(key, []).append(r)
    for (_fmt, ma_don, ma_thuoc, _lo, _day), group in groups.items():
        doses = sorted({r["LieuDung"] for r in group if r.get("LieuDung") is not None})
        if len(doses) < 2:
            continue
        detail = f"mã dược {ma_thuoc}: liều " + " · ".join(js_num_str(d).replace(".", ",") for d in doses)
        issues.append(QuantityIssue(DIFFERENT_DOSE, ma_don, sorted(r["rawIndex"] for r in group), detail))
    return issues


def count_by_kind(issues: list[QuantityIssue]) -> dict[str, int]:
    out: dict[str, int] = {}
    for issue in issues:
        out[issue.kind] = out.get(issue.kind, 0) + 1
    return out


def describe_counts(issues: list[QuantityIssue]) -> str:
    """Một câu cho nhật ký dược sĩ: chỉ số đếm, không có mã đơn."""
    counts = count_by_kind(issues)
    orders = len({i.ma_don for i in issues})
    parts = [f"{n} chỗ {KIND_TEXT[k]}" for k, n in counts.items()]
    return f"{orders} đơn có " + ", ".join(parts)


def _drug_text(row: dict[str, Any]) -> str:
    dose = js_num_str(row["LieuDung"]).replace(".", ",") if row.get("LieuDung") is not None else "?"
    code = row.get("MaThuoc") or ""
    return (f"mã dược {code}: " if code else "") + f"liều {dose} {row.get('DonVi') or ''}".strip()
