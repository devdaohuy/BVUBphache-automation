"""Chụp ảnh giao diện bằng dữ liệu giả (tools/screenshots/make_demo.py) để duyệt trước khi phát hành.

Chạy trong thư mục demo: PYTHONPATH=src python tools/screenshots/shoot.py <thư mục ảnh>
Windows dùng Pillow ImageGrab (workflow screenshots.yml), Linux dùng lệnh import của ImageMagick dưới xvfb.
"""
import os, subprocess, sys, time
if sys.platform == "win32":
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    from PIL import ImageGrab
from pathlib import Path
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
from bvubphache_automation import main as m
from bvubphache_automation.core.feature import Status
from bvubphache_automation.ui import main_window as mw
from bvubphache_automation.ui import labels_page as _lp
from datetime import datetime as _dt
_lp.today = lambda: _dt(2026, 12, 18, 9, 0)  # ngày của dữ liệu giả
# Máy in giả cho khung "Máy in nhãn" (máy chụp ảnh không có máy in nhãn thật). FAKE_PRINTER đổi giữa các ảnh.
from bvubphache_automation.printing import gdi as _gdi
FAKE_PRINTER = {"status": 0, "attrs": 0, "jobs": 0}
_gdi.printer_names = lambda: ["Microsoft Print to PDF", "SATO WS408 SZPL", "SATO WS408DT"]
_gdi.printer_status = lambda name: (_gdi.describe_status(name, FAKE_PRINTER["status"], FAKE_PRINTER["attrs"],
                                                         FAKE_PRINTER["jobs"], "USB001", "SATO WS408 SZPL")
                                    if name else _gdi.PrinterStatus("", False, False, "Chưa chọn máy in", "off"))
import tkinter as _tk
_probe = _tk.Tk(); SW, SH = _probe.winfo_screenwidth(), _probe.winfo_screenheight(); _probe.destroy()
W, H = min(1440, SW), min(860, SH - 60)
if os.environ.get("SHOOT_SIZE"):  # ví dụ 1024x708: cỡ màn hình máy treo trừ thanh tác vụ
    W, H = (int(v) for v in os.environ["SHOOT_SIZE"].split("x"))
orig = mw.MainWindow.run
def run(self):
    r = self.root
    r.geometry(f"{W}x{H}+0+0"); r.update()
    keys = list(self.pages)
    def grab(name, x, y, w, h):
        r.update(); time.sleep(0.35); r.update()
        if sys.platform == "win32":
            ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(out / name)
        else:
            subprocess.run(["import", "-window", "root", "-crop", f"{w}x{h}+{x}+{y}", str(out / name)], check=True)
    def snap(name):
        grab(name, r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height())
    def mini(name):
        sw = self.status_window
        sw.win.lift(); sw.win.update(); time.sleep(0.3)
        grab(name, sw.win.winfo_x() - 8, sw.win.winfo_y() - 8, sw.win.winfo_width() + 16, sw.win.winfo_height() + 16)
    steps = []
    def visit(i):
        if i >= len(keys):
            r.after(300, after_pages); return
        self.show(keys[i]); self.pages[keys[i]].refresh()
        p = self.pages[keys[i]]
        tree = getattr(p, "tree", None)
        if tree is not None and tree.get_children():
            first = tree.get_children()[0]
            if keys[i] == "orders":
                kids = tree.get_children(first)
                tree.selection_set(first)
            elif keys[i] == "labels":
                pick = next((k for k in tree.get_children() if getattr(p._plans.get(k), "labels", None)), first)
                tree.selection_set(pick); tree.see(pick)
            else:
                tree.selection_set(first)
        r.after(900, lambda: (snap(f"{i+1}-{keys[i]}.png"), visit(i + 1)))
    def after_pages():
        # chọn một dòng thuốc ở Danh sách đơn
        self.show("orders"); p = self.pages["orders"]
        first = p.tree.get_children()[0]; kids = p.tree.get_children(first)
        if kids: p.tree.selection_set(kids[0])
        r.after(800, lambda: (snap("2b-orders-dong-thuoc.png"), only_issues()))
    def only_issues():
        p = self.pages["orders"]; p.only_issues.set(True); p.mark_dirty()
        def pick():
            for o in p.tree.get_children():
                for k in p.tree.get_children(o):
                    line = p._line_by_iid.get(k)
                    if line and any(str(i).startswith("Số lượng") for i in line.issues):
                        p.tree.see(k); p.tree.selection_set(k); p.tree.yview_scroll(3, "units"); return
        r.after(900, lambda: (pick(), r.after(1800, lambda: (snap("2c-orders-can-xem-lai.png"), p.only_issues.set(False), p.mark_dirty(), toast()))))
    def toast():
        self.show("overview")
        r.after(500, lambda: (self.toggle_export(), r.after(700, lambda: (snap("7-phim-tat-tat.png"), mini("8-cua-so-nho-vua-tat.png"), toggle_back()))))
    def toggle_back():
        self.toggle_export()
        r.after(700, lambda: (snap("7b-phim-tat-bat.png"), running()))
    def running():
        self.status_window._flash = None
        rt = self.runner._runtime["ehos_export"]; rt.status = Status.RUNNING
        import logging; logging.getLogger("bvubphache_automation.activity").info("Đang xuất Yêu cầu pha: bước 3/9 bấm Thực thi")
        r.after(1500, lambda: (mini("9-cua-so-nho-dang-chay.png"), snap("9b-tong-quan-dang-chay.png"), idle()))
    def idle():
        self.runner._runtime["ehos_export"].status = Status.IDLE
        self.status_window.autohide._finished_at = None
        r.after(1500, lambda: (mini("10-cua-so-nho-cho.png"), r.destroy()))
    def start():
        if self.order_sync: self.order_sync.request()
        wait_orders(0)
    def wait_orders(n):
        # lần đầu app còn đọc file Excel vào kho đơn: đợi có đơn rồi mới chụp (tối đa 40 giây)
        p = self.pages.get("orders")
        if p is not None:
            p.refresh()
            if not p.tree.get_children() and n < 40:
                r.after(1000, lambda: wait_orders(n + 1)); return
        r.after(1000, lambda: visit(0))
    r.after(1000, start)
    orig(self)
mw.MainWindow.run = run
sys.exit(m.main([]))
