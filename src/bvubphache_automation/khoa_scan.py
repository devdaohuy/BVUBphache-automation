"""Đọc tên khoa từ các file eHospital đã xuất (nút "Quét khoa" ở trang Cài đặt).

Chỉ lấy cột Khoa, không đọc hay giữ thông tin bệnh nhân.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .config import EhosExportSection, WorkerImportSection

log = logging.getLogger(__name__)

SENT_DIR_NAME = "da-gui"


def _newest(files: list[Path]) -> Path | None:
    return max(files, key=lambda f: f.stat().st_mtime, default=None)


def latest_files(export_dir: Path, export_cfg: EhosExportSection, worker_cfg: WorkerImportSection) -> list[tuple[Path, str]]:
    """File mới nhất của mỗi màn hình có loại file worker (Yêu cầu pha, Đã pha), kể cả file đã gửi."""
    found: list[tuple[Path, str]] = []
    for key, fmt in worker_cfg.formats:
        target = next((t for t in export_cfg.targets if t.key == key), None)
        if target is None or not export_dir.exists():
            continue
        pattern = f"{target.file_prefix}_*{target.file_ext}"
        files = [f for f in export_dir.glob(pattern) if f.is_file()]
        sent = export_dir / SENT_DIR_NAME
        if sent.exists():
            files += [f for f in sent.glob(f"*/{pattern}") if f.is_file()]
        newest = _newest(files)
        if newest is not None:
            found.append((newest, fmt))
    return found


def scan_khoa(export_dir: Path, export_cfg: EhosExportSection, worker_cfg: WorkerImportSection) -> tuple[list[str], list[str]]:
    """Trả về (tên khoa đọc được, lỗi theo từng file)."""
    from .worker import ehos_rows  # cần openpyxl, chỉ nạp khi bấm quét

    names: list[str] = []
    errors: list[str] = []
    for path, fmt in latest_files(export_dir, export_cfg, worker_cfg):
        try:
            parsed = ehos_rows.parse_export(path, fmt)
        except ehos_rows.ExcelReadError as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        names.extend(str(r.get("Khoa") or "") for r in parsed.rows)
    return names, errors
