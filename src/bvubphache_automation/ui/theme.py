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
ACCENT = "#0f6cbd"
ACCENT_SOFT = "#e6f0fa"
BG = "#f3f5f9"
CARD = "#ffffff"
BORDER = "#e1e5eb"
TEXT = "#1b1f24"
MUTED = "#5f6b7a"
# Sidebar màu xanh đậm cho nổi khung app, chữ sáng.
SIDEBAR_BG = "#15233a"
SIDEBAR_HOVER = "#1e3150"
SIDEBAR_ACTIVE = "#27406a"
SIDEBAR_TEXT = "#dfe7f2"
SIDEBAR_MUTED = "#8b9bb4"
CODE_BG = "#1f2430"
CODE_FG = "#d8dee9"
ROW_ALT = "#f7f9fc"  # nền hàng chẵn trong bảng
ROW_ORDER = "#eef4fb"  # nền hàng đơn (hàng cha) trong Danh sách đơn
ROW_WARN = "#fff6db"  # nền hàng có trường trống
SELECT_BG = "#cfe3f8"

# Màu riêng của từng trang: (màu biểu tượng trên sidebar tối, màu đậm trên nền sáng, nền nhạt)
PAGE_COLORS = {
    "overview": ("#5aa9ff", "#2563eb", "#e8f0fe"),
    "orders": ("#34d6c3", "#0d9488", "#e2f6f3"),
    "drugs": ("#c4a1ff", "#7c3aed", "#f1eafe"),
    "labels": ("#ff9f7a", "#d9480f", "#ffece4"),
    "log": ("#ffc857", "#c26a00", "#fff3dc"),
    "settings": ("#a9b8cc", "#475569", "#eef1f5"),
    "dev": ("#ff8fc4", "#c0267a", "#fde8f2"),
}

# Màu và biểu tượng của từng chức năng (thẻ ở Tổng quan): (biểu tượng, màu đậm, nền nhạt)
FEATURE_STYLES = {
    "ehos_export": ("excel", "#107c41", "#e3f3e9"),
    "worker_import": ("upload", "#0f6cbd", "#e6f0fa"),
}
FEATURE_DEFAULT = ("gear", ACCENT, ACCENT_SOFT)

# (chữ, nền) cho nhãn trạng thái
ROW_HEIGHT = 30  # chiều cao một hàng trong bảng (px)

TONES = {
    "ok": ("#0e7a2f", "#dcf5e3"),
    "running": ("#0f6cbd", "#e1eefb"),
    "warn": ("#a15c00", "#fff1cc"),
    "error": ("#c42b1c", "#fde4e4"),
    "off": ("#5f6b7a", "#eceff3"),
}
# Ký hiệu đi kèm từng tông, để phân biệt trạng thái cả khi không nhìn rõ màu.
TONE_ICONS = {"ok": "✓", "running": "▶", "warn": "!", "error": "✕", "off": "●"}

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
    "excel": ("\ue8a5", "▦"),
    "upload": ("\ue898", "⇪"),
    "gear": ("\ue713", "⚙"),
    "bolt": ("\ue945", "⚡"),
    "clock": ("\ue823", "◷"),
    "warning": ("\ue7ba", "⚠"),
    "print": ("\ue749", "⎙"),
    "keyboard": ("\ue765", "⌨"),
    "refresh": ("\ue72c", "⟳"),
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
        style.configure(name, background=BG, **flat_bg)
    style.configure("Panel.TFrame", background=CARD)
    style.configure("Panel.TLabel", background=CARD, foreground=TEXT, font=fonts.body, **flat_card)
    style.configure("PanelBold.TLabel", background=CARD, foreground=TEXT, font=fonts.body_bold, **flat_card)
    style.configure("PanelTitle.TLabel", background=CARD, foreground=TEXT, font=fonts.subtitle, **flat_card)
    style.configure("PanelMuted.TLabel", background=CARD, foreground=MUTED, font=fonts.small, **flat_card)
    style.configure("PanelStat.TLabel", background=CARD, foreground=TEXT, font=fonts.stat, **flat_card)
    style.configure("Panel.TCheckbutton", background=CARD, font=fonts.body)
    style.configure("Switch.TCheckbutton", background=CARD, font=fonts.body)
    style.configure("Page.Switch.TCheckbutton", background=BG, font=fonts.body)
    style.configure("Treeview", rowheight=ROW_HEIGHT, font=fonts.body)
    style.configure("Treeview.Heading", font=fonts.body_bold, foreground=MUTED)
    style.map("Treeview", background=[("selected", SELECT_BG)], foreground=[("selected", TEXT)])
    _flat_tree_field(style)
    _flat_tree_heading(style)
    style.configure("Chip.TLabel", background=CARD, font=fonts.small, **flat_card)


def _flat_tree_field(style: ttk.Style) -> None:
    """Nền bảng (Treeview.field) tô một màu thay vì ảnh khung bo góc của Sun Valley.

    Ảnh đó bị kéo giãn phủ cả bảng và vẽ lại mỗi bước cuộn: trên Windows một bước cuộn trang Danh sách đơn
    (325 đơn, 985 dòng) mất khoảng 60 ms, tô một màu chỉ còn khoảng 15 ms (bản 0.7.3, đo bằng tools/bench/scroll.py).
    Bảng vẫn nằm trong khung thẻ trắng nên nhìn gần như cũ. Lỗi gì thì giữ nguyên nền của theme.
    """
    try:
        if "Flat.field" not in style.element_names():
            style.element_create("Flat.field", "from", "default")
        layout = style.layout("Treeview")
        if layout and layout[0][0] == "Treeview.field":
            style.layout("Treeview", [("Flat.field", layout[0][1])] + list(layout[1:]))
        style.configure("Treeview", fieldbackground=CARD, borderwidth=0, bordercolor=CARD,
                        lightcolor=CARD, darkcolor=CARD)
    except tk.TclError:
        pass


HEADING_BG = "#eef1f6"  # nền tiêu đề cột trong bảng
HEADING_HOVER = "#e2e7ef"


def _flat_tree_heading(style: ttk.Style) -> None:
    """Tiêu đề cột của bảng tô một màu thay vì ảnh nút của Sun Valley.

    Tk vẽ lại cả tiêu đề cột ở mỗi bước cuộn; với ảnh của Sun Valley phần này chiếm phần lớn thời gian còn lại:
    trên Windows một bước cuộn trang Danh sách đơn từ khoảng 44 ms còn khoảng 15 ms (bản 0.7.3, tools/bench/scroll.py).
    Lỗi gì thì giữ nguyên tiêu đề của theme.
    """
    try:
        if "Flat.Treeheading.cell" not in style.element_names():
            style.element_create("Flat.Treeheading.cell", "from", "default")
        for name in ("Heading", "Treeview.Heading"):
            layout = style.layout(name)
            if layout and layout[0][0] == "Treeheading.cell":
                style.layout(name, [("Flat.Treeheading.cell", layout[0][1])] + list(layout[1:]))
        style.configure("Treeview.Heading", background=HEADING_BG, relief="flat", borderwidth=0, padding=(8, 6))
        style.map("Treeview.Heading", background=[("pressed", HEADING_HOVER), ("active", HEADING_HOVER)],
                  relief=[("pressed", "flat"), ("active", "flat")])
    except tk.TclError:
        pass
