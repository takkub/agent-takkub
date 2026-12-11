"""The web QMessageBox shim keeps PyQt6's contract (release 2.2.72 blocker:
``question`` without ``buttons`` showed only OK, so "yes" could not be chosen)."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QMessageBox

from agent_takkub import dialog_web

SB = QMessageBox.StandardButton
KINDS = ("question", "information", "warning", "critical")
YNC = SB.Yes | SB.No | SB.Cancel


class _Page:
    """Stands in for WebDialog: presses a button the way dialog.js does."""

    press = "default"  # "default" = Enter, "cancel" = Esc / close, or a StandardButton
    schema: dict
    failed = False

    def __init__(self, _parent, schema) -> None:
        type(self).schema = self._schema = schema

    def run(self, _parent):
        key = type(self).press
        if key in ("default", "cancel"):
            return self._schema[key], {}
        return str(int(key.value)), {}

    def deleteLater(self) -> None:
        pass


@pytest.fixture
def installed(monkeypatch):
    for kind in KINDS:  # restore the real statics afterwards
        monkeypatch.setattr(QMessageBox, kind, QMessageBox.__dict__[kind])
    monkeypatch.setattr(dialog_web, "_orig", {})
    monkeypatch.setattr(dialog_web, "_verb", "")  # other tests may leave a label set
    monkeypatch.setattr(dialog_web, "enabled", lambda: True)
    monkeypatch.setattr(dialog_web, "WebDialog", _Page)
    monkeypatch.setattr(dialog_web.QApplication, "instance", staticmethod(lambda: object()))
    monkeypatch.setattr(_Page, "press", "default")
    assert dialog_web.install()


def _ids() -> list[SB]:
    return [SB(int(b["id"])) for b in _Page.schema["buttons"]]


@pytest.mark.parametrize("kind", KINDS)
def test_no_buttons_argument_matches_pyqt_default(installed, kind):
    result = getattr(QMessageBox, kind)(None, "t", "x")
    if kind == "question":
        assert _ids() == [SB.No, SB.Yes]
        assert result == SB.Yes
        _Page.press = "cancel"
        assert getattr(QMessageBox, kind)(None, "t", "x") == SB.No
    else:
        assert _ids() == [SB.Ok]
        assert result == SB.Ok
        _Page.press = "cancel"
        assert getattr(QMessageBox, kind)(None, "t", "x") == SB.Ok


@pytest.mark.parametrize("kind", KINDS)
def test_yes_no_cancel_default_and_escape(installed, kind):
    box = getattr(QMessageBox, kind)
    assert box(None, "t", "x", YNC) == SB.Yes  # Enter, no explicit default
    assert box(None, "t", "x", YNC, SB.No) == SB.No  # Enter, explicit default
    _Page.press = "cancel"
    assert box(None, "t", "x", YNC, SB.No) == SB.Cancel  # Esc
    _Page.press = SB.Yes
    assert box(None, "t", "x", YNC) == SB.Yes


@pytest.mark.parametrize("kind", KINDS)
def test_fallback_gets_the_same_default_buttons(monkeypatch, kind):
    seen = []
    for k in KINDS:
        monkeypatch.setattr(
            QMessageBox, k, staticmethod(lambda *a, k=k: seen.append((k, a[3])) or SB.Ok)
        )
    monkeypatch.setattr(dialog_web, "_orig", {})
    monkeypatch.setattr(dialog_web, "enabled", lambda: True)
    monkeypatch.setattr(dialog_web.QApplication, "instance", staticmethod(lambda: object()))

    def boom(*_a, **_k):
        raise RuntimeError("web dialog failed")

    monkeypatch.setattr(dialog_web, "message_box", boom)
    assert dialog_web.install()
    getattr(QMessageBox, kind)(None, "t", "x")
    assert seen == [(kind, SB.Yes | SB.No if kind == "question" else SB.Ok)]
