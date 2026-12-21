"""Tests for limit-aware auto-resume (🌙) — limit_autoresume.AutoResumeMixin.

Layers:
  1. _usage_confirms_limit — pure signal-(b) check (no Qt).
  2. _maybe_auto_resume_park — the watchdog-tick gate (requires BOTH signals,
     scoped to pending-task panes, respects the cap + re-limit grace).
  3. _on_limit_usage_confirmed / _park_pane_for_limit / _wake_parked_pane —
     the actual park→wake state machine.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent_takkub import auto_resume
from agent_takkub.limit_autoresume import (
    _pane_cwd,
    _pane_output_tail,
    _progress_marker_path,
    _usage_confirms_limit,
    _write_progress_marker,
)
from agent_takkub.limit_status import LimitWindow, UsageData
from agent_takkub.spawn_engine import PaneState

# ── layer 1: pure signal-(b) check ──────────────────────────────────────────


def _usage(five_hour_pct: float | None) -> UsageData:
    windows = []
    if five_hour_pct is not None:
        windows.append(LimitWindow(name="five_hour", utilization=five_hour_pct, resets_at=None))
    return UsageData(plan="Max", windows=windows, extra_usage_enabled=False)


class TestUsageConfirmsLimit:
    def test_none_usage_not_confirmed(self) -> None:
        assert _usage_confirms_limit(None) is False

    def test_below_threshold_not_confirmed(self) -> None:
        assert _usage_confirms_limit(_usage(50.0)) is False

    def test_at_threshold_confirmed(self) -> None:
        assert _usage_confirms_limit(_usage(95.0)) is True

    def test_above_threshold_confirmed(self) -> None:
        assert _usage_confirms_limit(_usage(99.0)) is True

    def test_weekly_window_alone_confirms(self) -> None:
        """Review 2026-09-23: an exhausted weekly window blocks the pane
        exactly like an exhausted five-hour one — it must confirm."""
        usage = UsageData(
            plan="Max",
            windows=[LimitWindow(name="seven_day", utilization=99.0, resets_at=None)],
            extra_usage_enabled=False,
        )
        assert _usage_confirms_limit(usage) is True

    def test_no_windows_not_confirmed(self) -> None:
        usage = UsageData(plan="Max", windows=[], extra_usage_enabled=False)
        assert _usage_confirms_limit(usage) is False

    def test_custom_threshold(self) -> None:
        assert _usage_confirms_limit(_usage(80.0), threshold=75.0) is True
        assert _usage_confirms_limit(_usage(80.0), threshold=90.0) is False

    def test_unknown_utilization_not_confirmed(self) -> None:
        """utilization=None (API omitted the figure) must never confirm a
        limit — unknown is not 'exhausted'."""
        usage = UsageData(
            plan="Max",
            windows=[LimitWindow(name="five_hour", utilization=None, resets_at=None)],
            extra_usage_enabled=False,
        )
        assert _usage_confirms_limit(usage) is False


class TestWindowAwareVerdict:
    """Review 2026-09-23 (limit_autoresume.py:109): the #704 deny verdict
    looked at claude's five_hour window / codex's primary window only, so a
    pane whose WEEKLY window was exhausted (five-hour fresh) was classified
    "denied" — the episode cancelled, the pane un-flagged and left blocked
    for up to 7 days with no reroute. A deny must require EVERY known
    window under the threshold; any exhausted window confirms; a window
    without a figure is "unknown"."""

    @staticmethod
    def _claude(**pcts: float | None) -> UsageData:
        return UsageData(
            plan="Max",
            windows=[
                LimitWindow(name=name, utilization=pct, resets_at=None)
                for name, pct in pcts.items()
            ],
            extra_usage_enabled=False,
        )

    def test_weekly_exhausted_is_not_denied(self) -> None:
        from agent_takkub.limit_autoresume import _usage_denies_limit

        usage = self._claude(five_hour=30.0, seven_day=100.0)
        assert _usage_denies_limit(usage) == (False, 0.0)
        assert _usage_confirms_limit(usage) is True

    def test_sonnet_weekly_exhausted_is_not_denied(self) -> None:
        from agent_takkub.limit_autoresume import _usage_denies_limit

        usage = self._claude(five_hour=30.0, seven_day=40.0, seven_day_sonnet=100.0)
        assert _usage_denies_limit(usage) == (False, 0.0)
        assert _usage_confirms_limit(usage) is True

    def test_every_window_low_is_denied_with_worst_pct(self) -> None:
        from agent_takkub.limit_autoresume import _usage_denies_limit

        usage = self._claude(five_hour=30.0, seven_day=40.0, seven_day_sonnet=50.0)
        assert _usage_denies_limit(usage) == (True, 50.0)
        assert _usage_confirms_limit(usage) is False

    def test_weekly_without_figure_is_unknown(self) -> None:
        from agent_takkub.limit_autoresume import _usage_denies_limit

        usage = self._claude(five_hour=30.0, seven_day=None)
        assert _usage_denies_limit(usage) == (False, 0.0)
        assert _usage_confirms_limit(usage) is False

    def test_claude_verdict_weekly_exhausted_is_confirmed(self, tmp_path) -> None:
        from agent_takkub import limit_autoresume as la

        with patch.object(
            la, "fetch_usage_shared", return_value=self._claude(five_hour=30.0, seven_day=100.0)
        ):
            assert la.confirm_verdict_for_provider("claude", tmp_path)[0] == "confirmed"
        with patch.object(
            la, "fetch_usage_shared", return_value=self._claude(five_hour=30.0, seven_day=None)
        ):
            assert la.confirm_verdict_for_provider("claude", tmp_path) == ("unknown", 0.0)

    @staticmethod
    def _codex(primary: float | None, secondary: float | None):
        from agent_takkub import provider_usage as pu

        return pu.ProviderUsage(
            provider="codex",
            status=pu.STATUS_ACTIVE,
            utilization=primary,
            plan="plus",
            windows=[
                {"name": "primary", "utilization": primary, "resets_at": None},
                {"name": "secondary", "utilization": secondary, "resets_at": None},
            ],
        )

    def test_codex_weekly_exhausted_is_confirmed(self) -> None:
        from agent_takkub import limit_autoresume as la

        with patch(
            "agent_takkub.provider_usage.fetch_provider_usage",
            return_value=self._codex(30.0, 100.0),
        ):
            assert la.confirm_verdict_for_provider("codex", None) == ("confirmed", 100.0)

    def test_codex_both_windows_low_is_denied(self) -> None:
        from agent_takkub import limit_autoresume as la

        with patch(
            "agent_takkub.provider_usage.fetch_provider_usage",
            return_value=self._codex(30.0, 40.0),
        ):
            assert la.confirm_verdict_for_provider("codex", None) == ("denied", 40.0)

    def test_codex_weekly_without_figure_is_unknown(self) -> None:
        from agent_takkub import limit_autoresume as la

        with patch(
            "agent_takkub.provider_usage.fetch_provider_usage",
            return_value=self._codex(30.0, None),
        ):
            assert la.confirm_verdict_for_provider("codex", None) == ("unknown", 0.0)

    def test_reprobe_keeps_stall_while_codex_weekly_is_exhausted(self) -> None:
        from agent_takkub.limit_autoresume import quota_reprobe_verdict

        now = time.time()
        assert quota_reprobe_verdict(self._codex(30.0, 100.0), now + 3600, now) == ("keep", 0.0)
        assert quota_reprobe_verdict(self._codex(30.0, 40.0), now + 3600, now) == ("clear", 0.0)

    def test_gemini_headline_is_already_its_worst_tier(self) -> None:
        """Gemini's headline utilization is its most-exhausted tier group, so
        the all-windows rule changes nothing for it — pinned so a future
        headline change surfaces here."""
        from agent_takkub import limit_autoresume as la
        from agent_takkub import provider_usage as pu

        row = pu.ProviderUsage(
            provider="gemini",
            status=pu.STATUS_ACTIVE,
            utilization=100.0,
            windows=[
                {"name": "pro", "utilization": 100.0, "resets_at": None},
                {"name": "flash", "utilization": 10.0, "resets_at": None},
            ],
        )
        with patch("agent_takkub.provider_usage.fetch_provider_usage", return_value=row):
            assert la.confirm_verdict_for_provider("gemini", None) == ("confirmed", 100.0)


# ── shared fixture: a bare Orchestrator with just what AutoResumeMixin touches ──


def _bare_orch():
    from agent_takkub.orchestrator import Orchestrator

    o = Orchestrator.__new__(Orchestrator)
    o._pane_state = {}
    o._panes_by_project = {}
    o.leadInjected = MagicMock()
    o.limitUsageConfirmed = MagicMock()
    o._notify_lead = MagicMock()
    return o


def _pane_alive():
    p = MagicMock()
    p.session.is_alive = True
    return p


_CODEX_MODEL_ERROR = (
    '■ {"type":"error","status":400,"error":{"type":"invalid_request_error","message":'
    "\"The 'gpt-6.1-sol' model is not supported when using Codex with a ChatGPT\""
)


def test_unsupported_model_reroutes_pane_to_another_provider(monkeypatch) -> None:
    """#931: the provider refusing the pinned model must move the task, not
    close the pane and lose it."""
    from agent_takkub import provider_config

    o = _bare_orch()
    pane = _pane_alive()
    pane.session.display_lines.return_value = ["• Working", _CODEX_MODEL_ERROR]
    o._pane_state = {"proj::backend": PaneState(last_assigned_task="fix x")}
    monkeypatch.setattr(provider_config, "pick_substitute_provider", lambda *a, **k: "claude")
    with patch.object(o, "_reroute_pane_to_provider") as reroute:
        assert o._reroute_unsupported_model("proj", "backend", pane, "codex") is True
    args, kwargs = reroute.call_args
    assert args[3:5] == ("claude", "codex")
    assert "model not supported" in kwargs["cause"]


def test_ordinary_output_does_not_trigger_model_reroute() -> None:
    o = _bare_orch()
    pane = _pane_alive()
    pane.session.display_lines.return_value = ["• grep model_not_found src/x.py", "done"]
    o._pane_state = {"proj::backend": PaneState(last_assigned_task="fix x")}
    with patch.object(o, "_reroute_pane_to_provider") as reroute:
        assert o._reroute_unsupported_model("proj", "backend", pane, "codex") is False
    reroute.assert_not_called()


@pytest.mark.parametrize("reason", ["reprobe", "window_elapsed"])
def test_quota_back_never_pulls_a_live_fallback_lead_back_1012(reason) -> None:
    """#1012: Codex's quota came back and the cockpit force-closed the
    healthy Claude Lead the user was talking to — mid-conversation, with a
    task delivery in flight — to return to Codex. Quota being available on
    the configured provider is not consent to switch: the live Lead stays,
    whichever path (reprobe or the reset timer) noticed the quota."""
    from agent_takkub import limit_autoresume as la

    o = _bare_orch()
    lead = _pane_alive()
    lead.model.provider_name = "claude"
    lead.state = "working"
    o._panes_by_project = {"proj": {"lead": lead}}
    o._lead_quota_recovery = {"proj": ("codex", "C:/work", "brief", time.time() + 3600)}
    o._lead_quota_recovery_spawned_at = {"proj": time.time() - 3600}
    with (
        patch.object(o, "_reroute_pane_to_provider") as reroute,
        patch.object(o, "close") as close,
        patch.object(la, "_log_event") as log,
    ):
        la.AutoResumeMixin._clear_provider_quota_stall(o, "proj", "codex", reason=reason)
    reroute.assert_not_called()
    close.assert_not_called()
    assert "proj" not in o._lead_quota_recovery
    assert "proj" not in o._lead_quota_recovery_spawned_at
    assert any(c.args[0] == "lead_quota_restore_skipped_live_lead" for c in log.call_args_list)


def test_reset_timer_leaves_live_fallback_lead_alone_1012() -> None:
    o = _bare_orch()
    lead = _pane_alive()
    lead.model.provider_name = "gemini"
    o._panes_by_project = {"proj": {"lead": lead}}
    o._lead_quota_recovery = {"proj": ("codex", "C:/work", "brief", time.time())}
    o._ps("proj::lead")

    with patch.object(o, "_reroute_pane_to_provider") as reroute:
        o._emit_rate_limit_reset("proj", "lead")

    reroute.assert_not_called()
    assert "proj" not in o._lead_quota_recovery
    o._notify_lead.assert_not_called()


def test_reset_with_the_project_tab_closed_spawns_nothing_1022() -> None:
    """#1022: the tab was closed, so no Lead pane existed to spawn into —
    `spawn` failed with "registry desync" and raised leadUnavailable for a
    project nobody had open."""
    o = _bare_orch()
    o._panes_by_project = {"proj": {}}
    o._lead_quota_recovery = {"proj": ("claude", "C:/work", "brief", time.time())}
    o.spawn = MagicMock(return_value=(False, "could not create pane for lead (registry desync)"))
    o.leadUnavailable = MagicMock()

    o._emit_rate_limit_reset("proj", "lead")

    o.spawn.assert_not_called()
    o.leadUnavailable.emit.assert_not_called()
    assert "proj" not in o._lead_quota_recovery


# ── layer 2: _maybe_auto_resume_park gate ───────────────────────────────────


class TestMaybeAutoResumePark:
    def test_disabled_is_noop(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: False)
        o = _bare_orch()
        o._ps("proj::backend").last_assigned_task = "do the thing"
        o._ps("proj::backend").rate_limited_until = time.time() + 3600
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()
        assert o._ps("proj::backend").limit_confirm_pending is False

    def test_no_pending_task_is_noop(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        o._ps("proj::backend").rate_limited_until = time.time() + 3600
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()

    @pytest.mark.parametrize("provider", ["codex", "gemini", "opencode", "cursor"])
    def test_any_non_claude_lead_confirms_before_rerouting(self, monkeypatch, provider) -> None:
        """#704: every provider goes through the confirm probe first (a
        quoted banner on the Lead screen must never reroute on sight); the
        #595 fallback still reroutes on the banner alone once the probe
        stays inconclusive past CONFIRM_FALLBACK_TIMEOUT_S."""
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        monkeypatch.setattr(
            "agent_takkub.limit_autoresume.effective_provider_for", lambda *_args: provider
        )
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.rate_limited_until = time.time() + 3600
        ps.quota_provider = provider
        with (
            patch.object(o, "_reroute_or_park") as reroute,
            patch.object(o, "_confirm_limit_via_usage_async") as confirm,
        ):
            o._maybe_auto_resume_park("proj", "lead", _pane_alive(), time.time())
        reroute.assert_not_called()
        confirm.assert_called_once_with("proj", "lead")
        ps.limit_confirm_pending = False
        later = time.time() + auto_resume.CONFIRM_FALLBACK_TIMEOUT_S + 1
        with patch.object(o, "_reroute_or_park") as reroute:
            o._maybe_auto_resume_park("proj", "lead", _pane_alive(), later)
        reroute.assert_called_once_with("proj", "lead", ps)

    def test_claude_lead_without_an_assigned_task_confirms_before_rerouting(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.rate_limited_until = time.time() + 3600
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "lead", _pane_alive(), time.time())
        confirm.assert_called_once_with("proj", "lead")
        assert ps.limit_confirm_pending is True

    def test_no_signal_a_yet_is_noop(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        o._ps("proj::backend").last_assigned_task = "do the thing"
        # rate_limited_until left at 0.0 — signal (a) not actually recorded.
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()

    def test_signal_a_present_kicks_off_confirm(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_called_once_with("proj", "backend")
        assert ps.limit_confirm_pending is True

    def test_non_claude_shards_probe_their_own_provider(self, monkeypatch) -> None:
        """#704: a codex/gemini shard is confirmed against ITS provider's
        usage probe (`confirm_verdict_for_provider`), never claude's
        five-hour window."""
        from agent_takkub import limit_autoresume as la
        from agent_takkub import provider_config

        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        monkeypatch.setattr(provider_config, "_provider_available", lambda provider: True)
        for role, provider in (("codex#2", "codex"), ("gemini#3", "gemini")):
            o = _bare_orch()
            ps = o._ps(f"proj::{role}")
            ps.last_assigned_task = "do the thing"
            ps.rate_limited_until = time.time() + 3600
            ps.quota_provider = provider
            with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
                o._maybe_auto_resume_park("proj", role, _pane_alive(), time.time())
            confirm.assert_called_once_with("proj", role)
            assert ps.limit_confirm_pending is True
            o.limitUsageDenied = MagicMock()
            with patch.object(
                la, "confirm_verdict_for_provider", return_value=("denied", 12.0)
            ) as verdict:
                o._do_confirm_usage_fetch("proj", role, None)
            assert verdict.call_args[0][0] == provider
            o.limitUsageDenied.emit.assert_called_once_with("proj", role, 12.0)

    def test_claude_shard_still_uses_claude_telemetry(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        role = "qa#2"
        ps = o._ps(f"proj::{role}")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", role, _pane_alive(), time.time())
        confirm.assert_called_once_with("proj", role)
        assert ps.limit_confirm_pending is True

    def test_already_pending_skips_duplicate_fetch(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_confirm_pending = True
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()

    def test_already_parked_skips(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_parked = True
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()

    def test_already_stopped_skips(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_park_stopped = True
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()

    def test_new_episode_resets_rounds_and_stop(self, monkeypatch) -> None:
        """#902: Lead never gets an assign-time reset, so a round count from
        an earlier day made the first limit of a morning give up at once."""
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::lead")
        now = time.time()
        ps.rate_limited_until = now + 3600
        ps.limit_park_rounds = auto_resume.MAX_PARK_ROUNDS
        ps.limit_park_stopped = True
        ps.limit_park_wake_ts = now - auto_resume.PARK_EPISODE_RESET_S - 1
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "lead", _pane_alive(), now)
        assert ps.limit_park_rounds == 0
        assert ps.limit_park_stopped is False
        confirm.assert_called_once()
        o._notify_lead.assert_not_called()

    def test_round_cap_within_episode_still_gives_up(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        now = time.time()
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = now + 3600
        ps.limit_park_rounds = auto_resume.MAX_PARK_ROUNDS
        ps.limit_park_wake_ts = now - auto_resume.RELIMIT_GRACE_S - 60
        o._maybe_auto_resume_park("proj", "backend", _pane_alive(), now)
        assert ps.limit_park_stopped is True

    def test_round_cap_gives_up_without_confirming(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_park_rounds = auto_resume.MAX_PARK_ROUNDS
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), time.time())
        confirm.assert_not_called()
        assert ps.limit_park_stopped is True
        o._notify_lead.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "round_cap"

    def test_relimit_within_grace_gives_up_without_confirming(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        now = time.time()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = now + 3600
        ps.limit_park_wake_ts = now - 60  # woken 1 minute ago
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), now)
        confirm.assert_not_called()
        assert ps.limit_park_stopped is True
        assert o._notify_lead.call_args.kwargs["note"] == "relimit_within_grace"

    def test_relimit_after_grace_window_proceeds_normally(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        now = time.time()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = now + 3600
        ps.limit_park_wake_ts = now - (auto_resume.RELIMIT_GRACE_S + 60)
        with patch.object(o, "_confirm_limit_via_usage_async") as confirm:
            o._maybe_auto_resume_park("proj", "backend", _pane_alive(), now)
        confirm.assert_called_once()
        assert ps.limit_park_stopped is False


# ── layer 3: confirm result → park ──────────────────────────────────────────


class TestOnLimitUsageConfirmed:
    def test_unknown_pane_is_noop(self) -> None:
        o = _bare_orch()
        o._on_limit_usage_confirmed("proj", "backend", True)  # no PaneState registered — no crash

    def _unknown(self, provider: str, banner: str, *, mid_turn: bool = False):
        """An episode whose usage probe had no answer, with the pane's screen
        reading *banner* (`quota_banner_state`)."""
        o = _bare_orch()
        pane = _pane_alive()
        pane.session.quota_banner_state.return_value = banner
        pane.session.seconds_since_output.return_value = 1.0 if mid_turn else 120.0
        pane.session.is_at_ready_prompt.return_value = not mid_turn
        o._panes_by_project = {"proj": {"backend": pane}}
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.quota_provider = provider
        ps.quota_marker = "banner"
        ps.limit_confirm_pending = True
        return o, ps

    @pytest.mark.parametrize(
        ("provider", "banner"),
        [
            ("gemini", "latest"),  # #1008: agy "Individual quota reached", idle
            ("opencode", "retrying"),  # #1010/#1020: "Retrying in 279s · attempt 4 · Free usage…"
            ("codex", "latest"),
        ],
    )
    def test_unknown_probe_with_the_pane_stopped_on_its_banner_moves_the_task(
        self, provider, banner
    ) -> None:
        """The probe has no answer for these (no meter for opencode's free
        tier, a per-model quota for agy). That used to be read as "probably
        quoted text" and the episode was cleared within seconds — the pane
        then sat on its banner for 40 minutes with nothing moved."""
        o, ps = self._unknown(provider, banner)
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_unknown("proj", "backend")
        reroute.assert_called_once_with("proj", "backend", ps)
        assert ps.rate_limited_until > time.time()
        assert ps.quota_false_positive_armed is False

    def test_unknown_probe_retry_line_counts_even_while_the_screen_repaints(self) -> None:
        """opencode's countdown repaints every second, so "output is still
        flowing" says nothing — the retry line itself is the block."""
        o, _ps = self._unknown("opencode", "retrying", mid_turn=True)
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_unknown("proj", "backend")
        reroute.assert_called_once()

    @pytest.mark.parametrize("banner", ["stale", "none"])
    def test_unknown_probe_with_the_pane_past_its_banner_is_a_false_positive(self, banner) -> None:
        """#1009: agy announced a model change and carried on working — the
        banner is history. Cleared quietly; nothing was announced."""
        o, ps = self._unknown("gemini", banner)
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_unknown("proj", "backend")
        reroute.assert_not_called()
        assert ps.rate_limited_until == 0.0
        assert ps.quota_false_positive_armed is True
        o._notify_lead.assert_not_called()

    def test_unknown_probe_while_still_streaming_under_the_banner_waits(self) -> None:
        o, ps = self._unknown("gemini", "latest", mid_turn=True)
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_unknown("proj", "backend")
        reroute.assert_not_called()
        assert ps.rate_limited_until > time.time()  # re-judged on the next round
        assert ps.limit_confirm_pending is False

    def test_unknown_probe_for_claude_keeps_waiting_for_its_probe(self) -> None:
        """Claude's probe normally answers, so "unknown" is a fetch error —
        the #595 fallback timeout decides, not the first failed fetch."""
        o, ps = self._unknown("claude", "latest")
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_confirmed("proj", "backend", False)
        reroute.assert_not_called()
        assert ps.limit_confirm_pending is False
        assert ps.rate_limited_until > time.time()
        assert ps.quota_false_positive_armed is False

    def test_fallback_timeout_consults_the_screen(self) -> None:
        from agent_takkub import auto_resume

        now = time.time()
        for banner, expect_reroute in (("latest", True), ("stale", False), ("none", False)):
            o, ps = self._unknown("claude", banner)
            ps.limit_confirm_pending = False
            ps.limit_confirm_first_attempt_ts = now - auto_resume.CONFIRM_FALLBACK_TIMEOUT_S - 1
            pane = o._panes_by_project["proj"]["backend"]
            with (
                patch.object(o, "_reroute_or_park") as reroute,
                patch.object(auto_resume, "is_enabled", return_value=True),
            ):
                o._maybe_auto_resume_park("proj", "backend", pane, now)
            assert reroute.called is expect_reroute, banner
            assert (ps.rate_limited_until == 0.0) is (not expect_reroute), banner

    def test_denied_probe_does_not_clear_a_pane_stopped_on_its_banner(self) -> None:
        """The meter reads the account; agy's quota is per model — a healthy
        account figure does not unblock a pane sitting on its banner."""
        o, ps = self._unknown("gemini", "latest")
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_denied("proj", "backend", 12.0)
        reroute.assert_called_once()
        assert ps.rate_limited_until > time.time()

    def test_task_finished_meanwhile_skips_park(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_confirm_pending = True
        # last_assigned_task left None — task completed while confirm was in flight.
        with patch.object(o, "_park_pane_for_limit") as park:
            o._on_limit_usage_confirmed("proj", "backend", True)
        park.assert_not_called()

    def test_confirmed_lead_without_an_assigned_task_reroutes(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.limit_confirm_pending = True
        ps.rate_limited_until = time.time() + 3600
        with patch.object(o, "_reroute_or_park") as reroute:
            o._on_limit_usage_confirmed("proj", "lead", True)
        reroute.assert_called_once_with("proj", "lead", ps)

    def test_limit_cleared_meanwhile_skips_park(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.limit_confirm_pending = True
        # rate_limited_until left at 0.0 — the reset window already lifted.
        with patch.object(o, "_park_pane_for_limit") as park:
            o._on_limit_usage_confirmed("proj", "backend", True)
        park.assert_not_called()

    def test_already_parked_skips(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_parked = True
        with patch.object(o, "_park_pane_for_limit") as park:
            o._on_limit_usage_confirmed("proj", "backend", True)
        park.assert_not_called()

    def test_confirmed_parks_when_no_reroute_candidate(self) -> None:
        # #514: confirmed no longer parks unconditionally — it tries reroute
        # first. Pin the picker to "nothing available" so this test keeps
        # exercising the park fallback path in isolation; the reroute
        # decision itself has its own dedicated tests below.
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.limit_confirm_pending = True
        with (
            patch.object(o, "_pick_reroute_provider", return_value=None) as pick,
            patch.object(o, "_park_pane_for_limit") as park,
        ):
            o._on_limit_usage_confirmed("proj", "backend", True)
        pick.assert_called_once_with("proj", "backend", ps, "claude")
        park.assert_called_once_with("proj", "backend", ps)
        assert ps.limit_confirm_pending is False


# ── layer 4: park + wake state machine ──────────────────────────────────────


class TestParkAndWake:
    def test_park_notifies_lead_and_schedules_wake(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.rate_limited_until = time.time() + 3600
        with patch("agent_takkub.limit_autoresume.QTimer.singleShot") as timer:
            o._park_pane_for_limit("proj", "backend", ps)
        assert ps.limit_parked is True
        assert ps.limit_park_rounds == 1
        o._notify_lead.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "limit_parked"
        timer.assert_called_once()

    def test_wake_unknown_pane_state_is_noop(self) -> None:
        o = _bare_orch()
        o._wake_parked_pane("proj", "backend")  # no PaneState — no crash

    def test_wake_not_parked_is_noop(self) -> None:
        o = _bare_orch()
        o._ps("proj::backend").limit_parked = False
        o._wake_parked_pane("proj", "backend")
        # nothing to assert beyond "did not raise" — guarded no-op

    def test_wake_pane_gone_clears_park_flag(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        ps.last_assigned_task = "do the thing"
        # _panes_by_project has no "proj" project at all → pane is None
        with patch("agent_takkub.limit_autoresume._log_event") as log:
            o._wake_parked_pane("proj", "backend")
        assert ps.limit_parked is False
        assert any(c.args[0] == "pane_limit_wake_skipped" for c in log.call_args_list)

    def test_wake_task_already_done_clears_park_flag(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        # last_assigned_task left None — pane already finished/reassigned.
        o._panes_by_project["proj"] = {"backend": _pane_alive()}
        with patch("agent_takkub.limit_autoresume._delayed_enter") as inject:
            o._wake_parked_pane("proj", "backend")
        assert ps.limit_parked is False
        inject.assert_not_called()

    def test_wake_happy_path_injects_and_notifies(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        ps.limit_park_rounds = 1
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 100
        pane = _pane_alive()
        o._panes_by_project["proj"] = {"backend": pane}

        before = time.time()
        with patch("agent_takkub.limit_autoresume._delayed_enter") as inject:
            o._wake_parked_pane("proj", "backend")
        after = time.time()

        assert ps.limit_parked is False
        assert ps.rate_limited_until == 0.0
        assert before <= ps.limit_park_wake_ts <= after
        pane.session.write.assert_called_once()
        inject.assert_called_once()
        o._notify_lead.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "limit_resumed"

    def test_wake_skips_nudge_when_cli_already_auto_continued(self) -> None:
        # #322: Claude Code 2.1.234+ auto-continues the interrupted turn on
        # its own once the window resets. If our WAKE_BUFFER_S-delayed timer
        # fires and the banner is already gone, the pane resumed itself —
        # writing our own nudge + Enter on top of that would race live
        # generation (A3 draft-hold-style race). Simulated via
        # rate_limit_reset_at() returning None (banner cleared).
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        ps.limit_park_rounds = 1
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 100
        ps.quota_provider = "claude"
        pane = _pane_alive()
        pane.session.rate_limit_reset_at.return_value = None  # banner already cleared
        o._panes_by_project["proj"] = {"backend": pane}

        with patch("agent_takkub.limit_autoresume._delayed_enter") as inject:
            o._wake_parked_pane("proj", "backend")

        assert ps.limit_parked is False
        assert ps.rate_limited_until == 0.0
        pane.session.write.assert_not_called()
        inject.assert_not_called()
        pane.session.rate_limit_reset_at.assert_called_once_with("claude")
        o._notify_lead.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "limit_resumed_self"

    def test_wake_still_limited_falls_back_to_legacy_nudge(self) -> None:
        # Counterpart of the above: banner still showing at wake time (the
        # pre-2.1.234 "press enter to continue" CLI, or a still-blocked
        # session) must keep sending the manual nudge exactly as before.
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 100
        ps.quota_provider = "claude"
        pane = _pane_alive()
        pane.session.rate_limit_reset_at.return_value = time.time() + 10  # still showing
        o._panes_by_project["proj"] = {"backend": pane}

        with patch("agent_takkub.limit_autoresume._delayed_enter") as inject:
            o._wake_parked_pane("proj", "backend")

        pane.session.write.assert_called_once()
        inject.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "limit_resumed"

    def test_wake_recheck_error_fails_safe_to_legacy_nudge(self) -> None:
        # A broken re-check (torn-down session, unexpected exception) must
        # never silently strand a parked pane — fail open to the legacy
        # nudge path rather than swallowing the wake.
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.limit_parked = True
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 100
        pane = _pane_alive()
        pane.session.rate_limit_reset_at.side_effect = RuntimeError("boom")
        o._panes_by_project["proj"] = {"backend": pane}

        with patch("agent_takkub.limit_autoresume._delayed_enter") as inject:
            o._wake_parked_pane("proj", "backend")

        pane.session.write.assert_called_once()
        inject.assert_called_once()
        assert o._notify_lead.call_args.kwargs["note"] == "limit_resumed"


class TestRestoreParkedPane:
    """#495: `_restore_parked_pane` — re-arm (or explain the loss of) a park
    that survived only as an on-disk marker across a cockpit restart."""

    def test_no_marker_returns_none(self) -> None:
        o = _bare_orch()
        assert o._restore_parked_pane("proj", "backend", "do the thing") is None

    def test_non_parked_marker_returns_none(self) -> None:
        o = _bare_orch()
        ps = PaneState()
        ps.last_assigned_task = "do the thing"
        _write_progress_marker("proj", "backend", ps, None, status="resumed")
        assert o._restore_parked_pane("proj", "backend", "do the thing") is None

    def test_task_mismatch_returns_none(self) -> None:
        o = _bare_orch()
        ps = PaneState()
        ps.last_assigned_task = "some other task"
        ps.rate_limited_until = time.time() + 3600
        _write_progress_marker("proj", "backend", ps, None, status="parked")
        assert o._restore_parked_pane("proj", "backend", "do the thing") is None

    def test_disabled_auto_resume_falls_back_to_resend(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: False)
        o = _bare_orch()
        ps = PaneState()
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        _write_progress_marker("proj", "backend", ps, None, status="parked")

        result = o._restore_parked_pane("proj", "backend", "do the thing")

        assert result is not None
        assert result["skip_resend"] is False
        assert "park ค้าง" in result["notice"]

    def test_missing_reset_at_falls_back_to_resend(self) -> None:
        # Marker predates #495 (no reset_at field ever written) — cannot be
        # trusted to schedule a wake, so fail open to an immediate resend.
        o = _bare_orch()
        path = _progress_marker_path("proj", "backend")
        path.write_text(
            json.dumps({"status": "parked", "task": "do the thing", "park_rounds": 1}),
            encoding="utf-8",
        )
        result = o._restore_parked_pane("proj", "backend", "do the thing")
        assert result is not None
        assert result["skip_resend"] is False

    def test_reset_already_elapsed_falls_back_to_resend_with_note(self) -> None:
        o = _bare_orch()
        ps = PaneState()
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() - 3600  # reset long in the past
        ps.quota_provider = "claude"
        _write_progress_marker("proj", "backend", ps, None, status="parked")

        with patch("agent_takkub.limit_autoresume.QTimer.singleShot") as timer:
            result = o._restore_parked_pane("proj", "backend", "do the thing")

        assert result is not None
        assert result["skip_resend"] is False
        assert "reset ไปแล้ว" in result["notice"]
        timer.assert_not_called()

    def test_still_within_window_blocks_resend_and_arms_timer(self) -> None:
        o = _bare_orch()
        ps = PaneState()
        ps.last_assigned_task = "do the thing"
        ps.rate_limited_until = time.time() + 3600
        ps.quota_provider = "claude"
        ps.limit_park_rounds = 2
        _write_progress_marker("proj", "backend", ps, None, status="parked")

        with patch("agent_takkub.limit_autoresume.QTimer.singleShot") as timer:
            result = o._restore_parked_pane("proj", "backend", "do the thing")

        assert result is not None
        assert result["skip_resend"] is True
        restored_ps = o._ps("proj::backend")
        assert restored_ps.limit_parked is True
        assert restored_ps.rate_limited_until == ps.rate_limited_until
        assert restored_ps.quota_provider == "claude"
        assert restored_ps.limit_park_rounds == 2
        assert restored_ps.last_assigned_task == "do the thing"
        timer.assert_called_once()


# ── layer 5: toggle ──────────────────────────────────────────────────────────


# ── layer 6: give-up status dump (#158) ─────────────────────────────────────


class TestPaneCwd:
    def test_none_pane_returns_none(self) -> None:
        assert _pane_cwd(None) is None

    def test_missing_attr_returns_none(self) -> None:
        pane = MagicMock(spec=[])  # no _session_cwd attribute at all
        assert _pane_cwd(pane) is None

    def test_empty_cwd_returns_none(self) -> None:
        pane = MagicMock()
        pane._session_cwd = ""
        assert _pane_cwd(pane) is None

    def test_real_cwd_returned(self) -> None:
        pane = MagicMock()
        pane._session_cwd = "C:/work/api"
        assert _pane_cwd(pane) == "C:/work/api"


class TestPaneOutputTail:
    def test_none_pane_returns_empty(self) -> None:
        assert _pane_output_tail(None) == ""

    def test_none_session_returns_empty(self) -> None:
        pane = MagicMock()
        pane.session = None
        assert _pane_output_tail(pane) == ""

    def test_display_lines_error_returns_empty(self) -> None:
        pane = MagicMock()
        pane.session.display_lines.side_effect = RuntimeError("boom")
        assert _pane_output_tail(pane) == ""

    def test_blank_lines_dropped_and_trailing_kept(self) -> None:
        pane = MagicMock()
        pane.session.display_lines.return_value = ["a", "", "  ", "b", "c"]
        assert _pane_output_tail(pane, max_lines=2) == "b\nc"

    def test_max_lines_default_from_auto_resume_constant(self) -> None:
        pane = MagicMock()
        pane.session.display_lines.return_value = [f"line{i}" for i in range(20)]
        tail = _pane_output_tail(pane)
        assert tail.count("\n") + 1 == auto_resume.GIVE_UP_TAIL_LINES
        assert tail.splitlines()[-1] == "line19"


class TestProgressMarkerPath:
    def test_creates_project_dir_and_role_file_name(self) -> None:
        path = _progress_marker_path("proj", "backend")
        assert path.name == "backend.json"
        assert path.parent.name == "proj"
        assert path.parent.is_dir()


class TestWriteProgressMarker:
    def test_writes_expected_fields(self) -> None:
        ps = PaneState()
        ps.last_assigned_task = "fix the thing"
        ps.last_assigned_task_file = "/tmp/task.txt"
        ps.limit_park_rounds = 2
        pane = MagicMock()
        pane._session_cwd = "C:/work/api"
        pane.session.display_lines.return_value = ["done."]

        path = _write_progress_marker(
            "proj", "backend", ps, pane, status="gave_up", reason="round_cap"
        )

        assert path is not None
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["status"] == "gave_up"
        assert data["reason"] == "round_cap"
        assert data["role"] == "backend"
        assert data["project"] == "proj"
        assert data["task"] == "fix the thing"
        assert data["task_file"] == "/tmp/task.txt"
        assert data["cwd"] == "C:/work/api"
        assert data["output_tail"] == "done."
        assert data["park_rounds"] == 2

    def test_overwrites_on_repeated_calls(self) -> None:
        ps = PaneState()
        ps.last_assigned_task = "task"
        pane = MagicMock()
        pane._session_cwd = None
        pane.session = None

        p1 = _write_progress_marker("proj", "backend", ps, pane, status="parked")
        p2 = _write_progress_marker("proj", "backend", ps, pane, status="resumed")

        assert p1 == p2
        assert json.loads(p2.read_text(encoding="utf-8"))["status"] == "resumed"

    def test_write_failure_returns_none(self, monkeypatch) -> None:
        from pathlib import Path

        ps = PaneState()
        monkeypatch.setattr(
            Path, "write_text", lambda self, *a, **k: (_ for _ in ()).throw(OSError("disk full"))
        )
        assert _write_progress_marker("proj", "backend", ps, None, status="parked") is None


class TestGiveUpAutoResume:
    def test_dump_includes_hint_task_preview_and_marker_path(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "implement the auth endpoint"
        pane = MagicMock()
        pane._session_cwd = None
        pane.session.display_lines.return_value = ["ok, done implementing."]
        o._panes_by_project["proj"] = {"backend": pane}

        o._give_up_auto_resume("proj", "backend", ps, reason="round_cap")

        o._notify_lead.assert_called_once()
        msg = o._notify_lead.call_args.args[1]
        assert "งานอาจเสร็จสมบูรณ์แล้ว" in msg  # verify-before-discard hint
        assert "implement the auth endpoint" in msg
        assert "ok, done implementing." in msg
        assert "status dump เต็ม" in msg

    def test_long_task_preview_is_truncated(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "x" * (auto_resume.GIVE_UP_TASK_PREVIEW_CHARS + 50)
        o._give_up_auto_resume("proj", "backend", ps, reason="round_cap")
        msg = o._notify_lead.call_args.args[1]
        assert "x" * auto_resume.GIVE_UP_TASK_PREVIEW_CHARS + "…" in msg
        assert "x" * (auto_resume.GIVE_UP_TASK_PREVIEW_CHARS + 1) not in msg

    def test_writes_progress_marker_to_disk(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        o._give_up_auto_resume("proj", "backend", ps, reason="round_cap")
        path = _progress_marker_path("proj", "backend")
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["status"] == "gave_up"
        assert data["reason"] == "round_cap"

    def test_checks_uncommitted_when_cwd_known(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        pane = MagicMock()
        pane._session_cwd = "C:/work/api"
        pane.session.display_lines.return_value = []
        o._panes_by_project["proj"] = {"backend": pane}
        with patch.object(o, "_check_uncommitted_async") as check:
            o._give_up_auto_resume("proj", "backend", ps, reason="round_cap")
        check.assert_called_once_with("proj", "backend", "C:/work/api")

    def test_skips_uncommitted_check_when_cwd_unknown(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "do the thing"
        # no pane registered for this project/role → _pane_cwd returns None
        with patch.object(o, "_check_uncommitted_async") as check:
            o._give_up_auto_resume("proj", "backend", ps, reason="round_cap")
        check.assert_not_called()


# ── layer 5: quota-hit reroute (#514) ───────────────────────────────────────


class TestQuotaReprobe:
    """#663: a provider recorded quota-hit is re-probed (usage fetch, no
    model turn) instead of being substituted blindly until the banner's
    "resets in Xh" elapses."""

    def _usage(self, status="active", utilization=None, resets_at=None):
        return SimpleNamespace(status=status, utilization=utilization, resets_at=resets_at)

    def test_verdict_clear_when_utilization_below_threshold(self) -> None:
        from agent_takkub.limit_autoresume import quota_reprobe_verdict

        now = time.time()
        usage = self._usage(utilization=40.0)
        assert quota_reprobe_verdict(usage, now + 3600, now) == ("clear", 0.0)

    def test_verdict_clear_when_provider_reset_time_already_passed(self) -> None:
        from datetime import UTC, datetime

        from agent_takkub.limit_autoresume import quota_reprobe_verdict

        now = time.time()
        usage = self._usage(utilization=100.0, resets_at=datetime.fromtimestamp(now - 5, tz=UTC))
        assert quota_reprobe_verdict(usage, now + 3600, now)[0] == "clear"

    def test_verdict_keep_on_error_or_exhausted(self) -> None:
        from agent_takkub.limit_autoresume import quota_reprobe_verdict

        now = time.time()
        assert quota_reprobe_verdict(self._usage(status="error"), now + 3600, now)[0] == "keep"
        assert quota_reprobe_verdict(self._usage(utilization=100.0), now + 3600, now)[0] == "keep"
        assert quota_reprobe_verdict(None, now + 3600, now)[0] == "keep"

    def test_verdict_extend_when_provider_reports_later_reset(self) -> None:
        from datetime import UTC, datetime

        from agent_takkub.limit_autoresume import quota_reprobe_verdict

        now = time.time()
        later = now + 7200
        usage = self._usage(utilization=100.0, resets_at=datetime.fromtimestamp(later, tz=UTC))
        verdict, ts = quota_reprobe_verdict(usage, now + 3600, now)
        assert verdict == "extend"
        assert abs(ts - later) < 1.0

    def test_tick_probes_once_per_interval_and_skips_elapsed_windows(self, monkeypatch) -> None:
        from agent_takkub import limit_autoresume, provider_state

        now = time.time()
        monkeypatch.setattr(
            provider_state,
            "load_quota_resets",
            lambda: {"codex": now + 3600, "gemini": now - 10},
        )
        started: list[str] = []

        class _T:
            def __init__(self, *a, **kw):
                started.append(kw["name"])

            def start(self):
                pass

        monkeypatch.setattr(limit_autoresume.threading, "Thread", _T)
        o = _bare_orch()
        o._maybe_reprobe_quota_stalls(now)
        o._maybe_reprobe_quota_stalls(now + 60)  # inside the interval -> no second probe
        assert started == ["quota-reprobe-codex"]
        o._maybe_reprobe_quota_stalls(now + auto_resume.QUOTA_REPROBE_INTERVAL_S + 1)
        assert started == ["quota-reprobe-codex", "quota-reprobe-codex"]

    def test_clear_verdict_drops_stall_and_notifies_lead(self, monkeypatch) -> None:
        from agent_takkub import provider_state

        now = time.time()
        reset_at = now + 3600
        state = {"codex": reset_at}
        monkeypatch.setattr(provider_state, "load_quota_resets", lambda: dict(state))
        monkeypatch.setattr(provider_state, "clear_quota_reset", lambda p: state.pop(p, None))
        o = _bare_orch()
        o._resolve_project = lambda p=None: "proj"
        o._on_quota_reprobed("codex", reset_at, "clear", 0.0)
        assert "codex" not in state
        o._notify_lead.assert_called_once()
        assert "probe" in o._notify_lead.call_args.args[1]

    def test_clear_with_pane_still_parked_does_not_claim_back_to_normal(self, monkeypatch) -> None:
        """#916: reprobe found a free account, but the `park` policy keeps the
        Lead asleep until its own reset — the notice must say so."""
        from agent_takkub import provider_state

        now = time.time()
        reset_at = now + 3600
        state = {"claude": reset_at}
        monkeypatch.setattr(provider_state, "load_quota_resets", lambda: dict(state))
        monkeypatch.setattr(provider_state, "clear_quota_reset", lambda p: state.pop(p, None))
        o = _bare_orch()
        o._resolve_project = lambda p=None: "proj"
        lead = _pane_alive()
        lead.model.provider_name = "claude"
        o._panes_by_project = {"proj": {"lead": lead}}
        ps = o._ps("proj::lead")
        ps.limit_parked = True
        ps.rate_limited_until = reset_at
        o._on_quota_reprobed("claude", reset_at, "clear", 0.0)
        msg = o._notify_lead.call_args.args[1]
        assert "กลับมาใช้ปกติได้" not in msg
        assert "lead" in msg and "park" in msg
        assert time.strftime("%H:%M", time.localtime(reset_at)) in msg

    def test_superseded_reset_is_ignored(self, monkeypatch) -> None:
        from agent_takkub import provider_state

        now = time.time()
        state = {"codex": now + 9999}  # a NEWER quota-hit replaced the probed one
        monkeypatch.setattr(provider_state, "load_quota_resets", lambda: dict(state))
        o = _bare_orch()
        o._resolve_project = lambda p=None: "proj"
        o._on_quota_reprobed("codex", now + 3600, "clear", 0.0)
        assert state == {"codex": now + 9999}
        o._notify_lead.assert_not_called()


class TestPickRerouteProvider:
    @pytest.fixture(autouse=True)
    def _no_live_usage_meter(self, monkeypatch) -> None:
        """The candidate check (#798) reads the real usage meter — a dev box
        whose gemini really sat at >=90% turned 4 of these red (2026-10-27)."""
        from agent_takkub import limit_autoresume

        monkeypatch.setattr(
            limit_autoresume, "confirm_verdict_for_provider", lambda *a, **k: ("unknown", 0.0)
        )

    def test_picks_first_available_excluding_hit_provider(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "codex"

    def test_forced_identity_role_never_reroutes(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        o = _bare_orch()
        ps = o._ps("proj::codex")
        assert o._pick_reroute_provider("proj", "codex", ps, "codex") is None

    def test_forced_identity_role_shard_suffix_still_never_reroutes(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        o = _bare_orch()
        ps = o._ps("proj::gemini#2")
        assert o._pick_reroute_provider("proj", "gemini#2", ps, "gemini") is None

    def test_skips_provider_not_yet_reset(self, monkeypatch) -> None:
        from agent_takkub import provider_config, provider_state

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() + 3600)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        # codex is next in priority order after claude but still quota-hit
        # (reset_at in the future) — must be skipped in favour of gemini.
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "gemini"

    def test_provider_with_reset_in_the_past_is_eligible_again(self, monkeypatch) -> None:
        from agent_takkub import provider_config, provider_state

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() - 10)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "codex"

    def test_skips_disabled_or_uninstalled_provider(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p != "codex")
        o = _bare_orch()
        ps = o._ps("proj::backend")
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "gemini"

    def test_distinct_from_excludes_counterparts_current_provider(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.distinct_from = "reviewer"
        o._ps("proj::reviewer").provider_override = "codex"
        # claude excluded (hit provider), codex excluded (reviewer's own
        # provider) — next candidate in priority order is gemini.
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "gemini"

    def test_distinct_from_falls_back_to_effective_provider_when_counterpart_has_no_pane(
        self, monkeypatch
    ) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        monkeypatch.setattr(
            "agent_takkub.limit_autoresume.effective_provider_for",
            lambda role, project=None: "codex" if role == "reviewer" else "claude",
        )
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.distinct_from = "reviewer"
        # No PaneState registered for "reviewer" yet — falls back to
        # effective_provider_for("reviewer", ...) to learn its provider.
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") == "gemini"

    def test_no_candidate_when_every_provider_excluded(self, monkeypatch) -> None:
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: False)
        o = _bare_orch()
        ps = o._ps("proj::backend")
        assert o._pick_reroute_provider("proj", "backend", ps, "claude") is None

    def test_multi_provider_hit_provider_never_offered_back_to_itself(self, monkeypatch) -> None:
        """#495 reuse: whichever provider's own quota banner tripped signal
        (a) is recorded on `ps.quota_provider` regardless of which CLI it
        was — the picker must exclude THAT provider from its own fallback
        candidates no matter which one hit."""
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        o = _bare_orch()
        for hit in ("claude", "codex", "gemini"):
            ps = o._ps(f"proj::backend-{hit}")
            result = o._pick_reroute_provider("proj", f"backend-{hit}", ps, hit)
            assert result is not None
            assert result != hit


class TestRerouteOrPark:
    def test_reroute_when_candidate_available(self, monkeypatch) -> None:
        from agent_takkub import limit_autoresume as la
        from agent_takkub import provider_config

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        # Hermetic: the candidate check reads the machine's real usage meter,
        # and a dev box whose codex is spent picked gemini here.
        monkeypatch.setattr(la, "confirm_verdict_for_provider", lambda *a, **k: ("unknown", 0.0))
        o = _bare_orch()
        ps = o._ps("proj::backend")
        ps.quota_provider = "claude"
        ps.rate_limited_until = time.time() + 3600
        with (
            patch.object(o, "_reroute_pane_to_provider") as reroute,
            patch.object(o, "_park_pane_for_limit") as park,
            patch("agent_takkub.limit_autoresume.QTimer.singleShot"),
        ):
            o._reroute_or_park("proj", "backend", ps)
        park.assert_not_called()
        reroute.assert_called_once()
        assert reroute.call_args.args[0] == "proj"
        assert reroute.call_args.args[1] == "backend"
        assert reroute.call_args.args[3] == "codex"  # chosen candidate
        assert reroute.call_args.args[4] == "claude"  # hit provider

    def test_no_candidate_falls_back_to_park_by_default(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::codex")  # forced-identity role -> never reroutes
        ps.quota_provider = "codex"
        ps.rate_limited_until = time.time() + 3600
        with (
            patch.object(o, "_park_pane_for_limit") as park,
            patch("agent_takkub.limit_autoresume.QTimer.singleShot"),
        ):
            o._reroute_or_park("proj", "codex", ps)
        park.assert_called_once_with("proj", "codex", ps)

    def test_last_provider_hit_parks_after_every_candidate_was_tried(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.quota_provider = "cursor"
        ps.rate_limited_until = time.time() + 3600
        ps.quota_reroute_count = auto_resume.MAX_REROUTE_ROUNDS
        with (
            patch.object(o, "_pick_reroute_provider", return_value=None) as pick,
            patch.object(o, "_park_pane_for_limit") as park,
            patch("agent_takkub.limit_autoresume.QTimer.singleShot"),
        ):
            o._reroute_or_park("proj", "lead", ps)
        pick.assert_called_once()
        park.assert_called_once_with("proj", "lead", ps)

    def test_fourth_switch_can_reach_last_provider(self) -> None:
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.quota_provider = "opencode"
        ps.rate_limited_until = time.time() + 3600
        ps.quota_reroute_count = auto_resume.MAX_REROUTE_ROUNDS - 1
        with (
            patch.object(o, "_pick_reroute_provider", return_value="cursor"),
            patch.object(o, "_reroute_pane_to_provider") as reroute,
            patch("agent_takkub.limit_autoresume.QTimer.singleShot"),
        ):
            o._reroute_or_park("proj", "lead", ps)
        assert reroute.call_args.args[3:5] == ("cursor", "opencode")

    def test_no_candidate_and_park_disabled_gives_up_instead(self, monkeypatch) -> None:
        from agent_takkub import auto_resume as ar

        monkeypatch.setattr(ar, "park_fallback_enabled", lambda: False)
        o = _bare_orch()
        ps = o._ps("proj::codex")
        ps.quota_provider = "codex"
        ps.rate_limited_until = time.time() + 3600
        with (
            patch.object(o, "_give_up_auto_resume") as give_up,
            patch.object(o, "_park_pane_for_limit") as park,
            patch("agent_takkub.limit_autoresume.QTimer.singleShot"),
        ):
            o._reroute_or_park("proj", "codex", ps)
        park.assert_not_called()
        give_up.assert_called_once_with("proj", "codex", ps, reason="no_fallback_park_disabled")

    def test_records_quota_reset_and_schedules_reset_notice(self) -> None:
        from agent_takkub import provider_state

        o = _bare_orch()
        ps = o._ps("proj::codex")
        ps.quota_provider = "codex"
        reset_at = time.time() + 3600
        ps.rate_limited_until = reset_at
        with (
            patch.object(o, "_park_pane_for_limit"),
            patch("agent_takkub.limit_autoresume.QTimer.singleShot") as timer,
        ):
            o._reroute_or_park("proj", "codex", ps)
        assert provider_state.quota_reset_at("codex") == reset_at
        timer.assert_called_once()


class TestReroutePaneToProvider:
    def _orch_with_respawn_hooks(self):
        o = _bare_orch()
        o.close = MagicMock(return_value=(True, "ok"))
        o.spawn = MagicMock(return_value=(True, "ok"))
        o._send_when_ready = MagicMock()
        o._pipeline_runs = {}
        return o

    def test_dead_quota_replacement_lead_tries_next_provider(self):
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        ps.provider_override = "codex"
        ps.quota_reroute_from = "claude"
        ps.rate_limited_until = time.time() + 300
        o._lead_quota_recovery = {"proj": ("claude", "C:/work", "handover", ps.rate_limited_until)}
        o._lead_quota_recovery_spawned_at = {"proj": time.time() - 5}
        o._reroute_pane_to_provider = MagicMock()
        with patch("agent_takkub.provider_config.pick_substitute_provider", return_value="gemini"):
            assert o._handle_lead_quota_replacement_exit("proj", "lead") is True
        o._reroute_pane_to_provider.assert_called_once_with(
            "proj", "lead", ps, "gemini", "codex", ps.rate_limited_until
        )

    def test_dead_quota_replacement_lead_parks_until_original_reset_without_candidate(self):
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        ps.provider_override = "codex"
        ps.quota_reroute_from = "claude"
        ps.rate_limited_until = time.time() + 300
        o._lead_quota_recovery = {"proj": ("claude", "C:/work", "handover", ps.rate_limited_until)}
        o._lead_quota_recovery_spawned_at = {"proj": time.time() - 5}
        o._reroute_pane_to_provider = MagicMock()
        with patch("agent_takkub.provider_config.pick_substitute_provider", return_value=None):
            assert o._handle_lead_quota_replacement_exit("proj", "lead") is True
        o._reroute_pane_to_provider.assert_not_called()

    def test_dead_quota_replacement_after_reset_uses_bounded_crash_respawn(self):
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        ps.provider_override = "codex"
        ps.quota_reroute_from = "claude"
        o._lead_quota_recovery = {"proj": ("claude", "C:/work", "handover", time.time() - 1)}
        o._lead_quota_recovery_spawned_at = {"proj": time.time() - 5}
        with patch("agent_takkub.provider_config.pick_substitute_provider", return_value=None):
            assert o._handle_lead_quota_replacement_exit("proj", "lead") is False

    def test_closes_and_respawns_with_provider_override_and_progress_note(self) -> None:
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "implement the thing"
        ps.model_override = "claude-sonnet-4"
        ps.effort_override = "high"
        pane = MagicMock()
        pane._session_cwd = "C:/work/api"
        pane._transcript_path = "runtime/backend.md"
        pane.session.display_lines.return_value = ["[x] fixed aggregate", "[ ] run tests"]
        o._panes_by_project["proj"] = {"backend": pane}
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda ms, cb: cb(),
        ):
            o._reroute_pane_to_provider(
                "proj", "backend", ps, "codex", "claude", time.time() + 3600
            )
        o.close.assert_called_once_with(
            "backend",
            project="proj",
            suppress_pipeline=True,
            suppress_auto_chain=True,
            keep_queue=True,
            # #1115: no "use progress instead of done" advice for a close the
            # cockpit itself makes.
            suppress_live_children_warning=True,
        )
        o.spawn.assert_called_once()
        assert o.spawn.call_args.kwargs["cwd"] == "C:/work/api"
        assert o.spawn.call_args.kwargs["_from_auto_respawn"] is True
        new_ps = o._ps("proj::backend")
        assert new_ps.provider_override == "codex"
        assert new_ps.model_override is None
        assert new_ps.effort_override is None
        assert new_ps.quota_reroute_from == "claude"
        assert new_ps.quota_reroute_count == 1
        o._send_when_ready.assert_called_once()
        sent_role, sent_task = o._send_when_ready.call_args.args[:2]
        assert sent_role == "backend"
        assert "implement the thing" in sent_task
        assert "[x] fixed aggregate" in sent_task
        assert "[ ] run tests" in sent_task
        assert "runtime/backend.md" in sent_task
        assert "claude" in sent_task and "codex" in sent_task
        o._notify_lead.assert_called_once()
        assert "ย้ายไป codex" in o._notify_lead.call_args.args[1]

    def test_quota_watchdog_reroutes_teammate_with_codex_lead_in_isolated_home(
        self, monkeypatch, tmp_path
    ) -> None:
        """Reproduce the non-Claude-Lead case and verify its audit events."""
        import json
        from types import SimpleNamespace

        from agent_takkub import config, provider_config, provider_state
        from agent_takkub import orchestrator as orch_mod

        event_log = tmp_path / "runtime" / "events.log"
        monkeypatch.setattr(config, "RUNTIME_DIR", event_log.parent)
        monkeypatch.setattr(orch_mod, "EVENTS_LOG", event_log)
        monkeypatch.setattr(provider_state, "_QUOTA_PATH", tmp_path / "provider-quota.json")
        monkeypatch.setattr(provider_config, "_provider_available", lambda _provider: True)
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        monkeypatch.setenv("TAKKUB_EVENTS_LOG_SYNC", "1")
        # Hermetic: never read this machine's real usage meter (see above).
        monkeypatch.setattr(
            "agent_takkub.limit_autoresume.confirm_verdict_for_provider",
            lambda *a, **k: ("unknown", 0.0),
        )

        o = self._orch_with_respawn_hooks()
        now = time.time()
        lead = SimpleNamespace(model=SimpleNamespace(provider_name="codex"), state="working")
        worker = SimpleNamespace(
            model=SimpleNamespace(provider_name="claude"),
            session=MagicMock(is_alive=True),
            state="working",
            _session_cwd=str(tmp_path),
        )
        worker.session.rate_limit_reset_at.return_value = now + 3600
        worker.session.quota_stall_marker.return_value = "usage limit reached"
        worker.session.current_model_label.return_value = None
        worker.session.is_at_limit_choice_modal.return_value = False
        o._panes_by_project = {"saas_admin_amb": {"lead": lead, "devops": worker}}
        o._schedule_rate_limit_notice = MagicMock()
        o._schedule_provider_quota_reset_notice = MagicMock()
        o._ps("saas_admin_amb::devops").last_assigned_task = "continue the assigned work"

        with (
            patch("agent_takkub.limit_autoresume._write_progress_marker"),
            patch(
                "agent_takkub.limit_autoresume.QTimer.singleShot", side_effect=lambda _ms, fn: fn()
            ),
        ):
            assert o._rate_limit_suppressed("saas_admin_amb", "devops", worker, now)
            ps = o._ps("saas_admin_amb::devops")
            ps.limit_confirm_first_attempt_ts = now - auto_resume.CONFIRM_FALLBACK_TIMEOUT_S - 1
            o._maybe_auto_resume_park("saas_admin_amb", "devops", worker, now)

        rows = [json.loads(line) for line in event_log.read_text(encoding="utf-8").splitlines()]
        assert any(row["event"] == "rate_limit_detected" for row in rows)
        rerouted = next(row for row in rows if row["event"] == "pane_quota_rerouted")
        assert rerouted["role"] == "devops"
        assert rerouted["from_provider"] == "claude"
        assert rerouted["to_provider"] == "codex"
        respawn = next(row for row in rows if row["event"] == "quota_reroute_respawn")
        assert respawn["ok"] is True

    def test_lead_respawn_gets_cross_provider_takeover_context(self) -> None:
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        lead = _pane_alive()
        lead._session_cwd = "C:/work/api"
        lead._transcript_path = "C:/runtime/transcripts/proj/lead.log"
        lead.session.display_lines.return_value = ["working on migration", "backend still running"]
        backend = _pane_alive()
        backend.state = "working"
        backend.model.provider_name = "gemini"
        o._panes_by_project["proj"] = {"lead": lead, "backend": backend}
        o._live_non_scaffolding_children = MagicMock(return_value=["pytest.exe", "node.exe"])
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda _ms, callback: callback(),
        ):
            o._reroute_pane_to_provider("proj", "lead", ps, "gemini", "codex", time.time() + 3600)
        o.spawn.assert_called_once()
        o._notify_lead.assert_not_called()
        o._send_when_ready.assert_called_once()
        role, brief = o._send_when_ready.call_args.args[:2]
        assert role == "lead"
        assert "codex" in brief and "gemini" in brief
        assert "lead.log" in brief
        assert "backend: working (gemini)" in brief
        assert "queued durably" in brief
        assert "pytest.exe, node.exe" in brief

    def test_lead_reroute_forces_the_protected_close(self) -> None:
        """#699 (prod 2026-09-22, 300+ rounds in 25 min): `close()` ignores
        Lead without force, so the quota-hit Lead never went away."""
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        o._panes_by_project["proj"] = {"lead": _pane_alive()}
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda _ms, cb: cb(),
        ):
            o._reroute_pane_to_provider("proj", "lead", ps, "gemini", "codex", time.time() + 3600)
        assert o.close.call_args.args == ("lead",)
        assert o.close.call_args.kwargs["force"] is True
        assert o.close.call_args.kwargs["reason"] == "quota_reroute"
        assert o.close.call_args.kwargs["keep_queue"] is True
        assert o._ps("proj::lead").quota_reroute_pending is False

    def test_manual_lead_replace_preserves_teammate_and_hands_off_context(self) -> None:
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::lead")
        lead = _pane_alive()
        lead._session_cwd = "C:/work"
        lead._transcript_path = "runtime/lead.log"
        lead.session.display_lines.return_value = ["Waiting for backend", "❯"]
        teammate = _pane_alive()
        teammate.state = "working"
        teammate.model.provider_name = "gemini"
        o._panes_by_project["proj"] = {"lead": lead, "backend": teammate}
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda _ms, cb: cb(),
        ):
            o._reroute_pane_to_provider("proj", "lead", ps, "codex", "claude", 0.0, manual=True)
        assert o.close.call_args.args == ("lead",)
        assert o.close.call_args.kwargs["force"] is True
        assert o.close.call_args.kwargs["reason"] == "manual_lead_replace"
        assert o._panes_by_project["proj"]["backend"] is teammate
        assert o._ps("proj::lead").provider_override == "codex"
        assert o._ps("proj::lead").quota_reroute_count == 0
        brief = o._send_when_ready.call_args.args[1]
        assert "replaced by the user" in brief
        assert "Waiting for backend" in brief
        assert "runtime/lead.log" in brief
        assert "backend: working (gemini)" in brief

    def test_already_running_respawn_stops_instead_of_looping(self) -> None:
        """#699: when the close did not take, the task/brief must NOT be
        pasted into the same pane again — give up loudly."""
        o = self._orch_with_respawn_hooks()
        o.spawn = MagicMock(return_value=(True, "lead already running"))
        o._check_uncommitted_async = MagicMock()
        ps = o._ps("proj::lead")
        o._panes_by_project["proj"] = {"lead": _pane_alive()}
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda _ms, cb: cb(),
        ):
            o._reroute_pane_to_provider("proj", "lead", ps, "gemini", "codex", time.time() + 3600)
        o._send_when_ready.assert_not_called()
        assert o._ps("proj::lead").limit_park_stopped is True
        assert o._notify_lead.call_args.kwargs["note"] == "respawn_noop"

    def test_pending_reroute_blocks_the_watchdog_reentry(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "is_enabled", lambda: True)
        o = _bare_orch()
        ps = o._ps("proj::lead")
        ps.rate_limited_until = time.time() + 3600
        ps.quota_reroute_pending = True
        with patch.object(o, "_reroute_or_park") as reroute:
            o._maybe_auto_resume_park("proj", "lead", _pane_alive(), time.time())
        reroute.assert_not_called()

    def test_reroute_round_cap_gives_up(self, monkeypatch) -> None:
        monkeypatch.setattr(auto_resume, "park_fallback_enabled", lambda: True)
        o = _bare_orch()
        o._check_uncommitted_async = MagicMock()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "t"
        ps.quota_provider = "codex"
        ps.quota_reroute_count = auto_resume.MAX_REROUTE_ROUNDS
        with (
            patch.object(o, "_pick_reroute_provider", return_value="gemini") as pick,
            patch.object(o, "_reroute_pane_to_provider") as reroute,
        ):
            o._reroute_or_park("proj", "backend", ps)
        pick.assert_called_once()
        reroute.assert_not_called()
        assert ps.limit_park_stopped is True
        assert o._notify_lead.call_args.kwargs["note"] == "reroute_round_cap"

    def test_takeover_brief_does_not_nest_a_previous_brief(self) -> None:
        from agent_takkub.limit_autoresume import _lead_provider_takeover_brief

        lead = _pane_alive()
        lead.session.display_lines.return_value = [
            "real output before",
            "[system] Lead provider takeover",
            "The previous Lead (codex) hit its quota. ...",
            "Roles still in flight:",
            "- frontend: working (gemini)",
            "Reports that finish during this handover are queued durably and delivered to this current Lead.",
            "› Ask Codex to do anything",
        ]
        brief = _lead_provider_takeover_brief("proj", lead, "codex", "gemini", {})
        assert brief.count("[system] Lead provider takeover") == 1
        assert "real output before" in brief
        assert "› Ask Codex to do anything" in brief
        assert "The previous Lead (codex) hit its quota. ..." not in brief

    def test_preserves_distinct_from_across_the_respawn(self) -> None:
        o = self._orch_with_respawn_hooks()
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "implement the thing"
        ps.distinct_from = "reviewer"
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda ms, cb: cb(),
        ):
            o._reroute_pane_to_provider(
                "proj", "backend", ps, "codex", "claude", time.time() + 3600
            )
        assert o._ps("proj::backend").distinct_from == "reviewer"

    def test_respawn_failure_notifies_lead_and_drops_pane_state(self) -> None:
        o = self._orch_with_respawn_hooks()
        o.spawn = MagicMock(return_value=(False, "boom"))
        ps = o._ps("proj::backend")
        ps.last_assigned_task = "implement the thing"
        with patch(
            "agent_takkub.limit_autoresume.QTimer.singleShot",
            side_effect=lambda ms, cb: cb(),
        ):
            o._reroute_pane_to_provider(
                "proj", "backend", ps, "codex", "claude", time.time() + 3600
            )
        assert "proj::backend" not in o._pane_state
        assert o._notify_lead.call_count == 2  # reroute notice + failure notice
        assert "ไม่สำเร็จ" in o._notify_lead.call_args.args[1]
        o._send_when_ready.assert_not_called()


class TestProviderQuotaResetNotice:
    def test_reset_clears_recorded_state_and_notifies_lead_once(self) -> None:
        from agent_takkub import provider_state

        provider_state.set_quota_reset_at("codex", 1000.0)
        o = _bare_orch()
        o._on_provider_quota_window_reset("proj", "codex", 1000.0)
        assert provider_state.quota_reset_at("codex") == 0.0
        o._notify_lead.assert_called_once()
        assert "codex" in o._notify_lead.call_args.args[1]

    def test_stale_timer_from_an_earlier_hit_is_ignored(self) -> None:
        from agent_takkub import provider_state

        # A newer quota-hit already overwrote the recorded reset with a
        # later epoch — the OLD timer firing must not clear that newer
        # state or send a premature "back to normal" notice.
        provider_state.set_quota_reset_at("codex", 2000.0)
        o = _bare_orch()
        o._on_provider_quota_window_reset("proj", "codex", 1000.0)
        assert provider_state.quota_reset_at("codex") == 2000.0
        o._notify_lead.assert_not_called()
