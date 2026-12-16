"""Gọi API của worker BVUBphache bằng agent key.

Chỉ dùng thư viện chuẩn (urllib) để file .exe gọn. Agent key không bao giờ được ghi ra log.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .. import APP_NAME, __version__

# transport(method, url, headers, body, timeout) -> (status, body_bytes)
Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]

IMPORT_JOBS_PATH = "/integrations/automation/import-jobs"


class WorkerError(Exception):
    """Lỗi khi gọi worker. status = mã HTTP (0 nếu không kết nối được)."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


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
    agent_key: str
    timeout: float = 30
    transport: Transport = urllib_transport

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
        status, raw = self.transport(method, self._url(path), headers, body, self.timeout)
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            data = {}
        if status == 401:
            raise WorkerError("worker từ chối agent key (kiểm tra file agent key)", status)
        if status >= 400 or (isinstance(data, dict) and data.get("ok") is False):
            error = data.get("error") if isinstance(data, dict) else None
            raise WorkerError(f"worker báo lỗi {status}: {error or 'không rõ'}", status)
        if not isinstance(data, dict):
            raise WorkerError(f"worker trả về dữ liệu lạ (mã {status})", status)
        return data

    def create_import_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Gửi một file đã đọc. Trả về {"duplicate": None|"active"|"done", "job": {...}}."""
        return self._call("POST", IMPORT_JOBS_PATH, payload)

    def get_import_job(self, job_id: str) -> dict[str, Any]:
        """Trạng thái và kết quả một phiên nhập: {"job": {...}, "result": {...}, "newMaDon": [...]}."""
        return self._call("GET", f"{IMPORT_JOBS_PATH}/{job_id}")
