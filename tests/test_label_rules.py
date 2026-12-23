"""Dựng nhãn từ dòng đơn (bản 0.8): chặn trùng hoạt chất, liều, dung môi. Chỉ dữ liệu giả."""

from datetime import datetime

from bvubphache_automation.printing.label_rules import (
    LabelLine,
    active_key,
    brand_key,
    is_vehicle,
    plan_label,
    strength_mg_ml,
)

TODAY = datetime(2026, 12, 16, 9, 0)


def line(ten, hc="", hl="", dv="Lọ", sl=1.0, fmt="YEU_CAU_PHA", lo="", hd="", **kw):
    base = dict(
        format=fmt, ma_don="9900000001", khoa="Khoa Thử (giả)", ten_bn="Nguyễn Văn Giả", ma_bn="BN000",
        ngay_sinh="1960", ma_thuoc="", ten_thuoc=ten, hoat_chat=hc, ham_luong=hl, don_vi=dv, so_luong=sl,
        so_lo=lo, han_dung=hd, ngay_pha="",
    )
    base.update(kw)
    return LabelLine(**base)


def test_same_brand_different_strength_prints_one_label():
    plan = plan_label(
        [line("Docetaxel EBEWE 20mg/2ml", "Docetaxel", "20mg/2ml"),
         line("Docetaxel EBEWE 80mg/8ml", "Docetaxel", "80mg/8ml"),
         line("Natri clorid 0,9% 250ml", "Natri clorid", "0,9%", "Chai")],
        "96", True, TODAY,
    )
    assert not plan.blocked and plan.ok
    (lb,) = plan.labels
    assert lb.ten_thuoc == "DOCETAXEL EBEWE"
    assert lb.lieu == "100 mg"  # không có danh mục pha thuốc: không biết nồng độ, để trống ml
    assert lb.so_thu_tu == "96" and lb.loai == "DỊCH VỤ"
    assert [c.so_luong for c in lb.thanh_phan] == ["1 Lọ", "1 Lọ", "1 Chai"]
    assert lb.nam_sinh == "1960" and lb.ho_ten == "NGUYỄN VĂN GIẢ" and lb.khoa == "KHOA THỬ (GIẢ)"


def test_same_active_different_brand_is_blocked():
    plan = plan_label(
        [line("Docetaxel EBEWE 80mg/8ml", "Docetaxel", "80mg/8ml"),
         line("Taxotere 20mg/1ml", "Docetaxel", "20mg/1ml")],
        "1", False, TODAY,
    )
    assert plan.blocked and not plan.labels
    assert plan.reason == "Trùng hoạt chất khác biệt dược"
    assert "Taxotere" in plan.detail and "EBEWE" in plan.detail


def test_vehicles_never_block():
    plan = plan_label(
        [line("Carboplatin 150mg/15ml", "Carboplatin", "150mg/15ml"),
         line("Glucose 5% 500ml", "Glucose", "5%", "Túi"),
         line("Glucose 5% 250ml B.Braun", "Glucose", "5%", "Chai")],
        "2", None, TODAY,
    )
    assert plan.ok and not plan.blocked
    assert plan.labels[0].loai == ""


def test_dose_is_sum_of_vials():
    plan = plan_label([line("Docetaxel EBEWE 80mg/8ml", "Docetaxel", "80mg/8ml", sl=2)], "3", False, TODAY)
    assert plan.labels[0].lieu == "160 mg"
    assert plan.labels[0].loai == "BHYT"


def test_gram_strength_and_no_volume():
    assert strength_mg_ml(line("Gemcitabine 1g", "Gemcitabine", "1g")) == (1000.0, None)
    plan = plan_label([line("Gemcitabine 1g", "Gemcitabine", "1g", sl=1.5)], "", None, TODAY)
    assert plan.labels[0].lieu == "1500 mg"


