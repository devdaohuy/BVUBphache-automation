"""Đo thời gian mở từng trang của app (dữ liệu giả tự sinh, không gửi gì, không in gì).

Cách dùng:
  PYTHONPATH=src python tools/bench/switch_pages.py <file kết quả> [--orders 100] [--days 10] [--ten "0.9.3"]
  python tools/bench/switch_pages.py --so-sanh truoc.json sau.json <file .md>

Đo được cả bản cũ (PYTHONPATH trỏ tới src của bản cũ) lẫn bản mới, để so trước và sau trên cùng một máy.
Với mỗi trang, tính từ lúc gọi show() (bấm vào mục trên sidebar):
  hiện   = lúc trang vẽ xong lần đầu trên màn hình;
  xong   = lúc trang đứng yên và bảng đã có dữ liệu mới nhất;
  nghẽn  = quãng dài nhất app không nhận được bấm chuột.
Các tình huống:
  lần đầu  = mở lần đầu sau khi bật app;
  mở lại   = dữ liệu không đổi từ lần mở trước;
  có mới   = kho đơn vừa có thay đổi (lượt đọc file / tra web, thường là mỗi phút một lần);
  máy bận  = như "có mới", đồng thời luồng nền đang đọc file Excel.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DRUGS = [  # thuốc, hoạt chất, hàm lượng, đơn vị (tên biệt dược giả)
    ("Taxagia 100mg/16,7ml", "Paclitaxel", "100mg/16,7ml", "Lọ"), ("Gemgia 1000mg", "Gemcitabine", "1000mg", "Lọ"),
    ("Oxagia 50mg", "Oxaliplatin", "50mg", "Lọ"), ("Docegia 80mg/8ml", "Docetaxel", "80mg/8ml", "Lọ"),
    ("Cisgia 50mg/50ml", "Cisplatin", "50mg/50ml", "Lọ"), ("Irigia 40mg/2ml", "Irinotecan", "40mg/2ml", "Lọ"),
]
FLUIDS = [("Natri clorid 0,9% 500ml", "Natri clorid", "0,9%/500ml", "Chai"), ("Glucose 5% 250ml", "Glucose", "5%/250ml", "Chai")]
KHOA = [f"Khoa thử {i:02d} (giả)" for i in range(1, 25)]
HEADERS = ["STT", "Mã đơn", "Mã BN", "Tên bệnh nhân", "Ngày sinh", "Khoa", "Ngày y lệnh", "Mã dược", "Tên thuốc",
           "Tên hoạt chất - hàm lượng", "Đơn vị", "Số lượng", "Số lô", "Hạn dùng", "Ngày pha", "Kho", "Bác sĩ", "Ghi chú"]


def make_rows(day: datetime, orders: int, fmt: str, rnd: random.Random):
    rows, raw, idx = [], {}, 12
    for n in range(orders):
        ma_don = f"99{day:%m%d}{n:04d}"
        drugs = [DRUGS[(n + k) % len(DRUGS)] for k in range(1 + n % 3 // 2)] + [FLUIDS[n % 2]]
        if n % 3:
            drugs.append((DRUGS[n % len(DRUGS)][0], *DRUGS[n % len(DRUGS)][1:]))
        for k, (ten, hc, hl, dv) in enumerate(drugs):
            idx += 1
            code = f"9.{100 + [d[0] for d in DRUGS + FLUIDS].index(ten)}"
            lot = f"LG{(n + k) % 40:03d}" if fmt == "DA_PHA" else ""
            text = f"{day + timedelta(hours=7, minutes=n % 400):%d/%m/%Y %H:%M:%S}"
            row = {"sourceFormat": fmt, "rowKey": f"{ma_don}|{code}|{k}|{lot}", "MaDon": ma_don, "MaBN": f"BN{n:06d}",
                   "TenBenhNhan": f"Người Thử {n:04d}", "NgaySinh": "1970-01-01", "Khoa": KHOA[n % len(KHOA)],
                   "NgayYLenh": f"{day:%Y-%m-%d}", "NgayPha": f"{day:%Y-%m-%d}" if fmt == "DA_PHA" else "",
                   "MaThuoc": code, "TenThuoc": ten, "HoatChat": hc, "HamLuong": hl, "DonVi": dv, "LieuDung": 1 + n % 3,
                   "SoLo": lot, "HanDung": "2028-01-31" if lot else "", "rawIndex": idx}
            rows.append(row)
            values = [str(idx - 12), ma_don, row["MaBN"], row["TenBenhNhan"], "01/01/1970", row["Khoa"], text, code, ten,
                      f"{hc} - {hl}", dv, str(row["LieuDung"]), lot, "31/01/2028" if lot else "", "", "Kho giả", "BS Giả", ""]
            raw[idx] = list(zip(HEADERS, values))
    return rows, raw


def make_demo(demo: Path, orders: int, days: int) -> None:
    from bvubphache_automation.orders.store import DB_NAME, OrderStore
    from bvubphache_automation.settings import SettingsStore

    (demo / "data").mkdir(parents=True)
    (demo / "exports").mkdir()
    store = OrderStore(demo / "data" / DB_NAME)
    rnd = random.Random(1)
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for d in range(days - 1, -1, -1):
        day = today - timedelta(days=d)
        for fmt, count in (("YEU_CAU_PHA", orders), ("DA_PHA", int(orders * 0.7))):
            rows, raw = make_rows(day, count, fmt, rnd)
            fid = store.add_file(f"gia-{d}-{fmt}", f"{fmt}_{day:%Y%m%d}.xlsx", "da_doc", fmt=fmt, rows=len(rows))
            store.upsert_lines(fid, rows, raw, {})
        codes = [f"99{day:%m%d}{n:04d}" for n in range(orders)]
        store.save_web_status({c: {"trangThai": "Đợi", "soThuoc": 2, "soLanInNhan": 0} for c in codes[::2]}, codes[1::2],
                              "ban-thu-staging")
    store.close()
    st = SettingsStore(demo / "data" / "settings.json")
    for i, k in enumerate(KHOA):
        st.add_khoa(k)
        st.set_auto_print(k, i % 3 != 0)
    cfg = (REPO / "src/bvubphache_automation/resources/config.example.toml").read_text(encoding="utf-8")
    cfg = cfg.replace("start_paused = false", "start_paused = true").replace('hotkey_export = "ctrl+alt+e"', 'hotkey_export = ""')
    (demo / "config.toml").write_text(cfg, encoding="utf-8")


class Bench:
    def __init__(self, app, repeats: int):
        self.app, self.root, self.repeats = app, app.root, repeats
        self.out: dict[str, dict[str, dict[str, float]]] = {}

    def settled(self, key: str) -> bool:
        """Trang đứng yên và có dữ liệu mới nhất (bản cũ: hết hiệu ứng trượt; bản mới: hết việc nạp nền)."""
        app, page = self.app, self.app.pages[key]
        if hasattr(app, "page_ready"):
            return bool(app.page_ready(key))
        return page.winfo_manager() == "pack" and page.winfo_x() == 0

    def open(self, key: str, change: bool) -> dict[str, float]:
        root, app = self.root, self.app
        if change:
            store = app.order_store
            store.save_web_status({}, [], "ban-thu-staging")  # như lượt tra web mỗi phút: revision tăng
        t0 = last = time.perf_counter()
        app.show(key)
        root.update()
        now = time.perf_counter()
        shown, block = now - t0, now - last
        while not self.settled(key):
            last = time.perf_counter()
            root.update()
            now = time.perf_counter()
            block = max(block, now - last)
            if now - t0 > 20:
                break
            time.sleep(0.001)
        last = time.perf_counter()
        root.update()
        now = time.perf_counter()
        block = max(block, now - last)
        return {"hien": shown * 1000, "xong": (now - t0) * 1000, "nghen": block * 1000}

    def idle(self, seconds: float) -> None:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.root.update()
            time.sleep(0.005)

    def case(self, name: str, change: bool, repeats: int) -> None:
        keys = [k for k in self.app.pages]
        got: dict[str, list[dict[str, float]]] = {k: [] for k in keys}
        for _ in range(repeats):
            for k in keys:
                if self.app.current == k:
                    self.app.show("log" if k != "log" else "overview")
                self.idle(0.25)
                got[k].append(self.open(k, change))
        self.out[name] = {
            k: {m: round(statistics.median(x[m] for x in v), 1) for m in v[0]} | {"max": round(max(x["xong"] for x in v), 1)}
            for k, v in got.items()
        }

    def run(self) -> None:
        self.idle(4.0)  # như người dùng: mở app, vài giây sau mới bấm sang trang khác
        first = {}
        for k in self.app.pages:
            if k == self.app.current:
                continue
            first[k] = {m: round(v, 1) for m, v in self.open(k, False).items()}
            first[k]["max"] = first[k]["xong"]
            self.idle(0.25)
        self.out["lần đầu"] = first
        self.case("mở lại", False, self.repeats)
        self.case("có mới", True, self.repeats)
        stop = threading.Event()

        def busy():
            from bvubphache_automation.orders import excel

            while not stop.is_set():
                excel.read_export(REPO / "docs/automation-import/vectors/da-pha.xlsx")

        t = threading.Thread(target=busy, daemon=True)
        t.start()
        self.case("máy bận", True, max(3, self.repeats // 2))
        stop.set()
        t.join(5)


def measure(args) -> None:
    import os

    from bvubphache_automation import main as m
    from bvubphache_automation.ui import main_window as mw

    out = Path(args.out).resolve()
    work = Path(tempfile.mkdtemp(prefix="bench-trang-"))
    demo = work / "demo"
    make_demo(demo, args.orders, args.days)
    os.chdir(demo)
    failed = []

    def run(self):
        self.root.geometry(args.size + "+0+0")
        self.root.update()

        def go():
            try:
                b = Bench(self, args.repeats)
                b.run()
                store = self.order_store.stats()
                out.write_text(json.dumps({"ten": args.ten, "don_moi_ngay": args.orders, "kho": store, "cua_so": args.size,
                                           "giao_dien": self.theme_name, "ket_qua": b.out}, ensure_ascii=False, indent=1),
                               encoding="utf-8")
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                failed.append(exc)
            finally:
                self.root.destroy()

        self.root.after(200, go)
        self.root.mainloop()

    mw.MainWindow.run = run
    code = m.main(["--config", str(demo / "config.toml")])
    print("ok" if not failed else "LỖI", out)
    sys.exit(1 if failed else code)


def compare(a: Path, b: Path, md: Path) -> None:
    x, y = (json.loads(p.read_text(encoding="utf-8")) for p in (a, b))
    lines = [f"Đơn mỗi ngày {x['don_moi_ngay']}, kho {x['kho']}, cửa sổ {x['cua_so']}, giao diện {x['giao_dien']}. Đơn vị ms.", ""]
    for case in x["ket_qua"]:
        lines += [f"### {case}", "", f"| Trang | hiện {x['ten']} | hiện {y['ten']} | xong {x['ten']} | xong {y['ten']} | nghẽn {x['ten']} | nghẽn {y['ten']} |",
                  "|---|---|---|---|---|---|---|"]
        for k, v in x["ket_qua"][case].items():
            w = y["ket_qua"][case][k]
            lines.append(f"| {k} | " + " | ".join(f"{v[m]:.0f} | {w[m]:.0f}" for m in ("hien", "xong", "nghen")) + " |")
        lines.append("")
    md.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    p = argparse.ArgumentParser()
    p.add_argument("--so-sanh", nargs=2, type=Path)
    p.add_argument("out")
    p.add_argument("--orders", type=int, default=100)
    p.add_argument("--days", type=int, default=10)
    p.add_argument("--repeats", type=int, default=7)
    p.add_argument("--size", default="1024x700")
    p.add_argument("--ten", default="bản này")
    a = p.parse_args()
    if a.so_sanh:
        compare(*a.so_sanh, Path(a.out))
    else:
        measure(a)
