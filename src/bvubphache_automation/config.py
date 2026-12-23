"""Đọc và kiểm tra file cấu hình config.toml."""

from __future__ import annotations

import re
import shutil
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

from .paths import resource_dir

CRITERIA_KEYS = frozenset({"title", "title_re", "auto_id", "control_type", "class_name", "found_index"})
COMMON_KEYS = frozenset({"action", "optional", "timeout", "note"})

# Mỗi loại bước được phép có thêm những khóa nào (ngoài COMMON_KEYS).
ACTION_KEYS: dict[str, frozenset[str]] = {
    "focus": frozenset(),
    "click": CRITERIA_KEYS | {"window_title_re", "method"},
    "select": CRITERIA_KEYS | {"window_title_re"},
    "type": CRITERIA_KEYS | {"window_title_re", "value"},
    "key": frozenset({"window_title_re", "value"}),
    "wait": frozenset({"seconds"}),
    "wait_for": CRITERIA_KEYS | {"window_title_re"},
    "save_dialog": frozenset({"window_title_re", "filename_auto_id", "save_auto_id"}),
    "pick_latest_file": frozenset({"source_dir", "pattern"}),
    "dismiss": frozenset({"window_title_re", "button_title_re"}),
}
NEEDS_CRITERIA = frozenset({"click", "select", "type", "wait_for"})


class ConfigError(Exception):
    """File cấu hình sai."""


@dataclass(frozen=True)
class Step:
    action: str
    params: dict[str, Any]
    optional: bool = False
    timeout: float | None = None
    note: str = ""

    @property
    def criteria(self) -> dict[str, Any]:
        return {k: v for k, v in self.params.items() if k in CRITERIA_KEYS}

    def describe(self) -> str:
        crit = ", ".join(f"{k}={v!r}" for k, v in self.criteria.items())
        return f"{self.action}({crit})" if crit else self.action

    def label(self) -> str:
        """Tên bước dễ đọc cho người dùng: ghi chú (note) nếu có, không thì mô tả kỹ thuật."""
        return self.note or self.describe()


@dataclass(frozen=True)
class ExportTarget:
    key: str
    name: str
    file_prefix: str
    file_ext: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class ScheduleConfig:
    interval_minutes: float
    active_days: frozenset[int]
    active_from: time
    active_to: time


@dataclass(frozen=True)
class AppSection:
    export_dir: str = "exports"
    log_dir: str = "logs"
    log_keep_days: int = 30
    log_level: str = "INFO"
    start_paused: bool = False
    # Cửa sổ nhỏ luôn nằm trên cùng, báo app đang chạy và bước đang làm. "off" = không hiện.
    status_window: str = "top-right"
    # true = chỉ hiện khi app đang thao tác (và 15 giây sau khi xong); false = luôn hiện.
    status_window_only_running: bool = True
    # Phím tắt bật/tắt "Lấy file Excel từ eHospital", bấm được cả khi đang ở eHospital. "" = không dùng.
    hotkey_export: str = "ctrl+alt+e"


STATUS_WINDOW_POSITIONS = ("top-right", "bottom-right", "top-left", "bottom-left", "off")


@dataclass(frozen=True)
class EhospitalSection:
    main_window_title_re: str = ""
    timeout_seconds: float = 20
    step_delay_seconds: float = 0.5


@dataclass(frozen=True)
class EhosExportSection:
    enabled: bool = True
    schedule: ScheduleConfig = field(
        default_factory=lambda: ScheduleConfig(5, frozenset({1, 2, 3, 4, 5, 6}), time(7, 0), time(17, 0))
    )
    keep_days: int = 7
    retries: int = 1
    max_failures_before_alert: int = 2
    file_timeout_seconds: float = 60
    min_file_bytes: int = 512
    skip_unchanged: bool = True
    targets: tuple[ExportTarget, ...] = ()


