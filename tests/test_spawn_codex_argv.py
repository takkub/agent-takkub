"""Tests for codex spawn argv (issue #26 Mode B).

`-s workspace-write` blocks outbound network by default (per codex docs),
including loopback — and `takkub done` reports back over a loopback TCP
socket to the cockpit's cli_server. Without
`-c sandbox_workspace_write.network_access=true` that connect gets
sandboxed away, so codex finishes its task but can never call
`takkub done` and the pane hangs "working" forever.

These tests pin down:
  - macOS/Linux codex argv includes `-c sandbox_workspace_write.network_access=true`
  - Windows codex argv retains the bypass-sandbox escape hatch
  - every platform enforces an explicit empty MCP policy per session
"""

from __future__ import annotations

import os
import tomllib
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication

from agent_takkub.orchestrator import Orchestrator
from agent_takkub.provider_spec import PROVIDER_REGISTRY

TEST_PROJECT = "codexargvtest"


@pytest.fixture(scope="module")
def qapp() -> QCoreApplication:
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    return app


def _make_orchestrator(qapp, monkeypatch):
    monkeypatch.setattr(
        Orchestrator,
        "_resolve_project",
        staticmethod(lambda p: p or TEST_PROJECT),
    )
    o = Orchestrator()
    o.shutdown_timers()
    return o


def _make_codex_pane(role: str = "codex"):
    pane = MagicMock()
    pane.role = MagicMock()
    pane.role.name = role
    pane.session = None
    pane.state = "empty"
    pane._transcript_path = None
    return pane


def _spawn_codex_and_capture_argv(
    qapp,
    monkeypatch,
    tmp_path,
    platform: str,
    *,
    role: str = "codex",
    allowed_mcps: list[str] | None = None,
    output_env: dict[str, str] | None = None,
    restricted_lead: bool | None = None,
):
    from agent_takkub import lead_enforcement
    from agent_takkub import pane_tools_policy as ptp
    from agent_takkub import shared_dev_tools as sdt
    from agent_takkub.provider_config import CODEX

    if restricted_lead is not None:
        monkeypatch.setattr(
            lead_enforcement, "lead_is_restricted", lambda _project: restricted_lead
        )

    orch = _make_orchestrator(qapp, monkeypatch)
    pane = _make_codex_pane(role)
    orch._panes_by_project[TEST_PROJECT] = {role: pane}

    # Isolate from the real dev machine's runtime/shared-mcp.json +
    # ~/.takkub/pane-tools.json (#100): without this, MCP injection would
    # pick up whatever the operator's own cockpit runtime happens to have on
    # disk, making argv assertions here flaky/machine-dependent. Missing
    # files == "no MCP policy anywhere" == the pre-#100 behaviour for tests
    # that don't care about MCP injection.
    monkeypatch.setattr(sdt, "SHARED_MCP_FILE", tmp_path / "shared-mcp.json")
    if allowed_mcps is not None:
        ptp.set_role_items("codex", "mcps", allowed_mcps)
        sdt.regen_role_variants()

    pty_spawn_calls = []

    with (
        patch.object(orch, "_is_spawn_blocked", return_value=False),
        patch.object(orch, "_final_gate_clear", return_value=True),
        patch("agent_takkub.orchestrator.PtySession") as mock_pty_cls,
        patch("agent_takkub.orchestrator.QTimer.singleShot"),
        patch("agent_takkub.orchestrator._build_pane_env", return_value=output_env or {}),
        patch("agent_takkub.orchestrator._build_lead_env", return_value=output_env or {}),
        patch("agent_takkub.spawn_engine.sys.platform", platform),
        patch(
            "agent_takkub.provider_config.effective_provider_for",
            return_value=CODEX,
        ),
        patch(
            "agent_takkub.codex_helper.find_codex_executable",
            return_value="codex",
        ),
        patch("agent_takkub.codex_agents_md.ensure_agents_md", return_value=(True, "planted")),
        patch("agent_takkub.orchestrator.inject_user_profile_env"),
        patch("agent_takkub.mcp_bridge._codex_resolved_mcp_names", return_value=[]),
    ):
        mock_pty = MagicMock()
        mock_pty.spawn.side_effect = lambda **kw: pty_spawn_calls.append(kw)
        mock_pty_cls.return_value = mock_pty
        pane.attach_session = MagicMock()

        ok, msg = orch.spawn(role, project=TEST_PROJECT)

    assert ok is True, msg
    assert pty_spawn_calls, "PtySession.spawn was not called"
    return pty_spawn_calls[0]["argv"]


def test_codex_spawn_skips_foreign_model_pin(qapp, monkeypatch, tmp_path):
    from agent_takkub import role_models

    role_models.set_model("qa", "codex", "claude-sonnet-5-5", project=TEST_PROJECT)
    argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "win32", role="qa")
    assert "claude-sonnet-5-5" not in argv
    assert "--model" not in argv


