"""accounts_adapter (#505 stage 1) — the Accounts page's one storage layer.

Pure-logic tests, no Qt: login/plan detection from provider-written
credential files, per-project selection scan, add/remove write-through to
user_profile, gap handling straight from config (never hardcoded), and the
login-pane launch spec.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent_takkub import accounts_adapter, config, user_profile


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(user_profile, "_REGISTRY_PATH", tmp_path / "user-profiles.json")
    monkeypatch.setattr(user_profile, "_DEFAULT_CONFIG_DIR", tmp_path / ".claude")
    monkeypatch.setattr(user_profile, "_BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path)
    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path / "runtime")
    yield


def _write_creds(config_dir: Path, *, token: str = "tok", tier: str = "max_20x") -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": token,
                    "subscriptionType": "max",
                    "rateLimitTier": tier,
                }
            }
        ),
        encoding="utf-8",
    )


class TestClaudeLoginStatus:
    def test_logged_in_with_plan_from_credentials(self, tmp_path: Path) -> None:
        home = tmp_path / ".claude"
        _write_creds(home, tier="max_20x")
        status = accounts_adapter.claude_login_status(home, is_default=True)
        assert status.state == accounts_adapter.LOGGED_IN
        assert status.plan == "Max 20x"

    def test_email_read_from_claude_json(self, tmp_path: Path) -> None:
        home = tmp_path / ".claude"
        _write_creds(home, tier="pro")
        (home / ".claude.json").write_text(
            json.dumps({"oauthAccount": {"emailAddress": "monchai500@gmail.com"}}),
            encoding="utf-8",
        )
        status = accounts_adapter.claude_login_status(home, is_default=True)
        assert status.state == accounts_adapter.LOGGED_IN
        assert status.detail == "monchai500@gmail.com"
        assert status.plan == "Pro"

    def test_tokenless_credential_file_is_logged_out(self, tmp_path: Path) -> None:
        home = tmp_path / ".claude"
        home.mkdir()
        (home / ".credentials.json").write_text("{}", encoding="utf-8")
        status = accounts_adapter.claude_login_status(home, is_default=True)
        assert status.state == accounts_adapter.LOGGED_OUT

    def test_missing_everything_never_guesses_logged_in(self, tmp_path: Path) -> None:
        status = accounts_adapter.claude_login_status(tmp_path / "nothing", is_default=True)
        if sys.platform == "win32":
            # Credential Manager isn't directly checkable — "ไม่ทราบ", not a guess.
            assert status.state == accounts_adapter.UNKNOWN
        else:
            assert status.state in (accounts_adapter.LOGGED_OUT, accounts_adapter.UNKNOWN)
        assert status.state != accounts_adapter.LOGGED_IN

    def test_named_profile_on_darwin_without_file_is_unknown(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A named profile must never borrow the default account's Keychain
        entry — no file on macOS means "ไม่ทราบ"."""
        monkeypatch.setattr(sys, "platform", "darwin")
        status = accounts_adapter.claude_login_status(tmp_path / "office", is_default=False)
        assert status.state == accounts_adapter.UNKNOWN
        assert "Keychain" in status.detail


