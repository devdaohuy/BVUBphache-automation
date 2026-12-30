"""Màn hình điều khiển chính: sidebar bên trái, các trang bên phải.

Dùng tkinter (có sẵn trong Python) với theme Sun Valley (sv-ttk, MIT) cho giống Windows 11.
"""

from __future__ import annotations

import logging
import os
import queue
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
from .labels_page import LabelsPage
from .loader import PageLoader
from .orders_pages import DrugsPage, OrdersPage
from .pages import DevLogPage, OverviewPage, Page, SettingsPage, UserLogPage
from .status_view import toggle_message
from .widgets import Pill, SidebarItem, Toast, put

log = logging.getLogger(__name__)

REFRESH_MS = 1000
HOTKEY_POLL_MS = 100
EXPORT_KEY = "ehos_export"  # chức năng phím tắt bật/tắt
USER_ENTRIES_KEEP = 1000
WARM_FIRST_MS = 400  # mở app xong bao lâu thì bắt đầu dựng sẵn các trang chưa mở
WARM_STEP_MS = 60  # nghỉ giữa hai trang để vẫn bấm được trong lúc dựng
# Luồng nền (đọc file Excel, xét in nhãn) phải nhường cho màn hình sau chừng này giây. Python mặc định 0,005: mỗi lệnh
# vẽ của tkinter chờ tới 5 ms, một bảng vài trăm lệnh thành đứng vài giây đúng lúc app đang đọc file.
SWITCH_INTERVAL = 0.0005

