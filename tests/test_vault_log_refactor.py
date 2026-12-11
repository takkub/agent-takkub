"""Session-note regression tests (local files): no wikilink in the log body,
near-duplicate done notes suppressed, durable-fact filter. The Obsidian vault
mirror these once covered was removed in 2.3.0."""

from __future__ import annotations

import pathlib
from datetime import datetime

import pytest

from agent_takkub.orchestrator import Orchestrator
from agent_takkub.vault_mirror import (
    _DEDUP_HASHES,
    _is_dedup_note,
    _is_durable_fact,
    _render_decision_note,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

TEST_PROJECT = "agent-takkub"


# ---------------------------------------------------------------------------
# 1. Writer places files in 99-Logs/sessions/<project>/
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 2. No false wikilink backlink in log body
# ---------------------------------------------------------------------------


class TestNoFalseBacklink:
    def test_render_decision_note_has_no_wikilink(self) -> None:
        body = _render_decision_note(
            "agent-takkub", "backend", "added /login endpoint with JWT", datetime.now()
        )
        assert "[[01-Projects/" not in body, "log body must not contain wikilink backlink"

    def test_frontmatter_project_still_present(self) -> None:
        body = _render_decision_note(
            "myprojx", "frontend", "redesigned login page layout flow", datetime.now()
        )
        assert "project: myprojx" in body, "frontmatter project: key must remain for Dataview"

    def test_end_session_body_has_no_wikilink(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("agent_takkub.orchestrator.RUNTIME_DIR", tmp_path / "runtime")

        orch = Orchestrator.__new__(Orchestrator)
        orch._resolve_project = lambda p: TEST_PROJECT
        orch._project_panes = lambda p: {}

        ok, _ = orch.end_session(project=TEST_PROJECT, note="checking no backlink in lead body")
        assert ok is True

        today = datetime.now().strftime("%Y-%m-%d")
        local_dir = tmp_path / "runtime" / "sessions" / today / TEST_PROJECT
        files = list(local_dir.glob("lead-*.md"))
        assert files
        body = files[0].read_text(encoding="utf-8")
        assert "[[01-Projects/" not in body


# ---------------------------------------------------------------------------
# 3. Prune: retention + keep-last-5
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 4. Junk dedup: identical first-line suppressed
# ---------------------------------------------------------------------------


class TestDedupNote:
    def setup_method(self) -> None:
        _DEDUP_HASHES.clear()

    def test_first_call_not_dedup(self) -> None:
        assert _is_dedup_note("proj", "backend", "added /login endpoint JWT auth") is False

    def test_second_identical_first_line_is_dedup(self) -> None:
        note = "added /login endpoint with JWT auth flow"
        _is_dedup_note("proj", "backend", note)  # prime
        assert _is_dedup_note("proj", "backend", note) is True

    def test_different_project_not_dedup(self) -> None:
        note = "added /login endpoint JWT tests and coverage"
        _is_dedup_note("proj-a", "backend", note)
        assert _is_dedup_note("proj-b", "backend", note) is False

    def test_different_role_not_dedup(self) -> None:
        note = "added /login endpoint frontend form submission"
        _is_dedup_note("proj", "backend", note)
        assert _is_dedup_note("proj", "frontend", note) is False

    def test_different_first_line_not_dedup(self) -> None:
        _is_dedup_note("proj", "backend", "added /login endpoint with auth")
        assert _is_dedup_note("proj", "backend", "added /logout endpoint cleanup") is False

    def test_same_status_line_different_body_not_dedup(self) -> None:
        """#935: the structured report always opens with the same STATUS
        line — a later done with a different body must keep its report."""
        _is_dedup_note("proj", "devops", "STATUS: done [skill: x]\nCHANGED: rebuilt api")
        assert (
            _is_dedup_note("proj", "devops", "STATUS: done [skill: x]\nCHANGED: cleanup") is False
        )

    def test_identical_note_outside_window_not_dedup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clock = [1000.0]
        monkeypatch.setattr("agent_takkub.vault_mirror.time.time", lambda: clock[0])
        _is_dedup_note("proj", "devops", "STATUS: done\nCHANGED: same")
        clock[0] += 600
        assert _is_dedup_note("proj", "devops", "STATUS: done\nCHANGED: same") is False


# ---------------------------------------------------------------------------
# 5. Obsidian graph filter
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 6. Phase B — Distill layer
# ---------------------------------------------------------------------------

_DURABLE_NOTE = "fix: root cause was race condition in pane spawn event loop"
_ARCH_NOTE = "decision: use PaneRegistry dataclass — better testability than raw dicts"
_NOISE_NOTE = "all tests passed and build completed successfully"
_NOW = datetime(2026, 6, 22, 12, 0, 0)


class TestIsDurableFact:
    def test_bug_fix_note_is_durable(self) -> None:
        assert _is_durable_fact(_DURABLE_NOTE) is True

    def test_decision_note_is_durable(self) -> None:
        assert _is_durable_fact(_ARCH_NOTE) is True

    def test_pattern_note_is_durable(self) -> None:
        assert (
            _is_durable_fact("refactor: extract spawn engine into separate mixin pattern") is True
        )

    def test_noise_note_is_not_durable(self) -> None:
        assert _is_durable_fact(_NOISE_NOTE) is False

    def test_short_status_not_durable(self) -> None:
        assert _is_durable_fact("ok done appended") is False

    def test_thai_bug_signal_is_durable(self) -> None:
        assert _is_durable_fact("แก้ ปัญหา pane ไม่ close เมื่อ session จบ") is True
