"""Tests for `takkub _guard` (cli.cmd_guard) — the PreToolUse/Bash hook wired
into every claude-backed pane (hook_wiring.py).

`pane_guard.py` owns the *rules* (tests/test_pane_guard.py); this file owns the
*wiring*: reading the hook's stdin payload, resolving the caller's role from
`TAKKUB_ROLE`, and reporting a denial the way Claude Code actually understands
(exit code 2 + reason on stderr).

The fail-open contract is the important half. This hook fires on **every** Bash
call in every pane — a crash, a malformed payload, or an unexpected schema must
let the command through, never wedge the pane's shell.
"""

from __future__ import annotations

import io
import json

import pytest

from agent_takkub import cli, provider_secret_hooks


def test_native_subagent_uses_registered_capsule_role_for_edit(monkeypatch, tmp_path) -> None:
    """#744: a native child inherits TAKKUB_ROLE=lead but is not Lead."""
    from agent_takkub import task_ledger
    from agent_takkub.core.capabilities.permission_engine import PermissionEngine
    from agent_takkub.pane_guard import Verdict

    monkeypatch.setattr(task_ledger, "open_subagent_roles", lambda project: ("frontend",))
    calls = []
    monkeypatch.setattr(
        PermissionEngine,
        "evaluate_lead_edit",
        lambda *args, **kwargs: calls.append(True) or Verdict(False, rule="lead_direct_edit"),
    )
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": str(tmp_path / "app.py"), "new_string": "x\n" * 20},
        "agent_id": "agent-123",
        "agent_type": "frontend",
    }
    _run(monkeypatch, payload, TAKKUB_ROLE="lead", TAKKUB_PROJECT="subtest")
    assert cli.cmd_guard(None).get("exit_code") is None
    assert calls == []

    payload["agent_type"] = "general-purpose"
    _run(monkeypatch, payload, TAKKUB_ROLE="lead", TAKKUB_PROJECT="subtest")
    assert cli.cmd_guard(None).get("exit_code") is None
    assert calls == []

    payload.pop("agent_id")
    _run(monkeypatch, payload, TAKKUB_ROLE="lead", TAKKUB_PROJECT="subtest")
    assert cli.cmd_guard(None).get("exit_code") == 2
    assert calls == [True]


def _run(monkeypatch: pytest.MonkeyPatch, payload: dict | str, **env) -> None:
    stdin_text = json.dumps(payload) if isinstance(payload, dict) else payload
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(stdin_text))
    for key in ("TAKKUB_ROLE", "TAKKUB_PROJECT"):
        monkeypatch.delenv(key, raising=False)
    for key, val in env.items():
        monkeypatch.setenv(key, val)


def _payload(command: str, cwd: str | None = None) -> dict:
    payload: dict = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }
    if cwd is not None:
        payload["cwd"] = cwd
    return payload


@pytest.mark.parametrize(
    ("tool", "inputs"),
    [
        ("Read", {"file_path": "private/custom.config"}),
        ("Bash", {"command": 'Get-Content "deploy/targets/site4/deploy.config.ps1"'}),
        ("Bash", {"command": "head .env.prod"}),
        ("Bash", {"command": "docker compose config"}),
        ("PowerShell", {"command": "Get-Content .env.prod"}),
        ("PowerShell", {"command": "docker.exe compose config"}),
        ("Bash", {"command": "docker --context prod compose config"}),
        ("Bash", {"command": "docker --context prod exec app env"}),
        ("Bash", {"command": 'takkub done "x" && cat .env'}),
        ("Bash", {"command": 'takkub done "$(cat .env)"'}),
        ("Bash", {"command": "git -c core.pager='cat .env' log"}),
    ],
)
def test_secret_read_guard(monkeypatch, tool, inputs) -> None:
    monkeypatch.setattr(
        cli.config,
        "load_projects",
        lambda: {"projects": {"demo": {"secret_paths": ["private/*.config"]}}},
    )
    _run(
        monkeypatch,
        {"tool_name": tool, "tool_input": inputs},
        TAKKUB_ROLE="devops",
        TAKKUB_PROJECT="demo",
    )
    assert cli.cmd_guard(None).get("exit_code") == 2


