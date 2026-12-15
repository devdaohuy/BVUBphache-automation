"""Công cụ dò control eHospital (ehos-inspector.exe).

Chạy trên máy BV, ở màn hình xuất Excel của eHospital. Công cụ ghi lại tên các cửa sổ,
nút, tab để điền vào config.toml của BVUBphache-automation.

Không đọc nội dung bảng dữ liệu (danh sách bệnh nhân, đơn thuốc): gặp bảng/lưới/danh sách
thì chỉ ghi tên của bảng rồi bỏ qua bên trong.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import os
import re
import sys
import zipfile
from pathlib import Path

VERSION = "0.1.0"
SKIP_INSIDE = {"DataGrid", "Table", "List", "Tree", "DataItem", "ListItem", "TreeItem", "Document"}
MAX_ELEMENTS = 4000
MAX_DEPTH = 14


def out_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    d = base / f"ket-qua-do_{dt.datetime.now():%Y%m%d_%H%M%S}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def info_of(elem) -> dict:
    ei = elem.element_info
    try:
        rect = ei.rectangle
        rect_s = f"({rect.left},{rect.top},{rect.right},{rect.bottom})"
    except Exception:  # noqa: BLE001
        rect_s = "?"
    return {
        "control_type": ei.control_type or "",
        "name": (ei.name or "").strip(),
        "auto_id": ei.automation_id or "",
        "class_name": ei.class_name or "",
        "rect": rect_s,
    }


def fmt(info: dict) -> str:
    return (
        f"[{info['control_type']}] name={info['name']!r} auto_id={info['auto_id']!r} "
        f"class={info['class_name']!r} rect={info['rect']}"
    )


def suggest_step(info: dict) -> str:
    """Gợi ý một dòng bước để chép vào config.toml."""
    action = "select" if info["control_type"] in ("TabItem", "ListItem", "TreeItem") else "click"
    parts = [f'action = "{action}"']
    # auto_id dạng chữ (tên control WinForms, ví dụ "btnExport") ổn định hơn tiêu đề.
    if info["auto_id"] and not re.fullmatch(r"\d+", info["auto_id"]):
        parts.append(f'auto_id = "{info["auto_id"]}"')
    elif info["name"]:
        parts.append(f'title = "{info["name"]}"')
    if info["control_type"]:
        parts.append(f'control_type = "{info["control_type"]}"')
    return "{ " + ", ".join(parts) + " }"


def list_windows(Desktop, out: Path) -> list:
    wins = Desktop(backend="uia").windows()
    lines = [f"Danh sách cửa sổ lúc {dt.datetime.now():%d/%m/%Y %H:%M:%S}", ""]
    print()
    for i, w in enumerate(wins, start=1):
        info = info_of(w)
        try:
            pid = w.element_info.process_id
        except Exception:  # noqa: BLE001
            pid = "?"
        line = f"{i:3}. {info['name']!r}  class={info['class_name']!r}  pid={pid}"
        print(line)
        lines.append(line)
    (out / "cua-so.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n-> Đã lưu {out / 'cua-so.txt'}")
    return wins


def dump_tree(window, path: Path) -> int:
    count = 0
    lines: list[str] = []

    def walk(elem, depth: int) -> None:
        nonlocal count
        if count >= MAX_ELEMENTS:
            return
        info = info_of(elem)
        count += 1
        skip = info["control_type"] in SKIP_INSIDE
        note = "  (bảng/danh sách: bỏ qua nội dung)" if skip and depth > 0 else ""
        lines.append("  " * depth + fmt(info) + note)
        if skip and depth > 0 or depth >= MAX_DEPTH:
            return
        try:
            children = elem.children()
        except Exception:  # noqa: BLE001
            return
        for child in children:
            walk(child, depth + 1)

    walk(window, 0)
    if count >= MAX_ELEMENTS:
        lines.append(f"... dừng ở {MAX_ELEMENTS} control")
    path.write_text("\n".join(lines), encoding="utf-8")
    return count


def cursor_pos() -> tuple[int, int]:
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))  # type: ignore[attr-defined]
    return pt.x, pt.y


def capture_under_mouse(Desktop, out: Path) -> None:
    print(
        "\nCách dùng: để cửa sổ này nằm cạnh eHospital. Đưa chuột lên nút / tab cần dò"
        "\n(ví dụ nút Xuất Excel, tab Yêu cầu), KHÔNG bấm chuột. Giữ chuột yên rồi gõ tên"
        "\nđặt cho nút đó ở cửa sổ này và bấm Enter. Gõ trống rồi Enter để kết thúc.\n"
    )
    path = out / "bat-control.txt"
    with open(path, "a", encoding="utf-8") as fh:
        while True:
            label = input("Tên nút (Enter trống để xong): ").strip()
            if not label:
                break
            x, y = cursor_pos()
            try:
                elem = Desktop(backend="uia").from_point(x, y)
            except Exception as exc:  # noqa: BLE001
                print(f"  Không đọc được control tại ({x},{y}): {exc}")
                continue
            chain = []
            cur = elem
            for _ in range(12):
                if cur is None:
                    break
                chain.append(info_of(cur))
                try:
                    cur = cur.parent()
                except Exception:  # noqa: BLE001
                    break
            fh.write(f"=== {label}  (chuột tại {x},{y}) ===\n")
            fh.write("Control:        " + fmt(chain[0]) + "\n")
            fh.write("Gợi ý bước:     " + suggest_step(chain[0]) + "\n")
            fh.write("Nằm trong:\n")
            for depth, info in enumerate(chain[1:], start=1):
                fh.write("  " * depth + fmt(info) + "\n")
            fh.write("\n")
            fh.flush()
            print(f"  Đã ghi: {fmt(chain[0])}")
            print(f"  Gợi ý:  {suggest_step(chain[0])}")
    print(f"-> Đã lưu {path}")


def zip_results(out: Path) -> Path:
    zip_path = out.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in out.iterdir():
            zf.write(f, f.name)
    return zip_path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"Công cụ dò control eHospital v{VERSION}")
    if os.name != "nt":
        print("Công cụ này chỉ chạy trên Windows.")
        return 1
    try:
        from pywinauto import Desktop
    except ImportError:
        print("Thiếu thư viện pywinauto.")
        return 1

    out = out_dir()
    print(f"Kết quả sẽ lưu ở: {out}")
    wins: list = []
    while True:
        print(
            "\n1. Liệt kê các cửa sổ đang mở"
            "\n2. Dò toàn bộ nút của một cửa sổ (chọn số từ danh sách ở mục 1)"
            "\n3. Bắt nút dưới con trỏ chuột"
            "\n4. Xong: nén kết quả thành file .zip để gửi"
        )
        choice = input("Chọn (1-4): ").strip()
        try:
            if choice == "1":
                wins = list_windows(Desktop, out)
            elif choice == "2":
                if not wins:
                    wins = list_windows(Desktop, out)
                n = input("Số thứ tự cửa sổ eHospital: ").strip()
                if not n.isdigit() or not 1 <= int(n) <= len(wins):
                    print("Số không hợp lệ.")
                    continue
                win = wins[int(n) - 1]
                path = out / f"cay-control_{int(n)}.txt"
                print("Đang dò, chờ một chút...")
                count = dump_tree(win, path)
                print(f"-> Đã ghi {count} control vào {path}")
            elif choice == "3":
                capture_under_mouse(Desktop, out)
            elif choice == "4":
                zip_path = zip_results(out)
                print(f"\nXong. Gửi file này cho em: {zip_path}")
                input("Bấm Enter để đóng...")
                return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Lỗi: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
