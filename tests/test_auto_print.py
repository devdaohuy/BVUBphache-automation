"""In nhãn tự động theo đơn (bản 0.8): tra web trước khi in, đã in thì bỏ qua, in xong báo worker. Chỉ dữ liệu giả."""

import json
from dataclasses import replace
from datetime import datetime

import pytest

openpyxl = pytest.importorskip("openpyxl")

from bvubphache_automation.config import ConfigError, LabelPrinterSection, parse_config  # noqa: E402
from bvubphache_automation.printing import auto_print as ap  # noqa: E402
from bvubphache_automation.printing.label_view import label_status  # noqa: E402
from bvubphache_automation.worker.client import PRINTED_PATH, WorkerClient, WorkerError  # noqa: E402

from test_orders import DA_PHA, YEU_CAU, make, put  # noqa: E402

NOW = datetime(2026, 12, 16, 9, 30)
SINGLE = ["9912160004", "9912160005", "9912160006", "9912160010"]  # mỗi đơn một thuốc trong dữ liệu giả


class Settings:
    def __init__(self, off=()):
        self.off = set(off)

    def should_auto_print(self, khoa):
        return bool(khoa) and khoa not in self.off


class Client:
    def __init__(self, printed=(), missing=(), fail_report=False, fail_lookup=False):
        self.printed = set(printed)
        self.missing = set(missing)
        self.fail_report = fail_report
        self.fail_lookup = fail_lookup
        self.lookups = []
        self.reports = []
        self.alerts = []

    def lookup_orders(self, codes):
        self.lookups.append(list(codes))
        if self.fail_lookup:
            raise WorkerError("mất mạng")
        found = {c: {"trangThai": "Đợi", "soLanInNhan": 1 if c in self.printed else 0} for c in codes
                 if c not in self.missing}
        return found, [c for c in codes if c in self.missing]

    def report_printed(self, items, agent=""):
        if self.fail_report:
            raise WorkerError("502")
        self.reports.append((items, agent))
        return {"ok": True}

    def send_alert(self, alert):
        self.alerts.append(alert)
        return {"ok": True}

    claims = None
    released = None

    def claim_order(self, ma_don, agent, hold_id):
        self.claims = (self.claims or []) + [ma_don]
        self.hold_ids = getattr(self, "hold_ids", []) + [hold_id]
        self.claim_agent = agent
        answer = getattr(self, "claim_answer", None)
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            return answer
        return {"ok": True, "allowed": True, "holdId": hold_id, "remainingSeconds": 120}

    def release_claim(self, ma_don, agent, hold_id):
        self.released = (self.released or []) + [(ma_don, agent, hold_id)]
        return {"ok": True, "released": True}


class Sink:
    """Máy in giả. fail: số lần lỗi trước khi gửi xuống máy in (chắc chắn chưa in); mid: số lần lỗi giữa chừng."""

    def __init__(self, fail=0, mid=0):
        self.fail = fail
        self.mid = mid
        self.jobs = []
        self.calls = 0

    def print_labels(self, labels):
        from bvubphache_automation.printing.gdi import NothingPrintedError

        self.calls += 1
        if self.fail:
            self.fail -= 1
            raise NothingPrintedError("Không mở được máy in")
        if self.mid:
            self.mid -= 1
            raise RuntimeError("EndDoc lỗi")
        self.jobs.append(labels)


def lp(**kw):
    base = LabelPrinterSection(enabled=True, printer_name="SATO WS408 SZPL", agent_name="MAY-TREO")
    return replace(base, **kw)


@pytest.fixture
def store(tmp_path):
    s, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_20261216_090000.xlsx")
    put(tmp_path / "exports", DA_PHA, "DaPha_20261216_090000.xlsx")
    ing.scan()
    s.test_ingestor, s.test_exports = ing, tmp_path / "exports"
    return s


def enter(store, codes, stt="7", dv=True):
    """Nhập STT / dịch vụ cho các đơn này và cho app coi các đơn khác trong ngày là web đã in, để test chỉ xét các đơn
    này (từ bản 0.9 app không chờ nhập STT nữa, đơn nào cũng in)."""
    for i, c in enumerate(codes):
        store.set_label_input(c, f"{stt}{i}", dv, now=NOW)
    for o in store.label_orders(NOW.strftime("%Y-%m-%d")):
        if o["ma_don"] not in codes:
            store.set_label_job(o["ma_don"], ap.WEB_PRINTED, NOW, reason="test")


def printer(store, client, sink=None, cfg=None, settings=None, probe=None):
    return ap.AutoPrinter(store, settings or Settings(), cfg or lp(), lambda: client, sink=sink or Sink(),
                          now=lambda: NOW, worker_host="w.example.dev", probe=probe)