IMPORT_FORMATS = ("YEU_CAU_PHA", "DA_PHA")
IMPORT_MODES = ("dry_run", "send")


@dataclass(frozen=True)
class WorkerImportSection:
    enabled: bool = False
    # "dry_run": chỉ đọc file và ghi log, không gửi. "send": gửi lên worker.
    mode: str = "dry_run"
    base_url: str = ""
    agent_key_file: str = "data/agent_key.txt"
    schedule: ScheduleConfig = field(
        default_factory=lambda: ScheduleConfig(1, frozenset({1, 2, 3, 4, 5, 6}), time(7, 0), time(17, 30))
    )
    request_timeout_seconds: float = 30
    poll_timeout_seconds: float = 90
    poll_interval_seconds: float = 3
    keep_days: int = 30
    max_failures_before_alert: int = 2
    # true = file có hai dòng thuốc giống hệt nhau, hoặc cùng mã thuốc khác liều trong cùng một đơn thì không gửi,
    # ghi nhật ký và nhờ worker báo Telegram (bản 0.7). false = vẫn gửi, chỉ ghi cảnh báo.
    block_quantity_issues: bool = True
    # Tra trên app web xem đơn nào đã có (bản 0.7.3): chỉ khi mode = "send", mỗi lookup_minutes phút,
    # các đơn của lookup_days ngày y lệnh gần nhất. Chỉ đọc, không đổi gì trên app web.
    lookup_web: bool = True
    lookup_minutes: int = 5
    lookup_days: int = 3
    # key màn hình bên [ehos_export.targets] -> loại file trên worker
    formats: tuple[tuple[str, str], ...] = (("yeu_cau", "YEU_CAU_PHA"), ("da_pha", "DA_PHA"))


@dataclass(frozen=True)
class LabelPrinterSection:
    # Bật in nhãn tự động (bản 0.8): false = app vẫn dựng nhãn để xem trước nhưng không in, không báo web.
    # In thử chạy được dù đang tắt.
    enabled: bool = False
    # Bản 0.9 (anh Huy 23/12): in luôn khi có đơn, không chờ nhập STT / dịch vụ (ô trống trên nhãn nếu chưa nhập).
    # Khóa require_stt / require_dich_vu cũ trong config.toml không còn dùng, app bỏ qua.
    # Bản 0.9: chỉ in khi worker giữ đơn thành công (docs/automation-labels/worker-claim.md). false chỉ để chạy thử
    # khi worker chưa có bước giữ đơn; khi đó vẫn tra web hai lần trước khi in.
    require_claim: bool = True
    # Anh Huy 23/12: chỉ in đơn đã có trong file Đã pha (1902), để nhãn có số lô và hạn dùng. Đơn mới có trong Yêu cầu
    # pha (1903) thì chờ.
    only_da_pha: bool = True
    # Mỗi bao nhiêu giây xét đơn mới để in.
    poll_seconds: int = 10
    # Tên máy báo lên web cùng lần in (trống = tên máy tính).
    agent_name: str = ""
    # Tên máy in đúng như trong Windows (Settings > Printers). Trống = chưa cấu hình.
    printer_name: str = ""
    # Tên khổ giấy trong driver máy in, ví dụ "LabelPhaChe". Trống = dùng khổ mặc định của driver.
    paper_name: str = ""
    width_mm: float = 77.5
    height_mm: float = 100.1
    # Lề trong nhãn, nội dung nằm trong khung cách mép số mm này.
    margin_mm: float = 2.0
    # Dịch cả nhãn sang phải / xuống dưới (mm, âm = sang trái / lên trên) nếu in ra bị lệch.
    offset_x_mm: float = 0.0
    offset_y_mm: float = 0.0
    # Phông chữ đơn cách giống nhãn đang dùng (có sẵn trong Windows).
    font_name: str = "Consolas"
    copies: int = 1


