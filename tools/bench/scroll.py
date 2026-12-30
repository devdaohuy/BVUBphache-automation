"""Đo độ mượt khi cuộn trang Danh sách đơn pha chế (dữ liệu giả, không gửi gì).

Chạy trong thư mục demo: PYTHONPATH=src python tools/bench/scroll.py <file kết quả>
In ra: số đơn/dòng, thời gian trung bình và chậm nhất của một bước cuộn, thời gian vẽ lại cả bảng.
"""
import sys, time
from pathlib import Path

from bvubphache_automation import main as m
from bvubphache_automation.ui import badge_column as bc
from bvubphache_automation.ui import main_window as mw

spent = {"badges": 0.0}
_orig_refresh = bc.BadgeColumn.refresh


def _timed_refresh(self):
    t = time.perf_counter()
    try:
        return _orig_refresh(self)
    finally:
        spent["badges"] += time.perf_counter() - t


bc.BadgeColumn.refresh = _timed_refresh

out = Path(sys.argv[1])
lines: list[str] = []


def say(text: str) -> None:
    print(text)
    lines.append(text)


orig = mw.MainWindow.run


def run(self):
    r = self.root
    r.geometry("1440x860+0+0")

    def start():
        if self.order_sync:
            self.order_sync.request()
        wait(0, -1)

    def wait(n, last):
        p = self.pages["orders"]
        self.show("orders")
        p.mark_dirty()
        count = len(p.tree.get_children())
        if (count == 0 or count != last) and n < 90:
            r.after(1000, lambda: wait(n + 1, count))
            return
        r.after(1000, measure)

    def steps(p, n, units):
        times = []
        for _ in range(n):
            t = time.perf_counter()
            p.tree.yview_scroll(units, "units")
            r.update()
            times.append(time.perf_counter() - t)
        return times

    def measure():
        p = self.pages["orders"]
        kids = sum(len(p.tree.get_children(i)) for i in p.tree.get_children())
        say(f"Bảng: {len(p.tree.get_children())} đơn, {kids} dòng thuốc")
        for label, n, units in (("Cuộn xuống 1 dòng", 120, 1), ("Cuộn xuống 3 dòng", 120, 3), ("Cuộn lên 3 dòng", 120, -3)):
            spent["badges"] = 0.0
            t = steps(p, n, units)
            say(f"{label}: trung bình {sum(t) / len(t) * 1000:.1f} ms, chậm nhất {max(t) * 1000:.1f} ms"
                f" (vẽ nhãn trạng thái {spent['badges'] / n * 1000:.1f} ms)")
        # cùng bảng nhưng tắt nhãn trạng thái: phần còn lại là Treeview tự vẽ
        bc.BadgeColumn.refresh = lambda self: None
        p.status_col._hide()
        p.tree.yview_moveto(0)
        r.update()
        t = steps(p, 120, 3)
        say(f"Cuộn 3 dòng, tắt nhãn trạng thái: trung bình {sum(t) / len(t) * 1000:.1f} ms")
        # thu nhỏ cửa sổ: Treeview vẽ ít hàng hơn
        r.geometry("1100x600+0+0")
        r.update()
        t = steps(p, 120, 3)
        say(f"Cuộn 3 dòng, tắt nhãn, cửa sổ 1100x600: trung bình {sum(t) / len(t) * 1000:.1f} ms")
        r.geometry("1440x860+0+0")
        r.update()
        bc.BadgeColumn.refresh = _timed_refresh
        t = time.perf_counter()
        p.tree.yview_moveto(0.5)
        r.update()
        say(f"Kéo thanh cuộn tới giữa: {(time.perf_counter() - t) * 1000:.1f} ms")
        reloads = []
        for _ in range(5):
            t = time.perf_counter()
            p.mark_dirty()
            r.update()
            while not getattr(p, "is_current", True):  # bản 0.9.5 nạp ở luồng nền
                r.update()
            reloads.append(time.perf_counter() - t)
        say(f"Vẽ lại cả bảng: trung bình {sum(reloads) / len(reloads) * 1000:.0f} ms, chậm nhất {max(reloads) * 1000:.0f} ms")
        # thử từng phần ảnh của Sun Valley (cộng dồn, chỉ để đo, tắt nhãn)
        from tkinter import ttk
        st = ttk.Style(r)
        bc.BadgeColumn.refresh = lambda self: None
        p.status_col._hide()

        def variant(label, fn):
            try:
                fn()
                p.tree.yview_moveto(0)
                r.update()
                t = steps(p, 120, 3)
                say(f"Cuộn 3 dòng, tắt nhãn, {label}: trung bình {sum(t) / len(t) * 1000:.1f} ms")
            except Exception as e:  # noqa: BLE001
                say(f"Không đo được {label}: {e}")

        def flat_heading():
            st.element_create("BenchHead.cell", "from", "default")
            lay = st.layout("Heading")
            st.layout("Heading", [("BenchHead.cell", lay[0][1])] if lay and lay[0][0] == "Treeheading.cell" else lay)
            st.layout("Treeview.Heading", st.layout("Heading"))

        def flat_indicator():
            st.element_create("BenchItem.indicator", "from", "default")
            def swap(items):
                out = []
                for name, opts in items:
                    opts = dict(opts)
                    if "children" in opts:
                        opts["children"] = swap(opts["children"])
                    out.append(("BenchItem.indicator" if name == "Treeitem.indicator" else name, opts))
                return out
            st.layout("Item", swap(st.layout("Item")))
            st.layout("Treeview.Item", swap(st.layout("Item")))

        def no_scrollbar():
            for w in p.tree.master.winfo_children():
                if isinstance(w, ttk.Scrollbar):
                    w.grid_remove() if w.winfo_manager() == "grid" else w.pack_forget()

        variant("tiêu đề cột phẳng", flat_heading)
        variant("thêm mũi tên mở rộng phẳng", flat_indicator)
        variant("thêm ẩn thanh cuộn", no_scrollbar)
        # so sánh: cùng bảng, tắt nhãn, giao diện mặc định của Tk thay vì Sun Valley (chỉ để đo)
        try:
            from tkinter import ttk
            st = ttk.Style(r)
            st.theme_use("vista" if "vista" in st.theme_names() else "clam")
            bc.BadgeColumn.refresh = lambda self: None
            p.status_col._hide()
            p.tree.yview_moveto(0)
            r.update()
            t = steps(p, 120, 3)
            say(f"Cuộn 3 dòng, tắt nhãn, giao diện mặc định {st.theme_use()}: trung bình {sum(t) / len(t) * 1000:.1f} ms")
        except Exception as e:  # noqa: BLE001
            say(f"Không đo được giao diện mặc định: {e}")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        r.destroy()

    r.after(500, start)
    orig(self)


mw.MainWindow.run = run
sys.exit(m.main([]))
