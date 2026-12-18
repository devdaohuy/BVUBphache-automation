"""Tính màu cho hiệu ứng chuyển màu (không dùng tkinter, để kiểm thử được)."""

from __future__ import annotations


def _rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def blend(a: str, b: str, t: float) -> str:
    """Màu ở giữa a và b: t=0 là a, t=1 là b."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#{:02x}{:02x}{:02x}".format(
        round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t)
    )


def ease_out(t: float) -> float:
    """Chậm dần về cuối, cho chuyển động trông mượt."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return 1 - (1 - t) ** 3


def count_steps(old: int, new: int, steps: int) -> list[int]:
    """Các số trung gian khi số đếm đổi từ old sang new (hiệu ứng số chạy)."""
    if steps <= 1 or old == new:
        return [new]
    return [round(old + (new - old) * ease_out(i / steps)) for i in range(1, steps + 1)]
