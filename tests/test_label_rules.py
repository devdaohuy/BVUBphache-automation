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
    assert lb.lieu == "100 mg - 10 ml"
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
    assert plan.labels[0].lieu == "160 mg - 16 ml"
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
    assert lb.lieu == "150 mg - 15 ml"
    assert lb.thanh_phan[0].lo == "CB01" and lb.thanh_phan[0].han_dung == "16/12/2027"
    assert lb.ngay_pha == "16/12/2026"


def test_keys():
    assert brand_key(line("Docetaxel EBEWE 20mg/2ml")) == brand_key(line("DOCETAXEL Ebewe 80 mg/8 ml"))
    assert active_key(line("x", "Paclitaxel")) == active_key(line("y", "PACLITAXEL "))
    assert is_vehicle(line("Natri clorid 0,9% 100ml", dv="Chai"))
    assert is_vehicle(line("Nước cất pha tiêm 10ml", dv="Ống"))
    assert not is_vehicle(line("Zofran 8mg/4ml", dv="Ống"))
