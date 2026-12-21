"""notify.py — bridges Lead-level orchestrator events into the SSE
broadcaster (§6.5, X-check 2.1 — hooks confirmed against the running
orchestrator, not guessed):

* done events: `orch.agentDone` (orchestrator.py, emitted on every
  `takkub done`).
* report-shared events (#390): `orch.reportShared`, emitted by `Orchestrator.
  push_report` on `takkub report publish --send` — forwarded to the PWA as a
  `report` SSE event so a published file can reach the phone as a native
  attachment instead of a link tapped in an in-app browser.
* live Lead output: dispatches through the current provider's registered
  history scanner. Claude's scanner tails its structured session JSONL —
  `<CLAUDE_CONFIG_DIR>/projects/<encoded-cwd>/<uuid>.jsonl` (the same store
  `chatlog_scanner.py` / `takkub search` read) — instead of scraping raw PTY
  bytes. Providers without a compatible scanner degrade to an empty history
  and working/idle state only; they never fall through to Claude's files.

Why the switch (mobile junk-elimination, proven not guessed): a raw Lead
transcript is TUI-redraw churn (`\\r`=4200, `\\n`=0 in a real capture) — the
spinner, startup splash, resume menu and cursor-redraw shrapnel a regex
filter can reduce but never fully eliminate. Claude Code's own JSONL event
log is the same conversation with none of that: `type=="assistant"` records
carry `message.content[]` blocks, and only `type=="text"` blocks are real
reply prose — no spinner, no box-drawing, no ANSI, ever. Reading that
instead of the pty stream makes the junk-filter obsolete rather than better.

Session resolution: `Orchestrator._pane_state[_exit_key(project_ns, "lead")]`
carries `session_uuid` (stamped at spawn — spawn_engine.py's `--session-id`/
`--resume`). A UUID is unique across the whole `~/.claude` (or profile-
isolated `<DATA_HOME>/claude-config`) store, so the file is found by
`glob("*/{uuid}.jsonl")` under `user_profile.config_dir_for(project_ns) /
"projects"` — the exact `CLAUDE_CONFIG_DIR` that project's panes were
spawned with (`pane_env.inject_user_profile_env`), so a project pinned to a
non-default profile still resolves correctly.

The Qt poller is constructed inside `RemoteControl._start`; agy SQLite
question reads run in bounded daemon workers so a locked provider DB cannot
freeze the UI. Each JSONL poll tick only reads the byte
range appended since the last tick (per-project `offset`), never re-reads
the whole file — a Lead session log can grow into the tens of MB over a
long run.

Multi-project (project picker): every open project's Lead session is tailed
independently, each stamped with its own `project_ns` at emit time — no
shared "current project" pointer a mid-poll switch could mis-stamp.

Cross-project isolation (H-A): `orch.agentDone` fires for *every* project,
not just the active one, so every push is stamped with the event's own
`project_ns` and `SSEBroadcaster.push` drops it for any client whose ticket
was issued for a different project. Live Lead output is stamped the same
way, per-project, for the same reason.
"""

from __future__ import annotations

import concurrent.futures
import json
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer

from .. import codex_helper, gemini_helper
from ..orchestrator_text import _exit_key
from ..user_profile import config_dir_for
from . import config as _remote_config

# Per-message cap for a single Lead reply (live SSE event, history entry, and
# done note). Generous on purpose — the phone should show the WHOLE message
# (long plans/tables/summaries included), not a cut-off fragment. Still bounded
# so one pathological megabyte reply can't blow up the SSE payload / mobile DOM.
_MAX_EVENT_CHARS = 16000
# JSONL tail poll cadence. 200 ms (down from 500) so a completed Lead text
# block reaches the phone ~2.5x sooner, closing the perceived lag vs the
# desktop's live stream. Only a stat + delta-read per open project — cheap.
# Cannot go token-by-token: the JSONL holds whole records, and streaming raw
# PTY bytes (the pre-rewrite source) is exactly the TUI junk we removed.
_POLL_MS = 200
# #234 regression guard: a provider with `requires_session_uuid=False`
# (gemini, codex) has an identity triple whose session_uuid is permanently
# `""` — it can never be evicted/re-proven by `_resync()`'s identity check,
# yet its resolver can still legitimately re-point to a *different* file
# under an unchanged identity (e.g. gemini's uuid-less lookup picks
# `max(glob(...), key=mtime)`, uncached — it silently re-points the instant
# gemini rotates to a new conversation file). Such an identity must keep
# being re-resolved, just not on every 200ms tick — throttled to at most
# once per this many seconds per project. A rotated file is a rare,
# user-driven event (starting a fresh conversation), so a few seconds of
# lag before Mobile notices is imperceptible, while this still bounds the
# #229 stat-storm risk to a ~25x reduction versus per-tick (5s / 200ms).
_UUIDLESS_RESYNC_THROTTLE_S = 5.0
# #640: a project whose Lead transcript has not resolved yet (fresh spawn,
# provider store not flushed, or a provider that never writes one there) used
# to be re-resolved on EVERY 200ms tick — a provider-store glob on the Qt main
# thread five times a second, for as long as the file stayed missing. The
# watchdog caught it as a `pathlib ... _select_from` stall. Retry on this
# cadence instead; a late session is still picked up within a couple of
# seconds, which the phone cannot perceive.
_UNRESOLVED_RETRY_S = 2.0
_DEFAULT_HISTORY_LIMIT = 200
# History reads are one-shot (reconnect/project-switch), not the live poll
# tail, but a long-running Lead session's JSONL can grow into the tens of
# MB — bound how much of it a single request reads instead of loading the
# whole file every time. 8 MB comfortably covers 200 assistant replies plus
# the tool_use/tool_result/thinking records interleaved between them.
_HISTORY_MAX_BYTES = 8 * 1024 * 1024


def _rec_epoch_ts(rec: dict) -> float | None:
    """Epoch-seconds (UTC) for a JSONL record's own `timestamp` field, or
    None when it's missing/unparseable — never fabricated (#517: a history
    entry's displayed time must come from the record itself, not the
    scan/render clock). Claude and Codex both write ISO8601 with a
    trailing 'Z' in this field; `datetime.fromisoformat` needs '+00:00' on
    older 3.10 builds, same fixup `chatlog_scanner.record_timestamp` uses.
    A parsed value with no offset (B-L7, 2026-09-07) is pinned to UTC
    before `.timestamp()` — otherwise Python treats a naive datetime as
    local time and the epoch drifts with the host machine's timezone."""
    ts = rec.get("timestamp")
    if not isinstance(ts, str):
        return None
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


@dataclass
class _Tail:
    """Per-project incremental-read state for one Lead session's JSONL."""

    path: Path
    session_uuid: str
    provider: str = "claude"
    spawn_ts: float = 0.0
    offset: int = 0
    # bytes held back from the previous read because they didn't end in a
    # `\n` yet — Claude Code writes one JSON object per line, and a poll can
    # land mid-write.
    partial: bytes = b""
    # OpenCode's sqlite equivalent of `partial`: part ids already pushed for
    # this session. Its poll cursor deliberately stalls on a part that is
    # still streaming (see `opencode_helper.poll_opencode_delta`), which
    # re-queries settled neighbours — this makes those re-reads idempotent.
    emitted_parts: set[str] = field(default_factory=set)
    # Fingerprint of the structured picker last pushed for SQLite-backed
    # providers. Their pending/closed state can change without a JSONL append.
    ask_fingerprint: str | None = None


# Map a Claude tool name → a coarse activity category the phone can show as
# "กำลัง<…>". Data-min on purpose: only the *kind* of work travels to the
# client — never the tool's arguments (file paths, command strings, query
# text), which would leak workstation detail the remote deliberately hides.
_TOOL_ACTIVITY = {
    "read": "reading",
    "glob": "reading",
    "grep": "reading",
    "edit": "editing",
    "write": "editing",
    "notebookedit": "editing",
    "bash": "running",
    "powershell": "running",
    "webfetch": "web",
    "websearch": "web",
    "task": "delegating",
    "agent": "delegating",
    "workflow": "delegating",
    "skill": "skill",
}


# W2a SHOULD-FIX: notify deliberately drops tool_use payloads (data-min), but
# a real `AskUserQuestion` picker leaves the remote user silently stuck — the
# Lead is waiting on a desktop-only TUI picker the phone can never drive. This
# extracts only the short question text (never the options payload) so the
# PWA can surface "Lead is waiting on a desktop picker" instead of hanging.
_MAX_ASK_QUESTION_CHARS = 200

# B2: per-option picker — unlike `_ask_question_prompt` above (data-min,
# question text only), this forwards the option labels too so the phone can
# render tappable chips instead of forcing the user to type a number blind.
# Only Claude's JSONL `AskUserQuestion` tool_use shape is understood here —
# codex/gemini panes have no equivalent structured event, so a picker on
# those panes still degrades to the plain "blocked on desktop" banner
# (multi-provider #103 gap, flagged not silently swallowed).
_MAX_ASK_OPTIONS = 6
_MAX_OPTION_LABEL_CHARS = 80

# remote AskUserQuestion fix: a defensive cap, not a discovered protocol
# limit — AskUserQuestion can carry more than one question per tool call
# (verified live: the CLI renders one tab per question + a trailing
# "Submit" tab, see docs/audit/2026-08-20-remote-askuserquestion.md).
# Forwarding only `questions[0]` (the pre-fix behavior) silently dropped every question
# after the first — the phone could not even see them, let alone answer.
_MAX_ASK_QUESTIONS = 4


def _ask_question_options(rec: dict) -> dict | None:
    """Return `{"questions": [{"prompt": str, "options": [{"index",
    "label"}], "multiSelect": bool}, ...]}` for every question in `rec`'s
    `AskUserQuestion` tool_use, else None. Mirrors `_ask_question_prompt`'s
    record-shape checks but forwards option labels (B2 tappable picker)
    instead of dropping them. Always a list (a single question is a
    1-element list) so callers never special-case question count."""
    if rec.get("type") != "assistant":
        return None
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return None
    content = msg.get("content")
    if not isinstance(content, list):
        return None
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        if str(block.get("name") or "").lower() != "askuserquestion":
            continue
        inp = block.get("input")
        if not isinstance(inp, dict):
            return None
        questions = inp.get("questions")
        if not isinstance(questions, list) or not questions:
            return None
        out_questions: list[dict] = []
        for q in questions[:_MAX_ASK_QUESTIONS]:
            if not isinstance(q, dict):
                continue
            prompt = str(q.get("question") or "").strip()[:_MAX_ASK_QUESTION_CHARS]
            options: list[dict] = []
            raw_options = q.get("options")
            if isinstance(raw_options, list):
                for idx, opt in enumerate(raw_options[:_MAX_ASK_OPTIONS]):
                    if not isinstance(opt, dict):
                        continue
                    label = str(opt.get("label") or "").strip()[:_MAX_OPTION_LABEL_CHARS]
                    if not label:
                        continue
                    options.append({"index": idx, "label": label})
            out_questions.append(
                {"prompt": prompt, "options": options, "multiSelect": bool(q.get("multiSelect"))}
            )
        if not out_questions:
            return None
        return {"questions": out_questions}
    return None


def _structured_question_options(
    raw_questions: object,
    *,
    multi_keys: tuple[str, ...],
) -> dict | None:
    """Normalize a provider question list to the card's trust-boundary shape.

    Only prompt, option labels, contiguous local indices, and the multi-select
    bit cross the boundary.  Headers, descriptions, tool ids, command args,
    and provider-private metadata stay local.
    """
    if isinstance(raw_questions, str):
        try:
            raw_questions = json.loads(raw_questions)
        except ValueError:
            return None
    if not isinstance(raw_questions, list) or not raw_questions:
        return None
    out: list[dict] = []
    for raw_q in raw_questions[:_MAX_ASK_QUESTIONS]:
        if not isinstance(raw_q, dict):
            continue
        raw_prompt = raw_q.get("question") or raw_q.get("prompt")
        if not isinstance(raw_prompt, str):
            continue
        prompt = raw_prompt.strip()
        if not prompt:
            continue
        options: list[dict] = []
        raw_options = raw_q.get("options")
        if isinstance(raw_options, list):
            for raw_opt in raw_options[:_MAX_ASK_OPTIONS]:
                raw_label = raw_opt.get("label") if isinstance(raw_opt, dict) else raw_opt
                label = raw_label.strip() if isinstance(raw_label, str) else ""
                if label:
                    options.append(
                        {
                            "index": len(options),
                            "label": label[:_MAX_OPTION_LABEL_CHARS],
                        }
                    )
        if not options:
            continue
        multi = any(raw_q.get(key) is True for key in multi_keys)
        out.append(
            {
                "prompt": prompt[:_MAX_ASK_QUESTION_CHARS],
                "options": options,
                "multiSelect": multi,
            }
        )
    return {"questions": out} if out else None


def _opencode_ask_question_options(rec: dict) -> dict | None:
    if rec.get("type") != "tool" or str(rec.get("tool") or "").lower() != "question":
        return None
    state = rec.get("state")
    if not isinstance(state, dict) or state.get("status") not in {"pending", "running"}:
        return None
    inp = state.get("input")
    if not isinstance(inp, dict):
        return None
    return _structured_question_options(
        inp.get("questions"), multi_keys=("multiple", "multiSelect", "multi_select")
    )


def _opencode_ask_closed(rec: dict) -> bool:
    if rec.get("type") != "tool" or str(rec.get("tool") or "").lower() != "question":
        return False
    state = rec.get("state")
    return isinstance(state, dict) and state.get("status") not in {"pending", "running"}


def _agy_ask_question_options(rec: dict) -> dict | None:
    # agy 1.2.9: protobuf steps.status=9 while ask_question is awaiting input.
    if rec.get("type") != "agy_question" or rec.get("status") != 9:
        return None
    inp = rec.get("input")
    if not isinstance(inp, dict):
        return None
    return _structured_question_options(
        inp.get("questions"), multi_keys=("is_multi_select", "multi_select")
    )


def _agy_ask_closed(rec: dict) -> bool:
    return rec.get("type") == "agy_question" and rec.get("status") != 9


def _claude_ask_closed(rec: dict) -> bool:
    """#717: Claude writes every step past a picker as a `type=="user"`
    record — the AskUserQuestion tool_result (answer or Esc rejection), the
    "[Request interrupted…]" marker, or the next typed prompt. None of them
    are written while the picker is still on screen."""
    return rec.get("type") == "user"


