"""Nhãn màu đặt đè lên một cột bất kỳ của ttk.Treeview.

ttk.Treeview chỉ cho đặt ảnh ở cột đầu (#0). Để cột Trạng thái nằm bên phải, một Canvas phủ đúng phần các hàng
đang hiện của cột đó; mỗi hàng là một ô nền (cùng màu nền hàng) và một ảnh nhãn. Cuộn, mở/đóng đơn, kéo giãn cột
hay đổi cỡ cửa sổ thì vẽ lại. Bấm, bấm đúp, lăn chuột lên nhãn vẫn tác dụng lên bảng như bấm vào hàng.

Cho mượt (bản 0.7.3): trước đây mỗi hàng là một Label riêng; trên Windows mỗi Label là một cửa sổ con, cuộn một
bước phải vẽ lại vài chục cửa sổ nên bảng giật. Giờ chỉ còn một Canvas, các hàng cao bằng nhau nên khi cuộn mỗi ô
đứng yên và chỉ đổi ảnh/màu nền; ô nào không đổi thì không đụng tới. Cuộn thì vẽ nhãn ngay trong lệnh cuộn để nhãn
đi cùng hàng. Lăn chuột mỗi nấc 3 dòng, trên bảng hay trên nhãn đều như nhau.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

PAD_X = 5  # ảnh nhãn cách mép trái ô


class BadgeColumn:
    def __init__(self, tree: ttk.Treeview, column: str, image_for: Callable[[str], object | None]):
        self.tree = tree
        self.column = column
        self.image_for = image_for
        self._pending = False
        self._bg_cache: dict[tuple, str] = {}
        style = ttk.Style(tree)
        self._row_bg = style.lookup("Treeview", "background") or "white"
        self._sel_bg = style.lookup("Treeview", "background", ("selected",)) or self._row_bg
        self.canvas = tk.Canvas(tree, bd=0, highlightthickness=0, bg=self._row_bg, takefocus=0)
        self._geom: tuple[int, int, int, int] | None = None  # chỗ Canvas đang đặt (x, y, w, h)
        self._slots: list[dict] = []  # mỗi ô hàng: item nền, item ảnh, ảnh, nền, y, h, w đang vẽ
        self._rows: list[tuple[str, int, int]] = []  # (iid, y trên Canvas, cao) để biết bấm vào hàng nào
        self.on_scroll: Callable[[], None] | None = None  # trang Danh sách đơn biết người dùng đang cuộn
        for seq in ("<Configure>", "<Map>", "<<TreeviewSelect>>", "<<TreeviewOpen>>", "<<TreeviewClose>>",
                    "<ButtonRelease-1>", "<B1-Motion>", "<KeyRelease>"):
            tree.bind(seq, self.schedule, add="+")
        for widget in (tree, self.canvas):
            widget.bind("<MouseWheel>", self._wheel)
            widget.bind("<Button-4>", lambda e: self._scroll(-1))
            widget.bind("<Button-5>", lambda e: self._scroll(1))
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Double-Button-1>", self._toggle)
        self._wrap_scroll("yscrollcommand")
        self._wrap_scroll("xscrollcommand")

    def _wrap_scroll(self, option: str) -> None:
        """Bảng cuộn (thanh cuộn, phím, lăn chuột) thì gọi lệnh cuộn: vẽ lại nhãn theo."""
        current = self.tree.cget(option)
        if not current:
            return

        def wrapped(*args, _cmd=current):
            self.tree.tk.call(_cmd, *args)
            if option == "yscrollcommand":
                self.refresh()  # ngay lúc cuộn, nhãn đi cùng hàng
            else:
                self.schedule()

        self.tree.configure(**{option: self.tree.register(wrapped)})

    def schedule(self, _event=None) -> None:
        if not self._pending:
            self._pending = True
            self.tree.after_idle(self.refresh)

    def _background(self, iid: str, selected: tuple = ()) -> str:
        if iid in selected:
            return self._sel_bg
        tags = tuple(self.tree.item(iid, "tags") or ())
        bg = self._bg_cache.get(tags)
        if bg is None:
            bg = self._row_bg
            for tag in tags:  # thẻ sau ghi đè thẻ trước, giống Treeview
                value = self.tree.tag_configure(tag, "background")
                if value:
                    bg = str(value)
            self._bg_cache[tags] = bg
        return bg

    def _display_column(self) -> str:
        """bbox của một số bản Tk chỉ nhận số thứ tự cột đang hiện ("#7"), không nhận tên cột."""
        shown = list(self.tree.cget("displaycolumns"))
        if not shown or shown == ["#all"]:
            shown = list(self.tree.cget("columns"))
        return f"#{shown.index(self.column) + 1}" if self.column in shown else self.column

    def _visible_rows(self) -> list[tuple[str, tuple[int, int, int, int]]]:
        tree = self.tree
        column = self._display_column()
        height = tree.winfo_height()
        rows = []
        y = 0
        while y < height:
            iid = tree.identify_row(y)
            if not iid:
                y += 4
                continue
            try:
                box = tree.bbox(iid, column)
            except tk.TclError:  # hàng vừa bị xóa khi bảng nạp lại
                box = ""
            if not box:
                y += 4
                continue
            rows.append((iid, box))
            y = box[1] + box[3] + 1
        return rows

    def refresh(self) -> None:
        self._pending = False
        tree = self.tree
        if not tree.winfo_exists():
            return
        rows = self._visible_rows()
        if not rows:
            self._hide()
            return
        x, top, w, _h = rows[0][1]
        last = rows[-1][1]
        geom = (x + 1, top, max(1, w - 2), last[1] + last[3] - top)
        if geom != self._geom:
            self.canvas.place(x=geom[0], y=geom[1], width=geom[2], height=geom[3])
            self._geom = geom
        canvas = self.canvas
        selected = tuple(tree.selection())
        while len(self._slots) < len(rows):
            self._slots.append({
                "bg_item": canvas.create_rectangle(0, 0, 0, 0, width=0, fill=self._row_bg),
                "img_item": canvas.create_image(PAD_X, 0, anchor="w"),
                "img": None, "bg": "", "y": -1, "h": -1, "w": -1,
            })
        self._rows = []
        width = geom[2]
        for slot, (iid, (_x, y, _w, h)) in zip(self._slots, rows):
            y -= top
            img = self.image_for(iid)
            bg = self._background(iid, selected)
            if slot["y"] != y or slot["h"] != h or slot["w"] != width:
                canvas.coords(slot["bg_item"], 0, y, width, y + h)
                canvas.coords(slot["img_item"], PAD_X, y + h // 2)
                slot["y"], slot["h"], slot["w"] = y, h, width
            if slot["bg"] != bg:
                canvas.itemconfigure(slot["bg_item"], fill=bg)
                slot["bg"] = bg
            if slot["img"] is not img:
                canvas.itemconfigure(slot["img_item"], image=img or "")
                slot["img"] = img
            self._rows.append((iid, y, h))
        for slot in self._slots[len(rows):]:
            if slot["y"] != -1:
                canvas.coords(slot["bg_item"], 0, 0, 0, 0)
                canvas.itemconfigure(slot["img_item"], image="")
                slot.update(img=None, bg="", y=-1, h=-1, w=-1)

    def _hide(self) -> None:
        if self._geom is not None:
            self.canvas.place_forget()
            self._geom = None
        self._rows = []

    def clear_cache(self) -> None:
        self._bg_cache.clear()
        for slot in self._slots:
            slot.update(img=None, bg="", y=-1, h=-1, w=-1)

    def _iid_at(self, y: int) -> str:
        for iid, top, h in self._rows:
            if top <= y < top + h:
                return iid if self.tree.exists(iid) else ""
        return ""

    def _click(self, event) -> None:
        iid = self._iid_at(event.y)
        if iid:
            self.tree.focus_set()
            self.tree.focus(iid)
            self.tree.selection_set(iid)

    def _toggle(self, event) -> None:
        iid = self._iid_at(event.y)
        if iid and self.tree.get_children(iid):
            self.tree.item(iid, open=not self.tree.item(iid, "open"))
            self.schedule()

    def _wheel(self, event):
        self._scroll(-1 if event.delta > 0 else 1, units=max(1, abs(int(event.delta / 120))) * 3)
        return "break"  # không để Treeview cuộn thêm 1 dòng nữa

    def _scroll(self, direction: int, units: int = 3):
        if self.on_scroll is not None:
            self.on_scroll()
        self.tree.yview_scroll(direction * units, "units")
        return "break"
