import json
from datetime import datetime

import pytest

from bvubphache_automation.settings import SettingsStore, khoa_key


def clock(day=17):
    return lambda: datetime(2026, 12, day, 9, 0)


def test_khoa_key_ignores_case_spaces_and_unicode_form():
    assert khoa_key("  Khoa  Hóa trị A ") == khoa_key("khoa hóa trị a")
    # "ó" dựng sẵn và "o" + dấu sắc rời là cùng một khoa
    assert khoa_key("Khoa Ho\u0301a tri\u0323 A") == khoa_key("Khoa Hóa trị A")


def test_record_khoa_learns_new_khoa_off_by_default(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", now=clock())
    new = store.record_khoa(["Khoa Nội 1", "khoa nội 1", "Khoa Xạ trị", "", None or ""])
    assert new == ["Khoa Nội 1", "Khoa Xạ trị"]
    items = {k.name: k for k in store.khoa_list()}
    assert items["Khoa Nội 1"].seen_count == 2
    assert not any(k.auto_print for k in items.values())
    assert store.record_khoa(["Khoa Nội 1"]) == []
    assert {k.name: k for k in store.khoa_list()}["Khoa Nội 1"].seen_count == 3


def test_settings_survive_restart(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path, now=clock())
    store.record_khoa(["Khoa Hóa trị A", "Khoa Hóa trị B"])
    store.set_auto_print("khoa hóa trị a", True)
    store.add_khoa("Khoa Ung bướu nhi")
    store.set_auto_print_new_khoa(True)

    again = SettingsStore(path, now=clock(18))
    assert again.auto_print_khoa() == ["Khoa Hóa trị A"]
    assert again.auto_print_new_khoa is True
    manual = [k for k in again.khoa_list() if k.source == "tay"]
    assert [k.name for k in manual] == ["Khoa Ung bướu nhi"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["auto_print"]["new_khoa_default"] is True


def test_should_auto_print_and_new_khoa_default(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", now=clock())
    store.record_khoa(["Khoa A"])
    store.set_auto_print("Khoa A", True)
    assert store.should_auto_print("KHOA A")
    assert not store.should_auto_print("Khoa lạ")
    assert not store.should_auto_print("")
    store.set_auto_print_new_khoa(True)
    assert store.should_auto_print("Khoa lạ")
    store.record_khoa(["Khoa B"])
    assert store.should_auto_print("Khoa B")


def test_set_all_remove_and_errors(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", now=clock())
    store.record_khoa(["Khoa A", "Khoa B"])
    store.set_all(True)
    assert store.auto_print_khoa() == ["Khoa A", "Khoa B"]
    store.remove_khoa("khoa a")
    assert [k.name for k in store.khoa_list()] == ["Khoa B"]
    with pytest.raises(KeyError):
        store.set_auto_print("Khoa không có", True)
    with pytest.raises(ValueError):
        store.add_khoa("   ")


def test_revision_changes_on_every_save(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", now=clock())
    before = store.revision
    store.record_khoa(["Khoa A"])
    store.set_auto_print("Khoa A", True)
    assert store.revision == before + 2


def test_corrupt_file_is_set_aside(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{hỏng", encoding="utf-8")
    store = SettingsStore(path, now=clock())
    assert store.khoa_list() == []
    assert (tmp_path / "settings.json.loi").exists()
    store.record_khoa(["Khoa A"])
    assert SettingsStore(path).khoa_list()[0].name == "Khoa A"
