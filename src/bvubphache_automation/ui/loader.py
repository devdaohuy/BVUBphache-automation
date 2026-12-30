"""Nạp dữ liệu cho các trang trong một luồng riêng, để bấm chuyển trang hay lọc không phải đứng chờ.

Trang đưa vào một hàm đọc kho đơn (không đụng tới tkinter) và một hàm nhận kết quả. Hàm đọc chạy ở luồng "nap-trang",
hàm nhận chạy ở luồng màn hình. Mỗi trang chỉ giữ yêu cầu mới nhất: gõ ô tìm liên tục thì yêu cầu cũ chưa chạy bị bỏ.
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from typing import Any, Callable

log = logging.getLogger(__name__)

POLL_MS = 15  # đang có việc nạp thì bao lâu xem kết quả một lần

Load = Callable[[], Any]
Done = Callable[[Any, "Exception | None"], None]


class PageLoader:
    def __init__(self, root: tk.Misc):
        self.root = root
        self._cond = threading.Condition()
        self._jobs: dict[str, tuple[Load, Done]] = {}  # việc chưa chạy, theo trang, cũ trước
        self._results: queue.Queue[tuple[Done, Any, Exception | None]] = queue.Queue()
        self._waiting = 0  # số việc chưa trả kết quả về màn hình
        self._polling = False
        self._stopped = False
        self._thread: threading.Thread | None = None

    def submit(self, key: str, load: Load, done: Done) -> None:
        """Gọi từ luồng màn hình. Việc cũ cùng key chưa chạy thì bị thay (done của nó không được gọi)."""
        with self._cond:
            if self._stopped:
                return
            if self._jobs.pop(key, None) is None:
                self._waiting += 1
            self._jobs[key] = (load, done)
            self._cond.notify()
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="nap-trang", daemon=True)
            self._thread.start()
        if not self._polling:
            self._polling = True
            self.root.after(POLL_MS, self._poll)

    def stop(self) -> None:
        """Dừng luồng nạp và chờ nó thoát hẳn. Phải gọi trước khi bỏ cửa sổ chính: nếu luồng nạp là nơi cuối cùng còn
        giữ cửa sổ thì Tcl bị hủy ở sai luồng và cả app bị tắt ngang (Tcl_AsyncDelete)."""
        with self._cond:
            self._stopped = True
            self._jobs.clear()
            self._cond.notify()
        if self._thread is not None:
            self._thread.join(5)

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._jobs and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                load, done = self._jobs.pop(next(iter(self._jobs)))
            try:
                self._results.put((done, load(), None))
            except Exception as exc:  # noqa: BLE001 - trang tự quyết định hiện gì khi nạp lỗi
                log.exception("Lỗi nạp dữ liệu cho trang")
                self._results.put((done, None, exc))
            del load, done  # không giữ trang và cửa sổ trong lúc chờ việc mới

    def _poll(self) -> None:
        self._polling = False
        while True:
            try:
                done, result, error = self._results.get_nowait()
            except queue.Empty:
                break
            with self._cond:
                self._waiting -= 1
            try:
                done(result, error)
            except tk.TclError:
                if not self._alive():
                    return
                log.exception("Lỗi vẽ dữ liệu vừa nạp")
            except Exception:  # noqa: BLE001 - lỗi hiển thị không làm treo app
                log.exception("Lỗi vẽ dữ liệu vừa nạp")
        if self._waiting > 0 and not self._stopped and not self._polling:
            self._polling = True
            self.root.after(POLL_MS, self._poll)

    def _alive(self) -> bool:
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False
