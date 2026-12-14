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
from argparse import Namespace

import pytest

from agent_takkub import cli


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


@pytest.mark.parametrize(
    ("provider", "payload", "decision_key"),
    [
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "head .env.prod"}}, ""),
        ("cursor", {"tool_name": "Read", "tool_input": {"path": "private/config"}}, "permission"),
        ("opencode", {"tool_name": "bash", "tool_input": {"command": "docker compose config"}}, ""),
        (
            "gemini",
            {
                "toolCall": {
                    "name": "read_file",
                    "args": {"Path": "deploy/targets/a/deploy.config.ps1"},
                }
            },
            "decision",
        ),
    ],
)
def test_native_credential_guard(monkeypatch, capsys, provider, payload, decision_key) -> None:
    monkeypatch.setattr(
        cli.config, "load_projects", lambda: {"projects": {"demo": {"secret_paths": ["private/*"]}}}
    )
    _run(monkeypatch, "\ufeff" + json.dumps(payload), TAKKUB_ROLE="qa", TAKKUB_PROJECT="demo")
    exit_code = cli.main(["_secret-guard", provider])
    out = capsys.readouterr()
    if decision_key:
        assert exit_code == 0
        assert json.loads(out.out)[decision_key] == "deny"
    else:
        assert exit_code == 2
    _run(monkeypatch, payload)
    assert cli.cmd_secret_guard(Namespace(provider=provider)).get("exit_code", 0) == 0
    if decision_key:
        assert json.loads(capsys.readouterr().out)[decision_key] == "allow"


def test_native_credential_guard_preserves_user_hooks(monkeypatch, tmp_path) -> None:
    from agent_takkub import provider_secret_hooks

    path = tmp_path / ".cursor" / "hooks.json"
    monkeypatch.setattr(provider_secret_hooks, "_provider_hook_path", lambda *_: path)
    path.parent.mkdir()
    user_hook = {"command": "./user-hook"}
    path.write_text(
        json.dumps({"version": 1, "hooks": {"preToolUse": [user_hook]}}), encoding="utf-8"
    )
    for _ in range(2):
        provider_secret_hooks.register_secret_hooks("cursor", {}, "unused")
    registered = json.loads(path.read_text(encoding="utf-8"))["hooks"]["preToolUse"]
    assert registered == [
        user_hook,
        {"matcher": "^(Read|Shell)$", "command": "takkub _secret-guard cursor"},
    ]


def test_codex_guard_approval_is_scoped_to_the_exact_installed_hook(monkeypatch, tmp_path):
    import tomllib

    from agent_takkub import provider_secret_hooks

    path = tmp_path / "codex.home" / "hooks.json"
    path.parent.mkdir()
    foreign = {"matcher": "Bash", "hooks": [{"command": "takkub _secret-guard codex"}]}
    path.write_text(json.dumps({"hooks": {"PreToolUse": [foreign]}}), encoding="utf-8")
    config = path.with_name("config.toml")
    config.write_text('model = "custom"\n', encoding="utf-8")
    monkeypatch.setattr(provider_secret_hooks, "_provider_hook_path", lambda *_: path)
    for _ in range(2):
        flag, override = provider_secret_hooks.register_secret_hooks(
            "codex", {"CODEX_HOME": str(path.parent)}, "unused"
        )
        assert flag == "-c"
        state = tomllib.loads(override.replace("hooks.state=", "state=", 1))["state"]
        assert state == {
            f"{path.resolve()}:pre_tool_use:1:0": {
                "trusted_hash": provider_secret_hooks._CODEX_GUARD_HASH,
            },
        }
    assert json.loads(path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"] == [
        foreign,
        provider_secret_hooks._CODEX_GUARD,
    ]
    assert tomllib.loads(config.read_text(encoding="utf-8")) == {"model": "custom"}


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
