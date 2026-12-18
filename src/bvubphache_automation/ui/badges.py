"""Vẽ nhãn trạng thái có màu thành ảnh để đặt vào bảng.

ttk.Treeview chỉ tô được màu cả hàng, không tô riêng từng chữ trong một ô, nên bản 0.6 hiện các
ký hiệu ✓ ☁ ★ màu đen. Ở đây mỗi nhãn (ký hiệu, chữ, tông) được vẽ thành một ô bo tròn có màu giống
dòng chú thích phía trên bảng, rồi gắn vào cột đầu của bảng (cột duy nhất Treeview cho đặt ảnh).

Cần thư viện Pillow. Thiếu Pillow hoặc không tìm thấy phông thì trả về None và bảng hiện chữ như cũ.
"""

from __future__ import annotations

import logging
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

from . import theme

log = logging.getLogger(__name__)

try:  # Pillow là thư viện ngoài, có thể thiếu khi chạy từ mã nguồn
    from PIL import Image, ImageDraw, ImageFont, ImageTk
except ImportError:  # pragma: no cover - chỉ khi máy thiếu Pillow
    Image = None  # type: ignore[assignment]

Badge = tuple[str, str, str]

# Phông chữ cho phần chữ (đậm) và phần ký hiệu. Windows: Segoe UI; máy khác: DejaVu (để chụp ảnh thử).
TEXT_FONTS = ("segoeuib.ttf", "segoeuisb.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf", "NotoSans-Bold.ttf")
SYMBOL_FONTS = ("seguisym.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "NotoSansSymbols2-Regular.ttf")


def _font_dirs() -> list[Path]:
    dirs = []
    if sys.platform == "win32":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    dirs += [Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/truetype/noto"),
             Path("/usr/share/fonts/TTF"), Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental")]
    return dirs


def _find_font(names: tuple[str, ...]) -> Path | None:
    for name in names:
        for d in _font_dirs():
            p = d / name
            if p.exists():
                return p
    return None


def _hex(color: str) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), 255


class BadgePainter:
    """Vẽ và nhớ sẵn ảnh cho từng tổ hợp nhãn (cùng tổ hợp dùng chung một ảnh)."""

    GAP = 5  # khoảng cách giữa hai nhãn
    PAD_X = 7

    def __init__(self, master: tk.Misc, base_font, row_height: int):
        self.master = master
        self._cache: dict[tuple, object] = {}
        self._text_font = self._symbol_font = None
        if Image is None:
            log.info("Thiếu thư viện Pillow: bảng hiện nhãn trạng thái bằng chữ")
            return
        text_path, symbol_path = _find_font(TEXT_FONTS), _find_font(SYMBOL_FONTS)
        if text_path is None:
            log.info("Không tìm thấy phông để vẽ nhãn trạng thái: bảng hiện bằng chữ")
            return
        try:
            f = tkfont.Font(master, font=base_font)
            size = int(f.actual("size"))
            px = -size if size < 0 else round(size * master.winfo_fpixels("1p"))
            px = max(10, px)
            self.height = max(px + 8, min(row_height - 6, px + 10))
            self._text_font = ImageFont.truetype(str(text_path), px)
            self._symbol_font = ImageFont.truetype(str(symbol_path or text_path), px)
            self._px = px
        except Exception as exc:  # noqa: BLE001 - phông lỗi thì quay về hiện chữ
            log.info("Không nạp được phông vẽ nhãn trạng thái (%s): bảng hiện bằng chữ", exc)
            self._text_font = None

    @property
    def available(self) -> bool:
        return self._text_font is not None

    def image(self, badges: list[Badge], min_width: int = 0):
        """Ảnh cho cả hàng nhãn, hoặc None nếu không vẽ được / không có nhãn nào."""
        if not self.available or not badges:
            return None
        key = (tuple(badges), min_width)
        img = self._cache.get(key)
        if img is None:
            img = ImageTk.PhotoImage(self.render(badges, min_width), master=self.master)
            self._cache[key] = img
        return img

    def render(self, badges: list[Badge], min_width: int = 0):
        """Ảnh Pillow (RGBA, nền trong suốt) của một hàng nhãn."""
        h = self.height
        pieces = []
        for glyph, text, tone in badges:
            gw = self._width(self._symbol_font, glyph) if glyph else 0
            tw = self._width(self._text_font, text) if text else 0
            inner = gw + tw + (4 if glyph and text else 0)
            pieces.append((glyph, text, tone, gw, inner + 2 * self.PAD_X))
        total = sum(p[4] for p in pieces) + self.GAP * (len(pieces) - 1)
        img = Image.new("RGBA", (max(total, min_width, 1), h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        x = 0
        for glyph, text, tone, gw, w in pieces:
            fg, bg = theme.TONES.get(tone, theme.TONES["off"])
            draw.rounded_rectangle((x, 0, x + w - 1, h - 1), radius=min(6, h // 2), fill=_hex(bg))
            cx = x + self.PAD_X
            if glyph:
                draw.text((cx, h / 2), glyph, font=self._symbol_font, fill=_hex(fg), anchor="lm")
                cx += gw + 4
            if text:
                draw.text((cx, h / 2), text, font=self._text_font, fill=_hex(fg), anchor="lm")
            x += w + self.GAP
        return img

    @staticmethod
    def _width(font, text: str) -> int:
        left, _top, right, _bottom = font.getbbox(text)
        return int(right - min(left, 0) + 0.5)
