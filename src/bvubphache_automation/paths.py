"""Xác định các thư mục app dùng (cạnh file .exe khi đã đóng gói)."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


def resource_dir() -> Path:
    """Thư mục resources đi kèm mã nguồn (PyInstaller chép vào cùng chỗ)."""
    return Path(__file__).resolve().parent / "resources"


def app_base_dir() -> Path:
    """Thư mục gốc của app: cạnh file .exe, hoặc thư mục đang đứng khi chạy bằng Python."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def resolve_dir(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path)


@dataclass(frozen=True)
class AppPaths:
    base_dir: Path
    config_file: Path
    data_dir: Path
    log_dir: Path
    export_dir: Path

    @classmethod
    def build(cls, base_dir: Path, config_file: Path, log_dir: str, export_dir: str) -> "AppPaths":
        return cls(
            base_dir=base_dir,
            config_file=config_file,
            data_dir=base_dir / "data",
            log_dir=resolve_dir(base_dir, log_dir),
            export_dir=resolve_dir(base_dir, export_dir),
        )

    def ensure(self) -> None:
        for d in (self.data_dir, self.log_dir, self.export_dir):
            d.mkdir(parents=True, exist_ok=True)