NAV = (
    ("overview", "home", "Tổng quan", OverviewPage),
    ("orders", "orders", "Danh sách đơn pha chế", OrdersPage),
    ("drugs", "drugs", "Thuốc pha chế", DrugsPage),
    ("labels", "print", "In nhãn", LabelsPage),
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
        hotkey_export: str = "",
        auto_printer=None,
        print_loop=None,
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
        self.auto_printer = auto_printer  # printing.auto_print.AutoPrinter: in nhãn theo đơn
        self.print_loop = print_loop  # printing.auto_print.AutoPrintLoop: luồng in nhãn
        self.views: list[FeatureView] = []
        self.user_entries: list[UserLogEntry] = []
        self._user_seq = 0
        self._status_window_pos = status_window
        self._status_window_only_running = status_window_only_running
        self.status_window = None
        # Phím tắt bật/tắt tự xuất Excel
        self.hotkey = None  # hotkey.Hotkey
        self.hotkey_label = ""
        self.hotkey_error = ""
        self._global_hotkey = None
        self._hotkey_queue: queue.Queue[str] = queue.Queue()
        self._parse_hotkey(hotkey_export)

        sys.setswitchinterval(min(sys.getswitchinterval(), SWITCH_INTERVAL))
        self.root = tk.Tk()
        self.loader = PageLoader(self.root)  # luồng nạp dữ liệu cho các trang
        self.root.title(f"{APP_NAME} v{__version__}")
        self.root.geometry("1280x800")
        self.root.minsize(1000, 640)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.theme_name, self.fonts = theme.apply_theme(self.root)

        self._collect()
        self._build()
        self.toast = Toast(self.root, self.fonts)
        self._build_status_window()
        self._start_hotkey()
        self.show("overview")
        self._refresh()
        self.root.after(WARM_FIRST_MS, self._warm_pages)

    @property
    def printer_enabled(self) -> bool:
        """In nhãn tự động đang bật (config.toml hoặc công tắc trong trang In nhãn) và đã có máy in."""
        if self.auto_printer is not None:
            return bool(self.auto_printer.printing_on)
        return bool(self.config and self.config.label_printer.enabled and self.config.label_printer.printer_name)

    # ------------------------------------------------------------ bố cục
    def _build(self) -> None:
        f = self.fonts
        side = tk.Frame(self.root, bg=theme.SIDEBAR_BG, width=228)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self.root, bg=theme.BORDER, width=1).pack(side="left", fill="y")

        brand = tk.Frame(side, bg=theme.SIDEBAR_BG)
        brand.pack(fill="x", padx=18, pady=(20, 18))
        logo = tk.Canvas(brand, width=40, height=40, bg=theme.SIDEBAR_BG, highlightthickness=0)
        logo.create_oval(1, 1, 39, 39, fill="#2f80ed", outline="")
        logo.create_oval(5, 5, 35, 35, fill="#1f6fd8", outline="")
        logo.create_text(20, 20, text="Rx", fill="#ffffff", font=f.brand)
        logo.pack(side="left")
        names = tk.Frame(brand, bg=theme.SIDEBAR_BG)
        names.pack(side="left", padx=10)
        tk.Label(names, text="Pha chế BVUB", font=f.brand, bg=theme.SIDEBAR_BG, fg="#ffffff").pack(anchor="w")
        tk.Label(names, text="Tự động hóa", font=f.small, bg=theme.SIDEBAR_BG, fg=theme.SIDEBAR_MUTED).pack(anchor="w")

        self.nav_items: dict[str, SidebarItem] = {}
        for key, icon_name, label, _cls in NAV:
            if key == "dev":
                tk.Label(side, text="DÀNH CHO NGƯỜI PHÁT TRIỂN", font=f.caption, bg=theme.SIDEBAR_BG,
                         fg=theme.SIDEBAR_MUTED).pack(anchor="w", padx=22, pady=(18, 4))
            color = theme.PAGE_COLORS.get(key, theme.PAGE_COLORS["overview"])[0]
            item = SidebarItem(side, f, theme.icon(f, icon_name), label, lambda k=key: self.show(k), color=color)
            item.pack(fill="x", padx=8, pady=1)
            self.nav_items[key] = item

        foot = tk.Frame(side, bg=theme.SIDEBAR_BG)
        foot.pack(side="bottom", fill="x", padx=18, pady=16)
        self.side_pill = Pill(foot, f)
        self.side_pill.pack(anchor="w")
        if self.hotkey_label:
            self.side_hotkey = tk.Label(foot, text="", font=f.small, bg=theme.SIDEBAR_BG, fg=theme.SIDEBAR_TEXT,
                                        justify="left", anchor="w")
            self.side_hotkey.pack(anchor="w", pady=(10, 0))
        else:
            self.side_hotkey = None
        tk.Label(
            foot, text=f"{socket.gethostname()}\nphiên bản {__version__}", font=f.caption, justify="left",
            bg=theme.SIDEBAR_BG, fg=theme.SIDEBAR_MUTED,
        ).pack(anchor="w", pady=(8, 0))

        self.content = ttk.Frame(self.root)
        self.content.pack(side="left", fill="both", expand=True)
        self.pages: dict[str, Page] = {key: cls(self.content, self) for key, _i, _l, cls in NAV}
        self.current = ""

    def show(self, key: str) -> None:
        """Chuyển trang. Các trang dựng một lần lúc mở app và giữ nguyên: trang mới đặt đè lên trang cũ rồi mới cất
        trang cũ, nên không lộ nền trống và không phải xếp lại bố cục. Dữ liệu mới (nếu có) nạp sau ở luồng nền."""
        if key == self.current:
            return
        previous, self.current = self.current, key
        page = self.pages[key]
        page.place(x=0, y=0, relwidth=1, relheight=1)
        page.lift()
        if previous:
            self.pages[previous].place_forget()
        for k, item in self.nav_items.items():
            if item.active != (k == key):
                item.set_active(k == key)
        page.refresh()

    def _warm_pages(self, keys: list[str] | None = None) -> None:
        """Dựng sẵn từng trang ở phía sau trang đang xem, để lần bấm đầu tiên cũng hiện ngay."""
        if keys is None:
            keys = [k for k in self.pages if k != self.current]
        if not keys:
            return
        key, rest = keys[0], keys[1:]
        page = self.pages[key]
        try:
            if key != self.current and not page.winfo_ismapped():
                page.place(x=0, y=0, relwidth=1, relheight=1)
                page.lower(self.pages[self.current])
                page.refresh()
                self.root.update_idletasks()
                page.place_forget()
        except Exception:  # noqa: BLE001 - dựng sẵn không được thì lúc bấm mới dựng
            log.exception("Không dựng sẵn được trang %s", key)
        self.root.after(WARM_STEP_MS, lambda: self._warm_pages(rest))

    def page_ready(self, key: str) -> bool:
        """Trang đang hiện và đã có dữ liệu mới nhất (công cụ đo và chụp ảnh dùng để biết lúc nào xong)."""
        return self.current == key and self.pages[key].is_current

    def _build_status_window(self) -> None:
        if self._status_window_pos == "off" or self.activity_log is None:
            return
        try:
            from .status_window import StatusWindow

            self.status_window = StatusWindow(self.root, self._status_window_pos, self._status_window_only_running)
            self.status_window.set_hotkey(self.hotkey_label, self.hotkey_error)
        except Exception:  # noqa: BLE001 - cửa sổ phụ lỗi thì app vẫn chạy
            log.exception("Không mở được cửa sổ trạng thái nhỏ")
            self.status_window = None

    # ------------------------------------------------------------ phím tắt bật/tắt tự xuất Excel
    def _parse_hotkey(self, text: str) -> None:
        from ..hotkey import HotkeyError, parse_hotkey

        try:
            self.hotkey = parse_hotkey(text)
        except HotkeyError as exc:
            log.error("Phím tắt %r viết sai: %s", text, exc)
            self.hotkey = None
        if self.hotkey is not None and self.runner.has_feature(EXPORT_KEY):
            self.hotkey_label = self.hotkey.label

    def _start_hotkey(self) -> None:
        if self.hotkey is None or not self.hotkey_label:
            return
        # Khi cửa sổ app đang được chọn: bắt phím bằng tkinter (máy không phải Windows cũng chạy được).
        self.root.bind_all(self.hotkey.tk_sequence, lambda _e: self._hotkey_queue.put("app"))
        from ..hotkey import GlobalHotkey

        gh = GlobalHotkey(self.hotkey, lambda: self._hotkey_queue.put("global"))
        if gh.supported:
            if gh.start():
                self._global_hotkey = gh
                log.info("Phím tắt %s: bật/tắt tự xuất Excel (bấm được cả khi đang ở eHospital)", self.hotkey_label)
            else:
                self.hotkey_error = gh.error
                log.warning("Không đăng ký được phím tắt %s: %s", self.hotkey_label, gh.error)
                from ..userlog import WARN, user_event

                # Lý do kỹ thuật (mã lỗi Windows) chỉ ở log kỹ thuật bên trên.
                user_event(WARN, f"Phím tắt {self.hotkey_label} không dùng được khi đang ở eHospital "
                           "(có thể chương trình khác đã dùng phím này)",
                           advice="Vẫn bật / tắt được bằng nút trên app. Muốn dùng phím khác thì báo người phụ trách app.")
                if self.status_window is not None:
                    self.status_window.set_hotkey(self.hotkey_label, self.hotkey_error)
        self.root.after(HOTKEY_POLL_MS, self._poll_hotkey)

    def _poll_hotkey(self) -> None:
        pressed = False
        try:
            while True:
                self._hotkey_queue.get_nowait()
                pressed = True
        except queue.Empty:
            pass
        if pressed:
            self.toggle_export()
        self.root.after(HOTKEY_POLL_MS, self._poll_hotkey)

    def toggle_export(self, source: str = "") -> None:
        """Bật/tắt chức năng Lấy file Excel từ eHospital và báo cho người dùng thấy ngay."""
        if not self.runner.has_feature(EXPORT_KEY):
            return
        try:
            running = self.runner.is_running(EXPORT_KEY)
            enabled = self.runner.toggle(EXPORT_KEY, source or f"phím tắt {self.hotkey_label}")
            title, sub = toggle_message(enabled, self.hotkey_label, running, self.runner.paused)
            self.toast.show(title, sub, "ok" if enabled else "warn")
            if self.status_window is not None:
                self.status_window.flash(title, enabled)
            self._refresh_now()
        except Exception:  # noqa: BLE001
            log.exception("Lỗi bật/tắt tự xuất Excel bằng phím tắt")

    def export_enabled(self) -> bool | None:
        return self.runner.is_enabled(EXPORT_KEY) if self.runner.has_feature(EXPORT_KEY) else None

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

    def _refresh_now(self) -> None:
        self._collect()
        self._refresh_page()
        self._refresh_sidebar()
        self._refresh_status_window()

    def _refresh_sidebar(self) -> None:
        text, tone = viewmodel.overall_state(self.views, self.runner.paused)
        self.side_pill.set(text, tone)
        if self.side_hotkey is not None:
            on = self.export_enabled()
            state = "đang BẬT" if on else "đang TẮT"
            put(
                self.side_hotkey, text=f"⌨ {self.hotkey_label}\nTự xuất Excel {state}", fg="#7ee2a8" if on else "#ffc857"
            )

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
            self._refresh_sidebar()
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
            self.status_window.refresh(
                self.views, self.runner.paused, self.activity_log.since(0), self.export_enabled()
            )
        except Exception:  # noqa: BLE001 - lỗi cửa sổ phụ: tắt nó đi, không làm phiền màn hình chính
            log.exception("Lỗi cửa sổ trạng thái nhỏ, đã tắt cửa sổ này")
            self.status_window.destroy()
            self.status_window = None

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self.loader.stop()
            if self._global_hotkey is not None:
                self._global_hotkey.stop()
