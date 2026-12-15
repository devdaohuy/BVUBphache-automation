"""Điểm vào cho PyInstaller (đóng gói file .exe)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from bvubphache_automation.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
