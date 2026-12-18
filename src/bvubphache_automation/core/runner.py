"""Bộ chạy: một hàng việc duy nhất, chạy lần lượt từng chức năng.

Mọi chức năng dùng chung một cửa sổ eHospital, nên không bao giờ chạy song song.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterable

from .. import userlog
from ..state import StateStore
from .feature import Feature, FeatureResult, Status

log = logging.getLogger(__name__)


@dataclass
class FeatureView:
    """Ảnh chụp trạng thái một chức năng để màn hình hiển thị."""

    key: str
    name: str
    enabled: bool
    status: Status
    last_run: datetime | None
    last_message: str
    last_duration: float | None
    next_run: datetime | None
    consecutive_failures: int
    schedule_text: str
    display_name: str = ""  # tên dễ hiểu cho dược sĩ
    last_summary: str = ""  # kết quả lần trước bằng lời dễ hiểu

    @property
    def title(self) -> str:
        return self.display_name or self.name


@dataclass
class _Runtime:
    status: Status = Status.IDLE
    last_run: datetime | None = None
    last_message: str = ""
    last_duration: float | None = None
    consecutive_failures: int = 0
    last_summary: str = ""


class JobRunner:
    def __init__(
        self,
        features: Iterable[Feature],
        state: StateStore | None = None,
        now: Callable[[], datetime] = datetime.now,
        tick_seconds: float = 1.0,
    ):
        self._features: dict[str, Feature] = {}
        for f in features:
            if f.key in self._features:
                raise ValueError(f"Trùng key chức năng: {f.key}")
            self._features[f.key] = f
        self._state = state
        self._now = now
        self._tick_seconds = tick_seconds
        self._lock = threading.RLock()
        self._manual: deque[str] = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._paused = False
        self._thread: threading.Thread | None = None
        self._runtime: dict[str, _Runtime] = {}
        for key, f in self._features.items():
            rt = _Runtime()
            if state is not None:
                saved = state.get(key)
                rt.last_run = _parse_dt(saved.get("last_run"))
                rt.last_message = str(saved.get("last_message", ""))
                rt.last_summary = str(saved.get("last_summary", "") or rt.last_message)
                rt.consecutive_failures = int(saved.get("consecutive_failures", 0) or 0)
                if "enabled" in saved:
                    f.enabled = bool(saved["enabled"])
            rt.status = Status.IDLE if f.enabled else Status.DISABLED
            self._runtime[key] = rt

    # ------------------------------------------------------------ điều khiển

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        log.info("Bộ chạy khởi động (%s)", "tạm dừng" if self._paused else "chạy theo lịch")
        self._thread = threading.Thread(target=self._loop, name="job-runner", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)
        log.info("Bộ chạy đã dừng")

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        with self._lock:
            if not self._paused:
                self._paused = True
                log.info("Đã tạm dừng chạy theo lịch")
                userlog.user_event(userlog.INFO, "Đã tạm dừng: app không tự chạy theo lịch nữa")

    def resume(self) -> None:
        with self._lock:
            if self._paused:
                self._paused = False
                log.info("Tiếp tục chạy theo lịch")
                userlog.user_event(userlog.INFO, "Đã bật lại: app tự chạy theo lịch")
        self._wake.set()

    def run_now(self, key: str) -> None:
        if key not in self._features:
            raise KeyError(key)
        with self._lock:
            if key not in self._manual:
                self._manual.append(key)
        log.info("Đã xếp hàng chạy ngay: %s", self._features[key].name)
        userlog.user_event(userlog.INFO, f"Đã bấm Chạy ngay: {self._features[key].display_name}")
        self._wake.set()

    def has_feature(self, key: str) -> bool:
        return key in self._features

    def is_enabled(self, key: str) -> bool:
        return self._features[key].enabled

    def is_running(self, key: str) -> bool:
        with self._lock:
            return self._runtime[key].status == Status.RUNNING

    def toggle(self, key: str, source: str = "") -> bool:
        """Đổi bật/tắt một chức năng. Trả về trạng thái mới (True = bật)."""
        enabled = not self._features[key].enabled
        self.set_enabled(key, enabled, source)
        return enabled

    def set_enabled(self, key: str, enabled: bool, source: str = "") -> None:
        """Bật/tắt. Tắt khi đang chạy thì chức năng dừng ở bước an toàn gần nhất. source: "phím tắt Ctrl+Alt+E"..."""
        f = self._features[key]
        with self._lock:
            f.enabled = enabled
            rt = self._runtime[key]
            running = rt.status == Status.RUNNING
            if running and not enabled:
                f.stop_event.set()
            elif enabled:
                f.stop_event.clear()
            if not running:
                rt.status = Status.IDLE if enabled else Status.DISABLED
        if self._state is not None:
            self._state.update(key, enabled=enabled)
        how = f" (bằng {source})" if source else ""
        log.info("%s chức năng: %s%s", "Bật" if enabled else "Tắt", f.display_name, how)
        text = f"Đã {'bật' if enabled else 'tắt'} chức năng: {f.display_name}{how}"
        if running and not enabled:
            text += ". Đang chạy dở nên app dừng sau bước đang làm"
        userlog.user_event(userlog.INFO, text)
        self._wake.set()

    def snapshot(self) -> list[FeatureView]:
        now = self._now()
        views = []
        with self._lock:
            for key, f in self._features.items():
                rt = self._runtime[key]
                views.append(
                    FeatureView(
                        key=key,
                        name=f.name,
                        enabled=f.enabled,
                        status=rt.status,
                        last_run=rt.last_run,
                        last_message=rt.last_message,
                        last_duration=rt.last_duration,
                        next_run=self._next_run_locked(f, rt, now),
                        consecutive_failures=rt.consecutive_failures,
                        schedule_text=f.schedule.describe(),
                        display_name=f.display_name,
                        last_summary=rt.last_summary,
                    )
                )
        return views

    # ------------------------------------------------------------ vòng chạy

    def _next_run_locked(self, f: Feature, rt: _Runtime, now: datetime) -> datetime | None:
        if not f.enabled or self._paused:
            return None
        return f.schedule.next_run(rt.last_run, now)

    def _pick_job(self) -> tuple[str, bool] | None:
        with self._lock:
            if self._manual:
                return self._manual.popleft(), True
            if self._paused:
                return None
            now = self._now()
            for key, f in self._features.items():
                nxt = self._next_run_locked(f, self._runtime[key], now)
                if nxt is not None and nxt <= now:
                    return key, False
        return None

    def tick(self) -> bool:
        """Chạy tối đa một việc. Trả về True nếu có chạy."""
        job = self._pick_job()
        if job is None:
            return False
        self._run_feature(*job)
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                ran = self.tick()
            except Exception:  # pragma: no cover - lưới an toàn cuối cùng
                log.exception("Lỗi trong bộ chạy")
                ran = False
            if not ran:
                self._wake.wait(self._tick_seconds)
                self._wake.clear()

    def _run_feature(self, key: str, manual: bool) -> None:
        f = self._features[key]
        with self._lock:
            rt = self._runtime[key]
            previous_status = rt.status
            rt.status = Status.RUNNING
            f.stop_event.clear()
        started = self._now()
        t0 = time.monotonic()
        log.info("Bắt đầu %s%s", f.name, " (chạy ngay)" if manual else "")
        userlog.progress(f"Bắt đầu: {f.display_name}")
        try:
            result = f.run()
        except Exception as exc:
            log.exception("%s: lỗi không mong đợi", f.name)
            result = FeatureResult(False, f"Lỗi không mong đợi: {exc}")
        duration = time.monotonic() - t0

        with self._lock:
            rt.last_run = started
            rt.last_message = result.message
            rt.last_summary = result.summary or result.message
            rt.last_duration = duration
            if result.not_configured:
                rt.status = Status.NOT_CONFIGURED
            elif result.ok:
                rt.status = Status.OK
                rt.consecutive_failures = 0
            else:
                rt.consecutive_failures += 1
                rt.status = Status.ALERT if rt.consecutive_failures >= f.alert_after else Status.ERROR
            if not f.enabled and rt.status in (Status.OK, Status.NOT_CONFIGURED):
                rt.status = Status.DISABLED
            status, failures = rt.status, rt.consecutive_failures

        if result.not_configured:
            level = logging.DEBUG if previous_status == Status.NOT_CONFIGURED else logging.WARNING
            log.log(level, "%s chưa cấu hình: %s", f.name, result.message)
        elif result.ok:
            log.info("%s xong (%.1f giây): %s", f.name, duration, result.message)
        elif status == Status.ALERT:
            log.error("%s lỗi lần thứ %d liên tiếp: %s", f.name, failures, result.message)
        else:
            log.error("%s lỗi: %s", f.name, result.message)

        self._tell_user(f, result, status, failures, previous_status)

        if self._state is not None:
            self._state.update(
                key,
                last_run=started.isoformat(timespec="seconds"),
                last_message=result.message,
                last_summary=result.summary or result.message,
                last_ok=result.ok,
                consecutive_failures=failures,
            )

    @staticmethod
    def _tell_user(f: Feature, result: FeatureResult, status: Status, failures: int, previous: Status) -> None:
        """Ghi kết quả lần chạy vào nhật ký dược sĩ, bằng lời dễ hiểu."""
        name = f.display_name
        try:
            if result.not_configured:
                if previous != Status.NOT_CONFIGURED:
                    userlog.user_event(
                        userlog.WARN,
                        f"{name}: chưa cài đặt xong, chưa chạy được",
                        advice=result.advice or "Báo người phụ trách app.",
                        feature=name,
                    )
                return
            if result.ok:
                if not result.quiet:
                    userlog.user_event(userlog.OK, f"{name}: {result.summary or result.message}", feature=name)
                return
            reason, advice = userlog.explain_error(result.message)
            title = f"{name} bị lỗi: {result.summary or reason}"
            if status == Status.ALERT:
                title += f" (lỗi {failures} lần liên tiếp)"
            userlog.user_event(
                userlog.ERROR, title, step=result.failed_step, advice=result.advice or advice, feature=name
            )
        except Exception:  # noqa: BLE001 - nhật ký lỗi không được làm hỏng bộ chạy
            log.exception("Không ghi được nhật ký dược sĩ")


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
