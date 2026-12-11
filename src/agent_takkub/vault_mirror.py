"""Session-note helpers for `takkub done` events (local files only).

1. Junk filters (`_is_junk_note`, `_is_junk_project`) — drop "ok"/"wip"
   stubs and test/scratch project namespaces.
2. Decision-note rendering (`_render_decision_note`) — the markdown body of
   a session log under ``runtime/sessions/``.
3. Local knowledge base (`distill_to_knowledge_base`, #168) — durable facts
   appended to ``runtime/knowledge/<project>.md``.

The module name is historical: it also mirrored these notes into an Obsidian
vault until 2.3.0. That mirror looked for the vault at a path that did not
exist and had written nothing since 2026-08-18, so it was removed
(`docs/audit/2026-12-09-ma-stalls-and-unused-audit.md`). Nothing here reads
or writes a vault any more; an existing vault folder is left untouched.
"""

from __future__ import annotations

import hashlib
import logging
import os
import pathlib
import re
import tempfile
import time
from datetime import datetime

from .config import REPO_ROOT
from .obsidian_metadata import TRUST_AUTO, NoteMetadata
from .project_identity import resolve_project_id

_distill_log = logging.getLogger(__name__)


def _safe_project_id(project: str) -> str:
    """`project_identity.resolve_project_id`, degrading to the raw string
    on an invalid name — canonical-metadata writers must never raise just
    because a caller's project string fails `validate_name`'s stricter
    check; the existing `validate_name` call each writer already makes
    before touching disk is what actually rejects unsafe input."""
    try:
        return resolve_project_id(project)
    except ValueError:
        return project


# Sessions whose `note` matches one of these (case-insensitive, after
# stripping) are treated as no-information events and never reach the
# vault. They still flow through `agentDone` / `_recent_done_events` so
# Lead's inbox + hot.md still surface them — we just don't pollute
# Obsidian with stubs that have no analytical value.
_JUNK_NOTE_EXACT = frozenset(
    {
        "",
        ".",
        "ok",
        "ok.",
        "ok done",
        "done",
        "done.",
        "wip",
        "wip.",
        "appended",
        "yes",
        "no",
        "fixed",
        "all green",
    }
)

# Notes shorter than this (after stripping) are treated as junk even if
# they don't match the exact-junk list. 15 chars is enough for a
# substantive 2-3 word summary like "added /login" but trims one-word
# acknowledgements.
_JUNK_NOTE_MIN_LEN = 15

# Project names matching one of these prefixes are also skipped from
# the vault mirror — typically scratch/test/throwaway workspaces that
# nobody wants in the Obsidian graph.
_JUNK_PROJECT_PREFIXES = ("test", "tmp", "scratch", "playground")


def _is_junk_note(note: str) -> bool:
    """Return True when the takkub-done note is too thin to keep."""
    s = (note or "").strip().lower()
    if s in _JUNK_NOTE_EXACT:
        return True
    return len(s) < _JUNK_NOTE_MIN_LEN


def _is_junk_project(project: str) -> bool:
    """Return True when the project name looks like a scratch workspace."""
    p = (project or "").strip().lower()
    if not p:
        return True
    return any(p.startswith(prefix) for prefix in _JUNK_PROJECT_PREFIXES)


# Strip C0 control bytes (incl. ESC) except TAB/LF, DEL, and 8-bit C1, so an
# agent-authored note can't replay terminal escapes when the vault file is
# `cat`-ed, nor smuggle a CSI/OSC introducer past markdown (sec-w1).
_NOTE_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_NOTE_MAX = 8000
_NOTE_HEADING = re.compile(r"^#{1,2}[ \t]+")
_NOTE_FENCE = re.compile(r"^ {0,3}(```|~~~)")


def _scrub_note(note: str) -> str:
    """Make an agent-authored note safe to write into a vault markdown file:
    strip control/escape bytes, defuse a leading frontmatter delimiter, and cap
    length. A normal note (no control bytes, not starting with ``---``, under
    the cap) is returned identical to ``note.strip()``."""
    text = _NOTE_CONTROL.sub("", note).strip()
    # A leading `---`/`...` line reads as a YAML frontmatter boundary to some
    # Obsidian/Dataview parsers; a zero-width space breaks the delimiter while
    # staying invisible in rendered output.
    if text.startswith("---") or text.startswith("..."):
        text = chr(0x200B) + text
    if len(text) > _NOTE_MAX:
        text = text[:_NOTE_MAX].rstrip() + "\n\n…(note truncated)"
    return text


def _note_section_text(note: str) -> str:
    """Scrubbed note ready to sit under a ``## Note`` heading. #1065: a
    markdown note ("## STATUS" / "## CHANGED", codex's habit) closed the
    section early — every reader stops at the next ``##`` — so in-note h1/h2
    become h3. Lines inside a fenced code block are left alone (a ``# comment``
    in a bash snippet is not a heading)."""
    out, fence = [], ""
    for line in _scrub_note(note).split("\n"):
        m = _NOTE_FENCE.match(line)
        if m:
            if not fence:
                fence = m.group(1)
            elif m.group(1) == fence:
                fence = ""
        elif not fence:
            line = _NOTE_HEADING.sub("### ", line)
        out.append(line)
    return "\n".join(out)


