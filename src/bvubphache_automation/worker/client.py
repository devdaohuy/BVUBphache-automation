"""Gọi API của worker BVUBphache bằng agent key.

Chỉ dùng thư viện chuẩn (urllib) để file .exe gọn. Agent key không bao giờ được ghi ra log.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import APP_NAME, __version__

# transport(method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]

IMPORT_JOBS_PATH = "/integrations/automation/import-jobs"
# Báo Telegram qua bot đang có của worker (app không giữ token bot). Đề xuất cho worker ngày 18/12/2026;
# worker chưa có đường này thì trả 404 và app chỉ ghi log.
ALERTS_PATH = "/integrations/automation/alerts"
# Tra đơn đã có trên app web (worker staging 2b272f3 trở đi). Chỉ đọc; trả trạng thái, không có dữ liệu bệnh nhân.
LOOKUP_PATH = "/integrations/automation/orders/lookup"
LOOKUP_BATCH = 500  # worker nhận tối đa 500 mã mỗi lần
# Báo đơn đã in nhãn từ app (bản 0.8). Worker staging hiện chỉ báo tin Telegram; khi worker thêm phần ghi lần in
# (source = "automation_app") thì web hiện đơn đã in. Gửi lại cùng mã đơn + giờ in không sao.
PRINTED_PATH = "/integrations/automation/printed"
PRINT_SOURCE = "automation_app"
# Giữ đơn trước khi in (bản 0.9, worker staging nhánh feature/label-print-hold, migration 0096). App tự tạo holdId.
# Worker chỉ cho in khi HTTP 200 và allowed === true; mọi lỗi đều là không được in.
CLAIM_PATH = "/integrations/automation/label-holds"
RELEASE_PATH = "/integrations/automation/label-holds/release"
# Danh mục pha thuốc để tính ml (bản 0.9). Chỉ đọc, không có dữ liệu bệnh nhân.
CATALOG_PATH = "/integrations/automation/drug-catalog"
# Bản 0.9.3: cách web chia nhãn và ghép dung môi cho một đơn (docs/automation-labels/order-labels.md).
# POST để mã đơn nằm trong thân (log kỹ thuật chỉ ghi đường dẫn, không ghi mã đơn).
ORDER_LABELS_PATH = "/integrations/automation/order-labels"

log = logging.getLogger(__name__)


class WorkerError(Exception):
    """Lỗi khi gọi worker. status = mã HTTP (0 nếu không kết nối được)."""

    def __init__(self, message: str, status: int = 0, data: Any = None):
        super().__init__(message)
        self.status = status
        self.data = data if isinstance(data, dict) else {}  # thân trả lời của worker (nếu có), ví dụ reason


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - chỉ https do cấu hình
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise WorkerError(f"không kết nối được worker ({reason})") from exc


def read_agent_key(key_file: Path | None, env_var: str = "BVUB_AGENT_KEY") -> str:
    """Lấy agent key từ biến môi trường hoặc file (một dòng). Trả về "" nếu chưa có."""
    value = os.environ.get(env_var, "").strip()
    if value:
        return value
    if key_file is not None:
        try:
            text = key_file.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return ""
        return _clean_key(text)
    return ""


def _clean_key(text: str) -> str:
    """Lấy key từ nội dung file: dòng đầu có chữ, bỏ "TÊN=" và dấu nháy nếu lỡ chép cả dòng .dev.vars."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, rest = line.partition("=")
        if sep and name.strip() in ("EHOSPITAL_AGENT_KEY", "BVUB_AGENT_KEY"):
            line = rest.strip()
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "\"'":
            line = line[1:-1].strip()
        return line
    return ""


