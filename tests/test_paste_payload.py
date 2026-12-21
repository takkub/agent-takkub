"""Tests for `_paste_payload`, the bracketed-paste wrapper used by every
cockpit-driven write into a pane's PTY.

Short messages must pass through unchanged so single-keystroke prompts
feel like typing. Long messages must be wrapped with the standard
xterm bracketed-paste markers (`ESC [200~ ... ESC [201~`) so claude
code treats the whole payload as one atomic paste — without that
wrapping the head of long task specs gets lost when the pane is
mid-render at write time, which is the bug behind teammates
complaining about "ข้อความถูกตัดส่วนต้น".
"""

from __future__ import annotations

from agent_takkub.orchestrator import (
    _PASTE_END,
    _PASTE_ENTER_DELAY_MS,
    _PASTE_START,
    _TYPING_ENTER_DELAY_MS,
    BRACKETED_PASTE_THRESHOLD,
    _enter_delay_ms,
    _paste_payload,
)


class TestPastePayload:
    def test_short_message_is_unchanged(self) -> None:
        text = "hi"
        assert _paste_payload(text) == text

    def test_short_multiline_message_is_wrapped(self) -> None:
        # A raw LF is Enter at the TUI layer, so a short multi-line payload
        # used to submit at its first newline and arrive chopped (PR #149).
        text = "line1\nline2"
        wrapped = _paste_payload(text)
        assert wrapped.startswith(_PASTE_START)
        assert wrapped.endswith(_PASTE_END)
        assert text in wrapped

    def test_short_multiline_uses_paste_enter_delay(self) -> None:
        # The bracketed path also picks the slower enter delay — pinned here so
        # the +600 ms on short multi-line notices reads as intended, not drift.
        assert _enter_delay_ms(_paste_payload("a\nb")) == _PASTE_ENTER_DELAY_MS

    def test_threshold_minus_one_is_unchanged(self) -> None:
        text = "x" * (BRACKETED_PASTE_THRESHOLD - 1)
        assert _paste_payload(text) == text

    def test_threshold_exact_is_wrapped(self) -> None:
        text = "x" * BRACKETED_PASTE_THRESHOLD
        wrapped = _paste_payload(text)
        assert wrapped.startswith(_PASTE_START)
        assert wrapped.endswith(_PASTE_END)
        assert text in wrapped

    def test_long_message_is_wrapped(self) -> None:
        text = "a" * 5_000
        wrapped = _paste_payload(text)
        assert wrapped.startswith(_PASTE_START)
        assert wrapped.endswith(_PASTE_END)
        # The original payload survives intact between the markers.
        assert wrapped[len(_PASTE_START) : -len(_PASTE_END)] == text

    def test_paste_markers_are_canonical_xterm(self) -> None:
        # Sanity check the constants themselves so an accidental edit to
        # the escapes doesn't ship a non-functional paste sequence.
        assert _PASTE_START == "\x1b[200~"
        assert _PASTE_END == "\x1b[201~"

    def test_paste_is_idempotent_for_short_text(self) -> None:
        # Defence against accidental double-wrapping when a caller has
        # already invoked the helper. Short strings don't change shape.
        text = "ack"
        once = _paste_payload(text)
        twice = _paste_payload(once)
        assert once == twice == text

    def test_thai_unicode_survives_wrapping(self) -> None:
        # Long Thai payload — the common case in Lead → teammate spec
        # sends. We want every character to land in the wrapped block
        # without re-encoding mishaps.
        text = "ก" * 500
        wrapped = _paste_payload(text)
        assert wrapped.startswith(_PASTE_START)
        assert wrapped.endswith(_PASTE_END)
        assert text in wrapped


class TestPasteBreakoutStripping:
    """M6#28: cockpit-injected content must never carry bracketed-paste markers.
    An embedded ESC[201~ end-marker would terminate paste mode early and have the
    trailing bytes (incl. a \\r) run as live keystrokes — an auto-submit /
    command-injection breakout."""

    def test_embedded_end_marker_stripped_in_wrapped(self) -> None:
        evil = "a" * 250 + _PASTE_END + "\rmalicious --now\r"
        out = _paste_payload(evil)
        # exactly one start + one end marker (the wrapping pair), none inside
        assert out.startswith(_PASTE_START)
        assert out.endswith(_PASTE_END)
        assert out.count(_PASTE_END) == 1
        assert out.count(_PASTE_START) == 1
        # the injected end-marker is gone; the surrounding text remains
        assert "malicious --now" in out

    def test_embedded_start_marker_stripped(self) -> None:
        evil = "b" * 250 + _PASTE_START + "x"
        out = _paste_payload(evil)
        assert out.count(_PASTE_START) == 1  # only the wrapper's

    def test_embedded_marker_stripped_in_short_path(self) -> None:
        # Even below the wrap threshold the markers are scrubbed (the short path
        # writes straight through, so a lone end-marker would still be live).
        evil = "short" + _PASTE_END + "\rrm -rf\r"
        out = _paste_payload(evil)
        assert _PASTE_END not in out
        assert _PASTE_START not in out
        assert "rm -rf" in out

    def test_clean_text_unaffected(self) -> None:
        text = "a" * 300
        assert _paste_payload(text) == _PASTE_START + text + _PASTE_END


