import os
import zipfile
from datetime import datetime, timedelta

from bvubphache_automation.fileutils import (
    OLE_SIGNATURE,
    cleanup_old_files,
    make_export_path,
    validate_export,
    wait_for_stable_file,
)


def make_xlsx(path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>" + " " * 2000)
        zf.writestr("[Content_Types].xml", "<Types/>")


def test_export_path_unique(tmp_path):
    now = datetime(2026, 12, 15, 8, 15, 0)
    p1 = make_export_path(tmp_path, "YeuCau", ".xlsx", now)
    assert p1.name == "YeuCau_20261215_081500.xlsx"
    p1.write_bytes(b"x")
    assert make_export_path(tmp_path, "YeuCau", ".xlsx", now).name == "YeuCau_20261215_081500_2.xlsx"


def test_validate(tmp_path):
    good = tmp_path / "a.xlsx"
    make_xlsx(good)
    assert validate_export(good, 100).kind == "xlsx"
    xls = tmp_path / "b.xls"
    xls.write_bytes(OLE_SIGNATURE + b"\0" * 1000)
    assert validate_export(xls, 100).ok
    small = tmp_path / "c.xlsx"
    small.write_bytes(b"PK")
    assert not validate_export(small, 100).ok
    junk = tmp_path / "d.xlsx"
    junk.write_bytes(b"hello" * 300)
    assert not validate_export(junk, 100).ok
    assert not validate_export(tmp_path / "none.xlsx", 100).ok


def test_wait_for_stable_file(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"abc")
    clock = [0.0]
    assert wait_for_stable_file(f, 5, stable_for=1.0, poll=0.5, sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
    clock[0] = 0.0
    assert not wait_for_stable_file(
        tmp_path / "missing", 2, sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0]
    )


def test_cleanup(tmp_path):
    now = datetime(2026, 12, 15)
    old = tmp_path / "YeuCau_old.xlsx"
    new = tmp_path / "YeuCau_new.xlsx"
    other = tmp_path / "khac.xlsx"
    for f in (old, new, other):
        f.write_bytes(b"x")
    ts = (now - timedelta(days=10)).timestamp()
    os.utime(old, (ts, ts))
    os.utime(other, (ts, ts))
    assert cleanup_old_files(tmp_path, ["YeuCau_*"], 7, now) == 1
    assert not old.exists() and new.exists() and other.exists()