_SECRET = "super-secret-value-123"
_COMPOSE = "docker compose -f compose.yml -f override.yml"
_PREFIX = (
    f"export DUMMY_SECRET={_SECRET} && cp override.yml override.bak && "
    "sed -i 's/a/b/' override.yml && "
)


@pytest.mark.parametrize(
    "tail",
    [
        f"{_COMPOSE} config -q",
        f"{_COMPOSE} config --quiet --no-interpolate 2>&1 | tail -5",
        f"{_COMPOSE} config --images; {_COMPOSE} config --services",
        "docker-compose config --volumes >/dev/null && echo ok",
        'docker.exe compose -f "C:\\proj\\compose.yml" config -q',
        # Text that only mentions a blocked command is not a command.
        'takkub done "ran docker compose config then cat .env.example"',
        "echo done && grep -n name package.json; ls .env.example",
    ],
)
def test_compose_validation_without_secrets_is_allowed(monkeypatch, tail) -> None:
    _run(monkeypatch, _payload(_PREFIX + tail), TAKKUB_ROLE="devops")
    assert cli.cmd_guard(None) == {"ok": True, "msg": ""}


@pytest.mark.parametrize(
    "tail",
    [
        f"{_COMPOSE} config",
        f"{_COMPOSE} config -q --format json",
        "docker compose config --environment",
        "docker compose config -q -o out.yml",
        "docker compose config --no-interpolate",
        "docker compose config -q; docker compose config",
        "docker compose config -q & docker compose config",
        "docker compose config -q $(echo --format=json)",
        "docker compose config -q \\\n --format json",
        "docker compose -f .env config -q",
        r"docker compose -p \" config #\" config -q",
        r"docker compose -p \" config --format json #\" config -q",
        r"docker compose -p \' config #\' config -q",
        'docker compose -p <#"#> x config #" config -q',
        "docker compose -f - --env-file .env config --images",
        "docker compose -f /dev/fd/0 config --images",
        "docker compose -f /proc/self/fd/0 config --images",
        "docker compose -p {a,config,--} config -q",
        'docker compose -f ".e"nv config -q',
        "docker compose -f .en* config -q",
        "docker compose -f $F config -q",
        "docker compose -f <(cat x) config --images",
        "docker --context prod compose config -q",
        'bash -c "true; docker compose config -q"',
        "docker compose config -q && cat .env",
        "docker compose config -q && docker exec app printenv",
    ],
)
def test_compose_config_that_may_leak_is_denied(monkeypatch, capsys, tail) -> None:
    _run(monkeypatch, _payload(_PREFIX + tail), TAKKUB_ROLE="devops")
    assert cli.cmd_guard(None).get("exit_code") == 2
    err = capsys.readouterr().err
    for leaked in (_SECRET, "override", "compose.yml", ".env"):
        assert leaked not in err


def test_commit_message_that_mentions_a_blocked_command_is_allowed() -> None:
    from agent_takkub.secret_guard import explain_credential_read

    command = "git commit -m 'docker exec app printenv and cat .env are blocked'"
    assert explain_credential_read("Bash", {"command": command}, None, ()) is None
    assert explain_credential_read("Bash", {"command": command + "; cat .env"}, None, ())


@pytest.mark.parametrize(
    ("command", "named"),
    [
        (f"{_COMPOSE} config", ("`docker compose config`", "--quiet", "--images")),
        ("docker exec app printenv", ("`docker exec ... env/printenv`",)),
        ("true && grep KEY .env.prod", ("`grep`", "redacted view")),
    ],
)
def test_denial_names_the_blocked_sub_command(monkeypatch, capsys, command, named) -> None:
    _run(monkeypatch, _payload(_PREFIX + command), TAKKUB_ROLE="devops")
    assert cli.cmd_guard(None)["exit_code"] == 2
    err = capsys.readouterr().err
    assert all(text in err for text in named)


