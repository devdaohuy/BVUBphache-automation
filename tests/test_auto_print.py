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


class Sink:
    def __init__(self, fail=0):
        self.fail = fail
        self.jobs = []

    def print_labels(self, labels):
        if self.fail:
            self.fail -= 1
            raise RuntimeError("Máy in hết giấy")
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
    return s


def enter(store, codes, stt="7", dv=True):
    for i, c in enumerate(codes):
        store.set_label_input(c, f"{stt}{i}", dv, now=NOW)


def printer(store, client, sink=None, cfg=None, settings=None):
    return ap.AutoPrinter(store, settings or Settings(), cfg or lp(), lambda: client, sink=sink or Sink(),
                          now=lambda: NOW, worker_host="w.example.dev")


def test_waits_for_stt_and_dich_vu(store):
    c, sink = Client(), Sink()
    res = printer(store, c, sink).run_once()
    assert res.printed == 0 and res.waiting_input > 0 and not sink.jobs and not c.lookups


def test_prints_unprinted_skips_web_printed_and_reports(store):
    enter(store, SINGLE)
    c, sink = Client(printed={"9912160005"}, missing={"9912160010"}), Sink()
    p = printer(store, c, sink)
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
    assert job["attempts"] == 3 and not sink.jobs  # không thử nữa đến khi DS bấm In lại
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
    res = printer(store, c, sink, cfg=lp(enabled=False)).run_once()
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
    assert label_status(None, "", None, True, True, True, True)[0] == "Chờ nhập STT và dịch vụ / BHYT"
    assert "máy in đang tắt" in label_status(None, "3", True, True, True, True, False)[0]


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
    c = parse_config({"label_printer": {"require_stt": False, "poll_seconds": 5, "agent_name": "X" * 60}})
    assert c.label_printer.require_stt is False and c.label_printer.require_dich_vu is True
    assert c.label_printer.poll_seconds == 5
    with pytest.raises(ConfigError):
        parse_config({"label_printer": {"poll_seconds": 1}})
    assert len(c.label_printer.agent_name) <= 40