def _render_decision_note(
    project: str,
    role: str,
    note: str,
    now: datetime,
    transcript_path: str | None = None,
    failed: bool = False,
    cancelled: bool = False,
) -> str:
    """Render the markdown body shared by the local session log and the
    vault mirror. Single source of truth so the two copies don't drift.

    Body layout (Obsidian-friendly):
      - YAML frontmatter: role / project / date / tags, plus canonical
        metadata (`knowledge_id` / `project_id` / `source` / `kind` /
        `trust` / `content_hash` / `created_at` / `updated_at` — #365
        phase 8) → enables Dataview queries, `tag:#session` filters, and
        a stable identity independent of the (mutable) `project` display
        string.
      - `[[01-Projects/<project>|<project>]]` backlink in body so the
        graph view clusters each session under its project page.
      - Plain markdown `## Note` block so events.log/hot.md scrapers
        keep working with the existing pattern.
      - Optional `## Transcript` section with a relative path to the raw
        PTY byte-stream file (ANSI included) so the full pane output is
        one `less -R` away.
      - `outcome: failed` frontmatter line when `failed=True` (#448) — a
        `done(failed=True)` report (synthetic boot-timeout included) never
        looks like ordinary finished work to `lead_context._recent_session_brief`,
        which reads this line back and tags the snippet with ❌ instead of
        listing it bare under "recent teammate done". `outcome: cancelled`
        (#1068) marks a task stopped on purpose — neither done nor FAILED.
    """
    iso = now.isoformat(timespec="seconds")
    scrubbed = _note_section_text(note)
    meta = NoteMetadata.new(
        project_id=_safe_project_id(project),
        source="takkub-done",
        kind="session",
        trust=TRUST_AUTO,
        text=scrubbed,
        now=now,
    )
    body = (
        f"---\n"
        f"role: {role}\n"
        f"project: {project}\n"
        f"date: {iso}\n"
        f"tags: [session, {role}, {project}]\n"
        + ("outcome: cancelled\n" if cancelled else "outcome: failed\n" if failed else "")
        + "".join(f"{line}\n" for line in meta.frontmatter_lines())
        + "---\n\n"
        f"# {role} done · {iso}\n\n"
        f"**Role:** {role}\n\n"
        f"## Note\n\n{scrubbed}\n"
    )
    if transcript_path:
        try:
            rel = pathlib.Path(transcript_path).relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel = transcript_path
        body += (
            f"\n## Transcript\n\n"
            f"Raw byte stream (with ANSI): `{rel}`\n\n"
            f"ดูดิบ: `cat {rel}`  \n"
            f"ดูแบบมีสี: `less -R {rel}`\n"
        )
    return body


# ---------------------------------------------------------------------------
# Near-duplicate dedup filter (in-process; resets on cockpit restart)
# ---------------------------------------------------------------------------

# (project, role, md5-of-note) -> when it was last written.
_DEDUP_HASHES: dict[tuple[str, str, str], float] = {}
_DEDUP_WINDOW_S = 120.0


def _is_dedup_note(project: str, role: str, note: str) -> bool:
    """Return True (and swallow) when the identical note was written for the
    same project+role within ``_DEDUP_WINDOW_S`` — prevents rapid-fire duplicate
    done events from creating twin log files.

    #935: this used to key on the first line for the whole process life, and
    the structured report's first line is ``STATUS: done [skill: X]`` — every
    later done of that role+skill lost its report file."""
    h = hashlib.md5(_scrub_note(note).encode()).hexdigest()
    key = (project, role, h)
    now = time.time()
    last = _DEDUP_HASHES.get(key)
    _DEDUP_HASHES[key] = now
    return last is not None and now - last < _DEDUP_WINDOW_S


# Signals indicating a done-note carries durable knowledge (decision rationale,
# bug root-cause, reusable pattern). At least one must appear (case-insensitive)
# for the entry to be distilled into the curated project page.
_DURABLE_SIGNALS: tuple[str, ...] = (
    "fix",
    "bug",
    "root cause",
    "ปัญหา",
    "สาเหตุ",
    "crash",
    "workaround",
    "gotcha",
    "decision",
    "เลือก",
    "เหตุผล",
    "because",
    "เพราะ",
    "เนื่องจาก",
    "approach",
    "tradeoff",
    "pattern",
    "refactor",
    "extract",
    "migrate",
    "migration",
    "architecture",
    "ย้าย",
    "แยก",
    "split",
    "restructure",
    "redesign",
    "issue",
)


def _is_durable_fact(note: str) -> bool:
    """Return True when the note likely carries durable knowledge worth distilling."""
    n = note.lower()
    return any(sig in n for sig in _DURABLE_SIGNALS)


