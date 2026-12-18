"""Trang Danh sách đơn pha chế và Thuốc pha chế: xem các đơn app đã đọc từ file eHospital.

Dữ liệu ở data/don-pha-che.sqlite3 (orders/store.py), luồng nền orders/ingest.py nạp file mới mỗi phút.
"""

from __future__ import annotations

import logging
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import TYPE_CHECKING

from ..orders import view
from ..orders.store import DrugSummary, OrderSummary
from . import theme
from .badges import BadgePainter
from .badge_column import BadgeColumn
from .theme import ROW_HEIGHT
from .pages import Page
from .widgets import Card, CardLabel, Chip

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

MAX_ORDERS = 1500
BUSY_SECONDS = 2.0


class FilterBar(ttk.Frame):
    """Lọc theo ngày y lệnh, khoa và ô tìm. Gọi on_change khi đổi."""

    def __init__(self, master: tk.Misc, on_change, default_all_days: bool = False):
        super().__init__(master, style="Panel.TFrame")
        self.on_change = on_change
        self.default_all_days = default_all_days
        self._day_map: dict[str, str | None] = {view.ALL_DAYS: None}
        self.day = tk.StringVar(value=view.ALL_DAYS)
        self.khoa = tk.StringVar(value=view.ALL_KHOA)
        self.query = tk.StringVar()
        CardLabel(self, text="Ngày y lệnh", kind="muted").pack(side="left")
        self.day_box = ttk.Combobox(self, textvariable=self.day, state="readonly", width=22)
        self.day_box.pack(side="left", padx=(6, 16))
        CardLabel(self, text="Khoa", kind="muted").pack(side="left")
        self.khoa_box = ttk.Combobox(self, textvariable=self.khoa, state="readonly", width=34)
        self.khoa_box.pack(side="left", padx=(6, 16))
        CardLabel(self, text="Tìm", kind="muted").pack(side="left")
        entry = ttk.Entry(self, textvariable=self.query, width=26)
        entry.pack(side="left", padx=(6, 0))
        self.day_box.bind("<<ComboboxSelected>>", lambda _e: self._on_day_picked())
        self.khoa_box.bind("<<ComboboxSelected>>", lambda _e: self.on_change())
        self._after = None
        self.query.trace_add("write", lambda *_: self._debounce())
        self._initialized = False
        # Chưa tự chọn ngày (hoặc chọn đúng ngày mới nhất) thì ô ngày đi theo ngày mới nhất: sang ngày
        # mới là thấy đơn hôm nay. Bản 0.7.0 giữ mãi ngày lúc mở app (Q9BH1 18/12 vẫn để 16/12).
        self._follow_latest = not default_all_days
        self._pending: tuple | None = None

    def _on_day_picked(self) -> None:
        values = list(self.day_box.cget("values") or ())
        self._follow_latest = len(values) > 1 and self.day.get() == values[1]
        self.on_change()

    @staticmethod
    def _popdown_open(box: ttk.Combobox) -> bool:
        """Danh sách thả xuống đang mở thì không đổi values, vì đổi lúc đó làm danh sách đóng lại
        (trên Q9BH1 bấm ô ngày mà danh sách không hiện, do kho đơn đọc file mới gần như liên tục)."""
        try:
            popdown = box.tk.call("ttk::combobox::PopdownWindow", box)
            return bool(int(box.tk.call("winfo", "ismapped", popdown)))
        except (tk.TclError, ValueError):
            return False

    def _retry_pending(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None:
            before = self.day.get()
            self.set_options(*pending)
            if self.day.get() != before:
                self.on_change()

    def _debounce(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
        self._after = self.after(300, self.on_change)

    def set_options(self, days: list[tuple[str, int]], khoa: list[str]) -> None:
        if self._popdown_open(self.day_box) or self._popdown_open(self.khoa_box):
            first = self._pending is None
            self._pending = (days, khoa)
            if first:
                self.after(800, self._retry_pending)
            return
        options = [view.ALL_DAYS]
        self._day_map = {view.ALL_DAYS: None}
        for iso, count in days:
            label = view.day_option(iso, count)
            options.append(label)
            self._day_map[label] = iso
        current_iso = self._day_map.get(self.day.get(), "__keep__")
        if tuple(self.day_box.cget("values") or ()) != tuple(options):
            self.day_box.configure(values=options)
        if days and (not self._initialized or self._follow_latest) and not self.default_all_days:
            self._initialized = True
            if self.day.get() != options[1]:
                self.day.set(options[1])  # ngày mới nhất
        elif not self._initialized and days:
            self._initialized = True
        elif self.day.get() not in self._day_map:
            # nhãn đổi vì số đơn đổi: giữ đúng ngày đang chọn
            match = next((lbl for lbl, iso in self._day_map.items() if iso == current_iso), None)
            label_iso = self._selected_iso_text()
            match = match or next((lbl for lbl, iso in self._day_map.items() if iso and iso == label_iso), None)
            self.day.set(match or view.ALL_DAYS)
        khoa_options = [view.ALL_KHOA] + [k or "(không có khoa)" for k in khoa]
        if tuple(self.khoa_box.cget("values") or ()) != tuple(khoa_options):
            self.khoa_box.configure(values=khoa_options)
        if self.khoa.get() not in khoa_options:
            self.khoa.set(view.ALL_KHOA)

    def _selected_iso_text(self) -> str:
        text = self.day.get().split(" ")[0]
        try:
            return datetime.strptime(text, "%d/%m/%Y").strftime("%Y-%m-%d")
        except ValueError:
            return ""

    def values(self) -> tuple[str | None, str | None, str]:
        day = self._day_map.get(self.day.get())
        if day is None and self.day.get() != view.ALL_DAYS:
            day = self._selected_iso_text() or None
        khoa = self.khoa.get()
        khoa_value = None if khoa == view.ALL_KHOA else ("" if khoa == "(không có khoa)" else khoa)
        return day, khoa_value, self.query.get().strip()


def _text_width(text: str) -> int:
    return 7 * len(text) + 24


class DetailPane(tk.Frame):
    """Khung chi tiết: dải ô thông tin trên một hàng, một dòng ghi chú, rồi bảng (mỗi giá trị một ô, không xuống dòng)."""

    def __init__(self, master: tk.Misc, fonts, tables: int = 1, titles: tuple[str, ...] = ()):
        super().__init__(master, bg=theme.CARD, highlightbackground=theme.BORDER, highlightthickness=1)
        self.fonts = fonts
        self.strip = tk.Frame(self, bg=theme.CARD)
        self.strip.pack(fill="x", padx=12, pady=(10, 0))
        self._strip_w = 0
        self._chips: list[Chip] = []
        self.strip.bind("<Configure>", self._on_strip_resize)
        self.note = CardLabel(self, text="", kind="muted")
        self.note.pack(fill="x", padx=12, pady=(6, 6))
        row = tk.Frame(self, bg=theme.CARD)
        row.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.tables: list[ttk.Treeview] = []
        for i in range(tables):
            box = tk.Frame(row, bg=theme.CARD)
            box.pack(side="left", fill="both", expand=True, padx=(0 if i == 0 else 12, 0))
            if i < len(titles):
                CardLabel(box, text=titles[i], kind="bold").pack(anchor="w", pady=(0, 4))
            inner = tk.Frame(box, bg=theme.CARD)
            inner.pack(fill="both", expand=True)
            tree = ttk.Treeview(inner, show="headings", selectmode="browse", height=4)
            ys = ttk.Scrollbar(inner, orient="vertical", command=tree.yview)
            xs = ttk.Scrollbar(inner, orient="horizontal", command=tree.xview)
            tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
            ys.pack(side="right", fill="y")
            xs.pack(side="bottom", fill="x")
            tree.pack(fill="both", expand=True)
            tree.tag_configure("warn", background=theme.ROW_WARN, foreground=theme.TONES["warn"][0])
            tree.tag_configure("alt", background=theme.ROW_ALT)
            self.tables.append(tree)

    def set_strip(self, items: list[tuple[str, str, str]]) -> None:
        """Các ô xếp theo hàng ngang; hết chỗ thì sang hàng kế (mỗi ô vẫn trên một dòng)."""
        for w in self.strip.winfo_children():
            w.destroy()
        self._chips = [Chip(self.strip, self.fonts, label, value, tone) for label, value, tone in items]
        self._layout_strip()

    def _on_strip_resize(self, event: tk.Event) -> None:
        if abs(event.width - self._strip_w) > 20:
            self._strip_w = event.width
            self._layout_strip()

    def _layout_strip(self) -> None:
        chips = self._chips
        if not chips:
            return
        # Ô mới tạo chưa được tính kích thước thì reqwidth sai và các ô đè lên nhau: tính xong rồi mới xếp.
        for chip in chips:
            chip.update_idletasks()
        width = max(self.strip.winfo_width(), self.winfo_width() - 24, 400)
        x = row = 0
        for chip in chips:
            w = chip.winfo_reqwidth() + 6
            if x and x + w > width:
                row += 1
                x = 0
            chip.grid(row=row, column=0, sticky="w", padx=(x, 0), pady=(0 if row == 0 else 4, 0))
            x += w

    def set_table(self, columns: list[str], rows: list, warn: list[bool] | None = None, index: int = 0,
                  numeric: tuple[int, ...] = ()) -> None:
        tree = self.tables[index]
        tree.delete(*tree.get_children())
        ids = [f"c{i}" for i in range(len(columns))]
        tree.configure(columns=ids, displaycolumns=ids)
        for i, (cid, name) in enumerate(zip(ids, columns)):
            width = max([_text_width(name)] + [_text_width(str(r[i])) for r in rows[:200]])
            anchor = "e" if i in numeric else "w"
            tree.heading(cid, text=name, anchor=anchor)
            tree.column(cid, width=min(width, 360), minwidth=40, stretch=False, anchor=anchor)
        for n, r in enumerate(rows):
            tags = ("warn",) if warn and warn[n] else (("alt",) if n % 2 else ())
            tree.insert("", "end", values=list(r), tags=tags)

    def show_message(self, text: str) -> None:
        self.set_strip([])
        self.note.configure(text=text)
        for tree in self.tables:
            tree.delete(*tree.get_children())


class _StorePage(Page):
    """Phần chung: nút đọc file mới, dòng trạng thái, theo dõi revision của kho."""

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        self.updated = ttk.Label(self.head_right, text="", style="Muted.TLabel")
        self.updated.pack(side="right")
        self.btn_scan = ttk.Button(self.head_right, text="Đọc file mới", command=self._scan_now)
        self.btn_scan.pack(side="right", padx=12)
        self._revision = -1
        self._dirty = True
        self._busy_until = 0.0  # đang cuộn/bấm trên bảng thì để dữ liệu mới vẽ sau, khỏi giật

    @property
    def store(self):
        return self.app.order_store

    def _scan_now(self) -> None:
        sync = self.app.order_sync
        if sync is not None:
            sync.request()
            self.updated.configure(text="Đang đọc file...")

    def _status_text(self) -> str:
        ing = self.app.order_sync.ingestor if self.app.order_sync is not None else None
        if ing is None or ing.last_scan is None:
            return "Đang đọc file eHospital..." if ing is not None else ""
        text = f"Đọc file lúc {ing.last_scan:%H:%M:%S}"
        if ing.last_error:
            text += " (có lỗi, xem trang Kỹ thuật)"
        return text

    def refresh(self) -> None:
        if self.store is None:
            self.updated.configure(text="Không mở được kho đơn (data\\don-pha-che.sqlite3), xem trang Kỹ thuật")
            return
        self.updated.configure(text=self._status_text())
        if not self._dirty and time.monotonic() < self._busy_until:
            return
        if self.store.revision != self._revision or self._dirty:
            self._revision = self.store.revision
            self._dirty = False
            try:
                self.reload()
            except Exception:  # noqa: BLE001 - lỗi hiển thị không làm treo app
                log.exception("Lỗi vẽ trang %s", self.title)

    def mark_dirty(self) -> None:
        self._dirty = True
        self.refresh()

    def touch(self, _event=None) -> None:
        """Người dùng đang cuộn/bấm trên bảng: dữ liệu mới (lượt đọc file, lượt gửi) đợi 2 giây mới vẽ lại."""
        self._busy_until = time.monotonic() + BUSY_SECONDS

    def reload(self) -> None:  # pragma: no cover - lớp con làm
        raise NotImplementedError


# ====================================================================== Danh sách đơn pha chế


class OrdersPage(_StorePage):
    nav_key = "orders"
    icon_name = "orders"
    title = "Danh sách đơn pha chế"
    subtitle = "Các đơn app đã đọc từ file eHospital (Yêu cầu pha, Đã pha). Bấm một đơn hoặc dòng thuốc để xem đủ các cột bên dưới."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        bar_card = Card(self, padding=12)
        bar_card.pack(fill="x")
        self.filters = FilterBar(bar_card.body, self.mark_dirty)
        self.filters.pack(fill="x")
        row2 = ttk.Frame(bar_card.body, style="Panel.TFrame")
        row2.pack(fill="x", pady=(8, 0))
        self.only_issues = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Chỉ đơn cần xem lại (trường trống, số lượng)", style="Switch.TCheckbutton",
                        variable=self.only_issues, command=self.mark_dirty).pack(side="left")
        self.only_missing = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Chỉ đơn chưa có trên web", style="Switch.TCheckbutton",
                        variable=self.only_missing, command=self.mark_dirty).pack(side="left", padx=(16, 0))
        self.expand = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="Hiện dòng thuốc", style="Switch.TCheckbutton",
                        variable=self.expand, command=self._toggle_expand).pack(side="left", padx=16)
        self.count = CardLabel(row2, text="", kind="body")
        self.count.pack(side="right")
        # Nhãn màu vẽ thành ảnh (ttk.Treeview không tô màu riêng từng chữ, bản 0.6 hiện ký hiệu màu đen).
        self.badges = BadgePainter(self, self.fonts.small, ROW_HEIGHT)
        legend_box = tk.Frame(bar_card.body, bg=theme.CARD)
        legend_box.pack(anchor="w", fill="x", pady=(8, 0))
        self._legend_images = []
        per_row = (len(view.LEGEND_ITEMS) + 1) // 2  # hai hàng, khỏi bị cắt khi cửa sổ hẹp
        legend = None
        for i, (badge, meaning) in enumerate(view.LEGEND_ITEMS):
            if i % per_row == 0:
                legend = tk.Frame(legend_box, bg=theme.CARD)
                legend.pack(anchor="w", pady=(0 if i == 0 else 4, 0))
            img = self.badges.image([badge])
            if img is not None:
                self._legend_images.append(img)
                tk.Label(legend, image=img, bg=theme.CARD, bd=0).pack(side="left")
            else:
                fg, bg = theme.TONES[badge[2]]
                tk.Label(legend, text=view.badge_text(badge), font=self.fonts.small, fg=fg, bg=bg,
                         padx=6, pady=1).pack(side="left")
            if meaning:
                CardLabel(legend, text=meaning, kind="muted").pack(side="left", padx=(4, 12))
            else:
                tk.Frame(legend, bg=theme.CARD, width=12).pack(side="left")

        panes = ttk.Panedwindow(self, orient="vertical")
        panes.pack(fill="both", expand=True, pady=(12, 0))
        table = Card(panes, padding=0)
        cols = ("ma_don", "ten", "ma", "khoa", "ngay", "ma_duoc", "trang_thai")
        self.tree = ttk.Treeview(table.body, columns=cols, show="tree headings", selectmode="browse")
        # Cột đầu (#0) chỉ còn mũi tên mở / đóng đơn. Nhãn trạng thái có màu nằm ở cột cuối bên phải
        # (anh Huy muốn trạng thái bên phải), vẽ đè bằng BadgeColumn vì Treeview chỉ đặt ảnh được ở cột #0.
        self.tree.heading("#0", text="", anchor="w")
        self.tree.column("#0", width=34, stretch=False, anchor="w", minwidth=34)
        # Mỗi giá trị một ô riêng, không gộp chữ, không xuống dòng (bản 0.6).
        # Hàng đơn (đậm) dùng chữ trước dấu "/", hàng thuốc bên dưới dùng chữ sau dấu "/".
        for col, text, width, stretch in (
            ("ma_don", "Mã đơn  /  Nguồn", 130, False),
            ("ten", "Bệnh nhân  /  Thuốc", 160, True),
            ("ma", "Mã BN  /  Số lượng", 118, False),
            ("khoa", "Khoa  /  Hoạt chất - hàm lượng", 160, True),
            ("ngay", "Ngày y lệnh  /  Lô · Hạn dùng", 172, False),
            ("ma_duoc", "Mã dược", 70, False),
            ("trang_thai", "Trạng thái", 250, False),
        ):
            self.tree.heading(col, text=text, anchor="w")
            # cột chữ dài không co dưới 150 px (khỏi cắt tên); hẹp quá thì dùng thanh cuộn ngang
            self.tree.column(col, width=width, stretch=stretch, anchor="w", minwidth=150 if stretch else 60)
        fonts = self.fonts
        self.tree.tag_configure("order", background=theme.ROW_ORDER, font=fonts.body_bold)
        self.tree.tag_configure("order_issue", background=theme.ROW_WARN, font=fonts.body_bold,
                                foreground=theme.TONES["warn"][0])
        self.tree.tag_configure("line", foreground=theme.TEXT)
        self.tree.tag_configure("line_alt", background=theme.ROW_ALT)
        self.tree.tag_configure("issue", foreground=theme.TONES["warn"][0])
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(table.body, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        self._row_images: dict[str, object] = {}
        self.status_col = BadgeColumn(self.tree, "trang_thai", self._row_images.get)
        self.status_col.on_scroll = self.touch
        for w, seq in ((self.tree, "<KeyPress>"), (self.tree, "<ButtonPress-1>"), (ys, "<ButtonPress-1>"),
                       (ys, "<B1-Motion>")):
            w.bind(seq, self.touch, add="+")
        self.tree.bind("<Configure>", self._on_tree_resize, add="+")
        panes.add(table, weight=3)

        self.detail = DetailPane(panes, self.fonts)
        panes.add(self.detail, weight=2)
        self._orders: dict[str, OrderSummary] = {}
        self._lines: dict[str, list] = {}
        self._line_by_iid: dict[str, object] = {}
        self.detail.show_message("Chọn một đơn để xem đầy đủ thông tin: mỗi dòng thuốc một hàng, mỗi cột Excel một cột.")

    def _status_text(self) -> str:
        text = super()._status_text()
        store = self.store
        if store is None:
            return text
        try:
            web = view.web_status_text(store.get_meta("web_checked_at"), store.get_meta("web_worker"),
                                       store.get_meta("web_error"))
        except Exception:  # noqa: BLE001
            return text
        return f"{text}   ·   {web}" if text else web

    def _on_tree_resize(self, event) -> None:
        if abs(event.width - getattr(self, "_tree_w", 0)) > 8:
            self._tree_w = event.width
            self._fit_columns()

    def _fit_columns(self) -> None:
        """Chia phần trống cho hai cột chữ dài (tên, khoa) để cột Trạng thái bên phải luôn thấy được."""
        width = self.tree.winfo_width()
        if width < 300:
            return
        fixed = sum(int(self.tree.column(c, "width")) for c in ("#0", "ma_don", "ma", "ngay", "ma_duoc", "trang_thai"))
        each = max(150, (width - fixed - 4) // 2)
        self.tree.column("ten", width=each)
        self.tree.column("khoa", width=each)
        self.status_col.schedule()

    def _toggle_expand(self) -> None:
        for iid in self.tree.get_children():
            self.tree.item(iid, open=self.expand.get())
        self.status_col.schedule()

    def reload(self) -> None:
        store = self.store
        self.filters.set_options(store.days(), store.khoa_names())
        day, khoa, query = self.filters.values()
        orders = store.orders(day, khoa, query or None, limit=MAX_ORDERS + 1)
        if self.only_issues.get():
            orders = [o for o in orders if o.issue_lines or o.qty_lines]
        if self.only_missing.get():
            orders = [o for o in orders if o.web_found is False]
        cut = len(orders) > MAX_ORDERS
        orders = orders[:MAX_ORDERS]
        lines = store.lines_for(o.order_key for o in orders)

        selected = self.tree.selection()
        keep = selected[0] if selected else ""
        yview = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self._orders = {o.order_key: o for o in orders}
        self._lines = lines
        self._line_by_iid.clear()
        self._row_images.clear()
        open_rows = self.expand.get()
        widest = 0
        for o in orders:
            iid = f"o:{o.order_key}"
            badges = view.order_badges(o)
            img = self.badges.image(badges)
            widest = max(widest, img.width() if img else 0)
            if img:
                self._row_images[iid] = img
            self.tree.insert(
                "", "end", iid=iid, text="", open=open_rows,
                values=(o.ma_don or "(không có mã đơn)", o.ten_bn, o.ma_bn, o.khoa, view.order_time(o), "",
                        "" if img else view.badges_text(badges)),
                tags=("order_issue",) if (o.issue_lines or o.qty_lines) else ("order",),
            )
            for n, line in enumerate(lines.get(o.order_key, [])):
                liid = f"l:{line.id}"
                self._line_by_iid[liid] = line
                c = view.line_cells(line)
                tags = ["issue"] if line.issues else ["line"]
                if n % 2:
                    tags.append("line_alt")
                lbadges = view.line_badges(line, o)
                limg = self.badges.image(lbadges)
                widest = max(widest, limg.width() if limg else 0)
                if limg:
                    self._row_images[liid] = limg
                self.tree.insert(
                    iid, "end", iid=liid, text="",
                    values=(view.line_source(line), c["ten"], c["sl"], c["hc"], c["lo"], c["ma_duoc"],
                            "" if limg else view.badges_text(lbadges)),
                    tags=tags,
                )
        if widest:
            # cột Trạng thái đủ rộng cho nhãn dài nhất
            self.tree.column("trang_thai", width=max(120, widest + 14))
            self._fit_columns()
        n_lines = sum(len(v) for v in lines.values())
        stats = store.stats()
        text = f"{len(orders)} đơn, {n_lines} dòng thuốc"
        if cut:
            text += f" (chỉ hiện {MAX_ORDERS} đơn đầu, lọc theo ngày để xem hết)"
        text += f"   ·   cả kho: {stats['orders']} đơn từ {stats['files']} file"
        self.count.configure(text=text)
        self.status_col.schedule()
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
            self.tree.see(keep)
        else:
            self.tree.yview_moveto(yview)
            if not orders:
                empty = ("Chưa có đơn nào. App đọc file Yêu cầu pha / Đã pha trong thư mục exports mỗi phút."
                         if not stats["lines"] else "Không có đơn nào khớp bộ lọc.")
                self.detail.show_message(empty)

    def _show_detail(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("o:"):
            key = iid[2:]
            order = self._orders.get(key)
            if order is None:
                return
            lines = self._lines.get(key, [])
            note = view.order_note(order)
        else:
            line = self._line_by_iid.get(iid)
            if line is None:
                return
            order = self._orders.get(line.order_key)
            lines = [line]
            note = view.line_note(line)
        if order is not None:
            self.detail.set_strip(view.order_strip(order))
        self.detail.note.configure(text=note)
        cols, rows, warn = view.detail_table(lines)
        self.detail.set_table(cols, rows, warn)


# ====================================================================== Thuốc pha chế


class DrugsPage(_StorePage):
    nav_key = "drugs"
    icon_name = "drugs"
    title = "Thuốc pha chế"
    subtitle = "Các thuốc trong những đơn app đã đọc, gom theo mã dược (mỗi thuốc một dòng, không lặp)."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        bar_card = Card(self, padding=12)
        bar_card.pack(fill="x")
        self.filters = FilterBar(bar_card.body, self.mark_dirty, default_all_days=True)
        self.filters.pack(fill="x")
        self.count = CardLabel(bar_card.body, text="", kind="body")
        self.count.pack(anchor="w", pady=(8, 0))

        panes = ttk.Panedwindow(self, orient="vertical")
        panes.pack(fill="both", expand=True, pady=(12, 0))
        table = Card(panes, padding=0)
        cols = ("ma", "ten", "hc", "dv", "don", "yc", "dp", "lo", "cuoi")
        self.tree = ttk.Treeview(table.body, columns=cols, show="headings", selectmode="browse")
        for col, text, width, stretch, anchor in (
            ("ma", "Mã dược", 90, False, "w"),
            ("ten", "Tên thuốc", 260, True, "w"),
            ("hc", "Hoạt chất - hàm lượng", 230, True, "w"),
            ("dv", "Đơn vị", 70, False, "w"),
            ("don", "Số đơn", 70, False, "e"),
            ("yc", "SL yêu cầu", 90, False, "e"),
            ("dp", "SL đã pha", 90, False, "e"),
            ("lo", "Số lô", 70, False, "e"),
            ("cuoi", "Ngày gần nhất", 120, False, "w"),
        ):
            self.tree.heading(col, text=text, anchor=anchor, command=lambda c=col: self._sort(c))
            self.tree.column(col, width=width, stretch=stretch, anchor=anchor)
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        panes.add(table, weight=3)
        self.detail = DetailPane(panes, self.fonts, tables=2, titles=("Số lô (file Đã pha)", "Theo khoa"))
        panes.add(self.detail, weight=2)
        self._drugs: dict[str, DrugSummary] = {}
        self._sort_col = "ten"
        self._sort_desc = False
        self.tree.tag_configure("alt", background=theme.ROW_ALT)
        self.detail.show_message("Chọn một thuốc để xem tên trong eHospital, số lô và số đơn theo khoa.")

    def _sort(self, col: str) -> None:
        self._sort_desc = (not self._sort_desc) if col == self._sort_col else col in ("don", "yc", "dp", "lo", "cuoi")
        self._sort_col = col
        self.mark_dirty()

    def _sort_key(self, d: DrugSummary):
        return {
            "ma": d.ma_thuoc, "ten": d.ten_thuoc.casefold(), "hc": d.hoat_chat.casefold(), "dv": d.don_vi,
            "don": d.orders, "yc": d.yc_total, "dp": d.dp_total, "lo": d.lots, "cuoi": d.last_day,
        }[self._sort_col]

    def reload(self) -> None:
        store = self.store
        self.filters.set_options(store.days(), store.khoa_names())
        day, khoa, query = self.filters.values()
        drugs = sorted(store.drugs(day, khoa, query or None), key=self._sort_key, reverse=self._sort_desc)
        selected = self.tree.selection()
        keep = selected[0] if selected else ""
        self.tree.delete(*self.tree.get_children())
        self._drugs = {d.key: d for d in drugs}
        for n, d in enumerate(drugs):
            self.tree.insert("", "end", iid=d.key, values=view.drug_row(d), tags=("alt",) if n % 2 else ())
        self.count.configure(text=f"{len(drugs)} thuốc (gom theo mã dược)")
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        elif not drugs:
            self.detail.show_message("Chưa có thuốc nào." if not store.stats()["lines"] else "Không có thuốc nào khớp bộ lọc.")

    def _show_detail(self) -> None:
        sel = self.tree.selection()
        d = self._drugs.get(sel[0]) if sel else None
        if d is None:
            return
        day, khoa, _q = self.filters.values()
        extra = self.store.drug_detail(d.key, day, khoa)
        self.detail.set_strip(view.drug_strip(d))
        self.detail.note.configure(text=view.drug_names(d))
        self.detail.set_table(["Số lô", "Hạn dùng", "Số đơn", "Số lượng"], view.lot_rows(extra), numeric=(2, 3))
        self.detail.set_table(["Khoa", "Số đơn"], view.khoa_rows(extra), index=1, numeric=(1,))