def test_two_drugs_without_vehicle_get_one_label_each():
    plan = plan_label(
        [line("Anzatax 100mg/16,7ml", "Paclitaxel", "100mg/16,7ml"), line("Gemcitabine 1000mg", "Gemcitabine", "1000mg")],
        "4", True, TODAY,
    )
    assert [lb.ten_thuoc for lb in plan.labels] == ["ANZATAX", "GEMCITABINE"]


def test_two_drugs_with_vehicle_go_to_manual():
    plan = plan_label(
        [line("Anzatax 100mg/16,7ml", "Paclitaxel", "100mg/16,7ml"), line("Gemcitabine 1000mg", "Gemcitabine", "1000mg"),
         line("Natri clorid 0,9% 100ml", "Natri clorid", "0,9%", "Chai")],
        "4", True, TODAY,
    )
    assert not plan.ok and not plan.blocked
    assert "in tay" in plan.reason


def test_only_vehicle_or_empty_or_unreadable():
    assert plan_label([], "1", True, TODAY).reason == "Đơn không có dòng thuốc"
    assert "dung môi" in plan_label([line("Natri clorid 0,9% 100ml", "Natri clorid", "0,9%", "Chai")], "1", True,
                                    TODAY).reason
    assert plan_label([line("Thuốc lạ", "Hoạt chất lạ", "")], "1", True, TODAY).reason == "Không đọc được hàm lượng thuốc"


def test_da_pha_lines_win_and_carry_lot():
    plan = plan_label(
        [line("Carboplatin 150mg/15ml", "Carboplatin", "150mg/15ml", sl=2),
         line("Carboplatin 150mg/15ml", "Carboplatin", "150mg/15ml", fmt="DA_PHA", lo="CB01", hd="2027-12-16",
              ngay_pha="2026-12-16")],
        "5", True, TODAY,
    )
    (lb,) = plan.labels
    assert lb.lieu == "150 mg"
    assert lb.thanh_phan[0].lo == "CB01" and lb.thanh_phan[0].han_dung == "16/12/2027"
    assert lb.ngay_pha == "16/12/2026"


def test_keys():
    assert brand_key(line("Docetaxel EBEWE 20mg/2ml")) == brand_key(line("DOCETAXEL Ebewe 80 mg/8 ml"))
    assert active_key(line("x", "Paclitaxel")) == active_key(line("y", "PACLITAXEL "))
    assert is_vehicle(line("Natri clorid 0,9% 100ml", dv="Chai"))
    assert is_vehicle(line("Nước cất pha tiêm 10ml", dv="Ống"))
    assert not is_vehicle(line("Zofran 8mg/4ml", dv="Ống"))


# ---------------------------------------------------------------- số ml cần rút (bản 0.9, anh Huy 23/12)
# ml rút = hàm lượng (mg) / nồng độ (mg/ml) của danh mục pha thuốc; khớp theo mã dược như web; làm tròn 1 chữ số.
# Danh mục giả dưới đây chỉ dùng cho test (mã dược giả 99.xxx).
from bvubphache_automation.printing.catalog import DrugCatalog, round1  # noqa: E402

