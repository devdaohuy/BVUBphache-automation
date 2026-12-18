"""Điều khiển cửa sổ FPT.eHospital bằng pywinauto (backend UIA).

App bấm theo tên control (tiêu đề, auto_id, loại control), không bấm theo tọa độ,
nên eHospital đổi kích thước cửa sổ vẫn chạy. Các bước bấm khai báo trong config.toml.
"""

from __future__ import annotations

import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from ..config import EhospitalSection, Step
from ..fileutils import find_newest_file, wait_for_stable_file
from ..userlog import progress

log = logging.getLogger(__name__)

# Tiêu đề hộp thoại lưu file của Windows (tiếng Anh và tiếng Việt).
DEFAULT_SAVE_TITLE_RE = r"(?i)save as|save file|lưu thành|lưu dưới dạng|lưu tệp|lưu|export|xuất"
SAVE_FILENAME_AUTO_ID = "1001"  # ô "File name" trong hộp thoại Save As chuẩn
SAVE_BUTTON_AUTO_ID = "1"  # nút "Save"


class DriverError(Exception):
    """Lỗi khi bấm eHospital."""


class NotConfiguredError(DriverError):
    """Chưa khai báo đủ trong config.toml."""


class StoppedError(DriverError):
    """Người dùng tắt chức năng giữa chừng: dừng trước bước kế tiếp."""


class StepError(DriverError):
    def __init__(self, index: int, step: Step, message: str):
        super().__init__(f"Bước {index} ({step.describe()}): {message}")
        self.index = index
        self.step = step


class EhosDriver(Protocol):
    def run_steps(self, steps: Sequence[Step], output_path: Path) -> Path | None:
        """Chạy các bước. Trả về đường dẫn file đã lưu (nếu bước nào lưu file)."""

    def recover(self) -> None:
        """Dọn hộp thoại kẹt để lần sau chạy lại được."""


_PLACEHOLDER_RE = re.compile(r"\{\{|\}\}|\{(today|output_path|output_dir)(?::([^{}]*))?\}")


def format_value(value: str, output_path: Path, now: datetime | None = None) -> str:
    """Thay {today:%d/%m/%Y}, {output_path}, {output_dir} trong value.

    Mã phím của pywinauto như {DOWN}, {ENTER}, {TAB} được giữ nguyên.
    {{ và }} vẫn đổi thành { và } để cấu hình cũ (viết {{DOWN}}) chạy được.
    """
    now = now or datetime.now()

    def repl(m: re.Match) -> str:
        token = m.group(0)
        if token == "{{":
            return "{"
        if token == "}}":
            return "}"
        name, spec = m.group(1), m.group(2)
        if name == "today":
            return now.strftime(spec) if spec else now.strftime("%d/%m/%Y")
        path = output_path if name == "output_path" else output_path.parent
        return str(path)

    return _PLACEHOLDER_RE.sub(repl, value)


