"""Tra đơn trên app web (bản 0.7.3): client, kho, nhãn. Chỉ dữ liệu giả."""

import json
import logging
from datetime import datetime, timedelta

import pytest

openpyxl = pytest.importorskip("openpyxl")

from bvubphache_automation.orders import view  # noqa: E402
from bvubphache_automation.orders.web_lookup import WebLookup  # noqa: E402
from bvubphache_automation.worker.client import LOOKUP_PATH, WorkerClient, WorkerError  # noqa: E402

from test_orders import DA_PHA, YEU_CAU, make, put  # noqa: E402


class Transport:
    def __init__(self, answer=None, status=200):
        self.calls = []
        self.answer = answer
        self.status = status

    def __call__(self, method, url, headers, body, timeout):
        sent = json.loads(body)
        self.calls.append((method, url, sent))
        if self.answer is not None:
            data = self.answer(sent["maDon"])
        else:
            data = {"ok": True, "found": {}, "missing": sent["maDon"]}
        return self.status, json.dumps(data).encode()


def test_client_lookup_batches_500_and_merges():
    def answer(codes):
        return {"ok": True, "found": {c: {"trangThai": "Đợi"} for c in codes if c.endswith("0")},
                "missing": [c for c in codes if not c.endswith("0")]}

    t = Transport(answer)
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=t)
    codes = [f"D{i:04d}" for i in range(1203)] + ["D0001", " ", ""]
    found, missing = client.lookup_orders(codes)
    assert [len(c[2]["maDon"]) for c in t.calls] == [500, 500, 203]
    assert all(c[0] == "POST" and c[1] == "https://w.example.dev" + LOOKUP_PATH for c in t.calls)
    assert len(found) + len(missing) == 1203
    assert found["D0010"]["trangThai"] == "Đợi"


def test_client_lookup_wrong_key():
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=Transport(lambda c: {"error": "x"}, status=401))
    with pytest.raises(WorkerError) as exc:
        client.lookup_orders(["A"])
    assert exc.value.status == 401


def _store_with_orders(tmp_path):
    store, ing = make(tmp_path)
    put(tmp_path / "exports", YEU_CAU, "YeuCau_20261216_083000.xlsx")
    put(tmp_path / "exports", DA_PHA, "DaPha_20261216_083000.xlsx")
    ing.scan()
    return store


def test_lookup_saves_status_and_shows_badges(tmp_path, caplog):
    store = _store_with_orders(tmp_path)
    codes = store.ma_don_recent(3)
    assert codes and all(codes)
    have = codes[0]

    def answer(sent):
        return {"ok": True, "found": {have: {"trangThai": "Chuẩn bị", "soThuoc": 2, "soLanInNhan": 1}},
                "missing": [c for c in sent if c != have]}

    t = Transport(answer)
    client = WorkerClient("https://bvub-staging.example.dev", "k" * 40, transport=t)
    now = datetime(2026, 12, 18, 14, 5)
    lookup = WebLookup(store, "bvub-staging.example.dev", minutes=5, days=3, now=lambda: now)
    with caplog.at_level(logging.DEBUG):
        res = lookup.run(client)
    assert (res.found, res.missing) == (1, len(codes) - 1)
    # log chỉ có số đếm, không có mã đơn hay key
    assert have not in caplog.text and "k" * 40 not in caplog.text

    orders = {o.ma_don: o for o in store.orders() if o.ma_don}
    yes, no = orders[have], next(o for m, o in orders.items() if m != have)
    assert yes.web_found is True and yes.web_trang_thai == "Chuẩn bị" and yes.web_so_lan_in == 1
    assert view.B_WEB_YES in view.order_badges(yes)
    assert no.web_found is False and view.B_WEB_NO in view.order_badges(no)
    assert view.web_text(yes) == ("có · Chuẩn bị · in nhãn 1 lần", "ok")
    assert view.web_text(no)[0] == "chưa có (tra lúc 14:05)"
    assert view.web_status_text(store.get_meta("web_checked_at"), store.get_meta("web_worker"), "") == \
        "Tra app web bản thử lúc 14:05"
    # đơn không có mã đơn thì không tra, nên không có nhãn
    for o in store.orders():
        if not o.ma_don:
            assert view.web_badge(o) is None


def test_lookup_waits_interval_unless_forced(tmp_path):
    store = _store_with_orders(tmp_path)
    t = Transport()
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=t)
    clock = [datetime(2026, 12, 18, 14, 0)]
    lookup = WebLookup(store, "w.example.dev", minutes=5, now=lambda: clock[0])
    lookup.run(client)
    n = len(t.calls)
    clock[0] += timedelta(minutes=2)
    assert lookup.run(client).skipped and len(t.calls) == n
    lookup.run(client, force=True)  # vừa gửi có đơn mới
    assert len(t.calls) == 2 * n
    clock[0] += timedelta(minutes=5)
    assert not lookup.run(client).skipped


