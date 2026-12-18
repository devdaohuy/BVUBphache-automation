"""Kiểm tra phần tự import lên worker. Chỉ dùng dữ liệu giả, không có dữ liệu bệnh nhân thật."""

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from bvubphache_automation.config import ConfigError, parse_config  # noqa: E402
from bvubphache_automation.features.worker_import import WorkerImport, newest_export  # noqa: E402
from bvubphache_automation.worker import ehos_rows  # noqa: E402
from bvubphache_automation.worker.client import WorkerClient, WorkerError, read_agent_key  # noqa: E402

VECTORS = Path(__file__).resolve().parents[1] / "docs" / "automation-import" / "vectors"
YEU_CAU = VECTORS / "yeu-cau-pha.xlsx"
DA_PHA = VECTORS / "da-pha.xlsx"


def write_export(path, source=YEU_CAU):
    """Chép file giả (vector) thành một file xuất trong thư mục exports."""
    shutil.copyfile(source, path)
    return path


def vector(slug):
    return json.loads((VECTORS / f"{slug}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- đọc Excel (so với trang web)


@pytest.mark.parametrize("slug,fmt", [("yeu-cau-pha", "YEU_CAU_PHA"), ("da-pha", "DA_PHA")])
def test_parse_matches_web_vectors(slug, fmt):
    expected = vector(slug)
    parsed = ehos_rows.parse_export(VECTORS / f"{slug}.xlsx", fmt)
    assert parsed.header_row == 12
    assert parsed.invalid_rows == expected["invalidRows"]
    assert parsed.duplicate_rows == expected["duplicateRows"]
    assert [json.loads(ehos_rows.fe_parser.json_compact(r)) for r in parsed.rows] == expected["rows"]
    body = ehos_rows.build_payload(parsed, expected["fileName"])
    assert body["meta"] == expected["requestBody"]["meta"]
    assert body["lots"] == expected["requestBody"]["lots"]


def test_fe_parser_is_a_copy_of_reference():
    """worker/fe_parser.py phải giữ nguyên phần code của docs/automation-import/reference_parser.py."""
    ref = (VECTORS.parent / "reference_parser.py").read_text(encoding="utf-8")
    mine = (Path(ehos_rows.fe_parser.__file__)).read_text(encoding="utf-8")
    ref_body = ref.split('"""', 2)[2].split("# ------------------------------------------------------------------ đối chiếu")[0]
    mine_body = mine.split('"""', 2)[2]
    assert mine_body.strip() == ref_body.strip()


def test_wrong_format_for_screen_is_refused():
    with pytest.raises(ehos_rows.ExcelReadError, match="DA_PHA"):
        ehos_rows.parse_export(DA_PHA, "YEU_CAU_PHA")


def test_summary_has_no_patient_values():
    summary = ehos_rows.parse_export(DA_PHA, "DA_PHA").summary()
    text = json.dumps(summary, ensure_ascii=False)
    assert "Giả" not in text and "9912160001" not in text
    assert summary["columns"]["MaDon"] == "Mã đơn thuốc"
    assert summary["duplicate_excel_rows"]


def test_header_not_on_row_12_is_refused(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["E6"] = "BÁO CÁO DANH SÁCH THUỐC ĐÃ THỰC HIỆN PHA"
    ws.append([])
    ws["B9"], ws["F9"], ws["R9"] = "STT", "Mã đơn thuốc", "Tên thuốc"
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ehos_rows.ExcelReadError, match="Dòng 12"):
        ehos_rows.parse_export(tmp_path / "x.xlsx", "DA_PHA")


def test_not_an_excel_file(tmp_path):
    (tmp_path / "x.xlsx").write_bytes(b"<html>bao cao</html>")
    with pytest.raises(ehos_rows.ExcelReadError):
        ehos_rows.parse_export(tmp_path / "x.xlsx", "YEU_CAU_PHA")


# ---------------------------------------------------------------- client


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        status, data = self.responses.pop(0)
        return status, json.dumps(data).encode("utf-8")


def test_client_sends_bearer_and_json():
    transport = FakeTransport([(202, {"ok": True, "job": {"id": "j1"}})])
    client = WorkerClient("https://w.example.dev/", "k" * 40, transport=transport)
    assert client.create_import_job({"meta": {}})["job"]["id"] == "j1"
    method, url, headers, body = transport.calls[0]
    assert method == "POST"
    assert url == "https://w.example.dev/integrations/automation/import-jobs"
    assert headers["Authorization"] == "Bearer " + "k" * 40
    assert body == {"meta": {}}


def test_client_errors():
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=FakeTransport([(401, {"error": "x"})]))
    with pytest.raises(WorkerError) as exc:
        client.get_import_job("j1")
    assert exc.value.status == 401
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=FakeTransport([(200, {"ok": False, "error": "hỏng"})]))
    with pytest.raises(WorkerError, match="hỏng"):
        client.get_import_job("j1")


