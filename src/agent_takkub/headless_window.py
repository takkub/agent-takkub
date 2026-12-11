"""HeadlessWindow: display-free stand-in for MainWindow (#105 Phase B).

Gives `Orchestrator` the exact QObject-parent surface `main_window.py`
provides in the desktop build:

  - creates/tears down panes on `paneRequested`/`paneClosed` (every teammate
    `AgentPane` becomes a `HeadlessPane` — no QWebEngineView, no tab widget)
  - `_open_project_tab`/`_close_project_tab`, the methods `remote/api.py`
    reaches dynamically via `orch.parent()` for the PWA's project open/close
    control-mode actions

so the whole engine — spawn, watchdogs, task ledger, `lead_inbox`,
`cli_server`, remote control — runs with zero QtWidgets/QWebEngineView
construction. The PWA (remote-control) is the only UI surface in this mode;
see `python -m agent_takkub.headless` and
docs/design/2026-07-11-105-phaseB-headless.md.
"""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QTimer

from . import cockpit_theme
from .cli_server import CliServer
from .config import (
    active_project,
    clear_active_project,
    get_open_tabs,
    list_project_names,
    project_folder_exists,
    set_active_project,
    set_open_tabs,
)
from .headless_pane import HeadlessPane
from .orchestrator import Orchestrator, _log_event, _split_shard
from .pty_session import wait_for_teardowns
from .roles import LEAD, Role, by_name


class _HeadlessTab:
    """Bookkeeping for one open project — the headless analogue of
    `ProjectTab`'s `lead_pane`/`teammate_panes`, with no widget underneath."""

    __slots__ = ("lead_pane", "project_name", "teammate_panes")

    def __init__(self, project_name: str) -> None:
        self.project_name = project_name
        self.lead_pane: HeadlessPane | None = None
        self.teammate_panes: dict[str, HeadlessPane] = {}


