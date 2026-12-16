"""Xem trước nhãn thành ảnh PNG (chỉ để phát triển, cần Pillow). Dùng đúng bộ vẽ _Painter của app.

    python tools/label_preview.py out.png [--font /duong/dan/font.ttf --bold-font ...] [--calibration]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from bvubphache_automation.printing.gdi import _Painter  # noqa: E402
from bvubphache_automation.printing.layout import LabelGeometry, build_calibration_label  # noqa: E402
from bvubphache_automation.printing.order_label import order_label_ops, sample_label  # noqa: E402


class PilDC:
    def __init__(self, img, regular, bold):
        self.draw = ImageDraw.Draw(img)
        self.regular, self.bold = regular, bold
        self.font = None
        self.pen = 1
        self.pos = (0, 0)

    def SelectObject(self, obj):
        if isinstance(obj, dict):
            path = self.bold if obj["weight"] >= 700 else self.regular
            self.font = ImageFont.truetype(path, -obj["height"])
        else:
            self.pen = obj[1]

    def GetTextExtent(self, text):
        left, top, right, bottom = self.font.getbbox(text)
        return (right, bottom)

    def TextOut(self, x, y, text):
        self.draw.text((x, y), text, fill=0, font=self.font)

    def MoveTo(self, pt):
        self.pos = pt

    def LineTo(self, pt):
        self.draw.line([self.pos, pt], fill=0, width=self.pen)
        self.pos = pt

    def FillSolidRect(self, rect, color):
        left, top, right, bottom = rect
        self.draw.rectangle([left, top, right - 1, bottom - 1], fill=0)


class FakeUi:
    @staticmethod
    def CreateFont(spec):
        return dict(spec)

    @staticmethod
    def CreatePen(style, width, color):
        return ("pen", width)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--font", default="/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")
    ap.add_argument("--bold-font", default="/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf")
    ap.add_argument("--dpi", type=int, default=203)
    ap.add_argument("--calibration", action="store_true")
    args = ap.parse_args()
    geo = LabelGeometry(77.5, 100.1, 2)
    now = datetime(2026, 12, 16, 16, 40)
    ops = (
        build_calibration_label(geo, printer_name="SATO WS408 SZPL", app_version="dev", now=now)
        if args.calibration
        else order_label_ops(geo, sample_label(now))
    )
    w, h = round(geo.width_mm / 25.4 * args.dpi), round(geo.height_mm / 25.4 * args.dpi)
    img = Image.new("L", (w, h), 255)
    painter = _Painter(PilDC(img, args.font, args.bold_font), FakeUi, args.dpi, args.dpi, 0, 0, "", 0, 0)
    for op in ops:
        painter.draw(op)
    img.save(args.out)
    print(args.out, img.size)


if __name__ == "__main__":
    main()
