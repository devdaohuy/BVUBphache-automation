"""Chữ và màu hiển thị trên màn hình (không dùng tkinter, để kiểm thử được)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Sequence

from ..core.feature import Status
from ..core.runner import FeatureView
from ..settings import KhoaSetting, khoa_key
from ..userlog import ERROR, INFO, OK, WARN, UserLogEntry

STATUS_TONES = {
    Status.OK: "ok",
    Status.RUNNING: "running",
    Status.ERROR: "error",
    Status.ALERT: "error",
    Status.NOT_CONFIGURED: "warn",
    Status.DISABLED: "off",
    Status.IDLE: "off",
}

KIND_TONES = {OK: "ok", ERROR: "error", WARN: "warn"}
KIND_ICONS = {OK: "✓", ERROR: "✕", WARN: "!", INFO: "i"}


def fmt_dt(dt: datetime | None, now: datetime | None = None) -> str:
    if dt is None:
        return "—"
    now = now or datetime.now()
    if dt.date() == now.date():
        return f"{dt:%H:%M}"
    return f"{dt:%d/%m %H:%M}"


def status_tone(status: Status) -> str:
    return STATUS_TONES.get(status, "off")


def status_text(view: FeatureView) -> str:
    if view.status == Status.ALERT:
        return f"Lỗi {view.consecutive_failures} lần liền"
    if view.status == Status.IDLE:
        return "Đang chờ"
    return view.status.value


def feature_timing(view: FeatureView, now: datetime | None = None) -> str:
    """Dòng thời gian của thẻ chức năng."""
    parts = [f"Lần gần nhất: {fmt_dt(view.last_run, now)}"]
    if view.enabled:
        parts.append(f"Lần tới: {fmt_dt(view.next_run, now)}")
    parts.append(f"Lịch: {view.schedule_text}")
    return "   ·   ".join(parts)


def timing_parts(view: FeatureView, now: datetime | None = None) -> tuple[str, str, str]:
    """(lần gần nhất, lần tới, lịch) để đặt trên một hàng ngang."""
    nxt = fmt_dt(view.next_run, now) if view.enabled else "đang tắt"
    return fmt_dt(view.last_run, now), nxt, view.schedule_text


def overall_state(views: Sequence[FeatureView], paused: bool) -> tuple[str, str]:
    """(chữ, tông màu) cho trạng thái chung của app."""
    if any(v.status == Status.RUNNING for v in views):
        return "Đang thao tác", "running"
    if paused:
        return "Đang tạm dừng", "warn"
    if any(v.enabled and v.status in (Status.ERROR, Status.ALERT) for v in views):
        return "Chạy theo lịch, có lỗi", "error"
    if not any(v.enabled for v in views):
        return "Các chức năng đang tắt", "off"
    return "Đang chạy theo lịch", "ok"


def state_tile(views: Sequence[FeatureView], paused: bool) -> tuple[str, str, str]:
    """(chữ ngắn, dòng phụ, tông màu) cho ô Trạng thái ở trang Tổng quan."""
    if any(v.status == Status.RUNNING for v in views):
        return "Đang chạy", "đang thao tác", "running"
    if paused:
        return "Tạm dừng", "không tự chạy theo lịch", "warn"
    if any(v.enabled and v.status in (Status.ERROR, Status.ALERT) for v in views):
        return "Có lỗi", "vẫn chạy theo lịch, xem Nhật ký", "error"
    if not any(v.enabled for v in views):
        return "Đang tắt", "các chức năng đều tắt", "off"
    return "Bình thường", "đang chạy theo lịch", "ok"


def next_run_text(views: Sequence[FeatureView], paused: bool, now: datetime | None = None) -> str:
    if paused:
        return "Tạm dừng"
    runs = [v.next_run for v in views if v.enabled and v.next_run is not None]
    return fmt_dt(min(runs), now) if runs else "Ngoài giờ chạy"


def count_today(entries: Iterable[UserLogEntry], kinds: Iterable[str], today: date | None = None) -> int:
    today = today or date.today()
    wanted = set(kinds)
    return sum(1 for e in entries if e.event.kind in wanted and e.time.date() == today)


def log_row(entry: UserLogEntry, now: datetime | None = None) -> tuple[str, str, str]:
    """(giờ, loại, nội dung) cho một dòng ở trang Nhật ký."""
    from ..userlog import KIND_LABELS

    when = f"{entry.time:%H:%M:%S}" if entry.time.date() == (now or datetime.now()).date() else f"{entry.time:%d/%m %H:%M}"
    return when, KIND_LABELS[entry.event.kind], entry.event.title


def log_detail(entry: UserLogEntry) -> str:
    lines = [entry.event.title]
    if entry.event.step:
        lines.append(f"Bước lỗi: {entry.event.step}")
    if entry.event.advice:
        lines.append(f"Cách xử lý: {entry.event.advice}")
    return "\n".join(lines)


def filter_khoa(items: Sequence[KhoaSetting], query: str) -> list[KhoaSetting]:
    q = khoa_key(query)
    return [k for k in items if q in k.key] if q else list(items)


def khoa_meta(item: KhoaSetting) -> str:
    if item.source == "tay" and not item.seen_count:
        return "thêm tay, chưa thấy trong file eHospital"
    last = item.last_seen
    try:
        last = datetime.strptime(item.last_seen, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        pass
    return f"thấy lần cuối {last or '—'}, {item.seen_count} dòng thuốc"


def auto_print_summary(items: Sequence[KhoaSetting], printer_enabled: bool) -> str:
    on = sum(1 for k in items if k.auto_print)
    if not items:
        base = "Chưa có khoa nào. Bấm \"Quét khoa từ file eHospital\" hoặc thêm tay."
    else:
        base = f"{on}/{len(items)} khoa in tự động, {len(items) - on} khoa để DS in trên app web."
    if not printer_enabled:
        base += " In tự động đang tạm dừng nên app chưa in nhãn nào (bật trong trang In nhãn)."
    return base
