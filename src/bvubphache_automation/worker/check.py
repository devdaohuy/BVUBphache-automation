"""Lệnh kiểm tra worker cho bản 0.9: --check-worker MÃ_ĐƠN.

Gọi bằng khóa thật của app, không in gì: đọc danh mục pha thuốc, tra một đơn, xin giữ đơn đó rồi nhả ngay
(nhả "chưa in"). Dùng với đơn [TEST] trên bản thử. In ra số đếm và kết luận, không in tên bệnh nhân.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime
from pathlib import Path

from ..config import Config
from ..printing.catalog import DrugCatalog, from_worker
from .client import WorkerClient, WorkerError, read_agent_key

log = logging.getLogger(__name__)


def _out(line: str) -> None:
    log.info(line)
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001 - console không in được chữ này: in bản bỏ dấu, không để lệnh dừng giữa chừng
        try:
            print(line.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:  # noqa: BLE001
            pass


def check_worker_cmd(cfg: Config, base_dir: Path, ma_don: str, agent: str) -> int:
    wi = cfg.worker_import
    key_file = Path(wi.agent_key_file)
    if not key_file.is_absolute():
        key_file = base_dir / key_file
    key = read_agent_key(key_file)
    if not wi.base_url or not key:
        _out("Chưa có địa chỉ worker hoặc agent key trong cấu hình.")
        return 2
    client = WorkerClient(wi.base_url, key, timeout=wi.request_timeout_seconds)
    _out(f"Worker: {wi.base_url}")
    ok = True
    try:
        data = from_worker(client.get_catalog(), datetime.now())
        cat = DrugCatalog.from_json(data)
        notes = sum(1 for e in cat.entries.values() if e.label_notes())
        _out(f"1. Danh mục pha thuốc: {len(cat.entries)} mã dược, {cat.with_concentration} mã có nồng độ để tính ml,"
             f" {notes} mã có Lưu ý quan trọng")
    except Exception as exc:  # noqa: BLE001
        ok = False
        _out(f"1. Danh mục pha thuốc: LỖI {exc}")
    try:
        found, missing = client.lookup_orders([ma_don])
        info = found.get(ma_don)
        if info is None:
            _out(f"2. Tra đơn {ma_don}: không có trên web")
        else:
            _out(f"2. Tra đơn {ma_don}: trạng thái {info.get('trangThai')}, số lần in {info.get('soLanInNhan')}")
    except Exception as exc:  # noqa: BLE001
        ok = False
        _out(f"2. Tra đơn: LỖI {exc}")
    hold_id = secrets.token_urlsafe(24)
    try:
        ans = client.claim_order(ma_don, agent, hold_id)
        allowed = isinstance(ans, dict) and ans.get("allowed") is True and ans.get("holdId") == hold_id
        _out(f"3. Xin giữ đơn: {'ĐƯỢC giữ' if allowed else 'không giữ được'} "
             f"(còn {ans.get('remainingSeconds') if isinstance(ans, dict) else '?'} giây)")
        if allowed:
            rel = client.release_claim(ma_don, agent, hold_id)
            _out(f"4. Nhả giữ (chưa in): {'đã nhả' if isinstance(rel, dict) and rel.get('released') else 'chưa rõ'}")
    except WorkerError as exc:
        reason = exc.data.get("reason") if isinstance(exc.data, dict) else ""
        _out(f"3. Xin giữ đơn: không giữ được (mã {exc.status}, lý do {reason or exc})")
    except Exception as exc:  # noqa: BLE001
        ok = False
        _out(f"3. Xin giữ đơn: LỖI {exc}")
    try:
        data = client.get_order_labels(ma_don)
        labels = data.get("labels") if isinstance(data, dict) else None
        labels = labels if isinstance(labels, list) else []
        sure = [x for x in labels if isinstance(x, dict) and not x.get("warnings")
                and x.get("decisionMode") in ("auto", "score") and x.get("vehicle")]
        _out(f"5. Cách web chia nhãn: {len(labels)} nhãn, {len(sure)} nhãn ghép chắc chắn dung môi")
    except WorkerError as exc:
        _out(f"5. Cách web chia nhãn: chưa lấy được (mã {exc.status})")
    except Exception as exc:  # noqa: BLE001
        _out(f"5. Cách web chia nhãn: LỖI {exc}")
    _out("Không in nhãn nào trong lần kiểm tra này.")
    return 0 if ok else 1
