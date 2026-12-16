"""Danh sách các chức năng của app. Thêm chức năng mới thì đăng ký ở đây."""

from __future__ import annotations

from ..config import Config
from ..core.feature import Feature
from ..ehos.driver import PywinautoEhosDriver
from ..paths import AppPaths
from .ehos_export import AutoExportExcelEhos
from .worker_import import WorkerImport


def build_features(cfg: Config, paths: AppPaths) -> list[Feature]:
    ehos_driver = PywinautoEhosDriver(cfg.ehospital)  # một cửa sổ eHospital dùng chung
    return [
        AutoExportExcelEhos(cfg.ehos_export, paths.export_dir, driver_factory=lambda: ehos_driver),
        WorkerImport(cfg.worker_import, cfg.ehos_export, paths.export_dir, paths.data_dir, paths.base_dir),
        # Sắp tới: in nhãn tự động, online đơn eHospital.
    ]
