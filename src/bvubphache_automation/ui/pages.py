"""Các trang của màn hình chính: Tổng quan, Nhật ký, Cài đặt, Kỹ thuật."""

from __future__ import annotations

import logging
import socket
import threading
import tkinter as tk
from datetime import date, datetime
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import APP_NAME, __version__
from ..core.runner import FeatureView
from ..userlog import ERROR, INFO, OK, WARN, user_event
from . import theme, viewmodel
from .status_view import shorten
from .tree_sync import Row, TreeSync
from .widgets import Card, CardLabel, CountLabel, IconBadge, Pill, ScrollFrame, put

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

MAX_LOG_LINES = 1500
MAX_USER_ROWS = 1000
RECENT_COUNT = 7


class Page(ttk.Frame):
    title = ""
    subtitle = ""
    nav_key = "overview"  # màu riêng của trang (theme.PAGE_COLORS)
    icon_name = "home"

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, padding=(28, 22, 28, 18))
        self.app = app
        self.fonts = app.fonts
        _light, self.color, self.soft = theme.PAGE_COLORS.get(self.nav_key, theme.PAGE_COLORS["overview"])
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 16))
        IconBadge(head, app.fonts, self.icon_name, self.color, self.soft, size=44, bg=theme.BG, font_size=18).pack(
            side="left", padx=(0, 14), anchor="n"
        )
        left = ttk.Frame(head)
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text=self.title, style="Title.TLabel").pack(anchor="w")
        if self.subtitle:
            ttk.Label(left, text=self.subtitle, style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        self.head_right = ttk.Frame(head)
        self.head_right.pack(side="right")

    def refresh(self) -> None:
        """Gọi mỗi giây khi trang đang hiện."""

    @property
    def is_current(self) -> bool:
        """Màn hình đang hiện dữ liệu mới nhất (trang nạp ở luồng nền thì có lúc chưa)."""
        return True


# ====================================================================== Tổng quan


RUN_NOW_TEXT = "▶  Chạy ngay"
RUN_NOW_ACK_MS = 2500


class FeatureCard(Card):
    """Thẻ một chức năng: biểu tượng màu riêng, trạng thái, nút; thời gian và kết quả mỗi thứ một hàng ngang."""

    def __init__(self, master: tk.Misc, app: "MainWindow", view: FeatureView):
        icon_name, color, soft = theme.FEATURE_STYLES.get(view.key, theme.FEATURE_DEFAULT)
        super().__init__(master, padding=14, accent=color)
        self.app = app
        self.key = view.key
        self.color = color
        b = self.body
        top = ttk.Frame(b, style="Panel.TFrame")
        top.pack(fill="x")
        IconBadge(top, app.fonts, icon_name, color, soft, size=38, font_size=15).pack(side="left", padx=(0, 12))
        self.name = CardLabel(top, text=view.title, kind="title")
        self.name.pack(side="left")
        self.pill = Pill(top, app.fonts)
        self.pill.pack(side="left", padx=12)
        self.enabled = tk.BooleanVar(value=view.enabled)
        ttk.Checkbutton(
            top, text="Bật", style="Switch.TCheckbutton", variable=self.enabled, command=self._toggle
        ).pack(side="right")
        self.btn_run = ttk.Button(top, text=RUN_NOW_TEXT, command=self._run_now, width=14)
        self.btn_run.pack(side="right", padx=10)
        self.hotkey = None
        if view.key == "ehos_export" and app.hotkey_label:
            self.hotkey = tk.Label(top, text=f"⌨ {app.hotkey_label}", font=app.fonts.small, bg="#eef1f5",
                                   fg=theme.TEXT, padx=8, pady=2)
            self.hotkey.pack(side="right", padx=(0, 6))

        row = ttk.Frame(b, style="Panel.TFrame")
        row.pack(fill="x", pady=(10, 0))
        self.t_last = CardLabel(row, text="", kind="muted")
        self.t_last.pack(side="left")
        self.t_next = CardLabel(row, text="", kind="muted")
        self.t_next.pack(side="left", padx=(18, 0))
        self.t_sched = CardLabel(row, text="", kind="muted")
        self.t_sched.pack(side="left", padx=(18, 0))
        line = ttk.Frame(b, style="Panel.TFrame")
        line.pack(fill="x", pady=(6, 0))
        CardLabel(line, text="Kết quả", kind="muted", width=8).pack(side="left")
        self.summary = CardLabel(line, text="", kind="body")
        self.summary.pack(side="left", fill="x", expand=True)
        self._chars = 110

    def _toggle(self) -> None:
        self.app.runner.set_enabled(self.key, self.enabled.get(), "nút Bật trên màn hình")

    def _run_now(self) -> None:
        """Bấm Chạy ngay: đổi chữ trên nút vài giây để người bấm biết app đã nhận (bản 0.6 không báo gì,
        trên Q9BH1 tưởng bấm chưa ăn)."""
        self.app.runner.run_now(self.key)
        self.btn_run.configure(text="✓  Đã nhận", state="disabled")
        self.btn_run.after(RUN_NOW_ACK_MS, lambda: self.btn_run.configure(text=RUN_NOW_TEXT, state="normal"))

    def update_view(self, v: FeatureView, now: datetime) -> None:
        self.pill.set(viewmodel.status_text(v), viewmodel.status_tone(v.status))
        last, nxt, sched = viewmodel.timing_parts(v, now)
        put(self.t_last, text=f"◷  Lần gần nhất  {last}")
        put(self.t_next, text=f"⏭  Lần tới  {nxt}")
        put(self.t_sched, text=f"▦  Lịch  {sched}")
        # Một hàng, không xuống dòng: dài quá thì cắt, xem đủ ở trang Nhật ký.
        put(self.summary, text=shorten(v.last_summary or "Chưa chạy lần nào.", self._chars))
        if self.enabled.get() != v.enabled:
            self.enabled.set(v.enabled)

    def set_wrap(self, width: int) -> None:
        self._chars = max(40, (width - 140) // 7)


class StatTile(Card):
    """Ô số liệu: biểu tượng màu bên trái; nhãn ở trên, giá trị và ghi chú cùng một hàng."""

    def __init__(self, master: tk.Misc, label: str, icon_name: str = "bolt", color: str = theme.ACCENT,
                 soft: str = theme.ACCENT_SOFT):
        super().__init__(master, padding=14)
        fonts = theme.CURRENT_FONTS
        self.badge = IconBadge(self.body, fonts, icon_name, color, soft, size=42, font_size=16)
        self._badge_colors = (color, soft)
        self.badge.pack(side="left", padx=(0, 12))
        box = ttk.Frame(self.body, style="Panel.TFrame")
        box.pack(side="left", fill="x", expand=True)
        CardLabel(box, text=label, kind="muted").pack(anchor="w")
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(anchor="w", fill="x")
        self.value = CountLabel(row, text="—", kind="stat")
        self.value.pack(side="left")
        self.note = CardLabel(row, text="", kind="muted")
        self.note.pack(side="left", padx=(8, 0), pady=(6, 0))

    def set(self, value: str, note: str = "", color: str = theme.TEXT, tone: str | None = None) -> None:
        self.value.set_value(value, fg=color)
        put(self.note, text=note)
        if tone:
            fg, bg = theme.TONES[tone]
            if self._badge_colors != (fg, bg):
                self._badge_colors = (fg, bg)
                self.badge.set_colors(fg, bg)


class OverviewPage(Page):
    nav_key = "overview"
    icon_name = "home"
    title = "Tổng quan"
    subtitle = "Máy treo phòng pha chế tự lấy file eHospital, gửi đơn lên app web và (sắp tới) tự in nhãn."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        # Một nút đổi theo trạng thái: đang chạy thì "Tạm dừng", đang dừng thì "Chạy theo lịch".
        self.btn_toggle = ttk.Button(self.head_right, text="Tạm dừng", command=self._toggle_run, width=16)
        self.btn_toggle.pack(side="right")
        self._paused_shown: bool | None = None
        if app.hotkey_label:
            tk.Label(
                self.head_right, text=f"⌨  {app.hotkey_label}  bật/tắt tự xuất Excel", font=app.fonts.small,
                bg="#e9edf3", fg=theme.TEXT, padx=10, pady=4,
            ).pack(side="right", padx=12)

        tiles = ttk.Frame(self)
        tiles.pack(fill="x")
        self.t_state = StatTile(tiles, "Trạng thái", "bolt")
        self.t_next = StatTile(tiles, "Lần chạy tới", "clock", "#7c3aed", "#f1eafe")
        self.t_errors = StatTile(tiles, "Lỗi hôm nay", "warning", *theme.TONES["error"])
        self.t_print = StatTile(tiles, "In nhãn tự động", "print", "#0d9488", "#e2f6f3")
        for i, t in enumerate((self.t_state, self.t_next, self.t_errors, self.t_print)):
            t.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 12, 0))
            tiles.columnconfigure(i, weight=1, uniform="tile")

        ttk.Label(self, text="Chức năng", style="Subtitle.TLabel").pack(anchor="w", pady=(22, 8))
        self.cards_box = ttk.Frame(self)
        self.cards_box.pack(fill="x")
        self.cards: dict[str, FeatureCard] = {}

        recent_head = ttk.Frame(self)
        recent_head.pack(fill="x", pady=(22, 8))
        ttk.Label(recent_head, text="Việc gần đây", style="Subtitle.TLabel").pack(side="left")
        ttk.Button(recent_head, text="Xem nhật ký", command=lambda: app.show("log")).pack(side="right")
        self.recent = Card(self, padding=12, accent="#c26a00")
        self.recent.pack(fill="both", expand=True)
        self.recent_rows: list[tuple[tk.Label, CardLabel, CardLabel]] = []
        for _ in range(RECENT_COUNT):
            row = ttk.Frame(self.recent.body, style="Panel.TFrame")
            row.pack(fill="x", pady=2)
            dot = tk.Label(row, text="", width=3, font=app.fonts.body_bold, bg=theme.CARD)
            dot.pack(side="left", padx=(0, 6))
            when = CardLabel(row, text="", kind="muted", width=9)
            when.pack(side="left")
            text = CardLabel(row, text="", kind="body")
            text.pack(side="left", fill="x", expand=True)
            self.recent_rows.append((dot, when, text))
        self.bind("<Configure>", self._on_resize)

    def _toggle_run(self) -> None:
        if self.app.runner.paused:
            self.app.runner.resume()
        else:
            self.app.runner.pause()
        self.refresh()

    def _on_resize(self, event: tk.Event) -> None:
        for card in self.cards.values():
            card.set_wrap(event.width - 56)

    def refresh(self) -> None:
        app = self.app
        now = datetime.now()
        views = app.views
        paused = app.runner.paused
        text, note, tone = viewmodel.state_tile(views, paused)
        self.t_state.set(text, note, theme.TONES[tone][0], tone=tone)
        self.t_next.set(viewmodel.next_run_text(views, paused, now))
        entries = app.user_entries
        errors = viewmodel.count_today(entries, (ERROR,))
        warns = viewmodel.count_today(entries, (WARN,))
        self.t_errors.set(str(errors), f"{warns} mục cần để ý" if warns else "", theme.TONES["error"][0] if errors else theme.TEXT)
        if app.settings is not None:
            items = app.settings.khoa_list()
            on = sum(1 for k in items if k.auto_print)
            note = "in tự động bật" if app.printer_enabled else "in tự động tạm dừng"
            self.t_print.set(f"{on}/{len(items)} khoa", note)
        if paused != self._paused_shown:
            self._paused_shown = paused
            if paused:
                self.btn_toggle.configure(text="▶  Chạy theo lịch", style="Accent.TButton")
            else:
                self.btn_toggle.configure(text="⏸  Tạm dừng", style="TButton")

        for v in views:
            card = self.cards.get(v.key)
            if card is None:
                card = FeatureCard(self.cards_box, app, v)
                card.pack(fill="x", pady=(0, 10))
                self.cards[v.key] = card
            card.update_view(v, now)

        recent = entries[-RECENT_COUNT:][::-1]
        for i, (dot, when, label) in enumerate(self.recent_rows):
            if i < len(recent):
                e = recent[i]
                tone = viewmodel.KIND_TONES.get(e.event.kind, "off")
                fg, bg = theme.TONES[tone]
                put(dot, text=viewmodel.KIND_ICONS.get(e.event.kind, "i"), fg=fg, bg=bg)
                put(when, text=f"{e.time:%H:%M}")
                put(label, text=e.event.title)
            else:
                put(dot, text="", bg=theme.CARD)
                put(when, text="")
                put(label, text="Chưa có việc nào." if i == 0 and not recent else "")