def test_read_agent_key(tmp_path, monkeypatch):
    monkeypatch.delenv("BVUB_AGENT_KEY", raising=False)
    assert read_agent_key(tmp_path / "none.txt") == ""
    (tmp_path / "key.txt").write_text("  abc123  \n", encoding="utf-8")
    assert read_agent_key(tmp_path / "key.txt") == "abc123"
    monkeypatch.setenv("BVUB_AGENT_KEY", "fromenv")
    assert read_agent_key(tmp_path / "key.txt") == "fromenv"


# ---------------------------------------------------------------- cấu hình


def test_config_defaults_and_validation():
    cfg = parse_config({}).worker_import
    assert cfg.enabled is False and cfg.mode == "dry_run"
    assert dict(cfg.formats) == {"yeu_cau": "YEU_CAU_PHA", "da_pha": "DA_PHA"}
    with pytest.raises(ConfigError):
        parse_config({"worker_import": {"mode": "gui"}})
    with pytest.raises(ConfigError):
        parse_config({"worker_import": {"base_url": "http://khong-an-toan"}})
    with pytest.raises(ConfigError):
        parse_config({"worker_import": {"formats": {"yeu_cau": "KHAC"}}})


# ---------------------------------------------------------------- chức năng


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 16, 9, 0, 0)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


class FakeClient:
    def __init__(self, statuses=("done",), duplicate=None):
        self.statuses = list(statuses)
        self.duplicate = duplicate
        self.created = []
        self.polled = 0
        self.alerts = []

    def send_alert(self, alert):
        self.alerts.append(alert)
        return {"ok": True}

    def create_import_job(self, payload):
        self.created.append(payload)
        return {"ok": True, "duplicate": self.duplicate, "job": {"id": f"job{len(self.created)}", "status": "queued"}}

    def get_import_job(self, job_id):
        self.polled += 1
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        job = {"id": job_id, "status": status, "processedRows": 1}
        if status == "done":
            job["summary"] = {"total": 3, "created": 2, "updated": 0, "unchanged": 1, "error": 0}
        if status == "failed":
            job["errorText"] = "lỗi giả"
        return {"ok": True, "job": job, "newMaDon": ["1000000001"] if status == "done" else []}


def make(tmp_path, client=None, mode="send", spec_verified=True, on_khoa=None, **extra):
    data = {
        "ehos_export": {
            "targets": [
                {"key": "yeu_cau", "name": "Yêu cầu", "file_prefix": "YeuCau", "steps": []},
                {"key": "da_pha", "name": "Đã pha", "file_prefix": "DaPha", "steps": []},
            ]
        },
        # File mẫu (vector của trang web) cố ý có 1 dòng trùng; các test cũ tắt chặn số lượng.
        "worker_import": {"enabled": True, "mode": mode, "base_url": "https://w.example.dev",
                          "block_quantity_issues": False, **extra},
    }
    cfg = parse_config(data)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "agent_key.txt").write_text("k" * 40, encoding="utf-8")
    export_dir = tmp_path / "exports"
    export_dir.mkdir(exist_ok=True)
    feat = WorkerImport(
        cfg.worker_import,
        cfg.ehos_export,
        export_dir,
        tmp_path / "data",
        tmp_path,
        client_factory=(lambda: client) if client else None,
        now=Clock(),
        sleep=lambda s: None,
        spec_verified=spec_verified,
        on_khoa=on_khoa,
    )
    return feat, export_dir


def test_dry_run_reads_but_does_not_send(tmp_path):
    client = FakeClient()
    feat, exports = make(tmp_path, client, mode="dry_run")
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.ok
    assert result.message.startswith("Chạy thử.")
    assert "đọc được 66 dòng" in result.message
    assert client.created == []
    assert (exports / "YeuCau_20261216_090000.xlsx").exists()
    assert "đã xử lý" in feat.run().message


