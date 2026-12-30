"""Trang "In nhãn": đơn hôm nay, xem trước nhãn, In lại, ô nhập STT pha chế và dịch vụ/BHYT (không bắt buộc).

Bản 0.9: khung "Máy in nhãn" ở đầu trang cho DS thấy máy in nào đang dùng, Windows báo trạng thái gì, chọn máy in,
in thử, mở hàng đợi, bật / tạm dừng in tự động. App in luôn khi có đơn, không chờ nhập STT / dịch vụ.

Vòng in chạy ở printing/auto_print.py và luôn tự đọc lại kho đơn trước khi in, không dùng gì của trang này.
Danh sách đơn nạp ở luồng nền (xem orders_pages._StorePage). Mở lại trang thì thấy ngay bảng lần trước; khi bảng chưa
kịp cập nhật, dòng đầu trang ghi "Đang cập nhật trạng thái in" để không ai nhầm trạng thái cũ là trạng thái lúc này. Trang này ghi lựa chọn vào cài đặt / kho đơn và đánh thức vòng in.
"""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import APP_NAME
from ..printing.label_rules import brand_display, is_vehicle, plan_label
from ..printing.label_view import FILTER_ALL, FILTERS, label_status, matches_filter, time_text, will_print
from . import theme
from .orders_pages import _StorePage
from .tree_sync import Row, TreeSync
from .widgets import Card, CardLabel, Pill, put

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

PREVIEW_DPI = 96  # xem trước trên màn hình: nhỏ hơn 203 dpi của máy in
PREVIEW_MAX_W = 300  # thu nhỏ ảnh xem trước cho vừa khung bên phải
DV_LABELS = {"dv": "Dịch vụ", "bhyt": "BHYT", "": "Chưa chọn"}


def drug_names(lines) -> str:
    """Tên thuốc của đơn (bỏ dung môi) cho cột Thuốc khi app không tự dựng được nhãn."""
    names: list[str] = []
    for ln in lines:
        name = brand_display(ln)
        if name and not is_vehicle(ln) and name not in names:
            names.append(name)
    return ", ".join(names)


def catalog_note(n: int, read_at: str) -> str:
    """Dòng cho DS biết danh mục pha thuốc (tính ml) lấy từ web lúc nào."""
    when = ""
    if len(read_at or "") >= 16 and read_at[4] == "-" and read_at[7] == "-":
        when = f" lúc {read_at[11:16]} {read_at[8:10]}/{read_at[5:7]}"
    return f"danh mục pha thuốc (tính ml) lấy từ web{when}, {n} thuốc có nồng độ"


def today() -> datetime:
    """Ngày của trang (công cụ chụp ảnh thay hàm này để dùng ngày của dữ liệu giả)."""
    return datetime.now()


class PlanCache:
    """Nhớ nhãn đã dựng của từng đơn để lần nạp sau khỏi dựng lại.

    Chỉ dùng lại khi MỌI thứ plan_label nhận vào còn y nguyên (dòng thuốc, STT, dịch vụ, ngày, danh mục pha thuốc, cách
    web chia nhãn), nên kết quả luôn giống hệt dựng mới. Chỉ dùng cho màn hình: vòng in luôn tự dựng lại."""

    def __init__(self, plan=plan_label):
        self._plan = plan
        self._items: dict[str, tuple[tuple, object, object]] = {}  # mã đơn -> (đầu vào, danh mục, nhãn)

    def get(self, ma_don: str, lines, stt: str, dv, day: datetime, catalog, web):
        inputs = (tuple(lines), stt, dv, day.date(), None if web is None else tuple(web))
        got = self._items.get(ma_don)
        # Danh mục so bằng "is": file danh mục đổi thì CatalogFile tạo đối tượng mới.
        if got is not None and got[1] is catalog and got[0] == inputs:
            return got[2]
        plan = self._plan(lines, stt, dv, day, catalog, web)
        self._items[ma_don] = (inputs, catalog, plan)
        return plan

    def keep_only(self, codes) -> None:
        wanted = set(codes)
        for code in [c for c in self._items if c not in wanted]:
            del self._items[code]


