"""Màn hình điều khiển chính (tkinter, có sẵn trong Python, không cần cài thêm)."""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from .. import APP_NAME, __version__
from ..core.feature import Status
from ..core.runner import FeatureView, JobRunner
from ..logs import MemoryLogHandler
from ..paths import AppPaths

log = logging.getLogger(__name__)

REFRESH_MS = 1000
MAX_LOG_LINES = 1500

STATUS_COLORS = {
    Status.OK: "#1b7f3b",
    Status.RUNNING: "#1f5fbf",
    Status.ERROR: "#c0392b",
    Status.ALERT: "#c0392b",
    Status.NOT_CONFIGURED: "#b9770e",
    Status.DISABLED: "#7f8c8d",
    Status.IDLE: "#333333",
}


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


def fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "-"
    if dt.date() == datetime.now().date():
        return f"{dt:%H:%M:%S}"
    return f"{dt:%d/%m %H:%M}"


class MainWindow:
    def __init__(
        self,
        runner: JobRunner,
        memory_log: MemoryLogHandler,
        paths: AppPaths,
        activity_log: MemoryLogHandler | None = None,
        status_window: str = "off",
        status_window_only_running: bool = True,
    ):
        self.runner = runner
        self.memory_log = memory_log
        self.activity_log = activity_log
        self.paths = paths
        self._last_seq = 0
        self._status_window_pos = status_window
        self._status_window_only_running = status_window_only_running
        self.status_window = None

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{__version__}")
        self.root.geometry("1050x640")
        self.root.minsize(820, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        style.configure("State.TLabel", font=("Segoe UI", 11, "bold"))
        style.configure("Treeview", rowheight=26, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

        self._build_header()
        self._build_features()
        self._build_log()
        self._build_statusbar()
        self._build_status_window()
        self._refresh()

    def _build_status_window(self) -> None:
        if self._status_window_pos == "off" or self.activity_log is None:
            return
        try:
            from .status_window import StatusWindow

            self.status_window = StatusWindow(self.root, self._status_window_pos, self._status_window_only_running)
        except Exception:  # noqa: BLE001 - cửa sổ phụ lỗi thì app vẫn chạy
            log.exception("Không mở được cửa sổ trạng thái nhỏ")
            self.status_window = None

    # ------------------------------------------------------------ bố cục

    def _build_header(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text=f"{APP_NAME}", style="Title.TLabel").pack(side="left")
        ttk.Label(bar, text=f"  phiên bản {__version__}").pack(side="left")

        self.btn_pause = ttk.Button(bar, text="Tạm dừng", command=self.runner.pause)
        self.btn_pause.pack(side="right", padx=4)
        self.btn_resume = ttk.Button(bar, text="Chạy theo lịch", command=self.runner.resume)
        self.btn_resume.pack(side="right", padx=4)
        self.lbl_state = ttk.Label(bar, text="", style="State.TLabel")
        self.lbl_state.pack(side="right", padx=12)

    def _build_features(self) -> None:
        box = ttk.LabelFrame(self.root, text="Chức năng", padding=8)
        box.pack(fill="x", padx=10)

        columns = ("name", "enabled", "status", "last_run", "next_run", "message")
        self.tree = ttk.Treeview(box, columns=columns, show="headings", height=4, selectmode="browse")
        headings = {
            "name": ("Chức năng", 190),
            "enabled": ("Bật", 50),
            "status": ("Trạng thái", 120),
            "last_run": ("Lần chạy gần nhất", 130),
            "next_run": ("Lần chạy tới", 110),
            "message": ("Kết quả", 420),
        }
        for col, (text, width) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w", stretch=(col == "message"))
        for status, color in STATUS_COLORS.items():
            self.tree.tag_configure(status.name, foreground=color)
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_detail())

        actions = ttk.Frame(box, padding=(0, 6, 0, 0))
        actions.pack(fill="x")
        ttk.Button(actions, text="Chạy ngay", command=self._run_selected).pack(side="left")
        ttk.Button(actions, text="Bật / Tắt", command=self._toggle_selected).pack(side="left", padx=6)
        ttk.Button(actions, text="Mở thư mục file xuất", command=lambda: open_path(self.paths.export_dir)).pack(
            side="left", padx=6
        )
        self.lbl_detail = ttk.Label(actions, text="", foreground="#555555")
        self.lbl_detail.pack(side="left", padx=12)

    def _build_log(self) -> None:
        box = ttk.LabelFrame(self.root, text="Nhật ký", padding=8)
        box.pack(fill="both", expand=True, padx=10, pady=8)

        top = ttk.Frame(box)
        top.pack(fill="x")
        self.only_errors = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Chỉ hiện cảnh báo và lỗi", variable=self.only_errors, command=self._reload_log).pack(
            side="left"
        )
        ttk.Button(top, text="Mở thư mục log", command=lambda: open_path(self.paths.log_dir)).pack(side="right")
        ttk.Button(top, text="Mở file cấu hình", command=lambda: open_path(self.paths.config_file)).pack(
            side="right", padx=6
        )

        frame = ttk.Frame(box)
        frame.pack(fill="both", expand=True, pady=(6, 0))
        self.log_text = tk.Text(frame, wrap="none", height=12, font=("Consolas", 9), state="disabled")
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=yscroll.set)
        yscroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.tag_configure("WARNING", foreground="#b9770e")
        self.log_text.tag_configure("ERROR", foreground="#c0392b")
        self.log_text.tag_configure("CRITICAL", foreground="#c0392b")

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 2, 10, 6))
        bar.pack(fill="x")
        text = f"Máy: {socket.gethostname()}    Cấu hình: {self.paths.config_file}    File xuất: {self.paths.export_dir}"
        ttk.Label(bar, text=text, foreground="#666666").pack(side="left")

    # ------------------------------------------------------------ hành động

    def _selected_key(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _run_selected(self) -> None:
        key = self._selected_key()
        if key is None:
            messagebox.showinfo(APP_NAME, "Chọn một chức năng trong bảng trước.")
            return
        self.runner.run_now(key)

    def _toggle_selected(self) -> None:
        key = self._selected_key()
        if key is None:
            messagebox.showinfo(APP_NAME, "Chọn một chức năng trong bảng trước.")
            return
        view = next(v for v in self.runner.snapshot() if v.key == key)
        self.runner.set_enabled(key, not view.enabled)

    def _on_close(self) -> None:
        if messagebox.askyesno(
            APP_NAME, "Tắt app thì máy sẽ ngừng tự động xuất Excel và các việc khác.\nTắt hẳn app?", icon="warning"
        ):
            self.root.destroy()

    # ------------------------------------------------------------ cập nhật

    def _refresh(self) -> None:
        try:
            self._refresh_state()
            self._refresh_features()
            self._append_log(self.memory_log.since(self._last_seq))
        except Exception:  # noqa: BLE001 - không để lỗi hiển thị làm treo app
            log.exception("Lỗi cập nhật màn hình")
        self._refresh_status_window()
        self.root.after(REFRESH_MS, self._refresh)

    def _refresh_status_window(self) -> None:
        if self.status_window is None or self.activity_log is None:
            return
        try:
            views = list(getattr(self, "_views", {}).values())
            self.status_window.refresh(views, self.runner.paused, self.activity_log.since(0))
        except Exception:  # noqa: BLE001 - lỗi cửa sổ phụ: tắt nó đi, không làm phiền màn hình chính
            log.exception("Lỗi cửa sổ trạng thái nhỏ, đã tắt cửa sổ này")
            self.status_window.destroy()
            self.status_window = None

    def _refresh_state(self) -> None:
        if self.runner.paused:
            self.lbl_state.configure(text="ĐANG TẠM DỪNG", foreground="#b9770e")
            self.btn_pause.state(["disabled"])
            self.btn_resume.state(["!disabled"])
        else:
            self.lbl_state.configure(text="ĐANG CHẠY THEO LỊCH", foreground="#1b7f3b")
            self.btn_pause.state(["!disabled"])
            self.btn_resume.state(["disabled"])

    def _refresh_features(self) -> None:
        self._views: dict[str, FeatureView] = {}
        for v in self.runner.snapshot():
            self._views[v.key] = v
            values = (
                v.name,
                "Có" if v.enabled else "Không",
                v.status.value + (f" ({v.consecutive_failures})" if v.consecutive_failures > 1 else ""),
                fmt_dt(v.last_run),
                fmt_dt(v.next_run),
                v.last_message,
            )
            if self.tree.exists(v.key):
                self.tree.item(v.key, values=values, tags=(v.status.name,))
            else:
                self.tree.insert("", "end", iid=v.key, values=values, tags=(v.status.name,))
        if not self.tree.selection() and self._views:
            self.tree.selection_set(next(iter(self._views)))
        self._update_detail()

    def _update_detail(self) -> None:
        key = self._selected_key()
        v = getattr(self, "_views", {}).get(key) if key else None
        if v is None:
            self.lbl_detail.configure(text="")
            return
        duration = f", lần trước mất {v.last_duration:.1f} giây" if v.last_duration is not None else ""
        self.lbl_detail.configure(text=f"Lịch: {v.schedule_text}{duration}")

    def _append_log(self, entries) -> None:
        if not entries:
            return
        self._last_seq = entries[-1].seq
        self.log_text.configure(state="normal")
        for e in entries:
            if self.only_errors.get() and e.level < logging.WARNING:
                continue
            self.log_text.insert("end", e.text + "\n", logging.getLevelName(e.level))
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > MAX_LOG_LINES:
            self.log_text.delete("1.0", f"{lines - MAX_LOG_LINES}.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _reload_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self._last_seq = 0
        self._append_log(self.memory_log.since(0))

    def run(self) -> None:
        self.root.mainloop()