class TestCodexLoginStatus:
    def test_auth_json_present(self, tmp_path: Path) -> None:
        (tmp_path / "auth.json").write_text("{}", encoding="utf-8")
        assert accounts_adapter.codex_login_status(tmp_path).state == accounts_adapter.LOGGED_IN

    def test_auth_json_missing(self, tmp_path: Path) -> None:
        assert accounts_adapter.codex_login_status(tmp_path).state == accounts_adapter.LOGGED_OUT

    def test_auth_json_unreadable(self, tmp_path: Path) -> None:
        (tmp_path / "auth.json").write_text("not json", encoding="utf-8")
        assert accounts_adapter.codex_login_status(tmp_path).state == accounts_adapter.UNKNOWN

    def test_plan_comes_only_from_a_running_usage_store(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_takkub import provider_usage

        monkeypatch.setattr(provider_usage, "peek_store", lambda: None)
        # No running store → no plan, never a probe.
        assert accounts_adapter._codex_plan_cached(tmp_path, is_default=True) is None

    def test_named_account_never_borrows_the_default_providerwide_plan(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#505 review M3: a named codex home with no evidence of its own
        plan must never report the DEFAULT identity's cached plan."""
        from agent_takkub import provider_usage

        class _FakeUsage:
            plan = "pro"

        class _FakeStore:
            def get(self, provider, config_dir=None):
                # Only the provider-wide (default) cache has anything.
                if config_dir is None:
                    return _FakeUsage()
                return None

        monkeypatch.setattr(provider_usage, "peek_store", lambda: _FakeStore())
        named_home = tmp_path / "named-codex"
        assert accounts_adapter._codex_plan_cached(named_home, is_default=False) is None
        assert accounts_adapter._codex_plan_cached(tmp_path, is_default=True) == "pro"

    def test_named_account_reports_its_own_fetched_plan(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_takkub import provider_usage

        class _FakeUsage:
            plan = "team"

        class _FakeStore:
            def get(self, provider, config_dir=None):
                if config_dir is not None and str(config_dir) == str(tmp_path):
                    return _FakeUsage()
                return None

        monkeypatch.setattr(provider_usage, "peek_store", lambda: _FakeStore())
        assert accounts_adapter._codex_plan_cached(tmp_path, is_default=False) == "team"

    def test_codex_login_status_passes_is_default_through(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: dict = {}
        monkeypatch.setattr(
            accounts_adapter,
            "_codex_plan_cached",
            lambda home, *, is_default: seen.update(home=home, is_default=is_default) or None,
        )
        accounts_adapter.codex_login_status(tmp_path, is_default=True)
        assert seen == {"home": tmp_path, "is_default": True}


class TestGeminiLoginStatus:
    """agy's credential is the OS keyring blob `gemini:antigravity` — the
    same one provider_usage's live-quota RPC authenticates with. Machine-wide
    (no per-account homes), so only the default row is ever asked."""

    def _status(self, monkeypatch: pytest.MonkeyPatch, secret, platform: str = "win32"):
        from agent_takkub import provider_usage

        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(provider_usage, "_read_gemini_keyring_secret", lambda: secret)
        return accounts_adapter.gemini_login_status()

    def test_keyring_token_means_logged_in(self, monkeypatch):
        st = self._status(monkeypatch, json.dumps({"token": {"access_token": "x"}}))
        assert st.state == accounts_adapter.LOGGED_IN

    def test_expired_token_still_logged_in(self, monkeypatch):
        # agy refreshes its own token — expiry is not a logout signal.
        secret = json.dumps({"token": {"access_token": "x", "expiry": "2020-01-01T00:00:00+00:00"}})
        assert self._status(monkeypatch, secret).state == accounts_adapter.LOGGED_IN

    def test_no_keyring_item_means_logged_out(self, monkeypatch):
        assert self._status(monkeypatch, None).state == accounts_adapter.LOGGED_OUT

    def test_unparseable_secret_is_unknown(self, monkeypatch):
        assert self._status(monkeypatch, "not-json").state == accounts_adapter.UNKNOWN

    def test_unsupported_platform_is_unknown(self, monkeypatch):
        st = self._status(monkeypatch, None, platform="linux")
        assert st.state == accounts_adapter.UNKNOWN

    def test_dispatcher_routes_gemini(self, monkeypatch):
        from agent_takkub import provider_usage

        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(
            provider_usage,
            "_read_gemini_keyring_secret",
            lambda: json.dumps({"token": {"access_token": "x"}}),
        )
        st = accounts_adapter.login_status("gemini", "", is_default=True)
        assert st.state == accounts_adapter.LOGGED_IN


class _Proc:
    def __init__(self, code: int, out: str = "") -> None:
        self.returncode, self.stdout = code, out


def _fake_security(monkeypatch: pytest.MonkeyPatch, outcome) -> None:
    """Stand in for the macOS `security` CLI (both keychain readers use it)."""

    def run(cmd, **_kw):
        assert cmd[:2] == ["security", "find-generic-password"]
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd, 5)
        return outcome

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", run)


_TOKEN = json.dumps({"token": {"access_token": "x"}, "claudeAiOauth": {"accessToken": "x"}})
_KEYCHAIN_CASES = [
    (_Proc(0, _TOKEN), accounts_adapter.LOGGED_IN),
    (_Proc(44), accounts_adapter.LOGGED_OUT),
    ("timeout", accounts_adapter.UNKNOWN),
    (_Proc(36), accounts_adapter.UNKNOWN),  # locked keychain
    (_Proc(128), accounts_adapter.UNKNOWN),  # user pressed Deny
]


@pytest.mark.parametrize(("outcome", "expected"), _KEYCHAIN_CASES)
def test_gemini_keychain_only_item_not_found_means_logged_out(monkeypatch, outcome, expected):
    from agent_takkub import provider_usage

    # conftest may stub the reader; restore the real dispatch to `security`.
    monkeypatch.setattr(
        provider_usage,
        "_read_gemini_keyring_secret",
        lambda: provider_usage._read_macos_keychain_secret("gemini", "antigravity"),
    )
    _fake_security(monkeypatch, outcome)
    assert accounts_adapter.gemini_login_status().state == expected


@pytest.mark.parametrize(("outcome", "expected"), _KEYCHAIN_CASES)
@pytest.mark.parametrize("stub_file", [False, True])
def test_claude_keychain_only_item_not_found_means_logged_out(
    monkeypatch, tmp_path, outcome, expected, stub_file
):
    from agent_takkub import limit_status

    if stub_file:
        (tmp_path / ".credentials.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(limit_status, "shared_plan", lambda _d: None)
    monkeypatch.setattr(accounts_adapter, "_claude_plan_from_usage_cache", lambda _d: (None, ""))
    _fake_security(monkeypatch, outcome)
    status = accounts_adapter.claude_login_status(tmp_path, is_default=True)
    assert status.state == expected


class TestProjectsBySelection:
    def test_reads_old_and_new_selection_formats(self, tmp_path: Path) -> None:
        a = tmp_path / "projects" / "proj-a"
        b = tmp_path / "projects" / "proj-b"
        a.mkdir(parents=True)
        b.mkdir(parents=True)
        (a / "user-profile.json").write_text(json.dumps({"name": "office"}), encoding="utf-8")
        (b / "user-profile.json").write_text(
            json.dumps({"providers": {"claude": "office", "openai": "work"}}),
            encoding="utf-8",
        )
        out = accounts_adapter.projects_by_selection()
        assert out[("claude", "office")] == ["proj-a", "proj-b"]
        # legacy "openai" spelling normalizes to codex
        assert out[("codex", "work")] == ["proj-b"]


class TestProviderRows:
    def test_one_row_per_registry_provider_in_order(self) -> None:
        from agent_takkub.provider_spec import PROVIDER_REGISTRY

        rows = accounts_adapter.provider_rows()
        assert [r.provider for r in rows] == list(PROVIDER_REGISTRY)

    def test_gap_rows_come_from_config_not_a_hardcoded_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gaps = dict(config.PROVIDER_ISOLATION_GAPS)
        gaps["codex"] = "fake gap for this test"
        monkeypatch.setattr(config, "PROVIDER_ISOLATION_GAPS", gaps)
        rows = {r.provider: r for r in accounts_adapter.provider_rows()}
        assert rows["codex"].gap_reason == "fake gap for this test"
        assert rows["codex"].can_add is False

    def test_gap_providers_are_shown_not_hidden(self) -> None:
        rows = {r.provider: r for r in accounts_adapter.provider_rows()}
        for provider, reason in config.PROVIDER_ISOLATION_GAPS.items():
            assert rows[provider].gap_reason == reason

    def test_gap_provider_still_lists_its_existing_accounts(self) -> None:
        """#505 review M7: a gap only blocks adding a NEW account /
        `login_launch` (never claude/codex-only) — an ALREADY-registered
        account of a gap provider (gemini/cursor) must still be listed, not
        silently dropped by the gap check."""
        gap_provider = next(iter(config.PROVIDER_ISOLATION_GAPS))
        user_profile.add_profile(
            "office", str(Path("/tmp/gap-account")), provider=gap_provider, share_sessions=False
        )
        rows = {r.provider: r for r in accounts_adapter.provider_rows()}
        row = rows[gap_provider]
        assert row.gap_reason  # still a gap — add/login stay blocked
        assert any(a.name == "office" for a in row.accounts)

    def test_claude_row_has_default_account_and_selections(self, tmp_path: Path) -> None:
        user_profile.add_profile("office", str(tmp_path / "office-cfg"), share_sessions=False)
        proj = tmp_path / "projects" / "libsbt"
        proj.mkdir(parents=True)
        (proj / "user-profile.json").write_text(json.dumps({"name": "office"}), encoding="utf-8")

        rows = {r.provider: r for r in accounts_adapter.provider_rows()}
        claude = rows["claude"]
        assert claude.can_add is True
        by_name = {a.name: a for a in claude.accounts}
        assert by_name["default"].is_default is True
        assert by_name["office"].projects == ["libsbt"]

    def test_v2_registry_leftovers_still_visible(self) -> None:
        from agent_takkub.core.accounts.registry import AccountRegistry
        from agent_takkub.core.models.account import ProviderAccount

        AccountRegistry().upsert(ProviderAccount(id="acc-1", provider_id="codex"))
        rows = {r.provider: r for r in accounts_adapter.provider_rows()}
        v2 = [a for a in rows["codex"].accounts if a.origin == "v2"]
        assert [a.name for a in v2] == ["acc-1"]


class TestWriteSide:
    def test_default_account_home_derives_from_config_base(self) -> None:
        home = accounts_adapter.default_account_home("claude", "office")
        assert home.name == ".claude-office"

    def test_codex_account_shares_sessions_but_never_auth(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from agent_takkub import codex_helper

        base = tmp_path / "codex-home"
        (base / "sessions").mkdir(parents=True)
        (base / "auth.json").write_text("{}", encoding="utf-8")
        (base / "config.toml").write_text("model = 'x'", encoding="utf-8")
        monkeypatch.setattr(codex_helper, "codex_home", lambda: base)

        home, linked = accounts_adapter.add_account("codex", "work")
        assert home == tmp_path / "codex-home-work"
        assert "sessions" in linked
        assert not (home / "auth.json").exists()
        assert (home / "config.toml").read_text(encoding="utf-8") == "model = 'x'"
        (base / "sessions" / "s.jsonl").write_text("", encoding="utf-8")
        assert (home / "sessions" / "s.jsonl").exists()
        removed = user_profile.cleanup_profile_links(home)
        assert "sessions" in removed
        assert (base / "sessions" / "s.jsonl").exists()

    def test_add_account_blank_dir_uses_conventional_home(self) -> None:
        home, _linked = accounts_adapter.add_account("claude", "office", share_sessions=False)
        assert home.name == ".claude-office"
        assert any(
            p["name"] == "office" and p["provider"] == "claude"
            for p in user_profile.list_profiles()
        )

    def test_add_reserved_name_raises(self) -> None:
        with pytest.raises(ValueError):
            accounts_adapter.add_account("claude", "default", share_sessions=False)

    def test_remove_profile_account(self, tmp_path: Path) -> None:
        user_profile.add_profile("office", str(tmp_path / "office-cfg"), share_sessions=False)
        account = accounts_adapter.AccountInfo(
            provider="claude",
            name="office",
            config_dir=str(tmp_path / "office-cfg"),
            is_default=False,
            login=accounts_adapter.LoginStatus(accounts_adapter.UNKNOWN),
        )
        accounts_adapter.remove_account(account)
        assert not any(p["name"] == "office" for p in user_profile.list_profiles())

    def test_remove_default_raises(self) -> None:
        account = accounts_adapter.AccountInfo(
            provider="claude",
            name="default",
            config_dir="",
            is_default=True,
            login=accounts_adapter.LoginStatus(accounts_adapter.UNKNOWN),
        )
        with pytest.raises(ValueError):
            accounts_adapter.remove_account(account)

    def test_can_add_claude_and_codex_only(self) -> None:
        assert accounts_adapter.can_add_account("claude") == (True, "")
        assert accounts_adapter.can_add_account("codex") == (True, "")
        ok, hint = accounts_adapter.can_add_account("opencode")
        assert ok is False and hint
        for provider in config.PROVIDER_ISOLATION_GAPS:
            ok, hint = accounts_adapter.can_add_account(provider)
            assert ok is False
            assert hint == config.PROVIDER_ISOLATION_GAPS[provider]


class TestLoginLaunch:
    def test_claude_launch_scopes_config_dir(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(config, "find_claude_executable", lambda: "claude-exe")
        launch = accounts_adapter.login_launch("claude", "C:/homes/office")
        assert launch is not None
        argv, env = launch
        assert argv == ["claude-exe"]
        assert env == {"CLAUDE_CONFIG_DIR": "C:/homes/office"}

    def test_claude_launch_defaults_to_default_profile_home(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "find_claude_executable", lambda: "claude-exe")
        launch = accounts_adapter.login_launch("claude", "")
        assert launch is not None
        _argv, env = launch
        assert env == {"CLAUDE_CONFIG_DIR": str(user_profile._DEFAULT_CONFIG_DIR)}

    def test_unverifiable_provider_has_no_launch(self) -> None:
        assert accounts_adapter.login_launch("gemini", "") is None
