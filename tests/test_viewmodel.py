from datetime import datetime

from bvubphache_automation.core.feature import Status
from bvubphache_automation.core.runner import FeatureView
from bvubphache_automation.settings import KhoaSetting
from bvubphache_automation.ui import viewmodel
from bvubphache_automation.userlog import ERROR, OK, WARN, UserEvent, UserLogEntry

NOW = datetime(2026, 12, 17, 9, 30)


def view(status=Status.OK, enabled=True, next_run=datetime(2026, 12, 17, 9, 35), failures=0):
    return FeatureView(
        key="k", name="Auto Export Excel Ehos", enabled=enabled, status=status, last_run=datetime(2026, 12, 17, 9, 0),
        last_message="", last_duration=1.0, next_run=next_run, consecutive_failures=failures,
        schedule_text="mỗi 5 phút", display_name="Lấy file Excel từ eHospital",
    )


def test_state_tile():
    assert viewmodel.state_tile([view()], paused=False)[0] == "Bình thường"
    assert viewmodel.state_tile([view()], paused=True)[0] == "Tạm dừng"
    assert viewmodel.state_tile([view(Status.ERROR)], paused=False)[2] == "error"
    assert viewmodel.state_tile([view(Status.RUNNING)], paused=True)[0] == "Đang chạy"
    assert viewmodel.state_tile([view(enabled=False)], paused=False)[0] == "Đang tắt"


def test_next_run_and_timing():
    assert viewmodel.next_run_text([view()], paused=False, now=NOW) == "09:35"
    assert viewmodel.next_run_text([view(next_run=None)], paused=False, now=NOW) == "Ngoài giờ chạy"
    timing = viewmodel.feature_timing(view(), NOW)
    assert "Lần gần nhất: 09:00" in timing and "mỗi 5 phút" in timing
    assert viewmodel.status_text(view(Status.ALERT, failures=3)) == "Lỗi 3 lần liền"
    assert view().title == "Lấy file Excel từ eHospital"


def entry(seq, kind, title, when=NOW, **kw):
    return UserLogEntry(seq, when, UserEvent(kind, title, **kw))


def test_log_rows_and_counts():
    entries = [
        entry(1, OK, "Xong việc"),
        entry(2, ERROR, "Lỗi việc", step="Yêu cầu pha - bước 2/5", advice="Bấm Chạy ngay."),
        entry(3, WARN, "Hôm qua", when=datetime(2026, 12, 16, 9, 0)),
    ]
    assert viewmodel.count_today(entries, [ERROR, WARN], today=NOW.date()) == 1
    assert viewmodel.log_row(entries[1], NOW) == ("09:30:00", "Lỗi", "Lỗi việc")
    assert viewmodel.log_row(entries[2], NOW)[0] == "16/12 09:00"
    assert viewmodel.log_detail(entries[1]).splitlines()[1:] == [
        "Bước lỗi: Yêu cầu pha - bước 2/5", "Cách xử lý: Bấm Chạy ngay."
    ]


def test_khoa_helpers():
    items = [
        KhoaSetting("Khoa Hóa trị A", auto_print=True, last_seen="2026-12-17", seen_count=120),
        KhoaSetting("Khoa Ung bướu nhi", source="tay"),
    ]
    assert [k.name for k in viewmodel.filter_khoa(items, "hóa")] == ["Khoa Hóa trị A"]
    assert viewmodel.filter_khoa(items, "") == items
    assert viewmodel.khoa_meta(items[0]) == "thấy lần cuối 17/12/2026, 120 dòng thuốc"
    assert "thêm tay" in viewmodel.khoa_meta(items[1])
    summary = viewmodel.auto_print_summary(items, printer_enabled=False)
    assert summary.startswith("1/2 khoa in tự động") and "chưa in nhãn nào" in summary
    assert "Chưa có khoa" in viewmodel.auto_print_summary([], printer_enabled=True)
