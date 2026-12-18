"""Chữ hiển thị cho trang Danh sách đơn pha chế và Thuốc pha chế (không cần tkinter, để kiểm tra tự động)."""

from __future__ import annotations

from datetime import datetime

from ..worker.fe_parser import js_num_str
from .store import DrugSummary, LineRecord, OrderSummary

# Nhãn trạng thái: (ký hiệu, chữ, tông màu). Bảng vẽ mỗi nhãn thành ô màu (ui/badges.py) giống dòng chú thích,
# vì ttk.Treeview không tô màu riêng từng chữ trong một ô (bản 0.6 hiện ký hiệu màu đen).
Badge = tuple[str, str, str]
B_YC: Badge = ("✓", "YC", "running")
B_DP: Badge = ("✓", "ĐP", "ok")
B_SENT: Badge = ("☁", "Gửi", "ok")
B_SENT_TEST: Badge = ("☁", "Thử", "warn")
# Bản app trước 0.5 không ghi gửi lên web nào (web thật hay bản thử), chỉ biết là đã gửi.
B_SENT_UNKNOWN: Badge = ("☁", "Đã gửi", "off")
B_PARTIAL: Badge = ("◐", "Gửi một phần", "warn")
B_NOT_SENT: Badge = ("○", "Chưa gửi", "off")
B_WEB_NEW: Badge = ("★", "Mới", "running")
B_PRINTED: Badge = ("⎙", "In", "ok")
B_ISSUE: Badge = ("⚠", "", "warn")
# Đơn có hai dòng thuốc giống hệt nhau, hoặc cùng mã thuốc khác liều (bản 0.7, xem worker/quantity_checks.py).
B_QTY: Badge = ("⚠", "Số lượng", "error")
QTY_PREFIX = "Số lượng:"
# Tra trên app web (bản 0.7.3): đơn đã có / chưa có trên app web. Chưa tra thì không hiện nhãn.
B_WEB_YES: Badge = ("✓", "Có trên web", "ok")
B_WEB_NO: Badge = ("✗", "Chưa có trên web", "warn")


def badge_text(b: Badge) -> str:
    return f"{b[0]} {b[1]}".strip()


def badges_text(badges: list[Badge]) -> str:
    return "  ".join(badge_text(b) for b in badges)


def issue_badge(n: int) -> Badge:
    return (B_ISSUE[0], str(n), B_ISSUE[2])


ICON_YC = badge_text(B_YC)
ICON_DP = badge_text(B_DP)
ICON_SENT = badge_text(B_SENT)
ICON_SENT_TEST = badge_text(B_SENT_TEST)
ICON_SENT_UNKNOWN = badge_text(B_SENT_UNKNOWN)
ICON_PARTIAL = badge_text(B_PARTIAL)
ICON_NOT_SENT = badge_text(B_NOT_SENT)
ICON_WEB_NEW = badge_text(B_WEB_NEW)
ICON_PRINTED = badge_text(B_PRINTED)
ICON_ISSUE = B_ISSUE[0]