def _assert_windows_codex_trust_and_policy(argv):
    config_values = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "-c"]
    # #961: the pane cheatsheet (developer_instructions) is checked on its own.
    config_values = [v for v in config_values if not v.startswith("developer_instructions=")]
    # #990: the update-check opt-out rides with the autonomy flags, first.
    assert config_values[0] == "check_for_update_on_startup=false"
    assert config_values[1].startswith("hooks.state={ '")
    assert "hooks.json:pre_tool_use:0:0' = { trusted_hash = 'sha256:" in config_values[1]
    assert "--dangerously-bypass-hook-trust" not in argv
    config_values = config_values[2:]
    # #1092: exactly one `projects=` inline table — a second would replace it.
    assert config_values[0].startswith("projects={ '")
    assert config_values[0].endswith("' = { trust_level = 'trusted' } }")
    assert config_values[1:] == [
        "model_reasoning_effort=high",
        "mcp_servers={}",
        "features.plugins=false",
    ]


def test_windows_codex_trust_assertion_accepts_lowercase_host_path():
    _assert_windows_codex_trust_and_policy(
        [
            "codex",
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
            "-c",
            "check_for_update_on_startup=false",
            "-c",
            "hooks.state={ '/tmp/profile/hooks.json:pre_tool_use:0:0' = "
            "{ trusted_hash = 'sha256:fixture' } }",
            "-c",
            "projects={ '/tmp/project' = { trust_level = 'trusted' } }",
            "-c",
            "model_reasoning_effort=high",
            "-c",
            "mcp_servers={}",
            "-c",
            "features.plugins=false",
        ]
    )


def test_codex_trust_keeps_dotted_paths_out_of_the_config_key(tmp_path):
    """#1092/#1090: codex splits a `-c` key on every '.', and a second
    `-c projects=` replaces the first — one table, paths in the value only."""
    root = tmp_path / "john.t"
    cwd = root / "app.v2"
    cwd.mkdir(parents=True)
    quoted = tmp_path / "o'brien"

    argv = PROVIDER_REGISTRY["codex"].trust_argv(str(root), str(cwd), str(quoted))

    assert argv[0] == "-c" and len(argv) == 2
    key, value = argv[1].split("=", 1)
    assert key == "projects"
    assert '"' not in value  # survives the Windows codex.cmd shim
    projects = tomllib.loads(argv[1])["projects"]
    expected = {os.path.realpath(p) for p in (root, cwd)}
    assert set(projects) == expected | {p.lower() for p in expected}
    assert all(entry == {"trust_level": "trusted"} for entry in projects.values())
    assert PROVIDER_REGISTRY["codex"].trust_argv(str(quoted)) == ()


class TestCodexArgvNetworkAccess:
    @pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
    @pytest.mark.parametrize("role", ["codex", "lead"])
    def test_project_output_directories_are_writable(
        self, qapp, monkeypatch, tmp_path, platform, role
    ):
        artifacts = str(tmp_path / "central exports" / TEST_PROJECT)
        docs = str(tmp_path / "central docs" / TEST_PROJECT)
        argv = _spawn_codex_and_capture_argv(
            qapp,
            monkeypatch,
            tmp_path,
            platform,
            role=role,
            output_env={"TAKKUB_ARTIFACTS_DIR": artifacts, "TAKKUB_DOCS_DIR": docs},
        )
        add_dirs = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "--add-dir"]
        assert add_dirs == [artifacts, docs]

    def test_restricted_lead_spawns_without_os_sandbox(self, qapp, monkeypatch, tmp_path):
        """The Codex Lead OS sandbox was removed (2026-10-14): a restricted
        Lead gets the same autonomy argv as any Codex pane — no permission
        profile, no Windows sandbox setup, no boundary probes."""
        argv = _spawn_codex_and_capture_argv(
            qapp, monkeypatch, tmp_path, "win32", role="lead", restricted_lead=True
        )
        assert argv[:2] == ["codex", "--dangerously-bypass-approvals-and-sandbox"]
        assert not any("takkub_lead" in str(value) for value in argv)
        assert not any("windows.sandbox" in str(value) for value in argv)
        assert any("trust_level = 'trusted'" in str(value) for value in argv)

    def test_unrestricted_lead_keeps_legacy_argv(self, qapp, monkeypatch, tmp_path):
        argv = _spawn_codex_and_capture_argv(
            qapp, monkeypatch, tmp_path, "win32", role="lead", restricted_lead=False
        )
        assert argv[:4] == [
            "codex",
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
        ]

    def test_macos_codex_argv_opens_workspace_write_network(self, qapp, monkeypatch, tmp_path):
        argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "darwin")

        assert "-s" in argv and "workspace-write" in argv
        assert "-c" in argv
        idx = argv.index("-c")
        assert argv[idx + 1] == "sandbox_workspace_write.network_access=true"

    def test_linux_codex_argv_opens_workspace_write_network(self, qapp, monkeypatch, tmp_path):
        argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "linux")

        assert "-c" in argv
        idx = argv.index("-c")
        assert argv[idx + 1] == "sandbox_workspace_write.network_access=true"

    def test_windows_codex_argv_preserves_bypass_sandbox(self, qapp, monkeypatch, tmp_path):
        argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "win32")

        assert argv[:2] == ["codex", "--dangerously-bypass-approvals-and-sandbox"]
        # `--disable apps` (#283): codex's built-in codex_apps MCP paints
        # "esc to interrupt" for minutes while its composer is already usable,
        # which is codex_spec's own ready blocker — measured ready 388s -> 0s
        # with it off. Part of autonomy_flags, so it lands right after the
        # sandbox flag.
        assert argv[:4] == [
            "codex",
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
        ]
        _assert_windows_codex_trust_and_policy(argv)

    def test_provider_declares_exact_session_resume_contract(self) -> None:
        from agent_takkub.provider_spec import PROVIDER_REGISTRY

        spec = PROVIDER_REGISTRY["codex"]
        assert spec.supports_resume is True
        assert spec.session_resume_flag == "resume"


