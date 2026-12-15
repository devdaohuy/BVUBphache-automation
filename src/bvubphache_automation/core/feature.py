"""Khung chung cho mỗi chức năng tự động."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .schedule import Schedule


class Status(str, Enum):
    IDLE = "Chờ"
    RUNNING = "Đang chạy"
    OK = "Thành công"
    ERROR = "Lỗi"
    ALERT = "Lỗi liên tiếp"
    NOT_CONFIGURED = "Chưa cấu hình"
    DISABLED = "Đã tắt"


@dataclass
class FeatureResult:
    ok: bool
    message: str
    not_configured: bool = False
    details: dict[str, Any] = field(default_factory=dict)


class Feature(ABC):
    """Một chức năng: có tên, lịch chạy và hàm run()."""

    key: str = ""
    name: str = ""

    def __init__(self, schedule: Schedule, enabled: bool = True, alert_after: int = 2):
        self.schedule = schedule
        self.enabled = enabled
        self.alert_after = alert_after

    @abstractmethod
    def run(self) -> FeatureResult:
        """Chạy một lần. Không cần tự bắt lỗi: bộ chạy sẽ ghi lại mọi lỗi."""
