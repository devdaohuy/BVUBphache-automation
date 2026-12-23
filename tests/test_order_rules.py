"""Quy tắc Yêu cầu pha / Đã pha trong kho đơn của app (anh Huy 23/12). Chỉ dữ liệu giả."""

from datetime import datetime

from bvubphache_automation.orders.store import OrderStore

NOW = datetime(2026, 12, 23, 9, 0)
DAY = "2026-12-23"


def row(fmt, ma_don, ma_thuoc, khoa="Nội 1", qty=1.0, idx=1, ngay="23/12/2026 08:00:00", ten="BN GIẢ"):
    return {
        "sourceFormat": fmt,
        "rowKey": f"{fmt}|{ma_don}|{ma_thuoc}|{qty}|{khoa}",
        "rawIndex": idx,
        "MaDon": ma_don,
        "MaBN": "BN1",
        "TenBenhNhan": ten,
        "Khoa": khoa,
        "NgayYLenh": DAY,
        "MaThuoc": ma_thuoc,
        "TenThuoc": f"Thuốc {ma_thuoc}",
        "LieuDung": qty,
        "SoLo": "L1" if fmt == "DA_PHA" else "",
    }, [("Ngày y lệnh", ngay)]


def load(store, fmt, items, n=[0]):
    n[0] += 1
    fid = store.add_file(f"fp{n[0]}", f"f{n[0]}.xlsx", "da_doc", fmt=fmt, now=NOW)
    rows, raw = [], {}
    for i, (r, rv) in enumerate(items, start=1):
        r = {**r, "rawIndex": i}
        rows.append(r)
        raw[i] = rv
    return store.upsert_lines(fid, rows, raw, {}, now=NOW)


def test_da_pha_without_request_creates_order(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    up = load(store, "DA_PHA", [row("DA_PHA", "D1", "T1")])
    assert up.new_orders == 1
    (o,) = store.label_orders(DAY)
    assert o["ma_don"] == "D1" and o["dp_lines"] == 1


def test_da_pha_updates_order_info(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "YEU_CAU_PHA", [row("YEU_CAU_PHA", "D1", "T1", khoa="Nội 1", ngay="23/12/2026 07:00:00")])
    (o,) = store.label_orders(DAY)
    assert o["dp_lines"] == 0 and o["khoa"] == "Nội 1"
    up = load(store, "DA_PHA", [row("DA_PHA", "D1", "T1", khoa="Nội 4", ngay="23/12/2026 08:30:00")])
    assert up.new_orders == 0  # cùng mã đơn: cập nhật đơn cũ, không thêm đơn
    (o,) = store.label_orders(DAY)
    assert o["dp_lines"] == 1 and o["khoa"] == "Nội 4" and o["ngay_y_lenh_text"] == "23/12/2026 08:30:00"
    (s,) = store.orders(DAY)
    assert s.khoa == "Nội 4" and s.ngay_y_lenh_text == "23/12/2026 08:30:00"


def test_request_reimport_after_da_pha_changes_nothing(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "YEU_CAU_PHA", [row("YEU_CAU_PHA", "D1", "T1")])
    load(store, "DA_PHA", [row("DA_PHA", "D1", "T1")])
    before = [(ln.format, ln.ma_thuoc, ln.so_luong) for ln in store.label_lines("D1")]
    # File Yêu cầu pha mới: đổi số lượng, thêm thuốc, đổi khoa cho đơn đã pha; một đơn khác vẫn vào bình thường.
    up = load(store, "YEU_CAU_PHA", [
        row("YEU_CAU_PHA", "D1", "T1", qty=2.0, khoa="Nội 9"),
        row("YEU_CAU_PHA", "D1", "T2", khoa="Nội 9"),
        row("YEU_CAU_PHA", "D2", "T1"),
    ])
    assert up.kept_da_pha == 2 and up.new_lines == 1 and up.new_orders == 1
    assert [(ln.format, ln.ma_thuoc, ln.so_luong) for ln in store.label_lines("D1")] == before
    d1 = next(o for o in store.label_orders(DAY) if o["ma_don"] == "D1")
    assert d1["khoa"] == "Nội 1"


def test_request_lines_still_update_before_da_pha(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "YEU_CAU_PHA", [row("YEU_CAU_PHA", "D1", "T1", ten="BN GIẢ")])
    up = load(store, "YEU_CAU_PHA", [row("YEU_CAU_PHA", "D1", "T1", ten="BN GIẢ B")])
    assert up.updated_lines == 1 and up.kept_da_pha == 0
    (o,) = store.label_orders(DAY)
    assert o["ten_bn"] == "BN GIẢ B"


def test_request_drug_missing_from_da_pha_is_dropped(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "YEU_CAU_PHA", [
        row("YEU_CAU_PHA", "D1", "T1"), row("YEU_CAU_PHA", "D1", "T2"),
        row("YEU_CAU_PHA", "D2", "T1"), row("YEU_CAU_PHA", "D2", "T3"),
    ])
    up = load(store, "DA_PHA", [row("DA_PHA", "D1", "T1")])
    assert up.removed_yc == 1  # T2 của D1 không có trong Đã pha
    assert sorted((ln.format, ln.ma_thuoc) for ln in store.label_lines("D1")) == [
        ("DA_PHA", "T1"), ("YEU_CAU_PHA", "T1")]
    # Đơn chưa có Đã pha giữ nguyên mọi dòng yêu cầu.
    assert sorted(ln.ma_thuoc for ln in store.label_lines("D2")) == ["T1", "T3"]
    (s,) = [o for o in store.orders(DAY) if o.ma_don == "D1"]
    assert s.yc_lines == 1 and s.dp_lines == 1