CAT = DrugCatalog.from_json({"source": "test", "items": [
    {"ma_thuoc": "99.001", "dm_id": 9, "ten_thuong_mai": "Docetaxel EBEWE 80mg/8ml", "ham_luong_mg": 80,
     "don_vi_ham_luong": "mg", "nong_do": 10, "dang_bao_che": "Dung dịch"},
    {"ma_thuoc": "99.002", "dm_id": 10, "ten_thuong_mai": "Docetaxel EBEWE 20mg/2ml", "ham_luong_mg": 20,
     "don_vi_ham_luong": "mg", "nong_do": 10},
    {"ma_thuoc": "99.003", "dm_id": 30, "ten_thuong_mai": "Pataxel 100mg/16,7ml", "ham_luong_mg": 100, "nong_do": 6},
    {"ma_thuoc": "99.004", "dm_id": 23, "ten_thuong_mai": "Gemzar 1g", "ham_luong_mg": 1, "don_vi_ham_luong": "g",
     "nong_do": 38, "dang_bao_che": "Bột"},
    {"ma_thuoc": "99.005", "dm_id": 15, "ten_thuong_mai": "Glucose 5% 500ml", "ham_luong_mg": 0, "nong_do": ""},
    {"ma_thuoc": "99.006", "dm_id": 3, "ten_thuong_mai": "Natri clorid 0,9% 500ml", "ham_luong_mg": 0, "nong_do": 0.9},
    {"ma_thuoc": "99.007", "dm_id": 40, "ten_thuong_mai": "Thuốc không nồng độ 50mg", "ham_luong_mg": 50,
     "nong_do": None},
    {"ma_thuoc": "99.008", "dm_id": 41, "ten_thuong_mai": "Thuốc khác nồng độ 20mg", "ham_luong_mg": 20,
     "nong_do": 20},
]})


def cat_line(ma, ten, hc, hl, sl, dv="Lọ"):
    return line(ten, hc, hl, dv, sl=sl, ma_thuoc=ma)


def test_ml_is_dose_over_concentration():
    plan = plan_label([cat_line("99.001", "Docetaxel EBEWE 80mg/8ml", "Docetaxel", "10mg/ml", 2)], "1", True, TODAY,
                      catalog=CAT)
    assert plan.labels[0].lieu == "160 mg - 16 ml"


def test_fractional_vials_and_rounding_like_web():
    # Pataxel 100mg x 2,3 lọ = 230 mg / 6 = 38,333 -> 38,3 ml
    plan = plan_label([cat_line("99.003", "Pataxel 100mg/16,7ml", "Paclitaxel", "100mg", 2.3)], "1", True, TODAY,
                      catalog=CAT)
    assert plan.labels[0].lieu == "230 mg - 38,3 ml"
    assert round1(0.25) == 0.3 and round1(38.35) == 38.4 and round1(2.0) == 2.0


def test_gram_catalog_row_is_converted_to_mg():
    # Gemzar 1g: danh mục ghi 1 g, phải đổi ra 1000 mg. 1,5 lọ = 1500 mg / 38 = 39,47 -> 39,5 ml
    plan = plan_label([cat_line("99.004", "Gemzar 1g", "Gemcitabin", "1000mg", 1.5)], "1", True, TODAY, catalog=CAT)
    assert plan.labels[0].lieu == "1500 mg - 39,5 ml"


def test_two_strengths_same_brand_sum_then_divide():
    plan = plan_label(
        [cat_line("99.001", "Docetaxel EBEWE 80mg/8ml", "Docetaxel", "10mg/ml", 1),
         cat_line("99.002", "Docetaxel EBEWE 20mg/2ml", "Docetaxel", "10mg/ml", 1.5),
         cat_line("99.006", "Natri clorid 0,9% 500ml", "Natri clorid", "0,9%", 1, "Túi")],
        "1", True, TODAY, catalog=CAT,
    )
    assert plan.labels[0].lieu == "110 mg - 11 ml"


def test_missing_from_catalog_or_no_concentration_leaves_ml_blank():
    unknown = plan_label([cat_line("98.000", "Docetaxel EBEWE 80mg/8ml", "Docetaxel", "80mg/8ml", 1)], "1", True, TODAY,
                         catalog=CAT)
    assert unknown.labels[0].lieu == "80 mg"
    no_conc = plan_label([cat_line("99.007", "Thuốc không nồng độ 50mg", "X", "50mg", 1)], "1", True, TODAY, catalog=CAT)
    assert no_conc.labels[0].lieu == "50 mg"
    no_code = plan_label([line("Docetaxel EBEWE 80mg/8ml", "Docetaxel", "80mg/8ml", sl=1)], "1", True, TODAY,
                         catalog=CAT)
    assert no_code.labels[0].lieu == "80 mg"