LEGEND = (
    f"{ICON_YC}: có trong file Yêu cầu pha    {ICON_DP}: có trong file Đã pha    "
    f"{ICON_SENT}: đã gửi lên app web    {ICON_SENT_TEST}: gửi lên bản thử (staging)    "
    f"{ICON_SENT_UNKNOWN}: đã gửi, bản app cũ không ghi gửi lên đâu    {ICON_NOT_SENT}    "
    f"{ICON_WEB_NEW}: app web tạo đơn mới từ lần gửi của app    {ICON_ISSUE}: có trường trống    "
    f"{ICON_PRINTED}: đã in nhãn (chưa có, app chưa in nhãn theo đơn)"
)
# Chú thích ngắn, xếp trên một hàng: (nhãn, nghĩa). Màu lấy từ chính nhãn nên luôn khớp với bảng.
LEGEND_ITEMS: tuple[tuple[Badge, str], ...] = (
    (B_YC, "Yêu cầu pha"),
    (B_DP, "Đã pha"),
    (B_SENT, "đã gửi web"),
    (B_SENT_TEST, "gửi bản thử"),
    (B_SENT_UNKNOWN, "chưa rõ gửi lên đâu"),
    (B_NOT_SENT, ""),
    (B_WEB_YES, "app web có đơn này"),
    (B_WEB_NO, "app web chưa có"),
    (B_WEB_NEW, "web tạo đơn mới"),
    (issue_badge(1), "dòng có trường trống"),
    (B_QTY, "trùng dòng / khác liều"),
    (B_PRINTED, "đã in nhãn (chưa có)"),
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


def sent_badge(worker: str | None) -> Badge:
    if worker is None or worker == "":
        return B_SENT_UNKNOWN
    return B_SENT_TEST if "staging" in worker.lower() else B_SENT


def sent_icon(worker: str | None) -> str:
    return badge_text(sent_badge(worker))


def order_badges(o: OrderSummary) -> list[Badge]:
    parts: list[Badge] = []
    if o.yc_lines:
        parts.append(B_YC)
    if o.dp_lines:
        parts.append(B_DP)
    if o.sent_lines == 0:
        parts.append(B_NOT_SENT)
    elif o.sent_lines < o.lines:
        parts.append(B_PARTIAL)
    else:
        parts.append(B_SENT_UNKNOWN if o.unknown_worker else sent_badge(o.sent_worker))
    web = web_badge(o)
    if web is not None:
        parts.append(web)
    if o.web_created:
        parts.append(B_WEB_NEW)
    if o.printed_lines:
        parts.append(B_PRINTED)
    if o.qty_lines:
        parts.append(B_QTY)
    if o.issue_lines:
        parts.append(issue_badge(o.issue_lines))
    return parts


def web_badge(o: OrderSummary) -> Badge | None:
    if o.web_found is None:
        return None
    return B_WEB_YES if o.web_found else B_WEB_NO


def web_text(o: OrderSummary) -> tuple[str, str]:
    """Ô "Trên app web" ở khung chi tiết: (chữ, tông màu)."""
    if o.web_found is None:
        return "chưa tra", "off"
    if not o.web_found:
        return f"chưa có (tra lúc {clock_text(o.web_checked_at)})", "warn"
    text = "có"
    if o.web_trang_thai:
        text += f" · {o.web_trang_thai}"
    if o.web_so_lan_in:
        text += f" · in nhãn {o.web_so_lan_in} lần"
    return text, "ok"


def clock_text(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%H:%M")
    except ValueError:
        return iso


def web_status_text(checked_at: str, worker: str, error: str) -> str:
    """Dòng trạng thái đầu trang: lần tra app web gần nhất."""
    where = "app web bản thử" if "staging" in (worker or "").lower() else "app web"
    err_at, _, _ = (error or "").partition("|")
    if err_at and (not checked_at or err_at >= checked_at):
        return f"Không tra được {where} lúc {clock_text(err_at)}, app sẽ tra lại"
    if checked_at:
        return f"Tra {where} lúc {clock_text(checked_at)}"
    return "Chưa tra app web (chỉ tra khi app gửi đơn thật)"


def order_status(o: OrderSummary) -> str:
    return badges_text(order_badges(o))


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


def line_badges(line: LineRecord, order: OrderSummary | None = None) -> list[Badge]:
    """Nhãn của một dòng thuốc. Khi biết đơn của nó: chỉ hiện chuyện gửi nếu dòng này khác cả đơn
    (đơn gửi một phần), để bảng không lặp "đã gửi" ở mọi dòng thuốc."""
    parts: list[Badge] = []
    partial = order is None or 0 < order.sent_lines < order.lines
    if partial:
        parts.append(sent_badge(line.sent_worker) if line.sent_at else B_NOT_SENT)
    if line.printed_at and (order is None or order.printed_lines < order.lines):
        parts.append(B_PRINTED)
    qty = [i for i in line.issues if i.startswith(QTY_PREFIX)]
    if qty:
        parts.append(B_QTY)
    if len(line.issues) > len(qty):
        parts.append(issue_badge(len(line.issues) - len(qty)))
    return parts


def quantity_issue_text(kind: str, raw_indexes: list[int], detail: str) -> str:
    """Lời ghi vào cột "Trường trống / lỗi" của dòng thuốc (chỉ trên màn hình máy này)."""
    rows = ", ".join(str(n) for n in raw_indexes)
    if kind == "dong_giong_het":
        return f"{QTY_PREFIX} {len(raw_indexes)} dòng giống hệt nhau (dòng Excel {rows}), app web chỉ giữ 1 dòng; {detail}"
    return f"{QTY_PREFIX} cùng mã thuốc khác liều trong đơn (dòng Excel {rows}); {detail}"


def line_status(line: LineRecord, order: OrderSummary | None = None) -> str:
    return badges_text(line_badges(line, order))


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
        f"Trên app web: {web_text(o)[0]}",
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
        ("Trên app web", *web_text(o)),
        ("In nhãn", f"{o.printed_lines} dòng" if o.printed_lines else "chưa có", "ok" if o.printed_lines else "off"),
    ]
    if o.issue_lines:
        items.append(("Trường trống", f"{o.issue_lines} dòng", "warn"))
    if o.qty_lines:
        items.append(("Số lượng", f"{o.qty_lines} dòng cần xem", "error"))
    return items


def order_note(o: OrderSummary) -> str:
    text = f"App thấy đơn lần đầu {stamp_text(o.first_seen)}, lần cuối {stamp_text(o.last_seen)}."
    if o.web_created:
        text += " App web tạo đơn này mới từ lần gửi của app."
    if o.web_found is False:
        text = ("App web chưa có đơn này. Nếu đơn đã gửi rồi mà vẫn chưa có, mở trang Nhật ký xem có lỗi gửi không. "
                + text)
    if o.qty_lines:
        text = (f"Đơn có {o.qty_lines} dòng có thể sai số lượng trên app web (hai dòng giống hệt nhau, hoặc cùng mã "
                "thuốc khác liều). App không gửi file có đơn này; sửa trong eHospital rồi xuất lại. ") + text
    return text


def line_note(line: LineRecord) -> str:
    qty = [str(i)[len(QTY_PREFIX):].strip() for i in line.issues if str(i).startswith(QTY_PREFIX)]
    if qty:
        return "Số lượng: " + "; ".join(qty) + "."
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
