"""Chữ hiển thị cho trang Danh sách đơn pha chế và Thuốc pha chế (không cần tkinter, để kiểm tra tự động)."""

from __future__ import annotations

from datetime import datetime

from ..worker.fe_parser import js_num_str
from .store import DrugSummary, LineRecord, OrderSummary

# Biểu tượng trạng thái (ký tự Unicode có sẵn trong phông Windows).
ICON_YC = "✓ YC"
ICON_DP = "✓ ĐP"
ICON_SENT = "☁ Gửi"
ICON_SENT_TEST = "☁ Thử"
ICON_SENT_UNKNOWN = "☁ Gửi?"
ICON_PARTIAL = "◐ Gửi"
ICON_NOT_SENT = "○ Chưa gửi"
ICON_WEB_NEW = "★ Mới"
ICON_PRINTED = "⎙ In"
ICON_ISSUE = "⚠"

LEGEND = (
    f"{ICON_YC}: có trong file Yêu cầu pha    {ICON_DP}: có trong file Đã pha    "
    f"{ICON_SENT}: đã gửi lên app web    {ICON_SENT_TEST}: gửi lên bản thử (staging)    {ICON_NOT_SENT}    "
    f"{ICON_WEB_NEW}: app web tạo đơn mới từ lần gửi của app    {ICON_ISSUE}: có trường trống    "
    f"{ICON_PRINTED}: đã in nhãn (chưa có, app chưa in nhãn theo đơn)"
)
# Chú thích ngắn, xếp trên một hàng: (ký hiệu, nghĩa, tông màu)
LEGEND_ITEMS = (
    (ICON_YC, "Yêu cầu pha", "running"),
    (ICON_DP, "Đã pha", "ok"),
    (ICON_SENT, "đã gửi app web", "ok"),
    (ICON_SENT_TEST, "gửi bản thử", "warn"),
    (ICON_NOT_SENT, "", "off"),
    (ICON_WEB_NEW, "web tạo đơn mới", "running"),
    (ICON_ISSUE, "có trường trống", "warn"),
    (ICON_PRINTED, "đã in nhãn (chưa có)", "off"),
)
PRINT_NOT_AVAILABLE = "Chưa có: app chưa in nhãn theo đơn (in tự động là giai đoạn 4). Nhãn hiện vẫn in trên app web."

ALL_DAYS = "Tất cả ngày"
ALL_KHOA = "Tất cả khoa"
FORMAT_LABELS = {"YEU_CAU_PHA": "Yêu cầu pha", "DA_PHA": "Đã pha"}


def num(value: float | None) -> str:
    if value is None:
        return ""
    return js_num_str(value).replace(".", ",")