def test_mixed_concentrations_or_partly_unknown_leave_ml_blank():
    from bvubphache_automation.printing.label_rules import dose_mg_ml

    a = cat_line("99.001", "Docetaxel EBEWE 80mg/8ml", "Docetaxel", "10mg/ml", 1)
    b = cat_line("99.008", "Thuốc khác nồng độ 20mg", "Docetaxel", "20mg", 1)
    c = cat_line("98.000", "Docetaxel EBEWE 20mg/2ml", "Docetaxel", "20mg/2ml", 1)
    assert dose_mg_ml([a, b], CAT)[1] is None
    assert dose_mg_ml([a, c], CAT) == (100.0, None)


def test_catalog_drops_conflicting_rows_and_bad_values():
    cat = DrugCatalog.from_json({"items": [
        {"ma_thuoc": "1", "ham_luong_mg": 80, "nong_do": 10},
        {"ma_thuoc": "1", "ham_luong_mg": 80, "nong_do": 20},  # cùng mã, khác nồng độ: không dùng mã này
        {"ma_thuoc": "2", "ham_luong_mg": "abc", "nong_do": "0"},
        {"ma_thuoc": "", "nong_do": 5},
        "lạ",
    ]})
    assert cat.get("1") is None
    assert cat.get("2").ham_luong_mg is None and cat.get("2").nong_do is None
    import pytest

    with pytest.raises(ValueError):
        DrugCatalog.from_json({"x": 1})


def test_catalog_file_reload(tmp_path):
    import json
    import os

    from bvubphache_automation.printing.catalog import CatalogFile

    f = CatalogFile(tmp_path / "danh-muc-pha-thuoc.json", max_age=None)
    assert f.get() is None
    f.path.write_text(json.dumps({"items": [{"ma_thuoc": "1", "ham_luong_mg": 80, "nong_do": 10}]}), encoding="utf-8")
    assert f.get().get("1").nong_do == 10
    f.path.write_text("hỏng", encoding="utf-8")
    os.utime(f.path, (1, 1))
    assert f.get() is None and f.error


def test_concentration_column_is_not_vial_strength():
    """eHospital ghi hàm lượng Docetaxel EBEWE là "10mg/ml": không được hiểu là 10 mg một lọ (bản 0.8 in sai 10 mg)."""
    ln = line("Docetaxel EBEWE 80mg/8ml", "Docetaxel", "10mg/ml", sl=1)
    assert strength_mg_ml(ln) == (80.0, 8.0)
    assert plan_label([ln], "1", True, TODAY).labels[0].lieu == "80 mg"
    only_conc = line("Thuốc X", "X", "25mg/ml", sl=1)
    assert plan_label([only_conc], "1", True, TODAY).reason == "Không đọc được hàm lượng thuốc"


def test_catalog_strength_disagreeing_with_name_goes_manual():
    bad = cat_line("99.001", "Docetaxel EBEWE 20mg/2ml", "Docetaxel", "10mg/ml", 1)  # mã dược của lọ 80mg
    plan = plan_label([bad], "1", True, TODAY, catalog=CAT)
    assert not plan.ok and "danh mục" in plan.reason and "80 mg" in plan.detail