# ---------------------------------------------------------------------------
# Local (non-vault) knowledge base — issue #168
#
# Writes a durable-fact-filtered, scrubbed entry into a cockpit-owned
# file under `runtime/knowledge/<project>.md` unconditionally —
# no per-project setup, works for every provider (the call site is
# orchestrator's `_save_decision_note`, already provider-neutral).
#
# Deliberately narrow: one flat markdown file per project, oldest entries
# dropped first once it grows past a size cap (mirrors role_memory.py's
# curation so this can't silently become the next unbounded-growth token
# sink — see role_memory.py's own comment on why that budget exists). No L2
# archive of trimmed entries (unlike role_memory's #151) — this is meant to
# stay a lightweight recent-knowledge scratchpad, not a durable record; the
# vault mirror (when configured) and `runtime/sessions/` already hold the
# unabridged history.
_KNOWLEDGE_ENV = "TAKKUB_KNOWLEDGE_BASE"
_KNOWLEDGE_DISABLE_VALUES = frozenset({"0", "false", "off", "no"})
_KB_MAX_BYTES = 12_000
_KB_MAX_ENTRIES = 150
_KB_ENTRY_PREFIX = "- `"


def knowledge_base_enabled() -> bool:
    """False iff ``TAKKUB_KNOWLEDGE_BASE`` is explicitly set to an opt-out
    value (0/false/off/no, case-insensitive). Default: enabled."""
    raw = os.environ.get(_KNOWLEDGE_ENV, "").strip().lower()
    return raw not in _KNOWLEDGE_DISABLE_VALUES


def knowledge_base_path(runtime_dir: pathlib.Path, project: str) -> pathlib.Path:
    """The ``runtime/knowledge/<project>.md`` path for *project*.

    Callers must pass an already-validated/sanitized *project* (the same
    ``validate_name``d value used for the sibling ``runtime/sessions/``
    directory) — this does no sanitization of its own.
    """
    return runtime_dir / "knowledge" / f"{project}.md"


def _kb_header(project: str) -> str:
    return (
        f"# {project} — knowledge base\n\n"
        "> Auto-distilled durable facts (fixes / decisions / patterns) from `takkub done` "
        "reports across every role and provider.\n"
        "> Best-effort, size-capped — oldest entries drop first when it grows too large. "
        f"Opt out for this machine: `{_KNOWLEDGE_ENV}=0`.\n\n"
    )


def _cap_knowledge_base(
    text: str, max_bytes: int = _KB_MAX_BYTES, max_entries: int = _KB_MAX_ENTRIES
) -> str:
    """Drop the OLDEST entry lines (topmost ``- `...``` bullets, append order)
    until *text* fits both *max_bytes* and *max_entries*. Header lines (and
    any other non-entry line) are never dropped."""
    lines = text.split("\n")
    header_end = 0
    for i, ln in enumerate(lines):
        if ln.startswith(_KB_ENTRY_PREFIX):
            header_end = i
            break
    else:
        return text  # no entries at all — nothing to cap
    header, entries = lines[:header_end], lines[header_end:]

    def _n_entries() -> int:
        return sum(1 for ln in entries if ln.startswith(_KB_ENTRY_PREFIX))

    def _size() -> int:
        return len("\n".join(header + entries).encode("utf-8"))

    while entries and (_n_entries() > max_entries or _size() > max_bytes):
        entries.pop(0)
    return "\n".join(header + entries)


def distill_to_knowledge_base(
    project: str,
    role: str,
    note: str,
    runtime_dir: pathlib.Path,
    *,
    now: datetime | None = None,
) -> bool:
    """Distill a durable `takkub done` note into the local, vault-free
    ``runtime/knowledge/<project>.md`` knowledge base.

    Reuses the same durable-fact filter and scrubbing as the vault mirror's
    the done note so it only lands here when it carries real
    signal (fix/decision/pattern), never routine status chatter. Idempotent:
    an entry already present verbatim is a no-op, not a duplicate line.

    Best-effort: returns True on a successful write (including the
    idempotent no-op case), False when the note isn't durable, the feature
    is opted out via ``TAKKUB_KNOWLEDGE_BASE=0``, or any I/O error occurs.
    Never raises — must not break the `takkub done` flow it's called from.
    """
    if not knowledge_base_enabled():
        return False
    try:
        if not _is_durable_fact(note):
            return False
        if now is None:
            now = datetime.now()
        iso = now.isoformat(timespec="seconds")
        scrubbed = _scrub_note(note)
        if len(scrubbed) > 300:
            scrubbed = scrubbed[:297] + "..."
        entry = f"{_KB_ENTRY_PREFIX}{iso}` **{role}** — {scrubbed}"

        path = knowledge_base_path(runtime_dir, project)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8") if path.is_file() else _kb_header(project)
        if entry in text:
            return True  # already recorded — idempotent no-op
        text = text.rstrip("\n") + "\n" + entry + "\n"
        text = _cap_knowledge_base(text)

        tmp_path: pathlib.Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as f:
                tmp_path = pathlib.Path(f.name)
                f.write(text)
            os.replace(tmp_path, path)
        except OSError:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        return True
    except Exception as exc:
        _distill_log.warning("knowledge_base_error project=%s role=%s: %r", project, role, exc)
        return False
