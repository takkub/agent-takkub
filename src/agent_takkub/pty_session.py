"""PTY session: pywinpty + pyte screen model.

A PtySession owns:
  - a pywinpty PtyProcess running `claude.exe` (or any command)
  - a background QThread reading bytes from the pty
  - a pyte.Screen for ANSI parsing
  - signals: outputUpdated (whenever pyte screen changes), processExited

The terminal widget consumes the screen state, the orchestrator triggers writes.
"""

from __future__ import annotations

import functools
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import weakref
from collections import deque, namedtuple
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import IntEnum

import pyte
from PyQt6.QtCore import QCoreApplication, QObject, QThread, QTimer, pyqtSignal
from wcwidth import wcwidth

from ._pty_backend import spawn_pty_bounded
from ._win_console import hide_hwnds, hide_own_console_windows, snapshot_console_hwnds
from .job_object_manager import JobObjectManager
from .provider_spec import (
    AUTH_TRANSIENT_GRACE_SEC,
    PROVIDER_REGISTRY,
    account_pending_markers_for,
    auth_error_markers_for,
    auth_transient_markers_for,
    quota_markers_for,
    tool_running_markers_for,
)
from .provider_spec import GENERIC_QUOTA_MARKERS as _DEFAULT_RATE_LIMIT_MARKERS
from .provider_spec import READY_BLOCKER_NEUTRALIZERS as _READY_BLOCKER_NEUTRALIZERS
from .provider_spec import READY_HARD_BLOCKERS as _READY_HARD_BLOCKERS
from .provider_spec import READY_RULES as _READY_RULES

# CREATE_NO_WINDOW so the helper taskkill doesn't flash a console window.
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_log = logging.getLogger(__name__)

# Long-lived machine services and their helpers can be launched from an agent
# pane (for example, Docker Desktop on Windows). They must outlive the pane.
_PROTECTED_TREE_NAMES = frozenset(
    {
        "docker desktop.exe",
        "com.docker.backend.exe",
        "com.docker.service",
        "com.docker.service.exe",
        "com.docker.proxy.exe",
        "com.docker.build.exe",
        "com.docker.dev-envs.exe",
        "com.docker.vpnkit.exe",
        "vpnkit.exe",
        "docker.exe",
    }
)


def _protected_job_pids(job: JobObjectManager) -> set[int]:
    """Members of the pane's job that must outlive the pane (#980).

    Every process a pane launches inherits the pane's kill-on-close Job Object
    — including Docker Desktop started detached (`start` / Start-Process) whose
    launching shell already exited, so the `_tree_kill` walk never sees it.
    A member is protected when it, or any ancestor, has a protected name.
    """
    members = job.member_pids()
    if not members:
        return set()
    try:
        import psutil
    except Exception:
        return set()
    protected: set[int] = set()
    for pid in members:
        try:
            proc = psutil.Process(pid)
            chain = [proc, *proc.parents()]
            if any(p.name().casefold() in _PROTECTED_TREE_NAMES for p in chain):
                protected.add(pid)
        except Exception:
            continue
    return protected


def _close_pane_job(job: JobObjectManager) -> None:
    """Close the pane job, sparing protected machine services (#980)."""
    try:
        spare = _protected_job_pids(job)
    except Exception:
        spare = set()
    if spare:
        _log.info("pane job close: sparing protected pids %s", sorted(spare))
    job.close_sparing(spare)


# Bound on the native pty-constructor call itself (issue #139): a wedged
# pywinpty/ptyprocess spawn once blocked the Qt main thread — and the
# spawn-in-progress FIFO arbiter behind it (spawn_engine.py) — for 47+
# minutes with no way to recover. The native call normally completes in well
# under a second (it just creates a process handle); anything past this is
# already pathological. Overrideable for slow/loaded CI hardware.
PTY_SPAWN_TIMEOUT_SEC = float(os.environ.get("TAKKUB_PTY_SPAWN_TIMEOUT_SEC", "30"))
PTY_WRITER_QUEUE_MAX = max(16, int(os.environ.get("TAKKUB_PTY_WRITER_QUEUE_MAX", "128")))
PTY_WRITER_CONTROL_RESERVE = max(
    1, min(PTY_WRITER_QUEUE_MAX // 2, int(os.environ.get("TAKKUB_PTY_CONTROL_RESERVE", "8")))
)
PTY_BATCH_MS = max(10, int(os.environ.get("TAKKUB_PTY_BATCH_MS", "50")))
PTY_BATCH_BYTES = max(4096, int(os.environ.get("TAKKUB_PTY_BATCH_BYTES", str(64 * 1024))))
TRANSCRIPT_FLUSH_MS = max(25, int(os.environ.get("TAKKUB_TRANSCRIPT_FLUSH_MS", "200")))
TRANSCRIPT_FLUSH_BYTES = max(
    4096, int(os.environ.get("TAKKUB_TRANSCRIPT_FLUSH_BYTES", str(64 * 1024)))
)
# #627: per-transcript-file ceiling (bytes actually persisted). A pane wedged
# in a screen repaint loop (a provider re-drawing the same static frame, or a
# spinner that never settles) would otherwise balloon `*.transcript.log` for
# hours/days until disk_usage's prune catches it by age. Once the ceiling is
# reached the writer stops persisting further frames and fires one
# `transcript_size_capped` event; the file is left readable for `takkub tail`
# and `_extract_transcript_lines`. Best-effort against a runaway only — a
# genuinely chatty (but sane) session stays far below this.
_TRANSCRIPT_MAX_BYTES = max(
    1 << 20, int(os.environ.get("TAKKUB_TRANSCRIPT_MAX_BYTES", str(32 * 1024 * 1024)))
)
# #627: how many of the most-recent frame fingerprints to keep for duplicate
# detection. A repaint loop re-emits the same *frame* (identical bytes) many
# times a second — cutting byte-identical repeats within this window is what
# keeps the file at content size instead of repaint size. 8 is small enough
# to be branch-cheap and catch both a straight repaint and a short
# A-B-A-B alternation.
_TRANSCRIPT_DEDUP_FRAMES = max(2, int(os.environ.get("TAKKUB_TRANSCRIPT_DEDUP_FRAMES", "8")))


def _transcript_event(event: str, **details) -> None:
    """Fire an audit `events.log` line from the transcript writer (reader
    thread, best-effort — never raises so a cap event can't kill the PTY
    reader). Lazy-imports orchestrator_text so this low-level module stays
    importable standalone (tests build sessions via __new__ without ever
    loading the orchestrator)."""
    try:
        from .orchestrator_text import _log_event

        _log_event(event, **details)
    except Exception:
        pass


def _redact_transcript_chunk(data: bytes, pairs) -> bytes:
    """Scrub secret values out of one persisted transcript chunk (#853).

    surrogateescape keeps the round trip byte-exact for a chunk that splits a
    multi-byte character. A value split across two chunks is not caught —
    PTY output almost always arrives a line at a time, so that is the gap."""
    from .secret_redact import redact_known_values

    text = data.decode("utf-8", "surrogateescape")
    out = redact_known_values(text, list(pairs))
    return data if out is text else out.encode("utf-8", "surrogateescape")


_CUP_OR_ED_RE = re.compile(rb"(\x1b\[(\d+);(\d+)[Hf]|\x1b\[[23]J)")


def _normalize_pty_transcript_chunk(data: bytes, last_row: list[int]) -> bytes:
    """Normalize raw PTY stream by injecting newlines on cursor repositioning (#801).

    Full-screen TUI apps (e.g. Codex) repaint via absolute cursor moves
    (ESC [ row; col H) without emitting \\n or \\r\\n. This causes PowerShell
    Get-Content -Tail to hang trying to read an entire 1MB single-line stream.
    Injecting newlines between row transitions ensures standard lines while preserving
    identical terminal emulator rendering.
    """
    if b"\n" in data or b"\x1b[" not in data:
        return data

    def _repl(m: re.Match) -> bytes:
        seq = m.group(0)
        if b"J" in seq:
            last_row[0] = 0
            return b"\n" + seq
        r = int(m.group(2))
        if r != last_row[0] and last_row[0] != 0:
            last_row[0] = r
            return b"\n" + seq
        last_row[0] = r
        return seq

    return _CUP_OR_ED_RE.sub(_repl, data)


_DimChar = namedtuple(
    "_DimChar",
    (*pyte.screens.Char._fields, "dim"),
    defaults=(*pyte.screens.Char._field_defaults.values(), False),
)


def _sgr_dim_after(dim: bool, attrs: tuple[int, ...]) -> bool:
    """Faint (SGR 2) state after applying `attrs`, skipping 38/48/58 colour params."""
    if not attrs:
        return False
    i = 0
    while i < len(attrs):
        a = attrs[i]
        if a in (38, 48, 58) and i + 1 < len(attrs):
            i += 5 if attrs[i + 1] == 2 else 3 if attrs[i + 1] == 5 else 2
            continue
        if a in (0, 22):
            dim = False
        elif a == 2:
            dim = True
        i += 1
    return dim


def _zero_width_mark_re() -> re.Pattern[str]:
    """Zero-width nonspacing marks pyte's ``draw`` can't place: category
    Mn/Me with canonical combining class 0 (Thai ั ิ ี ึ ื ็ ์, many Indic
    vowel signs). pyte only merges marks with ``unicodedata.combining() > 0``
    and ``break``s out of the WHOLE chunk on these, dropping every character
    after them (#823: ``ข้อความถึง backend`` rendered as ``ข้อความถ``). BMP only
    — keeps the import-time scan to a few ms."""
    cps = [
        cp
        for cp in range(0x300, 0x10000)
        if unicodedata.category(chr(cp)) in ("Mn", "Me")
        and not unicodedata.combining(chr(cp))
        and wcwidth(chr(cp)) == 0
    ]
    return re.compile("[" + "".join(re.escape(chr(cp)) for cp in cps) + "]")


_ZERO_WIDTH_MARK_RE = _zero_width_mark_re()


class _DimAwareScreen(pyte.Screen):
    """pyte.Screen that keeps SGR 2 (faint) per cell — pyte 0.8 drops it.

    Claude Code paints its prompt suggestion (ghost text such as ``❯ เอาแบบนี้
    เริ่มเลย``) faint inside the composer. Without the flag the draft probe read
    that hint as an unsubmitted draft, so the idle-compact watchdog skipped the
    pane forever (2026-10-07, prod wash-locker Lead transcript: ``ESC[2m``).

    Also merges class-0 zero-width marks into the previous cell (#823) — see
    `_zero_width_mark_re`."""

    def draw(self, data: str) -> None:
        if not _ZERO_WIDTH_MARK_RE.search(data):
            super().draw(data)
            return
        start = 0
        for m in _ZERO_WIDTH_MARK_RE.finditer(data):
            if m.start() > start:
                super().draw(data[start : m.start()])
            self._attach_mark(m.group())
            start = m.end()
        if start < len(data):
            super().draw(data[start:])

    def _attach_mark(self, mark: str) -> None:
        """pyte's own combining branch, for a mark it refuses to combine."""
        x, y = self.cursor.x, self.cursor.y
        if x:
            line = self.buffer[y]
            col = x - 1
            if col and line[col].data == "":  # stub after a wide char
                col -= 1
        elif y:
            line = self.buffer[y - 1]
            col = self.columns - 1
        else:
            return
        last = line[col]
        line[col] = last._replace(data=unicodedata.normalize("NFC", last.data + mark))
        # A direct cell write: tell the incremental renderer this row changed.
        self.dirty.add(y if x else y - 1)

    def select_graphic_rendition(self, *attrs: int, **kwargs) -> None:
        dim = _sgr_dim_after(bool(getattr(self.cursor.attrs, "dim", False)), attrs)
        super().select_graphic_rendition(*attrs, **kwargs)
        base = tuple(self.cursor.attrs)[: len(pyte.screens.Char._fields)]
        self.cursor.attrs = _DimChar(*base, dim)


# Batches between two whole-screen renders (see `_display_lines_locked`).
_FULL_RENDER_EVERY = 64


def _safe_screen_display(screen: pyte.Screen, *, skip_dim: bool = False) -> list[str]:
    """``pyte.Screen.display`` rendered defensively against orphaned wide-char stubs.

    pyte writes a ``data=""`` stub into the cell *after* a wide (width-2)
    character. When a TUI redraw overwrites that wide char with a narrower one —
    ubiquitous in the claude/agy/codex spinner + status lines that repaint a
    progress glyph (emoji / CJK / box-drawing) many times a second — the stub is
    orphaned, and pyte's own ``display`` property then crashes with
    ``IndexError: string index out of range`` on ``wcwidth(char[0])`` (it indexes
    ``char[0]`` without guarding ``char == ""``).

    That exception fires on *every* idle-watchdog tick via ``display_lines()``
    (``is_at_ready_prompt`` / ``has_unparsed_tool_call`` / ``is_blocked_on_tty_prompt``).
    The per-pane try/except in ``_check_idle_teammates`` then swallowed it, which:
      • on a teammate pane — skipped the forgot-``takkub done`` reminder + harvest
        hint, so the pane sat idle until the user closed it, never reporting; and
      • on a Lead pane — made ``is_at_ready_prompt`` raise inside the notify pump /
        reaper, so queued done notices never reached the Lead.
    Both surface as "pane finished, closed, never reported back" — and get worse
    with many panes/projects open (more terminals → higher odds one holds a poison
    stub). Rendering the stub as empty instead of indexing it removes the crash at
    the source. See runtime/events.log ``idle_watchdog_pane_error`` entries.
    """
    buffer, columns = screen.buffer, screen.columns
    return [_render_row(buffer[y], columns, skip_dim) for y in range(screen.lines)]


def _render_row(line, columns: int, skip_dim: bool = False) -> str:
    if not line:  # untouched row: nothing stored, every cell is the blank default
        return " " * columns
    chars: list[str] = []
    skip_stub = False
    for x in range(columns):
        if skip_stub:  # the legitimate stub right after a wide char
            skip_stub = False
            continue
        cell = line[x]
        data = cell.data
        if not data:  # orphaned stub / empty cell — pyte would IndexError here
            continue
        ch = data[0]
        # Nothing below U+1100 is double-width, so ASCII/Latin/Thai cells skip
        # the wcwidth() call (most of this loop's cost).
        skip_stub = ch >= "ᄀ" and wcwidth(ch) == 2
        if skip_dim and getattr(cell, "dim", False):
            data = " "  # faint = provider hint/ghost text, never user input
        chars.append(data)
    return "".join(chars)


def _render_rows_incremental(screen: pyte.Screen, rows: list[str]) -> None:
    """Bring *rows* (a full render of this same screen, same geometry) up to
    date by re-rendering only the rows pyte marked dirty since the last call.

    Every PTY batch used to re-render the whole screen in Python — rows x
    columns cell visits per batch, per pane — and a busy pane sends tens of
    batches a second, each one a GIL hold the Qt thread has to wait out (the
    top GIL holder in py-spy samples of prod, 2026-12-01). A batch normally
    touches one to three rows."""
    dirty = screen.dirty
    if not dirty:
        return
    buffer, columns, n = screen.buffer, screen.columns, len(rows)
    for y in list(dirty):
        if 0 <= y < n:
            rows[y] = _render_row(buffer[y], columns)
    dirty.clear()


# ── Content-change fingerprint (#248/#247) ──────────────────────────────────
# `_last_output_ts` (seconds_since_output()) used to stamp on every raw PTY
# byte chunk, which made two very different states look identical to any
# caller polling it: a freshly-spawned pane whose terminal-init escape
# sequence (cursor-position report, mouse-mode enables — no visible glyph at
# all) renders nothing, and a CLI wedged on a static status line ("Signing
# in...") whose only motion is an animated spinner glyph. Both kept bumping
# the "last real output" clock forever, so lead_inbox.py's delivery busy-wait
# (#130/#144) and the stale-marker watchdog (#20) treated a hung pane as
# "still making progress" for the full BUSY_WAIT_CEILING_SEC/STUCK_THRESHOLD_S
# window instead of surfacing it.
#
# _content_fingerprint normalizes away the animation (spinner glyph, trailing
# ellipsis dots) and drops blank rows before comparing, so two frames that
# only differ by which spinner glyph is showing collapse to the same
# fingerprint — stamping becomes a strict "the visible content actually
# changed" signal instead of "a byte arrived".
_SPINNER_GLYPH_RE = re.compile(
    r"[⠀-⣿]"  # braille spinner block (⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷ … — claude/agy/codex all use some subset)
    r"|[●○◐◑◒◓]"  # dot/circle spinner frames
    r"|(?<!\S)[|/\\-](?!\S)"  # isolated ascii spinner glyph — bounded by
    # whitespace/edges so it can't eat a real hyphen inside a word/flag/path
    # ("a-b", "--force", "a/b" are left untouched)
)
_TRAILING_DOTS_RE = re.compile(r"\.+\s*$")
# #301/#308: a live elapsed-seconds counter next to a busy indicator ("esc to
# cancel · 412s)", "Running command... (5s)") changes every tick just like a
# spinner glyph, but isn't a glyph — it's plain digits — so it defeated the
# spinner-only normalization above. Real incident: an agy pane wedged on
# "Running command..." kept reading `takkub status` as "last progress: 1s
# ago" the whole time it was stuck, because the growing counter alone was
# enough to change the fingerprint every second. `\bNs\b` matches the counter
# regardless of what follows it (paren, "·", end of line) — deliberately NOT
# scoped to a specific provider's busy phrase the way orchestrator.py's
# `_check_stuck_panes` line-filter is, since this fingerprint has no
# provider context to key off of.
_ELAPSED_COUNTER_RE = re.compile(r"\b\d+s\b")


def _content_fingerprint(lines: list[str]) -> str:
    """Cheap fingerprint of the non-blank screen content with spinner
    animation normalized away. "" means the screen is entirely blank —
    nothing rendered yet (e.g. only a terminal-init escape sequence has been
    fed so far)."""
    return "\n".join(row for row in map(_fingerprint_row, lines) if row)


@functools.lru_cache(maxsize=4096)
def _fingerprint_row(line: str) -> str:
    """One row of `_content_fingerprint`. Cached: a batch changes a row or
    two, and the three regex passes over every row of every pane on every
    batch were the next cost after the render itself."""
    stripped = line.rstrip()
    if not stripped:
        return ""
    stripped = _SPINNER_GLYPH_RE.sub("", stripped)
    stripped = _ELAPSED_COUNTER_RE.sub("", stripped)
    return _TRAILING_DOTS_RE.sub("", stripped).rstrip()


# Kill work in flight. Only app shutdown ever waits on it, under one shared
# ceiling; a ceiling hit orphans nothing — the pane job object is closed first,
# and an already-launched `taskkill` outlives the cockpit.
_teardown_threads: weakref.WeakSet[threading.Thread] = weakref.WeakSet()
TEARDOWN_WAIT_CAP_S = 5.0


def run_teardown(target, name: str = "pty-teardown") -> threading.Thread | None:
    """Run blocking process-kill work off the Qt main thread."""
    thread = threading.Thread(target=target, name=name, daemon=True)
    try:
        thread.start()
    except RuntimeError:
        # Interpreter shutdown (atexit) refuses new threads: kill inline
        # rather than leave the tree behind.
        target()
        return None
    _teardown_threads.add(thread)
    return thread


def wait_for_teardowns(timeout: float = TEARDOWN_WAIT_CAP_S) -> bool:
    """Wait for every outstanding teardown, `timeout` seconds in TOTAL."""
    deadline = time.monotonic() + timeout
    pending = list(_teardown_threads)
    for thread in pending:
        thread.join(max(0.0, deadline - time.monotonic()))
    return not any(thread.is_alive() for thread in pending)


def _tree_kill(pid: int | None) -> None:
    """Force-kill `pid` and its entire descendant process tree.

    The PTY backend's terminate() only reaps the root command (claude); grand-
    children spawned by a teammate — most painfully a `next dev` / `npm run dev`
    server and the postcss / jest-worker node subprocesses it forks — are left
    orphaned and accumulate into thousands of zombie node procs.

    Windows: `taskkill /T` walks the parent→child tree by PID.
    POSIX (macOS/Linux): ptyprocess spawns the child via ``setsid`` so it is the
    leader of its own process group; ``killpg`` on that group reaps the whole
    descendant chain in one signal — the POSIX equivalent of `taskkill /T`.

    Best-effort and non-blocking-ish: short timeout, never raises (a failure
    here must not prevent the rest of terminate() from running).
    """
    if pid is None:
        return
    if sys.platform == "win32":
        # Synchronous: `taskkill /T` must finish walking the LIVE parent→child
        # tree before the caller kills the root, or the descendants orphan (a
        # leaked `next dev` then survives — observed 3170 procs / 18 GB). This
        # blocks, so terminate() runs it through run_teardown, NOT on the Qt
        # main thread — keeping the ordering correct AND the UI responsive. (An earlier fire-and-forget Popen here broke the ordering.)
        def _taskkill_tree() -> None:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=10,
                    check=False,
                )
            except Exception:
                pass

        try:
            import psutil

            root = psutil.Process(pid)
            # Build the complete snapshot before killing anything. Children of
            # a protected process are protected too, even if their own names
            # are generic (WSL and service helpers commonly are).
            killable: list[object] = []
            found_protected = False
            stack = [(child, False) for child in root.children()]
            while stack:
                child, protected_parent = stack.pop()
                name = child.name().casefold()
                protected = protected_parent or name in _PROTECTED_TREE_NAMES
                found_protected = found_protected or name in _PROTECTED_TREE_NAMES
                if not protected:
                    killable.append(child)
                stack.extend((grandchild, protected) for grandchild in child.children())
        except Exception:
            # An incomplete tree scan cannot establish that /T is safe; retain
            # the legacy behavior when psutil cannot inspect the full tree.
            _taskkill_tree()
            return

        if not found_protected:
            _taskkill_tree()
            return

        # Children are added before their descendants; reverse order therefore
        # reaps leaves first. Kill by PID only so taskkill cannot cross into a
        # protected service branch. The root is also terminated by PID alone.
        for child in reversed(killable):
            try:
                child.kill()
            except Exception:
                pass
        try:
            root.kill()
        except Exception:
            pass
        return
    # POSIX: kill the child's whole process group (it is the session leader).
    try:
        import signal

        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        pass


