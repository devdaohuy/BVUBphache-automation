"""Nội dung cửa sổ trạng thái nhỏ (không dùng tkinter, để kiểm thử được)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Sequence

from ..core.feature import Status
from ..core.runner import FeatureView
from ..logs import LogEntry

COLOR_RUNNING = "#4aa3ff"
COLOR_OK = "#4cd07d"
COLOR_PAUSED = "#f5b041"
COLOR_ERROR = "#ff6b5e"
COLOR_OFF = "#aab7b8"


@dataclass(frozen=True)
class StatusSummary:
    headline: str
    color: str
    running: bool


def _fmt_time(dt: datetime, now: datetime) -> str:
    return f"{dt:%H:%M}" if dt.date() == now.date() else f"{dt:%d/%m %H:%M}"


def summarize(views: Sequence[FeatureView], paused: bool, now: datetime) -> StatusSummary:
    """Một dòng tóm tắt: đang chạy gì / đang chờ tới mấy giờ / tạm dừng / có lỗi."""
    running = [v.name for v in views if v.status == Status.RUNNING]
    if running:
        return StatusSummary("ĐANG CHẠY: " + ", ".join(running), COLOR_RUNNING, True)

    failing = [v.name for v in views if v.enabled and v.status in (Status.ERROR, Status.ALERT)]
    if paused:
        return StatusSummary("TẠM DỪNG - không tự chạy theo lịch", COLOR_PAUSED, False)

    enabled = [v for v in views if v.enabled]
    if not enabled:
        return StatusSummary("ĐANG MỞ - các chức năng đang tắt", COLOR_OFF, False)

    next_runs = [v.next_run for v in enabled if v.next_run is not None]
    if next_runs:
        text = f"ĐANG CHỜ - lần chạy tới {_fmt_time(min(next_runs), now)}"
    else:
        text = "ĐANG CHỜ - ngoài giờ chạy"
    if failing:
        return StatusSummary(f"{text} | lần trước lỗi", COLOR_ERROR, False)
    return StatusSummary(text, COLOR_OK, False)


def shorten(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: max(1, width - 1)] + "…"


def recent_lines(entries: Iterable[LogEntry], count: int = 4, width: int = 60) -> list[str]:
    """Các dòng tiến độ gần nhất, mỗi dòng "HH:MM:SS nội dung" (đã cắt cho vừa cửa sổ)."""
    picked = [e for e in entries if e.text.strip()][-count:]
    return [shorten(f"{e.time:%H:%M:%S} {e.text}", width) for e in picked]
