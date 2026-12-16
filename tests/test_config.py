import tomllib
from datetime import time

import pytest

from bvubphache_automation.config import ConfigError, example_config_path, parse_config, parse_step


def test_example_config_is_valid():
    data = tomllib.loads(example_config_path().read_text(encoding="utf-8"))
    cfg = parse_config(data)
    assert cfg.ehos_export.schedule.interval_minutes == 5
    assert cfg.ehos_export.schedule.active_from == time(7, 0)
    assert [t.key for t in cfg.ehos_export.targets] == ["yeu_cau", "da_pha"]
    assert cfg.ehospital.main_window_title_re == ""


def test_parse_steps():
    step = parse_step({"action": "click", "title": "Xuất Excel", "control_type": "Button"}, "s")
    assert step.criteria == {"title": "Xuất Excel", "control_type": "Button"}
    assert not step.optional
    assert parse_step({"action": "dismiss", "window_title_re": "OK", "button_title_re": "OK"}, "s").optional


@pytest.mark.parametrize(
    "raw",
    [
        {"action": "bam"},
        {"action": "click"},
        {"action": "click", "title": "x", "toado": 1},
        {"action": "type", "title": "x"},
        {"action": "wait"},
        {"action": "click", "title_re": "(", "control_type": "Button"},
        {"action": "click", "title": "x", "method": "double"},
    ],
)
def test_bad_steps(raw):
    with pytest.raises(ConfigError):
        parse_step(raw, "s")


def test_bad_schedule():
    with pytest.raises(ConfigError):
        parse_config({"ehos_export": {"active_from": "17:00", "active_to": "07:00"}})
    with pytest.raises(ConfigError):
        parse_config({"ehos_export": {"active_days": [0]}})
    with pytest.raises(ConfigError):
        parse_config({"ehos_export": {"interval_minutes": 0}})


def test_duplicate_target_keys():
    t = {"key": "a", "name": "A", "file_prefix": "A", "steps": []}
    with pytest.raises(ConfigError):
        parse_config({"ehos_export": {"targets": [t, t]}})


def test_step_note_is_label():
    step = parse_step({"action": "click", "title": "Tìm", "control_type": "Edit", "note": " Bấm ô Tìm "}, "s")
    assert step.note == "Bấm ô Tìm"
    assert step.label() == "Bấm ô Tìm"
    plain = parse_step({"action": "wait", "seconds": 1}, "s")
    assert plain.label() == plain.describe() == "wait"


def test_status_window_default_and_values():
    assert parse_config({}).app.status_window == "top-right"
    assert parse_config({}).app.status_window_only_running is True
    assert parse_config({"app": {"status_window_only_running": False}}).app.status_window_only_running is False
    assert parse_config({"app": {"status_window": "Top-Right"}}).app.status_window == "top-right"
    assert parse_config({"app": {"status_window": "off"}}).app.status_window == "off"
    with pytest.raises(ConfigError):
        parse_config({"app": {"status_window": "giua"}})
