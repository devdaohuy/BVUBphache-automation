from datetime import datetime

from bvubphache_automation.core.feature import Status
from bvubphache_automation.core.runner import FeatureView
from bvubphache_automation.logs import LogEntry
from bvubphache_automation.ui.status_view import (
    COLOR_ERROR,
    COLOR_OK,
    COLOR_PAUSED,
    COLOR_RUNNING,
    recent_lines,
    shorten,
    summarize,
)

NOW = datetime(2026, 12, 16, 10, 0, 0)


def view(status=Status.IDLE, enabled=True, next_run=None, name="Auto Export Excel Ehos"):
    return FeatureView(
        key="ehos_export",
        name=name,
        enabled=enabled,
        status=status,
        last_run=None,
        last_message="",
        last_duration=None,
        next_run=next_run,
        consecutive_failures=0,
        schedule_text="",
    )


def test_running_wins_even_when_paused():
    s = summarize([view(Status.RUNNING)], paused=True, now=NOW)
    assert s.running and s.color == COLOR_RUNNING
    assert s.headline == "ĐANG CHẠY: Auto Export Excel Ehos"


def test_paused():
    s = summarize([view()], paused=True, now=NOW)
    assert not s.running and s.color == COLOR_PAUSED and "TẠM DỪNG" in s.headline


def test_waiting_shows_next_run():
    s = summarize([view(next_run=datetime(2026, 12, 16, 10, 5))], paused=False, now=NOW)
    assert s.color == COLOR_OK and s.headline == "ĐANG CHỜ - lần chạy tới 10:05"


def test_waiting_next_day_and_outside_hours():
    s = summarize([view(next_run=datetime(2026, 12, 17, 7, 0))], paused=False, now=NOW)
    assert "17/12 07:00" in s.headline
    assert "ngoài giờ" in summarize([view()], paused=False, now=NOW).headline


def test_last_run_failed_is_red():
    s = summarize([view(Status.ERROR, next_run=datetime(2026, 12, 16, 10, 5))], paused=False, now=NOW)
    assert s.color == COLOR_ERROR and "lỗi" in s.headline


def test_all_disabled():
    s = summarize([view(Status.DISABLED, enabled=False)], paused=False, now=NOW)
    assert "tắt" in s.headline and not s.running


def test_recent_lines_keeps_last_and_cuts():
    entries = [LogEntry(i, datetime(2026, 12, 16, 10, 0, i), 10, f"Bước {i}/18: bấm ô Tìm") for i in range(1, 7)]
    entries.append(LogEntry(7, datetime(2026, 12, 16, 10, 0, 7), 10, "   "))
    lines = recent_lines(entries, count=4, width=60)
    assert lines == [f"10:00:0{i} Bước {i}/18: bấm ô Tìm" for i in range(3, 7)]
    assert shorten("a" * 10, 5) == "aaaa…"
    assert shorten("x  y\nz", 20) == "x y z"


def test_autohide_only_while_running_then_linger():
    from bvubphache_automation.ui.status_view import AutoHide

    h = AutoHide(only_running=True, linger_s=15)
    assert h.update(False, 0) is False  # mở app, đang chờ: ẩn
    assert h.update(True, 10) is True  # đang chạy: hiện
    assert h.update(True, 50) is True
    assert h.update(False, 60) is True and h.lingering  # vừa xong: hiện thêm
    assert h.update(False, 74) is True
    assert h.update(False, 75) is False  # hết 15 giây: ẩn
    assert h.update(True, 300) is True  # lần chạy sau lại hiện


def test_autohide_always():
    from bvubphache_automation.ui.status_view import AutoHide

    h = AutoHide(only_running=False)
    assert h.update(False, 0) is True and h.update(True, 1) is True and h.update(False, 999) is True


def test_finished_headline():
    from bvubphache_automation.ui.status_view import finished_headline

    text, color = finished_headline(False, datetime(2026, 12, 16, 10, 59, 40))
    assert text == "XONG lúc 10:59:40 - OK" and color == COLOR_OK
    text, color = finished_headline(True, datetime(2026, 12, 16, 10, 59, 40))
    assert "có lỗi" in text and color == COLOR_ERROR


def test_autohide_lingering_expires_in_always_mode():
    from bvubphache_automation.ui.status_view import AutoHide

    h = AutoHide(only_running=False, linger_s=15)
    h.update(True, 0)
    h.update(False, 10)
    assert h.lingering
    h.update(False, 30)
    assert not h.lingering