# ====================================================================== Nhật ký dược sĩ


class UserLogPage(Page):
    nav_key = "log"
    icon_name = "log"
    title = "Nhật ký"
    subtitle = "App đã làm gì, lỗi ở bước nào và cách xử lý. Lời kỹ thuật cho người phát triển ở trang Kỹ thuật."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        ttk.Button(self.head_right, text="Mở thư mục log", command=lambda: app.open_path(app.paths.log_dir)).pack(side="right")
        self.only_problems = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            self.head_right, text="Chỉ hiện lỗi và cần để ý", style="Page.Switch.TCheckbutton",
            variable=self.only_problems, command=self._reload,
        ).pack(side="right", padx=16)

        table = Card(self, padding=0)
        table.pack(fill="both", expand=True)
        cols = ("time", "kind", "text")
        self.tree = ttk.Treeview(table.body, columns=cols, show="headings", selectmode="browse")
        for col, text, width, stretch in (("time", "Giờ", 90, False), ("kind", "Loại", 120, False), ("text", "Nội dung", 600, True)):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, anchor="w", stretch=stretch)
        for kind, tone in viewmodel.KIND_TONES.items():
            self.tree.tag_configure(kind, foreground=theme.TONES[tone][0])
        self.tree.tag_configure("error_row", background=theme.TONES["error"][1])
        self.tree.tag_configure("warn_row", background=theme.ROW_WARN)
        scroll = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())

        self.detail = Card(self, padding=14)
        self.detail.pack(fill="x", pady=(12, 0))
        CardLabel(self.detail.body, text="Chi tiết", kind="muted").pack(anchor="w")
        self.detail_text = CardLabel(
            self.detail.body, text="Chọn một dòng để xem bước lỗi và cách xử lý.", kind="body",
            wraplength=900, justify="left",
        )
        self.detail_text.pack(anchor="w", fill="x", pady=(4, 0))
        self.sync = TreeSync(self.tree)
        self._shown: tuple | None = None  # (mục mới nhất, ngày, công tắc lọc) đang hiện
        self._entries: dict[str, object] = {}
        self.bind("<Configure>", lambda e: self.detail_text.configure(wraplength=max(300, e.width - 100)))

    def _reload(self) -> None:
        self._shown = None
        self.refresh()

    def refresh(self) -> None:
        entries = self.app.user_entries
        shown = (entries[-1].seq if entries else 0, date.today(), self.only_problems.get())
        if shown == self._shown:
            return
        picked = self._shown is None  # vừa đổi công tắc lọc: về đầu danh sách
        self._shown = shown
        now = datetime.now()
        self._entries = {}
        rows = []
        for e in reversed(entries):  # mới nhất ở trên
            if self.only_problems.get() and e.event.kind not in (ERROR, WARN):
                continue
            when, kind, text = viewmodel.log_row(e, now)
            icon = viewmodel.KIND_ICONS.get(e.event.kind, "i")
            tags = (e.event.kind,)
            if e.event.kind == ERROR:
                tags += ("error_row",)
            elif e.event.kind == WARN:
                tags += ("warn_row",)
            rows.append(Row(str(e.seq), (when, f"{icon}  {kind}", " ".join(text.split())), tags))
            self._entries[str(e.seq)] = e
            if len(rows) >= MAX_USER_ROWS:
                break
        self.sync.update(rows, keep_view=not picked)

    def _show_detail(self) -> None:
        sel = self.tree.selection()
        entry = self._entries.get(sel[0]) if sel else None
        if entry is not None:
            self.detail_text.configure(text=viewmodel.log_detail(entry))


