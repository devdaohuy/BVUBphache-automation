"""Danh mục pha thuốc cho nhãn (bản 0.9): nồng độ sau pha để tính số ml cần rút.

Công thức anh Huy (23/12/2026): ml rút = hàm lượng (mg) / nồng độ (mg/ml). Nồng độ lấy ở bảng danh mục pha thuốc
(dmphathuoc.NongDo). Cách khớp thuốc giống web: mã dược (DMThuoc.MaThuoc) -> DMThuoc.DmphathuocId -> dmphathuoc.
Web làm tròn hàm lượng và số ml một chữ số thập phân (Math.round(x * 10) / 10), app làm y như vậy.

Thuốc không có trong danh mục, hoặc danh mục không có nồng độ (dung môi, ô trống): app để trống ô ml, không đoán.

File: data/danh-muc-pha-thuoc.json cạnh file .exe (không đưa vào mã nguồn vì là dữ liệu của bệnh viện):
  {"source": "...", "read_at": "2026-12-23T09:30:00+07:00",
   "items": [{"ma_thuoc": "25.00943", "dm_id": 9, "ten_thuong_mai": "Docetaxel EBEWE 80mg/8ml",
              "ham_luong_mg": 80, "don_vi_ham_luong": "mg", "nong_do": 10, "dang_bao_che": "Dung dịch"}]}
"""

from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

FILE_NAME = "danh-muc-pha-thuoc.json"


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
                                 str(raw.get("dang_bao_che") or ""))
            old = entries.get(ma)
            if old is not None and (old.nong_do, old.ham_luong_mg) != (entry.nong_do, entry.ham_luong_mg):
                conflict.add(ma)  # một mã dược hai dòng khác nhau: không dùng mã này
            entries[ma] = entry
        for ma in conflict:
            entries.pop(ma, None)
        return cls(entries, str(data.get("source") or ""), str(data.get("read_at") or ""))


class CatalogFile:
    """Đọc data/danh-muc-pha-thuoc.json, đọc lại khi file đổi. Không có file hoặc file hỏng: None (ô ml để trống)."""

    def __init__(self, path: Path):
        self.path = path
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
            return self._catalog
