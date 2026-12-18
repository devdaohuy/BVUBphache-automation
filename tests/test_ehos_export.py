import zipfile
from datetime import datetime, timedelta

from bvubphache_automation.config import parse_config
from bvubphache_automation.ehos.driver import NotConfiguredError, StepError
from bvubphache_automation.features.ehos_export import AutoExportExcelEhos

STEP = {"action": "click", "title": "Xuất Excel", "control_type": "Button"}


def cfg(targets, **extra):
    return parse_config({"ehos_export": {"targets": targets, "retries": 1, "file_timeout_seconds": 2, **extra}}).ehos_export


def target(key, prefix, steps=(STEP,)):
    return {"key": key, "name": key, "file_prefix": prefix, "steps": list(steps)}


def write_xlsx(path, content="a"):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", content * 2000)


class FakeDriver:
    def __init__(self, plan):
        self.plan = list(plan)  # "ok", "same", "fail", "notcfg", "junk"
        self.recovered = 0

    def run_steps(self, steps, output_path):
        action = self.plan.pop(0)
        if action == "fail":
            raise StepError(1, steps[0], "không thấy control")
        if action == "notcfg":
            raise NotConfiguredError("chưa khai báo")
        if action == "junk":
            output_path.write_bytes(b"x" * 2000)
        else:
            write_xlsx(output_path, "a" if action == "same" else action)
        return output_path

    def recover(self):
        self.recovered += 1


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 15, 8, 0, 0)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def make(tmp_path, targets, plan, **extra):
    driver = FakeDriver(plan)
    feat = AutoExportExcelEhos(cfg(targets, **extra), tmp_path, lambda: driver, now=Clock(), sleep=lambda s: None)
    return feat, driver


def test_exports_both_targets(tmp_path):
    feat, _ = make(tmp_path, [target("yeu_cau", "YeuCau"), target("da_pha", "DaPha")], ["b", "c"])
    res = feat.run()
    assert res.ok, res.message
    names = sorted(p.name.split("_")[0] for p in tmp_path.glob("*.xlsx"))
    assert names == ["DaPha", "YeuCau"]


def test_retry_then_success(tmp_path):
    feat, driver = make(tmp_path, [target("yeu_cau", "YeuCau")], ["fail", "b"])
    res = feat.run()
    assert res.ok and driver.recovered == 1


def test_fails_after_retries(tmp_path):
    feat, driver = make(tmp_path, [target("yeu_cau", "YeuCau")], ["fail", "fail"])
    res = feat.run()
    assert not res.ok and "không thấy control" in res.message and driver.recovered == 2
    # Nhật ký dược sĩ: bước lỗi và lời dễ hiểu
    assert res.failed_step.startswith("yeu_cau - bước 1/1") or "bước 1/1" in res.failed_step
    assert res.summary and res.advice


def test_bad_file_moved_aside(tmp_path):
    feat, _ = make(tmp_path, [target("yeu_cau", "YeuCau")], ["junk", "junk"])
    res = feat.run()
    assert not res.ok and "file lỗi" in res.message
    assert len(list((tmp_path / "_loi").glob("*"))) == 2


def test_skip_unchanged(tmp_path):
    feat, _ = make(tmp_path, [target("yeu_cau", "YeuCau")], ["same", "same"])
    assert feat.run().ok
    res = feat.run()
    assert res.ok and "không có thay đổi" in res.message
    assert len(list(tmp_path.glob("*.xlsx"))) == 1


def test_not_configured(tmp_path):
    feat, _ = make(tmp_path, [target("yeu_cau", "YeuCau", steps=())], [])
    res = feat.run()
    assert res.not_configured and not res.ok
    feat2, _ = make(tmp_path, [target("yeu_cau", "YeuCau")], ["notcfg"])
    assert feat2.run().not_configured


class StoppingDriver(FakeDriver):
    """Người dùng tắt chức năng trong lúc đang xuất file đầu tiên."""

    def __init__(self, plan, feat_ref):
        super().__init__(plan)
        self.feat_ref = feat_ref

    def run_steps(self, steps, output_path):
        out = super().run_steps(steps, output_path)
        self.feat_ref[0].stop_event.set()
        return out


def test_stop_between_targets(tmp_path):
    ref = []
    driver = StoppingDriver(["b", "c"], ref)
    feat = AutoExportExcelEhos(
        cfg([target("yeu_cau", "YeuCau"), target("da_pha", "DaPha")]), tmp_path, lambda: driver,
        now=Clock(), sleep=lambda s: None,
    )
    ref.append(feat)
    res = feat.run()
    assert res.ok and "Dừng giữa chừng" in res.message and "dừng" in res.summary
    assert [p.name.split("_")[0] for p in tmp_path.glob("*.xlsx")] == ["YeuCau"]
    assert driver.should_stop() is True  # driver thật kiểm tra hàm này trước mỗi bước


def test_driver_stops_before_next_step(tmp_path):
    from bvubphache_automation.config import parse_config as pc
    from bvubphache_automation.ehos.driver import PywinautoEhosDriver, StoppedError
    import pytest

    drv = PywinautoEhosDriver(pc({}).ehospital)
    drv.connect = lambda: None
    drv.should_stop = lambda: True
    steps = cfg([target("yeu_cau", "YeuCau")]).targets[0].steps
    with pytest.raises(StoppedError):
        drv.run_steps(steps, tmp_path / "x.xlsx")
