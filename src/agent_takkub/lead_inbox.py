"""Lead-inbox queue cluster — ready-prompt-aware serialised delivery to Lead.

Extracted from orchestrator.py (lead_notify_pump cluster, refactor round 5).
Provides ``LeadInboxMixin`` which ``Orchestrator`` inherits so all queue
ownership stays in one module.

Also houses the pane submit helpers (_delayed_enter / _delayed_enter_verified)
that the cluster methods depend on and that were previously module-level in
orchestrator.py.

Also houses the Lead draft-typing guard (issue #3, 2026-07-09 core-upgrade
plan): `_track_lead_draft_input` / `_lead_can_accept_injection` /
`_lead_draft_hold_expired`, backed by the pure state machine in
`lead_draft_state.py`. `Orchestrator._on_pane_input` feeds every Lead-pane
keystroke into the tracker; `_pump_lead_notify` and `_flush_pending_lead_cc`
gate through the same `_lead_can_accept_injection()` so a done-notice/CC
paste never lands on top of the user's unsubmitted draft.

Layer rule (enforced by import-linter "lead-inbox-layer" contract):
  lead_inbox MUST NOT import orchestrator / main_window / app / cli.

State ownership rule: _lead_notify_queue, _lead_digest_queue, _digest_timer,
_pending_lead_cc, _pending_done_notices, _lead_notify_pumping,
_lead_notify_retry, _lead_notify_busy_since,
_lead_draft_state MUST stay in Orchestrator.__init__.  This mixin only
defines methods — never the initial dict assignments — so queue ownership
stays centralised and divergence bugs cannot creep back in.
"""

from __future__ import annotations

import collections
import inspect
import json
import os
import pathlib
import re
import sys as _sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from PyQt6.QtCore import QProcess, QTimer

from . import backlog
from .agent_pane import AgentPane
from .config import RUNTIME_DIR as _RUNTIME_DIR_DEFAULT
from .config import ensure_runtime as _ensure_runtime_default
from .delivery_readiness import can_accept_input
from .digest_facts import DigestFacts, format_digest_fact_line
from .lead_draft_state import (
    DRAFT_HOLD_FORCE_RESET_S,
    LeadDraftState,
    advance_draft_state,
    draft_hold_expired,
    draft_state_allows_injection,
)
from .orchestrator_text import (
    _enter_delay_ms,
    _exit_key,
    _lead_inline_threshold,
    _log_event,
    _message_handoff_pointer,
    _notice_fingerprint,
    _paste_payload,
    _sanitize_pane_text,
    recovery_snapshot,
    restore_task_provenance,
    task_provenance,
)
from .pipeline_executor import _split_shard
from .pty_session import PtySession, WritePriority
from .roles import LEAD
from .task_delivery import DeliveryManager


def _orch_attr(name: str, default):
    """Read an attribute from the orchestrator module facade at call time.

    Tests patch agent_takkub.orchestrator.<name>; using _orch_attr lets those
    patches propagate into lead_inbox methods without a top-level import cycle.
    Falls back to *default* when orchestrator is not yet in sys.modules.
    """
    m = _sys.modules.get("agent_takkub.orchestrator")
    return getattr(m, name, default) if m is not None else default


# ── Submit helpers (moved from orchestrator.py module scope) ─────────────────

# Self-healing submit constants (see _delayed_enter_verified docstring).
_SUBMIT_VERIFY_GRACE_MS = 600
_SUBMIT_MAX_RESENDS = 3
# Separate, much larger budget for the "pane not-ready + paste still visibly
# pending" case — a legitimately busy/booting pane (codex/agy cold-booting its
# MCP servers), NOT a swallowed CR. The small _SUBMIT_MAX_RESENDS budget
# (~1.8 s) is meant for the swallow/repaste path where being aggressive risks
# duplicate pastes; sharing it with the boot case meant that when ≥3 codex
# panes were spawned together, the later ones were still MCP-booting when the
# 3-resend budget ran out, so their task CR was abandoned and the pointer +
# auto-reminders piled up unsubmitted in the composer (observed 2026-07-13).
# 150 × 600 ms ≈ 90 s — matches the codex/agy ready-wait window (_ready_wait_ms)
# so a boot that finishes anytime within that window still gets its CR. Nudging
# stops the instant the paste leaves the composer (submit landed), so a normal
# boot resends only a handful of times; the cap only bounds a wedged pane.
_SUBMIT_BUSY_MAX_RESENDS = 150

# Render-settle guard for the repaste branch (duplicate-paste spam fix).
# Under parallel-spawn CPU load claude renders its `[Pasted text +N lines]`
# placeholder slower than _SUBMIT_VERIFY_GRACE_MS, so the input box momentarily
# reads EMPTY and the self-heal mistakes a still-painting paste for a swallowed
# one — repasting up to _SUBMIT_MAX_RESENDS times (the visible "4× [Pasted
# text]" stack). A pane still rendering is producing output, so before repasting
# we re-poll while output stayed recent within _RENDER_ACTIVE_S, bounded by
# _RENDER_WAIT_MAX cycles. A truly swallowed paste leaves the pane idle (no
# recent output) → skips the wait and repastes at once, preserving the #26 fix.
_RENDER_ACTIVE_S = 1.0
_RENDER_WAIT_MAX = 6

# (#359) A pane whose last PTY output is more recent than this is clearly
# alive and actively progressing right now — used to suppress a delivery-
# uncertain/stale-reap notice that would otherwise tell Lead to reassign a
# task that has, in fact, already reached a working pane. Measured false
# positive: a ~5KB task paste took long enough to ingest that the fixed
# delivery-tracking TTL (120s) and swallow-verify budget elapsed before the
# pane visibly transitioned, even though it was genuinely working the whole
# time. Generous on purpose — this only needs to distinguish "clearly still
# alive" from "actually gone quiet", not measure freshness precisely.
_PROGRESS_QUIET_THRESHOLD_S = 30.0


def _timing_or_none(value: object) -> float | int | None:
    """A fake/mock session's `seconds_since_output()`/`last_output_monotonic()`
    (test doubles predating #359's own coverage — test_remote_e2e_round2.py,
    test_spawn_task_delivery.py's preload-events fixtures) returns a bare
    MagicMock, not a number. That doesn't raise on the call itself, only on
    a later `<`/`>` comparison against it — which escapes as an unhandled
    `TypeError` in a Qt slot (#344 guard misattributes it to whatever
    unrelated test happens to be running at that moment). Every comparison
    against one of these two accessors goes through this first so a
    non-numeric result degrades to "no timing signal" instead of crashing."""
    return value if isinstance(value, (int, float)) else None


# #992: longest a debounced digest waits for Lead's ready prompt before it is
# handed to the live queue anyway (which retries/parks on its own terms).
DIGEST_MAX_HOLD_S = max(0.0, float(os.environ.get("TAKKUB_DIGEST_MAX_HOLD_S", "120")))


@dataclass
class SubmitSettleOutcome:
    """Outcome of a `_delayed_enter_verified` submit chain, passed to its
    ``on_settled`` callback (#721).

    Why a value instead of a bare no-arg call: the plain true/false submit
    model broke on codex-0.156, whose TUI never submits with Enter while a
    turn is running — Enter leaves the pasted text as an unsubmitted draft and
    the no-arg ``on_settled`` (which only knew "left the ready prompt, so it
    must have submitted") then misreported "delivered". The chain now
    distinguishes the additional states only a busy-popped provider can get
    into:

    * ``queue_submit_used`` — the actual write to the pane was the provider's
      busy-queue key (Tab for codex), NOT Enter, because `shows_busy_queue_`
      ``marker`` was on screen at submit time.
    * ``stuck_in_composer`` — the busy resend budget ran out while the marker
      stayed up and the queue-confirm signal never appeared, i.e. the pasted
      message is STILL sitting as an unsubmitted draft in the composer. The
      caller must NOT mark this delivered and must surface it to Lead.

    Defaults are the historical state (plain Enter used, no stuck report), so
    an old caller that ignores the outcome keeps today's semantics."""

    queue_submit_used: bool = False
    stuck_in_composer: bool = False


# Stall-aware deferral (#133). A fan-out of concurrent pane spawns backlogs
# the Qt event loop for ~1s at a time (proven via events.log: main_thread_stall
# episodes of 938-1141ms landing right before bursts of duplicate repaste
# events). Every already-scheduled verify() timer queued during that backlog
# fires in a burst the instant it clears, collapsing what was meant to be
# several REAL seconds of render-settle grace into a few milliseconds of
# wall-clock time — so a paste that was simply still painting under CPU
# contention gets misread as swallowed. `_main_thread_heartbeat_age()` (see
# orchestrator.set_main_thread_heartbeat_probe) reads live Qt heartbeat
# staleness: if verify() is running at all the main thread is free RIGHT NOW,
# but an elevated age proves a backlog just cleared — the exact moment a
# burst-fired verify must not trust its own timing. Deferring once more here
# costs nothing when nothing was actually swallowed and gives production the
# real elapsed time it was supposed to have. Bounded (not indefinite) so a
# permanently-stale probe (a bug in the probe itself) can't wedge the chain.
_STALL_DEFER_AGE_S = 0.5
_STALL_DEFER_MAX = 4

# Ready-prompt poll cadence for _send_when_ready (task delivery). Lowered from
# 1000/500 → 300/150 so a task lands almost as soon as the pane hits idle — the
# old 1 s lead-in + 500 ms poll added up to ~1.5 s of avoidable lag even on an
# already-idle pane. elapsed[] still accumulates by the poll interval so the 45 s
# hard timeout stays wall-clock accurate.
_READY_POLL_FIRST_MS = 300
_READY_POLL_INTERVAL_MS = 150
# #724: give provider auto-trust a short window to clear its prompt before
# telling the Lead that task delivery is blocked. Count only consecutive polls
# that still see the prompt; brief trust modals resolve in a few seconds.
_PROMPT_BLOCK_WARNING_GRACE_MS = 20_000
# #509 feedback/survey auto-skip budget for `_send_when_ready`'s poll loop —
# the SAME 3 s cooldown / 3-attempt cap the watchdog sweep
# (`Orchestrator._check_feedback_prompts`) and `_auto_trust` apply, kept on
# the same `PaneState.feedback_prompt_dismiss_*` counters so the three sites
# share one budget per episode. A TUI needs longer than one 150 ms poll to
# dismiss the survey and redraw, so an unconditional write here re-sent the
# skip key on every poll, each one landing in the composer as a stray "0"
# message once the survey was gone (review 2026-09-23).
_FEEDBACK_SKIP_COOLDOWN_S = 3.0
_FEEDBACK_SKIP_MAX_ATTEMPTS = 3
# #186: bounded grace _deliver() keeps waiting instead of blind-pasting a
# task into an active trust/onboarding modal or shell prompt once its normal
# hard timeout fires. A blind paste into a modal lands as keystrokes on the
# modal, not the composer — a strictly worse loss than the ordinary
# best-effort blind paste this branch exists for — so give a still-running
# _auto_trust responder (or a human) a further short window to clear it
# first. Short relative to STALL_THRESHOLD_SEC (300s default) so it barely
# adds wait time in the common case; this only even engages once the pane is
# ALREADY past its delivery timeout and STILL on a recognised prompt.
_PROMPT_BLOCK_DEFER_CEILING_MS = 30_000

# #248/#247 round 2 follow-up: an auth-failure marker must be seen on this
# many CONSECUTIVE polls before `_check` blind-delivers — a single poll that
# happens to land while the footer region is mid-redraw (or still showing
# stale text from a screen transition) must not be enough to convict. Small
# relative to `_READY_POLL_INTERVAL_MS` (150ms) — 5 polls is ~750ms, trivial
# next to the ceiling this whole fast-fail path exists to beat
# (BUSY_WAIT_CEILING_SEC, 1800s) — but enough to filter a one-frame render
# artifact. A pane genuinely stuck on auth keeps showing the marker on every
# subsequent poll, so this costs it nothing.
_AUTH_FAILURE_CONFIRM_POLLS = 5

# #404: max automatic re-delivers when a paste that looked accepted turns out
# to have landed on the provider's account-pending gate anyway (settled,
# looked ready, but `shows_account_pending_marker` came back True right
# after) — bounded the same way no_content_recover_attempts/auto_respawn_
# attempts are: a provider stuck verifying forever gets ONE loud Lead notice
# once this is exhausted instead of retrying silently forever.
_POST_BOOT_REDELIVER_MAX = 3


def _prompt_block_reason(session) -> str | None:
    """Return "trust" / "permission" / "tty" if *session* is currently
    sitting on an interactive prompt that needs a keypress before it can
    accept a task paste, else None.

    This is a state `_send_when_ready` must treat as distinct from "busy
    generating" — a modal that periodically redraws (a spinner, agy's
    boot-phase "verifying your account" text) still advances
    `seconds_since_output()`, so before this it silently fell into the
    ordinary #144 busy-wait extension and the Lead heard nothing concrete
    for up to BUSY_WAIT_CEILING_SEC (issue #186). "permission" (#236) is
    checked before the generic "tty" catch-all so Claude Code's own
    numbered tool-approval menu — which has no [y/N] bracket for the tty
    regex to match — gets its own accurate wording instead of being
    mislabelled a shell prompt.

    (#376 CI) Each read is guarded against its own real return type — a real
    PtySession's `is_at_trust_prompt()` always returns `bool`, while
    `is_blocked_on_permission_prompt()`/`is_blocked_on_tty_prompt()` return
    `str | None` (the matched prompt text). A test double / unconfigured
    mock session returns a truthy Mock object by default for any of these
    (neither a bool nor a str) — never treat that as a genuine prompt-block
    hit, same guard as every other marker read in this module."""
    try:
        _at_trust = session.is_at_trust_prompt()
        if isinstance(_at_trust, bool) and _at_trust:
            return "trust"
        _at_feedback = getattr(session, "is_at_feedback_prompt", None)
        if callable(_at_feedback):
            _fb_res = _at_feedback()
            if isinstance(_fb_res, bool) and _fb_res:
                return "feedback"
        _blocked_permission = session.is_blocked_on_permission_prompt()
        if isinstance(_blocked_permission, str) and _blocked_permission:
            return "permission"
        _blocked_tty = session.is_blocked_on_tty_prompt()
        if isinstance(_blocked_tty, str) and _blocked_tty:
            return "tty"
        _at_lock = getattr(session, "is_blocked_on_ownership_lock", None)
        if callable(_at_lock):
            _lock_res = _at_lock()
            if (isinstance(_lock_res, str) and _lock_res) or (
                isinstance(_lock_res, bool) and _lock_res
            ):
                return "ownership_lock"
    except Exception:
        pass
    return None


# Claude roles that load MCP servers need the same cold-boot allowance as the
# slower provider CLIs.  Claude's base provider spec intentionally stays at
# 45 s because roles without MCPs normally render their prompt well inside
# that window; the role-aware extension is applied in _ready_wait_ms.
_MCP_READY_WAIT_MS = _SUBMIT_BUSY_MAX_RESENDS * _SUBMIT_VERIFY_GRACE_MS

# After this many consecutive 400-ms busy-retries (~30 s) the pump gives up
# and spills remaining items to the durable _pending_done_notices queue.
# Prevents unbounded memory growth and ensures delivery survives a crash that
# occurs while Lead is alive-but-wedged.
LEAD_NOTIFY_BUSY_CAP = 75

# #279: how long the pump keeps PREFERRING an idle Lead before delivering into
# a busy one anyway.
#
# The ready-prompt gate below was written for a Lead pane a human watches: wait
# for idle, paste, done. An autonomous Lead is the opposite — it is busy nearly
# all the time (mid-turn, running a tool, or blocked in its own `takkub wait`),
# so "Lead reaches the ready prompt" mostly never comes true on its own and the
# gate degenerates into the full escalation chain: 75 busy-retries (~30 s) →
# spill to durable → reaper staleness window (`_DONE_NOTICE_STALE_S`, 60 s) →
# `_force_deliver_done_notices` pastes it regardless. Measured on production
# events.log (2026-08-16, saas_admin, one working day): 36 `done` calls against
# 52 `lead_notify_spill` + 32 `done_notice_force_flush` — i.e. virtually every
# report took that path, ~90 s from teammate-finished to text-in-Lead's-pane,
# and arriving batched (count 2-4) instead of one at a time, which is the
# "notices arrive in one huge pile" symptom.
#
# It is also self-reinforcing: `takkub wait` stays pending while
# `_has_pending_lead_notice` is true (#163), so the wait that Lead is blocked in
# is itself what keeps Lead un-ready — the gate can only clear by timing out.
#
# Delivering into a busy Lead is safe, and is exactly what the 60 s force-flush
# already relies on: the bytes land in the composer and the CR queues them, so
# the provider CLI processes them at the end of the current turn instead of
# interrupting it. The two conditions that genuinely must NOT be written over
# are checked separately and still hold: an unsubmitted user draft
# (`_lead_can_accept_injection`) and an open trust/permission/tty prompt, where
# a paste would answer the modal instead of reaching the composer
# (`_prompt_block_reason` — the old force-flush path did NOT check this, so the
# fast path is strictly safer than the escalation it replaces).
#
# 5 s is short enough that a report lands while it is still current, long
# enough that a Lead which is about to go idle anyway (the case the polite gate
# exists for) still receives it at the ready prompt.
_LEAD_BUSY_DELIVER_AFTER_S = 5.0

# Clean done notices and peer CCs are deliberately held for a short window so a
# parallel burst wakes Lead once instead of once per teammate.  Read the env at
# enqueue time (rather than only at import) so cockpit launches and tests can
# configure the policy without rebuilding this module.
#
# #264: was 60_000. A prod user described the cockpit as feeling like it
# "always hangs on something" — traced to this constant applying in full
# even to a solo done() with nothing else in flight to combine with (see
# `_INBOX_DIGEST_ADAPTIVE_SETTLE_MS` below for that half of the fix).
# Lowered to the top of the issue's own 10-15s suggested range rather than
# the bottom: a genuine parallel fan-out (the case this window exists to
# serve) can have real completion spread of several seconds under load, and
# 15s still cuts the worst-case wait 4x versus the old value while keeping
# more margin for that spread than 10s would.
_INBOX_DIGEST_WINDOW_MS = 15_000

# #264: used INSTEAD of the full window above once a notice's own enqueue
# finds no OTHER role in the project still in a non-terminal state (see
# `_DIGEST_TERMINAL_PANE_STATES`) — i.e. nothing else is plausibly about to
# join this burst, so there is nothing left to wait for. Not 0: a burst can
# still be "in flight" for a few seconds even after every role's pane looks
# terminal (e.g. two shards' done() calls landing a beat apart under load),
# so a short settle still catches that without paying the full window's
# tax on the common solo-completion case.
_INBOX_DIGEST_ADAPTIVE_SETTLE_MS = 3_000

# States from which a role can never produce a NEW report without a fresh
# assign — mirrors `lead_wait._WAIT_TERMINAL_PANE_STATES`. Duplicated
# rather than imported to avoid coupling this module to LeadWaitMixin's
# layer (see both modules' "Layer rule" header comments); both sets are
# small, stable, and mean the same thing here as there.
_DIGEST_TERMINAL_PANE_STATES = frozenset({"empty", "done", "exited", "error"})

# Staleness escalation for the durable reaper (#70). When spilled done-notices
# can't be flushed because the Lead reads as not-ready for this long, the
# reaper force-delivers them anyway — guarding against an is_at_ready_prompt()
# false-negative (a blocker marker in the Lead's visible conversation makes an
# idle Lead read as busy → notices stranded forever, the #70 multi-project
# stall). 60 s ≫ a real Lead turn, so a genuinely-busy Lead is rarely hit; if it
# is, claude buffers the pasted input and processes it next.
_DONE_NOTICE_STALE_S = 60.0


def _inbox_digest_window_ms() -> int:
    """Return the configured Lead-inbox digest window.

    Invalid values fall back to the production default; negative values behave
    like ``0`` (legacy immediate delivery).
    """
    raw = os.environ.get("TAKKUB_INBOX_DIGEST_MS")
    if raw is None:
        return _INBOX_DIGEST_WINDOW_MS
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return _INBOX_DIGEST_WINDOW_MS


# #1068: `[role CANCELLED]` (a task stopped on purpose) travels the same
# non-blocking done path — it is a completion report, not a FAILED.
_DONE_NOTICE_RE = re.compile(r"^\[([^\]\r\n]+?)\s+(?:done|CANCELLED)\](?:\s+(.*))?$", re.DOTALL)
_CANCELLED_NOTICE_RE = re.compile(r"^\[[^\]\r\n]+?\s+CANCELLED\]")
# #1068 S-3: the server-written header of a cancel the PANE chose itself
# (`done --cancelled`), never one Lead ordered (`close --cancel`). Lead must
# see it at once, not folded into a digest — it may be a failure in disguise.
PANE_CANCEL_MARKER = "pane ยกเลิกเอง — Lead ไม่ได้สั่ง"
_PANE_CANCEL_NOTICE_RE = re.compile(
    r"^\[[^\]\r\n]+?\s+CANCELLED\]\s*(?:\[ref [^\]\r\n]*\]\s*)?🚫 " + re.escape(PANE_CANCEL_MARKER)
)
# (#680) every `[role done]` / `[role FAILED]` tag ANYWHERE in a delivered
# body (a combined digest carries several) — feeds `_mark_done_notices_delivered`.
# #1078: BLOCKED belongs here too — without it a delivered `[role BLOCKED]`
# notice never cleared `_done_unread` and was re-sent 120 s later.
_DONE_NOTICE_TAG_RE = re.compile(
    r"\[([\w][\w#-]*)\s+(?:done|FAILED|BLOCKED|CANCELLED)\]", re.IGNORECASE
)
# #703: the shape a done report takes once `_flush_lead_digest` has rendered
# it — `_format_digest_item` prints "• [HH:MM:SS · 3s ago][backend] done:
# …" and `format_digest_fact_line` prints "• [stamp][qa] PASS [ref #641] ·
# …" — i.e. "[role]" directly followed by a verdict word, never the raw
# "[role done]" tag. `_mark_done_notices_delivered` only knew the raw tag,
# so a digested report (which is EVERY clean done — they all go through the
# debounce window) never cleared `_done_unread`, and 120 s later `takkub
# inbox` swore the report was "missing (หลุดจากคิวส่ง — #678)" for a
# digest that had demonstrably landed (prod unirecon 2026-09-22: four roles
# flagged, four `lead_inbox_digest count=1` events on record).
_DIGEST_DONE_LINE_RE = re.compile(
    # #764: `_occurred_stamp` ends with a space ("[10:08:26 · 3s ago] "), so the
    # stamp and "[role]" are separated by whitespace — `\s*` between them.
    # #948: a fact line names the provider inside the tag ("[frontend · claude]
    # done"); missing it made a delivered digest look lost, so it was re-sent.
    r"^\s*•\s*(?:\[[^\]\r\n]*\]\s*)?\[([\w][\w#-]*)(?:\s*·[^\]\r\n]*)?\]\s+"
    r"(?:done|FAILED|PASS|FAIL|BLOCKED|CANCELLED)\b",
    re.IGNORECASE | re.MULTILINE,
)
_DIGEST_READ_LINE_RE = re.compile(
    r"^\s*•\s*\[([\w][\w#-]*)\]\s+\(อ่านแล้วผ่าน takkub inbox",
    re.MULTILINE,
)
_DIGEST_HEADER = "[Lead Inbox Digest"


def done_roles_in_notice(body: str) -> set[str]:
    """Every role whose done/FAILED report *body* carries — the raw
    `[role done]` tag anywhere, plus (#703) each digest bullet when *body*
    is a rendered Lead Inbox Digest."""
    roles = {m.group(1) for m in _DONE_NOTICE_TAG_RE.finditer(body)}
    if _DIGEST_HEADER in body:
        roles.update(m.group(1) for m in _DIGEST_DONE_LINE_RE.finditer(body))
        # A report already pulled through `takkub inbox` is collapsed to this
        # acknowledgement when the digest flushes. It still reached Lead and
        # must clear the unread marker, or a false "missing" appears later.
        roles.update(m.group(1) for m in _DIGEST_READ_LINE_RE.finditer(body))
    return roles


_CC_NOTICE_RE = re.compile(
    r"^\[CC\]\s*\[([^\]\r\n]+?)\s*→\s*([^\]\r\n]+?)\](?:\s+(.*))?$",
    re.DOTALL,
)
_FAILED_NOTICE_RE = re.compile(r"\[[^\]\r\n]*\bFAILED\b[^\]\r\n]*\]", re.IGNORECASE)
# delivery-unconfirmed reviewed for #130 (was firing on busy-not-stuck panes,
# see _check's seconds_since_output gate above _warn_lead_delivery_unconfirmed)
# and kept here: now that it only fires for a pane genuinely silent past
# STALL_THRESHOLD_SEC, it's a real "task may not have landed" signal that
# deserves to jump the digest queue, same as spawn-failed.
# spawn-stuck (#140): an assign that fell into the spawn FIFO queue used to
# produce no notice at all — only an outright spawn *failure* warned via
# spawn-failed. A queued assign stuck past SPAWN_QUEUE_STUCK_SEC
# (spawn_engine._check_spawn_queue_stuck) is the same "task may not have
# landed" class of signal and jumps the queue for the same reason.
# delivery-boot-stall (#254): same "task may not have landed" class as the
# three above — fires while the target pane is still stuck loading a
# provider boot-phase marker (MCP server), well before the ordinary
# delivery timeout would even notice, so it deserves the same jump-the-
# digest-queue urgency rather than waiting behind other mail.
_BLOCKING_NOTICE_MARKERS = (
    "[spawn-failed]",
    "[delivery-unconfirmed]",
    "[spawn-stuck]",
    "[delivery-boot-stall]",
)

# #259: these 4 markers are authored by the orchestrator itself
# (`_warn_lead_*`), not by a teammate's own `done()`/`failed()` call, so
# they carry their target role as plain text right after the marker
# (``⚠️ [delivery-unconfirmed] backend pane ...``) instead of the
# `[role done]`/`[role FAILED]` shape `_notice_role_tag` parses.
# `_notice_role_tag` returns None for these bodies — `inbox_report` then
# falls back to `"system"` for them, which is why `_pending_notice_outside`
# used to skip every one of these notices for every role (watched or not):
# its `role == "system": continue` guard swallowed them before the
# blocking-marker check ever ran. Deliberately a separate helper rather
# than widening `_notice_role_tag` itself: that function's contract feeds
# `_provenance_stale`'s pane_token verification (#228) for genuine
# `done()`-authored bodies, and these system notices are never queued with
# a pane_token to verify — widening it would add an unused, untested code
# path there for no benefit.
#
# #266: also matches `[delivery-busy-wait]` (#144) — same "orchestrator-
# authored, role name in plain text" shape, and one of the notice classes
# #266's own evidence named as arriving after the pane it describes had
# already closed. Not in `_BLOCKING_NOTICE_MARKERS` (it's informational,
# not urgent) but the SAME re-checkable "is this role's pane still alive"
# claim as the 4 blocking markers, so it belongs in this set even though it
# doesn't belong in that one.
_SYSTEM_MARKER_ROLE_RE = re.compile(
    r"\[(?:spawn-failed|delivery-unconfirmed|spawn-stuck|delivery-boot-stall|delivery-busy-wait)\]"
    r"\s+(\S+)",
    re.IGNORECASE,
)


def _system_marker_parts(body: str) -> tuple[str, str] | None:
    """``(marker, role)`` for a delivery-health system notice — e.g.
    ``("delivery-boot-stall", "backend")`` — or None when *body* carries
    none of the markers above. See the comment on `_SYSTEM_MARKER_ROLE_RE`
    for why this is separate from `_notice_role_tag`."""
    m = _SYSTEM_MARKER_ROLE_RE.search(body)
    if m is None:
        return None
    return m.group(0).split("]")[0].lstrip("[").strip().lower(), m.group(1).strip()


def _system_marker_role(body: str) -> str | None:
    """Just the target role from `_system_marker_parts`, or None."""
    parts = _system_marker_parts(body)
    return parts[1] if parts else None


def _is_digestible_lead_notice(body: str) -> bool:
    """True only for the high-volume, non-blocking done/peer-CC paths."""
    stripped = body.strip()
    return bool(
        _DONE_NOTICE_RE.match(stripped)
        or _CC_NOTICE_RE.match(stripped)
        or re.match(r"\[[^\]]+ progress\]", stripped, re.I)
    )


def _automatic_notice(body: str) -> bool:
    return (
        (_DIGEST_HEADER in body and "[auto-chain handoff]" not in body.lower())
        or _is_digestible_lead_notice(body)
        or "Backlog รอ Lead" in body
    ) and not _is_immediate_lead_notice(body)


def _human_notice(item) -> bool:
    return bool(isinstance(item, tuple) and len(item) > 3 and item[3] == "human")


_PROGRESS_NOTICE_RE = re.compile(r"\[([^\]]+) progress\]", re.IGNORECASE)
# #1046: `_warn_if_live_children`'s two bodies ("⚠️ [role closing] …" / "🧹 [role closing] …").
_CLOSING_NOTICE_RE = re.compile(r"^\W*\[[^\]\r\n]+ closing\]")
_CLOSING_NOTICE_MAX_AGE_S = 3600.0


def _progress_only_notice(item) -> bool:
    """True for a live-queue entry that carries nothing but progress updates
    (#1041): a bare ``[role progress]`` body, or a digest built only from
    them (tagged ``"progress"`` by `_flush_lead_digest`)."""
    if isinstance(item, tuple) and len(item) > 3:
        return item[3] == "progress"
    body = item[0] if isinstance(item, tuple) and item else item
    return bool(isinstance(body, str) and _PROGRESS_NOTICE_RE.match(body.strip()))


def _lead_input_waits_for_turn_end(lead) -> bool:
    """#1041: would an unsteered write into this working Lead only be read
    after its turn ends (codex Tab queue / a CLI without steering)?"""
    from .provider_spec import busy_input_waits_for_turn_end

    provider = getattr(getattr(lead, "model", None), "provider_name", None) or "claude"
    return busy_input_waits_for_turn_end(provider)


def _is_immediate_lead_notice(body: str) -> bool:
    """True for notices that require Lead action or sequencing immediately."""
    return (
        _is_blocking_lead_notice(body)
        or "[auto-chain handoff]" in body.lower()
        or bool(_PANE_CANCEL_NOTICE_RE.match(body.strip()))
    )


def _is_blocking_lead_notice(body: str) -> bool:
    """True for failure notices that must jump ahead of digestible mail."""
    lowered = body.lower()
    return bool(
        _FAILED_NOTICE_RE.search(body)
        or any(marker in lowered for marker in _BLOCKING_NOTICE_MARKERS)
    )


_FAILED_TAG_RE = re.compile(r"^\[([^\]\r\n]+?)\s+FAILED\]", re.IGNORECASE)


def _notice_role_tag(body: str) -> str | None:
    """Extract the role name from a `[role done]`/`[role FAILED]`-tagged
    notice body, or None if the body carries no per-pane origin claim.

    Both tags are built in exactly one place each (`Orchestrator.done()` /
    `_build_verify_fail_handoff`), so a match here always corresponds to a
    real `from_role` a caller can attach a `pane_token` to (#228)."""
    stripped = body.strip()
    m = _DONE_NOTICE_RE.match(stripped)
    if m:
        return m.group(1).strip()
    fm = _FAILED_TAG_RE.match(stripped)
    if fm:
        return fm.group(1).strip()
    return None


# #1021 / #1016 / #1013: status-only notices. The cockpit already handled
# the event itself (moved the task, parked it, learned a skill, swept child
# processes) and nothing is asked of the Lead, yet each one used to be pasted
# into the Lead pane as a fresh turn — a whole cached-context read to answer
# "nothing to do". They are logged (`lead_notice`, with a preview) for the
# audit trail, the log panel and `takkub ma`, and never reach an AI pane, the
# digest or the durable inbox (so a restart cannot replay them either).
# A FAILED recovery is not in this set: `quota-reroute-failed` and
# `limit-autoresume-stopped` still interrupt the Lead, once.
STATUS_ONLY_NOTICE_KINDS: frozenset[str] = frozenset(
    {
        "quota-hit",
        "quota-reset",
        "quota-false-positive",
        "quota-rerouted",
        "limit-parked",
        "limit-resumed",
        "rate-limit-reset",
        "skill-learning",
        "subprocess-cleanup",
        "assign-provider-switch",
    }
)


def _log_lead_notice(kind: str | None, *, from_role: str, project_ns: str, body: str = "") -> None:
    """Log one `_notify_lead` call as a countable `lead_notice` event (#464 —
    Lead noise audit). *emitter* is the immediate caller's own file:line
    (two frames up: this function, then `_notify_lead`), computed here
    rather than passed in so every call site is attributable even when it
    never sends *kind* at all — the fallback below turns that omission
    itself into a distinct, file:line-addressable bucket instead of one
    catch-all "unknown". *preview* is the first line of *body*, capped short —
    enough for `takkub ma`'s noise report to show a recognisable example
    without ballooning events.log with full notice text."""
    frame = inspect.currentframe()
    caller = frame.f_back.f_back if frame is not None and frame.f_back is not None else None
    if caller is not None:
        emitter = f"{os.path.basename(caller.f_code.co_filename)}:{caller.f_lineno}"
    else:
        emitter = "unknown:unknown"
    preview = (body or "").strip().splitlines()[0][:160] if (body or "").strip() else ""
    _log_event(
        "lead_notice",
        kind=kind or f"unknown:{emitter}",
        role=from_role,
        project=project_ns,
        emitter=emitter,
        preview=preview,
    )