def _ask_question_prompt(rec: dict) -> str | None:
    """Return the short question text if `rec` is an assistant record whose
    content includes an `AskUserQuestion` tool_use block, else None. Only the
    first question's `question` field travels — never the `options` list."""
    if rec.get("type") != "assistant":
        return None
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return None
    content = msg.get("content")
    if not isinstance(content, list):
        return None
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        if str(block.get("name") or "").lower() != "askuserquestion":
            continue
        question = ""
        inp = block.get("input")
        if isinstance(inp, dict):
            questions = inp.get("questions")
            if isinstance(questions, list) and questions and isinstance(questions[0], dict):
                question = str(questions[0].get("question") or "").strip()
        return question[:_MAX_ASK_QUESTION_CHARS]
    return None


def _lead_activity(rec: dict) -> str | None:
    """Coarse activity category for a `type=="assistant"` record whose content
    is tool_use/thinking (no reply prose yet), or None if it isn't that. Used
    to give the PWA a readable "กำลัง…" status instead of a bare spinner."""
    if rec.get("type") != "assistant":
        return None
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return None
    content = msg.get("content")
    if not isinstance(content, list):
        return None
    for block in content:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            name = str(block.get("name") or "").lower()
            return _TOOL_ACTIVITY.get(name, "working")
    return None


def _lead_text_blocks(rec: dict) -> list[str]:
    """Return the reply prose in a `type=="assistant"` JSONL record.

    Only `type=="text"` content blocks qualify — `tool_use`, `tool_result`
    and `thinking` blocks are deliberately skipped (per spec: assistant text
    only, everything else is not conversation the Lead "said").
    """
    if rec.get("type") != "assistant":
        return []
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")
    if not isinstance(content, list):
        return []
    out: list[str] = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "text":
            continue
        text = (block.get("text") or "").strip()
        if text:
            out.append(text)
    return out


# Claude Code local-command / caveat wrapper markup — command internals and
# stdout that Claude Code itself injects as a `type=="user"` record, not
# something a human typed (e.g. running `/compact`).
_COMMAND_WRAPPER_PREFIXES = (
    "<command-name>",
    "<command-message>",
    "<command-args>",
    "<local-command-stdout>",
    "<local-command-caveat>",
)


def _lead_user_text(rec: dict) -> str | None:
    """Return the user-typed text in a `type=="user"` JSONL record, or None
    if it carries no human-typed prose. Mirrors `chatlog_scanner._user_text_only`
    — only `text` content blocks (or a bare string `content`) count; a
    `tool_result` block is a "user"-role record generated by a tool, not
    something a human typed, and is deliberately skipped. `isMeta` records
    (image placeholders, resume injection, skill-injected prompts, caveats —
    which can leak absolute workstation paths) and Claude Code's own
    slash-command wrapper markup are also not human-typed prose and are
    skipped."""
    if rec.get("type") != "user":
        return None
    if rec.get("isMeta") or rec.get("isCompactSummary"):
        # #424: Claude Code's post-`/compact` summary is a `type=="user"`
        # record too, but it's a machine-written wall of "This session is
        # being continued…" — never human prose. `_compact_marker` turns it
        # into a short sys pill on the phone instead.
        return None
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return None
    content = msg.get("content")
    if isinstance(content, str):
        text = content.strip()
        if not text or text.startswith(_COMMAND_WRAPPER_PREFIXES):
            return None
        return text
    if not isinstance(content, list):
        return None
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text = (block.get("text") or "").strip()
            if text:
                parts.append(text)
    joined = "\n".join(parts).strip()
    if not joined or joined.startswith(_COMMAND_WRAPPER_PREFIXES):
        return None
    return joined


# `orchestrator.send()`'s header for a remote-originated Lead message
# (`from_role="remote"`) — stripped from history so the PWA doesn't echo its
# own routing prefix back as part of the bubble text.
from ..provider_cli_common import REMOTE_PREFIX as _REMOTE_PREFIX  # noqa: E402
from ..provider_cli_common import live_user_payload as _live_user_payload  # noqa: E402
from ..provider_cli_common import strip_remote_prefix as _strip_remote_prefix  # noqa: E402


def _claude_live_users(rec: dict) -> list[dict]:
    return _live_user_payload(_lead_user_text(rec))


def _resolve_claude_jsonl_path(project_ns: str, session_uuid: str | None) -> Path | None:
    """Resolve Claude's JSONL for the pane's *exact* recorded session — and only
    that. The mobile console is a mirror of the desktop Lead pane, so it must
    show the session that pane is actually on, nothing else: if that file
    doesn't exist yet (a fresh pane the user hasn't resumed), the honest
    answer is "nothing", not a guess.

    An earlier newest-jsonl fallback lived here — it dug up the most-recently-
    modified JSONL in the cwd dir when the exact uuid didn't resolve, meant to
    rescue a blank chat after id drift. But that broke the mirror: on a fresh
    open with no resumed session it surfaced an unrelated *old* session on the
    phone the desktop wasn't showing. Removed on purpose — a genuine
    session-id drift is a bug to fix at its source (keep pane_state.session_uuid
    accurate), never to paper over with a guess here."""
    if not session_uuid:
        return None
    # #915: the `*/<uuid>.jsonl` glob stats every project dir of the store and
    # ran on the Qt main thread each poll (0.9-1.8 s stalls under disk load).
    # A found transcript never moves, so remember it while it still exists. A
    # miss is NOT cached — the file appears on the first turn and the mirror
    # must pick it up on the next poll.
    try:
        base = config_dir_for(project_ns) / "projects"
    except OSError:
        return None
    cache_key = (str(base), session_uuid)
    hit = _jsonl_path_cache.get(cache_key)
    if hit is not None and hit.is_file():
        return hit
    try:
        named = base / f"takkub-project-{project_ns}" / f"{session_uuid}.jsonl"
        legacy = _claude_cwd_dir_jsonl(base, project_ns, session_uuid)
        if named.is_file():
            found: Path | None = named
        elif legacy is not None and legacy.is_file():
            found = legacy
        else:
            # #965: a miss used to re-glob the whole store every poll (a fresh
            # Lead has no transcript until its first turn) — 15 stalls of
            # 0.8-1.7 s in prod's first two minutes. The cheap named-dir
            # check above still runs every poll; the full glob at most once
            # per _JSONL_GLOB_RETRY_S per session.
            now = time.monotonic()
            if now - _jsonl_glob_miss_at.get(cache_key, -1e9) < _JSONL_GLOB_RETRY_S:
                return None
            matches = list(base.glob(f"*/{session_uuid}.jsonl"))
            found = matches[0] if matches else None
            if found is None:
                _jsonl_glob_miss_at[cache_key] = now
    except OSError:
        return None
    if found is not None:
        _jsonl_path_cache[cache_key] = found
        _jsonl_glob_miss_at.pop(cache_key, None)
    return found


_jsonl_path_cache: dict[tuple[str, str], Path] = {}
_jsonl_glob_miss_at: dict[tuple[str, str], float] = {}
_JSONL_GLOB_RETRY_S = 30.0


def _claude_cwd_dir_jsonl(base: Path, project_ns: str, session_uuid: str) -> Path | None:
    """`<base>/<encoded Lead cwd>/<uuid>.jsonl` — Claude's default layout for
    a CLI without CLAUDE_CODE_PROJECT_DIR_NAME. Same encoding as
    `token_meter.encode_path_for_claude` (every non-alphanumeric → '-'),
    inlined because remote/ must not import the token meter."""
    import re

    from .. import config as _config

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return None
    try:
        resolved = str(Path(cwd).resolve())
    except OSError:
        return None
    return base / re.sub(r"[^A-Za-z0-9]", "-", resolved) / f"{session_uuid}.jsonl"


# Backward-compatible low-level name for callers/tests that explicitly scan
# Claude's store. Provider-aware code must use `resolve_lead_jsonl` instead.
_resolve_jsonl_path = _resolve_claude_jsonl_path


def _lead_session_uuid(orch, project_ns: str) -> str | None:
    panes_by_project = getattr(orch, "_panes_by_project", None)
    pane_state = getattr(orch, "_pane_state", None)
    if not isinstance(panes_by_project, dict) or not isinstance(pane_state, dict):
        return None
    if "lead" not in panes_by_project.get(project_ns, ()):
        return None
    ps = pane_state.get(_exit_key(project_ns, "lead"))
    if ps is None:
        return None
    _sync_codex_lead_session(orch, project_ns, ps, panes_by_project[project_ns].get("lead"))
    return getattr(ps, "session_uuid", None)


def _sync_codex_lead_session(orch, project_ns: str, ps, pane) -> None:
    """Keep a codex Lead's `session_uuid` on the conversation it is REALLY in.

    The live codex process keeps its rollout open from the moment the
    session exists (verified codex-cli 0.164: fresh after the first turn,
    a resumed one immediately). Whatever switched the conversation — the
    phone's Resume, the desktop picker, `/resume` typed in the TUI — the
    open file is the truth, so the phone always shows what the desktop
    shows. The developer-message marker (#964) covers the moment before
    the process has any rollout open; resumed sessions never record it."""
    if pane_provider_name(orch, project_ns, "lead", pane) != "codex":
        return
    session = getattr(pane, "session", None)
    pid = getattr(session, "pid", None)
    live = _codex_live_session(pid) if isinstance(pid, int) else None
    if live is not None:
        sid, cwd = live
        if sid and sid != getattr(ps, "session_uuid", None):
            ps.session_uuid = sid
            ps.session_uuid_cwd = cwd
            ps.session_provider = "codex"
        return
    model = getattr(pane, "model", None)
    _bind_codex_session_by_marker(ps, project_ns, float(getattr(model, "spawn_ts", 0.0) or 0.0))


# pid -> (checked_at, (session_id, cwd) | None). The open-file scan freezes
# every thread of the process that runs it (#1118), so a worker thread starts
# `rollout_probe.py` as a separate process and the Qt main thread only ever
# reads this cache.
_LIVE_ROLLOUT_INTERVAL_S = 10.0
_ROLLOUT_PROBE_TIMEOUT_S = 20.0
_live_rollout: dict[int, tuple[float, tuple[str, str] | None]] = {}
_live_rollout_inflight: set[int] = set()
_live_rollout_lock = threading.Lock()


def _codex_live_session(pid: int) -> tuple[str, str] | None:
    with _live_rollout_lock:
        entry = _live_rollout.get(pid)
        stale = entry is None or time.monotonic() - entry[0] >= _LIVE_ROLLOUT_INTERVAL_S
        if stale and pid not in _live_rollout_inflight:
            _live_rollout_inflight.add(pid)
            threading.Thread(
                target=_refresh_live_rollout, args=(pid,), name="codex-live-rollout", daemon=True
            ).start()
    return entry[1] if entry is not None else None


def _refresh_live_rollout(pid: int) -> None:
    result: tuple[str, str] | None = None
    try:
        result = _open_codex_rollout(pid)
    finally:
        with _live_rollout_lock:
            _live_rollout[pid] = (time.monotonic(), result)
            _live_rollout_inflight.discard(pid)