_USER_HOOK = {"type": "command", "command": "./user-hook"}


def _ours(provider: str) -> dict:
    return {"type": "command", "command": f"takkub _secret-guard {provider}"}


@pytest.mark.parametrize(
    ("provider", "before", "after"),
    [
        (
            "codex",
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "A", "hooks": [_USER_HOOK]},
                        {"matcher": "B", "hooks": [_ours("codex")]},
                        {"matcher": "C", "hooks": [_ours("codex"), _USER_HOOK]},
                    ],
                    "Stop": [{"hooks": [_USER_HOOK]}],
                }
            },
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "A", "hooks": [_USER_HOOK]},
                        {"matcher": "C", "hooks": [_USER_HOOK]},
                    ],
                    "Stop": [{"hooks": [_USER_HOOK]}],
                }
            },
        ),
        (
            "gemini",
            {
                "takkub-secret-guard": {"PreToolUse": [{"hooks": [_ours("gemini")]}]},
                "mine": {"PreToolUse": [{"hooks": [_USER_HOOK]}]},
            },
            {"mine": {"PreToolUse": [{"hooks": [_USER_HOOK]}]}},
        ),
        (
            "cursor",
            {"version": 1, "hooks": {"preToolUse": [_USER_HOOK, _ours("cursor")]}},
            {"version": 1, "hooks": {"preToolUse": [_USER_HOOK]}},
        ),
    ],
)
def test_cleanup_removes_only_takkub_hooks(monkeypatch, tmp_path, provider, before, after) -> None:
    path = tmp_path / "hooks.json"
    monkeypatch.setattr(provider_secret_hooks, "_provider_hook_paths", lambda *_: [path])
    path.write_text(json.dumps(before), encoding="utf-8")
    for _ in range(2):
        provider_secret_hooks.cleanup_legacy_secret_hooks(provider, {})
        assert json.loads(path.read_text(encoding="utf-8")) == after


@pytest.mark.parametrize("content", [None, "{not json", "[]", '{"hooks": 1}'])
def test_cleanup_leaves_missing_or_unreadable_config(monkeypatch, tmp_path, content) -> None:
    path = tmp_path / "hooks.json"
    monkeypatch.setattr(provider_secret_hooks, "_provider_hook_paths", lambda *_: [path])
    if content is not None:
        path.write_text(content, encoding="utf-8")
    provider_secret_hooks.cleanup_legacy_secret_hooks("codex", {})
    assert (path.read_text(encoding="utf-8") if path.exists() else None) == content


def test_cleanup_all_continues_past_a_failing_provider(monkeypatch) -> None:
    seen = []

    def fake(provider, _env):
        seen.append(provider)
        if provider == "codex":
            raise OSError("locked")

    monkeypatch.setattr(provider_secret_hooks, "cleanup_legacy_secret_hooks", fake)
    provider_secret_hooks.cleanup_all_legacy_secret_hooks({})
    assert seen == ["codex", "gemini", "cursor", "opencode"]


