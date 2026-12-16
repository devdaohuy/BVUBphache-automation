import sys
import tomllib
from datetime import datetime

import pytest

from bvubphache_automation.config import ConfigError, example_config_path, parse_config
from bvubphache_automation.printing import gdi
from bvubphache_automation.printing.commands import print_test_label_cmd
from bvubphache_automation.printing.layout import LabelGeometry, Line, Rect, Text, bounds_ok, ruler_ops, build_calibration_label

GEO = LabelGeometry(77.5, 100.1, 2)


def test_example_config_label_printer_defaults():
    cfg = parse_config(tomllib.loads(example_config_path().read_text(encoding="utf-8")))
    lp = cfg.label_printer
    assert lp.enabled is False
    assert lp.printer_name == ""
    assert (lp.width_mm, lp.height_mm, lp.margin_mm) == (77.5, 100.1, 2)
    assert lp.copies == 1


def test_parse_label_printer_values():
    cfg = parse_config(
        {
            "label_printer": {
                "printer_name": " SATO WS408 SZPL ",
                "paper_name": "LabelPhaChe",
                "offset_x_mm": -1.5,
                "copies": 2,
            }
        }
    )
    assert cfg.label_printer.printer_name == "SATO WS408 SZPL"
    assert cfg.label_printer.paper_name == "LabelPhaChe"
    assert cfg.label_printer.offset_x_mm == -1.5
    assert cfg.label_printer.copies == 2


@pytest.mark.parametrize(
    "raw",
    [
        {"width_mm": 5},
        {"height_mm": 1000},
        {"margin_mm": 30},
        {"copies": 0},
        {"copies": 9},
        {"offset_y_mm": 20},
        {"enabled": "yes"},
        {"width_mm": True},
    ],
)
def test_bad_label_printer(raw):
    with pytest.raises(ConfigError):
        parse_config({"label_printer": raw})


def test_test_label_fits_inside_label():
    ops = build_calibration_label(GEO, printer_name="SATO WS408 SZPL", app_version="0.3.0", now=datetime(2026, 12, 16, 16, 40))
    assert bounds_ok(ops, GEO) == []
    texts = [op.text for op in ops if isinstance(op, Text)]
    assert texts[0] == "NHÃN IN THỬ"
    assert any("KHÔNG DÙNG" in t for t in texts)
    assert any("16/12/2026 16:40" in t for t in texts)
    # chỉ có dữ liệu giả
    assert "BỆNH NHÂN MẪU" in texts and "TEST-0001" in texts
    # nội dung chữ không vượt quá đáy nhãn trừ lề
    last_y = max(op.y_mm for op in ops if isinstance(op, Text))
    assert last_y < GEO.height_mm - GEO.margin_mm - 2


def test_ruler_every_10mm():
    ops = ruler_ops(GEO)
    top = [op for op in ops if op.y1_mm == 0]
    left = [op for op in ops if op.x1_mm == 0]
    assert [op.x1_mm for op in top] == [10, 20, 30, 40, 50, 60, 70]
    assert [op.y1_mm for op in left] == [10, 20, 30, 40, 50, 60, 70, 80, 90]
    assert top[4].y2_mm == 4  # vạch 50 mm dài hơn


def test_print_test_label_needs_printer_name(capsys):
    cfg = parse_config({}).label_printer
    assert print_test_label_cmd(cfg) == 2
    assert "Chưa có tên máy in" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="kiểm tra thông báo khi không phải Windows")
def test_gdi_refuses_off_windows():
    with pytest.raises(gdi.PrinterError):
        gdi.list_printers()


def test_find_paper_case_insensitive():
    papers = [gdi.PaperInfo(1, "4x4", 104.1, 101.6), gdi.PaperInfo(256, "LabelPhaChe", 77.5, 100.1)]
    assert gdi.find_paper(papers, "labelphache").id == 256
    assert gdi.find_paper(papers, "A4") is None


