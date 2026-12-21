"""api.py — route handlers, the only code that talks to `cli_server` (over
loopback TCP, exactly like `cli.py`) or reads `projects.json` (in-process,
via `config.py`). Runs on the Qt main thread only — `http_server.py`'s
signal bridge marshals every authenticated request here before any of it
executes (§6.4).

Data minimization (§7.3 / finding B2): `pulse` strips the `list` response
down to a bare `{working, total}` count. It never uses `cmd:"status"` and
never lets role/task/transcript text anywhere near the response; `activity`
holds to the same bar, adding only a coarse `state: "working"|"idle"` per
pane. When `config.PULSE_SHOW_TEAM` is off, `pulse` scopes its count down to
the `lead` entry only and `activity` reports an empty `roles` list — the
pre-#200 default (see `remote/config.py`'s `LEAD_ONLY_STREAM`/
`PULSE_SHOW_TEAM` split for why these are two separate flags now).

Multi-project scoping (project picker): `from_project` is threaded through
from the HTTP layer (`http_server.py`'s `_Bridge._resolve_scoped_project`
validates the client-supplied project name against the open tabs before it
ever reaches here). `from_project=None` falls back to cli_server's
documented "falls back to the active project" default — unchanged for
callers that don't pass a project (e.g. tests, or a client that hasn't
picked one yet).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import socket
import time
import uuid
from datetime import datetime
from pathlib import Path

from .. import config as _config
from ..roles import LEAD
from ..worktree_manager import worktree_root
from . import config as _remote_config
from . import notify

_HISTORY_DEFAULT_LIMIT = 200
_HISTORY_MAX_LIMIT = 200
_MAX_REMOTE_IMAGE_BYTES = 8 * 1024 * 1024

_IMAGE_FORMATS = {
    "png": ("png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpeg": ("jpg", lambda data: data.startswith(b"\xff\xd8\xff")),
    "webp": (
        "webp",
        lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    ),
    "gif": ("gif", lambda data: data.startswith((b"GIF87a", b"GIF89a"))),
}

_log = logging.getLogger(__name__)

# Strips C0 control chars (keeps \n) so a caption can never inject a PTY
# control sequence (e.g. \x03/Ctrl+C, ANSI escapes) into lead_say's terminal.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x09\x0b-\x1f]")


def _lead_provider_note(provider: str) -> str | None:
    """Explain a clean empty state when no history scanner is available."""
    if notify.supports_remote_history(provider):
        return None
    return f"Lead provider = {provider} — remote history/session unavailable"


# #192 (remote-blank-output): Thai, user-facing explanation for each
# `notify.lead_mirror_diagnosis` code — the phone must say *why* a chat is
# blank instead of staying silently empty. Data-min: only the provider name
# and an 8-char session id prefix ever reach this text, never a full uuid or
# filesystem path (§7.3 — same bar `notify.py`'s own docstrings hold this
# module to).
def _empty_reason_payload(diagnosis: dict | None) -> dict | None:
    if not diagnosis:
        return None
    code = diagnosis.get("code")
    if code is None:
        return None
    if code == "provider_unsupported":
        provider = diagnosis.get("provider") or "?"
        text = (
            f"Lead pane นี้ใช้ provider {provider} ที่ยังไม่รองรับการมิเรอร์บทสนทนามาที่มือถือ "
            "(#103) — อ่านคำตอบได้ที่เดสก์ท็อปเท่านั้น"
        )
    elif code == "no_session_uuid":
        text = (
            "ยังไม่มี session ที่บันทึกไว้สำหรับ Lead pane นี้ — พิมพ์ข้อความแรกจากเดสก์ท็อปก่อน หรือรอสักครู่แล้วรีเฟรช"
        )
    elif code == "transcript_missing":
        short = diagnosis.get("session_uuid_short")
        suffix = f" (session {short}…)" if short else ""
        text = (
            f"ไม่พบไฟล์บทสนทนาของเซสชันนี้{suffix} — อาจเพิ่งเปิด Lead pane ใหม่ (ไฟล์ยังไม่ถูกสร้าง) "
            "หรือ session ไม่ตรงกับที่ pane จำไว้ (เช่นสั่ง /resume จากเดสก์ท็อป) ลองพิมพ์ข้อความจาก"
            "เดสก์ท็อปอีกครั้ง หรือรีสตาร์ท Lead pane"
        )
    elif code == "transcript_unreadable":
        # #348: file resolved and has content, but zero records parsed out of
        # it — the upstream CLI most likely changed its transcript schema.
        provider = diagnosis.get("provider") or "?"
        short = diagnosis.get("session_uuid_short")
        suffix = f" (session {short}…)" if short else ""
        text = (
            f"อ่านบทสนทนาของ {provider} ไม่ออก{suffix} — ไฟล์มีข้อมูลแต่แยกข้อความไม่ได้เลยสักรายการ "
            "อาจเป็นเพราะ CLI เปลี่ยนรูปแบบไฟล์ ไม่ใช่เพราะยังไม่มีใครคุย ลองอ่านคำตอบที่เดสก์ท็อปแทนไปก่อน"
        )
    else:
        return None
    return {"code": code, "text": text}


def _pulse_project(from_project: str | None) -> str | None:
    """Resolve pulse's implicit active-project scope for provider labeling."""
    if from_project:
        return from_project
    try:
        active, _ = _config.active_project()
    except (OSError, TypeError, ValueError):
        return None
    return active if isinstance(active, str) and active else None