def test_prints_without_waiting_for_stt_and_dich_vu(store):
    """Bản 0.9 (anh chốt 23/12): có đơn là in, STT và dịch vụ chưa nhập thì để trống trên nhãn và không báo web."""
    c, sink = Client(), Sink()
    res = printer(store, c, sink).run_once()
    assert res.printed > 0 and sink.jobs and c.lookups
    sent = [i for items, _ in c.reports for i in items]
    assert sent and all("ttPhaChe" not in i and "dichVu" not in i for i in sent)
    first = sink.jobs[0][0]
    assert first.so_thu_tu == "" and first.loai == ""


def test_old_require_keys_are_ignored():
    c = parse_config({"label_printer": {"require_stt": True, "require_dich_vu": True}})
    assert not hasattr(c.label_printer, "require_stt")


def status(ready=True, text="Sẵn sàng"):
    from bvubphache_automation.printing.gdi import PrinterStatus

    return PrinterStatus("SATO WS408 SZPL", True, ready, text, "ok" if ready else "error")


def test_printer_not_ready_holds_printing(store):
    """Máy in mất kết nối / hết giấy: không gửi lệnh in (lệnh sẽ nằm trong hàng đợi mà app tưởng đã in)."""
    enter(store, SINGLE)
    state = {"s": status(False, "Mất kết nối")}
    c, sink = Client(), Sink()
    p = printer(store, c, sink, probe=lambda name: state["s"])
    res = p.run_once()
    assert res.printed == 0 and res.waiting_printer > 0 and not sink.jobs
    assert "Mất kết nối" in res.error
    assert store.label_job("9912160004") is None  # chưa ghi gì, máy in sẵn sàng lại thì in
    state["s"] = status(True)
    res2 = p.run_once()
    assert res2.printed > 0 and sink.jobs


def test_app_choice_overrides_config(store):
    class S(Settings):
        printer_name = "SATO WS408DT"
        auto_print_on = False

    names = []
    p = printer(store, Client(), Sink(), settings=S(), probe=lambda n: names.append(n) or status())
    assert p.cfg.printer_name == "SATO WS408DT" and not p.printing_on
    res = p.run_once()
    assert res.printed == 0 and res.ready_preview > 0 and names == ["SATO WS408DT"]
    S.auto_print_on = True
    assert p.printing_on
    S.auto_print_on = None
    assert p.cfg.enabled is True  # theo config


def test_print_test_uses_sink(store):
    sink = Sink()
    printer(store, Client(), sink).print_test()
    assert len(sink.jobs) == 1
    with pytest.raises(ValueError):
        printer(store, Client(), Sink(), cfg=lp(printer_name="")).print_test()


def test_prints_unprinted_skips_web_printed_and_reports(store):
    enter(store, SINGLE)
    c, sink = Client(printed={"9912160005"}, missing={"9912160010"}), Sink()
    p = printer(store, c, sink, cfg=lp(only_da_pha=False))  # 9912160010 chỉ có trong Yêu cầu pha
    res = p.run_once()
    assert c.lookups and set(c.lookups[0]) == set(SINGLE)
    assert res.printed == 2 and res.web_printed == 1 and res.waiting_web == 1
    assert len(sink.jobs) == 2
    sent = [i for items, _ in c.reports for i in items]
    assert {i["maDon"] for i in sent} == {"9912160004", "9912160006"}
    assert all(i["labelCount"] == 1 and i["dichVu"] is True and i["ttPhaChe"] for i in sent)
    assert c.reports[0][1] == "MAY-TREO"
    assert store.label_job("9912160005")["state"] == ap.WEB_PRINTED
    assert store.label_job("9912160004")["reported_at"]

    # Lượt sau: không in lại đơn đã in, đơn chưa có trên web giờ đã có thì in.
    c.missing.clear()
    res2 = p.run_once()
    assert res2.printed == 1 and len(sink.jobs) == 3
    assert c.lookups[-1] == ["9912160010"]


def test_report_failure_is_retried_without_reprinting(store):
    enter(store, ["9912160004"])
    c, sink = Client(fail_report=True), Sink()
    p = printer(store, c, sink)
    res = p.run_once()
    assert res.printed == 1 and "chưa báo được" in res.error
    assert store.label_job("9912160004")["reported_at"] is None
    c.fail_report = False
    res2 = p.run_once()
    assert res2.printed == 0 and res2.reported == 1 and len(sink.jobs) == 1


def test_no_web_means_no_print(store):
    enter(store, ["9912160004"])
    c, sink = Client(fail_lookup=True), Sink()
    res = printer(store, c, sink).run_once()
    assert res.printed == 0 and not sink.jobs and "không tra được" in res.error

    res2 = ap.AutoPrinter(store, Settings(), lp(), lambda: None, sink=sink, now=lambda: NOW).run_once()
    assert res2.printed == 0 and "chưa kết nối" in res2.error


