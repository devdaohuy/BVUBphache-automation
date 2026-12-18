"""Chức năng 1: Auto Export Excel Ehos.

Theo lịch, bấm nút xuất Excel trên từng màn hình eHospital (Yêu cầu, Đã pha),
lưu file vào thư mục cố định với tên theo giờ, kiểm tra file hợp lệ.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..config import EhosExportSection, ExportTarget
from ..core.feature import Feature, FeatureResult
from ..core.schedule import Schedule
from ..ehos.driver import EhosDriver, NotConfiguredError, StepError, StoppedError
from ..userlog import explain_error, progress
from ..fileutils import (
    cleanup_old_files,
    content_fingerprint,
    human_size,
    make_export_path,
    validate_export,
    wait_for_stable_file,
)

log = logging.getLogger(__name__)


@dataclass
class TargetResult:
    ok: bool
    message: str
    not_configured: bool = False
    path: Path | None = None
    unchanged: bool = False
    failed_step: str = ""  # bước lỗi, viết cho dược sĩ đọc
    stopped: bool = False  # người dùng tắt chức năng giữa chừng


class AutoExportExcelEhos(Feature):
    key = "ehos_export"
    name = "Auto Export Excel Ehos"
    friendly_name = "Lấy file Excel từ eHospital"

    def __init__(
        self,
        cfg: EhosExportSection,
        export_dir: Path,
        driver_factory: Callable[[], EhosDriver],
        now: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], None] = time.sleep,
    ):
        super().__init__(Schedule.from_config(cfg.schedule), cfg.enabled, cfg.max_failures_before_alert)
        self.cfg = cfg
        self.export_dir = export_dir
        self._driver_factory = driver_factory
        self._now = now
        self._sleep = sleep
        self._last_hash: dict[str, str] = {}
        self.last_files: dict[str, Path] = {}

    def run(self) -> FeatureResult:
        if not self.cfg.targets:
            return FeatureResult(False, "chưa khai báo màn hình cần xuất", not_configured=True)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        driver = self._driver_factory()
        try:
            driver.should_stop = lambda: self.stop_requested  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - driver không nhận thuộc tính: vẫn dừng được giữa các lần xuất
            pass
        results: dict[str, TargetResult] = {}
        for t in self.cfg.targets:
            if self.stop_requested:
                results[t.key] = TargetResult(False, "chưa xuất vì người dùng tắt chức năng", stopped=True)
                continue
            results[t.key] = self._export_target(driver, t)
        if any(r.stopped for r in results.values()):
            done = [f"{t.name}: {results[t.key].message}" for t in self.cfg.targets if not results[t.key].stopped]
            msg = "Dừng giữa chừng vì người dùng tắt chức năng" + (" | " + " | ".join(done) if done else "")
            return FeatureResult(
                True, msg, summary="đã dừng giữa chừng vì có người tắt tự xuất Excel",
                details={k: str(r.path) if r.path else None for k, r in results.items()},
            )

        removed = cleanup_old_files(
            self.export_dir,
            [f"{t.file_prefix}_*" for t in self.cfg.targets],
            self.cfg.keep_days,
            self._now(),
        )
        if removed:
            log.info("Đã xóa %d file xuất cũ hơn %d ngày", removed, self.cfg.keep_days)

        parts = [f"{t.name}: {results[t.key].message}" for t in self.cfg.targets]
        all_ok = all(r.ok for r in results.values())
        all_not_configured = all(r.not_configured for r in results.values())
        result = FeatureResult(
            ok=all_ok,
            message=" | ".join(parts),
            not_configured=all_not_configured,
            details={k: str(r.path) if r.path else None for k, r in results.items()},
        )
        self._describe_for_user(result, results)
        return result

    def _describe_for_user(self, result: FeatureResult, results: dict[str, TargetResult]) -> None:
        """Viết kết quả bằng lời dễ hiểu cho nhật ký dược sĩ."""
        names = {t.key: t.name for t in self.cfg.targets}
        failed = [(k, r) for k, r in results.items() if not r.ok and not r.not_configured]
        if failed:
            key, first = failed[0]
            reason, advice = explain_error(first.message)
            result.summary = f"{names[key]}: {reason}"
            result.failed_step = first.failed_step
            result.advice = advice
            return
        if result.not_configured:
            result.advice = "Chưa có các bước bấm eHospital trong cấu hình. Báo người phụ trách app."
            return
        new = [names[k] for k, r in results.items() if r.ok and r.path is not None]
        same = [names[k] for k, r in results.items() if r.ok and r.unchanged]
        if not new:
            result.summary = "không có gì mới trên eHospital"
            result.quiet = True
            return
        # "Lấy file Excel từ eHospital: đã lấy file Yêu cầu pha, Đã pha". File không đổi thì không nhắc.
        result.summary = "đã lấy file " + ", ".join(new)

    def _export_target(self, driver: EhosDriver, target: ExportTarget) -> TargetResult:
        if not target.steps:
            return TargetResult(False, "chưa có các bước bấm (chờ kết quả dò)", not_configured=True)

        attempts = 1 + self.cfg.retries
        last_error = ""
        failed_step = ""
        for attempt in range(1, attempts + 1):
            if self.stop_requested:
                return TargetResult(False, "dừng vì người dùng tắt chức năng", stopped=True)
            output = make_export_path(self.export_dir, target.file_prefix, target.file_ext, self._now())
            log.debug("Đang xuất %s (lần %d/%d)", target.name, attempt, attempts)
            progress(f"Đang lấy file {target.name} từ eHospital" + (f" (thử lại lần {attempt})" if attempt > 1 else ""))
            try:
                produced = driver.run_steps(target.steps, output) or output
            except NotConfiguredError as exc:
                return TargetResult(False, str(exc), not_configured=True)
            except StoppedError as exc:
                log.info("%s: %s", target.name, exc)
                self._recover(driver)  # dọn hộp thoại đang mở dở
                return TargetResult(False, str(exc), stopped=True)
            except Exception as exc:  # noqa: BLE001 - mọi lỗi bấm đều thử lại
                last_error = str(exc)
                if isinstance(exc, StepError):
                    failed_step = f"{target.name} - bước {exc.index}/{len(target.steps)}: {exc.step.label()}"
                else:
                    failed_step = f"{target.name} - tìm cửa sổ eHospital"
                log.warning("%s: lần %d/%d lỗi: %s", target.name, attempt, attempts, exc)
                self._recover(driver)
                continue

            if not wait_for_stable_file(produced, self.cfg.file_timeout_seconds, sleep=self._sleep):
                last_error = f"không thấy file sau {self.cfg.file_timeout_seconds:g} giây"
                failed_step = f"{target.name} - chờ eHospital lưu file Excel"
                log.warning("%s: lần %d/%d: %s", target.name, attempt, attempts, last_error)
                self._recover(driver)
                continue

            check = validate_export(produced, self.cfg.min_file_bytes)
            if not check.ok:
                last_error = f"file lỗi: {check.message}"
                failed_step = f"{target.name} - kiểm tra file Excel vừa lưu"
                log.warning("%s: lần %d/%d: %s (%s)", target.name, attempt, attempts, last_error, produced.name)
                _move_to_bad(produced)
                continue

            digest = content_fingerprint(produced)
            if self.cfg.skip_unchanged and self._last_hash.get(target.key) == digest:
                produced.unlink(missing_ok=True)
                return TargetResult(True, "không có thay đổi so với lần trước", unchanged=True)
            self._last_hash[target.key] = digest
            self.last_files[target.key] = produced
            return TargetResult(True, f"OK {produced.name} ({human_size(check.size)}, {check.kind})", path=produced)

        return TargetResult(False, last_error or "lỗi không rõ", failed_step=failed_step)

    @staticmethod
    def _recover(driver: EhosDriver) -> None:
        try:
            driver.recover()
        except Exception as exc:  # noqa: BLE001
            log.debug("Tự phục hồi lỗi: %s", exc)


def _move_to_bad(path: Path) -> None:
    """Giữ file hỏng trong thư mục _loi để xem lại, không để lẫn với file tốt."""
    try:
        bad_dir = path.parent / "_loi"
        bad_dir.mkdir(exist_ok=True)
        path.replace(bad_dir / path.name)
    except OSError:
        pass