def test_catalog_sync_from_worker_and_age_limit(tmp_path):
    from datetime import timedelta

    from bvubphache_automation.printing.catalog import CatalogFile, CatalogSync

    now = {"t": datetime(2026, 12, 23, 9, 0)}

    class C:
        fail = False

        def get_catalog(self):
            if self.fail:
                raise RuntimeError("502")
            return {"ok": True, "items": [
                {"id": 23, "maThuoc": ["99.004", "99.014"], "tenThuongMai": "Gemzar 1g", "loai": "Active",
                 "hamLuong": "1g", "donViHamLuong": "g", "nongDo": 38, "hamLuongMg": 1000, "nongDoMgMl": 38,
                 "dangBaoChe": "Bột"},
                {"id": 3, "maThuoc": ["99.006"], "tenThuongMai": "Natri clorid 0,9% 500ml", "loai": "Vehicle",
                 "nongDo": 0.9, "hamLuongMg": None, "nongDoMgMl": None},
                {"id": 99, "maThuoc": [], "tenThuongMai": "Chưa nối mã", "loai": "Active", "hamLuongMg": 50,
                 "nongDoMgMl": 5}]}

    path = tmp_path / "danh-muc-pha-thuoc.json"
    sync = CatalogSync(path, seconds=0, now=lambda: now["t"])
    files = CatalogFile(path, now=lambda: now["t"])
    c = C()
    assert sync.maybe_sync(c) and files.get().get("99.004").ham_luong_mg == 1000
    assert files.get().get("99.014").nong_do == 38 and files.get().get("99.006").nong_do is None
    assert len(files.get().entries) == 3
    # worker lỗi: giữ bản cũ còn hạn
    c.fail = True
    now["t"] += timedelta(hours=5)
    assert not sync.maybe_sync(c) and sync.last_error and files.get() is not None
    # quá 24 giờ không tải được: không dùng, ô ml để trống
    now["t"] += timedelta(hours=20)
    assert files.get() is None and "24 giờ" in files.error
    assert not sync.maybe_sync(None)
    # trả lời sai dạng: không ghi đè file
    c.fail = False
    c.get_catalog = lambda: {"x": 1}
    before = path.read_text(encoding="utf-8")
    assert not sync.maybe_sync(c) and path.read_text(encoding="utf-8") == before


def test_label_notes_from_catalog_like_web():
    from datetime import datetime as dt

    from bvubphache_automation.printing.catalog import from_worker

    data = from_worker({"items": [
        {"id": 1, "maThuoc": ["99.101"], "tenThuongMai": "Bestdocel 20mg/1ml", "hamLuongMg": 20, "nongDoMgMl": 20,
         "thongTinNhan": "Sử dụng trong 24 giờ kể từ lúc pha", "hienThiThongTinNhan": 1,
         "baoQuanSauPhaChe": "Bảo quản từ 2 - 8°C", "hienThiBaoQuanSauPhaChe": True},
        {"id": 2, "maThuoc": ["99.102"], "tenThuongMai": "Anzatax 30mg/5ml", "hamLuongMg": 30, "nongDoMgMl": 6,
         "thongTinNhan": "Sử dụng trong 24 giờ kể từ lúc pha", "hienThiThongTinNhan": False,
         "baoQuanSauPhaChe": "Bảo quản từ 2 - 8°C"},
        {"id": 3, "maThuoc": ["99.103"], "tenThuongMai": "Thuốc cũ 50mg", "hamLuongMg": 50, "nongDoMgMl": 5,
         "thongTinNhan": "null", "baoQuanSauPhaChe": None},
    ]}, dt(2026, 12, 23, 9, 0))
    cat = DrugCatalog.from_json(data)
    p1 = plan_label([cat_line("99.101", "Bestdocel 20mg/1ml", "Docetaxel", "20mg", 2)], "1", True, TODAY, catalog=cat)
    assert p1.labels[0].luu_y == ("[!]Sử dụng trong 24 giờ kể từ lúc pha", "[*]Bảo quản từ 2 - 8°C")
    p2 = plan_label([cat_line("99.102", "Anzatax 30mg/5ml", "Paclitaxel", "30mg", 1)], "1", True, TODAY, catalog=cat)
    assert p2.labels[0].luu_y == ("[*]Bảo quản từ 2 - 8°C",)  # web tắt hiển thị dòng [!] của thuốc này
    p3 = plan_label([cat_line("99.103", "Thuốc cũ 50mg", "X", "50mg", 1)], "1", True, TODAY, catalog=cat)
    assert p3.labels[0].luu_y == ()
    # Không có danh mục: phần Lưu ý để trống như trước.
    p4 = plan_label([cat_line("99.101", "Bestdocel 20mg/1ml", "Docetaxel", "20mg", 2)], "1", True, TODAY)
    assert p4.labels[0].luu_y == ()