def test_printer_failure_retries_then_fails_and_alerts(store):
    enter(store, ["9912160004"])
    c, sink = Client(), Sink(fail=5)
    p = printer(store, c, sink)
    for _ in range(3):
        p.run_once()
    job = store.label_job("9912160004")
    assert job["state"] == ap.FAILED and job["attempts"] == 3
    assert [a["kind"] for a in c.alerts] == ["label_print_failed"]
    p.run_once()
    assert job["attempts"] == 3 and not sink.jobs  # không thử nữa đến khi DS bấm Xét lại
    p.reprint("9912160004")
    sink.fail = 0
    assert p.run_once().printed == 1


def test_blocked_order_alerts_once(store):
    code = "9912160004"
    # Thêm một dòng cùng hoạt chất khác biệt dược vào đơn (dữ liệu giả).
    with store._lock, store._conn:
        rows = store._conn.execute("SELECT * FROM lines WHERE ma_don = ?", (code,)).fetchall()
        for row in rows:
            _add_brand(store, dict(row))
    enter(store, [code])
    c, sink = Client(), Sink()
    p = printer(store, c, sink)
    res = p.run_once()
    assert res.blocked == 1 and not sink.jobs
    assert [a["kind"] for a in c.alerts] == ["label_blocked"]
    ten_bn = next(o["ten_bn"] for o in store.label_orders("2026-12-16") if o["ma_don"] == code)
    assert ten_bn and ten_bn not in json.dumps(c.alerts, ensure_ascii=False)
    p.run_once()
    assert len(c.alerts) == 1


def _add_brand(store, data):
    """Thêm một dòng cùng hoạt chất khác biệt dược (dữ liệu giả)."""
    raw = json.loads(data["row_json"])
    raw["TenThuoc"] = "Paraplatin 450mg/45ml"
    data["row_json"] = json.dumps(raw, ensure_ascii=False)
    data.pop("id", None)
    data["ten_thuoc"] = "Paraplatin 450mg/45ml"
    data["row_key"] = data["row_key"] + "-x"
    cols = ",".join(data)
    store._conn.execute(f"INSERT INTO lines ({cols}) VALUES ({','.join('?' * len(data))})", list(data.values()))


def test_printing_off_only_previews(store):
    enter(store, SINGLE)
    c, sink = Client(), Sink()
    res = printer(store, c, sink, cfg=lp(enabled=False, only_da_pha=False)).run_once()
    assert res.ready_preview == len(SINGLE) and not sink.jobs and not c.lookups and not c.reports


def test_khoa_off_is_skipped(store):
    enter(store, SINGLE)
    khoa = {o["ma_don"]: o["khoa"] for o in store.label_orders("2026-12-16")}
    c, sink = Client(), Sink()
    res = printer(store, c, sink, settings=Settings(off={khoa["9912160004"]})).run_once()
    assert "9912160004" not in {i["maDon"] for items, _ in c.reports for i in items}
    assert res.skipped_khoa > 0


def test_crash_while_printing_becomes_unsure(store):
    enter(store, ["9912160004"])
    store.set_label_job("9912160004", ap.PRINTING, NOW)
    c, sink = Client(), Sink()
    printer(store, c, sink).run_once()
    assert store.label_job("9912160004")["state"] == ap.UNSURE and not sink.jobs


def test_label_status_texts():
    assert label_status(None, "", None, True, True)[0] == "Chờ tra web rồi in"
    assert "tạm dừng" in label_status(None, "3", True, True, False)[0]
    assert label_status(None, "", None, True, True, printer_ready=False)[0] == "Chờ máy in sẵn sàng"
    assert label_status(None, "", None, False, True)[0] == "Khoa không bật in tự động"


def test_describe_printer_status():
    from bvubphache_automation.printing.gdi import describe_status

    assert describe_status("P", 0, 0, 0).ready
    s = describe_status("P", 0x80, 0, 0)
    assert not s.ready and s.text == "Mất kết nối" and s.tone == "error"
    assert describe_status("P", 0, 0x400, 0).text == "Mất kết nối"
    assert describe_status("P", 0x10, 0, 0).text == "Hết giấy"
    assert describe_status("P", 0, 0, 0, wmi_error=8).text == "Kẹt giấy"
    assert describe_status("P", 0, 0, 0, wmi_offline=True).text == "Mất kết nối"
    p = describe_status("P", 0x1, 0, 0)
    assert not p.ready and p.tone == "warn"
    assert describe_status("P", 0x400, 0, 1).ready and describe_status("P", 0x400, 0, 1).text == "Đang in"
    stuck = describe_status("P", 0, 0, 5)
    assert not stuck.ready and "5 lệnh" in stuck.text


def test_settings_store_printer_choice(tmp_path):
    from bvubphache_automation.settings import SettingsStore

    st = SettingsStore(tmp_path / "settings.json")
    assert st.printer_name == "" and st.auto_print_on is None
    st.set_printer_name("  SATO   WS408 SZPL ")
    st.set_auto_print_on(True)
    again = SettingsStore(tmp_path / "settings.json")
    assert again.printer_name == "SATO WS408 SZPL" and again.auto_print_on is True
    again.set_auto_print_on(None)
    assert SettingsStore(tmp_path / "settings.json").auto_print_on is None