@dataclass(frozen=True)
class Config:
    app: AppSection
    ehospital: EhospitalSection
    ehos_export: EhosExportSection
    worker_import: WorkerImportSection = field(default_factory=WorkerImportSection)
    label_printer: LabelPrinterSection = field(default_factory=LabelPrinterSection)
    source_path: Path | None = None


# ---------------------------------------------------------------- helpers


def _type_check(value: Any, expected: type | tuple[type, ...], where: str) -> Any:
    if isinstance(value, bool) and expected in (int, float, (int, float)):
        raise ConfigError(f"{where}: phải là số, không phải true/false")
    if not isinstance(value, expected):
        raise ConfigError(f"{where}: kiểu dữ liệu không đúng ({type(value).__name__})")
    return value


def _get(section: dict, key: str, default: Any, expected: type | tuple[type, ...], where: str) -> Any:
    if key not in section:
        return default
    return _type_check(section[key], expected, f"{where}.{key}")


def _parse_time(value: Any, where: str) -> time:
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,2}:\d{2}", value):
        raise ConfigError(f"{where}: giờ phải có dạng \"HH:MM\", ví dụ \"07:00\"")
    hh, mm = (int(x) for x in value.split(":"))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ConfigError(f"{where}: giờ không hợp lệ ({value})")
    return time(hh, mm)


def _check_regex(value: str, where: str) -> None:
    try:
        re.compile(value)
    except re.error as exc:
        raise ConfigError(f"{where}: biểu thức chính quy sai ({exc})") from exc


def parse_step(raw: Any, where: str) -> Step:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: mỗi bước phải có dạng {{ action = \"...\", ... }}")
    action = raw.get("action")
    if action not in ACTION_KEYS:
        allowed = ", ".join(sorted(ACTION_KEYS))
        raise ConfigError(f"{where}: action {action!r} không hợp lệ (dùng một trong: {allowed})")
    allowed_keys = ACTION_KEYS[action] | COMMON_KEYS
    unknown = sorted(set(raw) - allowed_keys)
    if unknown:
        raise ConfigError(f"{where}: bước {action} không dùng khóa {', '.join(unknown)}")
    params = {k: v for k, v in raw.items() if k not in COMMON_KEYS}
    if action in NEEDS_CRITERIA and not (set(params) & CRITERIA_KEYS):
        raise ConfigError(f"{where}: bước {action} cần ít nhất một trong title, title_re, auto_id, control_type")
    if action in ("type", "key") and not isinstance(params.get("value"), str):
        raise ConfigError(f"{where}: bước {action} cần value = \"...\"")
    if action == "wait":
        _type_check(params.get("seconds"), (int, float), f"{where}.seconds")
    if action == "dismiss" and not (params.get("window_title_re") and params.get("button_title_re")):
        raise ConfigError(f"{where}: bước dismiss cần window_title_re và button_title_re")
    if action == "pick_latest_file" and not isinstance(params.get("source_dir"), str):
        raise ConfigError(f"{where}: bước pick_latest_file cần source_dir = \"...\"")
    if params.get("method", "click") not in ("click", "invoke"):
        raise ConfigError(f"{where}: method chỉ nhận \"click\" hoặc \"invoke\"")
    for key in ("title_re", "window_title_re", "button_title_re"):
        if key in params:
            _check_regex(_type_check(params[key], str, f"{where}.{key}"), f"{where}.{key}")
    if "found_index" in params:
        _type_check(params["found_index"], int, f"{where}.found_index")
    optional = raw.get("optional", action == "dismiss")
    _type_check(optional, bool, f"{where}.optional")
    timeout = raw.get("timeout")
    if timeout is not None:
        timeout = float(_type_check(timeout, (int, float), f"{where}.timeout"))
    note = _type_check(raw.get("note", ""), str, f"{where}.note").strip()
    return Step(action=action, params=params, optional=optional, timeout=timeout, note=note)


def _parse_hotkey(value: str) -> str:
    from .hotkey import HotkeyError, parse_hotkey

    try:
        parse_hotkey(value)
    except HotkeyError as exc:
        raise ConfigError(f"app.hotkey_export: {exc}") from exc
    return value.strip().lower().replace(" ", "")


def _parse_status_window(value: str) -> str:
    value = value.strip().lower()
    if value not in STATUS_WINDOW_POSITIONS:
        raise ConfigError("app.status_window: dùng " + ", ".join(f'"{p}"' for p in STATUS_WINDOW_POSITIONS))
    return value


def _parse_target(raw: Any, index: int) -> ExportTarget:
    where = f"ehos_export.targets[{index + 1}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: sai định dạng")
    key = _get(raw, "key", "", str, where)
    if not re.fullmatch(r"[a-z0-9_]+", key or ""):
        raise ConfigError(f"{where}.key: chỉ dùng chữ thường không dấu, số và dấu _")
    name = _get(raw, "name", key, str, where)
    prefix = _get(raw, "file_prefix", key, str, where)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", prefix):
        raise ConfigError(f"{where}.file_prefix: chỉ dùng chữ không dấu, số, - và _")
    ext = _get(raw, "file_ext", ".xlsx", str, where)
    if not re.fullmatch(r"\.[A-Za-z0-9]{2,5}", ext):
        raise ConfigError(f"{where}.file_ext: phải có dạng \".xlsx\" hoặc \".xls\"")
    raw_steps = _get(raw, "steps", [], list, where)
    steps = tuple(parse_step(s, f"{where}.steps[{i + 1}]") for i, s in enumerate(raw_steps))
    return ExportTarget(key=key, name=name, file_prefix=prefix, file_ext=ext.lower(), steps=steps)


