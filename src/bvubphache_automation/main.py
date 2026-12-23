"""Khởi động app: đọc cấu hình, bật log, dựng bộ chạy, mở màn hình điều khiển."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from . import APP_NAME, __version__
from .config import ConfigError, ensure_config_file, load_config
from .core.runner import JobRunner
from .features import build_features
from .instance_lock import AlreadyRunningError, InstanceLock
from .logs import setup_logging
from .paths import AppPaths, app_base_dir
from .settings import SettingsStore
from .state import StateStore
from .userlog import INFO, user_event

log = logging.getLogger(__name__)


def _show_error(message: str, headless: bool) -> None:
    print(message, file=sys.stderr)
    if headless:
        return
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, message)
        root.destroy()
    except Exception:  # noqa: BLE001
        pass


def _open_order_store(paths: AppPaths):
    """Kho danh sách đơn (data/don-pha-che.sqlite3). Lỗi thì app vẫn chạy, trang Danh sách đơn trống."""
    try:
        from .orders.store import DB_NAME, OrderStore

        return OrderStore(paths.data_dir / DB_NAME)
    except Exception:  # noqa: BLE001
        log.exception("Không mở được kho danh sách đơn, trang Danh sách đơn pha chế sẽ trống")
        return None


def _start_order_sync(cfg, paths: AppPaths, store):
    """Luồng đọc file eHospital vào kho đơn.

    Chạy riêng, không phụ thuộc lịch chạy: app tạm dừng vẫn xem được đơn từ file đã có. Lỗi thì app vẫn chạy.
    """
    if store is None:
        return None, None
    try:
        from .orders.ingest import OrderIngestor, OrderSync

        ingestor = OrderIngestor(
            store, paths.export_dir, cfg.ehos_export, cfg.worker_import, paths.data_dir / "import-history.jsonl"
        )
        sync = OrderSync(ingestor)
        sync.start()
        log.info("Danh sách đơn: kho %s, đọc file mới mỗi %d giây", store.path, int(sync.interval))
        return store, sync
    except Exception:  # noqa: BLE001
        log.exception("Không chạy được luồng đọc file vào danh sách đơn")
        return store, None


def _start_auto_print(cfg, paths: AppPaths, settings, store):
    """Luồng in nhãn tự động (bản 0.8). Chạy riêng, không chung hàng việc với eHospital. Lỗi thì app vẫn chạy."""
    if store is None:
        return None, None
    try:
        from urllib.parse import urlparse

        from .printing.auto_print import AutoPrinter, AutoPrintLoop
        from .worker.client import WorkerClient, read_agent_key

        wi = cfg.worker_import

        def client_factory():
            if wi.mode != "send" or not wi.base_url:
                return None
            key_file = Path(wi.agent_key_file)
            if not key_file.is_absolute():
                key_file = paths.base_dir / key_file
            key = read_agent_key(key_file)
            if not key:
                return None
            return WorkerClient(wi.base_url, key, timeout=wi.request_timeout_seconds)

        from .printing.catalog import FILE_NAME, CatalogFile, CatalogSync

        printer = AutoPrinter(store, settings, cfg.label_printer, client_factory,
                              worker_host=urlparse(wi.base_url).netloc,
                              catalog=CatalogFile(paths.data_dir / FILE_NAME),
                              catalog_sync=CatalogSync(paths.data_dir / FILE_NAME))
        loop = AutoPrintLoop(printer, cfg.label_printer.poll_seconds)
        loop.start()
        log.info(
            "In nhãn tự động: %s, xét đơn mỗi %d giây",
            "đang bật" if printer.printing_on else "đang tắt (chỉ xem trước nhãn)", int(loop.interval),
        )
        return printer, loop
    except Exception:  # noqa: BLE001
        log.exception("Không chạy được luồng in nhãn tự động")
        return None, None


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Tự động hóa phòng pha chế")
    parser.add_argument("--config", type=Path, help="đường dẫn config.toml (mặc định cạnh file .exe)")
    parser.add_argument("--headless", action="store_true", help="chạy không có màn hình (để thử)")
    parser.add_argument("--list-printers", action="store_true", help="liệt kê máy in và khổ giấy rồi thoát")
    parser.add_argument(
        "--print-test-label", action="store_true", help="in một nhãn mẫu theo [label_printer] rồi thoát"
    )
    parser.add_argument(
        "--calibration", action="store_true", help="với --print-test-label: in nhãn đo khổ (khung + thước) thay nhãn mẫu"
    )
    parser.add_argument("--printer", default="", help="tên máy in dùng cho --print-test-label (thay cấu hình)")
    parser.add_argument(
        "--check-worker", metavar="MA_DON", default="",
        help="kiểm tra worker (danh mục, tra đơn, giữ rồi nhả đơn MA_DON), không in gì, rồi thoát",
    )
    parser.add_argument(
        "--ui-smoke-test", action="store_true", help="mở màn hình vài giây rồi tự tắt (kiểm tra bản đóng gói)"
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_args(argv)


def _attach_parent_console() -> None:
    """Bản .exe đóng gói dạng app cửa sổ nên chạy lệnh trong cửa sổ dòng lệnh không thấy chữ. Khi chạy lệnh (không
    phải mở app) mà chưa có chỗ in, gắn vào cửa sổ dòng lệnh đang gọi app để chữ hiện ra."""
    if sys.platform != "win32" or sys.stdout is not None:
        return  # đã có chỗ in (cửa sổ dòng lệnh, hoặc đang ghi ra file): giữ nguyên
    try:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
            sys.stderr = sys.stdout
    except Exception:  # noqa: BLE001
        pass


def _console_utf8() -> None:
    """Console Windows mặc định cp1252 không in được tiếng Việt: đổi stdout/stderr sang UTF-8, chữ không in được thì
    thay bằng dấu ?, không bao giờ làm lệnh dừng vì lỗi in."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001 - không có console (bản không cửa sổ) hoặc luồng không đổi được
            pass


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.check_worker or args.list_printers or args.print_test_label:
        _attach_parent_console()
    _console_utf8()
    base = app_base_dir()
    config_file = (args.config or base / "config.toml").resolve()

    if ensure_config_file(config_file):
        print(f"Đã tạo file cấu hình mẫu: {config_file}")
    try:
        cfg = load_config(config_file)
    except ConfigError as exc:
        _show_error(f"File cấu hình có lỗi, app chưa chạy được:\n\n{exc}", args.headless)
        return 2

    paths = AppPaths.build(config_file.parent, config_file, cfg.app.log_dir, cfg.app.export_dir)
    paths.ensure()
    log_handles = setup_logging(paths.log_dir, cfg.app.log_level, cfg.app.log_keep_days)

    # Lệnh máy in nhãn: chạy xong thì thoát, không mở app, không cần khóa một phiên.
    if args.list_printers or args.print_test_label:
        from .printing.commands import list_printers_cmd, print_test_label_cmd

        code = list_printers_cmd() if args.list_printers else 0
        if args.print_test_label and code == 0:
            code = print_test_label_cmd(cfg.label_printer, args.printer, args.calibration)
        return code

    if args.check_worker:
        import re
        import socket

        from .worker.check import check_worker_cmd

        agent = re.sub(r"[^A-Za-z0-9_.-]", "-", cfg.label_printer.agent_name or socket.gethostname())[:64]
        return check_worker_cmd(cfg, paths.base_dir, args.check_worker.strip(), agent or "may-treo")

    lock = InstanceLock(paths.data_dir / "app.lock")
    try:
        lock.acquire()
    except AlreadyRunningError:
        _show_error(f"{APP_NAME} đang chạy rồi (xem ở thanh tác vụ).", args.headless)
        return 3

    log.info("===== %s v%s khởi động =====", APP_NAME, __version__)
    log.info("Cấu hình: %s", config_file)
    user_event(INFO, f"App đã mở (phiên bản {__version__})")
    settings = SettingsStore(paths.data_dir / "settings.json")
    order_store = _open_order_store(paths)
    runner = JobRunner(
        build_features(cfg, paths, settings, order_store=order_store), StateStore(paths.data_dir / "state.json")
    )
    if cfg.app.start_paused:
        runner.pause()
    runner.start()
    order_store, order_sync = _start_order_sync(cfg, paths, order_store)
    auto_printer, print_loop = _start_auto_print(cfg, paths, settings, order_store)

    try:
        if args.headless:
            log.info("Chạy không màn hình. Bấm Ctrl+C để dừng.")
            while True:
                time.sleep(1)
        else:
            from .ui.main_window import MainWindow

            window = MainWindow(
                runner,
                log_handles.memory,
                paths,
                activity_log=log_handles.activity,
                status_window=cfg.app.status_window,
                status_window_only_running=cfg.app.status_window_only_running,
                user_log=log_handles.user,
                settings=settings,
                config=cfg,
                order_store=order_store,
                order_sync=order_sync,
                hotkey_export=cfg.app.hotkey_export,
                auto_printer=auto_printer,
                print_loop=print_loop,
            )
            if args.ui_smoke_test:
                window.close_after(5000)
            window.run()
            if args.ui_smoke_test:
                log.info("Kiểm tra giao diện: mở được màn hình (giao diện %s)", window.theme_name)
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        if order_sync is not None:
            order_sync.stop()
        if print_loop is not None:
            print_loop.stop()
        log.info("===== %s đã tắt =====", APP_NAME)
        lock.release()
    return 0