def test_client_report_printed_payload():
    calls = []

    def transport(method, url, headers, body, timeout):
        calls.append((method, url, json.loads(body)))
        return 200, b'{"ok": true, "recorded": 1}'

    client = WorkerClient("https://w.example.dev", "k" * 40, transport=transport)
    client.report_printed([{"maDon": "9900000001", "printedAt": "2026-12-16T09:30:00+07:00", "labelCount": 1}], "MAY")
    method, url, body = calls[0]
    assert method == "POST" and url.endswith(PRINTED_PATH)
    assert body["source"] == "automation_app" and body["agent"] == "MAY" and body["items"][0]["maDon"] == "9900000001"


def test_config_parses_new_fields():
    c = parse_config({"label_printer": {"poll_seconds": 5, "agent_name": "X" * 60}})
    assert c.label_printer.poll_seconds == 5
    with pytest.raises(ConfigError):
        parse_config({"label_printer": {"poll_seconds": 1}})
    assert len(c.label_printer.agent_name) <= 40


# ---------------------------------------------------------------- chống in dư nhãn (anh Huy 23/12)
# "Không được in dư nhãn, in dư thì pha 2 lần, mất thuốc. Chỉ in khi worker xác nhận chưa in.
#  Khoa nào không setup in thì không in."


def only_one(store, code="9912160004"):
    enter(store, [code])
    return code


@pytest.mark.parametrize("info", [
    {},  # trả lời rỗng
    {"trangThai": "Đợi"},  # thiếu số lần in
    {"trangThai": "Đợi", "soLanInNhan": None},
    {"trangThai": "Đợi", "soLanInNhan": True},
    {"trangThai": "Đợi", "soLanInNhan": "abc"},
    {"trangThai": "Đợi", "soLanInNhan": -1},
    {"soLanInNhan": 0},  # thiếu trạng thái
    "lạ",
])
def test_unclear_web_answer_never_prints(store, info):
    code = only_one(store)

    class C(Client):
        def lookup_orders(self, codes):
            self.lookups.append(list(codes))
            return {c: info for c in codes}, []

    c, sink = C(), Sink()
    res = printer(store, c, sink).run_once()
    assert res.printed == 0 and sink.calls == 0 and not c.reports
    assert store.label_job(code) is None or store.label_job(code)["state"] != ap.PRINTED


@pytest.mark.parametrize("info, state", [
    ({"trangThai": "Đợi", "soLanInNhan": 1}, ap.WEB_PRINTED),
    ({"trangThai": "Đợi", "soLanInNhan": 0, "thoiGianIn": "2026-12-16 09:00"}, ap.WEB_PRINTED),
    ({"trangThai": "Đợi", "soLanInNhan": "2"}, ap.WEB_PRINTED),
    ({"trangThai": "Chuẩn bị", "soLanInNhan": 0}, ap.WEB_OTHER),
    ({"trangThai": "Đang pha", "soLanInNhan": 0}, ap.WEB_OTHER),
    ({"trangThai": "Hủy", "soLanInNhan": 0}, ap.WEB_OTHER),
])
def test_web_printed_or_not_waiting_never_prints(store, info, state):
    code = only_one(store)

    class C(Client):
        def lookup_orders(self, codes):
            return {c: info for c in codes}, []

    sink = Sink()
    res = printer(store, C(), sink).run_once()
    assert res.printed == 0 and sink.calls == 0
    assert store.label_job(code)["state"] == state


def test_worker_errors_never_print(store):
    only_one(store)
    for exc in (WorkerError("mất mạng"), TimeoutError("hết thời gian"), ValueError("JSON hỏng")):
        class C(Client):
            def lookup_orders(self, codes, _e=exc):
                raise _e

        sink = Sink()
        res = printer(store, C(), sink).run_once()
        assert res.printed == 0 and sink.calls == 0 and res.error


def test_no_worker_connection_never_prints(store):
    only_one(store)
    sink = Sink()
    res = ap.AutoPrinter(store, Settings(), lp(), lambda: None, sink=sink, now=lambda: NOW).run_once()
    assert res.printed == 0 and sink.calls == 0


def test_web_printed_between_first_and_second_check(store):
    """DS in trên web ngay sau lượt tra đầu: app tra lại ngay trước khi in và thấy đã in, không in."""
    code = only_one(store)

    class C(Client):
        def lookup_orders(self, codes):
            self.lookups.append(list(codes))
            n = 0 if len(self.lookups) == 1 else 1
            return {c: {"trangThai": "Đợi", "soLanInNhan": n} for c in codes}, []

    c, sink = C(), Sink()
    res = printer(store, c, sink).run_once()
    assert len(c.lookups) == 2 and c.lookups[1] == [code]
    assert res.printed == 0 and sink.calls == 0 and store.label_job(code)["state"] == ap.WEB_PRINTED


