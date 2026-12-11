"""Main cockpit window.

Layout (2026-06-26 redesign — presentation only):
  - A left **sidebar** (`ProjectNav`) lists every open project; the selected
    project's `ProjectTab` fills the right.
  - Inside a ProjectTab every pane — Lead + each teammate — is a **tab**, so
    one full-size pane shows at a time and the user switches with the tab strip.
  - When Lead does `takkub assign --role X`, the orchestrator emits
    `paneRequested("X")`; MainWindow creates an AgentPane and adds it as a new
    pane-tab. `takkub done` / the pane × removes that tab.
  - Only the visible pane of the visible project paints (keep-alive); the rest
    suspend so Chromium can release their renderer RAM. A red dot lands on the
    Lead pane-tab when a notice arrives while the user is on another pane.

`ProjectNav` exposes a QTabWidget-compatible API so MainWindow's project call
sites (widget/count/addTab/removeTab/setCurrentIndex/currentChanged) are
unchanged from the old top-tab-strip implementation.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSettings,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSpacerItem,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import cockpit_theme, desktop_toast, web_chrome
from .agent_pane import AgentPane
from .cli_server import CliServer
from .config import (
    EVENTS_LOG,
    active_project,
    clear_active_project,
    get_open_tabs,
    list_project_names,
    preset_roles_for_active,
    project_folder_exists,
    set_active_project,
    set_open_tabs,
)
from .editor_widget import EditorHost
from .limit_panel import LimitPanelMixin
from .logs_panel import LogsPanel
from .orchestrator import Orchestrator, _log_event
from .orchestrator_text import boot_phase as _boot_phase
from .preview_widget import PreviewHost
from .project_explorer import project_roots
from .project_nav import ProjectNav
from .project_tab import ProjectTab
from .project_wizard import ProjectWizardMixin
from .pty_session import wait_for_teardowns
from .roles import DEFAULT_TEAMMATES, LEAD, Role, by_name
from .status_header import StatusHeaderMixin
from .task_dock import COLLAPSED_W as _TASKS_DOCK_COLLAPSED_W
from .task_dock import EXPANDED_MIN_W as _TASKS_DOCK_EXPANDED_W
from .task_dock import TaskDockWidget
from .tutorial_overlay import TutorialOverlay, TutorialStep, has_seen_tutorial
from .update_panel import MainWindowUpdateMixin
from .usage_meter import UsageMeter
from .user_actions import UserActionsMixin

# Tier 1 quiet-boot constants: event-driven debounce before Lead spawn.
# Each poll fires from a separate QTimer callback (one event-loop turn).
# Streak resets when InSendMessageEx / modal-popup / app-inactive observed.
_BOOT_LEAD_INITIAL_MS = 150  # wait after first-paint before starting debounce
_BOOT_LEAD_POLL_MS = 50  # ms between debounce turns
_BOOT_LEAD_QUIET_N = 3  # consecutive clear turns required (~150-250 ms total)
# Foreground focus is only a "did the activation storm happen yet" heuristic.
# A cockpit launched behind another window, on a locked screen or from the
# phone (`takkub restart`) may never get it, so after this long an inactive
# app stops holding Lead back (InSendMessageEx + modal stay hard gates).
_BOOT_LEAD_INACTIVE_GRACE_MS = 2_000


def _relative_project_path(project_name: str, path: str) -> str:
    """Best-effort `path` relative to whichever configured root of
    `project_name` contains it — shared by the editor's Ask Agent (#365
    phase 3) and the Explorer's (#374 GAP-010). Falls back to `path`
    unchanged for a malformed projects.json entry or a path outside every
    configured root."""
    try:
        for root in project_roots(project_name).values():
            try:
                return str(Path(path).resolve().relative_to(root))
            except ValueError:
                continue
    except Exception:  # defensive — malformed projects.json entry
        pass
    return path


def _handle_cli_bind_error(error_msg: str) -> None:
    """Called when CliServer.listen() fails. Logs, shows a critical dialog,
    then exits the application. The cockpit cannot function without the CLI
    server — pane communication (takkub send/done/list) is fully broken.
    """
    # 1. Persist to events.log so post-mortem debugging can confirm the cause.
    try:
        EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps(
            {
                "ts": datetime.now().isoformat(timespec="seconds"),
                "event": "cli_bind_failed",
                "error": error_msg,
            },
            ensure_ascii=False,
        )
        with open(EVENTS_LOG, "a", encoding="utf-8") as f:
            f.write(entry + "\n")
    except Exception:
        pass

    # 2. Show actionable dialog so the user knows exactly what happened.
    QMessageBox.critical(
        None,
        "เปิด CLI server ไม่สำเร็จ",
        f"CLI server ภายในของ cockpit จองพอร์ตไม่ได้:\n\n"
        f"  {error_msg}\n\n"
        "สาเหตุที่พบบ่อย:\n"
        "  • มี cockpit อีกตัวเปิดอยู่แล้ว\n"
        "  • Antivirus หรือ firewall บล็อก loopback socket\n"
        "  • ระบบ socket ของ Windows มีปัญหา (ลองรีสตาร์ทเครื่อง)\n\n"
        "ดูว่าอะไรจองพอร์ตอยู่:\n"
        "  netstat -ano | findstr :LISTENING\n\n"
        "cockpit จะปิดตัวเอง ปิดหน้าต่าง cockpit อื่นแล้วลองใหม่",
    )

    # 3. Graceful exit — pane workflow is non-functional without the CLI.
    QApplication.quit()


class MainWindow(
    MainWindowUpdateMixin,
    ProjectWizardMixin,
    UserActionsMixin,
    LimitPanelMixin,
    StatusHeaderMixin,
    QMainWindow,
):
    # Thread-safe signal: background limit_status.LimitStore emits UsageData|None
    # from a daemon thread → Qt queues the call so _on_usage_updated runs on the GUI thread.
    _usageUpdated: pyqtSignal = pyqtSignal(object)

    # ──────────────────────────────────────────────────────────────
    # backwards-compat accessors: until every callsite is rewritten to
    # explicitly target a project tab, these resolve to the *current*
    # tab's widgets so legacy methods keep working in single-tab mode.
    # ──────────────────────────────────────────────────────────────
    def _current_tab(self) -> ProjectTab:
        """Return the currently focused ProjectTab. Caller must not hold
        the reference across tab switches."""
        return self.tabs.currentWidget()

    @property
    def lead_pane(self) -> AgentPane:
        return self._current_tab().lead_pane

    @property
    def teammate_panes(self) -> dict[str, AgentPane]:
        return self._current_tab().teammate_panes

    def _apply_base_stylesheet(self) -> None:
        """The main-window chrome QSS, built from the currently-bound theme
        tokens — split out of __init__ so `retheme()` (#506) can re-apply it
        after a live variant switch."""
        self.setStyleSheet(
            f"QMainWindow {{ background-color: {cockpit_theme.GROUND_BODY}; }}"
            f"QStatusBar {{ background: {cockpit_theme.GROUND_PANEL}; "
            f"color: {cockpit_theme.TEXT_MUTED}; }}"
            f"QSplitter::handle {{ background: {cockpit_theme.GROUND_SELECT}; }}"
            f"QSplitter::handle:hover {{ background: {cockpit_theme.BORDER_STRONG2}; }}"
        )

    def _retheme_terminals(self) -> None:
        for i in range(self.tabs.count()):
            pane_tabs = getattr(self.tabs.widget(i), "pane_tabs", None)
            for k in range(pane_tabs.count() if pane_tabs is not None else 0):
                pane = pane_tabs.widget(k)
                try:
                    pane._terminal.apply_term_theme()
                    if self._chrome_host is not None:
                        pane.set_web_chrome(True)  # rebinds the flat pane background
                except (AttributeError, RuntimeError):
                    continue

    def retheme(self) -> None:
        """#506 live theme switch: re-apply the window chrome with the newly
        bound tokens. Status-bar chips/meters restyle themselves on their
        next periodic `_update_status` refresh (they compute style strings
        per tick). Project nav rows, task dock cards, and pane tab strips
        used to complete only on restart (2026-09-08 design review finding)
        — each now exposes its own `retheme()` hook, called below; each
        pane's terminal follows the theme unless Settings says "always dark"."""
        self._apply_base_stylesheet()
        self._retheme_terminals()
        if self._chrome_host is not None:
            self._chrome_host.retheme()
        try:
            self._update_status()
        except Exception:
            pass
        try:
            self.tabs.retheme()
        except Exception:
            pass
        try:
            self._tasks_dock_widget.retheme()
        except Exception:
            pass
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            hook = getattr(tab, "retheme", None)
            if callable(hook):
                try:
                    hook()
                except Exception:
                    pass

    def __init__(self) -> None:
        super().__init__()
        from .config import instance_window_title

        self.setWindowTitle(f"{instance_window_title()} — dev team cockpit")

        # Shipped inside the package (wheel) as static/icon.png so the taskbar /
        # title-bar icon works from an `npm install`/pip install; fall back to
        # the repo-root assets/ for an editable dev checkout.
        icon_path = Path(__file__).parent / "static" / "icon.png"
        if not icon_path.exists():
            icon_path = Path(__file__).parent.parent.parent / "assets" / "icon.png"
        app_icon = (
            QIcon(str(icon_path))
            if icon_path.exists()
            else self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation)
        )
        self.setWindowIcon(app_icon)
        from PyQt6.QtWidgets import QApplication as _QAppInst

        if _QAppInst.instance():
            _QAppInst.instance().setWindowIcon(app_icon)

        self.resize(1500, 900)

        self._settings = QSettings("agent-takkub", "cockpit")
        self._apply_base_stylesheet()

        # ── orchestrator + cli server ───────────────────────────
        _boot_phase("mw_orchestrator_start")
        self.orch = Orchestrator(self)
        _boot_phase("mw_orchestrator_built")
        # Inject the 3-layer spawn gate predicate (layers 1+2; layer 3 is the
        # Win32 InSendMessageEx check inside spawn_gate.py itself).
        # Prevents RPC_E_CANTCALLOUT_ININPUTSYNCCALL when QTimer fires during
        # a modal dialog, QMenu, or other nested Qt event loop.
        from PyQt6.QtWidgets import QApplication as _QApp

        self.orch.set_spawn_guard(
            lambda: _QApp.activeModalWidget() is not None or _QApp.activePopupWidget() is not None
        )
        self.cli = CliServer(self.orch, self)
        self.orch.paneRequested.connect(self._ensure_teammate_pane)
        self.orch.paneClosed.connect(self._remove_teammate_pane)
        self.orch.agentDone.connect(self._notify_agent_done)
        self.orch.crossTabDone.connect(self._on_cross_tab_done)
        self.orch.leadNotified.connect(self._on_lead_notified)
        self.orch.leadUnavailable.connect(self._on_lead_unavailable)
        self.orch.leadAutoDenyNotice.connect(
            lambda _project, text: self._status.showMessage(text, 15_000)
        )
        self.orch.sessionCapNotice.connect(self._on_session_cap_notice)
        self.orch.taskBudgetNotice.connect(self._on_task_budget_notice)
        self.orch.taskDisciplineConfirmation.connect(self._confirm_task_discipline)
        self.orch.idleReminderNotice.connect(self._on_idle_reminder_notice)
        # #715: question cards for the Lead composer (polls the active Lead).
        from .lead_composer_host import LeadQuestionHost

        self._lead_questions = LeadQuestionHost(self.orch, self._active_project_name, self)
        # `takkub restart` — same persist+relaunch path as the status-bar 🔄
        # button, minus the confirm dialog (typing the command IS the confirm).
        self.orch.restartRequested.connect(self._restart_cockpit)

        # ── system tray for desktop notifications ───────────────
        self._tray = QSystemTrayIcon(self)
        self._tray.setIcon(app_icon)
        self._tray.setToolTip("agent-takkub")
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()
        self._toast_target: tuple[str, str] | None = None
        self._tray.messageClicked.connect(self._on_toast_clicked)

        # ── root layout ─────────────────────────────────────────
        root = QWidget(self)
        outer = QHBoxLayout(root)
        # Edge-to-edge app-shell: the sidebar sits flush against the window
        # frame (modern look); ProjectNav paints its own panels/borders.
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(root)

        # Central navigator: a left sidebar lists open projects, the right side
        # stacks each project's ProjectTab (whose panes are themselves tabs).
        # ProjectNav exposes a QTabWidget-compatible API (widget/count/addTab/
        # removeTab/setCurrentIndex/currentChanged) so the rest of MainWindow is
        # unchanged; tab-bar-only concerns surface as dedicated signals.
        self.tabs = ProjectNav(self)
        self.tabs.addRequested.connect(self._on_new_tab_clicked)
        self.tabs.closeRequested.connect(self._on_tab_close_requested)
        self.tabs.contextMenuRequested.connect(self._on_tab_context_menu)
        self.tabs.openProjectRequested.connect(self._open_project_tab)
        self.tabs.pmOpenRequested.connect(self._on_open_pm_clicked)
        self.tabs.pmCloseRequested.connect(self._on_close_pm_clicked)
        # NOTE: `currentChanged` is connected further down in __init__ — once
        # the widgets its slot (`_on_tab_switched`) touches (the usage corner,
        # `_limit_label_host`, ...) exist. Connecting right here, before the
        # first tab is added, would fire the slot before those widgets exist,
        # raising AttributeError inside a Qt slot — which the event-dispatch
        # path then surfaces as a silent Chromium renderer crash on Windows
        # (pythonw shows nothing; the cockpit window never appears).

        # Web chrome (web_chrome.py): the project rail, pane tabs, pane header,
        # composer, Tasks panel and bottom bar are an HTML page in one
        # QWebEngineView; `self.tabs` (the terminal stack) is laid over its
        # slot. TAKKUB_WEB_CHROME=0 keeps the Qt chrome; a load failure falls
        # back at runtime (ChromeHost.fallback -> apply_chrome_mode(False)).
        self._chrome_host: web_chrome.ChromeHost | None = None
        if web_chrome.enabled():
            try:
                self.tabs.set_web_chrome(True)
                self._chrome_host = web_chrome.ChromeHost(self, self.tabs)
                web_chrome.set_active(True)
                outer.addWidget(self._chrome_host, 1)
            except Exception:  # never block boot on the new chrome
                logging.getLogger(__name__).exception("web chrome init failed; using Qt chrome")
                self._chrome_host = None
                self.tabs.set_web_chrome(False)
                web_chrome._fallback_latched = True
        if self._chrome_host is None:
            outer.addWidget(self.tabs, 1)
        else:
            self.tabs.currentChanged.connect(lambda _i: self._chrome_host.schedule_push())

        # ── editor dock: the ONE app-wide Monaco WebView (#365 phase 2) ──
        # Master-plan RAM hard rule §4: exactly one Monaco WebView for the
        # whole app, lazily created on first file open and fully destroyed
        # once every internal tab closes — see editor_widget.py's module
        # docstring. The QDockWidget shell always exists (same pattern as
        # _logs_dock/_tasks_dock below); only the WebView inside it comes
        # and goes. Built before the first ProjectTab so _wire_project_tab
        # (called immediately below) can connect to self._editor_host.
        self._editor_dock = QDockWidget("Editor", self)
        self._editor_dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        editor_container = QWidget()
        self._editor_dock.setWidget(editor_container)
        self._editor_dock.setMinimumWidth(480)
        self._editor_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._editor_dock)
        self._editor_host = EditorHost(editor_container, parent=self)
        self._editor_host.fileOpened.connect(self._on_editor_file_opened)
        self._editor_host.emptied.connect(self._editor_dock.hide)
        self._editor_host.gitRefreshNeeded.connect(self._on_editor_git_refresh_needed)
        self._editor_host.askAgentRequested.connect(self._on_editor_ask_agent)
        self.orch.openFileInEditorRequested.connect(self._editor_host.open_file)
        # #365 phase 10: lets `takkub doctor --workspace` report editor host
        # instance/tab-count state (orchestrator.py has no reference of its
        # own — the EditorHost is app-wide and MainWindow-owned).
        self.orch.set_editor_host(self._editor_host)

        # ── preview dock: the ONE app-wide Live Preview WebView (#365 phase 5) ──
        # Same master-plan §4 RAM hard rule as the editor dock above, same
        # lazy-create/destroy shape — see preview_widget.py's module
        # docstring. Orchestrator's previewOpened/Updated/Closed are a 1:1
        # re-emit of PreviewController's own signals (orchestrator.py
        # __init__), so `takkub preview`/`takkub design publish` (any pane,
        # any project) reaches this dock through the same CLI -> IPC ->
        # Orchestrator path every other cockpit command uses.
        self._preview_dock = QDockWidget("Preview", self)
        self._preview_dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        preview_container = QWidget()
        self._preview_dock.setWidget(preview_container)
        self._preview_dock.setMinimumWidth(480)
        self._preview_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._preview_dock)
        self._preview_host = PreviewHost(preview_container, parent=self)
        self._preview_host.opened.connect(self._on_preview_opened)
        self._preview_host.closed.connect(self._preview_dock.hide)
        self._preview_host.approveRequested.connect(self._on_preview_approve_requested)
        self._preview_host.reviseRequested.connect(self._on_preview_revise_requested)
        self._preview_host.navigationBlocked.connect(self._on_preview_navigation_blocked)
        # #364 lever 1: discard the shared renderer once the dock isn't on
        # screen (hidden, or just not the active tab in a tabified group) —
        # same "hidden = discard candidate" wiring terminal_widget.py's
        # pane-tab keep-alive uses, applied to the dock instead of a tab.
        self._preview_dock.visibilityChanged.connect(self._preview_host.set_keepalive)
        # #369 BUG-002: previewOpened/Updated fire for ANY project's Preview,
        # not just the one currently on screen — routed through
        # _on_preview_state_changed so a background project's update never
        # hijacks the shared host away from the active tab.
        self.orch.previewOpened.connect(self._on_preview_state_changed)
        self.orch.previewUpdated.connect(self._on_preview_state_changed)
        self.orch.previewClosed.connect(self._preview_host.close_project)

        # Build the initial tab for the active project. Order matters: adding the
        # ProjectTab to the stack re-parents it; if a QWebEngineView were already
        # nested inside when that happens, Chromium's renderer crashes silently
        # on Windows ("composition surface invalidated"). Adding the tab BEFORE
        # creating the Lead AgentPane keeps the chain stable from first paint on.
        initial_project = active_project()[0] or "default"
        initial_tab = ProjectTab(initial_project, lead_pane=None)
        self.tabs.addTab(initial_tab, initial_project)
        self._wire_project_tab(initial_tab)
        initial_lead = AgentPane(LEAD, parent=initial_tab)
        self.orch.register_pane(initial_lead, project=initial_project)
        self._wire_lead_composer(initial_lead, initial_project)
        initial_tab.attach_lead(initial_lead)
        self.tabs.setCurrentIndex(0)

        # Usage-window readout — sits as the corner widget of the active
        # project's pane_tabs (top-right, same row as the Lead/teammate tabs).
        # On every project switch _on_tab_switched reparents this single label
        # into the new active ProjectTab's corner via mount_usage_widget().
        self._limit_label = UsageMeter()
        self._limit_label.setToolTip(
            "Lead provider usage — คลิกเพื่อดูรายละเอียดทุก provider\n"
            "หัว meter จะตาม provider ที่ Lead ใช้งานจริง"
        )

        # ── status bar ────────────────────────────────────
        self._build_status_bar()
        if self._chrome_host is not None:
            # Hidden, not removed: its chips/buttons keep refreshing and the
            # web bottom bar reads/clicks them (web_chrome._build_bottom).
            self._status.hide()
            self._status.messageChanged.connect(self._chrome_host.status_message)
            self.orch.statusChanged.connect(self._chrome_host.schedule_push)
            self.orch.ledgerChanged.connect(lambda _p: self._chrome_host.schedule_push())
        # The performance-health chip (_chip_performance, built inside
        # _build_status_bar) used to live in the global status-header row.
        # It's parked here instead, side-by-side with the token/usage meter,
        # as one small container so both travel together as a single corner
        # widget across tab switches/closes.
        self._usage_corner = QWidget()
        _usage_corner_layout = QHBoxLayout(self._usage_corner)
        _usage_corner_layout.setContentsMargins(0, 0, 0, 0)
        _usage_corner_layout.setSpacing(6)
        _usage_corner_layout.addWidget(self._chip_performance)
        _usage_corner_layout.addWidget(self._limit_label)
        # Mount the corner widget into the initial tab's pane_tabs corner.
        # _limit_label_host tracks the current owner so _on_tab_switched can
        # explicitly clear the old corner before mounting on the new tab.
        self._limit_label_host: ProjectTab | None = initial_tab
        initial_tab.mount_usage_widget(self._usage_corner)

        # Only NOW is it safe to listen for project switches — `_on_tab_switched`
        # touches the usage corner / `_limit_label_host` above, which didn't
        # exist when the first row was added (see the deferred-connect note).
        self.tabs.currentChanged.connect(self._on_tab_switched)

        # ── limit-status store (background thread → GUI via signal) ───
        self._limit_store = None
        self._usageUpdated.connect(self._on_usage_updated)
        # Defer 3 s so the boot sequence settles before the first HTTP hit.
        QTimer.singleShot(3_000, self._init_limit_store)

        # First-run guided tour — fire once the window is up and the status-bar
        # chips it points at exist. Persisted flag makes it once-per-install;
        # replayable from the ❓ Tour button.
        QTimer.singleShot(1_500, self._maybe_autostart_tutorial)

        # ── bottom logs dock (hidden by default) ────────────────
        self._logs_dock = QDockWidget("events", self)
        self._logs_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self._logs_dock.setWidget(LogsPanel(EVENTS_LOG))
        self._logs_dock.setMinimumHeight(140)
        self._logs_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._logs_dock)

        # ── right-side task-tree dock (A8, hidden by default) ───
        self._tasks_dock = QDockWidget("Task List", self)
        self._tasks_dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self._configure_tasks_dock_chrome(self._tasks_dock)
        self._tasks_dock_widget = TaskDockWidget()
        self._tasks_dock_widget.set_project(initial_project)
        self._tasks_dock.setWidget(self._tasks_dock_widget)
        self._tasks_dock.setMinimumWidth(_TASKS_DOCK_EXPANDED_W)
        self._tasks_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._tasks_dock)
        # Belt-and-suspenders: DockWidgetFloatable is intentionally never set
        # (see _configure_tasks_dock_chrome), so the user can't drag it into
        # a floating top-level window — but if anything ever flips
        # isFloating() anyway (e.g. a future features change), snap it back
        # instead of letting it render with OS window chrome.
        self._tasks_dock.topLevelChanged.connect(
            lambda floating: self._tasks_dock.setFloating(False) if floating else None
        )
        self._tasks_dock_anim: QParallelAnimationGroup | None = None
        self._tasks_dock_widget.collapseToggled.connect(self._on_tasks_dock_collapse_toggled)
        # Live refresh: the Task Ledger (A7) writes on every assign/done/
        # fail/close; Orchestrator emits ledgerChanged right after each write
        # lands, so the dock repaints only the one project card that changed
        # instead of polling the state file on a timer.
        # #1044: deferred + coalesced — never rebuilt inside done()/close().
        self.orch.ledgerChanged.connect(self._tasks_dock_widget.schedule_refresh)

        # Periodic session snapshot so a hard crash (Alt+F4 mishandled,
        # power loss, force-kill from Task Manager) still leaves a recent
        # picture on disk for the next launch. closeEvent writes one final
        # time on a clean shutdown.
        self._session_save_timer = QTimer(self)
        self._session_save_timer.setInterval(60_000)
        self._session_save_timer.timeout.connect(self.orch.write_session_snapshot_async)
        self._session_save_timer.start()

        # Heartbeat for the dead-man watchdog in app.py._start_deadman_watchdog.
        # The watchdog daemon thread reads _heartbeat_ts; if it stops advancing
        # for ~30 s the watchdog assumes the main thread is wedged and calls
        # os._exit(1). Writing a float is effectively atomic under CPython's GIL.
        #
        # Interval is 250 ms (not 1 s) so the watchdog can resolve SUB-SECOND
        # main-thread stalls — the brief freezes felt while typing during a pane
        # spawn. With a 1 s beat, normal age regularly approached 1 s and would
        # false-trigger the 0.75 s soft-stall log threshold; a 250 ms beat keeps
        # normal age well under it. The extra timestamp writes are negligible.
        self._heartbeat_ts: float = time.monotonic()
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(250)
        self._heartbeat_timer.timeout.connect(self._tick_heartbeat)
        self._heartbeat_timer.start()

        # Update check — two-stage strategy:
        # 1. singleShot 30 s after boot: first poll without blocking startup.
        # 2. Recurring 5-minute timer started *after* the singleShot fires
        #    (wired inside _schedule_update_check) so fetch never runs on
        #    the Qt main thread — each poll offloads to a QThreadPool worker.
        QTimer.singleShot(30_000, self._schedule_update_check)
        self._update_poll_timer = QTimer(self)
        self._update_poll_timer.setInterval(5 * 60 * 1000)  # 5 minutes
        self._update_poll_timer.timeout.connect(self._schedule_update_check)
        # Start after the singleShot so the first background fetch doesn't
        # race with the boot fetch.
        QTimer.singleShot(30_000, self._update_poll_timer.start)

        self._install_shortcuts()

        # ── boot: start CLI server + auto-spawn Lead ────────────
        _boot_phase("mw_init_end")
        QTimer.singleShot(0, self._boot)

        # Restore window/splitter sizes from last session (after layout is
        # built so the splitter has children to size).
        QTimer.singleShot(0, self._restore_window_state)

    # ──────────────────────────────────────────────────────────────
    # teammate pane lifecycle
    # ──────────────────────────────────────────────────────────────
    def _wire_project_tab(self, tab: ProjectTab) -> None:
        """Route a ProjectTab's pane-tab × close button into the orchestrator
        close chain — the same teardown path the pane header's own × uses.

        A USER click on the tab's × gates on the same confirm dialog as the
        pane header's own × (orch.confirm_manual_pane_close). Nothing else
        calls this connection — auto-close, close-all, and CLI close all go
        straight to orch.close()/close_all_teammates(), so automation never
        blocks on it."""
        tab.paneCloseRequested.connect(
            lambda role, proj=tab.project_name, t=tab: self._on_tab_pane_close_requested(
                role, proj, t
            )
        )
        # Explorer double-click / "Open in Takkub" (#365 phase 2) → the one
        # app-wide EditorHost, same destination as the terminal-path-click
        # route wired through orch.openFileInEditorRequested above.
        tab.openFileRequested.connect(self._editor_host.open_file)
        # CHANGES-row click (#365 phase 4) → open the file AND its git-HEAD
        # diff in one round-trip.
        tab.openDiffRequested.connect(
            lambda proj, path: self._editor_host.open_file(proj, path, show_diff=True)
        )
        # Explorer context menu "Ask Agent" (#374 GAP-010).
        tab.askAgentRequested.connect(self._on_explorer_ask_agent)
        # #365 phase 10: register this project's live explorer index (tree
        # scan time) with the orchestrator for `takkub doctor --workspace`.
        # `tab.explorer` can be None (degrades gracefully on a malformed
        # projects.json entry — see ProjectTab's own comment on this).
        if tab.explorer is not None:
            self.orch.register_workspace_diag_source(
                tab.project_name, "tree_index", tab.explorer.index
            )

    def _on_tab_pane_close_requested(self, role: str, project: str, tab: ProjectTab) -> None:
        pane = tab.teammate_panes.get(role)
        if not self.orch.confirm_manual_pane_close(pane, role, project):
            return
        self.orch.close(role, project=project)

    def _on_editor_file_opened(self, _project_name: str, _path: str) -> None:
        self._editor_dock.show()
        self._editor_dock.raise_()
        self._editor_host.focus()

    def _on_preview_opened(self, _project_name: str) -> None:
        self._preview_dock.show()
        self._preview_dock.raise_()

    def _active_project_name(self) -> str | None:
        """Project namespace of whichever tab is currently focused, or
        `None` with no tabs open. Duck-typed on purpose — `self.tabs`'s
        `currentWidget()` only ever returns a `ProjectTab` or `None` in
        production, so this stays trivially testable against a fake `self`
        without constructing one."""
        tab = self.tabs.currentWidget()
        return getattr(tab, "project_name", None)

    def _on_preview_state_changed(self, project: str, state) -> None:
        """`Orchestrator.previewOpened`/`previewUpdated` fire for whichever
        project's Preview just opened/changed — that may not be the tab the
        user currently has focused. The shared `PreviewHost` must only ever
        paint the active tab's project (#369 BUG-002); a background
        project's update just gets a status-bar notice instead of hijacking
        the dock."""
        if project != self._active_project_name():
            self._status.showMessage(
                f"preview[{project}] updated in the background — switch tabs to view", 5_000
            )
            return
        self._preview_host.show_state(project, state)

    def _sync_preview_to_active_tab(self, project: str | None) -> None:
        """Called on every tab switch (#369 BUG-002): show whatever Preview
        state the newly active project already has open, or — if it has
        none — hide the dock so a previous, now-inactive project's content
        stops being visible. Deliberately never touches `PreviewHost`'s
        underlying `QWebEngineView` in the "no state" branch: hiding the
        dock alone already fires `visibilityChanged` into
        `PreviewHost.set_keepalive` (wired in `__init__`), which arms the
        existing #364-lever-1 discard timer — reusing that RAM path instead
        of destroying/recreating the shared widget on every tab switch."""
        state = self.orch.preview_status(project) if project else None
        if state is not None:
            self._preview_host.show_state(project, state)
            return
        if self._preview_host.current_project() not in (None, project):
            self._preview_dock.hide()

    def _on_preview_approve_requested(self, project: str, artifact_id: str) -> None:
        """Preview's Approve button (#365 phase 6). `Orchestrator.design_approve`
        owns the actual status transition + the "notice Lead" step
        (design_actions.py's docstring: deliberately not this widget's job)
        — this just relays the click and pushes the result back into the
        header."""
        ok, msg, artifact = self.orch.design_approve(project, artifact_id)
        if ok:
            self._preview_host.set_artifact_status(artifact.get("status", ""))
        else:
            self._status.showMessage(f"approve failed: {msg}", 6_000)

    def _on_preview_revise_requested(self, project: str, artifact_id: str, feedback: str) -> None:
        ok, msg, artifact = self.orch.design_revise(project, artifact_id, feedback=feedback)
        if ok:
            self._preview_host.set_artifact_status(artifact.get("status", ""))
        else:
            self._status.showMessage(f"revise failed: {msg}", 6_000)

    def _on_preview_navigation_blocked(self, project: str, url: str) -> None:
        self._status.showMessage(f"preview[{project}]: navigation blocked — {url}", 6_000)

    def _on_editor_git_refresh_needed(self, project_name: str) -> None:
        """A save landed, or the disk watcher saw a genuine external edit
        (`EditorHost.gitRefreshNeeded`) — re-check that project's CHANGES
        panel + tree badges. Both services debounce their own refresh, so
        this is cheap even if it fires repeatedly in a short window."""
        tab = self._tab_for_project(project_name)
        if tab is not None and tab.explorer is not None:
            tab.explorer.refresh_changes()

    def _on_editor_ask_agent(
        self,
        project_name: str,
        path: str,
        start_line: int,
        end_line: int,
        selected_text: str,
        request: str,
    ) -> None:
        """Editor "Ask Agent" (#365 phase 3) — a bounded selection + free
        text, routed to Lead through the same `Orchestrator.send` the CLI's
        `takkub send` uses. Never the whole file (05_GIT_DIFF_AND_AGENT_
        CHANGES.md); `selected_text` is already client-bounded (4000 chars,
        static/editor/index.html), bounded again here defensively."""
        rel = _relative_project_path(project_name, path)
        bounded_text = (selected_text or "")[:4000]
        location = f"L{start_line}-{end_line}" if start_line and end_line else "no selection"
        msg = f"[Ask Agent] {project_name}/{rel} ({location})\n{request}"
        if bounded_text.strip():
            msg += f"\n\n```\n{bounded_text}\n```"
        ok, err = self.orch.send(LEAD.name, msg, from_role="editor", project=project_name)
        if not ok:
            _log_event("editor_ask_agent_send_failed", project=project_name, path=path, error=err)

    def _on_explorer_ask_agent(self, project_name: str, path: str) -> None:
        """Explorer context menu "Ask Agent" (#374 GAP-010) — file or
        directory row. Picks any currently-live role in the project (every
        provider: `Orchestrator._live_roles` keys off `pane.session.
        is_alive`, no claude-specific filter — multi-provider directive)
        and routes a structured path + question through the same
        `Orchestrator.send` `_on_editor_ask_agent` uses. Never the file
        contents — path is enough; the agent can open it itself."""
        project_ns = self.orch._resolve_project(project_name)
        live_roles = sorted(self.orch._live_roles(project_ns))
        if not live_roles:
            self._status.showMessage("Ask Agent: no live agent to ask in this project", 5_000)
            return
        role, ok = QInputDialog.getItem(self, "Ask Agent", "Ask which agent:", live_roles, 0, False)
        if not ok or not role:
            return
        question, ok = QInputDialog.getMultiLineText(self, "Ask Agent", f"Question for {role}:")
        question = (question or "").strip()
        if not ok or not question:
            return
        rel = _relative_project_path(project_name, path)
        kind = "directory" if Path(path).is_dir() else "file"
        msg = f"[Ask Agent] {project_name}/{rel} ({kind})\n{question}"
        ok_send, err = self.orch.send(role, msg, from_role="explorer", project=project_name)
        if not ok_send:
            self._status.showMessage(f"Ask Agent failed: {err}", 6_000)
            _log_event(
                "explorer_ask_agent_send_failed",
                project=project_name,
                path=path,
                role=role,
                error=err,
            )

    def _ensure_teammate_pane(self, role_name: str, project: str) -> None:
        if role_name == LEAD.name:
            return
        # Route to the tab that OWNS `project`. The old code fell back to the
        # focused tab when `_tab_for_project` missed — but that registers the
        # pane under the wrong project, so orchestrator.spawn() (checking the
        # right project) can't find it and silently drops the assign (#26 root
        # cause). Only borrow the current tab when it genuinely serves this
        # project (covers unit tests that drive one tab); otherwise bail and
        # let spawn() fail loudly + warn the Lead.
        tab = self._tab_for_project(project)
        if tab is None:
            cur = self._current_tab()
            resolved = self.orch._resolve_project(project)
            if isinstance(cur, ProjectTab) and cur.project_name == resolved:
                tab = cur
            else:
                return
        existing = tab.teammate_panes.get(role_name)
        if existing is not None:
            # Repair a registry desync: a pane lingering in the tab dict but
            # missing from the orchestrator registry (e.g. a stale entry from a
            # wrong-tab close) would make spawn() report the role as missing.
            # Re-register so both views agree instead of early-returning into
            # the silent-drop path.
            if self.orch._project_panes(tab.project_name).get(role_name) is not existing:
                self.orch.register_pane(existing, project=tab.project_name)
            return
        # For shard panes like "qa#1", look up the base role ("qa") so we get
        # the correct color and grid position; but create the Role with the full
        # pane_key as name so register_pane stores it under the right key.
        from .orchestrator import _split_shard as _mw_split_shard

        base_role_mw, shard_idx_mw = _mw_split_shard(role_name)
        role = by_name(base_role_mw) if shard_idx_mw is not None else by_name(role_name)
        if role is None:
            # custom role — use user-picked color if available, else default gray
            color = tab.custom_role_colors.get(role_name, cockpit_theme.ROLE_COLOR_FALLBACK)
            role = Role(
                name=role_name,
                label=role_name.capitalize(),
                color=color,
                column=2,
                row=99,
            )
        else:
            # #590: a qa/critic pane displays as "Reviewer · e2e"/"Reviewer
            # · ui" (reviewer --mode e2e/ui's legacy dispatch targets)
            # instead of a bare "QA"/"Design Critic" label, unless a custom
            # preset's checker is explicitly this role itself — the one
            # case Settings still shows it its own row for. Internal
            # identity (role_name/base_role_mw, ledger/events/MCP policy)
            # is untouched; only this display label changes.
            from . import team_preset as _team_preset_mw

            display_label = _team_preset_mw.pane_display_label(
                base_role_mw, role.label, tab.project_name
            )
            if shard_idx_mw is not None:
                # Shard: keep base role's color/position but give it the pane_key
                # as name so the registry stores it under "qa#1", not "qa".
                sep = " #" if display_label != role.label else "#"
                role = Role(
                    name=role_name,
                    label=f"{display_label}{sep}{shard_idx_mw}",
                    color=role.color,
                    column=role.column,
                    row=role.row,
                )
            elif display_label != role.label:
                role = Role(
                    name=role.name,
                    label=display_label,
                    color=role.color,
                    column=role.column,
                    row=role.row,
                )

        pane = AgentPane(role)
        # close routing: AgentPane.closeRequested (pane header ×) AND the
        # pane-tab × both reach orchestrator.close → paneClosed →
        # _remove_teammate_pane. One teardown path, no race.
        self.orch.register_pane(pane, project=tab.project_name)
        # add_teammate_tab registers the pane, adds its tab, and (via
        # _apply_pane_keepalive) leaves it suspended unless it's the visible
        # pane of the visible project — so a teammate spawned into a background
        # project, or a non-focused pane-tab, doesn't paint or leak RAM.
        tab.add_teammate_tab(role_name, pane, role.label)
        self._status.showMessage(f"added pane · {role_name} ({tab.project_name})", 4_000)

    def _tab_for_project(self, project: str) -> ProjectTab | None:
        """Find the ProjectTab whose `project_name` matches. Returns None
        if no tab is open for that project (e.g. it was closed before
        the signal arrived)."""
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ProjectTab) and w.project_name == project:
                return w
        return None

    def _remove_teammate_pane(self, role_name: str, project: str) -> None:
        # Route the removal to the tab that owns `project`, not whichever
        # tab is active right now. Before this fix the slot popped from
        # `self.teammate_panes` (the *active* tab's dict), which left the
        # closed pane stranded in its real tab as a placeholder when the
        # user had switched tabs during the 2.5 s done-close window. That
        # was the "Backend empty slot" surfaced in the multi-tab regression.
        tab = self._tab_for_project(project)
        if tab is None:
            return

        # Defer the ENTIRE removal (tab removal + WebEngine teardown) to a fresh
        # event-loop tick. This slot runs *synchronously* inside
        # Orchestrator.close()'s `paneClosed.emit()`. Mutating this pane's
        # QWebEngineView — `remove_teammate_tab`'s `removeTab` reparents it, and
        # `destroy_terminal` deletes it — reentrantly, nested in that emission,
        # tripped Qt6Core's __fastfail
        # (0xc0000409) and hard-crashed the cockpit on every pane close (done
        # auto-close, close-all, tab switch). The Qt 6.8 downgrade did NOT fix it
        # because the fault is this reentrancy, not a Qt regression. The earlier
        # partial fix deferred only destroy_terminal but left `removeTab` (which
        # also reparents the live view) inside the emit, so the crash recurred.
        # Running the whole teardown on the next tick lets the emit fully unwind
        # first, so no WebEngine operation ever overlaps another.
        def _teardown() -> None:
            if sip.isdeleted(tab):
                return
            pane = tab.teammate_panes.get(role_name)
            if pane is None or sip.isdeleted(pane):
                return
            # destroy_terminal FIRST: it removeEventFilter()s the view (so the
            # later removeTab/setParent can't re-enter eventFilter on it), stops
            # the heartbeat/flush timers (no stray runJavaScript into a dead
            # page), and deleteLater()s the page+view so Chromium releases the
            # renderer + scrollback heap promptly instead of at next GC.
            try:
                pane._terminal.destroy_terminal()
            except Exception:
                pass
            tab.remove_teammate_tab(role_name)
            self.orch.unregister_pane(role_name, project=project)
            pane.setParent(None)
            pane.deleteLater()

        QTimer.singleShot(0, _teardown)

    # ──────────────────────────────────────────────────────────────
    # first-run guided tour
    # ──────────────────────────────────────────────────────────────
    def _build_tutorial_steps(self) -> list[TutorialStep]:
        """Steps for the guided tour — "how to start", in order."""

        def _lead_pane():
            tab = self._current_tab()
            return getattr(tab, "lead_pane", None) if tab is not None else None

        def _web(name, qt_target):
            """Web chrome: spotlight the page element (an anchor widget laid over
            it); no web chrome (or it fell back): the original Qt widget."""
            host = self._chrome_host

            def target():
                if host is not None and web_chrome.active():
                    return host.anchor(name)
                return qt_target()

            return target

        return [
            TutorialStep(
                _web("newProject", lambda: getattr(self.tabs, "_add_btn", None)),
                "1 · เพิ่มโปรเจค",
                "เริ่มที่นี่ — กด “+ New project” เพื่อเปิดหรือ import โปรเจคที่อยากให้ทีมช่วยทำ "
                "แต่ละโปรเจคมี Lead + teammates แยกกัน",
            ),
            TutorialStep(
                _web("comp", _lead_pane),
                "2 · คุยกับ Lead",
                "พิมพ์บอก Lead ตรงนี้ว่าอยากทำอะไร (เช่น “เพิ่มหน้า login”) แล้วกด Enter — "
                "Lead จะวางแผนแล้ว spawn teammate ที่เหมาะกับงานให้เอง",
            ),
            TutorialStep(
                _web("settings", lambda: getattr(self, "_btn_pipelines", None)),
                "3 · Settings",
                "ตั้งค่าว่าแต่ละ role จะได้ MCP / plugin อะไรบ้าง (เช่น browser automation ให้ QA) "
                "หรือสร้าง role ใหม่ — มีผลกับ pane ที่ spawn ใหม่ทันที",
            ),
            TutorialStep(
                _web("doctor", lambda: getattr(self, "_btn_doctor", None)),
                "4 · Doctor",
                "เช็คว่าเครื่องพร้อม — เวอร์ชัน core, plugins, MCPs, providers ครบไหม "
                "กด Fix ซ่อมอัตโนมัติได้เลย",
            ),
            # Step 5 (🏁 End Session) removed with the button itself (#505
            # scope addition 2026-09-07) — sessions wrap up via `takkub
            # end-session` now.
        ]

    def _start_tutorial(self) -> None:
        """Show the guided-tour overlay (from the ❓ Tour button or first run)."""
        existing = getattr(self, "_tutorial", None)
        if existing is not None:
            try:
                existing.finish(mark=False)
            except RuntimeError:
                pass
        self._tutorial = TutorialOverlay(self, self._build_tutorial_steps())
        self._tutorial.start()

    def apply_chrome_mode(self, web: bool) -> None:
        """Switch every hidden Qt chrome piece on/off (used by the web chrome's
        runtime fallback: web=False restores the original Qt window)."""
        self.tabs.set_web_chrome(web)
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, ProjectTab):
                tab.set_web_chrome(web)
                panes = [tab.pane_tabs.widget(k) for k in range(tab.pane_tabs.count())]
                for pane in panes:
                    hook = getattr(pane, "set_web_chrome", None)
                    if callable(hook):
                        hook(web)
        self._status.setVisible(not web)
        if not web:
            self._chrome_host = None

    def _maybe_autostart_tutorial(self) -> None:
        """Open the tour once per install (first launch), then never again unless
        replayed from the ❓ Tour button."""
        if not has_seen_tutorial():
            self._start_tutorial()

    # ──────────────────────────────────────────────────────────────
    def _boot(self) -> None:
        _boot_phase("mw_boot_start")
        try:
            port = self.cli.listen()
            self._status.showMessage(f"cli port {port} — waiting for quiet boot...")
        except Exception as e:
            _handle_cli_bind_error(str(e))
            return  # QApplication.quit() is pending; don't proceed

        # Remote-control bolt-on (P0 scaffold, off-by-default). Dynamic import
        # so deleting src/agent_takkub/remote/ is just a ModuleNotFoundError
        # no-op and import-linter never sees a static core->remote edge. See
        # remote-control-plan/2026-07-07-remote-control.md §4/§13 (B4/C1/C2/C6).
        self._remote = None
        try:
            import importlib

            _remote_mod = importlib.import_module("agent_takkub.remote")
        except ModuleNotFoundError:  # folder deleted = uninstall no-op (B4)
            _remote_mod = None
        except Exception:  # any other error: never leave a half-open socket
            _remote_mod = None
            _log_event("remote_boot_failed")
        if _remote_mod is not None:
            self._start_remote_off_thread(_remote_mod)
        self._refresh_remote_chip()

        # Reflect orchestrator errors (eg. claude.exe not found) into the
        # status bar instead of swallowing them silently.
        self.orch.paneRequested.connect(self._track_pane_request)

        # Surface label "Lead · <project>" immediately (doesn't need spawn).
        active = active_project()[0]
        if active:
            self.lead_pane._title.setText(f"Lead · {active}")
            # If the active project's folder was deleted on disk, Lead can't
            # spawn there. _spawn_lead_when_quiet would fail gracefully (no
            # freeze, since _pty_backend raises now), but warn up-front so the
            # empty Lead pane isn't a mystery.
            if not project_folder_exists(active):
                self._status.showMessage(
                    f"⚠ active project '{active}' folder is missing on disk — "
                    f"Lead can't start. Restore the folder or pick another project.",
                    0,
                )

        # Project may have been picked before boot — sync the rtk button to
        # match its current installation state.
        self._refresh_rtk_button()

        # Tier 1: defer Lead spawn until the activation storm settles.
        # singleShot(0) fires during window-activation SendMessage processing
        # which triggers 0x8001010d.  Wait _BOOT_LEAD_INITIAL_MS then poll
        # until InSendMessageEx + modal/popup gate stays clear for
        # _BOOT_LEAD_QUIET_N consecutive event-loop turns.
        self._boot_quiet_count = 0
        self._boot_lead_wait_active = True
        self._boot_lead_last_block: tuple[bool, ...] | None = None
        QTimer.singleShot(_BOOT_LEAD_INITIAL_MS, self._spawn_lead_when_quiet)
        QTimer.singleShot(_BOOT_LEAD_INACTIVE_GRACE_MS, self._end_boot_lead_active_wait)
        _boot_phase("mw_boot_lead_scheduled")

        # (The /remote-control auto-bridge was removed 2026-07-10 — it raced
        # claude's /resume picker. The 🌐 Remote chip configures pairing; type
        # /remote-control by hand to bridge a session to claude.ai/code.)

        # Auto-spawn project presets after Lead has had a moment to boot.
        # Stagger 3s apart so we don't hammer the system or race on auto-trust.
        presets = preset_roles_for_active()
        if presets:
            self._status.showMessage(
                f"auto-spawning {len(presets)} preset role(s): {', '.join(presets)}",
                6_000,
            )
            # Pin the project the presets were read from: `spawn(role)` resolves
            # `active` at fire time, and the tab restore below runs first.
            for i, role in enumerate(presets):
                QTimer.singleShot(
                    15_000 + i * 3_000, lambda r=role, p=active: self.orch.spawn(r, project=p)
                )

        # Restore any extra tabs the user had open last session. The very
        # first tab is already in place (the active project), so we skip
        # it and reopen the rest with a small stagger so each Lead's
        # claude bootstrap doesn't collide. They open in the background so
        # the boot tab stays current and `active` stays on the project the
        # user left the cockpit on — only a bare "default" placeholder tab
        # (no active project at all) hands focus to the restored tab.
        saved = get_open_tabs()
        already = set(self._open_projects())
        to_open = [n for n in saved if n not in already]
        if to_open:
            self._status.showMessage(
                f"restoring {len(to_open)} extra tab(s): {', '.join(to_open)}", 6_000
            )
            focus_restored = not active
            for i, name in enumerate(to_open):
                # 4s stagger so Leads don't all try to bind a renderer / read
                # claude binaries in parallel
                QTimer.singleShot(
                    2_500 + i * 4_000,
                    lambda n=name: self._open_project_tab(n, make_current=focus_restored),
                )
        # Persist the current state (covers the case where saved tabs
        # referenced a now-deleted project and got dropped).
        self._persist_open_tabs()

        # Session resume: re-spawn teammate panes that were live at the
        # last shutdown. Wait until every Lead has had a chance to boot
        # (last tab open fires at `2_500 + (N-1) * 4_000`, plus ~10 s
        # for the trust-modal-auto-press and `/remote-control` injection
        # to settle) so teammate spawns don't race with their tab's Lead.
        n_extra = len(to_open)
        restore_delay = 2_500 + n_extra * 4_000 + 12_000
        QTimer.singleShot(restore_delay, self._restore_teammates_from_snapshot)

    def _start_remote_off_thread(self, remote_mod) -> None:
        """#640: bring remote control up without holding the Qt thread.

        `RemoteControl.maybe_start` used to run right here, inline — an
        orphan-process sweep, binding the HTTP server, a loopback HTTP probe,
        spawning cloudflared and sleeping to see it survive. The watchdog
        recorded that as a 1.6s main-thread stall on every remote-enabled
        boot. The blocking half (`prepare`) now runs on a worker; the Qt half
        (`finish_start`: notifier timer, idle timer, aboutToQuit) runs back
        on this thread once it is done.

        The 🌐 chip shows "off" for that short window and repaints when the
        handle lands. If the window closes first, the half-started server and
        tunnel are torn down instead of being adopted by a dead window."""

        def _work():
            try:
                return remote_mod.RemoteControl.prepare(
                    self.orch, on_auto_suspend=self._on_remote_auto_suspended
                )
            except Exception:
                _log_event("remote_boot_failed")
                return None

        def _then(rc) -> None:
            if rc is None:
                return
            # Plain instance-dict read: a missing attribute on a QMainWindow
            # falls through to the C++ wrapper, which raises when the window
            # is already half torn down — exactly the moment this matters.
            if self.__dict__.get("_closing_down", False):
                try:
                    rc._stop_blocking_parts()
                except Exception:
                    pass
                return
            if rc.finish_start():
                self._remote = rc
            else:
                _log_event("remote_boot_failed", stage="finish_start")
            self._refresh_remote_chip()

        self.cli.run_off_thread(_work, _then)

    def _spawn_lead_when_quiet(self) -> None:
        """Quiet-boot debounce (Tier 1): sample gate once per event-loop turn.

        Each QTimer callback is one event-loop turn.  Streak resets when any
        condition fails: InSendMessageEx blocked, modal/popup active, or the
        application is not yet active+visible.  After _BOOT_LEAD_QUIET_N
        consecutive clear turns the gate is considered stable and Lead spawns.
        Tier 2 still performs the final adjacent re-check inside spawn().
        """
        from .spawn_gate import is_in_send_blocked

        modal_pred = getattr(self.orch, "_spawn_gate_pred", None)
        modal_clear = (modal_pred is None) or (not modal_pred())
        app_active = QApplication.applicationState() == Qt.ApplicationState.ApplicationActive
        window_ready = self.isVisible()
        insend_clear = not is_in_send_blocked()
        # See _BOOT_LEAD_INACTIVE_GRACE_MS: an app that never comes to the
        # foreground must not leave the Lead pane empty until someone clicks it.
        active_clear = app_active or not self._boot_lead_wait_active

        all_clear = insend_clear and modal_clear and active_clear and window_ready

        if not all_clear:
            self._boot_quiet_count = 0
            # One line per distinct reason, not one per 50 ms poll — a boot
            # that sat behind another window wrote ~20 lines/s and rotated
            # events.log (2 MiB) in minutes, wiping what other readers need.
            block = (insend_clear, modal_clear, active_clear, window_ready)
            if block != self._boot_lead_last_block:
                self._boot_lead_last_block = block
                _log_event(
                    "boot_lead_gate_blocked",
                    insend_clear=insend_clear,
                    modal_clear=modal_clear,
                    app_active=app_active,
                    window_ready=window_ready,
                )
            QTimer.singleShot(_BOOT_LEAD_POLL_MS, self._spawn_lead_when_quiet)
            return

        self._boot_quiet_count += 1
        if self._boot_quiet_count < _BOOT_LEAD_QUIET_N:
            QTimer.singleShot(_BOOT_LEAD_POLL_MS, self._spawn_lead_when_quiet)
            return

        _log_event("boot_lead_spawn_ready", quiet_turns=self._boot_quiet_count)
        _boot_phase("lead_spawn_ready")
        ok, msg = self.orch.spawn(LEAD.name)
        if not ok:
            self._on_lead_unavailable(active_project()[0] or "default", f"spawn failed: {msg}")

    def _end_boot_lead_active_wait(self) -> None:
        """Grace timer from `_boot`: from here on `_spawn_lead_when_quiet` no
        longer waits for the application to become active."""
        self._boot_lead_wait_active = False

    def _restore_teammates_from_snapshot(self) -> None:
        """Read last-session.json and re-spawn the teammate panes that
        were recorded there. Lead is exempt (already restored via
        open_tabs). Status bar shows a hint so the user sees the
        restore happen."""
        scheduled = self.orch.restore_teammates()
        if scheduled:
            self._status.showMessage(
                f"restored {scheduled} teammate pane(s) from last session", 8_000
            )

    def _track_pane_request(self, role_name: str, project: str) -> None:
        # only called when a new pane is being created
        self._status.showMessage(f"opening pane · {role_name} ({project})", 3_000)

    def _notify_agent_done(self, project: str, role_name: str, note: str) -> None:
        """Show a desktop toast when an agent reports done."""
        title = f"{role_name} done"
        body = note.strip() if note else "task complete"
        self._status.showMessage(f"✓ {title}: {body[:80]}", 6_000)
        outcome = getattr(self.orch, "_wait_done_events", {}).get((project, role_name), {})
        toast = desktop_toast.done_toast(
            project,
            role_name,
            note,
            failed=bool(outcome.get("failed")),
            cancelled=bool(outcome.get("cancelled")),
            runtime=MainWindow._pane_runtime(self, project, role_name),
        )
        MainWindow._show_toast(self, toast, project, role_name, 5_000)

    def _pane_for(self, project: str, role: str):
        tab = self._tab_for_project(project)
        if tab is None:
            return None
        return tab.lead_pane if role == LEAD.name else tab.teammate_panes.get(role)

    def _pane_runtime(self, project: str, role: str) -> str:
        """The pane's "provider · model" for a toast, "" when unknown."""
        try:
            model = MainWindow._pane_for(self, project, role).model
            display = model.provider_model_display((model.last_usage or {}).get("model"))
            return display.short_text.removesuffix(" ⚠") if display else ""
        except (AttributeError, TypeError):
            return ""

    def _show_toast(
        self, toast: desktop_toast.Toast, project: str, role: str, timeout_ms: int
    ) -> None:
        if not (self._tray and QSystemTrayIcon.isSystemTrayAvailable()):
            return
        # ponytail: Qt does not say which toast was clicked, so an older one
        # opens the newest target; per-toast targets need native WinRT toasts.
        self._toast_target = (project, role)
        icon = QSystemTrayIcon.MessageIcon
        self._tray.showMessage(
            toast.title,
            toast.body,
            icon.Warning if toast.warning else icon.Information,
            timeout_ms,
        )

    def _on_toast_clicked(self) -> None:
        """Bring the window forward on the project and pane the toast was about."""
        state = self.windowState() & ~Qt.WindowState.WindowMinimized
        self.setWindowState(state | Qt.WindowState.WindowActive)
        self.show()
        self.raise_()
        self.activateWindow()
        if self._toast_target is None:
            return
        project, role = self._toast_target
        tab = self._tab_for_project(project)
        if tab is None:
            return
        self.tabs.setCurrentIndex(self.tabs.indexOf(tab))
        pane = MainWindow._pane_for(self, project, role)
        if pane is not None:
            tab.pane_tabs.setCurrentWidget(pane)

    def _on_cross_tab_done(self, project_ns: str, role: str, note: str) -> None:
        """Flash the status bar when a background-tab teammate reports done.

        The user is currently viewing a different project tab — they'd otherwise
        see nothing. 8 s timeout gives them time to notice before it clears."""
        body = note.strip()[:80] if note.strip() else "task complete"
        self._status.showMessage(f"✓ [{role} done] in {project_ns}: {body}", 8_000)

    def _on_lead_notified(self, project_ns: str) -> None:
        """A notice was queued for `project_ns`'s Lead. Put an unread red dot on
        that project's Lead pane-tab unless the user is already looking at it —
        the panes-as-tabs layout shows one pane at a time, so a Lead handoff
        could otherwise scroll by unseen behind a teammate tab."""
        tab = self._tab_for_project(project_ns)
        if tab is not None:
            tab.mark_lead_unread()

    def _on_lead_unavailable(self, project_ns: str, reason: str) -> None:
        """Surface a dead Lead immediately even when no other Lead can read it."""
        body = f"Lead for {project_ns} is unavailable; {reason}"
        self._status.showMessage(f"⚠ {body}", 15_000)
        toast = desktop_toast.lead_unavailable_toast(
            project_ns, reason, runtime=MainWindow._pane_runtime(self, project_ns, LEAD.name)
        )
        MainWindow._show_toast(self, toast, project_ns, LEAD.name, 8_000)

    def _on_session_cap_notice(
        self,
        project_ns: str,
        role: str,
        prompt: int,
        threshold: int,
        is_lead: bool,
    ) -> None:
        """Passive status-bar notice for a cap crossing — never writes into
        any pane's PTY (the CLI's own auto-compact handles context pressure).
        The sole cap-crossing notice mechanism; the pane header/tab badges
        cover ongoing visibility, so no tray toast here.
        """
        who = "Lead" if is_lead else role
        body = f"{who} context is {prompt:,} tokens (cap {threshold:,}) — /compact when convenient."
        self._status.showMessage(f"⚠ [{project_ns}] {body}", 15_000)

    def _on_task_budget_notice(
        self, project_ns: str, role: str, reason: str, elapsed_s: int
    ) -> None:
        """Tell the owner when the cockpit has stopped a task at its cap."""
        elapsed = f"{elapsed_s // 60}m"
        body = (
            f"[{project_ns}] หยุด task ของ {role} ถึงเพดาน {reason} "
            f"(เวลา {elapsed}) — ต้องตรวจและอนุมัติการทำต่อ"
        )
        self._status.showMessage(f"⏸️ {body}", 30_000)
        toast = desktop_toast.budget_toast(
            project_ns,
            role,
            reason,
            elapsed_s,
            runtime=MainWindow._pane_runtime(self, project_ns, role),
        )
        MainWindow._show_toast(self, toast, project_ns, role, 10_000)

    def _confirm_task_discipline(self, request: dict) -> None:
        """Show a human-owned confirmation dialog for risky assignment/resume."""
        try:
            kind = request["kind"]
            title = "Confirm task understanding" if kind == "spec" else "Resume capped task?"
            heading = (
                "Review the business rules and numeric values before assigning:"
                if kind == "spec"
                else "This task reached its hard budget. Review the task before resuming:"
            )
            parent = self if isinstance(self, QWidget) else None
            dialog = QDialog(parent)
            dialog.setWindowTitle(title)
            layout = QVBoxLayout(dialog)
            intro = QLabel(
                f"{heading}\nProject: {request['project']} · Role: {request['role']}", dialog
            )
            intro.setWordWrap(True)
            layout.addWidget(intro)
            task_text = QPlainTextEdit(dialog)
            task_text.setObjectName("taskConfirmationText")
            task_text.setPlainText(request["task"])
            task_text.setReadOnly(True)
            layout.addWidget(task_text, 1)
            digest = QLabel(f"Confirmation digest: {request['digest']}", dialog)
            layout.addWidget(digest)
            buttons = QDialogButtonBox(dialog)
            buttons.addButton("ผู้ใช้ยืนยัน · ดำเนินการ", QDialogButtonBox.ButtonRole.AcceptRole)
            cancel = buttons.addButton("ยกเลิก", QDialogButtonBox.ButtonRole.RejectRole)
            cancel.setDefault(True)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            screen = parent.screen() if parent is not None else QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                width_cap = max(1, available.width() - 32)
                height_cap = max(1, available.height() - 32)
                dialog.setMaximumSize(width_cap, height_cap)
                dialog.resize(min(760, width_cap), min(620, height_cap))
            request["confirmed"] = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            request["done"].set()

    def _on_idle_reminder_notice(
        self,
        project_ns: str,
        role: str,
        notice_round: int,
        escalated: bool,
    ) -> None:
        """Show an idle badge/status without submitting a provider turn."""
        if escalated:
            body = (
                f"{role} is still idle waiting for takkub done "
                f"(round {notice_round}); one final PTY reminder was submitted."
            )
        else:
            body = (
                f"{role} is idle waiting for takkub done "
                f"(round {notice_round}); no model turn was triggered."
            )
        self._status.showMessage(f"⚠ [{project_ns}] {body}", 15_000)
        toast = desktop_toast.idle_toast(
            project_ns,
            role,
            notice_round,
            escalated,
            runtime=MainWindow._pane_runtime(self, project_ns, role),
        )
        MainWindow._show_toast(self, toast, project_ns, role, 10_000)

    def _wire_lead_composer(self, pane, project: str) -> None:
        host = getattr(self, "_lead_questions", None)
        if host is not None:
            host.wire(pane, project)

    # ──────────────────────────────────────────────────────────────
    # toolbar buttons
    # ──────────────────────────────────────────────────────────────
    def _on_toggle_logs(self, checked: bool | None = None) -> None:
        # `checked` comes from a checkable button; when invoked from the Ctrl+L
        # shortcut (no button anymore) flip the dock's current visibility.
        if checked is None:
            checked = not self._logs_dock.isVisible()
        self._logs_dock.setVisible(checked)

    @staticmethod
    def _configure_tasks_dock_chrome(dock: QDockWidget) -> None:
        """Chrome setup for the Task List dock — factored out so a test can
        exercise it against a bare `QDockWidget()` without booting the full
        `MainWindow` (which needs a live orchestrator/CLI server).

        - No features at all (`NoDockWidgetFeatures`): `DockWidgetMovable`
          alone still let the user drag the dock out into a floating
          top-level window with OS min/max/close chrome (A8-regression item
          2 — `setFloating(False)` + the topLevelChanged safety-net weren't
          enough since the drag-to-float gesture doesn't go through either
          of those). The dock only ever lives in one place (its allowed
          areas are RightDockWidgetArea only, and it's the sole widget
          there), so movability between areas buys nothing; the user
          collapses it to a rail via the in-dock «  Collapse button instead
          (Ctrl+Shift+T still toggles hide/show, which doesn't need any
          dock feature — it's driven by `setVisible()`).
        - Blank titlebar widget: `QDockWidget("Task List", ...)`'s native
          titlebar duplicated `TaskDockWidget`'s own inner "Task List"
          header — a fixed-height-0 widget removes the native one entirely
          so only the inner header renders (A8-polish item 3).
        - `setFloating(False)`: paired with the topLevelChanged safety-net
          connected at the call site — belt-and-suspenders against the dock
          ever rendering as a top-level window with OS min/max/close chrome.
        """
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        blank_titlebar = QWidget()
        blank_titlebar.setFixedHeight(0)
        dock.setTitleBarWidget(blank_titlebar)
        dock.setFloating(False)

    def _on_toggle_tasks(self, checked: bool | None = None) -> None:
        # #684: the 📋 Tasks button now opens the Backlog popup (center-screen)
        # — the owner's planning surface for noticed-but-not-done work, with a
        # pick-order mode that fires assigns in the chosen order. The old
        # right-hand Task-tree dock stays available via Ctrl+Shift+T (it shows
        # RUNNING work from the ledger, a different view).
        self._open_backlog_dialog()

    def _open_backlog_dialog(self) -> None:
        from .backlog_dialog import BacklogDialog

        project = self._active_project_name()
        if not project:
            return
        dlg = BacklogDialog(self.orch, project, parent=self)
        dlg.exec()
        dlg.deleteLater()

    def _toggle_tasks_dock(self, checked: bool | None = None) -> None:
        if checked is None:
            checked = not self._tasks_dock.isVisible()
        self._tasks_dock.setVisible(checked)
        if checked:
            # Rebuild from disk on open — cheap (small JSON reads) and covers
            # any ledger write that landed while the dock was hidden (no
            # live-signal connection needed for that gap).
            self._tasks_dock_widget.refresh_all()

    def _on_tasks_dock_collapse_toggled(self, collapsed: bool) -> None:
        """Slide the Task List dock between its full width and the narrow
        avatar rail — mirrors project_nav's sidebar width tween, just applied
        to the QDockWidget instead of a plain child widget (TaskDockWidget
        only owns its own internal layout, not the dock's outer size)."""
        target = _TASKS_DOCK_COLLAPSED_W if collapsed else _TASKS_DOCK_EXPANDED_W
        start = self._tasks_dock.width()
        group = QParallelAnimationGroup(self)
        for prop in (b"minimumWidth", b"maximumWidth"):
            anim = QPropertyAnimation(self._tasks_dock, prop, self)
            anim.setDuration(190)
            anim.setStartValue(start)
            anim.setEndValue(target)
            anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
            group.addAnimation(anim)
        if not collapsed:
            # Expanding: release the temporary maximumWidth lock so the user
            # can still drag the dock wider afterwards (collapsed keeps
            # min == max == the rail width, deliberately non-resizable).
            group.finished.connect(lambda: self._tasks_dock.setMaximumWidth(16_777_215))
        self._tasks_dock_anim = group  # keep alive so PyQt doesn't GC it mid-run
        group.start()

    def _show_help(self) -> None:
        from PyQt6.QtWidgets import QMessageBox

        text = (
            "<b>takkub CLI</b> (run from Lead pane or any agent pane):<br><br>"
            "<code>takkub list</code> — show pane status<br>"
            "<code>takkub spawn --role &lt;name&gt; [--cwd &lt;path&gt;]</code> — open a pane<br>"
            '<code>takkub assign --role &lt;name&gt; [--cwd &lt;path&gt;] "task"</code> — spawn + send task<br>'
            '<code>takkub send --to &lt;role&gt; "msg"</code> — peer message (Lead is CC\'d)<br>'
            "<code>takkub close --role &lt;name&gt;</code> — close a pane<br>"
            "<code>takkub close-all</code> — close every teammate (keeps Lead)<br>"
            "<code>takkub done [note]</code> — (agents) signal completion<br><br>"
            "<b>Shortcuts</b><br>"
            "F1 — this dialog<br>"
            "Ctrl + Shift + L — show/hide events log panel<br>"
            "Ctrl + Shift + T — show/hide task tree panel<br>"
            "Ctrl + + / - / 0 — terminal font size (click pane first)<br>"
            "Wheel — scroll claude's history (click pane first)<br><br>"
            "<b>Default cwd</b> when <code>--cwd</code> omitted: active project's<br>"
            "role-matched path (frontend→web, backend→api, ...)."
        )
        QMessageBox.information(self, "วิธีใช้ agent-takkub", text)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F1:
            self._show_help()
            return
        super().keyPressEvent(event)

    def _install_shortcuts(self) -> None:
        from PyQt6.QtGui import QKeySequence, QShortcut

        QShortcut(QKeySequence(Qt.Key.Key_F1), self).activated.connect(self._show_help)
        # Ctrl+Shift+L toggles the events-log dock (replaces the removed 📋 Logs
        # button). NOT plain Ctrl+L — that's the terminal clear-screen inside a
        # focused claude/shell pane, and a window-level shortcut would shadow it.
        QShortcut(QKeySequence("Ctrl+Shift+L"), self).activated.connect(
            lambda: self._on_toggle_logs(None)
        )
        # Ctrl+Shift+T toggles the right-hand Task Tree dock (A8 — running
        # work); the 📋 Tasks button opens the Backlog popup (#684 — planned
        # work). Two different views, deliberately on different triggers.
        QShortcut(QKeySequence("Ctrl+Shift+T"), self).activated.connect(
            lambda: (
                self._chrome_host.run_command("tasksToggle", {})
                if self._chrome_host is not None
                else self._toggle_tasks_dock(None)
            )
        )
        if self._chrome_host is not None:
            # Window-level shortcuts that work while a terminal has focus —
            # Ctrl+Shift only, so they never steal a terminal key.
            for n in range(1, 10):
                QShortcut(QKeySequence(f"Ctrl+Shift+{n}"), self).activated.connect(
                    lambda n=n: self._chrome_host.run_command("nthPane", {"n": n - 1})
                )
            QShortcut(QKeySequence("Ctrl+Shift+A"), self).activated.connect(
                lambda: self._chrome_host.run_command("jumpWaiting", {})
            )
        # Ctrl+Shift+B opens the Backlog popup from the keyboard too.
        QShortcut(QKeySequence("Ctrl+Shift+B"), self).activated.connect(self._open_backlog_dialog)

    # ──────────────────────────────────────────────────────────────
    # project switcher
    # ──────────────────────────────────────────────────────────────
    def _refresh_project_list(self) -> None:
        self._project_combo.blockSignals(True)
        try:
            self._project_combo.clear()
            names = list_project_names()
            self._project_combo.addItems(names)
            cur = active_project()[0]
            if cur:
                idx = self._project_combo.findText(cur)
                if idx >= 0:
                    self._project_combo.setCurrentIndex(idx)
        finally:
            self._project_combo.blockSignals(False)

    def _on_project_changed(self, name: str) -> None:
        # Kept for backwards compat with the (now-hidden) `_project_combo`.
        # The tab strip is the real switcher; nothing routes here anymore
        # unless a future caller programmatically pokes the combo.
        if not name:
            return
        if not set_active_project(name):
            return
        self._refresh_rtk_button()

    # ──────────────────────────────────────────────────────────────
    # multi-tab orchestration
    # ──────────────────────────────────────────────────────────────
    def _open_projects(self) -> list[str]:
        """Project names of every project currently open in the sidebar."""
        return [
            self.tabs.widget(i).project_name
            for i in range(self.tabs.count())
            if isinstance(self.tabs.widget(i), ProjectTab)
        ]

    def _persist_open_tabs(self) -> None:
        """Snapshot the current tab order into projects.json so the next
        cockpit launch restores the same set of tabs in the same order.
        Best-effort; never raises so a config write blip can't take down
        the orchestrator."""
        try:
            set_open_tabs(self._open_projects())
        except Exception as e:
            self._status.showMessage(f"⚠ failed to persist open tabs: {e}", 8_000)

    def _on_new_tab_clicked(self) -> None:
        """New-project entry point — a single dialog, 4 buttons:

          1. **เปิดโปรเจคที่ตั้งไว้** — open a project already configured in
             projects.json (excludes already-open ones).
          2. **โปรเจคใหม่** — `_new_project_from_template()`: pick web / api /
             db / theme … from the template picker (replaced the AI-rules flow).
          3. **Import โฟลเดอร์** — `_import_existing_project()`.
          4. **Clone จาก repo** — `_clone_project_from_url()` (2026-10-16):
             paste a git URL → clone → same map-paths/open as Import.

        Collapses what used to be two sequential "new vs existing" dialogs
        (this one, then a second one asking "New with AI rules vs Import")
        into one — same end behaviors, one fewer dialog hop.
        """
        from PyQt6.QtWidgets import QMessageBox

        open_names = set(self._open_projects())
        available = [n for n in list_project_names() if n not in open_names]

        # 2026-09-08 design review: a plain QMessageBox(self) never picks up
        # the app's theme, the confirmed root cause of the "blinding white
        # dialog in dark mode" finding for this exact dialog ("New Project").
        box = cockpit_theme.themed_message_box(self)
        box.setWindowTitle("โปรเจคใหม่")
        box.setText("เปิดโปรเจคที่ตั้งไว้ หรือเพิ่มโปรเจคใหม่?")
        box.setInformativeText(
            "เลือกจากที่เคยตั้งไว้ในระบบ — หรือเพิ่มโปรเจคใหม่ "
            "(สร้างใหม่จาก template / import โฟลเดอร์ที่มีอยู่ / clone จาก repo URL)"
        )
        btn_existing = box.addButton("📂 เปิดโปรเจคที่ตั้งไว้", QMessageBox.ButtonRole.AcceptRole)
        btn_new = box.addButton("✨ โปรเจคใหม่ (เลือก template)", QMessageBox.ButtonRole.AcceptRole)
        btn_import = box.addButton("📁 Import โฟลเดอร์", QMessageBox.ButtonRole.AcceptRole)
        btn_clone = box.addButton("🔗 Clone จาก repo", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("ยกเลิก", QMessageBox.ButtonRole.RejectRole)
        # No existing-but-unopened project → steer straight to "add new".
        if not available:
            btn_existing.setEnabled(False)
            btn_existing.setToolTip("ทุกโปรเจคที่มีถูกเปิดหมดแล้ว")
        # QA live e2e (2026-09-08, round 3): with 4 buttons this long,
        # QMessageBox sizes its width off the label/icon area alone and then
        # squeezes the button row to fit — the buttons' own text got clipped
        # even though each button's sizeHint was wide enough. A zero-height
        # spacer stretched across the layout's full column span is the
        # standard Qt workaround: it forces the dialog itself wide enough
        # for the button row to lay out unclipped, in both themes.
        spacer = QSpacerItem(720, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        grid = box.layout()
        grid.addItem(spacer, grid.rowCount(), 0, 1, grid.columnCount())
        box.exec()
        clicked = box.clickedButton()

        if clicked is btn_new:
            self._new_project_from_template()
            return
        if clicked is btn_import:
            self._import_existing_project()
            return
        if clicked is btn_clone:
            self._clone_project_from_url()
            return
        if clicked is not btn_existing:
            return  # cancelled / closed

        name, ok = QInputDialog.getItem(
            self,
            "เลือกโปรเจค",
            "เปิดโปรเจคไหนในแท็บใหม่:",
            available,
            0,
            False,
        )
        if not ok or not name:
            return
        self._open_project_tab(name)

    def _ensure_project_skill_links(self, project_name: str) -> None:
        """Re-link every central custom skill of `project_name` into its
        project `.claude/skills/` (junction on Windows, symlink on POSIX).

        Best-effort: any link failure is logged to the status bar, never
        raised — a missing junction only means that one skill won't be
        discovered from cwd, not a broken tab. Targets the same project path
        the New-Skill form writes into (`_allowed_project_roots(...)[0]`)."""
        try:
            from . import skill_scan
            from .lead_context import _allowed_project_roots

            roots = _allowed_project_roots(project_name)
            if not roots:
                return
            # First migrate any legacy cockpit-created skills (real dirs that
            # dirty the repo) into the central store; then repair the links so
            # every central skill (migrated or created-in-a-prior-session) is
            # discoverable from cwd. Migration is safe by construction — only
            # git-untracked real dirs move (see skill_scan docstring).
            migrations = skill_scan.migrate_legacy_project_skills(roots[0], project_name)
            moved = [m for m in migrations if m.action == "migrated"]
            errored = [m for m in migrations if m.action == "error"]
            if moved:
                self._status.showMessage(
                    f"↪ migrated {len(moved)} legacy skill(s) to central store: "
                    f"{', '.join(m.name for m in moved)}",
                    8_000,
                )
            if errored:
                self._status.showMessage(
                    f"⚠ skill migrate: {len(errored)} issue(s) — "
                    f"{errored[0].name}: {errored[0].detail}",
                    8_000,
                )
            errors = [  # #816: every project path, not just the first
                e
                for root in roots
                for e in skill_scan.ensure_project_skill_links(root, project_name)
            ]
            if errors:
                self._status.showMessage(
                    f"⚠ skill link repair: {len(errors)} issue(s) — {errors[0]}",
                    8_000,
                )
        except Exception as e:  # never let link repair break tab open
            self._status.showMessage(f"⚠ skill link repair failed: {e}", 6_000)

    def _open_project_tab(self, project_name: str, make_current: bool = True) -> None:
        """Create a ProjectTab for `project_name`, register a fresh Lead
        pane in the orchestrator's per-project namespace, spawn the
        claude session, and auto-bridge to /remote-control. Becomes the
        focused + `active` tab on return, unless `make_current=False` (the
        boot tab-restore path): then it opens in the background, suspended
        like any other hidden project, and neither focus nor `active` move.

        Uses the deferred-attach pattern (addTab BEFORE creating the
        Lead AgentPane) so QWebEngineView never gets re-parented after
        first paint — re-parenting a WebEngine-containing widget
        crashes Chromium's renderer on Windows.
        """
        # Guard: a project whose folder was deleted on disk would make Lead
        # spawn into a missing cwd. _pty_backend now raises instead of hanging,
        # but skip building a dead tab entirely and tell the user it's gone
        # (covers both boot tab-restore and the manual `+` picker).
        if not project_folder_exists(project_name):
            self._status.showMessage(
                f"⚠ project '{project_name}' folder is missing on disk — tab skipped. "
                f"Restore the folder or remove the project from the list.",
                15_000,
            )
            return
        previous_active = active_project()[0]
        if make_current:
            # Set as active so the project combo / rtk button follow the tab
            # the user just opened (spawn itself gets `project=` explicitly).
            set_active_project(project_name)
            self._refresh_project_list()
        # Repair the central-skills junctions/symlinks for this project so a
        # skill created in an earlier session (or a link broken between
        # sessions) is discoverable from cwd before Lead/teammates spawn.
        self._ensure_project_skill_links(project_name)

        tab = ProjectTab(project_name, lead_pane=None)
        from .pm_project import is_pm_project

        # The PM tab is pinned above every project in the sidebar (owner ask).
        idx = (
            self.tabs.insertTab(0, tab, project_name)
            if is_pm_project(project_name)
            else self.tabs.addTab(tab, project_name)
        )
        self._wire_project_tab(tab)
        if make_current:
            self.tabs.setCurrentIndex(idx)
        else:
            tab.set_keepalive(False)
        lead = AgentPane(LEAD, parent=tab)
        self.orch.register_pane(lead, project=project_name)
        self._wire_lead_composer(lead, project_name)
        tab.attach_lead(lead)

        ok, msg = self.orch.spawn(LEAD.name, project=project_name)
        if not ok:
            self._on_lead_unavailable(project_name, f"spawn failed: {msg}")
            self.orch.unregister_pane(LEAD.name, project=project_name, force=True)
            try:
                lead._terminal.destroy_terminal()
            except Exception:
                pass
            # Same teardown order as _close_project_tab: the shared usage
            # corner was mounted here by _on_tab_switched, and this tab's
            # explorer index was registered by _wire_project_tab — both must
            # let go before the tab is removed/deleted.
            self._release_usage_corner(tab)
            self.orch.unregister_workspace_diag_sources(project_name)
            failed_index = next(
                (i for i in range(self.tabs.count()) if self.tabs.widget(i) is tab), -1
            )
            if failed_index >= 0:
                self.tabs.removeTab(failed_index)
            tab.deleteLater()
            if active_project()[0] == project_name:
                if previous_active and self._tab_for_project(previous_active) is not None:
                    set_active_project(previous_active)
                else:
                    clear_active_project()
            self._refresh_project_list()
            self._status.showMessage(f"⚠ Lead spawn failed for {project_name}: {msg}", 15_000)
            return
        lead._title.setText(f"Lead · {project_name}")
        # (The /remote-control auto-bridge was removed 2026-07-10 — type
        # /remote-control by hand to bridge a session to claude.ai/code.)
        self._refresh_rtk_button()
        if self._limit_store is not None:
            from . import user_profile as _up_ot

            self._limit_store.register(_up_ot.config_dir_for(project_name))
        self._persist_open_tabs()
        self._status.showMessage(f"opened tab · {project_name}", 4_000)

    def _on_tab_close_requested(self, index: int) -> None:
        """Close the tab at `index`. Confirms first, then delegates the
        actual teardown to `_close_project_tab`."""
        tab = self.tabs.widget(index)
        if not isinstance(tab, ProjectTab):
            return
        self._close_project_tab(tab.project_name, confirm=True)

    def _close_project_tab(self, project: str, confirm: bool = False) -> tuple[bool, str]:
        """Tear down every pane for `project` (Lead + teammates) and remove
        its tab. Shared by the desktop close-tab path (`confirm=True` shows
        the Qt dialog) and the remote `close_project` API (`confirm=False` —
        the phone confirms on its own side before calling in). If the last
        tab closes, the cockpit shows the empty state — the user can `+` a
        new one.

        Returns `(ok, message)`.
        """
        index = -1
        tab: ProjectTab | None = None
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ProjectTab) and w.project_name == project:
                index, tab = i, w
                break
        if tab is None:
            return False, f"no open tab for project '{project}'"

        if confirm:
            from . import dialog_web

            dialog_web.confirm_verb("ปิดแท็บ")
            answer = QMessageBox.question(
                self,
                "ปิดแท็บโปรเจค",
                f"ปิดแท็บ {tab.project_name}? Lead และ pane ของทีมทั้งหมดในโปรเจคนี้จะถูกปิด",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Ok:
                return False, "cancelled"

        # Empty the lookup before close() emits paneClosed: its deferred
        # callbacks must become no-ops if this ProjectTab is deleted first.
        teammate_panes = list(tab.teammate_panes.values())
        tab.teammate_panes.clear()
        self.orch.close_all_teammates(project=tab.project_name)
        # That clear() also silences the deferred `_teardown` that is the only
        # place a teammate ever leaves the orchestrator registry — so pop the
        # dead panes here. Otherwise reopening this project and assigning the
        # same role finds the stale entry, never asks for a new pane, and
        # fails on the deleted terminal until the cockpit restarts.
        for role_name in list(self.orch._project_panes(tab.project_name)):
            if role_name != LEAD.name:
                self.orch.unregister_pane(role_name, project=tab.project_name)
        self.orch.close(LEAD.name, project=tab.project_name, force=True, reason="tab_close")
        self.orch.unregister_pane(LEAD.name, project=tab.project_name, force=True)
        if self._limit_store is not None:
            from . import user_profile as _up_tc

            self._limit_store.unregister(_up_tc.config_dir_for(tab.project_name))
        # removeTab below re-mounts the usage corner on the new active tab via
        # _on_tab_switched (host is None now, so it skips the stale-clear and
        # just mounts).
        self._release_usage_corner(tab)
        self.tabs.removeTab(index)
        # Invariant, independent of whether the nav's currentChanged fired
        # (it silently didn't on prod 2026-09-21 — see ProjectNav.removeTab):
        # `active` must never name a project whose tab is gone, because
        # "Restart Lead" and the provider switch both act on `active`, not on
        # the tab the user is looking at.
        if active_project()[0] == project:
            current = self.tabs.currentWidget()
            if isinstance(current, ProjectTab):
                set_active_project(current.project_name)
            else:
                clear_active_project()
        # #365 phase 10: drop this project's registered diagnostic sources
        # (tab.explorer is about to be torn down with the tab) so a later
        # `takkub doctor --workspace` doesn't read from a deleted QObject.
        self.orch.unregister_workspace_diag_sources(tab.project_name)
        # #369 BUG-003: an open Preview must not outlive its tab.
        # PreviewController.close() clears state + nav_block_counts and
        # emits `closed`, which previewClosed -> PreviewHost.close_project
        # already tears the shared view down for (only a no-op if this
        # project's Preview wasn't the one on screen).
        self.orch.preview_command("close", project=tab.project_name)
        # ProjectTab still holds references to AgentPane/TerminalWidget;
        # explicitly destroy them so Chromium releases the renderer.
        try:
            for pane in [tab.lead_pane, *teammate_panes]:
                pane._terminal.destroy_terminal()
        except Exception:
            pass
        tab.deleteLater()
        self._persist_open_tabs()
        # #984: the project's work is over with its tab — local compose stacks
        # it owns go down (volumes kept; skipped when another open tab shares
        # the stack). Fully automatic, no user setting.
        _auto_down = getattr(self.orch, "compose_auto_down", None)
        if callable(_auto_down):
            try:
                _auto_down(tab.project_name, "tab-close")
            except Exception:
                _log_event("compose_auto_down_error", project=tab.project_name, trigger="tab-close")
        self._status.showMessage(f"closed tab · {tab.project_name}", 4_000)
        return True, f"closed tab · {tab.project_name}"

    def _release_usage_corner(self, tab: ProjectTab) -> None:
        """Detach the shared usage corner (token meter + performance chip)
        from `tab` if it is the current host. Must run before a host tab is
        removed/deleteLater'd: Qt would destroy the C++ widget along with
        the tab while Python keeps `_usage_corner` (and `_limit_label`)
        pointing at the dead wrapper — every later usage poll / performance
        tick throws "has been deleted", the meter vanishes until restart, and
        `_on_tab_switched` raises on the dead host before it reaches
        `set_active_project`, so `active` desyncs from the visible tab."""
        if self._limit_label_host is not tab:
            return
        if not sip.isdeleted(tab):
            tab.pane_tabs.setCornerWidget(None, Qt.Corner.TopRightCorner)
            self._usage_corner.setParent(None)
        self._limit_label_host = None

    def _on_tab_switched(self, index: int) -> None:
        """User picked a different project in the sidebar. Sync `active` in
        projects.json so the orchestrator's project-default resolution and the
        rtk button match the visible project."""
        if index < 0:
            # No tabs left (e.g. the last one just closed) — `active` must
            # not keep pointing at a project with no open tab (#102), and the
            # usage corner must not stay parked in a tab that is going away.
            if self._limit_label_host is not None:
                self._release_usage_corner(self._limit_label_host)
            clear_active_project()
            self._tasks_dock_widget.set_project(None)
            self._sync_preview_to_active_tab(None)
            return
        tab = self.tabs.widget(index)
        if not isinstance(tab, ProjectTab):
            return
        self._sync_preview_to_active_tab(tab.project_name)
        # Only the visible project keeps painting; every hidden project suspends
        # its panes' paint keep-alive so their Chromium renderers can release
        # compositor memory (fix for backgrounded renderers ballooning to GBs).
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ProjectTab):
                w.set_keepalive(i == index)
        # Reparent the usage corner (meter + performance chip): clear the old
        # corner first so the previous tab doesn't keep a stale reference,
        # then mount on the new active tab.
        if self._limit_label_host is not None and self._limit_label_host is not tab:
            self._limit_label_host.pane_tabs.setCornerWidget(None, Qt.Corner.TopRightCorner)
        self._limit_label_host = tab
        tab.mount_usage_widget(self._usage_corner)
        self._tasks_dock_widget.set_project(tab.project_name)
        try:  # #1069: first assign after a start finds the recall index warm
            from .core.brain.facade import warm_context_index_async

            warm_context_index_async(tab.project_name)
        except Exception:
            pass
        if set_active_project(tab.project_name):
            self._refresh_rtk_button()
            from . import user_profile as _up_sw

            if self._limit_store is not None:
                cd = _up_sw.config_dir_for(tab.project_name)
                self._refresh_limit_label(self._limit_store.get(cd))
            self._status.showMessage(f"active project → {tab.project_name}", 3_000)

    def _restart_lead_for_active_project(self) -> None:
        """Close every pane and respawn Lead at the new project's lead_cwd().

        Used when the user switches the active project from the dropdown or
        adds a new one — the cockpit's Lead pane is anchored at the project's
        lead_cwd at spawn time, so it has to be killed and re-spawned for the
        new working directory to take effect. Teammate panes go too since
        they were scoped to the old project's paths.
        """
        # 1. Close teammates first (they depend on Lead's project for cwd).
        self.orch.close_all_teammates()
        # 2. Close Lead — force=True because this is an intentional kill-then-respawn.
        self.orch.close(LEAD.name, force=True, reason="restart_lead")
        # 3. Respawn Lead after a short delay so the PTY can fully release.
        #    Spawning immediately races the still-terminating session and the
        #    orchestrator would short-circuit with "already running".
        QTimer.singleShot(1_500, self._respawn_lead_post_restart)

    def _restart_only_lead_for_active_project(self) -> None:
        """#987: a Lead provider/account switch restarts the Lead pane ONLY.

        It used to reuse `_restart_lead_for_active_project` (built for a
        project change), which closes every teammate first — a busy frontend
        and a worktree backend vanished mid-task with no done/FAILED and their
        ledger rows gone. Teammates keep their own provider and report to
        whichever Lead session is live when they finish."""
        self.orch.close(LEAD.name, force=True, reason="lead_provider_switch")
        QTimer.singleShot(1_500, self._respawn_lead_post_restart)

    def _respawn_lead_post_restart(self) -> None:
        ok, msg = self.orch.spawn(LEAD.name)
        if not ok:
            self._on_lead_unavailable(active_project()[0] or "default", f"respawn failed: {msg}")
            return
        active = active_project()[0]
        if active:
            self.lead_pane._title.setText(f"Lead · {active}")
        # (The /remote-control auto-bridge was removed 2026-07-10 — type
        # /remote-control by hand to bridge a session to claude.ai/code.)

    def _on_tab_context_menu(self, index: int, global_pos) -> None:
        """Right-click a sidebar project → project-level actions."""
        from PyQt6.QtWidgets import QMenu

        widget = self.tabs.widget(index)
        if not isinstance(widget, ProjectTab):
            return
        proj_name = widget.project_name

        menu = QMenu(self)
        act_edit = menu.addAction("✏️ Edit project…")
        act_rules = menu.addAction("📋 Edit project rules…")
        menu.addSeparator()
        act_restart_lead = menu.addAction("🔄 Restart Lead")
        menu.addSeparator()
        act_close = menu.addAction("🗙 Close project")
        chosen = menu.exec(global_pos)
        if chosen is act_edit:
            self._on_edit_project_clicked(proj_name)
        elif chosen is act_rules:
            self._on_edit_project_rules_clicked(proj_name)
        elif chosen is act_restart_lead:
            self._on_restart_lead_from_menu(proj_name, index)
        elif chosen is act_close:
            self._on_tab_close_requested(index)

    def _on_restart_lead_from_menu(self, proj_name: str, index: int) -> None:
        """ "🔄 Restart Lead" from a project tab's right-click menu.

        `_restart_lead_for_active_project` (and the orchestrator calls it
        makes) always target whichever project is currently active, so a
        tab that isn't the active one has to be switched to first — same
        confirm-then-restart shape as the provider-switch flow in
        `user_actions.UserActionsMixin._on_user_changed`.
        """
        working_count = sum(
            1
            for pane in self.orch._project_panes(proj_name).values()
            if getattr(pane, "state", None) in ("working", "active")
        )
        if working_count > 0:
            body = (
                f"{working_count} pane(s) in '{proj_name}' currently working. "
                "Restarting Lead will terminate in-flight tasks. Continue?"
            )
        else:
            body = (
                f"Restart Lead for '{proj_name}'?\n\n"
                "Lead + every teammate pane for this project will be closed "
                "and Lead respawned."
            )
        from . import dialog_web

        dialog_web.confirm_verb("รีสตาร์ท Lead")
        confirm = QMessageBox.question(
            self,
            "รีสตาร์ท Lead",
            body,
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirm != QMessageBox.StandardButton.Ok:
            return
        if self.tabs.currentIndex() != index:
            self.tabs.setCurrentIndex(index)
        self._restart_lead_for_active_project()

    # ──────────────────────────────────────────────────────────────
    # window state persistence
    # ──────────────────────────────────────────────────────────────
    def _restore_window_state(self) -> None:
        geo = self._settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def _save_window_state(self) -> None:
        self._settings.setValue("window/geometry", self.saveGeometry())
        self._settings.sync()

    def _tick_heartbeat(self) -> None:
        self._heartbeat_ts = time.monotonic()

    # ──────────────────────────────────────────────────────────────
    def closeEvent(self, event) -> None:
        from PyQt6.QtWidgets import QMessageBox

        # Multi-tab guard: closing the cockpit with multiple project tabs
        # tears down *every* Lead + teammate session in one shot, which is
        # easy to do by accident (Alt+F4 muscle memory). Single tab gets
        # the usual silent close.
        open_names = self._open_projects()
        if len(open_names) > 1:
            from . import dialog_web

            dialog_web.confirm_verb("ปิด cockpit")
            confirm = QMessageBox.question(
                self,
                "ปิด cockpit",
                (
                    f"ปิด cockpit ทั้งที่เปิดอยู่ {len(open_names)} แท็บ?\n\n"
                    f"Lead และ pane ของทีมทั้งหมดในโปรเจคเหล่านี้จะถูกปิด:\n"
                    f"  {', '.join(open_names)}"
                ),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if confirm != QMessageBox.StandardButton.Ok:
                event.ignore()
                return

        # Background _DoctorThread / _PluginInstallThread workers are held at
        # module level (user_actions._DOCTOR_THREADS/_PLUGIN_THREADS), NOT
        # parented to this window, so window teardown can't destroy a running
        # one. No wait needed — they finish in the background and the process
        # reaps them on exit. (A Doctor git fetch or a 120s-per-plugin install
        # would have blown any bounded close-time wait anyway.)

        self._save_window_state()
        self._persist_open_tabs()
        # Capture the live teammate-pane picture BEFORE we terminate the
        # sessions below — otherwise everything would look dead by the
        # time the snapshot serialiser runs. The next cockpit launch
        # reads this file to re-spawn teammates with `--continue`.
        # #977: graceful — the next boot must not treat this as a crash.
        _mark = getattr(self.orch, "mark_clean_shutdown", None)
        if callable(_mark):
            _mark()
        self.orch.write_session_snapshot()
        # Walk every project namespace, not just the active view, so a
        # background tab's panes are also terminated cleanly.
        for _role, pane in list(self.orch.iter_all_panes()):
            if pane.session is not None:
                pane.mark_expected_exit()
                # No wait here: every tree-kill runs side by side and the
                # wait_for_teardowns() below covers them all at once.
                pane.session.terminate()
        try:
            self.orch.close_native_chrome()
        except Exception:
            pass
        if self._limit_store is not None:
            self._limit_store.stop()
            self._limit_store = None
        # Don't rely on app.aboutToQuit alone (app.py::_kill_all / the
        # remote module's own hookup both connect to it) — a system tray
        # icon or another live top-level widget can keep the QApplication
        # event loop alive past this window closing, in which case
        # aboutToQuit never fires and the remote HTTP server's daemon
        # thread keeps serving on a process that looks closed to the user.
        # stop() is idempotent (disconnects its own aboutToQuit hookup
        # first), so calling it here is safe even if aboutToQuit does
        # still fire afterwards.
        # #640: a remote start still running on its worker must not be
        # adopted by a window that is going away — `_start_remote_off_thread`
        # checks this and tears the half-started server/tunnel down instead.
        self._closing_down = True
        try:
            if self._remote is not None:
                self._remote.stop()
        except Exception:
            pass
        self.cli.close()
        # Bounded: let the kills finish before the process dies.
        wait_for_teardowns()
        super().closeEvent(event)


# DEFAULT_TEAMMATES is imported only so the symbol stays referenced (for the
# CLI tab-completion / future role picker UI). Suppress unused warning.
_ = DEFAULT_TEAMMATES
