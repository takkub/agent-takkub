"""The 60 s session-snapshot tick writes off the Qt thread.

On the Qt thread the write stalled the UI for 0.9-9.8 s when the disk was
busy (5 `main_thread_stall`s in the 30 days to 2026-12-01, stack
`write_session_snapshot -> _write_json_atomic`). The shutdown/restart write
stays synchronous, and a slow tick write must never land on top of it.
"""

from __future__ import annotations

import json
import threading

import pytest

from agent_takkub import orchestrator as orch_mod
from agent_takkub.orchestrator import Orchestrator


class _Orch:
    """Only what the three snapshot methods touch."""

    write_session_snapshot = Orchestrator.write_session_snapshot
    write_session_snapshot_async = Orchestrator.write_session_snapshot_async
    _write_snapshot_state = Orchestrator._write_snapshot_state

    def __init__(self) -> None:
        self.n = 0

    def snapshot_state(self) -> dict:
        self.n += 1
        return {"n": self.n, "thread": threading.current_thread().name}


@pytest.fixture
def snap_file(tmp_path, monkeypatch):
    target = tmp_path / "last-session.json"
    monkeypatch.setattr(orch_mod, "_LAST_SESSION_FILE", target)
    monkeypatch.setattr(orch_mod, "ensure_runtime", lambda: None)
    monkeypatch.delenv("TAKKUB_SESSION_SNAPSHOT_SYNC", raising=False)
    return target


def test_tick_captures_state_here_and_writes_on_a_pool_thread(snap_file, monkeypatch):
    writer_threads: list[str] = []
    real_write = orch_mod._write_json_atomic

    def recording_write(path, data):
        writer_threads.append(threading.current_thread().name)
        real_write(path, data)

    monkeypatch.setattr(orch_mod, "_write_json_atomic", recording_write)
    submitted: list = []
    monkeypatch.setattr(orch_mod.bg_pool, "submit", lambda fn: submitted.append(fn))

    o = _Orch()
    o.write_session_snapshot_async()

    # Nothing touched the disk on the calling thread.
    assert not snap_file.exists() and writer_threads == [] and len(submitted) == 1
    worker = threading.Thread(target=submitted[0], name="cockpit-bg_test")
    worker.start()
    worker.join(5)
    saved = json.loads(snap_file.read_text(encoding="utf-8"))
    assert writer_threads == ["cockpit-bg_test"]
    assert saved["n"] == 1 and saved["thread"] == threading.current_thread().name


def test_a_slow_tick_write_never_lands_on_top_of_the_shutdown_write(snap_file, monkeypatch):
    submitted: list = []
    monkeypatch.setattr(orch_mod.bg_pool, "submit", lambda fn: submitted.append(fn))
    o = _Orch()
    o.write_session_snapshot_async()  # state 1, queued — its write has not run yet
    o.write_session_snapshot()  # state 2, on disk before returning (closeEvent)
    assert json.loads(snap_file.read_text(encoding="utf-8"))["n"] == 2
    submitted[0]()  # the tick's write finally runs
    assert json.loads(snap_file.read_text(encoding="utf-8"))["n"] == 2


def test_sync_switch_keeps_the_tick_synchronous(snap_file, monkeypatch):
    monkeypatch.setenv("TAKKUB_SESSION_SNAPSHOT_SYNC", "1")
    monkeypatch.setattr(orch_mod.bg_pool, "submit", lambda fn: pytest.fail("must not use the pool"))
    o = _Orch()
    o.write_session_snapshot_async()
    assert json.loads(snap_file.read_text(encoding="utf-8"))["n"] == 1
