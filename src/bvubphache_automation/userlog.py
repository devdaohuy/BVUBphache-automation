"""Nhật ký cho dược sĩ: tiếng Việt dễ đọc, mỗi việc một dòng, lỗi thì ghi bước nào và cách xử lý.

Tách khỏi log kỹ thuật (logs/app-*.log, dành cho người phát triển):
  - logs/nhat-ky-YYYY-MM-DD.log: nhật ký dễ đọc;
  - màn hình "Nhật ký" của app hiện cùng nội dung này.

Không ghi agent key, tên bệnh nhân hay mã đơn vào đây.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime

USER_LOGGER = "bvub.nhatky"
USER_FILE_PREFIX = "nhat-ky"

OK = "ok"
INFO = "info"
WARN = "canh_bao"
ERROR = "loi"
KINDS = (OK, INFO, WARN, ERROR)

KIND_LABELS = {OK: "Xong", INFO: "Thông tin", WARN: "Cần để ý", ERROR: "Lỗi"}
KIND_LEVELS = {OK: logging.INFO, INFO: logging.INFO, WARN: logging.WARNING, ERROR: logging.ERROR}

ASK_ADMIN = "Nếu vẫn lỗi, báo người phụ trách app và gửi kèm nhật ký kỹ thuật."


@dataclass(frozen=True)
class UserEvent:
    kind: str
    title: str
    step: str = ""  # bước bị lỗi, ví dụ "Yêu cầu pha - bước 9/23: Bấm nút Xuất Excel"
    advice: str = ""  # cách xử lý
    feature: str = ""  # tên chức năng (dễ hiểu)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind không hợp lệ: {self.kind}")


def format_event(event: UserEvent, when: datetime) -> str:
    """Một mục nhật ký dạng chữ (ghi file). Dòng đầu là giờ, loại, nội dung; các dòng sau thụt vào."""
    lines = [f"{when:%H:%M:%S}  {KIND_LABELS[event.kind]:<9}  {event.title}"]
    pad = " " * 21
    if event.step:
        lines.append(f"{pad}Bước lỗi: {event.step}")
    if event.advice:
        lines.append(f"{pad}Cách xử lý: {event.advice}")
    return "\n".join(lines)


def user_event(kind: str, title: str, *, step: str = "", advice: str = "", feature: str = "") -> UserEvent:
    """Ghi một mục vào nhật ký dược sĩ (và cả log kỹ thuật, để đối chiếu)."""
    event = UserEvent(kind, " ".join(title.split()), step.strip(), advice.strip(), feature)
    text = event.title + (f" | Bước lỗi: {event.step}" if event.step else "")
    logging.getLogger(USER_LOGGER).log(KIND_LEVELS[kind], "[nhat-ky] %s", text, extra={"user_event": event})
    return event


PROGRESS_LOGGER = "bvubphache_automation.tien_do"


def progress(text: str) -> None:
    """Một dòng tiến độ cho cửa sổ trạng thái nhỏ (dược sĩ thấy), ví dụ "Đang gửi file Yêu cầu pha lên app web".

    Không vào nhật ký dược sĩ (khỏi dài), chỉ hiện ở cửa sổ nhỏ và log kỹ thuật (mức DEBUG). Viết bằng lời dễ
    hiểu, không có mã đơn, tên bệnh nhân, mã HTTP hay tên đường API.
    """
    logging.getLogger(PROGRESS_LOGGER).debug("%s", " ".join(text.split()), extra={"progress": True})


def for_pharmacist(record: logging.LogRecord) -> bool:
    """Dòng này dược sĩ được thấy ở cửa sổ trạng thái nhỏ: dòng tiến độ hoặc mục nhật ký dược sĩ."""
    return bool(getattr(record, "progress", False)) or _has_event(record)


class PharmacistLineFormatter(logging.Formatter):
    """Cửa sổ nhỏ: mục nhật ký hiện đúng câu dễ hiểu (bỏ tiền tố [nhat-ky]), dòng tiến độ giữ nguyên."""

    def format(self, record: logging.LogRecord) -> str:
        event = getattr(record, "user_event", None)
        if isinstance(event, UserEvent):
            return event.title
        return record.getMessage()


# ---------------------------------------------------------------- giải thích lỗi

# (mẫu tìm trong lỗi kỹ thuật, lý do dễ hiểu, cách xử lý). Mẫu đầu tiên khớp được dùng.
_ERROR_HINTS: tuple[tuple[str, str, str], ...] = (
    (
        r"không gửi file vì số lượng",
        "File có đơn bị lặp dòng thuốc hoặc cùng mã thuốc khác liều, app không gửi file này để tránh sai số lượng",
        "Xem các đơn có dấu ⚠ Số lượng ở trang Danh sách đơn, sửa trên eHospital rồi để app xuất lại file. "
        "App sẽ kiểm tra lại file mới.",
    ),
    (
        r"không thấy cửa sổ eHospital|không kết nối được cửa sổ eHospital",
        "Không thấy cửa sổ eHospital",
        "Mở eHospital, đăng nhập, để ở màn hình chính rồi bấm Chạy ngay.",
    ),
    (
        r"không thấy hộp thoại lưu file",
        "Hộp lưu file của eHospital không hiện ra",
        "Xem trên eHospital có hộp thông báo nào đang chờ bấm không, đóng nó rồi bấm Chạy ngay.",
    ),
    (
        r"không thấy control|không thấy cửa sổ khớp|ElementNotFound|ElementAmbiguous",
        "Không thấy nút cần bấm trên màn hình eHospital",
        "Đóng hộp thoại đang che (nếu có), đưa eHospital về màn hình chính và không dùng chuột trên máy này "
        "khi app đang chạy, rồi bấm Chạy ngay.",
    ),
    (
        r"không thấy file",
        "eHospital chưa lưu xong file Excel",
        "Xem trên eHospital có hộp thoại nào đang chờ bấm không. App sẽ tự thử lại lần sau.",
    ),
    (
        r"file lỗi",
        "File Excel xuất ra bị hỏng",
        "App đã cất file hỏng vào thư mục exports\\_loi và sẽ tự thử lại lần sau.",
    ),
    (
        r"agent key",
        "App web BVUBphache không nhận mã kết nối của máy này",
        "Báo người phụ trách app kiểm tra mã kết nối (file data\\agent_key.txt).",
    ),
    (
        r"không kết nối được worker|timed out|timeout",
        "Không kết nối được app web BVUBphache",
        "Kiểm tra mạng Internet của máy này. App sẽ tự gửi lại lần sau.",
    ),
    (
        r"worker báo lỗi|worker trả về",
        "App web BVUBphache báo lỗi khi nhận file",
        "App sẽ tự gửi lại lần sau. " + ASK_ADMIN,
    ),
    (
        r"không đọc được file|không mở được file Excel|loại file|Dòng 12|dòng hợp lệ",
        "Không đọc được file Excel của eHospital",
        "Có thể mẫu báo cáo trên eHospital đã đổi. Báo người phụ trách app.",
    ),
    (
        r"Thiếu thư viện|thiếu thư viện",
        "Bản cài của app thiếu thành phần",
        "Báo người phụ trách app cài lại bản mới.",
    ),
)


def explain_error(text: str) -> tuple[str, str]:
    """Đổi lỗi kỹ thuật thành (lý do dễ hiểu, cách xử lý)."""
    for pattern, reason, advice in _ERROR_HINTS:
        if re.search(pattern, text or "", re.IGNORECASE):
            return reason, advice
    return "Có lỗi khi chạy", "Bấm Chạy ngay để thử lại. " + ASK_ADMIN


# ---------------------------------------------------------------- nơi nhận nhật ký


@dataclass(frozen=True)
class UserLogEntry:
    seq: int
    time: datetime
    event: UserEvent


class UserLogHandler(logging.Handler):
    """Giữ các mục nhật ký dược sĩ gần nhất để màn hình hiển thị."""

    def __init__(self, capacity: int = 1000):
        super().__init__(logging.DEBUG)
        self._entries: deque[UserLogEntry] = deque(maxlen=capacity)
        self._seq = 0
        self._guard = threading.Lock()
        self.addFilter(_has_event)

    def emit(self, record: logging.LogRecord) -> None:
        event = getattr(record, "user_event", None)
        if not isinstance(event, UserEvent):
            return
        with self._guard:
            self._seq += 1
            self._entries.append(UserLogEntry(self._seq, datetime.fromtimestamp(record.created), event))

    def since(self, seq: int) -> list[UserLogEntry]:
        with self._guard:
            return [e for e in self._entries if e.seq > seq]


class UserEventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event = getattr(record, "user_event", None)
        if isinstance(event, UserEvent):
            return format_event(event, datetime.fromtimestamp(record.created))
        return super().format(record)


def _has_event(record: logging.LogRecord) -> bool:
    return isinstance(getattr(record, "user_event", None), UserEvent)


def has_user_event(record: logging.LogRecord) -> bool:
    return _has_event(record)