# ── Malformed tool-call XML detection ───────────────────────────────────────
# When a model outputs tool-call XML without the required `antml:` namespace
# prefix (using bare `<invoke>` / `<parameter>` / `<function_calls>` instead
# of `<invoke>` etc.) the harness cannot parse and execute it — the XML
# simply renders as plain text and the pane appears to hang silently.
#
# Key invariant: a *well-formed* tool call is consumed by the harness before
# reaching the terminal renderer, so it never appears as literal text on-screen.
# Any occurrence of these tag patterns as visible text therefore means the tool
# call is malformed and was never executed.
#
# Patterns cover both opening and closing tags, with or without the `antml:`
# prefix, since either variant appearing as screen text signals a parse failure.
_MALFORMED_XML_RE = re.compile(
    r"<\s*/?\s*(antml:)?(invoke|parameter|function_calls)\b",
    re.IGNORECASE,
)
# Scan this many rows ending at the cursor row (tool-call XML tends to sit just
# above the cursor after the model finishes outputting it).
_MALFORMED_XML_TAIL_ROWS = 10


# ── Interactive TTY-prompt detection ────────────────────────────────────────
# When a shell command (npx, git, rm -rf) pauses for user input the pane
# output stops scrolling and the cursor sits on a y/N or credential line.
# The idle watchdog cannot tell this apart from "agent finished but forgot
# takkub done" — it fires reminders into the blocked pane indefinitely.
# `is_blocked_on_tty_prompt()` lets the watchdog distinguish the two states
# so it can log a warning and suppress repeated reminders instead.
#
# Patterns are anchored to the bottom _TTY_PROMPT_TAIL_ROWS rows (where the
# cursor rests after a prompt is emitted) to avoid matching identical text
# in earlier scrollback that the agent has already answered and moved past.
_TTY_PROMPT_RE = re.compile(
    r"ok to proceed\? \(y\)"  # npx first-install download gate
    r"|\[[yY]/[nN]\]"  # [Y/n] [y/N] [y/n] [Y/N]
    r"|\([yY]/[nN]\)"  # (y/n) (Y/n) (y/N)
    r"|press any key"  # generic pause / paginator
    r"|overwrite\?"  # rsync, cp -i, create-react-app
    r"|are you sure"  # git push --force guard, rm -rf guard
    r"|password:\s*$"  # git credential / SSH passphrase
    r"|username:\s*$",  # git credential username
    re.IGNORECASE | re.MULTILINE,
)
_TTY_PROMPT_TAIL_ROWS = 5

# Claude Code's own tool-permission approval dialog (Bash/Edit/Write/WebFetch,
# etc.) — a numbered "1. Yes / 2. Yes, and don't ask again / 3. No" menu. Unlike
# a generic shell y/N prompt (_TTY_PROMPT_RE above) it carries no [y/N] bracket
# at all, so a pane wedged here matched neither is_at_ready_prompt() (a hard-
# blocker footer like "esc to cancel" IS on screen, so it correctly reads not-
# ready) nor is_blocked_on_tty_prompt() (regex miss) — it just silently read as
# ordinary busy generation forever (#236: a pane sat here 2h51m with `takkub
# status` reporting "working, progress 0s ago" throughout, because the raw
# transcript-mtime progress clock kept bumping on the dialog's own redraw).
# The *question* line varies per tool (Bash: "do you want to proceed?", Edit:
# "do you want to make this edit to <file>?", Write: "do you want to create
# <file>?", ...) and isn't exhaustively enumerable, so detection anchors on the
# numbered options instead: option 1 ("1. Yes") together with a confirming "No"
# option or "Esc to cancel" footer nearby — both render within the same dialog
# box but on separate screen rows, hence the two-pattern AND (not a single
# multi-line regex) over a joined window.
_PERMISSION_MENU_OPTION1_RE = re.compile(r"^\s*[❯>]?\s*1\.\s*yes\b", re.IGNORECASE | re.MULTILINE)
_PERMISSION_MENU_CONFIRM_RE = re.compile(
    r"esc\s*to\s*cancel|^\s*[❯>]?\s*\d\.\s*no\b", re.IGNORECASE | re.MULTILINE
)
_PERMISSION_MENU_TAIL_ROWS = 12

# "Enter [to] Confirm" — claude/codex word it "Enter to confirm", agy words
# its own trust modal "enter Confirm" with no "to" (#186). Tolerate both so
# is_at_trust_prompt() doesn't silently miss the agy variant.
_ENTER_CONFIRM_RE = re.compile(r"enter\s+(?:to\s+)?confirm", re.IGNORECASE)
# Trust modal whose highlighted row is the decline option ("❯ No, exit" or,
# on claude's numbered variant — e.g. its "Bypass Permissions mode" one-time
# disclaimer, #457 — "❯ 1. No, exit"). Claude defaults to the decline option
# both when the folder pre-approves permissions via .claude/settings.local.json
# AND on that disclaimer's very first showing per profile; Enter alone would
# exit instead of proceeding.
_TRUST_CURSOR_ON_NO_RE = re.compile(r"^\s*[❯>]\s*(?:\d+\.\s*)?No\b", re.IGNORECASE | re.MULTILINE)

# Antigravity / Gemini CLI in-session survey modal (#509):
# "How's the CLI experience so far? Help us improve:
#  [1] Good  [2] Fine  [3] Bad  [0] Skip"
_FEEDBACK_PROMPT_QUESTION_RE = re.compile(
    r"how's\s+the\s+cli\s+experience\s+so\s+far\??|cli\s+experience\s+so\s+far",
    re.IGNORECASE,
)
_FEEDBACK_PROMPT_OPTION_RE = re.compile(
    r"\[0\]\s*skip|\b0[.)]\s*skip|help\s+us\s+improve|\[1\]\s*good|\[2\]\s*fine|\[3\]\s*bad",
    re.IGNORECASE,
)


# ── Ready-prompt detection markers (M4#17) ──────────────────────────────────
# is_at_ready_prompt() decides whether a pane is idle at its input prompt. The
# markers are provider-specific bottom-row UI strings; when an upstream CLI
# rewords its prompt, detection silently breaks and that provider's idle
# watchdog / done-gate stalls — this happened 3x (gemini input hint, gemini
# update footer #51, codex splash). Centralised here as ONE ordered table so a
# reword is a one-line patch, with an env override to rescue a reworded prompt
# without shipping code, and a doctor self-test that flags a stale marker.
#
# Version-dependence registry (#20) — every marker below is natural-language UI
# text owned by an upstream CLI, so ALL are version-dependent. By blast radius:
#   HIGH  'esc to interrupt' / 'esc to cancel' — the busy indicators. A reword
#         makes a working pane read idle (premature done-nudge / early gate).
#   HIGH  'bypass permissions' / 'shift+tab to cycle' (claude), '? for shortcuts'
#         (agy), 'type your message or' (gemini), 'fast off' / 'fast on' (codex
#         composer status bar) — the idle footers. A reword makes an idle pane
#         read busy (watchdog never nudges; #70-style stall).
#   MED   'update available!' (codex splash), 'trust this folder' / 'do you trust'
#         / 'press enter to continue' (trust modals) — transient spawn-time gates.
#   LOW   'gemini cli update available!' — passive banner. ('openai codex (v'
#         is intentionally NOT a ready marker — see #99 note by _READY_RULES.)
# Replacing this text with structural signals (exit codes / pty mode / ANSI) is
# largely infeasible: the CLI is one long-lived interactive TUI (no exit code
# while running) always in raw mode (no discriminating pty flag). The mitigation
# is layered instead of a rewrite:
#   1. _ready_region() scopes matching to the bottom footer rows so conversation
#      body text quoting a marker can't poison the verdict (#70 root fix).
#   2. TAKKUB_EXTRA_READY_MARKERS lets an operator rescue a reword with no deploy.
#   3. ready_marker_selftest() (takkub doctor) catches a stale shipped marker.
#   4. The orchestrator's structural stale-marker detector (output-quiescence +
#      no-marker-match → 'ready_marker_possibly_stale' log with the real footer)
#      turns a field reword from a SILENT idle-watchdog stall into a loud,
#      actionable diagnostic. See Orchestrator._check_stale_markers.
#
# Hard blockers: any present → NEVER ready (active interrupt / modal), even if a
# ready marker is also on screen.
#
# _READY_HARD_BLOCKERS / _READY_RULES now come from provider_spec.py's
# PROVIDER_REGISTRY (issue #103 Phase 0) — imported above as
# READY_HARD_BLOCKERS / READY_RULES and aliased back to these names for every
# existing call site (is_at_ready_prompt, ready_marker_selftest, etc.) to keep
# working unchanged. provider_spec.py builds them by ORDERED CONCAT across the
# three shipped specs (gemini, then codex, then claude) — reproducing this
# exact table byte-for-byte — instead of a hand-written flat tuple, so a new
# provider only needs a new ProviderSpec entry, not an edit here.
#
# The concat order still matters and is still enforced there: gemini's
# persistent input hint + passive update footer must beat codex's bare
# "update available!" splash blocker (substring collision — gemini's "gemini
# cli update available!" contains codex's "update available!"). Codex's
# startup banner ("OpenAI Codex (vX.Y.Z)") is deliberately NOT a ready marker
# (#99) — it paints before codex finishes auto-booting its MCP servers, so
# treating the banner alone as ready raced task delivery into a still-busy
# composer. Codex readiness depends solely on its composer status bar ("Fast
# off"/"Fast on"), verified by direct pty capture to only render once codex
# has actually reached its interactive prompt. See provider_spec.py's
# codex_spec.ready_rules comment for the full detail.


def _extra_ready_markers() -> tuple[str, ...]:
    """Operator-supplied extra ready markers (lower-case substrings) to rescue an
    upstream-reworded prompt WITHOUT a code change. Checked after the hard
    blockers so an active interrupt/modal still wins. (M4#17)"""
    override = os.environ.get("TAKKUB_EXTRA_READY_MARKERS", "").strip()
    if not override:
        return ()
    return tuple(m.strip().lower() for m in override.split(",") if m.strip())


# Claude Code's idle status footer grew a background-task segment (observed
# 2026-08-25 on real Lead panes, events.log `ready_marker_possibly_stale`
# footer field):
#
#     ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents
#
# d047ab4's first attempt read "esc to interrupt" on that footer line as
# ALWAYS meaning "a background agent/shell is running, composer is actually
# idle" and stripped the WHOLE footer line from the hard-blocker scan.
# #391/#394/#395/#398 live evidence (2026-08-26, three actively-working
# panes: idle_reminder firing every ~90s and harvest_hint at +10min while
# `takkub status` showed fresh progress the whole time) disproved that
# assumption: the currently-shipping Claude Code build renders "esc to
# interrupt" on this SAME footer line UNCONDITIONALLY, including while the
# pane is genuinely busy with no background task at all — its spinner line
# no longer carries its own "(esc to interrupt)" suffix either (bare "✻
# sock-hopping… 3", see `_BUSY_SPINNER_LINE_RE` below). Blanket-stripping the
# footer line therefore threw away the ONLY busy indicator left on screen.
#
# The real distinguishing evidence, per that same footer line, is whether it
# ALSO carries the background segment ("for agents" / "N shell" / "N
# agent(s)") — "esc to interrupt" is ambiguous by itself now, but paired with
# that segment it specifically means background work. So only the "esc to
# interrupt" substring on a footer-chrome line that ALSO shows that segment
# is neutralized — not the whole line, and not "esc to interrupt" appearing
# there alone.
_FOOTER_CHROME_LINE_MARKERS: tuple[str, ...] = ("shift+tab to cycle", "bypass permissions")
_BACKGROUND_SEGMENT_MARKERS: tuple[str, ...] = ("for agents",)
_BACKGROUND_WORK_COUNT_RE = re.compile(r"\b\d+\s+(?:shell|agent)s?\b")


def _has_background_segment_evidence(text_lower: str) -> bool:
    """True when *text_lower* (a `_ready_region` blob, possibly multi-line)
    independently shows a background shell/agent segment — deliberately NOT
    "esc to interrupt" itself, since that string alone no longer
    distinguishes background work from ordinary foreground busy-ness (see
    the module note above).

    Checked over the WHOLE region with newlines removed rather than one
    line: a narrow terminal can wrap the footer's trailing "· ← for agents"
    onto the next pyte row, splitting the marker text itself mid-word across
    two rows with no gap (confirmed by an 80-col capture of the real footer
    string — the row breaks exactly at "for agent" / "s"). Concatenating
    rows with no separator exactly reconstructs the original unwrapped text,
    since pyte's own row-fill only wraps at the column boundary with no
    padding gap; it can only make this check MORE lenient (a false negative
    becomes a true positive), never manufacture marker text that wasn't
    already on screen, since neither "for agents" nor the shell/agent count
    shape is plausible to form by coincidence at an arbitrary row seam."""
    joined = text_lower.replace("\n", "")
    if any(m in joined for m in _BACKGROUND_SEGMENT_MARKERS):
        return True
    return bool(_BACKGROUND_WORK_COUNT_RE.search(joined))


def _has_queued_message_evidence(text_lower: str) -> bool:
    """True when *text_lower* shows a per-provider `ready_blocker_neutralizers`
    marker (#587 C2) — e.g. claude's "press up to edit queued messages" — a
    leftover composer state that proves the pane is idle even though a
    footer-chrome "esc to interrupt" also matches on the same line. Checked
    over the whole region with newlines removed, same as
    `_has_background_segment_evidence` and for the same reason (a narrow
    terminal can wrap the marker text across two pyte rows)."""
    joined = text_lower.replace("\n", "")
    return any(m in joined for m in _READY_BLOCKER_NEUTRALIZERS)


def _footer_chrome_esc_to_interrupt_line(line: str) -> bool:
    """True when *line* (already lowercased) is the footer-chrome line
    (`_FOOTER_CHROME_LINE_MARKERS`) AND carries "esc to interrupt" on that
    same line — the row `_blocker_scan_text`/`_has_background_work_marker`
    would neutralize/count once background evidence is confirmed elsewhere
    in the region. A spinner line never matches (it doesn't carry
    "bypass permissions"/"shift+tab to cycle"), so this can never touch it."""
    return "esc to interrupt" in line and any(m in line for m in _FOOTER_CHROME_LINE_MARKERS)


def _blocker_scan_text(text_lower: str) -> str:
    """*text_lower* with the "esc to interrupt" substring removed from the
    footer-chrome line, but ONLY when the region also independently proves
    it's about background work (`_has_background_segment_evidence`) OR shows
    a per-provider queued-message leftover (`_has_queued_message_evidence`,
    #587 C2) — what the hard-blocker scan looks at. A footer-chrome line
    whose "esc to interrupt" has neither kind of evidence anywhere in the
    region (ordinary busy, no background task, no queued message) is left
    untouched — that's still a genuine blocker."""
    if not (
        _has_background_segment_evidence(text_lower) or _has_queued_message_evidence(text_lower)
    ):
        return text_lower
    lines = text_lower.splitlines()
    if not any(_footer_chrome_esc_to_interrupt_line(ln) for ln in lines):
        return text_lower
    return "\n".join(
        ln.replace("esc to interrupt", "") if _footer_chrome_esc_to_interrupt_line(ln) else ln
        for ln in lines
    )


# #391/#394/#395/#398: d047ab4 correctly recognised that claude's idle-footer
# background segment ("esc to interrupt · ← for agents", "1 shell · esc to
# interrupt · ← for agents") means the composer genuinely accepts input
# while a background shell/agent runs — but that fix collapses two different
# questions into one verdict: "is the composer ready for input" (yes) and
# "is there still background work this pane is babysitting" (also yes) used
# to be the same bit (busy) and now both read as the ordinary idle case, so
# the cockpit's idle watchdogs (forgot-`takkub done` reminder, harvest hint,
# proactive `/compact`) treat a pane running a long `docker build`/`vitest
# --watch`/`pio run` in the background exactly like one that is genuinely
# done and forgotten. This is the flip side of `_blocker_scan_text`: what
# that scan discards from the hard-blocker check (the footer's "esc to
# interrupt", when background evidence backs it) is exactly the signal a
# caller asking "is background work still running" needs to look AT instead.
def _has_background_work_marker(text_lower: str) -> bool:
    """True when the region's footer-chrome line carries "esc to interrupt"
    AND the region independently proves background work — see
    `_has_background_segment_evidence` / `_footer_chrome_esc_to_interrupt_line`.
    A spinner line elsewhere on screen ("✻ churning… (esc to interrupt)")
    can never satisfy this on its own — only the footer-chrome line counts,
    and only once background evidence is confirmed.

    #706: an EXPLICIT background count/wait phrase is proof by itself, no
    footer gate. Field capture (marnop backend#2, 2026-09-22 17:59): the
    pane was babysitting two native subagents, its footer read
    "⏵⏵ bypass permissions on · 1 shell · /tasks to see subagents · esc to
    interrupt · ← for agents" while a turn was open, but between turns the
    hint row collapsed to "← for agents · ↓ to manage" (no "esc to
    interrupt", no chrome markers) with "✻ Waiting for 1 background agent
    to finish" right above it — so the gated check read "no background
    work", `ready_since_ts` ran for 5 minutes and the Lead got a false
    idle-at-prompt escalation for a pane mid-work. "← for agents" alone is
    permanent chrome on current claude builds (it shows on an idle pane
    with zero agents), so it stays gated as before; only the count/wait
    shapes below are trusted ungated."""
    if _BACKGROUND_EXPLICIT_RE.search(text_lower.replace("\n", " ")):
        return True
    if not _has_background_segment_evidence(text_lower):
        return False
    return any(_footer_chrome_esc_to_interrupt_line(ln) for ln in text_lower.splitlines())


# #706: explicit, wording-verified background-work phrases (all from the
# 2026-09-22 capture above). The count form requires the "·" segment
# separator claude's footer uses so a prose line like "Ran 1 shell command"
# in the transcript body can't pass as evidence.
_BACKGROUND_EXPLICIT_RE = re.compile(
    r"·\s*\d+\s+(?:shell|agent|task)s?\b"
    r"|waiting\s+for\s+\d+\s+background\s+(?:agent|shell|task)s?"
    r"|/tasks\s+to\s+see\s+subagents"
)


# #391 (2026-08-26 live finding): the currently-shipping Claude Code build's
# own busy-status line no longer carries "(esc to interrupt)" at all — the
# captured shape is bare "✻ sock-hopping… 3" (rotating glyph, present-
# participle verb, ellipsis, trailing counter). With "esc to interrupt" now
# ambiguous wherever it appears on the footer (see above), this is the
# independent, wording-proof structural signal for "the foreground turn is
# actively generating": the SHAPE of claude's own status line (glyph + word
# + ellipsis) rather than any specific verb, so an upstream vocabulary change
# ("sock-hopping", "churning", "bunning", "thinking", ...) can't silently
# break it the way exact-substring matching would (the same #20 lesson this
# whole marker table already follows elsewhere). Glyph set per live
# observation + Lead's own capture (2026-08-26): claude rotates through
# several star-like frames, not just "✻".
_BUSY_SPINNER_LINE_RE = re.compile(r"^[✻✢✳✶✽·*]\s*\S*…")


def _has_busy_spinner_line(text_lower: str) -> bool:
    """True when a `_ready_region` line matches claude's busy-status spinner
    shape. Independent of `_blocker_scan_text`/`_footer_chrome_esc_to_interrupt_line`:
    a footer line starts with "⏵⏵", never one of this glyph set, so the two
    checks can never collide — a footer's background segment is never
    mistaken for a busy spinner line, and a real spinner line is never
    neutralized by the footer-line stripping there."""
    return any(_BUSY_SPINNER_LINE_RE.match(ln.strip()) for ln in text_lower.splitlines())


def _classify_ready(text_lower: str) -> bool:
    """Pure ready-prompt verdict over already-lowercased screen text. Shared by
    is_at_ready_prompt() and the doctor self-test so the two can't drift. (M4#17)

    Faithful to the original if/return chain: hard blockers (all → not ready)
    came first there too, so grouping them is equivalent; the ordered rules then
    reproduce the exact first-match-wins precedence."""
    # #391: claude's own busy-status spinner line — checked ahead of (and
    # independent from) the substring hard-blocker loop below, since the
    # currently-shipping build no longer puts "esc to interrupt" on that
    # line at all (see `_BUSY_SPINNER_LINE_RE`'s module note).
    if _has_busy_spinner_line(text_lower):
        return False
    blocker_text = _blocker_scan_text(text_lower)
    for b in _READY_HARD_BLOCKERS:
        if b in blocker_text:
            # REMOVED (#346): a 'verifying your account' + 'please try again
            # shortly' bypass used to live here on the assumption that phrase
            # combo means the account check failed and dropped back to a
            # normal composer. Live evidence proved it can appear while the
            # CLI is genuinely frozen accepting no input — see
            # provider_spec.gemini_spec's account_pending_markers comment.
            return False
    for marker in _extra_ready_markers():
        if marker in text_lower:
            return True
    for ready_when, marker in _READY_RULES:
        if marker in text_lower:
            return ready_when
    return False


def _ready_diagnostics_text(text_lower: str) -> dict[str, object]:
    """(#588) Same precedence walk as `_classify_ready`, returning WHY
    instead of just the bool — backs `PtySession.ready_diagnostics()` so a
    stale-marker log/escalation states exactly what each check saw instead
    of leaving the reader to reconstruct it from the raw footer text.

    A separate walk, not a refactor of `_classify_ready` itself, so this
    diagnostic path can never change the actual ready/not-ready verdict.
    `spinner_lines`/`blockers_matched` are collected unconditionally (for
    visibility even when they aren't what decided the verdict);
    `ready_rule_matched` is only set when `_classify_ready` would actually
    reach the rule table (no spinner line, no hard blocker already matched),
    mirroring its short-circuit precedence exactly."""
    spinner_lines = [
        ln.strip() for ln in text_lower.splitlines() if _BUSY_SPINNER_LINE_RE.match(ln.strip())
    ]
    blocker_text = _blocker_scan_text(text_lower)
    blockers_matched = [b for b in _READY_HARD_BLOCKERS if b in blocker_text]
    ready_rule_matched: str | None = None
    if not spinner_lines and not blockers_matched:
        for marker in _extra_ready_markers():
            if marker in text_lower:
                ready_rule_matched = marker
                break
        else:
            for _ready_when, marker in _READY_RULES:
                if marker in text_lower:
                    ready_rule_matched = marker
                    break
    return {
        "spinner_lines": spinner_lines,
        "blockers_matched": blockers_matched,
        "ready_rule_matched": ready_rule_matched,
    }


