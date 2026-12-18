"""Cửa sổ trạng thái nhỏ, luôn nằm trên cùng ở một góc màn hình.

Cho người dùng biết app đang mở, đang chạy bước nào. Cửa sổ:
  - không có thanh tiêu đề, không hiện trên taskbar, không lấy focus;
  - cho chuột bấm XUYÊN QUA (click-through). App bấm chuột thật vào eHospital, có khi đúng góc màn hình
    (ví dụ nút Save của hộp lưu file ở góc dưới phải), nên cửa sổ này không được chặn cú bấm.
"""

from __future__ import annotations

import logging
import sys
import tkinter as tk
from datetime import datetime
from typing import Sequence

from .. import APP_NAME
from ..core.feature import Status
from ..core.runner import FeatureView
from ..logs import LogEntry
from .status_view import AutoHide, finished_headline, hotkey_line, recent_lines, summarize

log = logging.getLogger(__name__)

WIDTH = 410
HEIGHT = 170
MARGIN = 8
LINES = 4
LINE_WIDTH = 62
BG = "#1e2a33"
FG = "#e8eef2"
FG_DIM = "#9fb0bc"
TOPMOST_EVERY_S = 30
# Đặt ở góc trên thì thụt xuống dưới thanh tiêu đề + thanh tab của eHospital (cao ~57 px khi phóng to),
# để không che nút đóng/thu nhỏ và các tab. App không bấm gì ở vùng góc trên bên phải.
TOP_CLEAR = 64
LINGER_S = 15
FLASH_S = 5  # bấm phím tắt: hiện kết quả trong mấy giây
BAR_MS = 40  # thanh chạy khi app đang thao tác
BAR_BG = "#2a3a46"
FOOT_BG = "#17222a"

# Windows API
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x2
SPI_GETWORKAREA = 0x0030
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010


