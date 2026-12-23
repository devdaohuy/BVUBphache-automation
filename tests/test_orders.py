"""Danh sách đơn pha chế: đọc file, lưu SQLite, đánh dấu đã gửi, chữ hiển thị. Chỉ dữ liệu giả."""

import json
import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from bvubphache_automation.config import parse_config  # noqa: E402
from bvubphache_automation.orders import excel, view  # noqa: E402
from bvubphache_automation.orders.ingest import OrderIngestor  # noqa: E402
from bvubphache_automation.orders.store import OrderStore  # noqa: E402
from bvubphache_automation.userlog import USER_LOGGER  # noqa: E402

VECTORS = Path(__file__).resolve().parents[1] / "docs" / "automation-import" / "vectors"
YEU_CAU = VECTORS / "yeu-cau-pha.xlsx"
DA_PHA = VECTORS / "da-pha.xlsx"


def cfg():
    return parse_config(
        {
            "ehos_export": {
                "targets": [
                    {"key": "yeu_cau", "name": "Yêu cầu", "file_prefix": "YeuCau", "file_ext": ".xlsx", "steps": []},
                    {"key": "da_pha", "name": "Đã pha", "file_prefix": "DaPha", "file_ext": ".xlsx", "steps": []},
                ]
            }
        }
    )


def put(export_dir: Path, source: Path, name: str, age_seconds: float = 120, edit=None) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / name
    if edit is None:
        shutil.copyfile(source, path)
    else:
        wb = openpyxl.load_workbook(source)
        edit(wb.worksheets[0])
        wb.save(path)
    t = time.time() - age_seconds
    os.utime(path, (t, t))
    return path


def make(tmp_path):
    c = cfg()
    store = OrderStore(tmp_path / "data" / "don-pha-che.sqlite3")
    ing = OrderIngestor(store, tmp_path / "exports", c.ehos_export, c.worker_import, tmp_path / "data" / "import-history.jsonl")
    return store, ing


# ---------------------------------------------------------------- đọc file


def _okey(r):
    return r["MaDon"] or f"BN:{r['MaBN']}|{r['NgayYLenh']}"


def _drug(r):
    return f"M:{r['MaThuoc']}" if r.get("MaThuoc") else f"T:{' '.join(str(r.get('TenThuoc') or '').split()).upper()}"


def kept_yc(yc_rows, dp_rows):
    """Dòng Yêu cầu pha app giữ lại: bỏ thuốc không có trong Đã pha của cùng đơn (quy tắc 23/12)."""
    dp = {}
    for r in dp_rows:
        dp.setdefault(_okey(r), set()).add(_drug(r))
    return [r for r in yc_rows if _okey(r).startswith("BN:") or _okey(r) not in dp or _drug(r) in dp[_okey(r)]]


def test_read_export_keeps_every_column_and_web_rows():
    data = excel.read_export(DA_PHA)
    assert data.format == "DA_PHA"
    assert "Người duyệt đơn" in data.headers and "Người duyệt đơn" in data.unused_columns
    assert "STT" not in data.unused_columns
    first = data.rows[0]
    raw = dict(data.raw[first["rawIndex"]])
    assert raw["Mã đơn thuốc"] == first["MaDon"]
    assert raw["Ngày y lệnh"] == "16/12/2026 08:29:46"  # giờ trong file, làm tròn giây
    assert raw["Hạn dùng"] == "16/12/2027"
    assert raw["Năm sinh"] == "1951"
    assert data.missing_columns == []


def test_display_value():
    assert excel.display_value(1.1000000000000001, "Số lượng") == "1.1"
    assert excel.display_value(46007.0, "Ngày pha thuốc") == "16/12/2025"
    assert excel.display_value(46007.0, "Số lượng") == "46007"
    assert excel.display_value("  a   b ", "Tên thuốc") == "a b"
    assert excel.display_value(None, "x") == ""


def test_row_issues():
    row = {"sourceFormat": "DA_PHA", "MaDon": "1", "TenBenhNhan": "", "MaBN": "2", "Khoa": "K", "NgayYLenh": "16/13/2026",
           "MaThuoc": "4.1", "TenThuoc": "T", "HoatChat": "H", "DonVi": "Lọ", "SoLo": "", "HanDung": "2027-01-01",
           "NgayPha": "2026-12-17"}
    assert excel.row_issues(row) == ["thiếu Tên bệnh nhân", "Ngày y lệnh không đọc được ngày", "thiếu Số lô"]
    row["sourceFormat"] = "YEU_CAU_PHA"
    assert "thiếu Số lô" not in excel.row_issues(row)