class RemoteApiError(Exception):
    """Carries an HTTP status alongside the message the client should see.

    `reason` (#453) is an optional finer-grained breadcrumb for
    `events.log` only — never surfaced in `msg`/the response body, which
    stays the bare client-facing message it always was."""

    def __init__(self, status: int, msg: str, reason: str | None = None) -> None:
        super().__init__(msg)
        self.status = status
        self.msg = msg
        self.reason = reason


def _lead_frame(orch, payload: dict, timeout: float = 5.0) -> dict:
    """Send `payload` to cli_server over loopback TCP — the same protocol
    `cli.py`'s `_request` uses. Stamps the Lead capability token so
    Lead-guarded cmds (namely `send`) are accepted."""
    token = getattr(orch, "_lead_token", None)
    if not token:
        raise RemoteApiError(500, "lead token unavailable")
    port = _config.read_port()
    if port is None:
        raise RemoteApiError(503, "cockpit not listening")
    payload = {**payload, "auth": token}
    try:
        sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError:
        _log.exception("remote api could not connect to cli_server")
        raise RemoteApiError(503, "cockpit unreachable") from None
    try:
        sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        sock.settimeout(timeout)
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
    except OSError:
        _log.exception("remote api cli_server request failed")
        raise RemoteApiError(503, "cockpit unreachable") from None
    finally:
        sock.close()
    if not buf:
        raise RemoteApiError(502, "no response from cli_server")
    try:
        return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        _log.exception("remote api received an invalid cli_server response")
        raise RemoteApiError(502, "invalid cockpit response") from None


def pulse(orch, from_project: str | None) -> dict:
    """§7.3 / B2: count only — never `cmd:"status"`, never role/task text.

    PULSE_SHOW_TEAM (#200, 2026-08-14) defaults True: `total`/`working` count
    every open pane, not just Lead — the legacy `/api/pulse` route the
    shipped PWA no longer calls (see `app.js`'s `fetchPulse`, which reads
    `/api/activity`) but that stays live and authenticated for any other
    client. When the flag is off, scope the count down to the `lead` entry
    before counting so `total` never reveals team size and `working` never
    reveals teammate activity; `total` is then 1 (Lead open) or 0 (no Lead
    pane for this project), never > 1."""
    provider = notify.lead_provider_name(orch, _pulse_project(from_project))
    resp = _lead_frame(orch, {"cmd": "list", "from": "remote", "from_project": from_project})
    status = resp.get("status") if isinstance(resp, dict) else None
    if not isinstance(status, dict):
        return {"working": 0, "total": 0, "provider": provider}
    if not _remote_config.PULSE_SHOW_TEAM:
        lead_state = status.get(LEAD.name)
        if not isinstance(lead_state, str):
            return {"working": 0, "total": 0, "provider": provider}
        working = 1 if lead_state.startswith("working") else 0
        return {"working": working, "total": 1, "provider": provider}
    working = sum(
        1 for state in status.values() if isinstance(state, str) and state.startswith("working")
    )
    return {"working": working, "total": len(status), "provider": provider}


def _pane_context(pane) -> dict | None:
    """DATA-MIN-safe (§7.3) context-window summary for one pane's `activity`
    entry: numbers + a coarse status tag only, via
    `AgentPaneModel.token_meter_context()` — never task text, cwd, or a raw
    model id/path. `pane.model` exists on both `AgentPane` and
    `HeadlessPane` (#105 Phase A/B), so this works for either build."""
    model = getattr(pane, "model", None)
    getter = getattr(model, "token_meter_context", None)
    if not callable(getter):
        return None
    try:
        return getter()
    except Exception:
        return None