def day_text(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso or "(không có ngày)"


def day_option(iso: str, count: int) -> str:
    return f"{day_text(iso)} ({count} đơn)"


def stamp_text(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso


def sent_icon(worker: str | None) -> str:
    if worker is None or worker == "":
        return ICON_SENT_UNKNOWN
    return ICON_SENT_TEST if "staging" in worker.lower() else ICON_SENT


def order_status(o: OrderSummary) -> str:
    parts = []
    if o.yc_lines:
        parts.append(ICON_YC)
    if o.dp_lines:
        parts.append(ICON_DP)
    if o.sent_lines == 0:
        parts.append(ICON_NOT_SENT)
    elif o.sent_lines < o.lines:
        parts.append(ICON_PARTIAL)
    else:
        parts.append(ICON_SENT_UNKNOWN if o.unknown_worker else sent_icon(o.sent_worker))
    if o.web_created:
        parts.append(ICON_WEB_NEW)
    if o.printed_lines:
        parts.append(ICON_PRINTED)
    if o.issue_lines:
        parts.append(f"{ICON_ISSUE} {o.issue_lines}")
    return "  ".join(parts)


def order_time(o: OrderSummary) -> str:
    """Ngày y lệnh như trong file (có giờ), không có thì ngày đã chuẩn hóa."""
    text = o.ngay_y_lenh_text
    if text:
        return text[:16] if len(text) > 16 else text
    return day_text(o.ngay_y_lenh) if o.ngay_y_lenh else ""


def line_text(line: LineRecord) -> str:
    """Dòng phụ: tên thuốc và thông tin chính."""
    parts = [line.ten_thuoc or line.ten_thuoc_goc or "(không có tên thuốc)"]
    amount = " ".join(p for p in (num(line.lieu_dung), line.don_vi) if p)
    if amount:
        parts.append(amount)
    if line.hoat_chat_goc:
        parts.append(line.hoat_chat_goc)
    if line.ma_thuoc:
        parts.append(f"mã dược {line.ma_thuoc}")
    if line.so_lo:
        parts.append(f"lô {line.so_lo}")
    if line.han_dung:
        parts.append(f"HD {day_text(line.han_dung)}")
    return "  ·  ".join(parts)


def line_status(line: LineRecord) -> str:
    parts = []
    if line.sent_at:
        parts.append(sent_icon(line.sent_worker))
    else:
        parts.append(ICON_NOT_SENT)
    if line.printed_at:
        parts.append(ICON_PRINTED)
    if line.issues:
        parts.append(f"{ICON_ISSUE} {len(line.issues)}")
    return "  ".join(parts)


def line_source(line: LineRecord) -> str:
    label = FORMAT_LABELS.get(line.format, line.format)
    if line.format == "DA_PHA" and line.ngay_pha:
        return f"{label} {day_text(line.ngay_pha)[:5]}"
    return label


def _sent_sentence(sent_at: str | None, worker: str | None, job_id: str | None) -> str:
    if not sent_at:
        return "Chưa gửi lên app web (app đang chạy thử hoặc chưa tới lượt gửi)."
    where = worker or "không rõ máy chủ (bản app cũ chưa ghi máy chủ)"
    if worker and "staging" in worker.lower():
        where += " (bản thử)"
    text = f"Đã gửi lên app web lúc {stamp_text(sent_at)}, máy chủ {where}"
    if job_id:
        text += f", lần nhập {job_id}"
    return text + "."


def order_detail(o: OrderSummary, lines: list[LineRecord]) -> str:
    head = [
        f"Đơn {o.ma_don or '(không có mã đơn)'}  ·  {o.ten_bn or '(không có tên bệnh nhân)'}  ·  mã BN {o.ma_bn or '(trống)'}",
        f"Khoa: {o.khoa or '(trống)'}    Ngày y lệnh: {order_time(o) or '(trống)'}",
        f"Có trong file: {'Yêu cầu pha ' if o.yc_lines else ''}{'Đã pha' if o.dp_lines else ''}".rstrip(),
        f"Gửi lên app web: {o.sent_lines}/{o.lines} dòng thuốc"
        + (f", máy chủ {o.sent_worker}" if o.sent_worker else "")
        + (". App web tạo đơn này mới từ lần gửi của app." if o.web_created else "."),
        f"In nhãn: {PRINT_NOT_AVAILABLE if not o.printed_lines else f'{o.printed_lines} dòng đã in'}",
        f"App thấy lần đầu {stamp_text(o.first_seen)}, lần cuối {stamp_text(o.last_seen)}.",
    ]
    if o.issue_lines:
        head.append(f"⚠ {o.issue_lines} dòng thuốc có trường trống hoặc không đọc được (ghi ở từng dòng bên dưới).")
    body = []
    for i, line in enumerate(lines, 1):
        body.append("")
        body.append(f"── Dòng {i}: {line_source(line)}  ·  {line.ten_thuoc}")
        body.extend(line_detail_lines(line))
    return "\n".join(head + body)


def line_detail_lines(line: LineRecord) -> list[str]:
    out = []
    if line.issues:
        out.append("   ⚠ " + "; ".join(line.issues))
    out.append("   " + _sent_sentence(line.sent_at, line.sent_worker, line.sent_job_id))
    width = max((len(h) for h, _ in line.raw), default=0)
    for header, value in line.raw:
        out.append(f"   {header.ljust(width)}  {value if value != '' else '(trống)'}")
    if not line.raw:
        out.append("   (không có dữ liệu gốc của dòng này)")
    out.append(
        f"   Tên thuốc trên app web: {line.ten_thuoc}    File gần nhất: {line.file_name or '(không rõ)'}"
        f"    Thấy trong {line.seen_count} file, lần đầu {stamp_text(line.first_seen)}"
    )
    return out


def line_detail(line: LineRecord) -> str:
    return "\n".join([f"{line_source(line)}  ·  {line.ten_thuoc}", *line_detail_lines(line)])


def drug_row(d: DrugSummary) -> tuple[str, ...]:
    return (
        d.ma_thuoc,
        d.ten_thuoc or "(không có tên)",
        d.hoat_chat,
        d.don_vi,
        str(d.orders),
        num(d.yc_total) if d.yc_total else "",
        num(d.dp_total) if d.dp_total else "",
        str(d.lots) if d.lots else "",
        day_text(d.last_day) if d.last_day else "",
    )


def drug_detail(d: DrugSummary, extra: dict) -> str:
    out = [
        f"{d.ten_thuoc}  ·  mã dược {d.ma_thuoc or '(trống)'}",
        f"Hoạt chất - hàm lượng: {d.hoat_chat or '(trống)'}    Đơn vị: {d.don_vi or '(trống)'}",
        f"{d.orders} đơn, {d.lines} dòng thuốc, từ {day_text(d.first_day)} đến {day_text(d.last_day)}.",
        f"Tổng số lượng yêu cầu pha: {num(d.yc_total)}    Tổng số lượng đã pha (xuất): {num(d.dp_total)}",
        "",
        "Tên trong eHospital: " + ("; ".join(d.names) if d.names else "(trống)"),
    ]
    lots = extra.get("lots") or []
    if lots:
        out.append("")
        out.append("Số lô (file Đã pha):")
        for so_lo, han_dung, orders, sl in lots:
            out.append(f"   {so_lo}  ·  HD {day_text(han_dung) if han_dung else '(trống)'}  ·  {orders} đơn  ·  SL {num(sl)}")
    khoa = extra.get("khoa") or []
    if khoa:
        out.append("")
        out.append("Theo khoa:")
        for name, orders in khoa:
            out.append(f"   {name or '(không có khoa)'}: {orders} đơn")
    return "\n".join(out)


# ---------------------------------------------------------------- bố cục một hàng ngang (bản 0.6)
# Mỗi giá trị nằm ở cột riêng, không gộp chữ và không xuống dòng.

EMPTY = "(trống)"


def line_cells(line: LineRecord) -> dict[str, str]:
    """Các cột của dòng thuốc trong bảng Danh sách đơn."""
    lot = line.so_lo
    if line.han_dung:
        lot = f"{lot} · HD {day_text(line.han_dung)}" if lot else f"HD {day_text(line.han_dung)}"
    return {
        "ten": line.ten_thuoc or line.ten_thuoc_goc or "(không có tên thuốc)",
        "sl": " ".join(p for p in (num(line.lieu_dung), line.don_vi) if p),
        "hc": line.hoat_chat_goc,
        "ma_duoc": line.ma_thuoc,
        "lo": lot,
    }


def order_strip(o: OrderSummary) -> list[tuple[str, str, str]]:
    """Dải thông tin đơn ở khung chi tiết: (nhãn, giá trị, tông màu)."""
    files = " + ".join(x for x in ("Yêu cầu pha" if o.yc_lines else "", "Đã pha" if o.dp_lines else "") if x)
    if o.sent_lines == 0:
        sent, sent_tone = f"chưa gửi (0/{o.lines})", "off"
    else:
        sent = f"{o.sent_lines}/{o.lines} dòng"
        if o.sent_worker:
            sent += " · bản thử" if "staging" in o.sent_worker.lower() else ""
        sent_tone = "ok" if o.sent_lines == o.lines else "warn"
    items = [
        ("Mã đơn", o.ma_don or EMPTY, "running"),
        ("Bệnh nhân", o.ten_bn or EMPTY, "off"),
        ("Mã BN", o.ma_bn or EMPTY, "off"),
        ("Khoa", o.khoa or EMPTY, "off"),
        ("Ngày y lệnh", order_time(o) or EMPTY, "off"),
        ("File", files or EMPTY, "running"),
        ("Gửi app web", sent, sent_tone),
        ("In nhãn", f"{o.printed_lines} dòng" if o.printed_lines else "chưa có", "ok" if o.printed_lines else "off"),
    ]
    if o.issue_lines:
        items.append(("Trường trống", f"{o.issue_lines} dòng", "warn"))
    return items


def order_note(o: OrderSummary) -> str:
    text = f"App thấy đơn lần đầu {stamp_text(o.first_seen)}, lần cuối {stamp_text(o.last_seen)}."
    if o.web_created:
        text += " App web tạo đơn này mới từ lần gửi của app."
    return text


def line_note(line: LineRecord) -> str:
    return (
        f"{_sent_sentence(line.sent_at, line.sent_worker, line.sent_job_id)}  File gần nhất: {line.file_name or '(không rõ)'}, "
        f"thấy trong {line.seen_count} file, lần đầu {stamp_text(line.first_seen)}."
    )


def _sent_cell(line: LineRecord) -> str:
    if not line.sent_at:
        return ICON_NOT_SENT
    return f"{sent_icon(line.sent_worker)} {stamp_text(line.sent_at)}"


def detail_table(lines: list[LineRecord]) -> tuple[list[str], list[list[str]], list[bool]]:
    """Bảng chi tiết: mỗi dòng thuốc một hàng, mỗi cột Excel một cột (giữ thứ tự cột trong file).

    Trả về (tên cột, các hàng, hàng nào có trường trống).
    """
    headers: list[str] = []
    for line in lines:
        for h, _v in line.raw:
            if h not in headers:
                headers.append(h)
    columns = ["#", "Nguồn", "Gửi app web", *headers, "Trường trống / lỗi"]
    rows, flags = [], []
    for i, line in enumerate(lines, 1):
        values = dict(line.raw)
        cells = [str(i), line_source(line), _sent_cell(line)]
        for h in headers:
            v = values.get(h)
            cells.append("—" if v is None else (v if v != "" else EMPTY))
        cells.append("; ".join(line.issues))
        rows.append([" ".join(c.split()) for c in cells])
        flags.append(bool(line.issues))
    return columns, rows, flags


def drug_strip(d: DrugSummary) -> list[tuple[str, str, str]]:
    period = day_text(d.first_day) if d.first_day == d.last_day else f"{day_text(d.first_day)} → {day_text(d.last_day)}"
    return [
        ("Mã dược", d.ma_thuoc or EMPTY, "running"),
        ("Thuốc", d.ten_thuoc or EMPTY, "off"),
        ("Hoạt chất - hàm lượng", d.hoat_chat or EMPTY, "off"),
        ("Đơn vị", d.don_vi or EMPTY, "off"),
        ("Số đơn", f"{d.orders} đơn · {d.lines} dòng", "running"),
        ("SL yêu cầu", num(d.yc_total) or "0", "off"),
        ("SL đã pha", num(d.dp_total) or "0", "ok" if d.dp_total else "off"),
        ("Thời gian", period, "off"),
    ]


def drug_names(d: DrugSummary) -> str:
    return "Tên trong eHospital: " + ("; ".join(d.names) if d.names else EMPTY)


def lot_rows(extra: dict) -> list[tuple[str, str, str, str]]:
    return [
        (so_lo or EMPTY, day_text(han_dung) if han_dung else EMPTY, str(orders), num(sl))
        for so_lo, han_dung, orders, sl in (extra.get("lots") or [])
    ]


def khoa_rows(extra: dict) -> list[tuple[str, str]]:
    return [(name or "(không có khoa)", str(orders)) for name, orders in (extra.get("khoa") or [])]
