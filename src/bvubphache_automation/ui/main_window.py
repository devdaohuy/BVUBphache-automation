"""Màn hình điều khiển chính: sidebar bên trái, các trang bên phải.

Dùng tkinter (có sẵn trong Python) với theme Sun Valley (sv-ttk, MIT) cho giống Windows 11.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .. import APP_NAME, __version__
from ..config import Config
from ..core.runner import FeatureView, JobRunner
from ..logs import MemoryLogHandler
from ..paths import AppPaths
from ..settings import SettingsStore
from ..userlog import UserLogEntry, UserLogHandler
from . import theme, viewmodel
from .orders_pages import DrugsPage, OrdersPage
from .pages import DevLogPage, OverviewPage, Page, SettingsPage, UserLogPage
from .widgets import Pill, SidebarItem

log = logging.getLogger(__name__)

REFRESH_MS = 1000
USER_ENTRIES_KEEP = 1000

NAV = (
    ("overview", "home", "Tổng quan", OverviewPage),
    ("orders", "orders", "Danh sách đơn pha chế", OrdersPage),
    ("drugs", "drugs", "Thuốc pha chế", DrugsPage),
    ("log", "log", "Nhật ký", UserLogPage),
    ("settings", "settings", "Cài đặt", SettingsPage),
    ("dev", "code", "Kỹ thuật", DevLogPage),
)


def open_path(path: Path) -> None:
    """Mở thư mục / file bằng chương trình mặc định của Windows."""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        messagebox.showerror(APP_NAME, f"Không mở được {path}:\n{exc}")


class MainWindow:
    def __init__(
        self,
        runner: JobRunner,
        memory_log: MemoryLogHandler,
        paths: AppPaths,
        activity_log: MemoryLogHandler | None = None,
        status_window: str = "off",
        status_window_only_running: bool = True,
        user_log: UserLogHandler | None = None,
        settings: SettingsStore | None = None,
        config: Config | None = None,
        order_store=None,
        order_sync=None,
    ):
        self.runner = runner
        self.memory_log = memory_log
        self.activity_log = activity_log
        self.user_log = user_log
        self.settings = settings
        self.config = config
        self.order_store = order_store  # orders.store.OrderStore: đơn đã đọc từ file eHospital
        self.order_sync = order_sync  # orders.ingest.OrderSync: luồng nạp file mới
        self.paths = paths
        self.printer_enabled = bool(config and config.label_printer.enabled)
        self.views: list[FeatureView] = []
        self.user_entries: list[UserLogEntry] = []
        self._user_seq = 0
        self._status_window_pos = status_window
        self._status_window_only_running = status_window_only_running
        self.status_window = None

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{__version__}")
        self.root.geometry("1180x760")
        self.root.minsize(960, 600)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.theme_name, self.fonts = theme.apply_theme(self.root)

        self._collect()
        self._build()
        self._build_status_window()
        self.show("overview")
        self._refresh()

    # ------------------------------------------------------------ bố cục
    def _build(self) -> None:
        f = self.fonts
        side = tk.Frame(self.root, bg=theme.SIDEBAR_BG, width=228)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self.root, bg=theme.BORDER, width=1).pack(side="left", fill="y")

        brand = tk.Frame(side, bg=theme.SIDEBAR_BG)
        brand.pack(fill="x", padx=18, pady=(20, 18))
        logo = tk.Label(brand, text="Rx", font=f.brand, fg="#ffffff", bg=theme.ACCENT, width=3, pady=4)
        logo.pack(side="left")
        names = tk.Frame(brand, bg=theme.SIDEBAR_BG)
        names.pack(side="left", padx=10)
        tk.Label(names, text="Pha chế BVUB", font=f.brand, bg=theme.SIDEBAR_BG, fg=theme.TEXT).pack(anchor="w")
        tk.Label(names, text="Tự động hóa", font=f.small, bg=theme.SIDEBAR_BG, fg=theme.MUTED).pack(anchor="w")

        self.nav_items: dict[str, SidebarItem] = {}
        for key, icon_name, label, _cls in NAV:
            if key == "dev":
                tk.Label(side, text="DÀNH CHO NGƯỜI PHÁT TRIỂN", font=f.caption, bg=theme.SIDEBAR_BG, fg=theme.MUTED).pack(
                    anchor="w", padx=22, pady=(18, 4)
                )
            item = SidebarItem(side, f, theme.icon(f, icon_name), label, lambda k=key: self.show(k))
            item.pack(fill="x", padx=8, pady=1)
            self.nav_items[key] = item

        foot = tk.Frame(side, bg=theme.SIDEBAR_BG)
        foot.pack(side="bottom", fill="x", padx=18, pady=16)
        self.side_pill = Pill(foot, f)
        self.side_pill.pack(anchor="w")
        tk.Label(
            foot, text=f"{socket.gethostname()}\nphiên bản {__version__}", font=f.caption, justify="left",
            bg=theme.SIDEBAR_BG, fg=theme.MUTED,
        ).pack(anchor="w", pady=(8, 0))

        self.content = ttk.Frame(self.root)
        self.content.pack(side="left", fill="both", expand=True)
        self.pages: dict[str, Page] = {key: cls(self.content, self) for key, _i, _l, cls in NAV}
        self.current = ""

    def show(self, key: str) -> None:
        if key == self.current:
            return
        if self.current:
            self.pages[self.current].pack_forget()
        self.current = key
        self.pages[key].pack(fill="both", expand=True)
        for k, item in self.nav_items.items():
            item.set_active(k == key)
        self._refresh_page()

    def _build_status_window(self) -> None:
        if self._status_window_pos == "off" or self.activity_log is None:
            return
        try:
            from .status_window import StatusWindow

            self.status_window = StatusWindow(self.root, self._status_window_pos, self._status_window_only_running)
        except Exception:  # noqa: BLE001 - cửa sổ phụ lỗi thì app vẫn chạy
            log.exception("Không mở được cửa sổ trạng thái nhỏ")
            self.status_window = None

    # ------------------------------------------------------------ dùng chung cho các trang
    open_path = staticmethod(open_path)

    def scan_khoa(self) -> tuple[list[str], list[str]]:
        from ..khoa_scan import scan_khoa

        if self.config is None:
            return [], ["không có cấu hình"]
        return scan_khoa(self.paths.export_dir, self.config.ehos_export, self.config.worker_import)

    def close_after(self, ms: int) -> None:
        """Lần lượt mở từng trang rồi tự tắt sau ms mili giây (dùng khi kiểm tra bản đóng gói).

        Trang nào lỗi thì ghi Traceback vào log để bước kiểm tra trên GitHub Actions báo hỏng.
        """
        keys = list(self.pages)
        step = max(200, ms // (len(keys) + 1))

        def visit(i: int) -> None:
            if i >= len(keys):
                self.show(keys[0])
                self.root.after(step, self.root.destroy)
                return
            try:
                self.show(keys[i])
                self.pages[keys[i]].refresh()
                log.info("Kiểm tra giao diện: trang %s mở được", keys[i])
            except Exception:  # noqa: BLE001 - ghi lại để CI báo lỗi
                log.exception("Kiểm tra giao diện: trang %s lỗi", keys[i])
            self.root.after(step, lambda: visit(i + 1))

        self.root.after(step, lambda: visit(0))

    def _on_close(self) -> None:
        if messagebox.askyesno(
            APP_NAME, "Tắt app thì máy sẽ ngừng tự động lấy file eHospital và các việc khác.\nTắt hẳn app?", icon="warning"
        ):
            self.root.destroy()

    # ------------------------------------------------------------ cập nhật
    def _collect(self) -> None:
        self.views = self.runner.snapshot()
        if self.user_log is not None:
            new = self.user_log.since(self._user_seq)
            if new:
                self._user_seq = new[-1].seq
                self.user_entries.extend(new)
                del self.user_entries[:-USER_ENTRIES_KEEP]

    def _refresh(self) -> None:
        try:
            self._collect()
            text, tone = viewmodel.overall_state(self.views, self.runner.paused)
            self.side_pill.set(text, tone)
            self._refresh_page()
        except Exception:  # noqa: BLE001 - không để lỗi hiển thị làm treo app
            log.exception("Lỗi cập nhật màn hình")
        self._refresh_status_window()
        self.root.after(REFRESH_MS, self._refresh)

    def _refresh_page(self) -> None:
        if self.current:
            self.pages[self.current].refresh()
        # Trang Kỹ thuật luôn đọc log để không bỏ sót dòng khi đang ở trang khác.
        if self.current != "dev":
            self.pages["dev"].refresh()

    def _refresh_status_window(self) -> None:
        if self.status_window is None or self.activity_log is None:
            return
        try:
            self.status_window.refresh(self.views, self.runner.paused, self.activity_log.since(0))
        except Exception:  # noqa: BLE001 - lỗi cửa sổ phụ: tắt nó đi, không làm phiền màn hình chính
            log.exception("Lỗi cửa sổ trạng thái nhỏ, đã tắt cửa sổ này")
            self.status_window.destroy()
            self.status_window = None

    def run(self) -> None:
        self.root.mainloop()
