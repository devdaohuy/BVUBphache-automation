"""Các trang của màn hình chính: chuyển trang không phải chờ, nạp nền, cập nhật bảng theo phần khác nhau.

Cần tkinter và màn hình (Windows có sẵn; Linux chạy dưới xvfb-run). Không có thì bỏ qua."""

from __future__ import annotations

import random
import threading
import time
from datetime import datetime, timedelta

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import ttk  # noqa: E402

from bvubphache_automation.config import load_config  # noqa: E402
from bvubphache_automation.core.runner import JobRunner  # noqa: E402
from bvubphache_automation.logs import MemoryLogHandler  # noqa: E402
from bvubphache_automation.orders.store import OrderStore  # noqa: E402
from bvubphache_automation.paths import AppPaths  # noqa: E402
from bvubphache_automation.printing.auto_print import AutoPrinter  # noqa: E402
from bvubphache_automation.settings import SettingsStore  # noqa: E402
from bvubphache_automation.state import StateStore  # noqa: E402
from bvubphache_automation.ui import labels_page  # noqa: E402
from bvubphache_automation.ui.loader import PageLoader  # noqa: E402
from bvubphache_automation.ui.main_window import MainWindow  # noqa: E402
from bvubphache_automation.ui.tree_sync import Row, TreeSync  # noqa: E402


# Giữ mọi cửa sổ thử tới hết phiên pytest. Nếu bỏ, bộ dọn rác có thể hủy Tcl ở luồng của một bài thử khác và Python tắt
# ngang (Tcl_AsyncDelete). App thật chỉ có một cửa sổ, sống tới lúc thoát và mọi luồng đã dừng trước đó.
_KEEP = []


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"không có màn hình: {exc}")
    _KEEP.append(r)
    r.geometry("700x400+0+0")
    yield r
    r.destroy()


