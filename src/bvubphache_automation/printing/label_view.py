"""Chữ trạng thái in nhãn của từng đơn cho trang "In nhãn" (bản 0.8). Không phụ thuộc tkinter, để test được."""

from __future__ import annotations

from typing import Any

from . import auto_print as ap

# (chữ, tông màu theme.TONES: ok | running | warn | error | off)
STATE_TEXT = {
    ap.PRINTED: ("Đã in", "ok"),
    ap.WEB_PRINTED: ("Web đã in, app bỏ qua", "off"),
    ap.BLOCKED: ("Bị chặn: trùng hoạt chất", "error"),
    ap.MANUAL: ("Cần in tay trên web", "warn"),
    ap.FAILED: ("Máy in lỗi, chưa in", "error"),
    ap.UNSURE: ("Chưa rõ đã in chưa, DS kiểm tra", "warn"),
    ap.PRINTING: ("Đang in", "running"),
    "retry": ("Máy in lỗi, sẽ thử lại", "warn"),
    ap.WEB_OTHER: ("Web không ở trạng thái Đợi, app không in", "off"),
}


def label_status(
    job: Any | None,
    stt: str,
    dich_vu: bool | None,
    khoa_on: bool,
    printing_on: bool,
    printer_ready: bool = True,
    waiting_da_pha: bool = False,
) -> tuple[str, str]:
    """Trạng thái một đơn: (chữ, tông màu). Bản 0.9: không chờ nhập STT / dịch vụ."""
    if job is not None and job["state"] in STATE_TEXT:
        text, tone = STATE_TEXT[job["state"]]
        if job["state"] == ap.PRINTED and not job["reported_at"]:
            text = "Đã in, chưa báo được web"
            tone = "warn"
        return text, tone
    if not khoa_on:
        return "Khoa không bật in tự động", "off"
    if waiting_da_pha:
        return "Chờ file Đã pha (để có số lô, hạn dùng)", "off"
    if not printing_on:
        return "Sẵn sàng (in tự động đang tạm dừng)", "off"
    if not printer_ready:
        return "Chờ máy in sẵn sàng", "warn"
    return "Chờ tra web rồi in", "running"


# Bộ lọc trang In nhãn (anh Huy 23/12): Tất cả, Yêu cầu, Đã pha, In nhãn, Không in nhãn.
FILTER_ALL = "tat_ca"
FILTER_YEU_CAU = "yeu_cau"
FILTER_DA_PHA = "da_pha"
FILTER_PRINT = "in_nhan"
FILTER_NO_PRINT = "khong_in"
FILTERS = (
    (FILTER_ALL, "Tất cả"),
    (FILTER_YEU_CAU, "Yêu cầu"),
    (FILTER_DA_PHA, "Đã pha"),
    (FILTER_PRINT, "In nhãn"),
    (FILTER_NO_PRINT, "Không in nhãn"),
)
# Đơn app không in: web đã in / không ở trạng thái Đợi, bị chặn, cần in tay, máy in lỗi nhiều lần.
NO_PRINT_STATES = {ap.WEB_PRINTED, ap.WEB_OTHER, ap.BLOCKED, ap.MANUAL, ap.FAILED}


def will_print(job: Any | None, plan_ok: bool, blocked: bool, khoa_on: bool) -> bool:
    """Đơn thuộc nhóm "In nhãn": app đã in (hoặc đã gửi lệnh in) hoặc sẽ tự in khi đủ điều kiện.
    Nhóm "Không in nhãn": app không in đơn này (khoa không bật in, bị chặn, cần in tay, web đã in...)."""
    if job is not None:
        return job["state"] not in NO_PRINT_STATES
    return khoa_on and plan_ok and not blocked


def matches_filter(kind: str, da_pha: bool, prints: bool) -> bool:
    if kind == FILTER_YEU_CAU:
        return not da_pha
    if kind == FILTER_DA_PHA:
        return da_pha
    if kind == FILTER_PRINT:
        return prints
    if kind == FILTER_NO_PRINT:
        return not prints
    return True


def time_text(iso: str | None) -> str:
    """'2026-12-18T16:30:05+07:00' -> '16:30'."""
    if not iso or len(iso) < 16:
        return ""
    return iso[11:16]
