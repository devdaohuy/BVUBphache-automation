"""Tạo thư mục demo với dữ liệu giả (từ vector test, tên bệnh nhân giả) để chụp màn hình.

Cách dùng: python tools/screenshots/make_demo.py <thư mục repo> <thư mục demo>
"""
import json, os, shutil, sys, time
from datetime import datetime, timedelta
from pathlib import Path
import openpyxl

repo = Path(sys.argv[1]); demo = Path(sys.argv[2])
shutil.rmtree(demo, ignore_errors=True)
(demo / "exports" / "da-gui" / "2026-12-17").mkdir(parents=True)
(demo / "data").mkdir()
V = repo / "docs/automation-import/vectors"
KHOA = ["Khoa Hóa trị A (giả)", "Khoa Hóa trị B (giả)", "Khoa Nội 1 (giả)", "Khoa Xạ trị (giả)"]

def build(src, dst, day, col_ma, col_khoa, col_date, mtime, blank=None, prefix="99"):
    wb = openpyxl.load_workbook(src); ws = wb.worksheets[0]
    for r in range(13, ws.max_row + 1):
        ma = ws[f"{col_ma}{r}"].value
        ma = str(ma) if isinstance(ma, (int, float)) else ma
        if isinstance(ma, str) and ma.startswith("9912"):
            ws[f"{col_ma}{r}"] = prefix + day.strftime("%m%d") + ma[6:]
        d = ws[f"{col_date}{r}"].value
        if isinstance(d, datetime):
            ws[f"{col_date}{r}"] = d.replace(year=day.year, month=day.month, day=day.day)
        k = ws[f"{col_khoa}{r}"].value
        if k:
            ws[f"{col_khoa}{r}"] = KHOA[(r + day.day) % len(KHOA)]
    if blank:
        for cell in blank: ws[cell] = None
    wb.save(dst); os.utime(dst, (mtime, mtime))

now = time.time()
d17, d18 = datetime(2026, 12, 17), datetime(2026, 12, 18)
build(V/"yeu-cau-pha.xlsx", demo/"exports/da-gui/2026-12-17/YeuCau_20261217_160000.xlsx", d17, "H", "J", "C", now-30000)
build(V/"da-pha.xlsx", demo/"exports/DaPha_20261217_170000.xlsx", d17, "F", "H", "C", now-29900)
build(V/"yeu-cau-pha.xlsx", demo/"exports/YeuCau_20261218_080000.xlsx", d18, "H", "J", "C", now-600, blank=["J15"])
build(V/"da-pha.xlsx", demo/"exports/DaPha_20261218_080000.xlsx", d18, "F", "H", "C", now-500)
hist = {"time": "2026-12-17T16:05:00", "target": "yeu_cau", "format": "YEU_CAU_PHA",
        "file": "YeuCau_20261217_160000.xlsx", "rows": 70, "job_id": "job-demo", "status": "xong",
        "new_ma_don": ["9912170001", "9912170002"], "worker": "bvubphache-worker-staging.bvubphache.workers.dev"}
(demo/"data/import-history.jsonl").write_text(json.dumps(hist) + "\n", encoding="utf-8")
# kết quả tra app web giả cho ngày 18/12: phần lớn đơn đã có trên web, vài đơn chưa có
sys.path.insert(0, str(repo / "src"))
from bvubphache_automation.orders.store import DB_NAME, OrderStore
ma_18 = []
for f, col in (("YeuCau_20261218_080000.xlsx", "H"), ("DaPha_20261218_080000.xlsx", "F")):
    ws = openpyxl.load_workbook(demo / "exports" / f).worksheets[0]
    for r in range(13, ws.max_row + 1):
        v = ws[f"{col}{r}"].value
        v = str(v) if isinstance(v, (int, float)) else v
        if isinstance(v, str) and v.startswith("991218") and v not in ma_18:
            ma_18.append(v)
missing = ma_18[2::4]
found = {m: {"trangThai": "Đợi", "soThuoc": 2, "soLanInNhan": 0} for m in ma_18 if m not in missing}
store = OrderStore(demo / "data" / DB_NAME)
store.save_web_status(found, missing, "bvubphache-worker-staging.bvubphache.workers.dev", datetime(2026, 12, 18, 8, 5))
# trang In nhãn: DS đã nhập STT / dịch vụ cho một số đơn, vài đơn đã in (dữ liệu giả)
for i, m in enumerate(ma_18[:10]):
    store.set_label_input(m, str(90 + i), i % 3 != 2, now=datetime(2026, 12, 18, 8, 10))
store.set_label_job(ma_18[3], "printed", datetime(2026, 12, 18, 8, 12), printed_at="2026-12-18T08:12:05+07:00",
                    reported_at="2026-12-18T08:12:06", labels=1)
store.set_label_job(ma_18[4], "web_printed", datetime(2026, 12, 18, 8, 12), reason="Web báo đã in nhãn")
store.close() if hasattr(store, "close") else None
from bvubphache_automation.settings import SettingsStore
st = SettingsStore(demo / "data" / "settings.json")
for k in KHOA:
    st.add_khoa(k)
    st.set_auto_print(k, k != KHOA[1])
st.set_printer_name("SATO WS408 SZPL")  # máy in giả: shoot.py thay phần hỏi Windows bằng trạng thái giả
# danh mục pha thuốc giả (mã dược giả của vector test) để nhãn có số ml và phần Lưu ý quan trọng
NAVELBINE = "4.114"  # mã dược giả của Navelbine trong vector test
(demo / "data" / "danh-muc-pha-thuoc.json").write_text(json.dumps({
    "source": "dữ liệu giả", "read_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    "items": [{"ma_thuoc": "4.101", "dm_id": 2, "ten_thuong_mai": "Anzatax 100mg/16,7ml", "ham_luong_mg": 100,
               "don_vi_ham_luong": "mg", "nong_do": 6, "dang_bao_che": "Dung dịch",
               "thong_tin_nhan": "Sử dụng trong 24 giờ kể từ lúc pha", "bao_quan": "Bảo quản từ 2 - 8°C"},
              {"ma_thuoc": "4.102", "dm_id": 32, "ten_thuong_mai": "Gemcitabine 1000mg", "ham_luong_mg": 1000,
               "don_vi_ham_luong": "mg", "nong_do": 38, "dang_bao_che": "Bột",
               "thong_tin_nhan": "Sử dụng trong 24 giờ kể từ lúc pha", "bao_quan": "Bảo quản ở nhiệt độ thường"},
              {"ma_thuoc": NAVELBINE, "dm_id": 50, "ten_thuong_mai": "Navelbine 10mg/1ml", "ham_luong_mg": 10,
               "don_vi_ham_luong": "mg", "nong_do": 10, "dang_bao_che": "Dung dịch",
               "thong_tin_nhan": "Sử dụng trong 24 giờ kể từ lúc pha", "bao_quan": "Bảo quản từ 2 - 8°C"}]},
    ensure_ascii=False), encoding="utf-8")
print("web_status:", len(found), "found,", len(missing), "missing")
# cấu hình mẫu của app (tạm dừng khi mở, không gửi worker, không in)
cfg = (repo / "src/bvubphache_automation/resources/config.example.toml").read_text(encoding="utf-8")
cfg = cfg.replace("start_paused = false", "start_paused = true")
assert "start_paused = true" in cfg
(demo / "config.toml").write_text(cfg, encoding="utf-8")
print("ok")
