"""Danh mục pha thuốc cho nhãn (bản 0.9): nồng độ sau pha để tính số ml cần rút.

Công thức anh Huy (23/12/2026): ml rút = hàm lượng (mg) / nồng độ (mg/ml). Nồng độ lấy ở bảng danh mục pha thuốc
(dmphathuoc.NongDo). Cách khớp thuốc giống web: mã dược (DMThuoc.MaThuoc) -> DMThuoc.DmphathuocId -> dmphathuoc.
Web làm tròn hàm lượng và số ml một chữ số thập phân (Math.round(x * 10) / 10), app làm y như vậy.

Thuốc không có trong danh mục, hoặc danh mục không có nồng độ (dung môi, ô trống): app để trống ô ml, không đoán.

Lưu ý quan trọng trên nhãn (anh Huy 23/12, giống nhãn web): dòng "[!]" = ThongTinNhan (khi HienThiThongTinNhan khác
0), dòng "[*]" = BaoQuanSauPhaChe (khi HienThiBaoQuanSauPhaChe khác 0), lấy ở dòng danh mục của thuốc chính.
Worker chưa trả hai cột này thì phần Lưu ý để trống như trước.

Nguồn (anh chốt 23/12): lấy qua worker để đồng bộ trực tiếp với web: GET /integrations/automation/drug-catalog
(worker staging ecbabcb). App tải lại mỗi 10 phút và lưu bản tải gần nhất vào file dưới đây.
Bản lưu quá 24 giờ (worker không trả lời lâu) thì không dùng nữa: ô ml để trống.

File: data/danh-muc-pha-thuoc.json cạnh file .exe (không đưa vào mã nguồn vì là dữ liệu của bệnh viện):
  {"source": "...", "read_at": "2026-12-23T09:30:00+07:00",
   "items": [{"ma_thuoc": "25.00943", "dm_id": 9, "ten_thuong_mai": "Docetaxel EBEWE 80mg/8ml",
              "ham_luong_mg": 80, "don_vi_ham_luong": "mg", "nong_do": 10, "dang_bao_che": "Dung dịch"}]}
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

FILE_NAME = "danh-muc-pha-thuoc.json"
MAX_AGE = timedelta(hours=24)  # bản lưu cũ hơn thì không dùng (ô ml để trống)
SYNC_SECONDS = 600


def round1(value: float) -> float:
    """Làm tròn một chữ số như Math.round(x * 10) / 10 của web (nửa lên)."""
    return math.floor(value * 10 + 0.5) / 10


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        n = float(value)
    else:
        text = str(value).strip().replace(",", ".")
        if not text:
            return None
        try:
            n = float(text)
        except ValueError:
            return None
    return n if math.isfinite(n) else None


@dataclass(frozen=True)
class CatalogEntry:
    ma_thuoc: str
    dm_id: str
    ten: str
    ham_luong_mg: float | None  # hàm lượng một lọ đã đổi ra mg (đơn vị g -> x1000)
    nong_do: float | None  # mg/ml sau pha; None = không có (dung môi, ô trống)
    dang_bao_che: str = ""
    thong_tin_nhan: str = ""  # "Sử dụng trong 24 giờ kể từ lúc pha" (đã bỏ khi danh mục tắt hiển thị)
    bao_quan: str = ""  # "Bảo quản từ 2 - 8°C" (đã bỏ khi danh mục tắt hiển thị)

    def label_notes(self) -> tuple[str, ...]:
        """Các dòng Lưu ý quan trọng in trên nhãn, theo thứ tự nhãn web."""
        notes = []
        if self.thong_tin_nhan:
            notes.append(f"[!]{self.thong_tin_nhan}")
        if self.bao_quan:
            notes.append(f"[*]{self.bao_quan}")
        return tuple(notes)


@dataclass
class DrugCatalog:
    entries: dict[str, CatalogEntry]
    source: str = ""
    read_at: str = ""

    def get(self, ma_thuoc: str) -> CatalogEntry | None:
        return self.entries.get(str(ma_thuoc or "").strip())

    @property
    def with_concentration(self) -> int:
        return sum(1 for e in self.entries.values() if e.nong_do)

    @classmethod
    def from_json(cls, data: Any) -> "DrugCatalog":
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("file danh mục không đúng dạng (thiếu items)")
        entries: dict[str, CatalogEntry] = {}
        conflict: set[str] = set()
        for raw in data["items"]:
            if not isinstance(raw, dict):
                continue
            ma = str(raw.get("ma_thuoc") or "").strip()
            if not ma:
                continue
            mg = _num(raw.get("ham_luong_mg"))
            if mg is not None:
                if str(raw.get("don_vi_ham_luong") or "mg").strip().lower() == "g":
                    mg *= 1000
                if mg <= 0:
                    mg = None
            nd = _num(raw.get("nong_do"))
            if nd is not None and nd <= 0:
                nd = None
            entry = CatalogEntry(ma, str(raw.get("dm_id") or ""), str(raw.get("ten_thuong_mai") or ""), mg, nd,
                                 str(raw.get("dang_bao_che") or ""),
                                 _note(raw.get("thong_tin_nhan"), raw.get("hien_thi_thong_tin_nhan")),
                                 _note(raw.get("bao_quan"), raw.get("hien_thi_bao_quan")))
            old = entries.get(ma)
            if old is not None and (old.nong_do, old.ham_luong_mg, old.label_notes()) != (
                entry.nong_do, entry.ham_luong_mg, entry.label_notes()
            ):
                conflict.add(ma)  # một mã dược hai dòng khác nhau: không dùng mã này
            entries[ma] = entry
        for ma in conflict:
            entries.pop(ma, None)
        return cls(entries, str(data.get("source") or ""), str(data.get("read_at") or ""))


def _note(text: Any, show: Any) -> str:
    """Chữ Lưu ý của danh mục: bỏ khi cờ hiển thị là 0 (như web: thiếu cờ thì coi như hiện), bỏ "null"."""
    if show is False or (show is not None and not isinstance(show, bool) and _num(show) == 0):
        return ""
    value = " ".join(str(text or "").split())
    return "" if value.lower() in ("", "null", "none") else value


def from_worker(data: Any, now: datetime) -> dict[str, Any]:
    """Đổi trả lời của worker sang dạng file của app. Trả lời không đúng dạng thì ValueError.

    Worker trả mỗi thuốc của danh mục một dòng, kèm danh sách mã dược nối tới nó (maThuoc). hamLuongMg đã đổi ra mg và
    nongDoMgMl chỉ có với thuốc chính (Loai = Active); dung môi để trống, app không tính ml."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("worker trả danh mục không đúng dạng")
    items = []
    for raw in data["items"]:
        if not isinstance(raw, dict):
            continue
        codes = raw.get("maThuoc")
        codes = codes if isinstance(codes, list) else [codes]
        for ma in codes:
            if not isinstance(ma, str) or not ma.strip():
                continue
            items.append({
                "ma_thuoc": ma.strip(), "dm_id": raw.get("id"), "ten_thuong_mai": raw.get("tenThuongMai"),
                "ham_luong_mg": raw.get("hamLuongMg"), "don_vi_ham_luong": "mg", "nong_do": raw.get("nongDoMgMl"),
                "dang_bao_che": raw.get("dangBaoChe"),
                "thong_tin_nhan": raw.get("thongTinNhan"), "hien_thi_thong_tin_nhan": raw.get("hienThiThongTinNhan"),
                "bao_quan": raw.get("baoQuanSauPhaChe"), "hien_thi_bao_quan": raw.get("hienThiBaoQuanSauPhaChe"),
            })
    return {"source": "worker", "read_at": now.astimezone().isoformat(timespec="seconds"), "items": items}


