"""Mẫu nhãn dạng danh sách lệnh vẽ, đơn vị milimét.

Phần này không phụ thuộc Windows nên kiểm thử được ở mọi máy. Phần vẽ ra máy in nằm ở gdi.py.
Gốc tọa độ (0, 0) là góc trên trái của nhãn, x sang phải, y xuống dưới.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Text:
    x_mm: float
    y_mm: float
    text: str
    size_pt: float = 9
    bold: bool = False
    # "left": x là mép trái; "center": x là giữa dòng; "right": x là mép phải.
    align: str = "left"
    # Dòng dài hơn số mm này thì thu nhỏ chữ cho vừa (0 = không giới hạn).
    max_width_mm: float = 0


@dataclass(frozen=True)
class Line:
    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    width_mm: float = 0.25


@dataclass(frozen=True)
class Rect:
    x_mm: float
    y_mm: float
    w_mm: float
    h_mm: float
    width_mm: float = 0.3


@dataclass(frozen=True)
class Fill:
    """Hình chữ nhật tô đen."""

    x_mm: float
    y_mm: float
    w_mm: float
    h_mm: float


@dataclass(frozen=True)
class Barcode:
    """Mã vạch Code 128. Máy in vẽ vạch theo số chấm nguyên để quét được; độ rộng thật <= max_width_mm."""

    x_mm: float
    y_mm: float
    h_mm: float
    data: str
    max_width_mm: float
    align: str = "left"


DrawOp = Text | Line | Rect | Fill | Barcode


@dataclass(frozen=True)
class LabelGeometry:
    width_mm: float
    height_mm: float
    margin_mm: float

    @property
    def inner_width_mm(self) -> float:
        return self.width_mm - 2 * self.margin_mm


def ruler_ops(geo: LabelGeometry, step_mm: float = 10) -> list[DrawOp]:
    """Vạch thước mỗi 10 mm dọc mép trên và mép trái, để đo xem nhãn in ra có đúng khổ."""
    ops: list[DrawOp] = []
    n = 1
    while n * step_mm < geo.width_mm - 1:
        x = n * step_mm
        ops.append(Line(x, 0, x, 2.5 if n % 5 else 4))
        n += 1
    n = 1
    while n * step_mm < geo.height_mm - 1:
        y = n * step_mm
        ops.append(Line(0, y, 2.5 if n % 5 else 4, y))
        n += 1
    return ops


def build_calibration_label(
    geo: LabelGeometry,
    *,
    printer_name: str,
    app_version: str,
    now: datetime,
    paper_name: str = "",
) -> list[DrawOp]:
    """Nhãn in thử: khung, thước đo, chữ tiếng Việt có dấu, dữ liệu giả. Không có dữ liệu bệnh nhân."""
    m = geo.margin_mm
    left = m + 3
    w = geo.inner_width_mm - 6
    cx = geo.width_mm / 2
    stamp = now.strftime("%d/%m/%Y %H:%M")
    paper = f"{geo.width_mm:g} x {geo.height_mm:g} mm" + (f" ({paper_name})" if paper_name else "")

    ops: list[DrawOp] = [Rect(m, m, geo.width_mm - 2 * m, geo.height_mm - 2 * m)]
    ops += ruler_ops(geo)

    y = m + 5
    ops.append(Text(cx, y, "NHÃN IN THỬ", 14, bold=True, align="center", max_width_mm=w))
    y += 7
    ops.append(Text(cx, y, "KHÔNG DÙNG CHO BỆNH NHÂN", 9, bold=True, align="center", max_width_mm=w))
    y += 5.5
    ops.append(Line(left, y, left + w, y))
    y += 2.5

    sample = [
        ("Họ tên:", "BỆNH NHÂN MẪU"),
        ("Mã đơn:", "TEST-0001"),
        ("Khoa:", "KHOA MẪU"),
        ("Thuốc:", "THUỐC MẪU 100 mg"),
        ("Dung môi:", "Natri clorid 0,9% 100 ml"),
        ("Ngày pha:", stamp),
        ("HSD:", "(mẫu) 24 giờ sau pha"),
    ]
    for label, value in sample:
        ops.append(Text(left, y, label, 8))
        ops.append(Text(left + 17, y, value, 9, bold=True, max_width_mm=w - 17))
        y += 5.2

    y += 1
    ops.append(Line(left, y, left + w, y))
    y += 2.5
    ops.append(Text(left, y, "Dấu: ă â đ ê ô ơ ư Ạ Ả Ã Ẹ Ỏ Ữ Ỷ", 9, max_width_mm=w))
    y += 5.5
    ops.append(Text(left, y, f"Máy in: {printer_name}", 7, max_width_mm=w))
    y += 4
    ops.append(Text(left, y, f"Khổ: {paper}", 7, max_width_mm=w))
    y += 4
    ops.append(Text(left, y, "Vạch thước mép trên và trái: mỗi vạch 10 mm", 7, max_width_mm=w))
    y += 4
    ops.append(Text(left, y, f"BVUBphache-automation v{app_version} - {stamp}", 7, max_width_mm=w))
    return ops


def bounds_ok(ops: list[DrawOp], geo: LabelGeometry) -> list[str]:
    """Liệt kê lệnh vẽ nằm ngoài nhãn (dùng trong kiểm thử)."""
    bad = []
    for op in ops:
        if isinstance(op, Text):
            pts = [(op.x_mm, op.y_mm), (op.x_mm, op.y_mm + op.size_pt * 25.4 / 72)]
        elif isinstance(op, Line):
            pts = [(op.x1_mm, op.y1_mm), (op.x2_mm, op.y2_mm)]
        elif isinstance(op, Barcode):
            left = op.x_mm - (op.max_width_mm if op.align == "right" else op.max_width_mm / 2 if op.align == "center" else 0)
            pts = [(left, op.y_mm), (left + op.max_width_mm, op.y_mm + op.h_mm)]
        else:
            pts = [(op.x_mm, op.y_mm), (op.x_mm + op.w_mm, op.y_mm + op.h_mm)]
        if any(not (0 <= x <= geo.width_mm and 0 <= y <= geo.height_mm) for x, y in pts):
            bad.append(repr(op))
    return bad
