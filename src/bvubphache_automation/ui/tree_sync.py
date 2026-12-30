"""Cập nhật ttk.Treeview theo phần khác nhau, thay vì xóa hết rồi thêm lại từng hàng.

Trước bản này mỗi lần có dữ liệu mới, bảng bị xóa sạch và mỗi hàng thêm lại bằng một lệnh riêng. Mỗi lệnh tkinter đều
nhả quyền chạy cho luồng khác, nên khi luồng nền đang đọc file Excel, mỗi hàng phải chờ vài mili giây và cả bảng mất
nhiều giây. Ở đây app so với những hàng đang hiện rồi gửi mọi thay đổi trong MỘT lệnh. Hàng không đổi thì không đụng tới,
nên chỗ đang cuộn, hàng đang chọn, đơn đang mở / đóng đều giữ nguyên.
"""

from __future__ import annotations

from tkinter import ttk
from typing import Iterable, NamedTuple, Sequence

# Bảng chỉ có hai tầng (đơn, dòng thuốc). bvub_tree_index: hàng này đang ở vị trí thứ mấy tính cả dòng con đang mở.
_TCL = r"""
proc bvub_tree_index {w target} {
    set n 0
    foreach top [$w children {}] {
        if {$top eq $target} { return $n }
        incr n
        if {[$w item $top -open]} {
            foreach kid [$w children $top] {
                if {$kid eq $target} { return $n }
                incr n
            }
        }
    }
    return -1
}
proc bvub_tree_sync {w keep dels sets ins orders} {
    set anchor {}
    if {$keep} {
        for {set y 0} {$y < 120} {incr y 4} {
            set anchor [$w identify item 1 $y]
            if {$anchor ne {}} { break }
        }
        set before [bvub_tree_index $w $anchor]
        if {$before <= 0} { set anchor {} }
    }
    if {[llength $dels]} { $w delete $dels }
    foreach {iid values tags} $sets { $w item $iid -values $values -tags $tags }
    foreach {iid parent open values tags} $ins {
        $w insert $parent end -id $iid -open $open -values $values -tags $tags
    }
    foreach {parent kids} $orders { $w children $parent $kids }
    if {$anchor ne {} && [$w exists $anchor]} {
        set after [bvub_tree_index $w $anchor]
        if {$after >= 0 && $after != $before} { $w yview scroll [expr {$after - $before}] units }
    }
}
"""


class Row(NamedTuple):
    iid: str
    values: tuple
    tags: tuple[str, ...] = ()
    parent: str = ""


class TreeSync:
    """Giữ danh sách hàng đang hiện của một bảng. Mọi thay đổi hàng của bảng đó phải đi qua đây."""

    def __init__(self, tree: ttk.Treeview):
        self.tree = tree
        self._rows: dict[str, Row] = {}
        self._kids: dict[str, list[str]] = {}
        if not tree.tk.call("info", "procs", "bvub_tree_sync"):
            tree.tk.eval(_TCL)

    def __len__(self) -> int:
        return len(self._rows)

    def update(self, rows: Iterable[Row], open_rows: bool = True, keep_view: bool = True) -> bool:
        """Cho bảng hiện đúng rows, theo đúng thứ tự (hàng cha đứng trước hàng con). Trả False nếu không có gì đổi.

        open_rows: hàng cha MỚI thêm có mở sẵn không (hàng đang có giữ nguyên mở / đóng).
        keep_view: giữ hàng đang ở đầu khung nhìn đứng yên khi có hàng thêm vào phía trên."""
        new: dict[str, Row] = {}
        kids: dict[str, list[str]] = {"": []}
        for row in rows:
            if row.iid in new:
                continue
            new[row.iid] = row
            kids.setdefault(row.parent, []).append(row.iid)
        old = self._rows
        gone = {iid for iid, r in old.items() if iid not in new or new[iid].parent != r.parent}
        dels = [iid for iid in old if iid in gone and old[iid].parent not in gone]
        # xóa hàng cha thì Treeview xóa luôn các hàng con
        dropped = gone | {iid for iid, r in old.items() if r.parent in gone}
        sets: list = []
        ins: list = []
        current = {p: [i for i in ids if i not in dropped] for p, ids in self._kids.items() if p not in dropped}
        for iid, row in new.items():
            before = old.get(iid) if iid not in dropped else None
            if before is None:
                ins += (iid, row.parent, 1 if open_rows else 0, row.values, row.tags)
                current.setdefault(row.parent, []).append(iid)
            elif before != row:
                sets += (iid, row.values, row.tags)
        orders: list = []
        for parent, ids in kids.items():
            if current.get(parent, []) != ids:
                orders += (parent, ids)
        self._rows, self._kids = new, kids
        if not (dels or sets or ins or orders):
            return False
        self._call(bool(keep_view and old), dels, sets, ins, orders)
        return True

    def _call(self, keep: bool, dels: Sequence, sets: Sequence, ins: Sequence, orders: Sequence) -> None:
        try:
            self.tree.tk.call("bvub_tree_sync", str(self.tree), int(keep), dels, sets, ins, orders)
        except Exception:
            # Bảng và danh sách lệch nhau: xóa sạch để lần sau vẽ lại từ đầu, không để hiện hàng cũ.
            self._rows, self._kids = {}, {}
            self.tree.delete(*self.tree.get_children())
            raise

    def open_all(self, is_open: bool) -> None:
        """Mở / đóng mọi hàng cha trong một lệnh."""
        self.tree.tk.eval(f"foreach i [{self.tree} children {{}}] {{ {self.tree} item $i -open {int(is_open)} }}")

    def clear(self) -> None:
        self.update(())
