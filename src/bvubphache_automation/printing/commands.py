"""Lệnh dòng lệnh cho máy in nhãn: liệt kê máy in, in thử một nhãn mẫu."""

from __future__ import annotations

import logging
from datetime import datetime

from .. import __version__
from ..config import LabelPrinterSection
from .layout import LabelGeometry, build_calibration_label
from .order_label import order_label_ops, sample_label

log = logging.getLogger(__name__)


def _out(line: str) -> None:
    log.info(line)
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001 - console không in được chữ này: in bản bỏ dấu, không để lệnh dừng giữa chừng
        try:
            print(line.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:  # noqa: BLE001
            pass


def list_printers_cmd() -> int:
    from .gdi import PrinterError, list_printers

    try:
        printers = list_printers()
    except PrinterError as exc:
        _out(f"Lỗi: {exc}")
        return 1
    if not printers:
        _out("Windows không có máy in nào.")
        return 1
    for p in printers:
        flags = []
        if p.is_default:
            flags.append("mặc định")
        if p.offline:
            flags.append("OFFLINE")
        _out(f"- {p.name} | driver {p.driver} | cổng {p.port}" + (f" | {', '.join(flags)}" if flags else ""))
        for paper in p.papers:
            _out(f"    khổ \"{paper.name}\" {paper.width_mm:g} x {paper.height_mm:g} mm (id {paper.id})")
    return 0


def print_test_label_cmd(cfg: LabelPrinterSection, printer_override: str = "", calibration: bool = False) -> int:
    from .gdi import GdiLabelPrinter, PrinterError

    name = printer_override or cfg.printer_name
    if not name:
        _out("Chưa có tên máy in: điền [label_printer] printer_name trong config.toml hoặc dùng --printer \"Tên\".")
        return 2
    geo = LabelGeometry(cfg.width_mm, cfg.height_mm, cfg.margin_mm)
    now = datetime.now()
    if calibration:
        ops = build_calibration_label(geo, printer_name=name, app_version=__version__, now=now, paper_name=cfg.paper_name)
    else:
        ops = order_label_ops(geo, sample_label(now))
    printer = GdiLabelPrinter(name, cfg.paper_name, cfg.font_name, cfg.offset_x_mm, cfg.offset_y_mm)
    try:
        res = printer.print_label(ops, geo, "BVUBphache nhan in thu", copies=1)
    except PrinterError as exc:
        _out(f"Lỗi: {exc}")
        return 1
    _out(
        f"Đã gửi nhãn in thử tới {res.printer}: khổ {res.paper}, {res.dpi_x}x{res.dpi_y} dpi, "
        f"vùng in {res.printable_mm[0]} x {res.printable_mm[1]} mm, lề cứng {res.offset_mm[0]} x {res.offset_mm[1]} mm"
    )
    return 0