# ====================================================================== Cài đặt


class KhoaRow(tk.Frame):
    """Một khoa trong danh sách ở trang Cài đặt."""

    def __init__(self, master: tk.Misc, on_toggle, on_remove):
        super().__init__(master, bg=theme.CARD)
        self.name = ""
        self.line = tk.Frame(self, bg=theme.BORDER, height=1)
        self.body = ttk.Frame(self, style="Panel.TFrame", padding=(12, 6))
        self.body.pack(fill="x")
        self.var = tk.BooleanVar(self)
        self.check = ttk.Checkbutton(self.body, style="Switch.TCheckbutton", variable=self.var,
                                     command=lambda: on_toggle(self.name, self.var.get()))
        self.check.pack(side="left")
        self.btn_remove = ttk.Button(self.body, text="Xóa", command=lambda: on_remove(self.name))
        self.meta = CardLabel(self.body, text="", kind="muted")
        self.meta.pack(side="right", padx=12)

    def set(self, item) -> None:
        self.name = item.name
        put(self.check, text=item.name)
        put(self.meta, text=viewmodel.khoa_meta(item))
        if self.var.get() != item.auto_print:
            self.var.set(item.auto_print)
        if (item.source == "tay") != bool(self.btn_remove.winfo_manager()):
            if item.source == "tay":
                self.btn_remove.pack(side="right", before=self.meta)
            else:
                self.btn_remove.pack_forget()

    def show(self, first: bool) -> None:
        if first:
            self.line.pack_forget()
        else:
            self.line.pack(fill="x", before=self.body)
        self.pack(fill="x")