class CatalogSync:
    """Tải danh mục từ worker mỗi SYNC_SECONDS giây, ghi đè file của app (ghi tạm rồi đổi tên)."""

    def __init__(self, path: Path, seconds: float = SYNC_SECONDS, now: Callable[[], datetime] = datetime.now):
        self.path = path
        self.seconds = seconds
        self._now = now
        self._next = 0.0
        self.last_error = ""

    def maybe_sync(self, client: Any) -> bool:
        if client is None or time.monotonic() < self._next:
            return False
        self._next = time.monotonic() + self.seconds
        try:
            data = from_worker(client.get_catalog(), self._now())
            DrugCatalog.from_json(data)  # kiểm tra trước khi ghi
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001 - giữ bản cũ (còn hạn 24 giờ), lượt sau thử lại
            self.last_error = str(exc)[:200]
            log.warning("Không tải được danh mục pha thuốc từ worker: %s", exc)
            return False


class CatalogFile:
    """Đọc data/danh-muc-pha-thuoc.json, đọc lại khi file đổi. Không có file, file hỏng hoặc bản lưu quá 24 giờ: None
    (ô ml để trống)."""

    def __init__(self, path: Path, now: Callable[[], datetime] = datetime.now, max_age: timedelta = MAX_AGE):
        self.path = path
        self._now = now
        self.max_age = max_age
        self._lock = threading.Lock()
        self._mtime: float | None = None
        self._catalog: DrugCatalog | None = None
        self.error = ""

    def get(self) -> DrugCatalog | None:
        with self._lock:
            try:
                mtime = self.path.stat().st_mtime
            except OSError:
                self._mtime, self._catalog, self.error = None, None, ""
                return None
            if mtime != self._mtime:
                self._mtime = mtime
                try:
                    with open(self.path, encoding="utf-8") as fh:
                        self._catalog = DrugCatalog.from_json(json.load(fh))
                    self.error = ""
                    log.info("Đọc danh mục pha thuốc: %d mã dược, %d có nồng độ",
                             len(self._catalog.entries), self._catalog.with_concentration)
                except (OSError, ValueError) as exc:
                    self._catalog = None
                    self.error = str(exc)[:200]
                    log.warning("File danh mục pha thuốc lỗi, ô ml để trống: %s", exc)
            cat = self._catalog
            if cat is not None and self.max_age is not None:
                try:
                    read = datetime.fromisoformat(cat.read_at)
                    now = self._now()
                    if read.tzinfo is not None and now.tzinfo is None:
                        now = now.astimezone()
                    if now - read > self.max_age:
                        self.error = f"danh mục lấy lúc {cat.read_at[:16].replace('T', ' ')}, quá 24 giờ"
                        return None
                except (TypeError, ValueError):
                    self.error = "danh mục không ghi lúc lấy"
                    return None
            return cat
