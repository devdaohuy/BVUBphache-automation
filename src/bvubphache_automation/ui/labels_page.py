"""Trang "In nhãn" (bản 0.8): đơn hôm nay, ô nhập STT pha chế và dịch vụ/BHYT, xem trước nhãn, In lại.

Vòng in chạy ở printing/auto_print.py. Trang này chỉ ghi STT/dịch vụ vào kho đơn và đánh thức vòng in.
"""

from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .. import APP_NAME
from ..printing.label_rules import brand_display, is_vehicle, plan_label
from ..printing.label_view import label_status, time_text
from . import theme
from .orders_pages import _StorePage
from .widgets import Card, CardLabel, Pill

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


def today() -> datetime:
    """Ngày của trang (công cụ chụp ảnh thay hàm này để dùng ngày của dữ liệu giả)."""
    return datetime.now()


class LabelsPage(_StorePage):
    nav_key = "labels"
    icon_name = "print"
    title = "In nhãn"
    subtitle = ("Đơn hôm nay. Nhập STT pha chế và chọn dịch vụ / BHYT, app tra web rồi in nhãn cho đơn chưa in. "
                "Đơn web đã in thì app bỏ qua.")

    def __init__(self, master: tk.Misc, app: "MainWindow"):
        super().__init__(master, app)
        self.btn_scan.pack_forget()
        self.printer_pill = Pill(self.head_right, app.fonts)
        self.printer_pill.pack(side="right", padx=(12, 0))
        self._selected = ""
        self._preview_img = None
        self._plans: dict[str, object] = {}
        self._rows: dict[str, dict] = {}

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        side = Card(body, padding=14)
        side.pack(side="right", fill="y", padx=(12, 0))  # đóng gói trước bảng để khung bên phải không bị bóp
        table = Card(body, padding=0)
        table.pack(side="left", fill="both", expand=True)
        cols = ("ma_don", "khoa", "ten", "thuoc", "stt", "loai", "trang_thai")
        self.tree = ttk.Treeview(table.body, columns=cols, show="headings", selectmode="browse")
        for col, text, width, stretch in (
            ("ma_don", "Mã đơn", 110, False),
            ("khoa", "Khoa", 150, True),
            ("ten", "Bệnh nhân", 150, True),
            ("thuoc", "Thuốc trên nhãn", 170, True),
            ("stt", "STT", 50, False),
            ("loai", "Loại", 80, False),
            ("trang_thai", "Trạng thái", 210, False),
        ):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, stretch=stretch, anchor="w", minwidth=50)
        for tone, (fg, bg) in theme.TONES.items():
            self.tree.tag_configure(tone, foreground=fg)
        ys = ttk.Scrollbar(table.body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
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
        self.btn_reprint = ttk.Button(buttons, text="In lại / Xét lại", command=self._reprint)
        self.btn_reprint.pack(side="left", padx=(8, 0))
        CardLabel(sb, text="Xem trước nhãn", kind="muted").pack(anchor="w")
        self.preview = tk.Label(sb, bg=theme.CARD, bd=1, relief="solid", text="(chưa chọn đơn)", width=40, height=18)
        self.preview.pack(anchor="w", pady=(4, 0))
        self._set_form_state(False)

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
        res = p.last_result
        if p.last_run is None:
            return "Chưa xét lượt in nào"
        text = f"Xét đơn lúc {p.last_run:%H:%M:%S}"
        if res is not None and res.error:
            text += f" · {res.error}"
        return text

    def reload(self) -> None:
        store = self.store
        cfg = self._cfg()
        printing_on = bool(self.printer and self.printer.printing_on)
        self._set_pill(printing_on, cfg)
        day = today()
        orders = store.label_orders(day.strftime("%Y-%m-%d"))
        codes = [o["ma_don"] for o in orders]
        jobs = store.label_jobs(codes)
        inputs = store.label_inputs(codes)
        settings = self.app.settings
        keep = self._selected
        yview = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self._rows.clear()
        self._plans.clear()
        for o in orders:
            ma_don = o["ma_don"]
            stt, dv = inputs.get(ma_don, ("", None))
            lines = store.label_lines(ma_don)
            plan = plan_label(lines, stt, dv, day)
            self._plans[ma_don] = plan
            job = jobs.get(ma_don)
            khoa_on = bool(settings and settings.should_auto_print(o["khoa"] or ""))
            if plan.blocked and job is None:
                text, tone = "Bị chặn: trùng hoạt chất", "error"
            elif not plan.ok and job is None and khoa_on:
                text, tone = "Cần in tay trên web", "warn"
            else:
                text, tone = label_status(job, stt, dv, khoa_on, cfg.require_stt if cfg else True,
                                          cfg.require_dich_vu if cfg else True, printing_on)
            if job is not None and job["printed_at"]:
                text += f" {time_text(job['printed_at'])}"
            thuoc = ", ".join(lb.ten_thuoc for lb in plan.labels) or drug_names(lines)
            loai = "" if dv is None else ("Dịch vụ" if dv else "BHYT")
            self._rows[ma_don] = {"order": o, "job": job, "stt": stt, "dv": dv, "text": text}
            self.tree.insert("", "end", iid=ma_don, values=(ma_don, o["khoa"], o["ten_bn"], thuoc, stt, loai, text),
                             tags=(tone,))
        if keep and keep in self._rows:
            self.tree.selection_set(keep)
            self.tree.see(keep)
        else:
            self.tree.yview_moveto(yview)
            if keep:
                self._selected = ""
                self._show_selected()

    def _set_pill(self, printing_on: bool, cfg) -> None:
        if printing_on:
            text, tone = f"Đang bật in: {cfg.printer_name}", "ok"
        elif cfg is not None and not cfg.printer_name:
            text, tone = "Chưa cấu hình máy in", "off"
        else:
            text, tone = "Máy in nhãn đang tắt, chỉ xem trước", "off"
        self.printer_pill.set(text, tone)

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
        self._show_selected()
        self.app.toast.show(f"Đã lưu đơn {code}", f"STT {stt or '(trống)'}, {DV_LABELS[self.dv.get()].lower()}", "ok")

    def _reprint(self) -> None:
        code = self._selected
        if not code or self.printer is None:
            return
        row = self._rows.get(code) or {}
        job = row.get("job")
        if job is not None and job["state"] in ("printed", "unsure"):
            if not messagebox.askyesno(
                APP_NAME, f"Đơn {code} có thể đã in rồi. Xét lại đơn này?\n\n"
                "App vẫn tra web trước: web đã ghi đã in thì app không in nữa.",
            ):
                return
        self.printer.reprint(code)
        if self.app.print_loop is not None:
            self.app.print_loop.wake()
        self.mark_dirty()
