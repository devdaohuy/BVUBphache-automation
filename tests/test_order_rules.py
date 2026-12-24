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


# --- Đã pha bị sửa giữa hai lần xuất (lỗi 23/12: nhãn 450 mg thay vì 300 mg) --------------------------------------

def dp(ma_don, ma_thuoc, qty=1.0, lo="L1", mg=150):
    r, rv = row("DA_PHA", ma_don, ma_thuoc, qty=qty)
    r = {**r, "TenThuoc": f"Thuốc {ma_thuoc} {mg}mg", "HoatChat": f"Hoạt chất {ma_thuoc}", "SoLo": lo,
         "rowKey": f"DA_PHA|{ma_don}|{ma_thuoc}|{qty}|{lo}"}
    return r, rv


def plan_for(store, ma_don):
    from bvubphache_automation.printing.label_rules import plan_label

    return plan_label(store.label_lines(ma_don), "1", True, NOW)


def assert_manual(store, ma_don):
    from bvubphache_automation.printing.label_rules import STALE_REASON

    plan = plan_for(store, ma_don)
    assert not plan.ok and not plan.labels and plan.reason == STALE_REASON
    return plan


def test_da_pha_edited_quantity_never_prints_summed_dose(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1", qty=1.0)])
    assert plan_for(store, "D1").labels[0].lieu == "150 mg"
    load(store, "DA_PHA", [dp("D1", "T1", qty=2.0)])  # eHospital sửa 1 lọ thành 2 lọ (hoặc thêm 2 lọ?)
    assert_manual(store, "D1")  # trước đây tự in 450 mg


def test_same_drug_other_lot_in_later_file_goes_to_manual(tmp_path):
    # Đổi lô (đúng 150 mg) hay thêm lô thứ hai (đúng 300 mg): app không biết, không in cả hai cách.
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1", lo="L1")])
    load(store, "DA_PHA", [dp("D1", "T1", lo="L2")])
    assert_manual(store, "D1")


def test_same_lot_other_quantity_in_later_file_goes_to_manual(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1", qty=1.0, lo="L1"), dp("D1", "T2", mg=80)])
    load(store, "DA_PHA", [dp("D1", "T1", qty=3.0, lo="L1"), dp("D1", "T2", mg=80)])
    assert_manual(store, "D1")


def test_vehicle_line_changed_in_later_file_goes_to_manual(tmp_path):
    def veh(qty, lo):
        r, rv = row("DA_PHA", "D1", "V1", qty=qty)
        r = {**r, "TenThuoc": "Natri clorid 0,9% 250ml", "HoatChat": "Natri clorid", "DonVi": "Chai", "SoLo": lo,
             "rowKey": f"DA_PHA|D1|V1|{qty}|{lo}"}
        return r, rv

    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1"), veh(1.0, "N1")])
    assert plan_for(store, "D1").ok
    load(store, "DA_PHA", [dp("D1", "T1"), veh(1.0, "N2")])  # chỉ dung môi đổi lô
    assert_manual(store, "D1")


def test_drug_missing_from_later_export_goes_to_manual(tmp_path):
    from bvubphache_automation.printing.label_rules import STALE_REASON

    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1"), dp("D1", "T2", mg=80)])
    load(store, "DA_PHA", [dp("D1", "T1")])  # T2 bị rút, hoặc Đã pha đến làm hai lần: không biết, không in
    plan = plan_for(store, "D1")
    assert not plan.ok and plan.reason == STALE_REASON and "T2" in plan.detail


def test_split_da_pha_never_prints_less_than_before(tmp_path):
    from bvubphache_automation.printing.label_rules import STALE_REASON

    # File sau có đủ cả hai thuốc (eHospital xuất cả ngày): in đủ.
    store = OrderStore(tmp_path / "a.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1")])
    load(store, "DA_PHA", [dp("D1", "T1"), dp("D1", "T2", mg=80)])
    plan = plan_for(store, "D1")
    assert plan.ok and sorted(lb.lieu for lb in plan.labels) == ["150 mg", "80 mg"]
    # File sau chỉ có thuốc mới: không in thiếu thuốc cũ, để DS kiểm tra.
    store2 = OrderStore(tmp_path / "b.sqlite3")
    load(store2, "DA_PHA", [dp("D1", "T1")])
    load(store2, "DA_PHA", [dp("D1", "T2", mg=80)])
    plan2 = plan_for(store2, "D1")
    assert not plan2.ok and plan2.reason == STALE_REASON


def test_same_export_again_changes_nothing(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    load(store, "DA_PHA", [dp("D1", "T1"), dp("D1", "T2", mg=80)])
    load(store, "DA_PHA", [dp("D1", "T1"), dp("D1", "T2", mg=80), dp("D2", "T1")])
    plan = plan_for(store, "D1")
    assert plan.ok and len(plan.labels) == 2


def test_older_file_read_later_still_counts_as_older(tmp_path):
    store = OrderStore(tmp_path / "db.sqlite3")
    f_new = store.add_file("fpA", "DaPha_1000.xlsx", "da_doc", fmt="DA_PHA", file_time="2026-12-23T10:00:00", now=NOW)
    f_old = store.add_file("fpB", "DaPha_0900.xlsx", "da_doc", fmt="DA_PHA", file_time="2026-12-23T09:00:00", now=NOW)
    r2, rv2 = dp("D1", "T1", qty=2.0)
    r1, rv1 = dp("D1", "T1", qty=1.0)
    store.upsert_lines(f_new, [{**r2, "rawIndex": 1}], {1: rv2}, {}, now=NOW)
    store.upsert_lines(f_old, [{**r1, "rawIndex": 1}], {1: rv1}, {}, now=NOW)  # file cũ đọc sau
    assert_manual(store, "D1")  # file 9:00 có dòng file 10:00 không có: không in