def work_area(root: tk.Misc) -> tuple[int, int, int, int]:
    """Vùng màn hình không tính taskbar (trái, trên, phải, dưới)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right, rect.bottom
        except Exception:  # noqa: BLE001
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 40


def corner_xy(position: str, area: tuple[int, int, int, int], w: int = WIDTH, h: int = HEIGHT) -> tuple[int, int]:
    left, top, right, bottom = area
    x = right - w - MARGIN if position.endswith("right") else left + MARGIN
    y = bottom - h - MARGIN if position.startswith("bottom") else top + TOP_CLEAR
    return x, y


class StatusWindow:
    def __init__(self, root: tk.Tk, position: str = "top-right", only_running: bool = True):
        self.root = root
        self.position = position
        self._blink = False
        self._last_topmost = 0.0
        self._shown = False
        self.autohide = AutoHide(only_running=only_running, linger_s=LINGER_S)
        self._hotkey_label = ""
        self._hotkey_error = ""
        self._flash: tuple[str, str, float] | None = None
        self._bar_job = None
        self._bar_pos = 0.0
        self._color = FG

        win = tk.Toplevel(root)
        self.win = win
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=BG)
        win.attributes("-topmost", True)

        # Vạch màu bên trái đổi theo trạng thái (xanh dương: đang chạy, xanh lá: chờ, cam: tạm dừng, đỏ: lỗi).
        self.stripe = tk.Frame(win, bg=FG_DIM, width=5)
        self.stripe.pack(side="left", fill="y")
        main = tk.Frame(win, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        top = tk.Frame(main, bg=BG)
        top.pack(fill="x", padx=8, pady=(6, 0))
        self.dot = tk.Label(top, text="●", bg=BG, fg=FG, font=("Segoe UI", 11))
        self.dot.pack(side="left")
        tk.Label(top, text=APP_NAME, bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
        self.clock = tk.Label(top, text="", bg=BG, fg=FG_DIM, font=("Segoe UI", 9))
        self.clock.pack(side="right")

        # Thanh chạy qua lại khi app đang thao tác eHospital.
        self.bar = tk.Canvas(main, height=3, bg=BAR_BG, highlightthickness=0, bd=0)
        self.bar.pack(fill="x", padx=8, pady=(3, 2))
        self.bar_seg = self.bar.create_rectangle(0, 0, 0, 3, fill=BAR_BG, outline="")

        self.headline = tk.Label(main, text="", bg=BG, fg=FG, font=("Segoe UI", 9, "bold"), anchor="w")
        self.headline.pack(fill="x", padx=8)

        self.lines = tk.Label(
            main, text="", bg=BG, fg=FG_DIM, font=("Consolas", 8), anchor="nw", justify="left", height=LINES
        )
        self.lines.pack(fill="both", expand=True, padx=8, pady=(2, 4))

        foot = tk.Frame(main, bg=FOOT_BG)
        foot.pack(fill="x", side="bottom")
        self.foot = tk.Label(foot, text="", bg=FOOT_BG, fg=FG_DIM, font=("Segoe UI", 8, "bold"), anchor="w")
        self.foot.pack(fill="x", padx=8, pady=3)

        x, y = corner_xy(position, work_area(root))
        win.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        if not only_running:
            self._show()

    def _show(self) -> None:
        self.win.deiconify()
        self.win.update_idletasks()
        self._make_click_through()  # đặt lại mỗi lần hiện cho chắc
        self._last_topmost = 0.0
        self._shown = True

    def _hide(self) -> None:
        self.win.withdraw()
        self._shown = False

    def _hwnd(self) -> int:
        return int(self.win.wm_frame(), 16)

    def _make_click_through(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = self._hwnd()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            user32.SetLayeredWindowAttributes(hwnd, 0, int(255 * 0.9), LWA_ALPHA)
        except Exception as exc:  # noqa: BLE001
            log.debug("Không đặt được cửa sổ trạng thái bấm xuyên: %s", exc)

    def _keep_on_top(self, now: datetime) -> None:
        """Một số cửa sổ (hộp thoại) có thể nổi lên trên; định kỳ đưa lại lên trên cùng, không lấy focus."""
        ts = now.timestamp()
        if ts - self._last_topmost < TOPMOST_EVERY_S or sys.platform != "win32":
            return
        self._last_topmost = ts
        try:
            import ctypes

            ctypes.windll.user32.SetWindowPos(
                self._hwnd(), HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            )
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ phím tắt
    def set_hotkey(self, label: str, error: str = "") -> None:
        self._hotkey_label = label
        self._hotkey_error = error

    def flash(self, text: str, enabled: bool) -> None:
        """Vừa bấm phím tắt: hiện cửa sổ vài giây với dòng kết quả (kể cả khi đang ẩn vì không chạy)."""
        now = datetime.now().timestamp()
        self._flash = (text, "#4cd07d" if enabled else "#f5b041", now + FLASH_S)
        self.autohide.poke(now, FLASH_S)

    # ------------------------------------------------------------ thanh chạy
    def _run_bar(self, running: bool) -> None:
        if running and self._bar_job is None:
            self._bar_tick()
        elif not running and self._bar_job is not None:
            self.win.after_cancel(self._bar_job)
            self._bar_job = None
            self.bar.coords(self.bar_seg, 0, 0, 0, 3)

    def _bar_tick(self) -> None:
        try:
            w = max(1, self.bar.winfo_width())
            seg = w * 0.28
            self._bar_pos = (self._bar_pos + 0.022) % 1.0
            x = -seg + (w + seg) * self._bar_pos
            self.bar.coords(self.bar_seg, x, 0, x + seg, 3)
            self.bar.itemconfigure(self.bar_seg, fill=self._color)
            self._bar_job = self.win.after(BAR_MS, self._bar_tick)
        except tk.TclError:
            self._bar_job = None

    def refresh(
        self, views: Sequence[FeatureView], paused: bool, activity: Sequence[LogEntry], export_enabled: bool | None = None
    ) -> None:
        now = datetime.now()
        summary = summarize(views, paused, now)
        visible = self.autohide.update(summary.running, now.timestamp())
        if not visible:
            if self._shown:
                self._hide()
            self._run_bar(False)
            return
        if not self._shown:
            self._show()
        headline, color = summary.headline, summary.color
        if self.autohide.lingering and self.autohide.finished_at is not None:
            failed = any(v.status in (Status.ERROR, Status.ALERT) for v in views)
            headline, color = finished_headline(failed, datetime.fromtimestamp(self.autohide.finished_at))
        if self._flash is not None:
            if now.timestamp() < self._flash[2]:
                headline, color = self._flash[0], self._flash[1]
            else:
                self._flash = None
        self.headline.configure(text=headline, fg=color)
        self._color = summary.color
        self.stripe.configure(bg=summary.color)
        self._run_bar(summary.running)
        foot, foot_color = hotkey_line(self._hotkey_label, export_enabled, self._hotkey_error)
        self.foot.configure(text=foot, fg=foot_color)
        # Chấm tròn nhấp nháy khi đang chạy, đứng yên khi chờ; đồng hồ chạy từng giây cho biết app còn sống.
        self._blink = not self._blink if summary.running else False
        self.dot.configure(fg=summary.color if not self._blink else BG)
        self.clock.configure(text=f"{now:%H:%M:%S}")
        lines = recent_lines(activity, LINES, LINE_WIDTH)
        self.lines.configure(text="\n".join(lines) if lines else "Chưa có hoạt động.")
        self._keep_on_top(now)

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except tk.TclError:
            pass
