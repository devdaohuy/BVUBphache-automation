"""Giao diện: màu, phông chữ, theme Sun Valley (sv-ttk, giấy phép MIT, kiểu Windows 11).

Không có sv-ttk (chạy bằng Python chưa cài) thì app vẫn chạy với theme có sẵn của tkinter.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- màu
ACCENT = "#005fb8"
ACCENT_SOFT = "#e5eff9"
BG = "#fafafa"
CARD = "#ffffff"
BORDER = "#e3e5e8"
TEXT = "#1c1c1c"
MUTED = "#5f6368"
SIDEBAR_BG = "#f0f2f5"
SIDEBAR_HOVER = "#e4e7ec"
SIDEBAR_ACTIVE = "#ffffff"
CODE_BG = "#1f2430"
CODE_FG = "#d8dee9"

# (chữ, nền) cho nhãn trạng thái
TONES = {
    "ok": ("#0e700e", "#dff6dd"),
    "running": ("#005fb8", "#e5eff9"),
    "warn": ("#8a5300", "#fff4ce"),
    "error": ("#c42b1c", "#fde7e9"),
    "off": ("#5f6368", "#eceff1"),
}

FONT_CANDIDATES = ("Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans")
MONO_CANDIDATES = ("Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono")
ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")


class Fonts:
    """Phông chữ dùng chung, chọn theo phông có trên máy."""

    def __init__(self, root: tk.Misc):
        families = set(tkfont.families(root))
        self.family = next((f for f in FONT_CANDIDATES if f in families), "TkDefaultFont")
        self.mono = next((f for f in MONO_CANDIDATES if f in families), "TkFixedFont")
        self.icon_family = next((f for f in ICON_FONTS if f in families), "")
        f = self.family
        self.body = (f, 10)
        self.body_bold = (f, 10, "bold")
        self.small = (f, 9)
        self.caption = (f, 8)
        self.title = (f, 18, "bold")
        self.subtitle = (f, 12, "bold")
        self.stat = (f, 16, "bold")
        self.brand = (f, 12, "bold")
        self.code = (self.mono, 9)
        self.icon = (self.icon_family, 12) if self.icon_family else (f, 12)


# Biểu tượng: mã Segoe Fluent Icons / MDL2 khi có, không thì ký tự Unicode thường.
ICONS = {
    "home": ("\ue80f", "⌂"),
    "log": ("\ue8fd", "☰"),
    "orders": ("\ue9d5", "▤"),
    "drugs": ("\ue95e", "✚"),
    "settings": ("\ue713", "⚙"),
    "code": ("\ue943", "‹›"),
}


def icon(fonts: Fonts, name: str) -> str:
    glyph, fallback = ICONS[name]
    return glyph if fonts.icon_family else fallback


CURRENT_FONTS: Fonts | None = None


def apply_theme(root: tk.Tk) -> tuple[str, Fonts]:
    """Bật theme. Trả về (tên theme, phông chữ)."""
    fonts = Fonts(root)
    name = "mặc định"
    try:
        import sv_ttk

        sv_ttk.set_theme("light", root)
        name = "Sun Valley (sv-ttk)"
        # Theme đặt phông "Segoe UI Variable" chỉ có trên Windows 11: đổi sang phông có trên máy.
        for fname in tkfont.names(root):
            if fname.startswith("SunValley"):
                tkfont.nametofont(fname, root).configure(family=fonts.family)
    except Exception as exc:  # noqa: BLE001 - thiếu theme thì vẫn chạy
        log.warning("Không bật được theme Sun Valley (%s), dùng theme có sẵn", exc)
        style = ttk.Style(root)
        for candidate in ("vista", "clam"):
            if candidate in style.theme_names():
                style.theme_use(candidate)
                break
    _configure_styles(root, fonts)
    global CURRENT_FONTS
    CURRENT_FONTS = fonts
    return name, fonts


def _configure_styles(root: tk.Tk, fonts: Fonts) -> None:
    style = ttk.Style(root)
    root.configure(background=BG)
    style.configure(".", font=fonts.body)
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT, font=fonts.body)
    style.configure("Muted.TLabel", foreground=MUTED, font=fonts.small)
    style.configure("Title.TLabel", font=fonts.title)
    style.configure("Subtitle.TLabel", font=fonts.subtitle)

    # Theme gốc (clam) tô viền nhãn bằng lightcolor/darkcolor: đặt cùng màu nền để không thấy vệt.
    flat_bg = {"bordercolor": BG, "lightcolor": BG, "darkcolor": BG}
    flat_card = {"bordercolor": CARD, "lightcolor": CARD, "darkcolor": CARD}
    for name in ("TLabel", "Muted.TLabel", "Title.TLabel", "Subtitle.TLabel"):
        style.configure(name, **flat_bg)
    style.configure("Panel.TFrame", background=CARD)
    style.configure("Panel.TLabel", background=CARD, foreground=TEXT, font=fonts.body, **flat_card)
    style.configure("PanelBold.TLabel", background=CARD, foreground=TEXT, font=fonts.body_bold, **flat_card)
    style.configure("PanelTitle.TLabel", background=CARD, foreground=TEXT, font=fonts.subtitle, **flat_card)
    style.configure("PanelMuted.TLabel", background=CARD, foreground=MUTED, font=fonts.small, **flat_card)
    style.configure("PanelStat.TLabel", background=CARD, foreground=TEXT, font=fonts.stat, **flat_card)
    style.configure("Panel.TCheckbutton", background=CARD, font=fonts.body)
    style.configure("Switch.TCheckbutton", background=CARD, font=fonts.body)
    style.configure("Page.Switch.TCheckbutton", background=BG, font=fonts.body)
    style.configure("Treeview", rowheight=30, font=fonts.body)
    style.configure("Treeview.Heading", font=fonts.body_bold)