def _two_drug_order(nacl=2.0):
    return [
        line("Anzatax 100mg/16,7ml", "Paclitaxel", "100mg/16,7ml", sl=2, fmt="DA_PHA", lo="A1", ma_thuoc="99.201"),
        line("Gemcitabine 1000mg", "Gemcitabine", "1000mg", fmt="DA_PHA", lo="G1", ma_thuoc="99.202"),
        line("Natri clorid 0,9% 250ml", "Natri clorid", "0,9%", "Chai", sl=nacl, fmt="DA_PHA", lo="N1",
             ma_thuoc="99.203"),
    ]


def _web(*labels):
    from bvubphache_automation.printing.label_rules import WebLabel

    return [WebLabel.from_worker(x) for x in labels]


def test_two_drugs_with_vehicle_print_two_labels_like_web():
    web = _web(
        {"actives": [{"maThuoc": "99.201"}], "vehicle": {"maThuoc": "99.203"}, "decisionMode": "score", "warnings": []},
        {"actives": ["99.202"], "vehicle": "99.203", "decisionMode": "auto", "warnings": []},
    )
    plan = plan_label(_two_drug_order(), "4", True, TODAY, web_labels=web)
    assert plan.ok and [lb.ten_thuoc for lb in plan.labels] == ["ANZATAX", "GEMCITABINE"]
    first, second = plan.labels
    assert [c.ten for c in first.thanh_phan] == ["Anzatax 100mg/16,7ml", "Natri clorid 0,9% 250ml"]
    assert first.thanh_phan[1].so_luong == "1 Chai" and first.thanh_phan[1].lo == "N1"  # mỗi nhãn một chai
    assert [c.ten for c in second.thanh_phan] == ["Gemcitabine 1000mg", "Natri clorid 0,9% 250ml"]
    assert first.lieu.startswith("200 mg") and second.lieu.startswith("1000 mg")


def test_web_pairing_not_sure_stays_manual():
    ok1 = {"actives": ["99.201"], "vehicle": "99.203", "decisionMode": "score", "warnings": []}
    ok2 = {"actives": ["99.202"], "vehicle": "99.203", "decisionMode": "score", "warnings": []}
    cases = [
        None,  # worker chưa trả lời
        _web(ok1, {**ok2, "warnings": ["AmbiguousVehicleMultipleCandidates"]}),  # web còn cảnh báo
        _web(ok1, {**ok2, "decisionMode": "ambiguous"}),  # web chưa chọn được dung môi
        _web(ok1, {**ok2, "vehicle": None}),  # nhãn không có dung môi
        _web(ok1),  # web thiếu nhãn cho Gemcitabine
        _web(ok1, ok2, ok2),  # thuốc xuất hiện hai lần
        _web(ok1, {**ok2, "actives": ["99.999"]}),  # mã không có trong đơn của app
        _web(ok1, {**ok2, "vehicle": "99.999"}),  # dung môi không có trong đơn
    ]
    for web in cases:
        plan = plan_label(_two_drug_order(), "4", True, TODAY, web_labels=web)
        assert not plan.ok and "in tay" in plan.reason, web
    # Đơn có 1 chai mà web ghép 2 nhãn (mỗi nhãn 1 chai): dùng quá số chai trong đơn, không in.
    plan = plan_label(_two_drug_order(nacl=1.0), "4", True, TODAY, web_labels=_web(ok1, ok2))
    assert not plan.ok and "dung môi" in plan.detail
    # Đơn 3 chai, web ghép 2 nhãn: in như web (chai dư không lên nhãn nào).
    plan = plan_label(_two_drug_order(nacl=3.0), "4", True, TODAY, web_labels=_web(ok1, ok2))
    assert plan.ok and len(plan.labels) == 2
