"""Cài đặt chỉnh trên màn hình app (khác config.toml là file sửa bằng Notepad).

Lưu ở data/settings.json, cạnh file .exe. Mở lại app hoặc chép bản mới đè lên thư mục cũ vẫn giữ,
vì gói cài không có thư mục data.

Cài đặt đầu tiên: in nhãn tự động theo khoa.
  - Khoa được đánh dấu: app tự in nhãn khi có đơn mới của khoa đó (khi phần in tự động chạy).
  - Khoa không đánh dấu: DS tự in trên app web như hiện nay.
Danh sách khoa app tự học từ cột "Khoa" của file eHospital mỗi lần đọc file, và có thể thêm tay.

Phần "Máy in nhãn" (bản 0.9): máy in DS chọn trong app và công tắc bật / tạm dừng in tự động. Chưa chọn thì app
dùng printer_name và enabled trong [label_printer] của config.toml.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)

SETTINGS_VERSION = 1
MAX_KHOA = 300  # chặn trường hợp cột Khoa bị đọc nhầm sinh ra hàng nghìn tên
MAX_KHOA_NAME = 120


def khoa_key(name: str) -> str:
    """Khóa so sánh tên khoa: bỏ khoảng trắng thừa, không phân biệt hoa thường, cùng một kiểu dấu."""
    text = unicodedata.normalize("NFC", str(name or ""))
    return " ".join(text.split()).casefold()


def clean_khoa_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", str(name or "")).split())[:MAX_KHOA_NAME]


@dataclass(frozen=True)
class KhoaSetting:
    name: str
    auto_print: bool = False
    source: str = "file"  # "file" = app đọc được từ file eHospital, "tay" = thêm tay
    first_seen: str = ""
    last_seen: str = ""
    seen_count: int = 0

    @property
    def key(self) -> str:
        return khoa_key(self.name)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "auto_print": self.auto_print,
            "source": self.source,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "seen_count": self.seen_count,
        }

    @classmethod
    def from_json(cls, raw: Any) -> "KhoaSetting | None":
        if not isinstance(raw, dict):
            return None
        name = clean_khoa_name(raw.get("name", ""))
        if not name:
            return None
        count = raw.get("seen_count", 0)
        return cls(
            name=name,
            auto_print=raw.get("auto_print") is True,
            source="tay" if raw.get("source") == "tay" else "file",
            first_seen=str(raw.get("first_seen") or ""),
            last_seen=str(raw.get("last_seen") or ""),
            seen_count=count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else 0,
        )


class SettingsStore:
    """Đọc / ghi data/settings.json. Dùng được từ nhiều luồng (bộ chạy ghi khoa mới, màn hình đọc)."""

    def __init__(self, path: Path, now: Callable[[], datetime] = datetime.now):
        self.path = path
        self._now = now
        self._lock = threading.RLock()
        self._khoa: dict[str, KhoaSetting] = {}
        self._auto_print_new_khoa = False
        self._printer_name = ""  # trống = dùng [label_printer] printer_name
        self._auto_print_on: bool | None = None  # None = dùng [label_printer] enabled
        self._revision = 0
        self._load()

    # ------------------------------------------------------------ đọc
    @property
    def revision(self) -> int:
        """Tăng mỗi lần cài đặt đổi, để màn hình biết khi nào cần vẽ lại."""
        with self._lock:
            return self._revision

    @property
    def auto_print_new_khoa(self) -> bool:
        with self._lock:
            return self._auto_print_new_khoa

    @property
    def printer_name(self) -> str:
        """Máy in nhãn DS chọn trong app ("" = theo config.toml)."""
        with self._lock:
            return self._printer_name

    @property
    def auto_print_on(self) -> bool | None:
        """Công tắc in tự động trong app (None = theo config.toml)."""
        with self._lock:
            return self._auto_print_on

    def khoa_list(self) -> list[KhoaSetting]:
        """Danh sách khoa, sắp theo tên."""
        with self._lock:
            return sorted(self._khoa.values(), key=lambda k: k.key)

    def auto_print_khoa(self) -> list[str]:
        return [k.name for k in self.khoa_list() if k.auto_print]

    def should_auto_print(self, khoa: str) -> bool:
        """Đơn của khoa này app có tự in nhãn không. Khoa lạ (chưa có trong danh sách) theo auto_print_new_khoa."""
        key = khoa_key(khoa)
        if not key:
            return False
        with self._lock:
            item = self._khoa.get(key)
            return item.auto_print if item is not None else self._auto_print_new_khoa

    # ------------------------------------------------------------ ghi
    def set_auto_print(self, khoa: str, enabled: bool) -> None:
        key = khoa_key(khoa)
        with self._lock:
            item = self._khoa.get(key)
            if item is None:
                raise KeyError(khoa)
            if item.auto_print == enabled:
                return
            self._khoa[key] = _replace(item, auto_print=enabled)
            self._save_locked()
        log.info("Cài đặt: %s in tự động cho %s", "BẬT" if enabled else "TẮT", item.name)

    def set_all(self, enabled: bool) -> None:
        with self._lock:
            changed = False
            for key, item in self._khoa.items():
                if item.auto_print != enabled:
                    self._khoa[key] = _replace(item, auto_print=enabled)
                    changed = True
            if changed:
                self._save_locked()
        log.info("Cài đặt: %s in tự động cho tất cả khoa", "BẬT" if enabled else "TẮT")

    def set_auto_print_new_khoa(self, enabled: bool) -> None:
        with self._lock:
            if self._auto_print_new_khoa == enabled:
                return
            self._auto_print_new_khoa = enabled
            self._save_locked()
        log.info("Cài đặt: khoa mới %s in tự động", "mặc định" if enabled else "mặc định không")

    def set_printer_name(self, name: str) -> None:
        clean = " ".join(str(name or "").split())[:200]
        with self._lock:
            if self._printer_name == clean:
                return
            self._printer_name = clean
            self._save_locked()
        log.info("Cài đặt: chọn máy in nhãn %s", clean or "(theo config.toml)")

    def set_auto_print_on(self, enabled: bool | None) -> None:
        with self._lock:
            if self._auto_print_on == enabled:
                return
            self._auto_print_on = enabled
            self._save_locked()
        log.info("Cài đặt: in nhãn tự động %s", {True: "BẬT", False: "TẠM DỪNG", None: "theo config.toml"}[enabled])

    def add_khoa(self, name: str) -> KhoaSetting:
        """Thêm tay một khoa. Đã có thì trả về khoa đó."""
        clean = clean_khoa_name(name)
        if not clean:
            raise ValueError("Tên khoa trống")
        key = khoa_key(clean)
        with self._lock:
            if key in self._khoa:
                return self._khoa[key]
            if len(self._khoa) >= MAX_KHOA:
                raise ValueError(f"Danh sách đã có {MAX_KHOA} khoa")
            item = KhoaSetting(
                name=clean, auto_print=self._auto_print_new_khoa, source="tay", first_seen=self._today()
            )
            self._khoa[key] = item
            self._save_locked()
        log.info("Cài đặt: thêm khoa %s", clean)
        return item

    def remove_khoa(self, name: str) -> None:
        key = khoa_key(name)
        with self._lock:
            if self._khoa.pop(key, None) is not None:
                self._save_locked()

    def record_khoa(self, names: Iterable[str]) -> list[str]:
        """Ghi nhận các khoa vừa thấy trong file eHospital. Trả về tên các khoa lần đầu thấy."""
        counts: dict[str, tuple[str, int]] = {}
        for raw in names:
            clean = clean_khoa_name(raw)
            if not clean:
                continue
            key = khoa_key(clean)
            name, n = counts.get(key, (clean, 0))
            counts[key] = (name, n + 1)
        if not counts:
            return []
        today = self._today()
        new: list[str] = []
        with self._lock:
            for key, (name, n) in counts.items():
                item = self._khoa.get(key)
                if item is None:
                    if len(self._khoa) >= MAX_KHOA:
                        log.warning("Danh sách khoa đã đủ %d, bỏ qua %s", MAX_KHOA, name)
                        continue
                    self._khoa[key] = KhoaSetting(
                        name=name,
                        auto_print=self._auto_print_new_khoa,
                        first_seen=today,
                        last_seen=today,
                        seen_count=n,
                    )
                    new.append(name)
                else:
                    self._khoa[key] = _replace(
                        item,
                        source="file",
                        first_seen=item.first_seen or today,
                        last_seen=today,
                        seen_count=item.seen_count + n,
                    )
            self._save_locked()
        if new:
            log.info("Thấy khoa mới trong file eHospital: %s", ", ".join(new))
        return new

    # ------------------------------------------------------------ file
    def _today(self) -> str:
        return self._now().strftime("%Y-%m-%d")

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            backup = self.path.with_name(self.path.name + ".loi")
            log.warning("File cài đặt %s bị lỗi (%s). Đã đổi tên thành %s, dùng cài đặt mặc định.", self.path, exc, backup.name)
            try:
                os.replace(self.path, backup)
            except OSError:
                pass
            return
        if not isinstance(data, dict):
            return
        lp = data.get("label_printer") if isinstance(data.get("label_printer"), dict) else {}
        if isinstance(lp.get("printer_name"), str):
            self._printer_name = " ".join(lp["printer_name"].split())[:200]
        if isinstance(lp.get("auto_print_on"), bool):
            self._auto_print_on = lp["auto_print_on"]
        printing = data.get("auto_print") if isinstance(data.get("auto_print"), dict) else {}
        self._auto_print_new_khoa = printing.get("new_khoa_default") is True
        for raw in printing.get("khoa", []) if isinstance(printing.get("khoa"), list) else []:
            item = KhoaSetting.from_json(raw)
            if item is not None and item.key not in self._khoa and len(self._khoa) < MAX_KHOA:
                self._khoa[item.key] = item

    def _save_locked(self) -> None:
        self._revision += 1
        data = {
            "version": SETTINGS_VERSION,
            "saved_at": self._now().isoformat(timespec="seconds"),
            "auto_print": {
                "new_khoa_default": self._auto_print_new_khoa,
                "khoa": [k.to_json() for k in sorted(self._khoa.values(), key=lambda k: k.key)],
            },
            "label_printer": {"printer_name": self._printer_name, "auto_print_on": self._auto_print_on},
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.error("Không lưu được cài đặt vào %s: %s", self.path, exc)


def _replace(item: KhoaSetting, **changes: Any) -> KhoaSetting:
    values = item.to_json()
    values.update(changes)
    return KhoaSetting(**values)
