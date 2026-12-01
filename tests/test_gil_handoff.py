"""`gil_handoff.apply()` — see the module docstring for the measurements."""

from __future__ import annotations

import sys

import pytest

from agent_takkub import gil_handoff


@pytest.fixture(autouse=True)
def _restore_interval():
    before = sys.getswitchinterval()
    yield
    sys.setswitchinterval(before)


def test_sets_a_one_millisecond_switch_interval(monkeypatch):
    monkeypatch.delenv("TAKKUB_GIL_HANDOFF", raising=False)
    result = gil_handoff.apply()
    assert result["applied"] is True
    assert sys.getswitchinterval() == pytest.approx(0.001)
    # Never below 1 ms: Windows turns that into a zero-length wait and the
    # waiting threads spin (2-3.7 cores burned in the measurement).
    assert gil_handoff.SWITCH_INTERVAL_S >= 0.001


def test_env_switch_leaves_the_interpreter_defaults(monkeypatch):
    monkeypatch.setenv("TAKKUB_GIL_HANDOFF", "0")
    before = sys.getswitchinterval()
    assert gil_handoff.apply()["applied"] is False
    assert sys.getswitchinterval() == before


@pytest.mark.skipif(sys.platform != "win32", reason="timer resolution is a Windows call")
def test_windows_asks_for_a_one_millisecond_timer(monkeypatch):
    monkeypatch.delenv("TAKKUB_GIL_HANDOFF", raising=False)
    assert gil_handoff.apply()["timer_ms"] == 1


def test_other_platforms_do_not_touch_a_timer(monkeypatch):
    monkeypatch.delenv("TAKKUB_GIL_HANDOFF", raising=False)
    monkeypatch.setattr(gil_handoff.sys, "platform", "darwin")
    result = gil_handoff.apply()
    assert result["timer_ms"] is None and result["applied"] is True
