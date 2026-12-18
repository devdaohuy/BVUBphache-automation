"""Xem trước nhãn thành ảnh PNG (chỉ để phát triển, cần Pillow). Dùng đúng bộ vẽ _Painter của app.

    python tools/label_preview.py out.png [--font /duong/dan/font.ttf --bold-font ...] [--calibration]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bvubphache_automation.printing.layout import LabelGeometry, build_calibration_label  # noqa: E402
from bvubphache_automation.printing.order_label import order_label_ops, sample_label  # noqa: E402
from bvubphache_automation.printing.preview import render_label  # noqa: E402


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
    img = render_label(ops, geo, args.dpi, (args.font, args.bold_font))
    img.save(args.out)
    print(args.out, img.size)


if __name__ == "__main__":
    main()
