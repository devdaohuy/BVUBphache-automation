"""Vẽ nhãn ra máy in Windows qua GDI (pywin32, đi kèm pywinauto).

In qua driver của máy in nên dùng được với mọi máy in nhãn có driver Windows (SATO, Zebra, Xprinter...),
không phụ thuộc ngôn ngữ lệnh riêng của máy.
"""

from __future__ import annotations

import unicodedata

import logging
import sys
from dataclasses import dataclass, field

from .code128 import module_widths
from .layout import Barcode, DrawOp, Fill, LabelGeometry, Line, Rect, Text

log = logging.getLogger(__name__)

# Hằng số Windows
DC_PAPERS = 2
DC_PAPERSIZE = 3
DC_PAPERNAMES = 16
DM_ORIENTATION = 0x1
DM_PAPERSIZE = 0x2
DM_COPIES = 0x100
DM_IN_BUFFER = 8
DM_OUT_BUFFER = 2
LOGPIXELSX = 88
LOGPIXELSY = 90
PHYSICALOFFSETX = 112
PHYSICALOFFSETY = 113
HORZRES = 8
VERTRES = 10
PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x400
DEFAULT_CHARSET = 1
TRANSPARENT = 1
PS_SOLID = 0
FW_NORMAL = 400
FW_BOLD = 700


class PrinterError(Exception):
    """Không in được (không có máy in, sai tên, lỗi driver...)."""


@dataclass
class PaperInfo:
    id: int
    name: str
    width_mm: float
    height_mm: float


@dataclass
class PrinterInfo:
    name: str
    driver: str
    port: str
    is_default: bool
    offline: bool
    status: int
    papers: list[PaperInfo] = field(default_factory=list)


def _require_windows():
    if sys.platform != "win32":
        raise PrinterError("In nhãn chỉ chạy trên Windows")
    try:
        import win32gui
        import win32print
        import win32ui
    except ImportError as exc:  # pragma: no cover - chỉ xảy ra khi thiếu pywin32
        raise PrinterError(f"Thiếu thư viện pywin32: {exc}") from exc
    return win32print, win32ui, win32gui


def list_papers(printer_name: str, port: str = "") -> list[PaperInfo]:
    win32print, _, _ = _require_windows()
    ids = win32print.DeviceCapabilities(printer_name, port, DC_PAPERS) or []
    names = win32print.DeviceCapabilities(printer_name, port, DC_PAPERNAMES) or []
    sizes = win32print.DeviceCapabilities(printer_name, port, DC_PAPERSIZE) or []
    papers = []
    for i, pid in enumerate(ids):
        name = names[i].strip("\x00 ") if i < len(names) else ""
        size = sizes[i] if i < len(sizes) else None
        # DC_PAPERSIZE trả về đơn vị 0,1 mm; pywin32 trả dict {x, y} hoặc tuple tùy bản.
        if isinstance(size, dict):
            w, h = size.get("x", 0), size.get("y", 0)
        elif size:
            w, h = size[0], size[1]
        else:
            w = h = 0
        papers.append(PaperInfo(int(pid), name, w / 10, h / 10))
    return papers


def list_printers() -> list[PrinterInfo]:
    win32print, _, _ = _require_windows()
    try:
        default = win32print.GetDefaultPrinter()
    except Exception:  # noqa: BLE001
        default = ""
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    result = []
    for item in win32print.EnumPrinters(flags, None, 2):
        name = item["pPrinterName"]
        port = item.get("pPortName") or ""
        try:
            papers = list_papers(name, port)
        except Exception as exc:  # noqa: BLE001
            log.warning("Không đọc được khổ giấy của %s: %s", name, exc)
            papers = []
        result.append(
            PrinterInfo(
                name=name,
                driver=item.get("pDriverName") or "",
                port=port,
                is_default=name == default,
                offline=bool(item.get("Attributes", 0) & PRINTER_ATTRIBUTE_WORK_OFFLINE),
                status=int(item.get("Status", 0)),
                papers=papers,
            )
        )
    return result


def find_paper(papers: list[PaperInfo], name: str) -> PaperInfo | None:
    want = name.strip().casefold()
    for p in papers:
        if p.name.casefold() == want:
            return p
    return None


