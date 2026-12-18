"""Khung chung cho mỗi chức năng tự động."""

from __future__ import annotations

import threading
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
    message: str  # lời kỹ thuật, cho log kỹ thuật
    not_configured: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    # Cho nhật ký dược sĩ (để trống thì bộ chạy tự viết từ message):
    summary: str = ""  # một câu dễ hiểu về kết quả
    failed_step: str = ""  # bước bị lỗi
    advice: str = ""  # cách xử lý
    quiet: bool = False  # không có gì mới đáng ghi vào nhật ký dược sĩ (ví dụ lượt rảnh)


class Feature(ABC):
    """Một chức năng: có tên, lịch chạy và hàm run()."""

    key: str = ""
    name: str = ""  # tên kỹ thuật (log kỹ thuật)
    friendly_name: str = ""  # tên dễ hiểu cho dược sĩ (màn hình, nhật ký); trống thì dùng name

    def __init__(self, schedule: Schedule, enabled: bool = True, alert_after: int = 2):
        self.schedule = schedule
        self.enabled = enabled
        self.alert_after = alert_after
        # Người dùng tắt chức năng khi nó đang chạy: chức năng tự dừng ở chỗ an toàn gần nhất.
        self.stop_event = threading.Event()

    @property
    def stop_requested(self) -> bool:
        return self.stop_event.is_set()

    @property
    def display_name(self) -> str:
        return self.friendly_name or self.name

    @abstractmethod
    def run(self) -> FeatureResult:
        """Chạy một lần. Không cần tự bắt lỗi: bộ chạy sẽ ghi lại mọi lỗi."""