def test_second_check_fails_never_prints(store):
    only_one(store)

    class C(Client):
        def lookup_orders(self, codes):
            self.lookups.append(list(codes))
            if len(self.lookups) > 1:
                raise WorkerError("502")
            return {c: {"trangThai": "Đợi", "soLanInNhan": 0} for c in codes}, []

    sink = Sink()
    res = printer(store, C(), sink).run_once()
    assert res.printed == 0 and sink.calls == 0


def test_khoa_not_enabled_never_prints(store):
    sink = Sink()
    orders = store.label_orders(NOW.strftime("%Y-%m-%d"))
    all_khoa = {o["khoa"] for o in orders}
    res = printer(store, Client(), sink, settings=Settings(off=all_khoa)).run_once()
    assert res.printed == 0 and sink.calls == 0 and res.skipped_khoa > 0


def test_real_settings_unknown_khoa_is_off_by_default(store, tmp_path):
    from bvubphache_automation.settings import SettingsStore

    st = SettingsStore(tmp_path / "settings.json")  # chưa bật khoa nào
    sink = Sink()
    res = printer(store, Client(), sink, settings=st).run_once()
    assert res.printed == 0 and sink.calls == 0
    assert not st.should_auto_print("") and not st.should_auto_print("Khoa lạ")


def test_khoa_turned_off_during_round_is_not_printed(store):
    """DS tắt khoa trong lúc app đang xét lượt: app xét lại khoa ngay trước khi in."""
    code = only_one(store)
    khoa = next(o["khoa"] for o in store.label_orders(NOW.strftime("%Y-%m-%d")) if o["ma_don"] == code)
    settings = Settings()

    class C(Client):
        def lookup_orders(self, codes):
            settings.off.add(khoa)  # tắt khoa ngay sau lượt tra đầu
            return {c: {"trangThai": "Đợi", "soLanInNhan": 0} for c in codes}, []

    sink = Sink()
    res = printer(store, C(), sink, settings=settings).run_once()
    assert res.printed == 0 and sink.calls == 0


def test_paused_during_round_is_not_printed(store):
    only_one(store)

    class S(Settings):
        auto_print_on = None
        printer_name = ""

    settings = S()

    class C(Client):
        def lookup_orders(self, codes):
            S.auto_print_on = False  # DS bấm Tạm dừng
            return {c: {"trangThai": "Đợi", "soLanInNhan": 0} for c in codes}, []

    sink = Sink()
    res = printer(store, C(), sink, settings=settings).run_once()
    assert res.printed == 0 and sink.calls == 0


def test_restart_and_rerun_never_reprint(store):
    """App tắt mở lại, chạy lại theo lịch, gửi lại cùng file: sổ in nhãn trên đĩa giữ đơn đã in."""
    code = only_one(store)
    c, sink = Client(fail_report=True), Sink()  # in xong nhưng báo web thất bại: web vẫn báo 0 lần in
    assert printer(store, c, sink).run_once().printed == 1
    for _ in range(3):  # ba lần "mở lại app" (AutoPrinter mới, cùng kho đơn)
        res = printer(store, c, sink).run_once()
        assert res.printed == 0
    assert sink.calls == 1
    # gửi lại cùng file Excel: vẫn không in lại
    put(store.test_exports, YEU_CAU, "YeuCau_20261216_100000.xlsx")
    store.test_ingestor.scan()
    assert printer(store, c, sink).run_once().printed == 0 and sink.calls == 1
    # worker sống lại: app báo bù, vẫn không in lại
    c.fail_report = False
    res = printer(store, c, sink).run_once()
    assert res.reported == 1 and sink.calls == 1
    assert store.label_job(code)["reported_at"]


def test_mid_print_error_is_unsure_and_never_retried(store):
    code = only_one(store)
    c, sink = Client(), Sink(mid=1)
    p = printer(store, c, sink)
    res = p.run_once()
    assert res.unsure == 1 and store.label_job(code)["state"] == ap.UNSURE
    assert [a["kind"] for a in c.alerts] == ["label_print_failed"]
    for _ in range(3):
        p.run_once()
    assert sink.calls == 1  # không tự in lại


def test_partial_multi_label_error_is_unsure():
    """Đơn nhiều nhãn: nhãn 1 ra rồi, nhãn 2 lỗi trước StartDoc vẫn phải coi là in dở (không thử lại)."""
    from bvubphache_automation.printing import gdi

    calls = []

    def fake(cfg, label, doc, copies):
        calls.append(label)
        if len(calls) == 2:
            raise gdi.NothingPrintedError("máy in biến mất")

    orig = ap.print_order_label
    ap.print_order_label = fake
    try:
        with pytest.raises(gdi.PrinterError) as e:
            ap.GdiSink(lp()).print_labels(["a", "b", "c"])
        assert not isinstance(e.value, gdi.NothingPrintedError)
        calls.clear()

        def fail_first(cfg, label, doc, copies):
            raise gdi.NothingPrintedError("chưa mở được máy in")

        ap.print_order_label = fail_first
        with pytest.raises(gdi.NothingPrintedError):  # lỗi ở nhãn đầu tiên: chắc chắn chưa in gì
            ap.GdiSink(lp()).print_labels(["x", "y"])
    finally:
        ap.print_order_label = orig


