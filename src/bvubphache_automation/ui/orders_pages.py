"""Trang Danh sách đơn pha chế và Thuốc pha chế: xem các đơn app đã đọc từ file eHospital.

Dữ liệu ở data/don-pha-che.sqlite3 (orders/store.py), luồng nền orders/ingest.py nạp file mới mỗi phút.
"""

from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import TYPE_CHECKING

from ..orders import view
from ..orders.store import DrugSummary, OrderSummary
from . import theme
from .pages import Page
from .widgets import Card, CardLabel

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

MAX_ORDERS = 1500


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
        self.day_box.bind("<<ComboboxSelected>>", lambda _e: self.on_change())
        self.khoa_box.bind("<<ComboboxSelected>>", lambda _e: self.on_change())
        self._after = None
        self.query.trace_add("write", lambda *_: self._debounce())
        self._initialized = False

    def _debounce(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
        self._after = self.after(300, self.on_change)

    def set_options(self, days: list[tuple[str, int]], khoa: list[str]) -> None:
        options = [view.ALL_DAYS]
        self._day_map = {view.ALL_DAYS: None}
        for iso, count in days:
            label = view.day_option(iso, count)
            options.append(label)
            self._day_map[label] = iso
        current_iso = self._day_map.get(self.day.get(), "__keep__")
        self.day_box.configure(values=options)
        if not self._initialized and days:
            self._initialized = True
            if not self.default_all_days:
                self.day.set(options[1])  # ngày mới nhất
        elif self.day.get() not in self._day_map:
            # nhãn đổi vì số đơn đổi: giữ đúng ngày đang chọn
            match = next((lbl for lbl, iso in self._day_map.items() if iso == current_iso), None)
            label_iso = self._selected_iso_text()
            match = match or next((lbl for lbl, iso in self._day_map.items() if iso and iso == label_iso), None)
            self.day.set(match or view.ALL_DAYS)
        khoa_options = [view.ALL_KHOA] + [k or "(không có khoa)" for k in khoa]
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


def _detail_box(master: tk.Misc, fonts) -> tk.Text:
    frame = tk.Frame(master, bg=theme.CARD, highlightbackground=theme.BORDER, highlightthickness=1)
    text = tk.Text(
        frame, wrap="none", font=fonts.code, state="disabled", bg=theme.CARD, fg=theme.TEXT, relief="flat",
        padx=12, pady=10, borderwidth=0, height=12,
    )
    ys = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    xs = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    ys.pack(side="right", fill="y")
    xs.pack(side="bottom", fill="x")
    text.pack(side="left", fill="both", expand=True)
    text.tag_configure("warn", foreground=theme.TONES["warn"][0])
    text.frame = frame  # type: ignore[attr-defined]
    return text


def _set_text(widget: tk.Text, content: str) -> None:
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", content)
    start = "1.0"
    while True:
        pos = widget.search("⚠", start, stopindex="end")
        if not pos:
            break
        widget.tag_add("warn", pos, f"{pos} lineend")
        start = f"{pos} lineend"
    widget.configure(state="disabled")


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

    def reload(self) -> None:  # pragma: no cover - lớp con làm
        raise NotImplementedError


# ====================================================================== Danh sách đơn pha chế


class OrdersPage(_StorePage):
    title = "Danh sách đơn pha chế"
    subtitle = "Các đơn app đã đọc từ file eHospital (Yêu cầu pha, Đã pha). Bấm một đơn hoặc một dòng thuốc để xem đủ các cột."

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        bar_card = Card(self, padding=12)
        bar_card.pack(fill="x")
        self.filters = FilterBar(bar_card.body, self.mark_dirty)
        self.filters.pack(fill="x")
        row2 = ttk.Frame(bar_card.body, style="Panel.TFrame")
        row2.pack(fill="x", pady=(8, 0))
        self.only_issues = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Chỉ đơn có trường trống", style="Switch.TCheckbutton",
                        variable=self.only_issues, command=self.mark_dirty).pack(side="left")
        self.expand = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="Hiện dòng thuốc", style="Switch.TCheckbutton",
                        variable=self.expand, command=self._toggle_expand).pack(side="left", padx=16)
        self.count = CardLabel(row2, text="", kind="body")
        self.count.pack(side="right")
        self.legend = CardLabel(bar_card.body, text=view.LEGEND, kind="muted", wraplength=1000, justify="left")
        self.legend.pack(anchor="w", fill="x", pady=(8, 0))

        panes = ttk.Panedwindow(self, orient="vertical")
        panes.pack(fill="both", expand=True, pady=(12, 0))
        table = Card(panes, padding=0)
        cols = ("ten", "ma_bn", "khoa", "ngay", "trang_thai")
        self.tree = ttk.Treeview(table.body, columns=cols, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Mã đơn / nguồn", anchor="w")
        self.tree.column("#0", width=190, stretch=False, anchor="w")
        for col, text, width, stretch in (
            ("ten", "Tên bệnh nhân  /  thuốc và thông tin", 360, True),
            ("ma_bn", "Mã BN", 95, False),
            ("khoa", "Khoa", 180, False),
            ("ngay", "Ngày y lệnh", 135, False),
            ("trang_thai", "Trạng thái", 300, False),
        ):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, stretch=stretch, anchor="w")
        self.tree.tag_configure("line", foreground=theme.MUTED)
        self.tree.tag_configure("issue", foreground=theme.TONES["warn"][0])
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(table.body, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        panes.add(table, weight=3)

        self.detail = _detail_box(panes, self.fonts)
        panes.add(self.detail.frame, weight=2)
        self._orders: dict[str, OrderSummary] = {}
        self._lines: dict[str, list] = {}
        self._line_by_iid: dict[str, object] = {}
        self.bind("<Configure>", lambda e: self.legend.configure(wraplength=max(400, e.width - 90)))
        _set_text(self.detail, "Chọn một đơn để xem đầy đủ thông tin.")

    def _toggle_expand(self) -> None:
        for iid in self.tree.get_children():
            self.tree.item(iid, open=self.expand.get())

    def reload(self) -> None:
        store = self.store
        self.filters.set_options(store.days(), store.khoa_names())
        day, khoa, query = self.filters.values()
        orders = store.orders(day, khoa, query or None, limit=MAX_ORDERS + 1)
        if self.only_issues.get():
            orders = [o for o in orders if o.issue_lines]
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
        open_rows = self.expand.get()
        for o in orders:
            iid = f"o:{o.order_key}"
            self.tree.insert(
                "", "end", iid=iid, text=o.ma_don or "(không có mã đơn)", open=open_rows,
                values=(o.ten_bn, o.ma_bn, o.khoa, view.order_time(o), view.order_status(o)),
                tags=("issue",) if o.issue_lines else (),
            )
            for line in lines.get(o.order_key, []):
                liid = f"l:{line.id}"
                self._line_by_iid[liid] = line
                self.tree.insert(
                    iid, "end", iid=liid, text=f"   {view.line_source(line)}",
                    values=(view.line_text(line), "", "", "", view.line_status(line)),
                    tags=("issue",) if line.issues else ("line",),
                )
        n_lines = sum(len(v) for v in lines.values())
        stats = store.stats()
        text = f"{len(orders)} đơn, {n_lines} dòng thuốc"
        if cut:
            text += f" (chỉ hiện {MAX_ORDERS} đơn đầu, lọc theo ngày để xem hết)"
        text += f"   ·   cả kho: {stats['orders']} đơn từ {stats['files']} file"
        self.count.configure(text=text)
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
            self.tree.see(keep)
        else:
            self.tree.yview_moveto(yview)
            if not orders:
                empty = ("Chưa có đơn nào. App đọc file Yêu cầu pha / Đã pha trong thư mục exports mỗi phút."
                         if not stats["lines"] else "Không có đơn nào khớp bộ lọc.")
                _set_text(self.detail, empty)

    def _show_detail(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("o:"):
            key = iid[2:]
            order = self._orders.get(key)
            if order is not None:
                _set_text(self.detail, view.order_detail(order, self._lines.get(key, [])))
        else:
            line = self._line_by_iid.get(iid)
            if line is not None:
                _set_text(self.detail, view.line_detail(line))


# ====================================================================== Thuốc pha chế


class DrugsPage(_StorePage):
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
            ("lo", "Số lô", 60, False, "e"),
            ("cuoi", "Ngày gần nhất", 110, False, "w"),
        ):
            self.tree.heading(col, text=text, anchor=anchor, command=lambda c=col: self._sort(c))
            self.tree.column(col, width=width, stretch=stretch, anchor=anchor)
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        panes.add(table, weight=3)
        self.detail = _detail_box(panes, self.fonts)
        panes.add(self.detail.frame, weight=2)
        self._drugs: dict[str, DrugSummary] = {}
        self._sort_col = "ten"
        self._sort_desc = False
        _set_text(self.detail, "Chọn một thuốc để xem tên trong eHospital, số lô và số đơn theo khoa.")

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
        for d in drugs:
            self.tree.insert("", "end", iid=d.key, values=view.drug_row(d))
        self.count.configure(text=f"{len(drugs)} thuốc (gom theo mã dược)")
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        elif not drugs:
            _set_text(self.detail, "Chưa có thuốc nào." if not store.stats()["lines"] else "Không có thuốc nào khớp bộ lọc.")

    def _show_detail(self) -> None:
        sel = self.tree.selection()
        d = self._drugs.get(sel[0]) if sel else None
        if d is None:
            return
        day, khoa, _q = self.filters.values()
        _set_text(self.detail, view.drug_detail(d, self.store.drug_detail(d.key, day, khoa)))