def test_send_refused_until_spec_verified(tmp_path):
    feat, exports = make(tmp_path, FakeClient(), spec_verified=False)
    result = feat.run()
    assert result.not_configured and not result.ok


def test_send_requires_agent_key(tmp_path, monkeypatch):
    monkeypatch.delenv("BVUB_AGENT_KEY", raising=False)
    feat, exports = make(tmp_path, FakeClient())
    (tmp_path / "data" / "agent_key.txt").unlink()
    assert feat.run().not_configured


def test_send_uploads_records_history_and_moves_file(tmp_path):
    client = FakeClient(statuses=("running", "done"))
    feat, exports = make(tmp_path, client)
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    write_export(exports / "DaPha_20261216_090000.xlsx", DA_PHA)
    result = feat.run()
    assert result.ok, result.message
    assert "mới 2, cập nhật 0, trùng 1, lỗi 0" in result.message
    assert [p["meta"]["format"] for p in client.created] == ["YEU_CAU_PHA", "DA_PHA"]
    assert not list(exports.glob("*.xlsx"))
    assert len(list((exports / "da-gui").glob("*/*.xlsx"))) == 2
    history = [json.loads(line) for line in (tmp_path / "data" / "import-history.jsonl").read_text("utf-8").splitlines()]
    assert [h["status"] for h in history] == ["xong", "xong"]
    assert history[0]["new_ma_don"] == ["1000000001"]
    assert "Nguyen" not in json.dumps(history, ensure_ascii=False)
    # Lần sau không có file mới thì không gửi gì.
    feat.run()
    assert len(client.created) == 2


