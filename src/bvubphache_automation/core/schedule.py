"""Lịch chạy: mỗi N phút, trong những ngày và khung giờ cho phép."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from ..config import ScheduleConfig

DAY_NAMES = {1: "T2", 2: "T3", 3: "T4", 4: "T5", 5: "T6", 6: "T7", 7: "CN"}


@dataclass(frozen=True)
class Schedule:
    interval: timedelta
    active_days: frozenset[int]  # 1 = Thứ 2 ... 7 = Chủ nhật
    active_from: time
    active_to: time

    @classmethod
    def from_config(cls, cfg: ScheduleConfig) -> "Schedule":
        return cls(timedelta(minutes=cfg.interval_minutes), cfg.active_days, cfg.active_from, cfg.active_to)

    def is_active(self, dt: datetime) -> bool:
        return dt.isoweekday() in self.active_days and self.active_from <= dt.time() <= self.active_to

    def next_active_start(self, dt: datetime) -> datetime | None:
        """Thời điểm sớm nhất >= dt nằm trong giờ chạy."""
        if self.is_active(dt):
            return dt
        for offset in range(0, 8):
            day = (dt + timedelta(days=offset)).date()
            if day.isoweekday() not in self.active_days:
                continue
            start = datetime.combine(day, self.active_from)
            if start >= dt:
                return start
        return None

    def next_run(self, last_run: datetime | None, now: datetime) -> datetime | None:
        candidate = now if last_run is None else last_run + self.interval
        if candidate < now:
            candidate = now
        return self.next_active_start(candidate)

    def describe(self) -> str:
        minutes = self.interval.total_seconds() / 60
        days = ",".join(DAY_NAMES[d] for d in sorted(self.active_days))
        return f"mỗi {minutes:g} phút, {days}, {self.active_from:%H:%M}-{self.active_to:%H:%M}"
