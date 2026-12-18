from bvubphache_automation.ehos.driver import press_save


class Dlg:
    def __init__(self):
        self.open = True
        self.keys = []

    def exists(self, timeout=0):
        return self.open

    def rectangle(self):
        return "(L0, T700, R800, B1300)"

    def type_keys(self, k):
        self.keys.append(k)
        self.open = False


class Btn:
    def __init__(self, dlg, invoke_works=True, click_works=True, invoke_raises=False):
        self.dlg, self.iw, self.cw, self.ir = dlg, invoke_works, click_works, invoke_raises
        self.calls = []

    def invoke(self):
        self.calls.append("invoke")
        if self.ir:
            raise RuntimeError("no InvokePattern")
        if self.iw:
            self.dlg.open = False

    def click_input(self):
        self.calls.append("click")
        if self.cw:
            self.dlg.open = False


def _run(**kw):
    d = Dlg()
    b = Btn(d, **kw)
    return press_save(d, b, wait=0.6, sleep=lambda s: None), b, d


def test_invoke_first_no_mouse():
    how, b, _ = _run()
    assert how == "invoke" and b.calls == ["invoke"]


def test_falls_back_to_click_when_dialog_stays():
    how, b, _ = _run(invoke_works=False)
    assert how == "click" and b.calls == ["invoke", "click"]


def test_falls_back_to_enter_when_mouse_misses():
    how, b, d = _run(invoke_works=False, click_works=False)
    assert how == "enter" and d.keys == ["{ENTER}"]


def test_invoke_error_goes_to_click():
    how, b, _ = _run(invoke_raises=True)
    assert how == "click"
