"""Xử lý file Excel xuất ra: đặt tên, chờ ghi xong, kiểm tra hợp lệ, dọn file cũ."""

from __future__ import annotations

import hashlib
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

OLE_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")  # file .xls (Excel 97-2003)


def make_export_path(directory: Path, prefix: str, ext: str, now: datetime) -> Path:
    """Tên file theo giờ: YeuCau_20261215_081500.xlsx (thêm _2, _3 nếu trùng)."""
    stem = f"{prefix}_{now:%Y%m%d_%H%M%S}"
    path = directory / f"{stem}{ext}"
    n = 2
    while path.exists():
        path = directory / f"{stem}_{n}{ext}"
        n += 1
    return path


def wait_for_stable_file(
    path: Path,
    timeout: float,
    stable_for: float = 1.0,
    poll: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Chờ file xuất hiện và kích thước đứng yên trong `stable_for` giây."""
    deadline = clock() + timeout
    last_size = -1
    stable_since: float | None = None
    while clock() <= deadline:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            size = -1
        now = clock()
        if size > 0 and size == last_size:
            if stable_since is None:
                stable_since = now
            if now - stable_since >= stable_for:
                return True
        else:
            stable_since = None
        last_size = size
        sleep(poll)
    return False


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    kind: str
    size: int
    message: str


def detect_kind(path: Path) -> str:
    """Đoán loại file theo nội dung (không tin đuôi file)."""
    with open(path, "rb") as fh:
        head = fh.read(512)
    if head.startswith(OLE_SIGNATURE):
        return "xls"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
        except zipfile.BadZipFile:
            return "zip-hong"
        return "xlsx" if "xl/workbook.xml" in names else "zip"
    text = head.lstrip(b"\xef\xbb\xbf").lstrip().lower()
    if text.startswith((b"<html", b"<!doctype", b"<table", b"<?xml")):
        return "html"
    return "khong-ro"


def validate_export(path: Path, min_bytes: int) -> ValidationResult:
    if not path.exists():
        return ValidationResult(False, "", 0, "không thấy file")
    size = path.stat().st_size
    if size < min_bytes:
        return ValidationResult(False, "", size, f"file quá nhỏ ({size} byte)")
    kind = detect_kind(path)
    if kind in ("xlsx", "xls", "html"):
        return ValidationResult(True, kind, size, "hợp lệ")
    return ValidationResult(False, kind, size, f"không phải file Excel ({kind})")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def content_fingerprint(path: Path) -> str:
    """Dấu vân tay nội dung để biết file mới có giống file trước không.

    File .xlsx là file nén có ghi giờ tạo bên trong, nên hai lần xuất cùng dữ liệu vẫn khác
    nhau từng byte. Ở đây chỉ băm phần dữ liệu, bỏ qua giờ nén và docProps (giờ tạo/sửa).
    """
    try:
        with zipfile.ZipFile(path) as zf:
            h = hashlib.sha256()
            for name in sorted(zf.namelist()):
                if name.startswith("docProps/"):
                    continue
                h.update(name.encode("utf-8") + b"\0")
                h.update(zf.read(name))
            return "zip:" + h.hexdigest()
    except zipfile.BadZipFile:
        return "raw:" + sha256_file(path)


def cleanup_old_files(directory: Path, patterns: Iterable[str], keep_days: int, now: datetime) -> int:
    """Xóa file khớp mẫu cũ hơn keep_days ngày. Trả về số file đã xóa."""
    if keep_days <= 0 or not directory.exists():
        return 0
    cutoff = (now - timedelta(days=keep_days)).timestamp()
    removed = 0
    for pattern in patterns:
        for f in directory.glob(pattern):
            try:
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed += 1
            except OSError:
                pass
    return removed


def find_newest_file(directory: Path, pattern: str, newer_than: float) -> Path | None:
    newest: Path | None = None
    newest_mtime = newer_than
    for f in directory.glob(pattern):
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        if f.is_file() and mtime >= newest_mtime:
            newest, newest_mtime = f, mtime
    return newest


def human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"
