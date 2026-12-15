from datetime import datetime, time, timedelta

from bvubphache_automation.core.schedule import Schedule

S = Schedule(timedelta(minutes=5), frozenset({1, 2, 3, 4, 5, 6}), time(7, 0), time(17, 0))
MON = datetime(2026, 12, 14)  # Thứ 2


def test_first_run_now_when_active():
    now = MON.replace(hour=8)
    assert S.next_run(None, now) == now


def test_interval():
    last = MON.replace(hour=8)
    assert S.next_run(last, last + timedelta(minutes=1)) == last + timedelta(minutes=5)


def test_overdue_runs_now():
    last = MON.replace(hour=8)
    now = last + timedelta(minutes=30)
    assert S.next_run(last, now) == now


def test_waits_for_morning():
    now = MON.replace(hour=18)
    assert S.next_run(None, now) == datetime(2026, 12, 15, 7, 0)


def test_skips_sunday():
    sat_evening = datetime(2026, 12, 19, 18, 0)
    assert S.next_run(None, sat_evening) == datetime(2026, 12, 21, 7, 0)


def test_describe():
    assert "mỗi 5 phút" in S.describe()
