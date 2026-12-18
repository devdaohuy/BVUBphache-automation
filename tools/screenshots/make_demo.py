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
# cấu hình mẫu của app (tạm dừng khi mở, không gửi worker, không in)
cfg = (repo / "src/bvubphache_automation/resources/config.example.toml").read_text(encoding="utf-8")
cfg = cfg.replace("start_paused = false", "start_paused = true")
assert "start_paused = true" in cfg
(demo / "config.toml").write_text(cfg, encoding="utf-8")
print("ok")
