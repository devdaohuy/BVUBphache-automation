"""Các khối giao diện dùng chung: thẻ (card), nhãn trạng thái, nút sidebar, khung cuộn."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from . import theme


class Card(tk.Frame):
    """Khung nền trắng, viền mảnh. Nội dung đặt vào .body."""

    def __init__(self, master: tk.Misc, padding: int = 16, **kw):
        super().__init__(
            master, bg=theme.CARD, highlightbackground=theme.BORDER, highlightcolor=theme.BORDER, highlightthickness=1, **kw
        )
        self.body = ttk.Frame(self, style="Panel.TFrame", padding=padding)
        self.body.pack(fill="both", expand=True)


_LABEL_KINDS = {
    # kiểu: (thuộc tính font trong theme.Fonts, màu chữ)
    "body": ("body", "TEXT"),
    "bold": ("body_bold", "TEXT"),
    "title": ("subtitle", "TEXT"),
    "muted": ("small", "MUTED"),
    "stat": ("stat", "TEXT"),
}


class CardLabel(tk.Label):
    """Chữ nằm trong thẻ trắng.

    Dùng tk.Label (không phải ttk) vì nhãn ttk của theme Sun Valley để lộ vệt nền xám
    khi nhãn rộng hơn chữ.
    """

    def __init__(self, master: tk.Misc, text: str = "", kind: str = "body", padding: int = 0, **kw):
        font_attr, color = _LABEL_KINDS[kind]
        fonts = theme.CURRENT_FONTS
        font = getattr(fonts, font_attr) if fonts else None
        kw.setdefault("anchor", "w")
        kw.setdefault("justify", "left")
        super().__init__(
            master, text=text, bg=theme.CARD, fg=getattr(theme, color), bd=0,
            padx=padding, pady=padding, **({"font": font} if font else {}), **kw
        )


class Pill(tk.Label):
    """Nhãn trạng thái bo tròn (chữ màu trên nền nhạt)."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, text: str = "", tone: str = "off", **kw):
        super().__init__(master, text=text, font=fonts.small, padx=10, pady=2, bd=0, **kw)
        self.set(text, tone)

    def set(self, text: str, tone: str) -> None:
        fg, bg = theme.TONES.get(tone, theme.TONES["off"])
        self.configure(text=f"●  {text}", fg=fg, bg=bg)


class SidebarItem(tk.Frame):
    """Một mục trên sidebar: vạch màu bên trái khi đang chọn, đổi nền khi rê chuột."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, glyph: str, text: str, command: Callable[[], None]):
        super().__init__(master, bg=theme.SIDEBAR_BG, cursor="hand2")
        self.command = command
        self.active = False
        self.bar = tk.Frame(self, bg=theme.SIDEBAR_BG, width=3)
        self.bar.pack(side="left", fill="y", pady=8)
        self.icon = tk.Label(self, text=glyph, font=fonts.icon, width=2, bg=theme.SIDEBAR_BG, fg=theme.MUTED)
        self.icon.pack(side="left", padx=(10, 6), pady=9)
        self.label = tk.Label(self, text=text, font=fonts.body, bg=theme.SIDEBAR_BG, fg=theme.TEXT, anchor="w")
        self.label.pack(side="left", fill="x", expand=True)
        for w in (self, self.icon, self.label, self.bar):
            w.bind("<Button-1>", lambda _e: self.command())
            w.bind("<Enter>", lambda _e: self._paint(hover=True))
            w.bind("<Leave>", lambda _e: self._paint(hover=False))

    def set_active(self, active: bool) -> None:
        self.active = active
        self._paint(hover=False)

    def _paint(self, hover: bool) -> None:
        if self.active:
            bg, fg, bar = theme.SIDEBAR_ACTIVE, theme.ACCENT, theme.ACCENT
        else:
            bg = theme.SIDEBAR_HOVER if hover else theme.SIDEBAR_BG
            fg, bar = theme.MUTED, bg
        for w in (self, self.icon, self.label):
            w.configure(bg=bg)
        self.icon.configure(fg=fg)
        self.label.configure(fg=theme.TEXT if not self.active else theme.ACCENT)
        self.bar.configure(bg=bar)


class ScrollFrame(ttk.Frame):
    """Khung cuộn dọc; đặt nội dung vào .inner."""

    def __init__(self, master: tk.Misc, bg: str = theme.BG, **kw):
        super().__init__(master, **kw)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scroll.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))

    def _on_wheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