# ---------------------------------------------------------------- nạp vào kho


def test_ingest_both_files_and_group_orders(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_20261216_083000.xlsx")
    put(tmp_path / "exports", DA_PHA, "DaPha_20261216_083000.xlsx")
    res = ing.scan()
    assert res.files_read == 2 and res.new_lines > 0 and res.new_orders > 0
    yc = excel.read_export(YEU_CAU)
    dp = excel.read_export(DA_PHA)
    kept = kept_yc(yc.rows, dp.rows)
    assert len(kept) < len(yc.rows)  # file mẫu có thuốc yêu cầu không có trong Đã pha
    assert store.stats()["lines"] == len(kept) + len(dp.rows)
    orders = store.orders()
    assert {o.order_key for o in orders} == {_okey(r) for r in yc.rows + dp.rows}
    both = next(o for o in orders if o.yc_lines and o.dp_lines)
    lines = store.lines_for([both.order_key])[both.order_key]
    assert {line.format for line in lines} == {"YEU_CAU_PHA", "DA_PHA"}
    assert all(line.raw for line in lines)
    # lần quét sau không đọc lại, mở lại app (ingestor mới) cũng không băm lại file đã xét
    assert ing.scan().files_read == 0
    c = cfg()
    again = OrderIngestor(store, tmp_path / "exports", c.ehos_export, c.worker_import, tmp_path / "data" / "x.jsonl")
    import bvubphache_automation.orders.ingest as ingest_mod

    calls = []
    orig = ingest_mod.content_fingerprint
    ingest_mod.content_fingerprint = lambda p: calls.append(p) or orig(p)
    try:
        assert again.scan().files_read == 0
    finally:
        ingest_mod.content_fingerprint = orig
    assert calls == []


def test_same_rows_in_later_file_update_not_duplicate(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_1.xlsx", age_seconds=600)
    ing.scan()
    before = store.stats()["lines"]

    def edit(ws):
        ws["H13"] = "9912169999"  # thêm một đơn mới bằng cách đổi mã đơn dòng đầu
    put(tmp_path / "exports", YEU_CAU, "YeuCau_2.xlsx", edit=edit)
    res = ing.scan()
    assert res.files_read == 1
    assert res.new_orders == 1
    assert store.stats()["lines"] == before + 1
    line = store.lines_for(["9912160002"])["9912160002"][0]
    assert line.seen_count == 2


def test_first_run_reads_only_newest_file_per_day(tmp_path):
    store, ing = make(tmp_path)
    for i in range(3):
        def edit(ws, i=i):
            ws["H13"] = f"99121600{90 + i}"
        p = put(tmp_path / "exports", YEU_CAU, f"YeuCau_{i}.xlsx", edit=edit, age_seconds=300 - i * 60)
    res = ing.scan()
    assert res.files_read == 1 and res.files_skipped == 2
    keys = {o.order_key for o in store.orders()}
    assert "9912160092" in keys and "9912160090" not in keys
    assert p.name in [r["file_name"] for r in store.files_named(p.name)]


def test_fresh_file_waits_until_settled(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_x.xlsx", age_seconds=1)
    assert ing.scan().files_read == 0
    put(tmp_path / "exports", YEU_CAU, "YeuCau_x.xlsx", age_seconds=60)
    assert ing.scan().files_read == 1


def test_broken_file_logged_after_retries(tmp_path, caplog):
    store, ing = make(tmp_path)
    bad = tmp_path / "exports" / "YeuCau_bad.xlsx"
    bad.parent.mkdir(parents=True)
    import zipfile

    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("xl/workbook.xml", "hỏng")
    t = time.time() - 100
    os.utime(bad, (t, t))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            ing.scan()
    assert store.files_named("YeuCau_bad.xlsx")[0]["status"] == "loi"
    assert any("không đọc được file" in r.getMessage() for r in caplog.records if r.name == USER_LOGGER)


def test_missing_fields_are_logged_once_without_patient_names(tmp_path, caplog):
    store, ing = make(tmp_path)

    def edit(ws):
        ws["J13"] = None  # Khoa
        ws["M13"] = None  # Tên bệnh nhân
    put(tmp_path / "exports", YEU_CAU, "YeuCau_1.xlsx", edit=edit, age_seconds=600)
    with caplog.at_level(logging.DEBUG):
        ing.scan()
    user = [r.getMessage() for r in caplog.records if r.name == USER_LOGGER]
    warn = [m for m in user if "thiếu Khoa" in m]
    assert warn and "thiếu Tên bệnh nhân" in warn[0]
    assert "Bệnh Nhân Giả" not in " ".join(user) and "9912160001" not in " ".join(user)
    dev = [r.getMessage() for r in caplog.records if r.name.startswith("bvubphache_automation.orders")]
    assert any("thiếu Khoa ở dòng Excel 13" in m for m in dev)
    order = next(o for o in store.orders() if o.issue_lines)
    assert "⚠" in view.order_status(order)

    caplog.clear()
    put(tmp_path / "exports", YEU_CAU, "YeuCau_2.xlsx", edit=lambda ws: (edit(ws), ws.__setitem__("Y13", None)))
    with caplog.at_level(logging.DEBUG):
        ing.scan()
    assert not [r for r in caplog.records if r.name == USER_LOGGER and "thiếu Khoa" in r.getMessage()]


def test_history_marks_sent_lines_and_worker(tmp_path):
    store, ing = make(tmp_path)
    sent_dir = tmp_path / "exports" / "da-gui" / "2026-12-16"
    put(sent_dir, YEU_CAU, "YeuCau_sent.xlsx")
    put(tmp_path / "exports", DA_PHA, "DaPha_dry.xlsx")
    hist = tmp_path / "data" / "import-history.jsonl"
    hist.parent.mkdir(parents=True, exist_ok=True)
    entries = [
        {"time": "2026-12-16T16:06:00", "target": "yeu_cau", "format": "YEU_CAU_PHA", "file": "YeuCau_sent.xlsx",
         "rows": 10, "job_id": "job1", "status": "xong", "new_ma_don": ["9912160001"],
         "worker": "bvubphache-worker-staging.bvubphache.workers.dev"},
        {"time": "2026-12-16T16:07:00", "file": "Khac.xlsx", "status": "loi"},
    ]
    hist.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    res = ing.scan()
    assert res.sent_marked == len(kept_yc(excel.read_export(YEU_CAU).rows, excel.read_export(DA_PHA).rows))
    orders = {o.order_key: o for o in store.orders()}
    o = orders["9912160001"]
    assert o.web_created and o.sent_lines == o.yc_lines
    assert "staging" in o.sent_worker
    status = view.order_status(o)
    assert view.ICON_SENT_TEST in status or view.ICON_PARTIAL in status
    dp_only = [x for x in orders.values() if x.dp_lines and not x.yc_lines]
    assert all(view.ICON_NOT_SENT in view.order_status(x) for x in dp_only)
    # chạy lại không đánh dấu lại
    assert ing.scan().sent_marked == 0


def test_drugs_grouped_without_duplicates(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_1.xlsx")
    put(tmp_path / "exports", DA_PHA, "DaPha_1.xlsx")
    ing.scan()
    drugs = store.drugs()
    keys = [d.key for d in drugs]
    assert len(keys) == len(set(keys))
    dp_rows = excel.read_export(DA_PHA).rows
    ma = {r["MaThuoc"] for r in kept_yc(excel.read_export(YEU_CAU).rows, dp_rows) + dp_rows}
    assert {d.ma_thuoc for d in drugs} == ma
    pac = next(d for d in drugs if d.ma_thuoc == "4.101")
    assert pac.dp_total > 0 and pac.yc_total > 0 and pac.lots >= 1
    detail = store.drug_detail(pac.key)
    assert detail["lots"] and detail["khoa"]
    text = view.drug_detail(pac, detail)
    assert "ANZ2301" in text
    row = view.drug_row(pac)
    assert row[0] == "4.101"


def test_filters_by_day_khoa_and_search(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_1.xlsx")
    ing.scan()
    days = store.days()
    assert days and days[0][1] > 0
    khoa = store.khoa_names()
    some = store.orders(khoa=khoa[0])
    assert some and all(o.khoa == khoa[0] for o in some)
    assert store.orders(day="1999-01-01") == []
    assert [o.ma_don for o in store.orders(search="9912160001")] == ["9912160001"]
    # ngày y lệnh đọc không được: không lẫn vào danh sách ngày, vẫn giữ chữ gốc
    assert all(d == "" or len(d) == 10 for d, _n in days)
    bad = [o for o in store.orders() if not o.ngay_y_lenh]
    assert bad and bad[0].ngay_y_lenh_text
    assert all(len(x.last_day) in (0, 10) for x in store.drugs())


def test_view_texts(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", DA_PHA, "DaPha_1.xlsx")
    ing.scan()
    o = store.orders()[0]
    lines = store.lines_for([o.order_key])[o.order_key]
    detail = view.order_detail(o, lines)
    assert "In nhãn: Chưa có" in detail
    assert "Người duyệt đơn" in detail
    assert "Chưa gửi lên app web" in detail
    assert "lô " in view.line_text(lines[0])
    assert view.day_text("2026-12-16") == "16/12/2026"
    assert view.num(1.5) == "1,5"


def test_corrupt_database_is_replaced(tmp_path):
    db = tmp_path / "don-pha-che.sqlite3"
    db.write_bytes(b"day khong phai sqlite" * 100)
    store = OrderStore(db)
    assert store.stats()["lines"] == 0
    assert list(tmp_path.glob("don-pha-che.hong-*.sqlite3"))


def test_worker_import_history_records_worker_host(tmp_path):
    from test_worker_import import FakeClient, make as make_import, write_export

    feature, exports = make_import(tmp_path, client=FakeClient())
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    feature.run()
    entry = json.loads((tmp_path / "data" / "import-history.jsonl").read_text("utf-8").splitlines()[0])
    assert entry["worker"] == "w.example.dev"


def test_quantity_issues_show_as_badge(tmp_path):
    """Bản 0.7: đơn có hai dòng giống hệt nhau (file mẫu có sẵn) hiện nhãn "⚠ Số lượng", không lẫn với trường trống."""
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_q.xlsx", age_seconds=600)
    ing.scan()
    orders = store.orders()
    flagged = [o for o in orders if o.qty_lines]
    assert len(flagged) == 1
    o = flagged[0]
    assert view.B_QTY in view.order_badges(o)
    lines = store.lines_for([o.order_key])[o.order_key]
    qty_lines = [line for line in lines if any(i.startswith(view.QTY_PREFIX) for i in line.issues)]
    assert qty_lines and "giống hệt" in qty_lines[0].issues[-1]
    assert view.B_QTY in view.line_badges(qty_lines[0], o)
    # Không đếm vào "trường trống"
    assert all(view.B_QTY not in view.order_badges(x) for x in orders if x is not o)


def test_line_badges_hide_sent_state_when_same_as_order():
    """Bản 0.6 lặp "☁ Gửi?" ở mọi dòng thuốc; giờ dòng thuốc chỉ hiện chuyện gửi khi đơn gửi một phần."""
    from bvubphache_automation.orders.store import LineRecord, OrderSummary

    def line(sent):
        return LineRecord(id=1, format="YEU_CAU_PHA", row_key="k", order_key="o", ma_don="o", ten_thuoc="T",
                          ten_thuoc_goc="T", hoat_chat_goc="", ma_thuoc="1", don_vi="Lọ", lieu_dung=1.0, so_lo="",
                          han_dung="", ngay_pha="", raw=[], issues=[], first_seen="", last_seen="",
                          seen_count=1, sent_at="2026-12-16T16:06:00" if sent else None, sent_worker="",
                          sent_job_id=None, web_created=False, printed_at=None)

    def order(sent_lines, lines=2):
        return OrderSummary(order_key="o", ma_don="o", ma_bn="", ten_bn="", khoa="", ngay_y_lenh="",
                            ngay_y_lenh_text="", lines=lines, yc_lines=lines, dp_lines=0, sent_lines=sent_lines,
                            sent_worker="", unknown_worker=sent_lines, web_created=False, printed_lines=0,
                            issue_lines=0, first_seen="", last_seen="")

    assert view.line_badges(line(True), order(2)) == []
    assert view.line_badges(line(True), order(1)) == [view.B_SENT_UNKNOWN]
    assert view.line_badges(line(False), order(1)) == [view.B_NOT_SENT]
    assert view.badge_text(view.B_SENT_UNKNOWN) == "☁ Đã gửi"
    assert view.B_SENT_UNKNOWN in view.order_badges(order(2))
