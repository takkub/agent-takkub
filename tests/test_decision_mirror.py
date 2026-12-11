"""Tests for the decision-note mirror —
`_render_decision_note`, the two helpers behind orchestrator's
mirror-to-Obsidian behaviour on `takkub done`.

The mirror is best-effort and silently degrades when no vault is
configured, so the unit tests have to pin three things explicitly:
  - the vault probe ignores stray empty dirs at the default path
  - the override env var beats the default
  - the rendered body matches the local log byte-for-byte (so the
    two copies stay in sync without a separate template).
"""

from __future__ import annotations

import datetime as dt

from agent_takkub.orchestrator import (
    _is_junk_note,
    _is_junk_project,
    _render_decision_note,
)


class TestRenderDecisionNote:
    def test_body_includes_role_project_and_note(self) -> None:
        now = dt.datetime(2026, 5, 17, 14, 30, 45)
        body = _render_decision_note("agent-takkub", "backend", "added /login endpoint to API", now)
        assert "backend done" in body
        # Log body no longer carries the false wikilink — project lives in
        # frontmatter (Dataview-readable) but not as a graph backlink.
        assert "[[01-Projects/agent-takkub" not in body
        assert "added /login endpoint to API" in body

    def test_body_has_frontmatter_tags_for_dataview(self) -> None:
        now = dt.datetime(2026, 5, 17, 14, 30, 45)
        body = _render_decision_note("agent-takkub", "backend", "added /login endpoint to API", now)
        # YAML frontmatter at the top — Dataview reads these fields.
        assert body.startswith("---\n")
        assert "role: backend" in body
        assert "project: agent-takkub" in body
        assert "date: 2026-05-17T14:30:45" in body
        assert "tags: [session, backend, agent-takkub]" in body

    def test_body_uses_iso_seconds_timestamp(self) -> None:
        now = dt.datetime(2026, 5, 17, 14, 30, 45)
        body = _render_decision_note("p", "r", "long enough note body", now)
        assert "2026-05-17T14:30:45" in body
        # No microseconds — the format is `isoformat(timespec='seconds')`.
        assert ".000000" not in body

    def test_failed_flag_stamps_outcome_frontmatter(self) -> None:
        """#448: `failed=True` must stamp an `outcome: failed` frontmatter
        line so `lead_context._recent_session_brief` can tell a real failure
        (a synthetic boot-timeout close included) apart from finished work."""
        now = dt.datetime(2026, 5, 17, 14, 30, 45)
        body = _render_decision_note("p", "r", "long enough note body", now, failed=True)
        assert "outcome: failed" in body

    def test_ordinary_note_has_no_outcome_line(self) -> None:
        now = dt.datetime(2026, 5, 17, 14, 30, 45)
        body = _render_decision_note("p", "r", "long enough note body", now)
        assert "outcome:" not in body

    def test_note_is_stripped_of_outer_whitespace(self) -> None:
        # `takkub done "  text  "` shouldn't produce a body with leading
        # or trailing blank lines around the note block — those break
        # the section parser used by some downstream wiki tools.
        body = _render_decision_note("p", "r", "  long enough note body  ", dt.datetime.now())
        assert "## Note\n\nlong enough note body\n" in body

    def test_thai_unicode_survives(self) -> None:
        body = _render_decision_note("p", "r", "เสร็จแล้วครับ ทำ /login endpoint", dt.datetime.now())
        assert "เสร็จแล้วครับ" in body


class TestNoteScrub:
    """sec-w1 (review 2026-06-16): the note is agent-authored and written into a
    vault markdown file users `cat`. Scrub control/escape bytes, defuse a
    leading frontmatter delimiter, cap length — without changing a normal note."""

    def test_escape_bytes_stripped(self) -> None:
        body = _render_decision_note(
            "p", "r", "done \x1b[31mred\x9b2J and \x07bell — long enough note", dt.datetime.now()
        )
        assert "\x1b" not in body and "\x9b" not in body and "\x07" not in body
        assert "done" in body and "bell" in body

    def test_leading_frontmatter_dashes_defused(self) -> None:
        body = _render_decision_note(
            "p", "r", "---\nrole: evil\n---\nbody text here long", dt.datetime.now()
        )
        note_block = body.split("## Note\n\n", 1)[1]
        # Must not begin with a bare `---` line (would read as a YAML
        # frontmatter boundary); a zero-width space precedes it.
        assert not note_block.startswith("---")
        assert "​" in note_block

    def test_oversized_note_capped(self) -> None:
        body = _render_decision_note("p", "r", "x" * 20_000, dt.datetime.now())
        assert "truncated" in body
        assert len(body) < 12_000  # bounded — nowhere near 20k

    def test_normal_note_identical_to_strip(self) -> None:
        # Regression: a clean note renders exactly as before (note.strip()).
        body = _render_decision_note("p", "r", "  ทำ /login endpoint เสร็จแล้ว  ", dt.datetime.now())
        assert "## Note\n\nทำ /login endpoint เสร็จแล้ว\n" in body

    def test_headings_demoted_but_not_inside_code_fence(self) -> None:
        # review-1 N3: `# comment` inside ``` is shell, not a heading.
        note = "## STATUS\nok\n```bash\n# install deps\n## two\n```\n# after"
        body = _render_decision_note("p", "r", note, dt.datetime.now())
        sec = body.split("## Note\n\n", 1)[1]
        assert sec.startswith("### STATUS\nok\n```bash\n# install deps\n## two\n```\n### after")


class TestJunkFilters:
    """Notes / projects that look like throwaway stubs are dropped from
    the vault mirror so Obsidian's graph stays connected and meaningful.
    """

    def test_junk_note_matches_exact_list(self) -> None:
        for stub in ("ok", "wip", "done", "appended", "all green", "fixed", "."):
            assert _is_junk_note(stub) is True, stub

    def test_junk_note_is_case_and_whitespace_insensitive(self) -> None:
        assert _is_junk_note("  OK  ") is True
        assert _is_junk_note("Appended\n") is True

    def test_short_notes_are_junk(self) -> None:
        # < 15 chars → treated as throwaway, even if novel.
        assert _is_junk_note("hi there") is True
        assert _is_junk_note("oops") is True

    def test_substantive_note_passes(self) -> None:
        assert _is_junk_note("added /login endpoint with JWT") is False
        assert _is_junk_note("refactor: extract paste_payload helper") is False

    def test_junk_project_matches_known_prefixes(self) -> None:
        for proj in (
            "testproj",
            "test-vault",
            "tmp-experiment",
            "scratch-1",
            "playground",
        ):
            assert _is_junk_project(proj) is True, proj

    def test_real_project_passes(self) -> None:
        assert _is_junk_project("agent-takkub") is False
        assert _is_junk_project("pms") is False
        assert _is_junk_project("unirecon") is False

    def test_empty_project_is_junk(self) -> None:
        # An empty / None-ish project name shouldn't generate a session
        # file under `01-Projects/` (would land at `01-Projects//...`).
        assert _is_junk_project("") is True
        assert _is_junk_project("   ") is True