class PywinautoEhosDriver:
    def __init__(self, cfg: EhospitalSection):
        self.cfg = cfg
        self._app: Any = None
        self._main: Any = None
        # Chức năng gắn hàm này: trả về True khi người dùng tắt giữa chừng, dừng trước bước kế tiếp.
        self.should_stop: Callable[[], bool] | None = None

    # ------------------------------------------------------------ kết nối

    def _pywinauto(self):
        try:
            import pywinauto  # noqa: F401
            from pywinauto import Application, Desktop
            from pywinauto.findwindows import ElementAmbiguousError, ElementNotFoundError
            from pywinauto.timings import TimeoutError as PwaTimeout
        except ImportError as exc:  # chạy trên máy không phải Windows
            raise DriverError("Thiếu thư viện pywinauto (chỉ chạy được trên Windows)") from exc
        return Application, Desktop, (ElementNotFoundError, ElementAmbiguousError, PwaTimeout)

    def connect(self) -> Any:
        if not self.cfg.main_window_title_re:
            raise NotConfiguredError("chưa khai báo tên cửa sổ eHospital (ehospital.main_window_title_re)")
        Application, Desktop, lookup_errors = self._pywinauto()
        handle = self._pick_main_handle(Desktop)
        if handle is None:
            raise DriverError("không thấy cửa sổ eHospital. eHospital đã mở và đăng nhập chưa?")
        try:
            app = Application(backend="uia").connect(handle=handle, timeout=self.cfg.timeout_seconds)
            main = app.window(handle=handle)
            main.wait("exists", timeout=self.cfg.timeout_seconds)
        except lookup_errors as exc:
            raise DriverError("không kết nối được cửa sổ eHospital") from exc
        try:
            if main.is_minimized():
                main.restore()
        except Exception:  # noqa: BLE001 - một số cửa sổ không hỗ trợ
            pass
        self._app, self._main = app, main
        return main

    def _pick_main_handle(self, Desktop) -> int | None:
        """Có thể có 2 cửa sổ eHospital cùng mở: chọn cái đang hiện, không thu nhỏ, lớn nhất."""
        deadline = time.monotonic() + self.cfg.timeout_seconds
        while True:
            best, best_score = None, None
            try:
                wins = Desktop(backend="uia").windows(title_re=self.cfg.main_window_title_re)
            except Exception:  # noqa: BLE001
                wins = []
            for w in wins:
                try:
                    rect = w.rectangle()
                    area = max(0, rect.width()) * max(0, rect.height())
                    minimized = bool(w.is_minimized())
                    visible = bool(w.is_visible())
                except Exception:  # noqa: BLE001
                    continue
                score = (visible and not minimized, area)
                if best_score is None or score > best_score:
                    best, best_score = w.handle, score
            if len(wins) > 1:
                log.debug("Có %d cửa sổ eHospital, chọn handle %s", len(wins), best)
            if best is not None or time.monotonic() >= deadline:
                return best
            time.sleep(0.5)

    # ------------------------------------------------------------ tìm control

    def _timeout(self, step: Step, default: float | None = None) -> float:
        if step.timeout is not None:
            return step.timeout
        return self.cfg.timeout_seconds if default is None else default

    def _find_window(self, title_re: str, timeout: float) -> Any:
        """Tìm cửa sổ con/hộp thoại theo tiêu đề.

        Thử trong cửa sổ chính trước (hộp thoại có chủ thường nằm ở đây trong cây UIA),
        rồi tới các cửa sổ cấp cao của eHospital. Trả về WindowSpecification hoặc None.
        """
        _, _, lookup_errors = self._pywinauto()
        deadline = time.monotonic() + timeout
        while True:
            candidates = [self._main.child_window(title_re=title_re, control_type="Window", found_index=0)]
            if self._app is not None:
                candidates.append(self._app.window(title_re=title_re, found_index=0))
            for spec in candidates:
                try:
                    if spec.exists(timeout=0):
                        return spec
                except lookup_errors:
                    continue
                except Exception:  # noqa: BLE001
                    continue
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.3)

    def _scope(self, step: Step, index: int) -> Any:
        title_re = step.params.get("window_title_re")
        if not title_re:
            return self._main
        win = self._find_window(title_re, self._timeout(step))
        if win is None:
            raise StepError(index, step, f"không thấy cửa sổ khớp {title_re!r}")
        return win

    def _find(self, step: Step, index: int) -> Any:
        _, _, lookup_errors = self._pywinauto()
        scope = self._scope(step, index)
        spec = scope.child_window(**step.criteria)
        try:
            spec.wait("exists visible", timeout=self._timeout(step))
            return spec.wrapper_object()
        except lookup_errors as exc:
            raise StepError(index, step, "không thấy control trên màn hình") from exc

    # ------------------------------------------------------------ các bước

    def run_steps(self, steps: Sequence[Step], output_path: Path) -> Path | None:
        if not steps:
            raise NotConfiguredError("chưa có các bước bấm (chờ kết quả công cụ dò)")
        self.connect()
        produced: Path | None = None
        for i, step in enumerate(steps, start=1):
            if self.should_stop is not None and self.should_stop():
                raise StoppedError(f"dừng trước bước {i}/{len(steps)} vì người dùng tắt chức năng")
            log.debug("Bước %d/%d: %s", i, len(steps), step.label())
            progress(f"Bước {i}/{len(steps)}: {step.note}" if step.note else f"Bước {i}/{len(steps)}")
            try:
                result = self._run_step(i, step, output_path)
            except StepError as exc:
                if step.optional:
                    log.debug("Bỏ qua bước tùy chọn: %s", exc)
                    continue
                raise
            except DriverError:
                raise
            except Exception as exc:  # noqa: BLE001 - lỗi lạ từ pywinauto/comtypes
                if step.optional:
                    log.debug("Bỏ qua bước tùy chọn %d: %s", i, exc)
                    continue
                raise StepError(i, step, f"{type(exc).__name__}: {exc}") from exc
            if result is not None:
                produced = result
            if self.cfg.step_delay_seconds > 0:
                time.sleep(self.cfg.step_delay_seconds)
        return produced

    def _run_step(self, i: int, step: Step, output_path: Path) -> Path | None:
        a = step.action
        p = step.params
        if a == "focus":
            self._main.set_focus()
        elif a == "click":
            ctrl = self._find(step, i)
            if p.get("method", "click") == "invoke":
                try:
                    ctrl.invoke()
                except Exception:  # noqa: BLE001 - control không hỗ trợ Invoke
                    ctrl.click_input()
            else:
                ctrl.set_focus()
                ctrl.click_input()
        elif a == "select":
            self._find(step, i).select()
        elif a == "type":
            ctrl = self._find(step, i)
            value = format_value(p["value"], output_path)
            try:
                ctrl.set_edit_text(value)
            except Exception:  # noqa: BLE001
                ctrl.set_focus()
                ctrl.type_keys("^a{BACKSPACE}" + _escape_keys(value), with_spaces=True)
        elif a == "key":
            scope = self._scope(step, i)
            scope.set_focus()
            scope.type_keys(format_value(p["value"], output_path), with_spaces=True)
        elif a == "wait":
            time.sleep(float(p["seconds"]))
        elif a == "wait_for":
            self._find(step, i)
        elif a == "save_dialog":
            return self._save_dialog(i, step, output_path)
        elif a == "pick_latest_file":
            return self._pick_latest_file(i, step, output_path)
        elif a == "dismiss":
            self._dismiss(i, step)
        else:  # pragma: no cover - config đã kiểm tra
            raise StepError(i, step, "loại bước không hỗ trợ")
        return None

    def _save_dialog(self, i: int, step: Step, output_path: Path) -> Path:
        title_re = step.params.get("window_title_re") or DEFAULT_SAVE_TITLE_RE
        dlg = self._find_window(title_re, self._timeout(step))
        if dlg is None:
            raise StepError(i, step, "không thấy hộp thoại lưu file")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._fill_filename(dlg, step, str(output_path))
        save_btn = dlg.child_window(auto_id=step.params.get("save_auto_id", SAVE_BUTTON_AUTO_ID), control_type="Button")
        if not save_btn.exists(timeout=self._timeout(step, 10)):
            save_btn = dlg.child_window(title_re=r"(?i)^(&?save|&?lưu)$", control_type="Button", found_index=0)
        if save_btn.exists(timeout=2):
            save_btn.wait("enabled", timeout=self._timeout(step, 10))
            press_save(dlg, save_btn)
        else:
            log.debug("Không thấy nút Save, bấm Enter")
            dlg.type_keys("{ENTER}")
        log.debug("Đã bấm Save: %s", output_path)
        return output_path

    def _fill_filename(self, dlg: Any, step: Step, path: str) -> None:
        """Điền đường dẫn vào ô File name.

        Tùy phiên bản Windows/phần mềm, ô này là Edit, hoặc nằm trong ComboBox / Pane cùng auto_id 1001.
        Thử lần lượt: Edit có auto_id, control bất kỳ có auto_id rồi tìm Edit bên trong,
        Edit có nhãn "File name", cuối cùng gõ phím Alt+N rồi gõ đường dẫn.
        """
        auto_id = step.params.get("filename_auto_id", SAVE_FILENAME_AUTO_ID)
        wait_s = self._timeout(step, 10)
        candidates = [
            dlg.child_window(auto_id=auto_id, control_type="Edit", found_index=0),
            dlg.child_window(title_re=r"(?i)file name|tên tệp|tên file", control_type="Edit", found_index=0),
        ]
        for spec in candidates:
            try:
                if spec.exists(timeout=wait_s if spec is candidates[0] else 1):
                    spec.wrapper_object().set_edit_text(path)
                    return
            except Exception as exc:  # noqa: BLE001
                log.debug("Ô File name (cách thử) lỗi: %s", exc)
        try:
            holder = dlg.child_window(auto_id=auto_id, found_index=0)
            if holder.exists(timeout=1):
                wrapper = holder.wrapper_object()
                edits = wrapper.descendants(control_type="Edit")
                if edits:
                    edits[0].set_edit_text(path)
                    return
                wrapper.set_focus()
                wrapper.type_keys("^a{BACKSPACE}" + _escape_keys(path), with_spaces=True)
                return
        except Exception as exc:  # noqa: BLE001
            log.debug("Ô File name dạng Pane lỗi: %s", exc)
        # Cách cuối: Alt+N đưa con trỏ vào ô File name trong hộp lưu file chuẩn của Windows.
        dlg.set_focus()
        dlg.type_keys("%n^a{BACKSPACE}" + _escape_keys(path), with_spaces=True)
        log.debug("Đã điền File name bằng phím tắt Alt+N")

    def _pick_latest_file(self, i: int, step: Step, output_path: Path) -> Path:
        source = Path(step.params["source_dir"]).expanduser()
        pattern = step.params.get("pattern", "*.xls*")
        started = time.time() - 2
        deadline = time.monotonic() + self._timeout(step, 60)
        while time.monotonic() < deadline:
            newest = find_newest_file(source, pattern, started)
            if newest is not None and wait_for_stable_file(newest, timeout=10):
                target = output_path.with_suffix(newest.suffix.lower())
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(newest), str(target))
                return target
            time.sleep(0.5)
        raise StepError(i, step, f"không thấy file mới trong {source}")

    def _dismiss(self, i: int, step: Step) -> None:
        dlg = self._find_window(step.params["window_title_re"], self._timeout(step, 3))
        if dlg is None:
            raise StepError(i, step, "không có hộp thông báo")
        btn = dlg.child_window(title_re=step.params["button_title_re"], control_type="Button", found_index=0)
        btn.wait("exists enabled", timeout=5)
        btn.click_input()

    # ------------------------------------------------------------ tự phục hồi

    def recover(self) -> None:
        """Đóng các hộp thoại chuẩn của Windows (#32770) đang kẹt rồi đưa eHospital lên trước.

        Không bấm ESC và không đóng form của eHospital để tránh mất dữ liệu đang nhập.
        """
        if self._app is None:
            return
        closed: list[str] = []
        try:
            candidates = list(self._app.windows())
            if self._main is not None:
                candidates += list(self._main.children(control_type="Window"))
            for win in candidates:
                try:
                    if win.class_name() == "#32770":
                        desc = _describe_dialog(win)
                        win.close()
                        closed.append(desc)
                except Exception:  # noqa: BLE001
                    continue
            if self._main is not None:
                self._main.set_focus()
        except Exception as exc:  # noqa: BLE001
            log.debug("Tự phục hồi không trọn vẹn: %s", exc)
        if closed:
            # Ghi rõ đóng hộp nào (hộp Save, thông báo của eHospital...) để biết vì sao lần chạy lỗi.
            log.warning("Tự phục hồi: đã đóng %d hộp thoại kẹt: %s", len(closed), " | ".join(closed))