@dataclass
class WorkerClient:
    base_url: str
    agent_key: str = field(repr=False)
    timeout: float = 30
    transport: Transport = urllib_transport
    last_call: dict[str, Any] = field(default_factory=dict, repr=False)

    def _url(self, path: str) -> str:
        return self.base_url.rstrip("/") + path

    def _call(self, method: str, path: str, payload: Any | None = None) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.agent_key}",
            "Accept": "application/json",
            "User-Agent": f"{APP_NAME}/{__version__}",
        }
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        # Ghi lại lần gọi gần nhất (không có key, không có dữ liệu bệnh nhân) để log và báo Telegram.
        info: dict[str, Any] = {"method": method, "path": path, "sent_bytes": len(body or b"")}
        self.last_call = info
        started = time.monotonic()
        try:
            status, raw = self.transport(method, self._url(path), headers, body, self.timeout)
        except WorkerError as exc:
            info.update(status=exc.status, seconds=round(time.monotonic() - started, 2), error=str(exc))
            log.warning("worker %s %s: %s (sau %.1f giây)", method, path, exc, info["seconds"])
            raise
        info.update(status=status, seconds=round(time.monotonic() - started, 2), received_bytes=len(raw or b""))
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            data = {}
        error_msg = ""
        if status == 401:
            error_msg = "worker từ chối agent key (kiểm tra file agent key)"
        elif status >= 400 or (isinstance(data, dict) and data.get("ok") is False):
            error = data.get("error") if isinstance(data, dict) else None
            error_msg = f"worker báo lỗi {status}: {_short(error) or 'không rõ'}"
        elif not isinstance(data, dict):
            error_msg = f"worker trả về dữ liệu lạ (mã {status})"
        level = logging.WARNING if error_msg else logging.INFO
        log.log(
            level,
            "worker %s %s -> %s trong %.2f giây (gửi %s, nhận %s)%s",
            method,
            path,
            status,
            info["seconds"],
            _size(info["sent_bytes"]),
            _size(info["received_bytes"]),
            f": {error_msg}" if error_msg else "",
        )
        if error_msg:
            info["error"] = error_msg
            raise WorkerError(error_msg, status, data)
        return data

    def create_import_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Gửi một file đã đọc. Trả về {"duplicate": None|"active"|"done", "job": {...}}."""
        return self._call("POST", IMPORT_JOBS_PATH, payload)

    def send_alert(self, alert: dict[str, Any]) -> dict[str, Any]:
        """Nhờ worker báo Telegram. alert: {kind, title, detail, fileName, format}; không có tên bệnh nhân."""
        return self._call("POST", ALERTS_PATH, alert)

    def lookup_orders(self, ma_dons: list[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Tra các mã đơn trên app web, mỗi lần tối đa 500 mã. Trả về (found, missing):
        found = {mã đơn: {trangThai, soThuoc, soLanInNhan, thoiGianIn, createdAt}}, missing = mã chưa có."""
        codes = list(dict.fromkeys(str(m).strip() for m in ma_dons if str(m).strip()))
        found: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        for start in range(0, len(codes), LOOKUP_BATCH):
            data = self._call("POST", LOOKUP_PATH, {"maDon": codes[start : start + LOOKUP_BATCH]})
            part = data.get("found")
            if isinstance(part, dict):
                found.update({str(k): v if isinstance(v, dict) else {} for k, v in part.items()})
            gone = data.get("missing")
            if isinstance(gone, list):
                missing.extend(str(m) for m in gone)
        return found, missing

    def report_printed(self, items: list[dict[str, Any]], agent: str = "") -> dict[str, Any]:
        """Báo các đơn app vừa in nhãn. items: [{maDon, printedAt (có múi giờ), labelCount, ttPhaChe, dichVu}]."""
        payload: dict[str, Any] = {"source": PRINT_SOURCE, "items": items}
        if agent:
            payload["agent"] = agent
        return self._call("POST", PRINTED_PATH, payload)

    def claim_order(self, ma_don: str, agent: str, hold_id: str) -> dict[str, Any]:
        """Giữ một đơn để in nhãn (khoảng 2 phút). 200: {ok, allowed: true, holdId, expiresAt, remainingSeconds}.
        Không giữ được: worker trả 409/404/503 kèm {allowed: false, reason}, client raise WorkerError (data = thân)."""
        return self._call("POST", CLAIM_PATH, {"maDon": str(ma_don), "agent": agent, "holdId": hold_id})

    def release_claim(self, ma_don: str, agent: str, hold_id: str) -> dict[str, Any]:
        """Nhả giữ đơn (chỉ khi chắc chắn chưa in gì). Báo đã in (/printed) thì worker tự nhả."""
        return self._call("POST", RELEASE_PATH, {"maDon": str(ma_don), "agent": agent, "holdId": hold_id})

    def get_catalog(self) -> dict[str, Any]:
        """Danh mục pha thuốc (worker staging ecbabcb): {ok, items: [{id, maThuoc: [mã dược...], tenThuongMai, loai,
        dangBaoChe, donViHamLuong, nongDo, hamLuongMg (đã đổi ra mg, chỉ thuốc Active), nongDoMgMl (chỉ Active)}]}."""
        return self._call("GET", CATALOG_PATH)

    def get_order_labels(self, ma_don: str) -> dict[str, Any]:
        """Nhãn web của một đơn: {ok, maDon, labels: [{actives: [{maThuoc}], vehicle: {maThuoc} | null,
        additives: [{maThuoc}], decisionMode, warnings: []}]}. Worker chưa có đường này thì WorkerError 404."""
        return self._call("POST", ORDER_LABELS_PATH, {"maDon": str(ma_don)})

    def get_import_job(self, job_id: str) -> dict[str, Any]:
        """Trạng thái và kết quả một phiên nhập: {"job": {...}, "result": {...}, "newMaDon": [...]}."""
        return self._call("GET", f"{IMPORT_JOBS_PATH}/{job_id}")


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


def _short(value: Any, limit: int = 300) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[:limit] + "…"
