"""Web chrome: the main window's chrome (project rail, pane tabs, pane header,
composer, Tasks panel, bottom bar) rendered as HTML in ONE QWebEngineView.

Why this shape (design note: ``web-ui-design.md``):
- The real terminals stay the existing ``TerminalWidget`` views, inside the
  existing ``ProjectNav`` -> ``ProjectTab`` -> ``AgentPane`` tree. Their Qt chrome
  (sidebar, tab bar, pane header, composer, status bar) is hidden, and the
  ``ProjectNav`` widget is laid over a transparent "slot" div that
  ``chrome.js`` reports. No terminal is re-parented after first paint.
- Python -> JS: ``push_state()`` serialises a snapshot (debounced) and calls
  ``window.setState``. JS -> Python: the ``Cockpit`` QWebChannel object's
  ``command(name, json)`` slot, dispatched to the *existing* MainWindow /
  pane / composer handlers (no logic is duplicated here).
- Popups that must float over the native terminal view report a rectangle;
  the slot mask is cut by that hole so the page shows through it.
- Fallback: ``TAKKUB_WEB_CHROME=0`` (default is on) keeps the Qt chrome; a failed
  page load or a dead render process switches back to it at runtime.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import (
    QEvent,
    QObject,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import (
    QDesktopServices,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainterPath,
    QRegion,
    QShortcut,
)
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QLabel, QWidget

from . import __version__, cockpit_theme
from .web_lock import lock_page
from .web_office_actions import OfficeCommands

_log = logging.getLogger(__name__)

_CHROME_HTML = Path(__file__).resolve().parent / "static" / "ui" / "chrome.html"
_SLOT_RADIUS = 6
_SLOT_INSET = 5  # px of page frame (10px radius + 1px border) left around the terminal
_PUSH_DEBOUNCE_MS = 80
_POLL_MS = 1000  # state that has no change signal (pane state, chips, usage)
_HANDSHAKE_MS = 6000  # ready() not in by then → reload, then Qt chrome
_BEAT_MS = 100
_MAX_RELOADS = 2

_fallback_latched = False
_active = False


def set_active(on: bool) -> None:
    """MainWindow marks the web chrome as in use (before it builds any tab)."""
    global _active
    _active = bool(on)


def active() -> bool:
    """True while a ChromeHost is in charge of the window chrome. ProjectTab /
    AgentPane read this at construction so they hide their Qt chrome only in a
    window that really has the web one (tests/headless keep Qt chrome)."""
    return _active and not _fallback_latched


def enabled() -> bool:
    """True when the web chrome should be used (flag + not latched off)."""
    if _fallback_latched:
        return False
    return os.environ.get("TAKKUB_WEB_CHROME", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _json_default(o: Any) -> Any:
    return str(o)


def _webscan_project_dirs(active: str) -> list[dict]:
    """Every registered project folder as ``{label, path}``, the active project first."""
    try:
        from .config import load_projects

        projs = load_projects().get("projects") or {}
    except Exception:
        return []
    out: list[dict] = []
    for name in sorted(projs, key=lambda n: (n != active, str(n).lower())):
        paths = (projs.get(name) or {}).get("paths") or {}
        if not isinstance(paths, dict):
            continue
        for key, folder in paths.items():
            if folder:
                label = name if len(paths) == 1 else f"{name} · {key}"
                out.append({"label": label, "path": os.path.normpath(str(folder))})
    return out


def _ini(name: str) -> str:
    return (name or "?")[:2].upper()


# display_state values (orchestrator._derive_display_state) that mean "this pane
# is stuck and a person has to act" — shown as ล้มเหลว.
_ERROR_DISPLAY = frozenset(
    {"login-required", "blocked:provider-account", "stalled:quota", "stalled:tool"}
)
_ATTN_TTL_CURRENT = 3.0  # seconds; screen scrape per pane, so not every poll
_ATTN_TTL_OTHER = 6.0


def _pane_attention(orch: Any, proj: str) -> dict[str, str]:
    """role -> "waiting" | "error" for every pane of *proj*, any provider.

    Sources (all already in the cockpit, nothing new scraped here):
    - provider question picker on screen (provider_spec.PICKER_SCREEN_MARKERS:
      claude / opencode / gemini / agy; codex + cursor have no known picker
      screen = gap) and not mid-turn;
    - the cockpit's prompt-block detector (`blocked_reason` trust/permission/
      tty — any provider whose prompt it recognises), minus self-denying
      permission prompts;
    - the Lead's composer question card;
    - error: display_state login-required / blocked:provider-account /
      stalled:quota / stalled:tool, or pane.state == "error".
    """
    from .limit_autoresume import _pane_mid_turn
    from .provider_spec import auto_deny_prompt_on_screen, picker_question_on_screen

    out: dict[str, str] = {}
    panes = orch._project_panes(proj)
    try:
        detail = orch.list_status_detailed(proj, progress=False)
    except Exception:
        detail = {}
    for role, pane in panes.items():
        info = detail.get(role, {})
        sess = getattr(pane, "session", None)
        alive = bool(getattr(sess, "is_alive", False))
        comp = getattr(pane, "composer", None)
        waiting = bool(comp is not None and comp.question_visible())
        if alive and not waiting:
            provider = getattr(getattr(pane, "model", None), "provider_name", None)
            if not isinstance(provider, str) or not provider:
                provider = "claude"
            try:
                if picker_question_on_screen(sess, provider) and not _pane_mid_turn(pane):
                    waiting = not auto_deny_prompt_on_screen(sess)
                elif info.get("blocked_reason") in ("trust", "permission", "tty"):
                    waiting = not auto_deny_prompt_on_screen(sess)
            except Exception:
                pass
        if waiting:
            out[role] = "waiting"
        elif info.get("display_state") in _ERROR_DISPLAY or getattr(pane, "state", "") == "error":
            out[role] = "error"
    return out


def _pane_status(pane: Any, attn: str) -> tuple[str, str]:
    """(status key, label) for a pane tab. Keys: running|waiting|error|exited|idle."""
    if attn == "waiting":
        return "waiting", "รอคำตอบ"
    if attn == "error":
        return "error", "ล้มเหลว"
    state = getattr(pane, "state", "") or ""
    if state == "working":
        t0 = getattr(pane, "_working_start", None)
        secs = int(time.time() - t0) if t0 else 0
        return "running", f"กำลังรัน {secs // 60}m" if secs >= 60 else f"กำลังรัน {secs}s"
    if state == "error":
        return "error", "ล้มเหลว"
    if state == "exited":
        return "exited", "ออกแล้ว"
    return "idle", ""


class CockpitBridge(QObject):
    """The ``Cockpit`` object exposed to chrome.js."""

    def __init__(self, host: ChromeHost) -> None:
        super().__init__(host)
        self._host = host

    @pyqtSlot()
    def ready(self) -> None:
        self._host.on_page_ready()

    @pyqtSlot(float, float, float, float, str)
    def setSlot(self, x: float, y: float, w: float, h: float, holes_json: str) -> None:
        try:
            holes = json.loads(holes_json or "[]")
        except ValueError:
            holes = []
        self._host.set_slot(QRect(round(x), round(y), round(w), round(h)), holes)

    @pyqtSlot(str)
    def setAnchors(self, anchors_json: str) -> None:
        try:
            data = json.loads(anchors_json or "{}")
        except ValueError:
            data = {}
        self._host.set_anchors(data)

    @pyqtSlot(str, str)
    def command(self, name: str, args_json: str) -> None:
        try:
            args = json.loads(args_json) if args_json else {}
        except ValueError:
            args = {}
        # Leave the channel callback before running anything that can open a
        # nested event loop (dialog.exec / QMenu.exec) — see the
        # cockpit-dialog-modal-parks-spawn skill.
        QTimer.singleShot(0, lambda: self._host.run_command(name, args))


class _FreezeLabel(QLabel):
    clicked = pyqtSignal()

    def mousePressEvent(self, event) -> None:
        self.clicked.emit()


class ChromeHost(OfficeCommands, QWidget):
    """Central widget: the chrome view + the (re-laid) ProjectNav terminal area."""

    notice = pyqtSignal(str)  # a toast from any thread
    webscanTick = pyqtSignal()  # webscan worker thread → repaint on the Qt thread

    def __init__(self, mw: Any, nav: QWidget) -> None:
        super().__init__(mw)
        self._mw = mw
        self._nav = nav
        self._failed = False
        self._page_ready = False
        self._slot = QRect()
        self._holes: list[QRect] = []
        self._tasks_open = True
        from PyQt6.QtCore import QSettings

        _qs = QSettings("agent-takkub", "cockpit")  # same store as the Qt layout state
        self._rail_w = self._read_w(_qs, "webchrome/rail_w", 56, 420, 232)
        self._tasks_w = self._read_w(_qs, "webchrome/tasks_w", 260, 640, 300)
        self._tasks_tab = "backlog"
        self._rail_collapsed = False
        self._git_cache: dict[str, Any] = {}
        self._git_busy = False
        self._last_json = ""
        self._attn: dict[str, tuple[float, dict[str, str]]] = {}
        self._anchors: dict[str, QRect] = {}
        self._anchor_widgets: dict[str, QWidget] = {}
        self._file_sel = ""
        self._file_feeds: set[int] = set()
        self._freeze: QLabel | None = None
        self._frozen = False
        # Web-scan panel (every engine via Docker). All in memory so build_state stays
        # free of file I/O on the Qt thread (see cockpit-webengine-ui-traps).
        self._webscan: dict[str, Any] = {
            "open": False,
            "status": "idle",  # idle | running | done | error
            "url": "",
            "profile": "safe",
            "source": "",
            "authHeader": "",
            "log": [],
            "result": None,
            "reportPath": "",
            "fixPath": "",
            "msg": "",
        }
        self._webscan_busy = False
        self._webscan_fix = ""  # the fix list of the last scan (kept out of the pushed state)

        self._view = QWebEngineView(self)
        self._channel = QWebChannel(self)
        self._bridge = CockpitBridge(self)
        self._channel.registerObject("Cockpit", self._bridge)
        lock_page(self._view)
        self._view.page().setWebChannel(self._channel)
        self._view.page().setBackgroundColor(self._bg_color())
        self._view.loadFinished.connect(self._on_load_finished)
        self._view.page().renderProcessTerminated.connect(self._on_render_gone)

        # Files dropped on the page (composer): WebEngine hides the path from JS,
        # so catch the drag at the Qt layer (view + its render-widget child).
        self._view.setAcceptDrops(True)
        self._view.installEventFilter(self)
        proxy = self._view.focusProxy()
        if proxy is not None:
            proxy.setAcceptDrops(True)
            proxy.installEventFilter(self)
        self._drop_hint = False

        # #1109/#1114: armed (monotonic deadline) from a keyboard-language
        # switch until the first key after it is checked. 0 = not armed.
        self._ime_armed_until = 0.0
        input_method = QGuiApplication.inputMethod()
        if input_method is not None:
            input_method.localeChanged.connect(self._on_input_language_changed)

        nav.setParent(self)
        nav.hide()  # until the page reports where the slot is
        self._view.lower()

        self._push_timer = QTimer(self)
        self._push_timer.setSingleShot(True)
        self._push_timer.setInterval(_PUSH_DEBOUNCE_MS)
        self._push_timer.timeout.connect(self._push_now)
        self._poll = QTimer(self)
        self._poll.setInterval(_POLL_MS)
        self._poll.timeout.connect(self.schedule_push)
        self._poll.start()
        self._push_ms_max = self._qt_block_ms_max = self._beat_at = 0.0
        self._beats = QTimer(self)  # lateness of this timer = Qt thread blocked
        self._beats.setTimerType(Qt.TimerType.PreciseTimer)
        self._beats.timeout.connect(self._beat)
        self._beats.start(_BEAT_MS)

        self._view.load(QUrl.fromLocalFile(str(_CHROME_HTML)))
        # the channel handshake can be lost with loadFinished(True): the nav
        # would stay hidden on a blank window for good
        self._reloads = 0
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(_HANDSHAKE_MS)
        self._watchdog.timeout.connect(self._check_handshake)
        self._watchdog.start()

        self._view_modes: dict[str, str] = {}
        self.notice.connect(self.toast)  # worker threads report through this
        self.webscanTick.connect(self.schedule_push)  # queued: thread → Qt repaint
        if isinstance(mw, QObject):
            # dev builds kept the mode in the store dev and prod share
            _qs.remove("webchrome/view_mode")
            mw.installEventFilter(self)  # minimise/restore pauses the 3D view
            QShortcut(QKeySequence("Ctrl+Shift+O"), mw).activated.connect(
                lambda: self.run_command("viewMode", {"mode": "toggle"})
            )

    # ── helpers ────────────────────────────────────────────────────────
    @staticmethod
    def _bg_color():
        from PyQt6.QtGui import QColor

        return QColor(cockpit_theme.GROUND_WINDOW)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._view.setGeometry(self.rect())
        self._apply_slot()

    def _on_load_finished(self, ok: bool) -> None:
        if not ok:
            self.fallback("chrome.html load failed")

    def _on_render_gone(self, status, code) -> None:
        self.fallback(f"render process terminated ({status}, {code})")

    # ── slot / holes ───────────────────────────────────────────────────
    def set_slot(self, rect: QRect, holes: list) -> None:
        self._slot = rect
        self._holes = [
            QRect(int(h[0]), int(h[1]), int(h[2]), int(h[3])) for h in holes if len(h) == 4
        ]
        self._apply_slot()

    # ── office 3D view ────────────────────────────────────────────────
    def view_mode(self) -> str:
        """``text`` (terminal), ``3d`` or ``pip``, remembered per project."""
        if self._mw is None:
            return "text"
        proj = self._mw._active_project_name() or ""
        mode = self._view_modes.get(proj)
        if mode is None:
            from . import web_office

            # one small read per project per run, then memoized
            mode = web_office.stored_view_mode(proj) if proj else "text"
            self._view_modes[proj] = mode
        return mode

    def cmd_viewMode(self, a: dict) -> None:
        from . import web_office

        proj = self._mw._active_project_name() or ""
        mode = a.get("mode")
        if mode == "toggle":
            mode = "text" if self.view_mode() == "3d" else "3d"
        mode = mode if mode in ("3d", "pip") else "text"
        self._view_modes[proj] = mode
        if proj:
            web_office.save_view_mode(proj, mode)
        self._apply_slot()

    def cmd_officeReady(self, a: dict) -> None:
        """Which GPU the 3D view got and what building the scene cost (freeze reports)."""
        from .orchestrator_text import _log_event

        _log_event(
            "office3d_ready",
            gpu=str(a.get("gpu", ""))[:120],
            software=bool(a.get("software")),
            build_ms=int(a.get("buildMs") or 0),
            compile_ms=int(a.get("compileMs") or 0),
            first_frame_ms=int(a.get("firstFrameMs") or 0),
        )

    def cmd_officePerf(self, a: dict) -> None:
        """10 s frame summary from the 3D view (stutter reports, real machine)."""
        from .orchestrator_text import _log_event

        fields: dict[str, Any] = {}
        for key in (
            "frames",
            "gap_p50",
            "gap_p95",
            "gap_max",
            "gaps_over_100ms",
            "frame_ms_p95",
            "apply_ms_max",
            "chrome_render_ms_max",
            "pushes",
            "warps",
        ):
            val = a.get(key)
            fields[key] = val if isinstance(val, (int, float)) else 0
        _log_event(
            "office3d_perf",
            warp_why=str(a.get("warp_why", ""))[:400],
            # the Qt thread also presents the page: how long it was busy/blocked
            py_push_ms_max=round(self._push_ms_max, 1),
            qt_block_ms_max=round(self._qt_block_ms_max, 1),
            **fields,
        )
        self._push_ms_max = self._qt_block_ms_max = 0.0

    def _beat(self) -> None:
        now = time.perf_counter()
        if self._beat_at:
            late = (now - self._beat_at) * 1000 - _BEAT_MS
            self._qt_block_ms_max = max(self._qt_block_ms_max, late)
        self._beat_at = now

    def _office_window_event(self) -> None:
        shown = self._mw.isVisible() and not self._mw.isMinimized()
        call = "resume" if shown else "pause"
        if self._page_ready and not self._failed:
            self._view.page().runJavaScript(f"window.Office && window.Office.{call}();")
        if self._pip is not None:
            self._pip.run(f"window.Office && window.Office.{call}();")

    def _apply_slot(self) -> None:
        if self._failed:
            return
        if self.view_mode() == "3d":
            # the page draws in the slot; the terminals stay alive, just hidden
            self._frozen = False
            if self._freeze is not None:
                self._freeze.hide()
            self._nav.hide()
            self.place_pip(None)
            return
        i = _SLOT_INSET
        r = self._slot.adjusted(i, i, -i, -i)
        if r.width() < 40 or r.height() < 40:
            return
        if self._nav.geometry() != r:
            self._nav.setGeometry(r)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, r.width(), r.height()), _SLOT_RADIUS, _SLOT_RADIUS)
        region = QRegion(path.toFillPolygon().toPolygon())
        for h in self._holes:
            region = region.subtracted(QRegion(h.translated(-r.topLeft())))
        self._nav.setMask(region)
        self._freeze_for_popup(r, region)
        self.place_pip(r)  # after the nav's raise_()

    def _freeze_for_popup(self, r: QRect, region: QRegion) -> None:
        """A mask never clips the terminal's QQuickWidget (checked at 100/125/150 %:
        popups were drawn under it). While a popup overlaps the slot, show a snapshot
        of the terminal in a plain QLabel instead — that one honours the mask — and
        park the live view; it comes back when the popup closes."""
        overlap = any(h.intersects(r) for h in self._holes)
        if overlap:
            if self._freeze is None:
                lbl = _FreezeLabel(self)
                lbl.clicked.connect(self._freeze_clicked)
                self._freeze = lbl
            if not self._frozen:
                self._frozen = True  # first: grab() can re-enter via resizeEvent
                self._freeze.setPixmap(self._nav.grab())
            self._freeze.setGeometry(r)
            self._freeze.setMask(region)
            self._freeze.show()
            self._freeze.raise_()
            self._nav.hide()
            return
        if self._frozen:
            self._frozen = False
            self._nav.show()
            if self._freeze is not None:
                self._freeze.hide()
        elif not self._nav.isVisible():
            self._nav.show()
        self._nav.raise_()

    def _freeze_clicked(self) -> None:
        # a click outside the popup: let the page dismiss it
        self._view.page().runJavaScript("document.body.click()")

    # ── anchors: page elements the native side needs (Files panel, composer, tour) ──
    def set_anchors(self, data: dict) -> None:
        anchors: dict[str, QRect] = {}
        for name, r in (data or {}).items():
            if isinstance(r, list) and len(r) == 4:
                anchors[str(name)] = QRect(int(r[0]), int(r[1]), int(r[2]), int(r[3]))
        self._anchors = anchors
        for name, w in self._anchor_widgets.items():
            r = anchors.get(name)
            if r is None or r.isEmpty():
                w.hide()
            else:
                w.setGeometry(r)
                w.show()

    def anchor(self, name: str) -> QWidget | None:
        """Invisible widget over a page element, so Qt code (the guided tour)
        can spotlight it like a native widget. None while it is not on screen."""
        r = self._anchors.get(name)
        if self._failed or r is None or r.isEmpty():
            return None
        w = self._anchor_widgets.get(name)
        if w is None:
            w = QWidget(self)
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._anchor_widgets[name] = w
        w.setGeometry(r)
        w.show()
        return w

    # ── page lifecycle ─────────────────────────────────────────────────
    def _check_handshake(self) -> None:
        if self._page_ready or self._failed:
            self._watchdog.stop()
            return
        self._reloads += 1
        if self._reloads > _MAX_RELOADS:
            self._watchdog.stop()
            self.fallback("page never became ready")
            return
        _log.warning("chrome page not ready, reloading (%d)", self._reloads)
        self._view.reload()

    def on_page_ready(self) -> None:
        self._page_ready = True
        self._watchdog.stop()
        self._push_now()

    def fallback(self, reason: str) -> None:
        """Give the Qt chrome back (page failed / renderer died / flag off)."""
        global _fallback_latched
        if self._failed:
            return
        self._failed = True
        _fallback_latched = True
        set_active(False)
        _log.error("web chrome disabled, restoring Qt chrome: %s", reason)
        self._poll.stop()
        self._push_timer.stop()
        self.sync_pip({})
        self._nav.clearMask()
        for w in self._anchor_widgets.values():
            w.hide()
        try:
            self._nav.reclaim_explorers()
        except Exception:
            _log.exception("web chrome: reclaim explorers failed")
        self._view.hide()
        from PyQt6.QtWidgets import QVBoxLayout

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._nav)
        self._nav.setGeometry(self.rect())
        self._nav.show()
        lay.activate()
        self._mw.apply_chrome_mode(False)
        self._nav.raise_()

    # ── state ──────────────────────────────────────────────────────────
    def schedule_push(self) -> None:
        if self._page_ready and not self._failed and not self._push_timer.isActive():
            self._push_timer.start()

    def _push_now(self) -> None:
        if not self._page_ready or self._failed:
            return
        started = time.perf_counter()
        try:
            state = build_state(self._mw, self)
        except Exception:  # never let a snapshot bug take the window down
            _log.exception("web chrome: build_state failed")
            return
        self.sync_pip(state)
        self._apply_slot()
        blob = json.dumps(state, ensure_ascii=False, default=_json_default)
        self._push_ms_max = max(self._push_ms_max, (time.perf_counter() - started) * 1000)
        if blob == self._last_json:
            return
        self._last_json = blob
        self._view.page().runJavaScript(f"window.setState({blob});")

    def retheme(self) -> None:
        self._last_json = ""
        self.schedule_push()

    def toast(self, text: str) -> None:
        if self._page_ready and not self._failed:
            self._view.page().runJavaScript(
                f"window.toast({json.dumps(text, ensure_ascii=False)});"
            )

    def focus_composer(self) -> None:
        if self._page_ready and not self._failed:
            self._view.setFocus()
            self._view.page().runJavaScript("window.focusComposer();")

    # ── commands (JS -> existing handlers) ─────────────────────────────
    def run_command(self, name: str, a: dict) -> None:
        fn = getattr(self, f"cmd_{name}", None)
        if fn is None:
            _log.warning("web chrome: unknown command %r", name)
            return
        try:
            fn(a)
        except Exception:
            _log.exception("web chrome: command %s failed", name)
        self.schedule_push()

    def _tab(self):
        return self._mw._current_tab()

    def _pane(self, role: str):
        tab = self._tab()
        if tab is None:
            return None
        if role == "lead":
            return tab.lead_pane
        return tab.teammate_panes.get(role)

    def cmd_switchProject(self, a: dict) -> None:
        self._mw.tabs.setCurrentIndex(int(a["index"]))

    def cmd_projectMenu(self, a: dict) -> None:
        from PyQt6.QtGui import QCursor

        self._mw._on_tab_context_menu(int(a["index"]), QCursor.pos())

    def cmd_closeProject(self, a: dict) -> None:
        self._mw._on_tab_close_requested(int(a["index"]))

    def cmd_newProject(self, _a: dict) -> None:
        self._mw._on_new_tab_clicked()

    def cmd_overview(self, _a: dict) -> None:
        self._mw._on_open_pm_clicked()

    # ── web scan (Nikto via Docker) ─────────────────────────────────────
    def cmd_webscanOpen(self, _a: dict) -> None:
        self._webscan["open"] = True
        # Read here (a click), not in build_state: the panel offers every project folder
        # so the user picks one instead of typing its path.
        tab = self._mw._current_tab()
        self._webscan["projects"] = _webscan_project_dirs(getattr(tab, "project_name", ""))

    def cmd_webscanClose(self, _a: dict) -> None:
        self._webscan["open"] = False

    def cmd_webscanStart(self, a: dict) -> None:
        import threading

        if self._webscan_busy:
            return
        urls = [u for u in re.split(r"[\s,]+", str(a.get("url") or "").strip()) if u]
        opts = {
            "profile": "full" if a.get("profile") == "full" else "safe",
            "source": str(a.get("source") or "").strip(),
            "auth_header": str(a.get("authHeader") or "").strip(),
            "auth_value": str(a.get("authValue") or ""),
            "login_url": str(a.get("loginUrl") or "").strip(),
            "confirm": bool(a.get("confirmRemoteFull")),
        }
        ws = self._webscan
        ws.update(
            {
                "open": True,
                "status": "running",
                "url": " ".join(urls),
                "profile": opts["profile"],
                "source": opts["source"],
                "authHeader": opts["auth_header"],
                "loginUrl": opts["login_url"],
                "log": [f"$ webscan {' '.join(urls)} --profile {opts['profile']}"],
                "result": None,
                "reportPath": "",
                "fixPath": "",
                "msg": "",
            }
        )
        self._webscan_fix = ""
        self._webscan_busy = True
        self.schedule_push()
        threading.Thread(target=self._webscan_worker, args=(urls, opts), daemon=True).start()

    def cmd_webscanOpenReport(self, _a: dict) -> None:
        path = (self._webscan.get("reportPath") or "").strip()
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def cmd_webscanCopyFix(self, _a: dict) -> None:
        if self._webscan_fix:
            QGuiApplication.clipboard().setText(self._webscan_fix)
            self.toast("คัดลอกสิ่งที่ต้องแก้แล้ว วางสั่งงานได้เลย")

    def _webscan_worker(self, urls: list, opts: dict) -> None:
        ws = self._webscan

        def on_line(line: str) -> None:
            if line.strip():
                ws["log"].append(line)
                if len(ws["log"]) > 400:
                    del ws["log"][:-400]
                self.webscanTick.emit()

        try:
            from . import webscan, webscan_report

            res = webscan.run_deep(
                urls,
                profile=opts["profile"],
                source=opts["source"] or None,
                auth_header=opts["auth_header"],
                auth_value=opts["auth_value"] if opts["auth_header"] else "",
                login_url=opts["login_url"],
                maxtime_s=webscan.DEFAULT_MAXTIME_S,
                allow_remote_full=opts["confirm"],
                on_line=on_line,
            )
        except Exception as exc:  # WebscanError and anything unexpected
            ws["status"] = "error"
            ws["msg"] = str(exc)
        else:
            self._webscan_fix = res.get("fix_text") or ""
            ws["result"] = webscan_report.summarize(
                res.get("findings") or [], res.get("coverage") or []
            )
            ws["reportPath"] = res.get("report_html") or ""
            ws["fixPath"] = res.get("fix_path") or ""
            ws["msg"] = res.get("msg") or ""
            ws["status"] = "done" if res.get("ok") else "error"
        finally:
            self._webscan_busy = False
            self.webscanTick.emit()

    @staticmethod
    def _read_w(qs, key: str, lo: int, hi: int, default: int) -> int:
        try:
            return max(lo, min(hi, int(qs.value(key, default))))
        except (TypeError, ValueError):
            return default

    def cmd_setLayout(self, a: dict) -> None:
        from PyQt6.QtCore import QSettings

        qs = QSettings("agent-takkub", "cockpit")
        if "rail" in a:
            self._rail_w = max(56, min(420, int(a["rail"])))
            qs.setValue("webchrome/rail_w", self._rail_w)
        if "tasks" in a:
            self._tasks_w = max(260, min(640, int(a["tasks"])))
            qs.setValue("webchrome/tasks_w", self._tasks_w)

    def cmd_railCollapse(self, a: dict) -> None:
        self._rail_collapsed = bool(a.get("on"))

    def cmd_switchPane(self, a: dict) -> None:
        pane = self._pane(a["role"])
        tab = self._tab()
        if pane is not None and tab is not None:
            tab.pane_tabs.setCurrentWidget(pane)
            self._focus_terminal(pane)

    def _focus_terminal(self, pane) -> None:
        try:
            pane._terminal.setFocus()
        except Exception:
            pass

    def cmd_nthPane(self, a: dict) -> None:
        tab = self._tab()
        n = int(a["n"])
        if tab is not None and 0 <= n < tab.pane_tabs.count():
            tab.pane_tabs.setCurrentIndex(n)
            self._focus_terminal(tab.pane_tabs.widget(n))

    def cmd_jumpWaiting(self, _a: dict) -> None:
        for proj, role, pane in self._waiting_panes():
            cur_tab = self._tab()
            cur = cur_tab.pane_tabs.currentWidget() if cur_tab else None
            if pane is cur:
                continue
            self._goto(proj, role, pane)
            return
        # only the current pane (or nothing) is waiting
        for proj, role, pane in self._waiting_panes():
            self._goto(proj, role, pane)
            return

    def _goto(self, proj: str, role: str, pane) -> None:
        tab = self._mw._tab_for_project(proj)
        if tab is None:
            return
        self._mw.tabs.setCurrentIndex(self._mw.tabs.indexOf(tab))
        tab.pane_tabs.setCurrentWidget(pane)
        self._focus_terminal(pane)

    def attention(self, proj: str) -> dict[str, str]:
        """role -> waiting|error for *proj* (cached: the scrape is per pane)."""
        now = time.time()
        cur = self._mw._active_project_name()
        ttl = _ATTN_TTL_CURRENT if proj == cur else _ATTN_TTL_OTHER
        hit = self._attn.get(proj)
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        try:
            data = _pane_attention(self._mw.orch, proj)
        except Exception:
            _log.exception("web chrome: attention failed for %s", proj)
            data = hit[1] if hit else {}
        self._attn[proj] = (now, data)
        return data

    def _waiting_panes(self) -> list[tuple[str, str, Any]]:
        """Every pane, every project, that needs the owner (question / prompt)."""
        out = []
        for i in range(self._mw.tabs.count()):
            tab = self._mw.tabs.widget(i)
            proj = getattr(tab, "project_name", None)
            if not proj:
                continue
            panes = self._mw.orch._project_panes(proj)
            for role, kind in self.attention(proj).items():
                if kind == "waiting" and role in panes:
                    out.append((proj, role, panes[role]))
        return out

    # ── first key after a keyboard-language switch (#1109) ─────────────
    _IME_ARM_S = 8.0

    def _on_input_language_changed(self) -> None:
        # Armed here and now. 2.3.8 armed through an async page call, so a key
        # typed right after the switch got in before it and was never checked
        # (#1114: Caps Lock then typing at once).
        self._ime_armed_until = (
            time.monotonic() + self._IME_ARM_S if self._page_ready and not self._failed else 0.0
        )

    def _check_first_key(self, event) -> None:
        """Armed by a language switch: make sure the next typed character
        reached the composer. Never alters the event itself."""
        if time.monotonic() > self._ime_armed_until:
            self._ime_armed_until = 0.0
            return
        if event.type() == QEvent.Type.InputMethod:
            if event.preeditString():
                self._ime_armed_until = 0.0  # a real composition: the page owns it
                return
            text = event.commitString()
        else:
            if event.key() == Qt.Key.Key_CapsLock:
                return  # the switch key itself (macOS): stay armed
            if event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
            ):
                return
            text = event.text()
        if not text or not text.isprintable():
            return  # bare modifier / dead key: keep waiting for the character
        self._ime_armed_until = 0.0
        # The page compares this with the time of its last input event.
        script = f"window.composerRecoverAt({int(time.time() * 1000)}, {json.dumps(text)});"

        def check() -> None:
            try:
                self._view.page().runJavaScript(script)
            except RuntimeError:  # window closed meanwhile
                pass

        QTimer.singleShot(120, check)

    def cmd_composerKeyRecovered(self, a: dict) -> None:
        from .orchestrator_text import _log_event

        _log_event("composer_key_recovered")

    # ── drag & drop of files onto the page ────────────────────────────
    def eventFilter(self, watched, event) -> bool:
        if watched is self._mw and event.type() in (
            QEvent.Type.WindowStateChange,
            QEvent.Type.Hide,
            QEvent.Type.Show,
        ):
            self._office_window_event()
        if watched is self._view or watched is self._view.focusProxy():
            t = event.type()
            if (
                t == QEvent.Type.KeyPress
                and sys.platform == "darwin"
                and event.key() == Qt.Key.Key_CapsLock
            ):
                # macOS switches input source on Caps Lock and may report the
                # new locale only after the next key: arm on the key itself.
                self._on_input_language_changed()
            elif self._ime_armed_until and t in (QEvent.Type.KeyPress, QEvent.Type.InputMethod):
                self._check_first_key(event)
            elif t in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
                if event.mimeData().hasUrls() and self._drop_target(event) is not None:
                    event.acceptProposedAction()
                    self._set_drop_hint(True)
                    return True
                self._set_drop_hint(False)
            elif t == QEvent.Type.DragLeave:
                self._set_drop_hint(False)
            elif t == QEvent.Type.Drop:
                self._set_drop_hint(False)
                comp = self._drop_target(event)
                if comp is not None and event.mimeData().hasUrls():
                    paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
                    if paths:
                        comp.add_attachments(paths)
                        self.schedule_push()
                    event.acceptProposedAction()
                    return True
        return super().eventFilter(watched, event)

    def _drop_target(self, event):
        """The Lead composer when the drop is over the composer area."""
        r = self._anchors.get("comp")
        comp = self._composer()
        if r is None or comp is None:
            return None
        # the render-widget child fills the view, so its coordinates are the page's
        return comp if r.contains(event.position().toPoint()) else None

    def _set_drop_hint(self, on: bool) -> None:
        if on != self._drop_hint and self._page_ready:
            self._drop_hint = on
            self._view.page().runJavaScript(f"window.dropHint({'true' if on else 'false'});")

    def cmd_newPane(self, _a: dict) -> None:
        self._mw._on_open_shell_clicked()

    def cmd_closePane(self, a: dict) -> None:
        pane = self._pane(a["role"])
        if pane is not None:
            pane._btn_close.click()

    def cmd_paneAction(self, a: dict) -> None:
        pane = self._pane(a["role"])
        if pane is None:
            return
        act = a["action"]
        if act == "scrollBottom":
            pane._terminal._view.page().runJavaScript("try{term.scrollToBottom()}catch(e){}")
            return
        btn = {
            "spawn": "_btn_spawn",
            "export": "_btn_export",
            "clear": "_btn_clear_view",
            "zoomOut": "_btn_zoom_out",
            "zoomIn": "_btn_zoom_in",
            "zoomReset": "_btn_zoom_reset",
            "lock": "_btn_lock",
            "min": "_btn_min",
        }.get(act)
        b = getattr(pane, btn, None) if btn else None
        if b is not None:
            b.click()

    # composer ----------------------------------------------------------
    def _composer(self):
        pane = self._pane("lead")
        return getattr(pane, "composer", None)

    def cmd_send(self, a: dict) -> None:
        comp = self._composer()
        if comp is None:
            return
        comp.editor.setPlainText(a.get("text", ""))
        comp.submit()
        # submit() keeps the draft + shows a status when the guard refuses
        if comp.editor.toPlainText():
            self.toast(comp._status.text() or "ส่งไม่ได้")
            self._view.page().runJavaScript("window.keepDraft();")
        else:
            self._view.page().runJavaScript("window.clearDraft();")

    def cmd_attach(self, _a: dict) -> None:
        comp = self._composer()
        if comp is not None:
            comp._on_browse()

    def cmd_pasteImage(self, a: dict) -> None:
        import base64

        comp = self._composer()
        if comp is None:
            return
        img = QImage.fromData(base64.b64decode(a.get("b64", "")))
        if not img.isNull():
            comp._on_image_pasted(img)

    def cmd_removeAttachment(self, a: dict) -> None:
        comp = self._composer()
        if comp is not None:
            comp.remove_attachment(a["path"])

    def cmd_keysMode(self, a: dict) -> None:
        comp = self._composer()
        if comp is not None:
            comp.set_terminal_unlocked(bool(a.get("on")))
            if a.get("on"):
                self._focus_terminal(self._pane("lead"))

    def cmd_answer(self, a: dict) -> None:
        from .lead_composer import answers_valid

        comp = self._composer()
        if comp is None:
            return
        answers = a.get("answers", [])
        if not answers_valid(comp.card.questions(), answers):
            self.toast("เลือกคำตอบให้ครบทุกข้อก่อน")
            return
        comp.questionAnswered.emit(answers)

    def cmd_answerInTerminal(self, _a: dict) -> None:
        comp = self._composer()
        if comp is not None:
            comp.set_terminal_unlocked(True)
            self._focus_terminal(self._pane("lead"))

    # file tree -------------------------------------------------------------
    def _file_item(self, a: dict):
        ex = getattr(self._tab(), "explorer", None)
        if ex is None:
            return None, None
        from .project_explorer import item_at

        return ex, item_at(ex, str(a.get("id", "")))

    def cmd_fileToggle(self, a: dict) -> None:
        _ex, item = self._file_item(a)
        if item is not None:
            item.setExpanded(not item.isExpanded())

    def cmd_fileClick(self, a: dict) -> None:
        ex, item = self._file_item(a)
        if item is not None:
            self._file_sel = str(a.get("path", ""))
            ex.tree.itemClicked.emit(item, 0)

    def cmd_fileOpen(self, a: dict) -> None:
        ex, item = self._file_item(a)
        if item is not None:
            ex.tree.itemDoubleClicked.emit(item, 0)

    def cmd_fileMenu(self, a: dict) -> None:
        ex, item = self._file_item(a)
        if item is not None:
            from PyQt6.QtGui import QCursor

            self._file_sel = str(a.get("path", ""))
            ex.show_menu_for(item, QCursor.pos())

    # usage popup / sidebar extras ---------------------------------------
    def cmd_usageAutoFetch(self, a: dict) -> None:
        from . import usage_shared

        usage_shared.set_auto_fetch_enabled(bool(a.get("on")))

    def cmd_pending(self, a: dict) -> None:
        nav = self._mw.tabs
        item = nav._pending_list.item(int(a["i"]))
        if item is not None:
            nav._on_pending_item_clicked(item)

    def cmd_pmClose(self, _a: dict) -> None:
        self._mw.tabs.pmCloseRequested.emit()

    def cmd_composerFont(self, a: dict) -> None:
        comp = self._composer()
        btn = {-1: "_btn_font_smaller", 0: "_btn_font_reset", 1: "_btn_font_larger"}.get(
            int(a.get("d", 0))
        )
        if comp is not None and btn:
            getattr(comp, btn).click()

    def status_message(self, text: str) -> None:
        """Transient notices of the hidden Qt status bar (approve failed, …).
        The 2-second "cockpit · cli N" repaint is not a notice."""
        if text and not text.startswith(("cockpit", "cli port")):
            self.toast(text)

    # bottom bar --------------------------------------------------------
    def cmd_shell(self, _a: dict) -> None:
        self._mw._on_open_shell_clicked()

    def cmd_doctor(self, _a: dict) -> None:
        self._mw._on_doctor_clicked()

    def cmd_settings(self, _a: dict) -> None:
        self._mw._on_team_chip_clicked()

    def cmd_sysAction(self, a: dict) -> None:
        btn = {
            "performance": "_chip_performance",
            "update": "_btn_update",
            "restart": "_btn_restart",
            "remote": "_chip_remote",
            "team": "_chip_team_preset",
            "accounts": "_btn_provider",
            "auth": "_btn_claude_auth",
        }.get(a.get("id", ""))
        b = getattr(self._mw, btn, None) if btn else None
        if b is not None:
            b.click()

    def cmd_help(self, _a: dict) -> None:
        self._mw._show_help()

    def cmd_tutorial(self, _a: dict) -> None:
        self._mw._start_tutorial()

    def cmd_logsDock(self, _a: dict) -> None:
        self._mw._on_toggle_logs(None)

    def cmd_editorDock(self, _a: dict) -> None:
        self._mw._editor_dock.setVisible(not self._mw._editor_dock.isVisible())

    # tasks panel --------------------------------------------------------
    def cmd_tasksOpen(self, a: dict) -> None:
        self._tasks_open = bool(a.get("on"))

    def cmd_tasksToggle(self, _a: dict) -> None:
        self._tasks_open = not self._tasks_open

    def cmd_tasksTab(self, a: dict) -> None:
        self._tasks_tab = a.get("tab", "backlog")
        if self._tasks_tab == "git":
            self._refresh_git()

    def cmd_backlogDialog(self, _a: dict) -> None:
        self._mw._open_backlog_dialog()

    def cmd_taskDock(self, _a: dict) -> None:
        self._mw._toggle_tasks_dock(None)

    def _refresh_git(self) -> None:
        proj = self._mw._active_project_name()
        if not proj or self._git_busy:
            return
        import threading

        self._git_busy = True

        def work() -> None:
            try:
                from . import git_status

                repos = git_status.collect(proj)
                data = [
                    {
                        "key": r.key,
                        "branch": r.branch,
                        "ahead": r.ahead,
                        "behind": r.behind,
                        "dirty": r.staged + r.modified + r.untracked,
                        "error": r.error,
                        "commits": [f"{c.sha} {c.subject}" for c in r.commits[:5]],
                    }
                    for r in repos
                ]
                self._git_cache = {"project": proj, "repos": data, "ts": time.time()}
            except Exception as exc:
                self._git_cache = {"project": proj, "repos": [], "error": str(exc)}
            self._git_busy = False

        threading.Thread(target=work, name="chrome-git", daemon=True).start()


_log_cache: tuple[tuple[str, int, int, int], list[str]] | None = None


def _log_tail(n: int = 60) -> list[str]:
    """Last *n* event-log lines; the file is only read when mtime/size moved."""
    global _log_cache
    try:
        from .config import EVENTS_LOG

        st = os.stat(EVENTS_LOG)
        sig = (str(EVENTS_LOG), st.st_mtime_ns, st.st_size, n)
        if _log_cache is not None and _log_cache[0] == sig:
            return _log_cache[1]
        with open(EVENTS_LOG, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 24_000))
            data = fh.read().decode("utf-8", "replace")
        _log_cache = (sig, data.splitlines()[-n:])
        return _log_cache[1]
    except Exception:
        return []


def _nav_row(mw: Any, i: int) -> Any:
    row = getattr(mw.tabs, "_row_widget", None)
    return row(i) if callable(row) else None


def _build_nav(mw: Any) -> dict:
    """Bits of the (hidden) Qt sidebar the rail must keep showing."""
    nav = mw.tabs
    pending = getattr(nav, "_pending_list", None)
    close_pm = getattr(nav, "_pm_close_btn", None)
    return {
        "tunnel": getattr(nav, "_tunnel_state", "off"),
        "tunnelTip": getattr(nav, "_tunnel_tooltip", ""),
        "pending": [pending.item(i).text() for i in range(pending.count())] if pending else [],
        "pmOpen": close_pm is not None and not close_pm.isHidden(),
    }


def _build_usage(mw: Any) -> dict | None:
    """The tab-corner UsageMeter (chip + click-through popup) as data."""
    meter = getattr(mw, "_limit_label", None)
    if meter is None:
        return None
    from datetime import UTC, datetime

    from .usage_meter import popup_model

    try:
        text, color = meter.chip
        out = popup_model(meter.usages(), datetime.now(tz=UTC))
    except RuntimeError:  # widget torn down mid-push
        return None
    out["chip"] = text
    out["color"] = color
    return out


def _build_files(mw: Any, host: ChromeHost) -> list[dict]:
    """Visible rows of the current project's ProjectExplorer tree. The (hidden)
    Qt widget stays the model: lazy listing, git badges, CHANGES, menu."""
    tab = mw._current_tab()
    ex = getattr(tab, "explorer", None)
    if ex is None:
        return []
    if id(ex) not in host._file_feeds:  # repaint as soon as a lazy listing lands
        host._file_feeds.add(id(ex))
        ex.index.dirListed.connect(lambda *_a: host.schedule_push())
    from .project_explorer import file_rows

    rows = file_rows(ex)
    for row in rows:
        row["sel"] = row["path"] != "" and row["path"] == host._file_sel
    return rows


def build_state(mw: Any, host: ChromeHost) -> dict:
    """Snapshot of everything the page shows. Cheap; reads existing state only."""
    from .project_tab import ProjectTab

    tabs = mw.tabs
    cur = tabs.currentIndex()
    projects = []
    for i in range(tabs.count()):
        tab = tabs.widget(i)
        if not isinstance(tab, ProjectTab):
            continue
        try:
            panes = mw.orch._project_panes(tab.project_name)
        except Exception:
            panes = {}
        alive = [p for p in panes.values() if getattr(p.session, "is_alive", False)]
        running = [p for p in alive if p.state == "working"]
        need = sum(1 for k in host.attention(tab.project_name).values() if k == "waiting")
        if not alive:
            sub = "ว่าง"
        else:
            sub = f"{len(alive)} pane · " + (f"{len(running)} กำลังรัน" if running else "ว่าง")
        ratio = getattr(_nav_row(mw, i), "_usage_ratio", None)
        projects.append(
            {
                "ctx": None if ratio is None else int(ratio * 100),
                "index": i,
                "name": tab.project_name,
                "ini": _ini(tab.project_name),
                "sub": sub,
                "need": need,
                "active": i == cur,
                "alive": len(alive),
                "running": len(running),
            }
        )

    state: dict[str, Any] = {
        "theme": cockpit_theme.current_variant(),
        "termBg": cockpit_theme.TERMINAL_BG,
        "projects": projects,
        "railCollapsed": host._rail_collapsed,
        "railW": host._rail_w,
        "tasksW": host._tasks_w,
        "tasksOpen": host._tasks_open,
        "tasksTab": host._tasks_tab,
        "waitingTotal": 0,
        "panes": [],
        "header": None,
        "composer": None,
        "tasks": {},
        "bottom": {},
        "shortcuts": True,
        "nav": _build_nav(mw),
        "usage": _build_usage(mw),
        "files": _build_files(mw, host),
        "webscan": host._webscan,
    }

    tab = mw._current_tab() if cur >= 0 else None
    if isinstance(tab, ProjectTab):
        pt = tab.pane_tabs
        current_w = pt.currentWidget()
        attn = host.attention(tab.project_name)
        for i in range(pt.count()):
            pane = pt.widget(i)
            role = getattr(pane, "role", None)
            if role is None:
                continue
            key, label = _pane_status(pane, attn.get(role.name, ""))
            disp = pane.provider_model_display()
            model = disp.short_text.split("·", 1)[-1].strip() if disp else ""
            state["panes"].append(
                {
                    "role": role.name,
                    "label": role.label,
                    "color": cockpit_theme.ROLE_COLORS.get(role.name, role.color),
                    "model": model,
                    "provider": disp.short_text if disp else "",
                    "status": key,
                    "statusText": label,
                    "current": pane is current_w,
                    "closable": role.name != "lead",
                }
            )
        state["waitingTotal"] = len(host._waiting_panes())
        if isinstance(current_w, object) and getattr(current_w, "role", None) is not None:
            pane = current_w
            usage_text, pct = "", None
            try:
                u = pane.current_usage()
                if u and not pane._token_label.isHidden():
                    usage_text = pane._token_label.text()
                    from .token_meter import effective_context_limit

                    lim = effective_context_limit(
                        u["model"], u["prompt"], base=getattr(pane, "_context_limit", None)
                    )
                    pct = round(100 * u["prompt"] / lim) if lim else None
            except Exception:
                pass
            key, label = _pane_status(pane, attn.get(pane.role.name, ""))
            disp = pane.provider_model_display()
            state["header"] = {
                "role": pane.role.name,
                "label": pane.role.label,
                "color": cockpit_theme.ROLE_COLORS.get(pane.role.name, pane.role.color),
                "project": tab.project_name,
                "provider": disp.short_text if disp else "",
                "status": key,
                "statusText": label,
                "note": pane.last_note or "",
                "usageText": usage_text,
                "usagePct": pct,
                "hasSession": bool(getattr(pane.session, "is_alive", False)),
                "locked": bool(getattr(pane, "_input_locked", False)),
                "canLock": hasattr(pane, "_btn_lock"),
                "isLead": pane.role.name == "lead",
            }
        lead = tab.lead_pane
        comp = getattr(lead, "composer", None)
        if comp is not None:
            q = None
            if comp.question_visible():
                q = comp.card.questions()
            state["composer"] = {
                "placeholder": f"พิมพ์งานถึง {lead.role.label}…",
                "attachments": [
                    {"path": p, "name": os.path.basename(p)} for p in comp.attachments()
                ],
                "question": q,
                "keysOn": bool(comp._btn_keys.isChecked()),
                "status": "" if comp._status.isHidden() else comp._status.text(),
                "fontPt": getattr(comp, "_font_size", None),
            }

    state["tasks"] = _build_tasks(mw, host, state)
    state["bottom"] = _build_bottom(mw)
    state["viewMode"] = host.view_mode()
    if state["viewMode"] in ("3d", "pip") and isinstance(tab, ProjectTab):
        from .web_office import build_office

        state["office"] = build_office(mw, tab, host.attention(tab.project_name), state)
    return state


_GROUPS = (
    ("doing", "กำลังทำ", "in"),
    ("review", "รอตรวจ", "vi"),
    ("todo", "รอ", "wa"),
    ("waiting", "รอเจ้าของ", "wa"),
    ("blocked", "ติดอยู่", "er"),
)


# an absolute path (drive letter or /dir/...), quoted or bare
_FULL_PATH = re.compile(
    r"""(["'])((?:[A-Za-z]:[\\/]|/)[^"'\n]+)\1"""
    r"""|((?:\b[A-Za-z]:[\\/]|(?<![\w./:])/(?=[^/\s]+/))[^\s"'()]+)"""
)


def _short_title(title: str, detail: str = "") -> str:
    """Display only: every full path in a task title becomes its file name."""
    # backlog stores a clipped title ("…"), which can cut a path in half: read the
    # whole first line from the detail instead and let the card clamp it.
    first = detail.strip().partition("\n")[0]
    if title.endswith("…") and first.startswith(title[:-1]):
        title = first
    return _FULL_PATH.sub(lambda m: re.split(r"[\\/]", (m[2] or m[3]).rstrip("\\/"))[-1], title)


def _build_tasks(mw: Any, host: ChromeHost, state: dict) -> dict:
    proj = mw._active_project_name()
    out: dict[str, Any] = {"project": proj or ""}
    if not proj:
        return out
    try:
        from . import backlog

        items = backlog.list_items_shared(proj)
    except Exception:
        items = []
    groups = []
    for key, label, cls in _GROUPS:
        sel = [it for it in items if it.get("status") == key]
        if not sel:
            continue
        groups.append(
            {
                "key": key,
                "label": label,
                "cls": cls,
                "items": [
                    {
                        "id": it.get("id"),
                        "title": _short_title(
                            str(it.get("title") or ""), str(it.get("detail") or "")
                        ),
                        "who": (it.get("source") or "")[:24],
                        "whoColor": cockpit_theme.ROLE_COLORS.get(
                            (it.get("source") or "").lower(), ""
                        ),
                    }
                    for it in sel[:30]
                ],
                "count": len(sel),
            }
        )
    out["groups"] = groups
    out["total"] = sum(g["count"] for g in groups)
    # question cards: the Lead's pending question(s)
    cards = []
    for proj_name, role, pane in host._waiting_panes():
        if proj_name != proj:
            continue
        comp = getattr(pane, "composer", None)
        in_card = bool(comp is not None and comp.question_visible())
        qs = comp.card.questions() if in_card else []
        cards.append(
            {
                "role": role,
                "label": pane.role.label,
                "color": cockpit_theme.ROLE_COLORS.get(role, pane.role.color),
                "text": str(qs[0].get("prompt") or "") if qs else "รอคำตอบใน terminal ของ pane นี้",
                "inCard": in_card,
            }
        )
    out["questions"] = cards
    if host._tasks_tab == "git":
        out["git"] = host._git_cache if host._git_cache.get("project") == proj else {}
    if host._tasks_tab == "logs":
        out["logs"] = _log_tail()
    return out


def _update_state(text: str) -> dict | None:
    """The (hidden) update button's own text as {kind, to} for the bottom bar:
    `to` is "v2.3.9" on an installed cockpit, a commit count on a checkout."""
    if "Update available" in text:
        m = re.search(r"\(([^)]*)\)", text)
        return {"kind": "available", "to": m.group(1) if m else ""}
    if "Updating" in text:
        return {"kind": "busy", "to": ""}
    return None


def _build_bottom(mw: Any) -> dict:
    def txt(name: str) -> str:
        w = getattr(mw, name, None)
        try:
            return w.text() if w is not None else ""
        except RuntimeError:
            return ""

    perf = txt("_chip_performance")
    over = False
    try:
        over = not mw._chip_overage.isHidden()
    except Exception:
        pass
    upd = txt("_btn_update")
    remote = txt("_chip_remote")
    health = "ok"
    if "OVERLOAD" in perf.upper() or over:
        health = "warn"
    return {
        "message": mw._status.currentMessage() if hasattr(mw, "_status") else "",
        "plan": txt("_plan_badge"),
        "team": txt("_chip_team_preset"),
        "remote": remote,
        "remoteOn": bool(remote)
        and getattr(mw, "_chip_remote", None) is not None
        and not mw._chip_remote.isHidden(),
        "provider": txt("_btn_provider"),
        "perf": perf,
        "overage": over,
        "update": upd,
        "updateState": _update_state(upd),
        "version": __version__,
        "localEdits": upd if "Local edits" in upd else "",
        "health": health,
        "pid": os.getpid(),
        "authVisible": hasattr(mw, "_btn_claude_auth"),
    }
