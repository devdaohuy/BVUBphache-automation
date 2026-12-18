"""Vẽ nhãn thành ảnh (Pillow) để xem trước trong app, dùng đúng bộ vẽ của máy in (gdi._Painter).

Trên Windows dùng phông Consolas giống nhãn in; máy khác dùng DejaVu Sans Mono nếu có.
"""

from __future__ import annotations

import os
from pathlib import Path

from .gdi import _Painter
from .layout import DrawOp, LabelGeometry

FONT_CANDIDATES = (
    ("consola.ttf", "consolab.ttf"),
    ("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"),
)
FONT_DIRS = (
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
)


def find_fonts() -> tuple[str, str] | None:
    for regular, bold in FONT_CANDIDATES:
        for folder in FONT_DIRS:
            r, b = folder / regular, folder / bold
            if r.exists():
                return str(r), str(b if b.exists() else r)
    return None


class PilDC:
    """Giả lập các lệnh vẽ GDI mà _Painter dùng, vẽ lên ảnh Pillow."""

    def __init__(self, img, regular: str, bold: str):
        from PIL import ImageDraw

        self.draw = ImageDraw.Draw(img)
        self.regular, self.bold = regular, bold
        self.font = None
        self.pen = 1
        self.pos = (0, 0)
        self._cache: dict[tuple[str, int], object] = {}

    def SelectObject(self, obj):  # noqa: N802 - tên giống GDI
        from PIL import ImageFont

        if isinstance(obj, dict):
            path = self.bold if obj["weight"] >= 700 else self.regular
            key = (path, -obj["height"])
            if key not in self._cache:
                self._cache[key] = ImageFont.truetype(path, max(1, -obj["height"]))
            self.font = self._cache[key]
        else:
            self.pen = obj[1]

    def GetTextExtent(self, text):  # noqa: N802
        left, top, right, bottom = self.font.getbbox(text)
        return (right, bottom)

    def TextOut(self, x, y, text):  # noqa: N802
        self.draw.text((x, y), text, fill=0, font=self.font)

    def MoveTo(self, pt):  # noqa: N802
        self.pos = pt

    def LineTo(self, pt):  # noqa: N802
        self.draw.line([self.pos, pt], fill=0, width=self.pen)
        self.pos = pt

    def FillSolidRect(self, rect, color):  # noqa: N802
        left, top, right, bottom = rect
        self.draw.rectangle([left, top, right - 1, bottom - 1], fill=0)


class FakeUi:
    @staticmethod
    def CreateFont(spec):  # noqa: N802
        return dict(spec)

    @staticmethod
    def CreatePen(style, width, color):  # noqa: N802
        return ("pen", width)


def render_label(ops: list[DrawOp], geo: LabelGeometry, dpi: int = 203, fonts: tuple[str, str] | None = None):
    """Ảnh Pillow (thang xám) của nhãn ở độ phân giải máy in. Không có phông thì trả về None."""
    from PIL import Image

    fonts = fonts or find_fonts()
    if fonts is None:
        return None
    w, h = round(geo.width_mm / 25.4 * dpi), round(geo.height_mm / 25.4 * dpi)
    img = Image.new("L", (w, h), 255)
    painter = _Painter(PilDC(img, *fonts), FakeUi, dpi, dpi, 0, 0, "", 0, 0)
    for op in ops:
        painter.draw(op)
    return img
