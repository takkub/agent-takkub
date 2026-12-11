"""#1083: a pane that exits right after taking a queued task.

The race guards between an outgoing session and its replacement, and the
evidence left behind when such a pane dies.
"""

from __future__ import annotations

import pathlib
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication

from agent_takkub import spawn_engine
from agent_takkub.headless_pane import HeadlessPane
from agent_takkub.orchestrator import Orchestrator
from agent_takkub.pty_session import PtySession
from agent_takkub.roles import by_name

PROJECT = "default"
EKEY = f"{PROJECT}::backend"


@pytest.fixture(scope="module")
def qapp() -> QCoreApplication:
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def orch(qapp, monkeypatch) -> Orchestrator:
    monkeypatch.setattr(
        Orchestrator, "_resolve_project", staticmethod(lambda project: project or PROJECT)
    )
    o = Orchestrator()
    o.shutdown_timers()
    return o


def _exit_through_pane(qapp, *, exitstatus: int, kill: bool) -> tuple[PtySession, dict]:
    """A real PtySession exiting through the two handlers in spawn()'s order:
    the pane's first, the engine's second. The child is a stub: a real PTY child
    left the broad test run crashing at interpreter shutdown."""
    pane = HeadlessPane(by_name("backend"))
    session = PtySession(cols=80, rows=24)
    session._proc = SimpleNamespace(exitstatus=exitstatus)
    pane.attach_session(session, cwd=".")
    seen: dict = {}
    session.processExited.connect(
        lambda rc: seen.update(code=rc, requested=session.exit_was_requested)
    )
    if kill:
        session.terminate(wait=True)
    session._on_exit()  # what the reader thread's end-of-stream calls
    return session, seen


def test_own_death_is_not_filed_as_our_kill(qapp) -> None:
    """The pane handler terminates on every exit; the flag the engine reads
    must be taken before that."""
    session, seen = _exit_through_pane(qapp, exitstatus=1, kill=False)
    assert seen == {"code": 1, "requested": False}
    assert session.terminate_requested is True  # set by the pane's detach


def test_a_session_we_killed_cannot_report_exit_1(qapp) -> None:
    _session, seen = _exit_through_pane(qapp, exitstatus=1, kill=True)
    assert seen == {"code": 0, "requested": True}


def test_replacement_pane_does_not_reuse_the_old_generation(qapp) -> None:
    old, new = HeadlessPane(by_name("backend")), HeadlessPane(by_name("backend"))
    old.attach_session(MagicMock(), cwd=".")
    new.attach_session(MagicMock(), cwd=".")
    assert new._session_generation != old._session_generation


def test_late_exit_of_closed_codex_session_leaves_the_replacement_alone(orch, qapp) -> None:
    old, new = HeadlessPane(by_name("backend")), HeadlessPane(by_name("backend"))
    old_session = MagicMock()
    old.attach_session(old_session, cwd=".")
    old_generation = old._session_generation
    new.attach_session(MagicMock(), cwd=".")  # the queued task's pane
    orch._panes_by_project.setdefault(PROJECT, {})["backend"] = new
    orch._ps(EKEY).codex_spawn_ts = spawned = time.time()

    with patch.object(orch, "_on_session_exit") as on_exit:
        orch._on_codex_exit(1, "backend", ".", PROJECT, old_session, old_generation)

    on_exit.assert_not_called()
    assert orch._ps(EKEY).codex_spawn_ts == spawned


def _dead_pane(orch: Orchestrator, *, state: str, queued_ago: float | None) -> MagicMock:
    session = MagicMock()
    session.display_lines.return_value = ["No conversation found with session ID: abc", ""]
    session.session_generation = 7
    session.exit_was_requested = False
    pane = MagicMock()
    pane.state = state
    pane.session = None
    pane.model.spawn_ts = time.time() - 17
    pane.model.provider_name = "gemini"
    orch._panes_by_project.setdefault(PROJECT, {})["backend"] = pane
    ps = orch._ps(EKEY)
    ps.queued_assign_ts = time.time() - queued_ago if queued_ago is not None else 0.0
    return session


def _run_exit(orch, tmp_path: pathlib.Path, session, exit_code: int) -> list[dict]:
    with (
        patch("agent_takkub.orchestrator.RUNTIME_DIR", tmp_path),
        patch("agent_takkub.orchestrator.ensure_runtime"),
        patch("agent_takkub.orchestrator._log_event") as log,
        patch.object(orch, "_warn_lead_pane_exited"),
        patch.object(orch, "_auto_respawn"),
    ):
        orch._on_session_exit("backend", ".", PROJECT, session=session, exit_code=exit_code)
    return [c.kwargs for c in log.call_args_list if c.args[0] == "queued_handoff_exit"]


@pytest.mark.parametrize("state", ["exited", "empty"])  # "empty": pane filed it as expected
def test_exit_after_queued_handoff_leaves_event_and_dump(orch, tmp_path, state) -> None:
    session = _dead_pane(orch, state=state, queued_ago=19)

    [event] = _run_exit(orch, tmp_path, session, 1)

    assert event["exit_code"] == 1
    assert event["provider"] == "gemini"
    assert event["session_generation"] == 7
    assert event["killed_by_us"] is False
    assert event["time_to_exit_s"] == pytest.approx(17, abs=3)
    assert "No conversation found" in pathlib.Path(event["dump"]).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("queued_ago", "exit_code"),
    [(None, 1), (spawn_engine.QUEUED_HANDOFF_EXIT_WINDOW_S + 5, 1), (5, 0)],
)
def test_no_handoff_evidence_outside_its_case(orch, tmp_path, queued_ago, exit_code) -> None:
    session = _dead_pane(orch, state="exited", queued_ago=queued_ago)
    assert _run_exit(orch, tmp_path, session, exit_code) == []
    assert not (tmp_path / "pane_crash_dumps").exists()


def test_dumps_are_capped(orch, tmp_path) -> None:
    dump_dir = tmp_path / "pane_crash_dumps"
    dump_dir.mkdir()
    for i in range(spawn_engine._PANE_CRASH_DUMP_KEEP):
        (dump_dir / f"20200101T000000{i:06d}-p-r.log").write_text("x", encoding="utf-8")
    session = _dead_pane(orch, state="exited", queued_ago=5)

    [event] = _run_exit(orch, tmp_path, session, 1)

    kept = sorted(dump_dir.glob("*.log"))
    assert len(kept) == spawn_engine._PANE_CRASH_DUMP_KEEP
    assert kept[-1] == pathlib.Path(event["dump"])
