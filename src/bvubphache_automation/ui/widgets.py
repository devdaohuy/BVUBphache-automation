"""Các khối giao diện dùng chung: thẻ, nhãn trạng thái, biểu tượng màu, nút sidebar, thông báo nổi, hiệu ứng."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from . import theme
from .colors import blend, count_steps, ease_out

FRAME_MS = 16  # ~60 khung hình/giây cho hiệu ứng ngắn


_UNSET = object()


def put(widget: tk.Misc, **options) -> None:
    """configure() nhưng chỉ gửi tùy chọn có giá trị khác lần put() trước, để cập nhật mỗi giây không vẽ lại thừa.
    Tùy chọn nào đã đặt bằng put() thì mọi chỗ khác cũng phải đặt bằng put()."""
    last = widget.__dict__.setdefault("_put_options", {})
    changed = {k: v for k, v in options.items() if last.get(k, _UNSET) != v}
    if changed:
        widget.configure(**changed)
        last.update(changed)


def animate(widget: tk.Misc, duration_ms: int, step: Callable[[float], None], done: Callable[[], None] | None = None):
    """Chạy step(t) với t từ 0 tới 1 (đã làm chậm dần) trong duration_ms. Trả về hàm hủy."""
    frames = max(1, duration_ms // FRAME_MS)
    state = {"job": None, "i": 0}

    def tick() -> None:
        state["i"] += 1
        try:
            step(ease_out(state["i"] / frames))
        except tk.TclError:
            return  # widget đã bị hủy
        if state["i"] < frames:
            state["job"] = widget.after(FRAME_MS, tick)
        else:
            state["job"] = None
            if done:
                done()

    def cancel() -> None:
        if state["job"] is not None:
            try:
                widget.after_cancel(state["job"])
            except tk.TclError:
                pass
            state["job"] = None

    state["job"] = widget.after(0, tick)
    return cancel


class Card(tk.Frame):
    """Khung nền trắng, viền mảnh. Nội dung đặt vào .body. accent: vạch màu bên trái."""

    def __init__(self, master: tk.Misc, padding: int = 16, accent: str | None = None, **kw):
        super().__init__(
            master, bg=theme.CARD, highlightbackground=theme.BORDER, highlightcolor=theme.BORDER, highlightthickness=1, **kw
        )
        if accent:
            self.strip = tk.Frame(self, bg=accent, width=4)
            self.strip.pack(side="left", fill="y")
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
        kw.setdefault("bg", theme.CARD)
        kw.setdefault("fg", getattr(theme, color))
        super().__init__(master, text=text, bd=0, padx=padding, pady=padding, **({"font": font} if font else {}), **kw)


class IconBadge(tk.Canvas):
    """Ô vuông bo góc có nền nhạt và biểu tượng màu đậm."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, icon_name: str, color: str, soft: str,
                 size: int = 34, bg: str = theme.CARD, font_size: int = 13):
        super().__init__(master, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        r = size // 4
        s = size - 1
        pts = [r, 0, s - r, 0, s, 0, s, r, s, s - r, s, s, s - r, s, r, s, 0, s, 0, s - r, 0, r, 0, 0]
        self.shape = self.create_polygon(pts, smooth=True, fill=soft, outline="")
        family = fonts.icon_family or fonts.family
        self.glyph = self.create_text(size / 2, size / 2, text=theme.icon(fonts, icon_name), fill=color,
                                      font=(family, font_size))

    def set_colors(self, color: str, soft: str) -> None:
        self.itemconfigure(self.shape, fill=soft)
        self.itemconfigure(self.glyph, fill=color)


class Pill(tk.Label):
    """Nhãn trạng thái bo tròn: ký hiệu + chữ màu trên nền nhạt. Tông "running" thì chữ nhịp nhàng."""

    PULSE_MS = 90

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, text: str = "", tone: str = "off", **kw):
        super().__init__(master, text=text, font=fonts.small, padx=10, pady=3, bd=0, **kw)
        self._text = None
        self._tone = None
        self._phase = 0
        self._job = None
        self.set(text, tone)

    def set(self, text: str, tone: str) -> None:
        if text == self._text and tone == self._tone:
            return
        self._text, self._tone = text, tone
        fg, bg = theme.TONES.get(tone, theme.TONES["off"])
        self.configure(text=f"{theme.TONE_ICONS.get(tone, '●')}  {text}", fg=fg, bg=bg)
        if tone == "running" and self._job is None:
            self._pulse()
        elif tone != "running" and self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def _pulse(self) -> None:
        # Chữ nhạt dần rồi đậm lại (chu kỳ ~1,8 giây): thấy ngay app đang làm việc.
        fg, bg = theme.TONES["running"]
        self._phase = (self._phase + 1) % 20
        t = abs(10 - self._phase) / 10
        try:
            self.configure(fg=blend(bg, fg, 0.35 + 0.65 * t))
            self._job = self.after(self.PULSE_MS, self._pulse)
        except tk.TclError:
            self._job = None