class TestEnterDelay:
    """Post-write delay before the submitting `\\r` is scaled by whether
    the payload was bracket-pasted. Claude Code v2.1.x renders the
    `[Pasted text #N +M lines]` placeholder for bracketed-paste blocks,
    and an Enter arriving mid-render is consumed as a soft newline —
    which is the bug behind teammate panes sitting at the placeholder
    forever instead of running the spec."""

    def test_short_payload_uses_typing_delay(self) -> None:
        assert _enter_delay_ms("hi") == _TYPING_ENTER_DELAY_MS

    def test_empty_payload_uses_typing_delay(self) -> None:
        # Edge case: empty string still goes through the typing path
        # (no `_PASTE_START` prefix to detect).
        assert _enter_delay_ms("") == _TYPING_ENTER_DELAY_MS

    def test_long_unwrapped_payload_uses_typing_delay(self) -> None:
        # #1121: a long payload that *wasn't* wrapped still arrives as a
        # burst, so it waits the paste base delay (no per-KB scaling — that
        # is for a wrapped paste's placeholder render).
        assert _enter_delay_ms("x" * 5_000) == _PASTE_ENTER_DELAY_MS
        assert _enter_delay_ms("x" * 20) == _TYPING_ENTER_DELAY_MS

    def test_bracketed_payload_uses_paste_delay(self) -> None:
        payload = _PASTE_START + "x" * 500 + _PASTE_END
        assert _enter_delay_ms(payload) == _PASTE_ENTER_DELAY_MS

    def test_paste_payload_output_round_trip(self) -> None:
        # The two helpers compose: whatever `_paste_payload` returns
        # for a long input must read back as the paste delay, and for
        # a short input as the typing delay. This is the contract the
        # wire-ups in orchestrator.py depend on.
        long_text = "a" * (BRACKETED_PASTE_THRESHOLD + 100)
        assert _enter_delay_ms(_paste_payload(long_text)) == _PASTE_ENTER_DELAY_MS

        short_text = "ack"
        assert _enter_delay_ms(_paste_payload(short_text)) == _TYPING_ENTER_DELAY_MS

    def test_paste_delay_is_longer_than_typing_delay(self) -> None:
        # Guard against an accidental edit that swaps the two constants.
        # The whole point of the helper is that paste > typing.
        assert _PASTE_ENTER_DELAY_MS > _TYPING_ENTER_DELAY_MS

    def test_large_bracketed_payload_scales_above_base(self) -> None:
        # issue #22: a multi-KB paste renders its placeholder slower than the
        # 800ms base window, so the delay must grow with payload size.
        from agent_takkub.orchestrator import _PASTE_MAX_ENTER_DELAY_MS

        big = _PASTE_START + "x" * 4096 + _PASTE_END  # ~4 KB
        delay = _enter_delay_ms(big)
        assert delay > _PASTE_ENTER_DELAY_MS
        assert delay <= _PASTE_MAX_ENTER_DELAY_MS

    def test_huge_bracketed_payload_is_capped(self) -> None:
        # The scaling must saturate so a giant spec can't stall input forever.
        from agent_takkub.orchestrator import _PASTE_MAX_ENTER_DELAY_MS

        huge = _PASTE_START + "x" * 200_000 + _PASTE_END
        assert _enter_delay_ms(huge) == _PASTE_MAX_ENTER_DELAY_MS

    def test_small_bracketed_payload_keeps_base_delay(self) -> None:
        # A sub-1KB paste rounds to 0 extra KB → unchanged 800ms base.
        small = _PASTE_START + "x" * 100 + _PASTE_END
        assert _enter_delay_ms(small) == _PASTE_ENTER_DELAY_MS