def activity(orch) -> dict:
    """Pulse page (project-grouped open panes). DATA-MIN (§7.3, same bar as
    `pulse`): role + project + state + runtime only — never task text, cwd,
    command, or fine-grained status detail (e.g. "working (stalled 12m)"
    collapses to the same "working"/"idle" the phone gets for everything
    else). Runs inline on the Qt main thread (like `projects`/`lead_history`,
    not `pulse`'s off-thread loopback call) since it reads
    `orch._panes_by_project` directly rather than going through cli_server.

    `pane._working_start` (the same wall-clock the pane header's own
    elapsed-time spinner reads, see `agent_pane.py:set_state`) is the
    "started" timestamp — a pane can be spawned long before it's actually
    given work, so runtime is measured from the current task starting, not
    from spawn. A pane whose state is "working" but has no `_working_start`
    yet (defensive — `set_state` always stamps one, but never fabricate a
    runtime) reports `runtime_sec: 0` rather than being dropped from the
    list — the whole point of #200 is that every open pane shows up.

    Lead is surfaced separately from `roles` (W4): every project with an open
    Lead pane gets a `lead` entry with `state: "working"|"idle"` regardless of
    whether it's currently working, so the phone always shows whether Lead is
    home.

    `roles` covers every other open pane (#200, 2026-08-14) — not just ones
    currently working, so a project with three idle teammates still shows
    three chips, not zero. When `config.PULSE_SHOW_TEAM` is off, `roles` is
    always `[]`: the phone mirrors Lead and nothing else (pre-#200 default).
    The key is still emitted either way — dropping it would break every PWA
    build that reads `p.roles.length`.

    `context` (#103, 2026-08-31): an optional `{prompt, limit, pct, status}`
    block from `_pane_context` — numbers and a coarse status tag
    ("ok"/"unsupported"/"no_data") only, never a raw model id or path
    (DATA-MIN §7.3). Omitted entirely when the pane's provider never armed
    the token meter or no session has resolved yet, same as `roles`/`lead`
    being absent when there's nothing to report."""
    now = time.time()
    show_team = _remote_config.PULSE_SHOW_TEAM
    projects_out: list[dict] = []
    for project_ns, panes in (getattr(orch, "_panes_by_project", None) or {}).items():
        roles: list[dict] = []
        lead_out: dict | None = None
        known_states: dict[str, str] = {}
        for role, pane in panes.items():
            state = getattr(pane, "state", None)
            known_states[role] = state or ""
            working = state == "working"
            started = getattr(pane, "_working_start", None) if working else None
            runtime_sec = max(0, int(now - started)) if started is not None else 0
            state_out = "working" if working else "idle"
            context = _pane_context(pane)
            if role == LEAD.name:
                lead_out = {
                    "state": state_out,
                    "runtime_sec": runtime_sec,
                    "provider": notify.pane_provider_name(orch, project_ns, role, pane),
                }
                if context is not None:
                    lead_out["context"] = context
                continue
            if not show_team:
                continue
            role_out = {
                "role": role,
                "state": state_out,
                "runtime_sec": runtime_sec,
                "provider": notify.pane_provider_name(orch, project_ns, role, pane),
            }
            if context is not None:
                role_out["context"] = context
            roles.append(role_out)
        # #225: `done()` auto-closes its own pane ~2.5s after reporting, well
        # before the done-notice necessarily finishes its trip through the
        # digest/live/durable queues to Lead — a role can vanish from this
        # feed within seconds of finishing while its report is still in
        # flight (minutes, in a draft-hold worst case). `list_status`/
        # `list_status_detailed` already cover this for `takkub list`/
        # `status` (#163's `_pending_notice_roles`), but this endpoint reads
        # `_panes_by_project` directly (see docstring) so it never picked up
        # that fix. Reuse the same helper and fold the pending role in as a
        # coarse "idle" entry — no notice body, no fine-grained detail,
        # matching this endpoint's DATA-MIN contract — so a phone polling
        # this feed doesn't lose track of a role that just finished.
        if show_team:
            pending_fn = getattr(orch, "_pending_notice_roles", None)
            if callable(pending_fn):
                try:
                    pending_roles = pending_fn(project_ns, known_states)
                except Exception:
                    pending_roles = {}
                for role in pending_roles:
                    if role == LEAD.name or role in known_states:
                        continue
                    roles.append(
                        {
                            "role": role,
                            "state": "idle",
                            "runtime_sec": 0,
                            "provider": notify.pane_provider_name(orch, project_ns, role, None),
                        }
                    )
        if roles or lead_out is not None:
            entry: dict = {"project": project_ns, "roles": roles}
            if lead_out is not None:
                entry["lead"] = lead_out
            projects_out.append(entry)
    return {"projects": projects_out}


def lead_say(orch, text: str, from_project: str | None) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before
    this runs). Delivers `text` into the Lead pane the same way a peer
    pane's `takkub send --to lead` would — Lead decides what to do with it.

    Delivery and mirroring are separate concerns (2026-08-13 remote-mirror
    fix): the message above always reaches Lead once `_lead_frame` returns
    ok — cli_server's `send` writes straight into the pane's pty, unrelated
    to whether this provider's replies can be read back. `mirror_supported`
    tells the PWA up front whether it should expect a live reply to ever
    arrive (`notify.supports_remote_history`, same gate `_lead_history`
    already exposes for the one-shot history/session reads) so it can stop
    showing an indefinite "…กำลังทำงาน" spinner for a provider that will
    never produce one, instead of the client discovering this only after a
    blind timeout with no explanation."""
    text = (text or "").strip()
    if not text:
        raise RemoteApiError(400, "empty message")
    resp = _lead_frame(
        orch,
        {"cmd": "send", "to": "lead", "msg": text, "from": "remote", "from_project": from_project},
    )
    if not isinstance(resp, dict) or not resp.get("ok"):
        msg = resp.get("msg") if isinstance(resp, dict) else None
        raise RemoteApiError(502, msg or "send failed")
    provider = notify.lead_provider_name(orch, _pulse_project(from_project))
    return {
        "ok": True,
        "provider": provider,
        "mirror_supported": notify.supports_remote_history(provider),
        "lead_provider_note": _lead_provider_note(provider),
    }


# remote AskUserQuestion fix (docs/audit/2026-08-20-remote-askuserquestion.md,
# multiSelect + per-key pacing proven live 2026-09-18, #660):
#   * single-select question: a bare 1-based digit selects AND advances (or
#     submits outright when it is the only question — no review screen).
#   * multiSelect question: each digit TOGGLES that option (never submits);
#     Right-arrow then moves to the next tab (next question, or the
#     "Review your answers" screen when it was the last one).
#   * the review screen (shown whenever there is >1 question OR any
#     multiSelect question) is confirmed with one Enter ("1. Submit
#     answers" is the default).
#   * keys MUST be written one at a time with a short gap: a single burst
#     write (digit, digit, Right, Enter in one chunk) lost every second key
#     at the terminal (only the first digit toggled, Enter never landed) -
#     proven on Claude Code 2.1.268; 50ms and 120ms gaps both landed every
#     key. Orchestrator.answer_picker paces a list of keys for that reason.
_PICKER_KEY_NEXT_TAB = "\x1b[C"  # Right arrow: multiSelect -> next question / review
_PICKER_KEY_CONFIRM = "\r"
_PICKER_KEY_DOWN = "\x1b[B"
_PICKER_KEY_TOGGLE = " "


def _validated_picker_answers(questions: list[dict], answers: list) -> list[tuple[dict, list[int]]]:
    """Validate the card/store trust boundary before emitting terminal keys."""
    if len(answers) != len(questions):
        raise RemoteApiError(400, "answers count does not match questions")
    validated: list[tuple[dict, list[int]]] = []
    for q, chosen in zip(questions, answers, strict=True):
        options = q.get("options") or []
        multi = bool(q.get("multiSelect"))
        if not isinstance(chosen, list) or not chosen:
            raise RemoteApiError(400, "each question needs at least one selected option")
        if not multi and len(chosen) != 1:
            raise RemoteApiError(400, "each question needs exactly one selected option")
        seen: set[int] = set()
        for idx in chosen:
            if not isinstance(idx, int) or isinstance(idx, bool) or not (0 <= idx < len(options)):
                raise RemoteApiError(400, "invalid option index")
            if idx >= 9:
                raise RemoteApiError(400, "option index out of digit-key range")
            if idx in seen:
                raise RemoteApiError(400, "duplicate option index")
            seen.add(idx)
        validated.append((q, chosen))
    return validated


def _build_picker_key_sequence(questions: list[dict], answers: list) -> list[str]:
    """One terminal key per list element, in press order (see the module
    comment above for the proven semantics of each key)."""
    keys: list[str] = []
    for q, chosen in _validated_picker_answers(questions, answers):
        multi = bool(q.get("multiSelect"))
        for idx in chosen:
            keys.append(str(idx + 1))
        if multi:
            keys.append(_PICKER_KEY_NEXT_TAB)
    if len(questions) > 1 or any(bool(q.get("multiSelect")) for q in questions):
        keys.append(_PICKER_KEY_CONFIRM)  # "Review your answers" -> "1. Submit answers" (default)
    return keys


def _build_agy_picker_key_sequence(questions: list[dict], answers: list) -> list[str]:
    """agy 1.2.9: arrows navigate, Space toggles multi, Enter submits."""
    keys: list[str] = []
    for q, chosen in _validated_picker_answers(questions, answers):
        if q.get("multiSelect"):
            cursor = 0
            for idx in sorted(chosen):
                keys.extend([_PICKER_KEY_DOWN] * (idx - cursor))
                keys.append(_PICKER_KEY_TOGGLE)
                cursor = idx
        else:
            keys.extend([_PICKER_KEY_DOWN] * chosen[0])
        keys.append(_PICKER_KEY_CONFIRM)
    return keys


def _build_picker_key_sequence_for_provider(
    provider: str, questions: list[dict], answers: list
) -> list[str]:
    """Build only key sequences verified against that provider's real TUI."""
    if provider == "claude":
        return _build_picker_key_sequence(questions, answers)
    if provider in {"gemini", "agy"}:
        return _build_agy_picker_key_sequence(questions, answers)
    if provider == "opencode":
        # opencode 1.18.32 was only verified on one single-select question with
        # ↓ + Enter; its footer advertises no digit keys, and multi-select or
        # multi-question pickers were never exercised.
        if len(questions) != 1 or questions[0].get("multiSelect"):
            raise RemoteApiError(409, "only a single single-select opencode picker is verified")
        return _build_agy_picker_key_sequence(questions, answers)
    raise RemoteApiError(409, f"provider {provider} has no verified question picker")


