"""Nhãn màu đặt đè lên một cột bất kỳ của ttk.Treeview.

ttk.Treeview chỉ cho đặt ảnh ở cột đầu (#0). Để cột Trạng thái nằm bên phải, mỗi hàng đang hiện trên màn hình
có một Label chứa ảnh nhãn, đặt (place) đúng ô của cột đó. Cuộn, mở/đóng đơn, kéo giãn cột hay đổi cỡ cửa sổ
thì vẽ lại. Bấm, bấm đúp, lăn chuột lên nhãn vẫn tác dụng lên bảng như bấm vào hàng.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable


class BadgeColumn:
    def __init__(self, tree: ttk.Treeview, column: str, image_for: Callable[[str], object | None]):
        self.tree = tree
        self.column = column
        self.image_for = image_for
        self._labels: list[tk.Label] = []
        self._pending = False
        self._bg_cache: dict[tuple, str] = {}
        style = ttk.Style(tree)
        self._row_bg = style.lookup("Treeview", "background") or "white"
        self._sel_bg = style.lookup("Treeview", "background", ("selected",)) or self._row_bg
        for seq in ("<Configure>", "<Map>", "<Expose>", "<<TreeviewSelect>>", "<<TreeviewOpen>>", "<<TreeviewClose>>",
                    "<ButtonRelease-1>", "<B1-Motion>", "<KeyRelease>", "<MouseWheel>", "<Button-4>", "<Button-5>"):
            tree.bind(seq, self.schedule, add="+")
        self._wrap_scroll("yscrollcommand")
        self._wrap_scroll("xscrollcommand")

    def _wrap_scroll(self, option: str) -> None:
        """Bảng cuộn (thanh cuộn, phím, lăn chuột) thì gọi lệnh cuộn: vẽ lại nhãn theo."""
        current = self.tree.cget(option)
        if not current:
            return

        def wrapped(*args, _cmd=current):
            self.tree.tk.call(_cmd, *args)
            self.schedule()

        self.tree.configure(**{option: self.tree.register(wrapped)})

    def schedule(self, _event=None) -> None:
        if not self._pending:
            self._pending = True
            self.tree.after_idle(self.refresh)

    def _background(self, iid: str) -> str:
        if iid in self.tree.selection():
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
        while len(self._labels) < len(rows):
            self._labels.append(self._new_label())
        for label, (iid, (x, y, w, h)) in zip(self._labels, rows):
            img = self.image_for(iid)
            if img is None:
                label.place_forget()
                continue
            label.iid = iid  # type: ignore[attr-defined]
            label.configure(image=img, bg=self._background(iid))
            label.place(x=x + 1, y=y, width=max(1, w - 2), height=h)
        for label in self._labels[len(rows):]:
            label.place_forget()

    def clear_cache(self) -> None:
        self._bg_cache.clear()

    def _new_label(self) -> tk.Label:
        label = tk.Label(self.tree, bd=0, highlightthickness=0, anchor="w", padx=4)
        label.iid = ""  # type: ignore[attr-defined]
        label.bind("<Button-1>", lambda e, l=label: self._click(l))
        label.bind("<Double-Button-1>", lambda e, l=label: self._toggle(l))
        label.bind("<MouseWheel>", self._wheel)
        label.bind("<Button-4>", lambda e: self._scroll(-1))
        label.bind("<Button-5>", lambda e: self._scroll(1))
        return label

    def _click(self, label: tk.Label) -> None:
        iid = getattr(label, "iid", "")
        if iid and self.tree.exists(iid):
            self.tree.focus_set()
            self.tree.focus(iid)
            self.tree.selection_set(iid)

    def _toggle(self, label: tk.Label) -> None:
        iid = getattr(label, "iid", "")
        if iid and self.tree.exists(iid) and self.tree.get_children(iid):
            self.tree.item(iid, open=not self.tree.item(iid, "open"))
            self.schedule()

    def _wheel(self, event) -> None:
        self._scroll(-1 if event.delta > 0 else 1, units=max(1, abs(int(event.delta / 120))) * 3)

    def _scroll(self, direction: int, units: int = 3) -> None:
        self.tree.yview_scroll(direction * units, "units")
        self.schedule()
