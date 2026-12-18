"""Tra trên app web xem đơn nào đã có (nhãn "Có trên web" / "Chưa có trên web", bản 0.7.3).

Chạy trong lượt "Gửi đơn lên app BVUBphache" khi app đang gửi thật (mode = "send"): mỗi vài phút, và ngay sau
khi gửi có đơn mới. Lấy mã đơn của vài ngày y lệnh gần nhất trong kho đơn của app, hỏi worker
(POST /integrations/automation/orders/lookup), ghi kết quả vào kho để trang Danh sách đơn hiện nhãn.

Chỉ đọc, không đổi gì trên app web. Log chỉ ghi số đếm, không ghi mã đơn hay agent key.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from ..worker.client import WorkerClient, WorkerError
from .store import OrderStore

log = logging.getLogger(__name__)


@dataclass
class LookupResult:
    checked: int = 0
    found: int = 0
    missing: int = 0
    error: str = ""
    skipped: bool = False


class WebLookup:
    def __init__(
        self,
        store: OrderStore,
        worker_host: str,
        minutes: int = 5,
        days: int = 3,
        now: Callable[[], datetime] = datetime.now,
    ):
        self.store = store
        self.worker_host = worker_host
        self.interval = timedelta(minutes=max(1, minutes))
        self.days = max(1, days)
        self._now = now
        self.last_run: datetime | None = None

    def due(self) -> bool:
        return self.last_run is None or self._now() - self.last_run >= self.interval

    def run(self, client: WorkerClient, force: bool = False) -> LookupResult:
        if not force and not self.due():
            return LookupResult(skipped=True)
        self.last_run = self._now()
        codes = self.store.ma_don_recent(self.days)
        if not codes:
            return LookupResult()
        started = time.monotonic()
        try:
            found, missing = client.lookup_orders(codes)
        except WorkerError as exc:
            # Không tra được thì trang Danh sách đơn ghi "không tra được"; việc gửi file vẫn tiếp tục.
            log.warning("Tra đơn trên app web lỗi (%d mã): %s", len(codes), exc)
            self.store.note_web_error(str(exc), now=self._now())
            return LookupResult(checked=len(codes), error=str(exc))
        n_found, n_missing = self.store.save_web_status(found, missing, self.worker_host, now=self._now())
        log.info(
            "Tra đơn trên app web (%s): %d mã, có %d, chưa có %d, %.2f giây",
            self.worker_host, len(codes), n_found, n_missing, time.monotonic() - started,
        )
        return LookupResult(checked=len(codes), found=n_found, missing=n_missing)
