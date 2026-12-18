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
    running = [v.title for v in views if v.status == Status.RUNNING]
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


class AutoHide:
    """Quyết định cửa sổ trạng thái có hiện không.

    only_running=True: chỉ hiện khi app đang thao tác; chạy xong hiện thêm linger_s giây (để thấy kết quả) rồi ẩn.
    only_running=False: luôn hiện.
    """

    def __init__(self, only_running: bool = True, linger_s: float = 15):
        self.only_running = only_running
        self.linger_s = linger_s
        self._was_running = False
        self._finished_at: float | None = None
        self._now = 0.0
        self._poke_until = 0.0

    def poke(self, now: float, seconds: float | None = None) -> None:
        """Hiện cửa sổ thêm một lúc dù không chạy gì (ví dụ vừa bấm phím tắt, để người dùng thấy kết quả)."""
        self._poke_until = now + (self.linger_s if seconds is None else seconds)

    def update(self, running: bool, now: float) -> bool:
        self._now = now
        if running:
            self._was_running = True
            self._finished_at = None
            return True
        if self._was_running:
            self._was_running = False
            self._finished_at = now
        if not self.only_running or now < self._poke_until:
            return True
        return self._finished_at is not None and now - self._finished_at < self.linger_s

    @property
    def finished_at(self) -> float | None:
        """Lúc lần chạy gần nhất kết thúc (timestamp), None nếu đang chạy hoặc chưa chạy."""
        return self._finished_at

    @property
    def lingering(self) -> bool:
        """Đang trong mấy giây hiện kết quả sau khi chạy xong."""
        return (
            self._finished_at is not None
            and not self._was_running
            and self._now - self._finished_at < self.linger_s
        )


def finished_headline(failed: bool, finished: datetime) -> tuple[str, str]:
    """Dòng tóm tắt hiện trong mấy giây sau khi chạy xong."""
    if failed:
        return f"XONG lúc {finished:%H:%M:%S} - có lỗi, xem màn hình chính", COLOR_ERROR
    return f"XONG lúc {finished:%H:%M:%S} - OK", COLOR_OK


def hotkey_line(label: str, enabled: bool | None, error: str = "") -> tuple[str, str]:
    """Dòng phím tắt cuối cửa sổ nhỏ: (chữ, màu). enabled=None khi không có chức năng xuất Excel."""
    if not label:
        return "", COLOR_OFF
    if error:
        return f"⌨ {label}: không dùng được ({error})", COLOR_ERROR
    if enabled is None:
        return f"⌨ {label}: bật/tắt tự xuất Excel", COLOR_OFF
    state = "ĐANG BẬT" if enabled else "ĐANG TẮT"
    return f"⌨ {label}  bật/tắt tự xuất Excel · {state}", COLOR_OK if enabled else COLOR_PAUSED


def toggle_message(enabled: bool, label: str, running: bool, paused: bool) -> tuple[str, str]:
    """(dòng chính, dòng phụ) báo kết quả khi người dùng bấm phím tắt bật/tắt tự xuất Excel."""
    how = f"bằng phím {label}" if label else "bằng phím tắt"
    if enabled:
        title = "Đã BẬT tự xuất Excel"
        sub = f"{how}. " + ("App đang tạm dừng: bấm Chạy theo lịch để chạy." if paused else "App sẽ tự lấy file theo lịch.")
    else:
        title = "Đã TẮT tự xuất Excel"
        sub = f"{how}. " + ("Đang xuất dở: app dừng sau bước đang làm." if running else "App không tự lấy file nữa.")
    return title, sub