def _parse_schedule(raw: dict, where: str, default: ScheduleConfig) -> ScheduleConfig:
    interval = float(_get(raw, "interval_minutes", default.interval_minutes, (int, float), where))
    if interval < 1:
        raise ConfigError(f"{where}.interval_minutes: tối thiểu 1 phút")
    days = _get(raw, "active_days", sorted(default.active_days), list, where)
    if not days or any(isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 7 for d in days):
        raise ConfigError(f"{where}.active_days: danh sách số từ 1 (Thứ 2) đến 7 (Chủ nhật)")
    active_from = _parse_time(raw.get("active_from", f"{default.active_from:%H:%M}"), f"{where}.active_from")
    active_to = _parse_time(raw.get("active_to", f"{default.active_to:%H:%M}"), f"{where}.active_to")
    if active_from >= active_to:
        raise ConfigError(f"{where}: active_from phải sớm hơn active_to")
    return ScheduleConfig(interval, frozenset(days), active_from, active_to)


def _parse_worker_import(raw: dict) -> WorkerImportSection:
    where = "worker_import"
    default = WorkerImportSection()
    mode = _get(raw, "mode", default.mode, str, where)
    if mode not in IMPORT_MODES:
        raise ConfigError(f"{where}.mode: dùng \"dry_run\" (chạy thử) hoặc \"send\" (gửi thật)")
    base_url = _get(raw, "base_url", "", str, where).strip()
    if base_url and not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[^\s]*)?", base_url):
        raise ConfigError(f"{where}.base_url: phải là địa chỉ https://..., ví dụ \"https://ten-worker.workers.dev\"")
    formats_raw = _get(raw, "formats", dict(default.formats), dict, where)
    formats = []
    for key, fmt in formats_raw.items():
        if not re.fullmatch(r"[a-z0-9_]+", key):
            raise ConfigError(f"{where}.formats: key {key!r} phải trùng key màn hình bên [ehos_export.targets]")
        if fmt not in IMPORT_FORMATS:
            raise ConfigError(f"{where}.formats.{key}: dùng \"YEU_CAU_PHA\" hoặc \"DA_PHA\"")
        formats.append((key, fmt))
    return WorkerImportSection(
        enabled=_get(raw, "enabled", default.enabled, bool, where),
        mode=mode,
        base_url=base_url,
        agent_key_file=_get(raw, "agent_key_file", default.agent_key_file, str, where) or default.agent_key_file,
        schedule=_parse_schedule(raw, where, default.schedule),
        request_timeout_seconds=float(_get(raw, "request_timeout_seconds", 30, (int, float), where)),
        poll_timeout_seconds=float(_get(raw, "poll_timeout_seconds", 90, (int, float), where)),
        poll_interval_seconds=max(0.5, float(_get(raw, "poll_interval_seconds", 3, (int, float), where))),
        keep_days=_get(raw, "keep_days", default.keep_days, int, where),
        max_failures_before_alert=max(1, _get(raw, "max_failures_before_alert", 2, int, where)),
        block_quantity_issues=_get(raw, "block_quantity_issues", default.block_quantity_issues, bool, where),
        lookup_web=_get(raw, "lookup_web", default.lookup_web, bool, where),
        lookup_minutes=max(1, _get(raw, "lookup_minutes", default.lookup_minutes, int, where)),
        lookup_days=max(1, _get(raw, "lookup_days", default.lookup_days, int, where)),
        formats=tuple(formats),
    )