def _unwrap_notice_item(item) -> tuple[str, str | None, float | None]:
    """Normalise one `_lead_digest_queue`/`_lead_notify_queue` entry to
    ``(body, pane_token, queued_ts)``.

    `_lead_digest_queue` entries (#241) are `(body, pane_token, queued_ts)`
    3-tuples — `queued_ts` is `time.time()` at enqueue, used to show digest
    items' age instead of leaving Lead to guess whether a line is fresh or
    stale. `_enqueue_live_lead_notice` entries are `(body, pane_token)`
    2-tuples (`queued_ts` reads back `None` — the live queue delivers
    promptly enough that staleness isn't a concern there). A bare string
    (legacy call sites, hand-built test fixtures) means no origin or
    timestamp was recorded."""
    if isinstance(item, tuple):
        if len(item) >= 3:
            return item[0], item[1], item[2]
        if len(item) == 2:
            return item[0], item[1], None
        return (item[0] if item else "", None, None)
    return item, None, None


def _unwrap_notice_facts(item) -> DigestFacts | None:
    """Pull the optional 4th ``DigestFacts`` element off a
    ``_lead_digest_queue`` entry (#245). Every OTHER queue/consumer keeps
    working unchanged against the 3-tuple `_unwrap_notice_item` already
    returns — this is additive, read only where the digest actually renders
    a bullet. Absent (2-/3-tuple entries, or a bare string) means the caller
    falls back to parsing `body` as prose, same as before #245."""
    if isinstance(item, tuple) and len(item) >= 4:
        return item[3]
    return None


# #315: was a 2-line, full-sentence paragraph — recalibrated to fire only
# on genuinely informative mismatches (see _provenance_stale), so it can
# afford to stay terse instead of front-loading a justification Lead had to
# skim past on nearly every digest item.
_STALE_ORIGIN_BANNER = "⚠️ [unverified origin — {role} respawned since queued, verify live pane]"


def _format_notice_age(now_ts: float, queued_ts: float | None) -> str:
    """Render ' · Xm ago' for a digest item's queue age, or '' when no
    timestamp was recorded (#241 — Lead had no way to tell a fresh digest
    line from one that had been sitting in the debounce window a while,
    short of cross-referencing the report's session-file path by hand)."""
    if queued_ts is None:
        return ""
    age = max(0.0, now_ts - queued_ts)
    if age < 60:
        return f" · {int(age)}s ago"
    if age < 3600:
        return f" · {int(age // 60)}m ago"
    return f" · {int(age // 3600)}h{int((age % 3600) // 60)}m ago"


def _occurred_stamp(queued_ts: float | None, now_ts: float | None = None) -> str:
    """Render a "[HH:MM:SS · age]" prefix (trailing space included) for the
    wall-clock a notice's underlying event actually occurred, or "" when
    unknown. Originally #241's digest-only treatment
    (`_format_digest_item`); #266 extends it to live/durable notices too —
    every notice class had this available in principle (`queued_ts` is
    captured at enqueue time everywhere now), but only the digest queue
    ever rendered it, so a notice that sat through the busy-retry/draft-hold
    chain (#264) before finally landing looked exactly as fresh as one
    delivered instantly."""
    if queued_ts is None:
        return ""
    clock = datetime.fromtimestamp(queued_ts).strftime("%H:%M:%S")
    age = _format_notice_age(now_ts if now_ts is not None else time.time(), queued_ts)
    return f"[{clock}{age}] "


def _format_digest_item(
    body: str,
    queued_ts: float | None = None,
    now_ts: float | None = None,
    facts: DigestFacts | None = None,
) -> str:
    """Render one queued notice in the compact Lead Inbox Digest format.

    Prefixed with a "[HH:MM:SS · age]" stamp whenever `queued_ts` is known
    (#241) so Lead can judge freshness inline instead of guessing whether a
    digest line already went stale while it sat in the debounce window.

    When *facts* is supplied (#245 — `done()` computes it for every clean
    done notice), the bullet is a fact table `format_digest_fact_line`
    renders straight from cockpit-measured values, never from parsing
    `body`. *facts* is None for every other digestible body (peer-CC relays,
    or a caller that predates #245) — those fall back to the original
    regex-on-prose rendering below, unchanged.
    """
    stripped = body.strip()
    stamp = _occurred_stamp(queued_ts, now_ts)

    if facts is not None:
        return format_digest_fact_line(facts, stamp=stamp)

    done_match = _DONE_NOTICE_RE.match(stripped)
    if done_match:
        role, detail = done_match.groups()
        suffix = f": {detail.strip()}" if detail and detail.strip() else ""
        verb = "CANCELLED" if _CANCELLED_NOTICE_RE.match(stripped) else "done"
        return f"• {stamp}[{role.strip()}] {verb}{suffix}"

    cc_match = _CC_NOTICE_RE.match(stripped)
    if cc_match:
        from_role, to_role, detail = cc_match.groups()
        suffix = f": {detail.strip()}" if detail and detail.strip() else ""
        return f"• {stamp}[CC from {from_role.strip()} -> {to_role.strip()}]{suffix}"

    # Defensive fallback: only digestible bodies should reach this helper, but
    # preserve a notice rather than drop it if a caller changes its format.
    return f"• {stamp}{stripped}"


def _delayed_enter(pane: AgentPane, session: PtySession, delay_ms: int) -> None:
    """Schedule CR into pane after delay_ms, no-op if session has changed.

    Captures the session object at call time so the lambda cannot reach a
    replacement session if the pane is closed and respawned before the timer fires.
    """
    QTimer.singleShot(
        delay_ms,
        lambda: pane.session is session and _safe_session_write(pane.session, b"\r"),
    )


def _safe_session_write(session, data, **metadata) -> bool:
    """Use metadata with real PtySession objects while preserving simple fakes.

    Several compatibility tests and third-party integrations expose only the
    historical ``write(data)`` shape. Production PtySession accepts the safety
    metadata; a TypeError fallback keeps those narrow adapters working.
    """
    has_delivery_guard = any(
        metadata.get(key) is not None for key in ("delivery_id", "session_generation", "expires_at")
    )
    safety_metadata = (
        {key: value for key, value in metadata.items() if value is not None}
        if has_delivery_guard
        else {}
    )
    try:
        result = session.write(data, **safety_metadata) if safety_metadata else session.write(data)
    except TypeError:
        result = session.write(data)
    return result is not False


def _log_verify_decision(
    decision: str,
    *,
    session: PtySession,
    payload: str | None,
    is_ready: bool,
    shows_pending: bool | None = None,
    produced_output: bool | None = None,
    render_waits: int | None = None,
) -> None:
    """#134 diagnostics: record every recovery decision (resend/repaste) with
    the exact signals that drove it. Deliberately fired only at the same 4
    sites that already call ``on_resend``/``on_repaste`` (never per-poll), so
    volume stays proportional to actual recovery events, not verify() ticks."""
    try:
        seconds_since_output = session.seconds_since_output()
    except Exception:
        seconds_since_output = None
    _log_event(
        "task_deliver_verify_decision",
        decision=decision,
        is_ready=is_ready,
        shows_pending=shows_pending,
        produced_output=produced_output,
        seconds_since_output=(
            round(seconds_since_output, 2)
            if isinstance(seconds_since_output, (int, float))
            else None
        ),
        render_waits=render_waits,
        payload_len=len(payload) if payload else 0,
        single_line=("\n" not in payload) if payload else None,
    )


def _delayed_enter_verified(
    pane: AgentPane,
    session: PtySession,
    delay_ms: int,
    *,
    max_resends: int = _SUBMIT_MAX_RESENDS,
    busy_max_resends: int = _SUBMIT_BUSY_MAX_RESENDS,
    on_resend=None,
    payload: str | None = None,
    content_fragment: str = "",
    on_repaste=None,
    on_queued=None,
    on_settled=None,
    delivery_id: str | None = None,
    session_generation: int | None = None,
    expires_at: float | None = None,
    validator: Callable[[], bool] | None = None,
    provider: str | None = None,
    steer: bool = False,
    repaste: bool | None = None,
) -> None:
    """Like `_delayed_enter`, but recovers a submit that was swallowed.

    ``repaste`` (#819): ``False`` keeps ``payload`` for the composer probes
    (so a paste still sitting unsubmitted gets its CR resent) while never
    writing the payload a second time. ``None`` = legacy: repaste whenever a
    payload is given. Passing ``payload=None`` to disable repaste also blinded
    the not-ready branch to a pending draft, so it settled in ~1s without a
    single Enter resend (codex task stuck in the composer, #819).

    ``steer`` (#809/#841): in busy-queue mode, submit with Enter — codex
    0.160 (proven live 2026-10-06) takes Enter mid-turn as STEER ("Messages
    to be submitted after next tool call", applied inside the running turn)
    while its queue key holds the message until the turn ENDS. A revision
    sent to a working pane must steer. Retry Enter without silently moving a
    correction to the turn-end queue; clients that leave Enter as a draft
    surface a stuck delivery instead. Some CLIs accept input only for a later
    turn. Submission evidence does not prove the model applied it.

    Sends the submitting CR after ``delay_ms`` (same as `_delayed_enter`), then
    ``_SUBMIT_VERIFY_GRACE_MS`` later checks `is_at_ready_prompt()`. If the pane
    is STILL at its ready prompt the submit did not land (a real submit would
    have flipped it to busy), so it recovers — bounded by ``max_resends``.

    Two failure modes are distinguished when ``payload`` is supplied (#79):
      • Enter swallowed mid-paste-render — the input box still holds the pasted
        content (``shows_pending_input`` True). Re-send the CR only. (#22)
      • Paste swallowed — the input box is empty (``shows_pending_input`` False),
        so a CR resend has nothing to submit and the pane sits idle forever
        ("pane stays empty" — the #26 symptom). Re-paste the payload, then submit
        after the render settles.
    When ``payload`` is None the old behaviour (CR resend only) is preserved.

    A not-ready verdict is cross-checked against the input box too (#99):
    a busy marker unrelated to this submit (e.g. codex booting its own MCP
    servers) can read as not-ready while the paste is still visibly stuck in
    the composer. When that happens the CR is resent instead of the verify
    chain concluding "submitted" and stopping for good.

    Before EVERY verify decision, a live Qt main-thread heartbeat probe is
    checked (#133): a fan-out of concurrent pane spawns can backlog the event
    loop for ~1s at a time, and every verify() timer queued during that
    backlog then fires in a burst the instant it clears — collapsing the
    intended real-time render-settle grace into milliseconds and making a
    paste that was simply still painting under CPU contention look swallowed.
    If the probe reports the heartbeat went stale recently, the decision is
    DEFERRED (one more grace wait, budget unconsumed) instead of concluded —
    bounded so a stuck probe can't wedge the chain forever.

    ``on_resend`` / ``on_repaste`` (optional) are invoked with the
    remaining-attempt count each time the respective recovery fires, so the
    caller can log/observe it. ``on_settled`` (optional) fires exactly once,
    with a `SubmitSettleOutcome`, when the chain stops trying — submitted,
    gave up, or the pane was torn down — so a caller can serialise further
    writes to the same session until this one is no longer in flight (#133).
    ``on_queued`` (optional) fires once when the submit was verified to have
    joined the provider's busy-queue (#721) — the busy-path analogue of a
    clean ready-prompt submit.

    ``validator`` (#258): forwarded to every `_safe_session_write` call this
    function makes — the CR resend below AND the payload repaste — same as
    the caller's OWN first write of this delivery. Before this fix only that
    first write carried a validator; the QTimer chain here (queued when the
    first write's own verify grace period began) kept resending/repasting
    with no way to notice the delivery was cancelled out from under it in
    the meantime (`takkub send`/`takkub task cancel`, #255) — a cancel that
    landed after the chain was already queued still pasted the stale
    payload straight into the composer. `_WriterThread.run` (pty_session.py)
    checks
    `message.validator()` immediately before every native write regardless
    of which call site attached it, so passing the SAME validator through
    here closes that gap without the writer needing to know anything about
    delivery IDs itself.

    ``provider`` (#376): when given, every verify tick refuses to resend the
    CR or repaste the payload while `session.shows_account_pending_marker`
    reads True — settling instead, same as a genuine not-ready read. Between
    the initial write and a later verify tick the pane can transition onto
    its own account-pending banner; retrying into it would risk stacking a
    second paste on top of one the CLI is refusing to process. ``None``
    (the default) skips the check entirely — unchanged behaviour for any
    caller that hasn't been taught its pane's provider.

    ``provider`` also drives #721 busy-queue delivery: when the provider's
    ``busy_queue_marker`` footer is on screen at submit time, this helper
    presses the provider's ``busy_queue_key`` (Tab for codex) instead of
    Enter, and verifies the message landed by watching for the provider's
    ``busy_queue_confirm_markers`` on screen — NOT by the ready prompt (a busy
    pane never leaves it). Requesters that don't pass ``provider`` (e.g.
    `Orchestrator.send`) get it derived from ``pane.model.provider_name``.
    """

    # #721: normalize the provider before any marker query. Task delivery
    # passes it explicitly (_provider_deliver); the peer-send path never
    # learned it, so derive it from the pane when absent. A test double
    # without `.model` just stays None (legacy Enter-only behaviour).
    if provider is None:
        try:
            provider = getattr(getattr(pane, "model", None), "provider_name", None) or None
        except Exception:
            provider = None
    provider = provider or None
    _can_repaste = payload is not None and repaste is not False

    def _settled(outcome: SubmitSettleOutcome | None = None) -> None:
        if on_settled is not None:
            # A settle that never entered busy-queue mode carries the all-
            # default outcome (plain Enter, no stuck report) so every caller
            # can rely on a SubmitSettleOutcome, never None.
            on_settled(outcome if outcome is not None else SubmitSettleOutcome())

    def _busy_queue_mode_now() -> bool:
        """True while the pane is busy AND its provider's busy-queue footer
        hint is on screen right now (#721). While True the submit writes the
        provider's queue key (not Enter) and arrival is verified with the
        queue-confirm signal instead of the ready prompt."""
        if not provider:
            return False
        try:
            shows = session.shows_busy_queue_marker(provider)
        except Exception:
            shows = False
        return isinstance(shows, bool) and shows

    def _busy_queue_key_bytes() -> bytes:
        from .provider_spec import busy_queue_key_for

        return busy_queue_key_for(provider).encode("ascii")

    def _shows_queue_confirm() -> bool:
        if not provider:
            return False
        try:
            shows = session.shows_busy_queue_confirm(provider)
        except Exception:
            shows = False
        return isinstance(shows, bool) and shows

    # Output-timestamp baseline captured the instant we begin verifying (the
    # caller has just written the paste). Output that arrives AFTER this proves
    # claude received the paste, which the repaste branch uses to avoid the
    # duplicate-paste false-positive. A list cell so the repaste branch can
    # re-baseline against its own write without `nonlocal`. Best-effort: a fake
    # session without the accessor falls back to 0.0 (repaste path unchanged).
    paste_baseline = [
        _timing_or_none(session.last_output_monotonic())
        if hasattr(session, "last_output_monotonic")
        else 0.0
    ]

    def _busy_send_due(busy_remaining: int) -> bool:
        """#1117: while the pane is busy the composer is re-checked every
        grace tick, but the submit key is only pressed on ticks 0, 1, 2, 4,
        then every 8th (~5 s) — 48 Enters in 30 s went into one Lead pane
        before this. A pane that turns ready leaves this branch at once."""
        attempt = busy_max_resends - busy_remaining
        return attempt in (0, 1, 2, 4) or (attempt > 0 and attempt % 8 == 0)

    def _send_then_verify(remaining: int, busy_remaining: int, send: bool = True) -> None:
        if pane.session is not session:
            _settled()
            return
        # #841: every retry of a correction must retain its steering intent.
        # Automatic notices may use the provider's turn-end queue key.
        _submit_key = b"\r"
        if send and _busy_queue_mode_now():
            if steer:
                _log_verify_decision(
                    "busy_steer_enter", session=session, payload=payload, is_ready=False
                )
            else:
                _submit_key = _busy_queue_key_bytes()
        if send:
            _safe_session_write(
                pane.session,
                _submit_key,
                priority=WritePriority.CONTROL,
                kind="control",
                delivery_id=delivery_id,
                session_generation=session_generation,
                expires_at=expires_at,
                validator=validator,
            )

        def _verify(
            render_waits: int = _RENDER_WAIT_MAX, stall_grace: int = _STALL_DEFER_MAX
        ) -> None:
            if pane.session is not session:
                _settled()
                return
            # #133: a decision made the instant a Qt backlog clears is exactly
            # what corrupted the composer — defer instead of trusting it. Costs
            # nothing when nothing was swallowed; bounded so a permanently-stale
            # probe can't wedge the chain. Does not touch render_waits/remaining
            # so it never eats into either resend budget.
            if stall_grace > 0 and _orch_attr("_main_thread_heartbeat_age", lambda: 0.0)() > (
                _STALL_DEFER_AGE_S
            ):
                QTimer.singleShot(
                    _SUBMIT_VERIFY_GRACE_MS,
                    lambda: _verify(render_waits, stall_grace - 1),
                )
                return
            # (#376) The pane can transition onto its provider's own
            # account-pending banner between the original write and this
            # verify tick. `is_at_ready_prompt()` below can still misread
            # READY on that exact screen (the #363 narrow-window bug), which
            # would otherwise fall through to the resend/repaste branches
            # and stack another write onto a pane the CLI is refusing to
            # process. Settle instead — same as a genuine not-ready read —
            # rather than retry into it. `provider=None` (a caller that
            # hasn't been taught its pane's provider) skips this and keeps
            # the prior behaviour.
            if provider is not None:
                try:
                    _pending_mid_verify = session.shows_account_pending_marker(provider)
                    if not isinstance(_pending_mid_verify, bool):
                        _pending_mid_verify = False
                except Exception:
                    _pending_mid_verify = False
                if _pending_mid_verify:
                    _settled()
                    return
            # Submit landed → pane is busy → is_at_ready_prompt() is False → stop.
            # But "not ready" is ambiguous: it's ALSO what a busy marker
            # UNRELATED to this submit looks like — e.g. codex auto-booting its
            # configured MCP servers shows the "esc to interrupt" hard blocker
            # on screen while the composer still holds the unsubmitted paste
            # underneath it (#99, observed via direct transcript capture: pane
            # sits on "Booting MCP server: ... esc to interrupt" with the paste
            # placeholder still visible in the input row). Trusting the ready
            # verdict alone there means the false-stop below fires and the
            # submit chain gives up for good — no more resends ever fire.
            # Cross-check the input box itself before trusting it: if the
            # pasted content is still visibly sitting there, the CR hasn't
            # landed yet regardless of why the pane reads not-ready, so keep
            # retrying on the SEPARATE, generous busy budget (busy_remaining) —
            # a slow MCP boot is not a swallow, and sharing the tiny swallow
            # budget stranded later panes' tasks under concurrent multi-spawn
            # (3+ codex panes booting at once outlasted the 3-resend budget).
            if not session.is_at_ready_prompt():
                # #721/#831: if the message is already confirmed in the provider's queue
                # (e.g. agy "Press up to edit queued messages" or Codex "Queued follow-up inputs"),
                # verify that immediately without additional resends.
                queue_confirm = _shows_queue_confirm()
                pending_draft = False
                if queue_confirm and payload is not None:
                    try:
                        # A queued entry echoes its text near the composer.
                        # With queue chrome visible, inspect actual composer
                        # content rather than matching that historical echo.
                        pending_draft = session.shows_pending_input("") is True
                    except Exception:
                        pass
                # Existing queue chrome can belong to an earlier message. It
                # cannot acknowledge a new paste still sitting in the composer.
                if queue_confirm and not pending_draft:
                    _log_verify_decision(
                        "steer_submit_confirm" if steer else "queued_confirm",
                        session=session,
                        payload=payload,
                        is_ready=False,
                        shows_pending=True,
                    )
                    if on_queued is not None and not steer:
                        on_queued()
                    _settled(
                        SubmitSettleOutcome(queue_submit_used=not steer, stuck_in_composer=False)
                    )
                    return
                if _busy_queue_mode_now():
                    if busy_remaining > 0:
                        _due = _busy_send_due(busy_remaining)
                        if _due:
                            _log_verify_decision(
                                "resend_busy_queue",
                                session=session,
                                payload=payload,
                                is_ready=False,
                                shows_pending=True,
                            )
                            if on_resend is not None:
                                on_resend(busy_remaining)
                        _send_then_verify(remaining, busy_remaining - 1, send=_due)
                        return
                    # Queue resend budget exhausted and the confirm never
                    # appeared — the pasted message is still an unsubmitted
                    # draft. Settle with the stuck flag so the caller reports
                    # it to Lead instead of marking it delivered.
                    _log_verify_decision(
                        "stuck_in_composer",
                        session=session,
                        payload=payload,
                        is_ready=False,
                        shows_pending=payload is not None
                        and session.shows_pending_input(content_fragment),
                    )
                    _settled(
                        SubmitSettleOutcome(queue_submit_used=not steer, stuck_in_composer=True)
                    )
                    return
                _pending_input = pending_draft
                if not queue_confirm and payload is not None:
                    try:
                        _pending = getattr(session, "shows_pending_input", None)
                        if callable(_pending):
                            _res_p = _pending(content_fragment)
                            _pending_input = bool(isinstance(_res_p, bool) and _res_p)
                    except Exception:
                        _pending_input = False

                if _pending_input and busy_remaining > 0:
                    _due = _busy_send_due(busy_remaining)
                    if _due:
                        _log_verify_decision(
                            "resend_busy_pending",
                            session=session,
                            payload=payload,
                            is_ready=False,
                            shows_pending=True,
                        )
                        if on_resend is not None:
                            on_resend(busy_remaining)
                    _send_then_verify(remaining, busy_remaining - 1, send=_due)
                    return

                if _pending_input:
                    _log_verify_decision(
                        "stuck_in_composer",
                        session=session,
                        payload=payload,
                        is_ready=False,
                        shows_pending=True,
                    )
                _settled(SubmitSettleOutcome(stuck_in_composer=_pending_input))
                return
            # Ready-prompt reached. The swallow/repaste recovery below is the
            # aggressive path (risks duplicate pastes), so it stays on the small
            # bounded swallow budget — exhaust it and stop.
            if remaining <= 0:
                is_stuck_ready = False
                if payload is not None:
                    try:
                        _pending = getattr(session, "shows_pending_input", None)
                        if callable(_pending):
                            _res_p = _pending(content_fragment)
                            is_stuck_ready = bool(isinstance(_res_p, bool) and _res_p)
                    except Exception:
                        is_stuck_ready = False
                if is_stuck_ready:
                    _log_verify_decision(
                        "stuck_in_composer",
                        session=session,
                        payload=payload,
                        is_ready=True,
                        shows_pending=True,
                    )
                _settled(SubmitSettleOutcome(stuck_in_composer=is_stuck_ready))
                return
            # Still ready → submit didn't land. If we have the payload and the
            # input box is empty, the PASTE may have been swallowed (#26) — but
            # "ready prompt + empty box" is ALSO exactly what a paste that was
            # SUBMITTED successfully looks like once claude returns to idle, and
            # what a landed paste whose `[Pasted text]` placeholder scrolled out
            # of the scanned footer rows looks like. Repasting in those cases is
            # the false-positive that stacked duplicate tasks in the input box —
            # near-universal under concurrent multi-project load (the visible
            # "เบิ้ลตามจำนวนโปรเจค"). Decide with a structural signal instead of
            # the ambiguous box state.
            if (
                payload is not None
                and not _can_repaste
                and session.shows_pending_input(content_fragment) is False
            ):
                # #1117: nothing is sitting in the composer and this caller
                # never repastes, so another Enter has nothing to submit — it
                # can only land on whatever the pane's owner types next.
                # (Every peer message used to burn all its resends here.)
                _log_verify_decision(
                    "settled_ready_empty",
                    session=session,
                    payload=payload,
                    is_ready=True,
                    shows_pending=False,
                )
                _settled()
                return
            if _can_repaste and not session.shows_pending_input(content_fragment):
                # Did claude produce ANY output since we pasted? A paste that
                # landed renders a placeholder / streams a reply (timestamp
                # advances past the baseline); a swallowed paste leaves the pane
                # completely silent (timestamp unchanged). Output-since-paste ⇒
                # the bytes were received, so an empty box now means it was
                # SUBMITTED, not lost. Recover with a bare CR only (harmless
                # no-op if already submitted; submits a swallowed-CR #22 paste) —
                # never a second [Pasted text]. A fake session without the
                # accessor degrades to the prior render-guard behaviour.
                _latest_output = (
                    _timing_or_none(session.last_output_monotonic())
                    if hasattr(session, "last_output_monotonic")
                    else None
                )
                produced_output = (
                    _latest_output is not None
                    and paste_baseline[0] is not None
                    and _latest_output > paste_baseline[0]
                )
                if produced_output:
                    _log_verify_decision(
                        "resend_ready_output_produced",
                        session=session,
                        payload=payload,
                        is_ready=True,
                        shows_pending=False,
                        produced_output=True,
                    )
                    if on_resend is not None:
                        on_resend(remaining)
                    _send_then_verify(remaining - 1, busy_remaining)
                    return
                # No output yet since the paste. Could be a genuine swallow, or a
                # placeholder that hasn't started painting under load — wait out a
                # bounded grace for output to appear before concluding the bytes
                # were dropped (repasting into a slow-rendering box is what
                # stacked 4× [Pasted text]).
                _quiet_for = _timing_or_none(session.seconds_since_output())
                if render_waits > 0 and _quiet_for is not None and _quiet_for < _RENDER_ACTIVE_S:
                    QTimer.singleShot(
                        _SUBMIT_VERIFY_GRACE_MS,
                        lambda: _verify(render_waits - 1, stall_grace),
                    )
                    return
                # Silent through the grace window → genuine swallow (#26):
                # re-paste, then submit once it renders. Re-baseline so the next
                # verify measures output produced by THIS repaste.
                _log_verify_decision(
                    "repaste",
                    session=session,
                    payload=payload,
                    is_ready=True,
                    shows_pending=False,
                    produced_output=False,
                    render_waits=render_waits,
                )
                if on_repaste is not None:
                    on_repaste(remaining)
                _safe_session_write(
                    session,
                    payload,
                    priority=WritePriority.TASK,
                    kind="task",
                    delivery_id=delivery_id,
                    session_generation=session_generation,
                    expires_at=expires_at,
                    validator=validator,
                )
                paste_baseline[0] = _timing_or_none(session.last_output_monotonic())
                QTimer.singleShot(
                    _enter_delay_ms(payload),
                    lambda: _send_then_verify(remaining - 1, busy_remaining),
                )
                return
            # Content present, CR swallowed mid-render (#22) — resend the CR.
            _log_verify_decision(
                "resend_content_present",
                session=session,
                payload=payload,
                is_ready=True,
                shows_pending=True,
            )
            if on_resend is not None:
                on_resend(remaining)
            _send_then_verify(remaining - 1, busy_remaining)

        QTimer.singleShot(_SUBMIT_VERIFY_GRACE_MS, _verify)

    QTimer.singleShot(delay_ms, lambda: _send_then_verify(max_resends, busy_max_resends))


# ── Mixin ─────────────────────────────────────────────────────────────────────


#: #652: one stale-reap notice per pane per this window. A pane that keeps
#: getting re-queued produces a fresh delivery each round, and each one used
#: to wake Lead with an identical message it could do nothing about.
_STALE_REAP_NOTICE_COOLDOWN_S = 600.0


