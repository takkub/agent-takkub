"""A codex Lead resumed from the desktop (`/resume` in the TUI) must stay the
conversation the phone mirrors — the bound session follows the rollout the
live codex process really has open, whatever switched it."""

from __future__ import annotations

import json
import os
import threading
import time
import types

from agent_takkub.remote import notify
from agent_takkub.spawn_engine import PaneState


def _orch(pid):
    pane = types.SimpleNamespace(
        session=types.SimpleNamespace(pid=pid),
        model=types.SimpleNamespace(provider_name="codex", spawn_ts=0.0),
    )
    ps = PaneState()
    orch = types.SimpleNamespace(
        _panes_by_project={"p": {"lead": pane}}, _pane_state={"p::lead": ps}
    )
    return orch, ps


def test_bound_session_follows_the_open_rollout(monkeypatch):
    live = {"sid": ("session-A", "C:/proj")}
    monkeypatch.setattr(notify, "_codex_live_session", lambda _pid: live["sid"])
    orch, ps = _orch(4242)
    assert notify._lead_session_uuid(orch, "p") == "session-A"
    live["sid"] = ("session-B", "C:/proj")  # user typed /resume on the desktop
    assert notify._lead_session_uuid(orch, "p") == "session-B"
    assert (ps.session_uuid_cwd, ps.session_provider) == ("C:/proj", "codex")


def test_no_open_rollout_yet_keeps_the_current_binding(monkeypatch):
    monkeypatch.setattr(notify, "_codex_live_session", lambda _pid: None)
    orch, ps = _orch(4242)
    ps.session_uuid = "resumed-by-cockpit"
    assert notify._lead_session_uuid(orch, "p") == "resumed-by-cockpit"


def test_non_codex_lead_is_left_alone(monkeypatch):
    monkeypatch.setattr(
        notify, "_codex_live_session", lambda _pid: (_ for _ in ()).throw(AssertionError)
    )
    orch, ps = _orch(4242)
    orch._panes_by_project["p"]["lead"].model.provider_name = "claude"
    ps.session_uuid = "claude-uuid"
    assert notify._lead_session_uuid(orch, "p") == "claude-uuid"


def test_newest_written_rollout_wins_when_two_are_open(monkeypatch, tmp_path):
    def rollout(name, sid, age):
        path = tmp_path / name
        meta = {"type": "session_meta", "payload": {"id": sid, "cwd": "C:/proj"}}
        path.write_text(json.dumps(meta) + "\n", encoding="utf-8")
        t = time.time() - age
        os.utime(path, (t, t))
        return path

    old = rollout("rollout-old.jsonl", "old", 60)
    new = rollout("rollout-new.jsonl", "new", 0)
    monkeypatch.setattr(notify, "_probe_open_rollouts", lambda _pid: [str(old), str(new)])
    assert notify._open_codex_rollout(1) == ("new", "C:/proj")


def test_probe_finds_a_rollout_this_process_holds_open(tmp_path):
    """The real probe, run as its own process, sees a rollout we keep open."""
    path = tmp_path / "rollout-live.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    with path.open("a", encoding="utf-8"):
        found = notify._probe_open_rollouts(os.getpid())
    assert [os.path.basename(p) for p in found] == ["rollout-live.jsonl"]
    assert notify._probe_open_rollouts(-1) == []


def test_cockpit_process_never_scans_open_files_itself():
    """#1118: the scan freezes every thread of the caller, so it lives only in
    the standalone probe script."""
    import pathlib

    import agent_takkub

    root = pathlib.Path(agent_takkub.__file__).parent
    offenders = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if p.name != "rollout_probe.py" and ".open_files(" in p.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_live_lookup_runs_off_the_ui_thread_and_is_cached(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    def slow_lookup(pid):
        calls.append((pid, threading.current_thread()))
        started.set()
        release.wait(timeout=10)
        return ("sid", "cwd")

    monkeypatch.setattr(notify, "_open_codex_rollout", slow_lookup)
    monkeypatch.setattr(notify, "_live_rollout", {})
    monkeypatch.setattr(notify, "_live_rollout_inflight", set())
    try:
        assert notify._codex_live_session(7) is None
        assert started.wait(timeout=10)
        assert calls[0][1] is not threading.current_thread()
        assert notify._codex_live_session(7) is None
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while notify._codex_live_session(7) is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert notify._codex_live_session(7) == ("sid", "cwd")
    assert [pid for pid, _ in calls] == [7]
