"""Dựng nhãn pha chế từ dòng thuốc trong kho đơn của app, và quy tắc chặn in (bản 0.8).

Flow anh Huy chốt ngày 18/12/2026: in bằng mẫu nhãn của app (printing/order_label.py). Mỗi đơn một nhãn:
- Thuốc sử dụng = biệt dược của các dòng thuốc (không phải dung môi), liều = tổng hàm lượng các lọ.
  Bản 0.9 (anh chốt 23/12): số ml cần rút = hàm lượng / nồng độ, nồng độ lấy ở danh mục pha thuốc (printing/catalog.py),
  khớp thuốc theo mã dược như web, làm tròn một chữ số như web. Không có trong danh mục / không có nồng độ: để trống ml.
- Thành phần pha chế = từng dòng thuốc và dung môi, kèm lô và hạn dùng nếu file Đã pha có.
- STT pha chế và dịch vụ/BHYT do khoa dược nhập trong app (không có trong file eHospital).

Không in tự động (để DS in tay trên web) khi:
- Trong đơn có hai thuốc cùng hoạt chất mà khác biệt dược (quy tắc anh chốt; báo Telegram ngay).
  Cùng biệt dược khác hàm lượng (Docetaxel EBEWE 20mg + 80mg) vẫn in.
- Đơn có từ hai hoạt chất trở lên kèm dung môi: trên web mỗi thuốc một nhãn với dung môi riêng, app chưa biết
  dung môi nào đi với thuốc nào, nên không đoán. (Nhiều thuốc mà không có dung môi thì mỗi thuốc một nhãn.)
- Không đọc được hàm lượng để tính liều.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from .catalog import DrugCatalog, round1
from .order_label import Component, OrderLabel

VEHICLE_UNITS = {"chai", "tui", "túi", "bịch", "bich"}
VEHICLE_NAMES = ("natri clorid", "natri chlorid", "sodium chloride", "glucose", "dextrose", "ringer", "nuoc cat")


@dataclass(frozen=True)
class LabelLine:
    """Một dòng thuốc của đơn, đủ để dựng nhãn."""

    format: str  # YEU_CAU_PHA | DA_PHA
    ma_don: str
    khoa: str
    ten_bn: str
    ma_bn: str
    ngay_sinh: str
    ma_thuoc: str
    ten_thuoc: str  # tên đã chuẩn hóa như web, ví dụ "Docetaxel EBEWE 80mg/8ml"
    hoat_chat: str  # "Docetaxel"
    ham_luong: str  # "80mg/8ml"
    don_vi: str  # "Lọ"
    so_luong: float | None
    so_lo: str = ""
    han_dung: str = ""  # YYYY-MM-DD
    ngay_pha: str = ""  # YYYY-MM-DD (file Đã pha)


@dataclass
class LabelPlan:
    """Kết quả dựng nhãn cho một đơn: labels để in, hoặc lý do không in tự động."""

    labels: list[OrderLabel] = field(default_factory=list)
    blocked: bool = False  # trùng hoạt chất khác biệt dược
    reason: str = ""  # lời dễ hiểu cho DS
    detail: str = ""  # chi tiết (tên thuốc), không có tên bệnh nhân
    source: str = ""  # file dùng để dựng: DA_PHA hoặc YEU_CAU_PHA

    @property
    def ok(self) -> bool:
        return bool(self.labels) and not self.reason


def fold(text: str) -> str:
    """Chữ thường, bỏ dấu, gộp khoảng trắng (để so tên thuốc / hoạt chất)."""
    text = unicodedata.normalize("NFD", str(text or "")).replace("đ", "d").replace("Đ", "D")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.casefold().split())


def is_vehicle(line: LabelLine) -> bool:
    if fold(line.don_vi) in {fold(u) for u in VEHICLE_UNITS}:
        return True
    name = fold(line.hoat_chat or line.ten_thuoc)
    return any(name.startswith(v) for v in VEHICLE_NAMES)


_STRENGTH = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|ug|g|ml|iu|ui|%|mmol|meq)\b(?:\s*/\s*\d*(?:[.,]\d+)?\s*(?:ml|mg|g|l)\b)?",
    re.IGNORECASE,
)


def brand_key(line: LabelLine) -> str:
    """Biệt dược = tên thuốc bỏ hàm lượng / quy cách: "Docetaxel EBEWE 80mg/8ml" -> "docetaxel ebewe"."""
    name = _STRENGTH.sub(" ", line.ten_thuoc or "")
    name = re.sub(r"[()\[\],;]+", " ", name)
    return fold(name)


def brand_display(line: LabelLine) -> str:
    name = _STRENGTH.sub(" ", line.ten_thuoc or "")
    name = re.sub(r"[()\[\],;]+", " ", name)
    return " ".join(name.split())


def active_key(line: LabelLine) -> str:
    """Hoạt chất (bỏ hàm lượng). Thiếu cột hoạt chất thì lấy biệt dược."""
    hc = line.hoat_chat or ""
    hc = _STRENGTH.sub(" ", hc)
    return fold(hc) or brand_key(line)


def same_active_conflicts(lines: list[LabelLine]) -> list[tuple[str, list[str]]]:
    """Các hoạt chất có từ hai biệt dược khác nhau trong cùng đơn: [(hoạt chất, [tên thuốc...])]."""
    groups: dict[str, dict[str, str]] = {}
    shown: dict[str, str] = {}
    for line in lines:
        if is_vehicle(line):
            continue
        key = active_key(line)
        if not key:
            continue
        shown.setdefault(key, (line.hoat_chat or brand_display(line)).strip())
        groups.setdefault(key, {}).setdefault(brand_key(line), line.ten_thuoc)
    return [(shown[k], list(brands.values())) for k, brands in groups.items() if len(brands) > 1]


_MG = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mg|mcg|µg|ug|g)\b", re.IGNORECASE)
_ML = re.compile(r"/\s*(\d+(?:[.,]\d+)?)?\s*ml\b", re.IGNORECASE)


def _num(text: str) -> float:
    return float(text.replace(",", "."))


_PER_ML = re.compile(r"^\s*/\s*ml\b", re.IGNORECASE)


def strength_mg_ml(line: LabelLine) -> tuple[float, float | None] | None:
    """Hàm lượng một đơn vị (lọ): (mg, ml hoặc None). Đọc ở cột hàm lượng, không có thì ở tên thuốc.

    "10mg/ml" là nồng độ, không phải hàm lượng một lọ (eHospital ghi vậy cho Docetaxel EBEWE): bỏ qua cột đó, đọc
    ở tên thuốc ("Docetaxel EBEWE 80mg/8ml" -> 80 mg)."""
    for text in (line.ham_luong, line.ten_thuoc):
        m = _MG.search(text or "")
        if not m:
            continue
        if _PER_ML.match((text or "")[m.end():]):
            continue
        mg = _num(m.group(1))
        unit = m.group(2).lower()
        if unit == "g":
            mg *= 1000
        elif unit in ("mcg", "µg", "ug"):
            mg /= 1000
        ml = None
        rest = (text or "")[m.end():]
        mm = _ML.match(rest.strip()) if rest.strip().startswith("/") else None
        if mm:
            ml = _num(mm.group(1)) if mm.group(1) else 1.0
        return mg, ml
    return None


def fmt_num(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def day_vn(iso: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (iso or "")[:10])
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else (iso or "")


def birth_year(text: str) -> str:
    m = re.search(r"(19|20)\d{2}", text or "")
    return m.group(0) if m else (text or "").strip()


def plan_label(
    lines: list[LabelLine], stt: str, dich_vu: bool | None, today: datetime, catalog: DrugCatalog | None = None
) -> LabelPlan:
    """Dựng nhãn cho một đơn. Có dòng của file Đã pha (có lô, hạn dùng) thì dùng, không thì dùng file Yêu cầu pha."""
    da_pha = [ln for ln in lines if ln.format == "DA_PHA"]
    use = da_pha or [ln for ln in lines if ln.format == "YEU_CAU_PHA"] or list(lines)
    plan = LabelPlan(source=use[0].format if use else "")
    if not use:
        plan.reason = "Đơn không có dòng thuốc"
        return plan

    conflicts = same_active_conflicts(use)
    if conflicts:
        plan.blocked = True
        plan.reason = "Trùng hoạt chất khác biệt dược"
        plan.detail = "; ".join(f"{hc}: {', '.join(names)}" for hc, names in conflicts)
        return plan

    drugs = [ln for ln in use if not is_vehicle(ln)]
    vehicles = [ln for ln in use if is_vehicle(ln)]
    if not drugs:
        plan.reason = "Đơn chỉ có dung môi, không có thuốc"
        return plan
    groups: dict[str, list[LabelLine]] = {}
    for ln in drugs:
        groups.setdefault(active_key(ln), []).append(ln)
    if len(groups) > 1 and vehicles:
        plan.reason = "Đơn có nhiều thuốc và dung môi, cần in tay trên web"
        plan.detail = ", ".join(dict.fromkeys(ln.ten_thuoc for ln in drugs + vehicles))
        return plan

    first = use[0]
    ngay_pha = next((ln.ngay_pha for ln in use if ln.ngay_pha), "") or today.strftime("%Y-%m-%d")
    loai = "" if dich_vu is None else ("DỊCH VỤ" if dich_vu else "BHYT")
    labels = []
    for group in groups.values():
        try:
            lieu = _dose_text(group, catalog)
        except DoseConflict as exc:
            plan.reason = "Hàm lượng ở danh mục pha thuốc khác tên thuốc, cần in tay trên web"
            plan.detail = str(exc)
            return plan
        if lieu is None:
            plan.reason = "Không đọc được hàm lượng thuốc"
            plan.detail = ", ".join(ln.ten_thuoc for ln in group)
            return plan
        parts = group + (vehicles if len(groups) == 1 else [])
        labels.append(
            OrderLabel(
                so_thu_tu=(stt or "").strip(),
                loai=loai,
                ma_don=first.ma_don,
                khoa=(first.khoa or "").upper(),
                ngay_pha=day_vn(ngay_pha),
                ho_ten=(first.ten_bn or "").upper(),
                ma_bn=first.ma_bn,
                nam_sinh=birth_year(first.ngay_sinh),
                ten_thuoc=brand_display(group[0]).upper(),
                lieu=lieu,
                thanh_phan=tuple(_component(ln) for ln in parts),
            )
        )
    plan.labels = labels
    return plan


class DoseConflict(ValueError):
    """Hàm lượng một lọ ở danh mục pha thuốc khác hàm lượng đọc trên tên thuốc: có thể khớp nhầm, không in."""


def dose_mg_ml(group: list[LabelLine], catalog: DrugCatalog | None = None) -> tuple[float, float | None] | None:
    """(tổng hàm lượng mg, số ml cần rút hoặc None), chưa làm tròn. Không đọc được hàm lượng thì None.

    Hàm lượng một lọ: lấy ở danh mục pha thuốc nếu có (như web), không thì đọc ở cột hàm lượng / tên thuốc.
    Số ml = tổng mg / nồng độ của danh mục. Mọi dòng của nhóm phải có trong danh mục và cùng một nồng độ, không thì
    để trống (không đoán)."""
    total_mg = 0.0
    concentrations: set[float] = set()
    all_known = catalog is not None
    for ln in group:
        if ln.so_luong is None:
            return None
        entry = catalog.get(ln.ma_thuoc) if catalog is not None else None
        st = strength_mg_ml(ln)
        mg = entry.ham_luong_mg if entry is not None and entry.ham_luong_mg else None
        if mg is not None and st is not None and abs(st[0] - mg) > 1e-6:
            raise DoseConflict(f"{ln.ten_thuoc}: danh mục {fmt_num(mg)} mg, tên thuốc {fmt_num(st[0])} mg")
        if mg is None:
            if st is None:
                return None
            mg = st[0]
        total_mg += mg * ln.so_luong
        if entry is None or not entry.nong_do:
            all_known = False
        else:
            concentrations.add(entry.nong_do)
    ml = total_mg / next(iter(concentrations)) if all_known and len(concentrations) == 1 else None
    return total_mg, ml


def _dose_text(group: list[LabelLine], catalog: DrugCatalog | None = None) -> str | None:
    """Liều trên nhãn: "200 mg - 33,3 ml" (ml = hàm lượng / nồng độ). Không biết nồng độ: chỉ "200 mg"."""
    dose = dose_mg_ml(group, catalog)
    if dose is None:
        return None
    mg, ml = dose
    text = f"{fmt_num(round1(mg))} mg"
    if ml is not None and ml > 0:
        text += f" - {fmt_num(round1(ml))} ml"
    return text


def _component(ln: LabelLine) -> Component:
    qty = f"{fmt_num(ln.so_luong)} {ln.don_vi}".strip() if ln.so_luong is not None else ln.don_vi
    return Component(ten=ln.ten_thuoc.strip(), so_luong=qty, lo=ln.so_lo, han_dung=day_vn(ln.han_dung))