def test_slow_job_is_resumed_next_run(tmp_path):
    client = FakeClient(statuses=("running",))
    feat, exports = make(tmp_path, client, poll_timeout_seconds=2, formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    first = feat.run()
    assert first.ok and "đang xử lý" in first.message
    assert (exports / "YeuCau_20261216_090000.xlsx").exists()
    client.statuses = ["done"]
    second = feat.run()
    assert "mới 2" in second.message
    assert len(client.created) == 1  # không gửi lại file đang chờ
    assert not (exports / "YeuCau_20261216_090000.xlsx").exists()


def test_failed_job_is_retried(tmp_path):
    client = FakeClient(statuses=("failed",))
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert "worker báo lỗi (lỗi giả)" in feat.run().message
    client.statuses = ["done"]
    assert "mới 2" in feat.run().message
    assert len(client.created) == 2


def test_duplicate_file_is_not_resent(tmp_path):
    client = FakeClient(duplicate="done")
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert "đã import file này rồi" in feat.run().message
    assert client.polled == 0


def test_worker_error_is_reported(tmp_path):
    class Broken(FakeClient):
        def create_import_job(self, payload):
            raise WorkerError("worker từ chối agent key", 401)

    feat, exports = make(tmp_path, Broken(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert not result.ok and "agent key" in result.message


def test_newest_export_ignores_subfolders(tmp_path):
    feat, exports = make(tmp_path, FakeClient())
    (exports / "da-gui").mkdir()
    write_export(exports / "da-gui" / "YeuCau_20261216_100000.xlsx")
    assert newest_export(exports, feat.export_cfg.targets[0]) is None



def test_read_agent_key_tolerates_copied_line(tmp_path, monkeypatch):
    from bvubphache_automation.worker.client import read_agent_key

    monkeypatch.delenv("BVUB_AGENT_KEY", raising=False)
    f = tmp_path / "agent_key.txt"
    for content in ("abc123\n", "﻿abc123\r\n", 'EHOSPITAL_AGENT_KEY="abc123"\n', "  'abc123'  ", "\n# key\nabc123\n"):
        f.write_text(content, encoding="utf-8")
        assert read_agent_key(f) == "abc123"
    f.write_text("ABC123==\n", encoding="utf-8")
    assert read_agent_key(f) == "ABC123=="
    f.write_text("", encoding="utf-8")
    assert read_agent_key(f) == ""


def _events(tmp_path):
    f = tmp_path / "data" / "worker-upload-log.jsonl"
    return [json.loads(line) for line in f.read_text("utf-8").splitlines()] if f.exists() else []


def test_upload_events_logged_without_key_or_patient_data(tmp_path, caplog):
    client = FakeClient(statuses=("running", "done"))
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    with caplog.at_level("DEBUG"):
        assert feat.run().ok
    events = _events(tmp_path)
    # File mẫu có 1 dòng trùng: có sự kiện kiểm tra số lượng (chỉ số đếm), các test này tắt chặn.
    assert [e["su_kien"] for e in events] == ["doc_file", "kiem_tra_so_luong", "gui", "worker_nhan", "xong", "ket_qua_luot"]
    assert events[1]["dem"] == {"dong_giong_het": 1}
    events.pop(1)
    assert all(e.get("target") == "yeu_cau" for e in events[:4])
    assert events[0]["dong"] == 66 and events[0]["dong_tieu_de"] == 12
    assert events[1]["lo"] >= 1
    assert events[2]["job_id"] == "job1"
    done = events[3]
    assert done["ket_qua"] == {"total": 3, "created": 2, "updated": 0, "unchanged": 1, "error": 0}
    assert done["don_moi"] == 1
    everything = json.dumps(events, ensure_ascii=False) + caplog.text
    assert "k" * 40 not in everything
    assert "Bệnh Nhân" not in everything and "1000000001" not in everything
    # Lượt sau không có file mới: không ghi thêm sự kiện.
    feat.run()
    assert len(_events(tmp_path)) == 6


def test_upload_error_event(tmp_path):
    class Broken(FakeClient):
        last_call = {"method": "POST", "path": "/integrations/automation/import-jobs", "seconds": 0.3}

        def create_import_job(self, payload):
            raise WorkerError("worker báo lỗi 503: import đang tắt", 503)

    feat, exports = make(tmp_path, Broken(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert not feat.run().ok
    err = [e for e in _events(tmp_path) if e["su_kien"] == "loi_goi_worker"][0]
    assert err["muc"] == "loi" and err["http"] == 503 and "import đang tắt" in err["ly_do"]
    assert err["file"] == "YeuCau_20261216_090000.xlsx"


def test_not_configured_event(tmp_path, monkeypatch):
    monkeypatch.delenv("BVUB_AGENT_KEY", raising=False)
    feat, exports = make(tmp_path, FakeClient())
    (tmp_path / "data" / "agent_key.txt").unlink()
    feat.run()
    assert _events(tmp_path)[0]["su_kien"] == "chua_cau_hinh"


def test_client_logs_call_without_key(caplog):
    transport = FakeTransport([(202, {"ok": True, "job": {"id": "j1"}}), (500, {"error": "hỏng"})])
    client = WorkerClient("https://w.example.dev", "k" * 40, transport=transport)
    with caplog.at_level("INFO"):
        client.create_import_job({"meta": {}})
        assert client.last_call["status"] == 202 and client.last_call["sent_bytes"] > 0
        with pytest.raises(WorkerError):
            client.get_import_job("j1")
    assert "-> 202" in caplog.text and "-> 500" in caplog.text and "hỏng" in caplog.text
    assert "k" * 40 not in caplog.text and "k" * 40 not in repr(client)


def test_khoa_names_are_passed_to_settings(tmp_path):
    from bvubphache_automation.settings import SettingsStore

    store = SettingsStore(tmp_path / "data" / "settings.json")
    feat, exports = make(tmp_path, FakeClient(), mode="dry_run", on_khoa=store.record_khoa)
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    feat.run()
    names = [k.name for k in store.khoa_list()]
    assert names == ["Khoa Hóa trị A (giả)", "Khoa Hóa trị B (giả)"]
    assert sum(k.seen_count for k in store.khoa_list()) == 66
    assert not store.auto_print_khoa()


def test_plain_summaries_for_pharmacists(tmp_path):
    client = FakeClient()
    feat, exports = make(tmp_path, client, mode="dry_run", formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.summary.startswith("chạy thử, chưa gửi.") and "đọc được 66 dòng" in result.summary
    assert feat.run().quiet  # không có file mới thì không ghi nhật ký DS

    (tmp_path / "b").mkdir()
    feat, exports = make(tmp_path / "b", FakeClient(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    sent = feat.run()
    assert sent.summary == "Yêu cầu có 1 đơn mới", sent.summary
    # gửi lên bản thử thì nói rõ
    (tmp_path / "c").mkdir()
    feat, exports = make(tmp_path / "c", FakeClient(), formats={"yeu_cau": "YEU_CAU_PHA"},
                         base_url="https://bvub-staging.example.dev")
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert feat.run().summary == "Yêu cầu có 1 đơn mới (gửi lên app web bản thử)"


def test_failed_step_is_named(tmp_path):
    class Broken(FakeClient):
        def create_import_job(self, payload):
            raise WorkerError("không kết nối được worker (timed out)", None)

    feat, exports = make(tmp_path, Broken(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert not result.ok and result.failed_step.endswith("gửi file lên app web")


def test_scan_khoa_reads_newest_files(tmp_path):
    from bvubphache_automation.khoa_scan import scan_khoa

    data = {
        "ehos_export": {"targets": [{"key": "yeu_cau", "name": "Yêu cầu", "file_prefix": "YeuCau", "steps": []},
                                    {"key": "da_pha", "name": "Đã pha", "file_prefix": "DaPha", "steps": []}]},
        "worker_import": {"enabled": True},
    }
    cfg = parse_config(data)
    names, errors = scan_khoa(tmp_path, cfg.ehos_export, cfg.worker_import)
    assert names == []
    (tmp_path / "da-gui" / "2026-12-16").mkdir(parents=True)
    write_export(tmp_path / "da-gui" / "2026-12-16" / "YeuCau_20261216_090000.xlsx")
    write_export(tmp_path / "DaPha_20261216_090000.xlsx", DA_PHA)
    names, errors = scan_khoa(tmp_path, cfg.ehos_export, cfg.worker_import)
    assert errors == []
    assert "Khoa Hóa trị A (giả)" in names


def _age(path, seconds_ago):
    import os
    import time

    t = time.time() - seconds_ago
    os.utime(path, (t, t))


def test_older_exports_are_not_sent_after_newest(tmp_path):
    """Lỗi thấy trên Q9BH1 (0.6): gửi file mới nhất xong, lần sau app gửi tiếp bản xuất cũ hơn."""
    client = FakeClient()
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    old = exports / "YeuCau_20261216_080000.xlsx"
    new = exports / "YeuCau_20261216_110925.xlsx"
    write_export(old)
    write_export(new)
    _age(old, 3600)
    _age(new, 60)
    assert "mới 2" in feat.run().message
    assert not new.exists() and old.exists()
    second = feat.run()
    assert "cũ hơn file đã gửi" in second.message
    assert len(client.created) == 1
    # File xuất sau đó (mới hơn) không bị chặn vì "cũ"; cùng nội dung thì app biết đã gửi rồi.
    write_export(exports / "YeuCau_20261216_120000.xlsx")
    assert "đã xử lý" in feat.run().message


def test_upgraded_machine_uses_sent_folder_time(tmp_path):
    """Máy lên từ bản cũ (chưa nhớ giờ file đã gửi): lấy giờ file mới nhất trong exports/da-gui."""
    client = FakeClient()
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    sent = exports / "da-gui" / "2026-12-18"
    sent.mkdir(parents=True)
    write_export(sent / "YeuCau_20261216_110925.xlsx")
    _age(sent / "YeuCau_20261216_110925.xlsx", 600)
    old = exports / "YeuCau_20261216_080000.xlsx"
    write_export(old)
    _age(old, 3600)
    assert "cũ hơn file đã gửi" in feat.run().message
    assert client.created == []


def test_dry_run_does_not_block_real_send(tmp_path):
    """Lỗi thấy trên Q9BH1: file đã đọc thử bị coi là "đã xử lý" nên khi chuyển sang gửi thật thì không gửi."""
    feat, exports = make(tmp_path, FakeClient(), mode="dry_run", formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert feat.run().message.startswith("Chạy thử.")
    client = FakeClient()
    sender, _ = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    assert "mới 2" in sender.run().message
    assert len(client.created) == 1


def test_quantity_issues_block_the_file(tmp_path, caplog):
    """File có hai dòng thuốc giống hệt nhau trong cùng đơn: không gửi, ghi lý do, nhờ worker báo Telegram."""
    client = FakeClient()
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"}, block_quantity_issues=True)
    path = write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert not result.ok
    assert "không gửi file vì số lượng" in result.message
    assert "kiểm tra số lượng" in result.failed_step
    assert "lặp dòng thuốc" in result.summary
    assert client.created == []
    assert path.exists()  # file để nguyên trong exports
    assert len(client.alerts) == 1 and client.alerts[0]["kind"] == "file_blocked"
    # Telegram và nhật ký chỉ có số đếm, không có mã đơn / tên bệnh nhân
    alert_text = json.dumps(client.alerts, ensure_ascii=False)
    assert "1 đơn có 1 chỗ hai dòng thuốc giống hệt nhau" in alert_text
    assert "9912" not in alert_text and "Nguyen" not in alert_text
    events = (tmp_path / "data" / "worker-upload-log.jsonl").read_text("utf-8")
    assert "kiem_tra_so_luong" in events and "9912" not in events
    # Lượt sau cùng file: không báo lại mỗi phút
    again = feat.run()
    assert again.ok and "đã báo" in again.message
    assert len(client.alerts) == 1 and client.created == []


def test_quantity_issues_warn_in_dry_run(tmp_path):
    feat, exports = make(tmp_path, FakeClient(), mode="dry_run", formats={"yeu_cau": "YEU_CAU_PHA"},
                         block_quantity_issues=True)
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.ok and "1 đơn có 1 chỗ hai dòng thuốc giống hệt nhau" in result.message


def test_alert_failure_does_not_crash(tmp_path):
    class NoAlerts(FakeClient):
        def send_alert(self, alert):
            raise WorkerError("HTTP 404", 404)

    feat, exports = make(tmp_path, NoAlerts(), formats={"yeu_cau": "YEU_CAU_PHA"}, block_quantity_issues=True)
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert not result.ok and "không gửi file vì số lượng" in result.message
    assert "bao_telegram_loi" in (tmp_path / "data" / "worker-upload-log.jsonl").read_text("utf-8")


def test_worker_warnings_are_shown(tmp_path):
    class Warns(FakeClient):
        def get_import_job(self, job_id):
            resp = super().get_import_job(job_id)
            resp["result"] = {"warnings": [
                {"code": "dsDaSuaTay", "message": "Đơn 1000000001 thuốc 4.101: giữ số DS sửa"},
                {"code": "la", "message": "x"},
            ]}
            return resp

    feat, exports = make(tmp_path, Warns(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.ok
    assert result.summary == ("Yêu cầu có 1 đơn mới; app web lưu ý: 1 thuốc dược sĩ đã sửa số lượng trên web, "
                              "app web giữ số đã sửa, 1 lưu ý khác của app web"), result.summary
    assert "1000000001" not in result.summary and "Kỹ thuật" not in result.summary
    ev = [e for e in _events(tmp_path) if e["su_kien"] == "worker_canh_bao"][0]
    assert ev["ma"] == {"dsDaSuaTay": 1, "la": 1} and "message" not in json.dumps(ev)


def _reexport(src, dst, stamp):
    """Giả lần eHospital xuất lại cùng dữ liệu: chỉ phần đầu báo cáo (giờ in) đổi."""
    wb = openpyxl.load_workbook(src)
    ws = wb.worksheets[0]
    ws.cell(row=2, column=8).value = f"Ngày in: {stamp}"
    wb.save(dst)
    return dst


def test_same_rows_reexported_are_not_resent(tmp_path):
    """Lỗi thấy trên Q9BH1 (0.7.0): file Đã pha xuất lại mỗi 5 phút, dữ liệu y hệt, app vẫn gửi lại."""
    client = FakeClient()
    feat, exports = make(tmp_path, client, formats={"da_pha": "DA_PHA"})
    first = _reexport(DA_PHA, exports / "DaPha_20261218_120948.xlsx", "18/12/2026 12:09")
    _age(first, 600)
    assert "mới 2" in feat.run().message
    second = _reexport(DA_PHA, exports / "DaPha_20261218_121348.xlsx", "18/12/2026 12:13")
    _age(second, 60)
    result = feat.run()
    assert "giống dữ liệu đã gửi" in result.message
    assert len(client.created) == 1
    assert not second.exists()  # chuyển vào da-gui như file đã gửi
    assert len(list((exports / "da-gui").glob("*/*.xlsx"))) == 2
    assert any(e["su_kien"] == "khong_doi" for e in _events(tmp_path))
    # Có dòng mới thì gửi bình thường.
    wb = openpyxl.load_workbook(DA_PHA)
    ws = wb.worksheets[0]
    ws.cell(row=13, column=6).value = "9912169999"
    third = exports / "DaPha_20261218_121848.xlsx"
    wb.save(third)
    feat.run()
    assert len(client.created) == 2


class FakeOrderStore:
    def __init__(self):
        self.saved = []
        self.errors = []

    def ma_don_recent(self, days):
        return ["1000000001", "1000000002"]

    def save_web_status(self, found, missing, worker, now=None):
        self.saved.append((dict(found), list(missing), worker))
        return len(found), len(missing)

    def note_web_error(self, text, now=None):
        self.errors.append(text)


class LookupClient(FakeClient):
    def __init__(self, *a, fail=False, **k):
        super().__init__(*a, **k)
        self.lookups = 0
        self.fail = fail

    def lookup_orders(self, codes):
        self.lookups += 1
        if self.fail:
            raise WorkerError("worker báo lỗi 500: x", 500)
        return {codes[0]: {"trangThai": "Đợi"}}, codes[1:]


def test_send_then_looks_up_orders_on_web(tmp_path):
    client = LookupClient()
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    store = FakeOrderStore()
    feat._order_store = store
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert feat.run().ok
    assert client.lookups == 1 and store.saved[0][2] == "w.example.dev"
    feat.run()  # chưa tới 5 phút, không có đơn mới: không tra lại
    assert client.lookups == 1


def test_lookup_failure_does_not_fail_send(tmp_path):
    client = LookupClient(fail=True)
    feat, exports = make(tmp_path, client, formats={"yeu_cau": "YEU_CAU_PHA"})
    store = FakeOrderStore()
    feat._order_store = store
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    assert feat.run().ok
    assert store.errors and not store.saved


def test_dry_run_and_lookup_off_do_not_look_up(tmp_path):
    client = LookupClient()
    feat, exports = make(tmp_path, client, mode="dry_run")
    feat._order_store = FakeOrderStore()
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    feat.run()
    (tmp_path / "b").mkdir()
    feat2, exports2 = make(tmp_path / "b", client, lookup_web=False, formats={"yeu_cau": "YEU_CAU_PHA"})
    feat2._order_store = FakeOrderStore()
    write_export(exports2 / "YeuCau_20261216_090000.xlsx")
    feat2.run()
    assert client.lookups == 0


def test_nothing_new_is_quiet_for_pharmacists(tmp_path):
    class NoNew(FakeClient):
        def get_import_job(self, job_id):
            resp = super().get_import_job(job_id)
            resp["job"]["summary"] = {"total": 3, "created": 0, "updated": 0, "unchanged": 3, "error": 0}
            resp["newMaDon"] = []
            return resp

    feat, exports = make(tmp_path, NoNew(), formats={"yeu_cau": "YEU_CAU_PHA"})
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.ok and result.quiet, result.summary


def test_status_window_shows_only_pharmacist_lines(tmp_path):
    """Cửa sổ trạng thái nhỏ không còn dòng kỹ thuật ([gui-worker] JSON, job, HTTP)."""
    import logging

    from bvubphache_automation.logs import make_activity_handler
    from bvubphache_automation.userlog import OK, user_event

    handler = make_activity_handler()
    root = logging.getLogger()
    root.addHandler(handler)
    old = root.level
    root.setLevel(logging.DEBUG)
    try:
        feat, exports = make(tmp_path, FakeClient(), formats={"yeu_cau": "YEU_CAU_PHA"})
        write_export(exports / "YeuCau_20261216_090000.xlsx")
        feat.run()
        user_event(OK, "Gửi đơn lên app BVUBphache: Yêu cầu có 1 đơn mới")
    finally:
        root.removeHandler(handler)
        root.setLevel(old)
    texts = [e.text for e in handler.since(0)]
    assert "Đang đọc file Yêu cầu" in texts and "Đang gửi file Yêu cầu lên app web" in texts
    assert texts[-1] == "Gửi đơn lên app BVUBphache: Yêu cầu có 1 đơn mới"
    joined = "\n".join(texts)
    for dev in ("[gui-worker]", "job", "worker", "{", "[nhat-ky]", "http"):
        assert dev not in joined, dev
