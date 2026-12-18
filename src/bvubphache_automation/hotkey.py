"""Phím tắt toàn hệ thống (bấm được cả khi đang ở cửa sổ eHospital).

Dùng RegisterHotKey của Windows trong một luồng riêng có vòng nhận tin nhắn. Khi người dùng bấm phím,
luồng gọi callback (callback chỉ nên bỏ việc vào hàng đợi, giao diện tự lấy ra xử lý).

Phần đọc chuỗi phím ("ctrl+alt+e") không cần Windows hay tkinter, để kiểm thử được.
"""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_MOD_NAMES = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
}
_MOD_LABELS = ((MOD_CONTROL, "Ctrl", "Control"), (MOD_ALT, "Alt", "Alt"), (MOD_SHIFT, "Shift", "Shift"))


class HotkeyError(ValueError):
    """Chuỗi phím tắt viết sai."""


@dataclass(frozen=True)
class Hotkey:
    modifiers: int
    vk: int  # mã phím ảo của Windows
    key: str  # tên phím đã chuẩn hóa: "e", "f9", "5"

    @property
    def label(self) -> str:
        """Chữ hiển thị cho người dùng, ví dụ "Ctrl+Alt+E"."""
        parts = [label for flag, label, _tk in _MOD_LABELS if self.modifiers & flag]
        if self.modifiers & MOD_WIN:
            parts.append("Win")
        parts.append(self.key.upper())
        return "+".join(parts)

    @property
    def tk_sequence(self) -> str:
        """Chuỗi bind của tkinter cho phím này khi cửa sổ app đang được chọn (Win không có trong tk)."""
        mods = [tk for flag, _label, tk in _MOD_LABELS if self.modifiers & flag]
        key = self.key.upper() if len(self.key) > 1 else self.key.lower()  # F9 / e
        return "<" + "-".join([*mods, "KeyPress", key]) + ">"


def parse_hotkey(text: str) -> Hotkey | None:
    """Đọc "ctrl+alt+e". Chuỗi rỗng = tắt phím tắt (trả về None).

    Bắt buộc có Ctrl, Alt hoặc Win, để phím tắt không cướp phím gõ chữ bình thường trên eHospital.
    """
    text = (text or "").strip().lower().replace(" ", "")
    if not text:
        return None
    parts = [p for p in text.split("+") if p]
    if not parts:
        raise HotkeyError("phím tắt trống")
    *mod_parts, key = parts
    mods = 0
    for p in mod_parts:
        if p not in _MOD_NAMES:
            raise HotkeyError(f'không hiểu phím "{p}" (dùng ctrl, alt, shift, win)')
        mods |= _MOD_NAMES[p]
    if key in _MOD_NAMES:
        raise HotkeyError("thiếu phím chính sau ctrl/alt/shift, ví dụ ctrl+alt+e")
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise HotkeyError("phải có ctrl, alt hoặc win để không trùng phím gõ chữ")
    if len(key) == 1 and ("a" <= key <= "z" or "0" <= key <= "9"):
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise HotkeyError(f'không dùng được phím "{key}" (dùng chữ a-z, số 0-9 hoặc F1-F24)')
    return Hotkey(mods, vk, key)


class GlobalHotkey:
    """Đăng ký một phím tắt toàn hệ thống trên Windows. Máy khác: không làm gì (supported=False)."""

    HOTKEY_ID = 0xB0B1

    def __init__(self, hotkey: Hotkey, callback: Callable[[], None]):
        self.hotkey = hotkey
        self.callback = callback
        self.error = ""
        self.registered = False
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()

    @property
    def supported(self) -> bool:
        return sys.platform == "win32"

    def start(self, timeout: float = 3.0) -> bool:
        """Đăng ký phím. Trả về True nếu được; không được thì .error ghi lý do."""
        if not self.supported:
            self.error = "phím tắt toàn hệ thống chỉ có trên Windows"
            return False
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        return self.registered

    def _run(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32")
            self._thread_id = kernel32.GetCurrentThreadId()
            ok = user32.RegisterHotKey(None, self.HOTKEY_ID, self.hotkey.modifiers | MOD_NOREPEAT, self.hotkey.vk)
            if not ok:
                code = ctypes.get_last_error()
                self.error = (
                    "phím đã có chương trình khác dùng" if code == 1409 else f"Windows không cho đăng ký (mã {code})"
                )
                self._ready.set()
                return
            self.registered = True
            self._ready.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    try:
                        self.callback()
                    except Exception:  # noqa: BLE001 - lỗi xử lý phím không được làm chết luồng
                        log.exception("Lỗi xử lý phím tắt")
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
        except Exception as exc:  # noqa: BLE001
            self.error = f"lỗi đăng ký phím tắt: {exc}"
            log.exception("Lỗi luồng phím tắt")
        finally:
            self.registered = False
            self._ready.set()

    def stop(self) -> None:
        if not self._thread or not self._thread_id:
            return
        try:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        except Exception:  # noqa: BLE001
            pass
        self._thread.join(2)