def answer_picker(orch, from_project: str | None, answers: object) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before
    this runs, same as `lead_say`). Answers a live `AskUserQuestion` picker
    by injecting the exact key presses a human would type at the terminal —
    `lead_say`'s plain-text pipeline cannot do this (see the audit doc:
    typed text is silently discarded by the picker, and Enter alone submits
    whatever option was already highlighted, not what the user tapped).

    `answers` is a list of per-question lists of 0-based option indices
    (`state["questions"][i]["options"][j]["index"]`), in the same order the
    picker payload listed the questions — exactly one index for a
    single-select question, one or more for a multiSelect one (#660). Re-derives the
    *current* question/option shape from `notify.current_ask_state` rather
    than trusting whatever the phone cached from the SSE push — the picker
    may have moved on since that push arrived, and this is the guard that
    catches it (409) instead of typing digits into a live chat turn."""
    if not isinstance(answers, list) or not answers:
        raise RemoteApiError(400, "answers must be a non-empty list")
    state = notify.current_ask_state(orch, from_project)
    if state is None:
        raise RemoteApiError(409, "no active picker — it may already be answered on desktop")
    provider = notify.lead_provider_name(orch, _pulse_project(from_project))
    keys = _build_picker_key_sequence_for_provider(provider, state["questions"], answers)
    resp = _lead_frame(
        orch,
        {
            "cmd": "answer-picker",
            "key_sequence": keys,
            "from": "remote",
            "from_project": from_project,
        },
    )
    if not isinstance(resp, dict) or not resp.get("ok"):
        msg = resp.get("msg") if isinstance(resp, dict) else None
        raise RemoteApiError(502, msg or "answer failed")
    return {"ok": True}


# #424 inline image preview on the phone: which on-disk images the Remote may
# serve back. Only raster types the PWA can render inline (SVG is excluded on
# purpose — it can carry active content) and only from roots the cockpit
# already owns: every configured project's Lead cwd, that project's managed
# worktree root (#453 — `--isolation worktree` panes write self-verification
# screenshots there, and #433 makes that the common case for UI work, well
# before the branch merges back into the Lead cwd), plus RUNTIME_DIR (where
# `lead_upload_image` and the export pipeline write). Anything else — even a
# real image — answers 404, indistinguishable from "no such file".
_IMAGE_SUFFIXES = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".webp": "webp",
    ".gif": "gif",
}
_IMAGE_PATH_QUOTES = "\"'`"


_IMAGE_ROOTS_TTL_S = 60.0
_image_roots_cache: tuple[float, tuple[str, ...], list[Path]] | None = None


def _image_roots() -> list[Path]:
    """Allowed roots, cached for a minute per project list: resolving two
    paths for every project on each `/api/image` request stalled the Qt
    thread for seconds at a time (installed log 2026-12-19..21: 45 stalls,
    ~170 s)."""
    global _image_roots_cache
    names = (str(_config.RUNTIME_DIR), *_config.list_project_names())
    cached = _image_roots_cache
    now = time.monotonic()
    if cached is not None and cached[1] == names and now - cached[0] < _IMAGE_ROOTS_TTL_S:
        return list(cached[2])
    roots = _resolve_image_roots(names[1:])
    _image_roots_cache = (now, names, roots)
    return list(roots)


def _resolve_image_roots(names: tuple[str, ...]) -> list[Path]:
    roots: list[Path] = []
    try:
        roots.append(_config.RUNTIME_DIR.resolve())
    except OSError:
        pass
    for name in names:
        cwd = _config.lead_cwd(name)
        if cwd:
            try:
                roots.append(Path(cwd).resolve())
            except OSError:
                pass
        try:
            roots.append(worktree_root(name))
        except OSError:
            pass
    return roots


def _relative_image_bases(project: object) -> list[Path]:
    """Ordered directories a *relative* image path may be rooted at (#453):
    the named project's Lead cwd, then each of its active isolated worktree
    checkouts (newest-looking name last is fine — every candidate is tried),
    then RUNTIME_DIR for a `runtime/exports/...`-relative reference. Returns
    plain, unresolved paths; the caller resolves and root-checks each one."""
    bases: list[Path] = []
    project_ns = project if isinstance(project, str) else None
    if project_ns:
        cwd = _config.lead_cwd(project_ns)
        if cwd:
            bases.append(Path(cwd))
        try:
            bases.extend(p for p in worktree_root(project_ns).iterdir() if p.is_dir())
        except OSError:
            pass
    bases.append(_config.RUNTIME_DIR)
    return bases


def lead_image_path(project: object, path: object) -> dict:
    """View-mode safe (read-only). Validate an image path that appeared in a
    Lead message so the HTTP layer can stream the file to the phone
    (`/api/image`). Runs on the Qt main thread because the project→cwd map
    lives in `projects.json` (H2 cross-thread rule, same as `projects()`);
    the actual file read happens back on the HTTP worker thread.

    Every rejection is a bare 404 (§7.5): a bearer holder must not be able
    to probe the workstation's filesystem for existence of arbitrary files.
    A relative path is tried against each of `_relative_image_bases`, in
    order, stopping at the first candidate that both exists and resolves
    under an allowed root (`RemoteApiError.reason` records which check
    actually failed, for `events.log` only — the response body never
    changes)."""
    if not isinstance(path, str) or not path.strip() or len(path) > 1024:
        raise RemoteApiError(404, "not found", reason="not_found")
    raw = path.strip().strip(_IMAGE_PATH_QUOTES)
    if not raw or "\x00" in raw:
        raise RemoteApiError(404, "not found", reason="not_found")
    candidate = Path(raw)
    fmt = _IMAGE_SUFFIXES.get(candidate.suffix.lower())
    if fmt is None:
        raise RemoteApiError(404, "not found", reason="bad_suffix")
    if candidate.is_absolute():
        attempts = [candidate]
    else:
        attempts = [base / candidate for base in _relative_image_bases(project)]
    roots = _image_roots()
    resolved: Path | None = None
    escaped = False
    for attempt in attempts:
        try:
            hit = attempt.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not hit.is_file():
            continue
        if any(root == hit or root in hit.parents for root in roots):
            resolved = hit
            break
        escaped = True
    if resolved is None:
        raise RemoteApiError(404, "not found", reason="not_under_root" if escaped else "not_found")
    try:
        size = resolved.stat().st_size
        with resolved.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        raise RemoteApiError(404, "not found", reason="not_found") from None
    if size == 0 or size > _MAX_REMOTE_IMAGE_BYTES:
        raise RemoteApiError(404, "not found", reason="not_found")
    _, matches_magic = _IMAGE_FORMATS[fmt]
    if not matches_magic(head):
        raise RemoteApiError(404, "not found", reason="bad_magic")
    return {"ok": True, "path": str(resolved), "mime": f"image/{fmt}", "size": size}


def lead_upload_image(
    orch,
    data_url: object,
    filename: object,
    caption: object,
    from_project: str | None,
) -> dict:
    """Persist one mobile image in the project's central artifacts directory
    and tell Lead its exact local path. All providers receive the same plain
    text path, so their native image-reading tools can inspect it without a
    provider-specific upload protocol.

    The client-supplied filename is display-only. Storage uses a random name,
    and MIME is verified against magic bytes before anything is written.
    """
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        raise RemoteApiError(400, "invalid image")
    header, separator, encoded = data_url.partition(",")
    if not separator or not header.endswith(";base64"):
        raise RemoteApiError(400, "invalid image")
    mime_subtype = header.removeprefix("data:image/").removesuffix(";base64").lower()
    image_format = _IMAGE_FORMATS.get(mime_subtype)
    if image_format is None:
        raise RemoteApiError(400, "unsupported image type")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise RemoteApiError(400, "invalid image") from None
    if not image_bytes:
        raise RemoteApiError(400, "empty image")
    if len(image_bytes) > _MAX_REMOTE_IMAGE_BYTES:
        raise RemoteApiError(413, "image too large")
    extension, matches_magic = image_format
    if not matches_magic(image_bytes):
        raise RemoteApiError(400, "image content does not match type")

    try:
        project_ns = _config.validate_name(from_project or "default", "project")
    except ValueError:
        raise RemoteApiError(400, "invalid project") from None
    today = datetime.now().strftime("%Y-%m-%d")
    runtime_root = _config.RUNTIME_DIR.resolve()
    screenshots = (_config.RUNTIME_DIR / "exports" / today / project_ns / "screenshots").resolve()
    if runtime_root not in screenshots.parents:
        raise RemoteApiError(400, "invalid project")
    try:
        screenshots.mkdir(parents=True, exist_ok=True)
        image_path = screenshots / f"remote-{uuid.uuid4().hex}.{extension}"
        image_path.write_bytes(image_bytes)
    except OSError as exc:
        _log.warning("could not save remote image: %s", exc)
        raise RemoteApiError(500, "could not save image") from None

    display_name = Path(filename).name[:120] if isinstance(filename, str) else "image"
    clean_caption = (
        _CONTROL_CHARS_RE.sub("", caption).strip()[:2000] if isinstance(caption, str) else ""
    )
    message = f'[remote → lead] แนบรูปจาก mobile ให้เปิดดูจากไฟล์นี้: "{image_path}"'
    if clean_caption:
        message += f"\nข้อความประกอบ: {clean_caption}"
    try:
        say_result = lead_say(orch, message, project_ns)
    except Exception:
        try:
            image_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {
        "ok": True,
        "name": display_name or "image",
        "mirror_supported": say_result.get("mirror_supported"),
        "lead_provider_note": say_result.get("lead_provider_note"),
    }


def open_project(orch, project: object) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before
    this runs, same as `lead_say`). Validates `project` against
    `projects.json` before ever touching main_window — a non-string or
    unlisted name is rejected outright, never opened blind from client
    input. Already-open is a no-op (idempotent — the picker may retry).

    Reaches main_window dynamically via `orch.parent()` — the Qt parent
    `main_window.py` passes to `Orchestrator(self)` at construction — so
    this module never needs a static import of `main_window` (bolt-on
    isolation, X-check C2/U5)."""
    if not isinstance(project, str) or project not in _config.list_project_names():
        raise RemoteApiError(400, "unknown project")
    if project in _config.get_open_tabs():
        return {"ok": True, "project": project}
    open_tab = getattr(orch.parent(), "_open_project_tab", None)
    if open_tab is None:
        raise RemoteApiError(500, "cannot reach main window")
    open_tab(project)
    if project not in _config.get_open_tabs():
        # `_open_project_tab` skips silently if the project's folder is
        # missing on disk (status-bar message only) — surface that here
        # as a real error instead of a false "ok".
        raise RemoteApiError(409, "project could not be opened")
    return {"ok": True, "project": project}


def close_project(orch, project: object) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before
    this runs, same as `open_project`). Validates `project` against
    `projects.json` before touching main_window. Already-closed is a
    no-op (idempotent — the phone may retry). Delegates to
    `MainWindow._close_project_tab(project, confirm=False)` — the same
    teardown the desktop close-tab path uses, minus the Qt confirm dialog
    (the phone confirms on its own side, e.g. a tap-to-confirm sheet,
    before ever calling in)."""
    if not isinstance(project, str) or project not in _config.list_project_names():
        raise RemoteApiError(400, "unknown project")
    if project not in _config.get_open_tabs():
        return {"ok": True, "project": project}
    close_tab = getattr(orch.parent(), "_close_project_tab", None)
    if close_tab is None:
        raise RemoteApiError(500, "cannot reach main window")
    ok, msg = close_tab(project, confirm=False)
    if not ok:
        raise RemoteApiError(409, msg or "project could not be closed")
    return {"ok": True, "project": project}


def team_preset_status(orch, project: object) -> dict:
    """GET /api/team-preset — view-mode safe (read-only), same bar as
    `activity`/`lead_history`: the project's STANDING preset (what Settings'
    team-size cards / this same endpoint's POST would write), any active
    per-task override, and the 4 quick-pick options with their Thai
    label/description/pane-count (`team_preset.QUICK_PRESET_IDS`) so the
    phone never needs its own copy of that copy."""
    from .. import team_preset

    project_ns = orch._resolve_project(project if isinstance(project, str) else None)
    standing_id = team_preset.current_preset_id(project_ns)
    override_id = team_preset.active_override(project_ns)
    effective = team_preset.current(project_ns)
    return {
        "project": project_ns,
        "preset": standing_id,
        "preset_label": team_preset.label(standing_id),
        "override": override_id,
        "override_label": team_preset.label(override_id) if override_id else None,
        "effective": effective["preset"],
        "effective_label": team_preset.label(effective["preset"]),
        "verify": team_preset.verify_mode(effective),
        "lead_may_implement": effective["lead_may_implement"],
        "options": [
            {
                "id": pid,
                "label": team_preset.label(pid),
                "desc": team_preset.description(pid),
                "pane_note": team_preset.pane_note(pid),
            }
            for pid in team_preset.QUICK_PRESET_IDS
        ],
    }


def team_preset_set(orch, project: object, preset_id: object) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before
    this runs, same as `open_project`/`lead_say`). Sets the project's
    STANDING preset — mirrors the status-bar chip's quick menu and
    Settings' team-size cards, never a per-task `--team` override (that flag
    stays CLI-only, #512 item 4). `orch.set_team_preset` handles the
    Lead-pane broadcast + `teamPresetChanged` signal itself."""
    from .. import team_preset

    if not isinstance(preset_id, str) or preset_id not in team_preset.QUICK_PRESET_IDS:
        raise RemoteApiError(400, "invalid team preset")
    project_ns = orch._resolve_project(project if isinstance(project, str) else None)
    ok, msg = orch.set_team_preset(preset_id, project_ns)
    if not ok:
        raise RemoteApiError(400, msg)
    return team_preset_status(orch, project_ns)


def lead_history(orch, project_ns: str, limit: object = None) -> dict:
    """View-mode safe (read-only) — lets the PWA repopulate its chat log on
    connect/reconnect/project-switch instead of showing a blank screen for
    whatever happened while no SSE client was registered (`notify.py`'s live
    tail only ever reaches currently-connected clients). Reuses `notify.py`'s
    uuid→jsonl resolution and assistant-text extraction so this and the live
    tail can never disagree on what counts as a reply. Also surfaces
    user-typed turns (`kind: "me"`) interleaved in JSONL order, so a
    tab-switch/reconnect repopulates both sides of the conversation instead
    of only the Lead's."""
    try:
        limit = int(limit) if limit is not None else _HISTORY_DEFAULT_LIMIT
    except (TypeError, ValueError):
        limit = _HISTORY_DEFAULT_LIMIT
    limit = max(1, min(limit, _HISTORY_MAX_LIMIT))
    provider, messages = notify.lead_history_snapshot(orch, project_ns, limit)
    panes = getattr(orch, "_panes_by_project", None)
    project_panes = panes.get(project_ns) if isinstance(panes, dict) else None
    lead_pane = project_panes.get("lead") if isinstance(project_panes, dict) else None
    working = getattr(lead_pane, "state", None) == "working"
    # #192: an empty history is ambiguous on its own (genuinely no messages
    # yet vs. provider gap vs. session drift) — classify it only when it's
    # actually empty, so a normal populated chat never pays this extra cost.
    empty_reason = (
        _empty_reason_payload(notify.lead_mirror_diagnosis(orch, project_ns))
        if not messages
        else None
    )
    from .. import user_profile

    account = user_profile.profile_for(project_ns, provider)
    return {
        "project": project_ns,
        "provider": provider,
        "account": account,
        "messages": messages,
        "working": working,
        "lead_provider_note": _lead_provider_note(provider),
        "empty_reason": empty_reason,
    }


_SESSIONS_MAX_LIMIT = 20


def lead_sessions(orch, project_ns: str, limit: object = None, provider: str | None = None) -> dict:
    """View-mode safe (read-only) — W3 resume/session picker. Lists recent
    Lead sessions for `project_ns`'s cwd so the phone can resume a closed or
    crashed Lead without the desktop cockpit's help. Data-min per
    `notify.list_recent_lead_sessions`: `{uuid, mtime, preview}` only."""
    try:
        limit = int(limit) if limit is not None else notify._SESSION_LIST_DEFAULT_LIMIT
    except (TypeError, ValueError):
        limit = notify._SESSION_LIST_DEFAULT_LIMIT
    limit = max(1, min(limit, _SESSIONS_MAX_LIMIT))
    if provider is None:
        provider, sessions = notify.lead_sessions_snapshot(orch, project_ns, limit)
    else:
        # #999: provider resolved by the caller on the Qt thread — this half
        # is pure transcript-store reads and runs off it.
        sessions = notify.list_recent_lead_sessions(project_ns, limit, provider=provider)
    return {
        "project": project_ns,
        "provider": provider,
        "sessions": sessions,
        "lead_provider_note": _lead_provider_note(provider),
    }


def resume_lead(orch, project: object, session_uuid: object) -> dict:
    """control-mode only (enforced by the HTTP handler's mode gate before this
    runs, same as `open_project`/`close_project`). Terminates the project's
    current Lead pane (same lifecycle `close_project` uses — protected-pane
    force-close) then respawns Lead with the active provider's resume flag.

    `session_uuid`/cwd match is prevalidated here (provider-specific local
    transcript lookup)
    BEFORE `orch.close()` runs, and re-checked again inside `spawn()` itself
    as defense in depth — prevalidating means a forged/mismatched uuid never
    tears down the live Lead pane in the first place (previously the mismatch
    was only caught inside `spawn()`, by which point `close()` had already
    run — leaving the project with no Lead pane at all and a rejected
    resume).

    Multi-provider note (#101): resume is capability-gated through
    ``ProviderSpec.supports_resume``. Claude uses ``--resume`` and Gemini/agy
    uses ``--conversation``; providers without a verified store+flag get a
    clear 409 before the live pane is touched."""
    if not isinstance(project, str) or project not in _config.list_project_names():
        raise RemoteApiError(400, "unknown project")
    if project not in _config.get_open_tabs():
        raise RemoteApiError(409, "project not open")
    from ..provider_config import effective_provider_for, lead_missing_capability

    missing_provider = lead_missing_capability("supports_resume", project)
    if missing_provider is not None:
        raise RemoteApiError(
            409, f"resume unavailable — Lead provider = {missing_provider} (ไม่รองรับ --resume)"
        )
    if not isinstance(session_uuid, str) or not session_uuid.strip():
        raise RemoteApiError(400, "missing session_uuid")
    session_uuid = session_uuid.strip()
    cwd = _config.lead_cwd(project)
    if not cwd:
        raise RemoteApiError(409, "project has no lead cwd")
    provider = effective_provider_for("lead", project)
    from ..spawn_engine import _resume_uuid_matches_provider_cwd

    if not _resume_uuid_matches_provider_cwd(project, provider, session_uuid, cwd):
        raise RemoteApiError(409, "resume_uuid does not match cwd")
    # Snapshot the exact selected transcript before pane replacement. The
    # response lets Mobile paint it immediately instead of racing notifier
    # resync + a separate history request after the desktop already resumed.
    resume_messages = notify.read_resume_session_messages(
        project, provider, session_uuid, _HISTORY_MAX_LIMIT
    )
    orch.close(LEAD.name, project=project, force=True, reason="remote resume")
    ok, msg = orch.spawn(LEAD.name, cwd=cwd, project=project, resume_uuid=session_uuid)
    if not ok:
        raise RemoteApiError(409, msg or "resume failed")
    return {
        "ok": True,
        "project": project,
        "provider": provider,
        "messages": resume_messages,
    }


def _update_host():
    """The desktop main window, which owns the npm update check and install
    (`update_panel.MainWindowUpdateMixin`). None in a headless cockpit."""
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        for widget in app.topLevelWidgets() if app is not None else ():
            if hasattr(widget, "_start_npm_update_install"):
                return widget
    except Exception:
        pass
    return None


def _version_key(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:4])


