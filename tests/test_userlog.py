import logging
from datetime import datetime, timedelta, time

import pytest

from bvubphache_automation import userlog
from bvubphache_automation.core.feature import Feature, FeatureResult
from bvubphache_automation.core.runner import JobRunner
from bvubphache_automation.core.schedule import Schedule
from bvubphache_automation.logs import setup_logging
from bvubphache_automation.userlog import ERROR, INFO, OK, WARN, UserEvent, explain_error, format_event


def test_format_event_is_plain_and_indented():
    ev = UserEvent(ERROR, "Lấy file Excel từ eHospital bị lỗi: Không thấy cửa sổ eHospital",
                   step="Yêu cầu pha - tìm cửa sổ eHospital", advice="Mở eHospital rồi bấm Chạy ngay.")
    text = format_event(ev, datetime(2026, 12, 17, 9, 5, 7))
    lines = text.splitlines()
    assert lines[0].startswith("09:05:07  Lỗi")
    assert lines[1].strip() == "Bước lỗi: Yêu cầu pha - tìm cửa sổ eHospital"
    assert lines[2].strip() == "Cách xử lý: Mở eHospital rồi bấm Chạy ngay."
    assert lines[1].startswith(" " * 21)


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        UserEvent("lạ", "x")


@pytest.mark.parametrize(
    "technical,reason",
    [
        ("Yêu cầu: không thấy cửa sổ eHospital (timeout 10s)", "Không thấy cửa sổ eHospital"),
        ("bước 3/7: không thấy control 'Xuất Excel'", "Không thấy nút cần bấm trên màn hình eHospital"),
        ("worker từ chối agent key", "App web BVUBphache không nhận mã kết nối của máy này"),
        ("không kết nối được worker (timed out)", "Không kết nối được app web BVUBphache"),
        ("ZeroDivisionError: division by zero", "Có lỗi khi chạy"),
    ],
)
def test_explain_error(technical, reason):
    got, advice = explain_error(technical)
    assert got == reason and advice


def test_setup_logging_writes_separate_files(tmp_path):
    handles = setup_logging(tmp_path)
    try:
        logging.getLogger("bvubphache_automation.test").info("chi tiết kỹ thuật")
        userlog.user_event(WARN, "Quét khoa: chưa có file", advice="Bấm Chạy ngay.")
        for h in logging.getLogger().handlers:
            h.flush()
        day = datetime.now().strftime("%Y-%m-%d")
        dev = (tmp_path / f"app-{day}.log").read_text(encoding="utf-8")
        user = (tmp_path / f"nhat-ky-{day}.log").read_text(encoding="utf-8")
        assert "chi tiết kỹ thuật" in dev and "[nhat-ky] Quét khoa" in dev
        assert "chi tiết kỹ thuật" not in user
        assert "Cần để ý" in user and "Cách xử lý: Bấm Chạy ngay." in user
        entries = handles.user.since(0)
        assert [e.event.title for e in entries] == ["Quét khoa: chưa có file"]
    finally:
        for h in list(logging.getLogger().handlers):
            logging.getLogger().removeHandler(h)
            h.close()


ALWAYS = Schedule(timedelta(minutes=5), frozenset(range(1, 8)), time(0, 0), time(23, 59))


class Fake(Feature):
    key = "fake"
    name = "Fake"
    friendly_name = "Việc giả"

    def __init__(self, results):
        super().__init__(ALWAYS, alert_after=2)
        self.results = list(results)

    def run(self):
        return self.results.pop(0)


def test_runner_tells_user_in_plain_words():
    handler = userlog.UserLogHandler()
    logger = logging.getLogger(userlog.USER_LOGGER)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        t = [datetime(2026, 12, 17, 8, 0)]
        results = [
            FeatureResult(True, "OK kỹ thuật", summary="có file mới"),
            FeatureResult(True, "không có gì", quiet=True),
            FeatureResult(False, "không thấy cửa sổ eHospital", failed_step="Yêu cầu pha - tìm cửa sổ eHospital"),
            FeatureResult(False, "không thấy cửa sổ eHospital", failed_step="Yêu cầu pha - tìm cửa sổ eHospital"),
        ]
        r = JobRunner([Fake(results)], None, now=lambda: t[0])
        for _ in results:
            r.tick()
            t[0] += timedelta(minutes=5)
        events = [e.event for e in handler.since(0)]
        assert [e.kind for e in events] == [OK, ERROR, ERROR]
        assert events[0].title == "Việc giả: có file mới"
        assert events[1].title == "Việc giả bị lỗi: Không thấy cửa sổ eHospital"
        assert events[1].step == "Yêu cầu pha - tìm cửa sổ eHospital"
        assert "eHospital" in events[1].advice
        assert events[2].title.endswith("(lỗi 2 lần liên tiếp)")
        r.pause()
        assert handler.since(0)[-1].event.kind == INFO
    finally:
        logger.removeHandler(handler)
