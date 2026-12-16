"""Mẫu nhãn pha chế, chép theo nhãn đang dùng ở phòng pha chế (in từ app web BVUBphache).

Khổ chuẩn 77.5 x 100.1 mm (khổ "LabelPhaChe" trên máy SATO WS408). Tọa độ đo từ nhãn thật, tính theo mm
từ góc trên trái; nhãn khổ khác thì chiều ngang co giãn theo mép phải.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .layout import Barcode, DrawOp, LabelGeometry, Line, Text

LEFT_MM = 5.0  # mép trái nội dung
RIGHT_GAP_MM = 4.0  # khoảng cách mép phải nội dung tới mép nhãn
LEFT_COLUMN_CENTER_MM = 27.0  # giữa cột trái phần đầu nhãn (bên phải là mã vạch)
BARCODE_W_MM = 23.5
RULE_W_MM = 0.35


@dataclass(frozen=True)
class Component:
    """Một dòng "Thành phần pha chế": thuốc hoặc dung môi."""

    ten: str  # "Docetaxel EBEWE 80mg/8ml"
    so_luong: str  # "2 Lọ"
    lo: str = ""
    han_dung: str = ""  # "26/06/2027"


@dataclass(frozen=True)
class OrderLabel:
    so_thu_tu: str  # số lớn đầu nhãn, ví dụ "96"
    loai: str  # chữ trong ngoặc vuông, ví dụ "DỊCH VỤ"
    ma_don: str  # in thành mã vạch và số dưới mã vạch
    khoa: str
    ngay_pha: str  # "17/12/2026"
    ho_ten: str
    ma_bn: str
    nam_sinh: str
    ten_thuoc: str  # "DOCETAXEL EBEWE"
    lieu: str  # "160 mg - 16 ml"
    thanh_phan: tuple[Component, ...] = ()
    luu_y: tuple[str, ...] = ()  # "[!]Sử dụng trong 24 giờ kể từ lúc pha", "[*]Bảo quản từ 2 - 8°C"
    hsd: str = ""  # "22:42 17/12/2026"
    khoa_duoc: str = "Khoa Dược - BVUB HCM"
    tieu_de: str = "PHÒNG PHA CHẾ"


PT_MM = 25.4 / 72


def _at(x_mm: float, center_mm: float, text: str, size_pt: float, **kw) -> Text:
    """Đặt chữ theo đường giữa dòng (đo trên nhãn thật), đổi ra mép trên ô chữ."""
    return Text(x_mm, center_mm - 0.6 * size_pt * PT_MM, text, size_pt, **kw)


def order_label_ops(geo: LabelGeometry, lb: OrderLabel) -> list[DrawOp]:
    """Vẽ nhãn. Cỡ chữ và vị trí đo từ nhãn thật (khổ 77.5 x 100.1 mm), số là đường giữa dòng tính bằng mm."""
    L = LEFT_MM
    R = geo.width_mm - RIGHT_GAP_MM
    W = R - L
    cx = geo.width_mm / 2
    H = geo.height_mm
    ops: list[DrawOp] = []

    # --- Đầu nhãn: tiêu đề bên trái, mã vạch bên phải
    left_w = R - BARCODE_W_MM - 2 - L
    ops.append(_at(LEFT_COLUMN_CENTER_MM, 9.0, lb.tieu_de, 10.5, bold=True, align="center", max_width_mm=left_w))
    ops.append(_at(LEFT_COLUMN_CENTER_MM, 12.7, lb.khoa_duoc, 5.5, align="center", max_width_mm=left_w))
    head = f"{lb.so_thu_tu} [{lb.loai}]" if lb.loai else lb.so_thu_tu
    ops.append(_at(LEFT_COLUMN_CENTER_MM, 17.6, head, 13.5, bold=True, align="center", max_width_mm=left_w))
    bc_cx = R - BARCODE_W_MM / 2
    if lb.ma_don:
        ops.append(Barcode(bc_cx, 5.3, 9.6, lb.ma_don, BARCODE_W_MM, align="center"))
        ops.append(_at(bc_cx, 17.9, lb.ma_don, 7.5, align="center", max_width_mm=BARCODE_W_MM + 2))
    ops.append(Line(L, 20.0, R, 20.0, RULE_W_MM))

    # --- Khoa, ngày pha
    ops.append(_at(L, 25.5, lb.khoa, 8.5, bold=True, max_width_mm=W))
    ops.append(_at(L, 29.0, f"Ngày pha: {lb.ngay_pha}", 5.5, max_width_mm=W))
    ops.append(Line(L, 32.1, R, 32.1, RULE_W_MM))

    # --- Bệnh nhân
    ops.append(_at(cx, 37.8, lb.ho_ten, 12.5, bold=True, align="center", max_width_mm=W))
    ops.append(_at(L, 45.3, f"Mã BN: {lb.ma_bn}", 8, max_width_mm=W - 20))
    if lb.nam_sinh:
        ops.append(_at(R, 45.5, f"NS: {lb.nam_sinh}", 7.5, align="right", max_width_mm=20))
    ops.append(Line(L, 47.3, R, 47.3, 0.3))

    # --- Thuốc sử dụng
    ops.append(_at(L, 50.7, "THUỐC SỬ DỤNG", 5))
    ops.append(_at(cx, 54.2, lb.ten_thuoc, 11.5, bold=True, align="center", max_width_mm=W))
    ops.append(_at(cx, 59.3, lb.lieu, 11.5, bold=True, align="center", max_width_mm=W))
    ops.append(Line(L, 63.2, R, 63.2, 0.3))

    # --- Lưu ý: neo ở cuối nhãn, dòng cuối là HSD
    notes = list(lb.luu_y) + ([f"[HSD] {lb.hsd}"] if lb.hsd else [])
    note_step = 2.75
    last_note_y = H - 6.4
    notes_top = last_note_y - (len(notes) - 1) * note_step if notes else last_note_y
    rule_y = notes_top - 5.9
    ops.append(Line(L, rule_y, R, rule_y, 0.3))
    ops.append(_at(L, rule_y + 3.4, "LƯU Ý QUAN TRỌNG", 5))
    for i, note in enumerate(notes):
        ops.append(_at(L, notes_top + i * note_step, note, 6.5, max_width_mm=W))

    # --- Thành phần pha chế: chen giữa, thu nhỏ khoảng cách nếu nhiều dòng
    ops.append(_at(L, 66.9, "THÀNH PHẦN PHA CHẾ", 5))
    start = 70.1
    n = len(lb.thanh_phan)
    room = rule_y - 3.2 - 2.9 - start  # chỗ cho các dòng sau dòng đầu
    step = min(5.9, room / (n - 1)) if n > 1 else 5.9
    lot_gap = min(2.9, step * 0.5)
    big = 8 if step >= 5 else 7
    small = 5.5 if step >= 5 else 5
    for i, c in enumerate(lb.thanh_phan):
        y = start + i * step
        ops.append(_at(L, y, f"- {c.ten} : {c.so_luong}", big, max_width_mm=W))
        lot = " | ".join(p for p in (f"Lô: {c.lo}" if c.lo else "", f"HD: {c.han_dung}" if c.han_dung else "") if p)
        if lot:
            ops.append(_at(L + 3.5, y + lot_gap, f"({lot})", small, max_width_mm=W - 3.5))
    return ops


def sample_label(now: datetime) -> OrderLabel:
    """Dữ liệu giả cho nhãn in thử, ghi rõ là nhãn thử. Không có dữ liệu bệnh nhân."""
    return OrderLabel(
        so_thu_tu="00",
        loai="IN THỬ",
        ma_don="0000000000",
        khoa="KHOA MẪU (NHÃN IN THỬ)",
        ngay_pha=now.strftime("%d/%m/%Y"),
        ho_ten="BỆNH NHÂN MẪU",
        ma_bn="000000000",
        nam_sinh="1900",
        ten_thuoc="THUỐC MẪU",
        lieu="100 mg - 10 ml",
        thanh_phan=(
            Component("Thuốc mẫu 50mg/5ml", "2 Lọ", "MAU0001", "31/12/2099"),
            Component("Natri clorid 0,9% 250ml", "1 Chai", "MAU0002", "31/12/2099"),
        ),
        luu_y=("[!]NHÃN IN THỬ - KHÔNG DÙNG CHO BỆNH NHÂN", "[*]Bảo quản từ 2 - 8°C"),
        hsd=(now + timedelta(hours=24)).strftime("%H:%M %d/%m/%Y"),
    )
