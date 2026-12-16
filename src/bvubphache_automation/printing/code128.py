"""Mã vạch Code 128 (tự viết, không cần thư viện ngoài).

Trả về danh sách độ rộng xen kẽ vạch đen / khoảng trắng tính theo "module" (vạch mảnh nhất).
Chuỗi toàn chữ số và độ dài chẵn dùng bộ C (gọn nhất); còn lại dùng bộ B.
"""

from __future__ import annotations

# Độ rộng 6 phần (vạch, trắng, vạch, trắng, vạch, trắng) của giá trị 0..105, theo chuẩn Code 128.
PATTERNS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232",
)
STOP = "2331112"
START_B = 104
START_C = 105


class BarcodeError(ValueError):
    pass


def encode_values(data: str) -> list[int]:
    """Giá trị Code 128 gồm mã bắt đầu, dữ liệu và số kiểm tra (chưa có mã dừng)."""
    if not data:
        raise BarcodeError("Mã vạch rỗng")
    if data.isdigit() and data.isascii() and len(data) % 2 == 0:
        values = [START_C] + [int(data[i : i + 2]) for i in range(0, len(data), 2)]
    else:
        if any(not 32 <= ord(ch) <= 126 for ch in data):
            raise BarcodeError(f"Mã vạch chỉ nhận chữ không dấu, số và ký hiệu thường: {data!r}")
        values = [START_B] + [ord(ch) - 32 for ch in data]
    check = (values[0] + sum(i * v for i, v in enumerate(values[1:], start=1))) % 103
    return values + [check]


def module_widths(data: str) -> list[int]:
    """Độ rộng xen kẽ vạch / trắng (bắt đầu bằng vạch), theo module, có cả mã dừng."""
    widths: list[int] = []
    for v in encode_values(data):
        widths += [int(c) for c in PATTERNS[v]]
    widths += [int(c) for c in STOP]
    return widths


def total_modules(data: str) -> int:
    return sum(module_widths(data))
