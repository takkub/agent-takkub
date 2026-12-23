"""TerminalWidget: QWebEngineView hosting xterm.js for true terminal fidelity.

This replaces the Iter 1–9 QPlainTextEdit + pyte rendering pipeline. xterm.js
is the same terminal emulator VS Code, Hyper, GitHub Codespaces and Cursor
use; it handles ANSI, alt-screen, mouse modes, IME composition, BiDi text,
and Thai/CJK combining marks natively via the browser layout engine.

Wiring:
  PTY bytes (from PtySession reader thread)
    → terminal_widget.write_bytes(data)
    → page.runJavaScript("termWrite(...)")
    → xterm.js renders

  User keystroke / IME commit (inside xterm.js)
    → bridge.sendInput(data)        [QWebChannel slot]
    → emit inputBytes(bytes)        [Qt signal]
    → AgentPane → Orchestrator → PtySession.write()

  Resize:
    xterm.js FitAddon → bridge.resize(cols, rows)
    → emit resized(cols, rows)      [Qt signal]
    → PtySession.resize() → winpty.setwinsize()
"""

from __future__ import annotations

import base64
import codecs
import json
import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QMessageBox, QVBoxLayout, QWidget

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_INDEX_URL = QUrl.fromLocalFile(str(_STATIC_DIR / "terminal.html"))

_CLIPBOARD_KEEP = 50  # max clipboard-*.png files kept in runtime/

# #364 lever 1: how long a pane must sit hidden (set_keepalive(False)) before
# its Chromium renderer gets discarded. Long enough that a user glancing at
# another tab for a couple seconds never pays the reattach cost; short enough
# that a genuinely-backgrounded pane gives its RAM back promptly. Overridable
# for tests/spikes that can't wait out a real 25s timer.
_DISCARD_DEBOUNCE_MS_DEFAULT = 25_000

# #535: how long _reattach() waits for the real bridge.ready() round trip
# (QWebEnginePage LifecycleState.Discarded -> Active triggering a fresh page
# load) before assuming that transition silently no-op'd and forcing a hard
# reload itself. setLifecycleState() has no return value and _begin_discard's
# own transition into Discarded is verified (see _after_snapshot) before
# _discarded is ever trusted, but the *reverse* transition requested here is
# still a single fire-and-forget call into Chromium — if it is ever refused
# or dropped, nothing else would otherwise ask again, and _page_ready would
# stay False forever (every future PTY byte queues into _pending_writes,
# never painted) even though the underlying agent process keeps running
# normally. Overridable for tests.
_REATTACH_TIMEOUT_MS_DEFAULT = 6_000

# Cap on replayed scrollback text after a discard/reattach cycle. xterm.js's
# own `scrollback: 500` setting (terminal.html) already keeps termGetBufferText()
# well under this, but the cap is kept as an explicit belt-and-suspenders bound
# in case that setting ever grows.
_MAX_DISCARD_SNAPSHOT_LINES = 5_000

# #862: ceiling on PTY text queued while the page is not ready (a discarded
# hidden pane). A busy pane left hidden for hours queued every byte, and the
# cockpit grew to 7.6GB RSS. Past the cap only the newest half is kept (from
# a line start) behind a notice — xterm.js keeps 500 lines of scrollback, so
# the dropped head would never have been visible anyway.
_MAX_PENDING_WRITE_CHARS = 2_000_000
_PENDING_TRIM_NOTICE = (
    "\r\n\x1b[2m[cockpit: older output from while this pane was hidden was dropped"
    " to bound memory (#862)]\x1b[0m\r\n"
)


# ---------------------------------------------------------------------------
# Pure helpers — no Qt required; tested directly in test_image_input.py
# ---------------------------------------------------------------------------


def _normalize_path(raw: str) -> str:
    """Convert backslashes to forward slashes for cross-tool compatibility."""
    return raw.replace("\\", "/")


def _format_drop_paths(local_paths: list[str]) -> str:
    """Format a list of file-system paths for insertion into the terminal."""
    return " ".join(_normalize_path(p) for p in local_paths if p)


def _cleanup_clipboard_images(runtime_dir: Path, keep: int = _CLIPBOARD_KEEP) -> list[Path]:
    """Remove oldest clipboard-*.png files, keeping only `keep` most recent.

    Returns the list of deleted paths (useful for tests and logging).
    """
    images = sorted(
        runtime_dir.glob("clipboard-*.png"),
        key=lambda p: p.stat().st_mtime,
    )
    to_delete = images[: max(0, len(images) - keep)]
    for old in to_delete:
        try:
            old.unlink()
        except Exception:
            pass
    return to_delete