class SettingsPage(Page):
    nav_key = "settings"
    icon_name = "settings"
    title = "Cài đặt"
    subtitle = "Lưu ngay khi bấm, mở lại app hay cài bản mới vẫn giữ (file data\\settings.json)."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        self.saved_label = ttk.Label(self.head_right, text="", style="Muted.TLabel")
        self.saved_label.pack(side="right")

        scroll = ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        inner = scroll.inner

        # --- In nhãn tự động theo khoa
        card = Card(inner, padding=18)
        card.pack(fill="x", pady=(0, 14))
        b = card.body
        CardLabel(b, text="In nhãn tự động theo khoa", kind="title").pack(anchor="w")
        CardLabel(
            b,
            text="Bật khoa nào thì app tự in nhãn khi có đơn mới của khoa đó. Khoa để tắt thì DS tự in trên app web "
            "như hiện nay. Danh sách khoa app tự lấy từ cột Khoa trong file eHospital.",
            kind="muted", wraplength=820, justify="left",
        ).pack(anchor="w", pady=(4, 10))
        self.summary = CardLabel(b, text="", kind="body", wraplength=820, justify="left")
        self.summary.pack(anchor="w", pady=(0, 10))

        bar = ttk.Frame(b, style="Panel.TFrame")
        bar.pack(fill="x", pady=(0, 8))
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self._rebuild())
        search = ttk.Entry(bar, textvariable=self.query, width=28)
        search.pack(side="left")
        CardLabel(bar, text="  tìm khoa", kind="muted").pack(side="left")
        ttk.Button(bar, text="Tắt tất cả", command=lambda: self._set_all(False)).pack(side="right")
        ttk.Button(bar, text="Bật tất cả", command=lambda: self._set_all(True)).pack(side="right", padx=8)
        self.btn_scan = ttk.Button(bar, text="Quét khoa từ file eHospital", style="Accent.TButton", command=self._scan)
        self.btn_scan.pack(side="right")

        self.list_box = tk.Frame(b, bg=theme.CARD, highlightbackground=theme.BORDER, highlightthickness=1)
        self.list_box.pack(fill="x")

        add = ttk.Frame(b, style="Panel.TFrame")
        add.pack(fill="x", pady=(10, 0))
        self.new_name = tk.StringVar()
        entry = ttk.Entry(add, textvariable=self.new_name, width=36)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _e: self._add())
        ttk.Button(add, text="Thêm khoa", command=self._add).pack(side="left", padx=8)
        CardLabel(add, text="Tên khoa phải viết giống trong eHospital.", kind="muted").pack(side="left")

        self.new_default = tk.BooleanVar(value=app.settings.auto_print_new_khoa if app.settings else False)
        ttk.Checkbutton(
            b, text="Khoa mới (lần đầu thấy trong file eHospital) tự bật in tự động", style="Switch.TCheckbutton",
            variable=self.new_default, command=self._set_new_default,
        ).pack(anchor="w", pady=(12, 0))

        # --- Thông tin máy
        info = Card(inner, padding=18)
        info.pack(fill="x", pady=(0, 14))
        ib = info.body
        CardLabel(ib, text="Thông tin máy và thư mục", kind="title").pack(anchor="w", pady=(0, 8))
        rows = [
            ("Máy", socket.gethostname(), None),
            ("Phiên bản", f"{APP_NAME} {__version__} · giao diện {app.theme_name}", None),
            ("File cấu hình", str(app.paths.config_file), app.paths.config_file),
            ("File xuất eHospital", str(app.paths.export_dir), app.paths.export_dir),
            ("Thư mục log", str(app.paths.log_dir), app.paths.log_dir),
            ("Dữ liệu app", str(app.paths.data_dir), app.paths.data_dir),
        ]
        grid = ttk.Frame(ib, style="Panel.TFrame")
        grid.pack(fill="x")
        for r, (label, value, path) in enumerate(rows):
            CardLabel(grid, text=label, kind="muted").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 18))
            CardLabel(grid, text=value, kind="body").grid(row=r, column=1, sticky="w", pady=3)
            if path is not None:
                ttk.Button(grid, text="Mở", command=lambda p=path: app.open_path(p)).grid(row=r, column=2, padx=10, sticky="e")
        grid.columnconfigure(1, weight=1)

        self._khoa_rows: dict[str, KhoaRow] = {}  # giữ lại để dùng tiếp, không dựng lại mỗi lần cài đặt đổi
        self._shown_keys: list[str] | None = None
        self.empty_label = CardLabel(self.list_box, text="", kind="muted", padding=12)
        self._revision = -1
        self._scanning = False

    # ---------------------------------------------------------------- vẽ danh sách
    def refresh(self) -> None:
        store = self.app.settings
        if store is None:
            return
        if store.revision != self._revision:
            self._revision = store.revision
            self._rebuild()
            if self._revision > 0:
                self.saved_label.configure(text=f"Đã lưu lúc {datetime.now():%H:%M:%S}")

    def _rebuild(self) -> None:
        store = self.app.settings
        if store is None:
            return
        items = store.khoa_list()
        put(self.summary, text=viewmodel.auto_print_summary(items, self.app.printer_enabled))
        shown = viewmodel.filter_khoa(items, self.query.get())
        known = {item.key for item in items}
        for key in [k for k in self._khoa_rows if k not in known]:
            self._khoa_rows.pop(key).destroy()
        for item in shown:
            row = self._khoa_rows.get(item.key)
            if row is None:
                row = self._khoa_rows[item.key] = KhoaRow(self.list_box, self._toggle, self._remove)
            row.set(item)
        keys = [item.key for item in shown]
        if keys != self._shown_keys:
            # Chỉ xếp lại khi danh sách đổi; bật / tắt hay đếm lại số lần thấy thì các hàng đứng yên.
            for child in self.list_box.pack_slaves():
                child.pack_forget()
            for i, key in enumerate(keys):
                self._khoa_rows[key].show(first=i == 0)
            self._shown_keys = keys
        if not shown:
            put(self.empty_label, text="Không có khoa nào khớp." if items else "Chưa có khoa nào trong danh sách.")
            self.empty_label.pack(anchor="w")

    # ---------------------------------------------------------------- hành động
    def _toggle(self, name: str, enabled: bool) -> None:
        self.app.settings.set_auto_print(name, enabled)
        user_event(INFO, f"Cài đặt: {'bật' if enabled else 'tắt'} in nhãn tự động cho {name}")

    def _set_all(self, enabled: bool) -> None:
        store = self.app.settings
        if not store.khoa_list():
            return
        if not messagebox.askyesno(APP_NAME, f"{'Bật' if enabled else 'Tắt'} in nhãn tự động cho tất cả khoa?"):
            return
        store.set_all(enabled)
        user_event(INFO, f"Cài đặt: {'bật' if enabled else 'tắt'} in nhãn tự động cho tất cả khoa")

    def _set_new_default(self) -> None:
        self.app.settings.set_auto_print_new_khoa(self.new_default.get())

    def _add(self) -> None:
        name = self.new_name.get().strip()
        if not name:
            return
        try:
            item = self.app.settings.add_khoa(name)
        except ValueError as exc:
            messagebox.showwarning(APP_NAME, str(exc))
            return
        self.new_name.set("")
        user_event(INFO, f"Cài đặt: thêm khoa {item.name} vào danh sách")

    def _remove(self, name: str) -> None:
        if messagebox.askyesno(APP_NAME, f"Xóa {name} khỏi danh sách?"):
            self.app.settings.remove_khoa(name)

    def _scan(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.btn_scan.state(["disabled"])
        self.btn_scan.configure(text="Đang quét...")
        threading.Thread(target=self._scan_worker, name="scan-khoa", daemon=True).start()

    def _scan_worker(self) -> None:
        try:
            names, errors = self.app.scan_khoa()
            new = self.app.settings.record_khoa(names) if names else []
            if not names and not errors:
                msg = "Chưa có file eHospital nào trong thư mục xuất để quét."
                user_event(WARN, "Quét khoa: chưa có file eHospital nào để đọc",
                           advice="Chờ app lấy file Excel từ eHospital (hoặc bấm Chạy ngay ở Tổng quan) rồi quét lại.")
            else:
                found = len({n.strip() for n in names if n.strip()})
                msg = f"Đọc được {found} khoa, {len(new)} khoa mới."
                if errors:
                    msg += "\nCó file không đọc được:\n" + "\n".join(errors)
                user_event(ERROR if errors and not names else OK, f"Quét khoa: {found} khoa, {len(new)} khoa mới")
        except Exception as exc:  # noqa: BLE001
            log.exception("Quét khoa lỗi")
            msg = f"Quét khoa lỗi: {exc}"
            user_event(ERROR, "Quét khoa bị lỗi", advice="Xem trang Kỹ thuật để biết chi tiết.")
        self.app.root.after(0, lambda: self._scan_done(msg))

    def _scan_done(self, msg: str) -> None:
        self._scanning = False
        self.btn_scan.state(["!disabled"])
        self.btn_scan.configure(text="Quét khoa từ file eHospital")
        messagebox.showinfo(APP_NAME, msg)


# ====================================================================== Kỹ thuật (log cho người phát triển)


class DevLogPage(Page):
    nav_key = "dev"
    icon_name = "code"
    title = "Kỹ thuật"
    subtitle = "Log chi tiết cho người phát triển (file logs\\app-<ngày>.log). DS xem trang Nhật ký."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        ttk.Button(self.head_right, text="Mở thư mục log", command=lambda: app.open_path(app.paths.log_dir)).pack(side="right")
        ttk.Button(self.head_right, text="Mở file cấu hình", command=lambda: app.open_path(app.paths.config_file)).pack(
            side="right", padx=8
        )
        self.only_errors = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            self.head_right, text="Chỉ cảnh báo và lỗi", style="Page.Switch.TCheckbutton",
            variable=self.only_errors, command=self._reload,
        ).pack(side="right", padx=16)

        frame = tk.Frame(self, bg=theme.CODE_BG)
        frame.pack(fill="both", expand=True)
        self.text = tk.Text(
            frame, wrap="none", font=app.fonts.code, state="disabled", bg=theme.CODE_BG, fg=theme.CODE_FG,
            insertbackground=theme.CODE_FG, relief="flat", padx=12, pady=10, borderwidth=0,
        )
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("WARNING", foreground="#ebcb8b")
        self.text.tag_configure("ERROR", foreground="#f28b82")
        self.text.tag_configure("CRITICAL", foreground="#f28b82")
        self._last_seq = 0

    def refresh(self) -> None:
        self._append(self.app.memory_log.since(self._last_seq))

    def _append(self, entries) -> None:
        if not entries:
            return
        self._last_seq = entries[-1].seq
        at_end = self.text.yview()[1] >= 0.999
        self.text.configure(state="normal")
        only_errors = self.only_errors.get()
        pieces: list = []
        for e in entries[-MAX_LOG_LINES:]:
            if not (only_errors and e.level < logging.WARNING):
                pieces += (e.text + "\n", logging.getLevelName(e.level))
        if pieces:
            self.text.insert("end", *pieces)  # một lệnh cho mọi dòng
        lines = int(self.text.index("end-1c").split(".")[0])
        if lines > MAX_LOG_LINES:
            self.text.delete("1.0", f"{lines - MAX_LOG_LINES}.0")
        if at_end:
            self.text.see("end")
        self.text.configure(state="disabled")

    def _reload(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self._last_seq = 0
        self._append(self.app.memory_log.since(0))

