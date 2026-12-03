"""agent-browser: env handed to browser panes, the guard, and the prose that
tells a pane which of the two browser tools to use."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent_takkub import agent_browser, browser_chrome, codex_agents_md, pane_guard

AGENTS_DIR = Path(__file__).parent.parent / ".claude" / "agents"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_browser.config, "DATA_HOME", tmp_path)
    monkeypatch.setattr(agent_browser.config, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.delenv(agent_browser.READY_ENV, raising=False)
    agent_browser._reset_ready_cache()
    yield
    agent_browser._reset_ready_cache()


def _make_ready(monkeypatch, chrome: str | None = "/opt/chrome"):
    binary = agent_browser.binary_path()
    binary.parent.mkdir(parents=True)
    binary.write_text("", encoding="utf-8")
    (agent_browser.install_dir() / agent_browser._MARKER).write_text("x", encoding="utf-8")
    monkeypatch.setattr(browser_chrome, "find_chrome_executable", lambda **_: chrome)


# ── prose ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", sorted(pane_guard.BROWSER_ROLES))
def test_browser_role_files_carry_the_tool_choice_rule(role: str) -> None:
    content = (AGENTS_DIR / f"{role}.md").read_text(encoding="utf-8")
    assert agent_browser.RULE_TEXT in content


def test_non_claude_agents_md_carries_the_same_rule() -> None:
    """Non-claude providers never see .claude/agents — AGENTS.md is their copy."""
    assert agent_browser.RULE_TEXT in codex_agents_md.TEAMMATE_INSTRUCTIONS


def test_rule_names_every_switch_condition() -> None:
    text = agent_browser.RULE_TEXT
    for needle in ("TAKKUB_AGENT_BROWSER", "Playwright MCP", "fails twice", "browser_run_code"):
        assert needle in text
    assert "never install either tool yourself" in text


# ── guard ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "cmd",
    [
        "agent-browser open http://localhost:3000",
        "npx --yes agent-browser open http://localhost:3000",
        "npm install -g agent-browser",
        "cd web && agent-browser snapshot -i",
    ],
)
def test_non_browser_role_is_denied(cmd: str) -> None:
    verdict = pane_guard.classify(cmd, "backend")
    assert not verdict.allowed
    assert verdict.rule.startswith("browser_driver:")


@pytest.mark.parametrize("role", ["qa", "qa#2", "frontend", "lead"])
def test_browser_roles_and_lead_may_run_it(role: str) -> None:
    assert pane_guard.classify("agent-browser open http://localhost:3000", role).allowed


def test_reading_about_it_is_not_running_it() -> None:
    assert pane_guard.classify("cat docs/lead/browser-tools.md", "backend").allowed


# ── env ──────────────────────────────────────────────────────────────────────
def test_session_name_is_safe_and_per_shard() -> None:
    assert agent_browser.session_name("shop", "qa#2") == "shop-qa-2"
    assert agent_browser.session_name("my shop/web", "qa") == "my-shop-web-qa"
    assert agent_browser.session_name(None, "lead") == "default-lead"
    assert agent_browser.session_name("shop", "qa#1") != agent_browser.session_name("shop", "qa#2")


def test_not_installed_leaves_the_pane_untouched() -> None:
    env = {"PATH": "/usr/bin"}
    agent_browser.apply_env(env, "qa", "qa", "shop")
    assert env == {"PATH": "/usr/bin"}


def test_ready_pane_gets_isolated_session(monkeypatch, tmp_path) -> None:
    _make_ready(monkeypatch)
    env = {"PATH": "/usr/bin", "TAKKUB_ARTIFACTS_DIR": str(tmp_path / "art")}
    agent_browser.apply_env(env, "qa", "qa#3", "shop")
    assert env[agent_browser.READY_ENV] == "1"
    assert env["PATH"].split(os.pathsep) == [str(agent_browser.bin_dir()), "/usr/bin"]
    assert env["AGENT_BROWSER_SESSION"] == "shop-qa-3"
    assert env["AGENT_BROWSER_NAMESPACE"] == agent_browser.pane_namespace("shop", "qa#3")
    assert env["AGENT_BROWSER_EXECUTABLE_PATH"] == "/opt/chrome"
    assert env["AGENT_BROWSER_IDLE_TIMEOUT_MS"] == "300000"
    assert env["AGENT_BROWSER_SCREENSHOT_DIR"] == str(tmp_path / "art" / "screenshots")


def test_lead_gets_it_other_roles_do_not(monkeypatch) -> None:
    _make_ready(monkeypatch)
    lead: dict[str, str] = {}
    agent_browser.apply_env(lead, "lead", "lead", "shop")
    assert lead.get(agent_browser.READY_ENV) == "1"
    backend = {"PATH": "/usr/bin"}
    agent_browser.apply_env(backend, "backend", "backend", "shop")
    assert backend == {"PATH": "/usr/bin"}


def test_inherited_ready_flag_never_leaks_to_a_pane_without_the_tool() -> None:
    env = {agent_browser.READY_ENV: "1"}
    agent_browser.apply_env(env, "backend", "backend", "shop")
    assert agent_browser.READY_ENV not in env


def test_no_chrome_means_playwright_mcp(monkeypatch) -> None:
    _make_ready(monkeypatch, chrome=None)
    env: dict[str, str] = {}
    agent_browser.apply_env(env, "qa", "qa", "shop")
    assert env == {}


def test_off_switch(monkeypatch) -> None:
    _make_ready(monkeypatch)
    monkeypatch.setenv(agent_browser.READY_ENV, "0")
    env: dict[str, str] = {}
    agent_browser.apply_env(env, "qa", "qa", "shop")
    assert env == {}
    assert agent_browser.ensure_installed() == (False, "disabled (TAKKUB_AGENT_BROWSER=0)")


def test_namespace_follows_the_cockpit_instance(monkeypatch, tmp_path) -> None:
    first = agent_browser.namespace()
    monkeypatch.setattr(agent_browser.config, "DATA_HOME", tmp_path / "other")
    assert agent_browser.namespace() != first


# ── install / cleanup never touch the machine from a test ────────────────────
def test_warm_is_skipped_in_tests(monkeypatch) -> None:
    monkeypatch.setenv("TAKKUB_SKIP_MCP_WARM", "1")
    monkeypatch.setattr(
        agent_browser, "ensure_installed", lambda: pytest.fail("install ran in a test")
    )
    agent_browser.warm_agent_browser()


def test_install_without_npm_reports_and_does_not_raise(monkeypatch) -> None:
    monkeypatch.setattr(agent_browser.shutil, "which", lambda _name: None)
    assert agent_browser.ensure_installed() == (False, "npm not found on PATH")


def test_close_session_is_a_noop_when_not_installed(monkeypatch) -> None:
    monkeypatch.setattr(agent_browser, "_run", lambda *a, **k: pytest.fail("spawned a process"))
    assert agent_browser.close_session("shop", "qa") is False


def test_close_session_only_closes_a_session_that_exists(monkeypatch) -> None:
    _make_ready(monkeypatch)
    calls: list[list[str]] = []

    listing = ["No active sessions\n"]

    def fake_run(argv, *, timeout, env=None):
        calls.append(argv[1:])
        return 0, listing[0]

    monkeypatch.setattr(agent_browser, "_run", fake_run)
    assert agent_browser.close_session("shop", "frontend") is False
    assert calls == [["session", "list"]]
    listing[0] = "Active sessions:\n  shop-qa\n"
    assert agent_browser.close_session("shop", "qa") is True
    assert calls[-1] == ["close", "--all"]
