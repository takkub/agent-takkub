"""#763: a long Thai task pasted into codex sat unsubmitted in the composer
while `takkub status` said "working". Two gaps: the composer-presence check
never matched inline Thai text (payload-head ESC[200~ + pyte dropping combining
marks), and the display state trusted the dispatch ledger."""

import types

from agent_takkub.orchestrator import Orchestrator
from agent_takkub.orchestrator_text import _paste_payload
from agent_takkub.pty_session import _input_has_content

TASK = "ใบงานทดสอบ: อ่านไฟล์ README แล้วสรุปเป็นภาษาไทยสั้นๆ " * 20


def test_inline_thai_draft_matches_despite_dropped_marks_and_paste_prefix():
    # what pyte shows for codex's composer: ์ ็ ั dropped
    region = "› ใบงานทดสอบ: อ่านไฟล README แล้วสรุปเปนภาษาไทยสนๆ".lower()
    assert _input_has_content(region, _paste_payload(TASK)[:120])


def test_idle_composer_is_not_pending():
    assert not _input_has_content("› ask codex to do anything", _paste_payload(TASK)[:120])


class _Sess:
    def __init__(self, pending, busy=False, quiet=30.0):
        self._p, self._b, self._q = pending, busy, quiet

    def shows_pending_input(self, fragment=""):
        return self._p

    def shows_busy_marker(self, provider=None):
        return self._b

    def seconds_since_output(self):
        return self._q

    def account_pending_reason(self, p):
        return None

    def auth_failure_reason(self, p):
        return None

    def tool_running_marker(self, p):
        return None

    def shows_boot_phase_marker(self, **kw):
        return False


def _display(sess):
    pane = types.SimpleNamespace(
        state="working", session=sess, model=types.SimpleNamespace(provider_name="codex")
    )
    return Orchestrator._derive_display_state(object(), pane, "working", False)


def test_working_with_stuck_draft_is_not_reported_working():
    assert _display(_Sess(pending=True)) == "stuck:composer"


def test_working_with_busy_marker_or_recent_output_or_empty_composer_unchanged():
    assert _display(_Sess(pending=True, busy=True)) == "working"
    assert _display(_Sess(pending=True, quiet=1.0)) == "working"
    assert _display(_Sess(pending=False)) == "working"


# ── #1121: claude's queued-message hint is not a stuck draft ────────────────
_DIV = "─" * 60
_FOOT = "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt"
_MSG = '[lead → qa] [ข้อความถึง qa] อ่านไฟล์นี้: "C:/x/114302803670-qa.md"'


def _region(*rows):
    return "\n".join(rows).lower()


def test_queued_hint_is_not_pending_input():
    # live qa pane, 2026-12-20 11:43: message queued mid-turn, then reported
    # send-stuck and hit with seven more Enters.
    region = _region(_DIV, "❯ Press up to edit queued messages", _DIV, _FOOT)
    assert not _input_has_content(region, _MSG)
    assert not _input_has_content(region, "", glyph_only=True)


def test_queued_echo_above_the_hint_is_not_a_stuck_draft():
    region = _region(f"❯ {_MSG}", "", _DIV, "❯ Press up to edit queued messages", _DIV, _FOOT)
    assert not _input_has_content(region, _MSG)


def test_real_draft_in_a_busy_claude_composer_still_reads_pending():
    region = _region(_DIV, f"❯ {_MSG}", "  (file-read tool)", _DIV, _FOOT)
    assert _input_has_content(region, _MSG)
    assert _input_has_content(region, "", glyph_only=True)


# ── #1121: a typed message longer than a few words waits before Enter ───────
def test_long_typed_message_waits_the_paste_delay_before_enter():
    from agent_takkub.orchestrator_text import (
        _PASTE_ENTER_DELAY_MS,
        _TYPING_ENTER_DELAY_MS,
        _enter_delay_ms,
    )

    # live codex 0.179: 100-125 typed chars + Enter after 200 ms = newline, not submit
    assert _enter_delay_ms("x" * 100) == _PASTE_ENTER_DELAY_MS
    assert _enter_delay_ms("/compact") == _TYPING_ENTER_DELAY_MS
    assert _enter_delay_ms("ok") == _TYPING_ENTER_DELAY_MS
