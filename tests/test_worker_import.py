"""Kiểm tra phần tự import lên worker. Chỉ dùng dữ liệu giả, không có dữ liệu bệnh nhân thật."""

import json
from datetime import datetime, timedelta

import pytest

openpyxl = pytest.importorskip("openpyxl")

from bvubphache_automation.config import ConfigError, parse_config  # noqa: E402
from bvubphache_automation.features.worker_import import WorkerImport, newest_export  # noqa: E402
from bvubphache_automation.worker import ehos_rows  # noqa: E402
from bvubphache_automation.worker.client import WorkerClient, WorkerError, read_agent_key  # noqa: E402

HEADER = ["STT", "Mã đơn", "Mã BN", "Họ tên", "Khoa", "Ngày y lệnh", "Tên thuốc", "Liều dùng", "Đơn vị", "Số lô"]
FAKE_ROWS = [
    [1, "1000000001", "BN0001", "Nguyen Van Gia", "Khoa A", "16/12/2026", "Thuoc Gia A 10mg", 1, "Chai", "LOT0001"],
    [2, "1000000001", "BN0001", "Nguyen Van Gia", "Khoa A", "16/12/2026", "Thuốc Giả  B", 0.5, "Lọ", "LOT0002"],
    [3, "1000000002", "BN0002", "Tran Thi Mau", "Khoa B", "16/12/2026", "Thuoc Gia C", "2", "Ống", "LOT0003"],
    [4, None, "BN0003", "Thieu Ma Don", "Khoa B", "16/12/2026", "Thuoc Gia D", 1, "Ống", "LOT0004"],
]


def write_export(path, rows=FAKE_ROWS, title_rows=2):
    wb = openpyxl.Workbook()
    ws = wb.active
    for i in range(title_rows):
        ws.append([f"Tiêu đề báo cáo giả {i}"])
    ws.append(HEADER)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


# ---------------------------------------------------------------- đọc Excel


def test_parse_export_maps_columns_and_skips_incomplete(tmp_path):
    parsed = ehos_rows.parse_export(write_export(tmp_path / "YeuCau_1.xlsx"), "YEU_CAU_PHA")
    assert parsed.header_row == 3
    assert len(parsed.rows) == 3
    assert parsed.skipped_rows == 1
    assert parsed.missing_required == []
    first = parsed.rows[0]
    assert first["MaDon"] == "1000000001"
    assert first["LieuDung"] == 1
    assert first["NgayYLenh"] == "16/12/2026"
    assert first["rowKey"] == "YEU_CAU_PHA|1000000001|THUOC GIA A 10MG|1|CHAI|2026-12-16"
    assert parsed.rows[1]["rowKey"].split("|")[2:5] == ["THUỐC GIẢ B", "0.5", "LỌ"]
    assert parsed.rows[2]["LieuDung"] == 2
    assert len(parsed.content_hash) == 64


# Cấu trúc giống báo cáo PHA00B01902 (Đã pha): 8 dòng đầu trang, tiêu đề ở dòng 9, ô trộn để lại cột trống.
HEADER_1902 = [
    None, "STT", "Ngày y lệnh", None, None, "Mã đơn thuốc", "Bác sĩ kê đơn", "Khoa", "Tên bệnh nhân", None, None,
    "Mã bệnh nhân", "Năm sinh", None, "Giới tính", "Đối tương BHYT", "Mã dược", "Tên thuốc", None,
    "Tên hoạt chất - hàm lượng", None, "Đơn vị tính", "Số lô", "Hạn dùng", "Số lượng xuất", "Người duyệt đơn",
    None, "Ngày pha thuốc",
]


def fake_1902_row(stt, ma_don, so_lo):
    return [
        None, stt, "2026-12-11 09:00:00", None, None, ma_don, "Bac Si Gia", "KHOA GIA", "BENH NHAN GIA", None, None,
        "990000001", "1970", None, "NAM", "Bảo hiểm giả", "99.00001", "Hoat chat gia (Thuoc Gia 80mg/4ml) ", None,
        "Hoat chat gia - 80mg/4ml", None, "Lọ", so_lo, "2028-09-30", 1, "Duoc Si Gia", None, "2026-12-14",
    ]


