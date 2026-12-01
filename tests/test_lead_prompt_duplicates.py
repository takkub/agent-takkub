"""A claude Lead's system prompt carried three things twice or for nobody.

Measured on prod Leads, 2026-12-01 (first request 83-90k tokens):
  * the project's own CLAUDE.md, which Claude Code loads from the Lead's cwd
    itself (2,651 tokens on one Lead, ~6,200 on another);
  * the cockpit CLAUDE.md section for people developing the cockpit, in every
    other project's Lead (1,147 tokens);
  * the learned-skill index with description and file path per skill, when all
    43 of 43 skills were also in Claude Code's native skill list (2,873 tokens).
"""

from __future__ import annotations

from pathlib import Path

from agent_takkub import lead_context, lead_readiness


def test_claude_lead_prompt_does_not_repeat_the_cwd_claude_md(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("# rules\nPROJECT-ONLY-RULE-7731\n", encoding="utf-8")
    claude = lead_readiness.prepare("default", "claude", str(tmp_path))
    codex = lead_readiness.prepare("default", "codex", str(tmp_path))

    claude_docs, claude_rev = lead_readiness.docs_for_system_prompt(claude)
    codex_docs, _ = lead_readiness.docs_for_system_prompt(codex)

    assert "PROJECT-ONLY-RULE-7731" not in claude_docs
    # A provider that does not load CLAUDE.md by itself still gets it.
    assert "PROJECT-ONLY-RULE-7731" in codex_docs
    # The other required docs are still delivered to claude.
    assert "## Required policy:" in claude_docs

    # ...and the file is still part of the policy revision: editing it is a
    # policy change even though its text is not embedded.
    (tmp_path / "CLAUDE.md").write_text("# rules\nCHANGED\n", encoding="utf-8")
    again = lead_readiness.prepare("default", "claude", str(tmp_path))
    assert lead_readiness.docs_for_system_prompt(again)[1] != claude_rev


def test_cockpit_developer_section_is_dropped_for_other_projects() -> None:
    cockpit_md = (lead_context.ASSETS_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert lead_context._COCKPIT_DEV_HEADING in cockpit_md, "heading renamed — update the marker"

    trimmed = lead_context._without_cockpit_dev_section(cockpit_md)

    assert lead_context._COCKPIT_DEV_HEADING not in trimmed
    assert "รวบ merge ทุก worktree" not in trimmed
    # The rules for every role, right above it, stay.
    assert "## กฎที่ใช้กับทุก role" in trimmed
    assert "TAKKUB_ARTIFACTS_DIR" in trimmed


def test_text_without_the_section_is_returned_unchanged() -> None:
    assert (
        lead_context._without_cockpit_dev_section("# x\n\n## other\nbody\n")
        == "# x\n\n## other\nbody\n"
    )