def test_crash_while_printing_is_never_reprinted(store):
    code = only_one(store)
    store.set_label_job(code, ap.PRINTING, NOW)
    sink = Sink()
    for _ in range(2):
        printer(store, Client(), sink).run_once()
    assert sink.calls == 0 and store.label_job(code)["state"] == ap.UNSURE


def test_reprint_refused_for_printed_order(store):
    code = only_one(store)
    p = printer(store, Client(), Sink())
    p.run_once()
    with pytest.raises(ValueError):
        p.reprint(code)
    assert store.label_job(code)["state"] == ap.PRINTED


def test_overlapping_rounds_print_once(store):
    """Hai lượt chạy chồng nhau (luồng in và nút Làm mới): khóa trong app cho in một lần."""
    import threading

    code = only_one(store)
    sink = Sink()
    p = printer(store, Client(), sink)
    threads = [threading.Thread(target=p.run_once) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sink.calls == 1 and store.label_job(code)["state"] == ap.PRINTED


def test_web_verdict_rules():
    v = ap.web_verdict
    assert v({"trangThai": "Đợi", "soLanInNhan": 0})[0] == "print"
    assert v({"trangThai": "Đợi", "soLanInNhan": 0, "thoiGianIn": ""})[0] == "print"
    assert v({"trangThai": "Đợi", "soLanInNhan": 0, "thoiGianIn": None})[0] == "print"
    assert v({"trangThai": "Đợi", "soLanInNhan": 1})[0] == "printed"
    assert v({"trangThai": "Hủy", "soLanInNhan": 0})[0] == "other"
    assert v({"trangThai": "Đợi"})[0] == "unclear"
    assert v(None)[0] == "unclear"


# ---------------------------------------------------------------- giữ đơn trên worker (bản 0.9)


@pytest.mark.parametrize("answer", [
    WorkerError("Không tìm thấy", status=404),  # worker chưa có bước giữ đơn
    WorkerError("worker báo lỗi 409", status=409, data={"allowed": False, "reason": "held"}),  # đang có lần giữ khác
    WorkerError("worker báo lỗi 409", status=409, data={"allowed": False, "reason": "unknown_result"}),
    WorkerError("worker báo lỗi 503", status=503, data={"allowed": False, "reason": "disabled"}),
    WorkerError("mất mạng"),
    TimeoutError("hết thời gian"),
    {"ok": True, "allowed": False},
    {"ok": True, "allowed": True},  # thiếu holdId
    {"ok": True, "allowed": True, "holdId": "của-máy-khác-1234567"},  # không đúng holdId app gửi
    {"ok": True, "allowed": "true"},  # không phải True thật
    {},
    "lạ",
])
def test_print_only_when_claim_is_clearly_granted(store, answer):
    code = only_one(store)
    c, sink = Client(), Sink()
    c.claim_answer = answer
    res = printer(store, c, sink).run_once()
    assert res.printed == 0 and sink.calls == 0 and c.claims == [code]
    assert store.label_job(code) is None or store.label_job(code)["state"] != ap.PRINTED


def test_claim_refused_as_printed_or_not_waiting(store):
    code = only_one(store)
    c = Client()
    c.claim_answer = WorkerError("409", status=409, data={"allowed": False, "reason": "printed"})
    printer(store, c, Sink()).run_once()
    assert store.label_job(code)["state"] == ap.WEB_PRINTED
    c.claim_answer = WorkerError("409", status=409, data={"allowed": False, "reason": "not_printable"})
    store.clear_label_job(code)
    printer(store, c, Sink()).run_once()
    assert store.label_job(code)["state"] == ap.WEB_OTHER


def test_hold_released_on_safe_failure_and_same_agent_reports(store):
    code = only_one(store)
    c, sink = Client(), Sink(fail=1)
    p = printer(store, c, sink, cfg=lp(agent_name="Q9BH1 DUOCHC15 (máy treo)"))
    p.run_once()  # lỗi trước khi gửi xuống máy in: nhả giữ đơn
    assert c.released == [(code, c.claim_agent, c.hold_ids[0])]
    assert c.claim_agent == "Q9BH1-DUOCHC15--m-y-treo-"  # chỉ chữ không dấu, số, _ . -
    p.run_once()  # lần sau in được, mỗi lần giữ một holdId mới
    assert len(set(c.hold_ids)) == 2 and all(16 <= len(h) <= 64 for h in c.hold_ids)
    assert c.reports and c.reports[0][1] == c.claim_agent  # báo in cùng tên máy để worker nhả đúng lần giữ


def test_mid_print_error_does_not_release_claim(store):
    only_one(store)
    c = Client()
    printer(store, c, Sink(mid=1)).run_once()
    assert not c.released


def test_require_claim_off_skips_claim(store):
    only_one(store)
    c, sink = Client(), Sink()
    res = printer(store, c, sink, cfg=lp(require_claim=False)).run_once()
    assert res.printed == 1 and not c.claims


def test_client_claim_payload():
    calls = []
    answers = [(200, b'{"ok": true, "allowed": true, "holdId": "h1234567890abcdef"}'),
               (409, b'{"ok": false, "allowed": false, "reason": "printed", "error": "x"}'),
               (200, b'{"ok": true, "allowed": false, "released": true}')]

    def transport(method, url, headers, body, timeout):
        calls.append((url, json.loads(body)))
        return answers[len(calls) - 1]

    client = WorkerClient("https://w.example.dev", "k" * 40, transport=transport)
    assert client.claim_order("9900000001", "MAY", "h1234567890abcdef")["allowed"] is True
    url, body = calls[0]
    assert url.endswith("/integrations/automation/label-holds") and body == {
        "maDon": "9900000001", "agent": "MAY", "holdId": "h1234567890abcdef"}
    with pytest.raises(WorkerError) as e:
        client.claim_order("9900000001", "MAY", "h1234567890abcdef")
    assert e.value.status == 409 and e.value.data["reason"] == "printed"
    client.release_claim("9900000001", "MAY", "h1234567890abcdef")
    assert calls[2][0].endswith("/label-holds/release") and calls[2][1]["holdId"] == "h1234567890abcdef"



# ---------------------------------------------------------------- chỉ in đơn đã có trong Đã pha (anh Huy 23/12)


def test_only_orders_in_da_pha_are_printed(store):
    """9912160010 chỉ có trong Yêu cầu pha: chờ, không tra web, không giữ đơn, không ghi sổ. Đơn có Đã pha: in, nhãn có
    số lô và hạn dùng."""
    enter(store, ["9912160004", "9912160010"])
    c, sink = Client(), Sink()
    res = printer(store, c, sink).run_once()
    assert res.waiting_da_pha == 1 and res.printed == 1
    assert "9912160010" not in [m for batch in c.lookups for m in batch] and c.claims == ["9912160004"]
    assert store.label_job("9912160010") is None
    label = sink.jobs[0][0]
    assert label.ma_don == "9912160004" and any(comp.lo for comp in label.thanh_phan)


def test_da_pha_arrives_later_then_prints(store):
    code = "9912160010"
    enter(store, [code])
    c, sink = Client(), Sink()
    p = printer(store, c, sink)
    assert p.run_once().printed == 0 and not sink.jobs

    # File Đã pha về sau có đơn này: lượt sau in (dữ liệu giả: chép dòng Yêu cầu pha thành Đã pha, thêm lô)
    with store._lock, store._conn:
        rows = store._conn.execute("SELECT * FROM lines WHERE ma_don = ?", (code,)).fetchall()
        cols = [d[0] for d in store._conn.execute("SELECT * FROM lines LIMIT 1").description]
        for row in rows:
            data = dict(zip(cols, row))
            data.pop("id", None)
            data["format"] = "DA_PHA"
            data["order_key"] = (data.get("order_key") or "") + "-dp"
            if "line_key" in data:
                data["line_key"] = (data.get("line_key") or "") + "-dp"
            keys = ", ".join(data)
            store._conn.execute(f"INSERT INTO lines ({keys}) VALUES ({', '.join('?' * len(data))})", list(data.values()))
    assert p.run_once().printed == 1


def test_label_status_waiting_da_pha():
    assert "Đã pha" in label_status(None, "", None, True, True, waiting_da_pha=True)[0]


def test_pharmacist_log_has_no_ma_don(store, caplog):
    """Nhật ký dược sĩ (userlog) không ghi mã đơn: đơn in, đơn bị chặn, đơn lỗi máy in, đơn cần in tay."""
    import logging

    from bvubphache_automation.userlog import USER_LOGGER

    code = "9912160004"
    with store._lock, store._conn:
        rows = store._conn.execute("SELECT * FROM lines WHERE ma_don = ?", (code,)).fetchall()
        for row in rows:
            _add_brand(store, dict(row))
    enter(store, SINGLE)
    caplog.set_level(logging.INFO, logger=USER_LOGGER)
    p = printer(store, Client(), Sink(fail=1))
    for _ in range(3):
        p.run_once()
    texts = [r.getMessage() for r in caplog.records if r.name == USER_LOGGER]
    assert texts
    codes = {o["ma_don"] for o in store.label_orders("2026-12-16")}
    assert not [t for t in texts for c in codes if c in t]


def test_label_filters():
    from bvubphache_automation.printing.label_view import (
        FILTER_ALL, FILTER_DA_PHA, FILTER_NO_PRINT, FILTER_PRINT, FILTER_YEU_CAU, matches_filter, will_print)

    assert will_print(None, True, False, True)  # sẽ tự in
    assert not will_print(None, True, False, False)  # khoa không bật in
    assert not will_print(None, False, False, True)  # cần in tay
    assert not will_print(None, True, True, True)  # bị chặn
    assert will_print({"state": ap.PRINTED}, True, False, True)
    assert will_print({"state": ap.UNSURE}, True, False, True)
    for state in (ap.WEB_PRINTED, ap.WEB_OTHER, ap.BLOCKED, ap.MANUAL, ap.FAILED):
        assert not will_print({"state": state}, True, False, True)
    assert matches_filter(FILTER_ALL, False, False)
    assert matches_filter(FILTER_YEU_CAU, False, True) and not matches_filter(FILTER_YEU_CAU, True, True)
    assert matches_filter(FILTER_DA_PHA, True, False) and not matches_filter(FILTER_DA_PHA, False, False)
    assert matches_filter(FILTER_PRINT, False, True) and not matches_filter(FILTER_PRINT, True, False)
    assert matches_filter(FILTER_NO_PRINT, True, False) and not matches_filter(FILTER_NO_PRINT, True, True)


MULTI = "9912160007"  # Anzatax + Gemcitabine + 3 chai Natri clorid trong file Đã pha giả


class LabelClient(Client):
    def __init__(self, labels=None, status=None, **kw):
        super().__init__(**kw)
        self.labels = labels
        self.status = status
        self.label_calls = 0

    def get_order_labels(self, ma_don):
        self.label_calls += 1
        if self.status:
            raise WorkerError("worker báo lỗi", self.status)
        return {"ok": True, "maDon": ma_don, "labels": self.labels}


WEB_OK = [
    {"actives": [{"maThuoc": "4.101"}], "vehicle": {"maThuoc": "4.103"}, "decisionMode": "score", "warnings": []},
    {"actives": [{"maThuoc": "4.102"}], "vehicle": {"maThuoc": "4.103"}, "decisionMode": "score", "warnings": []},
]


def test_multi_drug_with_vehicle_prints_web_labels_once(store):
    enter(store, [MULTI])
    c, sink = LabelClient(labels=WEB_OK), Sink()
    p = printer(store, c, sink)
    res = p.run_once()
    assert res.printed == 1 and len(sink.jobs) == 1 and len(sink.jobs[0]) == 2  # một đơn, hai nhãn, một lần in
    assert c.claims == [MULTI]
    sent = [i for items, _ in c.reports for i in items]
    assert sent == [dict(sent[0], maDon=MULTI, labelCount=2)]
    assert p.run_once().printed == 0 and len(sink.jobs) == 1  # lượt sau không in lại


def test_multi_drug_without_web_pairing_stays_manual(store):
    enter(store, [MULTI])
    for client in (LabelClient(status=404), LabelClient(labels=[dict(WEB_OK[0], decisionMode="ambiguous"), WEB_OK[1]]),
                   Client()):
        store.clear_label_job(MULTI)
        with store._lock, store._conn:
            store._conn.execute("DELETE FROM web_labels")
        sink = Sink()
        res = printer(store, client, sink).run_once()
        assert res.printed == 0 and not sink.jobs and res.manual == 1
        assert store.label_job(MULTI)["state"] == ap.MANUAL


def test_web_labels_not_asked_again_within_five_minutes(store):
    enter(store, [MULTI])
    c = LabelClient(status=404)
    p = printer(store, c, Sink())
    p.run_once()
    p.run_once()
    assert c.label_calls == 1


def test_multi_label_asks_web_again_after_hold_and_releases_if_changed(store):
    enter(store, [MULTI])

    class Changing(LabelClient):
        def get_order_labels(self, ma_don):
            self.label_calls += 1
            if self.label_calls == 1:
                return {"ok": True, "maDon": ma_don, "labels": WEB_OK}
            # Sau khi giữ đơn: web đổi ý, còn cảnh báo dung môi dư.
            return {"ok": True, "maDon": ma_don, "labels": [dict(x, warnings=["UnusedVehicle"]) for x in WEB_OK]}

    c, sink = Changing(), Sink()
    res = printer(store, c, sink).run_once()
    assert res.printed == 0 and not sink.jobs and res.manual == 1
    assert c.claims == [MULTI] and c.released and c.released[0][0] == MULTI  # đã nhả giữ
    assert c.label_calls == 2
    assert store.label_job(MULTI)["state"] == ap.MANUAL


def test_multi_label_print_uses_fresh_web_answer(store):
    enter(store, [MULTI])
    c, sink = LabelClient(labels=WEB_OK), Sink()
    printer(store, c, sink).run_once()
    assert c.label_calls == 2 and len(sink.jobs[0]) == 2  # một lần tra để xem, một lần ngay sau khi giữ đơn
    assert not c.released  # in xong: báo đã in (worker tự nhả)
