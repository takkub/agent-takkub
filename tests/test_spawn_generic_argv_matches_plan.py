"""Characterization test (issue #347): proves
`core.providers.plan.assemble_generic_argv` reproduces, byte for byte, the
argv `spawn_engine.py`'s LIVE generic (non-claude) branch actually builds
today — not a hand-transcribed approximation of it.

Same shape as `test_spawn_claude_argv_matches_claude_plan.py` (Wave A):
spawns a REAL `Orchestrator.spawn()` for a codex pane (only `PtySession` is
mocked, to capture the argv instead of executing a real ConPTY launch),
captures the argv the live branch actually passed to `session.spawn()`, and
asserts it equals `assemble_generic_argv()` called with the same
caller-resolved pieces (model/mcp/resume pinned via monkeypatch so both
sides start from identical resolved values). Effort comes from codex's own
tier default (unpatched) — same as `test_spawn_codex_argv.py`'s existing
assertions.

This test does not require `spawn_engine.py` to call `assemble_generic_argv`
to be meaningful — it independently re-derives both sides and asserts
equality, so it fails the moment the two drift. Wave A's report (§9 Q2)
flagged this as the open gap on the generic side; this closes it before the
wiring step (§8/§9) touches the branch.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication

from agent_takkub.core.providers.plan import assemble_generic_argv
from agent_takkub.orchestrator import Orchestrator

TEST_PROJECT = "genericargvplantest"
FAKE_MCP_ARGV = ["-c", 'mcp_servers.demo.command="node"']
RESUME_UUID = "fixed-resume-uuid-1"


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


def _make_codex_pane() -> MagicMock:
    pane = MagicMock()
    pane.role = MagicMock()
    pane.role.name = "codex"
    pane.session = None
    pane.state = "empty"
    pane._transcript_path = None
    return pane


def _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path) -> tuple[list[str], str]:
    from agent_takkub import shared_dev_tools as sdt
    from agent_takkub.provider_config import CODEX

    orch = _make_orchestrator(qapp, monkeypatch)
    pane = _make_codex_pane()
    orch._panes_by_project[TEST_PROJECT] = {"codex": pane}

    # Isolate from the real dev machine's runtime/shared-mcp.json +
    # ~/.takkub/pane-tools.json (#100) — same isolation
    # test_spawn_codex_argv.py uses, so MCP injection here is deterministic
    # rather than machine-dependent.
    monkeypatch.setattr(sdt, "SHARED_MCP_FILE", tmp_path / "shared-mcp.json")

    pty_spawn_calls: list[dict] = []

    with (
        patch.object(orch, "_is_spawn_blocked", return_value=False),
        patch.object(orch, "_final_gate_clear", return_value=True),
        patch("agent_takkub.orchestrator.PtySession") as mock_pty_cls,
        patch("agent_takkub.orchestrator.QTimer.singleShot"),
        patch("agent_takkub.orchestrator._build_pane_env", return_value={}),
        patch("agent_takkub.spawn_engine.sys.platform", "win32"),
        patch("agent_takkub.provider_config.effective_provider_for", return_value=CODEX),
        patch("agent_takkub.codex_helper.find_codex_executable", return_value="codex"),
        patch("agent_takkub.codex_agents_md.ensure_agents_md", return_value=(True, "written")),
        patch("agent_takkub.orchestrator.inject_user_profile_env"),
        # Force a real --model flag into the argv (default test env has no
        # role/provider model configured, which would leave model_argv empty
        # and under-exercise the piece this test exists to guard).
        patch("agent_takkub.provider_models.model_for", return_value="gpt-5-codex"),
        patch("agent_takkub.mcp_bridge._codex_resolved_mcp_names", return_value=["demo"]),
        patch("agent_takkub.mcp_bridge.mcp_argv_for_provider", return_value=FAKE_MCP_ARGV),
        patch("agent_takkub.mcp_bridge.describe_mcp_handshake", return_value={}),
        # Resume: real cwd/JSONL validation is orthogonal to this test's
        # purpose (argv-order equivalence) — pin it to "valid" so
        # resume_argv is non-empty, same reasoning claude's characterization
        # test pins the session-id uuid.
        patch("agent_takkub.spawn_engine._resume_uuid_matches_provider_cwd", return_value=True),
    ):
        mock_pty = MagicMock()
        mock_pty.spawn.side_effect = lambda **kw: pty_spawn_calls.append(kw)
        mock_pty_cls.return_value = mock_pty
        pane.attach_session = MagicMock()

        ok, msg = orch.spawn("codex", project=TEST_PROJECT, resume_uuid=RESUME_UUID)

    assert ok is True, msg
    assert pty_spawn_calls, "PtySession.spawn was not called"
    assert pty_spawn_calls[0]["env"]["NoDefaultCurrentDirectoryInExePath"] == "1"
    return pty_spawn_calls[0]["argv"], pty_spawn_calls[0]["cwd"]


def test_assemble_generic_argv_reproduces_live_branch_argv(qapp, monkeypatch, tmp_path):
    from agent_takkub.provider_secret_hooks import _CODEX_GUARD_HASH

    real_argv, spawn_cwd = _spawn_codex_and_capture_argv(qapp, monkeypatch, tmp_path)
    hook_path = (tmp_path / "provider-hooks" / "codex" / "hooks.json").resolve()

    # #961: the teammate cheatsheet rides in argv, not in an AGENTS.md.
    instr = [a for a in real_argv if a.startswith("developer_instructions=")]
    assert len(instr) == 1, real_argv
    # #964: first line is this pane's session marker, then the cheatsheet.
    assert instr[0].startswith("developer_instructions='''<!-- takkub-pane-session: ")
    assert "-->\n# agent-takkub Teammate" in instr[0]

    reassembled = assemble_generic_argv(
        "codex",
        provider_id="codex",
        cwd=spawn_cwd,
        autonomy_argv=[
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
            "-c",
            "check_for_update_on_startup=false",  # #990
            "-c",
            f"hooks.state={{ '{hook_path}:pre_tool_use:0:0' = "
            f"{{ trusted_hash = '{_CODEX_GUARD_HASH}' }} }}",
        ],
        model_argv=["--model", "gpt-5-codex"],
        effort_argv=["-c", "model_reasoning_effort=high"],
        mcp_argv=FAKE_MCP_ARGV,
        instruction_argv=["-c", instr[0]],
        project_scope_argv=[],
        resume_argv=["resume", RESUME_UUID],
    )

    assert real_argv == reassembled, (
        f"assemble_generic_argv() drifted from the live generic branch's real argv.\n"
        f"live:        {real_argv}\n"
        f"reassembled: {reassembled}"
    )


def _assign_codex_and_capture_paste(
    qapp, monkeypatch, tmp_path, *, ensure_agents_md_return: tuple[bool, str]
) -> str:
    """Same generic-codex fresh-spawn scaffolding as
    `_spawn_codex_and_capture_argv`, but driven through `assign()` (not a
    bare `spawn()`) so the #621 M3 fallback — prepend the language directive
    to the delivered paste text when `ensure_agents_md` reports a user-owned
    AGENTS.md — is exercised end to end, same as a real Lead `takkub assign`
    onto a fresh codex pane would."""
    import dataclasses

    from agent_takkub import shared_dev_tools as sdt
    from agent_takkub.provider_config import CODEX
    from agent_takkub.provider_spec import PROVIDER_REGISTRY

    orch = _make_orchestrator(qapp, monkeypatch)
    pane = _make_codex_pane()
    orch._panes_by_project[TEST_PROJECT] = {"codex": pane}
    monkeypatch.setattr(sdt, "SHARED_MCP_FILE", tmp_path / "shared-mcp.json")
    # The AGENTS.md path and its user-owned fallback are what providers
    # without an instruction channel still use (#961) — exercise that.
    monkeypatch.setitem(
        PROVIDER_REGISTRY,
        "codex",
        dataclasses.replace(PROVIDER_REGISTRY["codex"], instruction_channel=None),
    )

    pty_spawn_calls: list[dict] = []

    with (
        patch.object(orch, "_is_spawn_blocked", return_value=False),
        patch.object(orch, "_final_gate_clear", return_value=True),
        patch("agent_takkub.orchestrator.PtySession") as mock_pty_cls,
        patch("agent_takkub.orchestrator.QTimer.singleShot"),
        patch("agent_takkub.orchestrator._build_pane_env", return_value={}),
        patch("agent_takkub.spawn_engine.sys.platform", "win32"),
        patch("agent_takkub.provider_config.effective_provider_for", return_value=CODEX),
        patch("agent_takkub.codex_helper.find_codex_executable", return_value="codex"),
        patch(
            "agent_takkub.codex_agents_md.ensure_agents_md",
            return_value=ensure_agents_md_return,
        ),
        patch("agent_takkub.spawn_engine._cwd_within_project", return_value=True),
        patch("agent_takkub.orchestrator.inject_user_profile_env"),
        patch("agent_takkub.provider_models.model_for", return_value="gpt-5-codex"),
        patch("agent_takkub.mcp_bridge._codex_resolved_mcp_names", return_value=["demo"]),
        patch("agent_takkub.mcp_bridge.mcp_argv_for_provider", return_value=FAKE_MCP_ARGV),
        patch("agent_takkub.mcp_bridge.describe_mcp_handshake", return_value={}),
        patch("agent_takkub.task_ledger.create_assignment", return_value=None),
        patch.object(orch, "_send_when_ready") as mock_send,
    ):
        mock_pty = MagicMock()
        mock_pty.spawn.side_effect = lambda **kw: pty_spawn_calls.append(kw)
        mock_pty_cls.return_value = mock_pty
        pane.attach_session = MagicMock()

        ok, msg = orch.assign(
            "codex",
            cwd=str(tmp_path),
            task="[ROLE: codex]\ndo the thing",
            project=TEST_PROJECT,
        )

    assert ok is True, msg
    assert pty_spawn_calls, "PtySession.spawn was not called"
    mock_send.assert_called_once()
    return mock_send.call_args.args[1]


def test_user_owned_agents_md_prepends_language_directive_to_delivered_paste(
    qapp, monkeypatch, tmp_path
):
    paste_text = _assign_codex_and_capture_paste(
        qapp, monkeypatch, tmp_path, ensure_agents_md_return=(False, "user-owned")
    )
    assert paste_text.startswith("[ภาษาที่ตอบ (#621)]")
    assert paste_text.count("ภาษาที่ตอบ (#621)") == 1


def test_managed_agents_md_does_not_duplicate_directive_in_delivered_paste(
    qapp, monkeypatch, tmp_path
):
    paste_text = _assign_codex_and_capture_paste(
        qapp, monkeypatch, tmp_path, ensure_agents_md_return=(True, "written")
    )
    # directive already lives in the AGENTS.md file ensure_agents_md just
    # wrote — the delivered paste must not carry a second copy.
    assert "ภาษาที่ตอบ (#621)" not in paste_text