def wait(root, cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        if cond():
            return
        time.sleep(0.005)
    raise AssertionError("chờ quá lâu")


# ---------------------------------------------------------------- TreeSync


def make_tree(root, height=8):
    tree = ttk.Treeview(root, columns=("a", "b"), show="tree headings", height=height)
    tree.pack(fill="both", expand=True)
    root.update()
    return tree, TreeSync(tree)


def shown(tree):
    out = []
    for i in tree.get_children():
        for iid, parent in [(i, "")] + [(k, i) for k in tree.get_children(i)]:
            out.append((iid, parent, tuple(str(v) for v in tree.item(iid, "values")), tuple(tree.item(iid, "tags") or ())))
    return out


def expected(rows):
    return [(r.iid, r.parent, tuple(str(v) for v in r.values), r.tags) for r in rows]


def test_tree_sync_same_result_as_rebuilding(root):
    """Dù thêm, xóa, sửa, đổi thứ tự thế nào, bảng luôn giống hệt như xóa hết rồi vẽ lại."""
    tree, sync = make_tree(root)
    rnd = random.Random(7)
    for _ in range(60):
        rows = []
        for n in rnd.sample(range(30), rnd.randint(0, 20)):
            rows.append(Row(f"o{n}", (f"đơn {{{n}", rnd.choice(["x", "có dấu \"", "a b"])), (rnd.choice(["t1", "t2"]),)))
            for k in rnd.sample(range(4), rnd.randint(0, 4)):
                rows.append(Row(f"l{n}-{k}", (f"dòng {k}", rnd.choice(["1", "$x [y]"])), ("line",), f"o{n}"))
        sync.update(rows, open_rows=rnd.random() < 0.5)
        assert shown(tree) == expected(rows)
        assert sync.update(rows) is False  # không đổi thì không đụng tới bảng


def test_tree_sync_keeps_selection_scroll_and_closed_orders(root):
    tree, sync = make_tree(root)
    rows = [r for n in range(100, 0, -1) for r in (Row(f"o{n}", (n, "")), Row(f"l{n}", ("thuốc", ""), (), f"o{n}"))]
    sync.update(rows)
    root.update()
    tree.item("o60", open=False)
    tree.selection_set("o55")
    tree.yview_moveto(0.45)
    root.update()

    def top():
        return next(i for i in (tree.identify_row(y) for y in range(0, 100, 3)) if i)

    before = top()
    assert before not in ("", "o100")
    new = [Row("o102", (102, "")), Row("l102", ("thuốc", ""), (), "o102"), Row("o101", (101, ""))]
    changed = [Row("o55", (55, "đã đổi")) if r.iid == "o55" else r for r in rows]
    sync.update(new + changed)
    root.update()
    assert top() == before
    assert tree.selection() == ("o55",)
    assert not tree.item("o60", "open") and tree.item("o102", "open")
    assert tree.item("o55", "values")[1] == "đã đổi"
    tree.yview_moveto(0)
    root.update()
    sync.update([Row("o103", (103, ""))] + new + changed)
    root.update()
    assert top() == "o103"  # đang ở đầu danh sách thì đơn mới hiện ra ngay


def test_tree_sync_uses_one_command(root):
    """Mỗi lệnh tkinter phải chờ luồng nền nhường, nên cả lượt cập nhật chỉ được là một lệnh."""
    tree, sync = make_tree(root)
    calls = []

    class Spy:
        def call(self, *args):
            calls.append(args[0])
            return root.tk.call(*args)

    tree.tk = Spy()
    sync.update([Row(f"o{n}", (n, "")) for n in range(300)])
    sync.update([Row(f"o{n}", (n + n % 2, "")) for n in range(10, 310)])
    assert calls == ["bvub_tree_sync"] * 2


# ---------------------------------------------------------------- PageLoader


def test_loader_runs_in_background_and_keeps_only_latest(root):
    loader = PageLoader(root)
    gate, got, ran = threading.Event(), [], []

    def job(name):
        def load():
            ran.append((name, threading.current_thread().name))
            gate.wait(5)
            return name
        return load

    loader.submit("a", job("a1"), lambda r, e: got.append(r))
    wait(root, lambda: ran)
    loader.submit("a", job("a2"), lambda r, e: got.append(r))
    loader.submit("a", job("a3"), lambda r, e: got.append(r))  # a2 chưa chạy: bị thay
    loader.submit("b", lambda: 1 / 0, lambda r, e: got.append(type(e).__name__))
    gate.set()
    wait(root, lambda: len(got) == 3)
    assert sorted(got) == ["ZeroDivisionError", "a1", "a3"]
    assert {t for _, t in ran} == {"nap-trang"}
    loader.stop()


# ---------------------------------------------------------------- cả màn hình


def add_orders(store, day, count, fmt="DA_PHA", start=0, qty=1.0):
    rows = []
    for n in range(start, start + count):
        for k, (ten, hc, hl, dv) in enumerate((("Taxagia 100mg", "Paclitaxel", "100mg", "Lọ"),
                                               ("Natri clorid 0,9% 500ml", "Natri clorid", "0,9%", "Chai"))):
            rows.append({"sourceFormat": fmt, "rowKey": f"{day}|{n}|{k}", "MaDon": f"99{n:04d}", "MaBN": f"BN{n}",
                         "TenBenhNhan": f"Người Thử {n}", "Khoa": "Khoa A (giả)", "NgayYLenh": day, "NgayPha": day,
                         "MaThuoc": f"9.{k}", "TenThuoc": ten, "HoatChat": hc, "HamLuong": hl, "DonVi": dv,
                         "LieuDung": qty, "SoLo": "L1", "HanDung": "2028-01-01", "rawIndex": n * 2 + k})
    fid = store.add_file(f"{fmt}{day}{start}{qty}", "gia.xlsx", "da_doc", fmt=fmt)
    store.upsert_lines(fid, rows, {}, {})


@pytest.fixture
def app(tmp_path, monkeypatch):
    from importlib.resources import files

    cfg_file = tmp_path / "config.toml"
    text = (files("bvubphache_automation") / "resources" / "config.example.toml").read_text(encoding="utf-8")
    cfg_file.write_text(text.replace('hotkey_export = "ctrl+alt+e"', 'hotkey_export = ""'), encoding="utf-8")
    cfg = load_config(cfg_file)
    paths = AppPaths.build(tmp_path, cfg_file, cfg.app.log_dir, cfg.app.export_dir)
    paths.ensure()
    store = OrderStore(paths.data_dir / "don.sqlite3")
    settings = SettingsStore(paths.data_dir / "settings.json")
    settings.add_khoa("Khoa A (giả)")
    settings.set_auto_print("Khoa A (giả)", True)
    settings.set_printer_name("Máy in giả")
    today = datetime.now().strftime("%Y-%m-%d")
    add_orders(store, today, 40)
    printer = AutoPrinter(store, settings, cfg.label_printer, lambda: None, probe=None)
    try:
        window = MainWindow(JobRunner([], StateStore(paths.data_dir / "state.json")), MemoryLogHandler(), paths,
                            settings=settings, config=cfg, order_store=store, auto_printer=printer)
    except tk.TclError as exc:
        pytest.skip(f"không có màn hình: {exc}")
    _KEEP.append(window)
    window.today = today
    yield window
    window.loader.stop()
    window.root.destroy()


def open_page(app, key):
    app.show(key)
    wait(app.root, lambda: app.page_ready(key))
    return app.pages[key]


def test_every_page_opens_and_only_one_is_shown(app):
    for key in [*app.pages, *app.pages]:
        page = open_page(app, key)
        app.root.update()
        assert page.winfo_ismapped() and page.winfo_x() == 0 and page.winfo_width() == app.content.winfo_width()
        assert [k for k, p in app.pages.items() if p.winfo_ismapped()] == [key]


def test_opening_a_page_never_reads_orders_on_screen_thread(app, monkeypatch):
    """Kho đơn có thể đang bị khóa vì luồng nền ghi file mới: bấm chuyển trang không được đứng chờ kho."""
    for key in app.pages:
        open_page(app, key)
    open_page(app, "overview")
    add_orders(app.order_store, app.today, 5, start=100)
    release = threading.Event()
    locked = threading.Event()

    def hold():
        with app.order_store._lock:
            locked.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    locked.wait(5)
    try:
        started = time.monotonic()
        for key in ("orders", "drugs", "labels", "log", "settings", "dev"):
            app.show(key)
            app.root.update()
            assert app.pages[key].winfo_ismapped()
        assert time.monotonic() - started < 3
        app.show("orders")
        app.root.update()
        assert len(app.pages["orders"].tree.get_children()) == 40  # vẫn thấy bảng lần trước
    finally:
        release.set()
        t.join()
    wait(app.root, lambda: app.page_ready("orders"))
    assert len(app.pages["orders"].tree.get_children()) == 45


def test_orders_page_keeps_place_when_new_data_arrives(app):
    page = open_page(app, "orders")
    first = page.tree.get_children()
    pick = first[20]
    page.tree.selection_set(pick)
    page.tree.see(pick)
    page.tree.item(first[3], open=False)
    app.root.update()
    add_orders(app.order_store, app.today, 3, start=200)
    page.refresh()
    wait(app.root, lambda: page.is_current)
    assert len(page.tree.get_children()) == 43
    assert page.tree.selection() == (pick,)
    assert not page.tree.item(first[3], "open")
    assert page.tree.bbox(pick)


def test_filter_and_new_day(app):
    page = open_page(app, "orders")
    page.filters.query.set("990007")
    wait(app.root, lambda: len(page.tree.get_children()) == 1)
    page.filters.query.set("")
    wait(app.root, lambda: len(page.tree.get_children()) == 40)
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    add_orders(app.order_store, tomorrow, 2, start=300)
    page.refresh()
    wait(app.root, lambda: page.is_current)
    assert len(page.tree.get_children()) == 2  # ô ngày đi theo ngày mới nhất
    assert page.filters.day.get().startswith(datetime.strptime(tomorrow, "%Y-%m-%d").strftime("%d/%m/%Y"))


def test_labels_page_never_presents_old_print_state_as_current(app):
    page = open_page(app, "labels")
    code = page.tree.get_children()[0]
    page.tree.selection_set(code)
    app.root.update()
    assert "Đang cập nhật" not in page.updated.cget("text")
    open_page(app, "overview")
    app.order_store.set_label_job(code, "printed", printed_at="2026-12-30T08:00:00+07:00", reported_at="x", labels=1)
    app.show("labels")  # chưa cho nhận kết quả nạp: bảng còn cũ, đầu trang phải nói rõ
    assert page.updated.cget("text") == "Đang cập nhật trạng thái in..."
    wait(app.root, lambda: page.is_current)
    assert page.tree.item(code, "values")[-1] == "Đã in 08:00"
    assert "Đã in 08:00" in page.sel_state.cget("text")  # khung bên phải cũng đổi theo
    assert "Đang cập nhật" not in page.updated.cget("text")


def test_labels_page_says_so_when_loading_fails(app, monkeypatch):
    page = open_page(app, "labels")
    monkeypatch.setattr(app.order_store, "label_orders", lambda day: 1 / 0)
    app.order_store.revision += 1
    page.refresh()
    wait(app.root, lambda: page.load_failed)
    assert "có thể cũ" in page.updated.cget("text")
    monkeypatch.undo()
    app.order_store.revision += 1
    page.refresh()
    wait(app.root, lambda: page.is_current)
    assert "có thể cũ" not in page.updated.cget("text")


def test_labels_page_drops_yesterday_at_once(app, monkeypatch):
    page = open_page(app, "labels")
    assert len(page.tree.get_children()) == 40
    monkeypatch.setattr(labels_page, "today", lambda: datetime.now() + timedelta(days=1))
    page.refresh()
    assert page.tree.get_children() == ()
    wait(app.root, lambda: page.is_current)
    assert page.tree.get_children() == ()


def test_labels_page_typing_is_not_overwritten(app):
    page = open_page(app, "labels")
    code = page.tree.get_children()[5]
    page.tree.selection_set(code)
    app.root.update()
    page.stt.set("12")
    app.order_store.set_label_job(code, "manual", reason="thử")
    page.refresh()
    wait(app.root, lambda: page.is_current)
    assert page.stt.get() == "12"
    page._save()
    wait(app.root, lambda: page.is_current)
    assert page.tree.item(code, "values")[7] in (12, "12")


def test_settings_page_reuses_rows(app):
    page = open_page(app, "settings")
    app.settings.add_khoa("Khoa B (giả)")
    page.refresh()
    rows = dict(page._khoa_rows)
    assert [r.name for r in page.list_box.pack_slaves()] == ["Khoa A (giả)", "Khoa B (giả)"]
    app.settings.set_auto_print("Khoa B (giả)", True)
    page.refresh()
    assert page._khoa_rows == rows and rows[next(k for k in rows if "b (" in k)].var.get()
    page.query.set("khoa b")
    assert [r.name for r in page.list_box.pack_slaves()] == ["Khoa B (giả)"]
    page.query.set("không có")
    assert page.list_box.pack_slaves() == [page.empty_label]
    page.query.set("")
    app.settings.remove_khoa("Khoa B (giả)")
    page.refresh()
    assert [r.name for r in page.list_box.pack_slaves()] == ["Khoa A (giả)"]