def _probe_open_rollouts(pid: int) -> list[str]:
    """Rollout paths the process tree has open, read by `rollout_probe.py` in
    a separate process (#1118). Empty on any failure or timeout."""
    import subprocess
    import sys

    probe = Path(__file__).with_name("rollout_probe.py")
    try:
        done = subprocess.run(
            [sys.executable, str(probe), str(int(pid))],
            capture_output=True,
            timeout=_ROLLOUT_PROBE_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        paths = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except Exception:
        return []
    return [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []


def _open_codex_rollout(pid: int) -> tuple[str, str] | None:
    """`(session_id, cwd)` of the rollout the codex process tree has open."""
    open_rollouts = [Path(p) for p in _probe_open_rollouts(pid)]
    # Mid-switch both conversations can be open: the one written last wins.
    for path in sorted(set(open_rollouts), key=_safe_mtime, reverse=True):
        meta = _codex_session_meta(path)
        sid = str(meta.get("id") or meta.get("session_id") or "").strip()
        if sid:
            return sid, str(meta.get("cwd") or "")
    return None


# #1005: how long one poll tick may wait for its transcript read before
# leaving it to a later tick (the read itself runs on `_tail_io`).
_TAIL_IO_WAIT_S = 0.0  # #1061: poll only — the next 200 ms tick takes the result


def _read_tail_delta(path: Path, offset: int) -> bytes | None:
    """Bytes appended to *path* past *offset* (``b""`` = none, ``None`` =
    unreadable). Runs on the notifier's I/O pool, never the Qt thread."""
    try:
        size = path.stat().st_size
        if size <= offset:
            return b""
        with path.open("rb") as fh:
            fh.seek(offset)
            return fh.read(size - offset)
    except OSError:
        return None


_CODEX_MARKER_SCAN_INTERVAL_S = 3.0
_CODEX_MARKER_SCAN_FILES = 60
_CODEX_MARKER_SCAN_LINES = 40


# #1005: marker -> (session_id, cwd) found by the worker; marker -> running
# scan thread. The scan globs the codex rollout store and resolves
# `lead_cwd()` (`Path.resolve()` stalled the Qt main thread up to 7.3 s), so
# it never runs on the poll tick — the tick only applies a finished result.
_marker_scan_found: dict[str, tuple[str, str]] = {}
_marker_scan_threads: dict[str, threading.Thread] = {}
_marker_scan_lock = threading.Lock()


def _bind_codex_session_by_marker(ps, project_ns: str, spawn_ts: float) -> None:
    """#964: give a codex Lead its real thread id. The pane's developer
    message carries a unique marker (spawn_engine → pane_instructions), so
    the rollout containing it is this pane's session — never a teammate's
    or a `codex exec` that shares the cwd. Binds `ps.session_uuid` once;
    cheap no-op afterwards, throttled while the rollout doesn't exist yet.
    The scan itself runs on a worker thread (#1005)."""
    marker = getattr(ps, "codex_session_marker", "") or ""
    if not marker or getattr(ps, "session_uuid", None):
        return
    with _marker_scan_lock:
        found = _marker_scan_found.pop(marker, None)
        if found is None and marker in _marker_scan_threads:
            return  # a scan is still running
    if found is not None:
        ps.session_uuid, ps.session_uuid_cwd = found
        ps.session_provider = "codex"
        return
    now = time.time()
    if now - float(getattr(ps, "codex_marker_scan_ts", 0.0) or 0.0) < _CODEX_MARKER_SCAN_INTERVAL_S:
        return
    ps.codex_marker_scan_ts = now

    def scan() -> None:
        try:
            result = _scan_codex_marker(project_ns, spawn_ts, marker)
        except Exception:
            result = None
        with _marker_scan_lock:
            if result is not None:
                _marker_scan_found[marker] = result
            _marker_scan_threads.pop(marker, None)

    thread = threading.Thread(target=scan, name="codex-marker-scan", daemon=True)
    with _marker_scan_lock:
        _marker_scan_threads[marker] = thread
    thread.start()


def _scan_codex_marker(project_ns: str, spawn_ts: float, marker: str) -> tuple[str, str] | None:
    """`(session_id, cwd)` of the rollout whose head carries *marker*."""
    from .. import config as _config

    wanted_cwd = _norm_cwd(_config.lead_cwd(project_ns))
    root = _safe_codex_sessions_root(project_ns)
    if not wanted_cwd or not root.is_dir():
        return None
    earliest = max(0.0, spawn_ts - 15.0) if spawn_ts else 0.0
    for n, path in enumerate(_codex_rollout_candidates(root, not_before=spawn_ts)):
        if n >= _CODEX_MARKER_SCAN_FILES:
            return None
        if earliest and _safe_mtime(path) < earliest:
            continue
        meta = _codex_session_meta(path)
        if _norm_cwd(meta.get("cwd")) != wanted_cwd:
            continue
        session_id = str(meta.get("id") or meta.get("session_id") or "").strip()
        if session_id and _file_head_contains(path, marker, _CODEX_MARKER_SCAN_LINES):
            return session_id, str(meta.get("cwd") or "")
    return None


def _file_head_contains(path: Path, needle: str, max_lines: int) -> bool:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= max_lines:
                    return False
                if needle in line:
                    return True
    except OSError:
        return False
    return False


def pane_provider_name(orch, project_ns: str | None, role: str, pane=None) -> str:
    """Return the provider actually backing a pane, with a config fallback.

    A live pane's model records the provider chosen at spawn time. Prefer it
    over re-reading mutable provider config so a settings change cannot
    relabel an already-running pane. Lightweight test/headless panes may not
    expose a model, in which case the effective provider resolver is the
    authoritative fallback.
    """
    if pane is None and project_ns:
        panes_by_project = getattr(orch, "_panes_by_project", None)
        if isinstance(panes_by_project, dict):
            panes = panes_by_project.get(project_ns)
            if isinstance(panes, dict):
                pane = panes.get(role)
    model = getattr(pane, "model", None)
    provider = getattr(model, "provider_name", None)
    if isinstance(provider, str) and provider.strip():
        return provider.strip().lower()
    from ..provider_config import effective_provider_for

    return effective_provider_for(role, project_ns)


def lead_provider_name(orch, project_ns: str | None) -> str:
    return pane_provider_name(orch, project_ns, "lead")


def resolve_lead_jsonl(orch, project_ns: str, provider: str | None = None) -> Path | None:
    """Locate the open Lead pane's provider-owned history source.

    The historical name is retained for callers/tests, but resolution now
    dispatches through `_HistoryScanner` rather than assuming every provider
    writes Claude JSONL. Returns None when the provider has no registered,
    compatible scanner, there is no current session id, or its file has not
    been created yet.
    """
    provider = provider or lead_provider_name(orch, project_ns)
    scanner = history_scanner(provider)
    if scanner is None:
        return None
    session_uuid = _lead_session_uuid(orch, project_ns)
    # Do not bail out if session_uuid is None, as some providers (Gemini)
    # generate their own UUIDs and will resolve to the newest file instead.
    pane = None
    panes_by_project = getattr(orch, "_panes_by_project", None)
    if isinstance(panes_by_project, dict):
        panes = panes_by_project.get(project_ns)
        if isinstance(panes, dict):
            pane = panes.get("lead")
    model = getattr(pane, "model", None)
    spawn_ts = float(getattr(model, "spawn_ts", 0.0) or 0.0)
    return scanner.resolve_session(project_ns, session_uuid, spawn_ts)


# #192 (remote-blank-output): "no transcript resolved" used to reach the PWA
# as an undifferentiated None — the phone showed the same silent blank chat
# whether the provider has no scanner at all (opencode/cursor, #103),
# the Lead pane hasn't stamped a session_uuid yet, or a claude/codex/gemini
# session_uuid drifted from its actual transcript file (manual desktop
# `/resume`). All three are diagnosable in-process right now — this mirrors
# the same three-layer classification `doctor.check_remote_mirror_live` /
# cli_server._remote_mirror_status already prove out for `takkub doctor
# --live`, but computed directly against `orch` (already in-process here,
# like `lead_history_snapshot` — no loopback round trip needed) so it can
# never disagree with what `resolve_lead_jsonl` actually did.
# #348: a resolved file that the scanner parses into zero records is the
# sharpest signal available that the upstream CLI changed its transcript
# schema/layout — a store nothing writes to still stops changing, but it
# never starts non-empty-with-nothing-parseable on its own. Record-level
# fail-silent (skip one malformed line, keep the rest) stays exactly as it
# was; this only classifies the *whole-file* case the individual `except
# ValueError` guards in `codex_helper.py`/`cursor_helper.py`/etc. can never
# see themselves, since each only ever looks at one record at a time.
#
# A bare `size == 0` check is not enough: some providers (Codex) write a
# small bookkeeping preamble (`session_meta`) the moment a pane spawns,
# before the user has typed a single prompt — that record legitimately
# parses to zero messages and must read as "no messages yet", not drift. A
# lone preamble record is a few hundred bytes at most in every scanner this
# repo has today, so a small threshold well above that (and far below what
# even one real exchange accumulates) tells "just spawned" apart from "real
# content came in but nothing parsed" without needing per-provider knowledge
# of what a preamble record looks like.
_TRANSCRIPT_DRIFT_MIN_BYTES = 4096


def _transcript_unreadable(scanner: _HistoryScanner, path: Path, project_ns: str) -> bool:
    if not scanner.exclusive_store:
        # Shared store (OpenCode's one sqlite db): zero rows for THIS
        # session is the normal shape of a brand-new session, not drift.
        return False
    try:
        size = path.stat().st_size
    except OSError:
        return False  # resolve_lead_jsonl already proved the path existed
    if size < _TRANSCRIPT_DRIFT_MIN_BYTES:
        return False
    try:
        messages = scanner.read_messages(path, 1, project_ns)
    except (OSError, ValueError, TypeError):
        return True
    return not messages


def lead_mirror_diagnosis(orch, project_ns: str) -> dict:
    """Classify why the Lead pane currently has nothing to mirror.

    Returns `{"code": ..., "provider": ..., "session_uuid_short"?: ...}`.
    `code` is one of `"provider_unsupported"`, `"no_session_uuid"`,
    `"transcript_missing"`, `"transcript_unreadable"` (#348 — file resolved
    and has content, but the parser extracted zero records: the upstream CLI
    likely changed its schema), or `None` when a transcript resolved with at
    least one parseable record, or resolved empty (legitimately "no messages
    yet", not a fault to explain). `session_uuid_short` (first 8 chars, never
    the full uuid — data-min) is included for `transcript_missing` and
    `transcript_unreadable` when a uuid was recorded.
    """
    provider = lead_provider_name(orch, project_ns)
    scanner = history_scanner(provider)
    if scanner is None:
        return {"code": "provider_unsupported", "provider": provider}
    session_uuid = _lead_session_uuid(orch, project_ns)
    if scanner.requires_session_uuid and not session_uuid:
        return {"code": "no_session_uuid", "provider": provider}
    path = resolve_lead_jsonl(orch, project_ns, provider)
    if path is None:
        out = {"code": "transcript_missing", "provider": provider}
        if session_uuid:
            out["session_uuid_short"] = session_uuid[:8]
        return out
    if _transcript_unreadable(scanner, path, project_ns):
        out = {"code": "transcript_unreadable", "provider": provider}
        if session_uuid:
            out["session_uuid_short"] = session_uuid[:8]
        return out
    return {"code": None, "provider": provider}


_SESSION_LIST_DEFAULT_LIMIT = 10
_SESSION_LIST_MAX_LIMIT = 20
# First-user-line preview is deliberately short (data-min, W3): enough to
# recognize which session to resume, never a conversation excerpt.
_SESSION_PREVIEW_CHARS = 140
# Every cockpit task spec (any provider) starts a teammate pane's first
# user-typed line with this literal prefix (see CLAUDE.md's task-prompt
# template) — Lead sessions never do. Mirrors
# `chatlog_scanner._TEAMMATE_TASK_PREFIX` so the mobile picker filters
# teammate sessions out the same way the desktop one does.
_TEAMMATE_TASK_PREFIX = "[ROLE:"
# When a session goal is set (`Orchestrator._SESSION_GOAL_HEADER`), `assign()`
# prepends this header before `[ROLE:` on the *same* first user line — Lead
# spawns never go through `_apply_session_goal`, so this prefix is also
# assign-only. Mirrors `chatlog_scanner._SESSION_GOAL_TASK_PREFIX`.
_SESSION_GOAL_TASK_PREFIX = "[SESSION GOAL"
_TEAMMATE_TASK_PREFIXES = (_TEAMMATE_TASK_PREFIX, _SESSION_GOAL_TASK_PREFIX)


# Every cockpit spawn that carries a one-shot task opens the session with
# this exact synthetic user line (`spawn_engine._CURRENT_TASK_TRIGGER` — the
# literal is mirrored here rather than imported, like the teammate prefixes
# above, because remote/ must not pull in the spawn engine; a test pins the
# two together). It is machine-written, identical across sessions, and made
# the Mobile resume picker a wall of the same sentence — never a preview.
_SPAWN_TASK_TRIGGER = "Start the current task from the one-shot system-prompt block now."
_GENERATED_FIRST_LINES = (_SPAWN_TASK_TRIGGER,)
# Claude records its own session title (the one its native `/resume` picker
# shows) as repeated `ai-title` records. Reading the file's TAIL finds the
# newest one cheaply — titles are rewritten as the conversation evolves, so
# the last is the current one, and a session long enough to matter always
# has one within this window.
_AI_TITLE_TAIL_BYTES = 64 * 1024


def _claude_ai_title(path: Path) -> str:
    """Claude's own title for this session, or "" when it has none yet."""
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _AI_TITLE_TAIL_BYTES:
                fh.seek(size - _AI_TITLE_TAIL_BYTES)
            raw = fh.read()
    except OSError:
        return ""
    title = ""
    for raw_line in raw.split(b"\n"):
        if b'"ai-title"' not in raw_line:
            continue
        try:
            rec = json.loads(raw_line)
        except ValueError:
            continue  # first line of a mid-record seek window
        if isinstance(rec, dict) and rec.get("type") == "ai-title":
            value = rec.get("aiTitle")
            if isinstance(value, str) and value.strip():
                title = value.strip()
    return title[:_SESSION_PREVIEW_CHARS]


def _first_user_preview(path: Path) -> str:
    """Best-effort label for one session in the Mobile resume picker.

    Claude's own `ai-title` wins when present, so the phone shows the same
    human-readable names as the desktop `/resume` picker ("โหลๆ") instead of
    the cockpit's synthetic opening line repeated down the whole list.
    Falls back to the first human-typed line, skipping generated openers.
    Returns "" on any read/parse failure or if the session has no user turn
    yet — never raises (this feeds a listing endpoint, one bad file must not
    break the whole picker)."""
    title = _claude_ai_title(path)
    if title:
        return title
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                text = _lead_user_text(rec)
                if not text:
                    continue
                text = _strip_remote_prefix(text).strip()
                if _is_generated_opener(text):
                    continue  # keep scanning for a line the human actually typed
                if text:
                    return text[:_SESSION_PREVIEW_CHARS]
    except OSError:
        pass
    return ""


def _is_generated_opener(text: str) -> bool:
    """True for a cockpit-written first user line (never a useful preview)."""
    stripped = (text or "").strip()
    return any(stripped.startswith(opener) for opener in _GENERATED_FIRST_LINES)


def _first_user_line(path: Path) -> str:
    """The raw first human-typed line, used for role classification only.

    Deliberately separate from `_first_user_preview`: the preview may now be
    Claude's `ai-title`, which says nothing about whether the session is a
    teammate's. Filtering on the displayed string instead of this one would
    put every teammate session back into the Lead picker.
    """
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                text = _lead_user_text(rec)
                if text:
                    return _strip_remote_prefix(text).strip()
    except OSError:
        pass
    return ""


def _is_teammate_session_line(first_line: str) -> bool:
    """True when a session's opening line marks it as an assigned task.

    Two shapes: the legacy inline task (`[ROLE:` / `[SESSION GOAL` first
    line) and the one-shot system-prompt spawn, whose only typed line is
    the machine-written `_SPAWN_TASK_TRIGGER` (#424 — without this every
    teammate spawned since the preload path landed leaked into the Lead
    resume picker). Lead spawns never go through `assign()`, so a Lead
    session can't start with either."""
    return first_line.startswith(_TEAMMATE_TASK_PREFIXES) or first_line.startswith(
        _SPAWN_TASK_TRIGGER
    )


# #424: what the phone shows in place of a `/compact` summary record.
_COMPACT_MARKER_TEXT = "🧹 context ถูก compact — สรุปงานก่อนหน้าถูกส่งต่อให้ Lead แล้ว"


def _compact_marker(rec: dict) -> dict | None:
    """A `{"text", "kind": "sys"}` pill for a Claude `isCompactSummary`
    record, else None. Only history readers emit it (the live SSE path
    drops the record — a mid-turn pill would just interrupt the reply)."""
    if rec.get("type") == "user" and rec.get("isCompactSummary"):
        return {"text": _COMPACT_MARKER_TEXT, "kind": "sys", "ts": _rec_epoch_ts(rec)}
    return None


def _list_recent_claude_sessions(
    project_ns: str, limit: int = _SESSION_LIST_DEFAULT_LIMIT
) -> list[dict]:
    """W3 (resume/session picker): recent Lead sessions for `project_ns`'s cwd,
    newest first. Unlike `resolve_lead_jsonl` (which only knows the *currently
    open* pane's session uuid), this scans every JSONL under the project's
    cwd-encoded directory so a closed or crashed Lead can still be resumed
    from the mobile picker.

    Data-min: each entry is only `{uuid, mtime, preview}` — preview is the
    first user-typed line, truncated (`_first_user_preview`), never the full
    conversation. Corrupt/empty files and directories that don't decode to
    this project's cwd are skipped silently — best-effort, matches
    `chatlog_scanner`'s read-only contract.

    Lists the cwd's encoded project dir directly (`token_meter.
    session_project_dir_for_cwd`) instead of scanning every project dir and
    reverse-decoding names for an equality check — `decode_project_dir()` is
    lossy (every non-alnum char, not just separators, becomes '-'), so a cwd
    containing '-', '_', '.', or a space (e.g. `agent-takkub`) would silently
    match zero directories under the old scan-and-decode approach.

    Teammate panes (backend/reviewer/qa/…) share the Lead's cwd, so their
    session jsonls land in this same encoded dir and would otherwise crowd
    out genuine Lead sessions from the capped list. They're filtered out by
    reading each candidate's first human-typed line (newest mtime first,
    stopping as soon as `limit` non-teammate sessions are found) and
    skipping any that start with a mandatory teammate task prefix
    (`_TEAMMATE_TASK_PREFIXES` — the `[ROLE:` declaration itself, or the
    `[SESSION GOAL` header `assign()` prepends ahead of it when a session
    goal is set) — this avoids reading all of a project's jsonls on every
    picker poll when most are teammate sessions. A session whose first
    line can't be read (or has none yet) is kept as a Lead-candidate
    rather than silently dropped."""
    from .. import config as _config
    from ..token_meter import session_project_dirs_for_cwd

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return []
    try:
        project_dirs = session_project_dirs_for_cwd(
            config_dir_for(project_ns), cwd, project_ns=project_ns
        )
    except OSError:
        return []
    found: list[tuple[float, Path]] = []
    for proj_dir in project_dirs:
        if not proj_dir.is_dir():
            continue
        try:
            for jsonl in proj_dir.glob("*.jsonl"):
                try:
                    found.append((jsonl.stat().st_mtime, jsonl))
                except OSError:
                    continue
        except OSError:
            continue
    found.sort(key=lambda t: t[0], reverse=True)
    capped = max(1, min(limit, _SESSION_LIST_MAX_LIMIT))
    out: list[dict] = []
    seen_uuids: set[str] = set()
    for mtime, jsonl in found:
        if jsonl.stem in seen_uuids:
            continue
        if _is_teammate_session_line(_first_user_line(jsonl)):
            continue
        seen_uuids.add(jsonl.stem)
        out.append({"uuid": jsonl.stem, "mtime": mtime, "preview": _first_user_preview(jsonl)})
        if len(out) >= capped:
            break
    return out


def _tail_start_offset(path: Path, size: int) -> int:
    """Where a newly-created tail should start reading from: the current
    EOF, backed up to the last complete line boundary if EOF currently
    lands mid-record (Claude Code is still writing that JSON object and
    hasn't appended its trailing `\\n` yet). Without this, the tail's first
    read would only ever see the *tail end* of that record once the
    newline finally lands, fail to parse as JSON, and drop it for good."""
    if size == 0:
        return 0
    try:
        with path.open("rb") as fh:
            fh.seek(size - 1)
            if fh.read(1) == b"\n":
                return size
            chunk_size = 65536
            pos = size
            while pos > 0:
                read_size = min(chunk_size, pos)
                pos -= read_size
                fh.seek(pos)
                chunk = fh.read(read_size)
                idx = chunk.rfind(b"\n")
                if idx != -1:
                    return pos + idx + 1
            return 0
    except OSError:
        return size


def _read_recent_claude_messages(path: Path, limit: int = _DEFAULT_HISTORY_LIMIT) -> list[dict]:
    """Read (at most the last `_HISTORY_MAX_BYTES` of) `path` and return the
    last `limit` conversation turns, oldest first, **in the exact order they
    occurred** in the JSONL — assistant reply text (`kind: "lead"`) and
    user-typed prompts (`kind: "me"`) interleaved. `tool_result`/`tool_use`/
    `thinking` blocks and other non-conversation records never produce an
    entry (mobile junk-elimination — same contract the live tail enforces)."""
    try:
        size = path.stat().st_size
    except OSError:
        return []
    truncated = size > _HISTORY_MAX_BYTES
    try:
        with path.open("rb") as fh:
            if truncated:
                fh.seek(size - _HISTORY_MAX_BYTES)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.split(b"\n")
    if truncated:
        lines = lines[1:]  # first fragment after an arbitrary seek may be mid-line
    out: list[dict] = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        lead_texts = _lead_text_blocks(rec)
        if lead_texts:
            out.append(
                {
                    "text": "\n".join(lead_texts)[:_MAX_EVENT_CHARS],
                    "kind": "lead",
                    "ts": _rec_epoch_ts(rec),
                }
            )
            continue
        marker = _compact_marker(rec)
        if marker is not None:
            out.append(marker)
            continue
        user_text = _lead_user_text(rec)
        if user_text:
            user_text = _strip_remote_prefix(user_text)
            out.append(
                {"text": user_text[:_MAX_EVENT_CHARS], "kind": "me", "ts": _rec_epoch_ts(rec)}
            )
    return out[-limit:]


# Compatibility aliases for callers/tests that imported the original private
# remote helpers. The implementation and cache now live in provider/core code.
_gemini_chats_cache = gemini_helper._gemini_chats_cache


def _find_gemini_chats_dir(cwd: str) -> Path | None:
    return gemini_helper.find_gemini_chats_dir(cwd)


def _resolve_gemini_jsonl_for_cwd(cwd: str, session_uuid: str | None) -> Path | None:
    return gemini_helper.resolve_gemini_jsonl_for_cwd(cwd, session_uuid)


def _resolve_gemini_jsonl_path(project_ns: str, session_uuid: str | None) -> Path | None:
    """Resolve an agy Lead transcript — new store first, legacy fallback.

    agy's 2026-08 layout is checked before `~/.gemini/tmp/.../chats/` because
    a machine that has used both still holds the (frozen) old files: picking
    the newest of the two stores by mtime would keep resolving a months-old
    conversation, which is exactly how this broke silently.
    """
    from .. import config as _config

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return None
    transcript = gemini_helper.resolve_antigravity_transcript(cwd, session_uuid)
    if transcript is not None:
        return transcript
    return _resolve_gemini_jsonl_for_cwd(cwd, session_uuid)


# ── agy (Antigravity CLI) / legacy Gemini transcript records ──────────────
# Parsed by gemini_helper (one copy shared with the V2 conversation ingest).
_antigravity_record_message = gemini_helper.parse_antigravity_record_message
_gemini_record_messages = gemini_helper.gemini_record_messages
_gemini_message_text = gemini_helper.gemini_message_text


def _read_recent_gemini_messages(path: Path, limit: int = _DEFAULT_HISTORY_LIMIT) -> list[dict]:
    try:
        size = path.stat().st_size
    except OSError:
        return []
    truncated = size > _HISTORY_MAX_BYTES
    try:
        with path.open("rb") as fh:
            if truncated:
                fh.seek(size - _HISTORY_MAX_BYTES)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.split(b"\n")
    if truncated:
        lines = lines[1:]

    messages_by_id: dict[str, dict] = {}
    ordered_ids: list[str] = []
    antigravity: list[dict] = []

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue

        parsed = _antigravity_record_message(rec)
        if parsed is not None:
            kind, text = parsed
            if kind == "me":
                text = _strip_remote_prefix(text)
            # agy records carry no timestamp field — ts stays null (never
            # faked); the phone falls back to receive-time for these.
            antigravity.append({"text": text[:_MAX_EVENT_CHARS], "kind": kind, "ts": None})
            continue

        for message in _gemini_record_messages(rec):
            mid = str(message.get("id", "")).strip()
            if not mid:
                continue
            if mid not in messages_by_id:
                ordered_ids.append(mid)
            messages_by_id[mid] = message

    if antigravity:
        # A transcript is written by ONE agy version, so a file that yielded
        # new-store records has no legacy ones to merge in.
        return antigravity[-limit:]

    out: list[dict] = []
    for mid in ordered_ids:
        m = messages_by_id[mid]
        mtype = m.get("type")
        text = _gemini_message_text(m)
        if not text:
            continue
        if mtype == "user":
            if not text.startswith("<session_context>"):
                text = _strip_remote_prefix(text)
                out.append({"text": text[:_MAX_EVENT_CHARS], "kind": "me", "ts": None})
        elif mtype == "gemini":
            out.append({"text": text[:_MAX_EVENT_CHARS], "kind": "lead", "ts": None})

    return out[-limit:]


def _antigravity_first_user_line(path: Path) -> str:
    """Raw first human line of an agy transcript (role classification only)."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = _antigravity_record_message(json.loads(line))
                except ValueError:
                    continue
                if parsed is not None and parsed[0] == "me":
                    return _strip_remote_prefix(parsed[1]).strip()
    except OSError:
        pass
    return ""


def _first_gemini_user_preview(path: Path) -> tuple[str, str]:
    """Returns (session_uuid, preview).

    agy's new store keeps the session id in the transcript's directory name,
    not in a header record, so that shape is handled first.
    """
    if path.name == "transcript.jsonl":
        session_uuid = path.parent.parent.parent.name
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        parsed = _antigravity_record_message(json.loads(line))
                    except ValueError:
                        continue
                    if parsed is None or parsed[0] != "me":
                        continue
                    text = _strip_remote_prefix(parsed[1]).strip()
                    if _is_generated_opener(text):
                        continue
                    if text:
                        return session_uuid, text[:_SESSION_PREVIEW_CHARS]
        except OSError:
            pass
        return session_uuid, ""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            first_line = fh.readline().strip()
            if not first_line:
                return "", ""
            try:
                rec1 = json.loads(first_line)
                session_uuid = str(rec1.get("sessionId", "")).strip()
            except ValueError:
                return "", ""

            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue

                for m in _gemini_record_messages(rec):
                    if m.get("type") == "user":
                        text = _gemini_message_text(m)
                        if text and not text.startswith("<session_context>"):
                            return session_uuid, _strip_remote_prefix(text)[:_SESSION_PREVIEW_CHARS]
    except OSError:
        pass
    return "", ""


def _list_recent_gemini_sessions(
    project_ns: str, limit: int = _SESSION_LIST_DEFAULT_LIMIT
) -> list[dict]:
    from .. import config as _config

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return []

    antigravity = gemini_helper.find_antigravity_sessions(cwd, limit=_SESSION_LIST_MAX_LIMIT)
    if antigravity:
        capped = max(1, min(limit, _SESSION_LIST_MAX_LIMIT))
        out: list[dict] = []
        for session_uuid, transcript in antigravity[:capped]:
            try:
                mtime = transcript.stat().st_mtime
            except OSError:
                continue
            _, preview = _first_gemini_user_preview(transcript)
            if _is_teammate_session_line(_antigravity_first_user_line(transcript)):
                continue
            out.append({"uuid": session_uuid, "mtime": mtime, "preview": preview})
        return out

    base = _find_gemini_chats_dir(cwd)
    if base is None:
        return []

    found: list[tuple[float, Path]] = []
    try:
        for jsonl in base.glob("session-*.jsonl"):
            try:
                found.append((jsonl.stat().st_mtime, jsonl))
            except OSError:
                continue
    except OSError:
        return []

    found.sort(key=lambda t: t[0], reverse=True)
    capped = max(1, min(limit, _SESSION_LIST_MAX_LIMIT))
    out: list[dict] = []

    for mtime, jsonl in found:
        session_uuid, preview = _first_gemini_user_preview(jsonl)
        if not session_uuid:
            continue
        if preview.startswith(_TEAMMATE_TASK_PREFIXES):
            continue
        out.append({"uuid": session_uuid, "mtime": mtime, "preview": preview})
        if len(out) >= capped:
            break
    return out


# ── Codex structured rollout adapter ──────────────────────────────────────
# Codex writes one JSON object per line below ~/.codex/sessions/YYYY/MM/DD.
# `event_msg.item_completed` (>= 0.147) and the legacy flat
# `event_msg.user_message` / `.agent_message` pair are the clean,
# provider-owned conversation stream; response_item/tool records are skipped
# so the phone never receives tool arguments, terminal paint bytes, or hidden
# reasoning.  Unlike Claude, Codex chooses its own session id after launch, so
# resolution is cwd + pane spawn time until the rollout file's id is known.


def _codex_sessions_root(project_ns: str = "") -> Path:
    from ..codex_helper import codex_sessions_root

    return codex_sessions_root(project_ns)


def _safe_codex_sessions_root(project_ns: str = "") -> Path:
    try:
        return _codex_sessions_root(project_ns)
    except TypeError:
        return _codex_sessions_root()


def _codex_archived_sessions_root(project_ns: str = "") -> Path:
    from ..codex_helper import codex_archived_sessions_root

    return codex_archived_sessions_root(project_ns)


def _safe_codex_archived_sessions_root(project_ns: str = "") -> Path:
    try:
        return _codex_archived_sessions_root(project_ns)
    except TypeError:
        return _codex_archived_sessions_root()


def _safe_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _codex_day_dirs(root: Path) -> list[tuple[object, Path]]:
    """`(date, dir)` for every `sessions/YYYY/MM/DD` leaf, newest first.

    Only directory names are read — no `stat()` — so this stays cheap however
    many rollout files have accumulated. Returns `[]` when the tree doesn't
    have the date layout, which tells the caller to fall back to a whole-tree
    walk rather than silently finding nothing.
    """
    days: list[tuple[object, Path]] = []
    try:
        years = [d for d in root.iterdir() if d.is_dir() and d.name.isdigit()]
    except OSError:
        return []
    for year in years:
        try:
            months = [d for d in year.iterdir() if d.is_dir() and d.name.isdigit()]
        except OSError:
            continue
        for month in months:
            try:
                day_dirs = [d for d in month.iterdir() if d.is_dir() and d.name.isdigit()]
            except OSError:
                continue
            for day in day_dirs:
                try:
                    stamp = datetime(int(year.name), int(month.name), int(day.name)).date()
                except ValueError:
                    continue
                days.append((stamp, day))
    days.sort(key=lambda item: item[0], reverse=True)
    return days


def _codex_rollout_candidates(root: Path, *, not_before: float = 0.0) -> Iterator[Path]:
    """Codex rollout files, newest first, yielded lazily (#293).

    The previous form was `sorted(root.rglob("rollout-*.jsonl"), key=mtime)`,
    which stat'ed every file in the store before looking at even one of them.
    Measured on the reference box (813 entries): **2716 ms** — paid on the Qt
    main thread every `_UUIDLESS_RESYNC_THROTTLE_S` seconds, because codex has
    `requires_session_uuid=False` and so can never be skipped the way #229
    lets claude's resolver be skipped. That made `Lead = codex` unusable in
    practice while looking like a working feature.

    Codex already partitions the store as `sessions/YYYY/MM/DD/`, so walking
    day directories newest-first turns the whole-store scan into "look at
    today, stop". Laziness matters as much as the ordering: every caller
    returns on its first match, so a hit in today's directory never pays for
    yesterday's.

    *not_before* (a spawn timestamp) bounds the walk by DATE rather than by
    the old mtime `break`. A day directory is a reliable stopping point; an
    mtime comparison inside a lazily-ordered stream is not, because a file
    touched later than its own day directory would end the scan early and
    hide a session that is really there.
    """
    day_dirs = _codex_day_dirs(root)
    if not day_dirs:
        # Unknown/flat layout — keep the original whole-tree behaviour rather
        # than reporting "no sessions" for a store we simply don't recognise.
        try:
            files = list(root.rglob("rollout-*.jsonl"))
        except OSError:
            return
        yield from sorted(files, key=_safe_mtime, reverse=True)
        return
    cutoff = None
    if not_before:
        # One full day of slack: file dates come from the local clock, the
        # spawn timestamp from ours, and a session started just before
        # midnight must not fall off the edge of the window.
        cutoff = datetime.fromtimestamp(max(0.0, float(not_before) - 86400.0)).date()
    for stamp, day_dir in day_dirs:
        if cutoff is not None and stamp < cutoff:
            return
        try:
            files = list(day_dir.glob("rollout-*.jsonl"))
        except OSError:
            continue
        yield from sorted(files, key=_safe_mtime, reverse=True)


def _norm_cwd(value: object) -> str:
    from ..codex_helper import normalize_codex_cwd

    return normalize_codex_cwd(value)


def _codex_session_meta(path: Path) -> dict:
    from ..codex_helper import read_codex_session_meta

    return read_codex_session_meta(path)


def _is_codex_headless(meta: dict) -> bool:
    """True for a `codex exec` rollout (#964): headless reviews/critics run in
    the project cwd too, but a Lead pane is always the interactive TUI."""
    return str(meta.get("originator") or "").strip().lower() == "codex_exec"


_CODEX_RESOLVE_CACHE: dict[tuple[str, str, str, float], Path] = {}


def _resolve_codex_jsonl_path(
    project_ns: str, session_uuid: str | None, not_before: float = 0.0
) -> Path | None:
    from .. import config as _config

    cwd = _config.lead_cwd(project_ns)
    wanted_cwd = _norm_cwd(cwd)
    if not wanted_cwd:
        return None
    wanted_uuid = str(session_uuid or "").strip()
    cache_key = (project_ns, wanted_cwd, wanted_uuid, not_before)
    cached = _CODEX_RESOLVE_CACHE.get(cache_key)
    if cached is not None and cached.is_file():
        return cached

    root = _safe_codex_sessions_root(project_ns)
    # A picker/desktop resume supplies Codex's authoritative thread id. Its
    # rollout can be days old and may not receive a new write until the user
    # submits another prompt, so spawn-time filtering must not hide it from
    # Mobile history immediately after resume — this lookup is deliberately
    # unbounded by date, unlike the spawn-time one below.
    if wanted_uuid:
        # `codex archive` (0.148+) moves the rollout out of the day-sharded
        # `sessions/` tree into a flat `archived_sessions/` dir; check both so
        # an id-based resume/mirror lookup for an archived-mid-conversation
        # session doesn't go silently blank. `_codex_rollout_candidates`
        # already falls back to a flat whole-tree walk for a non-date layout,
        # so no extra branching is needed for the archived root's shape.
        for search_root in (root, _safe_codex_archived_sessions_root(project_ns)):
            if not search_root.is_dir():
                continue
            for path in _codex_rollout_candidates(search_root):
                meta = _codex_session_meta(path)
                meta_id = str(meta.get("id") or meta.get("session_id") or "").strip()
                if meta_id != wanted_uuid or _norm_cwd(meta.get("cwd")) != wanted_cwd:
                    continue
                _CODEX_RESOLVE_CACHE[cache_key] = path
                return path
        return None

    if not root.is_dir():
        return None
    # Fresh Codex launches have no provider session id in pane state yet. The
    # file may be created just before AgentPane stamps spawn_ts after attach,
    # so allow a small clock/order tolerance without admitting old sessions.
    earliest = max(0.0, float(not_before or 0.0) - 15.0)
    # #964: every Codex pane of a project shares this cwd, so "newest rollout
    # for the cwd" is usually a teammate's (a reviewer spawned today beats a
    # Lead that has been running since yesterday). Teammate sessions are
    # recognisable by their opening line, exactly as the resume picker
    # filters them. A candidate with no user line yet can't be classified:
    # it is only a fallback and never cached, so a later resync re-checks it.
    fallback: Path | None = None
    for path in _codex_rollout_candidates(root, not_before=not_before):
        # `continue`, not `break` (#293): the candidate stream is ordered by
        # day directory then mtime, so a single file whose mtime trails its
        # own day would otherwise cut the scan short and hide a live session.
        # The generator's date cutoff already bounds how far this walks.
        if earliest and _safe_mtime(path) < earliest:
            continue
        meta = _codex_session_meta(path)
        if _norm_cwd(meta.get("cwd")) != wanted_cwd or _is_codex_headless(meta):
            continue
        first_line = _first_codex_user_line(path)
        if not first_line:
            if fallback is None:
                fallback = path
            continue
        if _is_teammate_session_line(first_line):
            continue
        _CODEX_RESOLVE_CACHE[cache_key] = path
        return path
    return fallback


# Codex 0.147 replaced the flat `event_msg.agent_message` / `.user_message`
# events with `event_msg.item_completed`, whose `item` carries the typed
# message (`AgentMessage` / `UserMessage`) plus a content-block list. Both
# forms are parsed, because the old one is not dead: `codex exec` (headless,
# originator `codex_exec`) still writes it in 0.147 while `codex-tui` — the
# mode every cockpit pane actually runs — writes only the new one. That split
# is exactly why the schema flip went unnoticed: every exec-based probe kept
# passing while Mobile went silent for `Lead = codex`. Parsed by codex_helper
# (one copy shared with the V2 conversation ingest).
_codex_item_text = codex_helper.codex_item_text
_codex_record_message = codex_helper.parse_codex_record_message


def _codex_live_text_blocks(rec: dict) -> list[str]:
    parsed = _codex_record_message(rec)
    return [parsed[1]] if parsed is not None and parsed[0] == "lead" else []


def _first_codex_user_line(path: Path) -> str:
    """Codex's raw first user line, for role classification only (#964).

    Unlike `_first_codex_user_preview` it keeps the generated spawn opener:
    that opener is what marks a one-shot teammate session."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    parsed = _codex_record_message(json.loads(line))
                except (ValueError, TypeError):
                    continue
                if parsed is not None and parsed[0] == "me":
                    text = _strip_remote_prefix(parsed[1]).strip()
                    if text:
                        return text
    except OSError:
        pass
    return ""


def _first_codex_user_preview(path: Path) -> str:
    """Return Codex's first user event for picker identity/filtering."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    parsed = _codex_record_message(json.loads(line))
                except (ValueError, TypeError):
                    continue
                if parsed is not None and parsed[0] == "me":
                    text = _strip_remote_prefix(parsed[1]).strip()
                    if _is_generated_opener(text):
                        continue  # cockpit-written opener, not a preview
                    if text:
                        return text[:_SESSION_PREVIEW_CHARS]
    except OSError:
        pass
    return ""


def _read_recent_codex_messages(path: Path, limit: int = _DEFAULT_HISTORY_LIMIT) -> list[dict]:
    try:
        size = path.stat().st_size
    except OSError:
        return []
    truncated = size > _HISTORY_MAX_BYTES
    try:
        with path.open("rb") as fh:
            if truncated:
                fh.seek(size - _HISTORY_MAX_BYTES)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.split(b"\n")
    if truncated:
        lines = lines[1:]
    out: list[dict] = []
    for raw_line in lines:
        try:
            rec = json.loads(raw_line)
        except (ValueError, TypeError):
            continue
        parsed = _codex_record_message(rec)
        if parsed is None:
            continue
        kind, text = parsed
        if kind == "me":
            text = _strip_remote_prefix(text)
        ts = _rec_epoch_ts(rec) if isinstance(rec, dict) else None
        out.append({"text": text[:_MAX_EVENT_CHARS], "kind": kind, "ts": ts})
    return out[-limit:]


def _list_recent_codex_sessions(
    project_ns: str, limit: int = _SESSION_LIST_DEFAULT_LIMIT
) -> list[dict]:
    """List cwd-matched Codex chats for Remote Mobile's session picker.

    Codex keeps every role below one date-sharded store, so metadata cwd and
    the first user event are both checked.  This mirrors the Claude/Gemini
    picker contract: sessions from other projects and teammate task sessions
    never enter the capped Lead list.
    """
    from .. import config as _config

    wanted_cwd = _norm_cwd(_config.lead_cwd(project_ns))
    root = _safe_codex_sessions_root(project_ns)
    if not wanted_cwd or not root.is_dir():
        return []
    found: list[tuple[float, Path, dict]] = []
    try:
        for path in root.rglob("rollout-*.jsonl"):
            meta = _codex_session_meta(path)
            if _norm_cwd(meta.get("cwd")) != wanted_cwd or _is_codex_headless(meta):
                continue
            session_uuid = str(meta.get("id") or meta.get("session_id") or "").strip()
            if not session_uuid:
                continue
            try:
                found.append((path.stat().st_mtime, path, meta))
            except OSError:
                continue
    except OSError:
        return []
    found.sort(key=lambda item: item[0], reverse=True)
    capped = max(1, min(limit, _SESSION_LIST_MAX_LIMIT))
    out: list[dict] = []
    for mtime, path, meta in found:
        # Classify on the raw first line: the preview skips the one-shot
        # spawn opener, which is exactly what marks a teammate session.
        if _is_teammate_session_line(_first_codex_user_line(path)):
            continue
        preview = _first_codex_user_preview(path)
        out.append(
            {
                "uuid": str(meta.get("id") or meta.get("session_id")),
                "mtime": mtime,
                "preview": preview,
            }
        )
        if len(out) >= capped:
            break
    return out


def _gemini_live_text_blocks(rec: dict) -> list[str]:
    parsed = _antigravity_record_message(rec)
    if parsed is not None:
        return [parsed[1]] if parsed[0] == "lead" else []
    out: list[str] = []
    for message in _gemini_record_messages(rec):
        if message.get("type") != "gemini":
            continue
        text = _gemini_message_text(message)
        if text:
            out.append(text)
    # A `$set.messages` snapshot may repeat the entire conversation; only its
    # newest Gemini message can be new at the tail. Incremental records contain
    # one message already, so the same rule covers both without duplicate SSE.
    return out[-1:]


def _gemini_live_users(rec: dict) -> list[dict]:
    parsed = _antigravity_record_message(rec)
    if parsed is not None:
        return _live_user_payload(parsed[1]) if parsed[0] == "me" else []
    messages = _gemini_record_messages(rec)
    # Snapshot records repeat the full conversation. Only a snapshot whose
    # newest message is a user turn represents a new desktop submission.
    if not messages or messages[-1].get("type") != "user":
        return []
    text = _gemini_message_text(messages[-1])
    if not text or text.startswith("<session_context>"):
        return []
    return _live_user_payload(text)


def _codex_live_users(rec: dict) -> list[dict]:
    parsed = _codex_record_message(rec)
    return _live_user_payload(parsed[1]) if parsed is not None and parsed[0] == "me" else []


# ── OpenCode SQLite transcript adapter ────────────────────────────────────
_LAST_OPENCODE_SESSION_BY_PROJECT: dict[str, str] = {}


def _resolve_opencode_db_path(
    project_ns: str, session_uuid: str | None, not_before: float = 0.0
) -> Path | None:
    from .. import config as _config
    from ..opencode_helper import resolve_opencode_session

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return None
    res = resolve_opencode_session(cwd, session_uuid, not_before=not_before)
    if res is None:
        return None
    db_path, sid = res
    _LAST_OPENCODE_SESSION_BY_PROJECT[project_ns] = sid
    return db_path


def _read_recent_opencode_messages(
    path: Path, limit: int = _DEFAULT_HISTORY_LIMIT, project_ns: str = ""
) -> list[dict]:
    """Messages for *project_ns*'s OpenCode session inside the shared DB.

    The session id has to come from the resolver's per-project record, keyed
    by the project being read. The first version of this adapter took
    `list(_LAST_OPENCODE_SESSION_BY_PROJECT.values())[-1]` instead — the value
    of whichever project was inserted into the dict *first-most-recently*,
    which is not the same thing: re-assigning an existing key leaves its
    position alone, so with projects A then B every later read for A returned
    B's id. `opencode_db_path()` is one shared database for all projects, so
    the session id is the ONLY thing separating them — picking the wrong one
    means `/api/history` for A serves B's transcript.
    """
    from ..opencode_helper import read_opencode_session_messages

    sid = _LAST_OPENCODE_SESSION_BY_PROJECT.get(project_ns) if project_ns else None
    return read_opencode_session_messages(path, sid, limit)


def _list_recent_opencode_sessions(
    project_ns: str, limit: int = _SESSION_LIST_DEFAULT_LIMIT
) -> list[dict]:
    from .. import config as _config
    from ..opencode_helper import list_recent_opencode_sessions

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return []
    return list_recent_opencode_sessions(cwd, limit)


def _opencode_live_question_records(path: Path, project_ns: str) -> list[dict]:
    from ..opencode_helper import read_opencode_question_records

    sid = _LAST_OPENCODE_SESSION_BY_PROJECT.get(project_ns, "")
    return read_opencode_question_records(path, sid)


def _read_proto_varint(data: bytes, pos: int) -> tuple[int, int] | None:
    value = 0
    shift = 0
    while pos < len(data) and shift < 70:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7
    return None


def _protobuf_text_values(data: bytes, *, depth: int = 0) -> list[str]:
    """Walk valid length-delimited fields in agy's private protobuf."""
    if depth > 8 or not data:
        return []
    pos = 0
    out: list[str] = []
    while pos < len(data):
        key_read = _read_proto_varint(data, pos)
        if key_read is None:
            return out
        key, pos = key_read
        wire = key & 7
        if key >> 3 == 0:
            return out
        if wire == 0:
            value_read = _read_proto_varint(data, pos)
            if value_read is None:
                return out
            _, pos = value_read
        elif wire == 1:
            pos += 8
        elif wire == 2:
            size_read = _read_proto_varint(data, pos)
            if size_read is None:
                return out
            size, pos = size_read
            end = pos + size
            if end > len(data):
                return out
            chunk = data[pos:end]
            pos = end
            try:
                text = chunk.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            if text and all(ch.isprintable() or ch in "\r\n\t" for ch in text):
                out.append(text)
            out.extend(_protobuf_text_values(chunk, depth=depth + 1))
        elif wire == 5:
            pos += 4
        else:
            return out
        if pos > len(data):
            return out
    return out


def _agy_question_input(*blobs: object) -> dict | None:
    values: list[str] = []
    for blob in blobs:
        if isinstance(blob, bytes):
            values.extend(_protobuf_text_values(blob))
    if "ask_question" not in values:
        return None
    for value in values:
        if not value.lstrip().startswith("{") or "questions" not in value:
            continue
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict) and "questions" in parsed:
            return parsed
    return None


def _agy_live_question_records(path: Path, _project_ns: str) -> list[dict]:
    """Read agy 1.2.9 ask_question steps; status 9 is pending, 3 terminal."""
    try:
        session_id = path.parents[2].name
    except IndexError:
        return []
    db_path = gemini_helper.antigravity_root() / "conversations" / f"{session_id}.db"
    if not db_path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=0.2)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            """
            SELECT idx, status, metadata, step_payload
            FROM steps
            WHERE step_type = 132
            ORDER BY idx DESC
            LIMIT 20
            """
        ).fetchall()
        out: list[dict] = []
        for row in reversed(rows):
            question_input = _agy_question_input(row["metadata"], row["step_payload"])
            if question_input is None:
                continue
            out.append(
                {
                    "type": "agy_question",
                    "status": int(row["status"]),
                    "input": question_input,
                    "step_index": int(row["idx"]),
                }
            )
        return out
    except (sqlite3.Error, OSError):
        return []
    finally:
        conn.close()


# ── Cursor JSONL transcript adapter ──────────────────────────────────────────
def _resolve_cursor_jsonl_path(
    project_ns: str, session_uuid: str | None, not_before: float = 0.0
) -> Path | None:
    from .. import config as _config
    from ..cursor_helper import resolve_cursor_jsonl_for_cwd

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return None
    return resolve_cursor_jsonl_for_cwd(cwd, session_uuid, not_before=not_before)


def _read_recent_cursor_messages(path: Path, limit: int = _DEFAULT_HISTORY_LIMIT) -> list[dict]:
    from ..cursor_helper import read_recent_cursor_messages

    return read_recent_cursor_messages(path, limit)


def _list_recent_cursor_sessions(
    project_ns: str, limit: int = _SESSION_LIST_DEFAULT_LIMIT
) -> list[dict]:
    from .. import config as _config
    from ..cursor_helper import list_recent_cursor_sessions

    cwd = _config.lead_cwd(project_ns)
    if not cwd:
        return []
    return list_recent_cursor_sessions(cwd, limit)


def _cursor_live_text_blocks(rec: dict) -> list[str]:
    from ..cursor_helper import cursor_live_text_blocks

    return cursor_live_text_blocks(rec)


def _cursor_live_users(rec: dict) -> list[dict]:
    from ..cursor_helper import cursor_live_users

    return cursor_live_users(rec)


def _cursor_live_activity(rec: dict) -> str | None:
    from ..cursor_helper import cursor_live_activity

    return cursor_live_activity(rec)


@dataclass(frozen=True)
class _HistoryScanner:
    """Provider adapter for remote history/session reads.

    A provider is registered only when its transcript location and record
    parser are known. This keeps the dispatcher format-neutral: a future
    Codex/Gemini adapter can supply its own resolver/parser without adding a
    provider-name branch to the API or notifier.
    """

    resolve_session: Callable[[str, str | None, float], Path | None]
    # (path, limit, project_ns). The project is part of the contract, not an
    # optional extra: a provider whose store is shared across projects (opencode
    # keeps every session in ONE sqlite db) can only tell them apart by the
    # session id recorded for that project. Adapters that resolve to a
    # per-project file ignore it.
    read_messages: Callable[[Path, int, str], list[dict]]
    list_sessions: Callable[[str, int], list[dict]]
    live_texts: Callable[[dict], list[str]]
    live_users: Callable[[dict], list[dict]] = lambda _rec: []
    live_activity: Callable[[dict], str | None] = lambda _rec: None
    live_ask: Callable[[dict], dict | None] = lambda _rec: None
    # #717: True for a record that proves an earlier picker is over (answered,
    # rejected with Esc, interrupted, or a new prompt typed past it).
    live_ask_closed: Callable[[dict], bool] = lambda _rec: False
    # Structured stores may need to materialise records differently from a
    # JSONL tail. OpenCode reads question-tool parts from SQLite; agy decodes
    # question steps from its protobuf SQLite store. None keeps the ordinary
    # provider JSONL path.
    live_records: Callable[[Path, str], list[dict]] | None = None
    requires_session_uuid: bool = True
    # False only for a store shared across sessions/projects (OpenCode's one
    # sqlite db): there, a non-empty file with zero rows *for this session*
    # is the normal state of a brand-new session, not a drift signal — the
    # #348 unreadable-file guard below only applies where the resolved path
    # belongs exclusively to this session's transcript.
    exclusive_store: bool = True


_HISTORY_SCANNERS: dict[str, _HistoryScanner] = {
    "claude": _HistoryScanner(
        resolve_session=lambda project, uuid, _spawn_ts: _resolve_claude_jsonl_path(project, uuid),
        read_messages=lambda path, limit, _project: _read_recent_claude_messages(path, limit),
        list_sessions=_list_recent_claude_sessions,
        live_texts=_lead_text_blocks,
        live_users=_claude_live_users,
        live_activity=_lead_activity,
        live_ask=_ask_question_options,
        live_ask_closed=_claude_ask_closed,
    ),
    "gemini": _HistoryScanner(
        resolve_session=lambda project, uuid, _spawn_ts: _resolve_gemini_jsonl_path(project, uuid),
        read_messages=lambda path, limit, _project: _read_recent_gemini_messages(path, limit),
        list_sessions=_list_recent_gemini_sessions,
        live_texts=_gemini_live_text_blocks,
        live_users=_gemini_live_users,
        live_ask=_agy_ask_question_options,
        live_ask_closed=_agy_ask_closed,
        live_records=_agy_live_question_records,
        requires_session_uuid=False,
    ),
    "codex": _HistoryScanner(
        resolve_session=_resolve_codex_jsonl_path,
        read_messages=lambda path, limit, _project: _read_recent_codex_messages(path, limit),
        list_sessions=_list_recent_codex_sessions,
        live_texts=_codex_live_text_blocks,
        live_users=_codex_live_users,
        requires_session_uuid=False,
    ),
    "opencode": _HistoryScanner(
        resolve_session=_resolve_opencode_db_path,
        read_messages=_read_recent_opencode_messages,
        list_sessions=_list_recent_opencode_sessions,
        live_texts=lambda _rec: [],
        live_users=lambda _rec: [],
        live_ask=_opencode_ask_question_options,
        live_ask_closed=_opencode_ask_closed,
        live_records=_opencode_live_question_records,
        requires_session_uuid=False,
        exclusive_store=False,
    ),
    "cursor": _HistoryScanner(
        resolve_session=_resolve_cursor_jsonl_path,
        read_messages=lambda path, limit, _project: _read_recent_cursor_messages(path, limit),
        list_sessions=_list_recent_cursor_sessions,
        live_texts=_cursor_live_text_blocks,
        live_users=_cursor_live_users,
        live_activity=_cursor_live_activity,
        requires_session_uuid=False,
    ),
}


def history_scanner(provider: str) -> _HistoryScanner | None:
    """Return a verified scanner for `provider`, or None for clean fallback.

    Both the registry entry and ProviderSpec capability must opt in. The
    double gate prevents an accidentally registered experimental parser (or
    a capability flag flipped without a parser) from exposing the wrong
    provider's local transcript. A scanner may use any format; Claude's is
    JSONL, but future providers are not required to copy it.
    """
    from ..provider_spec import PROVIDER_REGISTRY

    name = str(provider or "").strip().lower()
    spec = PROVIDER_REGISTRY.get(name)
    if spec is None or not spec.supports_remote_history:
        return None
    return _HISTORY_SCANNERS.get(name)


def supports_remote_history(provider: str) -> bool:
    """Whether remote history is both declared and actually scannable."""
    return history_scanner(provider) is not None


def _read_from_conversation_store_v2(
    project_ns: str, limit: int, expected_provider: str = ""
) -> list[dict] | None:
    """Core V2 Conversation read-through (#309 Phase 6). Flag
    `TAKKUB_V2_CONVERSATION` is on by default since 1.0.84; this is the ONE touch point
    `remote/` makes into `core.*` (plan §6d "แก้ remote/ น้อยที่สุด 1 จุด
    fail-open") — the dependency direction is remote -> core only, which
    `core-is-bottom-layer`/`remote-bolt-on-isolation` both allow (neither
    forbids `core` from being imported, only from importing PyQt6/engine/UI
    or being imported the other way round).

    Returns `None` — "fall through to the normal scanner path" — whenever
    the flag is off, nothing has been ingested into the store yet for this
    project's Lead conversation, or anything raises. Never lets a Core V2
    bug break the existing scanner-backed mirror.
    """
    try:
        from ..core.conversation.flag import v2_conversation_enabled

        if not v2_conversation_enabled() or not project_ns:
            return None
        from ..core.conversation.store import ConversationStore, conversation_id_for

        store = ConversationStore()
        conversation_id = conversation_id_for(project_ns, "lead")
        if expected_provider:
            bindings = store.provider_bindings(project_ns, conversation_id)
            if bindings:
                last_binding = bindings[-1]
                if last_binding.provider_id and last_binding.provider_id != expected_provider:
                    return None
        messages = store.read_messages(project_ns, conversation_id)
        if not messages:
            return None
        kind_by_role = {"user": "me", "assistant": "lead", "system": "lead"}
        return [
            {
                "text": m.text[:_MAX_EVENT_CHARS],
                "kind": kind_by_role.get(str(m.role), "lead"),
                "ts": m.created_at,
            }
            for m in messages[-limit:]
        ]
    except Exception:
        return None


def read_recent_lead_messages(
    path: Path,
    limit: int = _DEFAULT_HISTORY_LIMIT,
    *,
    provider: str = "claude",
    project_ns: str = "",
) -> list[dict]:
    """Provider-dispatched history reader; unsupported providers return [].

    (#441) Every message text is passed through `secret_redact` before it
    leaves for the phone — the transcript on disk may hold a value a pane
    printed from an env file, and the mirror must not copy it further.
    """
    v2_messages = _read_from_conversation_store_v2(project_ns, limit, expected_provider=provider)
    if v2_messages is not None:
        return _redact_messages(v2_messages)
    scanner = history_scanner(provider)
    if scanner is None:
        return []
    try:
        return _redact_messages(scanner.read_messages(path, limit, project_ns))
    except (OSError, ValueError, TypeError):
        return []


def _redact_messages(messages: list[dict]) -> list[dict]:
    """(#441) Scrub credential-shaped values from each message's ``text``;
    rows without a string ``text`` pass through untouched."""
    from ..secret_redact import redact_with_notice

    out: list[dict] = []
    for m in messages:
        text = m.get("text") if isinstance(m, dict) else None
        if isinstance(text, str):
            cleaned = redact_with_notice(text)
            if cleaned is not text:
                m = {**m, "text": cleaned}
        out.append(m)
    return out


def list_recent_lead_sessions(
    project_ns: str,
    limit: int = _SESSION_LIST_DEFAULT_LIMIT,
    *,
    provider: str | None = None,
) -> list[dict]:
    """Provider-dispatched Lead session list; unsupported providers return []."""
    if provider is None:
        from ..provider_config import effective_provider_for

        provider = effective_provider_for("lead", project_ns)
    scanner = history_scanner(provider)
    if scanner is None:
        return []
    try:
        return scanner.list_sessions(project_ns, limit)
    except (OSError, ValueError, TypeError):
        return []


def lead_history_snapshot(orch, project_ns: str, limit: int) -> tuple[str, list[dict]]:
    """Return `(provider, messages)` without ever crossing provider stores."""
    provider = lead_provider_name(orch, project_ns)
    path = resolve_lead_jsonl(orch, project_ns, provider)
    if path is None:
        return provider, []
    return provider, read_recent_lead_messages(
        path, limit, provider=provider, project_ns=project_ns
    )


def lead_sessions_snapshot(orch, project_ns: str, limit: int) -> tuple[str, list[dict]]:
    """Return `(provider, sessions)` with a clean unsupported-provider fallback."""
    provider = lead_provider_name(orch, project_ns)
    return provider, list_recent_lead_sessions(project_ns, limit, provider=provider)


# remote AskUserQuestion fix answer-picker guard: only the tail needs scanning — a live picker's
# tool_use record is always near EOF, never buried deep in a long session.
_ASK_STATE_SCAN_BYTES = 200_000


def current_ask_state(orch, project_ns: str) -> dict | None:
    """Fresh (uncached) read of whether the Lead pane is CURRENTLY sitting at
    an unanswered `AskUserQuestion` picker, and if so, its full question
    list (same shape `_ask_question_options` returns).

    Deliberately independent of `LeadNotifier`'s poll-tail state: the
    answer-picker endpoint calls this right before injecting key presses,
    so it must reflect the true *current* state of the pane, not whatever a
    poll tick last pushed over SSE. Walks the JSONL from the end backward to
    the single most recent meaningful record — a real reply (`live_texts`)
    or a non-ask tool_use (`live_activity`) both mean the picker, if there
    ever was one, is no longer the pane's current state, so this returns
    None rather than let a stale picker answer get typed into a live turn.

    JSONL providers are scanned backward from a bounded tail. Structured
    stores materialise only their durable question records via
    ``scanner.live_records`` (OpenCode SQLite and agy protobuf SQLite)."""
    provider = lead_provider_name(orch, project_ns)
    scanner = history_scanner(provider)
    if scanner is None:
        return None
    path = resolve_lead_jsonl(orch, project_ns, provider)
    if path is None:
        return None
    if scanner.live_records is not None:
        try:
            records = scanner.live_records(path, project_ns)
        except (OSError, ValueError, TypeError):
            return None
    else:
        try:
            size = path.stat().st_size
            with path.open("rb") as fh:
                fh.seek(max(0, size - _ASK_STATE_SCAN_BYTES))
                chunk = fh.read()
        except OSError:
            return None
        lines = chunk.split(b"\n")
        if size > _ASK_STATE_SCAN_BYTES:
            lines = lines[1:]  # first line may be a mid-record fragment
        records = []
        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                records.append(rec)
    for rec in reversed(records):
        if scanner.live_texts(rec):
            return None  # a real reply already superseded any picker
        if scanner.live_ask_closed(rec):
            return None  # #717: answered/rejected/typed past — no live picker
        ask = scanner.live_ask(rec)
        if ask is not None:
            return ask
        if scanner.live_activity(rec) is not None:
            return None  # mid-turn on a DIFFERENT tool, not a picker
    return None


def read_resume_session_messages(
    project_ns: str,
    provider: str,
    session_uuid: str,
    limit: int = _DEFAULT_HISTORY_LIMIT,
) -> list[dict]:
    """Read the exact picker-selected transcript before replacing the pane.

    Returning this in the resume POST response removes a timing dependency
    between pane replacement, notifier resync, and the PWA's next history GET.
    The caller has already validated the provider-owned id/cwd pair; the
    scanner repeats exact resolution and applies the same clean-message and
    size limits as the normal history endpoint.
    """
    scanner = history_scanner(provider)
    if scanner is None:
        return []
    path = scanner.resolve_session(project_ns, session_uuid, 0.0)
    if path is None:
        return []
    capped = max(1, min(int(limit), _DEFAULT_HISTORY_LIMIT))
    return scanner.read_messages(path, capped, project_ns)


_FALLBACK_UI_MARKERS = (
    "esc to interrupt",
    "esc to cancel",
    "fast off",
    "fast on",
    "ctrl+p commands",
    "? for shortcuts",
    "shift+tab to cycle",
    "bypass permissions",
    "update available!",
    "write tests for @filename",
    "weekly 100% left",
)


def _pane_screen_lines(pane) -> list[str]:
    session = getattr(pane, "session", None)
    display_lines = getattr(session, "display_lines", None)
    if not callable(display_lines):
        return []
    try:
        return [str(line).rstrip() for line in display_lines()]
    except Exception:
        return []


def _fallback_visible_delta(before: list[str], after: list[str]) -> str:
    """Best-effort clean reply for providers without a structured log.

    The snapshot taken when a turn enters ``working`` already contains the
    submitted user prompt and old conversation.  Multiset subtraction leaves
    only rows painted during the turn; known composer/status chrome is then
    removed.  This is intentionally a last resort — structured provider logs
    always win and suppress this fallback.
    """
    remaining = Counter(line.strip() for line in before if line.strip())
    kept: list[str] = []
    for raw in after:
        line = raw.strip()
        if not line:
            continue
        if remaining[line] > 0:
            remaining[line] -= 1
            continue
        lower = line.lower()
        if any(marker in lower for marker in _FALLBACK_UI_MARKERS):
            continue
        if lower.startswith(("model:", "directory:", "permissions:", "tip:")):
            continue
        if line.startswith(("> ", "› ", "❯ ", _REMOTE_PREFIX)):
            continue
        if all(ch in "─━│┃┌┐└┘├┤┬┴┼╭╮╰╯═║╔╗╚╝╠╣╦╩╬-_| " for ch in line):
            continue
        if kept and kept[-1] == line:
            continue
        kept.append(line)
    return "\n".join(kept).strip()[:_MAX_EVENT_CHARS]


class LeadNotifier(QObject):
    def __init__(self, orch, broadcaster) -> None:
        super().__init__()
        self._orch = orch
        self._broadcaster = broadcaster
        # project_ns -> _Tail for every open project's live Lead session.
        self._tails: dict[str, _Tail] = {}
        # project_ns -> last-emitted Lead-pane working state, so a 'working' /
        # 'idle' transition is pushed to the phone only on change (not every
        # tick). Drives the persistent "…" indicator (see
        # `_emit_lead_working_transitions`).
        self._lead_working: dict[str, bool] = {}
        # Provider-neutral safety net: capture the visible terminal before a
        # turn and emit only its clean delta at idle when no structured event
        # arrived. This keeps every registered provider usable in Remote.
        self._screen_baselines: dict[str, list[str]] = {}
        self._structured_text_seen: set[str] = set()
        # Session changes can happen on the desktop while Mobile keeps the
        # same project SSE connection. Hold the notification until the new
        # provider-owned history file resolves, then tell the PWA to reload
        # only that project's cached history.
        self._session_keys: dict[str, tuple[str, str, float]] = {}
        self._pending_session_changes: set[str] = set()
        # project_ns -> monotonic time of the last re-resolve for a
        # uuid-less provider's already-tailed session (throttle state, see
        # `_UUIDLESS_RESYNC_THROTTLE_S`).
        self._uuidless_resolved_at: dict[str, float] = {}
        # project_ns -> monotonic time of the last FAILED resolve (#640).
        self._unresolved_at: dict[str, float] = {}
        # agy question steps live in SQLite. A locked or busy provider DB can
        # take seconds despite sqlite's short connection timeout, so the Qt
        # poller only checks completed reads; one daemon worker per project is
        # allowed at a time. Each result is tied to its exact session.
        self._agy_question_reads: dict[str, tuple[tuple, threading.Thread, dict]] = {}
        # #1005: transcript stat/open/read ran on the Qt main thread — one
        # `open("rb")` blocked it 7.9 s (46 stalls/day). The tick now hands the
        # read to this pool and waits at most `_TAIL_IO_WAIT_S`; a slow read
        # is picked up by a later tick instead of freezing the UI.
        self._tail_io = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="remote-tail-io"
        )
        self._tail_reads: dict[str, tuple[tuple, concurrent.futures.Future]] = {}
        self._codex_bindings: dict[
            str, tuple[tuple[str, str, float], concurrent.futures.Future]
        ] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self._poll_all)

        orch.agentDone.connect(self._on_done)
        orch.statusChanged.connect(self._resync)
        # #390's reportShared postdates some test/provider-harness fake orchs
        # (no signal drift break — see `stop()` below for the disconnect side).
        report_shared = getattr(orch, "reportShared", None)
        if report_shared is not None:
            report_shared.connect(self._on_report_shared)
        auto_deny = getattr(orch, "leadAutoDenyNotice", None)
        if auto_deny is not None:
            auto_deny.connect(self._on_notice)
        # #898: a dead/never-booted Lead must reach the phone too.
        lead_unavailable = getattr(orch, "leadUnavailable", None)
        if lead_unavailable is not None:
            lead_unavailable.connect(self._on_notice)

        # Start the poll timer only after every connect above succeeds — a
        # constructor that raises partway through (e.g. a future signal drift)
        # must not leave a running QTimer orphaned on this object (#344/#345).
        self._timer.start()
        self._resync()

    # ── discover / rediscover every open project's Lead session uuid ────
    def _lead_uuids_by_project(self) -> dict[str, tuple[str, str, float]]:
        panes_by_project = getattr(self._orch, "_panes_by_project", None)
        pane_state = getattr(self._orch, "_pane_state", None)
        if not isinstance(panes_by_project, dict) or not isinstance(pane_state, dict):
            return {}
        found: dict[str, tuple[str, str, float]] = {}
        for project_ns, panes in panes_by_project.items():
            if "lead" not in panes:
                continue
            provider = pane_provider_name(self._orch, project_ns, "lead", panes.get("lead"))
            scanner = history_scanner(provider)
            if scanner is None:
                continue
            ps = pane_state.get(_exit_key(project_ns, "lead"))
            model = getattr(panes.get("lead"), "model", None)
            spawn_ts = float(getattr(model, "spawn_ts", 0.0) or 0.0)
            if ps is not None:
                _sync_codex_lead_session(self._orch, project_ns, ps, panes.get("lead"))
            uuid = getattr(ps, "session_uuid", None) if ps is not None else None
            if uuid or not scanner.requires_session_uuid:
                found[project_ns] = (provider, str(uuid or ""), spawn_ts)
        return found

    def _resolve_jsonl(
        self,
        project_ns: str,
        session_uuid: str,
        provider: str = "claude",
        spawn_ts: float = 0.0,
    ) -> Path | None:
        scanner = history_scanner(provider)
        return (
            scanner.resolve_session(project_ns, session_uuid or None, spawn_ts)
            if scanner is not None
            else None
        )

    def _resolve_codex_binding(
        self, project_ns: str, key: tuple[str, str, float]
    ) -> tuple[Path | None, int]:
        provider, session_uuid, spawn_ts = key
        path = self._resolve_jsonl(project_ns, session_uuid, provider, spawn_ts)
        if path is None:
            return None, 0
        try:
            size = path.stat().st_size
        except OSError:
            return None, 0
        return path, _tail_start_offset(path, size)

    def _resync(self) -> None:
        wanted = self._lead_uuids_by_project()

        for project_ns, key in wanted.items():
            previous = self._session_keys.get(project_ns)
            if previous is not None and previous != key:
                self._pending_session_changes.add(project_ns)
                self._unresolved_at.pop(project_ns, None)
        for gone in set(self._session_keys) - set(wanted):
            self._pending_session_changes.discard(gone)
        for project_ns, (key, lookup) in list(self._codex_bindings.items()):
            if wanted.get(project_ns) != key and (lookup.cancel() or lookup.done()):
                del self._codex_bindings[project_ns]
        self._session_keys = dict(wanted)

        # drop projects that closed, or whose Lead session uuid changed
        # (respawn/resume), or whose provider changed — a stale tail must
        # never keep feeding events from another provider's store.
        for project_ns, tail in list(self._tails.items()):
            w = wanted.get(project_ns)
            if w is None:
                del self._tails[project_ns]
            elif w[0] != tail.provider or w[2] != tail.spawn_ts:
                del self._tails[project_ns]
            elif w[1] and w[1] != tail.session_uuid:
                del self._tails[project_ns]

        # start tailing newly-discovered sessions — a project already
        # tailing its current session under a session-uuid-anchored provider
        # (claude) is left untouched (offset preserved) and — #229 —
        # skipped *before* touching the filesystem at all: the eviction
        # loop just above already deleted any tail whose identity no longer
        # matches `wanted`, so a project_ns still in `self._tails` under
        # such a provider is proof its resolved path can't have changed
        # (`resolve_session` is a pure function of
        # `(project_ns, session_uuid)` for these providers) — no glob
        # needed. Without this, every project got a fresh provider-store
        # glob (recursive stat) on *every* tick of this 200ms QTimer, on the
        # Qt main thread, regardless of whether anything changed — the
        # `_resolve_claude_jsonl_path` stat storm behind the #229 1.5-1.8s
        # SOFT stalls.
        #
        # #234: that proof does NOT extend to a provider with
        # `requires_session_uuid=False` (gemini, codex) — its identity
        # triple's session_uuid is permanently `""`, so it can never be
        # evicted/re-proven by the loop above, yet its resolver can still
        # legitimately re-point to a different file under that unchanged
        # identity (see `_UUIDLESS_RESYNC_THROTTLE_S`). Those stay live,
        # throttled instead of skipped outright.
        #
        # A project whose jsonl hasn't been created/flushed yet (path is
        # still None) simply stays out of `_tails` and is retried here on
        # every call — `_poll_all()` calls `_resync()` on every tick, so a
        # session that resolves late (fresh spawn/resume timing) is picked
        # up on the very next poll instead of only on the next
        # `statusChanged` signal.
        now = time.monotonic()
        for project_ns, (provider, session_uuid, spawn_ts) in wanted.items():
            existing = self._tails.get(project_ns)
            scanner = history_scanner(provider)
            uuidless = scanner is not None and not scanner.requires_session_uuid
            if existing is not None:
                if not uuidless:
                    continue
                last = self._uuidless_resolved_at.get(project_ns, 0.0)
                if now - last < _UUIDLESS_RESYNC_THROTTLE_S:
                    continue
            if existing is None:
                last_miss = self._unresolved_at.get(project_ns)
                if last_miss is not None and now - last_miss < _UNRESOLVED_RETRY_S:
                    continue
            if provider == "codex":
                key = wanted[project_ns]
                pending = self._codex_bindings.get(project_ns)
                if pending is None:
                    lookup = self._tail_io.submit(self._resolve_codex_binding, project_ns, key)
                    self._codex_bindings[project_ns] = (key, lookup)
                else:
                    pending_key, lookup = pending
                    if pending_key != key:
                        continue
                try:
                    path, codex_offset = lookup.result(timeout=_TAIL_IO_WAIT_S)
                except concurrent.futures.TimeoutError:
                    continue
                except (OSError, ValueError, RuntimeError):
                    path, codex_offset = None, 0
                del self._codex_bindings[project_ns]
            else:
                path = self._resolve_jsonl(project_ns, session_uuid, provider, spawn_ts)
            if uuidless:
                self._uuidless_resolved_at[project_ns] = now
            if path is None:
                self._unresolved_at[project_ns] = now
                continue
            self._unresolved_at.pop(project_ns, None)
            if existing is not None and path == existing.path:
                if provider == "opencode":
                    sid = _LAST_OPENCODE_SESSION_BY_PROJECT.get(project_ns, session_uuid)
                    if sid and sid != existing.session_uuid:
                        pass  # session rotated -> recreate tail
                    else:
                        continue
                else:
                    continue
            if provider == "opencode":
                from ..opencode_helper import get_opencode_latest_part_time

                sid = _LAST_OPENCODE_SESSION_BY_PROJECT.get(project_ns, session_uuid)
                offset = get_opencode_latest_part_time(path, sid)
                self._tails[project_ns] = _Tail(
                    path=path,
                    session_uuid=sid,
                    provider=provider,
                    spawn_ts=spawn_ts,
                    offset=offset,
                )
            else:
                if provider == "codex":
                    offset = codex_offset
                else:
                    try:
                        size = path.stat().st_size
                    except OSError:
                        size = 0
                    offset = _tail_start_offset(path, size)
                self._tails[project_ns] = _Tail(
                    path=path,
                    session_uuid=session_uuid,
                    provider=provider,
                    spawn_ts=spawn_ts,
                    offset=offset,
                )
            if project_ns in self._pending_session_changes or existing is not None:
                self._broadcaster.push("session_changed", {"provider": provider}, project_ns)
                self._pending_session_changes.discard(project_ns)

        for gone in set(self._uuidless_resolved_at) - set(wanted):
            del self._uuidless_resolved_at[gone]
        for gone in set(self._unresolved_at) - set(wanted):
            del self._unresolved_at[gone]

    def _emit_lead_working_transitions(self) -> None:
        """Push a 'working' / 'idle' SSE event whenever the Lead pane's own
        working state flips — the same signal the desktop header spinner and
        `/api/activity` read (`pane.state == "working"`).

        The old indicator was driven purely off JSONL tool_use batches, so a
        pure-thinking stretch between two text blocks (which writes no record)
        let the phone's "…" vanish while the Lead was clearly still Honking —
        it looked idle/done. Tying it to the pane's live state keeps "…" up for
        the whole turn and drops it the instant the Lead goes idle."""
        panes_by_project = getattr(self._orch, "_panes_by_project", None)
        if not isinstance(panes_by_project, dict):
            return
        seen: set[str] = set()
        for project_ns, panes in panes_by_project.items():
            pane = panes.get("lead") if isinstance(panes, dict) else None
            working = getattr(pane, "state", None) == "working"
            seen.add(project_ns)
            if working == self._lead_working.get(project_ns, False):
                continue
            self._lead_working[project_ns] = working
            if working:
                self._structured_text_seen.discard(project_ns)
                self._screen_baselines[project_ns] = _pane_screen_lines(pane)
                self._broadcaster.push("working", "", project_ns)
            else:
                if project_ns not in self._structured_text_seen:
                    fallback = _fallback_visible_delta(
                        self._screen_baselines.get(project_ns, []), _pane_screen_lines(pane)
                    )
                    if fallback:
                        self._broadcaster.push("lead", fallback, project_ns)
                self._screen_baselines.pop(project_ns, None)
                self._structured_text_seen.discard(project_ns)
                self._broadcaster.push("idle", "", project_ns)
        for gone in [p for p in self._lead_working if p not in seen]:
            del self._lead_working[gone]
            self._screen_baselines.pop(gone, None)
            self._structured_text_seen.discard(gone)

    # ── incremental tail: read only the delta appended since last poll ──
    def _poll_all(self) -> None:
        self._resync()
        for project_ns, tail in list(self._tails.items()):
            self._poll_one(project_ns, tail)
        self._emit_lead_working_transitions()

    def _poll_one(self, project_ns: str, tail: _Tail) -> None:
        scanner = history_scanner(tail.provider)
        if scanner is None:
            return

        def structured_ask() -> tuple[bool, dict | None]:
            """Return (question history observed, currently pending payload)."""
            if scanner.live_records is None:
                return False, None
            try:
                if tail.provider == "gemini":
                    records = self._agy_question_records_ready(
                        project_ns, tail, scanner.live_records
                    )
                    if records is None:
                        return False, None
                else:
                    records = scanner.live_records(tail.path, project_ns)
            except (OSError, ValueError, TypeError):
                return False, None
            for rec in reversed(records):
                if scanner.live_ask_closed(rec):
                    return True, None
                ask = scanner.live_ask(rec)
                if ask is not None:
                    return True, ask
            return False, None

        def push_structured_ask() -> bool:
            observed, payload = structured_ask()
            if not observed:
                return False
            if payload is None:
                tail.ask_fingerprint = None
                return False
            fingerprint = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            if fingerprint != tail.ask_fingerprint:
                tail.ask_fingerprint = fingerprint
                self._broadcaster.push("blocked_on_picker", payload, project_ns)
            return True

        if tail.provider == "opencode":
            from ..opencode_helper import poll_opencode_delta

            new_offset, events = poll_opencode_delta(
                tail.path,
                tail.session_uuid,
                since_time_ms=tail.offset,
                emitted=tail.emitted_parts,
            )
            if new_offset > tail.offset:
                tail.offset = new_offset
            activity: str | None = None
            ask_payload: dict | None = None
            pushed_text = False
            for ev_type, payload in events:
                if ev_type == "user":
                    self._broadcaster.push("user", payload, project_ns)
                elif ev_type == "lead":
                    joined = str(payload)[:_MAX_EVENT_CHARS]
                    self._broadcaster.push("lead", joined, project_ns)
                    pushed_text = True
                    self._structured_text_seen.add(project_ns)
                    ask_payload = None
                elif ev_type == "working":
                    activity = str(payload)
                elif (
                    ev_type == "blocked_on_picker"
                    and isinstance(payload, dict)
                    and scanner.live_records is None
                ):
                    ask_payload = payload
            # #660: `ask_payload` is already cleared by any reply text that
            # came AFTER it, so a surviving payload is the batch's newest
            # state — push it even when earlier text in the same batch was
            # sent (a Lead that says "4 things to decide" and then opens the
            # picker in one turn lands both in one poll tick).
            if scanner.live_records is not None:
                push_structured_ask()
            elif ask_payload is not None:
                self._broadcaster.push("blocked_on_picker", ask_payload, project_ns)
            elif activity is not None and not pushed_text:
                if not self._lead_working.get(project_ns, False):
                    self._structured_text_seen.discard(project_ns)
                    panes = getattr(self._orch, "_panes_by_project", {}).get(project_ns, {})
                    pane = panes.get("lead") if isinstance(panes, dict) else None
                    self._screen_baselines[project_ns] = _pane_screen_lines(pane)
                self._lead_working[project_ns] = True
                self._broadcaster.push("working", activity, project_ns)
            return

        ready, delta = self._tail_read_ready(project_ns, tail)
        if not ready or delta is None:
            return  # read still in flight (#1005), or the file is unreadable
        chunk = delta
        if not chunk:
            push_structured_ask()
            return
        tail.offset += len(chunk)
        data = tail.partial + chunk
        lines = data.split(b"\n")
        tail.partial = lines.pop()  # last line may be mid-write; hold it back
        activity: str | None = None
        ask_payload: dict | None = None
        pushed_text = False
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            for user_payload in scanner.live_users(rec):
                self._broadcaster.push("user", user_payload, project_ns)
            if scanner.live_ask_closed(rec):
                ask_payload = None  # #717: picker answered/rejected in this batch
            texts = scanner.live_texts(rec)
            if texts:
                joined = "\n".join(texts)[:_MAX_EVENT_CHARS]
                self._broadcaster.push("lead", joined, project_ns)
                pushed_text = True
                self._structured_text_seen.add(project_ns)
                ask_payload = None  # a real reply supersedes any earlier picker
            else:
                # Assistant record with only tool_use/thinking blocks (no reply
                # prose yet) = the Lead is mid-turn, actively working. We never
                # forward the tool junk itself (user asked for text-only), but a
                # coarse activity category ("reading"/"running"/…) lets the PWA
                # show a readable "กำลัง…" status so a long tool-heavy turn
                # doesn't look frozen. Last activity in the batch wins.
                found = scanner.live_activity(rec)
                if found is not None:
                    activity = found
                ask = scanner.live_ask(rec)
                if ask is not None:
                    ask_payload = ask
        # W2a/B2: a real AskUserQuestion picker fired and nothing has answered
        # it yet in this batch — surface the tappable-option payload instead
        # of the phone hanging silently. Takes priority over the generic
        # "working" signal for the same batch (AskUserQuestion's tool_use
        # would otherwise also map to a coarse "working" activity — the
        # picker payload is the more specific, more useful signal).
        # #660: reply text that arrives AFTER the picker clears `ask_payload`
        # above; text that arrived BEFORE it in the same batch must not
        # suppress the picker — that exact ordering ("here are 4 things to
        # decide" + AskUserQuestion in one turn) left the phone with no
        # options and no banner at all.
        if scanner.live_records is not None and push_structured_ask():
            pass
        elif ask_payload is not None:
            self._broadcaster.push("blocked_on_picker", ask_payload, project_ns)
        elif activity is not None and not pushed_text:
            # Only signal "working" when this batch showed activity but
            # produced no reply text — a real text push already tells the
            # PWA to drop the "…".
            # Record this edge as well as sending it. Otherwise tool activity
            # can emit `working` between pane-state polls while the dedupe map
            # remains False; the following idle poll suppresses `idle` and the
            # phone spinner stays up forever.
            if not self._lead_working.get(project_ns, False):
                self._structured_text_seen.discard(project_ns)
                panes = getattr(self._orch, "_panes_by_project", {}).get(project_ns, {})
                pane = panes.get("lead") if isinstance(panes, dict) else None
                self._screen_baselines[project_ns] = _pane_screen_lines(pane)
            self._lead_working[project_ns] = True
            self._broadcaster.push("working", activity, project_ns)

    def _tail_read_ready(self, project_ns: str, tail: _Tail) -> tuple[bool, bytes | None]:
        """``(ready, delta)`` for *tail*: the bytes appended since its offset
        (``b""`` = nothing new, ``None`` = unreadable). ``ready=False`` while
        the worker read hasn't finished — never blocks the tick longer than
        ``_TAIL_IO_WAIT_S`` (#1005)."""
        key = (id(tail), str(tail.path), tail.offset)
        pending = self._tail_reads.get(project_ns)
        if pending is not None and pending[0] == key:
            future = pending[1]
        else:
            try:
                future = self._tail_io.submit(_read_tail_delta, tail.path, tail.offset)
            except RuntimeError:  # pool shut down (stop() raced a last tick)
                return False, None
            self._tail_reads[project_ns] = (key, future)
        try:
            delta = future.result(timeout=_TAIL_IO_WAIT_S)
        except concurrent.futures.TimeoutError:
            return False, None
        except Exception:
            delta = None
        self._tail_reads.pop(project_ns, None)
        return True, delta

    def _agy_question_records_ready(
        self, project_ns: str, tail: _Tail, reader
    ) -> list[dict] | None:
        """Return a completed agy SQLite read, or schedule one without waiting."""
        key = (str(tail.path), tail.session_uuid, tail.spawn_ts, tail.provider)
        pending = self._agy_question_reads.get(project_ns)
        if pending is not None and pending[0] == key:
            thread, result = pending[1], pending[2]
            if thread.is_alive():
                return None
            del self._agy_question_reads[project_ns]
            return result.get("records", [])

        result: dict = {}

        def read() -> None:
            try:
                result["records"] = reader(tail.path, project_ns)
            except (OSError, ValueError, TypeError):
                result["records"] = []

        thread = threading.Thread(target=read, name="agy-question-read", daemon=True)
        self._agy_question_reads[project_ns] = (key, thread, result)
        thread.start()
        return None

    # ── done events ───────────────────────────────────────────────────
    def _on_done(self, project_ns: str, role: str, note: str) -> None:
        # H-A: stamp the event's own project, not whatever project happens
        # to be active right now — `agentDone` fires for every project.
        #
        # LEAD_ONLY_STREAM (2026-07-23): a teammate's `takkub done` is not news
        # on the phone. The user delegated that work; Lead receives the same
        # note as a handoff and folds it into its own reply, which reaches the
        # phone through the JSONL tail below. Pushing both meant every fan-out
        # produced a burst of near-duplicate notifications — the "ขยะ" the
        # directive names. Lead's own done still goes through.
        if _remote_config.LEAD_ONLY_STREAM and role != "lead":
            return
        self._broadcaster.push("done", f"{role}: {note}"[:_MAX_EVENT_CHARS], project_ns)

    # ── report-shared events (#390) ──────────────────────────────────────
    def _on_report_shared(self, project_ns: str, payload: dict) -> None:
        """`Orchestrator.push_report`'s `reportShared` -> SSE `report` event.

        H-A (same as `_on_done` above): stamp the event's own `project_ns`,
        not whatever project happens to be active — `push_report` can be
        called for any open project. `payload` is already the small,
        pre-shaped `{name,url,label,size_bytes,attachment}` dict
        `Orchestrator.push_report` built; forwarded as-is (a structured SSE
        payload, same as `blocked_on_picker`'s dict shape) rather than
        wrapped as text."""
        self._broadcaster.push("report", payload, project_ns)

    def _on_notice(self, project_ns: str, text: str) -> None:
        """#895: cockpit notice about the Lead pane -> SSE `notice` (sys pill)."""
        self._broadcaster.push("notice", text[:_MAX_EVENT_CHARS], project_ns)

    def stop(self) -> None:
        connections = [
            (self._orch.agentDone, self._on_done),
            (self._orch.statusChanged, self._resync),
        ]
        report_shared = getattr(self._orch, "reportShared", None)
        if report_shared is not None:
            connections.append((report_shared, self._on_report_shared))
        auto_deny = getattr(self._orch, "leadAutoDenyNotice", None)
        if auto_deny is not None:
            connections.append((auto_deny, self._on_notice))
        lead_unavailable = getattr(self._orch, "leadUnavailable", None)
        if lead_unavailable is not None:
            connections.append((lead_unavailable, self._on_notice))
        for signal, slot in connections:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._tails.clear()
        self._screen_baselines.clear()
        self._structured_text_seen.clear()
        self._session_keys.clear()
        self._pending_session_changes.clear()
        self._agy_question_reads.clear()
        self._tail_reads.clear()
        self._codex_bindings.clear()
        self._tail_io.shutdown(wait=False, cancel_futures=True)
        self._timer.stop()