class HeadlessWindow(QObject):
    """Owns the orchestrator + every open project's panes with no display.

    Constructed by `python -m agent_takkub.headless` in place of
    `MainWindow`. Requires a running Qt event loop (`QCoreApplication` is
    enough — no GUI platform plugin needed) so the orchestrator's `QTimer`
    watchdogs (stuck-pane, idle, hot.md snapshot, ...) keep firing.
    """

    def __init__(self) -> None:
        super().__init__()
        self.orch = Orchestrator(self)
        # No spawn-gate predicate is set: `_spawn_gate_pred=None` is the
        # documented no-guard path ("tests, headless paths" — see
        # orchestrator.py's Spawn arbiter comment). Headless mode has no Qt
        # modal/popup surface to guard ConPTY spawn against.
        self.cli = CliServer(self.orch, self)
        self.orch.paneRequested.connect(self._ensure_teammate_pane)
        self.orch.paneClosed.connect(self._remove_teammate_pane)
        self.orch.restartRequested.connect(self._on_restart_requested)

        self._tabs: dict[str, _HeadlessTab] = {}
        self._remote = None

    # ──────────────────────────────────────────────────────────────
    # boot
    # ──────────────────────────────────────────────────────────────
    def boot(self) -> int:
        """Bind the CLI server, start remote control if configured, open
        every saved project tab, and spawn each project's Lead.

        Returns the bound CLI port. Raises whatever `CliServer.listen()`
        raises on a bind failure — the caller decides how to surface that
        (no `QMessageBox` here; there is no display)."""
        port = self.cli.listen()
        _log_event("headless_cli_listening", port=port)

        try:
            import importlib

            _remote_mod = importlib.import_module("agent_takkub.remote")
            self._remote = _remote_mod.RemoteControl.maybe_start(
                self.orch, on_auto_suspend=self._on_remote_auto_suspended
            )
        except ModuleNotFoundError:  # folder deleted = uninstall no-op (B4)
            self._remote = None
        except Exception:
            self._remote = None
            _log_event("headless_remote_boot_failed")

        active = active_project()[0]
        saved = get_open_tabs()
        names = list(dict.fromkeys(([active] if active else []) + saved))
        if not names:
            first = list_project_names()
            names = first[:1]
        for name in names:
            self._open_project_tab(name)
        return port

    def _on_remote_auto_suspended(self) -> None:
        """#252: mirrors `UserActionsMixin._on_remote_auto_suspended` — no
        chip to repaint headlessly, just drop the dead handle so
        `shutdown()`'s `self._remote is not None` check reflects reality."""
        self._remote = None

    def shutdown(self) -> None:
        """Best-effort teardown for every open project — used by the
        entrypoint's signal handler (SIGTERM/SIGINT) so a `docker stop`
        terminates every live claude/codex/agy child instead of orphaning
        them."""
        if self._remote is not None:
            try:
                self._remote.stop()
            except Exception:
                pass
        # Terminate first, wait once at the end (mirrors MainWindow.closeEvent):
        # app.quit() kills the daemon teardown threads mid-tree-kill → orphaned
        # children (review B7).
        for _role, pane in list(self.orch.iter_all_panes()):
            session = getattr(pane, "session", None)
            if session is None:
                continue
            try:
                pane.mark_expected_exit()
                session.terminate()
            except Exception:
                pass
        for project_name in list(self._tabs.keys()):
            self._close_project_tab(project_name, confirm=False)
        try:
            self.orch.close_native_chrome()
        except Exception:
            pass
        wait_for_teardowns()

    # ──────────────────────────────────────────────────────────────
    # project lifecycle — mirrors main_window._open_project_tab /
    # _close_project_tab (reached dynamically via `orch.parent()` by
    # remote/api.py's open_project/close_project control-mode actions)
    # ──────────────────────────────────────────────────────────────
    def _open_project_tab(self, project_name: str) -> None:
        if not project_folder_exists(project_name):
            _log_event("headless_open_tab_missing_folder", project=project_name)
            return
        if project_name in self._tabs:
            return
        set_active_project(project_name)
        try:  # #1069: same recall-index warm as main_window's tab switch
            from .core.brain.facade import warm_context_index_async

            warm_context_index_async(project_name)
        except Exception:
            pass
        tab = _HeadlessTab(project_name)
        self._tabs[project_name] = tab
        lead = HeadlessPane(LEAD)
        self.orch.register_pane(lead, project=project_name)
        tab.lead_pane = lead

        ok, msg = self.orch.spawn(LEAD.name, project=project_name)
        if not ok:
            _log_event("headless_lead_spawn_failed", project=project_name, msg=msg)
        self._persist_open_tabs()

    def _close_project_tab(self, project: str, confirm: bool = False) -> tuple[bool, str]:
        tab = self._tabs.get(project)
        if tab is None:
            return False, f"no open tab for project '{project}'"
        self.orch.close_all_teammates(project=project)
        self.orch.close(LEAD.name, project=project, force=True, reason="tab_close")
        self.orch.unregister_pane(LEAD.name, project=project, force=True)
        del self._tabs[project]
        # Same invariant as MainWindow._close_project_tab (prod 2026-09-21):
        # `active` must never name a closed project, or Restart Lead / the
        # provider switch act on a project with no pane. Headless has no
        # "visible" tab, so hand it to the most recently opened survivor.
        if active_project()[0] == project:
            if self._tabs:
                set_active_project(next(reversed(self._tabs)))
            else:
                clear_active_project()
        self._persist_open_tabs()
        # #984: same as MainWindow._close_project_tab — down the project's
        # local compose stacks (volumes kept).
        _auto_down = getattr(self.orch, "compose_auto_down", None)
        if callable(_auto_down):
            try:
                _auto_down(project, "tab-close")
            except Exception:
                _log_event("compose_auto_down_error", project=project, trigger="tab-close")
        return True, f"closed tab · {project}"

    def _persist_open_tabs(self) -> None:
        try:
            set_open_tabs(list(self._tabs.keys()))
        except Exception:
            _log_event("headless_persist_open_tabs_failed")

    # ──────────────────────────────────────────────────────────────
    # teammate pane lifecycle — mirrors
    # main_window._ensure_teammate_pane / _remove_teammate_pane
    # ──────────────────────────────────────────────────────────────
    def _ensure_teammate_pane(self, role_name: str, project: str) -> None:
        if role_name == LEAD.name:
            return
        tab = self._tabs.get(project)
        if tab is None:
            return
        existing = tab.teammate_panes.get(role_name)
        if existing is not None:
            if self.orch._project_panes(tab.project_name).get(role_name) is not existing:
                self.orch.register_pane(existing, project=tab.project_name)
            return

        base_role, shard_idx = _split_shard(role_name)
        role = by_name(base_role) if shard_idx is not None else by_name(role_name)
        if role is None:
            role = Role(
                name=role_name,
                label=role_name.capitalize(),
                color=cockpit_theme.ROLE_COLOR_FALLBACK,
                column=2,
                row=99,
            )
        else:
            # #590: mirrors main_window._ensure_teammate_pane's qa/critic ->
            # "Reviewer · e2e"/"Reviewer · ui" display-label redirect — see
            # team_preset.pane_display_label's docstring for the rationale.
            from . import team_preset as _team_preset_hw

            display_label = _team_preset_hw.pane_display_label(
                base_role, role.label, tab.project_name
            )
            if shard_idx is not None:
                sep = " #" if display_label != role.label else "#"
                role = Role(
                    name=role_name,
                    label=f"{display_label}{sep}{shard_idx}",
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

        pane = HeadlessPane(role)
        self.orch.register_pane(pane, project=tab.project_name)
        tab.teammate_panes[role_name] = pane
        _log_event("headless_pane_opened", role=role_name, project=project)

    def _remove_teammate_pane(self, role_name: str, project: str) -> None:
        tab = self._tabs.get(project)
        if tab is None:
            return

        # Deferred to the next event-loop tick for the same reason
        # main_window's _remove_teammate_pane defers its teardown: this slot
        # runs synchronously inside Orchestrator.close()'s paneClosed.emit(),
        # and unregister_pane() mutating the registry reentrantly inside that
        # emit is the pattern that crashed the desktop build (0xc0000409).
        # HeadlessPane holds no WebEngine view, but the same emit-stack
        # discipline is kept here to stay behaviorally aligned.
        def _teardown() -> None:
            pane = tab.teammate_panes.pop(role_name, None)
            if pane is None:
                return
            self.orch.unregister_pane(role_name, project=project)

        self._fire_delayed(0, _teardown)

    # ──────────────────────────────────────────────────────────────
    def _on_restart_requested(self) -> None:
        # No process-relaunch story in headless mode (that's a desktop-only
        # `os.execv`/relaunch dance in app.py) — state is already persisted
        # by the caller before this fires, same as the desktop path. Exit
        # cleanly so a `restart: unless-stopped` container policy relaunches
        # the process; see docs/guides/2026-07-11-headless-docker.md.
        _log_event("headless_restart_requested")
        app = QCoreApplication.instance()
        if app is not None:
            self._fire_delayed(200, app.quit)

    # ──────────────────────────────────────────────────────────────
    def _fire_delayed(self, delay_ms: int, callback) -> None:
        """Run *callback* once after *delay_ms*, via a QTimer parented to
        `self` instead of the anonymous, unparented `QTimer.singleShot()`
        static call this replaces (mirrors CliServer._fire_staggered, #345)
        — gives `shutdown_timers()`/tests a handle to stop a still-pending
        one instead of leaving it to fire against torn-down state later."""
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(callback)
        timer.timeout.connect(timer.deleteLater)
        timer.start(delay_ms)

    def shutdown_timers(self) -> None:
        """Stop every QTimer this HeadlessWindow directly owns — any pending
        pane-teardown/restart delay from `_fire_delayed`. Test-only, mirrors
        CliServer.shutdown_timers/Orchestrator.shutdown_timers (#344/#345).
        Direct children only: `self.orch`/`self.cli` are child QObjects with
        their own shutdown_timers(), called separately by callers of this
        one — recursing into them here would just be redundant, not wrong."""
        for timer in self.findChildren(QTimer, options=Qt.FindChildOption.FindDirectChildrenOnly):
            timer.stop()