# Ready/blocker markers are bottom-row TUI chrome — the footer hint, the spinner
# status line ('esc to interrupt'), the input box. Conversation BODY text scrolls
# ABOVE that region. Scoping detection to the bottom rows stops body text that
# merely *quotes* a marker string (e.g. a Lead discussing "esc to interrupt" or
# "bypass permissions") from poisoning the verdict — the root of the #70 false-
# busy stall and the #20 text-marker fragility. Mirrors _TTY_PROMPT_TAIL_ROWS,
# which already anchors tty-prompt detection to the bottom for the same reason.
_READY_TAIL_ROWS = 6

# #284: the boot-phase probe gets its OWN, taller window. `_READY_TAIL_ROWS` is
# sized for claude's single-line footer; codex draws a bordered composer plus a
# status bar above it, so its boot line ("Booting MCP server: … esc to
# interrupt") sits several rows higher and falls out of a 6-row window as soon
# as the composer grows by one line — at which point only "Fast off" remains
# visible and the pane reads READY while it is demonstrably still starting.
#
# Widening the READY scan is not the fix: that window is deliberately tight
# because body text quoting "esc to interrupt" poisoned the verdict (#70/#20).
# The boot strings are safe to look for further up — they are provider startup
# chrome, not phrases that show up in a conversation — so only this probe gets
# the taller window.
_BOOT_MARKER_TAIL_ROWS = 20

# #738: the BUSY probe gets a third, also-taller window, for the same structural
# reason as the boot window but a different measured one. A provider's "I am
# executing" status line is NOT bottom chrome — it is painted ABOVE the
# composer, and codex's composer is airy (a blank row between the spinner, the
# user turn, the composer and the status footer), so the 6-row READY window only
# ever holds ~3 real content rows. Measured on a live codex 0.157.1 pane
# (36 rows x 110 cols, own PtySession, 2026-09-26) mid-turn:
#
#     row 22  • Working (1s • esc to interrupt)      <- the only busy proof
#     row 24                    ⚠ 5h limit: 41% left · resets at 22:15 · /status
#     row 26  › Ask Codex to do anything
#     row 28    GPT-6-Sol high · … · Fast off
#     row 29    ? for shortcuts                        ⚠ 2 warnings · f2 to view
#
# row 22 is 8 rows above the last painted row, so `shows_busy_marker("codex")`
# scanned `_ready_region` and read False on a genuinely working pane — which is
# why #729's idle-reminder guard let its reminder through and typed it into that
# pane's composer (issue #738). The same gap is what makes `_ready_region`'s
# docstring wording ("bottom N NON-BLANK rows") wrong in practice: the window is
# N PHYSICAL rows, and blank padding between composer rows eats it.
#
# Widening the READY scan is still not the fix (that window is deliberately
# tight — #70/#20). Busy is the safe direction to err in: a false-busy only
# costs one skipped reminder, while a false-idle types text into a working
# pane's composer. Busy markers are also worded as provider chrome with their
# own punctuation (`working (`, not `working`), so conversation prose quoting a
# marker needs that punctuation too.
_BUSY_MARKER_TAIL_ROWS = 20

# #748: a pasted multi-line brief makes the composer TALL and codex pads it with
# blank rows, so the composer's `›` glyph row can sit above the 6-row READY window
# — `shows_pending_input` then read False while the whole brief was still an
# unsubmitted draft (delivery marked accepted, reminders typed onto it,
# `takkub done` inside the brief mistaken for agent output). The draft probe gets
# its own taller window; it runs the glyph rule only (no fragment match), because a
# fragment hit in this much history would also match the echoed user turn of a
# delivery that DID submit.
_DRAFT_PROBE_TAIL_ROWS = 30


def _draft_probe_region(lines: list[str]) -> str:
    """Lowercased bottom `_DRAFT_PROBE_TAIL_ROWS` physical rows (see #748 note)."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    if end <= 0:
        return ""
    return "\n".join(lines[max(0, end - _DRAFT_PROBE_TAIL_ROWS) : end]).lower()


def _busy_marker_region(lines: list[str]) -> str:
    """Lowercased bottom `_BUSY_MARKER_TAIL_ROWS` physical screen rows — the
    window `shows_busy_marker` scans. Taller than `_ready_region` on purpose; see
    `_BUSY_MARKER_TAIL_ROWS`'s note for the live codex capture that forces it."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    if end <= 0:
        return ""
    start = max(0, end - _BUSY_MARKER_TAIL_ROWS)
    return "\n".join(lines[start:end]).lower()


_CODEX_WORKING_LINE_RE = re.compile(r"(?m)^\s*•[ \t]+working(?:[ \t]*\(|…|\.{3}|[ \t]*$)")


def _classify_ready_screen(lines: list[str]) -> bool:
    region = _ready_region(lines)
    if not _classify_ready(region):
        return False
    # The Codex composer remains visible during turns. Its working status
    # can be above the short footer window used for idle markers.
    return "ask codex" not in region or not _CODEX_WORKING_LINE_RE.search(
        _busy_marker_region(lines)
    )


# Provider BOOT chrome: the CLI has not finished starting up, so there is no
# composer on screen yet to receive anything.
_BOOT_PHASE_MARKERS: tuple[str, ...] = (
    "booting mcp server",
    "starting mcp server",
)

# #380: codex 0.149's TUI paints its banner box FIRST — `model: loading` /
# `directory: loading` — with the composer ("Ask Codex to do anything",
# "? for shortcuts") already drawn under it. Every ready rule matches that
# footer, so the pane read READY while the CLI had not finished
# initialising; the pasted task was typed character-by-character into a
# TUI that was still booting and got dropped, delivery verify failed, and
# auto-recover restarted the pane into the exact same race (3 respawns →
# stuck-capped, never started). Headless `codex exec` from the same cwd
# answered in seconds, so this is purely the boot-window race. The banner
# pads the value column with a variable run of spaces, hence a regex, not a
# substring.
_MODEL_LOADING_RE = re.compile(r"\bmodel:\s+loading\b")
_DIRECTORY_LOADING_RE = re.compile(r"\bdirectory:\s+loading\b")
_BOOT_PHASE_MARKER_RES: tuple[re.Pattern[str], ...] = (
    _MODEL_LOADING_RE,
    _DIRECTORY_LOADING_RE,
)


def _has_stuck_model_field_marker(region: str) -> bool:
    """*region* is already lowercased by `_tail_region`.

    True only for issue #276's third reopen (2026-09-02, codex-cli 0.152.0,
    3 independent panes: reviewer/codex/critic — see
    docs/audit/2026-09-03-issue-276-codex-0152-model-field-stuck.md): the
    banner's `model:` field can get stuck at "loading" FOREVER while
    `directory:`/`permissions:` resolve normally and the composer
    underneath is already genuinely interactive
    (`› Ask Codex to do anything`). Live capture across all 3 panes never
    once showed it recover before the delivery ceiling gave up.

    Deliberately requires `directory:` to have ALREADY resolved (not
    matching `_DIRECTORY_LOADING_RE`) — the #380 fresh-boot race this
    module's boot-phase marker exists to catch has BOTH fields reading
    "loading" together, and must keep reading as still-booting. This is
    the narrower, distinct case: only `model:` is stuck, everything else
    the banner reports is done."""
    if _DIRECTORY_LOADING_RE.search(region):
        return False
    return _MODEL_LOADING_RE.search(region) is not None


def _has_boot_phase_marker(region: str) -> bool:
    """*region* is already lowercased by `_tail_region`."""
    return any(m in region for m in _BOOT_PHASE_MARKERS) or any(
        r.search(region) for r in _BOOT_PHASE_MARKER_RES
    )


# Provider QUEUED-MESSAGE chrome: the composer exists, but the CLI is mid-turn,
# so input is queued rather than run. codex shows this whenever it is working —
# NOT only during boot.
#
# #281: these two used to be one list, and every consumer inherited "boot" as
# the meaning of all of it. That is right for the idle watchdog (the original
# consumer — neither state deserves a forgot-`takkub done` nag) and wrong for
# everything that reused it afterwards. Proven from a live day of events.log:
# panes flagged `[delivery-boot-stall] ค้างอยู่ที่ boot phase` at 110s went on
# to finish their work and call `done` minutes later (13:59→14:03,
# 15:45→15:54, 20:07→20:17) — they were never booting, they were WORKING with
# a queued message showing. Left unsplit, #276's new boot ceiling would have
# closed those panes and failed their tasks at 300s.
_QUEUED_MESSAGE_MARKERS: tuple[str, ...] = ("tab to queue message",)

# Union — the historical meaning, still what `shows_startup_marker` reports and
# what the idle watchdog wants: "not a genuine work turn to nag about".
_STARTUP_MARKERS: tuple[str, ...] = _BOOT_PHASE_MARKERS + _QUEUED_MESSAGE_MARKERS


