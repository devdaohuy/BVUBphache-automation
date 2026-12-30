"""Bộ nhớ nhãn của trang In nhãn: kết quả phải giống hệt plan_label, đầu vào đổi thì phải dựng lại."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest

pytest.importorskip("tkinter")

from bvubphache_automation.printing.catalog import DrugCatalog  # noqa: E402
from bvubphache_automation.printing.label_rules import LabelLine, WebLabel, plan_label  # noqa: E402
from bvubphache_automation.ui.labels_page import PlanCache  # noqa: E402

DAY = datetime(2026, 12, 30, 8)
DRUG = LabelLine("DA_PHA", "D1", "Khoa A", "Người Thử", "BN1", "1970-01-01", "9.1", "Taxagia 100mg", "Paclitaxel", "100mg",
                 "Lọ", 1.0, "L1", "2028-01-01", "2026-12-30")
FLUID = replace(DRUG, ma_thuoc="9.9", ten_thuoc="Natri clorid 0,9% 500ml", hoat_chat="Natri clorid", ham_luong="0,9%",
                don_vi="Chai")
OTHER = replace(DRUG, ma_thuoc="9.2", ten_thuoc="Cisgia 50mg", hoat_chat="Cisplatin", ham_luong="50mg")
SAME_ACTIVE = replace(DRUG, ma_thuoc="9.3", ten_thuoc="Khacgia 30mg", ham_luong="30mg")


def catalog(nong_do):
    return DrugCatalog.from_json({"items": [{"ma_thuoc": "9.1", "ham_luong_mg": 100, "nong_do": nong_do}]})


WEB = [WebLabel(("9.1",), "9.9", (), "auto"), WebLabel(("9.2",), "9.9", (), "auto")]
CASES = [
    ([DRUG, FLUID], "", None, DAY, None, None),
    ([replace(DRUG, so_luong=2.0), FLUID], "", None, DAY, None, None),
    ([replace(DRUG, so_lo="L2"), FLUID], "", None, DAY, None, None),
    ([DRUG, FLUID], "7", True, DAY, None, None),
    ([DRUG, FLUID], "7", False, DAY, None, None),
    ([replace(DRUG, ngay_pha=""), FLUID], "7", False, DAY, None, None),
    ([replace(DRUG, ngay_pha=""), FLUID], "7", False, datetime(2026, 12, 31), None, None),
    ([DRUG, FLUID], "", None, DAY, catalog(6), None),
    ([DRUG, FLUID], "", None, DAY, catalog(10), None),
    ([DRUG, SAME_ACTIVE], "", None, DAY, None, None),
    ([DRUG, OTHER, replace(FLUID, so_luong=2.0)], "", None, DAY, None, None),
    ([DRUG, OTHER, replace(FLUID, so_luong=2.0)], "", None, DAY, None, WEB),
    ([DRUG, OTHER, replace(FLUID, so_luong=2.0)], "", None, DAY, None, [replace(WEB[0], decision="ambiguous"), WEB[1]]),
    ([], "", None, DAY, None, None),
]


def test_cache_gives_exactly_what_plan_label_gives():
    """Cùng một mã đơn đi qua mọi thay đổi, xuôi rồi ngược, luôn bằng dựng mới."""
    cache = PlanCache()
    for args in CASES + CASES[::-1]:
        assert cache.get("D1", *args) == plan_label(*args)


def test_cache_only_skips_work_when_nothing_changed():
    calls = []

    def spy(*args):
        calls.append(args)
        return plan_label(*args)

    cache = PlanCache(spy)
    cat = catalog(6)
    cache.get("D1", [DRUG, FLUID], "", None, DAY, cat, None)
    cache.get("D1", [replace(DRUG), FLUID], "", None, DAY.replace(hour=15), cat, None)
    assert len(calls) == 1
    cache.get("D1", [DRUG, FLUID], "", None, DAY, catalog(6), None)  # danh mục vừa tải lại
    assert len(calls) == 2
    cache.keep_only(["D2"])
    cache.get("D1", [DRUG, FLUID], "", None, DAY, cat, None)
    assert len(calls) == 3
