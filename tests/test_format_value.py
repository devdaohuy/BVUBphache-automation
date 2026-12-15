from datetime import datetime
from pathlib import Path

from bvubphache_automation.ehos.driver import format_value

NOW = datetime(2026, 12, 16, 8, 30)
OUT = Path("/tmp/exports/YeuCau_20261216.xls")


def test_key_codes_pass_through():
    assert format_value("{DOWN}{ENTER}", OUT, NOW) == "{DOWN}{ENTER}"
    assert format_value("^a{BACKSPACE}", OUT, NOW) == "^a{BACKSPACE}"


def test_double_braces_still_work():
    assert format_value("{{DOWN}}", OUT, NOW) == "{DOWN}"


def test_today_default_and_format():
    assert format_value("{today}", OUT, NOW) == "16/12/2026"
    assert format_value("{today:%Y-%m-%d}", OUT, NOW) == "2026-12-16"


def test_paths():
    assert format_value("{output_path}", OUT, NOW) == str(OUT)
    assert format_value("{output_dir}", OUT, NOW) == str(OUT.parent)


def test_mixed():
    assert format_value("{today:%d/%m/%Y}{TAB}", OUT, NOW) == "16/12/2026{TAB}"