@dataclass
class PrintJobResult:
    printer: str
    paper: str
    dpi_x: int
    dpi_y: int
    printable_mm: tuple[float, float]
    offset_mm: tuple[float, float]


class GdiLabelPrinter:
    """In một nhãn (danh sách lệnh vẽ) ra máy in Windows theo tên."""

    def __init__(
        self,
        printer_name: str,
        paper_name: str = "",
        font_name: str = "Arial",
        offset_x_mm: float = 0,
        offset_y_mm: float = 0,
    ):
        self.printer_name = printer_name
        self.paper_name = paper_name
        self.font_name = font_name
        self.offset_x_mm = offset_x_mm
        self.offset_y_mm = offset_y_mm

    # --------------------------------------------------------------- public

    def check(self) -> PrinterInfo:
        """Kiểm tra máy in có trong Windows, không offline, có khổ giấy như cấu hình."""
        printers = list_printers()
        info = next((p for p in printers if p.name == self.printer_name), None)
        if info is None:
            names = ", ".join(p.name for p in printers) or "(không có)"
            raise PrinterError(f"Không thấy máy in \"{self.printer_name}\". Máy in đang có: {names}")
        if info.offline:
            raise PrinterError(f"Máy in \"{self.printer_name}\" đang ở chế độ offline")
        if self.paper_name and find_paper(info.papers, self.paper_name) is None:
            have = ", ".join(p.name for p in info.papers) or "(không đọc được)"
            raise PrinterError(f"Máy in \"{self.printer_name}\" không có khổ \"{self.paper_name}\". Khổ đang có: {have}")
        return info

    def print_label(self, ops: list[DrawOp], geo: LabelGeometry, doc_name: str, copies: int = 1) -> PrintJobResult:
        win32print, win32ui, win32gui = _require_windows()
        info = self.check()
        paper = find_paper(info.papers, self.paper_name) if self.paper_name else None

        handle = win32print.OpenPrinter(self.printer_name)
        try:
            devmode = win32print.GetPrinter(handle, 2)["pDevMode"]
            if devmode is None:
                raise PrinterError("Driver máy in không trả về DEVMODE")
            if paper is not None:
                devmode.PaperSize = paper.id
                devmode.Fields |= DM_PAPERSIZE
            devmode.Orientation = 1  # dọc
            devmode.Copies = max(1, copies)
            devmode.Fields |= DM_ORIENTATION | DM_COPIES
            win32print.DocumentProperties(
                0, handle, self.printer_name, devmode, devmode, DM_IN_BUFFER | DM_OUT_BUFFER
            )
        finally:
            win32print.ClosePrinter(handle)

        hdc = win32gui.CreateDC("WINSPOOL", self.printer_name, devmode)
        dc = win32ui.CreateDCFromHandle(hdc)
        try:
            dpi_x = dc.GetDeviceCaps(LOGPIXELSX)
            dpi_y = dc.GetDeviceCaps(LOGPIXELSY)
            off_x = dc.GetDeviceCaps(PHYSICALOFFSETX)
            off_y = dc.GetDeviceCaps(PHYSICALOFFSETY)
            res = PrintJobResult(
                printer=self.printer_name,
                paper=paper.name if paper else "(mặc định của driver)",
                dpi_x=dpi_x,
                dpi_y=dpi_y,
                printable_mm=(
                    round(dc.GetDeviceCaps(HORZRES) / dpi_x * 25.4, 1),
                    round(dc.GetDeviceCaps(VERTRES) / dpi_y * 25.4, 1),
                ),
                offset_mm=(round(off_x / dpi_x * 25.4, 1), round(off_y / dpi_y * 25.4, 1)),
            )
            log.info(
                "In nhãn \"%s\" ra %s, khổ %s, %sx%s dpi, vùng in %s mm, lề cứng %s mm",
                doc_name, res.printer, res.paper, dpi_x, dpi_y, res.printable_mm, res.offset_mm,
            )
            dc.StartDoc(doc_name)
            dc.StartPage()
            dc.SetBkMode(TRANSPARENT)
            painter = _Painter(dc, win32ui, dpi_x, dpi_y, off_x, off_y, self.font_name, self.offset_x_mm, self.offset_y_mm)
            for op in ops:
                painter.draw(op)
            dc.EndPage()
            dc.EndDoc()
            return res
        except Exception:
            try:
                dc.AbortDoc()
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            dc.DeleteDC()


