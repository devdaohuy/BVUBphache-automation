import pytest

from bvubphache_automation.config import ConfigError, parse_config
from bvubphache_automation.hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, HotkeyError, parse_hotkey


def test_parse_default():
    hk = parse_hotkey("ctrl+alt+e")
    assert hk.modifiers == MOD_CONTROL | MOD_ALT and hk.vk == ord("E")
    assert hk.label == "Ctrl+Alt+E"
    assert hk.tk_sequence == "<Control-Alt-KeyPress-e>"


def test_parse_function_key_and_spaces():
    hk = parse_hotkey(" Ctrl + Shift + F9 ")
    assert hk.modifiers == MOD_CONTROL | MOD_SHIFT and hk.vk == 0x78
    assert hk.label == "Ctrl+Shift+F9" and hk.tk_sequence == "<Control-Shift-KeyPress-F9>"


def test_empty_means_off():
    assert parse_hotkey("") is None


@pytest.mark.parametrize("bad", ["e", "shift+e", "ctrl+alt", "ctrl+meta+e", "ctrl+alt+enter", "ctrl+f30"])
def test_rejects_bad(bad):
    with pytest.raises(HotkeyError):
        parse_hotkey(bad)


def test_config():
    assert parse_config({}).app.hotkey_export == "ctrl+alt+e"
    assert parse_config({"app": {"hotkey_export": "Ctrl+Alt+F9"}}).app.hotkey_export == "ctrl+alt+f9"
    assert parse_config({"app": {"hotkey_export": ""}}).app.hotkey_export == ""
    with pytest.raises(ConfigError):
        parse_config({"app": {"hotkey_export": "e"}})
