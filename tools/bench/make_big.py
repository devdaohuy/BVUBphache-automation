"""Nhân dữ liệu giả của make_demo.py lên N lần (mỗi lần mã đơn khác) để đo cuộn trang Danh sách đơn.

Cách dùng: python tools/bench/make_big.py <thư mục demo> <số lần>
"""
import os, sys, time, openpyxl
from pathlib import Path
demo = Path(sys.argv[1]); times = int(sys.argv[2])
for f, col in (("YeuCau_20261218_080000.xlsx", "H"), ("DaPha_20261218_080000.xlsx", "F")):
    p = demo / "exports" / f
    wb = openpyxl.load_workbook(p); ws = wb.worksheets[0]
    end = next(r for r in range(13, ws.max_row + 1) if ws.cell(r, 3).value == "Tổng cộng")
    rows = [[c.value for c in ws[r]] for r in range(13, end)]
    ci = openpyxl.utils.column_index_from_string(col) - 1
    n = len(rows) * (times - 1)
    ws.insert_rows(end, n)
    out = end - 1
    for k in range(1, times):
        for row in rows:
            out += 1
            for j, v in enumerate(row):
                if j == ci and v is not None and str(v).startswith("991218"):
                    v = str(v)[:6] + str(k).zfill(2) + str(v)[8:]
                ws.cell(row=out, column=j + 1, value=v)
    wb.save(p)
    old = time.time() - 600  # app chỉ đọc file đã yên 1 lúc
    os.utime(p, (old, old))
print("ok")
