"""Tests for auto-respawn task replay.

When a pane crashes and _auto_respawn() fires, it should re-deliver the last
task that was sent via assign() so the user doesn't end up with an empty pane.
Three cases are verified:
  1. assign → crash → _auto_respawn → task replayed
  2. spawn only (no assign) → crash → _auto_respawn → no replay
  3. assign → manual close → (hypothetical) _auto_respawn → no replay (cache cleared)
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication

from agent_takkub.orchestrator import Orchestrator, PaneState, _exit_key

TEST_PROJECT = "testproj"

SAMPLE_TASK = "[ROLE: backend] implement /auth/logout endpoint\n\ntakkub done when done"


@pytest.fixture(scope="module")
def qapp() -> QCoreApplication:
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    return app


@pytest.fixture
def orch(qapp: QCoreApplication, monkeypatch: pytest.MonkeyPatch) -> Orchestrator:
    monkeypatch.setattr(
        Orchestrator,
        "_resolve_project",
        staticmethod(lambda project: project or TEST_PROJECT),
    )
    o = Orchestrator()
    o.shutdown_timers()
    return o


def _make_alive_pane() -> MagicMock:
    pane = MagicMock()
    pane.state = "working"
    pane.session = MagicMock()
    pane.session.is_alive = True
    pane.session.is_at_ready_prompt.return_value = True
    return pane


class TestAutoRespawnReplay:
    @pytest.mark.parametrize("deferred", [False, True])
    @pytest.mark.parametrize("delivered", [False, True])
    def test_queued_task_replays_on_resume_only_if_undelivered(
        self, orch: Orchestrator, deferred: bool, delivered: bool
    ) -> None:
        state = orch._ps(_exit_key(TEST_PROJECT, "backend"))
        state.last_assigned_task = SAMPLE_TASK
        state.queued_assign_ts = 1.0
        state.task_delivered = delivered
        state.last_spawn_resumed = True
        pane = MagicMock(session=None, state="exited")
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["backend"] = pane

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready") as send,
            patch("agent_takkub.spawn_engine._spawn_pending_for", return_value=deferred),
        ):
            orch._auto_respawn("backend", "/some/cwd", TEST_PROJECT)
            if deferred:
                send.assert_not_called()
                orch._fire_parked_respawn_replay(
                    TEST_PROJECT, "backend", resumed=True, from_auto_respawn=True
                )

        if delivered:
            send.assert_not_called()
        else:
            send.assert_called_once_with("backend", SAMPLE_TASK, project=TEST_PROJECT)

    def test_task_replayed_after_crash(self, orch: Orchestrator) -> None:
        """assign() caches task; _auto_respawn() replays it on fresh spawn."""
        ekey = _exit_key(TEST_PROJECT, "backend")

        # Simulate: assign was called and cached the task
        orch._ps(ekey).last_assigned_task = SAMPLE_TASK

        # Simulate: pane exists in exited state (crashed)
        crashed_pane = MagicMock()
        crashed_pane.session = None
        crashed_pane.state = "exited"
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["backend"] = crashed_pane

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")) as mock_spawn,
            patch.object(orch, "_send_when_ready") as mock_send,
        ):
            orch._auto_respawn("backend", "/some/cwd", TEST_PROJECT)

        mock_spawn.assert_called_once_with(
            "backend", cwd="/some/cwd", project=TEST_PROJECT, _from_auto_respawn=True
        )
        mock_send.assert_called_once_with("backend", SAMPLE_TASK, project=TEST_PROJECT)

    def test_no_replay_when_no_prior_assign(self, orch: Orchestrator) -> None:
        """If user spawned the pane directly (no assign), _auto_respawn doesn't replay."""
        # No entry in _last_assigned_task for this role

        crashed_pane = MagicMock()
        crashed_pane.session = None
        crashed_pane.state = "exited"
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["devops"] = crashed_pane

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready") as mock_send,
        ):
            orch._auto_respawn("devops", "/some/cwd", TEST_PROJECT)

        mock_send.assert_not_called()

    def test_no_replay_after_manual_close(self, orch: Orchestrator) -> None:
        """close() clears the cache so a manual restart doesn't re-inject stale task.

        The pane below is alive and at its ready prompt — i.e. its task was
        already actually delivered, not merely assigned — so `task_delivered`
        is set explicitly here. #484 carved out ONE exception to this
        clearing: a task accepted but never delivered at all (e.g. still
        parked on a trust modal when closed) now survives close() instead,
        so `takkub task show` can recover it — see test_task_show.py's
        TestCloseUndeliveredTaskKeepsLedgerRow for that case."""
        ekey = _exit_key(TEST_PROJECT, "qa")
        orch._ps(ekey).last_assigned_task = SAMPLE_TASK
        orch._ps(ekey).task_delivered = True

        pane = _make_alive_pane()
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["qa"] = pane
        pane.mark_expected_exit = MagicMock()
        pane.session.terminate = MagicMock()
        pane.set_state = MagicMock()

        # close() should clear the cache
        orch.close("qa", project=TEST_PROJECT)

        assert (orch._pane_state.get(ekey) or PaneState()).last_assigned_task is None

    def test_no_replay_when_spawn_fails(self, orch: Orchestrator) -> None:
        """If spawn fails, _auto_respawn must not attempt _send_when_ready."""
        ekey = _exit_key(TEST_PROJECT, "mobile")
        orch._ps(ekey).last_assigned_task = SAMPLE_TASK

        crashed_pane = MagicMock()
        crashed_pane.session = None
        crashed_pane.state = "exited"
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["mobile"] = crashed_pane

        with (
            patch.object(orch, "spawn", return_value=(False, "spawn failed")),
            patch.object(orch, "_send_when_ready") as mock_send,
        ):
            orch._auto_respawn("mobile", "/some/cwd", TEST_PROJECT)

        mock_send.assert_not_called()

    def test_assign_stores_task_in_cache(self, orch: Orchestrator) -> None:
        """assign() must persist the task before calling _send_when_ready."""
        from tests import extract_task_body

        ekey = _exit_key(TEST_PROJECT, "frontend")

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready"),
        ):
            orch.assign("frontend", cwd="/web", task=SAMPLE_TASK, project=TEST_PROJECT)

        cached = (orch._pane_state.get(ekey) or PaneState()).last_assigned_task
        # #585: budget block is prepended, so compare the body
        assert extract_task_body(cached) == SAMPLE_TASK

    def test_assign_rewrites_codex_task_with_override_notice(self, orch: Orchestrator) -> None:
        """assign() must prepend the override notice when the role is backed
        by codex — otherwise codex over-reads the conditional subagent rule and skips
        `takkub done` as a shell command (regression guard for 9fd6001).
        Asserts the call-site, not just the rewriter helper, so removing
        the assign() integration breaks a test.

        The rewritten (notice + task) payload is long enough to trip the
        file-based task-handoff pointer's LENGTH threshold (issue #1) — but
        codex's `ProviderSpec.supports_agent_file_read=False` (issue #273:
        a codex pane has no structured file-read tool distinct from the
        shell exec the pointer forbids using, so it can't act on a pointer
        at all) unconditionally skips the pointer regardless of length. The
        FULL rewritten text is what actually gets pasted — not a pointer to
        a handoff file.
        """
        from agent_takkub.orchestrator import _CODEX_TASK_NOTICE

        ekey = _exit_key(TEST_PROJECT, "codex")
        raw_task = "[ROLE: codex reviewer — ทำงานเองโดยตรง ห้าม spawn subagent เอง เว้นแต่ Lead สั่งด้วย --mode subagent]\nCross-check refactor X."

        # The rewrite gate uses effective_provider_for(), which degrades codex
        # → claude when the codex CLI isn't installed (provider substitution).
        # CI runners have no codex binary, so force it "available" here to test
        # the rewrite deterministically regardless of environment.
        with (
            patch("agent_takkub.provider_config._provider_available", return_value=True),
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready") as mock_send,
        ):
            orch.assign("codex", cwd="/web", task=raw_task, project=TEST_PROJECT)

        cached = orch._pane_state[ekey].last_assigned_task
        # #585: budget block may come first, then CODEX notice
        assert _CODEX_TASK_NOTICE in cached
        assert "[ROLE: codex" in cached

        # #273: pasted verbatim in full, not pointer-ized — codex has no
        # file-read tool to act on a pointer with.
        sent_task = mock_send.call_args.args[1]
        task_file = orch._pane_state[ekey].last_assigned_task_file
        assert task_file and task_file in sent_task
        assert sent_task != cached

    def test_assign_does_not_rewrite_non_codex_task(self, orch: Orchestrator, monkeypatch) -> None:
        """Non-codex roles must NOT receive the codex-specific override
        notice — claude/gemini panes have their own rules and the notice
        text references codex-only context."""
        from agent_takkub.orchestrator import _CODEX_TASK_NOTICE

        # Ensure backend is not detected as CODEX
        from agent_takkub.provider_config import CLAUDE
        from tests import extract_task_body

        monkeypatch.setattr(
            "agent_takkub.provider_config.effective_provider_for",
            lambda role, project=None: CLAUDE,
        )

        ekey = _exit_key(TEST_PROJECT, "backend")
        raw_task = "[ROLE: backend] implement /auth/logout"

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready"),
        ):
            orch.assign("backend", cwd="/api", task=raw_task, project=TEST_PROJECT)

        cached = orch._pane_state[ekey].last_assigned_task
        # #585: no CODEX notice, but budget block is prepended
        assert _CODEX_TASK_NOTICE not in cached
        assert "[ROLE: backend]" in cached
        assert extract_task_body(cached) == raw_task

    def test_done_clears_replay_cache_so_late_crash_does_not_replay(
        self, orch: Orchestrator
    ) -> None:
        """done() must pop _last_assigned_task so a crash within the 2.5 s close-
        window doesn't replay an already-completed task on auto-respawn."""
        ekey = _exit_key(TEST_PROJECT, "reviewer")
        orch._ps(ekey).last_assigned_task = SAMPLE_TASK

        pane = _make_alive_pane()
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["reviewer"] = pane

        with patch.object(orch, "_send_when_ready"):
            orch.done("reviewer", note="done", project=TEST_PROJECT)

        # Cache must be cleared immediately (before the 2.5 s close fires)
        assert (orch._pane_state.get(ekey) or PaneState()).last_assigned_task is None

        # Simulate session exit within the 2.5 s window → _auto_respawn fires
        crashed_pane = MagicMock()
        crashed_pane.session = None
        crashed_pane.state = "exited"
        orch._panes_by_project[TEST_PROJECT]["reviewer"] = crashed_pane

        with (
            patch.object(orch, "spawn", return_value=(True, "spawned")),
            patch.object(orch, "_send_when_ready") as mock_send_after,
        ):
            orch._auto_respawn("reviewer", "/some/cwd", TEST_PROJECT)

        mock_send_after.assert_not_called()

    def test_provider_self_update_exit_replays_task(self, orch: Orchestrator) -> None:
        """FU1 (2026-07-10 followup): a provider pane (codex/gemini) that
        self-updates and exits mid-task — an unexpected exit, not
        takkub done/close — must auto-respawn once (within AUTO_RESPAWN_MAX)
        and re-deliver the in-flight task, exactly like a crash. codex/gemini
        never set last_spawn_resumed (claude-`--resume`-only concept), so a
        stale True left over from an earlier claude-substituted spawn of this
        same role slot must not suppress the replay (see the FU1 fix in
        `_launch_session`)."""
        ekey = _exit_key(TEST_PROJECT, "codex")
        orch._ps(ekey).last_assigned_task = SAMPLE_TASK
        orch._ps(ekey).last_spawn_resumed = True  # stale, from a prior claude-substitute spawn

        # Simulate: codex pane was "working" when its own auto-update printed
        # "Update ran successfully! Please restart Codex." and exited — the
        # generic exit path (agent_pane._on_exit) sets state "exited" since
        # neither takkub done() nor close() marked the exit expected.
        crashed_pane = MagicMock()
        crashed_pane.session = None
        crashed_pane.state = "exited"
        orch._panes_by_project.setdefault(TEST_PROJECT, {})["codex"] = crashed_pane

        def _fake_spawn(role_name, cwd=None, project=None, **kw):
            # A real spawn() would route to the codex branch's _launch_session,
            # which resets last_spawn_resumed to False (FU1 fix) since codex
            # never resumes via --resume.
            orch._ps(_exit_key(project, role_name)).last_spawn_resumed = False
            return True, "spawned"

        with (
            patch.object(orch, "spawn", side_effect=_fake_spawn) as mock_spawn,
            patch.object(orch, "_send_when_ready") as mock_send,
        ):
            orch._auto_respawn("codex", "/some/cwd", TEST_PROJECT)

        mock_spawn.assert_called_once_with(
            "codex", cwd="/some/cwd", project=TEST_PROJECT, _from_auto_respawn=True
        )
        mock_send.assert_called_once_with("codex", SAMPLE_TASK, project=TEST_PROJECT)