class LeadInboxMixin:
    """Lead-inbox queue and delivery methods for Orchestrator.

    All methods resolve through the combined MRO; state dicts
    (_lead_notify_queue, _lead_digest_queue, _digest_timer, _pending_lead_cc,
    _pending_done_notices, _lead_notify_pumping, _lead_notify_retry,
    _lead_draft_state) are
    initialised in Orchestrator.__init__ — never here — so ownership stays
    centralised.

    Dependencies on the host class (Orchestrator):
      _project_panes(project)          — spawn_engine cluster
      _resolve_project(project)        — static helper
      leadInjected.emit(body)          — Qt signal on Orchestrator
      _shard_groups: dict              — state, kept in Orchestrator.__init__
      _pane_state:   dict[str, ...]    — state, kept in Orchestrator.__init__
      _inject_shard_fanout_handoff()   — pipeline_executor cluster
    """

    # ------------------------------------------------------------------
    # Pipeline bridge (thin wrapper so pipeline_executor can call self.)
    # ------------------------------------------------------------------

    def _inject_to_lead(
        self, project_ns: str, message: str, log_event: str = "lead_inject"
    ) -> None:
        """Write *message* to the Lead pane. If Lead is absent, queue it in
        _pending_done_notices so it is delivered when Lead next spawns."""
        self._notify_lead(project_ns, message, kind=log_event)
        _log_event(log_event, project=project_ns)

    def _mark_done_notices_delivered(self, project_ns: str, body: str) -> None:
        """(#680) Clear the `_done_unread` marker for every `[role done]` /
        `[role FAILED]` report carried in *body* — called by the pump right
        after the text was verifiably written into Lead's pane. A combined
        digest clears every role it names in one pass. Safe on any partial
        test double (plain dict access only, never raises)."""
        unread = getattr(self, "_done_unread", None)
        if not unread:
            return
        try:
            for role in done_roles_in_notice(body or ""):
                unread.pop((project_ns, role), None)
                self.__dict__.get("_done_unread_notice", {}).pop((project_ns, role), None)
                self.__dict__.get("_done_recovered", set()).discard((project_ns, role))
        except Exception:
            pass

    def _note_done_notices_written(self, project_ns: str, body: str) -> None:
        """(#937) Stamp every done role in *body* as written into Lead's pane.
        The #755 recovery exists for notices that never reached the pane; one
        that was written but whose submit verification never settled (stuck in
        composer, session swap) is still on Lead's screen — re-queueing it
        produced a stale duplicate digest 17 min later."""
        try:
            written = self.__dict__.setdefault("_done_written", {})
            for role in done_roles_in_notice(body or ""):
                written[(project_ns, role)] = time.time()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Lead draft-typing guard (#3, 2026-07-09 core-upgrade plan)
    #
    # `is_at_ready_prompt()` only tells us the pane is idle — it can't see a
    # user draft sitting unsubmitted in the input line. Without this guard, a
    # done-notice/CC paste lands on top of that draft and the delayed Enter
    # submits both together, silently dragging the user's half-typed text
    # along with it. `_track_lead_draft_input` is fed every byte the Lead
    # pane's terminal emits (wired from `Orchestrator._on_pane_input`);
    # `_lead_can_accept_injection` is the single gate `_pump_lead_notify` and
    # `_flush_pending_lead_cc` share.
    # ------------------------------------------------------------------

    def _track_lead_draft_input(self, project_ns: str, data: bytes) -> None:
        if not hasattr(self, "_lead_draft_state"):
            self._lead_draft_state = {}
        prev = self._lead_draft_state.get(project_ns) or LeadDraftState()
        self._lead_draft_state[project_ns] = advance_draft_state(prev, data, time.time())

    def _lead_can_accept_injection(self, project_ns: str) -> bool:
        """True when the Lead pane's input line reads empty — safe to paste
        an engine-originated message without dragging in an unsubmitted draft.

        (#440) The draft tracker is a byte-level guess with known false
        positives (an Up/Down arrow or a user-side paste parks it in
        "unknown_nonempty" until an explicit submit/cancel byte arrives).
        When that guess is contradicted by the screen — claude's bordered
        composer visibly EMPTY — or has been held for an implausibly long
        time at an idle prompt, the state is reset here and the caller
        proceeds. Without this, two done digests sat in the durable queue
        for 7h39m (tunnel, 2026-08-29) with Lead idle the whole time, until
        the user happened to type.
        """
        state = getattr(self, "_lead_draft_state", {}).get(project_ns)
        if draft_state_allows_injection(state):
            return True
        reason = self._stale_draft_hold_reason(project_ns, state)
        if reason is None:
            return False
        held_s = round(time.time() - float(getattr(state, "pending_since", 0.0) or 0.0))
        self._lead_draft_state[project_ns] = LeadDraftState()
        _log_event(
            "lead_draft_state_reset",
            project=project_ns,
            reason=reason,
            held_s=held_s,
            prev_state=getattr(state, "state", "?"),
        )
        return True

    def _stale_draft_hold_reason(self, project_ns: str, state) -> str | None:
        """(#440) Why a non-empty draft state is provably (or overwhelmingly
        likely) stale — ``None`` when it may well be a real unsent draft.

        * ``"empty_composer"`` — claude's own input box renders with a bare
          prompt (`PtySession.is_at_claude_empty_composer`, #343). A real
          draft would show its text there, so the tracker is simply wrong.
          Structural, claude-only by nature; other providers fall through.
        * ``"hold_cap"`` — held past `DRAFT_HOLD_FORCE_RESET_S` while the
          Lead sits at its ready prompt. #118's rule (never clobber a live
          draft) is kept for the normal window — this cap only triggers on
          a draft nobody has touched for half an hour, where a late notice
          is the far smaller harm.
        """
        lead = self._project_panes(project_ns).get(LEAD.name)
        sess = getattr(lead, "session", None) if lead is not None else None
        if sess is None or not getattr(sess, "is_alive", False):
            return None
        probe = getattr(sess, "is_at_claude_empty_composer", None)
        try:
            if callable(probe) and probe() is True:
                return "empty_composer"
        except Exception:
            pass
        pending_since = float(getattr(state, "pending_since", 0.0) or 0.0)
        if pending_since and time.time() - pending_since >= DRAFT_HOLD_FORCE_RESET_S:
            ready = getattr(sess, "is_at_ready_prompt", None)
            try:
                if callable(ready) and ready() is True:
                    return "hold_cap"
            except Exception:
                pass
        return None

    def _lead_draft_hold_expired(self, project_ns: str) -> bool:
        """True once a held draft has blocked injection long enough that the
        caller should give up waiting and spill instead (see
        lead_draft_state.DRAFT_HOLD_TIMEOUT_S)."""
        state = getattr(self, "_lead_draft_state", {}).get(project_ns)
        return draft_hold_expired(state, time.time())

    # ------------------------------------------------------------------
    # Delivery helpers
    # ------------------------------------------------------------------

    def inject_lead_prompt(self, prompt: str, project: str | None = None) -> bool:
        """Paste a prompt into a project's Lead pane and submit it.

        For status-bar buttons that hand a task to the Lead instead of running
        a native GUI flow (e.g. the ⬆ Claude CLI button asks the Lead to
        check/report the CLI version rather than popping its own dialog).
        Writes immediately if the Lead is alive; otherwise queues via
        `_pending_done_notices` so it lands on the next Lead spawn. Returns
        True when delivered live, False when queued (no live Lead).
        """
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if lead and lead.session and lead.session.is_alive:
            self._notify_lead(project_ns, prompt, from_role="user", kind="inject-lead-prompt")
            _log_event("inject_lead_prompt", project=project_ns)
            return True
        self._pending_done_notices.setdefault(project_ns, []).append(
            {"role": "user", "note": "lead prompt", "body": prompt, "queued_ts": time.time()}
        )
        self._save_pending_done_notices(project_ns)
        _log_event("inject_lead_prompt_queued", project=project_ns)
        return False

    def _ready_wait_ms(self, role_name: str, project: str | None, max_wait_ms: int) -> int:
        """Effective ready-prompt wait window for a pane.

        agy (the gemini role's engine) cold-boots far slower than claude/codex
        — a 146 MB self-contained binary that also scans the workspace on launch
        routinely needs ~45-60s to render its first ready prompt, landing right
        at the default 45s edge and forcing a fragile blind paste (#26). Give
        gemini/agy panes a longer window so first-assign delivery is confirmed,
        not blind. codex gets the same extension: it only counts ready once the
        composer status bar ('fast off'/'fast on') renders, which lands after
        codex finishes cold-booting AND auto-booting its configured MCP servers
        (#99 — the startup banner alone is deliberately not a ready marker), so
        the default 45s can also force a blind paste there. Claude roles whose
        effective pane-tools policy loads MCP servers get the same allowance:
        MCP schema boot routinely keeps qa/critic/designer from reaching the
        ready prompt within 45s (#118). An explicit non-default ``max_wait_ms``
        from the caller always wins (e.g. the short-poll peer-send path).
        """
        if max_wait_ms != 45_000:
            return max_wait_ms
        effective_wait_ms = max_wait_ms
        try:
            from .provider_config import CLAUDE, effective_provider_for
            from .provider_spec import PROVIDER_REGISTRY

            # Registry-driven (#103): each spec owns its cold-boot allowance via
            # `ready_wait_ms`, so a newly registered provider (opencode/
            # cursor …) gets its own window instead of silently inheriting
            # claude's 45 s and forcing a blind first paste. Was a hardcoded
            # codex/gemini pair.
            provider = effective_provider_for(role_name, project=self._resolve_project(project))
            spec = PROVIDER_REGISTRY.get(provider)
            if spec is not None and spec.ready_wait_ms:
                effective_wait_ms = max(effective_wait_ms, int(spec.ready_wait_ms))

            if provider == CLAUDE:
                from .pane_tools_policy import effective_mcps
                from .shared_dev_tools import default_role_mcp_policy

                base_role = _split_shard(role_name)[0]
                default_mcps = default_role_mcp_policy().get(base_role)
                if effective_mcps(base_role, default_mcps):
                    effective_wait_ms = max(effective_wait_ms, _MCP_READY_WAIT_MS)
        except Exception:
            pass
        return effective_wait_ms

    def _send_when_ready(
        self,
        role_name: str,
        task: str,
        max_wait_ms: int = 45_000,
        project: str | None = None,
        allow_repaste: bool | None = None,
    ) -> None:
        """Poll until claude's main prompt is idle, then paste task + Enter.

        Replaces the old fixed 12s wait so we don't paste into the trust modal
        or while claude is still bootstrapping. Falls back to a hard timeout
        so a hung claude doesn't silently swallow the task.

        ``allow_repaste=False`` (#134) disables the swallow/repaste recovery
        in ``_delayed_enter_verified`` for this delivery — only a bare CR
        resend is ever attempted. For a short, single-line, non-bracketed-
        paste body the "ready + empty box" verify signal is genuinely
        ambiguous between "submitted already" and "still holds the unsent
        text" (no ``[Pasted text]`` placeholder or `is_at_ready_prompt()`
        busy transition to disambiguate on), so trusting it enough to write a
        SECOND copy risks concatenating two copies into the composer with no
        separator (observed: the trigger doubled and submitted as one
        garbled turn). Callers whose body is recoverable another way (e.g.
        spawn_engine's `_CURRENT_TASK_TRIGGER`, backed by the idle watchdog's
        `[auto-reminder]` nudge if genuinely never delivered) should pass
        this. Ordinary task delivery keeps the default — losing a real task
        spec has no such backstop, so repaste recovery must stay on.
        """
        if allow_repaste is None:
            # Real orchestrators disable automated task-body repaste.  Default
            # to the historical behaviour for narrow adapters/test doubles
            # that instantiate this mixin without running Orchestrator.__init__.
            allow_repaste = bool(self.__dict__.get("_allow_automated_repaste", True))
        max_wait_ms = self._ready_wait_ms(role_name, project, max_wait_ms)
        pane = self._project_panes(project).get(role_name)
        if pane is None:
            return
        # #404: extra continuous-ready polls the ready-streak gate below must
        # accumulate before the FIRST delivery on a fresh spawn/respawn is
        # allowed to paste — see ProviderSpec.post_boot_settle_s's docstring.
        # 0 for every provider except gemini today, so this is a no-op
        # everywhere else. Resolved once per call (provider is fixed for the
        # life of one delivery attempt), not per poll.
        try:
            from .provider_spec import post_boot_settle_s_for

            _settle_provider = getattr(pane.model, "provider_name", None) or "claude"
            _settle_required_polls = max(
                0,
                -(-int(post_boot_settle_s_for(_settle_provider) * 1000) // _READY_POLL_INTERVAL_MS),
            )
        except Exception:
            _settle_required_polls = 0
        # (2026-08-27) codex "Starting MCP servers" splash: the composer behind
        # it is live and accepts a paste while the TUI stays frozen on the
        # splash for ~110s (see ProviderSpec.boot_splash_paste_after_s for the
        # live root-cause evidence). Resolved once per call like the #404
        # window above; 0 for every provider except codex today.
        try:
            from .provider_spec import boot_splash_paste_after_s_for

            _splash_paste_after_ms = int(
                boot_splash_paste_after_s_for(
                    getattr(pane.model, "provider_name", None) or "claude"
                )
                * 1000
            )
        except Exception:
            _splash_paste_after_ms = 0
        # #235: two `assign`s for the same role can start two independent
        # _send_when_ready poll loops — nothing dedupes them *before*
        # _deliver() runs (DeliveryManager's single-flight gate only exists
        # once a delivery_id is created, inside _deliver()). Left unguarded,
        # an OLDER call's poll loop keeps running after a NEWER assign for
        # the same role has already superseded it, and can fire a stale
        # "task ยังไม่ถึงมือ" busy-wait/unconfirmed warning about the old
        # attempt at the exact moment `takkub status` correctly shows the
        # NEW task already delivered and running — two contradicting
        # sources of truth reaching Lead at once (proven from a live
        # saas_admin incident transcript). Each call claims the newest
        # "generation" for (project, role) up front; every poll abandons
        # quietly the moment a later call supersedes it — no warning, since
        # a newer delivery is now the source of truth and will report for
        # itself.
        project_ns = self._resolve_project(project)
        dispatch_key = (project_ns, role_name)
        dispatch_gens: dict[tuple[str, str], int] = self.__dict__.setdefault(
            "_send_when_ready_generation", {}
        )
        my_generation = dispatch_gens.get(dispatch_key, 0) + 1
        dispatch_gens[dispatch_key] = my_generation
        elapsed = [0]
        sent = [False]
        # Sticky: once we've ever seen this role parked in the spawn gate's
        # deferred set (spawn_engine._spawn_deferred), stop trusting
        # max_wait_ms for the "no session yet" branch — see _check below.
        gate_seen = [False]
        # (#356) `elapsed[0]`'s value the first poll that finds the session
        # alive — deliberately captured so the boot-marker ceiling below can
        # measure FROM here, not from `elapsed[0]`'s absolute value. `elapsed[0]`
        # keeps accumulating through the (uncapped) "no session yet" wait
        # above, so a delivery whose session took a while to come up
        # (spawn-gate deferral, or just a slow spawn under machine load —
        # the exact condition that gets a task queued by the resource
        # governor in the first place) would otherwise have that pre-spawn
        # wait counted directly against `BOOT_STALL_CEILING_SEC`, which is
        # meant to measure how long the pane has been stuck on ITS OWN boot
        # marker — a pane that had barely begun booting could trip the
        # ceiling on its very first post-alive poll. Set once per session:
        # cleared only when that session goes away mid-wait (#1060).
        elapsed_at_session_alive: list[int | None] = [None]
        closed_mid_wait = [False]
        ready_streak = [0]
        # #130: logged once (not every 150ms poll) the first time the hard
        # timeout is deferred because the pane is busy, not stuck.
        busy_wait_logged = [False]
        # #186/#724: the warning is sent once, only after a prompt remains
        # continuously visible through the grace period below.
        prompt_blocked_warned = [False]
        prompt_blocked_elapsed = [0]
        # #186: accumulates only while _deliver() is deferring a would-be
        # blind paste because the pane is still on a recognised prompt.
        prompt_defer_elapsed = [0]
        # #248/#247 round 2: logged/warned once, the first poll that
        # recognises the pane's provider CLI showing an auth-failure marker.
        auth_failure_warned = [False]
        # #254: accumulates only while the pane CONTINUOUSLY shows a
        # provider boot-phase marker (e.g. codex "Booting MCP server: …") —
        # reset to 0 the instant a poll doesn't see it, so an intermittent
        # boot flash never adds up across unrelated stalls. Warned once,
        # separately from busy_wait_logged above, the first time the streak
        # crosses BOOT_STALL_GRACE_SEC.
        boot_stall_elapsed = [0]
        boot_stall_warned = [False]
        # #276 round 3: logged once, the first poll that overrides a
        # `_still_booting` verdict because of the codex 0.152.0 stuck-`model:`
        # -field quirk (see `_pane_ready_now`/`shows_stuck_model_field_marker`
        # below) rather than a genuine boot stall.
        model_field_stuck_logged = [False]
        # #387: gates the ONE bounded re-probe at the boot-marker ceiling
        # (see the ceiling check below) — set the instant that re-probe is
        # used so a machine that stays stalled indefinitely still fails out
        # after a single extra poll interval rather than never failing.
        boot_ceiling_reprobed = [False]
        # Consecutive-poll counter gating the warn above — see
        # _AUTH_FAILURE_CONFIRM_POLLS. Reset to 0 the moment either the
        # marker stops matching OR the pane reaches its own ready prompt.
        auth_failure_streak = [0]
        # #346: same one-shot/streak shape as auth_failure above, for the
        # provider's own account/eligibility gate (NOT a login/credentials
        # problem — see PtySession.account_pending_reason()'s docstring).
        # Kept separate from auth_failure_warned/streak because the two now
        # check disjoint marker tables (account_pending_markers vs
        # auth_error_markers/auth_transient_markers) and need distinct Lead
        # wording — conflating them would put "log back in" text in front of
        # a Lead who cannot log anything in.
        account_pending_warned = [False]
        account_pending_streak = [0]

        def _deliver(unconfirmed: bool = False, busy_ceiling: bool = False) -> None:
            if sent[0]:
                return
            try:
                _provider_deliver = getattr(pane.model, "provider_name", None) or "claude"
            except Exception:
                _provider_deliver = "claude"
            if unconfirmed and pane.session is not None and pane.session.is_alive:
                _blind_paste_reason = _prompt_block_reason(pane.session)
                if _blind_paste_reason is None:
                    # (#376) The last-resort BLIND paste is exactly the wrong
                    # place to skip this check — a pane frozen on its
                    # provider's own account-pending banner is, by
                    # definition, one `is_at_ready_prompt()`/busy-wait
                    # already failed to resolve normally, which is how
                    # delivery reaches this fallback in the first place.
                    try:
                        _pending_blind = pane.session.shows_account_pending_marker(
                            _provider_deliver
                        )
                        if not isinstance(_pending_blind, bool):
                            # Defensive: unconfigured mock / test double
                            # guard, same as every other marker read here.
                            _pending_blind = False
                    except Exception:
                        _pending_blind = False
                    if _pending_blind:
                        _blind_paste_reason = "account_pending"
                if _blind_paste_reason is not None:
                    # Never blind-paste into an active prompt OR a pane
                    # showing its provider's own account-pending gate — the
                    # bytes land as keystrokes on the modal, or are refused
                    # outright by the gate, either way the task is lost
                    # outright rather than merely unconfirmed (#186, #376).
                    # Give the auto-trust responder (or the gate itself) a
                    # further bounded grace to clear before giving up.
                    prompt_defer_elapsed[0] += _READY_POLL_INTERVAL_MS
                    if prompt_defer_elapsed[0] < _PROMPT_BLOCK_DEFER_CEILING_MS:
                        QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                        return
                    # #484: still blocked after the grace window — this used
                    # to fall through into the ordinary blind paste below
                    # anyway, landing keystrokes on the modal (observed
                    # selecting "No, exit" and killing the pane outright) and
                    # leaving a delivery that can never confirm to loop
                    # through `_reap_stale_deliveries`'s stale-reap notice
                    # every TTL forever (live-captured 2026-09-04, 3 cycles).
                    # A confirmed prompt block must never be pasted into —
                    # give up cleanly instead, so the caller sees an accurate
                    # "never delivered" outcome (#484 point c).
                    _log_event(
                        "task_deliver_prompt_defer_ceiling",
                        project=self._resolve_project(project),
                        role=role_name,
                        reason=_blind_paste_reason,
                    )
                    sent[0] = True
                    self._warn_lead_delivery_blocked_ceiling(
                        role_name, project, _blind_paste_reason
                    )
                    return
            sent[0] = True
            if pane.session is None or not pane.session.is_alive:
                return
            # Quota/account replacements bypass assign()/send()'s policy
            # injection. Read fallback context at delivery time: admission
            # may have deferred the actual spawn until after this poll began.
            context_state = getattr(self, "_pane_state", {}).get(_exit_key(project_ns, role_name))
            context_fields = (
                ("pending_lead_context",)
                if role_name == LEAD.name
                else (
                    "pending_task_execution_context",
                    "pending_lang_directive",
                    "pending_memory_note",
                )
            )
            pending_context = {
                name: value
                for name in context_fields
                if isinstance(value := getattr(context_state, name, None), str) and value
            }
            delivery_task = task
            if pending_context:
                delivery_task = (
                    "[System Cockpit Policy (delivered via fallback)]\n"
                    + "\n\n".join(pending_context.values())
                    + "\n\n---\n\n"
                    + task
                )
            if role_name.split("#", 1)[0] != "shell":
                try:
                    delivery_task = _message_handoff_pointer(delivery_task, project_ns, role_name)
                except OSError:
                    self._notify_lead(
                        project_ns,
                        f"[delivery-failed] {role_name}: บันทึก .md สำหรับส่งงานไม่ได้ — ยังไม่ได้ส่งเข้า pane",
                        from_role="system",
                        kind="handoff-write-failed",
                    )
                    return
            pane.set_state("working", note=delivery_task[:60])
            # #484: the ONLY point this closure ever actually writes `task`
            # into the pane — mark it recoverable-if-closed-without-done
            # from here on (see PaneState.task_delivered's docstring; a
            # confirmed prompt block gives up above without ever reaching
            # this line, leaving the flag False on purpose).
            try:
                self._ps(f"{project_ns}::{role_name}").task_delivered = True
            except Exception:
                pass
            _task_sess = pane.session
            payload = _paste_payload(_sanitize_pane_text(delivery_task))
            generation = int(getattr(pane, "_session_generation", 0))
            if "_delivery_manager" not in self.__dict__:
                self._delivery_manager = DeliveryManager(
                    event_sink=lambda event, details: _log_event(event, **details)
                )
            manager: DeliveryManager = self._delivery_manager
            # #821: carry the pane's own task id — a fresh uuid here gave the
            # same work a third id in delivery-unconfirmed notices.
            try:
                _delivery_task_id = self._ps(f"{project_ns}::{role_name}").task_id or ""
            except Exception:
                _delivery_task_id = ""
            delivery = manager.create(
                task_id=_delivery_task_id if isinstance(_delivery_task_id, str) else "",
                project_id=self._resolve_project(project),
                pane_id=role_name,
                session_generation=generation,
                payload=payload,
            )
            if not manager.begin_write(delivery.delivery_id, generation):
                _log_event(
                    "task_delivery_single_flight_block",
                    project=self._resolve_project(project),
                    role=role_name,
                    delivery_id=delivery.delivery_id,
                )
                self._warn_lead_delivery_blocked(role_name, project)
                return
            # (#359) Baseline captured right before the write — see
            # `_on_settled`'s use below for why.
            write_baseline = (
                _timing_or_none(_task_sess.last_output_monotonic())
                if hasattr(_task_sess, "last_output_monotonic")
                else None
            )
            wrote = _safe_session_write(
                _task_sess,
                payload,
                priority=WritePriority.TASK,
                kind="task",
                expires_at=delivery.expires_at,
                session_generation=generation,
                delivery_id=delivery.delivery_id,
                validator=lambda d=delivery.delivery_id, g=generation: manager.validate_for_write(
                    d, g
                ),
            )
            if not wrote:
                manager.mark_failed(delivery.delivery_id, "writer_queue_full")
                _log_event(
                    "writer_queue_full",
                    project=self._resolve_project(project),
                    role=role_name,
                    delivery_id=delivery.delivery_id,
                )
                return
            manager.mark_written(delivery.delivery_id)
            # #627: the task has NOW actually been written into the pane's PTY —
            # the single most important anchor for the idle-no-progress
            # watchdog. `_real_progress_ts` falls back to `last_send_ts` when
            # no screen-scraped tool-marker / peer-send signal exists, so a
            # pane that receives a task but then produces NO tool-call marker
            # and NO progress() (e.g. a provider whose CLI never renders a
            # tool-call banner, or a pane that just sits on a paginated view)
            # must have the delivery itself stamped here — otherwise the clock
            # starts from pane spawn and a 10-minute `assign` → delivery →
            # stall window accumulates into a false no-progress notice.
            try:
                self._ps(f"{project_ns}::{role_name}").last_send_ts = time.time()
            except Exception:
                pass
            manager.begin_submit(delivery.delivery_id, generation)
            if "_last_delivery_ids" not in self.__dict__:
                self._last_delivery_ids = {}
            self._last_delivery_ids[(self._resolve_project(project), role_name)] = (
                delivery.delivery_id
            )

            def _on_resend(rem: int, r=role_name, p=project) -> None:
                manager.retry_enter(delivery.delivery_id, generation)
                _log_event(
                    "task_deliver_enter_resend",
                    project=self._resolve_project(p),
                    role=r,
                    remaining=rem,
                    delivery_id=delivery.delivery_id,
                )

            def _on_settled(_outcome: SubmitSettleOutcome | None = None) -> None:
                if pane.session is not _task_sess:
                    manager.mark_failed(delivery.delivery_id, "session_replaced")
                    return
                # #721/#729: if the task is still sitting in the composer unsubmitted,
                # it must never be marked accepted.
                # #748 default-deny: the verify chain's verdict is not enough —
                # several of its exits (`_settled()` with the default outcome,
                # a probe that flipped on the last tick) never flag stuck while
                # the brief is still a draft. Always re-probe the composer here;
                # only a visible busy marker or a confirmed queue entry
                # overrides pending content.
                _stuck_in_composer = bool(
                    _outcome is not None and getattr(_outcome, "stuck_in_composer", False)
                )
                if not _stuck_in_composer and payload is not None:
                    try:
                        if hasattr(_task_sess, "shows_pending_input"):
                            content_fragment = payload[:120] if isinstance(payload, str) else ""
                            _res_p = _task_sess.shows_pending_input(content_fragment)
                            _pending_now = isinstance(_res_p, bool) and _res_p
                        else:
                            _pending_now = False
                    except Exception:
                        _pending_now = False
                    if _pending_now:
                        _busy_now = False
                        try:
                            _res_b0 = _task_sess.shows_busy_marker(_provider_deliver)
                            _busy_now = isinstance(_res_b0, bool) and _res_b0
                        except Exception:
                            _busy_now = False
                        _queued_ok = bool(
                            _outcome is not None and getattr(_outcome, "queue_submit_used", False)
                        )
                        _stuck_in_composer = not (_busy_now or _queued_ok)

                if _stuck_in_composer:
                    accepted = False
                else:
                    _shows_busy = False
                    try:
                        if hasattr(_task_sess, "shows_busy_marker"):
                            _res_b = _task_sess.shows_busy_marker(_provider_deliver)
                            _shows_busy = isinstance(_res_b, bool) and _res_b
                    except Exception:
                        _shows_busy = False

                    try:
                        _res_r = _task_sess.is_at_ready_prompt()
                        _left_ready = isinstance(_res_r, bool) and not _res_r
                    except Exception:
                        _left_ready = False

                    _queue_confirmed = bool(
                        _outcome is not None
                        and getattr(_outcome, "queue_submit_used", False)
                        and not getattr(_outcome, "stuck_in_composer", False)
                    )

                    _output_produced = False
                    if write_baseline is not None:
                        # (#359) When composer is empty, output produced after
                        # write confirms receipt even if still at ready prompt.
                        try:
                            _latest = _timing_or_none(_task_sess.last_output_monotonic())
                            if _latest is not None and _latest > write_baseline:
                                _output_produced = True
                        except Exception:
                            _output_produced = False

                    accepted = _shows_busy or _left_ready or _queue_confirmed or _output_produced
                _swallowed_by_account_pending = False
                if accepted:
                    # (#376) A not-ready read alone is not proof the CLI is
                    # actually processing the task — it is exactly what a
                    # pane frozen on its provider's own account-pending
                    # banner can ALSO look like once the banner has pushed
                    # the composer's idle markers out of `is_at_ready_
                    # prompt()`'s scan window (see the ready-gate above and
                    # `shows_account_pending_marker`'s docstring). Confirming
                    # this specific gate before trusting "accepted" closes
                    # the gap for the one provider state this incident is
                    # actually calibrated for; a general per-provider "real
                    # busy marker" beyond account-pending remains open (#103).
                    try:
                        _pending_settled = _task_sess.shows_account_pending_marker(
                            _provider_deliver
                        )
                        if isinstance(_pending_settled, bool) and _pending_settled:
                            # Defensive: an unconfigured mock / test double
                            # returns a truthy Mock object by default — never
                            # treat that as a genuine account-pending hit,
                            # same guard as every other marker read in this
                            # module.
                            accepted = False
                            _swallowed_by_account_pending = True
                    except Exception:
                        pass
                if accepted:
                    # (#376 round 2) Same reasoning, for the OTHER state a
                    # not-ready read can be conflated with: a trust/
                    # permission/tty modal drawn over an otherwise-idle
                    # footer. `_prompt_block_reason` is already ungated and
                    # exception-safe (see its docstring) — reuse it directly.
                    if _prompt_block_reason(_task_sess):
                        accepted = False
                if accepted:
                    confirmed = manager.mark_accepted(delivery.delivery_id)
                    ps_accepted = getattr(self, "_pane_state", {}).get(
                        _exit_key(project_ns, role_name)
                    )
                    if confirmed and ps_accepted is context_state:
                        for name, value in pending_context.items():
                            if getattr(ps_accepted, name, None) == value:
                                setattr(ps_accepted, name, None)
                        if pending_context:
                            _log_event(
                                "lead_policy_delivered"
                                if role_name == LEAD.name
                                else "pane_policy_delivered",
                                role=role_name,
                                project=project_ns,
                                provider=_provider_deliver,
                                delivery="ready_prompt_fallback",
                            )
                    auth_recovery = getattr(ps_accepted, "pending_auth_recovery", None)
                    if confirmed and auth_recovery:
                        ps_accepted.pending_auth_recovery = None
                        self._warn_lead_auth_failure_degrade(role_name, project_ns, *auth_recovery)
                elif _swallowed_by_account_pending:
                    # #404: the settle wait above (post_boot_settle_s) still
                    # wasn't enough this once — the pane looked ready, the
                    # paste "settled" (no longer mid-render), but the
                    # account-pending gate is back up, meaning the CLI itself
                    # swallowed the paste rather than queuing it. Bounded
                    # auto re-deliver instead of a single silent loss: a
                    # fresh `_send_when_ready` call goes through the SAME
                    # settle-then-paste gate above again, so it will not
                    # repaste until the banner clears and settles a second
                    # time. Only Lead-worthy once the bound is exhausted.
                    _redeliver_key = _exit_key(project_ns, role_name)
                    _ps_redeliver = self._ps(_redeliver_key)
                    manager.mark_failed(delivery.delivery_id, "account_pending_after_settle")
                    if (
                        _ps_redeliver.post_boot_redeliver_attempts < _POST_BOOT_REDELIVER_MAX
                        and pane.session is not None
                        and pane.session.is_alive
                    ):
                        _ps_redeliver.post_boot_redeliver_attempts += 1
                        _log_event(
                            "task_deliver_post_boot_redeliver",
                            project=project_ns,
                            role=role_name,
                            attempt=_ps_redeliver.post_boot_redeliver_attempts,
                        )
                        # Reuses the SAME max_wait_ms this call was given
                        # (not the 45s default) — besides matching the
                        # original delivery's own timing contract, a fresh
                        # call with the default would nest a much longer
                        # poll loop underneath this already-deep QTimer
                        # callback chain; on a permanently-stuck pane
                        # (worst case, e.g. #404's own banner) that stacks
                        # real Python recursion once _POST_BOOT_REDELIVER_MAX
                        # attempts each rebuild their own elapsed-buildup
                        # loop from zero.
                        QTimer.singleShot(
                            _READY_POLL_INTERVAL_MS,
                            lambda: self._send_when_ready(
                                role_name, task, max_wait_ms=max_wait_ms, project=project
                            ),
                        )
                    else:
                        _log_event(
                            "task_deliver_post_boot_redeliver_exhausted",
                            project=project_ns,
                            role=role_name,
                            attempts=_ps_redeliver.post_boot_redeliver_attempts,
                        )
                        self._warn_lead_delivery_uncertain(role_name, project)
                elif _stuck_in_composer:
                    # #721/#729: the pasted task is still sitting as an unsubmitted draft
                    # in the composer. Surface to Lead immediately with the specific cause.
                    manager.mark_uncertain(delivery.delivery_id)
                    _log_event(
                        "task_delivery_failed_composer_pending",
                        project=project_ns,
                        role=role_name,
                        delivery_id=delivery.delivery_id,
                    )
                    _log_event(
                        "task_deliver_stuck_in_composer",
                        project=project_ns,
                        role=role_name,
                        delivery_id=delivery.delivery_id,
                    )
                    if _outcome is not None and getattr(_outcome, "queue_submit_used", False):
                        self._warn_lead_delivery_composer_stuck(role_name, project)
                    else:
                        self._warn_lead_delivery_uncertain(
                            role_name, project, stuck_in_composer=True
                        )
                else:
                    manager.mark_uncertain(delivery.delivery_id)
                    self._warn_lead_delivery_uncertain(role_name, project)

            # Self-healing submit: the task pastes as a placeholder (claude's
            # `[Pasted text +N lines]`, codex's `[Pasted Content N chars]` — see
            # pty_session._PASTED_PLACEHOLDERS) and an Enter landing mid-render is
            # swallowed, leaving the teammate sitting on the placeholder forever
            # instead of running the spec — the original #22 symptom (recurred for
            # codex specifically as #489, since this table only ever recognised
            # claude's wording). _deliver only runs once the pane is at its ready
            # prompt (or blind on timeout), so verifying the submit landed and
            # resending is safe (a busy/booting pane is not "ready" → no resend).
            _orch_attr("_delayed_enter_verified", _delayed_enter_verified)(
                pane,
                _task_sess,
                _enter_delay_ms(payload),
                payload=payload,
                repaste=bool(allow_repaste),
                content_fragment=delivery_task,
                on_resend=_on_resend,
                on_repaste=lambda rem, r=role_name, p=project: _log_event(
                    "task_deliver_repaste",
                    project=self._resolve_project(p),
                    role=r,
                    remaining=rem,
                ),
                on_queued=lambda r=role_name, p=project: _log_event(
                    "task_deliver_queued",
                    project=self._resolve_project(p),
                    role=r,
                    delivery_id=delivery.delivery_id,
                ),
                on_settled=_on_settled,
                delivery_id=delivery.delivery_id,
                session_generation=generation,
                expires_at=delivery.expires_at,
                validator=lambda d=delivery.delivery_id, g=generation: manager.validate_for_write(
                    d, g
                ),
                provider=_provider_deliver,
            )
            if unconfirmed:
                # Delivered blind — the pane never signalled ready, so on a cold
                # re-spawn the paste may have been swallowed (issue #26). Surface
                # it to the Lead instead of letting delegation fail silently.
                self._warn_lead_delivery_unconfirmed(
                    role_name, project, max_wait_ms, busy_ceiling=busy_ceiling
                )

        def _check() -> None:
            if sent[0]:
                return
            if dispatch_gens.get(dispatch_key) != my_generation:
                # #235: a newer assign() for this same role started a fresh
                # _send_when_ready generation — abandon this stale poll loop
                # quietly (mark sent so no later branch tries to _deliver()
                # the superseded payload either).
                sent[0] = True
                _log_event(
                    "task_deliver_superseded",
                    project=project_ns,
                    role=role_name,
                )
                return
            if pane.session is None or not pane.session.is_alive:
                # Session absent or not yet alive — may be deferred by the
                # spawn gate (modal/popup blocking ConPTY construction, see
                # spawn_engine._retry_deferred_spawn). That retry loop has no
                # timeout of its own — it keeps re-checking every 50ms until
                # the gate clears, however long that takes. So while the role
                # is (or was) parked in the gate's deferred set, keep polling
                # past max_wait_ms too: giving up here on a timer that's
                # shorter than the gate's own retry window silently drops the
                # task the moment the pane finally spawns (no session left
                # polling to paste it, no warning to the Lead — see the
                # 2026-07-11 dogfooding bug where a ~70s gate block outlived
                # the 45s default and the task vanished into a blank pane).
                if elapsed_at_session_alive[0] is not None:
                    # #1060: this wait already saw the pane up — it has been
                    # closed underneath (done → close → respawn for a queued
                    # task). The time spent waiting on the old session says
                    # nothing about the new spawn, so the no-session clock
                    # starts now. It used to carry over and report "no
                    # session after 90s" one second after the close, telling
                    # the Lead to re-assign a task that was about to arrive.
                    elapsed[0] = 0
                    elapsed_at_session_alive[0] = None
                    closed_mid_wait[0] = True
                    _log_event(
                        "task_deliver_pane_closed_mid_wait", project=project_ns, role=role_name
                    )
                elapsed[0] += _READY_POLL_INTERVAL_MS
                _deferred = getattr(self, "_spawn_deferred", None)
                _dk = f"{self._resolve_project(project)}::{role_name}"
                if _deferred is not None and _dk in _deferred:
                    gate_seen[0] = True
                # Sticky, not a live re-check: _retry_deferred_spawn discards
                # the deferred marker BEFORE its follow-up spawn() call
                # actually attaches a session (a ~35ms quiet-window gap) — a
                # poll landing in that gap would read "not deferred" even
                # though the pane is about to come up. Once gate_seen has
                # ever flipped True we commit to waiting it out regardless of
                # elapsed, and only bail if the pane itself was torn down
                # (closed / replaced by a fresh spawn) rather than re-timing
                # out on that narrow race.
                if elapsed[0] < max_wait_ms or gate_seen[0]:
                    if not gate_seen[0] or self._project_panes(project).get(role_name) is pane:
                        QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                        return
                # Hard timeout and either never gate-deferred, or the pane
                # was torn down while we waited: nothing left to paste into
                # (no session exists, unlike the ready-prompt-timeout branch
                # below). Warn instead of the silent drop this used to be.
                # #942: and warn the Lead NOW — #280 parks "unconfirmed" in
                # pane health for a watchdog to escalate, but a pane with no
                # session has no watchdog: the task vanished, backlog stayed
                # "กำลังทำ", nobody was told.
                sent[0] = True
                if self._project_panes(project).get(role_name) is pane:
                    self._warn_lead_spawn_failed(
                        role_name,
                        project,
                        (
                            f"pane ถูกปิดก่อนข้อความถึง และไม่ถูกเปิดใหม่ใน {max_wait_ms / 1000:g}s"
                            if closed_mid_wait[0]
                            else f"pane ไม่มี session หลังรอ {max_wait_ms / 1000:g}s — งานไม่ถึง pane"
                        ),
                    )
                else:  # replaced by a fresh spawn — that one carries on
                    self._warn_lead_delivery_unconfirmed(role_name, project, max_wait_ms)
                _log_event(
                    "task_deliver_timeout_no_session",
                    project=self._resolve_project(project),
                    role=role_name,
                )
                return
            _picker_waiting = getattr(self, "_question_menu_waiting", None)
            if callable(_picker_waiting) and _picker_waiting(role_name, project_ns, pane):
                # A picker is an explicit human gate; never treat it as a
                # quiet boot or paste task bytes into its answer menu.
                QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                return
            if elapsed_at_session_alive[0] is None:
                elapsed_at_session_alive[0] = elapsed[0]
            _BOOT_MARKER_TAIL_ROWS, _reason, _still_booting = (
                LeadInboxMixin._swr_poll_prompt_block_and_stall_warnings(
                    self,
                    boot_stall_elapsed,
                    boot_stall_warned,
                    pane,
                    project,
                    project_ns,
                    prompt_blocked_elapsed,
                    prompt_blocked_warned,
                    role_name,
                )
            )
            if _still_booting and _splash_paste_after_ms > 0:
                # (2026-08-27) Paste onto the MCP boot splash once the
                # provider's settle window has passed — measured from the
                # moment the session came up (same clock as the boot
                # ceiling, #356), not from the caller's call time. Gated on
                # the splash being an MCP boot line specifically (never a
                # trust/login/other boot screen — those have no composer) and
                # on no modal prompt sitting on top. `_deliver()` runs the
                # ordinary paste+submit + acceptance verification, so a
                # paste the provider does NOT take (cold `npx` still
                # genuinely starting, #407) falls into the same re-deliver /
                # unconfirmed paths a normal delivery would.
                _splash_elapsed_ms = elapsed[0] - (elapsed_at_session_alive[0] or 0)
                # Reuse this poll's `_reason` read (never a second
                # `_prompt_block_reason()` call — see the #271 note above).
                if _splash_elapsed_ms >= _splash_paste_after_ms and not _reason:
                    try:
                        _splash_line = pane.session.boot_phase_detail()
                        if not isinstance(_splash_line, str):
                            _splash_line = ""
                    except Exception:
                        _splash_line = ""
                    if "mcp" in _splash_line.lower():
                        _log_event(
                            "task_deliver_boot_splash_paste",
                            project=self._resolve_project(project),
                            role=role_name,
                            elapsed_sec=round(_splash_elapsed_ms / 1000, 1),
                            boot_line=_splash_line[:120],
                        )
                        _deliver()
                        return
            try:
                _pane_ready_now = pane.session.is_at_ready_prompt()
            except Exception:
                _pane_ready_now = False
            try:
                _provider_ap = getattr(pane.model, "provider_name", None) or "claude"
            except Exception:
                _provider_ap = "claude"
            # (#276 round 3, 2026-09-02) codex-cli 0.152.0's banner box can
            # leave its `model:` field stuck at "loading" FOREVER while
            # `directory:`/`permissions:` resolve normally and the composer
            # underneath is already genuinely interactive — live-captured
            # across 3 independent panes (reviewer/codex/critic,
            # saas_admin_amb), none of which ever recovered before the
            # ceiling gave up. `_still_booting`'s wide window (#284)
            # correctly reads `model: loading` as a boot marker — right for
            # the genuine #380 fresh-boot race, where `directory:` ALSO
            # still reads "loading" — but this quirk keeps `_still_booting`
            # true forever for a pane that is plainly answering input, and
            # the ceiling below would fail it out loud.
            # `shows_stuck_model_field_marker` only fires once `directory:`
            # has ALREADY resolved, so it cannot fire during the #380 race
            # this override must not reopen. Gated on the pane's OWN ready
            # verdict (`_pane_ready_now`, tight window — the composer really
            # is accepting input) AND the same settle window as the MCP-
            # splash paste above (`_splash_paste_after_ms`, codex-only,
            # 10s — 0 everywhere else, so this is a pure no-op for every
            # other provider) so it never overrides a screen that has not
            # had a moment to genuinely settle.
            if _still_booting and _pane_ready_now and _splash_paste_after_ms > 0:
                try:
                    _model_field_stuck = pane.session.shows_stuck_model_field_marker(
                        rows=_BOOT_MARKER_TAIL_ROWS
                    )
                    if not isinstance(_model_field_stuck, bool):
                        # Defensive: same unconfigured-mock guard as
                        # `_still_booting` above.
                        _model_field_stuck = False
                except Exception:
                    _model_field_stuck = False
                if _model_field_stuck:
                    _stuck_field_elapsed_ms = elapsed[0] - (elapsed_at_session_alive[0] or 0)
                    if _stuck_field_elapsed_ms >= _splash_paste_after_ms:
                        if not model_field_stuck_logged[0]:
                            model_field_stuck_logged[0] = True
                            _log_event(
                                "ready_marker_stuck_field_override",
                                project=self._resolve_project(project),
                                role=role_name,
                                elapsed_sec=round(_stuck_field_elapsed_ms / 1000, 1),
                            )
                        _still_booting = False
            # (#376) Ungated — unlike `account_pending_reason()` below, which
            # is deliberately gated on `AUTH_TRANSIENT_GRACE_SEC` +
            # `_AUTH_FAILURE_CONFIRM_POLLS` to answer "has this been stuck
            # long enough to escalate to Lead". This checks a different
            # question every single poll, with no grace period: "is it safe
            # to submit into this pane RIGHT NOW". A live incident proved
            # the two must not be conflated — a task was pasted straight
            # onto agy's account-pending banner ~7s after spawn, long before
            # either gate above ever got a chance to fire. See
            # `PtySession.shows_account_pending_marker`'s docstring.
            try:
                _account_pending_now = pane.session.shows_account_pending_marker(_provider_ap)
                if not isinstance(_account_pending_now, bool):
                    # Defensive: same unconfigured-mock guard as
                    # `_still_booting` above — a test double / unconfigured
                    # mock session returns a truthy Mock object by default.
                    _account_pending_now = False
            except Exception:
                _account_pending_now = False
            if not account_pending_warned[0]:
                # (#363 regression) Deliberately does NOT gate on
                # `_pane_ready_now` the way the auth-failure check below
                # still does. That "ready wins" shortcut assumed
                # `is_at_ready_prompt()` is trustworthy proof the CLI cleared
                # its own gate — but `is_at_ready_prompt()` reads the tight
                # `_ready_region` (6 rows), and gemini/agy's real account-
                # pending banner plus a realistic footer chrome row pushes the
                # banner out of that window while "? for shortcuts" alone
                # stays inside it, so `is_at_ready_prompt()` misread READY on
                # a pane still frozen on the banner. That falsely reset this
                # streak to 0 every single poll, so it could never reach
                # `_AUTH_FAILURE_CONFIRM_POLLS` and the pane never confirmed
                # `blocked:provider-account` — the task rode the ordinary
                # ready path down to a blind, silently-lost paste instead
                # (issue #363). `account_pending_reason()` now scans its own
                # wider `_BOOT_MARKER_TAIL_ROWS` window (same fix shape as
                # #284's boot marker) and is grace-gated on
                # `seconds_since_output()`, so it's the reliable signal here
                # — checked on every poll like the prompt-block check above,
                # fails fast instead of riding out the ordinary busy/stall
                # path, which could take up to BUSY_WAIT_CEILING_SEC to say
                # anything concrete about a pane whose provider will never
                # clear this on its own.
                try:
                    _account_reason = pane.session.account_pending_reason(_provider_ap)
                    if not isinstance(_account_reason, str):
                        # Defensive: same unconfigured-mock guard as the
                        # auth-failure check below.
                        _account_reason = None
                except Exception:
                    _account_reason = None
                if _account_reason:
                    account_pending_streak[0] += 1
                else:
                    account_pending_streak[0] = 0
                if _account_reason and account_pending_streak[0] >= _AUTH_FAILURE_CONFIRM_POLLS:
                    account_pending_warned[0] = True
                    sent[0] = True
                    _log_event(
                        "task_deliver_account_pending",
                        project=self._resolve_project(project),
                        role=role_name,
                        provider=_provider_ap,
                        reason=_account_reason,
                    )
                    self._recover_account_pending_pane(
                        role_name,
                        project,
                        pane,
                        task,
                        provider=_provider_ap,
                        reason=_account_reason,
                    )
                    return
            if not auth_failure_warned[0]:
                if _pane_ready_now:
                    # A CLI genuinely stuck on auth can never reach its own
                    # ready prompt — seeing one is proof any auth-failure
                    # marker still visible in the footer region is stale
                    # (e.g. a just-finished test run that printed one of the
                    # generic phrases, now scrolled into the tail rows with
                    # the CLI back at idle). Ready wins: let the normal
                    # ready_streak/_deliver() path below handle this poll
                    # instead of blind-delivering, and reset the streak so a
                    # later genuine relapse still needs its own confirmation.
                    auth_failure_streak[0] = 0
                else:
                    # #248/#247 round 2: recognise a provider CLI's own
                    # auth-failure text as its own state, checked on every
                    # poll like the prompt-block check above — fails fast
                    # instead of riding out the ordinary busy/stall path,
                    # which could take up to BUSY_WAIT_CEILING_SEC (1800s
                    # default) to say anything concrete about a pane that
                    # was never going to recover on its own.
                    try:
                        _provider = getattr(pane.model, "provider_name", None) or "claude"
                        _auth_reason = pane.session.auth_failure_reason(_provider)
                        if not isinstance(_auth_reason, str):
                            # Defensive: a real PtySession always returns str |
                            # None, but a test double / unconfigured mock
                            # session returns a truthy Mock object by default —
                            # never treat that as a genuine auth failure.
                            _auth_reason = None
                    except Exception:
                        _auth_reason = None
                    if _auth_reason:
                        auth_failure_streak[0] += 1
                    else:
                        auth_failure_streak[0] = 0
                    if _auth_reason and auth_failure_streak[0] >= _AUTH_FAILURE_CONFIRM_POLLS:
                        auth_failure_warned[0] = True
                        sent[0] = True
                        _log_event(
                            "task_deliver_auth_failure",
                            project=self._resolve_project(project),
                            role=role_name,
                            provider=_provider,
                            reason=_auth_reason,
                        )
                        # #269: blind-pasting into a CLI that just told us it
                        # isn't signed in only loses the task — unlike the
                        # no-content watchdog's timeout (which can be a slow
                        # boot), an auth-failure marker is a definitive
                        # "this provider is unusable right now" signal, unaffected
                        # by retrying the same provider. Route to the SAME
                        # close+respawn+degrade-to-claude recovery the no-content
                        # watchdog uses below instead, so any provider's auth
                        # failure recovers the same way no-content already does
                        # (previously ONLY no-content ever reached
                        # `provider_override`, so a provider whose CLI prints a
                        # recognisable auth-failure marker — e.g. gemini's "not
                        # signed in" — never degraded at all, #269).
                        self._recover_auth_failed_pane(
                            role_name, project, pane, task, provider=_provider, reason=_auth_reason
                        )
                        return
            no_content_ceiling_ms = _orch_attr("NO_CONTENT_WATCHDOG_SEC", 75) * 1000
            try:
                _no_content = (
                    pane.session is not None
                    and pane.session.is_alive
                    and pane.session.first_content_ts() is None
                )
            except Exception:
                _no_content = False
            if _no_content and elapsed[0] >= no_content_ceiling_ms:
                _no_content_key = _exit_key(project_ns, role_name)
                _ps_watchdog = getattr(self, "_pane_state", {}).get(_no_content_key)
                _no_content_attempts = (
                    _ps_watchdog.no_content_recover_attempts if _ps_watchdog is not None else 0
                )
                # close()+spawn() destroys and recreates the AgentPane widget
                # (paneClosed -> main_window._remove_teammate_pane tears it
                # down; a respawn's _ensure_teammate_pane builds a brand new
                # one) — this `pane`/`_check` closure would be polling a dead
                # object afterward, so recovery hands off to a FRESH
                # `_send_when_ready` call (started once the delayed respawn
                # lands) instead of trying to keep this loop alive. Gated on
                # the PERSISTED PaneState counter, not a local one-shot flag,
                # because that fresh call has its own brand-new closure state
                # — only a value that survives the close()/respawn cycle can
                # cap this at exactly one retry + one degrade overall.
                if _no_content_attempts < 2:
                    sent[0] = True
                    self._recover_no_content_pane(
                        role_name, project, pane, task, degrade=_no_content_attempts >= 1
                    )
                    return
                # Already used both the retry and the degrade attempt, still
                # no content — fall through to the ordinary
                # elapsed[0] >= max_wait_ms path below as the final safety
                # net (blind-deliver, unconfirmed).
            # #284: a ready verdict is not trustworthy while the provider is
            # still booting. `is_at_ready_prompt()` only scans the bottom
            # `_READY_TAIL_ROWS` (6) rows — sized for claude's one-line footer.
            # codex renders a BORDERED composer plus a status bar, so its
            # "esc to interrupt" boot line sits further up and drops out of
            # that window the moment the composer grows by one row (proven:
            # same screen, 3-row composer → not ready; 4-row composer → READY
            # while "Booting MCP server: codex_apps (0s • esc to interrupt)"
            # is plainly on screen). The task then gets pasted into a pane
            # that has not finished starting — the "ส่งงานเร็วเกินไป" the
            # cockpit was accused of, and a much better explanation for #276's
            # lost tasks than anything in the delivery layer itself.
            #
            # The boot marker is checked over its own wider window (see
            # `shows_boot_phase_marker`) precisely because it does NOT depend
            # on where the composer happens to end. Treated as "not ready yet"
            # rather than as a blocker so every existing timeout/ceiling path
            # keeps behaving exactly as before.
            #
            # (#376) `can_accept_input()` folds in `_account_pending_now` on
            # top of the plain ready read — same "not ready yet, keep
            # polling" treatment as `_still_booting`, via the SAME `else:
            # ready_streak[0] = 0` branch below, so a pane frozen on its
            # provider's account-pending banner never accumulates a ready
            # streak no matter how idle its footer looks.
            #
            # (#376 round 2) Same fold-in for `_reason` (the live
            # `_prompt_block_reason()` read above): the earlier fix only
            # warned the Lead once and left the streak counting up regardless
            # — a trust/tty/permission modal drawn over a footer that still
            # reads idle would clear `is_at_ready_prompt()` and eventually
            # reach `_deliver()` through the NORMAL ready path (not the
            # blind-paste timeout branch, the only one `_deliver()` itself
            # already guarded), pasting the task's bytes onto the modal as
            # keystrokes. Re-checked every poll for the same reason
            # `account_pending` is — a one-shot flag can't un-ring this bell
            # once the streak has already advanced.
            if (
                can_accept_input(
                    is_ready=_pane_ready_now,
                    account_pending=_account_pending_now,
                    prompt_blocked=bool(_reason),
                )
                and not _still_booting
            ):
                ready_streak[0] += 1
                # Wait for consecutive ready state before delivering (approx 1.0s / 7 polls of 150ms)
                # to ensure the CLI has stabilized and prevent single-frame flicker.
                # For tests with tiny max_wait_ms, cap the requirement so it can succeed.
                required_polls = min(7, max(1, max_wait_ms // 150 - 1))
                # #404: a provider with a confirmed post-boot settle window
                # (gemini today) needs MORE than the generic 7-poll flicker
                # guard — its composer reads ready before backend account
                # verification has actually settled. Only raises the bar,
                # never lowers it below the tiny-max_wait_ms cap above; still
                # bounded by max_wait_ms itself via the elapsed[0] check
                # below, so a settle window longer than the caller's own
                # timeout still falls through to the ordinary
                # busy/blind-paste path instead of hanging forever.
                if _settle_required_polls > required_polls:
                    required_polls = _settle_required_polls
                if ready_streak[0] >= required_polls:
                    _deliver()
                    return
            else:
                ready_streak[0] = 0
            elapsed[0] += _READY_POLL_INTERVAL_MS
            if elapsed[0] >= max_wait_ms:
                # Hard timeout: pane never reached the ready prompt. That is
                # ALSO exactly what a pane legitimately busy on a prior
                # long-running task looks like (e.g. running a 6-minute test
                # suite) — is_at_ready_prompt() can't distinguish "stuck
                # empty" from "working" (#130, proven 6/6 false positives:
                # `takkub status` showed state=working with progress that had
                # just moved). Reuse the same structural PTY-output signal the
                # self-heal above already depends on (provider-agnostic —
                # works for codex/agy/claude alike, no text-marker parsing) to
                # tell them apart: a busy pane keeps producing output, a stuck
                # one goes silent. Only warn once the pane has been
                # continuously silent for STALL_THRESHOLD_SEC — the same bar
                # `takkub status` already uses to call a pane "stalled" —
                # otherwise keep polling so the task still lands normally the
                # moment the pane returns to ready.
                if _still_booting:
                    # #271: never blind-paste while the provider's own
                    # boot-phase marker (codex "Booting MCP server: …", agy
                    # equivalent) is still on screen — the composer hasn't
                    # rendered yet, so the bytes land as raw keystrokes on
                    # the boot splash and the task is lost outright, not
                    # merely unconfirmed (same risk class as the trust-modal
                    # defer in _deliver() above). Keep waiting past
                    # max_wait_ms instead, capped at the same
                    # BUSY_WAIT_CEILING_SEC ceiling as the busy-pane branch
                    # below so a boot that genuinely never finishes still
                    # gets a last-resort blind paste rather than polling
                    # forever. The [delivery-boot-stall] notice (#254,
                    # boot_stall_warned above) already tells Lead this pane
                    # is stuck here — no separate warning needed.
                    #
                    # #276: the ceiling used to be BUSY_WAIT_CEILING_SEC (30
                    # min) and ended in a blind paste. Both halves were wrong
                    # for THIS state: a boot splash has no composer, so the
                    # paste is lost outright (the comment above says as much),
                    # and half an hour of silence is not a wait Lead can plan
                    # around. Cut it at BOOT_STALL_CEILING_SEC and fail the
                    # delivery out loud instead — a wrong outcome Lead can see
                    # beats a task that quietly stops existing.
                    # (#356) Measured relative to `elapsed_at_session_alive[0]`,
                    # not `elapsed[0]`'s raw value — the latter also carries
                    # whatever time was spent waiting for the session to even
                    # come up (spawn-gate deferral, or a slow spawn under
                    # machine load), which is a different wait with no
                    # ceiling of its own (see the "no session yet" branch
                    # above). Using the raw value here would let that
                    # pre-boot wait eat directly into this budget, tripping
                    # the ceiling on a pane whose OWN boot marker had barely
                    # been on screen at all.
                    boot_ceiling_ms = self._boot_stall_ceiling_sec(project, role_name) * 1000
                    boot_marker_elapsed_ms = elapsed[0] - (elapsed_at_session_alive[0] or 0)
                    if boot_marker_elapsed_ms < boot_ceiling_ms:
                        QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                        return
                    # #387: `elapsed[0]` assumes ticks land every
                    # _READY_POLL_INTERVAL_MS, but a stalled Qt main thread
                    # (the same backlog `_verify`'s _STALL_DEFER_AGE_S guard
                    # already accounts for) delays the NEXT `_check()` call
                    # itself — by the time this branch finally runs, the
                    # boot-phase marker `_still_booting` read moments ago may
                    # already be stale: the pane could have finished booting
                    # and repainted during the very backlog that delayed us
                    # from seeing it. One bounded re-probe (never more than
                    # once per delivery — `boot_ceiling_reprobed` latches)
                    # against a FRESH poll tells that apart from a pane that
                    # is genuinely still stuck before paying the cost of
                    # failing the whole delivery. A machine that stays
                    # stalled past the extra tick still fails out normally.
                    #
                    # #448: this used to gate the re-probe on
                    # `heartbeat_age > _STALL_DEFER_AGE_S` — i.e. only when
                    # the main thread was stalled AT THE EXACT INSTANT the
                    # ceiling fired. A real incident's events.log showed a
                    # `main_thread_stall` 49s before the ceiling check, but
                    # by the time the ceiling ran the heartbeat had already
                    # recovered, so the gate read `heartbeat_age≈0` and the
                    # re-probe never fired (`reprobed=false`) even though a
                    # backlog HAD delayed delivery of the stale
                    # `_still_booting` read moments earlier. The re-probe is
                    # one extra `_READY_POLL_INTERVAL_MS` tick either way —
                    # cheap enough to always spend once per delivery rather
                    # than trying to catch the stall at the one instant that
                    # happens to line up with the ceiling.
                    heartbeat_age = _orch_attr("_main_thread_heartbeat_age", lambda: 0.0)()
                    if not boot_ceiling_reprobed[0]:
                        boot_ceiling_reprobed[0] = True
                        _log_event(
                            "task_deliver_boot_ceiling_reprobe",
                            project=self._resolve_project(project),
                            role=role_name,
                            elapsed_sec=round(boot_marker_elapsed_ms / 1000, 1),
                            heartbeat_age_s=round(heartbeat_age, 2),
                        )
                        QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                        return
                    _log_event(
                        "task_deliver_boot_marker_ceiling_timeout",
                        project=self._resolve_project(project),
                        role=role_name,
                        elapsed_sec=round(boot_marker_elapsed_ms / 1000, 1),
                        reprobed=boot_ceiling_reprobed[0],
                    )
                    sent[0] = True
                    self._fail_boot_stalled_delivery(
                        role_name, project, boot_marker_elapsed_ms / 1000
                    )
                    return
                seconds_since_output = _timing_or_none(pane.session.seconds_since_output())
                stall_threshold_sec = _orch_attr("STALL_THRESHOLD_SEC", 300)
                if seconds_since_output is not None and seconds_since_output < stall_threshold_sec:
                    # Follow-up to #130: the busy grace period above has no
                    # ceiling of its own, so a pane that produces output
                    # forever without ever returning to ready (e.g. a TUI
                    # stuck redrawing a spinner/progress animation on a loop,
                    # never actually accepting input) would poll past this
                    # branch indefinitely with no warning ever reaching the
                    # Lead — the exact silent-drop risk #26 was fixed to
                    # prevent, just reintroduced for the "busy" case instead
                    # of the "stuck empty" one. `elapsed[0]` has been
                    # accumulating since this poll loop started (it is never
                    # reset), so it doubles as the total-wait clock the
                    # ceiling needs.
                    busy_wait_ceiling_ms = _orch_attr("BUSY_WAIT_CEILING_SEC", 1800) * 1000
                    if elapsed[0] < busy_wait_ceiling_ms:
                        if not busy_wait_logged[0]:
                            busy_wait_logged[0] = True
                            _log_event(
                                "task_deliver_wait_extended",
                                project=self._resolve_project(project),
                                role=role_name,
                                seconds_since_output=round(seconds_since_output, 1),
                            )
                            # #144: until now the Lead heard nothing about a
                            # busy-wait extension until either the task
                            # finally landed or the ceiling above fired — up
                            # to BUSY_WAIT_CEILING_SEC (30 min default) later.
                            # Warn once, right as the extension begins, so the
                            # Lead knows delivery is still in flight instead
                            # of silently assuming it landed.
                            self._warn_lead_delivery_busy_wait(
                                role_name, project, seconds_since_output
                            )
                        QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)
                        return
                    # Ceiling reached while the pane was busy the whole time —
                    # a different symptom than the silent/empty case below, so
                    # it gets its own log event (distinct stats) and a warning
                    # that says so (a Lead reading "pane อาจค้าง empty" here
                    # would look for an empty pane and find one full of
                    # output, misdiagnosing it).
                    _log_event(
                        "task_deliver_busy_ceiling_timeout",
                        project=self._resolve_project(project),
                        role=role_name,
                        elapsed_sec=round(elapsed[0] / 1000, 1),
                    )
                    _deliver(unconfirmed=True, busy_ceiling=True)
                    return
                # Paste best-effort (markers may be a false negative) but flag
                # it as unconfirmed so the Lead verifies/re-assigns rather
                # than assuming the task landed (issue #26).
                _deliver(unconfirmed=True)
                return
            QTimer.singleShot(_READY_POLL_INTERVAL_MS, _check)

        # Initial wait before starting the poll loop. Allows the pane UI
        # to settle before we hammer it.
        # Start immediately if the pane is already gate-deferred, as we'll
        # just wait out the gate anyway.
        gate_deferred = getattr(pane, "deferred_spawn", False)
        QTimer.singleShot(0 if gate_deferred else _READY_POLL_FIRST_MS, _check)

    def _swr_poll_prompt_block_and_stall_warnings(
        self,
        boot_stall_elapsed,
        boot_stall_warned,
        pane,
        project,
        project_ns,
        prompt_blocked_elapsed,
        prompt_blocked_warned,
        role_name,
    ):
        """Per-poll prompt-block detection (#186) and busy/stall warnings (#254/#271) (extracted from `_check`, 2026-10-24)."""
        _BOOT_MARKER_TAIL_ROWS = None
        _reason = None
        _still_booting = None
        # #186: recognise "blocked on a prompt that needs a keypress" as
        # its own state, checked on every poll independent of
        # elapsed/max_wait_ms — NOT folded into the busy/stall split
        # below, which only runs once the hard timeout has already fired
        # and can't tell a periodically-redrawing modal apart from
        # genuine work output. Computed every poll (not just once) so
        # the ready-streak gate further down can reuse the live read —
        # see its (#376 round 2) comment for why: a modal can sit
        # directly over a footer that still reads idle, so a stale
        # "already warned" flag must not let the streak keep advancing.
        _reason = _prompt_block_reason(pane.session)
        if _reason == "feedback":
            try:
                from .provider_spec import feedback_prompt_skip_key_for

                _ps_fb = self._ps(f"{project_ns}::{role_name}")
                _now_fb = time.time()
                if (_now_fb - _ps_fb.feedback_prompt_dismiss_ts) >= _FEEDBACK_SKIP_COOLDOWN_S and (
                    _ps_fb.feedback_prompt_dismiss_attempts < _FEEDBACK_SKIP_MAX_ATTEMPTS
                ):
                    _prov = (
                        getattr(getattr(pane, "model", None), "provider_name", None)
                        or getattr(pane, "provider", None)
                        or "gemini"
                    )
                    _skip_key = feedback_prompt_skip_key_for(_prov) or "0\r"
                    pane.session.write(_skip_key)
                    _ps_fb.feedback_prompt_dismiss_ts = _now_fb
                    _ps_fb.feedback_prompt_dismiss_attempts += 1
                    _log_event(
                        "feedback_prompt_auto_skipped",
                        project=project_ns,
                        role=role_name,
                        provider=_prov,
                        at="delivery",
                        attempts=_ps_fb.feedback_prompt_dismiss_attempts,
                    )
            except Exception:
                pass
        if _reason:
            prompt_blocked_elapsed[0] += _READY_POLL_INTERVAL_MS
            if (
                not prompt_blocked_warned[0]
                and prompt_blocked_elapsed[0] >= _PROMPT_BLOCK_WARNING_GRACE_MS
            ):
                prompt_blocked_warned[0] = True
                _log_event(
                    "task_deliver_blocked_on_prompt",
                    project=self._resolve_project(project),
                    role=role_name,
                    reason=_reason,
                )
                self._warn_lead_delivery_blocked_prompt(role_name, project, _reason)
        else:
            prompt_blocked_elapsed[0] = 0
        # #271: computed once per poll (not just while the #254 warning
        # below is still armed) so the elapsed>=max_wait_ms blind-paste
        # guard further down can reuse the SAME read instead of calling
        # shows_startup_marker() a second time — a live session would
        # answer identically either way, but a second call also desyncs
        # any test double driven by a finite side_effect sequence.
        try:
            # #281: boot-phase ONLY. `shows_startup_marker()` also covers
            # "mid-turn with a queued message", which codex displays the
            # whole time it is working — reading that as "stuck at boot"
            # is what warned about (and, under #276's ceiling, would have
            # killed) panes that were working perfectly well.
            # #284: widened window — see `shows_boot_phase_marker`'s
            # docstring for why delivery specifically cannot use the tight
            # one.
            from .pty_session import _BOOT_MARKER_TAIL_ROWS

            _still_booting = pane.session.shows_boot_phase_marker(rows=_BOOT_MARKER_TAIL_ROWS)
            if not isinstance(_still_booting, bool):
                # Defensive: a real PtySession always returns bool, but a
                # test double / unconfigured mock session returns a
                # truthy Mock object by default — never treat that as a
                # genuine boot-phase marker hit (same guard as the
                # auth-failure check below).
                _still_booting = False
        except Exception:
            _still_booting = False
        if not boot_stall_warned[0]:
            # #254: same "checked every poll, own escalation" shape as
            # the prompt-block check above, for the same reason —
            # a continuously-redrawing boot spinner (codex/agy loading a
            # configured MCP server) keeps seconds_since_output() low
            # forever, so the busy/stall split further below (which only
            # engages once the ordinary delivery timeout has already
            # fired) would silently extend #144's busy-wait for up to
            # BUSY_WAIT_CEILING_SEC with no further signal. Escalating
            # far earlier, on a short CONTINUOUS streak, gives Lead
            # something concrete to act on well before that.
            if _still_booting:
                boot_stall_elapsed[0] += _READY_POLL_INTERVAL_MS
                if boot_stall_elapsed[0] >= _orch_attr("BOOT_STALL_GRACE_SEC", 110) * 1000:
                    boot_stall_warned[0] = True
                    _log_event(
                        "task_deliver_boot_stall",
                        project=self._resolve_project(project),
                        role=role_name,
                        elapsed_sec=round(boot_stall_elapsed[0] / 1000, 1),
                    )
                    self._warn_lead_delivery_boot_stall(
                        role_name, project, boot_stall_elapsed[0] / 1000
                    )
            else:
                boot_stall_elapsed[0] = 0
        return _BOOT_MARKER_TAIL_ROWS, _reason, _still_booting

    def _send_when_ready_no_repaste(
        self,
        role_name: str,
        task: str,
        *,
        project: str | None = None,
        max_wait_ms: int | None = None,
    ) -> None:
        """Dispatch with the v2 no-repaste flag and legacy override support."""
        target = self._send_when_ready
        try:
            parameters = tuple(inspect.signature(target).parameters.values())
            parameter_names = {parameter.name for parameter in parameters}
            accepts_kwargs = any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
            )
        except (TypeError, ValueError):
            parameter_names = set()
            accepts_kwargs = True
        kwargs = {}
        if accepts_kwargs or "project" in parameter_names:
            kwargs["project"] = project
        if max_wait_ms is not None and (accepts_kwargs or "max_wait_ms" in parameter_names):
            kwargs["max_wait_ms"] = max_wait_ms
        if accepts_kwargs or "allow_repaste" in parameter_names:
            kwargs["allow_repaste"] = False
        target(role_name, task, **kwargs)

    def _pane_shows_real_progress(self, project_ns: str, role_name: str) -> bool:
        """(#359) True if *role_name*'s pane is alive, in the "working"
        state, and produced PTY output within `_PROGRESS_QUIET_THRESHOLD_S`
        — i.e. it is unmistakably doing something right now, regardless of
        what the delivery-tracking state machine (UNCERTAIN / stale-reap)
        separately concluded about whether its confirmation was seen. Used
        to suppress a delivery-uncertain/stale-reap notice that would
        otherwise send Lead to reassign a task onto a pane already working
        it — a real near-miss on a long task paste whose ingest time
        outran the fixed delivery TTL.

        Deliberately narrow (state + very recent output only) rather than
        trying to prove the SPECIFIC delivery landed — that proof is
        exactly what's ambiguous here (see `_delayed_enter_verified`'s own
        docstring on why "ready + empty box" can't be resolved definitively
        for every provider/timing combination). This only answers "is
        something clearly happening on this pane right now", which is
        enough to know a reassign would be premature.

        Thin wrapper over `_pane_progress_reason` — see that method (#490)
        for the second-tier check this now falls back to when the pane has
        gone quiet longer than `_PROGRESS_QUIET_THRESHOLD_S`.
        """
        return self._pane_progress_reason(project_ns, role_name) is not None

    def _pane_progress_reason(self, project_ns: str, role_name: str) -> str | None:
        """Evidence-returning version of `_pane_shows_real_progress`: the
        specific signal that proved the pane alive, or ``None`` if none did.

        (#490) A quiet-for-30s verdict from PTY output alone is only as
        fresh as the PTY reader thread's own timestamp bookkeeping, which
        stalls under the exact same heavy-CPU-load GIL convoy that starves
        the orchestrator's watchdog tick (see `lead_typing_lag` reports on
        that same convoy) — a pane can genuinely still be mid-task the whole
        time and still read as "quiet too long" purely from scheduling lag,
        not because it stopped. Field case: a task ran >20 minutes under
        heavy machine load and finished with an ordinary `takkub done`, yet
        the stale-reap sweep saw a stale quiet reading partway through and
        nearly told Lead to reassign it.

        Once PTY output alone can't clear the pane, falls back to
        `_stale_marker_liveness` (#468) — the provider's own transcript/
        session file touched within `WATCHDOG_LIVENESS_FRESH_S`, or a live
        non-scaffolding child process under the pane — resolved from the
        provider's own on-disk state rather than the PTY reader thread, so
        it survives exactly the reader-thread lag that makes the primary
        check unreliable under heavy load. Covers every provider
        `token_meter.resolve_pane_session` knows (claude/codex/gemini(-agy)/
        opencode/cursor) via the same generic `effective_provider_for`
        resolver the rest of the engine uses — never a claude-only signal.
        Best-effort end to end: any probe failure counts as "no evidence",
        never as proof of death.

        (#570) The primary check used to be raw `seconds_since_output()` —
        ANY PTY byte, including an animated spinner or a scrolling marquee
        status line, counts as "output". Confirmed field incident: a gemini
        pane sat on a "Planning Reproducible Test Design" marquee for ~4h
        with zero tool calls, and this exact check fired
        `delivery_stale_reap_suppressed reason=recent_output` at the tail
        end of that stall — the marquee's own animation bytes were "recent"
        even though nothing real had happened in hours. Swapped for
        `_compute_last_progress_ts` (orchestrator.py): the same
        spinner/marquee-filtered content-hash clock `_check_stuck_panes`
        maintains, plus screenshot-mtime and last-send/`takkub progress`
        signals — same 30s freshness window, just content-aware instead of
        byte-aware.
        """
        pane = self._project_panes(project_ns).get(role_name)
        if pane is None or pane.session is None or not pane.session.is_alive:
            return None
        if getattr(pane, "state", None) != "working":
            return None
        try:
            last_progress_ts = self._compute_last_progress_ts(role_name, project_ns, pane)
            quiet_for = (time.time() - last_progress_ts) if last_progress_ts else None
        except Exception:
            quiet_for = None
        if quiet_for is not None and quiet_for < _PROGRESS_QUIET_THRESHOLD_S:
            return "recent_content_progress"
        try:
            from .provider_config import effective_provider_for

            provider = effective_provider_for(role_name, project=project_ns)
            alive, reason, _age, _children = self._stale_marker_liveness(
                project_ns, role_name, pane, pane.session, provider, time.time()
            )
        except Exception:
            return None
        return reason if alive else None

    def _reap_stale_deliveries(self) -> None:
        """Sweep `_delivery_manager` for deliveries that have been stuck in
        an in-flight state (never confirmed accepted) past their TTL and
        tell Lead about each one (issue #255 item 3).

        `DeliveryManager.expire_stale()` existed with zero callers before
        this — a delivery that never settles (never reaches ACCEPTED,
        UNCERTAIN, or FAILED) just sat in the registry forever with no
        signal to Lead beyond whatever the delivery poll loop itself
        already sent while it was still running. Wired into the same 5s
        tick as the other watchdog sub-checks in `_check_idle_teammates`
        (orchestrator.py) so this runs even for a delivery whose owning
        `_send_when_ready` poll loop already gave up and stopped ticking on
        its own (`sent[0] = True` paths) without ever reaching a terminal
        DeliveryManager state — the one gap none of the poll loop's own
        one-shot warnings above cover.

        (#359/#490) Before notifying, checks `_pane_progress_reason` — a
        long task paste can outlast the fixed TTL to ingest even though it
        genuinely landed, and the pane is by then visibly working it (or, on
        a heavily loaded machine, its transcript/child process is the only
        evidence still fresh — see that method's docstring). The delivery is
        still reaped either way (its OWN confirmation really is stale — this
        only decides whether to also cry wolf to Lead about it).

        (#464/#490) The two outcomes get two entirely different treatments,
        not two wordings of the same notice: found-evidence is "no action
        needed" and must never reach Lead at all (`delivery_stale_reap_
        suppressed`, events.log only, with the specific signal that cleared
        it) — a message that hedges "reassign, unless you find it's actually
        fine" inside the same notice just re-delegates a decision this
        method can already make. No-evidence is the only case that reaches
        Lead, and says so plainly (no hedge), since by then every liveness
        signal this file knows how to check has already come back empty."""
        delivery_manager = getattr(self, "_delivery_manager", None)
        if delivery_manager is None:
            return
        for delivery in delivery_manager.expire_stale():
            reason = self._pane_progress_reason(delivery.project_id, delivery.pane_id)
            if reason is not None:
                _log_event(
                    "delivery_stale_reap_suppressed",
                    role=delivery.pane_id,
                    project=delivery.project_id,
                    delivery_id=delivery.delivery_id,
                    reason=reason,
                )
                continue
            # #652: `expire_stale` can only reap a given delivery once, but a
            # pane that keeps being re-queued (a dead pane whose task is
            # re-delivered) produces a NEW delivery each round — Lead got the
            # same notice 4-5 times, ~20s apart, for one task, and it only
            # stopped when Lead closed the pane by hand. One notice per pane
            # per cooldown; the rest are audit-log only.
            seen = getattr(self, "_stale_reap_notified", None)
            if seen is None:
                seen = self._stale_reap_notified = {}
            reap_key = (delivery.project_id, delivery.pane_id)
            now_ts = time.time()
            last_ts = seen.get(reap_key)
            if last_ts is not None and (now_ts - last_ts) < _STALE_REAP_NOTICE_COOLDOWN_S:
                _log_event(
                    "delivery_stale_reap_suppressed",
                    role=delivery.pane_id,
                    project=delivery.project_id,
                    delivery_id=delivery.delivery_id,
                    reason="already_notified_for_this_pane",
                    since_s=round(now_ts - last_ts, 1),
                )
                continue
            seen[reap_key] = now_ts
            self._notify_lead(
                delivery.project_id,
                f"⚠️ [delivery-stale-reap] task delivery ค้างอยู่สำหรับ {delivery.pane_id} "
                f"นานเกิน {delivery.expires_at - delivery.created_at:.0f}s โดยไม่ยืนยันว่า "
                f"ถึงมือ ({delivery.state.value}) และไม่พบสัญญาณว่า pane ยังทำงานอยู่ "
                f"(ไม่มี PTY output ล่าสุด, ไม่มี transcript/child process ที่ยังรัน) — "
                f"ยกเลิก delivery นี้แล้ว แนะนำเปิด pane ดูตรงๆ ก่อน assign ใหม่ (issue #255/#490)",
                from_role="system",
                note="delivery_stale_reap",
                kind="delivery-stale-reap",
            )
            _log_event(
                "delivery_stale_reaped",
                role=delivery.pane_id,
                project=delivery.project_id,
                delivery_id=delivery.delivery_id,
            )

    def _warn_lead_delivery_blocked_prompt(
        self, role_name: str, project: str | None, reason: str
    ) -> None:
        """Tell the Lead, once, the first delivery poll that finds the target
        pane sitting on an interactive prompt requiring a keypress (trust/
        onboarding modal, or a generic shell y/N) — fired immediately on
        detection, regardless of elapsed time, unlike the busy-wait (#144)
        and unconfirmed (#26) warnings below which only fire once the normal
        delivery timeout has already passed.

        Before this (#186) a modal that periodically redraws (a spinner,
        agy's boot-phase "verifying your account" text) advanced
        `seconds_since_output()` exactly like ordinary generation, so it was
        silently folded into the #144 busy-wait extension — the Lead heard
        nothing concrete until either it cleared on its own or the
        BUSY_WAIT_CEILING_SEC ceiling fired, up to 30 minutes later. Most
        providers auto-answer this within seconds (`_auto_trust`), so this
        warning is informational, not necessarily actionable — but a Lead
        who never sees it has no way to tell "quietly progressing" from
        "stuck needing a keypress" apart. Callers gate on their own one-shot
        flag (`prompt_blocked_warned` in _send_when_ready's `_check`
        closure) so this fires at most once per delivery. No-op when warning
        the Lead about itself."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        kind = {
            "trust": "trust/onboarding modal",
            "permission": "tool-permission approval dialog",
            "feedback": "CLI survey/feedback prompt",
        }.get(reason, "interactive shell prompt")
        msg = (
            f"⚠️ [delivery-blocked-prompt] {role_name} pane ติดอยู่ที่ {kind} "
            f"ที่ต้องกดตอบก่อนถึงจะรับ task ได้ — cockpit กำลัง auto-answer อยู่ "
            f"ถ้ายังไม่เคลียร์เองให้เข้าไปดู pane ตรงๆ (issue #186)"
        )
        self._notify_lead(project_ns, msg, kind="delivery-blocked-prompt")
        _log_event(
            "delivery_blocked_prompt_warned",
            role=role_name,
            project=project_ns,
            reason=reason,
        )

    def _warn_lead_delivery_blocked_ceiling(
        self, role_name: str, project: str | None, reason: str
    ) -> None:
        """Tell the Lead a delivery gave up WITHOUT pasting — the target pane
        was still sitting on an interactive prompt after the full
        `_PROMPT_BLOCK_DEFER_CEILING_MS` grace past `_warn_lead_delivery_
        blocked_prompt`'s first warning (#484).

        Distinct from `_warn_lead_delivery_unconfirmed` (paste attempted,
        landing unknown) — here the task was deliberately NOT pasted, since
        the modal was still confirmed present: writing into it would answer
        the modal instead of reaching the composer, sometimes fatally (a
        stray keystroke can land on "No, exit" and kill the pane). The task
        text was never delivered at all; `takkub task show`/status must
        reflect that plainly rather than reading as delivered-but-unclear."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        kind = {
            "trust": "trust/onboarding modal",
            "permission": "tool-permission approval dialog",
            "account_pending": "account-pending gate",
            "feedback": "CLI survey/feedback prompt",
            "ownership_lock": "session ownership lock (open in another app)",
        }.get(reason, "interactive shell prompt")
        msg = (
            f"⚠️ [delivery-blocked-ceiling] {role_name} pane ยังติดอยู่ที่ {kind} "
            f"ไม่ยอมเคลียร์เอง — cockpit ยกเลิกการ paste แล้ว (ไม่ใช่ paste แบบ blind) "
            f"เพราะ paste ตอนนี้จะไปโดน modal แทน task text ไม่เคยถึงมือ {role_name} เลย "
            f"— เข้าไปดู pane ตรงๆ แล้วตอบ modal เอง หรือ close แล้ว assign ใหม่ (issue #484)"
        )
        self._notify_lead(project_ns, msg, kind="delivery-blocked-ceiling")
        _log_event(
            "delivery_blocked_ceiling_warned",
            role=role_name,
            project=project_ns,
            reason=reason,
        )

    def _warn_lead_delivery_uncertain(
        self, role_name: str, project: str | None, *, stuck_in_composer: bool = False
    ) -> None:
        """Tell the Lead that a delivery ended in UNCERTAIN — the pane was
        back at its ready prompt after every Enter resend was spent, so the
        task may never have been submitted at all.

        Before this, UNCERTAIN was a dead end: `mark_uncertain` set the state
        and nothing else happened — no escalation, no reaper, no notice. The
        Lead went on believing the pane was working while the task sat unsent
        in the composer or vanished, and `takkub status` showed a pane that
        looked busy (reported 2026-08-21 on a gemini pane, twice in one
        session). Whether it landed is genuinely unknown here, hence a
        warning rather than a FAILED: `_delayed_enter_verified`'s
        "ready + empty box" signal cannot tell "already submitted" from
        "still holding the unsent text" apart, which is the same ambiguity
        that keeps automated repaste off for task bodies (#134) — so the
        cockpit says what it saw and leaves the call to a human instead of
        writing a second copy into the composer.

        Fires once per delivery, from `_on_settled`'s single terminal branch.
        No-op when warning the Lead about itself.

        (#359) Also a no-op when `_pane_shows_real_progress` sees the pane
        already alive/working with very recent output — a long task paste
        can settle on "still at ready prompt" before the CLI visibly starts
        processing it even though the paste landed; this is the same
        false-positive `_reap_stale_deliveries` guards against, checked
        here too since `_on_settled` may call this before that fresh output
        arrives.
        """
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        if not stuck_in_composer and self._pane_shows_real_progress(project_ns, role_name):
            _log_event("delivery_uncertain_suppressed", role=role_name, project=project_ns)
            return
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        msg = (
            f"⚠️ [delivery-uncertain] {role_name} pane กลับไปอยู่ที่ ready prompt หลัง resend "
            f"Enter จนครบ — ใบงานอาจไม่ได้ถูก submit จริง (ค้างอยู่ในช่องพิมพ์ หรือหายไปเลย) "
            f"cockpit ไม่ paste ซ้ำให้เอง (#134) — ถ้า {role_name} status ยังเป็น working "
            f"อยู่ (`takkub status`) ไม่ต้อง assign ใหม่ — เปิด pane ดูตรงๆ ก่อน แล้ว assign "
            f"ใหม่เฉพาะตอนที่ยืนยันแล้วว่าไม่ถึงมือจริง"
        )
        self._notify_lead(project_ns, msg, kind="delivery-uncertain")
        # #1108: the next `takkub send` into this pane must not raise the same
        # doubt about the same delivery again.
        delivery_id = getattr(self, "_last_delivery_ids", {}).get((project_ns, role_name))
        if delivery_id:
            self.__dict__.setdefault("_uncertain_alerted", set()).add(delivery_id)
        _log_event("delivery_uncertain_warned", role=role_name, project=project_ns)

    def _warn_lead_delivery_composer_stuck(self, role_name: str, project: str | None) -> None:
        """Tell the Lead a delivery is stuck as an unsubmitted draft because the
        target provider needs its busy-queue key, not Enter (#721).

        Distinct from `_warn_lead_delivery_uncertain`: that fires when a pane
        returns to its ready prompt after Enter resends; this fires when the
        pane is STILL busy and the paste never confirmed into the provider's
        queue (codex's "tab to queue message" footer stayed up, no
        "Queued follow-up inputs" ever appeared). The right manual fix is to
        open the pane and press the provider's queue key (Tab) once — an
        automatic Tab here could land on a pane that has since moved on, so
        the cockpit reports and leaves the keystroke to a human.
        Fires once per delivery, from `_on_settled`'s single terminal branch.
        No-op when warning the Lead about itself."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        target_pane = self._project_panes(project_ns).get(role_name)
        pane_model = getattr(target_pane, "model", None)
        provider = getattr(pane_model, "provider_name", None)
        if not provider:
            from .provider_config import effective_provider_for

            provider = effective_provider_for(role_name, project=project_ns)
        provider = (provider or "").strip().lower()

        if provider == "codex":
            provider_guidance = (
                "(codex ต้องกด Tab เพื่อ queue ข้อความ — Enter ไม่ส่งตอนมี turn ค้าง) "
                f"แต่ข้อความยังไม่ยืนยันเข้าคิว จึงค้างเป็น draft ในช่องพิมพ์ — เปิด pane {role_name} "
                "แล้วกด Tab เพื่อ queue เองถ้ายังไม่ถูกส่ง (issue #721)"
            )
        elif provider == "gemini":
            provider_guidance = (
                f"(gemini/agy กำลังประมวลผล) ข้อความยังไม่ยืนยันเข้าคิวใน composer — "
                f"เปิด pane {role_name} เพื่อตรวจคิวข้อความ (Press up to edit queued messages) (issue #831)"
            )
        else:
            provider_guidance = (
                f"({provider or 'provider'} ยัง busy อยู่) แต่ข้อความยังไม่ยืนยันเข้าคิว — "
                f"เปิด pane {role_name} เพื่อตรวจสถานะในช่องพิมพ์"
            )
        msg = f"⚠️ [delivery-stuck] {role_name} pane ยัง busy อยู่ {provider_guidance}"
        self._notify_lead(project_ns, msg, kind="delivery-stuck")
        _log_event("delivery_stuck_warned", role=role_name, project=project_ns, provider=provider)

    def _warn_lead_delivery_blocked(self, role_name: str, project: str | None) -> None:
        """Tell the Lead that an assign was dropped by the single-flight gate
        instead of letting it look like it worked (#339).

        `takkub assign` answers `ok: task queued` the moment the task is
        accepted for delivery, and this branch returns BEFORE anything is
        written — so a blocked assign was indistinguishable from a delivered
        one from the CLI, from `takkub status` (still `working`), and from
        the Lead's side. The only trace was one line in events.log.

        Now that UNCERTAIN releases the slot, reaching here means a write is
        genuinely still in flight, so "wait for it, then retry" is real
        advice rather than a two-minute dead end.
        """
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        msg = (
            f"🚨 [delivery-blocked] ใบงานที่เพิ่ง assign ให้ {role_name} **ไม่ได้ถูกส่ง** — "
            f"pane นี้ยังมีใบก่อนหน้าเขียนค้างอยู่ (single-flight) ใบใหม่เลยถูกทิ้ง "
            f"ทั้งที่ `takkub assign` ตอบ ok ไปแล้ว · รอให้ใบเดิมจบแล้ว assign ซ้ำอีกครั้ง"
        )
        self._notify_lead(project_ns, msg, kind="delivery-blocked")
        _log_event("delivery_blocked_warned", role=role_name, project=project_ns)

    def _warn_lead_delivery_busy_wait(
        self, role_name: str, project: str | None, seconds_since_output: float
    ) -> None:
        """Tell the Lead, once, the moment an assign enters the #130
        busy-wait extension — the target pane never reached its ready prompt
        within the normal delivery timeout but is still producing output, so
        delivery keeps polling/resending rather than giving up. Before this
        (#144) the Lead heard nothing about that until either the task landed
        or the BUSY_WAIT_CEILING_SEC absolute ceiling fired, up to 30 minutes
        later by default — this fires right as the wait begins instead.
        Callers gate on their own one-shot flag (``busy_wait_logged`` in
        _send_when_ready's ``_check`` closure) so this is called at most once
        per delivery, keeping it from flooding the Lead on every 150 ms poll.
        No-op when warning the Lead about itself."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        ceiling_sec = _orch_attr("BUSY_WAIT_CEILING_SEC", 1800)
        msg = (
            f"⏳ [delivery-busy-wait] {role_name} pane ยังไม่ถึง ready prompt แต่มี output "
            f"ล่าสุดเมื่อ {seconds_since_output:.0f}s ที่แล้ว (ยังไม่นิ่ง) — "
            f"task ยังไม่ถึงมือ กำลังรอ/จะ resend ต่อจนกว่าจะ ready หรือครบ {ceiling_sec}s "
            f"(issue #144)"
        )
        # #280: the definition of a status update — the pane is alive, delivery
        # is still trying, and the most likely next thing to happen is that it
        # works. Held for the pane's own report unless the policy asks for live
        # narration.
        if self._record_pane_health(
            project_ns,
            role_name,
            "delivery-busy-wait",
            f"delivery รอ ready prompt (เงียบ {seconds_since_output:.0f}s)",
            live_body=msg,
        ):
            self._notify_lead(project_ns, msg, kind="delivery-busy-wait")
        _log_event(
            "delivery_busy_wait_warned",
            role=role_name,
            project=project_ns,
            seconds_since_output=round(seconds_since_output, 1),
        )

    def _boot_stall_ceiling_sec(self, project: str | None, role_name: str) -> int:
        """(#407) How long a CONTINUOUS boot-marker streak may run before
        `_fail_boot_stalled_delivery` cuts it: `BOOT_STALL_CEILING_SEC`
        (300 s), widened to ``BOOT_STALL_GRACE_SEC + MCP_STARTUP_TIMEOUT_SEC ×
        N`` when the pane was spawned with N cockpit-injected MCP servers
        (`PaneState.mcp_server_count`, stamped by spawn from the argv it
        actually launched with).

        Why: the 300 s ceiling was sized against each provider's OWN
        cold-boot allowance (90 s) plus codex's ~61 s baseline — before MCP
        injection gave every server its own 120 s `startup_timeout_sec` /
        `MCP_TIMEOUT`. #407 reproduced a codex QA pane (playwright +
        chrome-devtools, cold npx cache, low RAM) still legitimately inside
        that budget at 300 s and getting failed + torn down for it. A pane
        with no MCP servers keeps the original ceiling exactly; every
        provider gets the same arithmetic (#103)."""
        base = int(_orch_attr("BOOT_STALL_CEILING_SEC", 300))
        try:
            project_ns = self._resolve_project(project)
            ps = getattr(self, "_pane_state", {}).get(f"{project_ns}::{role_name}")
            count = int(getattr(ps, "mcp_server_count", 0) or 0)
        except Exception:
            count = 0
        if count <= 0:
            return base
        per_server = int(_orch_attr("MCP_STARTUP_TIMEOUT_SEC", 120))
        grace = int(_orch_attr("BOOT_STALL_GRACE_SEC", 110))
        return max(base, grace + per_server * count)

    def _boot_stall_ram_context(self) -> str:
        """(#407) One-line low-RAM annotation for boot-stall notices when the
        resource governor's latest sample sits under its own pause line —
        the condition #407's reproduction ran under (4.4 GB free of 40 GB)
        and the single biggest multiplier on a cold `npx` MCP start. Empty
        when RAM is fine or the governor isn't wired (tests)."""
        gov = getattr(self, "_resource_governor", None)
        if gov is None:
            return ""
        try:
            _cpu, ram = gov.current_metrics()
            floor = float(gov.limits.min_available_ram_percent)
        except Exception:
            return ""
        if ram >= floor:
            return ""
        return (
            f" · ⚠️ RAM ว่างเหลือ {ram:.0f}% (ต่ำกว่าเส้น governor {floor:.0f}%) — "
            f"MCP/CLI cold start ช้ากว่าปกติได้หลายเท่า (#407) "
            f"ปิดโปรแกรมอื่นหรือรอ RAM ว่างก่อน assign ใหม่"
        )

    def _fail_boot_stalled_delivery(
        self, role_name: str, project: str | None, elapsed_sec: float
    ) -> None:
        """(#276) End a delivery whose target pane never left its provider's
        boot phase, as an explicit FAILURE rather than a blind paste.

        Routed through `done(failed=True, force=True)` on purpose instead of
        hand-rolling a notice: that is the one path that already flips the
        task-ledger row to `fail`, marks the delivery failed, emits the
        blocking FAILED notice with Lead's fix-loop proposal, and tears the
        pane down — every consumer of "this task ended badly" stays consistent
        with an ordinary `takkub done --fail`. `force=True` is required
        because the pane never received the task (that is the whole point),
        which is exactly what the #278 done-gate refuses for a pane reporting
        on its own behalf.

        Provider-neutral (#103): the boot-marker streak that leads here comes
        from each provider spec's own startup markers, and nothing below is
        claude- or codex-specific.
        """
        project_ns = self._resolve_project(project)
        _log_event(
            "delivery_boot_timeout_failed",
            role=role_name,
            project=project_ns,
            elapsed_sec=round(elapsed_sec, 1),
        )
        note = (
            f"[boot-timeout] pane ของ {role_name} ไม่เคยผ่าน boot phase เลยภายใน "
            f"{elapsed_sec:.0f}s — task ไม่เคยถูกส่งเข้าไป จึงยังไม่ได้เริ่มทำแม้แต่นิดเดียว "
            f"(ไม่ใช่งานที่ทำแล้วล้มเหลว) · cockpit ปิด pane นี้ทิ้งพร้อมเหตุผลแทนที่จะรอต่อ "
            f"หรือ paste ลงหน้า boot ที่ไม่มีช่องรับข้อความ · task เดิมยังอยู่ครบ: "
            f"`takkub task show --role {role_name}` · สั่งใหม่ด้วย provider อื่นได้ทันที: "
            f"`takkub assign --role {role_name} --provider claude ...` "
            f"(assign ใหม่แบบไม่ระบุ --provider จะไปติด provider เดิมซ้ำ) (issue #276)"
            f"{self._boot_stall_ram_context()}"
        )
        try:
            self.done(role_name, note=note, project=project_ns, failed=True, force=True)
        except Exception as exc:  # never let the failure path itself vanish
            _log_event(
                "delivery_boot_timeout_report_failed",
                role=role_name,
                project=project_ns,
                error=str(exc)[:200],
            )
            self._notify_lead(
                project_ns,
                f"⛔ [{role_name} FAILED] {note}",
                from_role="system",
                kind="delivery-boot-timeout-failed",
            )

    def _warn_lead_delivery_boot_stall(
        self, role_name: str, project: str | None, elapsed_sec: float
    ) -> None:
        """Tell the Lead, once, when a delivery poll sees the target pane's
        provider CLI CONTINUOUSLY showing its own boot-phase marker (e.g.
        codex/agy "Booting MCP server: …") for BOOT_STALL_GRACE_SEC straight
        — issue #254.

        Deliberately a SEPARATE notice from the generic busy-wait one
        (#144) above, fired much earlier (~BOOT_STALL_GRACE_SEC, ~2 min
        default) and worded as an actionable escalation rather than a
        progress update: a real incident sat in this exact state with the
        task NEVER pasted at all (composer still on its startup
        placeholder) all the way to the 30-minute BUSY_WAIT_CEILING_SEC —
        #144's single "still waiting" notice at the top of that window gave
        Lead nothing concrete to act on in the meantime. Names the specific
        symptom (boot, not generic busy) and the manual recovery — the
        escape hatch this issue asked for, short of a one-command restart
        primitive: close the wedged pane and reassign, since the task text
        itself survives via the ledger (`takkub task show`).

        Callers gate on their own one-shot flag (``boot_stall_warned`` in
        _send_when_ready's ``_check`` closure) so this fires at most once
        per delivery. No-op when warning the Lead about itself.

        #270: deliberately NOT auto-degraded like the no-content/auth-failure
        watchdogs (see ``_recover_broken_pane``) — a continuous boot marker
        means the CLI IS rendering and could still clear on its own (a slow
        first-cold-start MCP handshake, for example), unlike those two which
        are definitive dead ends. Auto-killing a pane that was about to
        succeed would waste the boot time already sunk and could paper over
        a real config bug (e.g. a broken MCP server entry) Lead should
        actually see and fix rather than have silently substituted away.
        So this stays Lead's call — but the notice now names the concrete
        `--provider` escape hatch (issue #270) instead of only "close and
        reassign", since a plain reassign to the SAME stuck provider just
        stalls again."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        # #278 measured `codex exec "reply with the single word: ok"` at 61s
        # wall-clock on this machine with `codex mcp list` reporting NO MCP
        # servers configured at all — so the old wording's "(กำลังโหลด MCP
        # server)" was an assertion the cockpit cannot make. All it actually
        # observes is the provider's own startup marker still on screen; the
        # cause may equally be the CLI's own slow cold start. Say only what
        # was seen, and let `_run_boot_diagnostic_async` (#273) below supply
        # the real per-provider detail when it can.
        ceiling_sec = self._boot_stall_ceiling_sec(project, role_name)
        # #281: the pane is displaying exactly which MCP servers it is waiting
        # on ("Starting MCP servers (0/3): codex_apps, context7, graft"). That
        # line is what makes a stuck boot actionable, and `codex mcp list` —
        # the diagnostic this notice used to imply — cannot see cockpit-
        # injected servers at all.
        detail = ""
        try:
            pane_for_detail = self._project_panes(project_ns).get(role_name)
            sess = getattr(pane_for_detail, "session", None)
            raw_detail = sess.boot_phase_detail() if sess is not None else ""
            if isinstance(raw_detail, str):
                detail = raw_detail
        except Exception:
            detail = ""
        detail_line = f"\nจอ pane บอกว่า: {detail}" if detail else ""
        msg = (
            f"⛔ [delivery-boot-stall] {role_name} pane ยังค้างอยู่ที่ boot phase "
            f"(ยังโชว์ startup marker ของ provider) มาแล้ว {elapsed_sec:.0f}s ติดต่อกันโดยไม่ถึง "
            f"ready prompt — task ยังไม่ถูกส่งเข้าไปเลย นี่ต่างจาก [delivery-busy-wait] ทั่วไป "
            f"(#144) เพราะ pane นี้ยังไม่เริ่มทำงาน ไม่ใช่กำลังทำงานอยู่ "
            f"ถ้าไม่คลี่คลายเองภายใน {ceiling_sec}s cockpit จะปิด pane + mark task เป็น FAILED ให้เอง "
            f"(#276) ไม่ต้องเฝ้า · ถ้าจะลัดเลย: `takkub close --role {role_name}` แล้ว "
            f"`takkub assign --role {role_name} --provider claude ...` เพื่อบังคับ spawn ใหม่ด้วย "
            f"claude แทน provider เดิมที่ค้าง (#270 — assign ใหม่แบบไม่ระบุ --provider จะไปติด "
            f"provider เดิมซ้ำ) task เดิมดูได้ผ่าน `takkub task show --role {role_name}` (issue #254)"
            f"{detail_line}"
        )
        # #280: a slow boot is not yet news — either it clears (and the pane
        # reports normally) or it hits BOOT_STALL_CEILING_SEC, where #276 fails
        # the task explicitly. Both endings reach Lead on their own, so this
        # rides along with whichever one happens instead of pre-announcing it.
        if self._record_pane_health(
            project_ns,
            role_name,
            "boot-stall",
            f"boot ช้า {elapsed_sec:.0f}s (ยังโชว์ startup marker)",
            live_body=msg,
        ):
            self._notify_lead(project_ns, msg, kind="delivery-boot-stall")
        _log_event(
            "delivery_boot_stall_warned",
            role=role_name,
            project=project_ns,
            elapsed_sec=round(elapsed_sec, 1),
        )
        # #273: best-effort follow-up — ask the stuck provider's own CLI
        # what's actually wrong (e.g. `codex mcp list`) instead of leaving
        # Lead with only the generic "boot phase" wording above. Async and
        # fully optional: this notice has ALREADY been sent unchanged, so a
        # missing/slow/failed diagnostic changes nothing about it.
        self._run_boot_diagnostic_async(role_name, project, elapsed_sec)

    @staticmethod
    def _boot_diagnostic_notice_text(
        role_name: str, provider: str, argv: tuple[str, ...], exit_code: int, output: str
    ) -> str | None:
        """Pure: build the Lead follow-up notice from a finished diagnostic
        process's result, or None when nothing should be reported.

        A clean exit (0) means the provider's own health-check found
        nothing wrong — not itself news for a STUCK-boot diagnostic, so it
        stays silent rather than adding noise. Split out from
        `_run_boot_diagnostic_async`'s QProcess glue so this decision is
        unit-testable without spawning a real process (mirrors
        `Orchestrator._uncommitted_warning` next to
        `_check_uncommitted_async`)."""
        combined = (output or "").strip()
        if exit_code == 0 or not combined:
            return None
        return (
            f"🔎 [boot-diagnostic] {role_name} · `{provider} {' '.join(argv)}` "
            f"ตอบ (#273):\n{combined[:500]}"
        )

    def _run_boot_diagnostic_async(
        self, role_name: str, project: str | None, elapsed_sec: float
    ) -> None:
        """#273: probe the boot-stalled role's EFFECTIVE provider with its
        own ``ProviderSpec.boot_diagnostic_argv`` health-check command (e.g.
        ``codex mcp list``) and, only if it reports a real error, send Lead a
        follow-up notice with that error verbatim instead of leaving the
        generic `_warn_lead_delivery_boot_stall` wording as the only signal.

        Real incident (#273): the actual codex failure —
        ``Error: failed to load bootstrap configuration / Caused by: invalid
        transport in ...`` — was fully diagnosable via `codex mcp list` in
        under a second, but cockpit had no way to surface it, costing ~40
        minutes of manual config-file guessing.

        Runs via QProcess (mirrors `Orchestrator._check_uncommitted_async`)
        — NEVER blocks the Qt main thread. No-op, silently, whenever:
        the effective provider has no confirmed diagnostic command
        (``boot_diagnostic_argv`` is None — most providers today), its
        binary can't be found, the process errors/times out, OR it exits
        clean (a clean run means the provider's config is fine — this is a
        stuck-boot diagnostic, not a routine health poll, so a clean answer
        is not itself news). Every one of those is a no-op by design: this
        method may add a follow-up notice, never replace or delay the one
        `_warn_lead_delivery_boot_stall` already sent (#254 must not
        regress on providers without a confirmed diagnostic — the vast
        majority)."""
        from .provider_config import effective_provider_for
        from .provider_spec import PROVIDER_REGISTRY

        project_ns = self._resolve_project(project)
        provider = effective_provider_for(role_name, project=project_ns)
        spec = PROVIDER_REGISTRY.get(provider)
        argv = spec.boot_diagnostic_argv if spec is not None else None
        if not argv or spec.custom_discovery_fn is None:
            return
        try:
            binary = spec.custom_discovery_fn()
        except Exception:
            binary = None
        if not binary:
            return

        proc = QProcess(self)
        timeout = QTimer(self)
        timeout.setSingleShot(True)
        timeout.setInterval(8_000)
        state = {"done": False}

        def _settle(notice_text: str | None) -> None:
            if state["done"]:
                return
            state["done"] = True
            timeout.stop()
            timeout.deleteLater()
            try:
                proc.kill()
            except Exception:
                pass
            proc.deleteLater()
            if not notice_text:
                return
            # #280: this is the detail behind the boot-stall observation, and
            # that observation now waits for the pane's report — arriving on
            # its own would be a diagnostic with nothing to attach itself to.
            # Rides along with the same report instead. First line only: the
            # full provider output stays in events.log below.
            first_line = notice_text.strip().splitlines()[0]
            if self._record_pane_health(
                project_ns, role_name, "boot-diagnostic", first_line, live_body=notice_text
            ):
                self._notify_lead(
                    project_ns, notice_text, from_role=role_name, kind="boot-diagnostic"
                )
            _log_event(
                "boot_diagnostic_reported",
                role=role_name,
                project=project_ns,
                provider=provider,
                elapsed_sec=round(elapsed_sec, 1),
            )

        def _on_finished(_code: int, _status: object) -> None:
            try:
                out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
                err = bytes(proc.readAllStandardError()).decode("utf-8", "replace")
            except Exception:
                out, err = "", ""
            notice_text = self._boot_diagnostic_notice_text(
                role_name, provider, argv, proc.exitCode(), err or out
            )
            _settle(notice_text)

        proc.finished.connect(_on_finished)
        proc.errorOccurred.connect(lambda _e: _settle(None))
        timeout.timeout.connect(lambda: _settle(None))
        timeout.start()
        proc.start(binary, list(argv))

    def _warn_lead_auth_failure(
        self, role_name: str, project: str | None, provider: str, reason: str
    ) -> None:
        """Tell the Lead, once, the first delivery poll that finds the
        pane's provider CLI showing an auth-failure marker (#248/#247 round
        2) — fired immediately on detection, like
        `_warn_lead_delivery_blocked_prompt` above, instead of riding out
        the ordinary busy/stall path which could otherwise take up to
        BUSY_WAIT_CEILING_SEC (1800s default) to say anything concrete.
        Names the provider and how to log back in
        (`ProviderSpec.post_install_note`, the same login hint doctor/
        install flows already surface) so the Lead doesn't have to go
        spelunking in the pane to figure out which CLI is broken. Callers
        gate on their own one-shot flag (`auth_failure_warned` in
        `_send_when_ready`'s `_check` closure). No-op when warning the Lead
        about itself."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        from .provider_spec import PROVIDER_REGISTRY

        spec = PROVIDER_REGISTRY.get(provider)
        login_hint = (spec.post_install_note if spec is not None else "") or (
            f"log back into the {provider} CLI"
        )
        display = (spec.display_name if spec is not None else "") or provider.capitalize()
        msg = (
            f'🔒 [auth-failure] {role_name} pane ({display}) ติด auth error: "{reason}" — '
            f"{login_hint} แล้วสั่งงานใหม่อีกครั้ง (#248/#247)"
        )
        self._notify_lead(project_ns, msg, kind="auth-failure")
        _log_event(
            "auth_failure_warned",
            role=role_name,
            project=project_ns,
            provider=provider,
            reason=reason,
        )

    def _warn_lead_auth_failure_degrade(
        self, role_name: str, project: str | None, provider: str, reason: str
    ) -> None:
        """#630: one auth/degrade notice, after replacement task acceptance."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        from .provider_spec import PROVIDER_REGISTRY

        spec = PROVIDER_REGISTRY.get(provider)
        display = (spec.display_name if spec is not None else "") or provider.capitalize()
        ps = self._ps(_exit_key(project_ns, role_name))
        target = ps.provider_override or "claude"
        msg = (
            f"🔀 [auth-failure-degrade] {role_name} login ไม่ผ่าน → ย้ายไป {target} แล้ว "
            f'งานส่งต่อให้แล้ว ({display}: "{reason}"); '
            f"ถ้าต้องการใช้ {display} ต่อ ให้ login แล้วสั่งงานใหม่อีกครั้ง"
        )
        self._notify_lead(project_ns, msg, kind="auth-failure-degrade")
        _log_event(
            "auth_failure_degrade_warned",
            role=role_name,
            project=project_ns,
            provider=provider,
            reason=reason,
        )

    def _warn_lead_account_pending(
        self, role_name: str, project: str | None, provider: str, reason: str
    ) -> None:
        """Lead notice for an account-pending recovery (#346), fired right
        before `_recover_account_pending_pane` closes+respawns the pane —
        one combined message (what's wrong + what cockpit did about it),
        unlike the two-part auth-failure notices above, since there is only
        one thing to say: this is not a login problem, cockpit already
        retried the only two things that can help.

        Deliberately does NOT reuse `_warn_lead_auth_failure`'s wording
        ("log back in") — that advice is actively wrong here; the gate is on
        the provider's own backend (e.g. Google account eligibility for
        gemini/agy), not this CLI's credentials. Tells Lead concretely what
        happened and what to do: wait and retry, or use a different
        provider for now — cockpit's own degrade-to-claude respawn already
        does the latter automatically.

        Notifies unconditionally (like `_warn_lead_auth_failure`'s first
        notice, NOT like `_warn_lead_auth_failure_degrade`'s pane-health-
        gated second one) — under the default `terminal` pane-health policy
        a gated notice would only surface at pane close, silently defeating
        the whole point of detecting this fast (#346's issue was exactly a
        Lead left with no concrete signal until well after the fact)."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        from .provider_spec import PROVIDER_REGISTRY

        spec = PROVIDER_REGISTRY.get(provider)
        display = (spec.display_name if spec is not None else "") or provider.capitalize()
        msg = (
            f"⏳ [account-pending] {role_name} pane ({display}) ยังไม่ผ่าน account "
            f'verification ฝั่ง provider ("{reason}") — ไม่ใช่ปัญหา login/credentials '
            f"ของ cockpit เอง รอสักครู่แล้ว assign ใหม่ หรือสลับ provider ไปก่อน "
            f"— cockpit degrade เป็น claude substitute แล้ว spawn ใหม่ให้ (#346)"
        )
        self._notify_lead(project_ns, msg, kind="account-pending")
        _log_event(
            "account_pending_warned",
            role=role_name,
            project=project_ns,
            provider=provider,
            reason=reason,
        )

    def _warn_lead_no_content(self, role_name: str, project: str | None, *, degrade: bool) -> None:
        """One-line Lead notice for `_recover_no_content_pane` below — split
        out from the respawn logic so the message can be asserted on
        independently of the close→respawn side effect. No-op when warning
        the Lead about itself or when Lead itself is not reachable."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        ceiling = _orch_attr("NO_CONTENT_WATCHDOG_SEC", 75)
        if degrade:
            msg = (
                f"⚠️ [no-content-degrade] {role_name} pane ไม่มี output เลยแม้ retry แล้ว 1 ครั้ง "
                f"(รอบละ {ceiling}s) — degrade เป็น claude substitute แล้ว spawn ใหม่ (#248/#247)"
            )
        else:
            msg = (
                f"🔁 [no-content-retry] {role_name} pane spawn แล้วไม่มี output เลยเกิน {ceiling}s "
                f"— กำลัง kill pane + retry spawn อีกครั้ง (#248/#247)"
            )
        # #280: this is the cockpit narrating its own automatic recovery. The
        # recovery either works (pane comes back and reports, carrying this
        # line with it) or exhausts its attempts, which has its own terminal
        # notice. Nothing here needs Lead mid-flight.
        if self._record_pane_health(
            project_ns,
            role_name,
            "no-content-degrade" if degrade else "no-content-retry",
            (
                f"pane ไม่มี output เกิน {ceiling}s → degrade เป็น claude แล้ว spawn ใหม่"
                if degrade
                else f"pane ไม่มี output เกิน {ceiling}s → retry spawn"
            ),
            live_body=msg,
        ):
            self._notify_lead(
                project_ns, msg, kind="no-content-degrade" if degrade else "no-content-retry"
            )
        _log_event(
            "no_content_pane_warned",
            role=role_name,
            project=project_ns,
            degrade=degrade,
        )

    def _recover_no_content_pane(
        self,
        role_name: str,
        project: str | None,
        pane: AgentPane,
        task: str,
        *,
        degrade: bool,
    ) -> None:
        """#248/#247 round 2: a pane whose provider CLI never rendered ANY
        content within NO_CONTENT_WATCHDOG_SEC of spawn — the exact "spawn
        succeeded, CLI never printed anything" symptom that made
        `orchestrator._pane_display_state` add the "spawning" label in
        round 1 (first_content_ts() staying None is otherwise
        indistinguishable from a slow-but-healthy cold boot).

        First occurrence (``degrade=False``): close + respawn once. No
        conversation has actually started (zero content ever rendered), so
        none of `_auto_recover_stuck`'s snapshot/--resume machinery is
        needed — a plain fresh spawn is equivalent and far simpler.

        Second occurrence (``degrade=True``): the retry ALSO produced
        nothing, so stop trying this provider for this pane — force the
        next spawn to claude via `PaneState.provider_override`. See
        `_recover_broken_pane` for the shared close+respawn+degrade
        mechanics (also used by `_recover_auth_failed_pane` below, #269)."""
        self._warn_lead_no_content(role_name, self._resolve_project(project), degrade=degrade)
        self._recover_broken_pane(
            role_name, project, pane, task, degrade=degrade, kind="no_content"
        )

    def _recover_auth_failed_pane(
        self,
        role_name: str,
        project: str | None,
        pane: AgentPane,
        task: str,
        *,
        provider: str,
        reason: str,
    ) -> None:
        """#269: a pane whose provider CLI is showing its own auth-failure
        marker (confirmed over `_AUTH_FAILURE_CONFIRM_POLLS` consecutive
        polls by `_check` above) — unlike the no-content watchdog's timeout
        (which can just mean a slow boot), an auth-failure marker is a
        definitive "this provider is unusable right now" signal. Retrying
        the same provider cannot help (a CLI stuck on login stays stuck
        until a human logs it in out-of-band — proven in #269 by Lead
        manually close+reassigning the same role 3 times with identical
        results), so this degrades straight to claude — no non-degraded
        retry step, unlike `_recover_no_content_pane`'s first occurrence.

        Before this, ONLY the no-content watchdog ever reached
        `PaneState.provider_override` — a provider whose CLI renders a
        recognisable auth-failure marker (e.g. gemini's "not signed in")
        never has `first_content_ts()` stay ``None`` (the marker text IS
        content), so the no-content branch's `_no_content` check never
        fires and this path never engaged, leaving that role permanently
        stuck reassigning into the same broken login every time (#269)."""
        if role_name == LEAD.name:
            return
        self._ps(_exit_key(self._resolve_project(project), role_name)).pending_auth_recovery = (
            provider,
            reason,
        )
        from .provider_config import mark_auth_failed

        mark_auth_failed(provider)
        self._recover_broken_pane(role_name, project, pane, task, degrade=True, kind="auth_failure")

    def _recover_account_pending_pane(
        self,
        role_name: str,
        project: str | None,
        pane: AgentPane,
        task: str,
        *,
        provider: str,
        reason: str,
    ) -> None:
        """#346: a pane whose provider CLI is stuck on its OWN account/
        eligibility gate (confirmed over `_AUTH_FAILURE_CONFIRM_POLLS`
        consecutive polls by `_check` above) — e.g. gemini/agy frozen on
        "Verifying your account... Please try again shortly."

        Deliberately a separate method from `_recover_auth_failed_pane`
        above, not a thin wrapper around it: that one's Lead-facing message
        tells the operator to log back in, which is actively wrong advice
        here — there is nothing to log into, the gate is on the provider's
        own backend (Google account eligibility, in the confirmed gemini
        case). Shares the same close+respawn+degrade-to-claude mechanics via
        `_recover_broken_pane` (retrying the same provider cannot help any
        more than it can for a real auth failure — the gate is external to
        this pane), which also happens to be exactly what the issue's own
        suggested remedy asks for: wait a bit and reassign, or switch
        provider — degrading to claude on respawn does the second for free.
        """
        from .provider_config import mark_auth_failed

        mark_auth_failed(provider)
        self._warn_lead_account_pending(role_name, self._resolve_project(project), provider, reason)
        self._recover_broken_pane(
            role_name, project, pane, task, degrade=True, kind="account_pending"
        )

    def _recover_broken_pane(
        self,
        role_name: str,
        project: str | None,
        pane: AgentPane,
        task: str,
        *,
        degrade: bool,
        kind: str,
    ) -> None:
        """Shared close+respawn(+degrade-to-claude) mechanics for
        `_recover_no_content_pane` and `_recover_auth_failed_pane` (#269) —
        see those two for why/when each calls in with ``degrade``.

        ``degrade=True`` forces the next spawn to claude via
        `PaneState.provider_override` (mirrors `model_override`'s existing
        per-pane precedent in spawn_engine.py; consulted ahead of
        `provider_config.effective_provider_for`'s normal config/
        availability resolution), the same "unavailable provider → claude
        substitute" idea the cockpit already applies globally, just
        triggered per-pane here instead of by the disabled-providers/
        binary-missing check that mechanism normally runs on.
        `provider_override` naturally clears the next time this role's
        PaneState is popped (a plain `close()`/`done()`, or the
        `self.close()` a few lines below), so a later fresh `assign()` for
        this role tries the real provider again rather than staying
        degraded forever.

        The caller (`_check`) does NOT keep polling the same closure
        afterward — `close()` tears the AgentPane widget down entirely
        (`paneClosed` → `main_window._remove_teammate_pane`) and a respawn
        builds a brand new one (`_ensure_teammate_pane`), so the `pane`
        object this call was given goes stale the moment `close()` returns.
        Instead this starts a FRESH `_send_when_ready` call once the
        delayed respawn lands (which re-fetches the pane from the registry
        at its own top), the same way `_auto_recover_stuck`'s
        `_do_respawn` re-sends a snapshot task after ITS close→respawn
        cycle. The 2s close-then-respawn pause also mirrors
        `_auto_recover_stuck` — it lets the PTY/WebEngine teardown finish
        before a new session binds to the same role slot."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        key = _exit_key(project_ns, role_name)
        cwd = getattr(pane, "_session_cwd", None)
        # Snapshot before close() pops the whole PaneState — restored into
        # the fresh one _do_respawn creates so the attempt count survives
        # the pop (same snapshot/restore shape _auto_recover_stuck uses for
        # its own counters). Shared across both `kind`s: an auth-failure
        # recovery bumping this is harmless (it only ever makes a LATER
        # no-content check on this same pane degrade sooner, never later).
        _ps_snap = getattr(self, "_pane_state", {}).get(key)
        snap_attempts = _ps_snap.no_content_recover_attempts if _ps_snap is not None else 0
        snap_auth_recovery = (
            getattr(_ps_snap, "pending_auth_recovery", None) if _ps_snap is not None else None
        )
        # #648: `close()` below pops the whole PaneState, including the task
        # bookkeeping — so after a recovery respawn `takkub task show` found
        # nothing and the pane had to ask Lead to resend by hand (one such
        # pane had already written 13 files into its worktree; had Lead not
        # checked, it would have re-assigned the whole batch). Carry the task
        # record across the pop the same way the counters above are.
        snap_task_text = getattr(_ps_snap, "last_assigned_task", None) if _ps_snap else None
        snap_task_file = getattr(_ps_snap, "last_assigned_task_file", None) if _ps_snap else None
        snap_scope = getattr(_ps_snap, "last_assigned_scope", None) if _ps_snap else None
        snap_fanout = int(getattr(_ps_snap, "subagent_fanout", 0) or 0) if _ps_snap else 0
        snap_provider_override = getattr(_ps_snap, "provider_override", None) if _ps_snap else None
        snap_model_override = getattr(_ps_snap, "model_override", None) if _ps_snap else None
        snap_effort_override = getattr(_ps_snap, "effort_override", None) if _ps_snap else None
        # #1083: the same assignment continues on the replacement pane — keep
        # its task id / backlog card / done() gates / worktree.
        snap_provenance = task_provenance(_ps_snap)
        _failed_provider = getattr(getattr(pane, "model", None), "provider_name", None)
        # #422: closed-enum reason + bounded snapshot + recovery_id shared
        # with the `{kind}_pane_respawned` event below (see
        # orchestrator_text.RECOVERY_REASONS).
        if kind == "no_content":
            reason = "no_first_content_retry_failed" if degrade else "no_first_content"
        elif kind == "auth_failure":
            reason = "auth_failed"
        else:
            reason = kind
        recovery_id = uuid.uuid4().hex[:12]
        _now = time.time()
        _snap_uuid = _ps_snap.session_uuid if _ps_snap is not None else None
        try:
            _children = self._live_non_scaffolding_children(
                project_ns, role_name, getattr(pane, "session", None)
            )
        except Exception:
            _children = []
        snapshot = recovery_snapshot(
            getattr(pane, "session", None),
            now=_now,
            last_output_ts=getattr(pane, "_last_output_ts", None),
            last_content_ts=_ps_snap.last_content_change_ts if _ps_snap is not None else None,
            assign_ts=_ps_snap.assign_ts if _ps_snap is not None else None,
            children=_children,
            spinner_phrases=_orch_attr("_spinner_interrupt_phrases", lambda: ())(),
        )
        _log_event(
            f"{kind}_pane_recover",
            role=role_name,
            project=project_ns,
            degrade=degrade,
            prior_attempts=snap_attempts,
            reason=reason,
            recovery_id=recovery_id,
            session_uuid=_snap_uuid,
            snapshot=snapshot,
        )
        self.close(
            role_name,
            project=project_ns,
            suppress_pipeline=True,
            suppress_auto_chain=True,
            keep_queue=True,
        )

        def _do_respawn() -> None:
            ps = self._ps(key)
            ps.no_content_recover_attempts = snap_attempts + 1
            if degrade:
                from .provider_config import pick_recovery_provider

                ps.provider_override = pick_recovery_provider(
                    _failed_provider, auth_failed=kind != "no_content"
                )
            else:
                ps.provider_override = snap_provider_override
            ps.model_override = snap_model_override
            ps.effort_override = snap_effort_override
            ps.pending_auth_recovery = snap_auth_recovery
            # #648: restore the task record so `takkub task show` still
            # answers for this pane even if the re-send below never lands.
            if snap_task_text and not ps.last_assigned_task:
                ps.last_assigned_task = snap_task_text
                ps.last_assigned_task_file = snap_task_file
                ps.last_assigned_scope = snap_scope
                ps.subagent_fanout = snap_fanout
                restore_task_provenance(ps, snap_provenance)
            if degrade and ps.provider_override is None:
                ok, msg = False, "ไม่มี provider พร้อมรับงานเดิม · งานยังค้างอยู่ใน task/backlog เดิม"
            else:
                ok, msg = self.spawn(
                    role_name, cwd=cwd, project=project_ns, _from_auto_respawn=True
                )
            _log_event(
                f"{kind}_pane_respawned",
                role=role_name,
                project=project_ns,
                degrade=degrade,
                ok=ok,
                msg=msg[:160],
                reason=reason,
                recovery_id=recovery_id,
            )
            if ok and task:
                self._send_when_ready(role_name, task, project=project_ns)
            elif ok and not task and snap_task_text:
                # #648: respawn succeeded but this recovery path carries no
                # task text to replay. Say so — with the fact that the work
                # already on disk is untouched — instead of leaving the fresh
                # pane to discover it has nothing and ask Lead itself.
                self._notify_lead(
                    project_ns,
                    f"⚠️ [{role_name}] respawn แล้วแต่ไม่ได้ส่ง task เดิมไปด้วย — "
                    f'ส่งใหม่ด้วย `takkub send --to {role_name} "$(takkub task show '
                    f'--role {role_name})"` หรือ assign ใหม่ · '
                    "งานที่ทำค้างไว้ยังอยู่ใน worktree/ไฟล์เดิม ไม่ได้หาย — อย่าสั่งทำใหม่ทับ",
                    from_role="system",
                    note="respawn_without_task",
                    kind="respawn-task-missing",
                )
                _log_event(
                    "respawn_without_task",
                    role=role_name,
                    project=project_ns,
                    reason=reason,
                    recovery_id=recovery_id,
                )
            elif not ok:
                ps.pending_auth_recovery = None
                detail = msg
                if snap_auth_recovery:
                    provider, auth_reason = snap_auth_recovery
                    detail = f"{provider} login ไม่ผ่าน ({auth_reason}); respawn ไม่สำเร็จ: {msg}"
                self._warn_lead_spawn_failed(role_name, project_ns, detail)

        QTimer.singleShot(2_000, _do_respawn)

    def _warn_lead_delivery_unconfirmed(
        self,
        role_name: str,
        project: str | None,
        wait_ms: int = 45_000,
        *,
        busy_ceiling: bool = False,
    ) -> None:
        """Tell the Lead that an assign hit its hard timeout without the
        target pane ever signalling ready. The task was pasted blind and may
        not have landed (cold re-spawn render differs from boot), so the Lead
        should verify / re-assign instead of trusting the 'task queued' reply
        (issue #26). No-op when warning the Lead about itself.

        ``busy_ceiling=True`` means the pane produced output the whole time
        (never went silent) but still never returned to its ready prompt
        before the #130 busy-wait absolute ceiling — a different symptom from
        the plain empty/stuck case, so it gets distinct wording (a Lead told
        to look for "pane อาจค้าง empty" would misdiagnose a pane that is
        visibly full of output) and a separate log event.

        (#476) Checked separately from both of those: whether the pane is
        STILL sitting on a trust/onboarding modal at the exact moment this
        fires. A live incident showed this generic wording ("pane อาจค้าง
        empty") next to a pane whose real problem was a folder-trust modal
        the blind paste landed on as keystrokes, not a genuinely empty
        composer — a Lead who only reads "อาจค้าง empty" has no reason to go
        check for a dialog waiting on a keypress. Distinct wording + a
        `reason` field on the log event when this is the case."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        wait_label = f"{wait_ms / 1000:g}s"
        pane = self._project_panes(project_ns).get(role_name)
        trust_blocked = False
        if pane is not None and pane.session is not None and pane.session.is_alive:
            try:
                trust_blocked = bool(pane.session.is_at_trust_prompt())
            except Exception:
                trust_blocked = False
        if trust_blocked:
            msg = (
                f"⚠️ [delivery-unconfirmed] {role_name} pane ยังติด trust/onboarding modal อยู่ "
                f"หลังรอ {wait_label} — task ที่ paste แบบ blind เข้าไปน่าจะตกเป็น keystroke บน "
                f"modal ไม่ถึง composer จริง (ไม่ใช่ pane ค้าง empty เฉยๆ) — กดตอบใน pane เอง "
                f"หรือ close แล้ว assign ใหม่ (issue #476)"
            )
        elif busy_ceiling:
            msg = (
                f"⚠️ [delivery-unconfirmed] {role_name} pane มี output ต่อเนื่องมาตลอดแต่ไม่กลับสู่ "
                f"ready prompt เกิน {wait_label} — "
                f"task ถูก paste แบบ blind อาจไม่ติด (pane ค้างแบบ 'มีเสียง' เช่น TUI/spinner วนซ้ำ "
                f"ไม่ใช่ pane ว่างเงียบ). เช็ค pane / re-assign ถ้ายังไม่ลง — "
                f"อย่าถือว่าส่งสำเร็จ (issue #131)"
            )
        else:
            msg = (
                f"⚠️ [delivery-unconfirmed] {role_name} pane ไม่ถึง ready prompt ใน "
                f"{wait_label} — "
                f"task ถูก paste แบบ blind อาจไม่ติด (pane อาจค้าง empty). "
                f"เช็ค pane / re-assign ถ้ายังว่าง — อย่าถือว่าส่งสำเร็จ (issue #26)"
            )
        # #280: "the paste may not have landed" resolves itself one way or the
        # other — either the pane picks the task up and reports, or it stays
        # idle and the idle/no-content watchdogs escalate. Neither ending needs
        # Lead to be interrupted at the moment of the blind paste; both carry
        # this observation with them when they arrive.
        if self._record_pane_health(
            project_ns,
            role_name,
            "delivery-unconfirmed",
            f"task ถูก paste แบบ blind (ไม่ถึง ready ใน {wait_label})",
            live_body=msg,
        ):
            self._notify_lead(project_ns, msg, kind="delivery-unconfirmed")
        _log_event(
            "delivery_unconfirmed_busy_ceiling" if busy_ceiling else "delivery_unconfirmed",
            role=role_name,
            project=project_ns,
            wait_ms=wait_ms,
            **({"reason": "trust-modal"} if trust_blocked else {}),
        )

    def _warn_lead_spawn_failed(self, role_name: str, project: str | None, reason: str) -> None:
        """Tell the Lead that an assign's pane spawn failed. The CLI acks
        'task queued' to the Lead's shell before the async spawn runs, so a
        spawn failure is otherwise invisible and the delegation silently dies
        (#26). No-op when the failed role is the Lead itself."""
        if role_name == LEAD.name:
            return
        # Counted before the live-Lead check: `_redispatch_assign` reads it to
        # know the dispatch already reported its own failure.
        self._spawn_failed_warn_seq = getattr(self, "_spawn_failed_warn_seq", 0) + 1
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        msg = (
            f"⚠️ [spawn-failed] {role_name} pane สร้างไม่สำเร็จ — task ไม่ได้ส่ง ({reason}). "
            f"ลอง assign {role_name} ใหม่อีกครั้ง (ถ้ายิง parallel ลองยิงทีละตัว) — "
            f"อย่าถือว่า 'task queued' = สำเร็จ (issue #26)"
        )
        self._notify_lead(project_ns, msg, kind="spawn-failed")
        _log_event("spawn_failed_warned", role=role_name, project=project_ns)

    def _warn_lead_spawn_stuck(self, role_name: str, project: str | None, age_sec: float) -> None:
        """Tell the Lead that an assign has been sitting in the spawn FIFO
        queue for longer than spawn_engine.SPAWN_QUEUE_STUCK_SEC without ever
        reaching a pane (#140). Until this, a queued assign was silent —
        _warn_lead_spawn_failed only ever fired for an outright spawn
        *failure*, never for one stuck waiting behind another spawn that
        wouldn't finish. Called by spawn_engine._check_spawn_queue_stuck,
        which has already forced the arbiter open and requeued this item, so
        the wording reflects that a retry is already underway. No-op when the
        stuck role is the Lead itself."""
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        msg = (
            f"⚠️ [spawn-stuck] {role_name} assign ค้างใน spawn queue นานเกิน {age_sec:.0f}s "
            f"— arbiter ถูกปล่อยแล้วและกำลัง retry ให้อัตโนมัติ แต่ pane ยังไม่ขึ้น "
            f"ณ ตอนนี้. เช็คด้วย takkub list — ถ้ายังไม่ขึ้นให้ลอง assign {role_name} "
            f"ใหม่อีกครั้ง (issue #139/#140)"
        )
        self._notify_lead(project_ns, msg, kind="spawn-stuck")
        _log_event(
            "spawn_stuck_warned",
            role=role_name,
            project=project_ns,
            age_sec=round(age_sec, 1),
        )

    def _warn_lead_respawn_capped(self, role_name: str, project: str, error_line: str = "") -> None:
        """Bug-3 fix: tell Lead that a teammate hit AUTO_RESPAWN_MAX and gave up.

        Without this notice the Lead never learns the pane is permanently down,
        auto-chain siblings wait forever for a done event that never comes, and
        the operator stares at a deadlocked workflow.  No-op when Lead is absent
        (queuing is not needed — if Lead comes back, respawn is already capped
        and the operator will see the dead pane slot directly).

        #4 fix: shard failed-bookkeeping runs BEFORE the Lead-alive early return
        so the group closes (and fires a handoff via queue) even when Lead is down.
        """
        project_ns = self._resolve_project(project)

        # #4: hoist shard bookkeeping before the Lead-alive gate so the group
        # closes and queues its handoff regardless of whether Lead is running.
        base_role_c, shard_idx_c = _split_shard(role_name)
        if shard_idx_c is not None:
            key_c = f"{project_ns}::{role_name}"
            # Access pane state without importing PaneState (avoid orchestrator cycle).
            # The dict value is a PaneState instance when present; None means not tracked.
            ps_c = getattr(self, "_pane_state", {}).get(key_c)
            if ps_c is not None and ps_c.shard_total > 0:
                group_key_c = f"{project_ns}::{base_role_c}"
                group_c = self._shard_groups.get(group_key_c)
                if group_c and not group_c.closed:
                    group_c.failed.add(role_name)
                    if group_c.settled():
                        group_c.closed = True
                        self._inject_shard_fanout_handoff(project_ns, group_c)
                        self._shard_groups.pop(group_key_c, None)

        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        # Read AUTO_RESPAWN_MAX from orchestrator module via sys.modules to avoid a
        # top-level import cycle (lead_inbox is forbidden from importing orchestrator).
        _orch_m = _sys.modules.get("agent_takkub.orchestrator")
        auto_respawn_max = getattr(_orch_m, "AUTO_RESPAWN_MAX", 2) if _orch_m else 2
        msg = (
            f"⚠️ [respawn-capped] {role_name} ({project_ns}) หยุด auto-respawn แล้ว "
            f"(crash {auto_respawn_max} ครั้งติด) — pane ดับถาวรจนกว่า Lead จะ assign ใหม่ "
            f"ถ้า pane นี้อยู่ใน auto-chain verify hop อาจค้างได้ — ตรวจสอบ takkub list"
        )
        if error_line:
            msg += f"\nerror ล่าสุดบนจอ CLI: {error_line}"
        self._notify_lead(project_ns, msg, kind="respawn-capped")
        _log_event("respawn_capped_warned", role=role_name, project=project_ns)

    def _warn_lead_pane_exited(
        self, role_name: str, project: str | None, exit_code: int | None, error_line: str = ""
    ) -> None:
        """(#397) Tell Lead immediately whenever a pane's provider process
        exits unexpectedly — crash, OOM, user `/exit` — WITHOUT a preceding
        `takkub done`. Called from `spawn_engine._on_session_exit` the
        instant the exit is confirmed unexpected (`pane.state == "exited"`,
        the same marker `decide_exit_state` sets for every provider on
        every platform), regardless of whether auto-respawn goes on to
        recover it.

        Before this, the ONLY proactive notice for an unexpected exit was
        `_warn_lead_respawn_capped` above — fired solely once the respawn
        budget (`AUTO_RESPAWN_MAX`) was fully exhausted. A crash that
        auto-respawned successfully on the first or second attempt, or one
        that orphaned an in-flight delivery (`task_delivery_failed
        reason=pane_closed`, logged inside `close()`), reached Lead through
        no path at all — the operator had to notice the gap by checking
        `takkub list` themselves (issue #397 live evidence: a qa pane went
        silent mid-task with zero `[system]` notice while `takkub wait`
        sat blind). No-op when Lead is absent — same reasoning as
        `_warn_lead_respawn_capped`: if Lead comes back, the pane's
        dead/respawning slot is directly visible in the layout.
        """
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        code_str = str(exit_code) if exit_code is not None else "?"
        # #1092: when the CLI said why it quit, say that instead of guessing.
        cause = (
            f"CLI พิมพ์ error ก่อนออก: {error_line} —"
            if error_line
            else "process ตายกลางงาน (crash/OOM/`/exit`) ไม่ใช่ takkub close ปกติ"
        )
        msg = (
            f"⚠️ [system] pane {role_name} exited (code {code_str}) without done-report — "
            f"{cause} "
            f"เช็คด้วย takkub list — ถ้า auto-respawn อยู่รอรอบถัดไปได้ ไม่ก็ "
            f"assign {role_name} ใหม่ (issue #397)"
        )
        self._notify_lead(project_ns, msg, from_role="system", kind="pane-exited-without-done")
        _log_event(
            "pane_exited_without_done",
            role=role_name,
            project=project_ns,
            exit_code=exit_code,
        )

    # ------------------------------------------------------------------
    # Peer CC durability helpers
    # ------------------------------------------------------------------

    def _pending_cc_path(self, project_ns: str) -> pathlib.Path:
        return (
            _orch_attr("RUNTIME_DIR", _RUNTIME_DIR_DEFAULT) / f"pending-lead-cc-{project_ns}.json"
        )

    def _save_pending_cc(self, project_ns: str) -> None:
        """Persist current queue for project_ns so it survives orchestrator restart."""
        try:
            _orch_attr("ensure_runtime", _ensure_runtime_default)()
            queue = self._pending_lead_cc.get(project_ns, [])
            path = self._pending_cc_path(project_ns)
            if not queue:
                path.unlink(missing_ok=True)
                return
            path.write_text(json.dumps(queue, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _load_pending_cc(self) -> None:
        """Restore queued CC messages from disk on startup."""
        try:
            _orch_attr("ensure_runtime", _ensure_runtime_default)()
            runtime_dir = _orch_attr("RUNTIME_DIR", _RUNTIME_DIR_DEFAULT)
            for p in runtime_dir.glob("pending-lead-cc-*.json"):
                proj = p.stem[len("pending-lead-cc-") :]
                try:
                    items = json.loads(p.read_text(encoding="utf-8"))
                    if items:
                        self._pending_lead_cc[proj] = items
                except Exception:
                    pass
        except Exception:
            pass

    def _pending_done_path(self, project_ns: str) -> pathlib.Path:
        return (
            _orch_attr("RUNTIME_DIR", _RUNTIME_DIR_DEFAULT)
            / f"pending-done-notices-{project_ns}.json"
        )

    def _save_pending_done_notices(self, project_ns: str) -> None:
        """Persist queued done notices so they survive an orchestrator restart
        while the Lead is down (issue #13). Mirrors _save_pending_cc."""
        try:
            _orch_attr("ensure_runtime", _ensure_runtime_default)()
            queue = self._pending_done_notices.get(project_ns, [])
            path = self._pending_done_path(project_ns)
            if not queue:
                path.unlink(missing_ok=True)
                return
            path.write_text(json.dumps(queue, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _load_pending_done_notices(self) -> None:
        """Restore queued done notices from disk on startup. Mirrors
        _load_pending_cc."""
        try:
            _orch_attr("ensure_runtime", _ensure_runtime_default)()
            runtime_dir = _orch_attr("RUNTIME_DIR", _RUNTIME_DIR_DEFAULT)
            for p in runtime_dir.glob("pending-done-notices-*.json"):
                proj = p.stem[len("pending-done-notices-") :]
                try:
                    items = json.loads(p.read_text(encoding="utf-8"))
                    valid = (
                        [
                            item
                            for item in items
                            if isinstance(item, dict) and isinstance(item.get("body"), str)
                        ]
                        if isinstance(items, list)
                        else []
                    )
                    if valid:
                        self._pending_done_notices[proj] = valid
                except Exception:
                    pass
        except Exception:
            pass

    def _flush_pending_lead_cc(self, project_ns: str) -> None:
        """Deliver queued CC messages to Lead if it is currently alive.

        Called after Lead spawns. If Lead is not ready yet, the queue is
        left intact so the next explicit flush attempt (or next send()) can
        try again. A separate QTimer in spawn() retries until Lead is alive.
        """
        pending = self._pending_lead_cc.get(project_ns)
        if not pending:
            return
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return  # Lead still not alive — keep queue, retry later
        if not self._lead_can_accept_injection(project_ns):
            # User has an unsubmitted draft — leave the queue intact for the
            # next retry (spawn's timer or the next live send()) rather than
            # paste the CC over it.
            return
        # Hand every CC to the same ready-prompt-aware serialised queue used by
        # done notices — a tight paste loop must not stack messages into a Lead
        # that went busy after the initial readiness check (finding lead_inbox:693).
        # Track delivered items so a _notify_lead that raises mid-flush preserves
        # ONLY the undelivered tail (durable for the next retry, M4#22) and never
        # re-enqueues an already-handed-off CC (the duplicate-delivery regression).
        items = list(pending)
        delivered = 0
        try:
            for item in items:
                body = item.get("body") if isinstance(item, dict) else None
                if isinstance(body, str):
                    self._notify_lead(
                        project_ns,
                        body,
                        from_role=item.get("from_role", "system"),
                        note="cc_flush",
                        kind="cc-flush",
                    )
                delivered += 1  # a malformed item is dropped, not retried forever
        finally:
            remaining = items[delivered:]
            if remaining:
                self._pending_lead_cc[project_ns] = remaining
            else:
                self._pending_lead_cc.pop(project_ns, None)
            self._save_pending_cc(project_ns)
        if delivered:
            _log_event("send_cc_flushed", project=project_ns, count=delivered)

    # ------------------------------------------------------------------
    # Lead-notify queue: ready-prompt-aware serialised delivery
    # ------------------------------------------------------------------

    def _enqueue_live_lead_notice(
        self,
        project_ns: str,
        body: str,
        *,
        front: bool = False,
        pane_token: str | None = None,
        queued_ts: float | None = None,
        human: bool = False,
        progress_only: bool = False,
    ) -> None:
        """Append one ready-to-deliver body without starting the pump.

        *progress_only* (#1041) tags a digest built only from progress
        updates, so the pump never parks it in a working Lead's native
        turn-end queue.

        *pane_token* (#228) records which pane instance's `done()` call — if
        any — produced *body*, so `_pump_lead_notify` can re-check at actual
        delivery time whether that role slot has since been respawned. None
        for system-authored bodies (combined digests, CC relays, engine
        notices) that carry no single-pane origin claim.

        *queued_ts* (#266): defaults to now — pass the original occurrence
        time through on a requeue so it survives round-trips through the
        durable store instead of resetting on every hop (see `_notify_lead`).
        Previously this queue never carried a timestamp at all (documented
        as "the live queue delivers promptly enough that staleness isn't a
        concern" — #264/#266 proved that wrong: busy-retry + draft-hold +
        durable spill can delay live-queue delivery by minutes).
        """
        if not hasattr(self, "_lead_notify_queue"):
            self._lead_notify_queue = {}
        if not hasattr(self, "_lead_notify_pumping"):
            self._lead_notify_pumping = set()
        queue = self._lead_notify_queue.setdefault(project_ns, collections.deque())
        item = (body, pane_token, queued_ts if queued_ts is not None else time.time())
        if human:
            item = (*item, "human")
            # Human instructions retain their text and FIFO order and precede
            # automatic notices, including old blockers that will be rechecked.
            priority_end = 0
            while priority_end < len(queue) and _human_notice(queue[priority_end]):
                priority_end += 1
            queue.insert(priority_end, item)
        elif front:
            # Keep blocking notices FIFO with each other while placing them
            # ahead of informational/digest bodies already waiting on a busy
            # Lead.
            priority_end = 0
            while priority_end < len(queue) and (
                _human_notice(queue[priority_end])
                or _is_blocking_lead_notice(queue[priority_end][0])
            ):
                priority_end += 1
            queue.insert(priority_end, item)
        else:
            queue.append((*item, "progress") if progress_only else item)

    def _arm_lead_digest(self, project_ns: str, window_ms: int) -> None:
        """Debounce the project's digest using a generation-checked timer.

        ``QTimer.singleShot`` timers cannot be cancelled.  A monotonically
        increasing token makes older callbacks harmless while still restarting
        the full window whenever another notice joins the burst.
        """
        if not hasattr(self, "_digest_timer"):
            self._digest_timer = {}
        generation = int(self._digest_timer.get(project_ns, 0)) + 1
        self._digest_timer[project_ns] = generation
        QTimer.singleShot(
            window_ms,
            lambda p=project_ns, g=generation: self._flush_lead_digest(p, generation=g),
        )

    def _flush_lead_digest(
        self,
        project_ns: str,
        *,
        generation: int | None = None,
        arm_pump: bool = True,
        trailing_body: str | None = None,
    ) -> bool:
        """Move a pending burst into the live queue as one Lead turn.

        ``generation`` is supplied by timer callbacks.  Early flushes (notably
        before an auto-chain handoff) invalidate the outstanding callback and
        preserve the chronological order: digest first, actionable handoff
        second.
        """
        timers = getattr(self, "_digest_timer", {})
        if generation is not None and timers.get(project_ns) != generation:
            return False
        lead = self._project_panes(project_ns).get(LEAD.name)
        hold_since = self.__dict__.setdefault("_digest_hold_since", {})
        held_s = time.time() - hold_since.get(project_ns, time.time())
        # #1041: a burst of nothing but progress updates has no ceiling on a
        # Lead whose CLI would only read it after the turn ends — past the
        # ceiling each one became its own "Queued follow-up inputs" turn,
        # replayed after the done report that had already replaced it. It
        # stays here (latest per role) until the Lead is free or a report that
        # needs action joins the burst.
        waiting = getattr(self, "_lead_digest_queue", {}).get(project_ns) or ()
        keep_progress = bool(
            waiting
            and lead
            and all(_progress_only_notice(_unwrap_notice_item(e)[0]) for e in waiting)
            and _lead_input_waits_for_turn_end(lead)
        )
        if (
            not trailing_body
            and lead
            and lead.session
            and lead.session.is_alive
            and not lead.session.is_at_ready_prompt()
            and (held_s < DIGEST_MAX_HOLD_S or keep_progress)
        ):
            # #992: this re-armed itself every second with no ceiling and no
            # log — a Lead the screen check misread as busy (idle, no turn)
            # held a frontend done for 12 min while `takkub list` said
            # "queued". Past DIGEST_MAX_HOLD_S the burst goes to the live
            # queue, whose pump has its own busy/draft handling.
            hold_since.setdefault(project_ns, time.time())
            flushing = getattr(self, "_digest_flushing", set())
            if not hasattr(self, "_digest_flushing"):
                self._digest_flushing = flushing
            if project_ns in flushing:
                return False
            flushing.add(project_ns)
            try:
                # Keep one burst in cockpit storage instead of filling the
                # provider's busy queue with a new follow-up every debounce window.
                QTimer.singleShot(
                    1000,
                    lambda: self._flush_lead_digest(
                        project_ns, generation=generation, arm_pump=arm_pump
                    ),
                )
            finally:
                flushing.discard(project_ns)
            return False
        # Keep the last generation instead of deleting it. An early flush can
        # leave its uncancellable singleShot callback outstanding; a later
        # burst must receive a strictly newer token so that old callback cannot
        # accidentally flush the new mail.

        if held_s >= DIGEST_MAX_HOLD_S:
            _log_event("lead_inbox_digest_hold_ceiling", project=project_ns, held_s=int(held_s))
        hold_since.pop(project_ns, None)
        pending = getattr(self, "_lead_digest_queue", {}).pop(project_ns, None)
        if not pending:
            return False
        items = []
        progress_by_role = {}
        for entry in pending:
            body, _token, stamp = _unwrap_notice_item(entry)
            body = self._revalidate_system_notice(project_ns, body, queued_ts=stamp)
            if not body:
                continue
            progress = re.match(r"\[([^\]]+) progress\]", body, re.I)
            done_role = _notice_role_tag(body)
            if progress:
                previous = progress_by_role.get(progress.group(1))
                if previous is not None:
                    items[previous] = None
                progress_by_role[progress.group(1)] = len(items)
            elif done_role in progress_by_role:
                items[progress_by_role.pop(done_role)] = None
            items.append(entry)
        items = [entry for entry in items if entry is not None]
        if not items:
            return False
        now_ts = time.time()
        already_read = getattr(self, "_inbox_seen", {}).get(project_ns, ())
        lines = []
        any_new = False
        for entry in items:
            item_body, item_pane_token, item_ts = _unwrap_notice_item(entry)
            item_facts = _unwrap_notice_facts(entry)
            role = _notice_role_tag(item_body)
            if _notice_fingerprint(item_body) in already_read:
                # #241 option A: Lead already pulled this exact report via
                # `takkub inbox`/`takkub wait` before the debounce window
                # closed — collapse instead of re-pasting content Lead has
                # already read.
                age = _format_notice_age(now_ts, item_ts)
                lines.append(f"• [{role or 'system'}] (อ่านแล้วผ่าน takkub inbox{age})")
                continue
            any_new = True
            line = _format_digest_item(item_body, item_ts, now_ts, facts=item_facts)
            if self._provenance_stale(project_ns, role, item_pane_token, queued_ts=item_ts):
                line = f"{_STALE_ORIGIN_BANNER.format(role=role)}\n{line}"
            lines.append(line)
        if not any_new and not trailing_body:
            # #1115: every item was already read through `takkub inbox` /
            # `takkub wait`, so the digest would be nothing but "อ่านแล้ว"
            # lines. Pasting it still costs the Lead a whole turn (a codex
            # Lead answered dozens of these overnight). Clear the unread
            # markers the paste would have cleared and stay silent.
            for entry in items:
                self._mark_done_notices_delivered(project_ns, _unwrap_notice_item(entry)[0])
            _log_event("lead_inbox_digest_skipped_read", project=project_ns, count=len(items))
            return False
        digest = "\n".join(
            [
                f"📬 [Lead Inbox Digest — {len(items)} update{'s' if len(items) != 1 else ''}]",
                *lines,
            ]
        )
        try:
            overdue_reviews = backlog.review_items(project_ns, min_age_s=24 * 60 * 60)
        except Exception:
            _log_event("backlog_digest_review_error", project=project_ns)
            overdue_reviews = []
        # #937: the same overdue list on every digest is noise — repeat it only
        # when the list changes or every 6 h.
        overdue_ids = tuple(sorted(str(item.get("id")) for item in overdue_reviews))
        reminded = self.__dict__.setdefault("_backlog_reminder_last", {})
        last_ids, last_ts = reminded.get(project_ns, ((), 0.0))
        if overdue_ids == last_ids and now_ts - last_ts < 6 * 60 * 60:
            overdue_reviews = []
        elif overdue_reviews:
            reminded[project_ns] = (overdue_ids, now_ts)
        if overdue_reviews:
            reminders = [f"📋 Backlog รอ Lead ยืนยันเกิน 24 ชม.: {len(overdue_reviews)} ใบ"]
            reminders.extend(
                f"- [{item['id']}] {item.get('title', '')} · `takkub backlog done {item['id']}`"
                for item in overdue_reviews[:5]
            )
            digest = f"{digest}\n\n" + "\n".join(reminders)
        if trailing_body:
            # Auto-chain uses this path: the actionable handoff follows the
            # digest in the same payload/turn, so Lead sees the prerequisite
            # done notes first without waiting through a separate digest turn.
            digest = f"{digest}\n\n{trailing_body}"
        oldest_ts = min((_unwrap_notice_item(e)[2] or now_ts) for e in items)
        self._enqueue_live_lead_notice(
            project_ns,
            digest,
            queued_ts=oldest_ts,
            progress_only=not trailing_body
            and all(_progress_only_notice(_unwrap_notice_item(e)[0]) for e in items),
        )
        _log_event("lead_inbox_digest", project=project_ns, count=len(items))
        if arm_pump:
            self._arm_lead_notify_pump(project_ns)
        return True

    def _provenance_stale(
        self,
        project_ns: str,
        role: str | None,
        pane_token: str | None,
        queued_ts: float | None = None,
    ) -> bool:
        """True when a role-attributed notice's origin pane can no longer be
        confirmed live under that role slot AND that mismatch is actually
        informative (#228, recalibrated by #315).

        *role* is None for bodies that carry no per-pane origin claim (system
        notices, CC relays, combined digests) — never stale, there is nothing
        to verify. *pane_token* is None when the caller didn't attach one
        (system-authored bodies, or legacy/test-constructed queue entries) —
        also treated as nothing-to-verify rather than flagged, so this only
        ever fires for a genuine `[role done]`/`[role FAILED]` body whose
        producing `done()` call recorded its own pane token.

        A raw token mismatch alone (the pre-#315 check) fires on ~every
        digest in ordinary steady-state operation: `done()` always captures
        `pane_token` as whatever `_current_pane_identity` returns AT THAT
        EXACT MOMENT (orchestrator.py `done()`), so it can only ever go stale
        via a LATER respawn — and a respawn straight after almost every
        `done()` (the role picks up its next assignment) is the normal case,
        not an anomaly. See docs/audit/2026-08-20-issue-315-provenance-noise.md
        for the traced proof.

        The genuinely informative case (a report that was already phantom —
        #228: content nobody live actually sent) can only arise when the
        CURRENT occupant's own token was minted AT OR BEFORE this report's
        `queued_ts` — i.e. the current pane was already live when this report
        claims to have been queued, yet the report names a DIFFERENT token.
        A live `done()` call can never produce that shape (it always stamps
        whatever is current at call time), so this ordering can only happen
        via a replayed/duplicate/mis-tagged report — worth the warning. A
        respawn that happens strictly AFTER `queued_ts` is ordinary
        sequential hand-off and is not flagged.

        *queued_ts* absent, or no recorded mint time for the current token —
        fails safe to stale=True (the pre-#315, conservative behaviour) since
        there's no timing evidence to prove the mismatch is benign. No live
        pane at all under the role is NOT stale when the report's token is
        one this cockpit minted itself (#421 — the pane simply closed after
        `done()`, which is the normal end of every clean task).
        """
        if role is None or pane_token is None:
            return False
        current = self._current_pane_identity(project_ns, role)
        if current == pane_token:
            return False
        if current is None:
            # #421: no live pane under the role at render time. The ORDINARY
            # cause is the reporting pane having already closed: `done()`
            # auto-closes it ~2s later and the digest debounce fires after
            # that (traced live: done 14:46:54 → close 14:46:56 → digest
            # 14:46:57), so every clean done of a pane that wasn't
            # immediately re-assigned rendered "respawned since queued" —
            # factually false, nobody took the slot over. A token THIS
            # cockpit minted and later revoked is that benign shape; only a
            # token it never minted (replayed/forged report, or a cockpit
            # restart in between) is still unverifiable and keeps the banner.
            return pane_token not in getattr(self, "_pane_token_minted_at", {})
        if queued_ts is None:
            return True
        current_mint_ts = self._current_pane_mint_ts(project_ns, role)
        if current_mint_ts is None:
            return True
        return current_mint_ts <= queued_ts

    def _other_roles_still_active(self, project_ns: str, exclude_role: str) -> bool:
        """(#264) True if some role OTHER than Lead and *exclude_role* (the
        one that just produced the notice currently being enqueued) is
        still in a non-terminal state — i.e. could plausibly still produce
        its own digestible notice soon enough to join the SAME burst.

        Read via `list_status` — the exact same role→state snapshot
        `takkub list` shows — rather than a bespoke check, so this can
        never disagree with what Lead sees when they look. `exclude_role`
        matters because `_notify_lead` runs from inside `done()` BEFORE
        that pane's own `pane.set_state("done", ...)` call lands (the
        notice must exist before the state transition that would otherwise
        make it "terminal"), so the reporting role's own pane still reads
        "working" at this exact moment — excluding it by name is the only
        way to avoid it always counting as its own reason to wait.
        """
        status = self.list_status(project=project_ns)
        for role, state in status.items():
            if role in (LEAD.name, exclude_role):
                continue
            if state not in _DIGEST_TERMINAL_PANE_STATES:
                return True
        return False

    def _wait_is_watching_role(self, project_ns: str, role: str | None) -> bool:
        """(#279) True when a `takkub wait` registration for *project_ns* is
        blocked on *role*'s report right now.

        The digest window (`_INBOX_DIGEST_WINDOW_MS`, 15 s) exists to combine
        a parallel burst into one Lead turn instead of waking Lead once per
        teammate. That trade is pure loss for a role Lead is already blocked
        waiting on: `poll_wait` keeps the wait pending until the report has
        genuinely left this pipeline (`_has_pending_lead_notice`, #163), so
        every second of debounce is a second `takkub wait` sits idle for mail
        that already exists — and Lead being stuck in that wait is itself
        what keeps the pane busy for the pump downstream.

        Shard names are matched on their base role too (`backend#2` satisfies
        a wait watching `backend`), since that's the same identity
        `list_status` presents to `begin_wait`.
        """
        if not role:
            return False
        active = getattr(self, "_active_waits", {}).get(project_ns)
        if not active:
            return False
        watched = set(active.get("roles", ()))
        return role in watched or _split_shard(role)[0] in watched

    def _revalidate_system_notice(
        self, project_ns: str, body: str, *, queued_ts: float | None = None
    ) -> str:
        """(#266) A delivery-health system notice
        ([delivery-unconfirmed]/[spawn-stuck]/[delivery-boot-stall]/
        [spawn-failed]/[delivery-busy-wait]) is enqueued the moment the
        condition is DETECTED, but can then sit in the live/durable queue
        through the busy-retry cap (~30s), a durable spill, and the reaper's
        staleness window (up to another 60s) before it's actually pasted —
        #264's delivery chain. Nothing re-checked whether the condition was
        still true by the time it finally landed. Real evidence: a
        `[delivery-unconfirmed] codex ...` notice arrived at Lead's pane
        AFTER that codex pane had already finished its task and closed.

        Called right before a matching notice is actually written — if the
        target role's pane has since reached a terminal state (closed,
        crashed, or simply never existed to begin with — nothing left to
        confirm or deny), the underlying claim ("still hasn't reached ready
        / still stuck") can no longer be true, so it is not presented as
        Lead's current reality.

        #279: it is collapsed to a single "already resolved" line rather
        than that line ON TOP OF the full original body, which is what the
        first version did. Every one of these notices is several lines of
        remediation prose (`takkub close --role X` then reassign with
        `--provider …`, ledger pointers, issue refs) whose entire value is
        acting on it — once the pane is gone there is nothing left to act
        on, so pasting it in full spends 8-10 lines of Lead's pane on
        instructions Lead must NOT follow. The marker, the role and the
        occurred-at stamp `_occurred_stamp` adds are what remains useful
        (spotting a pattern of stalls for that role); the full text stays in
        events.log for anyone who wants it.

        Bodies that aren't one of these 5 markers (including plain done/CC/
        FAILED notices) pass through completely unchanged — this only ever
        touches the specific claim class that's cheaply re-checkable via
        the pane registry alone.

        `[spawn-failed]` is excluded (#279): the other four all claim "a pane
        exists but hasn't reached its ready prompt", which a terminal/absent
        pane genuinely refutes. spawn-failed claims the pane never came up at
        all — an absent pane CONFIRMS it. Re-checking it the same way told
        Lead a real spawn failure had "resolved itself" purely because the
        pane it was reporting the absence of was, indeed, absent.
        """
        # #1046: a "[role closing] … subprocess(es)" line describes the moment
        # a pane was torn down. One of them reached a brand-new Lead session
        # 30 h later as its first input, and the Lead went looking for a
        # `git.exe` that had been dead for a day.
        if (
            queued_ts is not None
            and _CLOSING_NOTICE_RE.match(body.strip())
            and time.time() - queued_ts > _CLOSING_NOTICE_MAX_AGE_S
        ):
            _log_event("lead_notice_stale_dropped", project=project_ns, kind="pane-closing")
            return ""
        role_match = re.match(r"\[([^\]]+) (?:FAILED|progress)\]", body.strip(), re.I)
        if role_match and queued_ts is not None:
            role = role_match.group(1)
            resolved = getattr(self, "_wait_done_events", {}).get((project_ns, role), {})
            ps = getattr(self, "_pane_state", {}).get(f"{project_ns}::{role}")
            if (
                resolved.get("failed") is False
                and resolved.get("ts", 0) >= queued_ts
                and (ps is None or (getattr(ps, "assign_ts", 0) or 0) <= queued_ts)
            ):
                _log_event("lead_notice_superseded", project=project_ns, role=role, body=body)
                return ""
        if "[send-stuck]" in body:
            target = re.search(r"\[send-stuck\]\s+ข้อความไปยัง\s+(\S+)", body)
            if target and self.list_status(project=project_ns).get(
                target.group(1)
            ) in _DIGEST_TERMINAL_PANE_STATES | {None}:
                _log_event("lead_notice_superseded", project=project_ns, body=body)
                return ""
        # #917: a watchdog "เงียบต่อเนื่อง" notice can wait behind a busy Lead
        # for over an hour; once that pane closed or got a new task, the
        # "it's quiet right now" claim no longer describes anything live.
        watchdog = re.match(r"\[watchdog\]\s+(\S+)\s", body.strip())
        if watchdog:
            w_role = watchdog.group(1)
            ps = getattr(self, "_pane_state", {}).get(f"{project_ns}::{w_role}")
            reassigned = (
                queued_ts is not None
                and ps is not None
                and (getattr(ps, "assign_ts", 0) or 0) > queued_ts
            )
            w_state = self.list_status(project=project_ns).get(w_role)
            if (
                reassigned
                or w_state is None
                or w_state in _DIGEST_TERMINAL_PANE_STATES
                or str(w_state).startswith("closed")
            ):
                _log_event("lead_notice_superseded", project=project_ns, role=w_role, body=body)
                return ""
        # #793: Revalidate backlog review items. If cards are already done, drop notice
        if "backlog" in body and (
            "รอยืนยัน" in body or "backlog-review" in body or "backlog_review" in body
        ):
            try:
                card_ids = re.findall(r"\[([a-zA-Z0-9_#-]+)\]", body)
                if card_ids:
                    real_cards = [
                        cid
                        for cid in card_ids
                        if not cid.endswith(" done")
                        and not cid.startswith("system")
                        and cid not in ("คลี่คลายแล้ว",)
                    ]
                    if real_cards:
                        still_pending = []
                        for cid in real_cards:
                            it = backlog.get_item(project_ns, cid)
                            if it and it.get("status") == "review":
                                still_pending.append(it)
                        if not still_pending:
                            # All cards are already marked done or resolved!
                            return ""
            except Exception:
                pass

        parts = _system_marker_parts(body)
        if parts is None:
            return body
        marker, role = parts
        if marker == "spawn-failed":
            return body
        status = self.list_status(project=project_ns)
        state = status.get(role)
        if state is not None and state not in _DIGEST_TERMINAL_PANE_STATES:
            return body  # role's pane is still around and non-terminal — still live
        return (
            f"✅ [คลี่คลายแล้ว] [{marker}] {role} — pane ปิด/จบไปแล้วก่อนข้อความนี้จะถึง Lead "
            "จึงไม่ต้องทำอะไรต่อ (ย่อจากข้อความเต็ม; รายละเอียดอยู่ใน events.log)"
        )

    def _post_to_qt_thread_if_needed(self, fn) -> bool:
        """#640: True when the caller is NOT on this object's Qt thread and
        *fn* has been re-posted there (the caller should return). False when
        already on the right thread — or when there is no live Qt object to
        ask (test doubles built with `__new__`), so behaviour stays the plain
        synchronous call it always was."""
        signal = getattr(self, "_invokeOnMain", None)
        if signal is None:
            return False
        try:
            from PyQt6.QtCore import QThread

            if QThread.currentThread() is self.thread():
                return False
        except Exception:
            return False
        try:
            signal.emit(fn)
        except Exception:
            return False
        return True

    def _notify_lead(
        self,
        project_ns: str,
        body: str,
        *,
        from_role: str = "system",
        note: str = "notify",
        pane_token: str | None = None,
        digest_facts: DigestFacts | None = None,
        queued_ts: float | None = None,
        kind: str | None = None,
    ) -> None:
        """Queue *body* for delivery to the Lead pane.

        If Lead is alive, clean done and peer-CC notices are debounced into
        one digest (`_INBOX_DIGEST_WINDOW_MS`, 15s by default) — UNLESS
        (#264) no other role in the project is still active, in which case
        the much shorter `_INBOX_DIGEST_ADAPTIVE_SETTLE_MS` window applies
        instead, since there's nothing left to wait for a combine with. See
        `_other_roles_still_active`. (#279) A role a `takkub wait` is
        currently blocked on skips the window altogether — see
        `_wait_is_watching_role`. Blocking failures and sequencing
        handoffs bypass the window entirely. The ready-prompt-aware pump
        then serialises writes so concurrent notices never overwrite each
        other mid-generation.

        If Lead is absent the item falls directly into the durable
        _pending_done_notices (survives a restart, delivered on next Lead spawn).

        *from_role* and *note* are stored only in the durable fallback record so
        callers that care about the audit trail can pass them through; the live
        delivery path only needs *body*. *pane_token* (#228) is the calling
        pane's own auth token, captured by `done()` before any teardown — it
        rides along through every queue so a delivery that happens after the
        role slot was respawned can be flagged instead of silently looking
        like it came from the pane currently running under that name.
        *digest_facts* (#245) rides along ONLY into the digest queue — the
        cockpit-computed fact table `done()` built for this notice, rendered
        by `_format_digest_item` instead of re-parsing `body` as prose. None
        for every notice that isn't a clean `done()` report (FAILED/blocking
        notices never reach the digest queue at all, so it never matters
        there).

        Lazy-initialises queue / pumping-set so partial test fixtures (those that
        use Orchestrator.__new__ and bypass __init__) don't need to pre-populate
        these attributes.

        *queued_ts* (#266): the wall-clock the underlying event actually
        OCCURRED, defaulting to now. A caller re-routing an item that was
        already queued once (durable requeue, e.g. `_flush_pending_done_notices`)
        should pass the ORIGINAL timestamp through here rather than letting
        it default — otherwise every requeue hop resets "when did this
        happen" to "whenever it happened to be re-processed", defeating the
        whole point of stamping it.

        *kind* (#464): a short label for the noise-audit report (`takkub ma`
        "Lead noise" section) to bucket by — e.g. `"worktree-proposal"`,
        `"progress"`. Every call is logged as a `lead_notice` event
        regardless of whether the caller passes one; an omitted *kind*
        falls back to `unknown:<caller file>:<caller line>` (computed from
        the immediate caller's frame) so every un-labelled call site still
        shows up as its own countable bucket pointing at the exact line to
        fix, instead of disappearing into one opaque "unknown" pile.
        """
        # #640: callable from a worker thread. The queues, timers and pane
        # writes below all belong to the Qt thread, so an off-thread caller
        # (e.g. `close()`'s worktree git work, now off the UI thread) is
        # re-posted there with the same arguments instead of racing them.
        if self._post_to_qt_thread_if_needed(
            lambda: self._notify_lead(
                project_ns,
                body,
                from_role=from_role,
                note=note,
                pane_token=pane_token,
                digest_facts=digest_facts,
                queued_ts=queued_ts if queued_ts is not None else time.time(),
                kind=kind or "off-thread-notice",
            )
        ):
            return
        occurred_ts = queued_ts if queued_ts is not None else time.time()
        _log_lead_notice(kind, from_role=from_role, project_ns=project_ns, body=body)
        if kind in STATUS_ONLY_NOTICE_KINDS:
            # Logged above; the pane chips / `takkub status` carry the state.
            try:
                self.statusChanged.emit()
            except Exception:  # bare test double without the Qt signal
                pass
            return
        # #441: done notes / proposals / CCs are the cockpit's own copy of
        # whatever the pane printed — scrub credential values before the
        # text lands in the Lead transcript or the durable inbox file.
        body = self._redact_forwarded_text(body, project_ns, hop="notify_lead", from_role=from_role)
        human = from_role == "user" or kind == "inject-lead-prompt"
        lead = self._project_panes(project_ns).get(LEAD.name)
        if lead and lead.session and lead.session.is_alive:
            window_ms = _inbox_digest_window_ms()
            digestible = _is_digestible_lead_notice(body)
            immediate = _is_immediate_lead_notice(body)
            blocking = _is_blocking_lead_notice(body)

            if human:
                self._enqueue_live_lead_notice(project_ns, body, human=True, queued_ts=occurred_ts)
                self._arm_lead_notify_pump(project_ns)
            elif digestible and not immediate and window_ms > 0:
                if not hasattr(self, "_lead_digest_queue"):
                    self._lead_digest_queue = {}
                self._lead_digest_queue.setdefault(project_ns, collections.deque()).append(
                    (body, pane_token, occurred_ts, digest_facts)
                )
                # #279: Lead is blocked in `takkub wait` on exactly this role
                # — debouncing its report is time the wait spends idle for
                # mail that already exists (and being stuck in that wait is
                # what keeps Lead's pane busy for the pump downstream). Flush
                # the whole pending burst at once, chronological order and
                # single-Lead-turn framing intact.
                if self._wait_is_watching_role(project_ns, _notice_role_tag(body) or from_role):
                    self._flush_lead_digest(project_ns)
                else:
                    # #264: adaptive window — if nothing else could plausibly
                    # still join this burst, don't make Lead pay the full
                    # window's tax waiting for a combine that will never
                    # happen. Re-evaluated on EVERY notice added to the burst
                    # (each one re-arms via _arm_lead_digest), so the LAST
                    # item in a genuine multi-role burst is the one that
                    # switches to the short settle — not the first.
                    if not self._other_roles_still_active(project_ns, from_role):
                        window_ms = min(window_ms, _INBOX_DIGEST_ADAPTIVE_SETTLE_MS)
                    self._arm_lead_digest(project_ns, window_ms)
            elif blocking:
                # Failures are explicitly outside the digest policy. Do not
                # make Lead read an older informational digest turn before the
                # blocking alert; the digest keeps its original timer.
                self._enqueue_live_lead_notice(
                    project_ns, body, front=True, pane_token=pane_token, queued_ts=occurred_ts
                )
                self._arm_lead_notify_pump(project_ns)
            elif "[auto-chain handoff]" in body.lower():
                combined = self._flush_lead_digest(
                    project_ns,
                    arm_pump=False,
                    trailing_body=body,
                )
                if not combined:
                    self._enqueue_live_lead_notice(
                        project_ns, body, pane_token=pane_token, queued_ts=occurred_ts
                    )
                self._arm_lead_notify_pump(project_ns)
            else:
                # A sequencing handoff must not sit behind the debounce window.
                # Flush older done/CC mail first so auto-chain still sees the
                # done notes it explicitly tells Lead to re-read. Other
                # immediate engine notices follow the same chronological rule.
                self._flush_lead_digest(project_ns, arm_pump=False)
                self._enqueue_live_lead_notice(
                    project_ns, body, pane_token=pane_token, queued_ts=occurred_ts
                )
                self._arm_lead_notify_pump(project_ns)

            # Tell the UI Lead has new mail so it can red-dot the Lead pane-tab
            # when the user is on another pane. Best-effort: a partial test
            # fixture built via Orchestrator.__new__ won't have the bound signal.
            try:
                self.leadNotified.emit(project_ns)
            except Exception:
                pass
        else:
            if not hasattr(self, "_pending_done_notices"):
                self._pending_done_notices = {}
            pending = self._pending_done_notices.setdefault(project_ns, [])
            insertion = next(
                (
                    i
                    for i, item in enumerate(pending)
                    if human
                    and isinstance(item.get("queued_ts"), (int, float))
                    and item["queued_ts"] > occurred_ts
                ),
                len(pending),
            )
            pending.insert(
                insertion,
                {
                    "role": from_role,
                    "note": note,
                    "body": body,
                    "pane_token": pane_token,
                    "queued_ts": occurred_ts,
                },
            )
            self._save_pending_done_notices(project_ns)
            _log_event("done_notice_queued", project=project_ns, role=from_role)

        # Legacy mode (window=0) reaches the immediate branch above and retains
        # byte-for-byte single-notice delivery.

    def _arm_lead_notify_pump(self, project_ns: str) -> None:
        """Start a pump for *project_ns* if one is not already running.

        Calls _pump_lead_notify directly (synchronously) for the first attempt so
        tests that do not run a Qt event loop still see the write happen.  Retries
        when Lead is busy are scheduled via QTimer.singleShot.
        """
        pumping: set = getattr(self, "_lead_notify_pumping", set())
        if not hasattr(self, "_lead_notify_pumping"):
            self._lead_notify_pumping = pumping
        if project_ns in pumping:
            return
        pumping.add(project_ns)
        self._pump_lead_notify(project_ns)

    def _reset_lead_notify_backoff(self, project_ns: str) -> None:
        """Clear both busy-backoff counters for *project_ns*.

        `_lead_notify_retry` (retry count → spill cap) and
        `_lead_notify_busy_since` (#279, wall-clock → deliver-anyway
        escalation) measure the same condition on two different clocks and
        must always be cleared together — a stale `_lead_notify_busy_since`
        left behind by one exit path would make the NEXT burst escalate
        instantly on its very first poll, skipping the prefer-idle window
        entirely."""
        getattr(self, "_lead_notify_retry", {}).pop(project_ns, None)
        getattr(self, "_lead_notify_busy_since", {}).pop(project_ns, None)
        hold = self.__dict__.get("_lead_notify_auto_hold_since", {})
        hold.pop(project_ns, None)
        hold.pop(f"{project_ns}::logged", None)

    def _pump_lead_notify(self, project_ns: str) -> None:
        """Deliver one notice to Lead when it is at the ready prompt, then re-arm.

        Serialises concurrent done-notices so they never overwrite each other
        mid-generation.  Falls back to _pending_done_notices when Lead dies
        while items are still in the queue.

        Busy-retry cap: after LEAD_NOTIFY_BUSY_CAP consecutive retries (~30 s) the
        remaining items are spilled to _pending_done_notices so they survive a crash
        and the hot-loop stops.

        #279: the ready-prompt gate is a PREFERENCE, not a precondition —
        after `_LEAD_BUSY_DELIVER_AFTER_S` of a busy-but-alive Lead the item
        is delivered anyway (see that constant for the production evidence),
        so the retry cap and its durable spill now only bite while Lead is
        blocked on an interactive prompt, where a paste would answer the
        modal instead of reaching the composer.
        """
        queue = getattr(self, "_lead_notify_queue", {}).get(project_ns)
        if not queue:
            pumping: set = getattr(self, "_lead_notify_pumping", set())
            pumping.discard(project_ns)
            self._reset_lead_notify_backoff(project_ns)
            return

        # #133: a previous item's self-heal submit-verify chain is still
        # deciding whether ITS write landed. Writing a second item now — even
        # though is_at_ready_prompt() may already read True again — is exactly
        # what raced two independent chains into the same Lead composer
        # (events.log: duplicate `remaining: 3` lead_notify_repaste entries
        # proved two chains, not one bursty one). Wait for on_settled instead
        # of trusting the ready-prompt read alone. Not counted against the
        # busy-retry cap — that budget is for a genuinely wedged Lead, a
        # different condition from "our own last write hasn't resolved yet".
        if project_ns in getattr(self, "_lead_notify_verify_active", set()):
            QTimer.singleShot(400, lambda: self._pump_lead_notify(project_ns))
            return

        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            # Lead died — move remaining items to the durable queue.
            items = list(queue)
            queue.clear()
            pumping = getattr(self, "_lead_notify_pumping", set())
            pumping.discard(project_ns)
            self._reset_lead_notify_backoff(project_ns)
            if not hasattr(self, "_pending_done_notices"):
                self._pending_done_notices = {}
            for b in items:
                b_body, b_pane_token, b_ts = _unwrap_notice_item(b)
                self._pending_done_notices.setdefault(project_ns, []).append(
                    {
                        "role": "user" if _human_notice(b) else "system",
                        "note": "notify",
                        "body": b_body,
                        "pane_token": b_pane_token,
                        "queued_ts": b_ts,
                    }
                )
            if items:
                self._save_pending_done_notices(project_ns)
            return

        # A question picker consumes input as menu keys, not as Lead prose.
        # The busy-delivery fallback below used to paste a notice into that
        # menu after five seconds; the user's later answers then rejected the
        # AskUserQuestion tool instead of reaching the model (#768).
        from .provider_spec import picker_question_on_screen

        provider = getattr(getattr(lead, "model", None), "provider_name", None) or "claude"
        if picker_question_on_screen(lead.session, provider):
            QTimer.singleShot(400, lambda: self._pump_lead_notify(project_ns))
            return

        if not lead.session.is_at_ready_prompt():
            if _progress_only_notice(queue[0]) and _lead_input_waits_for_turn_end(lead):
                # #1041: progress never joins a working Lead's turn-end queue.
                # Let anything that needs action pass it; otherwise wait here.
                later = next(
                    (i for i, it in enumerate(queue) if not _progress_only_notice(it)), None
                )
                if later is None:
                    QTimer.singleShot(1000, lambda: self._pump_lead_notify(project_ns))
                    return
                queue.rotate(-later)
            waiting_body = _unwrap_notice_item(queue[0])[0]
            auto_hold = self.__dict__.setdefault("_lead_notify_auto_hold_since", {})
            auto_held_s = time.time() - auto_hold.setdefault(project_ns, time.time())
            if auto_held_s >= DIGEST_MAX_HOLD_S and not auto_hold.get(f"{project_ns}::logged"):
                # #992: a frontend done waited 12 min here for a Lead that
                # was idle but never read as "ready" — no ceiling, no log.
                auto_hold[f"{project_ns}::logged"] = True
                _log_event(
                    "lead_notify_auto_hold_ceiling", project=project_ns, held_s=int(auto_held_s)
                )
            if (
                not _human_notice(queue[0])
                and _automatic_notice(waiting_body)
                and auto_held_s < DIGEST_MAX_HOLD_S
            ):
                pumping = getattr(self, "_lead_notify_active", set())
                if not hasattr(self, "_lead_notify_active"):
                    self._lead_notify_active = pumping
                if project_ns in pumping:
                    return
                pumping.add(project_ns)
                try:
                    QTimer.singleShot(1000, lambda: self._pump_lead_notify(project_ns))
                finally:
                    pumping.discard(project_ns)
                return
            # Lead is busy — check retry cap before re-scheduling.
            if not hasattr(self, "_lead_notify_retry"):
                self._lead_notify_retry = {}
            count = self._lead_notify_retry.get(project_ns, 0) + 1
            self._lead_notify_retry[project_ns] = count
            # #279: an autonomous Lead is busy nearly all the time, so waiting
            # out the whole retry budget here only to spill and have the reaper
            # force-deliver 60 s later is ~90 s of pure latency for a write
            # that was always going to happen. Prefer idle for
            # _LEAD_BUSY_DELIVER_AFTER_S, then fall through to the ordinary
            # delivery below (the draft gate still runs, and still holds). The
            # one state where a paste would land somewhere other than the
            # composer is an open trust/permission/tty prompt — keep waiting
            # for those, exactly as before.
            busy_since = self.__dict__.setdefault("_lead_notify_busy_since", {}).setdefault(
                project_ns, time.time()
            )
            waited = time.time() - busy_since
            if (
                _human_notice(queue[0]) or waited >= _LEAD_BUSY_DELIVER_AFTER_S
            ) and not _prompt_block_reason(lead.session):
                _log_event(
                    "lead_notify_busy_deliver",
                    project=project_ns,
                    waited_s=round(waited, 1),
                    queued=len(queue),
                )
            elif count > LEAD_NOTIFY_BUSY_CAP:
                # Lead has been wedged too long — spill to durable and stop.
                items = list(queue)
                queue.clear()
                pumping = getattr(self, "_lead_notify_pumping", set())
                pumping.discard(project_ns)
                self._reset_lead_notify_backoff(project_ns)
                if not hasattr(self, "_pending_done_notices"):
                    self._pending_done_notices = {}
                for b in items:
                    b_body, b_pane_token, b_ts = _unwrap_notice_item(b)
                    self._pending_done_notices.setdefault(project_ns, []).append(
                        {
                            "role": "user" if _human_notice(b) else "system",
                            "note": "notify_spill",
                            "body": b_body,
                            "pane_token": b_pane_token,
                            "queued_ts": b_ts,
                        }
                    )
                if items:
                    self._save_pending_done_notices(project_ns)
                _log_event("lead_notify_spill", project=project_ns, count=len(items))
                return
            else:
                # Retry after a short delay without consuming the item.
                QTimer.singleShot(400, lambda: self._pump_lead_notify(project_ns))
                return

        if not self._lead_can_accept_injection(project_ns):
            # Lead is idle but the user has an unsubmitted draft in its input
            # line (issue #3) — holding here instead of pasting over it is
            # the actual fix. Distinct from the busy-retry cap above: this is
            # gated on wall-clock (LeadDraftState.pending_since), not a retry
            # count, since other callers of the same gate poll on different
            # cadences. Past the hold timeout, spill rather than clobber the
            # draft indefinitely — same durable fallback + red-dot mechanism
            # as the busy-cap spill above.
            if self._lead_draft_hold_expired(project_ns):
                items = list(queue)
                queue.clear()
                pumping = getattr(self, "_lead_notify_pumping", set())
                pumping.discard(project_ns)
                self._reset_lead_notify_backoff(project_ns)
                if not hasattr(self, "_pending_done_notices"):
                    self._pending_done_notices = {}
                for b in items:
                    b_body, b_pane_token, b_ts = _unwrap_notice_item(b)
                    self._pending_done_notices.setdefault(project_ns, []).append(
                        {
                            "role": "user" if _human_notice(b) else "system",
                            "note": "notify_draft_spill",
                            "body": b_body,
                            "pane_token": b_pane_token,
                            "queued_ts": b_ts,
                        }
                    )
                if items:
                    self._save_pending_done_notices(project_ns)
                _log_event("lead_notify_draft_spill", project=project_ns, count=len(items))
            else:
                QTimer.singleShot(400, lambda: self._pump_lead_notify(project_ns))
            return

        # Lead is alive and deliverable — deliver one item; reset retry counter.
        # #279: the busy clock deliberately stays armed while items remain — a
        # drain that already waited out the prefer-idle window must not serve
        # that same wait to every other item in the same burst (4 spilled
        # notices would take 4x5 s). It is cleared at the bottom, once the
        # queue is actually empty.
        getattr(self, "_lead_notify_retry", {}).pop(project_ns, None)
        # Deliver-then-ack: peek instead of pop so a write() exception (session
        # torn down between the liveness checks above and this write) never
        # drops the item — see HIGH#1,
        # docs/reviews/2026-07-11-full-system-review-codex.md.
        notice_item = queue[0]
        raw_body, item_pane_token, item_ts = _unwrap_notice_item(notice_item)
        human_input = _human_notice(queue[0])
        # #266: re-check delivery-health system notices right before they
        # actually land — see _revalidate_system_notice's docstring for why
        # (the queue can sit for minutes between enqueue and this point).
        # No-op for every other notice shape (plain done/CC/FAILED bodies).
        if not _human_notice(queue[0]):
            raw_body = self._revalidate_system_notice(project_ns, raw_body, queued_ts=item_ts)
        if not raw_body or not raw_body.strip():
            queue.popleft()
            if queue:
                QTimer.singleShot(50, lambda: self._pump_lead_notify(project_ns))
            else:
                getattr(self, "_lead_notify_pumping", set()).discard(project_ns)
                self._reset_lead_notify_backoff(project_ns)
            return
        item_role = _notice_role_tag(raw_body)
        if self._provenance_stale(project_ns, item_role, item_pane_token, queued_ts=item_ts):
            raw_body = f"{_STALE_ORIGIN_BANNER.format(role=item_role)}\n{raw_body}"
        # #266: stamp every notice with when it actually occurred, not just
        # when it happened to be flushed — this queue previously carried no
        # timestamp at all (see _enqueue_live_lead_notice's docstring).
        raw_body = f"{_occurred_stamp(item_ts)}{raw_body}"
        # #830: if Lead has pending policy context from a user-owned AGENTS.md fallback,
        # prepend it to the first notice reaching Lead so policy is guaranteed delivered.
        ps_lead = self._ps(f"{project_ns}::lead")
        _pending_lead = getattr(ps_lead, "pending_lead_context", None)
        if _pending_lead:
            raw_body = f"[System Cockpit Policy (delivered via fallback)]\n{_pending_lead}\n\n---\n\n{raw_body}"
        body = _sanitize_pane_text(raw_body)
        _notify_sess = lead.session
        notice_expires_at = time.time() + float(
            os.environ.get("TAKKUB_TASK_DELIVERY_TTL_SEC", "30")
        )
        try:
            payload = _paste_payload(
                _message_handoff_pointer(
                    body, project_ns, "lead", threshold=_lead_inline_threshold()
                )
            )
            wrote = _safe_session_write(
                _notify_sess,
                payload,
                priority=WritePriority.TASK,
                kind="notification",
                expires_at=notice_expires_at,
                session_generation=getattr(lead, "_session_generation", None),
            )
            if not wrote:
                raise RuntimeError("PTY writer queue rejected Lead notification")
        except Exception:
            # The write failed — this item and anything queued behind it are
            # still unsent. Spill the whole live queue to the durable store
            # rather than lose it; a torn-down session will not recover
            # mid-pump, so retrying live here would just fail again.
            items = list(queue)
            queue.clear()
            pumping = getattr(self, "_lead_notify_pumping", set())
            pumping.discard(project_ns)
            self._reset_lead_notify_backoff(project_ns)
            if not hasattr(self, "_pending_done_notices"):
                self._pending_done_notices = {}
            for b in items:
                b_body, b_pane_token, b_ts = _unwrap_notice_item(b)
                self._pending_done_notices.setdefault(project_ns, []).append(
                    {
                        "role": "user" if _human_notice(b) else "system",
                        "note": "notify_write_failed",
                        "body": b_body,
                        "pane_token": b_pane_token,
                        "queued_ts": b_ts,
                    }
                )
            self._save_pending_done_notices(project_ns)
            _log_event("lead_notify_write_failed", project=project_ns, count=len(items))
            return
        # Write succeeded — now it is safe to dequeue. Keep the unread marker
        # until the Enter/submit verification settles; a paste still sitting
        # in the composer has not reached Lead as a turn.
        queue.popleft()
        self._note_done_notices_written(project_ns, body)
        # #614: stamp when THIS notice landed in Lead's pane. The
        # proactive-compact watchdog uses it to keep the idle clock across
        # the brief not-ready stretch this injection itself causes (Lead
        # reads + replies to our own notice = not real work) instead of
        # resetting `idle_since` every time and never compacting an
        # otherwise-idle Lead. Overwritten per item so a burst keeps the
        # newest stamp.
        getattr(self, "_lead_notify_inject_since", {})[project_ns] = time.time()
        delay = _enter_delay_ms(payload)
        # #133: mark the chain in flight BEFORE scheduling it so no other
        # writer (a re-entrant pump, _force_deliver_done_notices) can slip a
        # write in first. on_settled is the only place this clears.
        if not hasattr(self, "_lead_notify_verify_active"):
            self._lead_notify_verify_active = set()
        self._lead_notify_verify_active.add(project_ns)

        def _on_verify_settled(_outcome=None, *, p=project_ns) -> None:
            getattr(self, "_lead_notify_verify_active", set()).discard(p)
            # #1041: written-to-PTY, parked in the CLI's turn-end queue and
            # accepted by the submit check are three different states — an
            # empty composer or cockpit `Q 0` proves none of them.
            _log_event(
                "lead_notify_settled",
                project=p,
                receipt="stuck_in_composer"
                if getattr(_outcome, "stuck_in_composer", False)
                else "turn_end_queue"
                if getattr(_outcome, "queue_submit_used", False)
                else "submitted",
            )
            # #721: Lead is normally claude (Enter always submits, so a stuck
            # outcome can't fire) — but if a future busy-queue provider ever
            # becomes Lead, surface the stuck report instead of silently
            # clearing the in-flight marker.
            if _outcome is not None and getattr(_outcome, "stuck_in_composer", False):
                _log_event("lead_notify_stuck_in_composer", project=project_ns)
            elif lead.session is _notify_sess:
                self._mark_done_notices_delivered(p, body)
                if (
                    _pending_lead
                    and self._pane_state.get(f"{p}::lead") is ps_lead
                    and ps_lead.pending_lead_context == _pending_lead
                    and not _notify_sess.is_at_ready_prompt()
                ):
                    ps_lead.pending_lead_context = None
                    _log_event(
                        "lead_policy_delivered",
                        project=p,
                        role="lead",
                        delivery="notice_pump_fallback",
                    )
            if human_input and (lead.session is not _notify_sess or not _notify_sess.is_alive):
                # The CLI died before receipt could be verified. Preserve the
                # original human instruction and priority for its replacement.
                original_body, original_token, original_ts = _unwrap_notice_item(notice_item)
                pending = self.__dict__.setdefault("_pending_done_notices", {}).setdefault(p, [])
                # A later human input may already be durable by the time the
                # old verification callback observes the dead session.
                insertion = next(
                    (
                        i
                        for i, item in enumerate(pending)
                        if isinstance(item.get("queued_ts"), (int, float))
                        and original_ts is not None
                        and item["queued_ts"] > original_ts
                    ),
                    len(pending),
                )
                pending.insert(
                    insertion,
                    {
                        "role": "user",
                        "note": "notify_session_replaced",
                        "body": original_body,
                        "pane_token": original_token,
                        "queued_ts": original_ts,
                    },
                )
                self._save_pending_done_notices(p)

        # Self-healing submit: a done-report whose Enter is swallowed mid-paste-
        # render leaves Lead idle with the report unsubmitted — it "won't run on"
        # (issue #22 residual). Verify the submit landed and resend if not.
        _orch_attr("_delayed_enter_verified", _delayed_enter_verified)(
            lead,
            _notify_sess,
            delay,
            # #1121: every notice carries its payload (never repasted) so the
            # composer is checked before another Enter goes into the Lead pane
            # — 86 resends in one day landed on a Lead that had already queued
            # the notice.
            payload=payload,
            repaste=False,
            content_fragment=body,
            # #1041: a done/FAILED/handoff report is something the Lead acts
            # on — it enters the running turn (codex: Enter steers, Tab would
            # park it until the turn ends). Only a progress-only body, which
            # reaches here when the Lead is idle, keeps the plain submit.
            steer=human_input or not _progress_only_notice(notice_item),
            on_resend=lambda rem: _log_event(
                "lead_notify_enter_resend", project=project_ns, remaining=rem
            ),
            on_repaste=lambda rem: _log_event(
                "lead_notify_repaste", project=project_ns, remaining=rem
            ),
            on_settled=_on_verify_settled,
            expires_at=notice_expires_at,
        )
        self.leadInjected.emit(body)

        if queue:
            # More items waiting — re-arm after this item has had time to submit
            # and Lead has begun processing it (so is_at_ready_prompt drops).
            QTimer.singleShot(delay + 300, lambda: self._pump_lead_notify(project_ns))
        else:
            pumping = getattr(self, "_lead_notify_pumping", set())
            pumping.discard(project_ns)
            # Burst fully drained — the next one starts its own prefer-idle
            # window rather than inheriting this one's expired clock (#279).
            self._reset_lead_notify_backoff(project_ns)

    def _flush_pending_done_notices(self, project_ns: str) -> None:
        """Deliver queued done notices to Lead if it is currently alive.

        Called after Lead spawns. Routes all items through _notify_lead so they
        enter the ready-prompt-aware queue instead of being dumped all at once."""
        pending = self._pending_done_notices.get(project_ns)
        if not pending:
            return
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        if not self._lead_can_accept_injection(project_ns):
            # User has an unsubmitted draft — leave items durable and back off
            # silently. Handing them to _notify_lead here would move them into
            # the live queue only for _pump_lead_notify's own draft-hold gate to
            # spill them straight back to durable (draft-hold-expired is sticky
            # once past DRAFT_HOLD_TIMEOUT_S), and doing that per item produced
            # a duplicate spill log per notice, every reaper tick (#108). Items
            # stay parked here indefinitely — the reaper's staleness clock
            # (_pending_done_since) never force-bypasses a genuine draft-hold
            # (#118: force-flush clobbering an unsubmitted draft mid-keystroke
            # is worse than a late notice); it only escalates the not-ready
            # branch.
            return
        # Deliver-then-ack, one item at a time (HIGH#1,
        # docs/reviews/2026-07-11-full-system-review-codex.md): process a fixed
        # snapshot of the items present when this flush started, removing each
        # from the durable list right before handing it to _notify_lead rather
        # than popping/persisting the whole list empty up front. A crash
        # between any two items then loses nothing — items not yet reached are
        # still on disk. The snapshot (not a live re-check) also bounds this
        # loop to exactly len(items) iterations even though _notify_lead's own
        # synchronous pump may re-spill a failed item back onto this same
        # durable list — without the snapshot that re-spill would be picked
        # back up and reprocessed forever.
        items = list(pending)
        transferred = 0
        for item in items:
            current = self._pending_done_notices.get(project_ns)
            if current:
                current.pop(0)
                if not current:
                    self._pending_done_notices.pop(project_ns, None)
                self._save_pending_done_notices(project_ns)
            try:
                # #266: preserve the ORIGINAL occurrence time through this
                # requeue hop — without it, every durable→live round-trip
                # would reset "when did this happen" to "whenever it got
                # reprocessed", defeating _occurred_stamp's whole purpose.
                self._notify_lead(
                    project_ns,
                    item["body"],
                    from_role=item.get("role", "system"),
                    pane_token=item.get("pane_token"),
                    queued_ts=item.get("queued_ts"),
                    kind="pending-done-flush",
                )
            except Exception:
                self._pending_done_notices.setdefault(project_ns, []).insert(0, item)
                self._save_pending_done_notices(project_ns)
                _log_event("done_notices_flush_failed", project=project_ns, transferred=transferred)
                return
            transferred += 1
        _log_event("done_notices_flushed", project=project_ns, count=transferred)

    def _reap_pending_done_notices(self) -> None:
        """Flush durable done-notices for any project whose Lead is idle.

        Runs on every idle-watchdog tick so notices spilled while Lead was busy
        (durability-cap exceeded) are delivered as soon as Lead returns to the
        ready prompt — without needing a restart.  Skips projects whose Lead is
        absent or still busy to avoid ping-pong (flush → re-spill → flush loop).
        """
        # A done report can be written to disk while its notice disappears
        # from all three outbound queues. Requeue the original notice once
        # after the normal debounce window so the Lead is woken again (#755).
        now = time.time()
        for key, marked_at in list(getattr(self, "_done_unread", {}).items()):
            if now - marked_at < 120 or key in getattr(self, "_done_recovered", set()):
                continue
            project_ns, role = key
            if self._has_pending_lead_notice(project_ns, role):
                continue
            if self.__dict__.get("_done_written", {}).get(key, 0.0) >= marked_at:
                continue  # #937: already on Lead's screen, not lost
            saved = getattr(self, "_done_unread_notice", {}).get(key)
            if not saved:
                continue
            body, pane_token = saved
            if not hasattr(self, "_done_recovered"):
                self._done_recovered = set()
            self._done_recovered.add(key)
            if not hasattr(self, "_pending_done_notices"):
                self._pending_done_notices = {}
            self._pending_done_notices.setdefault(project_ns, []).append(
                {
                    "role": role,
                    "note": "done_recovered",
                    "body": body,
                    "pane_token": pane_token,
                    "queued_ts": marked_at,
                }
            )
            self._save_pending_done_notices(project_ns)
            _log_event("done_notice_recovered", project=project_ns, role=role)

        pending = getattr(self, "_pending_done_notices", None)
        if not pending:
            return
        if not hasattr(self, "_pending_done_since"):
            self._pending_done_since = {}
        for project_ns in list(pending.keys()):
            lead = self._project_panes(project_ns).get(LEAD.name)
            if not (lead and lead.session and lead.session.is_alive):
                # Lead absent — leave items durable for the next spawn; reset the
                # staleness clock so it only counts time the Lead was actually up.
                self._pending_done_since.pop(project_ns, None)
                continue
            if not lead.session.is_at_ready_prompt():
                # Not-ready is a transient, non-user-caused condition (Lead
                # mid-turn, or an is_at_ready_prompt() false-negative from a
                # blocker marker in its own visible conversation — #20) that
                # silently stranded notices forever (#70: a second active
                # project's Lead never reaped). Escalate: after
                # _DONE_NOTICE_STALE_S of an alive-but-never-ready Lead, force
                # delivery regardless of the gate so the chain can never stall
                # indefinitely.
                since = self._pending_done_since.setdefault(project_ns, now)
                if now - since >= _DONE_NOTICE_STALE_S and not _prompt_block_reason(lead.session):
                    # #279: never force a paste while Lead sits on a
                    # trust/permission/tty prompt — those bytes answer the
                    # modal instead of landing in the composer, which loses
                    # the notice AND makes a choice on the user's behalf. The
                    # staleness clock keeps running, so delivery resumes on
                    # the first tick after the prompt clears.
                    _log_event(
                        "done_notice_force_flush",
                        project=project_ns,
                        stalled_s=round(now - since),
                        count=len(pending.get(project_ns, [])),
                    )
                    self._pending_done_since.pop(project_ns, None)
                    self._force_deliver_done_notices(project_ns)
            elif self._lead_can_accept_injection(project_ns):
                self._pending_done_since.pop(project_ns, None)
                self._flush_pending_done_notices(project_ns)
            else:
                # Ready but a draft is genuinely sitting unsubmitted in the
                # input line (#108/#118: user typing, not a stuck engine
                # state). Unlike not-ready, this is user-caused and must NEVER
                # be force-bypassed — clobbering a live draft mid-keystroke is
                # worse than a late notice. Park indefinitely in the durable
                # queue until the draft clears on its own, then the
                # ready+can-accept branch above flushes it normally. Reset
                # the staleness clock so a prior not-ready streak can't leak
                # into a force-flush once the state flips to draft-blocked.
                #
                # #163: this branch has genuinely no delivery ceiling by
                # design (see above) — a real draft-hold can keep a done
                # report parked here for as long as the draft sits unsent, no
                # matter how long. That's an intentional tradeoff, not a gap
                # this fix reopens: `_force_deliver_done_notices` pastes
                # blind into the composer, so using it here would reintroduce
                # exactly the clobbering #118 fixed, just on a longer fuse.
                # Instead, `list_status`/`list_status_detailed`
                # (`_has_pending_lead_notice`, orchestrator.py) surface the
                # role as pending via `takkub list`/`status` — a read-only
                # channel that stays safe to consult regardless of composer
                # state, so Lead (or whoever is watching it) is never left
                # with zero signal a report is stuck, even while this branch
                # itself keeps waiting for the draft to clear.
                self._pending_done_since.pop(project_ns, None)

    def _force_deliver_done_notices(self, project_ns: str) -> None:
        """Last-resort delivery for spilled done-notices when the Lead reads as
        perpetually not-ready (is_at_ready_prompt() false-negative). Bypasses the
        ready gate that _flush/_pump honour, pasting the spilled notices as a
        single combined message (one paste + one verified submit, so no
        clobbering) into the live Lead. Used only by the reaper's staleness
        escalation — see _DONE_NOTICE_STALE_S (#70)."""
        pending = getattr(self, "_pending_done_notices", {}).get(project_ns)
        if not pending:
            return
        # #133: never write into Lead's composer while _pump_lead_notify's own
        # chain is still verifying an earlier write — same guard, same shared
        # set, so the two writers can't race each other either.
        if project_ns in getattr(self, "_lead_notify_verify_active", set()):
            return
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        if not lead.session.is_at_ready_prompt() and all(
            _automatic_notice(item.get("body", "")) for item in pending
        ):
            return
        # Deliver-then-ack (HIGH#1,
        # docs/reviews/2026-07-11-full-system-review-codex.md): only pop/persist
        # empty once the write is known to have succeeded, so a torn-down
        # session mid-write leaves the items durable for the next attempt
        # instead of vanishing.
        valid = [
            item for item in pending if isinstance(item, dict) and isinstance(item.get("body"), str)
        ]
        if not valid:
            self._pending_done_notices.pop(project_ns, None)
            self._save_pending_done_notices(project_ns)
            return

        def _flagged(item: dict) -> str:
            # #266: same re-validate + occurred-at stamping _pump_lead_notify
            # applies to its own live-queue delivery — this force-deliver
            # path exists specifically for items that have been stuck
            # durable through _DONE_NOTICE_STALE_S (60s) of a not-ready
            # Lead, so it's at LEAST as likely to be carrying stale claims.
            item_body = self._revalidate_system_notice(
                project_ns, item.get("body", ""), queued_ts=item.get("queued_ts")
            )
            if not item_body or not item_body.strip():
                return ""
            role = _notice_role_tag(item_body)
            if self._provenance_stale(
                project_ns, role, item.get("pane_token"), queued_ts=item.get("queued_ts")
            ):
                item_body = f"{_STALE_ORIGIN_BANNER.format(role=role)}\n{item_body}"
            item_body = f"{_occurred_stamp(item.get('queued_ts'))}{item_body}"
            return _sanitize_pane_text(item_body)

        flagged_items = [_flagged(item) for item in valid]
        active_items = [f for f in flagged_items if f.strip()]
        if not active_items:
            return
        body = "\n\n".join(active_items)
        sess = lead.session
        notice_expires_at = time.time() + float(
            os.environ.get("TAKKUB_TASK_DELIVERY_TTL_SEC", "30")
        )
        try:
            payload = _paste_payload(
                _message_handoff_pointer(
                    body, project_ns, "lead", threshold=_lead_inline_threshold()
                )
            )
            wrote = _safe_session_write(
                sess,
                payload,
                priority=WritePriority.TASK,
                kind="notification",
                expires_at=notice_expires_at,
                session_generation=getattr(lead, "_session_generation", None),
            )
            if not wrote:
                raise RuntimeError("PTY writer queue rejected forced Lead notification")
        except Exception:
            _log_event("done_notice_force_deliver_failed", project=project_ns, count=len(pending))
            return
        self._pending_done_notices.pop(project_ns, None)
        self._save_pending_done_notices(project_ns)
        self._note_done_notices_written(project_ns, body)
        delay = _enter_delay_ms(payload)
        if not hasattr(self, "_lead_notify_verify_active"):
            self._lead_notify_verify_active = set()
        self._lead_notify_verify_active.add(project_ns)

        def _on_verify_settled(_outcome=None, *, p=project_ns) -> None:
            getattr(self, "_lead_notify_verify_active", set()).discard(p)
            # #721: Lead is normally claude (Enter always submits, so a stuck
            # outcome can't fire) — but if a future busy-queue provider ever
            # becomes Lead, surface the stuck report instead of silently
            # clearing the in-flight marker.
            if _outcome is not None and getattr(_outcome, "stuck_in_composer", False):
                _log_event("lead_notify_stuck_in_composer", project=project_ns)
            elif lead.session is sess:
                self._mark_done_notices_delivered(p, body)

        _orch_attr("_delayed_enter_verified", _delayed_enter_verified)(
            lead,
            sess,
            delay,
            payload=None,
            content_fragment=body,
            steer=True,  # #1041: overdue reports enter the running turn
            on_resend=lambda rem: _log_event(
                "done_notice_force_enter_resend", project=project_ns, remaining=rem
            ),
            on_repaste=lambda rem: _log_event(
                "done_notice_force_repaste", project=project_ns, remaining=rem
            ),
            on_settled=_on_verify_settled,
            expires_at=notice_expires_at,
        )
        self.leadInjected.emit(body)