class FakeDC:
    def __init__(self):
        self.calls = []
        self.font_px = 0

    def SelectObject(self, obj):
        if isinstance(obj, dict) and "height" in obj:
            self.font_px = -obj["height"]

    def GetTextExtent(self, text):
        return (len(text) * self.font_px // 2, self.font_px)

    def TextOut(self, x, y, text):
        self.calls.append(("text", x, y, text, self.font_px))

    def MoveTo(self, pt):
        self.calls.append(("move", *pt))

    def LineTo(self, pt):
        self.calls.append(("line", *pt))


class FakeWin32ui:
    @staticmethod
    def CreateFont(spec):
        return dict(spec)

    @staticmethod
    def CreatePen(style, width, color):
        return ("pen", width)


def test_painter_maps_mm_to_dots_and_shrinks_long_text():
    dc = FakeDC()
    # 203 dpi, lề cứng 8 chấm, dịch nhãn 1 mm sang phải
    p = gdi._Painter(dc, FakeWin32ui, 203, 203, 8, 8, "Arial", 1.0, 0.0)
    assert p.x(0) == round(1 / 25.4 * 203) - 8
    assert p.y(25.4) == 203 - 8
    p.draw(Text(10, 10, "A" * 200, 9, max_width_mm=60))
    _, x, y, _, font_px = dc.calls[-1]
    assert font_px < round(9 / 72 * 203)  # đã thu nhỏ
    assert len("A" * 200) * font_px // 2 <= round(60 / 25.4 * 203) or font_px <= round(5 / 72 * 203)
    dc.calls.clear()
    p.draw(Text(38.75, 5, "ABCD", 9, align="center"))
    _, x, _, _, font_px = dc.calls[-1]
    assert x == p.x(38.75) - (4 * font_px // 2) // 2
    dc.calls.clear()
    p.draw(Rect(2, 2, 73.5, 96.1))
    assert dc.calls[0][0] == "move" and len([c for c in dc.calls if c[0] == "line"]) == 4
    dc.calls.clear()
    p.draw(Line(0, 0, 0, 4))
    assert dc.calls == [("move", p.x(0), p.y(0)), ("line", p.x(0), p.y(4))]


# --- Code 128 và mẫu nhãn pha chế -------------------------------------------------

from bvubphache_automation.printing import code128  # noqa: E402
from bvubphache_automation.printing.layout import Barcode  # noqa: E402
from bvubphache_automation.printing.order_label import Component, OrderLabel, order_label_ops, sample_label  # noqa: E402


def test_code128_digits_use_code_c():
    # số chẵn chữ số -> Code C: start + 5 cặp + checksum + stop
    vals = code128.encode_values("2612067634")
    assert vals[0] == code128.START_C
    assert vals[1:6] == [26, 12, 6, 76, 34]
    assert vals[6] == (105 + sum((i + 1) * v for i, v in enumerate(vals[1:6]))) % 103
    assert code128.total_modules("2612067634") == 90


def test_code128_text_uses_code_b():
    vals = code128.encode_values("TEST-01")
    assert vals[0] == code128.START_B
    assert code128.total_modules("TEST-01") == 112
    widths = code128.module_widths("TEST-01")
    assert sum(widths) == 112 and len(widths) % 2 == 1  # bắt đầu và kết thúc bằng vạch đen


def test_code128_rejects_bad_input():
    with pytest.raises(code128.BarcodeError):
        code128.encode_values("")
    with pytest.raises(code128.BarcodeError):
        code128.encode_values("Lô")


def test_painter_barcode_uses_whole_dots():
    p = gdi._Painter(FakeDC(), FakeWin32ui, 203, 203, 0, 0, "Consolas", 0.0, 0.0)
    bars = p.barcode_bars(Barcode(60, 5, 10, "2612067634", 23.5, align="center"))
    left, right = bars[0][0], bars[-1][2]
    assert right - left == 2 * 90  # 2 chấm/module, mã kết thúc bằng vạch đen
    assert right - left <= round(23.5 / 25.4 * 203)
    assert all((b[2] - b[0]) % 2 == 0 for b in bars)


def test_sample_label_fits_and_is_fake():
    now = datetime(2026, 12, 16, 16, 40)
    ops = order_label_ops(GEO, sample_label(now))
    assert bounds_ok(ops, GEO) == []
    texts = [op.text for op in ops if isinstance(op, Text)]
    assert "PHÒNG PHA CHẾ" in texts and "BỆNH NHÂN MẪU" in texts
    assert any("KHÔNG DÙNG CHO BỆNH NHÂN" in t for t in texts)
    assert "[HSD] 16:40 17/12/2026" in texts
    assert [op.data for op in ops if isinstance(op, Barcode)] == ["0000000000"]


def test_order_label_many_components_stay_above_notes():
    lb = OrderLabel(
        so_thu_tu="1", loai="BHYT", ma_don="123", khoa="K", ngay_pha="01/01/2027", ho_ten="A", ma_bn="1",
        nam_sinh="2000", ten_thuoc="T", lieu="1 mg",
        thanh_phan=tuple(Component(f"Thuốc {i}", "1 Lọ", "L1", "01/01/2028") for i in range(4)),
        luu_y=("[!]Sử dụng trong 24 giờ kể từ lúc pha", "[*]Bảo quản từ 2 - 8°C"),
        hsd="10:00 02/01/2027",
    )
    ops = order_label_ops(GEO, lb)
    assert bounds_ok(ops, GEO) == []
    rules = sorted(op.y1_mm for op in ops if isinstance(op, Line))
    notes_rule = rules[-1]
    comp_y = [op.y_mm for op in ops if isinstance(op, Text) and op.text.startswith(("- ", "(Lô"))]
    assert len(comp_y) == 8 and max(comp_y) < notes_rule