def _num_in_range(raw: dict, key: str, default: float, lo: float, hi: float, where: str) -> float:
    value = float(_get(raw, key, default, (int, float), where))
    if not lo <= value <= hi:
        raise ConfigError(f"{where}.{key}: phải từ {lo:g} đến {hi:g}")
    return value


def _parse_label_printer(raw: dict) -> LabelPrinterSection:
    where = "label_printer"
    d = LabelPrinterSection()
    width = _num_in_range(raw, "width_mm", d.width_mm, 20, 200, where)
    height = _num_in_range(raw, "height_mm", d.height_mm, 20, 300, where)
    margin = _num_in_range(raw, "margin_mm", d.margin_mm, 0, 15, where)
    if 2 * margin >= min(width, height) - 10:
        raise ConfigError(f"{where}.margin_mm: lề quá lớn so với khổ nhãn")
    copies = _get(raw, "copies", d.copies, int, where)
    if not 1 <= copies <= 5:
        raise ConfigError(f"{where}.copies: từ 1 đến 5")
    font = _get(raw, "font_name", d.font_name, str, where).strip() or d.font_name
    return LabelPrinterSection(
        enabled=_get(raw, "enabled", d.enabled, bool, where),
        printer_name=_get(raw, "printer_name", "", str, where).strip(),
        paper_name=_get(raw, "paper_name", "", str, where).strip(),
        width_mm=width,
        height_mm=height,
        margin_mm=margin,
        offset_x_mm=_num_in_range(raw, "offset_x_mm", 0, -10, 10, where),
        offset_y_mm=_num_in_range(raw, "offset_y_mm", 0, -10, 10, where),
        font_name=font,
        copies=copies,
        require_claim=_get(raw, "require_claim", d.require_claim, bool, where),
        only_da_pha=_get(raw, "only_da_pha", d.only_da_pha, bool, where),
        poll_seconds=int(_num_in_range(raw, "poll_seconds", d.poll_seconds, 3, 600, where)),
        agent_name=_get(raw, "agent_name", "", str, where).strip()[:40],
    )


