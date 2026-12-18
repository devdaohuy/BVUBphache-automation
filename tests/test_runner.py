from datetime import datetime, time, timedelta

from bvubphache_automation.core.feature import Feature, FeatureResult, Status
from bvubphache_automation.core.runner import JobRunner
from bvubphache_automation.core.schedule import Schedule
from bvubphache_automation.state import StateStore

ALWAYS = Schedule(timedelta(minutes=5), frozenset(range(1, 8)), time(0, 0), time(23, 59))


class FakeFeature(Feature):
    key = "fake"
    name = "Fake"

    def __init__(self, results):
        super().__init__(ALWAYS, alert_after=2)
        self.results = list(results)
        self.calls = 0

    def run(self):
        self.calls += 1
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 15, 8, 0)

    def __call__(self):
        return self.t


def test_runs_on_schedule_and_counts_failures(tmp_path):
    clock = Clock()
    f = FakeFeature([FeatureResult(False, "x"), RuntimeError("bum"), FeatureResult(True, "ok")])
    state = StateStore(tmp_path / "state.json")
    r = JobRunner([f], state, now=clock)

    assert r.tick()
    assert r.snapshot()[0].status == Status.ERROR
    assert not r.tick()  # chưa tới 5 phút

    clock.t += timedelta(minutes=5)
    assert r.tick()
    view = r.snapshot()[0]
    assert view.status == Status.ALERT and view.consecutive_failures == 2
    assert "bum" in view.last_message

    clock.t += timedelta(minutes=5)
    assert r.tick()
    assert r.snapshot()[0].status == Status.OK
    assert StateStore(tmp_path / "state.json").get("fake")["consecutive_failures"] == 0


def test_pause_and_run_now():
    clock = Clock()
    f = FakeFeature([FeatureResult(True, "ok"), FeatureResult(True, "ok")])
    r = JobRunner([f], now=clock)
    r.pause()
    assert not r.tick()
    assert r.snapshot()[0].next_run is None
    r.run_now("fake")
    assert r.tick() and f.calls == 1
    r.resume()
    assert not r.tick()  # vừa chạy xong, chờ 5 phút


def test_disable_persists(tmp_path):
    state = StateStore(tmp_path / "s.json")
    r = JobRunner([FakeFeature([])], state, now=Clock())
    r.set_enabled("fake", False)
    assert not r.tick()
    r2 = JobRunner([FakeFeature([])], StateStore(tmp_path / "s.json"), now=Clock())
    assert r2.snapshot()[0].status == Status.DISABLED


def test_not_configured():
    f = FakeFeature([FeatureResult(False, "chưa", not_configured=True)])
    r = JobRunner([f], now=Clock())
    r.tick()
    v = r.snapshot()[0]
    assert v.status == Status.NOT_CONFIGURED and v.consecutive_failures == 0


class StopAwareFeature(Feature):
    """Giả lập chức năng đang chạy thì người dùng bấm phím tắt tắt nó."""

    key = "export"
    name = "Export"

    def __init__(self):
        super().__init__(ALWAYS)
        self.runner = None
        self.saw_stop = None

    def run(self):
        self.runner.set_enabled(self.key, False, "phím tắt Ctrl+Alt+E")
        self.saw_stop = self.stop_requested
        return FeatureResult(True, "dừng giữa chừng")


def test_toggle_and_stop_while_running():
    f = StopAwareFeature()
    r = JobRunner([f], now=Clock())
    f.runner = r
    assert r.has_feature("export") and not r.has_feature("x")
    assert r.tick()
    assert f.saw_stop is True
    view = r.snapshot()[0]
    assert view.status == Status.DISABLED and not view.enabled
    assert r.toggle("export") is True
    assert not f.stop_requested and r.is_enabled("export")
    assert r.toggle("export") is False and not f.stop_requested  # không chạy thì không cần dừng