def test_parse_1902_layout(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    for i in range(8):
        ws.append([None] * 3 + [f"Đầu trang giả {i}"] if i % 2 else [])
    ws.append(HEADER_1902)
    ws.append(fake_1902_row(1, "9900000001", "LOTA1"))
    ws.append(fake_1902_row(2, "9900000002", "LOTA2"))
    wb.save(tmp_path / "DaPha_1.xlsx")
    parsed = ehos_rows.parse_export(tmp_path / "DaPha_1.xlsx", "DA_PHA")
    assert parsed.header_row == 9
    assert parsed.missing_required == []
    assert parsed.columns["MaDon"] == "Mã đơn thuốc"
    assert parsed.columns["LieuDung"] == "Số lượng xuất"
    assert parsed.columns["HoatChat"] == "Tên hoạt chất - hàm lượng"
    assert parsed.columns["NgayPha"] == "Ngày pha thuốc"
    assert parsed.columns["DoiTuongBHYT"] == "Đối tương BHYT"
    assert len(parsed.rows) == 2
    # Đã pha: khóa dùng ngày pha và số lô.
    assert parsed.rows[0]["rowKey"].endswith("|1|LỌ|2026-12-14|LOTA1")


def test_summary_has_no_patient_values(tmp_path):
    summary = ehos_rows.parse_export(write_export(tmp_path / "YeuCau_1.xlsx"), "YEU_CAU_PHA").summary()
    text = json.dumps(summary, ensure_ascii=False)
    assert "Nguyen Van Gia" not in text and "BN0001" not in text
    assert summary["columns"]["MaDon"] == "Mã đơn"
    assert summary["unmapped_headers"] == ["STT"]


def test_missing_header_raises(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(["không", "phải", "báo cáo"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ehos_rows.ExcelReadError):
        ehos_rows.parse_export(tmp_path / "x.xlsx", "YEU_CAU_PHA")


def test_not_an_excel_file(tmp_path):
    (tmp_path / "x.xlsx").write_bytes(b"<html>bao cao</html>")
    with pytest.raises(ehos_rows.ExcelReadError):
        ehos_rows.parse_export(tmp_path / "x.xlsx", "YEU_CAU_PHA")


def test_split_lots_and_payload(tmp_path):
    parsed = ehos_rows.parse_export(write_export(tmp_path / "YeuCau_1.xlsx"), "YEU_CAU_PHA")
    payload = ehos_rows.build_payload(parsed, lot_rows=2)
    assert payload["meta"] == {
        "format": "YEU_CAU_PHA",
        "contentHash": parsed.content_hash,
        "totalRows": 3,
        "fileName": "YeuCau_1.xlsx",
    }
    assert [len(json.loads(lot)) for lot in payload["lots"]] == [2, 1]


def test_js_number():
    assert ehos_rows.js_number(1.0) == "1"
    assert ehos_rows.js_number(0.5) == "0.5"
    assert ehos_rows.js_number(12) == "12"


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


def make(tmp_path, client=None, mode="send", spec_verified=True, **extra):
    data = {
        "ehos_export": {
            "targets": [
                {"key": "yeu_cau", "name": "Yêu cầu", "file_prefix": "YeuCau", "steps": []},
                {"key": "da_pha", "name": "Đã pha", "file_prefix": "DaPha", "steps": []},
            ]
        },
        "worker_import": {"enabled": True, "mode": mode, "base_url": "https://w.example.dev", **extra},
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
    )
    return feat, export_dir


def test_dry_run_reads_but_does_not_send(tmp_path):
    client = FakeClient()
    feat, exports = make(tmp_path, client, mode="dry_run")
    write_export(exports / "YeuCau_20261216_090000.xlsx")
    result = feat.run()
    assert result.ok
    assert result.message.startswith("Chạy thử.")
    assert "đọc được 3 dòng" in result.message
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
    write_export(exports / "DaPha_20261216_090000.xlsx")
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


# Cấu trúc giống báo cáo PHA00B01903 (Yêu cầu pha): ngày pha, số lô, hạn dùng để trống; số lượng có số lẻ.
HEADER_1903 = [
    None, "STT", "Ngày y lệnh", None, None, None, "Ngày pha thuốc", "Mã đơn thuốc", "Bác sĩ kê đơn", "Khoa", None, None,
    "Tên bệnh nhân", None, "Mã bệnh nhân", "Năm sinh", "Giới tính", "Đối tương BHYT", None, "Mã dược", None,
    "Tên thuốc", "Tên hoạt chất - hàm lượng", "Đơn vị tính", "Số lô", None, "Hạn dùng", None, None, "Số lượng",
]


def fake_1903_row(stt, ma_don, so_luong):
    return [
        None, stt, "2026-12-07 12:00:00", None, None, None, None, ma_don, "Bac Si Gia", "KHOA GIA", None, None,
        "BENH NHAN GIA", None, "990000002", "1968", "NỮ", "Bảo hiểm giả", None, "99.00002", None,
        "Thuoc Gia 20mg/2ml (Hoat chat gia)", "Hoat chat gia - 10mg/ml", "Lọ", None, None, None, None, None, so_luong,
    ]


def test_parse_1903_layout(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    for _ in range(8):
        ws.append([])
    ws.append(HEADER_1903)
    ws.append(fake_1903_row(1, "9900000003", 2))
    ws.append(fake_1903_row(2, "9900000003", 1.1000000000000001))
    wb.save(tmp_path / "YeuCau_1.xlsx")
    parsed = ehos_rows.parse_export(tmp_path / "YeuCau_1.xlsx", "YEU_CAU_PHA")
    assert parsed.header_row == 9
    assert parsed.missing_required == []
    assert parsed.columns["LieuDung"] == "Số lượng"
    assert len(parsed.rows) == 2
    assert parsed.rows[1]["SoLo"] is None
    # Số lẻ in giống JavaScript: 1.1000000000000001 -> "1.1"; Yêu cầu pha dùng ngày y lệnh.
    assert parsed.rows[1]["rowKey"].endswith("|1.1|LỌ|2026-12-07")