def parse_config(data: dict, source_path: Path | None = None) -> Config:
    app_raw = _get(data, "app", {}, dict, "config")
    ehos_raw = _get(data, "ehospital", {}, dict, "config")
    exp_raw = _get(data, "ehos_export", {}, dict, "config")

    level = _get(app_raw, "log_level", "INFO", str, "app").upper()
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        raise ConfigError("app.log_level: dùng DEBUG, INFO, WARNING hoặc ERROR")
    app = AppSection(
        export_dir=_get(app_raw, "export_dir", "exports", str, "app") or "exports",
        log_dir=_get(app_raw, "log_dir", "logs", str, "app") or "logs",
        log_keep_days=_get(app_raw, "log_keep_days", 30, int, "app"),
        log_level=level,
        start_paused=_get(app_raw, "start_paused", False, bool, "app"),
        status_window=_parse_status_window(_get(app_raw, "status_window", "top-right", str, "app")),
        status_window_only_running=_get(app_raw, "status_window_only_running", True, bool, "app"),
        hotkey_export=_parse_hotkey(_get(app_raw, "hotkey_export", "ctrl+alt+e", str, "app")),
    )

    title_re = _get(ehos_raw, "main_window_title_re", "", str, "ehospital")
    if title_re:
        _check_regex(title_re, "ehospital.main_window_title_re")
    ehospital = EhospitalSection(
        main_window_title_re=title_re,
        timeout_seconds=float(_get(ehos_raw, "timeout_seconds", 20, (int, float), "ehospital")),
        step_delay_seconds=float(_get(ehos_raw, "step_delay_seconds", 0.5, (int, float), "ehospital")),
    )

    interval = float(_get(exp_raw, "interval_minutes", 5, (int, float), "ehos_export"))
    if interval < 1:
        raise ConfigError("ehos_export.interval_minutes: tối thiểu 1 phút")
    days = _get(exp_raw, "active_days", [1, 2, 3, 4, 5, 6], list, "ehos_export")
    if not days or any(isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 7 for d in days):
        raise ConfigError("ehos_export.active_days: danh sách số từ 1 (Thứ 2) đến 7 (Chủ nhật)")
    active_from = _parse_time(exp_raw.get("active_from", "07:00"), "ehos_export.active_from")
    active_to = _parse_time(exp_raw.get("active_to", "17:00"), "ehos_export.active_to")
    if active_from >= active_to:
        raise ConfigError("ehos_export: active_from phải sớm hơn active_to")

    targets_raw = _get(exp_raw, "targets", [], list, "ehos_export")
    targets = tuple(_parse_target(t, i) for i, t in enumerate(targets_raw))
    keys = [t.key for t in targets]
    if len(keys) != len(set(keys)):
        raise ConfigError("ehos_export.targets: có hai màn hình trùng key")

    ehos_export = EhosExportSection(
        enabled=_get(exp_raw, "enabled", True, bool, "ehos_export"),
        schedule=ScheduleConfig(interval, frozenset(days), active_from, active_to),
        keep_days=_get(exp_raw, "keep_days", 7, int, "ehos_export"),
        retries=max(0, _get(exp_raw, "retries", 1, int, "ehos_export")),
        max_failures_before_alert=max(1, _get(exp_raw, "max_failures_before_alert", 2, int, "ehos_export")),
        file_timeout_seconds=float(_get(exp_raw, "file_timeout_seconds", 60, (int, float), "ehos_export")),
        min_file_bytes=_get(exp_raw, "min_file_bytes", 512, int, "ehos_export"),
        skip_unchanged=_get(exp_raw, "skip_unchanged", True, bool, "ehos_export"),
        targets=targets,
    )
    worker_import = _parse_worker_import(_get(data, "worker_import", {}, dict, "config"))
    label_printer = _parse_label_printer(_get(data, "label_printer", {}, dict, "config"))
    return Config(
        app=app,
        ehospital=ehospital,
        ehos_export=ehos_export,
        worker_import=worker_import,
        label_printer=label_printer,
        source_path=source_path,
    )


def example_config_path() -> Path:
    return resource_dir() / "config.example.toml"


def ensure_config_file(path: Path) -> bool:
    """Tạo config.toml từ file mẫu nếu chưa có. Trả về True nếu vừa tạo."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(example_config_path(), path)
    return True


def load_config(path: Path) -> Config:
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"Không tìm thấy file cấu hình {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"File cấu hình {path.name} sai cú pháp: {exc}") from exc
    return parse_config(data, source_path=path)