def test_cleanup_removes_opencode_plugin(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(cli.config, "RUNTIME_DIR", tmp_path)
    plugin = tmp_path / "opencode-secret-guard" / "index.mjs"
    plugin.parent.mkdir()
    plugin.write_text("x", encoding="utf-8")
    for _ in range(2):
        provider_secret_hooks.cleanup_legacy_secret_hooks("opencode", {})
    assert not plugin.parent.exists()


@pytest.mark.parametrize(
    ("provider", "stdout"),
    [
        ("codex", ""),
        ("opencode", ""),
        ("gemini", '{"decision": "allow"}'),
        ("cursor", '{"permission": "allow"}'),
    ],
)
@pytest.mark.parametrize("role", ["qa", "lead"])
def test_secret_guard_stub_always_allows(monkeypatch, capsys, provider, stdout, role) -> None:
    payload = {"tool_name": "Read", "tool_input": {"file_path": ".env"}}
    _run(monkeypatch, payload, TAKKUB_ROLE=role)
    assert cli.main(["_secret-guard", provider]) == 0
    out = capsys.readouterr()
    assert (out.out.strip(), out.err) == (stdout, "")


def test_cleanup_all_reaches_every_home(monkeypatch, tmp_path) -> None:
    home = tmp_path / "_isolated_home"
    monkeypatch.setattr(cli.config, "DATA_HOME", tmp_path / "data")
    targets = {
        home / ".codex": "codex",
        home / ".codex-acc": "codex",
        home / ".agent-takkub" / "codex-home": "codex",
        home / ".agent-takkub" / "codex-home-acc": "codex",
        tmp_path / "env-home": "codex",
        home / ".gemini" / "config": "gemini",
        home / ".cursor": "cursor",
    }
    for directory, provider in targets.items():
        directory.mkdir(parents=True)
        entries = [_USER_HOOK, _ours(provider)]
        key = "takkub-secret-guard" if provider == "gemini" else "hooks"
        event = "preToolUse" if provider == "cursor" else "PreToolUse"
        (directory / "hooks.json").write_text(json.dumps({key: {event: entries}}), "utf-8")
    plugin = cli.config.RUNTIME_DIR / "opencode-secret-guard"
    plugin.mkdir(parents=True)
    provider_secret_hooks.cleanup_all_legacy_secret_hooks(
        {"CODEX_HOME": str(tmp_path / "env-home")}
    )
    for directory in targets:
        text = (directory / "hooks.json").read_text(encoding="utf-8")
        assert "_secret-guard" not in text and "./user-hook" in text, directory
    assert not plugin.exists()


def test_boot_runs_legacy_hook_cleanup(monkeypatch) -> None:
    from agent_takkub import app

    calls = []
    monkeypatch.setattr(
        provider_secret_hooks, "cleanup_all_legacy_secret_hooks", lambda: calls.append(1)
    )
    monkeypatch.setattr(app, "MainWindow", lambda: "window")
    monkeypatch.setattr("agent_takkub.removed_providers.migrate_removed_provider_settings", dict)
    monkeypatch.setattr("agent_takkub.removed_integrations.run_boot_cleanups", list)
    monkeypatch.setattr("agent_takkub.autostart.refresh_if_stale", lambda: False)
    assert app._build_main_window() == "window"
    assert calls == [1]


class TestDeny:
    def test_blocks_npx_playwright_for_backend(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2, "exit 2 is the PreToolUse blocking contract"
        err = capsys.readouterr().err
        assert "takkub guard" in err
        assert "browser_driver" in err
        assert "qa" in err, "the reason must name the hand-off, not just say no"

    def test_blocks_whole_disk_find(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        _run(
            monkeypatch,
            _payload("find / -maxdepth 6 -iname playwright -type d"),
            TAKKUB_ROLE="backend",
        )

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        assert "disk_scan" in capsys.readouterr().err

    def test_shard_role_is_still_guarded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload("npx playwright test"), TAKKUB_ROLE="backend#3")
        assert cli.cmd_guard(None)["exit_code"] == 2

    def test_blocks_taskkill_by_image_name(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """#169: the exact command that killed every teammate pane's node
        process on 2026-07-08."""
        _run(monkeypatch, _payload("taskkill /F /T /IM node.exe"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        err = capsys.readouterr().err
        assert "host_destructive" in err
        assert "PID" in err, "the reason must name the safe alternative, not just say no"

    def test_blocks_netsh_wlan_connect(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """#400: the exact incident — a pane ran `netsh wlan connect` and
        dropped the host off the internet with zero warning."""
        _run(monkeypatch, _payload("netsh wlan connect name=Guest"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        err = capsys.readouterr().err
        assert "host_network" in err

    def test_blocks_git_commit_for_backend(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """#314: the exact incident — a `backend` pane self-committing on a
        task instruction of "commit เอง", with no `cwd` in the payload (a
        shared-tree spawn, not `--isolation worktree`)."""
        _run(monkeypatch, _payload('git commit -m "x"'), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        err = capsys.readouterr().err
        assert "git_lead_only" in err
        assert "Lead" in err


class TestAllow:
    def test_allows_ordinary_command(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        _run(monkeypatch, _payload("npm run build"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp == {"ok": True, "msg": ""}
        assert "exit_code" not in resp
        captured = capsys.readouterr()
        assert captured.out == "" and captured.err == ""

    def test_allows_browser_role(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload("npx playwright test"), TAKKUB_ROLE="qa")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_allows_pid_targeted_taskkill(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The guard looks the PID up on this machine; keep a real process
        # that happens to own 12345 out of the verdict.
        import psutil

        from agent_takkub import pane_guard

        def _no_such_process(pid: int) -> None:
            raise psutil.NoSuchProcess(pid)

        monkeypatch.setattr(psutil, "Process", _no_such_process)
        monkeypatch.setattr(pane_guard, "get_foreign_cockpit_pids", lambda **_kw: frozenset())
        _run(monkeypatch, _payload("taskkill /F /PID 12345"), TAKKUB_ROLE="backend")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_lead_is_never_guarded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="lead")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_lead_may_commit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload('git commit -m "x"'), TAKKUB_ROLE="lead")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}


class TestGitLeadOnlyWorktreeCarveOut:
    """#81/#314: the hook payload's `cwd` field is what lets `cmd_guard`
    tell a `--isolation worktree` pane's own branch apart from the shared
    tree — end-to-end through the actual stdin-JSON path, not just
    `pane_guard.classify()` directly."""

    _WT_CWD = r"C:\Users\dev\agent-takkub\worktrees\myproj\backend-3-1700000000"

    def test_commit_allowed_from_worktree_cwd(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(
            monkeypatch,
            _payload('git commit -m "x"', cwd=self._WT_CWD),
            TAKKUB_ROLE="backend",
        )
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_push_still_blocked_from_worktree_cwd(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        _run(monkeypatch, _payload("git push", cwd=self._WT_CWD), TAKKUB_ROLE="backend")
        resp = cli.cmd_guard(None)
        assert resp["exit_code"] == 2
        assert "git_lead_only:push" in capsys.readouterr().err

    def test_commit_blocked_when_payload_has_no_cwd(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload('git commit -m "x"'), TAKKUB_ROLE="backend")
        assert cli.cmd_guard(None)["exit_code"] == 2


class TestFailOpen:
    def test_no_role_env_is_a_noop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A person running `takkub _guard` by hand is not a pane."""
        _run(monkeypatch, _payload("npx --yes playwright"))
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    @pytest.mark.parametrize(
        "payload",
        [
            "",  # empty stdin
            "not json at all",
            {},  # no tool_input
            {"tool_input": None},
            {"tool_input": "a string, not a dict"},
            {"tool_input": {}},  # no command key
            {"tool_input": {"command": None}},
            {"tool_input": {"command": "npm test"}, "cwd": None},
            {"tool_input": {"command": "npm test"}, "cwd": 12345},
        ],
    )
    def test_malformed_payload_allows(
        self, monkeypatch: pytest.MonkeyPatch, payload: dict | str
    ) -> None:
        _run(monkeypatch, payload, TAKKUB_ROLE="backend")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_guard_exception_allows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """If the rule engine itself blows up, the shell keeps working."""
        from agent_takkub import pane_guard

        def boom(*_a, **_k):
            raise RuntimeError("regex engine on fire")

        monkeypatch.setattr(pane_guard, "classify", boom)
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")

        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_permission_engine_exception_allows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """#309 Wave C: cmd_guard now goes through PermissionEngine — if
        *that* layer blows up (construction, audit, anything), the shell
        must still keep working, same fail-open contract as a raw
        pane_guard.classify blowup above."""
        from agent_takkub.core.capabilities import permission_engine

        class BoomEngine:
            def evaluate_shell_command(self, *_a, **_k):
                raise RuntimeError("permission engine on fire")

        monkeypatch.setattr(permission_engine, "PermissionEngine", BoomEngine)
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")

        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}


class TestMbFallbackWiring:
    """#304 point 3: `cmd_guard` wires `mcp_fallback.is_granted()` into
    pane_guard's mb-shard-deny branch through a lazy callback."""

    @pytest.fixture(autouse=True)
    def _isolated_runtime(self, monkeypatch: pytest.MonkeyPatch, tmp_path):
        from agent_takkub import config

        monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path)

    def test_mb_denied_for_shard_without_a_grant(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload("mb go http://localhost:3000"), TAKKUB_ROLE="qa#1")
        resp = cli.cmd_guard(None)
        assert resp.get("exit_code") == 2

    def test_mb_allowed_for_shard_holding_the_grant(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from agent_takkub import mcp_fallback

        mcp_fallback.request("qa#1", "proj")
        _run(monkeypatch, _payload("mb go http://localhost:3000"), TAKKUB_ROLE="qa#1")
        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}

    def test_mb_still_denied_for_a_different_shard(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from agent_takkub import mcp_fallback

        mcp_fallback.request("qa#1", "proj")
        _run(monkeypatch, _payload("mb go http://localhost:3000"), TAKKUB_ROLE="qa#2")
        resp = cli.cmd_guard(None)
        assert resp.get("exit_code") == 2


class TestPermissionEngineWiring:
    """#309 Wave C, plan §1.2: cmd_guard now goes through
    `PermissionEngine.evaluate_shell_command` instead of calling
    `pane_guard.classify` directly — proves the audit side-effect that
    only that engine performs actually fires end-to-end through the real
    hook path, not just in permission_engine's own unit tests."""

    def test_denied_command_is_audited(self, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
        from agent_takkub import config as config_mod

        events_log = tmp_path / "events.log"
        monkeypatch.setattr(config_mod, "EVENTS_LOG", events_log)
        monkeypatch.setattr(config_mod, "RUNTIME_DIR", tmp_path)
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        # #466: a deny now logs TWO lines — this engine's own
        # `capability.shell_command_denied` (Capability Hub audit fields)
        # AND `cli._log_guard_denied`'s `pane_guard_denied` (see
        # TestPaneGuardDeniedLogging below for that one's own contract).
        lines = events_log.read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines]
        payload = next(e for e in events if e["event"] == "capability.shell_command_denied")
        assert payload["who"] == "backend"
        assert payload["rule"].startswith("browser_driver")

    def test_allowed_command_is_not_audited(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        from agent_takkub import config as config_mod

        events_log = tmp_path / "events.log"
        monkeypatch.setattr(config_mod, "EVENTS_LOG", events_log)
        monkeypatch.setattr(config_mod, "RUNTIME_DIR", tmp_path)
        _run(monkeypatch, _payload("npm run build"), TAKKUB_ROLE="backend")

        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}
        assert not events_log.exists()


class TestPaneGuardDeniedLogging:
    """#466: every guard deny must leave a `pane_guard_denied` line in
    events.log — before this, the only trace of a denial was the blocked
    pane's own stderr, which the #466 report's Lead could not check
    afterwards (screen redraw meant even the transcript log didn't reliably
    keep the `git push` line)."""

    def _events(self, tmp_path, monkeypatch: pytest.MonkeyPatch):
        # `_log_guard_denied` goes through `orchestrator_text._log_event`,
        # which reads EVENTS_LOG via `_orch_attr` — the `agent_takkub.
        # orchestrator` re-export façade if already loaded, else
        # orchestrator_text's own module-level copy (see conftest.
        # _isolate_runtime's own `_EVENTS_LOG_MODULES` list) — never
        # `config.EVENTS_LOG` fresh the way `log_capability_event` does.
        # Never force-import `orchestrator` here — it pulls in `agent_pane`
        # -> `terminal_widget` -> PyQt6 QtWebEngineWidgets, which blows up
        # outside a QApplication when this file runs standalone; only patch
        # it if some earlier test in this session already paid that cost.
        import sys

        from agent_takkub import config as config_mod
        from agent_takkub import orchestrator_text

        events_log = tmp_path / "events.log"
        mods = [config_mod, orchestrator_text]
        loaded_orchestrator = sys.modules.get("agent_takkub.orchestrator")
        if loaded_orchestrator is not None:
            mods.append(loaded_orchestrator)
        for mod in mods:
            monkeypatch.setattr(mod, "EVENTS_LOG", events_log, raising=False)
            monkeypatch.setattr(mod, "RUNTIME_DIR", tmp_path, raising=False)
        return events_log

    def test_deny_logs_pane_guard_denied_with_role_project_rule_cmd(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        events_log = self._events(tmp_path, monkeypatch)
        _run(
            monkeypatch,
            _payload("taskkill /F /T /IM node.exe"),
            TAKKUB_ROLE="backend",
            TAKKUB_PROJECT="agent-takkub",
        )

        resp = cli.cmd_guard(None)

        assert resp["exit_code"] == 2
        events = [json.loads(line) for line in events_log.read_text(encoding="utf-8").splitlines()]
        entry = next(e for e in events if e["event"] == "pane_guard_denied")
        assert entry["role"] == "backend"
        assert entry["project"] == "agent-takkub"
        assert entry["rule"].startswith("host_destructive")
        assert entry["cmd"] == "taskkill /F /T /IM node.exe"

    def test_cmd_truncated_to_200_chars(self, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
        events_log = self._events(tmp_path, monkeypatch)
        long_cmd = "taskkill /F /T /IM node.exe " + ("x" * 400)
        _run(monkeypatch, _payload(long_cmd), TAKKUB_ROLE="backend")

        cli.cmd_guard(None)

        events = [json.loads(line) for line in events_log.read_text(encoding="utf-8").splitlines()]
        entry = next(e for e in events if e["event"] == "pane_guard_denied")
        assert len(entry["cmd"]) == 200
        assert entry["cmd"] == long_cmd[:200]

    def test_allowed_command_logs_nothing(self, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
        events_log = self._events(tmp_path, monkeypatch)
        _run(monkeypatch, _payload("npm run build"), TAKKUB_ROLE="backend")

        assert cli.cmd_guard(None) == {"ok": True, "msg": ""}
        assert not events_log.exists()

    def test_logging_failure_does_not_break_the_guard(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same fail-open contract as every other best-effort log call in
        `cmd_guard` — a crash in the underlying event-log write must never
        turn a real deny into a silent allow (`_log_guard_denied`'s own
        try/except must swallow it, same pattern as
        `TestNotifyLeadOfGuardBlock.test_notify_failure_does_not_break_the_guard`
        mocking `_hook_request` rather than the safe wrapper around it)."""
        from agent_takkub import orchestrator_text

        def boom(*_a, **_kw):
            raise RuntimeError("disk full")

        monkeypatch.setattr(orchestrator_text, "_log_event", boom)
        _run(monkeypatch, _payload("taskkill /F /T /IM node.exe"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)
        assert resp["exit_code"] == 2


class TestCliDispatch:
    def test_guard_is_registered_and_not_lead_only(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every teammate pane has to be able to run it — a lead-only gate
        would make the guard fail open for exactly the roles it exists for."""
        assert "_guard" not in cli.LEAD_ONLY_COMMANDS
        monkeypatch.setenv("TAKKUB_ROLE", "backend")
        assert cli._enforce_role_gate("_guard") is None

    def test_main_returns_exit_code_2_on_deny(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """End-to-end through argparse: the block has to survive dispatch."""
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")
        assert cli.main(["_guard"]) == 2

    def test_main_returns_zero_when_allowed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _run(monkeypatch, _payload("npm test"), TAKKUB_ROLE="backend")
        assert cli.main(["_guard"]) == 0


class TestNotifyLeadOfGuardBlock:
    """#400/#399: a `host_network` or `git_lead_only:commit` denial fires a
    best-effort notice to Lead (via the existing `progress` IPC path) — the
    blocked pane's own stderr reason isn't enough for these two: #400 because
    the user can lose internet with zero warning, #399 because the fix is
    often a Lead-side re-assign with `--isolation worktree`."""

    @pytest.fixture(autouse=True)
    def _capture_hook_requests(self, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
        sent: list[dict] = []
        monkeypatch.setattr(cli, "_hook_request", lambda payload, **_kw: sent.append(payload))
        return sent

    def test_host_network_block_notifies_lead(
        self, monkeypatch: pytest.MonkeyPatch, _capture_hook_requests: list[dict]
    ) -> None:
        _run(monkeypatch, _payload("netsh wlan connect name=Guest"), TAKKUB_ROLE="backend")
        cli.cmd_guard(None)
        assert len(_capture_hook_requests) == 1
        sent = _capture_hook_requests[0]
        assert sent["cmd"] == "progress"
        assert sent["from"] == "backend"
        assert "host_network" in sent["note"]

    def test_git_commit_block_notifies_lead(
        self, monkeypatch: pytest.MonkeyPatch, _capture_hook_requests: list[dict]
    ) -> None:
        _run(monkeypatch, _payload('git commit -m "x"'), TAKKUB_ROLE="backend")
        cli.cmd_guard(None)
        assert len(_capture_hook_requests) == 1
        assert _capture_hook_requests[0]["cmd"] == "progress"
        assert "git_lead_only:commit" in _capture_hook_requests[0]["note"]

    def test_git_push_block_does_not_notify_lead(
        self, monkeypatch: pytest.MonkeyPatch, _capture_hook_requests: list[dict]
    ) -> None:
        """Only the commit carve-out confusion (#399) warrants a notice —
        push/rebase/etc. have no worktree alternative to point Lead at."""
        _run(monkeypatch, _payload("git push"), TAKKUB_ROLE="backend")
        cli.cmd_guard(None)
        assert _capture_hook_requests == []

    def test_browser_driver_block_does_not_notify_lead(
        self, monkeypatch: pytest.MonkeyPatch, _capture_hook_requests: list[dict]
    ) -> None:
        """Low-severity denials stay pane-local — no IPC noise for Lead."""
        _run(monkeypatch, _payload("npx --yes playwright"), TAKKUB_ROLE="backend")
        cli.cmd_guard(None)
        assert _capture_hook_requests == []

    def test_allowed_command_does_not_notify_lead(
        self, monkeypatch: pytest.MonkeyPatch, _capture_hook_requests: list[dict]
    ) -> None:
        _run(monkeypatch, _payload("npm test"), TAKKUB_ROLE="backend")
        cli.cmd_guard(None)
        assert _capture_hook_requests == []

    def test_notify_failure_does_not_break_the_guard(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A crash in the best-effort notice must never turn a guard block
        into a guard crash (fail-open contract, same as every other layer
        in cmd_guard)."""

        def boom(*_a, **_kw):
            raise RuntimeError("orchestrator unreachable")

        monkeypatch.setattr(cli, "_hook_request", boom)
        _run(monkeypatch, _payload("netsh wlan connect name=Guest"), TAKKUB_ROLE="backend")

        resp = cli.cmd_guard(None)
        assert resp["exit_code"] == 2
