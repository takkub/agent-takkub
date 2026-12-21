"""#1114 first key after Caps Lock (macOS) · #1116 Lead retry after an MCP
list that could not be read."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from PyQt6.QtCore import QEvent, Qt

import agent_takkub.spawn_engine as spawn_engine
import agent_takkub.web_chrome as web_chrome
from agent_takkub.spawn_engine import SpawnEngineMixin
from agent_takkub.web_chrome import ChromeHost


def _host():
    scripts: list[str] = []
    page = SimpleNamespace(runJavaScript=lambda s, *a: scripts.append(s))
    host = SimpleNamespace(
        _ime_armed_until=0.0,
        _IME_ARM_S=ChromeHost._IME_ARM_S,
        _page_ready=True,
        _failed=False,
        _view=SimpleNamespace(page=lambda: page),
    )
    return host, scripts


def _key(text, key=Qt.Key.Key_A, mods=Qt.KeyboardModifier.NoModifier):
    return SimpleNamespace(
        type=lambda: QEvent.Type.KeyPress,
        key=lambda: key,
        modifiers=lambda: mods,
        text=lambda: text,
    )


class TestFirstKeyAfterLanguageSwitch1114:
    def test_switch_arms_at_once_so_an_immediate_key_is_checked(self, monkeypatch):
        """2.3.8 armed through an async page call: a key typed right after
        the switch arrived unarmed and was never checked."""
        host, scripts = _host()
        monkeypatch.setattr(web_chrome.QTimer, "singleShot", lambda ms, fn: fn())
        ChromeHost._on_input_language_changed(host)
        assert host._ime_armed_until > 0
        ChromeHost._check_first_key(host, _key("ก"))
        assert len(scripts) == 1 and scripts[0].startswith("window.composerRecoverAt(")
        assert '"\\u0e01"' in scripts[0] or "ก" in scripts[0]
        assert host._ime_armed_until == 0.0  # one key only

    def test_caps_lock_itself_and_shortcuts_keep_waiting(self, monkeypatch):
        host, scripts = _host()
        monkeypatch.setattr(web_chrome.QTimer, "singleShot", lambda ms, fn: fn())
        ChromeHost._on_input_language_changed(host)
        ChromeHost._check_first_key(host, _key("", key=Qt.Key.Key_CapsLock))
        ChromeHost._check_first_key(host, _key("k", mods=Qt.KeyboardModifier.ControlModifier))
        assert scripts == [] and host._ime_armed_until > 0

    def test_arming_expires(self, monkeypatch):
        host, scripts = _host()
        ChromeHost._on_input_language_changed(host)
        host._ime_armed_until = 1.0  # long past
        ChromeHost._check_first_key(host, _key("a"))
        assert scripts == [] and host._ime_armed_until == 0.0


class TestLeadRetryAfterMcpFailure1116:
    def _orch(self, alive=False):
        lead = SimpleNamespace(session=SimpleNamespace(is_alive=alive))
        return SimpleNamespace(
            _LEAD_MCP_RETRY_DELAYS_S=SpawnEngineMixin._LEAD_MCP_RETRY_DELAYS_S,
            _project_panes=lambda ns: {"lead": lead},
            spawn=MagicMock(return_value=(True, "ok")),
        )

    def test_mcp_refusal_schedules_three_spaced_retries_then_stops(self, monkeypatch):
        timers = []
        monkeypatch.setattr(
            spawn_engine.QTimer, "singleShot", lambda ms, fn: timers.append((ms, fn))
        )
        monkeypatch.setattr(spawn_engine, "_from_orch", lambda name: lambda *a, **k: None)
        orch = self._orch()
        msg = "could not verify codex's inherited MCP servers, so lead was not spawned"
        delays = [SpawnEngineMixin._schedule_lead_mcp_retry(orch, "p", None, msg) for _ in range(4)]
        assert delays == [10, 30, 60, 0]
        timers[0][1]()
        orch.spawn.assert_called_once_with("lead", cwd=None, project="p")

    def test_no_retry_for_other_failures_or_when_a_lead_is_already_up(self, monkeypatch):
        timers = []
        monkeypatch.setattr(
            spawn_engine.QTimer, "singleShot", lambda ms, fn: timers.append((ms, fn))
        )
        monkeypatch.setattr(spawn_engine, "_from_orch", lambda name: lambda *a, **k: None)
        orch = self._orch(alive=True)
        assert SpawnEngineMixin._schedule_lead_mcp_retry(orch, "p", None, "binary not found") == 0
        SpawnEngineMixin._schedule_lead_mcp_retry(orch, "p", None, "x inherited MCP servers y")
        timers[0][1]()
        orch.spawn.assert_not_called()