class _Painter:
    def __init__(self, dc, win32ui, dpi_x, dpi_y, off_x, off_y, font_name, shift_x_mm, shift_y_mm):
        self.dc = dc
        self.win32ui = win32ui
        self.dpi_x = dpi_x
        self.dpi_y = dpi_y
        self.off_x = off_x
        self.off_y = off_y
        self.font_name = font_name
        self.shift_x = shift_x_mm
        self.shift_y = shift_y_mm
        self._keep = []  # giữ font/pen để không bị thu hồi khi đang dùng

    def x(self, mm: float) -> int:
        return round((mm + self.shift_x) / 25.4 * self.dpi_x) - self.off_x

    def y(self, mm: float) -> int:
        return round((mm + self.shift_y) / 25.4 * self.dpi_y) - self.off_y

    def _font(self, size_pt: float, bold: bool):
        font = self.win32ui.CreateFont(
            {
                "name": self.font_name,
                "height": -max(1, round(size_pt / 72 * self.dpi_y)),
                "weight": FW_BOLD if bold else FW_NORMAL,
                "charset": DEFAULT_CHARSET,
            }
        )
        self._keep.append(font)
        return font

    def _pen(self, width_mm: float):
        pen = self.win32ui.CreatePen(PS_SOLID, max(1, round(width_mm / 25.4 * self.dpi_x)), 0)
        self._keep.append(pen)
        return pen

    def barcode_bars(self, op: Barcode) -> list[tuple[int, int, int, int]]:
        """Các vạch đen (trái, trên, phải, dưới) theo chấm máy in. Mỗi module là số chấm nguyên để quét được."""
        widths = module_widths(op.data)
        modules = sum(widths)
        limit = round(op.max_width_mm / 25.4 * self.dpi_x)
        module = max(1, limit // modules)
        total = module * modules
        x = self.x(op.x_mm)
        if op.align == "center":
            x -= total // 2
        elif op.align == "right":
            x -= total
        top, bottom = self.y(op.y_mm), self.y(op.y_mm + op.h_mm)
        bars = []
        for i, w in enumerate(widths):
            if i % 2 == 0:
                bars.append((x, top, x + w * module, bottom))
            x += w * module
        return bars

    def draw(self, op: DrawOp) -> None:
        dc = self.dc
        if isinstance(op, Text):
            text = unicodedata.normalize("NFC", op.text)  # dữ liệu từ web có thể là dấu tổ hợp
            size = op.size_pt
            font = self._font(size, op.bold)
            dc.SelectObject(font)
            width = dc.GetTextExtent(text)[0]
            limit = round(op.max_width_mm / 25.4 * self.dpi_x) if op.max_width_mm else 0
            while limit and width > limit and size > 5:
                size -= 0.5
                font = self._font(size, op.bold)
                dc.SelectObject(font)
                width = dc.GetTextExtent(text)[0]
            x = self.x(op.x_mm)
            if op.align == "center":
                x -= width // 2
            elif op.align == "right":
                x -= width
            dc.TextOut(x, self.y(op.y_mm), text)
        elif isinstance(op, Line):
            dc.SelectObject(self._pen(op.width_mm))
            dc.MoveTo((self.x(op.x1_mm), self.y(op.y1_mm)))
            dc.LineTo((self.x(op.x2_mm), self.y(op.y2_mm)))
        elif isinstance(op, Fill):
            dc.FillSolidRect((self.x(op.x_mm), self.y(op.y_mm), self.x(op.x_mm + op.w_mm), self.y(op.y_mm + op.h_mm)), 0)
        elif isinstance(op, Barcode):
            for left, top, right, bottom in self.barcode_bars(op):
                dc.FillSolidRect((left, top, right, bottom), 0)
        elif isinstance(op, Rect):
            dc.SelectObject(self._pen(op.width_mm))
            x1, y1 = self.x(op.x_mm), self.y(op.y_mm)
            x2, y2 = self.x(op.x_mm + op.w_mm), self.y(op.y_mm + op.h_mm)
            dc.MoveTo((x1, y1))
            for pt in ((x2, y1), (x2, y2), (x1, y2), (x1, y1)):
                dc.LineTo(pt)