def update_status() -> dict:
    """View-mode safe (read-only): what the desktop update chip already knows.
    Reads the main window's cached registry check — a phone poll never runs
    `npm view` itself. `supported` is False on a git checkout (its update is
    a `git pull` with local-edit prompts, desktop only)."""
    from .. import __version__

    host = _update_host()
    cache = getattr(host, "_npm_update_cache", None) or {}
    latest = str(cache.get("latest") or "")
    supported = host is not None and _config.is_installed_package()
    return {
        "ok": True,
        "current": __version__,
        "latest": latest,
        "supported": supported,
        "available": supported
        and bool(latest)
        and _version_key(latest) > _version_key(__version__),
        "busy": bool(getattr(host, "_remote_update_busy", False)),
        "error": str(getattr(host, "_remote_update_error", "") or ""),
    }


def update_start() -> dict:
    """control-mode only (enforced by the HTTP handler). Starts the same
    `npm install -g` + automatic restart the desktop button runs, without the
    desktop confirmation dialog: the phone already asked. A failure is
    reported through `update_status().error`, never a modal on the desktop."""
    status = update_status()
    if not status["supported"]:
        raise RemoteApiError(400, "อัปเดตจากมือถือได้เฉพาะ cockpit ที่ติดตั้งผ่าน npm")
    if status["busy"]:
        raise RemoteApiError(409, "กำลังอัปเดตอยู่แล้ว")
    if not status["available"]:
        raise RemoteApiError(400, "ไม่มีเวอร์ชันใหม่ให้อัปเดต")
    _update_host()._start_npm_update_install(status["latest"], quiet=True)
    return {**status, "busy": True, "error": ""}