def _describe_dialog(win: Any) -> str:
    """Tiêu đề + vài dòng chữ trong hộp thoại, ví dụ: 'Save file:' hoặc 'Thông báo: Không có dữ liệu'."""
    try:
        title = win.window_text() or "(không tiêu đề)"
    except Exception:  # noqa: BLE001
        title = "(không đọc được tiêu đề)"
    texts: list[str] = []
    try:
        for child in win.descendants(control_type="Text"):
            text = " ".join((child.window_text() or "").split())
            if text and text not in texts:
                texts.append(text)
            if len(texts) >= 3:
                break
    except Exception:  # noqa: BLE001
        pass
    return f"'{title}'" + (f": {' / '.join(texts)}"[:200] if texts else "")


def _escape_keys(text: str) -> str:
    """Thoát các ký tự đặc biệt của type_keys."""
    return re.sub(r"([{}+^%~()])", r"{\1}", text)


def _dialog_open(dlg: Any) -> bool:
    try:
        return bool(dlg.exists(timeout=0))
    except Exception:  # noqa: BLE001 - hộp đã đóng thì pywinauto có thể báo lỗi
        return False


def press_save(dlg: Any, save_btn: Any, wait: float = 3.0, sleep=time.sleep) -> str:
    """Bấm nút Save sao cho chắc, trả về cách đã dùng.

    Bấm chuột thật (click_input) trượt khi hộp thoại nằm lệch khỏi màn hình,
    ví dụ máy tự hạ độ phân giải xuống 1024x768 lúc màn hình tắt. Nên thử lần lượt:
    1. invoke(): bấm qua UI Automation, không cần chuột, không cần hộp nằm trong màn hình.
    2. click_input(): bấm chuột thật như trước.
    3. Enter trong hộp thoại.
    Sau mỗi cách, chờ một chút xem hộp đã đóng chưa.
    """
    try:
        rect = dlg.rectangle()
        log.debug("Hộp Save ở %s", rect)
    except Exception:  # noqa: BLE001
        pass
    tries = (
        ("invoke", lambda: save_btn.invoke()),
        ("click", lambda: save_btn.click_input()),
        ("enter", lambda: dlg.type_keys("{ENTER}")),
    )
    for name, action in tries:
        if not _dialog_open(dlg):
            return name
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - thử cách sau
            log.debug("Bấm Save kiểu %s lỗi: %s", name, exc)
            continue
        end = wait
        while end > 0:
            sleep(0.3)
            end -= 0.3
            if not _dialog_open(dlg):
                log.info("Đã bấm Save kiểu %s", name)
                return name
        log.info("Bấm Save kiểu %s nhưng hộp chưa đóng, thử cách khác", name)
    return "none"