class LabelsPage(_StorePage):
    nav_key = "labels"
    icon_name = "print"
    title = "In nhãn"
    subtitle = ("Đơn hôm nay. Đơn đã có trong file Đã pha: app tra web, giữ đơn rồi tự in nhãn, "
                "đơn web đã in thì bỏ qua. "
                "STT pha chế và dịch vụ không bắt buộc: nhập trước khi in thì có trên nhãn, chưa nhập thì để trống.")

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        self.btn_scan.pack_forget()
        self._printer_names: list[str] = []
        self._names_loading = False
        self._test_running = False
        self._build_printer_card(app)
        self._selected = ""
        self._preview_img = None
        self._plans: dict[str, object] = {}
        self._rows: dict[str, dict] = {}
        self._day = ""  # ngày của danh sách đang hiện
        self._plan_cache = PlanCache()

        # Bộ lọc (anh Huy 23/12): Tất cả, Yêu cầu, Đã pha, In nhãn, Không in nhãn; số đơn mỗi nhóm trong ngoặc.
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Xem:").pack(side="left", padx=(0, 8))
        self.filter = tk.StringVar(value=FILTER_ALL)
        self._filter_buttons: dict[str, ttk.Radiobutton] = {}
        for kind, text in FILTERS:
            btn = ttk.Radiobutton(bar, text=text, value=kind, variable=self.filter, command=self._pick_filter)
            btn.pack(side="left", padx=(0, 14))
            self._filter_buttons[kind] = btn
        self._all_rows: list[tuple[str, tuple, str, bool, bool]] = []  # (mã đơn, giá trị cột, tông, đã pha, in)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        side = Card(body, padding=14)
        side.pack(side="right", fill="y", padx=(12, 0))  # đóng gói trước bảng để khung bên phải không bị bóp
        table = Card(body, padding=0)
        table.pack(side="left", fill="both", expand=True)
        # STT: số thứ tự đơn trong ngày (1 = đơn app thấy đầu tiên), như cột STT của file Excel.
        # Phân loại: "Đã pha" khi đơn đã có trong file Đã pha, chưa có thì "Yêu cầu" (đơn đang đợi).
        cols = ("so_tt", "ma_don", "phan_loai", "ngay_y_lenh", "khoa", "ten", "thuoc", "stt", "loai", "trang_thai")
        self.tree = ttk.Treeview(table.body, columns=cols, show="headings", selectmode="browse")
        for col, text, width, stretch in (
            ("so_tt", "STT", 40, False),
            ("ma_don", "Mã đơn", 100, False),
            ("phan_loai", "Phân loại", 80, False),
            ("ngay_y_lenh", "Ngày y lệnh", 138, False),
            ("khoa", "Khoa", 110, True),
            ("ten", "Bệnh nhân", 110, True),
            ("thuoc", "Thuốc trên nhãn", 140, True),
            ("stt", "STT pha chế", 88, False),
            ("loai", "Loại", 62, False),
            ("trang_thai", "Trạng thái", 190, True),
        ):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, stretch=stretch, anchor="w", minwidth=40)
        for tone, (fg, bg) in theme.TONES.items():
            self.tree.tag_configure(tone, foreground=fg)
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(table.body, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")  # màn hình nhỏ (1024x768) vẫn kéo ngang xem đủ cột
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.sync = TreeSync(self.tree)
        for seq in ("<KeyPress>", "<ButtonPress-1>", "<MouseWheel>"):
            self.tree.bind(seq, self.touch, add="+")

        sb = side.body
        self.sel_title = CardLabel(sb, text="Chọn một đơn", kind="title")
        self.sel_title.pack(anchor="w")
        self.sel_state = CardLabel(sb, text="", kind="muted", wraplength=330)
        self.sel_state.pack(anchor="w", pady=(2, 10))
        form = ttk.Frame(sb, style="Panel.TFrame")
        form.pack(anchor="w", fill="x")
        CardLabel(form, text="STT pha chế", kind="bold").grid(row=0, column=0, sticky="w")
        self.stt = tk.StringVar()
        self.stt_entry = ttk.Entry(form, textvariable=self.stt, width=8)
        self.stt_entry.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.stt_entry.bind("<Return>", lambda _e: self._save())
        CardLabel(form, text="Loại", kind="bold").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.dv = tk.StringVar(value="")
        radios = ttk.Frame(form, style="Panel.TFrame")
        radios.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=(8, 0))
        for value in ("dv", "bhyt"):
            ttk.Radiobutton(radios, text=DV_LABELS[value], value=value, variable=self.dv).pack(side="left", padx=(0, 10))
        buttons = ttk.Frame(sb, style="Panel.TFrame")
        buttons.pack(anchor="w", pady=(12, 10))
        self.btn_save = ttk.Button(buttons, text="Lưu", style="Accent.TButton", command=self._save)
        self.btn_save.pack(side="left")
        self.btn_reprint = ttk.Button(buttons, text="Xét lại", command=self._reprint)
        self.btn_reprint.pack(side="left", padx=(8, 0))
        CardLabel(sb, text="Xem trước nhãn", kind="muted").pack(anchor="w")
        self.preview = tk.Label(sb, bg=theme.CARD, bd=1, relief="solid", text="(chưa chọn đơn)", width=40, height=18)
        self.preview.pack(anchor="w", pady=(4, 0))
        self._set_form_state(False)

    # ------------------------------------------------------------ khung Máy in nhãn
    def _build_printer_card(self, app: "MainWindow") -> None:
        card = Card(self, padding=12)
        card.pack(fill="x", pady=(0, 12))
        b = card.body
        row0 = ttk.Frame(b, style="Panel.TFrame")
        row0.pack(fill="x")
        CardLabel(row0, text="Máy in nhãn", kind="title").pack(side="left")
        self.printer_var = tk.StringVar()
        self.printer_combo = ttk.Combobox(row0, textvariable=self.printer_var, state="readonly", width=30)
        self.printer_combo.pack(side="left", padx=(12, 0))
        self.printer_combo.bind("<<ComboboxSelected>>", lambda _e: self._choose_printer())
        self.printer_state_pill = Pill(row0, app.fonts)
        self.printer_state_pill.pack(side="left", padx=(12, 0))
        row1 = ttk.Frame(b, style="Panel.TFrame")
        row1.pack(fill="x", pady=(10, 0))
        self.btn_toggle_print = ttk.Button(row1, text="Bật in tự động", style="Accent.TButton", command=self._toggle_print)
        self.btn_toggle_print.pack(side="left")
        self.btn_test = ttk.Button(row1, text="In thử", command=self._print_test)
        self.btn_test.pack(side="left", padx=(8, 0))
        self.btn_queue = ttk.Button(row1, text="Hàng đợi in", command=self._open_queue)
        self.btn_queue.pack(side="left", padx=(8, 0))
        self.btn_printer_refresh = ttk.Button(row1, text="Làm mới", command=self._refresh_printer)
        self.btn_printer_refresh.pack(side="left", padx=(8, 0))
        self.auto_pill = Pill(row1, app.fonts)
        self.auto_pill.pack(side="left", padx=(12, 0))
        self.printer_note = CardLabel(b, text="", kind="muted", wraplength=900)
        self.printer_note.pack(anchor="w", fill="x", pady=(8, 0))
        self._load_printer_names()

    def _current_printer(self) -> str:
        cfg = self.printer.cfg if self.printer is not None else self._cfg()
        return cfg.printer_name if cfg is not None else ""

    def _load_printer_names(self) -> None:
        """Đọc danh sách máy in Windows trong luồng riêng (máy in mạng có lúc chậm)."""
        if self._names_loading:
            return
        self._names_loading = True

        def work():
            try:
                from ..printing.gdi import printer_names

                names = printer_names()
            except Exception as exc:  # noqa: BLE001 - không phải Windows, thiếu pywin32
                log.info("Không đọc được danh sách máy in: %s", exc)
                names = []
            try:
                self.after(0, lambda: self._set_printer_names(names))
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=work, name="ds-may-in", daemon=True).start()

    def _set_printer_names(self, names: list[str]) -> None:
        self._names_loading = False
        current = self._current_printer()
        if current and current not in names:
            names = [current] + list(names)  # máy đang chọn mà Windows không có: vẫn hiện để DS thấy
        self._printer_names = list(names)
        put(self.printer_combo, values=self._printer_names)
        self._update_printer_card()

    def _update_printer_card(self) -> None:
        p = self.printer
        name = self._current_printer()
        if self.printer_var.get() != name:
            self.printer_var.set(name)
        if not name:
            self.printer_state_pill.set("Chưa chọn máy in", "warn")
        else:
            state = p.printer_state if p is not None else None
            if state is None:
                self.printer_state_pill.set("Chưa đọc trạng thái", "off")
            else:
                self.printer_state_pill.set(state.text, state.tone)
        on = bool(p is not None and p.printing_on)
        if on:
            put(self.btn_toggle_print, text="Tạm dừng in tự động", style="TButton")
            self.auto_pill.set("In tự động đang bật", "ok")
        else:
            put(self.btn_toggle_print, text="Bật in tự động", style="Accent.TButton")
            self.auto_pill.set("In tự động đang tạm dừng, chỉ xem trước", "off")
        has = "normal" if name else "disabled"
        put(self.btn_test, state="disabled" if self._test_running or not name else "normal")
        put(self.btn_queue, state=has)
        put(self.btn_toggle_print, state="normal" if p is not None else "disabled")
        put(self.printer_note, text=self._printer_note(p, name))

    def _printer_note(self, p, name: str) -> str:
        parts = []
        settings = self.app.settings
        if settings is not None:
            items = settings.khoa_list()
            parts.append(f"{sum(1 for k in items if k.auto_print)}/{len(items)} khoa bật in tự động (đổi ở trang Cài đặt)")
        if p is not None and p.catalog_file is not None:
            cat = p.catalog()
            if cat is not None:
                parts.append(catalog_note(cat.with_concentration, cat.read_at))
            else:
                err = getattr(p.catalog_file, "error", "") or "chưa lấy được từ web"
                parts.append(f"danh mục pha thuốc {err} nên ô ml trên nhãn để trống")
        state = p.printer_state if p is not None else None
        if state is not None and state.found:
            if state.port:
                parts.append(f"cổng {state.port}")
            parts.append(f"{state.jobs} lệnh trong hàng đợi")
        if p is not None and p.last_run is not None:
            text = f"xét đơn lúc {p.last_run:%H:%M:%S}"
            res = p.last_result
            if res is not None and res.error:
                text += f": {res.error}"
            parts.append(text)
        note = " · ".join(parts)
        if name:
            note += (". Trạng thái lấy từ Windows: có máy in USB Windows không biết khi rút cáp hay hết giấy, "
                     "nên vẫn nhìn máy in khi in.")
        return note[:1:].upper() + note[1:] if note else ""

    def _choose_printer(self) -> None:
        name = self.printer_var.get().strip()
        settings = self.app.settings
        if not name or settings is None or name == self._current_printer():
            return
        settings.set_printer_name(name)
        self._wake()
        self.app.toast.show("Đã chọn máy in nhãn", name, "ok")
        self._update_printer_card()

    def _toggle_print(self) -> None:
        p, settings = self.printer, self.app.settings
        if p is None or settings is None:
            return
        if p.printing_on:
            settings.set_auto_print_on(False)
            self.app.toast.show("Đã tạm dừng in tự động", "App vẫn dựng nhãn để xem trước, không in.", "off")
        else:
            name = self._current_printer()
            if not name:
                messagebox.showinfo(APP_NAME, "Chọn máy in nhãn trước, rồi bấm Bật in tự động.")
                return
            items = settings.khoa_list()
            on = sum(1 for k in items if k.auto_print)
            state = p.printer_state
            warn = ""
            if state is not None and not state.ready:
                warn = f"\n\nWindows đang báo máy in: {state.text}. App sẽ chờ máy in sẵn sàng rồi mới in."
            if not messagebox.askyesno(
                APP_NAME, f"Bật in nhãn tự động ra máy {name}?\n\n"
                f"App sẽ in nhãn thật cho đơn mới hôm nay của {on} khoa đang bật, sau khi tra web thấy đơn chưa in."
                + warn,
            ):
                return
            settings.set_auto_print_on(True)
            self.app.toast.show("Đã bật in tự động", name, "ok")
        self._wake()
        self.mark_dirty()

    def _print_test(self) -> None:
        p = self.printer
        name = self._current_printer()
        if p is None or not name or self._test_running:
            return
        self._test_running = True
        put(self.btn_test, state="disabled")

        def work():
            try:
                p.print_test()
                result = ("Đã gửi nhãn in thử", name, "ok")
            except Exception as exc:  # noqa: BLE001
                log.warning("In thử lỗi: %s", exc)
                result = ("Chưa in thử được", str(exc)[:160], "error")

            def done():
                self._test_running = False
                self.app.toast.show(*result)
                self._wake()
                self._update_printer_card()

            try:
                self.after(0, done)
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=work, name="in-thu", daemon=True).start()

    def _open_queue(self) -> None:
        name = self._current_printer()
        if not name:
            return
        try:
            from ..printing.gdi import open_queue

            open_queue(name)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"Không mở được hàng đợi in của {name}:\n{exc}")

    def _refresh_printer(self) -> None:
        self._load_printer_names()
        self._wake()

    def _wake(self) -> None:
        if self.app.print_loop is not None:
            self.app.print_loop.wake()

    # ------------------------------------------------------------ dữ liệu
    @property
    def printer(self):
        return self.app.auto_printer

    def _cfg(self):
        return self.app.config.label_printer if self.app.config else None

    def _status_text(self) -> str:
        p = self.printer
        if p is None:
            return ""
        if self.load_failed:
            return "Chưa cập nhật được danh sách, trạng thái in có thể cũ (xem trang Kỹ thuật)"
        if not self.is_current:
            return "Đang cập nhật trạng thái in..."
        res = p.last_result
        if p.last_run is None:
            return "Chưa xét lượt in nào"
        text = f"Xét đơn lúc {p.last_run:%H:%M:%S}"
        if res is not None and res.error:
            text += f" · {res.error}"
        return text

    def data_key(self) -> tuple:
        """Mọi thứ làm chữ trên trang đổi: kho đơn, ngày, cài đặt khoa, danh mục pha thuốc, công tắc và máy in."""
        p, settings = self.printer, self.app.settings
        catalog = p.catalog() if p is not None else None
        return (
            self.store.revision, today().strftime("%Y-%m-%d"), settings.revision if settings else 0,
            (catalog.read_at, id(catalog)) if catalog is not None else None,
            bool(p and p.printing_on), bool(p is None or p.printer_ready),
        )

    def params(self) -> tuple:
        return ()

    def refresh(self) -> None:
        if self.store is not None and self._day and self._day != today().strftime("%Y-%m-%d"):
            # Sang ngày mới: bỏ ngay danh sách hôm qua, trang này chỉ dành cho đơn hôm nay.
            self._day = ""
            self._rows, self._plans, self._all_rows = {}, {}, []
            self._apply_filter()
        super().refresh()
        try:
            self._update_printer_card()
        except Exception:  # noqa: BLE001
            log.exception("Lỗi vẽ khung máy in")

    def load(self, params: tuple) -> dict:
        store, printer, settings = self.store, self.printer, self.app.settings
        printing_on = bool(printer and printer.printing_on)
        printer_ready = bool(printer is None or printer.printer_ready)
        only_da_pha = bool(printer is not None and printer.cfg.only_da_pha)
        day = today()
        catalog = printer.catalog() if printer is not None else None
        orders = store.label_orders(day.strftime("%Y-%m-%d"))
        codes = [o["ma_don"] for o in orders]
        jobs = store.label_jobs(codes)
        inputs = store.label_inputs(codes)
        out: dict = {"day": day.strftime("%Y-%m-%d"), "rows": {}, "plans": {}, "all_rows": []}
        for index, o in enumerate(orders):
            ma_don = o["ma_don"]
            so_tt = len(orders) - index  # danh sách mới trước: đơn đầu tiên trong ngày là số 1
            stt, dv = inputs.get(ma_don, ("", None))
            lines = store.label_lines(ma_don)
            web = printer.cached_web_labels(ma_don) if printer is not None else None
            plan = self._plan_cache.get(ma_don, lines, stt, dv, day, catalog, web)
            out["plans"][ma_don] = plan
            job = jobs.get(ma_don)
            job = dict(job) if job is not None else None
            khoa_on = bool(settings and settings.should_auto_print(o["khoa"] or ""))
            if plan.blocked and job is None:
                text, tone = "Bị chặn: trùng hoạt chất", "error"
            elif not plan.ok and job is None and khoa_on:
                text, tone = "Cần in tay trên web", "warn"
            else:
                waiting = only_da_pha and not any(ln.format == "DA_PHA" for ln in lines)
                text, tone = label_status(job, stt, dv, khoa_on, printing_on, printer_ready, waiting)
            if job is not None and job["printed_at"]:
                text += f" {time_text(job['printed_at'])}"
            thuoc = ", ".join(lb.ten_thuoc for lb in plan.labels) or drug_names(lines)
            loai = "" if dv is None else ("Dịch vụ" if dv else "BHYT")
            out["rows"][ma_don] = {"order": o, "job": job, "stt": stt, "dv": dv, "text": text}
            da_pha = bool(o.get("dp_lines"))
            phan_loai = "Đã pha" if da_pha else "Yêu cầu"
            prints = will_print(job, plan.ok, plan.blocked, khoa_on)
            values = (so_tt, ma_don, phan_loai, o.get("ngay_y_lenh_text") or "", o["khoa"] or "", o["ten_bn"] or "",
                      thuoc, stt, loai, text)
            out["all_rows"].append((ma_don, values, tone, da_pha, prints))
        self._plan_cache.keep_only(codes)
        return out

    def apply(self, model: dict, params_changed: bool) -> None:
        before = self._rows.get(self._selected), self._plans.get(self._selected)
        self._day = model["day"]
        self._rows, self._plans, self._all_rows = model["rows"], model["plans"], model["all_rows"]
        self._apply_filter()
        # Đơn đang chọn đổi trạng thái (ví dụ vừa in xong) thì khung bên phải đổi theo, không đụng ô đang nhập.
        if self._selected and (self._rows.get(self._selected), self._plans.get(self._selected)) != before:
            self._show_selected()

    def _pick_filter(self) -> None:
        self._apply_filter(picked=True)

    def _apply_filter(self, picked: bool = False) -> None:
        """Hiện các đơn hợp bộ lọc đang chọn, ghi số đơn mỗi nhóm lên nút lọc."""
        kind = self.filter.get()
        for k, text in FILTERS:
            n = sum(1 for _m, _v, _t, dp, pr in self._all_rows if matches_filter(k, dp, pr))
            put(self._filter_buttons[k], text=f"{text} ({n})")
        keep = self._selected
        rows = [Row(ma_don, values, (tone,)) for ma_don, values, tone, da_pha, prints in self._all_rows
                if matches_filter(kind, da_pha, prints)]
        self.sync.update(rows, keep_view=not picked)
        if keep and self.tree.exists(keep):
            if picked:
                self.tree.selection_set(keep)
                self.tree.see(keep)
        else:
            if picked:
                self.tree.yview_moveto(0)
            if keep:
                self._selected = ""
                self._show_selected()

    # ------------------------------------------------------------ chọn đơn
    def _on_select(self) -> None:
        sel = self.tree.selection()
        code = sel[0] if sel else ""
        if code == self._selected:
            return
        self._selected = code
        self._show_selected(load_form=True)

    def _set_form_state(self, on: bool) -> None:
        state = "normal" if on else "disabled"
        for w in (self.stt_entry, self.btn_save, self.btn_reprint):
            w.configure(state=state)

    def _show_selected(self, load_form: bool = False) -> None:
        code = self._selected
        row = self._rows.get(code)
        if row is None:
            self.sel_title.configure(text="Chọn một đơn")
            self.sel_state.configure(text="")
            self.preview.configure(image="", text="(chưa chọn đơn)")
            self._preview_img = None
            self._set_form_state(False)
            return
        self._set_form_state(True)
        self.sel_title.configure(text=f"Đơn {code}")
        plan = self._plans.get(code)
        state = row["text"]
        if plan is not None and not plan.ok:
            state += f". {plan.reason}" + (f": {plan.detail}" if plan.detail else "")
        job = row["job"]
        if job is not None and job["detail"] and job["state"] not in ("blocked", "manual"):
            state += f" ({job['detail']})"
        self.sel_state.configure(text=state)
        if load_form:
            self.stt.set(row["stt"])
            self.dv.set("" if row["dv"] is None else ("dv" if row["dv"] else "bhyt"))
        self._render_preview(plan)

    def _render_preview(self, plan) -> None:
        cfg = self._cfg()
        if plan is None or not plan.labels or cfg is None:
            self.preview.configure(image="", text="Không có nhãn để xem trước")
            self._preview_img = None
            return
        try:
            from PIL import ImageTk

            from ..printing.layout import LabelGeometry
            from ..printing.order_label import order_label_ops
            from ..printing.preview import render_label

            geo = LabelGeometry(cfg.width_mm, cfg.height_mm, cfg.margin_mm)
            img = render_label(order_label_ops(geo, plan.labels[0]), geo, dpi=PREVIEW_DPI)
            if img is None:
                raise RuntimeError("không vẽ được")
            if img.width > PREVIEW_MAX_W:
                img = img.resize((PREVIEW_MAX_W, round(img.height * PREVIEW_MAX_W / img.width)))
            self._preview_img = ImageTk.PhotoImage(img)
            extra = f"  (+{len(plan.labels) - 1} nhãn nữa)" if len(plan.labels) > 1 else ""
            self.preview.configure(image=self._preview_img, text=extra, compound="top", width=0, height=0)
        except Exception as exc:  # noqa: BLE001
            log.warning("Không xem trước được nhãn: %s", exc)
            self.preview.configure(image="", text="Không xem trước được nhãn")
            self._preview_img = None

    # ------------------------------------------------------------ thao tác
    def _save(self) -> None:
        code = self._selected
        if not code or self.store is None:
            return
        stt = self.stt.get().strip()[:10]
        dv = {"dv": True, "bhyt": False}.get(self.dv.get())
        self.store.set_label_input(code, stt, dv)
        if self.app.print_loop is not None:
            self.app.print_loop.wake()
        self.mark_dirty()
        self.app.toast.show(f"Đã lưu đơn {code}", f"STT {stt or '(trống)'}, {DV_LABELS[self.dv.get()].lower()}", "ok")

    def _reprint(self) -> None:
        code = self._selected
        if not code or self.printer is None:
            return
        row = self._rows.get(code) or {}
        job = row.get("job")
        if job is not None and job["state"] == "printed":
            messagebox.showinfo(APP_NAME, f"Đơn {code} app đã in nhãn rồi.\n\n"
                                "Để không in dư nhãn, app không in lại đơn này. Cần thêm nhãn thì in trên web.")
            return
        if job is not None and job["state"] in ("unsure", "failed"):
            if not messagebox.askyesno(
                APP_NAME, f"Đơn {code}: chưa rõ nhãn đã ra chưa.\n\n"
                "Anh/chị đã xem máy in và chắc chắn CHƯA có nhãn của đơn này?\n"
                "Bấm Có thì app xét lại: vẫn tra web trước, web đã ghi đã in thì app không in.",
            ):
                return
        try:
            self.printer.reprint(code)
        except ValueError as exc:
            messagebox.showinfo(APP_NAME, str(exc))
            return
        self._wake()
        self.mark_dirty()
