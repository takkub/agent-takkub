"""Tests for `_check_stuck_panes`, the watchdog that auto-recovers
teammate panes wedged with no PTY output. Drives the unbound method
against a hand-built stub instance so we don't need PyQt6 + a live
PtySession to exercise the threshold + cooldown logic.

What the tests pin down (the contract the auto-recover relies on):
  - Lead is exempt; teammates only.
  - State must be `working` AND session alive.
  - Output silence < threshold → no-op.
  - Output silence >= threshold → close + scheduled spawn.
  - A recover inside cooldown is suppressed so we don't loop.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent_takkub.orchestrator import (
    IDLE_NO_PROGRESS_ESCALATE_S,
    IDLE_NO_PROGRESS_MIN,
    IDLE_NO_PROGRESS_NOTICE_S,
    LEAD,
    STUCK_LIVE_CHILD_GRACE_S,
    STUCK_RECOVER_COOLDOWN_S,
    STUCK_RECOVER_MAX,
    STUCK_THRESHOLD_S,
    TTY_BLOCK_SURFACE_COOLDOWN_S,
    Orchestrator,
    PaneState,
    PipelineRun,
    classify_stuck_reason,
)


class _FakePane:
    """Minimal AgentPane stand-in. The watchdog only reads the fields
    listed here; making them attributes (not MagicMock) keeps the
    isinstance(float) guard happy without per-test setup boilerplate."""

    def __init__(
        self,
        state: str = "working",
        last_out: float = 0.0,
        session_alive: bool = True,
        cwd: str = "/x",
    ) -> None:
        self.state = state
        self._last_output_ts = last_out
        self._session_cwd = cwd
        self.model = SimpleNamespace(provider_name="claude")
        if session_alive:
            sess = MagicMock()
            sess.is_alive = True
            # Default: not blocked on a TTY prompt. Without this, MagicMock
            # returns a truthy stub and the TTY-block gate defers every recovery.
            sess.is_blocked_on_tty_prompt.return_value = None
            # Default: not blocked on Claude Code's own permission-approval
            # dialog (#236). Same truthy-MagicMock-stub trap as tty above.
            sess.is_blocked_on_permission_prompt.return_value = None
            # Default: no update splash (#62). MagicMock returns truthy otherwise,
            # which would route every recovery through the splash path.
            sess.is_at_update_splash.return_value = False
            self.session = sess
        else:
            self.session = None


class _FakeOrch:
    """Carries just the orchestrator state `_check_stuck_panes` reads
    and the calls it makes. close/QTimer.singleShot are recorded so
    tests can assert the recover path fired."""

    def __init__(self) -> None:
        self._panes_by_project = {}
        self._pane_state = {}  # key -> PaneState; NOT popped by close() so cooldown survives
        self._idle_state = {}
        self._recent_exits = {}
        self.close_calls: list[tuple[str, str]] = []
        self.spawn_calls: list[tuple[str, str | None, str]] = []
        self.tty_surface_calls: list[tuple[str, str, str]] = []
        self.notify_calls: list[tuple[str, str, str | None]] = []
        self.snapshot_calls: list[tuple[str, str, dict | None, str]] = []

    def _ps(self, key: str) -> PaneState:
        try:
            return self._pane_state[key]
        except KeyError:
            ps = PaneState()
            self._pane_state[key] = ps
            return ps

    def close(
        self,
        role: str,
        project: str | None = None,
        suppress_pipeline: bool = False,
        suppress_auto_chain: bool = False,
        **_kw,
    ) -> tuple[bool, str]:
        # Mimic the orchestrator's close() clearing the snapshot/restore fields
        # (session_uuid, task, auto_chain, requires_commit).
        # Intentionally preserve last_stuck_recover so cooldown tests work
        # (real close() pops it, but the fake is a minimal stub for snapshot tests).
        key = f"{project or ''}::{role}"
        ps = self._pane_state.get(key)
        if ps is not None:
            ps.session_uuid = None
            ps.session_uuid_cwd = ""
            ps.last_assigned_task = None
            ps.auto_chain = False
            ps.requires_commit_on_done = False
        self._idle_state.pop(key, None)
        self.close_calls.append((role, project or ""))
        return True, "ok"

    def spawn(self, role: str, cwd: str | None = None, project: str | None = None, **_kw):
        self.spawn_calls.append((role, cwd, project or ""))
        return True, "ok"

    def _send_when_ready(self, role: str, task: str, project: str | None = None) -> None:
        pass  # no-op in tests

    def _auto_recover_stuck(self, role, project, pane, now, *, idle_no_progress=False) -> None:
        # Delegate to the real orchestrator method so the cooldown
        # bookkeeping + output-ts reset run for real. Tests that drive
        # `_check_stuck_panes` rely on this method being reachable on
        # the fake (the watchdog calls `self._auto_recover_stuck`).
        Orchestrator._auto_recover_stuck(  # type: ignore[arg-type]
            self, role, project, pane, now, idle_no_progress=idle_no_progress
        )

    def _question_menu_waiting(self, role, project, pane) -> bool:
        return Orchestrator._question_menu_waiting(  # type: ignore[arg-type]
            self, role, project, pane
        )

    def _maybe_surface_tty_block(self, key, role, project, prompt_line, now, *, kind="tty") -> None:
        Orchestrator._maybe_surface_tty_block(  # type: ignore[arg-type]
            self, key, role, project, prompt_line, now, kind=kind
        )

    def _surface_tty_block_notice(self, role, project, prompt_line, *, kind="tty") -> None:
        # Record that Lead was notified so tests can assert surface behaviour.
        self.tty_surface_calls.append((role, project, prompt_line))

    def _check_shell_open_dialog(self, project_name, role, pane, key, now) -> None:
        # Delegate to the real method (#104) — driven for real so its
        # transcript-tail read + dedupe + _notify_lead call are exercised.
        Orchestrator._check_shell_open_dialog(self, project_name, role, pane, key, now)  # type: ignore[arg-type]

    def _notify_lead(self, project, notice, from_role=None, note="", **_kwargs) -> None:
        self.notify_calls.append((project, notice, from_role))

    def _live_non_scaffolding_children(self, project_ns, role_name, session) -> list[str]:
        # #288: injected by tests — the real probe walks a live OS process tree,
        # which a stubbed session doesn't have. Default [] = "no live work",
        # which is the pre-#288 behaviour every existing test was written against.
        return list(getattr(self, "live_children", []))

    def _defer_stuck_recover_for_live_children(self, role, project, pane, ps_ck, now) -> bool:
        # Delegate to the real gate so its grace window and notice cooldown run
        # for real, the same way _check_shell_open_dialog is driven here.
        return Orchestrator._defer_stuck_recover_for_live_children(  # type: ignore[arg-type]
            self, role, project, pane, ps_ck, now
        )

    def _snapshot_dirty_worktree_if_needed(self, project, role, worktree, reason) -> None:
        # Record the call for tests to assert on, then delegate to the real
        # method (safe: real PaneState.worktree defaults to None, so it's a
        # no-op unless a test explicitly sets one, #573).
        self.snapshot_calls.append((project, role, worktree, reason))
        Orchestrator._snapshot_dirty_worktree_if_needed(  # type: ignore[arg-type]
            self, project, role, worktree, reason
        )

    def _real_progress_ts(self, role, project_ns, pane, ps, now) -> float:
        # #570: delegate to the real (trivial) method — reads only
        # ps.last_send_ts / ps.last_tool_marker_seen_ts, both PaneState
        # defaults of 0.0 unless a test sets them, so every EXISTING test
        # in this module (none of which touch those fields) sees identical
        # behaviour to the AttributeError-caught default the watchdog
        # degrades to when this method is absent.
        return Orchestrator._real_progress_ts(self, role, project_ns, pane, ps, now)  # type: ignore[arg-type]

    def _idle_no_progress_real_activity(self, role, project_ns, pane, now, *args, **kwargs) -> str:
        # #599: delegate to the real method — it only calls
        # self._live_non_scaffolding_children (stubbed above, [] by
        # default) and the pure _cwd_has_recent_file_activity helper
        # (False for _FakePane's default nonexistent "/x" cwd), so every
        # EXISTING test in this module sees "" (no suppression) unless it
        # explicitly sets `live_children` or a real `cwd`.
        return Orchestrator._idle_no_progress_real_activity(  # type: ignore[arg-type]
            self, role, project_ns, pane, now, *args, **kwargs
        )


@pytest.fixture(autouse=True)
def _patch_qtimer(monkeypatch: pytest.MonkeyPatch) -> list:
    """Capture QTimer.singleShot invocations and fire them inline so
    the spawn call happens during the test rather than on a real Qt
    event loop tick."""
    fired: list[tuple[int, object]] = []

    class _ShotCapture:
        @staticmethod
        def singleShot(ms, fn):
            fired.append((ms, fn))
            fn()  # run immediately so test assertions see the spawn

    monkeypatch.setattr("agent_takkub.orchestrator.QTimer", _ShotCapture)
    return fired


class _SyncThread:
    """Runs target() inline instead of on a real thread (issue #194's
    _check_shell_open_dialog background scan) so tests stay deterministic
    instead of racing a real thread against the assertions right after."""

    def __init__(self, target=None, args=(), kwargs=None, name=None, daemon=None) -> None:
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self) -> None:
        self._target(*self._args, **self._kwargs)


@pytest.fixture(autouse=True)
def _patch_dialog_scan_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_takkub.orchestrator.threading.Thread", _SyncThread)


def _check(fake: _FakeOrch, now: float) -> None:
    Orchestrator._check_stuck_panes(fake, now)  # type: ignore[arg-type]


def _recover(fake: _FakeOrch, role: str, project: str, pane, now: float) -> None:
    Orchestrator._auto_recover_stuck(fake, role, project, pane, now)  # type: ignore[arg-type]


class TestCheckStuckPanes:
    def test_lead_is_exempt(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["p"] = {
            LEAD.name: _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 10)
        }
        _check(fake, now)
        assert fake.close_calls == []
        assert fake.spawn_calls == []

    def test_non_working_state_skipped(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        # state "done" — agent already reported, no need to recover
        fake._panes_by_project["p"] = {
            "backend": _FakePane(state="done", last_out=now - STUCK_THRESHOLD_S - 10)
        }
        _check(fake, now)
        assert fake.close_calls == []

    def test_dead_session_skipped(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["p"] = {
            "backend": _FakePane(
                state="working",
                last_out=now - STUCK_THRESHOLD_S - 10,
                session_alive=False,
            )
        }
        _check(fake, now)
        assert fake.close_calls == []

    def test_uninitialised_timestamp_skipped(self) -> None:
        # Pane just spawned, no bytes yet — last_out = 0.0. Must not
        # trigger because 0 < STUCK_THRESHOLD_S is unsatisfiable here
        # (`(now - 0) > threshold` would be a false positive).
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["p"] = {"backend": _FakePane(state="working", last_out=0.0)}
        _check(fake, now)
        assert fake.close_calls == []

    def test_silence_under_threshold_skipped(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["p"] = {
            "backend": _FakePane(state="working", last_out=now - (STUCK_THRESHOLD_S - 30))
        }
        _check(fake, now)
        assert fake.close_calls == []

    def test_silence_over_threshold_triggers_recover(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["agent-takkub"] = {
            "backend": _FakePane(
                state="working",
                last_out=now - STUCK_THRESHOLD_S - 1,
                cwd="C:/foo",
            )
        }
        _check(fake, now)
        assert fake.close_calls == [("backend", "agent-takkub")]
        assert fake.spawn_calls == [("backend", "C:/foo", "agent-takkub")]
        # Cooldown stamp set so a subsequent tick doesn't loop.
        assert (
            fake._pane_state.get("agent-takkub::backend") or PaneState()
        ).last_stuck_recover == now

    def test_1128_pane_waiting_for_lead_is_not_recovered(self) -> None:
        """#1128: a pane told to pause reported "waiting for Lead" (`takkub
        progress` / `takkub send --to lead`) and sat at its prompt. Ten
        minutes later it was closed, respawned and handed the same task
        again — the paused work restarted on its own."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1, cwd="C:/foo")
        fake._panes_by_project["gs"] = {"backend": pane}
        ps = fake._pane_state.setdefault("gs::backend", PaneState())
        ps.blocked_on_lead_ts = now - 600
        _check(fake, now)
        assert fake.close_calls == []
        assert fake.spawn_calls == []

        # The window is the idle reminder's own 30 minutes; past it the pane
        # is handled like any other again.
        ps.blocked_on_lead_ts = now - 31 * 60
        _check(fake, now + 5)
        assert fake.close_calls == [("backend", "gs")]

    def test_1128_pane_idle_at_its_ready_prompt_is_not_recovered(self) -> None:
        """#1128: an empty ready prompt is the idle walker's case (nudge, then
        one Lead notice). Respawning a Codex pane there dropped its context
        twice (`is_resume=false`) and re-sent the task each time."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S * 2, cwd="C:/foo")
        pane.session.is_at_ready_prompt_cached.return_value = True
        pane.session.has_background_work.return_value = False
        pane.session.shows_pending_input.return_value = False
        pane.session.shows_busy_marker.return_value = False
        fake._panes_by_project["gs"] = {"codex": pane}
        fake._pane_state.setdefault("gs::codex", PaneState()).ready_since_ts = now - 300
        for tick in range(3):
            _check(fake, now + tick * 5)
        assert fake.close_calls == []

        # Mid-turn with a frozen screen is still a wedge.
        pane.session.is_at_ready_prompt_cached.return_value = False
        _check(fake, now + 20)
        assert fake.close_calls == [("codex", "gs")]

    def test_1018_pane_babysitting_a_background_job_is_never_recovered(self) -> None:
        """#1018: a backend pane waiting on a remote job through a background
        loop (ssh poll / wait-for-VPN every 60 s) sat silent at its prompt;
        once the bounded live-children grace ran out it was closed and
        respawned every ~40 min, killing the watcher each time (13:16, 13:58,
        15:09) with the task unfinished. The CLI's own background marker means
        "leave it" — Lead is told once by the bg-wait notice instead."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S * 6, cwd="C:/foo")
        pane.session.has_background_work.return_value = True
        fake._panes_by_project["ai"] = {"backend": pane}
        for tick in range(4):
            _check(fake, now + tick * 5)
        assert fake.close_calls == []
        assert fake.spawn_calls == []

        # No marker (every other provider, or the job is gone): the ordinary
        # recovery still applies.
        pane.session.has_background_work.return_value = False
        _check(fake, now + 60)
        assert fake.close_calls == [("backend", "ai")]

    def test_question_picker_waiting_for_user_is_not_recovered_and_noticed_once(self) -> None:
        fake = _FakeOrch()
        pane = _FakePane(last_out=1.0)
        pane.model.provider_name = "agy"
        pane.session.display_lines.return_value = [
            "Question 1/1",
            "↑/↓ Navigate · enter Select · esc Skip | esc to cancel",
        ]
        fake._panes_by_project["p"] = {"backend": pane}
        now = 1.0 + STUCK_THRESHOLD_S + STUCK_RECOVER_COOLDOWN_S + 1

        _check(fake, now)
        _check(fake, now + 5)
        lead_pane = _FakePane(last_out=1.0)
        lead_pane.model.provider_name = "gemini"
        lead_pane.session.display_lines.return_value = ["Question 1/2", "enter Select · esc Skip"]
        fake._question_menu_waiting("lead", "p", lead_pane)
        fake._question_menu_waiting("lead", "p", lead_pane)

        assert fake.close_calls == []
        assert fake.spawn_calls == []
        # Lead's own picker is already visible to the user. Sending a notice
        # into that same pane can consume picker keys and reject the answer.
        assert [notice for _, notice, _ in fake.notify_calls if "รอผู้ใช้ตอบคำถาม" in notice] == [
            "⏳ backend รอผู้ใช้ตอบคำถาม",
        ]

    def test_auto_deny_permission_prompt_is_not_reported_as_waiting_for_user(self) -> None:
        """#877: Claude Code's rm-guard prompt ("will automatically deny this
        request in 1:49") shares the picker's "Esc to cancel" chrome. Nobody
        has to answer it — the pane got reported as "รอผู้ใช้ตอบคำถาม" twice
        and the user went to answer a prompt that denies itself."""
        fake = _FakeOrch()
        pane = _FakePane(last_out=1.0)
        pane.model.provider_name = "claude"
        pane.session.display_lines.return_value = [
            "Bash command",
            "  rm -rf $OUT/*mobile*",
            "Dangerous rm operation on possibly-empty variable path: $OUT/*mobile*",
            "Claude will automatically deny this request in 1:49",
            "❯ 1. Yes",
            "  2. No, and tell Claude what to do differently (esc)",
            "Esc to cancel",
        ]
        fake._panes_by_project["p"] = {"qa": pane}

        assert fake._question_menu_waiting("qa", "p", pane) is True  # still defers watchdogs
        fake._question_menu_waiting("qa", "p", pane)

        notices = [notice for _, notice, _ in fake.notify_calls]
        assert not any("รอผู้ใช้ตอบคำถาม" in n for n in notices)
        auto_deny = [n for n in notices if "auto-deny" in n]
        assert len(auto_deny) == 1  # once per prompt, like the picker notice
        assert "automatically deny this request in 1:49" in auto_deny[0]
        assert "takkub tail --role qa" in auto_deny[0]

    def test_941_pane_mid_turn_is_not_waiting_for_the_user(self) -> None:
        """#941: two panes at boot were reported "รอผู้ใช้ตอบคำถาม" while
        streaming "Generating…" — picker chrome in the tail is not a picker."""
        fake = _FakeOrch()
        pane = _FakePane(last_out=1.0)
        pane.model.provider_name = "claude"
        pane.session.display_lines.return_value = [
            "Esc to cancel",
            "✻ Generating… (esc to interrupt)",
        ]
        pane.session.seconds_since_output.return_value = 0.5
        pane.session.is_at_ready_prompt.return_value = False

        assert fake._question_menu_waiting("backend", "p", pane) is False
        assert not any("รอผู้ใช้ตอบคำถาม" in n for _, n, _ in fake.notify_calls)

        pane.session.seconds_since_output.return_value = 30.0  # frozen = real picker
        assert fake._question_menu_waiting("backend", "p", pane) is True

    def test_895_lead_auto_deny_prompt_goes_to_user_not_lead_inbox(self) -> None:
        """#895: the Lead pane is the one the user watches from the phone, so
        its auto-deny countdown is explained via the UI/Remote signal."""
        from unittest.mock import MagicMock

        fake = _FakeOrch()
        fake.leadAutoDenyNotice = MagicMock()
        pane = _FakePane(last_out=1.0)
        pane.model.provider_name = "claude"
        pane.session.display_lines.return_value = [
            "Claude Code will automatically deny this request in 1:40",
            "❯ 1. Yes",
            "Esc to cancel",
        ]
        fake._panes_by_project["p"] = {"lead": pane}

        assert fake._question_menu_waiting("lead", "p", pane) is True
        fake._question_menu_waiting("lead", "p", pane)

        assert fake.notify_calls == []
        fake.leadAutoDenyNotice.emit.assert_called_once()
        project, text = fake.leadAutoDenyNotice.emit.call_args.args
        assert project == "p" and "automatically deny this request in 1:40" in text

    def test_stuck_recovery_restores_assign_provider_model_and_effort(self, monkeypatch) -> None:
        import agent_takkub.orchestrator as orchestrator_module

        pane = _FakePane(last_out=10.0)
        observed: list[tuple[str | None, str | None, str | None]] = []

        class _PopOnClose(_FakeOrch):
            def close(self, role, project=None, **_kw):
                self._pane_state.pop(f"{project or ''}::{role}", None)
                return True, "ok"

            def spawn(self, role, cwd=None, project=None, **_kw):
                ps = self._pane_state[f"{project or ''}::{role}"]
                observed.append((ps.provider_override, ps.model_override, ps.effort_override))
                return True, "ok"

        fake = _PopOnClose()
        fake._pane_state["p::backend"] = PaneState(
            provider_override="gemini",
            model_override="gemini-2.5-pro",
            effort_override="high",
        )
        monkeypatch.setattr(orchestrator_module.QTimer, "singleShot", lambda _ms, fn: fn())

        _recover(fake, "backend", "p", pane, 20_000.0)

        assert observed == [("gemini", "gemini-2.5-pro", "high")]

    def test_cooldown_suppresses_back_to_back_recover(self) -> None:
        # Same pane stuck twice within the cooldown window — second
        # check must NOT re-trigger close/spawn.
        fake = _FakeOrch()
        now = 1_000_000.0
        fake._panes_by_project["p"] = {
            "backend": _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        }
        _check(fake, now)
        assert len(fake.close_calls) == 1
        # Advance just under cooldown
        now2 = now + STUCK_RECOVER_COOLDOWN_S - 1
        fake._panes_by_project["p"]["backend"]._last_output_ts = now2 - STUCK_THRESHOLD_S - 1
        _check(fake, now2)
        # No new close — still in cooldown
        assert len(fake.close_calls) == 1

    def test_cooldown_expires_allows_second_recover(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        fake._panes_by_project["p"] = {"backend": pane}
        _check(fake, now)
        # Advance past cooldown
        now2 = now + STUCK_RECOVER_COOLDOWN_S + 1
        pane._last_output_ts = now2 - STUCK_THRESHOLD_S - 1
        _check(fake, now2)
        assert len(fake.close_calls) == 2


class TestAutoRecoverStuck:
    def test_resets_output_ts_to_now(self) -> None:
        # After recovering, _last_output_ts must be bumped so the next
        # 5 s tick doesn't immediately trigger another recover before
        # the respawned claude prints anything.
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        fake._panes_by_project["p"] = {"backend": pane}
        _recover(fake, "backend", "p", pane, now)
        assert pane._last_output_ts == now

    def test_stamps_cooldown(self) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        _recover(fake, "backend", "p", pane, now)
        assert (fake._pane_state.get("p::backend") or PaneState()).last_stuck_recover == now

    def test_cooldown_survives_real_close_pop(self) -> None:
        """Regression: last_stuck_recover must survive close()'s _pane_state.pop().

        The default _FakeOrch.close() preserves _pane_state to keep snapshot
        tests simple — but that divergence masks the real bug. This test uses a
        pop-on-close variant that mirrors the production lifecycle: close() pops
        the whole PaneState, then _do_respawn() must restore last_stuck_recover
        so the watchdog can't re-trigger before STUCK_RECOVER_COOLDOWN_S expires.
        """

        class _PopOnClose(_FakeOrch):
            def close(
                self,
                role: str,
                project: str | None = None,
                suppress_pipeline: bool = False,
                suppress_auto_chain: bool = False,
                **_kw,
            ) -> tuple[bool, str]:
                key = f"{project or ''}::{role}"
                self._pane_state.pop(key, None)
                self._idle_state.pop(key, None)
                self.close_calls.append((role, project or ""))
                return True, "ok"

        fake = _PopOnClose()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        fake._panes_by_project["p"] = {"backend": pane}
        _recover(fake, "backend", "p", pane, now)

        ps = fake._pane_state.get("p::backend")
        assert ps is not None, "PaneState must exist after respawn"
        assert ps.last_stuck_recover == now, (
            "cooldown stamp lost across close()->pop()->_do_respawn(); "
            "watchdog will re-trigger without honoring STUCK_RECOVER_COOLDOWN_S"
        )

    def test_cooldown_check_suppressed_after_real_close_pop(self) -> None:
        """Full path with real pop: _check_stuck_panes → recover → second check
        must be suppressed by the cooldown stamp restored in _do_respawn."""

        class _PopOnClose(_FakeOrch):
            def close(
                self,
                role: str,
                project: str | None = None,
                suppress_pipeline: bool = False,
                suppress_auto_chain: bool = False,
                **_kw,
            ) -> tuple[bool, str]:
                key = f"{project or ''}::{role}"
                self._pane_state.pop(key, None)
                self._idle_state.pop(key, None)
                self.close_calls.append((role, project or ""))
                return True, "ok"

        fake = _PopOnClose()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        fake._panes_by_project["p"] = {"backend": pane}
        _check(fake, now)
        assert len(fake.close_calls) == 1

        now2 = now + STUCK_RECOVER_COOLDOWN_S - 1
        pane._last_output_ts = now2 - STUCK_THRESHOLD_S - 1
        _check(fake, now2)
        assert len(fake.close_calls) == 1, (
            "_do_respawn did not restore last_stuck_recover after real close()->pop(); "
            "second check fired within cooldown window"
        )

    def test_silent_for_s_computed_before_timestamp_reset(self) -> None:
        """Regression: silent_for_s must capture the *pre-reset* duration,
        not 0 (which is what you get if you reset _last_output_ts first)."""

        # We verify the logged value by monkeypatching _log_event to capture kwargs.
        logged: list[dict] = []

        import agent_takkub.orchestrator as orch_mod

        orig_log = orch_mod._log_event

        def capture_log(event, **kw):
            logged.append({"event": event, **kw})

        orch_mod._log_event = capture_log
        try:
            fake = _FakeOrch()
            now = 1_000_000.0
            silence = STUCK_THRESHOLD_S + 42
            pane = _FakePane(state="working", last_out=now - silence)
            _recover(fake, "backend", "p", pane, now)
        finally:
            orch_mod._log_event = orig_log

        stuck_log = next((e for e in logged if e.get("event") == "stuck_pane_recover"), None)
        assert stuck_log is not None, "stuck_pane_recover event not logged"
        assert stuck_log["silent_for_s"] == int(silence), (
            f"expected {int(silence)}, got {stuck_log['silent_for_s']}"
        )


class _CapOrch(_FakeOrch):
    """_FakeOrch + the bits _give_up_stuck touches, so the STUCK_RECOVER_MAX
    cap path (#41) runs for real against the watchdog driver."""

    def __init__(self) -> None:
        super().__init__()
        self._pipeline_runs: dict = {}
        self.leadInjected = MagicMock()
        self.advance_calls: list[tuple] = []
        # _give_up_stuck now releases the auto-chain via this helper (bug-1 orch);
        # track fires so a give-up of the last tagged pane can be asserted.
        self._inject_auto_chain_handoff = MagicMock()

    def _project_panes(self, project: str | None):
        return self._panes_by_project.get(project or "", {})

    def _advance_pipeline(self, project, pl_key, run) -> None:
        self.advance_calls.append((project, pl_key, run))

    def _maybe_fire_auto_chain_handoff(self, project, was_auto_chain) -> None:
        Orchestrator._maybe_fire_auto_chain_handoff(self, project, was_auto_chain)  # type: ignore[arg-type]

    def _give_up_stuck(self, role, project, pane, now) -> None:
        Orchestrator._give_up_stuck(self, role, project, pane, now)  # type: ignore[arg-type]


def _drive_until(fake: _FakeOrch, pane, ticks: int, start: float = 1_000_000.0) -> float:
    """Run `_check` *ticks* times, stepping past the cooldown each tick and
    re-staling the pane so the watchdog keeps wanting to recover it."""
    now = start
    for _ in range(ticks):
        pane._last_output_ts = now - STUCK_THRESHOLD_S - 1
        _check(fake, now)
        now += STUCK_RECOVER_COOLDOWN_S + 1
    return now


class TestStuckRecoverCap:
    def test_attempts_increment_each_recover(self) -> None:
        fake = _FakeOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        for expected in (1, 2, 3):
            _recover(fake, "backend", "p", pane, 1_000_000.0 + expected)
            assert fake._pane_state["p::backend"].stuck_recover_attempts == expected

    def test_attempts_survive_real_close_pop(self) -> None:
        class _PopOnClose(_FakeOrch):
            def close(
                self, role, project=None, suppress_pipeline=False, suppress_auto_chain=False, **_kw
            ):
                self._pane_state.pop(f"{project or ''}::{role}", None)
                self._idle_state.pop(f"{project or ''}::{role}", None)
                self.close_calls.append((role, project or ""))
                return True, "ok"

        fake = _PopOnClose()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        _recover(fake, "backend", "p", pane, 1_000_000.0)
        ps = fake._pane_state.get("p::backend")
        assert ps is not None and ps.stuck_recover_attempts == 1, (
            "stuck_recover_attempts must survive close()->pop()->_do_respawn() "
            "or STUCK_RECOVER_MAX can never bite"
        )

    def test_cap_stops_recovery_loop(self) -> None:
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 4)
        # Exactly STUCK_RECOVER_MAX recoveries fire, then the watchdog gives up.
        assert len(fake.close_calls) == STUCK_RECOVER_MAX
        assert len(fake.spawn_calls) == STUCK_RECOVER_MAX
        assert fake._pane_state["p::backend"].stuck_recover_gave_up is True

    def test_give_up_is_one_shot(self) -> None:
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 1)  # reach + trigger give-up
        log_count_before = len(fake.spawn_calls)
        # Many more ticks must not recover again nor advance/warn repeatedly.
        _drive_until(fake, pane, ticks=10, start=5_000_000.0)
        assert len(fake.spawn_calls) == log_count_before
        assert len(fake.close_calls) == STUCK_RECOVER_MAX

    def test_cap_fails_and_advances_pipeline(self) -> None:
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        run = PipelineRun(
            run_id="r1", template_id="t", template_name="T", hops=[[{"role": "backend"}]]
        )
        run.hop_pending = {"backend"}
        fake._pipeline_runs["p::r1"] = run
        # Tie the pane to the pipeline run (set on the persisted PaneState).
        fake._ps("p::backend").pipeline_run_id = "r1"
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)
        assert "backend" in run.hop_failed
        assert "backend" not in run.hop_pending
        assert len(fake.advance_calls) == 1, "hop emptied → pipeline must advance once"
        # The surviving pane must be UNLINKED from the run so a later operator
        # close() can't re-enter the pipeline branch and spuriously advance again.
        assert fake._pane_state["p::backend"].pipeline_run_id is None

    def test_give_up_warns_lead(self) -> None:
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        lead = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane, LEAD.name: lead}
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)
        assert fake.notify_calls, "Lead must be warned when a pane is stuck-capped"
        project, notice, _from_role = fake.notify_calls[0]
        assert project == "p"
        assert "stuck-capped" in notice

    def test_give_up_last_auto_chain_pane_releases_handoff(self) -> None:
        # bug-1 orch: if the stuck-capped pane was the last auto-chain blocker,
        # the verify hop must be released (not deadlock waiting for its done).
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        lead = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane, LEAD.name: lead}
        fake._ps("p::backend").auto_chain = True
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)
        fake._inject_auto_chain_handoff.assert_called_once_with("p")

    def test_give_up_non_auto_chain_pane_no_handoff(self) -> None:
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        lead = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane, LEAD.name: lead}
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)
        fake._inject_auto_chain_handoff.assert_not_called()

    def test_give_up_snapshots_dirty_worktree(self, monkeypatch) -> None:
        """#573: a stuck-capped pane is left ALIVE but unattended from here on
        — its dirty worktree must be safety-net committed right here, not
        left to rot until an operator eventually closes/reassigns it (or it
        crashes first)."""
        from agent_takkub import worktree_manager as wm

        calls: list[tuple[str, str, str]] = []

        class _FakeMgr:
            def __init__(self, *_a, **_k):
                pass

            def real_dirty(self, _info):
                return True

            def snapshot_dirty_worktree(self, info, role, reason):
                calls.append((info.branch, role, reason))
                return True, None

        monkeypatch.setattr(wm, "WorktreeManager", _FakeMgr)

        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        fake._ps("p::backend").worktree = {
            "path": "/wt/backend-1",
            "branch": "wt/backend-1",
            "base_sha": "abc",
            "git_root": "/repo",
        }
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)
        assert calls == [("wt/backend-1", "backend", "stuck_recover_capped")]

    def test_give_up_skips_snapshot_when_no_worktree(self, monkeypatch) -> None:
        """A shared-cwd (non-isolated) pane has `PaneState.worktree is None` —
        must be a clean no-op, never a crash from `WorktreeInfo.from_dict`."""
        from agent_takkub import worktree_manager as wm

        monkeypatch.setattr(
            wm, "WorktreeManager", lambda *a, **k: (_ for _ in ()).throw(AssertionError("boom"))
        )
        fake = _CapOrch()
        pane = _FakePane(state="working", last_out=0.0)
        fake._panes_by_project["p"] = {"backend": pane}
        # ps.worktree left at its default (None).
        _drive_until(fake, pane, ticks=STUCK_RECOVER_MAX + 2)  # must not raise
        assert fake._pane_state["p::backend"].stuck_recover_gave_up is True


class TestResumeNudgeAndLog:
    """A: a resumed stuck-recovery must drive the pane to continue (a short
    nudge), not leave it idle at the ready prompt. Blank recovery still
    re-pastes the full task. C: the recover event logs content_static_s
    (the real trigger) alongside the (often-zero) raw silent_for_s."""

    def test_resumed_recovery_sends_continue_nudge(self) -> None:
        from agent_takkub.orchestrator import _STUCK_RESUME_NUDGE

        sent: list[tuple[str, str]] = []

        class _ResumeOrch(_FakeOrch):
            def spawn(self, role, cwd=None, project=None, **_kw):
                # Simulate a --resume respawn by setting the structured flag
                # _auto_recover_stuck reads to decide re-paste vs. nudge.
                self._ps(f"{project or ''}::{role}").last_spawn_resumed = True
                return super().spawn(role, cwd=cwd, project=project, **_kw)

            def _send_when_ready(self, role, task, project=None):
                sent.append((role, task))

        fake = _ResumeOrch()
        now = 1_000_000.0
        ps = fake._ps("p::backend")
        ps.last_assigned_task = "implement /foo"
        ps.session_uuid = "uuid-123"
        ps.session_uuid_cwd = "/x"
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        _recover(fake, "backend", "p", pane, now)

        assert sent == [("backend", _STUCK_RESUME_NUDGE)], (
            "resumed recovery must send the short continue-nudge so the pane "
            "keeps working, not sit idle"
        )

    def test_blank_recovery_repastes_full_task(self) -> None:
        sent: list[tuple[str, str]] = []

        class _BlankOrch(_FakeOrch):
            # spawn leaves last_spawn_resumed at its PaneState default (False).
            def _send_when_ready(self, role, task, project=None):
                sent.append((role, task))

        fake = _BlankOrch()
        now = 1_000_000.0
        fake._ps("p::backend").last_assigned_task = "implement /foo"
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        _recover(fake, "backend", "p", pane, now)

        assert sent == [("backend", "implement /foo")], (
            "blank (non-resumed) recovery must re-paste the original task verbatim"
        )

    def test_content_static_s_logged_alongside_silent_for_s(self) -> None:
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake = _FakeOrch()
            now = 1_000_000.0
            ps = fake._ps("p::backend")
            ps.last_content_change_ts = now - 123.0
            pane = _FakePane(state="working", last_out=now - 5)
            _recover(fake, "backend", "p", pane, now)
        finally:
            orch_mod._log_event = orig

        rec = next((e for e in logged if e["event"] == "stuck_pane_recover"), None)
        assert rec is not None, "stuck_pane_recover event not logged"
        assert rec["content_static_s"] == 123, "content_static_s = real trigger duration"
        assert rec["silent_for_s"] == 5, "raw-byte silence still reported for context"


class TestTtyBlockStuckDefer:
    """Issue #54: stuck-recover must be deferred when the pane is blocked on an
    interactive TTY prompt — close→respawn won't fix a subprocess prompt."""

    def test_tty_blocked_pane_defers_stuck_recover(self) -> None:
        """(c) A pane blocked on y/N must NOT be close→respawned by stuck-recover."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        pane.session.is_blocked_on_tty_prompt.return_value = "Ok to proceed? (y)"
        fake._panes_by_project["p"] = {"backend": pane}
        # Seed the content-change ts so the threshold check fires.
        fake._ps("p::backend").last_content_change_ts = now - STUCK_THRESHOLD_S - 1
        _check(fake, now)
        assert fake.close_calls == [], "TTY-blocked pane must NOT be closed/respawned"
        assert fake.spawn_calls == []

    def test_tty_blocked_pane_surfaces_notice_immediately_in_stuck_context(self) -> None:
        """(c) In the stuck-watchdog path we're already past STUCK_THRESHOLD_S (10 min),
        so the notice fires on first detection without waiting TTY_BLOCK_SURFACE_AFTER_S."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        pane.session.is_blocked_on_tty_prompt.return_value = "[y/N]"
        fake._panes_by_project["p"] = {"backend": pane}
        fake._ps("p::backend").last_content_change_ts = now - STUCK_THRESHOLD_S - 1

        _check(fake, now)
        assert len(fake.tty_surface_calls) == 1
        assert fake.tty_surface_calls[0][0] == "backend"
        assert "[y/N]" in fake.tty_surface_calls[0][2]
        # Still no recovery fired.
        assert fake.close_calls == []

    def test_tty_surface_notice_respects_cooldown(self) -> None:
        """(c) Surface notice must not spam — respects TTY_BLOCK_SURFACE_COOLDOWN_S."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        pane.session.is_blocked_on_tty_prompt.return_value = "Enter passphrase:"
        fake._panes_by_project["p"] = {"backend": pane}
        fake._ps("p::backend").last_content_change_ts = now - STUCK_THRESHOLD_S - 1

        # First surface fires immediately (stuck path, no TTY_BLOCK_SURFACE_AFTER_S wait).
        _check(fake, now)
        assert len(fake.tty_surface_calls) == 1

        # Inside cooldown — no re-surface.
        now2 = now + TTY_BLOCK_SURFACE_COOLDOWN_S - 1
        pane._last_output_ts = now2 - STUCK_THRESHOLD_S - 1
        fake._ps("p::backend").last_content_change_ts = now2 - STUCK_THRESHOLD_S - 1
        _check(fake, now2)
        assert len(fake.tty_surface_calls) == 1

        # After cooldown — surface again.
        now3 = now + TTY_BLOCK_SURFACE_COOLDOWN_S + 1
        pane._last_output_ts = now3 - STUCK_THRESHOLD_S - 1
        fake._ps("p::backend").last_content_change_ts = now3 - STUCK_THRESHOLD_S - 1
        _check(fake, now3)
        assert len(fake.tty_surface_calls) == 2

    def test_non_blocked_pane_still_recovers(self) -> None:
        """(d) Regression: a pane with content-static > threshold and no TTY block
        must still trigger the normal stuck-recover path."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
        # Explicit None — not TTY-blocked
        pane.session.is_blocked_on_tty_prompt.return_value = None
        fake._panes_by_project["agent-takkub"] = {"backend": pane}
        fake._ps("agent-takkub::backend").last_content_change_ts = now - STUCK_THRESHOLD_S - 1
        _check(fake, now)
        assert len(fake.close_calls) == 1, "non-blocked stuck pane must still be recovered"
        assert fake.spawn_calls[0][0] == "backend"

    def test_tty_block_classification_is_logged_every_tick(self) -> None:
        """#534: the cooldown-gated surface-to-lead notice used to be the only
        signal in events.log for this branch, so a long-running incident (like
        the 2026-xx-xx stuck Gemini frontend pane) left no trail of whether the
        watchdog kept re-classifying the pane as tty-blocked the whole time.
        Every classification must now log, independent of the surface cooldown."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake = _FakeOrch()
            now = 1_000_000.0
            pane = _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1)
            pane.session.is_blocked_on_tty_prompt.return_value = "Ok to proceed? (y)"
            fake._panes_by_project["p"] = {"frontend": pane}
            fake._ps("p::frontend").last_content_change_ts = now - STUCK_THRESHOLD_S - 1

            _check(fake, now)
            # Still within the surface cooldown — but classification is logged again.
            now2 = now + 1
            pane._last_output_ts = now2 - STUCK_THRESHOLD_S - 1
            fake._ps("p::frontend").last_content_change_ts = now2 - STUCK_THRESHOLD_S - 1
            _check(fake, now2)
        finally:
            orch_mod._log_event = orig

        classified = [e for e in logged if e["event"] == "stuck_watchdog_tty_block_classified"]
        assert len(classified) == 2, "must log on every classification, not just every surface"
        assert classified[0]["role"] == "frontend"
        assert classified[0]["project"] == "p"
        assert classified[0]["kind"] == "tty"
        assert "Ok to proceed" in classified[0]["reason"]
        # Only one surface-to-lead notice fired (cooldown intact, behaviour unchanged).
        assert len(fake.tty_surface_calls) == 1


# ─────────────────────────────────────────────────────────────
# Issue #104: Windows Open-With dialog transcript tripwire
# ─────────────────────────────────────────────────────────────


class TestShellOpenDialogTripwire:
    """Issue #199: a plain substring match on the marker text used to be
    sufficient to notify Lead — which meant the tripwire matched its OWN
    notify message (an f-string quoting that exact text) whenever a pane
    edited or `Read` the source line that builds it. Every "true positive"
    test here now requires BOTH silence (>= _SHELL_DIALOG_IDLE_GATE_S, a
    real dialog freezes the process — an actively-working pane can't be
    blocked on one) AND a mocked corroborating OpenWith/AppPicker process,
    matching the real fix's two independent gates."""

    def _pane_with_transcript(self, tmp_path, text: str, **kw):
        pane = _FakePane(**kw)
        p = tmp_path / "transcript.log"
        p.write_text(text, encoding="utf-8")
        pane._transcript_path = str(p)
        return pane

    @pytest.fixture(autouse=True)
    def _corroborated_windows_dialog(self, monkeypatch: pytest.MonkeyPatch):
        """Default stand-in for a real corroborating OS signal: pretend
        we're on Windows with an OpenWith.exe process actually running.
        Individual tests override this to prove the negative paths."""
        monkeypatch.setattr("agent_takkub.orchestrator.sys.platform", "win32")
        monkeypatch.setattr(
            "agent_takkub.orchestrator._open_with_dialog_process_present", lambda: True
        )

    def _silent_for(self, now: float) -> float:
        """`_last_output_ts` far enough in the past to clear the #199 idle gate."""
        from agent_takkub.orchestrator import _SHELL_DIALOG_IDLE_GATE_S

        return now - _SHELL_DIALOG_IDLE_GATE_S - 1

    def test_marker_present_notifies_lead_once(self, tmp_path) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "some output\nHow do you want to open this file?\nmore output",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert len(fake.notify_calls) == 1
        project, notice, from_role = fake.notify_calls[0]
        assert project == "p"
        assert from_role == "backend"
        assert "How do you want to open this file?" in notice
        assert "#104" in notice

    def test_marker_dedupes_across_ticks(self, tmp_path) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "How do you want to open this file?",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)
        _check(fake, now + 5)
        _check(fake, now + 10)

        assert len(fake.notify_calls) == 1, "must nudge Lead once per pane, not every tick"

    def test_no_marker_no_notification(self, tmp_path) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "normal claude output\nno dialogs here",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == []

    def test_missing_transcript_path_is_noop(self) -> None:
        """No `_transcript_path` attribute at all (e.g. bootstrap) — must not
        raise or notify, just skip (mirrors `_scan_done_evidence` degrade)."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = _FakePane(state="working", last_out=self._silent_for(now))
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == []

    def test_active_progress_suppresses_notification(self, tmp_path) -> None:
        """Issue #199 point 4 (the exact false-positive incident): the
        marker text is present, but the pane has recent output — a real
        modal dialog would have frozen it, so this must NOT notify."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "How do you want to open this file?",
            last_out=now - 1,  # progressing normally, nowhere near the idle gate
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == [], (
            "an actively-progressing pane can't be blocked on a modal dialog"
        )

    def test_no_corroborating_process_suppresses_notification(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Issue #199 point 1: text match alone is not enough — without a
        real OpenWith/AppPicker process running, don't notify (this is
        exactly what happened in the field: 0 matching processes)."""
        monkeypatch.setattr(
            "agent_takkub.orchestrator._open_with_dialog_process_present", lambda: False
        )
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "How do you want to open this file?",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == []

    def test_self_reference_line_suppresses_notification(self, tmp_path) -> None:
        """Issue #199 point 2: the exact incident — a matching line that
        reads like the cockpit's own notify-message source (quoted f-string)
        must be treated as self-reference, not a live dialog."""
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "f\"[cockpit] backend pane อาจติด Windows 'How do you want to open this file?' \"",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == []

    def test_non_windows_never_notifies(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        """This dialog type is Windows-only; on any other platform the
        tripwire must never notify, corroboration process or not."""
        monkeypatch.setattr("agent_takkub.orchestrator.sys.platform", "darwin")
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path,
            "How do you want to open this file?",
            last_out=self._silent_for(now),
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert fake.notify_calls == []


class TestShellOpenDialogScanThrottle:
    """Issue #194: the transcript-tail read that backs the tripwire above
    used to run on EVERY 5s watchdog tick for EVERY working pane, blocking
    the Qt main thread for up to 2.5s when the file open() got caught by AV
    scanning. These pin down the fix: throttled re-scan cadence, and the
    scan result marshalled back to the caller via QTimer.singleShot rather
    than notifying inline (proving the read itself is off the calling path)."""

    def _pane_with_transcript(self, tmp_path, text: str, **kw):
        pane = _FakePane(**kw)
        p = tmp_path / "transcript.log"
        p.write_text(text, encoding="utf-8")
        pane._transcript_path = str(p)
        return pane

    def _silent_for(self, now: float) -> float:
        """`_last_output_ts` far enough in the past to clear the #199 idle
        gate — these tests exercise the throttle/threading logic, which
        only runs once the idle gate has already let the call through."""
        from agent_takkub.orchestrator import _SHELL_DIALOG_IDLE_GATE_S

        return now - _SHELL_DIALOG_IDLE_GATE_S - 1

    def test_no_rescan_within_throttle_interval(self, tmp_path, monkeypatch) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path, "normal output, no dialog", last_out=self._silent_for(now)
        )
        fake._panes_by_project["p"] = {"backend": pane}

        calls: list[str] = []
        monkeypatch.setattr(
            "agent_takkub.orchestrator._read_tail_bytes",
            lambda path, max_bytes: calls.append(str(path)) or b"normal output, no dialog",
        )

        _check(fake, now)
        _check(fake, now + 5)
        _check(fake, now + 10)

        assert len(calls) == 1, "must not re-open the transcript file every 5s tick"

    def test_rescans_after_throttle_interval_elapses(self, tmp_path, monkeypatch) -> None:
        from agent_takkub.orchestrator import _SHELL_DIALOG_SCAN_INTERVAL_S

        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path, "normal output, no dialog", last_out=self._silent_for(now)
        )
        fake._panes_by_project["p"] = {"backend": pane}

        calls: list[str] = []
        monkeypatch.setattr(
            "agent_takkub.orchestrator._read_tail_bytes",
            lambda path, max_bytes: calls.append(str(path)) or b"normal output, no dialog",
        )

        _check(fake, now)
        _check(fake, now + _SHELL_DIALOG_SCAN_INTERVAL_S + 1)

        assert len(calls) == 2, "must resume scanning once the throttle window has elapsed"

    def test_notify_dispatched_via_qtimer_not_inline(
        self, tmp_path, monkeypatch, _patch_qtimer
    ) -> None:
        """The scan runs on a background thread (a real thread in prod); the
        Lead notify must be marshalled back to the caller via
        QTimer.singleShot(0, ...) rather than called directly off-thread."""
        monkeypatch.setattr("agent_takkub.orchestrator.sys.platform", "win32")
        monkeypatch.setattr(
            "agent_takkub.orchestrator._open_with_dialog_process_present", lambda: True
        )
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path, "How do you want to open this file?", last_out=self._silent_for(now)
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        assert len(fake.notify_calls) == 1
        assert any(ms == 0 for ms, _fn in _patch_qtimer)

    def test_in_flight_flag_cleared_after_scan_completes(self, tmp_path) -> None:
        fake = _FakeOrch()
        now = 1_000_000.0
        pane = self._pane_with_transcript(
            tmp_path, "normal output, no dialog", last_out=self._silent_for(now)
        )
        fake._panes_by_project["p"] = {"backend": pane}

        _check(fake, now)

        ps = fake._pane_state["p::backend"]
        assert ps.dialog_scan_in_flight is False
        assert ps.last_dialog_scan_ts == now


class TestLiveChildrenDefer:
    """#288: a content-static pane with real work still running under it must
    not be killed. Field case (2026-08-17): a QA pane wrote a Playwright script
    and ran `node <script>.js`, which prints nothing for minutes — the watchdog
    read the frozen screen as a wedge and respawned it `resumed: false`, so the
    pane restarted the task from step 1 and re-clicked buttons it had already
    clicked in a real system. The same event that recorded the kill also
    recorded `close_kills_live_children count=8`: the proof was collected on
    the way out, one step too late to change the decision."""

    def _stuck_pane_orch(self, children: list[str]) -> tuple[_FakeOrch, float]:
        fake = _FakeOrch()
        fake.live_children = children
        now = 1_000_000.0
        fake._panes_by_project["agent-takkub"] = {
            "qa": _FakePane(state="working", last_out=now - STUCK_THRESHOLD_S - 1, cwd="C:/foo")
        }
        return fake, now

    def test_live_children_block_the_recover(self) -> None:
        fake, now = self._stuck_pane_orch(["node.exe", "chrome-headless-shell.exe"])
        _check(fake, now)
        assert fake.close_calls == []
        assert fake.spawn_calls == []

    def test_defer_is_logged_but_lead_is_not_notified(self) -> None:
        """#599: a live child process deferring recovery is the expected/
        healthy case (e.g. qa/e2e running in the background), not a
        problem — the notice used to page Lead every deferral episode,
        which was pure noise for exactly the case this defer exists to
        handle. Now audit-only: the episode is still logged, but Lead is
        left alone."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake, now = self._stuck_pane_orch(["node.exe"])
            _check(fake, now)
        finally:
            orch_mod._log_event = orig

        assert fake.notify_calls == []
        defer_events = [e for e in logged if e["event"] == "stuck_recover_deferred_live_children"]
        assert len(defer_events) == 1
        assert defer_events[0]["role"] == "qa"
        assert "node.exe" in defer_events[0]["children"]

    def test_notice_is_not_repeated_every_tick(self) -> None:
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake, now = self._stuck_pane_orch(["node.exe"])
            for offset in range(0, 60, 5):
                _check(fake, now + offset)
        finally:
            orch_mod._log_event = orig

        defer_events = [e for e in logged if e["event"] == "stuck_recover_deferred_live_children"]
        assert len(defer_events) == 1
        assert fake.notify_calls == []
        assert fake.close_calls == []

    def test_children_exiting_lets_the_pane_be_recovered_again(self) -> None:
        fake, now = self._stuck_pane_orch(["node.exe"])
        _check(fake, now)
        assert fake.close_calls == []
        # Script finished; the screen is still static, and now nothing is left
        # running — this is the genuine wedge the watchdog exists for.
        fake.live_children = []
        _check(fake, now + STUCK_THRESHOLD_S + 1)
        assert fake.close_calls == [("qa", "agent-takkub")]

    def test_grace_expires_so_a_hung_child_cannot_pin_the_pane_forever(self) -> None:
        fake, now = self._stuck_pane_orch(["node.exe"])
        _check(fake, now)
        assert fake.close_calls == []
        # The child is still there much later — it is hung too. Protecting the
        # pane indefinitely would strand the slot, so the grace window ends.
        _check(fake, now + STUCK_LIVE_CHILD_GRACE_S + 1)
        assert fake.close_calls == [("qa", "agent-takkub")]

    def test_scaffolding_only_children_do_not_defer(self) -> None:
        # _live_non_scaffolding_children already subtracts the provider's own
        # launcher processes (#272/#286), so an empty list here is exactly the
        # "nothing but scaffolding is running" case — still a real wedge.
        fake, now = self._stuck_pane_orch([])
        _check(fake, now)
        assert fake.close_calls == [("qa", "agent-takkub")]

    def test_grace_reset_to_zero_is_logged(self) -> None:
        """#534: no events.log survived a stuck-frontend-pane field incident to
        say whether this branch (grace timer reset because live children went
        away) ever ran. Pin down that the reset now leaves a trail."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake, now = self._stuck_pane_orch(["node.exe"])
            _check(fake, now)  # deferred: grace timer starts running (non-zero)
            fake.live_children = []
            _check(fake, now + STUCK_THRESHOLD_S + 1)  # children gone: timer resets to 0
        finally:
            orch_mod._log_event = orig

        resets = [e for e in logged if e["event"] == "stuck_recover_defer_grace_reset"]
        assert len(resets) == 1
        assert resets[0]["role"] == "qa"
        assert resets[0]["project"] == "agent-takkub"
        assert resets[0]["reason"] == "no_live_children"

    def test_grace_never_running_is_not_logged_as_a_reset(self) -> None:
        """Scaffolding-only children never set the timer running in the first
        place, so there is no real "reset" transition to report."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            fake, now = self._stuck_pane_orch([])
            _check(fake, now)
        finally:
            orch_mod._log_event = orig

        resets = [e for e in logged if e["event"] == "stuck_recover_defer_grace_reset"]
        assert resets == []


class TestClassifyStuckReasonIdleNoProgress:
    """#570: RECOVERY_REASONS gained `idle_no_progress`, distinct from the
    default `content_static` — pins down the priority order."""

    def test_idle_no_progress_wins_over_default(self) -> None:
        assert (
            classify_stuck_reason(idle_rounds=0, live_child_defer_since=0.0, idle_no_progress=True)
            == "idle_no_progress"
        )

    def test_defaults_to_content_static_when_flag_not_set(self) -> None:
        assert classify_stuck_reason(idle_rounds=0, live_child_defer_since=0.0) == "content_static"

    def test_idle_rounds_still_wins_over_idle_no_progress(self) -> None:
        assert (
            classify_stuck_reason(idle_rounds=1, live_child_defer_since=0.0, idle_no_progress=True)
            == "idle_no_response"
        )

    def test_live_child_defer_still_wins_over_idle_no_progress(self) -> None:
        assert (
            classify_stuck_reason(idle_rounds=0, live_child_defer_since=5.0, idle_no_progress=True)
            == "child_alive_grace_expired"
        )


class TestIdleNoProgressWatchdog:
    """#570: a pane whose screen keeps "changing" (a rotating status word /
    marquee — `content_liveness_text` can normalize a spinner GLYPH but not
    a genuinely different status word each cycle) must still be caught once
    no real progress signal (`_real_progress_ts`: a Lead dispatch, a
    `takkub progress()` call, or a sighted provider tool-call marker — NOT
    the content-hash clock, which is exactly what a rotating word games)
    has landed for a long time. `_FakePane.session` is a bare MagicMock, so
    `display_lines()` always raises and the content-hash clock never
    self-updates past its first observation — tests simulate "content still
    changing" the same way every other test in this module simulates
    "content static": by setting `last_content_change_ts` directly."""

    def _pane_with_progress(self, now: float, *, last_send_ts: float, content_fresh: bool = True):
        fake = _FakeOrch()
        pane = _FakePane(state="working", last_out=now - 5)
        fake._panes_by_project["p"] = {"backend": pane}
        ps = fake._ps("p::backend")
        # "content still changing" (rotating marquee) — never reads as
        # content-static, so content_stale stays False and only the
        # idle-no-progress signal below can trigger anything.
        ps.last_content_change_ts = now if content_fresh else (now - STUCK_THRESHOLD_S - 1)
        ps.last_send_ts = last_send_ts
        return fake, pane, ps

    def test_no_notice_when_real_progress_is_recent(self) -> None:
        now = 1_000_000.0
        fake, _pane, _ps = self._pane_with_progress(now, last_send_ts=now - 5)
        _check(fake, now)
        assert fake.notify_calls == []
        assert fake.close_calls == []

    def test_notice_fires_once_past_notice_threshold(self) -> None:
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            now = 1_000_000.0
            fake, _pane, _ps = self._pane_with_progress(
                now, last_send_ts=now - IDLE_NO_PROGRESS_NOTICE_S - 1
            )
            _check(fake, now)
        finally:
            orch_mod._log_event = orig

        notice_events = [e for e in logged if e["event"] == "pane_idle_no_progress"]
        assert len(notice_events) == 1
        assert notice_events[0]["role"] == "backend"
        assert notice_events[0]["project"] == "p"
        idle_notices = [c for c in fake.notify_calls if c[2] == "backend"]
        assert len(idle_notices) == 1
        assert f"{int(IDLE_NO_PROGRESS_MIN)}" in idle_notices[0][1]
        # Content is still "changing" and escalate threshold isn't hit yet —
        # a notice, not a recovery.
        assert fake.close_calls == []

    def test_notice_is_not_repeated_while_still_stale(self) -> None:
        now = 1_000_000.0
        fake, pane, ps = self._pane_with_progress(
            now, last_send_ts=now - IDLE_NO_PROGRESS_NOTICE_S - 1
        )
        _check(fake, now)
        assert len(fake.notify_calls) == 1

        now2 = now + 30
        pane._last_output_ts = now2 - 5
        ps.last_content_change_ts = now2  # marquee still "moving"
        _check(fake, now2)
        assert len(fake.notify_calls) == 1, "one-shot latch must suppress the repeat"

    def test_notice_fires_again_after_progress_resumes_then_stales_again(self) -> None:
        now = 1_000_000.0
        fake, pane, ps = self._pane_with_progress(
            now, last_send_ts=now - IDLE_NO_PROGRESS_NOTICE_S - 1
        )
        _check(fake, now)
        assert len(fake.notify_calls) == 1

        # Real progress lands (e.g. a takkub progress() call) — latch clears.
        now2 = now + 60
        pane._last_output_ts = now2 - 5
        ps.last_content_change_ts = now2
        ps.last_send_ts = now2
        _check(fake, now2)
        assert len(fake.notify_calls) == 1, "must not notice again while progress is fresh"
        assert ps.idle_no_progress_notified is False

        # ... and goes stale again for a fresh episode.
        now3 = now2 + IDLE_NO_PROGRESS_NOTICE_S + 1
        pane._last_output_ts = now3 - 5
        ps.last_content_change_ts = now3
        _check(fake, now3)
        assert len(fake.notify_calls) == 2, "a new stale episode must notice again"

    def test_escalates_to_recovery_after_2x_threshold_despite_changing_content(self) -> None:
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            now = 1_000_000.0
            fake, _pane, _ps = self._pane_with_progress(
                now, last_send_ts=now - IDLE_NO_PROGRESS_ESCALATE_S - 1
            )
            _check(fake, now)
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [("backend", "p")]
        assert fake.spawn_calls == [("backend", "/x", "p")]
        recover_events = [e for e in logged if e["event"] == "stuck_pane_recover"]
        assert len(recover_events) == 1
        assert recover_events[0]["reason"] == "idle_no_progress", (
            "recovery reason must distinguish this from a genuinely content-static pane"
        )

    def test_tool_marker_sighting_counts_as_progress(self) -> None:
        """A provider tool-call marker actually observed this tick is real
        evidence, same as a Lead dispatch — must reset the no-progress clock."""
        now = 1_000_000.0
        fake, pane, ps = self._pane_with_progress(
            now, last_send_ts=now - IDLE_NO_PROGRESS_NOTICE_S - 1
        )
        pane.session.tool_running_marker.return_value = "Running command..."
        _check(fake, now)
        assert fake.notify_calls == [], "a sighted tool-call marker must count as real progress"
        assert ps.last_tool_marker_seen_ts == now

    def test_persistent_tool_marker_must_not_reprime_the_idle_clock(self) -> None:
        """#627: the tool-marker stamp is EDGE-triggered. A provider that keeps
        a tool-call banner re-rendered every tick (same "Running command..."
        line, respawned each frame) must NOT be treated as fresh activity each
        tick — that is exactly the #570 marquee failure this signal exists to
        resist. It stamps once at the no-marker → marker transition, then the
        idle clock runs against that single stamp, so an eternally re-rendered
        banner cannot cover an actually-idle pane."""
        now0 = 1_000_000.0
        fake, pane, ps = self._pane_with_progress(now0, last_send_ts=0.0)
        pane.session.tool_running_marker.return_value = "Running command..."
        _check(fake, now0)
        assert ps.last_tool_marker_seen_ts == now0, "transition must stamp once"
        assert fake.notify_calls == []

        # Marker STILL up next tick — the stamp must NOT advance.
        now1 = now0 + 10
        pane._last_output_ts = now1 - 5
        ps.last_content_change_ts = now1
        _check(fake, now1)
        assert ps.last_tool_marker_seen_ts == now0, "persistent banner must not re-stamp"
        assert fake.notify_calls == [], "10s is far inside the notice window"

        # Far past the notice threshold with the banner STILL up → the notice
        # must fire: the persistent banner earned no freshness, the clock ran
        # from the single transition stamp.
        now2 = now0 + IDLE_NO_PROGRESS_NOTICE_S + 5
        pane._last_output_ts = now2 - 5
        ps.last_content_change_ts = now2
        _check(fake, now2)
        idle_notices = [c for c in fake.notify_calls if c[2] == "backend"]
        assert len(idle_notices) == 1, "an eternally re-rendered marker is not progress"
        assert fake.close_calls == [], "notice only — still inside the escalate threshold"

    def test_tool_marker_drop_then_resight_stamps_a_fresh_edge(self) -> None:
        """#627: when the banner clears, a NEW sighting is a NEW edge and must
        re-stamp — this is what thickens the clock for a genuinely long
        multi-step tool sequence where each new call re-renders the banner."""
        now = 1_000_000.0
        fake, pane, ps = self._pane_with_progress(now, last_send_ts=0.0)
        values = iter(["Running command...", "", "Running command..."])
        pane.session.tool_running_marker.side_effect = lambda _provider: next(values)
        _check(fake, now)  # sight → stamp
        assert ps.last_tool_marker_seen_ts == now

        now1 = now + 60
        pane._last_output_ts = now1 - 5
        ps.last_content_change_ts = now1
        _check(fake, now1)  # cleared → no stamp change
        assert ps.last_tool_marker_seen_ts == now

        now2 = now1 + 60
        pane._last_output_ts = now2 - 5
        ps.last_content_change_ts = now2
        _check(fake, now2)  # re-sight → fresh edge → re-stamp
        assert ps.last_tool_marker_seen_ts == now2
        assert fake.notify_calls == []


class TestStreamTokenCounterProgress:
    """#655 (field case 2026-09-17): the watchdog killed two panes mid-turn at
    exactly IDLE_NO_PROGRESS_ESCALATE_S while their own kill-event snapshots
    showed "✶ Philosophising… (40m 0s · ↓ 109.5k tokens · thinking …)" — a
    long extended-thinking turn streams tokens the whole time but produces no
    tool marker, no file write and no child process, so `_real_progress_ts`
    read it as zero progress. The fix: a CHANGING on-screen token counter
    (`_STREAM_TOKENS_RE` signature over `display_lines()`) is real streaming
    and stamps `last_stream_tokens_ts`; a FROZEN counter (the #570 marquee
    shape) stamps nothing and still escalates."""

    def _pane(self, now: float):
        fake = _FakeOrch()
        pane = _FakePane(state="working", last_out=now - 5)
        fake._panes_by_project["p"] = {"backend": pane}
        ps = fake._ps("p::backend")
        ps.last_content_change_ts = now
        ps.last_send_ts = now
        return fake, pane, ps

    def test_climbing_token_counter_blocks_idle_no_progress_kill(self) -> None:
        t0 = 1_000_000.0
        fake, pane, ps = self._pane(t0)
        step = IDLE_NO_PROGRESS_NOTICE_S / 2
        for i in range(8):  # last tick lands well past IDLE_NO_PROGRESS_ESCALATE_S
            now = t0 + (i + 1) * step
            pane._last_output_ts = now - 1
            # Counter climbs every tick — tokens are genuinely streaming.
            pane.session.display_lines.return_value = [
                f"✶ Philosophising… (40m 0s · ↓ {10.0 + i:.1f}k tokens · esc to interrupt)",
            ]
            # Simulate "content still changing" the same way the #570 tests
            # do (the spinner line itself is phrase-filtered out of the hash).
            ps.last_content_change_ts = now
            _check(fake, now)
        assert ps.last_stream_tokens_ts > 0.0, "changing counter must stamp the clock"
        assert fake.close_calls == [], "a thinking pane streaming tokens is not stuck"
        assert fake.notify_calls == [], "no idle-no-progress notice either"

    def test_frozen_token_counter_does_not_block_escalation(self) -> None:
        """#570 regression guard: a marquee whose counter never moves gains
        nothing from this signal — the escalate kill still lands."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            t0 = 1_000_000.0
            fake, pane, ps = self._pane(t0)
            step = IDLE_NO_PROGRESS_NOTICE_S / 2
            closed_at = None
            for i in range(8):
                now = t0 + (i + 1) * step
                pane._last_output_ts = now - 1
                pane.session.display_lines.return_value = [
                    "✶ Working… (5m · ↓ 10.0k tokens · esc to interrupt)",
                ]
                ps.last_content_change_ts = now  # marquee keeps content "fresh"
                _check(fake, now)
                if fake.close_calls:
                    closed_at = now
                    break
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [("backend", "p")]
        assert closed_at is not None
        assert (closed_at - t0) >= IDLE_NO_PROGRESS_ESCALATE_S
        recover_events = [e for e in logged if e["event"] == "stuck_pane_recover"]
        assert len(recover_events) == 1
        assert recover_events[0]["reason"] == "idle_no_progress"

    def test_real_progress_ts_includes_stream_tokens_ts(self) -> None:
        ps = PaneState()
        ps.last_send_ts = 10.0
        ps.last_tool_marker_seen_ts = 20.0
        ps.last_stream_tokens_ts = 30.0
        got = Orchestrator._real_progress_ts(  # type: ignore[arg-type]
            _FakeOrch(), "backend", "p", _FakePane(), ps, 40.0
        )
        assert got == 30.0

    def test_escalate_kill_deferred_by_cwd_file_activity(self, tmp_path) -> None:
        """#655 second layer: `_idle_no_progress_real_activity` (#599) used to
        gate only the 20-minute NOTICE — the 40-minute KILL skipped it. A pane
        whose only evidence is fresh file writes under its own cwd must now be
        deferred at kill time too, not just spared the notice."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            t0 = 1_000_000.0
            fake, pane, ps = self._pane(t0)
            pane._session_cwd = str(tmp_path)
            (tmp_path / "work.txt").write_text("x", encoding="utf-8")
            ps.last_send_ts = t0 - IDLE_NO_PROGRESS_ESCALATE_S - 1
            _check(fake, t0)
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [], "fresh cwd file writes must defer the kill"
        deferred = [e for e in logged if e["event"] == "stuck_recover_deferred_real_activity"]
        assert len(deferred) == 1
        assert deferred[0]["reason"] == "cwd file activity"

    def test_escalate_kill_suppressed_when_silent_for_s_is_zero(self) -> None:
        """#731: fresh PTY output arriving in current tick (silent_for_s == 0)
        proves the pane is actively working and must never be killed at the
        40-minute mark."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            t0 = 1_000_000.0
            fake, pane, ps = self._pane(t0)
            pane._last_output_ts = t0  # silent_for_s == 0
            ps.last_send_ts = t0 - IDLE_NO_PROGRESS_ESCALATE_S - 1
            _check(fake, t0)
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [], "fresh terminal output must suppress the kill"
        deferred = [e for e in logged if e["event"] == "stuck_recover_deferred_real_activity"]
        assert len(deferred) == 1
        assert deferred[0]["reason"] == "recent output (silent_for_s=0)"

    def test_escalate_kill_suppressed_when_busy_marker_shown(self) -> None:
        """#731: active provider busy marker proves the pane is working."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            t0 = 1_000_000.0
            fake, pane, ps = self._pane(t0)
            pane.session.shows_busy_marker.return_value = True
            ps.last_send_ts = t0 - IDLE_NO_PROGRESS_ESCALATE_S - 1
            _check(fake, t0)
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [], "provider busy marker must suppress the kill"
        deferred = [e for e in logged if e["event"] == "stuck_recover_deferred_real_activity"]
        assert len(deferred) == 1
        assert "busy marker" in deferred[0]["reason"]

    def test_escalate_kill_suppressed_for_deep_scope_task(self) -> None:
        """#731: a deep-scope task exceeding 40 minutes must escalate to Lead
        rather than killing the pane and dropping deep context."""
        import agent_takkub.orchestrator as orch_mod

        logged: list[dict] = []
        orig = orch_mod._log_event
        orch_mod._log_event = lambda event, **kw: logged.append({"event": event, **kw})
        try:
            t0 = 1_000_000.0
            fake, _pane, ps = self._pane(t0)
            ps.last_assigned_scope = "deep"
            ps.last_send_ts = t0 - IDLE_NO_PROGRESS_ESCALATE_S - 1
            _check(fake, t0)
        finally:
            orch_mod._log_event = orig

        assert fake.close_calls == [], "deep-scope task must not be auto-killed"
        deferred = [e for e in logged if e["event"] == "stuck_recover_deferred_deep_scope"]
        assert len(deferred) == 1
        deep_notices = [c for c in fake.notify_calls if c[2] == "backend" and "deep" in c[1]]
        assert len(deep_notices) == 1


class TestDeepScopeContentStatic968:
    """#968 (saas_admin_amb prod deploy, 2026-11-02): a deep-scope devops pane
    waited on its own background idle-gate poll, silent at the prompt, and
    sent `takkub progress` every so often. Each progress reset the
    no-progress clock, which switched the #731 deep gate OFF — so once the
    live-children grace expired the content-static path killed the pane and
    its poll mid-wait. A deep pane is never auto-killed, whichever path
    fires; Lead is told at most every DEEP_DEFER_NOTICE_S."""

    def test_content_static_deep_pane_with_recent_progress_is_not_killed(self) -> None:
        from agent_takkub.orchestrator import DEEP_DEFER_NOTICE_S

        t0 = 1_000_000.0
        fake = _FakeOrch()
        pane = _FakePane(state="working", last_out=t0 - STUCK_THRESHOLD_S - 60)
        fake._panes_by_project["p"] = {"devops": pane}
        ps = fake._ps("p::devops")
        ps.last_assigned_scope = "deep"
        ps.last_content_change_ts = t0 - STUCK_THRESHOLD_S - 60  # screen static
        ps.last_send_ts = t0 - 60  # fresh `takkub progress` → no-progress clock reset

        _check(fake, t0)
        _check(fake, t0 + 600)  # still quiet 10 min later: no second notice yet

        assert fake.close_calls == [], "deep pane must not be auto-killed on content_static"
        deep = [c for c in fake.notify_calls if c[2] == "devops" and "deep" in c[1]]
        assert len(deep) == 1
        assert "จอนิ่ง" in deep[0][1]

        _check(fake, t0 + DEEP_DEFER_NOTICE_S + 1)
        deep = [c for c in fake.notify_calls if c[2] == "devops" and "deep" in c[1]]
        assert len(deep) == 2 and fake.close_calls == []

    def test_content_static_normal_scope_still_recovers(self) -> None:
        t0 = 1_000_000.0
        fake = _FakeOrch()
        pane = _FakePane(state="working", last_out=t0 - STUCK_THRESHOLD_S - 60)
        fake._panes_by_project["p"] = {"backend": pane}
        ps = fake._ps("p::backend")
        ps.last_assigned_scope = "normal"
        ps.last_content_change_ts = t0 - STUCK_THRESHOLD_S - 60
        ps.last_send_ts = t0 - 60

        _check(fake, t0)

        assert fake.close_calls, "non-deep wedged pane keeps the existing recovery"
