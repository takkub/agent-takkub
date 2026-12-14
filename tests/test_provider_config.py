"""Tests for `provider_config` — the per-role CLI provider mapping
that decides whether `takkub assign --role <X>` spawns a claude or
codex pane. Hard rules:
  - `codex` role is always codex.
  - `gemini` role is always gemini.
  - Everything else (including `lead` since issue #101's degraded-mode
    unlock): user override via JSON, default claude.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from agent_takkub import provider_config


def _write_role_models(data: dict) -> None:
    """Plant a valid role-models.json V2-target document ahead of a read —
    `role_models.py`'s target is isolated automatically by conftest.py's
    autouse `_isolate_runtime`, so this writes straight to `path()`."""
    from agent_takkub import role_models

    target = role_models.path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"schema": 1, "data": data}), encoding="utf-8")


@pytest.fixture(autouse=True)
def redirect_config_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """`config_path()`/`load_providers`/`save_providers` now read/write the
    V2 `routing.json` target directly (#504 cut half) — isolation is
    automatic (conftest.py's autouse `_isolate_runtime` redirects
    `storage_layout_v2()`'s no-arg default to a per-test tmp dir).

    `_BASE_DIR` still needs redirecting: `_migrate_legacy_global_overrides_
    once()` looks for a standalone `role-providers.json` there (the #515
    ONE-TIME V1-to-V1 fold, unrelated to #504/V2 — untouched by this cut)
    — this fixture's returned path is exactly where that legacy file lives,
    for the tests below that still exercise that migration."""
    fake = tmp_path / "role-providers.json"
    monkeypatch.setattr(provider_config, "_BASE_DIR", tmp_path)
    # _provider_available()'s CLI-installed probe caches its result per
    # provider for a TTL — reset per test so one test's mocked discovery
    # result can't leak into the next (the is_disabled() toggle check is
    # never cached, so it needs no reset).
    provider_config.reset_provider_available_cache()
    return fake


class TestProviderFor:
    def test_lead_defaults_to_claude(self) -> None:
        # No override on disk → default stays claude (issue #101: unlock is
        # opt-in, not a default change).
        assert provider_config.provider_for("lead") == "claude"

    def test_lead_is_overridable(self, redirect_config_path: Path) -> None:
        # Issue #101 degraded-mode unlock: lead is no longer in
        # _FORCED_PROVIDER, so a user override now takes effect like any
        # other role.
        redirect_config_path.write_text('{"lead": "codex"}', encoding="utf-8")
        assert provider_config.provider_for("lead") == "codex"

    def test_role_models_provider_fills_in_when_role_providers_is_silent(self) -> None:
        """#338: a team that set up model diversity through the model picker
        alone leaves role-providers.json empty — its shipped state — and every
        role used to resolve to claude in silence. Measured on a real cockpit:
        six roles configured across codex/gemini/claude, all six spawning
        claude, with no event saying so."""
        _write_role_models(
            {
                "frontend": {"provider": "codex", "model": "gpt-5.6-terra"},
                "critic": {"provider": "gemini", "model": "gemini-3.7-flash-high"},
            }
        )

        assert provider_config.provider_for("frontend") == "codex"
        assert provider_config.provider_for("critic") == "gemini"
        # A role with no entry anywhere still lands on the baseline.
        assert provider_config.provider_for("reviewer") == "claude"

    def test_role_providers_entry_still_wins_over_role_models(
        self, redirect_config_path: Path
    ) -> None:
        """The fallback only fills a gap — it must never override the provider
        the user picked in Providers & Roles."""
        _write_role_models({"frontend": {"provider": "codex"}})
        redirect_config_path.write_text('{"frontend": "opencode"}', encoding="utf-8")

        assert provider_config.provider_for("frontend") == "opencode"

    def test_unknown_provider_in_role_models_falls_back_to_claude(self) -> None:
        _write_role_models({"frontend": {"provider": "not-a-cli"}})

        assert provider_config.provider_for("frontend") == "claude"

    def test_explicit_claude_override_beats_a_role_models_pin(self) -> None:
        """2026-09-22: `save_role_overrides` dropped claude as "the implicit
        default", but since #338 the default is whatever role-models says —
        so choosing claude for a role the model picker had pinned on codex
        was a silent no-op (Lead kept respawning on codex). An explicit claude
        pick must take effect whenever the fallback would disagree: in global
        scope the stale pin is dropped (model included — it was picked for
        the CLI the user just moved off); in project scope an explicit
        ``claude`` lands in the project's routing bucket."""
        from agent_takkub import role_models

        _write_role_models({"lead": {"provider": "codex", "model": "gpt-5.6-sol"}})
        assert provider_config.provider_for("lead") == "codex"

        provider_config.save_role_overrides({"lead": "claude"}, scope=["lead"])

        assert provider_config.provider_for("lead") == "claude"
        assert "lead" not in role_models.all_models()

        role_models.set_model("lead", "codex", "gpt-5.6-sol", project="proj")
        assert provider_config.provider_for("lead", "proj") == "codex"
        provider_config.save_role_overrides({"lead": "claude"}, "proj", scope=["lead"])
        assert provider_config.provider_for("lead", "proj") == "claude"
        assert provider_config.load_providers("proj").get("lead") == "claude"
        # A role the fallback already resolves to claude stays implicit —
        # the file keeps its minimal shape.
        provider_config.save_role_overrides({"frontend": "claude"}, scope=["frontend"])
        assert "frontend" not in provider_config.load_providers()

    def test_codex_role_is_always_codex(self, redirect_config_path: Path) -> None:
        # User mapping a "codex" key to "claude" would be nonsensical;
        # the role's whole point is codex.
        redirect_config_path.write_text('{"codex": "claude"}', encoding="utf-8")
        assert provider_config.provider_for("codex") == "codex"

    def test_default_is_claude(self) -> None:
        # No config file yet → load_providers creates an empty one,
        # provider_for falls back to claude.
        assert provider_config.provider_for("frontend") == "claude"
        assert provider_config.provider_for("backend") == "claude"

    def test_user_override_routes_to_codex(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('{"backend": "codex", "qa": "codex"}', encoding="utf-8")
        assert provider_config.provider_for("backend") == "codex"
        assert provider_config.provider_for("qa") == "codex"
        # Roles not in the map still default to claude
        assert provider_config.provider_for("frontend") == "claude"

    def test_case_and_whitespace_insensitive(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('{"BACKEND": "CODEX"}', encoding="utf-8")
        assert provider_config.provider_for("backend") == "codex"
        assert provider_config.provider_for("  Backend  ") == "codex"

    def test_gemini_role_is_always_gemini(self, redirect_config_path: Path) -> None:
        # User mapping a "gemini" key to "claude" would be nonsensical;
        # the role's whole point is gemini.
        redirect_config_path.write_text('{"gemini": "claude"}', encoding="utf-8")
        assert provider_config.provider_for("gemini") == "gemini"

    def test_user_override_routes_to_gemini(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('{"backend": "gemini", "qa": "gemini"}', encoding="utf-8")
        assert provider_config.provider_for("backend") == "gemini"
        assert provider_config.provider_for("qa") == "gemini"

    def test_shard_suffix_uses_base_role_provider(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('{"qa": "gemini"}', encoding="utf-8")
        assert provider_config.provider_for("codex#2") == "codex"
        assert provider_config.provider_for("gemini#3") == "gemini"
        assert provider_config.provider_for("qa#2") == provider_config.provider_for("qa")
        assert provider_config.provider_for("frontend") == "claude"


class TestEffectiveProviderFor:
    """`effective_provider_for` degrades an unavailable codex/gemini role to
    claude (toggled off OR CLI not installed) while `provider_for` keeps
    reporting the static identity."""

    def test_claude_role_unaffected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # claude is always available — no availability probe needed.
        assert provider_config.effective_provider_for("frontend") == "claude"
        assert provider_config.effective_provider_for("lead") == "claude"

    def test_codex_available_stays_codex(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.effective_provider_for("codex") == "codex"

    def test_codex_unavailable_degrades_to_claude(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # #639: the substitute is whatever is actually AVAILABLE, so claude has
        # to be available for this to land on claude.
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p == "claude")
        # role identity (provider_for) is still codex...
        assert provider_config.provider_for("codex") == "codex"
        # ...but the effective engine is claude (the substitute).
        assert provider_config.effective_provider_for("codex") == "claude"

    def test_gemini_unavailable_degrades_to_claude(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p == "claude")
        assert provider_config.effective_provider_for("gemini") == "claude"

    def test_unavailable_with_no_substitute_keeps_configured_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#639: nothing available (claude never installed / switched off) must
        NOT silently swap onto claude — the role keeps its configured provider
        and the spawn fails visibly instead of running a CLI nobody chose."""
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: False)
        assert provider_config.effective_provider_for("codex") == "codex"

    def test_unavailable_prefers_an_available_non_claude_provider(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        """#639 headline case: a machine with no usable claude must degrade a
        codex role onto another installed CLI, not onto claude."""
        redirect_config_path.write_text('{"lead": "codex"}', encoding="utf-8")
        monkeypatch.setattr(
            provider_config, "_provider_available", lambda p: p in ("gemini", "opencode")
        )
        assert provider_config.effective_provider_for("lead") in ("gemini", "opencode")

    def test_shard_suffix_uses_base_role_effective_provider(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        redirect_config_path.write_text('{"qa": "gemini"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.effective_provider_for("codex#2") == "codex"
        assert provider_config.effective_provider_for("gemini#3") == "gemini"
        assert provider_config.effective_provider_for(
            "qa#2"
        ) == provider_config.effective_provider_for("qa")
        assert provider_config.effective_provider_for("frontend") == "claude"

    def test_remapped_role_also_degrades(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        # A user-remapped role (backend→codex) substitutes too when codex is off.
        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p == "claude")
        assert provider_config.effective_provider_for("backend") == "claude"

    def test_disabled_toggle_makes_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # _provider_available consults provider_state.is_disabled.
        import agent_takkub.provider_state as ps

        monkeypatch.setattr(ps, "is_disabled", lambda prov: prov == "codex")
        assert provider_config._provider_available("codex") is False
        # gemini not disabled here — availability then depends on the CLI probe.

    def test_not_installed_makes_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import agent_takkub.codex_helper as ch
        import agent_takkub.provider_state as ps

        monkeypatch.setattr(ps, "is_disabled", lambda prov: False)
        monkeypatch.setattr(ch, "find_codex_executable", lambda: None)
        assert provider_config._provider_available("codex") is False

    def test_898_unlaunchable_binary_makes_unavailable(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """#898: npm's opencode placeholder is on PATH but can never start —
        it must not count as installed, so roles substitute instead."""
        import agent_takkub._pty_backend as pb
        import agent_takkub.opencode_helper as oh
        import agent_takkub.provider_state as ps

        stub = tmp_path / "opencode"
        stub.write_text("echo postinstall not run >&2\nexit 1\n", encoding="utf-8")
        monkeypatch.setattr(ps, "is_disabled", lambda prov: False)
        monkeypatch.setattr(oh, "find_opencode_executable", lambda: str(stub))
        monkeypatch.setattr(pb, "_looks_like_valid_executable", lambda p: p != str(stub))
        assert provider_config._provider_available("opencode") is False

    def test_availability_is_cached_within_ttl(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Regression for the main_thread_stall root cause: the CLI-installed
        # probe (shutil.which via find_codex_executable) must not re-run on
        # every call — the watchdog calls _provider_available every ~5s per
        # working pane, synchronously on the Qt main thread.
        calls = {"n": 0}

        def _probe() -> str:
            calls["n"] += 1
            return "C:/fake/codex.exe"

        import agent_takkub.codex_helper as ch
        import agent_takkub.provider_state as ps

        monkeypatch.setattr(ps, "is_disabled", lambda prov: False)
        monkeypatch.setattr(ch, "find_codex_executable", _probe)

        assert provider_config._provider_available("codex") is True
        assert provider_config._provider_available("codex") is True
        assert provider_config._provider_available("codex") is True
        assert calls["n"] == 1

    def test_availability_cache_expires_after_ttl(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import agent_takkub.codex_helper as ch
        import agent_takkub.provider_state as ps

        monkeypatch.setattr(ps, "is_disabled", lambda prov: False)
        monkeypatch.setattr(ch, "find_codex_executable", lambda: "C:/fake/codex.exe")

        fake_now = [1000.0]
        monkeypatch.setattr(provider_config.time, "monotonic", lambda: fake_now[0])

        assert provider_config._provider_available("codex") is True
        fake_now[0] += provider_config._PROVIDER_AVAILABLE_TTL_S + 1
        monkeypatch.setattr(ch, "find_codex_executable", lambda: None)
        assert provider_config._provider_available("codex") is False

    def test_desktop_discovery_keeps_qt_responsive_on_cold_and_expired_cache(
        self, monkeypatch: pytest.MonkeyPatch, _qt_session_app
    ) -> None:
        from PyQt6.QtCore import QTimer

        from agent_takkub import codex_helper, provider_state

        entered = threading.Event()
        release = threading.Event()
        found = ["C:/fake/codex.exe"]
        calls = []

        def find_codex():
            calls.append(threading.get_ident())
            entered.set()
            release.wait(5)
            return found[0]

        monkeypatch.setattr(provider_state, "is_disabled", lambda _provider: False)
        monkeypatch.setattr(codex_helper, "find_codex_executable", find_codex)
        monkeypatch.setattr(provider_config, "_provider_discovery_ui", True)
        monkeypatch.setattr(provider_config, "_provider_discovery_pending", {})

        def wait_for_probe(previous):
            assert provider_config._provider_available("codex") is previous
            assert entered.wait(2)
            qt_tick = []
            QTimer.singleShot(0, lambda: qt_tick.append(True))
            _qt_session_app.processEvents()
            assert qt_tick == [True]
            assert provider_config._provider_available("codex") is previous
            release.set()
            provider_config._provider_discovery_pending["codex"].result(timeout=2)

        try:
            wait_for_probe(None)
            assert provider_config._provider_available("codex") is True
            provider_config._provider_cli_installed_cache["codex"] = (0.0, True)
            entered.clear()
            release.clear()
            found[0] = None
            wait_for_probe(True)
            assert provider_config._provider_available("codex") is False
            assert len(calls) == 2 and all(ident != threading.get_ident() for ident in calls)
        finally:
            release.set()


class TestProviderUnavailableSubstitutionNotice:
    """#639 proposal 3: the availability substitution used to be silent — the
    pane just came up on a different CLI. `_assign_dispatch` now notifies once
    per assign off this query."""

    def test_reports_desired_and_substitute(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p == "claude")
        assert provider_config.provider_unavailable_substitution_info("backend") == (
            "codex",
            "claude",
        )

    def test_silent_when_nothing_is_substituted(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.provider_unavailable_substitution_info("backend") is None

    def test_silent_when_no_substitute_qualifies(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        # Role keeps codex and fails loudly at spawn — that is its own signal,
        # so there is no substitution to announce.
        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: False)
        assert provider_config.provider_unavailable_substitution_info("backend") is None
        assert provider_config.effective_provider_for("backend") == "codex"

    def test_claude_can_be_switched_off_and_stops_being_the_fallback(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        """The reported case end to end: no Claude subscription, claude turned
        off in Settings, a codex Lead must not be degraded onto claude."""
        import agent_takkub.provider_state as ps

        redirect_config_path.write_text('{"lead": "codex"}', encoding="utf-8")
        provider_config.reset_provider_available_cache()
        monkeypatch.setattr(ps, "is_disabled", lambda prov: prov in ("claude", "codex"))
        monkeypatch.setattr(provider_config, "_provider_cli_installed_uncached", lambda p: True)
        assert provider_config._provider_available("claude") is False
        assert provider_config.effective_provider_for("lead") != "claude"


class TestEffectiveProviderForQuotaSkip:
    """#572: `effective_provider_for` must also skip a provider that's
    recorded quota-hit (`provider_state.set_quota_reset_at`), not just an
    unavailable one — otherwise `takkub assign` keeps resolving a
    codex-mapped role onto codex even while codex is still mid-window,
    burning a full pane boot only to immediately re-hit the same wall
    (the #514 post-hit reroute only fires AFTER that boot)."""

    def test_quota_hit_provider_falls_back_to_next_ring_candidate(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() + 3600)

        assert provider_config.provider_for("reviewer") == "codex"
        # Ring, not priority list: the walk starts just AFTER codex, so the
        # substitute is gemini — claude is no longer everyone's fallback.
        assert provider_config.effective_provider_for("reviewer") == "gemini"

    def test_quota_ready_provider_is_unaffected(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() - 10)  # already reset

        assert provider_config.effective_provider_for("reviewer") == "codex"

    def test_falls_back_past_the_next_candidate_when_it_is_also_quota_hit(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        # PROVIDER_RING is (claude, codex, gemini, opencode, cursor)
        # walked from just after codex — gemini is next; if gemini is also
        # quota-hit the walk continues to opencode.
        provider_state.set_quota_reset_at("codex", time.time() + 3600)
        provider_state.set_quota_reset_at("gemini", time.time() + 3600)

        assert provider_config.effective_provider_for("reviewer") == "opencode"

    def test_forced_identity_role_is_never_quota_rerouted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A "codex" role's whole identity IS codex — #572 must not reroute
        it to another CLI, matching `limit_autoresume._pick_reroute_provider`'s
        existing "forced-identity roles never reroute" rule for the post-hit
        path. It still spawns onto codex and parks if still quota-hit when
        the pane actually runs — unchanged from before #572."""
        import agent_takkub.provider_state as provider_state

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() + 3600)

        assert provider_config.effective_provider_for("codex") == "codex"

    def test_unavailable_still_wins_over_quota_check(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        # Disabled/not-installed degrades straight to claude, same as
        # before #572 — the quota branch is never even consulted.
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: p == "claude")
        provider_state.set_quota_reset_at("codex", time.time() + 3600)

        assert provider_config.effective_provider_for("reviewer") == "claude"

    def test_no_fallback_available_keeps_desired(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        """Every candidate quota-hit or unavailable → nothing better to do
        than resolve to the desired provider anyway (mirrors the post-hit
        picker's "no fallback" case, which parks instead of failing)."""
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        now = time.time()
        for prov in ("claude", "codex", "gemini", "opencode", "cursor"):
            provider_state.set_quota_reset_at(prov, now + 3600)

        assert provider_config.effective_provider_for("reviewer") == "codex"


class TestProviderQuotaSkipInfo:
    def test_returns_none_when_ready(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.provider_quota_skip_info("reviewer") is None

    def test_returns_from_to_and_reset_at_when_skipped(
        self, monkeypatch: pytest.MonkeyPatch, redirect_config_path: Path
    ) -> None:
        import agent_takkub.provider_state as provider_state

        redirect_config_path.write_text('{"reviewer": "codex"}', encoding="utf-8")
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        reset_at = time.time() + 3600
        provider_state.set_quota_reset_at("codex", reset_at)

        result = provider_config.provider_quota_skip_info("reviewer")
        assert result == ("codex", "gemini", reset_at)

    def test_none_for_forced_identity_role(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import agent_takkub.provider_state as provider_state

        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        provider_state.set_quota_reset_at("codex", time.time() + 3600)

        assert provider_config.provider_quota_skip_info("codex") is None

    def test_none_when_claude_is_the_desired_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert provider_config.provider_quota_skip_info("frontend") is None


class TestAssignProviderOverrideWarning:
    def test_none_for_claude(self) -> None:
        assert provider_config.assign_provider_override_warning("claude") is None

    def test_none_for_empty(self) -> None:
        assert provider_config.assign_provider_override_warning("") is None
        assert provider_config.assign_provider_override_warning(None) is None

    def test_none_when_provider_quota_ready(self) -> None:
        assert provider_config.assign_provider_override_warning("codex") is None

    def test_warns_when_provider_quota_hit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import agent_takkub.provider_state as provider_state

        provider_state.set_quota_reset_at("codex", time.time() + 3600)

        warning = provider_config.assign_provider_override_warning("codex")
        assert warning is not None
        assert "codex" in warning

    def test_respects_the_override_despite_warning(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The whole point of an explicit --provider (#270) is that it's
        always honoured — #572 only adds a heads-up, never a block."""
        import agent_takkub.provider_state as provider_state

        provider_state.set_quota_reset_at("codex", time.time() + 3600)
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)

        assert provider_config.assign_provider_override_error("codex") is None
        assert provider_config.assign_provider_override_warning("codex") is not None


class TestLoadProviders:
    def test_global_scope_reads_through_role_models_not_a_file(
        self, redirect_config_path: Path
    ) -> None:
        """#515 Settings diet: global role→provider overrides live in
        `role-models.json` now — there is no standalone global
        `role-providers.json` to auto-create any more."""
        assert not redirect_config_path.exists()
        assert provider_config.load_providers() == {}
        assert not redirect_config_path.exists()

    def test_invalid_json_returns_empty(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text("{not valid json", encoding="utf-8")
        assert provider_config.load_providers() == {}

    def test_non_dict_top_level_returns_empty(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('["backend", "codex"]', encoding="utf-8")
        assert provider_config.load_providers() == {}

    def test_drops_entries_with_unknown_provider(self, redirect_config_path: Path) -> None:
        # A typo or made-up provider shouldn't silently route a role
        # to nothing — drop it so we fall back to the claude default.
        redirect_config_path.write_text('{"backend": "codex", "qa": "ollama"}', encoding="utf-8")
        loaded = provider_config.load_providers()
        assert loaded == {"backend": "codex"}

    def test_accepts_gemini_provider(self, redirect_config_path: Path) -> None:
        # gemini joins claude/codex as a recognised provider — must
        # survive the sanitizer instead of being dropped.
        redirect_config_path.write_text('{"backend": "gemini", "qa": "codex"}', encoding="utf-8")
        loaded = provider_config.load_providers()
        assert loaded == {"backend": "gemini", "qa": "codex"}


class TestSaveProviders:
    def test_writes_and_round_trips(self, redirect_config_path: Path, tmp_path: Path) -> None:
        """#515: a global save lands in `role-models.json` as bare
        provider-only entries — no standalone `role-providers.json` file."""
        from agent_takkub import role_models

        provider_config.save_providers({"backend": "codex", "qa": "codex"})
        assert not redirect_config_path.exists()
        assert role_models.all_models() == {
            "backend": {"provider": "codex"},
            "qa": {"provider": "codex"},
        }
        # Reload and confirm round-trip
        assert provider_config.load_providers() == {
            "backend": "codex",
            "qa": "codex",
        }

    def test_save_drops_invalid_providers(self, redirect_config_path: Path) -> None:
        # Even on save, sanitize so the file stays internally consistent
        # if the caller passes typos.
        provider_config.save_providers({"backend": "codex", "ml": "openrouter"})
        assert provider_config.load_providers() == {"backend": "codex"}

    def test_save_writes_global_and_preserves_existing_projects(
        self, redirect_config_path: Path
    ) -> None:
        """#504 cut half: `save_providers()` (global) writes only the
        `global` bucket of the single V2 `routing.json` target — it no
        longer re-derives `projects` from anywhere, so a project's
        previously-saved override survives untouched."""
        provider_config.save_providers({"qa": "gemini"}, project="proj-a")
        provider_config.save_providers({"backend": "codex"})

        routing = provider_config._read_routing()
        assert routing["global"] == {"backend": "codex"}
        assert routing["projects"] == {"proj-a": {"qa": "gemini"}}

    def test_role_models_direct_write_also_refreshes_the_v2_routing_mirror(
        self, redirect_config_path: Path
    ) -> None:
        """B-H2 (2026-09-07 round-2 review): the model picker
        (`settings_window.py`, `provider_model_refresh.py`) writes a role's
        provider through `role_models.set_provider`/`set_model` DIRECTLY,
        never through `save_providers` — this must still keep
        `routing.json`'s `global` bucket current."""
        from agent_takkub import role_models

        role_models.set_provider("backend", "codex")
        assert provider_config._read_routing()["global"] == {"backend": "codex"}

        # A second direct write (model, not provider) must refresh it too.
        role_models.set_model("backend", "codex", "gpt-5.6-terra")
        assert provider_config._read_routing()["global"] == {"backend": "codex"}

    def test_save_omits_projects_with_no_saved_override(self, redirect_config_path: Path) -> None:
        """#480: a project that never called `save_providers(..., project=X)`
        must get NO key in `routing.json`'s `projects` bucket — not a `{}`
        entry — so `load_providers(project=X)` still inherits global."""
        provider_config.save_providers({"backend": "codex"})
        assert "proj-b" not in provider_config._read_routing()["projects"]
        assert provider_config.load_providers(project="proj-b") == {"backend": "codex"}

    def test_save_keeps_genuinely_empty_project_override(self, redirect_config_path: Path) -> None:
        """A project explicitly saved with an EMPTY mapping (the user
        cleared all overrides) must still get a `{}` entry — real
        "no inheritance" state, distinct from "never saved" — so it does
        NOT fall back to global."""
        provider_config.save_providers({"backend": "codex"})
        provider_config.save_providers({}, project="proj-a")

        assert provider_config._read_routing()["projects"] == {"proj-a": {}}
        assert provider_config.load_providers(project="proj-a") == {}


class TestGlobalRoleProvidersMigration:
    """#515 Settings diet: the standalone global `role-providers.json` folds
    into `role-models.json` once — real prod shape is `{}` on every machine
    (nothing to migrate), but a real override must survive too."""

    def test_empty_prod_shape_migrates_cleanly(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text("{}", encoding="utf-8")

        assert provider_config.provider_for("backend") == "claude"

        assert not redirect_config_path.exists()  # archived, not recreated
        backup = redirect_config_path.parent / "backups" / "role-providers.json"
        assert backup.is_file()

    def test_real_override_lands_in_role_models(self, redirect_config_path: Path) -> None:
        from agent_takkub import role_models

        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")

        assert provider_config.provider_for("backend") == "codex"
        assert role_models.all_models() == {"backend": {"provider": "codex"}}

        backup = redirect_config_path.parent / "backups" / "role-providers.json"
        assert backup.is_file()
        assert not redirect_config_path.exists()

    def test_migration_handles_multiple_legacy_roles(self, redirect_config_path: Path) -> None:
        """B-H2 follow-up (2026-09-07): the re-entry guard around this
        migration loop is defensive only since #504's cut (`role_models.
        set_provider` no longer calls back into `load_providers`), but two
        legacy roles must still both land correctly in one pass."""
        from agent_takkub import role_models

        redirect_config_path.write_text(
            json.dumps({"backend": "codex", "qa": "gemini"}), encoding="utf-8"
        )

        assert provider_config.load_providers() == {"backend": "codex", "qa": "gemini"}
        assert role_models.all_models() == {
            "backend": {"provider": "codex"},
            "qa": {"provider": "gemini"},
        }
        assert not redirect_config_path.exists()  # archived once the loop finished


class TestRoleProviderMap:
    def test_maps_each_role_to_its_cli(self, redirect_config_path: Path) -> None:
        redirect_config_path.write_text('{"backend": "codex"}', encoding="utf-8")
        m = provider_config.role_provider_map(["frontend", "backend", "codex", "gemini"])
        assert m == {
            "frontend": "claude",  # default
            "backend": "codex",  # override
            "codex": "codex",  # forced identity
            "gemini": "gemini",  # forced identity
        }


class TestSaveRoleOverrides:
    def test_drops_claude_defaults_and_forced_roles(self, redirect_config_path: Path) -> None:
        provider_config.save_role_overrides(
            {
                "frontend": "claude",  # default → dropped
                "backend": "codex",  # real override → kept
                "qa": "gemini",  # real override → kept
                "lead": "codex",  # #101: no longer forced → real override, kept
                "codex": "codex",  # forced → dropped
                "gemini": "gemini",  # forced → dropped
            }
        )
        assert provider_config.load_providers() == {
            "backend": "codex",
            "qa": "gemini",
            "lead": "codex",
        }

    def test_drops_invalid_providers(self, redirect_config_path: Path) -> None:
        provider_config.save_role_overrides({"backend": "codex", "ml": "openrouter"})
        assert provider_config.load_providers() == {"backend": "codex"}

    def test_empty_or_none_writes_empty(self, redirect_config_path: Path) -> None:
        provider_config.save_role_overrides({})
        assert provider_config.load_providers() == {}
        provider_config.save_role_overrides(None)  # type: ignore[arg-type]
        assert provider_config.load_providers() == {}

    def test_replaces_existing_file(self, redirect_config_path: Path) -> None:
        provider_config.save_providers({"backend": "codex", "qa": "gemini"})
        # New save with only backend → qa override must be gone (full replace).
        provider_config.save_role_overrides({"backend": "gemini"})
        assert provider_config.load_providers() == {"backend": "gemini"}

    def test_scope_preserves_overrides_outside_scope(self, redirect_config_path: Path) -> None:
        """Codex High #1 — a page that only renders controls for a subset of
        roles (e.g. Settings' Providers & Roles view, which excludes custom
        roles) must not delete overrides for roles it never showed."""
        provider_config.save_providers({"custom-role": "codex", "backend": "codex"})
        # Only "backend" is in scope this call — "custom-role" is untouched
        # on disk and must survive even though it's absent from `mapping`.
        provider_config.save_role_overrides({"backend": "gemini"}, scope=["backend", "qa"])
        assert provider_config.load_providers() == {
            "custom-role": "codex",
            "backend": "gemini",
        }

    def test_scope_still_drops_claude_default_within_scope(
        self, redirect_config_path: Path
    ) -> None:
        provider_config.save_providers({"backend": "codex"})
        provider_config.save_role_overrides({"backend": "claude"}, scope=["backend"])
        assert provider_config.load_providers() == {}


class TestPerProject:
    def test_projects_keep_independent_mappings(self, redirect_config_path: Path) -> None:
        provider_config.save_role_overrides({"backend": "codex"}, project="proj-a")
        provider_config.save_role_overrides({"backend": "gemini"}, project="proj-b")
        assert provider_config.provider_for("backend", project="proj-a") == "codex"
        assert provider_config.provider_for("backend", project="proj-b") == "gemini"

    def test_unsaved_project_inherits_global(self, redirect_config_path: Path) -> None:
        # Global override present; a project with no file inherits it.
        provider_config.save_role_overrides({"backend": "codex"})
        assert provider_config.provider_for("backend", project="fresh") == "codex"

    def test_per_project_does_not_leak_to_global(self, redirect_config_path: Path) -> None:
        provider_config.save_role_overrides({"backend": "codex"}, project="proj-a")
        # Global stays default (claude) — the per-project save didn't touch it.
        assert provider_config.provider_for("backend") == "claude"


class TestLeadCapabilityGapForProvider:
    """Pure sibling of lead_capability_gap — no disk/role lookup, so the
    Settings UI can warn on an unsaved combo selection (#101 critic R3
    blocker #1)."""

    def test_claude_has_no_gap(self) -> None:
        assert provider_config.lead_capability_gap_for_provider("claude") == []

    def test_codex_reports_missing_features(self) -> None:
        missing = provider_config.lead_capability_gap_for_provider("codex")
        assert missing
        assert any("mirror" in m for m in missing)
        assert any("question card" in m for m in missing)

    def test_unknown_provider_reports_every_label(self) -> None:
        missing = provider_config.lead_capability_gap_for_provider("nonexistent")
        assert missing == [label for _, label in provider_config._LEAD_CAPABILITY_LABELS]


class TestAssignModelOverrideValidation:
    def test_supported_effective_provider_accepts_override(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            provider_config, "effective_provider_for", lambda *_args, **_kwargs: "claude"
        )
        assert provider_config.assign_model_override_error("qa", "haiku") is None

    def test_provider_without_model_flag_returns_clear_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_takkub.provider_spec import PROVIDER_REGISTRY

        monkeypatch.setattr(
            provider_config, "effective_provider_for", lambda *_args, **_kwargs: "cursor"
        )
        monkeypatch.setitem(
            PROVIDER_REGISTRY,
            "cursor",
            replace(PROVIDER_REGISTRY["cursor"], model_flag=None),
        )

        error = provider_config.assign_model_override_error("qa", "cheap-scan")

        assert error is not None
        assert "cursor" in error
        assert "model_flag" in error


class TestAssignEffortOverrideValidation:
    """Issue #323 — `--effort` validated against the provider that will
    actually spawn, mirroring `TestAssignModelOverrideValidation`."""

    def test_empty_effort_never_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "claude")
        assert provider_config.assign_effort_override_error("qa", "") is None
        assert provider_config.assign_effort_override_error("qa", None) is None

    @pytest.mark.parametrize("effort", ["low", "medium", "high"])
    def test_supported_provider_accepts_valid_level(
        self, monkeypatch: pytest.MonkeyPatch, effort: str
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        assert provider_config.assign_effort_override_error("backend", effort) is None

    def test_claude_accepts_xhigh_and_max_beyond_the_cli_common_baseline(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # claude_spec.effort_levels includes xhigh/max even though the
        # `takkub assign --effort` CLI flag only exposes low/medium/high —
        # a level string reaching this validator from another caller must
        # still be checked against the real provider list, not a narrower
        # CLI-only vocabulary.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "claude")
        assert provider_config.assign_effort_override_error("backend", "xhigh") is None

    def test_level_not_accepted_by_provider_is_blocked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # codex's effort_levels is exactly ("low", "medium", "high") — no xhigh.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        error = provider_config.assign_effort_override_error("backend", "xhigh")
        assert error is not None
        assert "codex" in error
        assert "xhigh" in error

    def test_provider_without_effort_flag_degrades_silently(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # opencode/cursor have no CLI knob at all (#103 gap) — issue
        # #323's acceptance criteria requires this NOT be a hard error.
        monkeypatch.setattr(
            provider_config, "effective_provider_for", lambda *_a, **_kw: "opencode"
        )
        assert provider_config.assign_effort_override_error("backend", "low") is None

    def test_gemini_accepts_its_documented_effort_levels(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # #323 follow-up: agy's #125 silent-model-swap regression is fixed
        # upstream (agy 1.1.10+) — gemini is validated like claude/codex now.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "gemini")
        assert provider_config.assign_effort_override_error("backend", "low") is None
        assert provider_config.assign_effort_override_error("backend", "high") is None

    def test_gemini_rejects_a_level_it_does_not_accept(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # gemini_spec.effort_levels is exactly ("low", "medium", "high") — no xhigh.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "gemini")
        error = provider_config.assign_effort_override_error("backend", "xhigh")
        assert error is not None
        assert "gemini" in error
        assert "xhigh" in error

    def test_provider_override_wins_over_effective_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Same "what will actually spawn" rule as assign_model_override_error
        # (issue #270) — a validated --provider on the same assign is what
        # gets checked, not the role's static config.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "gemini")
        error = provider_config.assign_effort_override_error(
            "backend", "xhigh", provider_override="codex"
        )
        assert error is not None
        assert "codex" in error


class TestAssignModelOverrideProviderMismatch:
    """Issue #127: a --model id that unambiguously belongs to a DIFFERENT
    provider's naming scheme (e.g. claude-* sent to a role that maps to
    gemini/agy) must be blocked at assign time instead of silently falling
    back to that provider's own default."""

    @pytest.mark.parametrize(
        "provider,model",
        [
            ("gemini", "claude-haiku-4-5"),
            ("gemini", "haiku"),
            ("claude", "gemini-3.1-pro"),
            ("claude", "gpt-5"),
            ("codex", "claude-sonnet-4-5"),
            ("codex", "gemini-3.1-pro-high"),
        ],
    )
    def test_wrong_provider_model_is_blocked(
        self, monkeypatch: pytest.MonkeyPatch, provider: str, model: str
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: provider)
        error = provider_config.assign_model_override_error("qa", model)
        assert error is not None
        assert provider in error
        assert model in error

    @pytest.mark.parametrize(
        "provider,model",
        [
            ("claude", "claude-sonnet-4-5"),
            ("claude", "opus"),
            ("codex", "gpt-5"),
            ("codex", "o3-mini"),
            ("gemini", "gemini-3.1-pro"),
        ],
    )
    def test_own_provider_model_is_never_blocked(
        self, monkeypatch: pytest.MonkeyPatch, provider: str, model: str
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: provider)
        assert provider_config.assign_model_override_error("qa", model) is None

    @pytest.mark.parametrize("provider", ["opencode", "cursor"])
    def test_router_providers_never_blocked_even_for_other_providers_ids(
        self, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> None:
        # opencode/cursor front many backends by design — a claude-shaped id
        # can be a genuinely valid selection for them.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: provider)
        assert provider_config.assign_model_override_error("qa", "claude-sonnet-4-5") is None


class TestAssignModelOverrideWarning:
    """Issue #127: an unrecognized-but-not-provably-wrong model id should
    warn, not block — new models ship faster than this table can track."""

    def test_unrecognized_model_for_known_provider_warns(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "claude")
        warning = provider_config.assign_model_override_warning("qa", "totally-new-model-9")
        assert warning is not None
        assert "claude" in warning
        assert "qa" in warning
        # The blocking check must NOT fire for the same input.
        assert provider_config.assign_model_override_error("qa", "totally-new-model-9") is None

    def test_own_provider_model_does_not_warn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "claude")
        assert provider_config.assign_model_override_warning("qa", "claude-sonnet-4-5") is None

    def test_wrong_provider_model_does_not_also_warn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # It's already blocked by assign_model_override_error; the warning
        # path is for the softer "unknown, not provably wrong" case only.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "gemini")
        assert provider_config.assign_model_override_warning("qa", "claude-haiku-4-5") is None

    @pytest.mark.parametrize("provider", ["opencode", "cursor"])
    def test_router_providers_never_warn(
        self, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: provider)
        assert provider_config.assign_model_override_warning("qa", "anything-goes-here") is None

    def test_empty_model_never_warns(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "claude")
        assert provider_config.assign_model_override_warning("qa", "") is None
        assert provider_config.assign_model_override_warning("qa", None) is None

    def test_provider_without_model_flag_never_warns(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from agent_takkub.provider_spec import PROVIDER_REGISTRY

        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "cursor")
        monkeypatch.setitem(
            PROVIDER_REGISTRY,
            "cursor",
            replace(PROVIDER_REGISTRY["cursor"], model_flag=None),
        )
        assert provider_config.assign_model_override_warning("qa", "cheap-scan") is None


class TestAssignProviderOverrideValidation:
    """Issue #270: `--provider` is a per-assign escape hatch for a role
    whose configured provider is stuck/broken — Lead didn't have one before,
    and hand-editing role-providers.json needs a cockpit restart to apply."""

    def test_known_available_provider_accepted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.assign_provider_override_error("claude") is None

    def test_empty_provider_accepted(self) -> None:
        assert provider_config.assign_provider_override_error(None) is None
        assert provider_config.assign_provider_override_error("") is None

    def test_unknown_provider_name_is_rejected(self) -> None:
        error = provider_config.assign_provider_override_error("not-a-real-provider")
        assert error is not None
        assert "not-a-real-provider" in error

    def test_disabled_or_uninstalled_provider_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The override would just fail the same way the stuck role already
        # fails — reject it up front with a clear reason instead.
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: False)
        error = provider_config.assign_provider_override_error("codex")
        assert error is not None
        assert "codex" in error

    def test_is_case_insensitive(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "_provider_available", lambda p: True)
        assert provider_config.assign_provider_override_error("CLAUDE") is None


class TestAssignModelOverrideWithProviderOverride:
    """Issue #270: `--model` must validate against the OVERRIDDEN provider
    when `--provider` is given on the same assign, not the role's normal
    config/availability resolution — and the hard-block error should point
    at the `--provider` escape hatch when no override was given yet."""

    def test_model_validated_against_provider_override_not_role_config(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Role's normal resolution says codex, but --provider claude on this
        # same assign means claude is what will actually spawn — a
        # claude-shaped model id must be accepted, not blocked as
        # cross-provider.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        error = provider_config.assign_model_override_error(
            "backend", "claude-opus-5", provider_override="claude"
        )
        assert error is None

    def test_model_still_blocked_against_the_override_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        error = provider_config.assign_model_override_error(
            "backend", "gemini-3.1-pro", provider_override="claude"
        )
        assert error is not None
        assert "claude" in error

    def test_error_hints_at_provider_flag_when_no_override_given(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        error = provider_config.assign_model_override_error("backend", "claude-opus-5")
        assert error is not None
        assert "--provider claude" in error

    def test_error_omits_hint_when_override_already_given(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Already used --provider this call (just picked the wrong one) —
        # repeating the same hint would be noise, not help.
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        error = provider_config.assign_model_override_error(
            "backend", "gemini-3.1-pro", provider_override="claude"
        )
        assert error is not None
        assert "add --provider" not in error

    def test_warning_also_respects_provider_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(provider_config, "effective_provider_for", lambda *_a, **_kw: "codex")
        warning = provider_config.assign_model_override_warning(
            "backend", "totally-new-model-9", provider_override="claude"
        )
        assert warning is not None
        assert "claude" in warning


def test_failover_skips_a_gemini_with_no_login_on_this_machine_1083(monkeypatch):
    """#1083: a queued task fell over to agy on a machine that never signed
    in and sat on Google's OAuth menu. A provably logged-out gemini is not a
    substitute; one whose keyring cannot be read still is."""
    import sys

    from agent_takkub import provider_config as pc
    from agent_takkub import provider_usage

    real = pc._known_logged_out_real
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(provider_usage, "_read_gemini_keyring_secret", lambda: None)
    pc._LOGGED_OUT_CACHE.clear()
    assert real("gemini") is True
    assert real("cursor") is False

    monkeypatch.setattr(pc, "_provider_available", lambda p: p in ("claude", "gemini", "codex"))
    # Probe gemini only: claude/codex would answer from this machine's real home.
    monkeypatch.setattr(pc, "_known_logged_out", lambda p: p == "gemini" and real(p))
    picked = pc.pick_substitute_provider({"claude"}, after="claude")
    assert picked not in (None, "gemini", "claude")

    monkeypatch.setattr(provider_usage, "_read_gemini_keyring_secret", lambda: "blob")
    pc._LOGGED_OUT_CACHE.clear()
    assert real("gemini") is False
    pc._LOGGED_OUT_CACHE.clear()


def test_logged_out_probe_needs_every_codex_home_empty_1083(monkeypatch, tmp_path):
    """Proof only: an API key, a login in any account home or a custom
    provider config all mean "not known logged out"."""
    from pathlib import Path

    from agent_takkub import codex_helper, user_profile
    from agent_takkub import provider_config as pc

    real = pc._known_logged_out_real
    default, named = tmp_path / "default", tmp_path / "named"
    default.mkdir()
    named.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(codex_helper, "codex_home", lambda project="": default)
    monkeypatch.setattr(
        user_profile,
        "profiles_for_provider",
        lambda p: [
            {"name": "default", "config_dir": "", "provider": p},
            {"name": "work", "config_dir": str(named), "provider": p},
        ],
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CODEX_API_KEY", raising=False)

    def probe() -> bool:
        pc._LOGGED_OUT_CACHE.clear()
        return real("codex")

    assert probe() is True
    (named / "auth.json").write_text("{}", encoding="utf-8")
    assert probe() is False
    (named / "auth.json").unlink()
    (default / "config.toml").write_text('model_provider = "azure"', encoding="utf-8")
    assert probe() is False
    (default / "config.toml").unlink()
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert probe() is False


def test_signed_out_configured_provider_is_substituted_except_for_lead_1083(monkeypatch):
    from agent_takkub import provider_config as pc

    monkeypatch.setattr(pc, "_provider_available", lambda p: p in ("claude", "codex", "cursor"))
    monkeypatch.setattr(pc, "provider_for", lambda role, project=None: "codex")
    monkeypatch.setattr(pc, "_known_logged_out", lambda p: p == "codex")
    assert pc.effective_provider_for("backend") != "codex"
    assert pc.provider_unavailable_substitution_info("backend")[0] == "codex"
    assert pc.effective_provider_for("lead") == "codex"
    assert "login" in pc.assign_provider_override_warning("codex")


def test_a_login_wall_seen_on_screen_removes_the_provider_from_failover_1083(monkeypatch):
    from agent_takkub import provider_config as pc

    monkeypatch.setattr(pc, "_provider_available", lambda p: p in ("claude", "opencode", "cursor"))
    assert pc.pick_substitute_provider({"claude"}, after="claude") == "opencode"
    pc.mark_auth_failed("opencode")
    assert pc.pick_substitute_provider({"claude"}, after="claude") == "cursor"
    pc.mark_auth_failed("claude")
    assert pc.pick_recovery_provider("claude", auth_failed=True) == "cursor"
    assert pc.pick_recovery_provider("claude", auth_failed=False) == "claude"


def test_recovery_has_no_candidate_when_only_providers_are_signed_out(monkeypatch):
    from agent_takkub import provider_config as pc

    monkeypatch.setattr(pc, "_provider_available", lambda p: p in {"claude", "gemini"})
    monkeypatch.setattr(pc, "_known_logged_out", lambda p: p == "gemini")
    pc.mark_auth_failed("claude")
    assert pc.pick_recovery_provider("codex", auth_failed=True) is None