def usage() -> dict:
    """View-mode safe (read-only). Per the provider-usage design doc §4:
    remote must NEVER trigger a live provider fetch — a phone poll would
    otherwise become an extra rate-limit hit against a provider's endpoint.
    Reads `provider_usage.get_store()`'s cache only; the store's own
    background thread does the actual fetching. A provider with no cache
    entry yet (first request since cockpit start, before its first
    background fetch completes) reports `status: "loading"` here instead of
    this handler fetching it inline."""
    from .. import __version__, provider_usage

    # One row per account, grouped by provider — the same rows the desktop
    # meter shows (a second Codex/Claude account used to be missing here).
    rows, _hidden = provider_usage.split_visible(
        provider_usage.display_rows(provider_usage.get_store())
    )
    providers = [provider_usage.usage_to_dict(row) for row in rows]
    # #192: the phone had no way to tell whether it was talking to an old
    # cockpit build that predates a mirror-diagnostics fix — this rides
    # along on the endpoint the PWA already polls every USAGE_POLL_MS tick,
    # no new round trip.
    return {"providers": providers, "cockpit_version": __version__}


def usage_history(days: str | int | None, month: str | None, provider: str | None) -> dict:
    """View-mode safe (read-only, #507/H1/H2 hardening 2026-09-07). Reads
    whatever `usage_ledger` already has on disk — like `usage()` above,
    this must NEVER trigger the expensive transcript import, and (H1) must
    never write/prune the ledger either: `refresh=False` skips
    `rollup_daily`'s write+prune, so a view-mode GET is a pure read no
    matter what `provider`/`month` a client sends. `provider` itself is
    validated inside `usage_ledger._all_accounts` against a static
    allowlist — an unrecognized value (e.g. `../outside`, an absolute
    path) yields an empty result instead of ever being joined onto the
    ledger root. `days` is clamped (L7) instead of being able to raise
    inside `date.fromordinal` on an absurd value.
    """
    from .. import usage_ledger

    try:
        days_int = int(days) if days not in (None, "") else None
    except (TypeError, ValueError):
        days_int = None
    if days_int is not None:
        days_int = max(1, min(days_int, usage_ledger._MAX_DAYS))
    result = usage_ledger.query_usage(
        days=days_int, month=(month or None), provider=(provider or None), refresh=False
    )
    result["daily_series"] = usage_ledger.daily_series(provider or None, days=14, refresh=False)
    return result


def projects(from_project: str | None, mode: str = "view") -> dict:
    """View-mode. In-process, no loopback: reads the same `projects.json`
    the desktop UI reads. Safe from the H2 cross-thread race because this
    only ever runs on the Qt main thread (the same thread that writes the
    file on tab switch/import).

    M-3/M-1 contract: `mode` rides along in the same response (the PWA has
    no dedicated mode endpoint), and each project is `{name, active, path}`
    — not a bare string — so the frontend can render the active-project tag
    and the real working directory without a second lookup. `path` is the
    project's Lead cwd (`config.lead_cwd`, same resolution main_window uses
    to spawn Lead) — empty string if the project has no configured paths."""
    active, _ = _config.active_project()
    return {
        "projects": [
            {"name": n, "active": n == active, "path": _config.lead_cwd(n) or ""}
            for n in _config.list_project_names()
        ],
        "mode": mode,
        "open_tabs": _config.get_open_tabs(),
    }
