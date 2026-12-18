"""Ghi log: mỗi ngày một file + giữ log gần nhất trong bộ nhớ cho màn hình điều khiển.

Hai loại log:
  - log kỹ thuật cho người phát triển: logs/app-YYYY-MM-DD.log, trang "Kỹ thuật" của app;
  - nhật ký dược sĩ (dễ đọc, xem userlog.py): logs/nhat-ky-YYYY-MM-DD.log, trang "Nhật ký" của app.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .userlog import (
    USER_FILE_PREFIX,
    PharmacistLineFormatter,
    UserEventFormatter,
    UserLogHandler,
    for_pharmacist,
    has_user_event,
)

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
FILE_PREFIX = "app"


class DailyFileHandler(logging.Handler):
    """Ghi vào logs/app-YYYY-MM-DD.log, sang ngày mới thì mở file mới."""

    def __init__(self, log_dir: Path, prefix: str = FILE_PREFIX):
        super().__init__()
        self.log_dir = log_dir
        self.prefix = prefix
        self._day: date | None = None
        self._stream = None

    def current_file(self) -> Path:
        return self.log_dir / f"{self.prefix}-{date.today():%Y-%m-%d}.log"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            today = date.today()
            if self._stream is None or today != self._day:
                if self._stream is not None:
                    self._stream.close()
                self.log_dir.mkdir(parents=True, exist_ok=True)
                self._stream = open(self.current_file(), "a", encoding="utf-8")
                self._day = today
            self._stream.write(self.format(record) + "\n")
            self._stream.flush()
        except Exception:  # pragma: no cover - không để lỗi ghi log làm sập app
            self.handleError(record)

    def close(self) -> None:
        with self.lock:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
        super().close()


@dataclass(frozen=True)
class LogEntry:
    seq: int
    time: datetime
    level: int
    text: str


class MemoryLogHandler(logging.Handler):
    """Giữ N dòng log gần nhất để màn hình điều khiển hiển thị."""

    def __init__(self, capacity: int = 2000):
        super().__init__()
        self._entries: deque[LogEntry] = deque(maxlen=capacity)
        self._seq = 0
        self._guard = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        text = self.format(record)
        with self._guard:
            self._seq += 1
            self._entries.append(LogEntry(self._seq, datetime.fromtimestamp(record.created), record.levelno, text))

    def since(self, seq: int) -> list[LogEntry]:
        with self._guard:
            return [e for e in self._entries if e.seq > seq]


def cleanup_old_logs(
    log_dir: Path, keep_days: int, today: date | None = None, prefixes: tuple[str, ...] = (FILE_PREFIX,)
) -> int:
    if keep_days <= 0 or not log_dir.exists():
        return 0
    cutoff = (today or date.today()) - timedelta(days=keep_days)
    removed = 0
    for prefix in prefixes:
        removed += _cleanup_prefix(log_dir, prefix, cutoff)
    return removed


def _cleanup_prefix(log_dir: Path, prefix: str, cutoff: date) -> int:
    removed = 0
    for f in log_dir.glob(f"{prefix}-*.log"):
        try:
            day = datetime.strptime(f.stem[len(prefix) + 1 :], "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < cutoff:
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    return removed


APP_LOGGER = "bvubphache_automation"


def make_activity_handler(capacity: int = 200) -> MemoryLogHandler:
    """Giữ các dòng tiến độ của app (kể cả DEBUG như "Bước 3/18: ...") cho cửa sổ trạng thái nhỏ.

    Không phụ thuộc log_level của file log: người dùng luôn thấy app đang làm bước nào.
    """
    handler = MemoryLogHandler(capacity)
    handler.setLevel(logging.DEBUG)
    # Chỉ dòng tiến độ viết cho dược sĩ và mục nhật ký dược sĩ. Bản 0.7.2 hiện cả log kỹ thuật
    # (ví dụ dòng JSON "[gui-worker] ..." khi gửi lên app web), anh Huy thấy còn kiểu dành cho dev.
    handler.addFilter(for_pharmacist)
    handler.setFormatter(PharmacistLineFormatter())
    return handler


@dataclass(frozen=True)
class LogHandles:
    memory: MemoryLogHandler  # log kỹ thuật cho trang "Kỹ thuật" (theo log_level)
    activity: MemoryLogHandler  # tiến độ cho cửa sổ trạng thái nhỏ (luôn có DEBUG)
    user: UserLogHandler  # nhật ký dược sĩ cho trang "Nhật ký"


def setup_logging(log_dir: Path, level: str = "INFO", keep_days: int = 30) -> LogHandles:
    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for h in list(root.handlers):
        root.removeHandler(h)

    file_handler = DailyFileHandler(log_dir)
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    memory = MemoryLogHandler()
    memory.setLevel(level)
    memory.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
    root.addHandler(memory)

    activity = make_activity_handler()
    root.addHandler(activity)

    # Nhật ký dược sĩ: luôn ghi, không phụ thuộc log_level.
    user = UserLogHandler()
    root.addHandler(user)
    user_file = DailyFileHandler(log_dir, prefix=USER_FILE_PREFIX)
    user_file.setLevel(logging.DEBUG)
    user_file.addFilter(has_user_event)
    user_file.setFormatter(UserEventFormatter())
    root.addHandler(user_file)

    # Bớt log rác của thư viện bấm giao diện.
    for noisy in ("comtypes", "pywinauto"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    cleanup_old_logs(log_dir, keep_days, prefixes=(FILE_PREFIX, USER_FILE_PREFIX))
    return LogHandles(memory=memory, activity=activity, user=user)
