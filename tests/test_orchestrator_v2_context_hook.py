"""orchestrator._inject_v2_context — the Context-Injection hook
`_assign_dispatch` calls into (epic #309, Phase 7c): flag on/off parity
(off = task text byte-identical) and the 300ms timeout path."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from agent_takkub.orchestrator import _inject_v2_context

_TASK = "original task text, unchanged unless the hook injects something"


@pytest.fixture(autouse=True)
def _isolate_data_home(tmp_path, monkeypatch):
    """None of these tests redirect `TAKKUB_V2_CONTEXT`'s OWN fallback
    (`core_v2_settings.flag_enabled("context")`, consulted whenever the env
    var is merely deleted rather than explicitly `=0`) — so a real machine
    with Core V2 context enabled in its persisted settings runs the REAL
    `build_context_for_assign` for `test_flag_off_returns_task_unchanged`
    too. That real call now always writes a Context Gate trace (closeout
    #C), which would otherwise land in this dev checkout's own
    `config.DATA_HOME == REPO_ROOT` fallback instead of a throwaway dir."""
    from agent_takkub import config, orchestrator_text

    monkeypatch.setattr(config, "DATA_HOME", tmp_path / "data")
    monkeypatch.setattr(orchestrator_text, "RUNTIME_DIR", tmp_path / "runtime")
    # v2-hardening C: same real-SETTINGS_HOME fallback risk the module
    # docstring above already flags for TAKKUB_V2_CONTEXT — Context Strategy
    # has the same fallback, so pin it too.
    monkeypatch.setenv("TAKKUB_CONTEXT_STRATEGY", "automatic")


def test_flag_off_returns_task_unchanged(monkeypatch):
    monkeypatch.delenv("TAKKUB_V2_CONTEXT", raising=False)
    assert _inject_v2_context(_TASK, "proj", "backend", "backend", "claude") == _TASK


def test_flag_off_never_imports_the_facade(monkeypatch):
    monkeypatch.delenv("TAKKUB_V2_CONTEXT", raising=False)
    import agent_takkub.core.brain.facade as facade

    def boom(*a, **kw):
        raise AssertionError("facade.build_context_for_assign must not run when the flag is off")

    monkeypatch.setattr(facade, "build_context_for_assign", boom)
    assert _inject_v2_context(_TASK, "proj", "backend", "backend", "claude") == _TASK


def test_flag_on_appends_the_returned_context_block(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade

    monkeypatch.setattr(
        facade, "build_context_for_assign", lambda *a, **kw: "## Context (Takkub brain)\n- a fact"
    )
    out = _inject_v2_context(_TASK, "proj", "backend", "backend", "claude")
    assert out.startswith(_TASK)
    assert "## Context (Takkub brain)" in out


def test_flag_on_empty_context_leaves_task_unchanged(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade

    monkeypatch.setattr(facade, "build_context_for_assign", lambda *a, **kw: "")
    assert _inject_v2_context(_TASK, "proj", "backend", "backend", "claude") == _TASK


def test_context_that_misses_inline_budget_is_attached_to_its_task(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade
    from agent_takkub import orchestrator

    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    events = []

    def slow(*a, **kw):
        entered.set()
        release.wait(timeout=10)
        return "## Context (Takkub brain)\n- useful project fact"

    def log(event, **fields):
        events.append((event, fields))
        if event == "context_builder_late":
            finished.set()

    monkeypatch.setattr(facade, "build_context_for_assign", slow)
    monkeypatch.setattr(orchestrator, "_log_event", log)
    try:
        out = _inject_v2_context(_TASK, "proj", "backend", "backend", "claude")
        attachment = Path(out.split('"')[1])
        assert out.startswith(_TASK) and "อ่าน project context" in out
        assert entered.is_set() and not attachment.exists()
    finally:
        release.set()
    assert finished.wait(2)
    assert attachment.read_text(encoding="utf-8").endswith("- useful project fact")
    assert events[-1][1]["attached"] is True


def test_timeout_sets_cancel_event_so_worker_can_bail_early(monkeypatch):
    """#452: an abandoned worker must be told to stop, not just outlive the
    timeout unattended — the hook sets `cancel_event` at the attachment deadline."""
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade
    from agent_takkub import orchestrator

    monkeypatch.setattr(orchestrator, "_CONTEXT_ATTACHMENT_DEADLINE_S", 0.5)
    entered = threading.Event()
    release = threading.Event()
    seen: dict = {}

    def slow(*a, cancel_event=None, **kw):
        seen["cancel_event"] = cancel_event
        entered.set()
        release.wait(timeout=10)
        return ""

    monkeypatch.setattr(facade, "build_context_for_assign", slow)
    try:
        _inject_v2_context(_TASK, "proj", "backend", "backend", "claude")
        assert entered.wait(timeout=5)
        cancel_event = seen["cancel_event"]
        assert isinstance(cancel_event, threading.Event)
        assert not cancel_event.is_set(), "inline timeout must leave time for the attachment"
        assert cancel_event.wait(2), "attachment deadline must cancel the abandoned worker"
    finally:
        release.set()


def test_exception_in_facade_call_fails_open(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade

    def boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(facade, "build_context_for_assign", boom)
    assert _inject_v2_context(_TASK, "proj", "backend", "backend", "claude") == _TASK


def test_flag_on_passes_provider_file_read_support_through(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade
    from agent_takkub.provider_spec import PROVIDER_REGISTRY

    seen: dict = {}

    def spy(project, role, task_text, *, file_read_supported=True, **kw):
        seen["file_read_supported"] = file_read_supported
        return ""

    monkeypatch.setattr(facade, "build_context_for_assign", spy)
    _inject_v2_context(_TASK, "proj", "backend", "backend", "codex")
    assert seen["file_read_supported"] == PROVIDER_REGISTRY["codex"].supports_agent_file_read


# ── v2-hardening C: retry_count passthrough (Adaptive Escalation) ─────────


def test_retry_count_defaults_to_zero(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade

    seen: dict = {}

    def spy(project, role, task_text, *, retry_count=0, **kw):
        seen["retry_count"] = retry_count
        return ""

    monkeypatch.setattr(facade, "build_context_for_assign", spy)
    _inject_v2_context(_TASK, "proj", "backend", "backend", "claude")
    assert seen["retry_count"] == 0


def test_retry_count_forwarded_to_facade(monkeypatch):
    monkeypatch.setenv("TAKKUB_V2_CONTEXT", "1")
    import agent_takkub.core.brain.facade as facade

    seen: dict = {}

    def spy(project, role, task_text, *, retry_count=0, **kw):
        seen["retry_count"] = retry_count
        return ""

    monkeypatch.setattr(facade, "build_context_for_assign", spy)
    _inject_v2_context(_TASK, "proj", "backend", "backend", "claude", retry_count=3)
    assert seen["retry_count"] == 3