class Chip(tk.Frame):
    """Ô nhỏ "nhãn  giá trị" nằm trên một hàng, nền nhạt theo tông."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, label: str, value: str, tone: str = "off"):
        fg, soft = theme.TONES.get(tone, theme.TONES["off"])
        if tone == "off":
            fg, soft = theme.TEXT, "#f1f3f6"
        super().__init__(master, bg=soft)
        self._label = tk.Label(self, text=label, font=fonts.caption, bg=soft, fg=theme.MUTED)
        self._label.pack(side="left", padx=(8, 4), pady=3)
        self._value = tk.Label(self, text=value, font=fonts.body_bold, bg=soft, fg=fg)
        self._value.pack(side="left", padx=(0, 8), pady=3)

    def set(self, label: str, value: str, tone: str = "off") -> None:
        fg, soft = theme.TONES.get(tone, theme.TONES["off"])
        if tone == "off":
            fg, soft = theme.TEXT, "#f1f3f6"
        put(self, bg=soft)
        put(self._label, text=label, bg=soft)
        put(self._value, text=value, bg=soft, fg=fg)

    def needed_width(self) -> int:
        """Bề rộng cần cho ô. Tính từ hai nhãn (tkinter biết ngay khi đổi chữ), khỏi phải ép tính lại cả màn hình."""
        return self._label.winfo_reqwidth() + self._value.winfo_reqwidth() + 8 + 4 + 8


class SidebarItem(tk.Frame):
    """Một mục trên sidebar tối: biểu tượng màu riêng, đổi nền mượt khi rê chuột, vạch màu khi đang chọn."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, glyph: str, text: str, command: Callable[[], None],
                 color: str = theme.ACCENT):
        super().__init__(master, bg=theme.SIDEBAR_BG, cursor="hand2")
        self.fonts = fonts
        self.command = command
        self.color = color
        self.active = False
        self._bg = theme.SIDEBAR_BG
        self._cancel = None
        self.bar = tk.Frame(self, bg=theme.SIDEBAR_BG, width=4)
        self.bar.pack(side="left", fill="y", pady=6)
        self.icon = tk.Label(self, text=glyph, font=fonts.icon, width=2, bg=theme.SIDEBAR_BG, fg=color)
        self.icon.pack(side="left", padx=(10, 8), pady=9)
        self.label = tk.Label(self, text=text, font=fonts.body, bg=theme.SIDEBAR_BG, fg=theme.SIDEBAR_TEXT, anchor="w")
        self.label.pack(side="left", fill="x", expand=True)
        for w in (self, self.icon, self.label, self.bar):
            w.bind("<Button-1>", lambda _e: self.command())
            w.bind("<Enter>", lambda _e: self._paint(hover=True))
            w.bind("<Leave>", lambda _e: self._paint(hover=False))

    def set_active(self, active: bool) -> None:
        self.active = active
        self._paint(hover=False, instant=True)

    def _target(self, hover: bool) -> str:
        if self.active:
            return theme.SIDEBAR_ACTIVE
        return theme.SIDEBAR_HOVER if hover else theme.SIDEBAR_BG

    def _set_bg(self, bg: str) -> None:
        self._bg = bg
        for w in (self, self.icon, self.label):
            w.configure(bg=bg)
        if not self.active:
            self.bar.configure(bg=bg)

    def _paint(self, hover: bool, instant: bool = False) -> None:
        target = self._target(hover)
        self.bar.configure(bg=self.color if self.active else self._bg)
        self.label.configure(
            fg="#ffffff" if self.active else theme.SIDEBAR_TEXT,
            font=self.fonts.body_bold if self.active else self.fonts.body,
        )
        if self._cancel:
            self._cancel()
            self._cancel = None
        if instant:
            self._set_bg(target)
            return
        start = self._bg
        self._cancel = animate(self, 140, lambda t: self._set_bg(blend(start, target, t)))


class Toast:
    """Thông báo nổi ở góc dưới phải cửa sổ, trượt lên rồi tự ẩn."""

    SHOW_MS = 4000
    BG = "#1f2a37"

    def __init__(self, root: tk.Tk, fonts: theme.Fonts):
        self.root = root
        self.frame = tk.Frame(root, bg=self.BG)
        self.strip = tk.Frame(self.frame, bg=theme.ACCENT, width=5)
        self.strip.pack(side="left", fill="y")
        box = tk.Frame(self.frame, bg=self.BG)
        box.pack(side="left", padx=14, pady=10)
        self.title = tk.Label(box, text="", font=fonts.body_bold, bg=self.BG, fg="#ffffff", anchor="w")
        self.title.pack(anchor="w")
        self.sub = tk.Label(box, text="", font=fonts.small, bg=self.BG, fg="#c9d4e1", anchor="w")
        self.sub.pack(anchor="w")
        self._hide_job = None
        self._cancel = None

    def show(self, title: str, sub: str = "", tone: str = "running") -> None:
        self.strip.configure(bg={"ok": "#3ccf73", "warn": "#f5b041", "error": "#ff6b5e"}.get(tone, "#4aa3ff"))
        self.title.configure(text=title)
        self.sub.configure(text=sub)
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
        if self._cancel:
            self._cancel()
        self.frame.place(relx=1.0, rely=1.0, anchor="se", x=-24, y=60)
        self.frame.lift()
        self._cancel = animate(self.frame, 240, lambda t: self.frame.place_configure(y=int(60 - 84 * t)))
        self._hide_job = self.root.after(self.SHOW_MS, self.hide)

    def hide(self) -> None:
        self._hide_job = None
        if self._cancel:
            self._cancel()
        self._cancel = animate(self.frame, 200, lambda t: self.frame.place_configure(y=int(-24 + 100 * t)),
                               done=self.frame.place_forget)


class CountLabel(CardLabel):
    """Nhãn số: khi số đổi thì chạy dần tới số mới."""

    def set_value(self, value: str, fg: str | None = None) -> None:
        if fg:
            self.configure(fg=fg)
        old = self.cget("text")
        if not (old.isdigit() and value.isdigit() and old != value):
            self.configure(text=value)
            return
        seq = count_steps(int(old), int(value), 12)

        def step(i: int = 0) -> None:
            if i < len(seq):
                try:
                    self.configure(text=str(seq[i]))
                    self.after(30, lambda: step(i + 1))
                except tk.TclError:
                    pass

        step()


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