def _tail_region(lines: list[str], rows: int) -> str:
    """Lowercased bottom *rows* non-blank-trailing screen rows."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    start = max(0, end - rows)
    return "\n".join(lines[start:end]).lower()


def _boot_marker_region(lines: list[str]) -> str:
    """Window the boot-phase probe scans — taller than the ready window so a
    provider whose composer is several rows tall cannot push its own boot line
    out of view (#284)."""
    return _tail_region(lines, _BOOT_MARKER_TAIL_ROWS)


def _ready_region(lines: list[str]) -> str:
    """Lowercased bottom _READY_TAIL_ROWS non-blank rows of the screen — the
    footer/status/input region where ready & blocker markers actually render.

    Trailing blank rows are stripped first so the window lands on real chrome on
    a partially-filled screen rather than empty padding. If a full-screen TUI has
    a pinned bottom status line at the terminal floor with blank padding above it
    (e.g. OpenCode), also scan the content block above the blank gap."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    candidate_ends = [end]
    # Check for a pinned floor status bar separated by blank lines in a full-height screen
    if end >= len(lines) - 2 and end > 1 and not lines[end - 2].strip():
        inner_end = end - 1
        while inner_end > 0 and not lines[inner_end - 1].strip():
            inner_end -= 1
        if inner_end > 0:
            candidate_ends.append(inner_end)

    chunks = []
    for e in candidate_ends:
        s = max(0, e - _READY_TAIL_ROWS)
        chunks.append("\n".join(lines[s:e]).lower())
    return "\n".join(chunks)


# ── Structural empty-composer fallback for claude (#343) ────────────────────
# #343: a claude pane sat "unrecognised" (is_at_ready_prompt() False, no other
# state predicate matching either) for ~9h straight. Live telemetry from that
# episode (134 consecutive ready_marker_possibly_stale captures, same pane,
# same shape every single time) shows the real screen was NOT garbled or
# mid-render — it was claude's ordinary bordered input box with an EMPTY
# prompt and no hint row at all:
#     ────────────────────────────────────────────  (border)
#     ❯                                              (prompt, no hint text)
#     ────────────────────────────────────────────  (border)
# i.e. the "bypass permissions" / "shift+tab to cycle" hint text this
# provider's ready_rules depend on (provider_spec.claude_spec) simply was not
# part of that particular repaint — confirmed by a live-captured OTHER footer
# from the same incident, "❯ ← for agents", which shows claude's footer is
# not one fixed hint string but several that come and go, none of which our
# marker table enumerates. Chasing the exact wording is the fragile game #20
# already tried once; this instead recognises the STRUCTURE that is common to
# all of them — an empty composer box — regardless of which hint (if any) is
# painted above it.
#
# Deliberately narrow and claude-ONLY (wired only where the caller already
# knows the provider — see Orchestrator._nudge_stale_marker /
# ._resolve_stale_marker_nudge, #343):
#   - only "❯" (claude's own prompt glyph, never the "❯>" leniency used
#     elsewhere in this file for other providers' menus) so an unrelated
#     shell's "$"/">" prompt can't collide;
#   - the prompt line must be EXACTLY the glyph after stripping — any
#     leftover typed/pasted text fails the match, so a genuine unsent
#     paste is never swallowed into "ready";
#   - requires the pattern on BOTH sides of a forced resize-redraw (see
#     PtySession.resize()'s #343 note) before a caller treats it as
#     confirmed-idle, so a screen caught mid-repaint (which could
#     coincidentally show a bare "❯" for one frame) doesn't false-positive.
_COMPOSER_BORDER_RE = re.compile(r"^[─━═-]{8,}$")
_COMPOSER_EMPTY_PROMPT_RE = re.compile(r"^❯$")


def _is_claude_empty_composer(lines: list[str]) -> bool:
    """True when the bottom of the screen is claude's bordered input box with
    a bare, empty prompt — see the module note above this function.

    (#588) A live watchdog false-positive showed the composer chrome has
    since dropped its bottom border entirely for at least one build:
        ──────────────────────────────────────────── (border)
        ❯                                              (prompt, no hint text)
        (blank row(s))
          ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents
    Both shapes are recognised: the original border/❯/border sandwich, and
    border → bare "❯" → (blank rows) → a footer-chrome line
    (`_FOOTER_CHROME_LINE_MARKERS`), no closing border required for the
    latter. `lines` is trimmed of trailing blank screen padding first (like
    `_ready_region`) so a composer that doesn't sit on the terminal's very
    last row isn't pushed out of the tail window by that padding.

    (#588 follow-up) The borderless shape's composer chrome (border → ❯ →
    blank → footer line) still renders on screen WHILE claude is generating
    — the busy spinner line sits above this window, out of the
    `_READY_TAIL_ROWS` slice this function scans, so the structural match
    alone can't tell "idle with an empty prompt" apart from "mid-turn, empty
    prompt because nothing's been typed yet". A stuck-marker nudge that reads
    this as an idle composer during a genuine hang treats it as recovered and
    never escalates — exactly the #343 hang this fallback exists to catch.
    Checking `_has_busy_spinner_line` first (same shared marker the ordinary
    `_classify_ready` path already checks) closes that gap for both shapes."""
    if _has_busy_spinner_line(_ready_region(lines)):
        return False
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    window = [ln.strip() for ln in lines[max(0, end - _READY_TAIL_ROWS) : end]]
    tail = [ln for ln in window if ln]
    for i in range(len(tail) - 2):
        top, mid, bot = tail[i], tail[i + 1], tail[i + 2]
        if (
            _COMPOSER_BORDER_RE.match(top)
            and _COMPOSER_EMPTY_PROMPT_RE.match(mid)
            and _COMPOSER_BORDER_RE.match(bot)
        ):
            return True
    for i, ln in enumerate(window):
        if not _COMPOSER_BORDER_RE.match(ln):
            continue
        j = i + 1
        if j >= len(window) or not _COMPOSER_EMPTY_PROMPT_RE.match(window[j]):
            continue
        j += 1
        while j < len(window) and not window[j]:
            j += 1
        if j < len(window) and any(m in window[j].lower() for m in _FOOTER_CHROME_LINE_MARKERS):
            return True
    return False


# Placeholder(s) a provider renders in its input box for a bracketed
# multi-line paste — presence in the input region confirms the paste actually
# landed (vs a swallowed paste that leaves the box empty — #26). Each entry
# here is a CONFIRMED, live-captured wording (never a guess — see
# NO_PASTE_PLACEHOLDER_GAPS below for the providers this doesn't cover yet):
#   - claude: "[Pasted text +42 lines]" (original #26/#79 finding)
#   - codex: "[Pasted Content 26889 chars]" — confirmed via events.log
#     2026-09-05 (#489): a reviewer/codex pane sat idle at exactly this
#     placeholder for 9 stuck_pane_recover cycles because this table only
#     ever matched claude's wording ("[pasted text"), so shows_pending_input()
#     read False and the stuck-paste self-heal (_maybe_submit_stuck_paste,
#     orchestrator.py, and _delayed_enter_verified, lead_inbox.py) never
#     fired a resend — the idle watchdog escalated straight to full
#     recover/respawn instead, looping forever on the same swallowed Enter.
_PASTED_PLACEHOLDERS: tuple[str, ...] = (
    "[pasted text",  # claude
    "[pasted content",  # codex
)

# gemini/opencode/cursor have no confirmed placeholder wording captured
# yet — left OUT of _PASTED_PLACEHOLDERS rather than guessed (a wrong string
# either matches nothing, same as today, or worse, false-positives on
# unrelated screen text). shows_pending_input() still works for these
# providers via the fragment fallback below, but only while the pasted
# content is short enough to render inline — a long paste that collapses to
# one of these providers' own (unknown) placeholder would still be missed by
# the stuck-paste self-heal, same failure shape as #489. Flagged to issue
# #103 (2026-09-05) per the multi-provider directive — never silently
# assumed covered. Mirrors the same "document instead of guess" policy as
# pane_env.NO_AUTOUPDATE_KNOB_GAPS / provider_update.NO_UPDATE_MECHANISM_GAPS.
NO_PASTE_PLACEHOLDER_GAPS: dict[str, str] = {
    "gemini": "no live-captured bracketed-paste placeholder wording yet",
    "opencode": "no live-captured bracketed-paste placeholder wording yet",
    "cursor": "no live-captured bracketed-paste placeholder wording yet",
}

# Leading chars of the content to look for as a fallback presence signal when a
# short paste rendered inline (no placeholder).
_INPUT_FRAGMENT_LEN: int = 24
_EMPTY_PROMPT_PLACEHOLDERS: tuple[str, ...] = (
    "ask codex to do anything",
    # #738: claude 2.1.283's empty-composer HINT, captured live 2026-09-26 as
    # `❯ Try "edit <filepath> to..."` (the glyph carries a zero-width space, so
    # match only the stable leading words). Required by the divider fallback in
    # `_input_has_content`: without it an idle claude composer reads as a
    # non-empty prompt and the pane would never be judged idle again.
    'try "edit <',
    "? for shortcuts",
    "? for help",
    "type your message or",
    "type your message",
    "ask anything...",
    # #1121: claude/agy replace the empty composer with this hint once a
    # message sent mid-turn has joined their queue (live transcript,
    # 2026-12-20 qa pane). It is a hint, not a draft.
    "press up to edit queued messages",
)
#: #1121: composer hint that proves the box is empty and a message is queued.
_QUEUED_HINT = "press up to edit queued messages"
_PROMPT_LINE_PREFIX_RE = re.compile(r"^[›❯]\s*(.*)$")
_DIVIDER_LINE_RE = re.compile(r"^[─\-═]{4,}\s*$")
_STATUS_CHROME_KEYWORDS: tuple[str, ...] = (
    "gpt-",
    "fast off",
    "fast on",
    "bypass permissions",
    "shift+tab to cycle",
    "? for shortcuts",
    "? for help",
    "% left",
    "esc to interrupt",
    "esc to cancel",
    "← for agents",
    "tab to queue message",
)


_ESC_SEQ_RE = re.compile(r"\[[0-9;?]*[ -/]*[@-~]")


def _fragment_key(text: str) -> str:
    """Lowercased, escape-sequence-free, combining-mark-free form of *text* for
    the composer-presence substring check (#763)."""
    text = _ESC_SEQ_RE.sub("", text).strip().lower()
    return "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))


def _input_has_content(region: str, fragment: str, *, glyph_only: bool = False) -> bool:
    """True when the bottom input region shows pasted/typed content.

    Three signals:
    1. Known multi-line paste placeholders (_PASTED_PLACEHOLDERS).
    2. Leading fragment of expected text (when fragment passed).
    3. Prompt glyph (›, ❯) followed by unsubmitted text in the active composer (#729).
       Scoped specifically to the composer line (below the lowest divider, or the last
       prompt line immediately preceding the status footer). Never matches prompt lines
       from earlier history turns or '>' markdown quotes.
    #738 widened that scope twice, both from live captures, never from guessed
    wording: a WRAPPED draft is read as one composer (an indented continuation
    row is part of the draft, a column-0 one is not), and when the block below
    the last divider holds no prompt glyph at all the block ABOVE it is retried
    so claude's `DIVIDER / ❯ / DIVIDER / footer` composer is reachable.
    The region is already lowercased by ``_ready_region``."""
    if not glyph_only:
        if any(marker in region for marker in _PASTED_PLACEHOLDERS):
            return True
        # #763: compare mark-stripped text on both sides. The fragment can be the
        # head of a bracketed-paste payload (leading ESC[200~), and pyte drops
        # Thai combining marks (์ ็ ั …) when it renders the composer, so a long
        # Thai task sitting inline never matched a raw substring — the stuck
        # draft read as "no pending input" and the delivery was marked accepted.
        frag = _fragment_key(fragment)[:_INPUT_FRAGMENT_LEN]
        # #1121: with the queued hint in the composer row the box is empty, so
        # the fragment can only be the queued/submitted echo above it. Reading
        # that echo as a stuck draft sent Enter again and again into a pane
        # that had already taken the message, then reported it as stuck.
        queued_hint = any(
            (m := _PROMPT_LINE_PREFIX_RE.match(ln.strip())) and _QUEUED_HINT in m.group(1)
            for ln in region.splitlines()
        )
        if bool(frag) and not queued_hint and frag in _fragment_key(region):
            return True

    # #738: raw rows, not pre-stripped ones — the WRAPPED-draft rule below has to
    # see a row's left indent to tell a composer continuation from history.
    raw = [ln for ln in region.splitlines() if ln.strip()]
    if not raw:
        return False

    div_indices = [i for i, ln in enumerate(raw) if _DIVIDER_LINE_RE.match(ln.strip())]
    if div_indices:
        candidate_lines = raw[div_indices[-1] + 1 :]
    else:
        candidate_lines = raw

    prompt_indices = [
        i for i, ln in enumerate(candidate_lines) if _PROMPT_LINE_PREFIX_RE.match(ln.strip())
    ]
    if not prompt_indices and div_indices:
        # #738: claude's composer is a bordered sandwich -- DIVIDER / ❯ <text> /
        # DIVIDER / footer -- so the rows below the last divider are the footer
        # chrome alone and the composer is unreachable from there. A live
        # claude 2.1.283 capture (own PtySession, 110x36, 2026-09-26) shows
        # both shapes, and they differ ONLY above that closing divider:
        #   idle  row9 ────  row10 ❯ Try "edit <filepath> to..."  row11 ────
        #   draft row9 ────  row10 ❯ Count slowly and deliberately from 1
        #                      row11   to 400 in your reply ... and take
        #                      row12   your time. Do not use any tools.
        #                      row13 ────  row14   ⏵⏵ bypass permissions on
        # So when the block below the last divider holds no prompt glyph, retry
        # on the block ABOVE it (bounded by the divider before that). This stays
        # a fallback: codex has no closing divider and keeps the original path.
        # The idle shape is held False by claude's hint placeholder in
        # `_EMPTY_PROMPT_PLACEHOLDERS` (same live capture) — without that entry
        # every idle claude pane would read as "has pending input" and silently
        # stop receiving nudges, which is why the two edits belong together.
        upper_start = div_indices[-2] + 1 if len(div_indices) >= 2 else 0
        candidate_lines = raw[upper_start : div_indices[-1]]
        prompt_indices = [
            i for i, ln in enumerate(candidate_lines) if _PROMPT_LINE_PREFIX_RE.match(ln.strip())
        ]
    if not prompt_indices:
        return False

    composer_idx = prompt_indices[-1]
    prompt_line = candidate_lines[composer_idx].strip()

    # #738: a draft longer than one row WRAPS, and the wrap continuation is not
    # status chrome — the first cut of this function bailed on the first
    # non-chrome row after the prompt line and so reported a two-row codex
    # reminder as "nothing pending" (live capture, codex 0.157.1, 468/468
    # samples). Continuation is positional: a row is still inside the composer
    # while it is INDENTED (both codex and claude wrap their composer by two
    # columns), so accept an indented non-chrome row as part of the draft and
    # keep rejecting a column-0 non-chrome row, which is the history-echo case
    # #729 was defending against.
    for fl in candidate_lines[composer_idx + 1 :]:
        fl_stripped = fl.strip()
        if _DIVIDER_LINE_RE.match(fl_stripped):
            continue
        if any(kw in fl_stripped for kw in _STATUS_CHROME_KEYWORDS):
            continue
        if fl != fl.lstrip():
            continue
        # Column-0, non-chrome text after the prompt line means it's history output.
        return False

    m = _PROMPT_LINE_PREFIX_RE.match(prompt_line)
    if not m:
        return False
    rest = m.group(1).strip()
    if not rest:
        return False
    if any(p in rest for p in _EMPTY_PROMPT_PLACEHOLDERS):
        return False
    return True


# Canonical (screen_text, fragment, expected) cases for pasted_placeholder_selftest()
# — bakes the confirmed placeholder wordings above so an upstream CLI reword
# is caught by `takkub doctor` instead of silently breaking the stuck-paste
# self-heal again (#489).
_PASTE_PLACEHOLDER_SELFTEST_CASES: tuple[tuple[str, str, bool], ...] = (
    ("[Pasted text +42 lines]\nbypass permissions", "", True),  # claude
    (
        "› [Pasted Content 27000 chars]\nsend a message",
        "",
        True,
    ),  # codex — the #489 incident screen
    ("Welcome to Claude Code\nbypass permissions", "", False),  # empty composer
)


def pasted_placeholder_selftest() -> list[str]:
    """Run the canned paste-placeholder screens through `_input_has_content`
    and return human-readable failures (empty = all good). Called by doctor
    so an upstream CLI reword of its placeholder wording surfaces as a
    diagnostic instead of silently starving the stuck-paste self-heal (#489)."""
    failures: list[str] = []
    for text, fragment, expected in _PASTE_PLACEHOLDER_SELFTEST_CASES:
        got = _input_has_content(text.lower(), fragment)
        if got != expected:
            first = text.splitlines()[0] if text else ""
            failures.append(
                f"paste-placeholder selftest: {first!r} expected pending={expected}, got {got}"
            )
    return failures


# Canonical sample screens with their expected verdict — bake the behaviour so a
# marker going stale is caught by `takkub doctor` instead of silently breaking
# the idle watchdog. Each tuple is (screen_text, expected_is_ready, provider) —
# the provider tag (issue #103 Phase 0, design §5.6) says which spec the case
# "belongs to" and is used by ready_marker_selftest() to ALSO verify the case
# classifies correctly under that provider's own rules alone (no help from
# the other two specs' markers) — see _classify_ready_for_provider below.
_READY_SELFTEST_CASES: tuple[tuple[str, bool, str], ...] = (
    ("> \n? for shortcuts            Gemini 3.5 Flash (Medium)", True, "gemini"),  # agy idle
    # agy account gates can coexist with the normal idle footer but still
    # swallow Enter; both observed 2026-07-24 in issue #126 transcripts.
    ("⣷  Signing in...\n? for shortcuts", False, "gemini"),
    ("⚠ Verifying your account...\n? for shortcuts", False, "gemini"),
    # CORRECTED (#346): this case used to expect ready=True on the theory
    # that "please try again shortly" means the account check failed and
    # dropped back to a normal composer. A live incident (2026-08-22)
    # disproved that — this exact screen was frozen, accepting no input,
    # while cockpit's old rule read it as idle and blind-delivered a task
    # into it (silently lost, later reported as `delivery-uncertain`). The
    # trailing ">" is decorative chrome on this banner, not a live prompt —
    # see PtySession.account_pending_reason() for the correct handling.
    (
        "⚠ Verifying your account...\n"
        "  L We're finishing verifying your account eligibility.\n"
        "    This usually takes a moment. Please try again shortly.\n\n"
        "> ",
        False,
        "gemini",
    ),
    # agy busy: even if the '? for shortcuts' footer persists, an active
    # interrupt indicator is a hard blocker → not ready (no premature done-nudge).
    ("Thinking... (esc to interrupt)\n? for shortcuts", False, "gemini"),  # agy busy
    ("Type your message or @path/to/file", True, "gemini"),  # gemini CLI (legacy) idle
    ("Thinking... (esc to cancel, 12s)\nType your message or @path", False, "gemini"),  # busy
    (
        "Gemini CLI update available! 0.46.0 -> 0.47.0\nType your message or @path",
        True,
        "gemini",
    ),
    ("Gemini CLI update available! 0.46.0 -> 0.47.0", True, "gemini"),  # passive footer alone
    (
        "OpenAI Codex (v1.2.3)\nupdate available! run npm i -g @openai/codex",
        False,
        "codex",
    ),  # codex splash
    # codex banner alone, no composer status bar yet (#99): the earliest paint
    # after spawn, before codex has finished booting its own MCP servers. Must
    # NOT read ready — task delivery racing this window pasted into a composer
    # that was about to go busy with its own "esc to interrupt" MCP-boot
    # indicator, stranding the paste unsubmitted (root cause, issue #99).
    ("OpenAI Codex (v1.2.3)", False, "codex"),  # codex banner alone (no status bar)
    # codex idle: banner has scrolled off, only the composer status bar remains
    # in the tail region (captured via direct pty spawn, issue #26).
    (
        "gpt-5.5 medium · ~/project · 5h 79% left · weekly 86% left · Fast off",
        True,
        "codex",
    ),
    # codex busy: "esc to interrupt" hard blocker overrides the status bar,
    # which is still on screen mid-turn.
    (
        "Thinking...(esc to interrupt)\ngpt-5.5 medium · ~/project · Fast off",
        False,
        "codex",
    ),
    # codex MCP boot: same hard blocker covers the "Booting MCP server:
    # codex_apps" phase, which also renders the status bar underneath.
    (
        "• Booting MCP server: codex_apps (0s • esc to interrupt)\n"
        "gpt-5.5 medium · ~/project · Fast off",
        False,
        "codex",
    ),
    ("bypass permissions", True, "claude"),  # claude idle
    ("(esc to interrupt) building...\nbypass permissions", False, "claude"),  # claude busy
    # 2026-08-25: idle footer with a background agent/shell running — the
    # "esc to interrupt" segment lives ON the footer line, not on a spinner
    # line, and the composer is accepting input. Must read READY.
    (
        "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents",
        True,
        "claude",
    ),
    # …but a real spinner above that same footer is still busy.
    (
        "✻ Churning… (esc to interrupt)\n"
        "❯ \n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents",
        False,
        "claude",
    ),
    # #391 (2026-08-26 live finding): the currently-shipping Claude Code
    # build renders "esc to interrupt" on the SAME footer line even with NO
    # background task at all — three real Lead panes read READY continuously
    # while actively working (idle_reminder firing every ~90s, harvest_hint
    # at +10min, `takkub status` showing fresh progress the whole time).
    # Must stay busy: no "for agents"/"N shell" evidence backs this
    # particular "esc to interrupt".
    (
        "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt",
        False,
        "claude",
    ),
    # #587 C2 (live finding): a genuinely idle Lead pane whose footer still
    # shows "esc to interrupt" with no background work, but the composer
    # ALSO shows "Press up to edit queued messages" — a leftover queued-
    # message slot, not proof of an active turn. Must read READY (verbatim
    # real capture, minus the ANSI/pyte row-fill).
    (
        "❯ Press up to edit queued messages\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents",
        True,
        "claude",
    ),
    # Same queued-message evidence alone (no "for agents" either) — the
    # neutralizer must not depend on background-segment evidence also
    # being present.
    (
        "❯ Press up to edit queued messages\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt",
        True,
        "claude",
    ),
    # Same finding via the bare spinner line alone — the build's spinner no
    # longer carries its own "(esc to interrupt)" suffix (captured shape:
    # "✻ sock-hopping… 3") — with a completely plain idle footer underneath.
    (
        "✻ sock-hopping… 3\n❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)",
        False,
        "claude",
    ),
    # Busy AND background task at once: the footer's "esc to interrupt" gets
    # neutralized (background evidence present), but the bare spinner line
    # alone must still keep this busy.
    (
        "✻ sock-hopping… 3\n"
        "❯ \n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← for agents",
        False,
        "claude",
    ),
    # --- #26 hardening (558fcbe cross-check, gemini+codex) ---
    # codex update splash + status bar footer: the 'update available!' blocker
    # precedes 'fast off/on' in _READY_RULES → stays not-ready.
    (
        "update available! run npm i -g @openai/codex\ngpt-5.5 medium · ~/project · Fast off",
        False,
        "codex",
    ),
    # codex idle, 'Fast on' variant — the on/off toggle both mark ready.
    (
        "gpt-5.5 medium · ~/project · weekly 86% left · Fast on",
        True,
        "codex",
    ),  # codex idle (fast on)
    # cross-provider contamination: a busy pane whose bottom rows quote
    # 'fast off' still shows its hard blocker, which wins before ready rules.
    # (_classify_ready checks hard blockers first, before any ready marker.)
    # Tagged "claude" for the per-provider pass — claude's own hard blockers
    # include 'esc to interrupt' too, so the case is self-contained there
    # without needing codex's 'fast off' rule at all.
    ("(esc to interrupt) building...\nsomeone mentions fast off", False, "claude"),
    # #276 round 3 (2026-09-02, codex-cli 0.152.0): the composer's own footer
    # reworded from "? for help" to "? for shortcuts" — a live 3-pane
    # incident (reviewer/codex/critic, saas_admin_amb) proved the tight
    # `_ready_region` window never actually sees this pane's `model:`/
    # `directory:` banner box at all (it scrolls out well above the 6-row
    # window), so "ask codex" alone already carries this case — this fixture
    # pins that the reworded footer doesn't silently break it.
    ("› Ask Codex to do anything\n  ? for shortcuts", True, "codex"),
)


def _classify_ready_for_provider(text_lower: str, provider: str) -> bool:
    """Same precedence as _classify_ready, scoped to ONE provider's own spec.

    Used only by ready_marker_selftest() to prove a tagged case classifies
    correctly from that provider's rules alone — i.e. it doesn't secretly
    depend on another provider's marker being present in the compat concat.
    Ignores TAKKUB_EXTRA_READY_MARKERS, like the shipped-table self-test
    itself. (issue #103 Phase 0, design §5.6)"""
    spec = PROVIDER_REGISTRY[provider]
    # #391: keep in lockstep with _classify_ready's own spinner check (applied
    # there unconditionally, not part of any spec's own `ready_hard_blockers`)
    # — otherwise a case that classifies busy only via `_has_busy_spinner_line`
    # would pass the combined-table check and fail this per-provider one.
    if _has_busy_spinner_line(text_lower):
        return False
    blocker_text = _blocker_scan_text(text_lower)
    for b in spec.ready_hard_blockers:
        if b in blocker_text:
            # REMOVED (#346): see the matching note in _classify_ready above.
            return False
    for rule in spec.ready_rules:
        if rule.marker in text_lower:
            return rule.ready_when
    return False


def ready_marker_selftest() -> list[str]:
    """Run the canned ready/busy screens through _classify_ready and return a
    list of human-readable failures (empty = all good). Called by doctor so a
    stale ready marker surfaces as a diagnostic rather than a silent stall. The
    env override is intentionally ignored here — the self-test validates the
    SHIPPED table. (M4#17)

    Each case is also checked against its tagged provider's spec ALONE
    (issue #103 Phase 0) — this is the check that would have caught the
    "gemini cli update available!" / "update available!" substring collision
    independent of concat order, since it fails if a case secretly relies on
    another provider's rule being present in the combined table."""
    failures: list[str] = []
    saved = os.environ.pop("TAKKUB_EXTRA_READY_MARKERS", None)
    try:
        for text, expected, provider in _READY_SELFTEST_CASES:
            got = _classify_ready(text.lower())
            if got != expected:
                first = text.splitlines()[0] if text else ""
                failures.append(
                    f"ready-marker selftest: {first!r} expected ready={expected}, got {got}"
                )
            got_spec_only = _classify_ready_for_provider(text.lower(), provider)
            if got_spec_only != expected:
                first = text.splitlines()[0] if text else ""
                failures.append(
                    f"ready-marker selftest ({provider} spec alone): {first!r} "
                    f"expected ready={expected}, got {got_spec_only}"
                )
    finally:
        if saved is not None:
            os.environ["TAKKUB_EXTRA_READY_MARKERS"] = saved
    return failures


# ── Claude usage-limit detection ────────────────────────────────────────────
# When a claude pane hits the plan's usage limit it stops producing output and
# prints a "limit reached … resets <time>" banner. Without detection the idle
# watchdog mistakes this for "finished but forgot takkub done" and nags every
# 90s (and eventually force-respawns into the same limit). These markers let
# the orchestrator recognise the state, suppress the watchdog, and notify when
# the limit resets instead.
#
# ⚠ The exact wording + time format are Claude-Code-version-dependent and must
# be verified against a real limit banner. Override without a code change via
# TAKKUB_RATE_LIMIT_MARKERS (comma-separated substrings, lower-case).
#
# Markers must be REACHED-STATE phrases, never the bare topic words. The bare
# "usage limit" marker false-positived on Claude Code v2.1.198's Fable-5 promo
# notice ("…use up to 50% of your plan's weekly usage limit on Fable 5. If you
# hit your limit…"), shown on EVERY fresh pane during the promo window. The
# false flag suppressed the idle watchdog for the 5 h fallback, which starved
# the reminder that rescues a swallowed task submit — panes sat on
# "[Pasted text +N lines]" forever (the QA fan-out stuck-paste incident,
# events.log 2026-07-02 09:20 resets_in_s=18000 ×3). Promo/marketing text talks
# about limits hypothetically ("if you hit your limit"); a real banner declares
# the limit HIT ("limit reached", "you've reached your usage limit") or names
# the reset ("your limit will reset at 3pm").
#
# #301: this table now lives as provider_spec.GENERIC_QUOTA_MARKERS (imported
# above as _DEFAULT_RATE_LIMIT_MARKERS) so a non-claude provider can OR its
# own confirmed wording into the same baseline via quota_markers_for() — see
# that module's "quota/usage-limit detection" section for the content itself
# and the per-provider tables (gemini/agy's field-verified "individual quota
# reached", codex's provisional reached-state phrasing).


def _rate_limit_markers() -> tuple[str, ...]:
    override = os.environ.get("TAKKUB_RATE_LIMIT_MARKERS", "").strip()
    if override:
        return tuple(m.strip().lower() for m in override.split(",") if m.strip())
    return _DEFAULT_RATE_LIMIT_MARKERS


# Reset clock-time, e.g. "resets 3pm", "resets at 3:30pm", "reset at 14:00".
# #595 (field-verified 2026-09-14): also matches Claude Code's "continuing
# automatically at 10pm" wording — the actual banner text was "Usage limit
# reached · continuing automatically at 10pm · esc to cancel", which neither
# this regex's original "reset(s) at" phrasing nor _DURATION_RESET_RE's
# "resets in" phrasing matched, so every hit fell through to
# _RATE_LIMIT_FALLBACK_SEC (a flat 5h) even though the banner itself named
# the exact reset time — real incident: `rate_limit_detected` logged
# `resets_in_s: 18000` at 22:00:05 for a banner whose own text said 10pm
# (i.e. now), and the pane went on to finish its task 4 minutes later.
_RESET_TIME_RE = re.compile(
    r"(?:reset[s]?(?:\s+at)?|continuing\s+automatically\s+at|try\s+again\s+at)\s+"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
    re.IGNORECASE,
)
# Reset DURATION, e.g. gemini/agy's "Resets in 1h53m57s" (#301, field-verified
# 2026-08-18) — a countdown from now, not a clock-time-of-day like claude's
# banner above, so it needs its own parser rather than reusing _RESET_TIME_RE.
# At least one of h/m/s must be present with a real digit (an empty match —
# "resets in" with nothing after it — must not silently mean "0 seconds").
_DURATION_RESET_RE = re.compile(
    r"resets?\s+in\s+(?:(?P<h>\d+)\s*h)?\s*(?:(?P<m>\d+)\s*m)?\s*(?:(?P<s>\d+)\s*s)?",
    re.IGNORECASE,
)
# Fallback window when the banner is present but no parseable time is found —
# Anthropic's rolling window is ~5h, so wait that long before re-checking.
_RATE_LIMIT_FALLBACK_SEC = 5 * 60 * 60


def _parse_duration_reset(text: str, now: float) -> float | None:
    """Given lower-cased pane text, return `now` + the "resets in XhYmZs"
    countdown, or None if no such duration phrase is present / it has no
    digits at all (see _DURATION_RESET_RE's module note)."""
    m = _DURATION_RESET_RE.search(text)
    if not m:
        return None
    h = int(m.group("h") or 0)
    mnt = int(m.group("m") or 0)
    s = int(m.group("s") or 0)
    if h == 0 and mnt == 0 and s == 0:
        return None
    return now + h * 3600 + mnt * 60 + s


def _parse_rate_limit_reset(
    text: str, now: float, markers: tuple[str, ...] | None = None
) -> float | None:
    """Given lower-cased pane text, return the epoch the usage limit resets at,
    or None if no limit banner is present.

    *markers* defaults to the claude-only env-overridable table
    (`_rate_limit_markers()`) for back-compat; a caller checking a specific
    provider passes its own resolved list instead (#301) —
    `PtySession.rate_limit_reset_at()` does this via `_resolve_quota_markers()`.

    If a banner is present, tries the duration form first ("resets in
    XhYmZs" — gemini/agy, #301) then the clock-time form ("resets 3pm" —
    claude); if neither parses, falls back to now + ~5h so the watchdog
    still backs off rather than nagging forever.
    """
    active_markers = markers if markers is not None else _rate_limit_markers()
    if not any(m in text for m in active_markers):
        return None
    duration = _parse_duration_reset(text, now)
    if duration is not None:
        return duration
    m = _RESET_TIME_RE.search(text)
    if not m:
        return now + _RATE_LIMIT_FALLBACK_SEC
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = (m.group(3) or "").lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return now + _RATE_LIMIT_FALLBACK_SEC
    lt = time.localtime(now)
    target = time.struct_time(
        (lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, lt.tm_wday, lt.tm_yday, lt.tm_isdst)
    )
    epoch = time.mktime(target)
    if epoch <= now:  # clock time already passed today → it means tomorrow
        epoch += 24 * 60 * 60
    return epoch


# #704: screen lines that are the cockpit's OWN words (or a log/notice the
# pane is quoting), never a provider banner. The quota detector scanned the
# Lead pane, found `[system] qa (codex) hit quota ("hit your usage limit")`
# — a notice the cockpit itself had just injected — and flagged the LEAD as
# quota-hit (prod marnop 2026-09-22 17:42:57, six seconds after the notice
# landed). Its usage probe said 3 % six times in a row, the #595 fallback
# then rerouted anyway, and the takeover brief quoted the old screen (banner
# text included) into each replacement Lead: three forced Lead respawns in
# ten minutes. A real banner line never carries these tokens.
_COCKPIT_NOTICE_LINE_TOKENS: tuple[str, ...] = (
    "[system]",
    "[auto-resume]",
    "[idle-at-prompt]",
    "hit quota",
    "quota-hit",
    "quota-banner",
    "usage-limit banner",
    "rate_limit_detected",
    '"event":',
    "takkub ",
)


def _strip_cockpit_notice_lines(lines) -> str:
    """Lower-cased screen text with cockpit-authored / quoted-log lines
    removed (#704) — the text every quota-marker scan must run on."""
    kept = []
    for ln in lines:
        low = ln.lower()
        if any(tok in low for tok in _COCKPIT_NOTICE_LINE_TOKENS):
            continue
        kept.append(low)
    return "\n".join(kept)


_QUOTA_BANNER_STARTS = (
    "usage limit reached",
    "rate limit reached",
    "limit reached",
    "individual quota reached",
    "you've hit your usage limit",
    "you've hit your rate limit",
    "you've hit your session limit",
    "you've hit your weekly limit",
    "you've reached your usage limit",
    "you have reached your usage limit",
    "your limit will reset",
    "out of usage",
    "free usage limit reached",
)


def _quota_banner_text(lines) -> str:
    """Keep banner-shaped screen lines, not an agent's quoted discussion (#743)."""
    clean = _strip_cockpit_notice_lines(lines).splitlines()
    banner = []
    for line in clean:
        # Claude nests provider errors under a tool result with a tree
        # connector ("└ You've hit your session limit …"). It is still the
        # CLI's live quota banner, not an agent quoting the banner in prose.
        # Codex (2026-10-08 prod screen) prints its error with a "■" bullet,
        # a typographic apostrophe ("You’ve") and wraps the reset clause
        # onto its own line ("try again at 12:39 PM.") — none of which the
        # claude-shaped checks matched, so a codex limit was never detected
        # and the task never moved off the spent account.
        candidate = line.replace("’", "'").strip().lstrip("⚠! └⎿■●").strip()
        if candidate.startswith("retrying in ") and "·" in candidate:
            # #988 opencode: "⚠ Retrying in 310s · attempt 4 · Free usage
            # limit reached. …" — the error is the last "·" segment.
            candidate = candidate.rsplit("·", 1)[-1].strip()
        if candidate.startswith(_QUOTA_BANNER_STARTS):
            banner.append(candidate)
        elif banner and candidate.startswith(
            ("resets ", "reset at ", "continuing automatically", "try again at ")
        ):
            banner.append(candidate)
    return "\n".join(banner)


# Non-blank rows allowed below a banner for it to still count as the pane's
# latest output: the composer chrome every CLI repaints under its last line
# (borders, input row, status/context row, hint row, an "Error ID" line).
_QUOTA_BANNER_TRAILING_ROWS = 12


def _quota_banner_state(lines, markers: tuple[str, ...]) -> str:
    """Where the quota banner sits on the screen (#1008/#1009/#1010/#1020):

    - ``"none"``     — no banner-shaped line for *markers*.
    - ``"retrying"`` — the CLI's own live retry status carries it (opencode's
      "Retrying in 279s · attempt 4 · Free usage limit reached"): the CLI is
      saying, right now, that it is blocked and will stay blocked.
    - ``"latest"``   — the banner is the last thing the pane printed.
    - ``"stale"``    — the pane kept printing after it (agy drops to another
      model and carries on), so the banner is history, not a block.

    The usage probe cannot answer for every provider or every per-model
    quota; this is the evidence the confirm loop falls back on instead of
    guessing "probably quoted text"."""
    rows = list(lines)
    last_idx = -1
    retrying = False
    for idx, raw in enumerate(rows):
        low = raw.lower()
        if any(tok in low for tok in _COCKPIT_NOTICE_LINE_TOKENS):
            continue
        candidate = low.replace("’", "'").strip().lstrip("⚠! └⎿■●").strip()
        is_retry = candidate.startswith("retrying in ") and "·" in candidate
        if is_retry:
            candidate = candidate.rsplit("·", 1)[-1].strip()
        if candidate.startswith(_QUOTA_BANNER_STARTS) and any(m in candidate for m in markers):
            last_idx = idx
            retrying = is_retry
    if last_idx < 0:
        return "none"
    if retrying:
        return "retrying"
    trailing = sum(1 for row in rows[last_idx + 1 :] if row.strip())
    return "latest" if trailing <= _QUOTA_BANNER_TRAILING_ROWS else "stale"


def _resolve_quota_markers(provider: str) -> tuple[str, ...]:
    """Markers to check for `provider`'s quota/usage-limit state (#301):
    the `TAKKUB_RATE_LIMIT_MARKERS` env override if set (same override
    `_rate_limit_markers()` honors, useful for debugging any provider), else
    `provider_spec.quota_markers_for(provider)` (that provider's own
    confirmed list + the generic cross-provider baseline)."""
    override = os.environ.get("TAKKUB_RATE_LIMIT_MARKERS", "").strip()
    if override:
        return tuple(m.strip().lower() for m in override.split(",") if m.strip())
    return quota_markers_for(provider)


# gemini/agy footer model label, e.g. "Gemini 3.1 Pro · high" (idle) or
# "Gemini 3.5 Flash (Medium)" (legacy CLI, see the ready-marker fixture at
# module top) — confirmed shape only; used by PtySession.current_model_label()
# to surface a silent Pro→Flash quota-downgrade (#301).
_GEMINI_MODEL_RE = re.compile(
    r"(Gemini [\d.]+ (?:Pro|Flash)(?:\s*\([^)]*\))?(?:\s*[·:]\s*\w+)?)", re.IGNORECASE
)


# Console windows opened AFTER a pane spawns (#330 follow-up). The spawn-time
# sweep above only watches the 3.5 s around the PTY starting, which was enough
# for the conhost pywinpty surfaces — but codex opens a `pwsh.exe` shell-tool
# host on every shell command it runs, minutes into a session, and nothing was
# left watching for those. One process-wide timer handles every pane (a timer
# per pane would multiply an EnumWindows sweep by the pane count for no gain),
# and `hide_own_console_windows` restricts hiding to this process's own tree
# so a terminal the USER opened is never touched.
# 250ms, not the original 2s: this sweeper HIDES a console window after it has
# already been shown, so its interval IS the worst-case flash the user sees.
# The cost that made 2s look prudent isn't there — measured on this box,
# `hide_own_console_windows` in steady state (nothing new to rule on; the
# parent walk only runs for genuinely new hwnds) is **0.53 ms**, i.e. 0.2% of
# one core at 250ms. A window that appears right after a sweep is now visible
# for ~0.25s instead of ~2s.
#
# This does NOT make the flash impossible — only short. Eliminating it needs
# the window to never be shown in the first place, which we cannot do for a
# console created by a process we did not spawn (codex -> pwsh, npm -> cmd);
# a `SetWinEventHook(EVENT_OBJECT_SHOW)` hook would hide it on the event
# instead of on a poll. Not done here: unlike this timer it is a global hook
# with no CI mileage, and the first version of this sweeper already took the
# Windows CI job down with a silent Qt abort (#330 follow-up).
_CONSOLE_SWEEP_S = 0.25
_console_sweeper: threading.Thread | None = None
_console_sweeper_stop: threading.Event | None = None
_console_hwnds_seen: set[int] = set()


def _ensure_console_sweeper() -> None:
    """Start the process-wide console sweeper once (real Windows GUI only).

    It is a daemon THREAD, not a QTimer (#437). The timer version ran
    `hide_own_console_windows` on the Qt main thread every 250 ms, and its
    ownership proof walks each new window's parent chain through psutil
    (`ppid()` + `create_time()` = an OpenProcess/NtQuery per hop). Under a
    process storm — codex opening `pwsh` per tool call, pytest-xdist workers,
    pre-commit hooks — that walk took hundreds of ms per window, times
    several windows per tick: 5 of 8 main-thread stall dumps in boot.log
    ended in exactly that frame, 1.5–2.3 s each, 17.9 s at worst. Nothing in
    the sweep needs the GUI thread: EnumWindows, the parent walk and
    `ShowWindow(SW_HIDE)` on a foreign HWND all work from any thread.

    Guards kept from the timer era (both learned when the first version took
    CI's Windows job down with a silent Qt abort at 78% of the suite):

    * `offscreen` platform → don't start at all. Under the test QPA there are
      no OS windows to hide, so the sweep is pure cost — and a process-wide
      worker started inside one test keeps running through every later one.
    * tied to the application's lifetime: `aboutToQuit` sets the stop event,
      and the thread is a daemon so it can never hold process exit open.
    """
    global _console_sweeper, _console_sweeper_stop
    if sys.platform != "win32" or _console_sweeper is not None:
        return
    app = QCoreApplication.instance()
    if app is None:
        return
    platform = getattr(app, "platformName", None)
    if callable(platform) and platform() == "offscreen":
        return

    import os

    root_pid = os.getpid()
    stop = threading.Event()

    def _loop() -> None:
        while not stop.wait(_CONSOLE_SWEEP_S):
            try:
                hide_own_console_windows(root_pid, _console_hwnds_seen)
            except Exception:
                # A sweep is cosmetic; never let it kill the worker.
                pass

    about_to_quit = getattr(app, "aboutToQuit", None)
    if about_to_quit is not None:
        try:
            about_to_quit.connect(stop.set)
        except Exception:
            pass
    worker = threading.Thread(target=_loop, name="console-sweeper", daemon=True)
    worker.start()
    _console_sweeper = worker
    _console_sweeper_stop = stop


class WritePriority(IntEnum):
    CONTROL = 0
    USER = 10
    TASK = 20
    BACKGROUND = 30


@dataclass(slots=True)
class PtyWriteMessage:
    data: str
    priority: WritePriority = WritePriority.USER
    created_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    session_generation: int | None = None
    delivery_id: str | None = None
    kind: str = "user"
    message_id: str = field(default_factory=lambda: f"write-{time.time_ns()}")
    cancelled: bool = False
    validator: Callable[[], bool] | None = field(default=None, repr=False)


# #424 paste chunking. A chunk boundary must never fall inside an escape
# sequence (the bracketed-paste markers ESC[200~ / ESC[201~ in particular —
# a split marker is exactly how paste mode ends early and the rest of the
# task turns into live keystrokes), so the payload is tokenised into
# "one escape sequence" | "one character" units first and chunks are
# assembled from whole units. Str-based so a multi-byte character is never
# split either (the writer re-encodes per platform).
_PASTE_UNIT_RE = re.compile(
    r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\\\)?|\x1b.|.", re.S
)


def split_paste_chunks(data: bytes | str, chunk_chars: int) -> list[bytes | str]:
    """Split *data* into pieces of at most *chunk_chars* characters without
    breaking escape sequences or multi-byte characters. Returns ``[data]``
    unchanged when chunking is off or the payload is short."""
    if not chunk_chars or chunk_chars <= 0:
        return [data]
    was_bytes = isinstance(data, bytes)
    text = data.decode("utf-8", "replace") if was_bytes else str(data)
    if len(text) <= chunk_chars:
        return [data]
    out: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for m in _PASTE_UNIT_RE.finditer(text):
        unit = m.group(0)
        if cur and cur_len + len(unit) > chunk_chars:
            out.append("".join(cur))
            cur, cur_len = [], 0
        cur.append(unit)
        cur_len += len(unit)
    if cur:
        out.append("".join(cur))
    if was_bytes:
        return [c.encode("utf-8") for c in out]
    return out


# #435 — `takkub done` narrated as text instead of executed. A real run
# leaves the CLI's own `ok:`/`err:` answer (or the pane closing) right after
# it; narrated text just sits there while the ledger stays "working".
_TYPED_DONE_RE = re.compile(r"(?<![\w/.-])takkub\s+done\b")
_DONE_RESULT_RE = re.compile(r"^\s*(?:ok|err|error)\s*:", re.IGNORECASE)
_TYPED_DONE_TAIL_ROWS = 14


def _is_divider(s: str) -> bool:
    return bool(_DIVIDER_LINE_RE.match(s.strip()))


def _composer_draft_top(lines: list[str]) -> int | None:
    """Row index of the composer's `›`/`❯` glyph row when it holds an unsubmitted
    draft (#748), else None. Same rule as `_input_has_content` (last glyph row in
    the draft-probe window; rows after it must be chrome/divider/indented), but
    returns the position so the caller can hide the draft rows."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    start = max(0, end - _DRAFT_PROBE_TAIL_ROWS)
    glyph = [i for i in range(start, end) if _PROMPT_LINE_PREFIX_RE.match(lines[i].strip())]
    if not glyph:
        return None
    top = glyph[-1]
    if not _input_has_content("\n".join(lines[start:end]).lower(), "", glyph_only=True):
        return None
    return top


def find_typed_done_line(lines: list[str], cursor_row: int) -> str | None:
    """Pure helper behind `PtySession.has_typed_done_text` (unit-testable)."""
    if not lines:
        return None
    lo = max(0, min(cursor_row, len(lines) - 1) - _TYPED_DONE_TAIL_ROWS + 1)
    hi = min(len(lines), cursor_row + 1)
    window = lines[lo:hi]
    for idx in range(len(window) - 1, -1, -1):
        line = window[idx]
        if not _TYPED_DONE_RE.search(line):
            continue
        # Never match a line starting with an interactive prompt glyph or shell prompt
        if line.strip().startswith(("›", "❯", "> ", "$ ", "# ")):
            continue
        # Never match a line that is part of a task brief ([ROLE: ...])
        if re.search(r"\[role:\s*\w+", line, re.IGNORECASE):
            continue
        # If this line is part of an unsubmitted multiline prompt draft at the composer
        # (immediately preceded by a prompt glyph with no subsequent prompt line after it) (#729):
        has_earlier_prompt = any(window[k].strip().startswith(("›", "❯")) for k in range(idx))
        has_later_prompt = any(
            window[k].strip().startswith(("›", "❯")) for k in range(idx + 1, len(window))
        )
        if has_earlier_prompt and not has_later_prompt:
            earlier_p_idx = max(k for k in range(idx) if window[k].strip().startswith(("›", "❯")))
            draft_lines = window[earlier_p_idx : idx + 1]
            if any(re.search(r"\[role:\s*\w+", dl, re.IGNORECASE) for dl in draft_lines):
                continue
            if all(not _is_divider(window[k]) for k in range(earlier_p_idx + 1, idx)):
                continue
        # A `$ takkub done ...`/`> takkub done` shell prompt line followed by
        # the CLI's answer means it DID run — only an unanswered mention counts.
        answered = any(_DONE_RESULT_RE.match(later) for later in window[idx + 1 :])
        if answered:
            return None
        return line.strip()
    return None


class _WriterThread(QThread):
    """Bounded, priority-aware, non-blocking PTY writer.

    Control traffic keeps reserved capacity and can evict queued background/task
    work. Staleness is checked again immediately before the native write, which
    is the only point that can protect a replacement pane session from delayed
    bytes after a host/PTY stall.
    """

    def __init__(
        self,
        proc,
        parent: QObject | None = None,
        *,
        maxsize: int = PTY_WRITER_QUEUE_MAX,
        control_reserve: int = PTY_WRITER_CONTROL_RESERVE,
        generation_getter=None,
    ) -> None:
        super().__init__(parent)
        self._proc = proc
        self._maxsize = max(4, int(maxsize))
        self._control_reserve = max(1, min(self._maxsize - 1, int(control_reserve)))
        self._generation_getter = generation_getter
        # #424: (chars, delay_ms) — see `PtySession.set_paste_chunking`.
        self.paste_chunk_chars = 0
        self.paste_chunk_delay_ms = 0
        self._queues: dict[WritePriority, deque[PtyWriteMessage]] = {
            priority: deque() for priority in WritePriority
        }
        self._condition = threading.Condition()
        self._stopping = False
        self.queue_full_count = 0
        self.stale_drop_count = 0

    @property
    def queue_depth(self) -> int:
        with self._condition:
            return sum(len(items) for items in self._queues.values())

    def _pop_next(self) -> PtyWriteMessage | None:
        for priority in WritePriority:
            items = self._queues[priority]
            if items:
                return items.popleft()
        return None

    def _evict_for(self, priority: WritePriority) -> bool:
        candidates = (
            (WritePriority.BACKGROUND, WritePriority.TASK)
            if priority == WritePriority.USER
            else (WritePriority.BACKGROUND, WritePriority.TASK, WritePriority.USER)
        )
        for candidate in candidates:
            items = self._queues[candidate]
            if items:
                items.pop()
                return True
        return False

    def run(self) -> None:
        while True:
            with self._condition:
                while not self._stopping and not any(self._queues.values()):
                    self._condition.wait()
                if self._stopping:
                    break
                message = self._pop_next()
            if message is None:
                continue
            if message.cancelled or (
                message.expires_at is not None and time.time() >= message.expires_at
            ):
                self.stale_drop_count += 1
                continue
            if message.validator is not None:
                try:
                    if not message.validator():
                        self.stale_drop_count += 1
                        continue
                except Exception:
                    self.stale_drop_count += 1
                    continue
            if message.session_generation is not None and self._generation_getter is not None:
                try:
                    if int(self._generation_getter()) != int(message.session_generation):
                        self.stale_drop_count += 1
                        continue
                except Exception:
                    self.stale_drop_count += 1
                    continue
            try:
                chunks = split_paste_chunks(message.data, self.paste_chunk_chars)
                if len(chunks) <= 1:
                    self._proc.write(message.data)
                else:
                    for idx, chunk in enumerate(chunks):
                        if idx and self.paste_chunk_delay_ms > 0:
                            time.sleep(self.paste_chunk_delay_ms / 1000.0)
                        if self._stopping:
                            break
                        self._proc.write(chunk)
            except Exception as e:
                print(f"[pty_session] write error: {e!r}", flush=True)

    def write(self, data: str | PtyWriteMessage, **metadata) -> bool:
        message = (
            data if isinstance(data, PtyWriteMessage) else PtyWriteMessage(data=data, **metadata)
        )
        message.priority = WritePriority(message.priority)
        with self._condition:
            if self._stopping:
                return False
            depth = sum(len(items) for items in self._queues.values())
            non_control_cap = self._maxsize - self._control_reserve
            over_limit = depth >= self._maxsize or (
                message.priority != WritePriority.CONTROL and depth >= non_control_cap
            )
            if over_limit:
                can_evict = message.priority in (WritePriority.CONTROL, WritePriority.USER)
                if not can_evict or not self._evict_for(message.priority):
                    self.queue_full_count += 1
                    return False
            self._queues[message.priority].append(message)
            self._condition.notify()
        return True

    def cancel_generation(self, generation: int) -> int:
        removed = 0
        with self._condition:
            for priority, items in self._queues.items():
                kept = deque()
                for message in items:
                    if message.session_generation == int(generation):
                        removed += 1
                    else:
                        kept.append(message)
                self._queues[priority] = kept
        return removed

    def request_stop(self) -> None:
        with self._condition:
            self._stopping = True
            for items in self._queues.values():
                items.clear()
            self._condition.notify_all()


class _ReaderThread(QThread):
    bytesReceived = pyqtSignal(bytes)
    finished_clean = pyqtSignal()
    _MAX_CONSECUTIVE_READ_ERRORS = 25

    def __init__(
        self,
        proc,
        on_data=None,
        parent: QObject | None = None,
        *,
        batch_ms: int = PTY_BATCH_MS,
        batch_bytes: int = PTY_BATCH_BYTES,
    ) -> None:
        super().__init__(parent)
        self._proc = proc
        # Called in THIS reader thread for each chunk — does the heavy pyte
        # parse + transcript write off the Qt main thread so many panes don't
        # serialise on it (see docs/cockpit-freeze-rca-2026-05-29.md).
        self._on_data = on_data
        self._stop = False
        self._batch_sec = max(0.001, batch_ms / 1000.0)
        self._batch_bytes = max(1024, int(batch_bytes))
        # #659 (Part 3): lock and background timer to guarantee buffered tail
        # bytes flush promptly even when the reader thread is blocked inside
        # proc.read() waiting for future child-process output.
        self._lock = threading.Lock()
        self._pending = bytearray()
        self._flush_timer: threading.Timer | None = None
        self._last_flush = time.monotonic()

    def _flush(self) -> None:
        with self._lock:
            if self._flush_timer is not None:
                try:
                    self._flush_timer.cancel()
                except Exception:
                    pass
                self._flush_timer = None
            if not self._pending:
                return
            batch = bytes(self._pending)
            self._pending.clear()
            self._last_flush = time.monotonic()

        # Call on_data and emit outside self._lock to avoid lock inversion
        if self._on_data is not None:
            try:
                self._on_data(batch)
            except Exception:
                pass
        self.bytesReceived.emit(batch)

    def _arm_flush_timer(self) -> None:
        with self._lock:
            if self._flush_timer is None and self._pending:
                timer = threading.Timer(self._batch_sec, self._flush)
                timer.daemon = True
                self._flush_timer = timer
                timer.start()

    def request_stop(self) -> None:
        self._stop = True
        with self._lock:
            if self._flush_timer is not None:
                try:
                    self._flush_timer.cancel()
                except Exception:
                    pass
                self._flush_timer = None

    def run(self) -> None:
        # pywinpty 3.x semantics: read(size) returns whatever is buffered, but
        # can raise EOFError when the buffer is momentarily empty even though
        # the child process is still alive and just waiting for input. We
        # only treat EOF as termination after isalive() confirms the process
        # has actually exited.
        import time

        consecutive_errors = 0

        while not self._stop:
            # Snapshot once per iteration: `_teardown_resources` can null
            # `self._proc` from another thread after a bounded `.wait(2000)`
            # join times out (#179) — re-reading `self._proc` after the
            # except below observed AttributeError on the resulting None.
            # A local reference is stable for the rest of this iteration
            # regardless of what `self._proc` becomes concurrently.
            proc = self._proc
            if proc is None:
                break
            try:
                data = proc.read(4096)
            except EOFError:
                self._flush()
                if not proc.isalive():
                    break
                time.sleep(0.04)
                continue
            except Exception as e:
                print(f"[pty_session] read error: {e!r}", flush=True)
                self._flush()
                if not proc.isalive():
                    break
                consecutive_errors += 1
                if consecutive_errors >= self._MAX_CONSECUTIVE_READ_ERRORS:
                    break
                time.sleep(0.04)
                continue

            consecutive_errors = 0
            if not data:
                self._flush()
                if not proc.isalive():
                    break
                time.sleep(0.02)
                continue

            if isinstance(data, str):
                data = data.encode("utf-8", "replace")

            with self._lock:
                self._pending.extend(data)
                now = time.monotonic()
                should_flush = (
                    len(self._pending) >= self._batch_bytes
                    or now - self._last_flush >= self._batch_sec
                )

            if should_flush:
                self._flush()
            else:
                self._arm_flush_timer()

        self._flush()
        self.finished_clean.emit()


class PtySession(QObject):
    # Raw PTY bytes — consumed by the xterm.js TerminalWidget for rendering.
    bytesIn = pyqtSignal(bytes)
    # pyte screen mutated — still used by state-detection helpers
    # (is_at_trust_prompt, is_at_ready_prompt) and display_lines() export.
    outputUpdated = pyqtSignal()
    processExited = pyqtSignal(int)  # exit code (best effort)

    def __init__(
        self,
        cols: int = 100,
        rows: int = 36,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.cols = cols
        self.rows = rows
        self.screen = _DimAwareScreen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        # Guards every read/write of the pyte screen. stream.feed() now runs in
        # the reader thread while the main thread reads display_lines() /
        # is_at_*_prompt() — without this lock those race.
        self._screen_lock = threading.Lock()
        # Rendering pyte is O(rows * columns). Orchestrator timers call several
        # predicates per pane per tick, so memoize rows by a generation bumped
        # after every successful byte feed. Represent the initial blank screen
        # without walking pyte at all.
        self._output_generation = 0
        self._display_cache_generation = 0
        self._display_lines_cache = tuple(" " * cols for _ in range(rows))
        self._proc = None
        # Root PID of the spawned command (claude.exe), captured at spawn so
        # terminate() can tree-kill descendants even after _proc is torn down.
        self._pid: int | None = None
        self._job_object: JobObjectManager | None = None
        self._reader: _ReaderThread | None = None
        self._writer: _WriterThread | None = None
        self._alive = False
        self._transcript = None  # open file handle; None = not capturing
        # CLAUDE_CONFIG_DIR this session was spawned with, captured from the
        # spawn env (None = default profile / ~/.claude). The token meter reads
        # it so a pane on a non-default user profile finds its session JSONL
        # under <config_dir>/projects/ instead of ~/.claude/projects/.
        self._claude_config_dir: str | None = None
        self._claude_project_dir_name: str | None = None
        # Monotonic timestamp of the last *content-changing* PTY output chunk
        # (#248/#247) — a structural idle/busy signal (independent of TUI text
        # markers, #20): a generating CLI streams visibly-changing output
        # continuously (spinner repaint + token stream), so a long gap since
        # the screen last actually changed means the pane has gone quiet.
        # Stamped only when _content_fingerprint(...) differs from the
        # previous chunk's — a redrawing spinner glyph or a terminal-init
        # escape sequence that renders nothing must NOT advance this (see
        # _feed_and_log). 0.0 = no content seen yet. Written in the reader
        # thread, read on the main thread; a plain float read/write is atomic
        # under the GIL so no lock is needed.
        self._last_output_ts: float = 0.0
        # Raw PTY liveness (#248/#247): stamped on EVERY chunk, unlike
        # _last_output_ts above — this is "the process is still writing to
        # the pty", not "the pane is making progress". Kept separate so a
        # caller that only needs to know the PTY hasn't died isn't fooled by
        # content-fingerprint normalization, and vice versa.
        self._last_byte_ts: float = 0.0
        # Running total of raw PTY bytes read since spawn. Monotonic, never
        # reset. The proactive-compact watchdog compares it against the
        # value it saw when the previous `/compact` settled, so a pane that
        # produced nothing new since is never compacted again (user report
        # 2026-08-25: overnight, the same idle Lead pane got `/compact`
        # every ~25-45 min with nothing to compact).
        self.output_bytes_total: int = 0
        # Fingerprint of the last chunk's normalized screen content — see
        # _content_fingerprint. "" until the first non-blank content arrives.
        self._last_content_fingerprint: str = ""
        # Monotonic timestamp of the first content-changing chunk this
        # session ever produced, or None before that (the CLI process is up
        # but hasn't rendered anything yet — still mid-boot / terminal-init
        # only). Public accessor: first_content_ts().
        self._first_content_ts: float | None = None
        self._output_rate_bps: float = 0.0
        self._output_rate_window_started: float = time.monotonic()
        self._output_rate_window_bytes: int = 0
        # Ready-state computed by the reader thread from the SAME feed that
        # just updated the screen (#106) — see is_at_ready_prompt_cached().
        # Plain bool read/write is atomic under the GIL, same reasoning as
        # _last_output_ts above, so main-thread reads need no lock either.
        self._cached_ready: bool = False
        self.session_generation: int = 0
        self._transcript_last_flush: float = time.monotonic()
        self._transcript_pending_bytes: int = 0

    # ──────────────────────────────────────────────────────────────
    # lifecycle
    # ──────────────────────────────────────────────────────────────
    def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict | None = None,
        transcript_path: str | None = None,
    ) -> None:
        # Remember which Claude config home this pane uses so the token meter
        # can locate its session JSONL (non-default profiles redirect it).
        self._claude_config_dir = (env or {}).get("CLAUDE_CONFIG_DIR")
        self._claude_project_dir_name = (env or {}).get("CLAUDE_CODE_PROJECT_DIR_NAME")

        # Snapshot console windows before spawn so we can hide whatever new
        # console window (cmd.exe / conhost) pywinpty surfaces (Windows only).
        pre_hwnds = snapshot_console_hwnds() if sys.platform == "win32" else set()

        # Cross-platform PTY: pywinpty (ConPTY) on Windows, ptyprocess on
        # macOS/Linux. The backend wrapper normalises read→bytes and accepts
        # str/bytes on write, so the reader/writer threads below stay identical.
        # Bounded (#139): the native constructor call is blocking with no
        # timeout of its own on either backend — spawn_pty_bounded runs it on
        # a worker thread and raises PtySpawnTimeout (a plain Exception,
        # caught by every existing spawn-failure handler) instead of letting
        # a wedged call freeze this call forever.
        self._proc = spawn_pty_bounded(
            argv,
            cwd=cwd,
            env=env,
            rows=self.rows,
            cols=self.cols,
            timeout_sec=PTY_SPAWN_TIMEOUT_SEC,
        )
        self._alive = True
        try:
            self._pid = int(self._proc.pid)
        except Exception:
            self._pid = None
        if self._pid is not None and sys.platform == "win32":
            self._job_object = JobObjectManager()
            if not self._job_object.assign(self._pid):
                self._job_object.close()
                self._job_object = None

        # The console window can take a moment to appear. Retry hiding on a
        # short backoff so we catch it whenever it shows up.
        if sys.platform == "win32":

            def _sweep() -> None:
                new = snapshot_console_hwnds() - pre_hwnds
                if new:
                    hide_hwnds(new)

            for delay in (150, 400, 900, 1800, 3500):
                QTimer.singleShot(delay, _sweep)
            _ensure_console_sweeper()

        if transcript_path is not None:
            try:
                import logging

                from .secret_redact import redaction_pairs

                # #853: values the pane may print verbatim never hit disk.
                self.__dict__["_transcript_redaction_pairs"] = redaction_pairs(env, cwd)
                self._transcript = open(transcript_path, "wb")
                self._transcript_last_flush = time.monotonic()
                self._transcript_pending_bytes = 0
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "transcript open failed (%s): %r — PTY still running", transcript_path, exc
                )
                self._transcript = None

        self._reader = _ReaderThread(self._proc, on_data=self._feed_and_log, parent=self)
        self._reader.bytesReceived.connect(self._on_bytes)
        self._reader.finished_clean.connect(self._on_exit)
        self._reader.start()

        self._writer = _WriterThread(
            self._proc,
            parent=self,
            generation_getter=lambda: self.session_generation,
        )
        _chunking = getattr(self, "_paste_chunking", None)
        if _chunking:
            self._writer.paste_chunk_chars, self._writer.paste_chunk_delay_ms = _chunking
        self._writer.start()

    def set_paste_chunking(self, chunk_chars: int, delay_ms: int) -> None:
        """#424: have the writer split big payloads (a long inline task
        paste) into *chunk_chars*-character pieces *delay_ms* apart. Safe to
        call any time after `spawn()`; a no-op before the writer exists."""
        self._paste_chunking = (max(0, int(chunk_chars or 0)), max(0, int(delay_ms or 0)))
        writer = self._writer
        if writer is not None:
            writer.paste_chunk_chars, writer.paste_chunk_delay_ms = self._paste_chunking

    def _feed_and_log(self, data: bytes) -> None:
        """Runs in the reader thread. Does the heavy work off the Qt main
        thread: write the transcript, feed pyte, and classify the ready state
        (all under the screen lock). Best-effort — never raises so a bad
        chunk can't kill the reader."""
        # Raw PTY liveness (#248/#247): every chunk bumps this unconditionally
        # — see _last_byte_ts's docstring. NOT the content-progress signal;
        # that's _last_output_ts, stamped further down only on a real
        # content-fingerprint change.
        now = time.monotonic()
        self._last_byte_ts = now
        # __dict__ idiom like the rate-window fields below: tests build the
        # session via __new__ (no QObject __init__), where attribute access
        # raises RuntimeError.
        self.__dict__["output_bytes_total"] = int(self.__dict__.get("output_bytes_total", 0)) + len(
            data
        )
        window_bytes = int(self.__dict__.get("_output_rate_window_bytes", 0)) + len(data)
        window_started = float(self.__dict__.get("_output_rate_window_started", now))
        self.__dict__["_output_rate_window_bytes"] = window_bytes
        rate_elapsed = now - window_started
        if rate_elapsed >= 1.0:
            self.__dict__["_output_rate_bps"] = window_bytes / rate_elapsed
            self.__dict__["_output_rate_window_bytes"] = 0
            self.__dict__["_output_rate_window_started"] = now
        if self._transcript is not None:
            try:
                # #627: dedupe re-painted frames + enforce the per-file ceiling.
                # Both pass through the __dict__ idiom the rate-window fields
                # below use, because tests build this session via __new__.
                last_data = self.__dict__.get("_transcript_last_data", b"")
                cap_hit = bool(self.__dict__.get("_transcript_capped", False))
                bytes_written = int(self.__dict__.get("_transcript_bytes_written", 0))
                if not cap_hit:
                    if bytes_written >= _TRANSCRIPT_MAX_BYTES:
                        # The ceiling is a HARD per-file bound: fire the cap
                        # event once and swallow from here on — the frame that
                        # would have crossed the line is exactly the one to
                        # drop first, so the file never overshoots by a frame.
                        cap_hit = True
                        self.__dict__["_transcript_capped"] = True
                        _transcript_event(
                            "transcript_size_capped",
                            path=getattr(self._transcript, "name", "") or "",
                            max_bytes=_TRANSCRIPT_MAX_BYTES,
                        )
                    else:
                        skip = False
                        if data and data == last_data:
                            skip = True
                        else:
                            window = self.__dict__.get("_transcript_dedup_window", ())
                            if data and data in window:
                                skip = True
                        if skip:
                            # A re-painted frame: the screen still changed for
                            # `_last_output_ts` purposes below (pyte still feeds
                            # it), only the persisted transcript skips the repeat.
                            data = b""
                        elif data:
                            transcript_data = _redact_transcript_chunk(
                                _normalize_pty_transcript_chunk(
                                    data, self.__dict__.setdefault("_transcript_last_row", [0])
                                ),
                                self.__dict__.get("_transcript_redaction_pairs", ()),
                            )
                            self._transcript.write(transcript_data)
                            bytes_written += len(transcript_data)
                            self.__dict__["_transcript_bytes_written"] = bytes_written
                            self.__dict__["_transcript_last_data"] = data
                            window = (last_data, *window)[:_TRANSCRIPT_DEDUP_FRAMES]
                            self.__dict__["_transcript_dedup_window"] = window
                pending_bytes = int(self.__dict__.get("_transcript_pending_bytes", 0)) + len(data)
                last_flush = float(self.__dict__.get("_transcript_last_flush", now))
                self._transcript_pending_bytes = pending_bytes
                if (
                    pending_bytes >= TRANSCRIPT_FLUSH_BYTES
                    or now - last_flush >= TRANSCRIPT_FLUSH_MS / 1000.0
                ):
                    self._transcript.flush()
                    self._transcript_last_flush = now
                    self._transcript_pending_bytes = 0
            except Exception:
                # disk full / handle closed — stop trying rather than blocking the PTY
                self._transcript = None
        try:
            with self._screen_lock:
                self.stream.feed(data)
                self._output_generation += 1
                lines = self._display_lines_locked()
                # Classify ready state here, while we already hold the lock
                # feed() just used — the reader thread pays this cost instead
                # of the Qt main thread (#106: agent_pane._sync_idle_flag was
                # calling is_at_ready_prompt() on every outputUpdated, taking
                # this SAME lock and contending with this exact feed()).
                self._cached_ready = _classify_ready_screen(lines)
                # Structural quiescence signal (#248/#247): stamp
                # _last_output_ts only when the rendered screen actually
                # changed — reuses `lines` above instead of re-joining the
                # full screen a second time.
                fingerprint = _content_fingerprint(lines)
                if fingerprint != self._last_content_fingerprint:
                    self._last_content_fingerprint = fingerprint
                    self._last_output_ts = now
                    if fingerprint and self._first_content_ts is None:
                        self._first_content_ts = now
                # #569 (root cause of no_content_pane_recover firing on live,
                # spinner-only panes): a pane whose only rendered output so far
                # is a spinner/elapsed-counter/trailing-dots animation (e.g.
                # "⠂ Thinking... (12s)") normalizes to an EMPTY fingerprint
                # above — `_content_fingerprint` deliberately strips those
                # patterns so animation alone never registers as a real
                # content *change* — but the screen is NOT actually blank the
                # way a pane fed only its terminal-init handshake is (no
                # visible glyph painted at all). first_content_ts must key off
                # that distinction (any visible glyph painted, even one the
                # fingerprint later normalizes away), not the normalized
                # fingerprint or raw byte count — `output_bytes_total` also
                # counts pure mode-set escape sequences that paint nothing.
                if self._first_content_ts is None and any(line.rstrip() for line in lines):
                    self._first_content_ts = now
        except Exception:
            # pyte sometimes chokes on partial sequences; skip and continue
            pass

    def _on_bytes(self, data: bytes) -> None:
        # Runs on the Qt main thread (queued from the reader). pyte parsing and
        # the transcript write already happened in _feed_and_log on the reader
        # thread, so here we only forward raw bytes to xterm.js (rendering must
        # touch QWebEngine on the main thread) and notify state-detection
        # consumers that the screen changed.
        self.bytesIn.emit(data)
        self.outputUpdated.emit()

    def _on_exit(self) -> None:
        code = 0
        try:
            if self._proc is not None:
                exit_status = self._proc.exitstatus
                if exit_status is not None:
                    code = int(exit_status)
                else:
                    signal_status = getattr(self._proc, "signalstatus", None)
                    if signal_status is None:
                        signal_status = getattr(
                            getattr(self._proc, "_proc", None), "signalstatus", None
                        )
                    if signal_status is not None:
                        code = -int(signal_status)
        except Exception:
            pass
        # Decided before any exit handler runs: a pane's own handler detaches,
        # which calls terminate() and sets `terminate_requested` on every death.
        self.exit_was_requested = getattr(self, "terminate_requested", False) is True
        self._teardown_resources(kill_process=False, wait=False)
        self.processExited.emit(code)

    def write(
        self,
        data: bytes | str,
        *,
        priority: WritePriority = WritePriority.USER,
        kind: str = "user",
        expires_at: float | None = None,
        session_generation: int | None = None,
        delivery_id: str | None = None,
        validator: Callable[[], bool] | None = None,
    ) -> bool:
        if not self._alive or self._proc is None or self._writer is None:
            return False
        # #428/#431: wall-clock of the latest write of ANY origin (owner
        # keystroke or engine paste) — `Orchestrator._is_post_inject_terminal_reply`
        # reads it to recognise a terminal reply provoked by an engine write.
        self.last_write_ts = time.time()
        # pywinpty 3.x .write() expects str (it does its own UTF-8 encoding
        # internally). Passing bytes raises TypeError.
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        return self._writer.write(
            data,
            priority=priority,
            kind=kind,
            expires_at=expires_at,
            session_generation=(
                self.session_generation if session_generation is None else session_generation
            ),
            delivery_id=delivery_id,
            validator=validator,
        )

    @property
    def writer_queue_depth(self) -> int:
        writer = self._writer
        return writer.queue_depth if writer is not None else 0

    @property
    def writer_stale_drop_count(self) -> int:
        writer = self._writer
        return writer.stale_drop_count if writer is not None else 0

    @property
    def writer_queue_full_count(self) -> int:
        writer = self._writer
        return writer.queue_full_count if writer is not None else 0

    @property
    def output_rate_bps(self) -> float:
        return float(self.__dict__.get("_output_rate_bps", 0.0))

    @property
    def pid(self) -> int | None:
        """Root PID of the spawned provider CLI process (#364 lever 6's
        `takkub doctor --ram` — the only public accessor for `_pid`, which
        used to be read only inside this class)."""
        return self.__dict__.get("_pid")

    def resize(self, cols: int, rows: int) -> None:
        # (#343) Also used as a "force a real redraw" nudge: called with an
        # unchanged size, setwinsize() would be a no-op the OS/ConPTY layer
        # may not even forward to the child (no genuine size change to
        # report), so Orchestrator._nudge_stale_marker's recovery probe
        # always calls resize(cols+1, rows) then resize(cols, rows) — two
        # REAL size changes bracketing the original — never a bare repeat of
        # the current size.
        if cols < 20 or rows < 5:
            return
        self.cols = cols
        self.rows = rows
        with self._screen_lock:
            self.screen.resize(rows, cols)
            # Resize mutates the visible screen without a byte feed; invalidate
            # so the next reader preserves the existing resize semantics.
            self._display_cache_generation = -1
            self.__dict__["_display_rows"] = None  # geometry changed: full render
            self._input_lines_cache = None
        if self._alive and self._proc is not None:
            try:
                self._proc.setwinsize(rows, cols)
            except Exception:
                pass

    def terminate(self, wait: bool = False) -> None:
        """Tear the session down: kill the process tree, stop the reader/writer
        threads, close the transcript.

        The heavy part — ``taskkill /T`` (which can take seconds on a big leaked
        tree) plus the thread joins — always runs on a background thread so the
        Qt main thread (orchestrator.close → terminate) never freezes. Pass
        ``wait=True`` to block (at most ``TEARDOWN_WAIT_CAP_S``) for it. App
        shutdown instead terminates every pane first and then calls
        ``wait_for_teardowns`` once, so the kills run side by side.

        PyQt6 raises RuntimeError (not AttributeError) for attribute access on a
        QObject built via __new__ without __init__ (some test fixtures), so every
        attribute read is guarded — terminate() is always safe to call.
        """
        self._teardown_resources(kill_process=True, wait=wait)

    def _teardown_resources(self, *, kill_process: bool, wait: bool) -> None:
        """Detach and release this session's process, threads and transcript.

        Natural child exit and explicit termination share this path so neither
        can leave a writer blocked on its queue or a native handle retained.
        """
        try:
            _writer = self._writer
        except (AttributeError, RuntimeError):
            _writer = None
        try:
            _reader = self._reader
        except (AttributeError, RuntimeError):
            _reader = None
        if _writer is not None:
            _writer.request_stop()  # enqueue sentinel → writer loop exits
        if _reader is not None:
            _reader.request_stop()  # set stop flag
        try:
            _pid = self._pid
        except (AttributeError, RuntimeError):
            _pid = None
        try:
            _proc = self._proc
        except (AttributeError, RuntimeError):
            _proc = None
        try:
            _job_object = self._job_object
        except (AttributeError, RuntimeError):
            _job_object = None
        try:
            _transcript = self._transcript
        except (AttributeError, RuntimeError):
            _transcript = None
        # On natural exit the reader loop has already finished, so closing the
        # transcript synchronously is race-free and releases the fd before the
        # processExited/respawn chain runs. Explicit terminate closes it after
        # joining the still-active reader below.
        if not kill_process and _transcript is not None:
            try:
                _transcript.close()
            except Exception:
                pass
            _transcript = None
        try:
            self._alive = False
        except (AttributeError, RuntimeError):
            pass
        if kill_process:
            try:
                # Lets exit handlers tell our own kill from a crash.
                self.terminate_requested = True
            except (AttributeError, RuntimeError):
                pass
        try:
            self._transcript = None
        except (AttributeError, RuntimeError):
            pass
        for attr in ("_writer", "_reader", "_proc", "_pid", "_job_object"):
            try:
                setattr(self, attr, None)
            except (AttributeError, RuntimeError):
                pass

        def _teardown() -> None:
            # ORDER MATTERS. `taskkill /T` walks the live parent→child tree, so
            # it must finish while the root is still alive; pywinpty's
            # terminate(force=True) only reaps claude.exe itself and would orphan
            # the node dev-server subtree if it ran first. Running both here, in
            # sequence, preserves that ordering off the Qt main thread.
            if kill_process:
                # Native ownership first. Closing a KILL_ON_JOB_CLOSE job is
                # deterministic; PID-scoped tree-kill below remains the fallback.
                # Protected services (Docker Desktop, #980) are spared — the
                # job is their only link to the pane once their launcher exits.
                if _job_object is not None:
                    _close_pane_job(_job_object)
                _tree_kill(_pid)
            elif _job_object is not None:
                # Root exited naturally; closing the job reaps any descendants
                # it left behind and releases the native handle.
                _close_pane_job(_job_object)
            if kill_process and _proc is not None:
                try:
                    _proc.terminate(force=True)  # unblocks reader's proc.read()
                except Exception:
                    pass
            # Join the reader/writer so they don't accumulate across many
            # close/respawn cycles. Bounded so a wedged thread can't hang exit.
            # Both are QThread children of this session, so app shutdown can
            # delete their C++ side out from under this background thread
            # between the parent-chain teardown and this call (#316) — quit()
            # / wait() on an already-deleted wrapper raises RuntimeError, and
            # since the C++ thread object is gone there's nothing left to stop.
            if _writer is not None:
                try:
                    _writer.quit()
                    _writer.wait(2000)
                except RuntimeError:
                    pass
            if _reader is not None:
                try:
                    _reader.quit()
                    _reader.wait(2000)
                except RuntimeError:
                    pass
            # Thread QObjects are children of the session.  Once their loops
            # stop, release their last references to the native PTY object.
            for thread_obj in (_writer, _reader):
                if thread_obj is not None:
                    try:
                        thread_obj._proc = None
                    except Exception:
                        pass
            if _transcript is not None:
                try:
                    _transcript.close()
                except Exception:
                    pass

        thread = run_teardown(_teardown)
        if wait and thread is not None:
            thread.join(TEARDOWN_WAIT_CAP_S)

    @property
    def is_alive(self) -> bool:
        return self._alive

    # ──────────────────────────────────────────────────────────────
    # screen access
    # ──────────────────────────────────────────────────────────────
    def _display_lines_locked(self) -> list[str]:
        """Return memoized rows; caller must hold ``_screen_lock``."""
        generation = self._output_generation
        if self._display_cache_generation != generation:
            screen = self.screen
            key = (id(screen), screen.lines, screen.columns)
            state = self.__dict__
            rows = state.get("_display_rows")
            since_full = state.get("_display_since_full", _FULL_RENDER_EVERY)
            if (
                rows is None
                or state.get("_display_rows_key") != key
                or since_full >= _FULL_RENDER_EVERY
            ):
                # Whole screen: first use, a resize, or the periodic re-sync
                # that bounds how long a row pyte failed to mark could stay
                # stale.
                rows = _safe_screen_display(screen)
                screen.dirty.clear()
                state["_display_rows_key"] = key
                since_full = 0
            else:
                _render_rows_incremental(screen, rows)
                since_full += 1
            state["_display_rows"] = rows
            state["_display_since_full"] = since_full
            self._display_lines_cache = tuple(rows)
            self._display_cache_generation = generation
        return list(self._display_lines_cache)

    def display_lines(self) -> list[str]:
        """Return the visible screen as a list of rows (top → bottom).

        #658: lock-free fast path. `_feed_and_log` refreshes the memo tuple
        under `_screen_lock` on every batch and only THEN bumps
        `_display_cache_generation` (see `_display_lines_locked`), so a
        generation match observed here means the tuple is at least that
        fresh — a tuple rebind is atomic under the GIL. The Qt main thread
        (watchdog ticks, `takkub status`, ready-state polls) used to sit up
        to ~0.8 s behind N reader threads each holding the lock across a
        full pyte render; now it only takes the lock on a genuine miss."""
        if self._display_cache_generation == self._output_generation:
            return list(self._display_lines_cache)
        with self._screen_lock:
            return self._display_lines_locked()

    def cursor(self) -> tuple[int, int]:
        with self._screen_lock:
            c = self.screen.cursor
            return c.x, c.y

    def display_rich(self) -> list[list[tuple[str, str, str, bool, bool, bool, bool]]]:
        """Return rows as lists of style-runs.

        Each run is (text, fg, bg, bold, italic, underline, reverse). fg/bg
        are pyte color strings ('default', a named colour like 'red', or a
        6-char hex). Adjacent cells with identical attrs are merged into one
        run, keeping the row's total run count low for fast rendering.
        """
        rows: list[list[tuple[str, str, str, bool, bool, bool, bool]]] = []
        with self._screen_lock:
            for y in range(self.screen.lines):
                line = self.screen.buffer[y]
                runs: list[tuple[str, str, str, bool, bool, bool, bool]] = []
                cur_text = ""
                cur_key: tuple = ()
                for x in range(self.screen.columns):
                    cell = line[x]
                    key = (
                        cell.fg,
                        cell.bg,
                        cell.bold,
                        cell.italics,
                        cell.underscore,
                        cell.reverse,
                    )
                    if key != cur_key:
                        if cur_text:
                            runs.append((cur_text, *cur_key))
                        cur_text = cell.data
                        cur_key = key
                    else:
                        cur_text += cell.data
                if cur_text:
                    runs.append((cur_text, *cur_key))
                rows.append(runs)
        return rows

    # ──────────────────────────────────────────────────────────────
    # state detection: helps orchestrator auto-trust / wait-for-ready
    # ──────────────────────────────────────────────────────────────
    def shows_startup_marker(self) -> bool:
        """True when the pane is in a provider *startup / message-queue* phase
        rather than actively running a task turn.

        Scoped to the same bottom footer/status rows as the ready markers
        (`_ready_region`) — NOT the whole screen. A boot line that has scrolled
        up into the visible conversation body must not keep reading as
        "startup" after the pane moved on, or the idle watchdog would reset its
        streak on every tick and a pane that finished-but-forgot
        `takkub done` would never be reminded (the exact regression this
        suppression exists to avoid).

        codex/agy cold-boot their MCP servers and, if a message arrives during
        that window, QUEUE it ("tab to queue message") instead of processing it
        immediately. Between boot phases the composer status bar can read idle
        ("Fast off") with no "esc to interrupt" — so `is_at_ready_prompt()`
        returns True and the forgot-`takkub done` watchdog mistakes a booting/
        queued pane for one that finished-but-forgot, stacking auto-reminders
        into the composer (diagnosed 2026-07-21 from a wash-locker codex
        transcript: task queued through MCP boot, ran to completion, called
        `takkub done` — the reminders were pure boot-window noise). The idle
        watchdog uses this to tell a genuine work turn ("Working…") apart from
        a boot/queue phase, so it only arms after the task actually started.

        #281: for "is this pane still BOOTING", use `shows_boot_phase_marker`
        instead — this one is deliberately the wider union and answers a
        different question."""
        return any(m in _ready_region(self.display_lines()) for m in _STARTUP_MARKERS)

    def shows_boot_phase_marker(self, *, rows: int = _READY_TAIL_ROWS) -> bool:
        """True only while the provider CLI is still starting up — its
        composer does not exist yet, so anything written to the pane lands on
        a splash screen instead of an input box.

        Narrower than `shows_startup_marker` on purpose (#281): that one also
        reports True for a pane that is simply mid-turn with a queued message
        ("tab to queue message"), which codex shows whenever it is working.
        Callers deciding "is delivery stuck at boot / may I paste yet" must
        use this one — treating a working pane as a stuck boot is what
        produced `[delivery-boot-stall]` warnings for panes that went on to
        finish their tasks normally.

        *rows* widens the scanned window (#284). The default matches the ready
        window, which keeps a boot line that has scrolled up into the
        conversation body from reading as "still booting" forever. Delivery
        passes `_BOOT_MARKER_TAIL_ROWS` instead, because there the tight window
        is the bug: codex's bordered composer pushes its own live boot line out
        of 6 rows, leaving a READY verdict for a pane that has not started. The
        two errors are not symmetric — a false "still booting" costs a bounded
        wait that the existing delivery timeout already backstops, while a
        false "ready" pastes the task into a pane that cannot receive it.
        """
        return _has_boot_phase_marker(_tail_region(self.display_lines(), rows))

    def shows_stuck_model_field_marker(self, *, rows: int = _BOOT_MARKER_TAIL_ROWS) -> bool:
        """True only for the #276-round-3 codex 0.152.0 quirk: `model:` stuck
        at "loading" while `directory:`/`permissions:` have already resolved
        and the composer below is genuinely interactive. See
        `_has_stuck_model_field_marker`'s docstring for the full evidence and
        why it cannot be confused with the genuine #380 fresh-boot race that
        `shows_boot_phase_marker` exists to catch.

        Callers use this to decide whether a `shows_boot_phase_marker() ==
        True` verdict is trustworthy or is this specific stuck-field quirk —
        never on its own."""
        return _has_stuck_model_field_marker(_tail_region(self.display_lines(), rows))

    def boot_phase_detail(self) -> str:
        """The actual boot line on screen, e.g. ``Starting MCP servers (0/3):
        codex_apps, context7, graft (12s • esc to interrupt)`` — or "" when the
        pane is not in a boot phase.

        #281: Lead used to be told only the word "booting" while the pane
        itself was displaying exactly which servers it was waiting on. That
        line is the one piece of information that makes a stuck boot
        actionable (it names the server to remove or pin), and the obvious
        alternative — `codex mcp list` — cannot see cockpit-injected MCPs at
        all. Trimmed to a single line and bounded so a redraw artifact can
        never paste a screenful into a notice.
        """
        for line in reversed(_boot_marker_region(self.display_lines()).splitlines()):
            if _has_boot_phase_marker(line):
                return " ".join(line.split())[:200]
        return ""

    def is_at_trust_prompt(self) -> bool:
        """True when claude, codex, OR agy is showing a trust-directory modal.

        All three default-select "Yes/trust" so a single Enter keypress
        accepts. Patterns:
          - claude: "Yes, I trust this folder" + "Enter to confirm"
          - codex:  "Do you trust the contents of this directory"
                    + "Press enter to continue"
          - agy:    "Yes, I trust this folder" + "up/down Navigate . enter
                    Confirm" — same "trust this folder" phrase as claude but
                    NO "to" before "Confirm" (live-captured screen text,
                    issue #186). The old exact-substring "enter to confirm"
                    match silently never fired for this wording, so
                    _auto_trust's poller never pressed Enter and a worktree
                    spawn sat on the modal until someone noticed and sent a
                    bare Enter by hand. _ENTER_CONFIRM_RE tolerates the
                    missing "to" instead of requiring the exact phrase.
          - claude: "Bypass Permissions mode" one-time disclaimer — shown the
                    first time a given CLAUDE_CONFIG_DIR profile launches
                    with --dangerously-skip-permissions (every cockpit pane
                    spawn passes it). A brand-new profile — e.g. a freshly
                    seeded sandbox container, #457 — hits this before it
                    ever reaches the trust-directory modal above; with no
                    auto-press it sits there forever since headless has no
                    human to answer it.

        (#330 regression, 2026-09-03) A ready footer takes precedence over a
        modal match found anywhere else on screen. Root-caused via a live
        incident: agy's Antigravity CLI exits the trust modal's alternate
        screen buffer (``CSI ?1049l``) and then erases only from the cursor
        DOWN (``CSI J``, not a full ``CSI 2J`` from the top) before drawing
        its ready banner+prompt below. Replaying the actual PTY bytes through
        the same pyte ``Screen`` this class uses proved the modal's own rows
        ("Do you trust the contents of this project?", "Yes, I trust this
        folder", "enter Confirm") never get erased and sit forever above the
        real idle footer ("? for shortcuts") once the CLI reaches its main
        prompt — a permanent false positive, not a timing race. Without this
        guard both `_auto_trust` and `_send_when_ready` treat an idle pane
        that already answered its own modal as stuck on it forever (observed:
        auto_trust polled for its full 90s budget and gave up, warning Lead
        the pane had never received its task, while the pane had reached a
        genuinely empty ready prompt within ~11s of spawning)."""
        if self.is_at_ready_prompt():
            return False
        text = "\n".join(self.display_lines()).lower()
        if "trust this folder" in text and (
            _ENTER_CONFIRM_RE.search(text) or "trust and continue" in text or "1. trust" in text
        ):
            return True
        if "bypass permissions mode" in text and _ENTER_CONFIRM_RE.search(text):
            return True
        if "do you trust the contents of this directory" in text:
            return True
        return False

    def trust_prompt_selects_no(self) -> bool:
        """True when the trust modal's highlighted row is the *decline* option.

        Newer claude builds flip the default to ``❯ No, exit`` whenever the
        folder ships a ``.claude/settings.local.json`` that pre-approves tool
        permissions (a freshly-imported project is exactly that case), and
        the "Bypass Permissions mode" disclaimer always defaults to its
        numbered ``❯ 1. No, exit`` row. A bare Enter there does not accept —
        it exits the CLI. ``_auto_trust`` must move the cursor down first.
        Matches the ``❯``/``>`` cursor glyph, tolerating an optional leading
        ``N.`` numbering, followed by ``No`` at the start of a line;
        codex/agy keep Yes as the default and never match.
        """
        text = "\n".join(self.display_lines())
        return _TRUST_CURSOR_ON_NO_RE.search(text) is not None

    def is_at_claude_empty_composer(self) -> bool:
        """(#343) Structural claude-only fallback: bordered input box with a
        bare, empty prompt — see the module note by _is_claude_empty_composer.
        NOT part of is_at_ready_prompt()/the marker table — callers must know
        the pane's provider is claude before trusting this (wired only in
        Orchestrator._nudge_stale_marker / ._resolve_stale_marker_nudge)."""
        return _is_claude_empty_composer(self.display_lines())

    def is_at_ready_prompt(self) -> bool:
        """True when the underlying TUI is idle at its main input prompt.

        Handles claude, codex, and gemini(agy) panes:
          - claude: bottom hint 'bypass permissions' or 'shift+tab to cycle',
                    never 'esc to interrupt' (working) or trust modal.
          - codex:  composer status bar 'fast off'/'fast on' visible (the
                    startup banner alone does NOT count — #99, it renders
                    before codex finishes booting its MCP servers), no modal
                    (`update available!`, `do you trust`, `press enter
                    to continue`) and no active interrupt indicator.
          - gemini: now the Antigravity `agy` TUI — idle footer
                    '? for shortcuts' visible, no active 'esc to
                    interrupt/cancel' indicator. (The legacy Gemini CLI
                    marker 'type your message or @path' is kept for
                    backward-compat.) Without a matching idle marker the
                    watchdog never fires (root cause of 'gemini forgot
                    takkub done' incidents 2026-05-20).
        """
        # Detection markers + their precedence live in the central table
        # (_READY_HARD_BLOCKERS / _READY_RULES) so an upstream reword is a
        # one-line patch and `takkub doctor` can self-test them. See M4#17.
        # Scoped to the bottom footer/status region (_ready_region) so a marker
        # string quoted in the conversation body can't poison the verdict — the
        # #70 false-busy stall / #20 fragility root fix.
        return _classify_ready_screen(self.display_lines())

    def ready_diagnostics(self) -> dict[str, object]:
        """(#588) Full structural snapshot behind the ready/not-ready verdict
        — logged alongside `ready_marker_nudge_result`/
        `ready_marker_stale_prolonged` so an operator can see WHY detection
        concluded what it did without reproducing the classify chain by hand
        from the raw footer text. Returns ``ready_region`` (truncated to
        1200 chars), ``spinner_lines``, ``blockers_matched`` (post
        `_blocker_scan_text`), ``ready_rule_matched``, ``claude_empty_composer``,
        ``cols``, ``rows``.

        Best-effort, matching every other prompt-state method's
        except-Exception-continue style: never raises — a failed sub-check
        reads as ``None``/empty rather than aborting the whole snapshot, and
        callers should still wrap this in their own try/except since a
        diagnostic dump must never take a sweep tick down with it."""
        diag: dict[str, object] = {
            "ready_region": "",
            "spinner_lines": [],
            "blockers_matched": [],
            "ready_rule_matched": None,
            "claude_empty_composer": None,
            "cols": self.cols,
            "rows": self.rows,
        }
        try:
            lines = self.display_lines()
            region = _ready_region(lines)
            diag.update(_ready_diagnostics_text(region))
            diag["ready_region"] = region[:1200]
            diag["claude_empty_composer"] = _is_claude_empty_composer(lines)
        except Exception:
            pass
        return diag

    def has_background_work(self) -> bool:
        """Claude-only structural signal (#391/#394/#395/#398): True when the
        idle footer chrome line itself carries a background agent/shell
        segment (``esc to interrupt`` / ``N shell`` / ``N agent`` / ``← for
        agents``) alongside ``bypass permissions``/``shift+tab to cycle``.

        Deliberately a DIFFERENT question from `is_at_ready_prompt()`: that
        one already (correctly, since d047ab4) reads such a pane as READY —
        the composer accepts input. This answers "is there still background
        work this pane is babysitting" — a pane can be ready AND have
        background work in flight at the same time, and callers deciding
        whether to nudge/harvest/compact an apparently-idle pane need that
        finer distinction. See `_has_background_work_marker` for the exact
        shapes matched.

        No other provider renders this footer shape (only claude's Ink TUI
        has a "background tasks" segment on its idle status line as of
        2026-08), so this always returns False for codex/gemini/opencode/
        cursor — not a gap, just nothing to detect there yet (#103)."""
        return _has_background_work_marker(_ready_region(self.display_lines()))

    def is_at_ready_prompt_cached(self) -> bool:
        """Lock-free read of the ready state the reader thread already
        computed for the current screen (#106).

        `is_at_ready_prompt()` takes `_screen_lock` to read the live pyte
        screen — correct when a caller needs the freshest possible verdict
        (e.g. the self-healing submit verify loop), but a UI poll that just
        wants "is this pane idle right now" doesn't need that freshness, and
        taking the lock on the Qt main thread contends with the reader
        thread's own `stream.feed()` under the SAME lock. This reads the
        value `_feed_and_log` classified while it already held the lock for
        the feed — staleness is bounded by one PTY read chunk (during active
        output, several times a second; while idle, the last computed value
        holds, which is what "idle" means). NOT a substitute for
        `is_at_ready_prompt()` anywhere correctness depends on the freshest
        read."""
        return self._cached_ready

    def _input_lines(self) -> list[str]:
        """display_lines() with faint (SGR 2) cells blanked; plain rows when the
        screen doesn't track faint (test doubles built via ``__new__``)."""
        screen = self.__dict__.get("screen")
        if not isinstance(screen, _DimAwareScreen) or "display_lines" in self.__dict__:
            return self.display_lines()
        # #1061: memoized per output generation, read lock-free on a hit —
        # same scheme as `display_lines` (#658). This used to take
        # `_screen_lock` and re-render every row on each call, twice per pane
        # per idle tick on the Qt main thread, behind N reader threads.
        generation = self.__dict__.get("_output_generation")
        cached = self.__dict__.get("_input_lines_cache")
        if cached is not None and generation is not None and cached[0] == generation:
            return list(cached[1])
        with self._screen_lock:
            generation = self.__dict__.get("_output_generation")
            # Only rows holding a faint cell differ from the plain render the
            # reader thread already keeps; re-rendering every row here froze
            # the UI ~0.9 s while many panes were streaming.
            rows = self._display_lines_locked()
            buffer, columns = screen.buffer, screen.columns
            for y in range(len(rows)):
                line = buffer.get(y)
                if line and any(getattr(c, "dim", False) for c in line.values()):
                    rows[y] = _render_row(line, columns, True)
            if generation is not None:
                self._input_lines_cache = (generation, tuple(rows))
            return rows

    def _bar_composer_has_input(self) -> bool:
        """opencode's composer is a `┃`-barred box with no prompt glyph, so
        `_input_has_content` never finds it, and its empty-state placeholder
        (`Ask anything… "Fix a TODO…"`) is grey, not faint. The visible
        terminal cursor is the reliable signal: live 1.18.35 (2026-10-07) puts
        it at bar+3 when empty and after the last typed character otherwise."""
        screen = self.__dict__.get("screen")
        if not isinstance(screen, pyte.Screen):
            return False
        with self._screen_lock:
            cur = screen.cursor
            if cur.hidden or not (0 <= cur.y < screen.lines):
                return False
            row = screen.buffer[cur.y]
            bar = next(
                (x for x in range(min(cur.x, screen.columns) - 1, -1, -1) if row[x].data == "┃"),
                None,
            )
            if bar is None:
                return False
            start = bar + 3
            return cur.x > start and any(
                row[x].data.strip() for x in range(start, min(cur.x, screen.columns))
            )

    def shows_pending_input(self, fragment: str = "") -> bool:
        """True when the bottom input region holds unsent content.

        After a bracketed paste claude renders a ``[Pasted text +N lines]``
        placeholder (or, for short inline content, the literal text) in its
        input box. Detecting this lets the delivery self-heal tell a swallowed
        *Enter* (content present but not submitted — #22) apart from a swallowed
        *paste* (input box empty — #26): the first needs a CR resend, the second
        needs the payload re-pasted (a CR resend can't recover a missing paste).
        Scoped to the same bottom footer/input region as is_at_ready_prompt() so
        conversation-body text quoting the content can't poison the verdict. (#79)
        Faint cells (provider ghost text / prompt suggestions) are blanked first —
        they are hints, not input (see `_DimAwareScreen`).
        """
        if self._bar_composer_has_input():
            return True
        lines = self._input_lines()
        if _input_has_content(_ready_region(lines), fragment):
            return True
        # #748: tall composer — glyph row above the 6-row window.
        return _input_has_content(_draft_probe_region(lines), "", glyph_only=True)

    def shows_busy_queue_marker(self, provider: str) -> bool:
        """True when `provider`'s TUI is currently prompting the user to press
        its busy-submit key instead of Enter (#721).

        Codex renders the footer hint "tab to queue message" while a turn is
        running and Enter alone would just leave the typing as an unsubmitted
        draft. Scoped to the same bottom footer/input region as
        is_at_ready_prompt() (via ``_ready_region``) — the strings are
        lowercase here because that region is normalized to lowercase. A
        provider with no `busy_queue_marker` configured (claude/agy/opencode:
        Enter always submits while busy) always returns False."""
        text = _ready_region(self.display_lines())
        from .provider_spec import busy_queue_marker_for

        marker = busy_queue_marker_for(provider)
        return bool(marker) and marker in text

    def shows_busy_queue_confirm(self, provider: str) -> bool:
        """True when `provider`'s TUI shows ON-SCREEN proof that a message
        pressed with the busy-submit key joined the submit queue (#721).

        Codex renders "Queued follow-up inputs" / "Messages to be submitted"
        above the input line after a busy Tab. Used by the deliver-by-queue
        self-heal to tell an arrived queue entry from a resend that still
        didn't take (that case is reported to Lead as not-arrived instead of
        being marked delivered). Same `_ready_region` + lowercase scoping as
        shows_busy_queue_marker; a provider with no confirm markers configured
        always returns False."""
        text = _ready_region(self.display_lines())
        from .provider_spec import busy_queue_confirm_markers_for

        markers = busy_queue_confirm_markers_for(provider)
        return bool(markers) and any(m in text for m in markers)

    def shows_busy_marker(self, provider: str | None = None) -> bool:
        """True when the screen shows proof this provider's CLI is actively executing (#729).

        Matches `provider`'s `busy_markers` from ProviderSpec — or Claude's busy
        spinner line — against `_busy_marker_region`, NOT `_ready_region`: a
        provider's own "I am working" status line renders ABOVE its composer, so
        it routinely sits outside the 6-row ready window (#738, live codex
        0.157.1 capture in `_BUSY_MARKER_TAIL_ROWS`). The markers themselves stay
        provider data (`ProviderSpec.busy_markers`); only the window is widened,
        so a new provider needs no change here.
        """
        from .provider_spec import busy_markers_for

        region = _busy_marker_region(self.display_lines())
        if (provider or "").casefold() == "claude":
            return _has_busy_spinner_line(region)
        if (provider or "").casefold() == "codex" and _CODEX_WORKING_LINE_RE.search(region):
            return True
        markers = busy_markers_for(provider)
        if not markers:
            return False
        return any(m.casefold() in region for m in markers)

    def is_at_update_splash(self) -> bool:
        """True when a codex 'update available!' startup splash is blocking the prompt.

        The codex splash modal ('update available! run npm i -g @openai/codex')
        prevents the CLI from reaching its ready state.  Distinguished from the
        passive Gemini update footer ('gemini cli update available!') which is
        already classified ready=True by _READY_RULES and must NOT match here.

        Caller note: this is only meaningful when is_at_ready_prompt() is False;
        pairing both ensures the splash, not some other block, is the cause. (#62)

        Scoped to the bottom region (_ready_region) for the same reason as
        is_at_ready_prompt: a conversation that merely mentions "update
        available!" must not read as a live splash. (#70/#20)
        """
        text = _ready_region(self.display_lines())
        return "update available!" in text and "gemini cli update available!" not in text

    def is_at_limit_choice_modal(self) -> bool:
        """True when claude's usage/session-limit chooser is blocking the pane.

        Claude Code v2.1.198 pairs the limit banner with an interactive modal
        ("What do you want to do?" · "1. Stop and wait for limit to reset" ·
        "2./3. Upgrade …" · "Enter to confirm · Esc to cancel"). Option 1 is
        preselected, so a single Enter confirms stop-and-wait — the pane then
        idles out the window and auto-resumes at reset instead of blocking on
        the modal forever (field-verified screenshot 2026-07-02).

        Whole-screen scan is safe here: the option string is imperative UI
        chrome ("stop and wait for limit to reset") that conversation text has
        no reason to quote verbatim, and the caller additionally gates on
        rate_limit_reset_at() having detected a live banner."""
        text = "\n".join(self.display_lines()).lower()
        return "stop and wait for limit to reset" in text

    def is_at_feedback_prompt(self, provider: str | None = None) -> bool:
        """True when the CLI is presenting an interactive feedback/survey prompt
        (e.g. agy's "How's the CLI experience so far? [1] Good [2] Fine [3] Bad [0] Skip", #509).

        Confirmed on Antigravity CLI (agy, #509): the CLI periodically pops up
        an interactive survey asking for user rating with a [0] Skip option.
        Because it waits for interactive stdin, teammate panes stall indefinitely
        unless auto-skipped with '0'.
        """
        text = "\n".join(self.display_lines()).lower()
        if provider:
            from .provider_spec import auto_skip_feedback_for, feedback_prompt_markers_for

            if not auto_skip_feedback_for(provider):
                return False
            markers = feedback_prompt_markers_for(provider)
            if markers and any(m in text for m in markers):
                if _FEEDBACK_PROMPT_OPTION_RE.search(text) or _FEEDBACK_PROMPT_QUESTION_RE.search(
                    text
                ):
                    return True
            return False
        return bool(
            _FEEDBACK_PROMPT_QUESTION_RE.search(text) and _FEEDBACK_PROMPT_OPTION_RE.search(text)
        )

    def seconds_since_output(self) -> float:
        """Monotonic seconds since the PTY last produced output — a structural
        idle/busy signal that does NOT depend on TUI text wording (#20).

        A generating CLI streams output continuously (animated spinner + token
        stream), so a large value means the pane has gone quiet. Used to
        corroborate text-marker detection and, in the orchestrator, to flag a
        pane that is quiet-but-unrecognised (the signature of an upstream prompt
        reword that silently broke the markers). Returns ``inf`` before any
        output has been seen."""
        ts = self._last_output_ts
        if not ts:
            return float("inf")
        return max(0.0, time.monotonic() - ts)

    def last_output_monotonic(self) -> float:
        """Monotonic timestamp of the last PTY output, or 0.0 if none yet.

        Unlike ``seconds_since_output`` (which says *how long ago*), this exposes
        the raw timestamp so a caller can capture a baseline and later test
        whether output arrived *after* it — i.e. did the TUI react to something
        we wrote. The delivery self-heal uses this to tell a paste that LANDED
        (claude rendered a placeholder / streamed a reply → timestamp advanced)
        from one that was SWALLOWED (#26 — bytes dropped, pane stayed silent →
        timestamp unchanged), which a same-clock comparison decides reliably."""
        return self._last_output_ts or 0.0

    def seconds_since_byte(self) -> float:
        """Monotonic seconds since the PTY last delivered ANY byte chunk,
        including ones that rendered no visible content change (a terminal-
        init escape sequence, a redrawing spinner glyph — see
        seconds_since_output() for the content-filtered version of this).

        This is the raw "is the process still writing to the pty" signal
        (#248/#247) — for a caller that wants to distinguish a dead/wedged
        PTY from one that's alive but visibly stuck, not for progress
        detection (use seconds_since_output() for that). Returns ``inf``
        before any byte has been seen."""
        ts = self._last_byte_ts
        if not ts:
            return float("inf")
        return max(0.0, time.monotonic() - ts)

    def first_content_ts(self) -> float | None:
        """Monotonic timestamp of the first content-changing PTY output this
        session ever produced, or ``None`` before that.

        ``None`` means the CLI process is spawned and the PTY is open, but
        nothing has rendered on screen yet — still mid-boot, or so far only
        terminal-init escape sequences (cursor-position report, mouse-mode
        enables) have been fed, which is exactly the state a hung/wedged
        spawn is indistinguishable from without this (#248/#247). Orchestrator
        status reporting (`takkub list`/`status`) uses this to tell
        "spawning" apart from "active"/"ready"."""
        return self._first_content_ts

    def rate_limit_reset_at(self, provider: str = "claude") -> float | None:
        """If the pane is showing `provider`'s quota/usage-limit banner,
        return the epoch the limit resets at; else None.

        Used by the orchestrator's idle watchdog to tell "rate-limited, can't
        work until reset" apart from "idle, forgot takkub done" so it suppresses
        the reminder loop and notifies at reset time instead. See the marker
        notes at module top — detection wording needs real-banner verification.

        `provider` defaults to "claude" for back-compat with existing call
        sites; #301 generalized detection to every provider via
        `_resolve_quota_markers(provider)` — gemini/agy's field-verified
        "individual quota reached" (duration-style reset) and codex's
        provisional reached-state phrasing are checked the same way.
        """
        text = _quota_banner_text(self.display_lines())
        return _parse_rate_limit_reset(text, time.time(), _resolve_quota_markers(provider))

    def quota_stall_marker(self, provider: str = "claude") -> str | None:
        """The matched quota/usage-limit phrase currently shown for
        `provider`, or None (#301). Companion to `rate_limit_reset_at()` —
        same detection, exposes WHICH phrase matched so a caller can quote it
        in the Lead-facing notice instead of a bare "quota hit"."""
        text = _quota_banner_text(self.display_lines())
        for marker in _resolve_quota_markers(provider):
            if marker in text:
                return marker
        return None

    def quota_banner_state(self, provider: str = "claude") -> str:
        """`_quota_banner_state` for this pane's live screen: "none",
        "retrying", "latest" or "stale"."""
        return _quota_banner_state(self.display_lines(), _resolve_quota_markers(provider))

    def current_model_label(self, provider: str) -> str | None:
        """Best-effort model name currently shown on this pane's screen, or
        None (#301). Exists so `takkub status`/`list` can surface a silent
        model downgrade — real incident: a gemini/agy pane hit its quota,
        auto-downgraded Pro→Flash, and kept working with Lead never told
        which model actually produced the result.

        Only gemini is calibrated (its footer prints e.g. "Gemini 3.1 Pro ·
        high" / "Gemini 3.5 Flash (Medium)" — confirmed wording, see
        `_ready_rules` fixtures). Every other provider returns None until a
        real screen is captured — never guess a regex from docs alone, same
        policy as every other marker table in this module."""
        if provider != "gemini":
            return None
        text = "\n".join(self.display_lines())
        m = _GEMINI_MODEL_RE.search(text)
        return m.group(1) if m else None

    def model_switch_notice(self, provider: str) -> dict[str, str] | None:
        """The CLI's own "moved this session to another model" line, if one is
        on screen (#1031) — see `provider_spec.MODEL_SWITCH_PATTERNS`."""
        from .provider_spec import model_switch_in

        return model_switch_in(provider, self.display_lines())

    def auth_failure_reason(self, provider: str) -> str | None:
        """Return the matched marker if this pane's screen currently shows
        `provider`'s CLI stuck on an auth failure, else ``None`` (#248/#247
        round 2).

        Two tiers, both scoped to `_ready_region` (bottom footer rows) like
        every other prompt-state check in this class — conversation body
        text merely quoting one of these phrases must not poison the
        verdict, same reasoning as `_classify_ready`:

          1. `provider_spec.auth_error_markers_for(provider)` — an
             unambiguous failure phrase (provider-specific confirmed list +
             the generic cross-provider baseline). Fires instantly, no
             grace period — this is meant to beat
             ``orchestrator.BUSY_WAIT_CEILING_SEC`` (1800s) by a wide
             margin, not tune it.
          2. `provider_spec.auth_transient_markers_for(provider)` — a
             normally-transient boot-time marker (e.g. gemini/agy's
             "Signing in..."). Only counts once the screen has been static
             for ``AUTH_TRANSIENT_GRACE_SEC`` — measured via
             ``seconds_since_output()``, the same spinner-normalized
             content-change clock used everywhere else in this module — so
             an animating spinner next to the same text still reads as a
             normal cold boot, not a failure.
        """
        text = _ready_region(self.display_lines())
        for marker in auth_error_markers_for(provider):
            if marker in text:
                return marker
        transient = auth_transient_markers_for(provider)
        if transient and self.seconds_since_output() >= AUTH_TRANSIENT_GRACE_SEC:
            for marker in transient:
                if marker in text:
                    return marker
        return None

    def account_pending_reason(self, provider: str) -> str | None:
        """Return the matched marker if this pane's screen currently shows
        `provider`'s CLI stuck on its own account/eligibility gate (#346),
        else ``None``.

        Distinct from ``auth_failure_reason()``: that method answers "is
        this provider not authenticated" (a login/credentials problem,
        fixable by signing in again). This answers a different question —
        "is the provider's OWN backend still deciding whether this account
        is allowed to proceed" — where re-authenticating fixes nothing and
        the only real remedies are wait-and-retry or switching provider.

        Same grace-gating as ``auth_failure_reason()``'s transient tier:
        only counts once the screen has been static for
        ``AUTH_TRANSIENT_GRACE_SEC`` (``seconds_since_output()``, the
        spinner-normalized clock), so an animating spinner next to this text
        still reads as a normal cold boot, not a stuck gate.

        #363 regression fix: scans `_BOOT_MARKER_TAIL_ROWS` (20 rows), NOT
        the tight `_ready_region` (6 rows) the original #346 fix used. Same
        bug shape as #284's boot-phase probe: gemini/agy's real account-
        pending banner is 3 lines tall, and a realistic composer footer below
        it (border + status/context row + the idle hint row) pushes those 3
        lines out of a 6-row window while leaving just enough footer chrome
        ("? for shortcuts") inside it for `is_at_ready_prompt()` to
        misclassify the frozen pane as READY — proven against this exact
        banner text plus one extra footer row (see
        `tests/test_auth_failure_detection.py`). The wider window is safe for
        the same reason #284's is: this banner is provider chrome ("Verifying
        your account...", "...eligibility...") that ordinary conversation
        text has no reason to quote, so it can't poison the verdict the way
        widening the READY window itself would."""
        markers = account_pending_markers_for(provider)
        if not markers or self.seconds_since_output() < AUTH_TRANSIENT_GRACE_SEC:
            return None
        text = _tail_region(self.display_lines(), _BOOT_MARKER_TAIL_ROWS)
        for marker in markers:
            if marker in text:
                return marker
        return None

    def shows_account_pending_marker(self, provider: str) -> bool:
        """True the instant `provider`'s own account/eligibility-gate banner
        is on screen — UNGATED, unlike ``account_pending_reason()`` (#376).

        ``account_pending_reason()`` exists to answer "has this pane been
        stuck long enough to escalate to Lead", which is deliberately gated
        on ``AUTH_TRANSIENT_GRACE_SEC`` (45s) so a normal cold-boot flash of
        the same text doesn't convict a pane about to clear it on its own —
        and delivery's own `_AUTH_FAILURE_CONFIRM_POLLS` streak on top of
        that. Delivery's "may I paste a task into this pane RIGHT NOW"
        question is different: a banner that appeared this very frame is
        exactly as unsafe to paste over as one that has been up for 45s. The
        #376 incident was a task pasted ~7s after spawn, straight onto a
        fresh banner — well before either gate ever got a chance to run,
        because both of them answer the escalate question, not this one.

        Same `_BOOT_MARKER_TAIL_ROWS` (20-row) window as
        ``account_pending_reason()``, for the same #363 reason: the real
        banner plus realistic composer footer chrome does not fit inside the
        tight `_ready_region` (6 rows) that `is_at_ready_prompt()` scans, so
        a pane frozen on the banner still reads READY there.

        Empty marker tuple (a provider with none confirmed) → always False —
        a no-op for that provider, same as every other marker-table lookup
        in this module."""
        markers = account_pending_markers_for(provider)
        if not markers:
            return False
        text = _tail_region(self.display_lines(), _BOOT_MARKER_TAIL_ROWS)
        return any(marker in text for marker in markers)

    def is_hard_blocked_for(self, provider: str) -> bool:
        """True when `provider`'s own `ready_hard_blockers` currently match
        this pane's footer region — i.e. the screen shows an active
        interrupt/generation indicator ("esc to interrupt", ...) — REGARDLESS
        of whether the orchestrator ever dispatched a task to this pane (#263).

        Exists because `is_at_ready_prompt()`/`is_at_ready_prompt_cached()`
        collapse "hard-blocked (genuinely busy)" and "no ready marker matched
        yet (ambiguous)" into the same single `False`, which is exactly what
        let a codex pane read as bare "active" in `takkub list` while its
        screen plainly showed "Working (0s - esc to interrupt)" — the
        orchestrator's own declared-idle label and the screen's own busy
        chrome silently disagreed with nothing surfacing the difference.
        `Orchestrator._derive_display_state` uses this specifically to split
        that "active" bucket into a "busy" label.

        Deliberately duplicates (rather than refactors) the hard-blocker loop
        `_classify_ready`/`_classify_ready_for_provider` already run, instead
        of extracting a shared helper both would then depend on — those two
        are covered by `ready_marker_selftest()`'s shipped-table self-test and
        the task instructions for this change explicitly call out not to risk
        touching that self-tested precedence chain for an unrelated feature.
        Same `_ready_region` scoping as `_classify_ready_for_provider`, so
        the two can never disagree about what counts as hard-blocked for a
        given provider. (The "verifying your account" / "please try again
        shortly" carve-out this docstring used to mention was removed in
        #346 — see the matching note in `_classify_ready`.)"""
        spec = PROVIDER_REGISTRY.get(provider)
        if spec is None:
            return False
        text = _ready_region(self.display_lines())
        for b in spec.ready_hard_blockers:
            if b in text:
                return True
        return False

    def tool_running_marker(self, provider: str) -> str | None:
        """Return the matched marker if this pane's screen currently shows
        `provider`'s CLI actively running a shell/tool call (#308), else
        ``None``.

        Same `_ready_region` scoping as every other prompt-state check in
        this class, but deliberately checked INDEPENDENTLY of
        `is_at_ready_prompt()`/`is_hard_blocked_for()`: the #308 incident
        showed a provider's idle footer ("? for shortcuts") can stay visible
        on screen below a tool-running status line the entire time the tool
        call is hung, so both of those already-classify-ready methods keep
        reading the pane as idle/normal while it is genuinely wedged. This
        is an instantaneous check only — the caller
        (`orchestrator._check_stuck_tool_panes`) is the one that pairs it
        with `seconds_since_output()` to decide "stuck", not "merely running
        a tool right now"."""
        text = _ready_region(self.display_lines())
        for marker in tool_running_markers_for(provider):
            if marker in text:
                return marker
        return None

    def is_blocked_on_tty_prompt(self) -> str | None:
        """Return the first matching line if the pane is stuck on an interactive
        shell prompt (y/N, credential, 'press any key'); else ``None``.

        Scans the ``_TTY_PROMPT_TAIL_ROWS`` rows ending at the current cursor
        row.  Using the cursor position (rather than a fixed bottom-of-screen
        slice) means:
        - In a fresh/short session the cursor is near the top (row 0–2) and the
          scan window follows it there, so short test screens work correctly.
        - Older content that scrolled above the cursor window does NOT trigger
          false-positives even if it happened to contain one of the patterns
          (e.g. command output that printed 'Are you sure' in its own text).

        The screen and cursor are sampled under a single lock acquisition so
        the two reads are consistent.  The returned string is the stripped
        content of the matched line, suitable for watchdog log messages.
        """
        with self._screen_lock:
            lines = self._display_lines_locked()
            cursor_row = self.screen.cursor.y
        if not lines:
            return None
        lo = max(0, cursor_row - _TTY_PROMPT_TAIL_ROWS + 1)
        hi = cursor_row + 1
        for line in reversed(lines[lo:hi]):
            if _TTY_PROMPT_RE.search(line):
                return line.strip() or "interactive prompt detected"
        return None

    def is_blocked_on_permission_prompt(self) -> str | None:
        """Return the matched "1. Yes" option line if the pane is sitting on
        Claude Code's own tool-permission approval dialog; else ``None``.

        Distinct from ``is_blocked_on_tty_prompt()``: this is the CLI's own
        in-app modal chrome, not a subprocess prompt, and its numbered-menu
        rendering has no ``[y/N]`` bracket for that detector's regex to catch
        (#236). Confirmed only for Claude Code's own wording — codex/gemini-
        agy/opencode/cursor may render tool-approval prompts differently
        (or not gate on one at all); this is a known per-provider gap, not
        assumed coverage (#103).

        Uses a wider window than ``_TTY_PROMPT_TAIL_ROWS`` (``
        _PERMISSION_MENU_TAIL_ROWS``) since the option-1 line and its
        confirming "No"/"Esc to cancel" companion render on separate rows
        within the dialog box, not the same line.
        """
        with self._screen_lock:
            lines = self._display_lines_locked()
            cursor_row = self.screen.cursor.y
        if not lines:
            return None
        lo = max(0, cursor_row - _PERMISSION_MENU_TAIL_ROWS + 1)
        hi = cursor_row + 1
        window = lines[lo:hi]
        joined = "\n".join(window)
        if not (
            _PERMISSION_MENU_OPTION1_RE.search(joined)
            and _PERMISSION_MENU_CONFIRM_RE.search(joined)
        ):
            return None
        for line in window:
            if _PERMISSION_MENU_OPTION1_RE.search(line):
                return line.strip() or "permission prompt detected"
        return "permission prompt detected"

    def is_blocked_on_ownership_lock(self) -> str | None:
        """Return the lock notice line if the pane is sitting on Codex's session
        ownership lock modal ("This conversation is open in another app"); else None (#787)."""
        with self._screen_lock:
            lines = self._display_lines_locked()
        if not lines:
            return None
        joined = "\n".join(lines[-20:]).lower()
        if "open in another app" in joined or "press r to continue" in joined:
            return "session ownership lock detected"
        return None

    def has_typed_done_text(self) -> str | None:
        """#435: the line if the pane printed ``takkub done`` as plain TEXT
        (a model narrating the command instead of executing it — gemini qa
        pane, 2026-08-29) near the cursor with no command result after it;
        else None. See `find_typed_done_line`.
        Never matches if the pane has unsubmitted pending input in its composer (#729).
        """
        if self.shows_pending_input():
            return None
        with self._screen_lock:
            lines = self._display_lines_locked()
            cursor_row = self.screen.cursor.y
        # #748: text still inside the composer draft is not agent output — belt
        # to the pending-input probe above (which can miss an exotic composer).
        draft_top = _composer_draft_top(lines)
        if draft_top is not None:
            lines = lines[:draft_top]
            cursor_row = min(cursor_row, draft_top - 1)
            if cursor_row < 0:
                return None
        return find_typed_done_line(lines, cursor_row)

    def has_unparsed_tool_call(self) -> str | None:
        """Return the first line containing a literal tool-call XML tag if one is
        visible near the cursor; else ``None``.

        A well-formed tool call is consumed by the Claude Code harness before it
        ever reaches the terminal renderer, so it never appears as plain text on
        screen.  If one of the recognised tag patterns IS visible, the tool call
        was malformed (missing ``antml:`` prefix or otherwise unparseable) and was
        silently no-op'd by the harness — the model appears to hang even though
        no real hang occurred.

        Scans the ``_MALFORMED_XML_TAIL_ROWS`` rows ending at the current cursor
        row (same cursor-relative window used by ``is_blocked_on_tty_prompt``).
        The screen and cursor are sampled under a single lock acquisition.  The
        returned string is the stripped content of the first matched line,
        suitable for watchdog log messages.
        """
        with self._screen_lock:
            lines = self._display_lines_locked()
            cursor_row = self.screen.cursor.y
        if not lines:
            return None
        lo = max(0, cursor_row - _MALFORMED_XML_TAIL_ROWS + 1)
        hi = cursor_row + 1
        for line in reversed(lines[lo:hi]):
            if _MALFORMED_XML_RE.search(line):
                return line.strip() or "unparsed tool-call XML detected"
        return None