def _save_clipboard_image(b64data: str, runtime_dir: Path) -> Path:
    """Decode base64 image data and write to runtime/clipboard-<ISO-ts>.png."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    image_data = base64.b64decode(b64data)
    suffix = 0
    while True:
        unique = "" if suffix == 0 else f"-{suffix}"
        path = runtime_dir / f"clipboard-{ts}{unique}.png"
        try:
            with path.open("xb") as image_file:
                image_file.write(image_data)
            return path
        except FileExistsError:
            suffix += 1


def _cap_snapshot_lines(text: str, max_lines: int = _MAX_DISCARD_SNAPSHOT_LINES) -> str:
    """Keep only the last `max_lines` lines of a discard scrollback snapshot."""
    lines = text.split("\n")
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
    return "\n".join(lines)


_TRAILING_PUNCT = ".,;:!?)]}>\"'`"

_URL_HEAD_RE = re.compile(r"^(?:https?|mailto):", re.IGNORECASE)
_URL_USERINFO_RE = re.compile(r"^(https?://)[^/@\s]*@", re.IGNORECASE)


def _loggable_link(value: str) -> str:
    """What a clicked link may leave in events.log (#1062). A URL keeps its
    scheme, host and path; the query string and fragment are dropped (that is
    where access keys ride — a published report's `?k=<key>`), as is any
    `user:pass@`. A file path is logged as is."""
    text = (value or "").strip()
    if not _URL_HEAD_RE.match(text):
        return text
    cut = min((i for i in (text.find("?"), text.find("#")) if i >= 0), default=-1)
    if cut >= 0:
        text = text[:cut] + "?…"
    return _URL_USERINFO_RE.sub(r"\1", text)


def _resolve_open_path(
    raw: str, cwd: str | None = None, extra_bases: tuple[str, ...] = ()
) -> Path | None:
    """Resolve a clicked terminal token to an existing file path, or None.

    Pure (no Qt) so it can be unit-tested. Absolute paths are checked
    directly; relative paths are tried against `cwd` (the pane's project
    dir) then each `extra_bases` entry (e.g. the cockpit repo root). The
    first candidate that exists wins. Surrounding quotes/brackets and
    trailing sentence punctuation are stripped first so a path printed mid
    sentence ("see docs/x.md.") still resolves.
    """
    if not raw:
        return None
    s = raw.strip().strip("\"'`").strip("()[]{}<>").rstrip(_TRAILING_PUNCT)
    if not s:
        return None
    try:
        # `~\AppData\…` / `~/notes.md`: the CLIs print home-relative paths.
        p = Path(s).expanduser() if s.startswith("~") else Path(s)
        if p.is_absolute():
            return p if p.exists() else None
        bases: list[Path] = []
        if cwd:
            bases.append(Path(cwd))
        bases.extend(Path(b) for b in extra_bases if b)
        for base in bases:
            cand = base / s
            if cand.exists():
                return cand
    except OSError:
        return None
    return None


# Extensions that the OS would EXECUTE (not view) when handed to the default
# "open" verb — a clicked path to one of these is a code-exec vector if a pane
# can lure the user into clicking it. We reveal-in-folder instead of opening.
# `.js`/`.sh` are intentionally excluded: they're far more common as source the
# user legitimately wants to open in an editor, and on Windows `.sh` opens in an
# editor rather than executing. (M3#13)
_EXEC_EXTS = frozenset(
    {
        ".exe",
        ".com",
        ".scr",
        ".pif",
        ".bat",
        ".cmd",
        ".ps1",
        ".psm1",
        ".hta",
        ".lnk",
        ".msi",
        ".msp",
        ".vbs",
        ".vbe",
        ".wsf",
        ".wsh",
        ".jse",
        ".reg",
        ".cpl",
        ".msc",
        ".jar",
        ".gadget",
        ".inf",
    }
)


def _is_exec_path(p: Path) -> bool:
    """True if opening `p` with the OS default app would execute it (M3#13)."""
    return p.suffix.lower() in _EXEC_EXTS


# OSC 52 = "set clipboard": ESC ] 52 ; <selection> ; <base64> (BEL | ST). A pane
# emitting this can silently overwrite the user's system clipboard. xterm.js
# registers no OSC 52 handler today, but allowProposedApi is on, so we strip it
# from outbound render text as defense-in-depth. The data field is base64 +
# punctuation (never a control byte), so `[^\x07\x1b]*` safely spans it and stops
# at the BEL / ST terminator. (M3#14)
_OSC52_COMPLETE = re.compile(r"\x1b\]52;[^\x07\x1b]*(?:\x07|\x1b\\)")
# Cap on how long a trailing *incomplete* OSC 52 we'll hold back waiting for its
# terminator — beyond this a misbehaving program isn't really mid-sequence.
_OSC52_CARRY_MAX = 8192


def _strip_osc52(text: str) -> tuple[str, str]:
    """Strip complete OSC 52 clipboard-set sequences from outbound terminal text.

    Returns ``(cleaned, carry)``. ``carry`` is a trailing INCOMPLETE OSC 52
    (started but not yet terminated) that the caller should prepend to the next
    flush batch, so a sequence split across flushes is still filtered rather than
    leaking its head to the renderer. Pure / no Qt → unit-tested. (M3#14)
    """
    cleaned = _OSC52_COMPLETE.sub("", text)
    idx = cleaned.rfind("\x1b]52;")
    if idx != -1:
        rest = cleaned[idx:]
        # Incomplete only if no terminator appears after the start marker.
        if "\x07" not in rest and "\x1b\\" not in rest and len(rest) <= _OSC52_CARRY_MAX:
            return cleaned[:idx], rest
    return cleaned, ""


# ── OSC 10/11 color-query auto-reply ───────────────────────────────────────
# A TUI may query the terminal's fg/bg colors at boot (ESC]10;? / ESC]11;?)
# to detect the theme. Our reply used to come from xterm.js after a full
# PTY→Python→QWebChannel→JS→QWebChannel→Python round-trip; codex's
# crossterm/ratatui input parser turns any such reply — verified live
# 2026-09-17 even with an immediate one — into Alt+] plus the printable
# remainder ("]10;rgb:e6e6/…\") typed straight into the composer. So:
#   * xterm.js's own reply is ALWAYS dropped in _on_input_data (it is late
#     and duplicates ours at best, poisons the composer at worst);
#   * write_bytes answers the query from HERE, immediately, but only when
#     the pane's provider is confirmed to parse the reply
#     (ProviderSpec.handles_osc_color_reply → set_osc_color_reply). A
#     provider that can't gets NO reply and falls back to its default
#     theme — junk-free beats theme-detected.
# Colors must match the theme in static/terminal.html.
_OSC_COLOR_QUERY = re.compile(r"\x1b\](1[01]);\?(\x07|\x1b\\)")
# Longest query is 8 chars (ST form) → longest incomplete prefix a chunk
# boundary can split is 7; carrying that much overlap catches every split.
_OSC_COLOR_QUERY_TAIL = 7
_OSC_COLOR_REPLY = re.compile(r"\x1b\]1[01];rgb:[0-9a-fA-F/]+(?:\x07|\x1b\\)")
_TERM_THEME_RGB = {
    "10": "e6e6/e6e6/e6e6",  # foreground e6e6e6 (terminal.html theme.foreground)
    "11": "0a0a/0a0a/0c0c",  # background 0A0A0C (terminal.html theme.background)
}


_TERM_THEME_RGB_LIGHT = {"10": "1818/1818/1b1b", "11": "fafa/fafa/fbfb"}


def _term_url() -> QUrl:
    """terminal.html with the current variant (survives renderer reloads)."""
    from . import cockpit_theme

    url = QUrl(_INDEX_URL)
    if cockpit_theme.terminal_is_light():
        url.setFragment("light")
    return url


def _osc_color_replies(text: str, tail: str, light: bool = False) -> tuple[str, str]:
    """Answer OSC 10/11 color queries found in a PTY output chunk.

    ``tail`` is the sub-8-char overlap carried from the previous chunk so a
    query split across chunks is still seen exactly once — a match ending
    inside ``tail`` was already answered last time. Each reply mirrors the
    query's own terminator (BEL or ST). Returns ``(replies, new_tail)``.
    Pure / no Qt → unit-tested.
    """
    buf = tail + text
    replies: list[str] = []
    for m in _OSC_COLOR_QUERY.finditer(buf):
        if m.end() <= len(tail):
            continue  # fully inside the carried overlap → answered already
        replies.append(
            f"\x1b]{m.group(1)};rgb:{(_TERM_THEME_RGB_LIGHT if light else _TERM_THEME_RGB)[m.group(1)]}{m.group(2)}"
        )
    return "".join(replies), buf[len(buf) - min(len(buf), _OSC_COLOR_QUERY_TAIL) :]


# Files the built-in text editor cannot show: hand them to the OS default app.
_OS_OPEN_EXTS = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico"}
    | {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt"}
    | {".mp4", ".mov", ".webm", ".mkv", ".mp3", ".wav", ".zip", ".7z"}
)


# ── Mouse report filtering (#728) ──────────────────────────────────────────
# When input is locked, teammate panes and composer-mode Lead drop keystrokes
# and clicks to prevent accidental input. However, mouse wheel scrolling in
# TUIs (Claude Code fullscreen, codex ratatui) must still work:
# - SGR 1006 format: ESC[<Cb;x;y(M|m) where Cb & ~(4|8|16) in 64..67 (wheel
#   up/down/left/right, including Shift/Alt/Ctrl modifier bits).
# - X10 / UTF-8 format: ESC[MCbCxCy where (ord(Cb) - 32) & ~(4|8|16) in 64..67.
#
# A single input chunk may contain multiple reports or mixed data;
# split_wheel_reports separates wheel reports (forwarded to PTY) from
# non-wheel data (dropped or routed to lockedInput / composer).
_MOUSE_REPORT_RE = re.compile(r"\x1b\[(?:<(\d+);(\d+);(\d+)[Mm]|M([\s\S])([\s\S])([\s\S]))")
_WHEEL_MODIFIER_MASK = 4 | 8 | 16  # Shift (4), Alt/Meta (8), Ctrl (16)


def split_wheel_reports(data: str) -> tuple[str, str]:
    """Split input data into (wheel_reports, remaining_data).

    Wheel reports (SGR 1006 with button 64..67 or X10/UTF-8 ESC[M with
    cb-32 in 64..67, including Shift/Alt/Ctrl modifiers) are separated
    so they can be forwarded to the PTY even when input is locked.
    All other data (keystrokes, mouse clicks, drags) remains in remaining_data.
    """
    if not data or "\x1b[" not in data:
        return "", data

    wheel_parts: list[str] = []
    remaining_parts: list[str] = []
    last_end = 0

    for match in _MOUSE_REPORT_RE.finditer(data):
        start, end = match.span()
        if start > last_end:
            remaining_parts.append(data[last_end:start])
        last_end = end

        sgr_cb = match.group(1)
        if sgr_cb is not None:
            cb = int(sgr_cb)
            is_wheel = 64 <= (cb & ~_WHEEL_MODIFIER_MASK) <= 67
        else:
            cb = ord(match.group(4)) - 32
            is_wheel = 64 <= (cb & ~_WHEEL_MODIFIER_MASK) <= 67

        if is_wheel:
            wheel_parts.append(match.group(0))
        else:
            remaining_parts.append(match.group(0))

    if last_end < len(data):
        remaining_parts.append(data[last_end:])

    return "".join(wheel_parts), "".join(remaining_parts)


class _Bridge(QObject):
    """Object exposed to JS via QWebChannel."""

    inputData = pyqtSignal(str)  # text the user typed in xterm.js
    wheelInputData = pyqtSignal(
        str
    )  # wheel arrow keys in alternate scroll without mouse tracking (#728)
    sizeChanged = pyqtSignal(int, int)  # cols, rows reported by FitAddon
    pageReady = pyqtSignal()
    imageDataPasted = pyqtSignal(str, str)  # base64_data, mime_type
    openUrlRequested = pyqtSignal(str)  # web URL clicked in a pane
    copyUrlRequested = pyqtSignal(str)  # web URL copied from a pane
    openPathRequested = pyqtSignal(str)  # file path clicked in a pane
    fontZoomedSig = pyqtSignal(int)  # pt size after a Ctrl/Cmd+wheel zoom or Ctrl/Cmd+0 reset

    @pyqtSlot(str)
    def sendInput(self, data: str) -> None:
        self.inputData.emit(data)

    @pyqtSlot(str)
    def sendWheelInput(self, data: str) -> None:
        """Called from JS when mouse wheel produces arrow keys in alternate buffer (#728)."""
        self.wheelInputData.emit(data)

    @pyqtSlot(str)
    def openUrl(self, uri: str) -> None:
        """Called from JS when the user clicks a web link (WebLinksAddon)."""
        self.openUrlRequested.emit(uri)

    @pyqtSlot(str)
    def copyUrl(self, uri: str) -> None:
        """Called from JS when the user right-clicks a web link."""
        self.copyUrlRequested.emit(uri)

    @pyqtSlot(str)
    def openPath(self, path: str) -> None:
        """Called from JS when the user clicks a file path (custom provider)."""
        self.openPathRequested.emit(path)

    @pyqtSlot(int, int)
    def resize(self, cols: int, rows: int) -> None:
        self.sizeChanged.emit(cols, rows)

    @pyqtSlot(int)
    def fontZoomed(self, pt: int) -> None:
        """Called from JS after a Ctrl/Cmd+wheel zoom or Ctrl/Cmd+0 reset."""
        self.fontZoomedSig.emit(pt)

    @pyqtSlot()
    def ready(self) -> None:
        self.pageReady.emit()

    @pyqtSlot(str, str)
    def pasteImageData(self, b64data: str, mime_type: str) -> None:
        """Called from JS when the user pastes an image (Ctrl+V or context menu)."""
        self.imageDataPasted.emit(b64data, mime_type)


class TerminalWidget(QWidget):
    """xterm.js-backed terminal that drops into an AgentPane.

    Public signals match the v0.2.x QPlainTextEdit-based widget so AgentPane
    can stay nearly identical:

      inputBytes(bytes)        — user typed something; forward to PTY
      resized(cols, rows)      — terminal grid size changed; resize PTY
      fontSizeChanged(int)     — for QSettings per-role persistence
    """

    inputBytes = pyqtSignal(bytes)
    lockedInput = pyqtSignal(str)
    resized = pyqtSignal(int, int)
    fontSizeChanged = pyqtSignal(int)
    openInEditorRequested = pyqtSignal(str)  # absolute path — #365 phase 2 "Open in Takkub"
    _default_pt: int | None = None  # web chrome sets it; None = classic size

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._view = QWebEngineView(self)
        layout.addWidget(self._view, 1)

        self._channel = QWebChannel(self)
        self._bridge = _Bridge(self)
        self._channel.registerObject("bridge", self._bridge)
        self._view.page().setWebChannel(self._channel)

        # Stateful UTF-8 decoder: buffers partial multi-byte sequences across
        # PTY read chunks so Thai/CJK chars split at chunk boundaries are not
        # corrupted into replacement chars (U+FFFD).
        self._utf8_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        # Chunk-boundary overlap for the OSC 10/11 color-query auto-reply.
        self._osc_query_tail = ""
        # Whether this pane's program parses an OSC color reply on stdin.
        # True until attach_session says otherwise — a plain shell (vim,
        # less, …) deserves an answer; provider panes narrow it via
        # set_osc_color_reply from ProviderSpec.handles_osc_color_reply.
        self._osc_reply_enabled = True

        # buffer bytes until xterm.js says it's ready, then flush in order
        self._pending_writes: list[str] = []
        self._page_ready = False
        self._font_px: int | None = None
        self._default_pt: int | None = None

        # Input lock: when True, every USER-originated input (keystrokes, image
        # paste, file drop) is dropped before it reaches the PTY. The
        # orchestrator's own writes go straight to PtySession.write() and are
        # unaffected — only manual typing is gated. Teammate panes default to
        # locked so an accidental keypress can't derail an agent the cockpit is
        # driving; the Lead pane stays unlocked (it's the user's command surface).
        self._input_locked = False

        # Coalesce multiple write_bytes() calls within the same event-loop
        # tick into a single runJavaScript IPC roundtrip. Each PTY chunk
        # used to fire its own runJavaScript — for chatty TUIs that meant
        # dozens of IPC hops per frame and visible cursor jitter.
        self._write_buf: list[str] = []
        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(0)
        self._flush_timer.timeout.connect(self._flush_writes)

        # Heartbeat: Chromium throttles RAF / paint on Windows when a
        # WebEngineView is not currently the focused widget. Symptom: PTY
        # output is delivered to xterm.js (term.write runs) but the DOM
        # paint never happens until the user types or moves the mouse, so
        # the "last frame after claude finishes" is stuck stale. A periodic
        # no-op runJavaScript keeps the JS context warm and forces a paint
        # tick so the stalled frame surfaces on its own. Pair this with the
        # in-page requestAnimationFrame self-loop in terminal.html and the
        # Chromium flags set in app.py for belt-and-suspenders coverage.
        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(250)
        self._heartbeat.timeout.connect(self._heartbeat_poke)

        # Whether this pane's tab is currently visible. A pane in a HIDDEN
        # project tab is never on screen, so we suspend its paint keep-alive
        # (heartbeat + in-page rAF pulse) to let Chromium reclaim the
        # renderer's compositor memory. Default True — the tab that's active
        # at startup never receives a "switched to" event. Re-asserted in
        # _on_page_ready so a tab hidden before its page finished booting
        # still starts suspended.
        self._keepalive = True

        # #364 lever 1 — discard the Chromium renderer of a pane that's been
        # hidden past a debounce window, then reload+replay it on reattach.
        # `_discard_enabled` is the on/off switch (Settings > Performance +
        # TAKKUB_PANE_DISCARD=0, set via set_discard_enabled). `_discard_guard`
        # is an optional callable AgentPane installs to veto a discard that's
        # about to fire (e.g. Lead pane, or a pane with very recent PTY
        # output) — checked only at the moment the debounce timer expires, so
        # eligibility can change (streaming stops) without re-arming by hand.
        self._discard_enabled = True
        self._discard_guard: Callable[[], bool] | None = None
        self._discarded = False
        self._discard_snapshot: str | None = None
        self._discard_timer = QTimer(self)
        self._discard_timer.setSingleShot(True)
        self._discard_timer.setInterval(
            max(
                200,
                int(
                    os.environ.get("TAKKUB_PANE_DISCARD_DEBOUNCE_MS", _DISCARD_DEBOUNCE_MS_DEFAULT)
                ),
            )
        )
        self._discard_timer.timeout.connect(self._on_discard_timeout)

        # #535: bounded wait for _reattach()'s requested reload to actually
        # land (see _REATTACH_TIMEOUT_MS_DEFAULT above). Only ever armed
        # while a reattach is outstanding; _on_page_ready stops it the
        # moment the real reload confirms.
        self._reattach_timer = QTimer(self)
        self._reattach_timer.setSingleShot(True)
        self._reattach_timer.setInterval(
            max(
                500,
                int(
                    os.environ.get("TAKKUB_PANE_REATTACH_TIMEOUT_MS", _REATTACH_TIMEOUT_MS_DEFAULT)
                ),
            )
        )
        self._reattach_timer.timeout.connect(self._on_reattach_timeout)

        # Pane cwd (set by AgentPane.attach_session) so clicked relative
        # paths resolve against the project this pane is working in.
        self._cwd: str | None = None

        # ESC+CR multiline-newline escape this pane's provider accepts on
        # Shift+Enter, from ProviderSpec.multiline_newline_seq (#149). None
        # (the default until AgentPane.attach_session sets it) means the
        # provider's TUI toolkit isn't confirmed safe for ESC+CR — JS falls
        # back to xterm's native '\r' on Shift+Enter, same as plain Enter.
        self._newline_seq: str | None = None

        self._bridge.inputData.connect(self._on_input_data)
        self._bridge.wheelInputData.connect(self._on_wheel_input_data)
        self._bridge.sizeChanged.connect(self.resized.emit)
        self._bridge.pageReady.connect(self._on_page_ready)
        self._bridge.imageDataPasted.connect(self._on_image_pasted)
        self._bridge.openUrlRequested.connect(self._on_open_url)
        self._bridge.copyUrlRequested.connect(self._on_copy_url)
        self._bridge.openPathRequested.connect(self._on_open_path)
        self._bridge.fontZoomedSig.connect(self._on_font_zoomed)

        # Enable drag-and-drop for file path insertion (Level 1).
        # We install an event filter on the child view so we see Qt-level
        # drag events before Chromium/WebEngine processes them.
        self._view.installEventFilter(self)
        self._view.setAcceptDrops(True)

        self._view.load(_term_url())

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._view.setFocus()
        if self._page_ready:
            try:
                self._view.page().runJavaScript("term.focus();")
            except Exception:
                pass

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        self._view.setFocus()
        if self._page_ready:
            try:
                self._view.page().runJavaScript("term.focus();")
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Python → JS
    # ------------------------------------------------------------------
    def write_bytes(self, data: bytes | str) -> None:
        """Forward PTY output to xterm.js (batched per event-loop tick)."""
        if isinstance(data, bytes):
            text = self._utf8_decoder.decode(data)
        else:
            text = data
        if not text:
            # #659: the incremental decoder is holding a partial multi-byte
            # char (Thai / box-drawing / spinner glyphs split at a chunk
            # boundary). Anything already queued must still flush now —
            # nothing else re-arms the timer until the NEXT chunk arrives.
            self._arm_flush()
            return
        # Answer OSC 10/11 fg/bg queries right away — before the page-ready
        # gate, so a program that asks during its very first paint gets the
        # reply while its parser is still listening. Gated per provider:
        # codex types ANY reply into its composer (see module comment).
        from . import cockpit_theme

        replies, self._osc_query_tail = _osc_color_replies(
            text, self._osc_query_tail, cockpit_theme.terminal_is_light()
        )
        if replies and self._osc_reply_enabled:
            self.inputBytes.emit(replies.encode("utf-8"))
        if not self._page_ready:
            self._queue_pending(text)
            return
        self._write_buf.append(text)
        self._arm_flush()

    def _queue_pending(self, text: str) -> None:
        # Every consumer empties the list wholesale, so an empty list means
        # the running count starts over.
        if not self._pending_writes:
            self._pending_chars = 0
        self._pending_writes.append(text)
        self._pending_chars = getattr(self, "_pending_chars", 0) + len(text)
        if self._pending_chars <= _MAX_PENDING_WRITE_CHARS:
            return
        tail = "".join(self._pending_writes)[-(_MAX_PENDING_WRITE_CHARS // 2) :]
        line_start = tail.find("\n")
        if line_start != -1:
            tail = tail[line_start + 1 :]
        self._pending_writes[:] = [_PENDING_TRIM_NOTICE, tail]
        self._pending_chars = len(_PENDING_TRIM_NOTICE) + len(tail)

    def _arm_flush(self) -> None:
        if self._write_buf and not self._flush_timer.isActive():
            self._flush_timer.start()

    def _flush_writes(self) -> None:
        if not self._write_buf:
            return
        joined = "".join(self._write_buf)
        self._write_buf.clear()
        # M3#14: drop OSC 52 clipboard-set escapes before they reach the renderer.
        # A trailing incomplete sequence is held back (re-buffered) and combined
        # with the next batch. #659: the timer is single-shot and has just
        # fired, so re-arm it here — otherwise the held-back bytes render only
        # when the NEXT PTY chunk happens to call write_bytes (seen as "my
        # keystroke shows up when I type the next one"). A never-terminated
        # partial re-flushes once, finds no cleaned text, and stops (the carry
        # cap in _strip_osc52 bounds how much can ever sit here).
        cleaned, carry = _strip_osc52(joined)
        if carry:
            self._write_buf.append(carry)
        if not cleaned:
            return
        self._view.page().runJavaScript(f"termWrite({json.dumps(cleaned)});")

    def clear(self) -> None:
        if not self._page_ready:
            self._pending_writes.clear()
            return
        self._view.page().runJavaScript("termClear();")

    def clear_view(self) -> None:
        """Wipe the on-screen buffer + scrollback while the session stays live.

        Same JS wipe as `reset()` (`termReset()` = term.reset() + term.clear())
        but does NOT touch the write buffers or UTF-8 decoder state — PTY
        output keeps flowing through write_bytes() during and after this call,
        so nothing must be dropped. Driven by the pane's 🧹 clear-view button.
        """
        if self._page_ready:
            try:
                self._view.page().runJavaScript("termReset();")
            except Exception:
                pass

    def reset(self) -> None:
        """Wipe scrollback + pending writes when a session detaches but the
        widget itself lives on (Lead pane reused across project switches).
        Without this, xterm.js's scrollback from the previous session sits
        in Chromium memory and grows unbounded across N project switches.

        Heartbeat keeps running — the JS context is still alive and will
        host the next attached session shortly.
        """
        self._pending_writes.clear()
        self._write_buf.clear()
        self._utf8_decoder.reset()
        self._osc_query_tail = ""
        self._discard_snapshot = None
        if self._flush_timer.isActive():
            self._flush_timer.stop()
        if self._discard_timer.isActive():
            self._discard_timer.stop()
        if self._page_ready:
            try:
                self._view.page().runJavaScript("termReset();")
            except Exception:
                pass

    def destroy_terminal(self) -> None:
        """Tear down for good: stop every timer, drop the WebEngine view.

        Distinct from `reset()` (which keeps the widget alive). Used when a
        teammate pane is being permanently removed from the UI so Chromium
        can release the renderer process and the JS heap. Qt's parent-chain
        deleteLater would eventually do most of this, but stopping timers
        explicitly avoids stray runJavaScript calls into a destroyed page.
        """
        # Uninstall the drag-drop event filter FIRST. Tearing the view down
        # (deleteLater / parent changes) can otherwise re-enter eventFilter on a
        # half-destroyed QWebEngineView — one of the reentrant paths into the
        # Qt6Core __fastfail (0xc0000409) hard-crash seen on every pane close.
        try:
            self._view.removeEventFilter(self)
        except Exception:
            pass
        for timer in (
            self._flush_timer,
            self._heartbeat,
            self._discard_timer,
            self._reattach_timer,
        ):
            try:
                if timer.isActive():
                    timer.stop()
            except Exception:
                pass
        try:
            self._view.page().deleteLater()
        except Exception:
            pass
        try:
            self._view.deleteLater()
        except Exception:
            pass

    def set_default_font_pt(self, pt: int) -> None:
        """What Ctrl/Cmd+0 resets to (web chrome starts at a smaller size)."""
        self._default_pt = int(pt)
        if self._font_px is None:
            # not a user choice: show it without saving it (no fontSizeChanged)
            self._font_px = self._pt_to_px(self._default_pt)
        if getattr(self, "_page_ready", False):
            self._view.page().runJavaScript(f"termSetDefaultPt({self._default_pt});")
            self._view.page().runJavaScript(f"termSetFontSize({self._font_px});")

    def _pt_to_px(self, size: int) -> int:
        # the default size rounds like the page's own pt->px (9pt = 12px, the
        # mockup's text); every other size keeps the long-standing truncation
        return round(size * 1.333) if size == self._default_pt else int(size * 1.333)

    def set_font_point_size(self, size: int) -> None:
        size = max(8, min(24, int(size)))
        # xterm.js wants pixel size; rough conversion: pt * 1.333 ≈ px
        px = self._pt_to_px(size)
        self._font_px = px
        if getattr(self, "_page_ready", False):
            self._view.page().runJavaScript(f"termSetFontSize({px});")
        self.fontSizeChanged.emit(size)

    def _on_font_zoomed(self, pt: int) -> None:
        """JS already applied the new size (Ctrl/Cmd+wheel or +0 reset) and
        refit the terminal; just propagate the resulting pt size so the host
        (AgentPane) persists it the same way as a menu-driven font change."""
        self.fontSizeChanged.emit(int(pt))

    def request_buffer_text(self, callback) -> None:
        """Async fetch the current visible+scrollback buffer as text.
        `callback(str)` is invoked once the JS resolves.

        A discarded page has no JS context to answer runJavaScript with (the
        spike confirmed it silently no-ops), so while discarded this answers
        from the held pre-discard snapshot instead of hanging the caller.
        """
        if self._discarded:
            try:
                callback(self._discard_snapshot or "")
            except Exception:
                pass
            return
        self._view.page().runJavaScript("termGetBufferText();", callback)

    def set_idle(self, idle: bool) -> None:
        """Tell xterm.js whether claude is sitting at the ready prompt
        (idle=True) or busy (idle=False). The terminal uses this flag to
        decide whether to local-echo keystrokes for snappier feedback.

        Best-effort: if the page hasn't booted, we drop the call (the
        default JS-side flag is `false` so we err on the safe side).
        """
        if not self._page_ready:
            return
        flag = "true" if idle else "false"
        try:
            self._view.page().runJavaScript(f"termSetIdle({flag});")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # internal
    # ------------------------------------------------------------------
    def set_input_locked(self, locked: bool) -> None:
        """Lock/unlock USER input. Locked panes drop keystrokes, image pastes,
        and file drops before they reach the PTY (orchestrator writes are
        unaffected). Also tells xterm.js to drop local echo so a locked pane
        gives no typing feedback at all."""
        self._input_locked = bool(locked)
        if self._page_ready:
            try:
                web = "true" if getattr(self, "_web_ui", False) else "false"
                self._view.page().runJavaScript(
                    f"document.body.classList.toggle('web-ui',{web});"
                    f"termSetLocked({'true' if self._input_locked else 'false'});"
                )
            except Exception:
                pass

    def apply_term_theme(self) -> None:
        """Live theme switch; a page still loading picks it up from `_term_url`."""
        from . import cockpit_theme

        light = "true" if cockpit_theme.terminal_is_light() else "false"
        self._view.page().runJavaScript(f"window.setTermTheme && window.setTermTheme({light})")

    def set_web_ui(self, on: bool) -> None:
        """Web chrome shows the lock state in its own header: no amber top cue."""
        self._web_ui = bool(on)
        self.set_input_locked(self._input_locked)

    def is_input_locked(self) -> bool:
        return self._input_locked

    def set_newline_seq(self, seq: str | None) -> None:
        """Tell xterm.js which ESC+CR-style escape (if any) this pane's
        provider accepts on Shift+Enter for a multiline newline (#149).
        None means the provider's TUI toolkit isn't confirmed safe for
        intercepting Shift+Enter — JS falls back to sending a plain '\\r'."""
        self._newline_seq = seq
        if self._page_ready:
            try:
                self._view.page().runJavaScript(f"termSetNewlineSeq({json.dumps(seq)});")
            except Exception:
                pass

    def set_osc_color_reply(self, enabled: bool) -> None:
        """Whether write_bytes may answer this pane's OSC 10/11 fg/bg
        queries (ProviderSpec.handles_osc_color_reply). False for a TUI
        whose input parser types the reply into its composer as literal
        text (codex) — it then simply gets no answer."""
        self._osc_reply_enabled = enabled

    def _on_input_data(self, data: str) -> None:
        # xterm.js gives us already-encoded escape sequences for keys; just
        # ship the bytes to the PTY — unless this pane is input-locked, in which
        # case the keystroke is dropped (accidental-input guard).
        #
        # xterm.js also answers OSC 10/11 color queries itself through this
        # same onData path — a duplicate of the reply write_bytes already
        # sent, arriving a QWebChannel round-trip too late (codex's parser
        # has moved on and would type it into the composer). Drop it.
        data = _OSC_COLOR_REPLY.sub("", data)
        if not data:
            return
        if self._input_locked:
            # #728: allow mouse wheel scrolling in TUIs (Claude Code fullscreen,
            # codex ratatui) even while input is locked. Non-wheel input
            # (keystrokes, clicks, drags) remains locked.
            wheel_data, remaining_data = split_wheel_reports(data)
            if wheel_data:
                self.inputBytes.emit(wheel_data.encode("utf-8"))
            if remaining_data:
                try:
                    self.lockedInput.emit(remaining_data)
                except (RuntimeError, AttributeError):
                    # A few pure lock tests use a __new__ shell without
                    # initialising QWidget; there is no Qt signal instance there.
                    pass
            return
        self.inputBytes.emit(data.encode("utf-8"))

    def _on_wheel_input_data(self, data: str) -> None:
        """#728: forward wheel-generated cursor escapes from alternate buffer
        directly to PTY even when input is locked."""
        if not data or not data.startswith("\x1b"):
            return
        self.inputBytes.emit(data.encode("utf-8"))

    def _on_page_ready(self) -> None:
        self._page_ready = True
        # #535: the reload we were waiting on (fresh boot or a post-reattach
        # one) just confirmed — cancel the fallback-reload watchdog so it
        # doesn't fire a redundant _view.load() later.
        if self._reattach_timer.isActive():
            self._reattach_timer.stop()
        if self._default_pt is not None:
            self._view.page().runJavaScript(f"termSetDefaultPt({self._default_pt});")
        if self._font_px is not None:
            self._view.page().runJavaScript(f"termSetFontSize({self._font_px});")
        # Re-assert the lock state now that JS can receive it — the initial
        # set_input_locked() at construction ran before the page existed.
        if self._input_locked:
            self.set_input_locked(True)
        # Re-assert the newline-seq (if AgentPane.attach_session set one
        # before the page finished booting) the same way.
        if self._newline_seq is not None:
            self.set_newline_seq(self._newline_seq)
        # #364 lever 1 reattach: the reload gave us a brand-new xterm.js
        # instance with an empty buffer. Replay the pre-discard snapshot
        # first (plain text — the one fidelity tradeoff of this lever) so
        # scrollback continuity isn't lost, THEN flush `_pending_writes`
        # (queued verbatim below in write_bytes() while `_page_ready` was
        # False) — those are the *real* raw ANSI bytes that arrived during
        # the discarded window, so that portion keeps full color fidelity.
        if self._discard_snapshot is not None:
            snapshot = self._discard_snapshot.replace("\n", "\r\n")
            self._discard_snapshot = None
            try:
                self._view.page().runJavaScript(f"termWrite({json.dumps(snapshot)});")
            except Exception:
                pass
        if self._pending_writes:
            self._write_buf.extend(self._pending_writes)
            self._pending_writes.clear()
            self._flush_writes()
        # Start heartbeat once the page is alive — keeps the renderer warm
        # so stalled-frame bugs (output delivered but not painted) can't
        # accumulate while the user is looking at another pane. If this pane's
        # tab was hidden before the page booted, honour that now: stay
        # suspended (heartbeat off + JS pulse paused) so the renderer can
        # release memory.
        if self._keepalive:
            self._heartbeat.start()
        else:
            try:
                self._view.page().runJavaScript("termSetKeepalive(false);")
            except Exception:
                pass

    def _heartbeat_poke(self) -> None:
        if not self._page_ready:
            return
        # #659: `void 0` only ticked the JS task queue — it dirtied nothing,
        # so Chromium was free to skip the frame and PTY output already
        # inside xterm.js stayed unpainted until a real input event (typing
        # the next key, moving the mouse). termPoke asks xterm.js to redraw
        # the viewport, which is a paint Chromium cannot elide.
        self._view.page().runJavaScript("termPoke();")

    def set_keepalive(self, active: bool) -> None:
        """Enable/suspend the background paint keep-alive for this pane.

        Called by the host tab when it gains/loses visibility. A pane in a
        HIDDEN project tab is never on screen, so there is no stale-frame to
        guard against — we stop the 250 ms heartbeat and tell xterm.js to
        pause its rAF pulse so Chromium can reclaim the renderer's compositor
        memory (otherwise a backgrounded tab's renderer balloons to multi-GB
        because --disable-backgrounding-occluded-windows forbids reclamation
        while we keep forcing paints). Re-enabling restarts the heartbeat and
        forces one repaint so the latest buffer surfaces the instant the tab
        is shown again. The PTY keeps streaming into the xterm.js buffer the
        whole time — only painting is suspended, so no output is lost.

        #364 lever 1: going inactive also (re)arms a debounce timer that, if
        the pane is still hidden when it fires, discards the renderer process
        outright (frees real RSS, not just paused paint — see
        `_begin_discard`). Going active cancels any pending discard, or drives
        the reattach sequence if the renderer was already discarded.
        """
        active = bool(active)
        self._keepalive = active
        if active:
            if self._discard_timer.isActive():
                self._discard_timer.stop()
            if self._discarded:
                self._reattach()
                return  # page is reloading; termSetKeepalive below is moot
            if self._page_ready and not self._heartbeat.isActive():
                self._heartbeat.start()
        else:
            if self._heartbeat.isActive():
                self._heartbeat.stop()
            if self._discard_enabled and not self._discarded and self._page_ready:
                self._discard_timer.start()
        if self._page_ready:
            try:
                self._view.page().runJavaScript(
                    f"termSetKeepalive({'true' if active else 'false'});"
                )
            except Exception:
                pass

    def set_discard_enabled(self, enabled: bool) -> None:
        """On/off switch for the #364 lever 1 discard behaviour (Settings >
        Performance, TAKKUB_PANE_DISCARD=0). Disabling cancels any pending
        discard timer but does NOT force-reattach an already-discarded page —
        that still happens the normal way the next time this pane is shown.
        """
        self._discard_enabled = bool(enabled)
        if not self._discard_enabled and self._discard_timer.isActive():
            self._discard_timer.stop()

    def set_discard_guard(self, guard: Callable[[], bool] | None) -> None:
        """Install a callable consulted right before a discard actually
        fires (never before — eligibility like "am I still streaming" can
        change during the debounce wait). Returning False vetoes this
        attempt and re-arms the timer so a pane that stays hidden gets
        re-checked rather than pinned open forever."""
        self._discard_guard = guard

    @property
    def is_discarded(self) -> bool:
        return self._discarded

    def _on_discard_timeout(self) -> None:
        if self._keepalive or not self._discard_enabled or self._discarded or not self._page_ready:
            return
        if self._discard_guard is not None:
            try:
                eligible = bool(self._discard_guard())
            except Exception:
                eligible = False
            if not eligible:
                self._discard_timer.start()  # re-check after another interval
                return
        self._begin_discard()

    def _begin_discard(self) -> None:
        """Snapshot the buffer, mark not-ready (so writes queue instead of
        racing the teardown), then actually discard the renderer once the
        snapshot round-trip resolves. See `set_keepalive`'s docstring and
        `_on_page_ready`'s reattach comment for the full data-safety story."""
        # Any batched-but-unflushed write must land on the still-live page
        # BEFORE we snapshot it, or that batch is lost forever (not in the
        # snapshot, not queued — it rendered into a buffer about to be torn
        # down). Force it out synchronously instead of waiting on the timer.
        if self._flush_timer.isActive():
            self._flush_timer.stop()
        if self._write_buf:
            self._flush_writes()
        self._page_ready = False  # every write_bytes() from here queues, doesn't drop

        def _after_snapshot(text) -> None:
            if self._keepalive:
                # set_keepalive(True) arrived while the snapshot round-trip
                # was in flight (fast tab-back) — the page was never actually
                # torn down, so undo the "not ready" gate instead of
                # discarding a pane the user is looking at again. Mirrors
                # `_on_page_ready`'s own pending-writes flush.
                self._page_ready = True
                if self._pending_writes:
                    self._write_buf.extend(self._pending_writes)
                    self._pending_writes.clear()
                    self._flush_writes()
                if not self._heartbeat.isActive():
                    self._heartbeat.start()
                return
            self._discard_snapshot = _cap_snapshot_lines(text or "")
            try:
                self._view.page().setLifecycleState(QWebEnginePage.LifecycleState.Discarded)
            except Exception:
                pass
            self._discarded = True

        try:
            self._view.page().runJavaScript("termGetBufferText();", _after_snapshot)
        except Exception:
            _after_snapshot("")

    def _reattach(self) -> None:
        """Bring a discarded pane back: flip LifecycleState to Active, which
        triggers Chromium to reload the page from scratch. `_on_page_ready`
        (the same bridge.ready() callback normal boot uses — confirmed to
        survive discard/undiscard in the #364 spike) does the rest: replay
        the snapshot, then flush whatever queued while hidden.

        #535: that reload is a single fire-and-forget request into Chromium
        with no return value — if it is ever silently refused or dropped,
        nothing else would ask again, and `_page_ready` would stay False
        forever (every future PTY byte queues into `_pending_writes`, never
        painted, while the agent process itself keeps running normally — the
        pane just goes permanently blank). Arm a bounded watchdog here so a
        missing `bridge.ready()` forces a real `_view.load()` instead.
        """
        if not self._discarded:
            return
        self._discarded = False
        self._page_ready = False
        try:
            self._view.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)
        except Exception:
            pass
        self._reattach_timer.start()

    def _on_reattach_timeout(self) -> None:
        """#535 fallback: `_reattach()`'s requested reload never confirmed
        via `bridge.ready()` within the watchdog window. Force a real
        top-level navigation — unlike `setLifecycleState()`, `QWebEngineView.load()`
        is not conditional on Chromium's own notion of the page's current
        lifecycle state, so it recovers even when that state transition
        itself silently no-op'd."""
        if self._page_ready:
            return  # a genuine reload landed between the timer firing and this slot running
        try:
            self._view.load(_term_url())
        except Exception:
            pass

    def setFocus(self) -> None:
        self._view.setFocus()

    def set_cwd(self, cwd: str | None) -> None:
        """Record the pane's working dir so clicked relative paths resolve."""
        self._cwd = cwd

    # ------------------------------------------------------------------
    # Clickable links: open URL / file path clicked inside a pane
    # ------------------------------------------------------------------
    def _on_open_url(self, uri: str) -> None:
        """Open a clicked web link in the OS default browser.

        WebLinksAddon's default handler uses window.open(), which QtWebEngine
        silently blocks (no createWindow override) — so links looked dead.
        Routing through QDesktopServices opens them in the real browser.
        """
        u = (uri or "").strip()
        url = QUrl(u)
        # A clicked OSC 8 `file://` hyperlink — e.g. Claude Code's "[file] …"
        # attachment card, which xterm's linkHandler routes here instead of
        # through the plain-path link provider. Dropping it (the old M3#13
        # behaviour) read as a dead click with nothing logged. Route it through
        # _on_open_path so the SAME existence / exec-guard / open-or-reveal
        # dispatch applies — file:// is still never handed to the OS opener
        # directly, so the M3#13 concern (running an executable) stays closed.
        if url.isValid() and url.scheme().lower() == "file":
            local = url.toLocalFile()
            if local:
                self._on_open_path(local)
            else:
                self._log_link_event("open_path_miss", u)
            return
        # Web/mail schemes only past here.
        if not url.isValid() or url.scheme().lower() not in {"http", "https", "mailto"}:
            return
        if url.scheme().lower() in {"http", "https"} and not url.host():
            return
        if QDesktopServices.openUrl(url):
            self._log_link_event("open_url", u)
        else:
            self._log_link_event("open_url_failed", u)
            QMessageBox.warning(self, "เปิดลิงก์ไม่ได้", f"เบราว์เซอร์หลักเปิดลิงก์นี้ไม่ได้:\n{u}")

    def _on_copy_url(self, uri: str) -> None:
        """Copy an allowed web link without attempting navigation."""
        u = (uri or "").strip()
        url = QUrl(u)
        if not url.isValid() or url.scheme().lower() not in {"http", "https", "mailto"}:
            return
        if url.scheme().lower() in {"http", "https"} and not url.host():
            return
        QGuiApplication.clipboard().setText(u)
        self._log_link_event("copy_url", u)

    def _on_open_path(self, raw: str) -> None:
        """Open clicked images in the viewer and text in the built-in editor;
        executable files reveal their containing folder. Relative paths
        resolve against the pane cwd first, then the cockpit repo root."""
        from .config import REPO_ROOT, RUNTIME_DIR

        bases = (str(REPO_ROOT), str(RUNTIME_DIR))
        resolved = _resolve_open_path(raw, self._cwd, bases)
        if resolved is None:
            self._log_link_event("open_path_miss", raw)
            # Say so: a click that does nothing reads as a broken link. The
            # usual cause is a path on another machine (a server's /root/…).
            self._link_notice(f"ไม่พบไฟล์นี้ในเครื่อง: {raw.strip()}")
            return
        # Owner decision 2026-12-21: any path that exists on this machine
        # opens (scratchpad files, exports, other projects) — the old
        # cwd/repo-only rule refused them without a word. What stays from
        # M3#13 is below: an executable is never run, only revealed.
        if resolved.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved)))
            self._log_link_event("open_dir", str(resolved))
            return
        # M3#13: never hand an executable to the OS "open" verb (it would run it).
        # Reveal it in the file manager instead so the user still finds the file.
        if _is_exec_path(resolved):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved.parent)))
            self._log_link_event("open_path_exec_revealed", str(resolved))
            return
        if resolved.suffix.lower() in _OS_OPEN_EXTS:
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved))):
                self._log_link_event("open_image", str(resolved))
            else:
                self._log_link_event("open_image_failed", str(resolved))
                self._link_notice(f"เครื่องนี้ไม่มีโปรแกรมเปิดไฟล์นี้: {resolved}")
            return
        # #365 phase 2: "Open in Takkub" — a clicked path opens in the
        # built-in Monaco editor (routed via AgentPane → orchestrator →
        # MainWindow's EditorHost) instead of round-tripping to an OS app.
        self.openInEditorRequested.emit(str(resolved))
        self._log_link_event("open_path", str(resolved))

    def _link_notice(self, text: str) -> None:
        """Short, non-modal note at the pointer (a modal would park spawns)."""
        try:
            from PyQt6.QtGui import QCursor
            from PyQt6.QtWidgets import QToolTip

            QToolTip.showText(QCursor.pos(), text, self, self.rect(), 4000)
        except Exception:
            pass

    def _log_link_event(self, kind: str, value: str) -> None:
        """One JSON event like every other events.log line (#1062) — a bare
        text line broke line-by-line `json.loads` readers and was invisible
        to every counter. The value goes through `_loggable_link` first."""
        import sys

        target = _loggable_link(value)
        try:
            orch = sys.modules.get("agent_takkub.orchestrator")
            if orch is not None:
                orch._log_event(kind, target=target)
                return
            from .config import EVENTS_LOG, ensure_runtime

            ensure_runtime()
            line = json.dumps(
                {
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "event": kind,
                    "target": target,
                },
                ensure_ascii=False,
            )
            with EVENTS_LOG.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Level 1: Drag-drop file paths into pane
    # ------------------------------------------------------------------
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Intercept drag-drop events on the WebView to insert file paths.

        Returns True (consumed) for file-URL drag events so Chromium doesn't
        try to open them as a page load.
        """
        if watched is self._view:
            t = event.type()
            if t == QEvent.Type.DragEnter:
                if event.mimeData().hasUrls():  # type: ignore[attr-defined]
                    event.acceptProposedAction()  # type: ignore[attr-defined]
                    self._set_drop_highlight(True)
                    return True
            elif t == QEvent.Type.DragMove:
                if event.mimeData().hasUrls():  # type: ignore[attr-defined]
                    event.acceptProposedAction()  # type: ignore[attr-defined]
                    return True
            elif t == QEvent.Type.DragLeave:
                self._set_drop_highlight(False)
                return True
            elif t == QEvent.Type.Drop:
                self._set_drop_highlight(False)
                if self._input_locked:
                    return True  # locked pane: swallow the drop, forward nothing
                if event.mimeData().hasUrls():  # type: ignore[attr-defined]
                    local_paths = [
                        url.toLocalFile()
                        for url in event.mimeData().urls()  # type: ignore[attr-defined]
                        if url.isLocalFile()
                    ]
                    if local_paths:
                        self.inputBytes.emit(_format_drop_paths(local_paths).encode("utf-8"))
                    event.acceptProposedAction()  # type: ignore[attr-defined]
                    return True
        return super().eventFilter(watched, event)

    def _set_drop_highlight(self, active: bool) -> None:
        if active:
            # Lazy import, matching this module's config imports — the theme
            # token keeps the drop-target ring readable in both variants.
            from . import cockpit_theme

            self._view.setStyleSheet(f"border: 2px solid {cockpit_theme.STATE_INFO};")
        else:
            self._view.setStyleSheet("")

    # ------------------------------------------------------------------
    # Level 2: Ctrl+V image-from-clipboard
    # ------------------------------------------------------------------
    def _on_image_pasted(self, b64data: str, _mime_type: str) -> None:
        """Receive base64 image from JS, save to disk, insert path into terminal."""
        if self._input_locked:
            return  # locked pane: ignore pasted images
        from .config import EVENTS_LOG, RUNTIME_DIR, ensure_runtime

        ensure_runtime()
        try:
            img_path = _save_clipboard_image(b64data, RUNTIME_DIR)
        except Exception as exc:
            try:
                with EVENTS_LOG.open("a", encoding="utf-8") as fh:
                    fh.write(f"{datetime.now().isoformat()} image_paste_error {exc}\n")
            except Exception:
                pass
            return

        _cleanup_clipboard_images(RUNTIME_DIR)

        fwd = _normalize_path(str(img_path))
        self.inputBytes.emit(fwd.encode("utf-8"))

        try:
            with EVENTS_LOG.open("a", encoding="utf-8") as fh:
                fh.write(f"{datetime.now().isoformat()} image_paste {fwd}\n")
        except Exception:
            pass