class TestCodexArgvMcpDeny:
    @pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
    def test_explicit_empty_policy_disables_config_and_plugin_mcps(
        self, qapp, monkeypatch, tmp_path, platform
    ):
        argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, platform)
        config_values = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "-c"]

        assert "mcp_servers={}" in config_values
        assert "features.plugins=false" in config_values
        assert not any(value.startswith("mcp_servers.") for value in config_values)


class TestCodexArgvMcpInjection:
    """Issue #100: codex's native `-c mcp_servers.<name>.<key>=…` per-session
    overrides, resolved from the exact same role→MCP policy claude's
    `--mcp-config` uses."""

    def _write_shared_mcp(self, tmp_path):
        import json

        cfg = {
            "mcpServers": {
                "demo": {
                    "type": "stdio",
                    "command": "node",
                    "args": ["-e", "1"],
                    "env": {"FOO": "bar"},
                }
            }
        }
        (tmp_path / "shared-mcp.json").write_text(json.dumps(cfg), encoding="utf-8")

    def test_windows_codex_argv_gets_mcp_overrides(self, qapp, monkeypatch, tmp_path):
        self._write_shared_mcp(tmp_path)
        argv = _spawn_codex_and_capture_argv(
            qapp,
            monkeypatch,
            tmp_path,
            "win32",
            allowed_mcps=["demo"],
        )

        assert argv[:2] == ["codex", "--dangerously-bypass-approvals-and-sandbox"]
        assert "-c" in argv
        assert 'mcp_servers.demo.command="node"' in argv
        assert 'mcp_servers.demo.args=["-e","1"]' in argv
        assert 'mcp_servers.demo.env={FOO="bar"}' in argv

    def test_no_shared_mcp_file_still_blocks_inherited_mcps(self, qapp, monkeypatch, tmp_path):
        # tmp_path/shared-mcp.json is never written; the built-in Codex policy
        # must still block MCPs inherited from Codex's own configuration.
        argv = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "win32")

        assert argv[:4] == [
            "codex",
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
        ]
        _assert_windows_codex_trust_and_policy(argv)
        assert not any(str(arg).startswith("mcp_servers.") for arg in argv)


class TestMcpHandshakeLogging:
    """#304 point 2: spawn_engine logs an `mcp_handshake_argv` event with
    what actually made it into a pane's argv at spawn time — evidence for
    `takkub doctor --pane`, not a live connection probe (unobservable from
    here, see mcp_bridge.describe_mcp_handshake's docstring)."""

    def test_codex_spawn_logs_handshake_event(self, qapp, monkeypatch, tmp_path):
        import json

        events: list[tuple[str, dict]] = []
        # spawn() resolves `_log_event` via `_from_orch("_log_event")`
        # (respects mock.patch on the orchestrator module's re-export) —
        # patching spawn_engine's own binding directly would miss it.
        monkeypatch.setattr(
            "agent_takkub.orchestrator._log_event",
            lambda event, **kw: events.append((event, kw)),
        )
        cfg = {"mcpServers": {"demo": {"type": "stdio", "command": "node", "args": []}}}
        (tmp_path / "shared-mcp.json").write_text(json.dumps(cfg), encoding="utf-8")

        _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "win32", allowed_mcps=["demo"])

        handshakes = [kw for name, kw in events if name == "mcp_handshake_argv"]
        assert len(handshakes) == 1
        info = handshakes[0]
        assert info["provider"] == "codex"
        assert info["role"] == "codex"
        assert info["base_role"] == "codex"
        assert info["shard"] is None
        assert info["has_mcp_config"] is True
        assert info["server_names"] == ["demo"]

    def test_codex_spawn_with_no_policy_logs_no_mcp_config(self, qapp, monkeypatch, tmp_path):
        events: list[tuple[str, dict]] = []
        # spawn() resolves `_log_event` via `_from_orch("_log_event")`
        # (respects mock.patch on the orchestrator module's re-export) —
        # patching spawn_engine's own binding directly would miss it.
        monkeypatch.setattr(
            "agent_takkub.orchestrator._log_event",
            lambda event, **kw: events.append((event, kw)),
        )

        _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path, "win32")

        handshakes = [kw for name, kw in events if name == "mcp_handshake_argv"]
        assert len(handshakes) == 1
        assert handshakes[0]["has_mcp_config"] is False
        assert handshakes[0]["server_names"] == []