def test_lookup_error_is_noted_not_raised(tmp_path):
    store = _store_with_orders(tmp_path)
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=Transport(lambda c: {"error": "x"}, status=500))
    now = datetime(2026, 12, 18, 14, 10)
    res = WebLookup(store, "w.example.dev", now=lambda: now).run(client)
    assert res.error
    assert view.web_status_text(store.get_meta("web_checked_at"), store.get_meta("web_worker"),
                                store.get_meta("web_error")) == "Không tra được app web lúc 14:10, app sẽ tra lại"
    assert all(o.web_found is None for o in store.orders())


def test_order_without_lookup_has_no_web_badge():
    from bvubphache_automation.orders.store import OrderSummary

    o = OrderSummary("A", "A", "", "", "", "", "", 1, 1, 0, 0, "", 0, False, 0, 0, "", "")
    assert view.web_badge(o) is None
    assert view.web_text(o) == ("chưa tra", "off")
    assert view.web_status_text("", "", "") == "Chưa tra app web (chỉ tra khi app gửi đơn thật)"


def test_check_worker_command_holds_and_releases(tmp_path, capsys):
    """--check-worker: đọc danh mục, tra đơn, giữ rồi nhả, không in gì (worker giả)."""
    import json as _json

    from bvubphache_automation.config import parse_config
    from bvubphache_automation.worker import check, client as wc

    calls = []

    def transport(method, url, headers, body, timeout):
        path = url.split("/integrations/automation")[1]
        calls.append(path)
        data = _json.loads(body) if body else None
        if path == "/drug-catalog":
            return 200, _json.dumps({"ok": True, "items": [
                {"id": 1, "maThuoc": ["9.1"], "hamLuongMg": 80, "nongDoMgMl": 10}]}).encode()
        if path == "/orders/lookup":
            return 200, _json.dumps({"ok": True, "found": {"TEST-1": {"trangThai": "Đợi", "soLanInNhan": 0}},
                                     "missing": []}).encode()
        if path == "/label-holds":
            return 200, _json.dumps({"ok": True, "allowed": True, "holdId": data["holdId"],
                                     "remainingSeconds": 119}).encode()
        if path == "/label-holds/release":
            return 200, b'{"ok": true, "allowed": false, "released": true}'
        if path == "/order-labels":
            return 200, _json.dumps({"ok": True, "maDon": data["maDon"], "labels": [
                {"actives": [{"maThuoc": "9.1"}], "vehicle": {"maThuoc": "9.9"}, "decisionMode": "score",
                 "warnings": []}]}).encode()
        return 404, b"{}"

    (tmp_path / "agent.key").write_text("k" * 40, encoding="utf-8")
    cfg = parse_config({"worker_import": {"mode": "send", "base_url": "https://w.example.dev",
                                          "agent_key_file": "agent.key"}})
    orig = wc.urllib_transport
    try:
        check.WorkerClient = lambda base, key, timeout=0: wc.WorkerClient(base, key, timeout=timeout,
                                                                          transport=transport)
        assert check.check_worker_cmd(cfg, tmp_path, "TEST-1", "MAY") == 0
    finally:
        check.WorkerClient = wc.WorkerClient
        wc.urllib_transport = orig
    out = capsys.readouterr().out
    assert calls == ["/drug-catalog", "/orders/lookup", "/label-holds", "/label-holds/release", "/order-labels"]
    assert "1 nhãn, 1 nhãn ghép chắc chắn" in out
    assert "1 mã có nồng độ" in out and "ĐƯỢC giữ" in out and "đã nhả" in out and "Không in nhãn nào" in out


def test_check_worker_output_never_crashes_on_cp1252_console(monkeypatch):
    """Console Windows cp1252 không in được "ụ": lệnh kiểm tra không được dừng vì lỗi in (lỗi bản 0.9.0.dev1)."""
    import io
    import sys

    from bvubphache_automation import main as m
    from bvubphache_automation.worker import check

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", console)
    check._out("1. Danh mục pha thuốc: 36 mã dược")  # trước khi đổi: không raise, in bản bỏ dấu
    m._console_utf8()  # sau khi đổi sang UTF-8: in đủ dấu
    check._out("2. Tra đơn TEST-DON-20: trạng thái Đợi")
    sys.stdout.flush()
    text = raw.getvalue()
    assert b"1. Danh m?c" in text and "Đợi".encode("utf-8") in text
