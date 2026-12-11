"""StatusHeaderMixin — status-bar construction + update helpers.

Extracted from ``MainWindow`` (~580 lines).  All widget refs stay on ``self``
(``self._status``, ``self._plan_badge``, …) so every other mixin and
MainWindow method can touch them unchanged.

**Import constraint:** this module MUST NOT import ``app`` or ``cli``.
"""

from __future__ import annotations

import os
import time

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QStyle,
    QWidget,
)

from . import cockpit_theme

# ── RAM chip snapshot (#364 lever 6): `ram_report.collect_ram_report` walks a
# process tree, which is too slow for a 2s Qt-thread timer tick, so the psutil
# work runs on a QThreadPool worker and the Qt-thread slot only paints the
# returned cache, at most every 15s. `_ram_snapshot_worker_busy` lives on the
# mixin instance, not at module level.
_RAM_SNAPSHOT_TTL_S = 15.0


class _RamSnapshotSignals(QObject):
    finished = pyqtSignal(object)


class _RamSnapshotWorker(QRunnable):
    """Compute the per-pane RAM breakdown off the Qt thread.

    `pane_specs`/`main_pid` are gathered on the Qt thread first (cheap, no
    psutil — see `Orchestrator.pane_ram_specs`) and handed in here so `run()`
    never touches orchestrator/pane/Qt objects, only psutil."""

    def __init__(self, pane_specs: list[dict], main_pid: int) -> None:
        super().__init__()
        self.signals = _RamSnapshotSignals()
        self._pane_specs = pane_specs
        self._main_pid = main_pid

    def run(self) -> None:
        try:
            from . import ram_report

            snapshot = ram_report.collect_ram_report(self._pane_specs, main_pid=self._main_pid)
        except Exception:
            snapshot = None
        try:
            self.signals.finished.emit(snapshot)
        except RuntimeError:
            # The window may have been deleted while the pool job was running.
            pass


# ── Plan badge credential probe (#505) — fallback for when the LimitStore
# has no cached usage data for the active account yet. Reads that account's
# credential file (and, on macOS, possibly the Keychain via `security`) —
# file/subprocess IO that must stay off the Qt main thread (#488), so it
# reuses the RAM worker's QRunnable shape. Result is cached per
# config_dir on the mixin instance; a failed probe caches None so it never
# respawns in a loop.
class _PlanProbeSignals(QObject):
    finished = pyqtSignal(str, object)  # (config_dir, plan label | None)


class _PlanProbeWorker(QRunnable):
    def __init__(self, config_dir: str, is_default: bool) -> None:
        super().__init__()
        self.signals = _PlanProbeSignals()
        self._config_dir = config_dir
        self._is_default = is_default

    def run(self) -> None:
        from pathlib import Path

        from .accounts_adapter import claude_login_status

        try:
            plan = claude_login_status(Path(self._config_dir), is_default=self._is_default).plan
        except Exception:
            plan = None
        try:
            self.signals.finished.emit(self._config_dir, plan)
        except RuntimeError:
            pass  # window deleted while the pool job was running


class StatusHeaderMixin:
    """Mixin for cockpit status-bar construction, styling, and live updates."""

    # ──────────────────────────────────────────────────────────────
    # static style helpers
    # ──────────────────────────────────────────────────────────────

    @staticmethod
    def _make_status_separator() -> QWidget:
        """A thin vertical divider between status-bar groups.

        Every chip already draws its own 1px outline, so a bare 1px line
        sitting flush against them used to disappear into the row of
        borders (14+ outlined chips reading as one blob). Wrapping the
        line in a widget with real left/right margin gives the eye a
        visible gap to land on, not just one more thin stroke among many.
        """
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Plain)
        sep.setFixedWidth(1)
        sep.setStyleSheet(
            f"QFrame {{ color: {cockpit_theme.BORDER_STRONG}; "
            f"background: {cockpit_theme.BORDER_STRONG}; }}"
        )
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(0)
        lay.addWidget(sep)
        return wrap

    @staticmethod
    def _plan_badge_style() -> str:
        """Read-only outline badge for the account plan — deliberately a
        QLabel style with no hover state, so it can't be mistaken for the
        clickable toggle it replaced (#505: the plan is a fact of the
        account's credential now, not a cockpit switch)."""
        return (
            f"QLabel {{ background:transparent; color:{cockpit_theme.TEXT_SECONDARY}; "
            f"border:1px solid {cockpit_theme.BORDER_STRONG}; "
            f"border-radius:{cockpit_theme.RADIUS_MD}px; "
            "padding:2px 10px; font-weight:600; }"
        )

    @staticmethod
    def _team_preset_chip_style() -> str:
        """Gold soft-chip treatment (matches Settings' team-size cards and
        the mockup's status-bar chip) — always the same accent since a team
        preset isn't an on/off state, just a value that changes."""
        return (
            "QPushButton { "
            f"background:{cockpit_theme.GOLD_CHIP_BG}; color:{cockpit_theme.GOLD_CHIP_TEXT}; "
            f"border:1px solid {cockpit_theme.GOLD_CHIP_BORDER}; "
            f"border-radius:{cockpit_theme.RADIUS_MD}px; padding:2px 10px; font-weight:600; }}"
            f"QPushButton:hover {{ background:{cockpit_theme.GOLD_CHIP_BG_HOVER}; }}"
        )

    @staticmethod
    def _overage_chip_style() -> str:
        """Outline chip for the ⚠ usage-overage warning.

        Unlike the other status-bar chips this one is never toggled — it's a
        pure warning, shown only while true — so it has a single style (warn
        amber), not a paired on/off pair like `_remote_chip_style`.
        """
        brand = cockpit_theme.STATE_WARN_ALT
        return (
            "QPushButton { "
            f"background:transparent; color:{brand}; "
            f"border:1px solid {brand}; border-radius:{cockpit_theme.RADIUS_MD}px; "
            "padding:2px 10px; font-weight:600; }"
            "QPushButton:hover { background:rgba(255,255,255,0.06); }"
        )

    @staticmethod
    def _remote_chip_style(enabled: bool) -> str:
        """Outline chip for the 🌐 Remote toggle. ON = teal (server live,
        reachable from outside this machine), OFF = neutral zinc — same
        treatment as the exec-mode/auto-resume chips."""
        brand = cockpit_theme.CHIP_REMOTE_ON if enabled else cockpit_theme.TEXT_MUTED
        return (
            "QPushButton { "
            f"background:transparent; color:{brand}; "
            f"border:1px solid {brand}; border-radius:{cockpit_theme.RADIUS_MD}px; "
            "padding:2px 10px; font-weight:600; }"
            "QPushButton:hover { background:rgba(255,255,255,0.06); }"
        )

    @staticmethod
    def _remote_chip_tooltip(enabled: bool) -> str:
        """Tooltip for the remote chip — states the consequence."""
        if enabled:
            return (
                "Remote control: ON — this cockpit is reachable from your phone.\n"
                "Click to open settings / disable."
            )
        return "Remote control: OFF — click to set up phone pairing (Cloudflare tunnel)."

    @staticmethod
    def _performance_chip_style(overloaded: bool) -> str:
        brand = cockpit_theme.STATE_ERROR_BRIGHT if overloaded else cockpit_theme.STATE_OK_BRIGHT
        return (
            "QPushButton { "
            f"background:transparent; color:{brand}; border:1px solid {brand}; "
            f"border-radius:{cockpit_theme.RADIUS_MD}px; padding:2px 10px; font-weight:600; }}"
            "QPushButton:hover { background:rgba(255,255,255,0.06); }"
        )

    @staticmethod
    def _ghost_button_style() -> str:
        """Neutral status-bar action button.

        Quiet by default so the bar reads calm — replaces the old per-button
        rainbow fills (every button shouted equally → Christmas-tree effect,
        no hierarchy). `:checked` covers the toggle-style Logs button. (The
        🏁 End Session button that used to be this row's one accented/
        destructive exception was removed 2026-09-07, #505 — `takkub
        end-session` is CLI-only now; see `TestRemovedControlsStayRemoved`
        in test_status_header_plan_badge.py.)
        """
        return (
            f"QPushButton {{ color:{cockpit_theme.TEXT_SECONDARY}; background:transparent; "
            f"border:1px solid {cockpit_theme.BORDER_STRONG}; border-radius:4px; padding:2px 8px; }}"
            f"QPushButton:hover {{ background:{cockpit_theme.GROUND_SELECT}; "
            f"border-color:{cockpit_theme.BORDER_STRONG2}; }}"
            f"QPushButton:checked {{ background:{cockpit_theme.GROUND_SELECT}; "
            f"color:{cockpit_theme.TEXT_PRIMARY_ALT}; border-color:{cockpit_theme.BORDER_STRONG2}; }}"
        )

    # ──────────────────────────────────────────────────────────────
    # status-bar construction
    # ──────────────────────────────────────────────────────────────

    def _build_status_bar(self) -> None:
        """Create all status-bar widgets and wire up signals + the refresh timer.

        Called from MainWindow.__init__ after the central widget and tabs are
        built.  Widget refs stored as ``self._xxx`` so other methods/mixins
        can reach them without plumbing.
        """
        self._status = QStatusBar(self)
        self.setStatusBar(self._status)
        self._status.showMessage("starting...")

        self._project_combo = QComboBox(self)
        self._project_combo.setMinimumWidth(140)
        self._project_combo.setToolTip("Active project (used as default cwd)")
        self._refresh_project_list()
        self._project_combo.currentTextChanged.connect(self._on_project_changed)

        # The 📁 add-project button was removed; its function now lives in the
        # "+" new-tab flow (_on_new_tab_clicked) which offers two modes: open an
        # already-configured project, or add a brand-new one (_on_add_project_clicked).

        # user profile selector moved to the 👥 Team chip's right-click QMenu
        # (was ⚙ Pipelines' left-click menu before the A6-redesign)

        # ── account plan badge (read-only, #505) ───────────────────
        # Shows the ACTIVE project's claude account plan (Max 20x / Pro / …)
        # read from that account's own credential — not a cockpit switch.
        # The old clickable Pro/Max toggle chip was removed per owner
        # request; `plan_tier`/`orchestrator.set_plan_tier` (the Lead
        # model-pin logic + CLI) are untouched — #505 stage 2 repoints the
        # pin at the account's real plan.
        self._plan_badge = QLabel("Plan: —", self)
        self._plan_badge.setStyleSheet(self._plan_badge_style())
        self._plan_badge_cache: dict[str, str | None] = {}
        self._plan_badge_probe_busy = False
        self._refresh_plan_badge()

        # 👥 Team-size chip (#512) — the space #505 freed by making the plan
        # badge read-only. "ทีม: <preset>" for the ACTIVE project's
        # EFFECTIVE team preset (standing, or the per-task override when one
        # is active) — click opens a quick-pick menu of the 4 built-in
        # presets (user_actions._on_team_preset_chip_clicked).
        self._chip_team_preset = QPushButton("ตั้งค่า: —", self)
        self._chip_team_preset.setStyleSheet(self._team_preset_chip_style())
        self._chip_team_preset.clicked.connect(self._on_team_preset_chip_clicked)
        self._refresh_team_preset_chip()

        # ⚠ Usage-overage chip: warns when the ACTIVE project's Claude
        # account has fully exhausted its 5-hour usage window. Anthropic
        # shortens the prompt-cache TTL (~1h → ~5min) while an account is in
        # this state, so an idle pane recaches its whole transcript far
        # sooner than usual (see limit_status.is_in_overage + the
        # proactive-idle-compact watchdog in orchestrator.py, which is the
        # actual mitigation — this chip is only the visible signal). Reuses
        # the LimitStore cache the tab-corner usage meter already polls
        # (limit_panel.py) — no extra network fetch. Hidden by default;
        # _refresh_overage_chip (called from _update_status, same as the
        # other status chips) shows it only while true.
        self._chip_overage = QPushButton("⚠ Usage overage", self)
        self._chip_overage.setStyleSheet(self._overage_chip_style())
        self._chip_overage.setToolTip(
            "This account's 5-hour usage window is fully exhausted.\n"
            "Claude's prompt-cache TTL shortens (~1h → ~5min) while this "
            "lasts, so idle panes\nrecache their whole context sooner than "
            "usual. Clears when the 5-hour window\nresets (see the usage "
            "meter in the tab corner for the countdown)."
        )
        self._chip_overage.clicked.connect(
            lambda: self._status.showMessage(
                "⚠ Usage overage — 5-hour window exhausted, prompt-cache TTL shortened "
                "(~1h → ~5min) until it resets",
                8_000,
            )
        )
        self._chip_overage.hide()

        # 🌐 Remote chip: opens the remote-control (phone pairing) settings
        # dialog. `remote/` is a delete-to-uninstall bolt-on (see
        # remote/__init__.py) — this chip only ever reaches it through
        # importlib.import_module (never a static import, so import-linter's
        # remote-bolt-on-isolation contract stays green and `rm -rf remote/`
        # just hides the chip instead of crashing boot). Text/style/visibility
        # are set by _refresh_remote_chip, called here and again once
        # main_window._boot() knows whether config.json said enabled=true.
        self._chip_remote = QPushButton(self)
        self._chip_remote.clicked.connect(self._on_remote_chip_clicked)
        self._refresh_remote_chip()

        # Live host/resource health. The compact chip keeps the four numbers
        # needed during fan-out visible; click opens class/queue detail.
        # NOT added to the status-bar row below — MainWindow mounts this
        # widget together with the token/usage meter in the per-tab corner
        # widget instead (see main_window._usage_corner).
        self._chip_performance = QPushButton("SYS CPU — · RAM — · H 0/— · Q 0", self)
        self._chip_performance.setStyleSheet(self._performance_chip_style(False))
        self._chip_performance.clicked.connect(self._show_performance_health_dialog)
        self._performance_status_cache: dict = {}
        self._ram_snapshot_cache: dict | None = None
        self._ram_snapshot_cache_at: float = 0.0
        self._ram_snapshot_worker_busy = False
        self._refresh_performance_health_chip()

        # Self-update chip. Polls `git fetch` + `git status` every 5 min
        # so a user that pulled their friend's commit from another machine
        # sees the update light up here without needing to touch a
        # terminal. Click flow lives in `_on_update_clicked` (with a
        # confirm dialog, dirty-tree guard, and restart-on-success).
        # Neutral placeholder until the first poll completes (~30 s after
        # boot). Showing "Up to date" pre-check is a lie — if the user
        # clicks during the window before the timer fires, the cache is
        # still None and the click handler can't render a real status.
        self._btn_update = QPushButton("🔄 Checking…", self)
        self._btn_update.setToolTip(
            "Check for cockpit code updates from origin/main and pull them\n"
            "via fast-forward. User-specific files (projects.json, runtime/,\n"
            ".venv/) are gitignored and never touched. Local edits to\n"
            "tracked files block the pull until you commit or stash."
        )
        self._btn_update.setStyleSheet(
            f"QPushButton {{ color: {cockpit_theme.TEXT_MUTED}; background: transparent; "
            "border: none; padding: 2px 6px; font-size: 12px; }"
            f"QPushButton:hover {{ color: {cockpit_theme.TEXT_SECONDARY}; }}"
        )
        # This button's label swings from "🔄 Checking…" to "📦 Update
        # available (12)" to "⚠ Local edits (3)" as the poll state changes —
        # every swing used to reflow the whole status bar and jump every chip
        # to its right. A stable minimum width (sized for the longest common
        # label) absorbs the short-label states; only rare very-long dirty-
        # file counts still grow past it, which is an acceptable trade for a
        # bar that stays put the rest of the time.
        self._btn_update.setMinimumWidth(150)
        self._btn_update.clicked.connect(self._on_update_clicked)
        # Cached result from the most recent poll. Populated lazily so
        # the click handler doesn't re-run git just to re-render the
        # same dialog.
        self._update_status_cache: dict | None = None
        # True while a background UpdateCheckWorker is running; prevents
        # queuing a second fetch before the first one completes.
        self._update_worker_busy: bool = False
        # For npm/pip-installed cockpits (no git checkout): the most recent
        # npm-registry version check, so the "Update via npm" chip can flip
        # colour when a newer build is published — parity with the git
        # behind-count. `{"ok", "current", "latest"}` or None before first poll.
        self._npm_update_cache: dict | None = None
        self._npm_check_busy: bool = False

        # The ⬆ Claude CLI button and its _on_claude_update_clicked handler were
        # removed. The native worker+dialog self-update methods
        # (_on_claude_update_check_done, _show_claude_update_dialog,
        # _confirm_and_apply_claude_update) stay in update_panel for the detached
        # close-panes update path; this flag still guards their re-entry.
        self._claude_update_busy: bool = False

        # The "?" help button was removed — F1 still opens the help dialog
        # (_show_help, wired in main_window._install_shortcuts).

        # Sidebar collapse/expand toggle moved into the sidebar footer itself
        # (ProjectNav owns it now, right above "New project"). It used to live
        # here in the status bar.

        self._btn_restart = QPushButton(self)
        self._btn_restart.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self._btn_restart.setToolTip("Restart cockpit (kills all panes, relaunches app)")
        self._btn_restart.clicked.connect(self._on_restart_cockpit_clicked)

        # ↻ Resume button removed (2026-07-10, user request): injecting /resume
        # into the Lead pane raced claude's own picker against the
        # /remote-control auto-bridge and kept cancelling. Use claude's native
        # /resume typed directly in the pane instead.

        # The 🏁 End Session button was removed per owner request (2026-09-07
        # "เกะกะ") — `takkub end-session` (CLI → orchestrator.end_session)
        # remains the way to wrap up a session.

        # 🩺 Doctor button: one-stop cockpit readiness check. Runs environment
        # diagnostics AND folds in the recommended dev-team plugin set — the
        # standalone 🧩 Plugins button was merged in here so "am I set up
        # correctly + up to the shared baseline" is a single click. The report
        # dialog carries both a Fix (auto-fixes) and an Install plugins action.
        self._btn_doctor = QPushButton("🩺 Doctor", self)
        self._btn_doctor.setToolTip(
            "Cockpit readiness check in one place: core versions vs the shared\n"
            "baseline (python/node/npx/claude — min & recommended), plugins,\n"
            "MCPs, projects, providers. One-click Fix for auto-fixable findings\n"
            "and Install for missing dev-team plugins."
        )
        self._btn_doctor.setStyleSheet(self._ghost_button_style())
        self._btn_doctor.clicked.connect(self._on_doctor_clicked)

        # 💻 Open Shell: drops a raw PowerShell into the cockpit grid as
        # the `shell` pane. No claude, no codex, no gemini — just pwsh in
        # the active project's cwd. Lets the user run a one-off git poke
        # or tail a log without leaving the cockpit. Re-clicking when the
        # pane already exists just focuses it (orchestrator.spawn() is a
        # no-op for an already-running session).
        self._btn_open_shell = QPushButton("💻 Shell", self)
        self._btn_open_shell.setToolTip(
            "Open a PowerShell pane inside this project's cockpit grid.\n"
            "Lands in the active project's cwd. Close like any other pane\n"
            "(header × button or `exit`). Re-clicking focuses the existing pane."
        )
        self._btn_open_shell.setStyleSheet(self._ghost_button_style())
        self._btn_open_shell.clicked.connect(self._on_open_shell_clicked)

        # 📋 Tasks: toggle the right-hand Task List dock (A8) — previously
        # only reachable via the Ctrl+Shift+T shortcut, which nobody
        # discovers on their own (default-hidden, no visible entry point).
        self._chip_tasks = QPushButton("📋 Tasks", self)
        self._chip_tasks.setToolTip("Toggle the Task List dock (Ctrl+Shift+T)")
        self._chip_tasks.setStyleSheet(self._ghost_button_style())
        self._chip_tasks.clicked.connect(lambda: self._on_toggle_tasks(None))

        # 👥 Team chip (A6-redesign, renamed from "⚙ Pipelines"): opens the
        # gold/IBM-Plex SettingsWindow straight to "Providers & Roles" — team
        # roster + guided custom-role create, the thing users actually reach
        # for here (see user_actions._on_team_chip_clicked; the old standalone
        # "🔧 Tools" dialog it used to open was removed 2026-07-10, superseded
        # 100% by this same SettingsWindow). User-profile switch / Add-Remove-user
        # (Claude Auth) used to live in this chip's left-click dropdown alongside
        # "Pipeline Settings…"; that menu item (and the standalone
        # PipelineSettingsDialog it opened) was removed 2026-07-10 — 100%
        # redundant with 👥 Team's own Pipeline Builder / Templates views. The
        # profile-switch section stayed on RIGHT-click so the common case
        # (manage the team) is a single click, not a menu.
        self._btn_pipelines = QPushButton("👥 Settings", self)
        self._btn_pipelines.setToolTip(
            "Click: open Settings & Roles (roster + create a custom role)."
        )
        self._btn_pipelines.setStyleSheet(self._ghost_button_style())
        self._btn_pipelines.clicked.connect(self._on_team_chip_clicked)

        self._btn_provider = QPushButton("🤖 Accounts", self)
        self._btn_provider.setToolTip("Click: switch user account or provider.")
        self._btn_provider.setStyleSheet(self._ghost_button_style())
        # Left-click now opens the quick switch menu
        self._btn_provider.clicked.connect(self._show_pipelines_menu)
        # ▶ Run button removed per user request — it rendered as a stray widget
        # at the window origin (parent=self, never placed in a layout) and
        # covered the first project tab. Pipelines are still fired via the
        # Pipeline Builder / Templates views (👥 Team chip left-click) + orch.run_pipeline(id) / CLI.

        self._btn_claude_auth = QPushButton("Claude Auth", self)
        self._btn_claude_auth.setToolTip(
            "Configure optional Claude Code base URL / API key / auth token overrides.\n"
            "Leave fields blank to use Claude Code's default login/session."
        )
        self._btn_claude_auth.setStyleSheet(self._ghost_button_style())
        # Claude Auth now lives as a tab inside the "Add / Remove user…" dialog
        # (_on_claude_auth_clicked was folded in there). This hidden button, if
        # ever restored, opens that combined dialog.
        self._btn_claude_auth.clicked.connect(self._on_add_user_clicked)
        # Hidden per user request (kept for easy future restore). It's created +
        # wired but NOT added to the status bar; hide() so an unplaced child
        # doesn't render as a stray button at the window origin. To restore:
        # delete this hide() line and re-add it to the Group-2 widget tuple below.
        self._btn_claude_auth.hide()

        # `project_combo` is retained as a hidden widget so legacy code
        # paths that update it (`_refresh_project_list`, `_on_project_changed`)
        # still link cleanly. The tab strip is now the authoritative
        # project switcher — the combo would just duplicate it visually.
        self._project_combo.hide()

        # Status bar is laid out in 2 semantic groups separated by a thin
        # vertical line, and Group 2 is further split into 3 sub-groups —
        # Group 2 used to dump 10 heterogeneous chips (exec mode, providers,
        # session toggles, system actions) in one run with no internal
        # separator, so it read as a single wall even after the top-level
        # grouping landed. Order within each (sub-)group stays stable across
        # cockpit versions so muscle memory survives upgrades.
        #
        # #515 settings diet removed the exec-mode/rtk/auto-resume chips
        # this comment used to list here — exec-mode now derives from the
        # team preset (#512), rtk auto-detects (see `_refresh_rtk_button`'s
        # own docstring), and auto-resume always rerouts (#514). What's left:
        #
        #   Group 1 — Workflow actions (buttons that change pane state)
        #   Group 2 — System status    (cockpit-level toggles + updates)
        #     2a. account   — account plan · team-size chip (#512) · usage-overage warning
        #     2b. session   — remote
        #     2c. system    — restart · team · provider · update
        for w in (
            self._btn_open_shell,
            self._chip_tasks,
            self._btn_doctor,
        ):
            self._status.addPermanentWidget(w)
        self._status.addPermanentWidget(self._make_status_separator())
        subgroups = (
            (self._plan_badge, self._chip_team_preset, self._chip_overage),
            (self._chip_remote,),
            (
                self._btn_restart,
                self._btn_pipelines,
                self._btn_provider,
                # self._btn_claude_auth,  # hidden per user request — uncomment to restore.
                # The button + its handler are still created above; only its
                # placement in the status bar is removed so it can come back easily.
                self._btn_update,
            ),
        )
        for i, group in enumerate(subgroups):
            for w in group:
                self._status.addPermanentWidget(w)
            if i < len(subgroups) - 1:
                self._status.addPermanentWidget(self._make_status_separator())
        self._refresh_rtk_button()

        # ── signal wiring + refresh timer ──────────────────────────
        self.cli.started.connect(
            lambda port: self._status.showMessage(f"cockpit ready · cli port {port}")
        )
        self.orch.statusChanged.connect(self._update_status)
        # A CLI-side `takkub plan` flip still lands here — repaint the badge.
        self.orch.planTierChanged.connect(lambda _tier: self._refresh_plan_badge())
        # A CLI/mobile-side `takkub team set` (or a live Settings Save &
        # Apply) also lands here — same reasoning as planTierChanged above.
        self.orch.teamPresetChanged.connect(lambda _proj, _preset: self._refresh_team_preset_chip())

        # Refresh status bar every 2s so the working/active count tracks the
        # state transitions that don't emit statusChanged (e.g. working→done
        # transitions inside orchestrator._send_when_ready).
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(2_000)
        self._status_timer.timeout.connect(self._update_status)
        self._status_timer.start()

    # ──────────────────────────────────────────────────────────────
    # live status updates
    # ──────────────────────────────────────────────────────────────

    def _update_provider_chip(self) -> None:
        """Update the provider chip to reflect the current primary provider and account."""
        from . import user_profile
        from .provider_config import effective_provider_for

        try:
            from .config import active_project as _active_project

            proj, _ = _active_project()
        except Exception:
            proj = None

        if not proj:
            self._btn_provider.setText("🤖 Accounts")
            self._btn_provider.setToolTip("Click: switch user account or provider.")
            return

        # Show the provider actually backing Lead. If a configured provider is
        # disabled/missing, this correctly shows the Claude substitution.
        lead_provider = effective_provider_for("lead", proj)
        current_profile = user_profile.profile_for(proj, provider=lead_provider)

        # Determine if other providers also have non-default profiles
        from .provider_spec import PROVIDER_REGISTRY

        active_others = []
        for p in PROVIDER_REGISTRY:
            if p != lead_provider:
                prof = user_profile.profile_for(proj, provider=p)
                if prof != "default":
                    active_others.append(p)

        text = f"🤖 {lead_provider.capitalize()} ({current_profile})"
        if active_others:
            text += f" (+{len(active_others)})"

        self._btn_provider.setText(text)

        # Tooltip clearly shows all logged in providers
        tooltip = f"Click: switch user account or provider.\n\nActive in {proj}:"
        tooltip += f"\n✅ {lead_provider.capitalize()} (Lead): {current_profile}"
        for p in PROVIDER_REGISTRY:
            if p != lead_provider:
                prof = user_profile.profile_for(proj, provider=p)
                tooltip += f"\n✅ {p.capitalize()}: {prof}"
        self._btn_provider.setToolTip(tooltip)

    def _update_status(self) -> None:
        from .token_meter import effective_context_limit

        active = 0
        working = 0
        for p in self.orch.panes.values():
            if p.session is not None and p.session.is_alive:
                active += 1
                if p.state == "working":
                    working += 1

        # Refresh every tab's label so the user can see context pressure on
        # other projects without switching tabs. Tab label format:
        #   "<project>"        — no token data yet (or no panes)
        #   "<project> · 52k/200k"  — peak usage of any pane in the project
        from .project_tab import ProjectTab

        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if not isinstance(tab, ProjectTab):
                continue
            panes = self.orch._project_panes(tab.project_name)
            peak_ratio = 0.0
            peak_limit = 0
            for pane in panes.values():
                usage = pane.current_usage()
                if not usage:
                    continue
                lim = effective_context_limit(
                    usage["model"], usage["prompt"], base=getattr(pane, "_context_limit", None)
                )
                ratio = (usage["prompt"] / lim) if lim else 0.0
                if ratio > peak_ratio:
                    peak_ratio = ratio
                    peak_limit = lim
            # The cap-crossing status-bar notice lives in one place —
            # orchestrator's edge-triggered session-cap watchdog (see
            # main_window._on_session_cap_notice) — so this loop stays purely
            # passive: it only feeds the always-visible %/color badges below.
            # Sidebar row shows only the % badge — the absolute count lives on
            # the pane header (the canonical per-pane meter). Avoids the same
            # number appearing in three places (sidebar/header/status).
            self.tabs.set_usage(i, peak_ratio if peak_limit else None)
        port = self.cli._server.serverPort() if self.cli._server.isListening() else 0
        bits = [f"cockpit · cli {port}", f"{active} active"]
        if working:
            bits.append(f"{working} working")
        self._status.showMessage("  ·  ".join(bits))
        self._refresh_remote_chip()
        self._refresh_overage_chip()
        self._refresh_plan_badge()
        self._refresh_team_preset_chip(periodic=True)
        self._update_provider_chip()
        self._refresh_active_provider_usage()
        self._refresh_performance_health_chip()

    def _active_health_project(self) -> str | None:
        tabs = getattr(self, "tabs", None)
        tab = tabs.currentWidget() if tabs is not None else None
        project = getattr(tab, "project_name", None)
        return project if isinstance(project, str) else None

    def _refresh_performance_health_chip(self) -> None:
        if "_chip_performance" not in self.__dict__:
            return
        getter = getattr(getattr(self, "orch", None), "performance_status", None)
        if not callable(getter):
            return
        try:
            snap = getter(project=self._active_health_project())
        except Exception:
            return
        self._performance_status_cache = snap
        cpu = round(float(snap.get("cpu_percent", 0)))
        # #292: the chip shows RAM *used*, not the governor's internal
        # available_memory_percent. `CPU` right next to it is a used-percent,
        # and every tool the user cross-checks against (Task Manager, htop,
        # Activity Monitor) means used by "RAM" — printing 69 for a box with
        # 31% used read as "nearly full" and, worse, showed a *low* number
        # exactly when memory was about to run out. The tooltip and the
        # dialog keep the available-side value (labelled "Available RAM")
        # because the governor's thresholds are defined on that side.
        ram_available = round(float(snap.get("available_memory_percent", 0)))
        ram = 100 - ram_available
        heavy = int(snap.get("active_heavy_tasks", 0))
        limits = snap.get("resource_limits") or {}
        heavy_limit = int(limits.get("max_heavy_global", 0))
        resource_queue = int(snap.get("queued_resource_tasks", 0))
        spawn_queue = int(snap.get("spawn_queue_depth", 0))
        total_queue = resource_queue + spawn_queue
        overloaded = bool(snap.get("overloaded"))
        state = "OVERLOAD" if overloaded else "OK"
        self._chip_performance.setText(
            f"SYS {state} · CPU {cpu}% · RAM {ram}% · H {heavy}/{heavy_limit or '—'} · Q {total_queue}"
        )
        self._chip_performance.setStyleSheet(self._performance_chip_style(overloaded))
        self._schedule_ram_snapshot()
        by_class = snap.get("active_tasks_by_class") or {}
        browser = int(by_class.get("browser", 0))
        browser_limit = int(limits.get("max_browser_global", 0))
        available_gb = float(snap.get("available_memory_bytes", 0)) / (1024**3)
        total_gb = float(snap.get("total_memory_bytes", 0)) / (1024**3)
        writers = snap.get("writer_queues") or {}
        writer_depth = sum(int(row.get("depth", 0)) for row in writers.values())
        stale_drops = sum(int(row.get("stale_dropped", 0)) for row in writers.values())
        queue_full = sum(int(row.get("queue_full", 0)) for row in writers.values())
        # Issue #195 point 3: surface *why* work is waiting, not just a bare
        # count — pulls the resource governor's per-task denial reason
        # (heavy_project_limit, cpu_high, ...) straight from the snapshot.
        waiting_reasons = sorted(
            {
                str(item.get("reason"))
                for item in snap.get("waiting_tasks", [])
                if item.get("reason")
            }
        )
        resource_queue_line = f"Resource queue: {resource_queue}"
        if waiting_reasons:
            resource_queue_line += f" (waiting: {', '.join(waiting_reasons)})"
        self._chip_performance.setToolTip(
            "System Load: " + state + "\n"
            f"CPU: {cpu}%\nRAM used: {ram}%\n"
            f"Available RAM: {ram_available}% ({available_gb:.1f}/{total_gb:.1f} GiB)\n"
            f"Heavy agents: {heavy}/{heavy_limit or '—'}\n"
            f"Browser agents: {browser}/{browser_limit or '—'}\n"
            f"{resource_queue_line}\nSpawn queue: {spawn_queue}\n"
            f"Writer depth: {writer_depth} · stale drops: {stale_drops} · full: {queue_full}\n"
            f"Duplicate notices prevented: {int(snap.get('duplicate_notices_prevented', 0))}\n"
            f"Main-thread stalls: {int(snap.get('main_thread_stall_count', 0))}\n"
            f"{self._ram_top3_tooltip_line()}\n"
            "Click for the complete live snapshot."
        )

    def _ram_top3_tooltip_line(self) -> str:
        """'RAM top 3 (pane): ...' from the background-worker cache (#364
        lever 6) — empty string (no line) until the first worker pass lands,
        never a synchronous psutil call from this Qt-thread method."""
        snapshot = getattr(self, "_ram_snapshot_cache", None)
        if not snapshot:
            return "RAM top 3 (pane): (sampling…)"
        panes = sorted(
            snapshot.get("panes") or [],
            key=lambda row: int(row.get("total_bytes", 0)),
            reverse=True,
        )[:3]
        if not panes:
            return "RAM top 3 (pane): —"
        parts = [
            f"{row.get('role', '?')} {int(row.get('total_bytes', 0)) / (1024**2):.0f}MB"
            for row in panes
        ]
        return "RAM top 3 (pane): " + " · ".join(parts)

    def _schedule_ram_snapshot(self) -> None:
        """Start one background RAM snapshot, never stacking overlapping
        scans, and no more often than `_RAM_SNAPSHOT_TTL_S` (#364 lever 6)."""
        if "_chip_performance" not in self.__dict__:
            return
        if self.__dict__.get("_ram_snapshot_worker_busy", False):
            return
        cache_at = self.__dict__.get("_ram_snapshot_cache_at", 0.0)
        if time.time() - cache_at < _RAM_SNAPSHOT_TTL_S:
            return
        orch = getattr(self, "orch", None)
        specs_getter = getattr(orch, "pane_ram_specs", None)
        if not callable(specs_getter):
            return
        try:
            pane_specs = specs_getter()
        except Exception:
            return
        self._ram_snapshot_worker_busy = True
        worker = _RamSnapshotWorker(pane_specs, os.getpid())
        worker.signals.finished.connect(self._on_ram_snapshot_ready)
        QThreadPool.globalInstance().start(worker)

    def _on_ram_snapshot_ready(self, snapshot: object) -> None:
        """Qt-thread completion slot: cache worker data only, no psutil."""
        self._ram_snapshot_worker_busy = False
        self._ram_snapshot_cache_at = time.time()
        if isinstance(snapshot, dict):
            self._ram_snapshot_cache = snapshot

    def _show_performance_health_dialog(self) -> None:
        self._refresh_performance_health_chip()
        snap = self._performance_status_cache
        by_class = snap.get("active_tasks_by_class") or {}
        limits = snap.get("resource_limits") or {}
        writers = snap.get("writer_queues") or {}
        writer_depth = sum(int(row.get("depth", 0)) for row in writers.values())
        stale_drops = sum(int(row.get("stale_dropped", 0)) for row in writers.values())
        queue_full = sum(int(row.get("queue_full", 0)) for row in writers.values())
        available_gb = float(snap.get("available_memory_bytes", 0)) / (1024**3)
        total_gb = float(snap.get("total_memory_bytes", 0)) / (1024**3)
        waiting_reasons = sorted(
            {
                str(item.get("reason"))
                for item in snap.get("waiting_tasks", [])
                if item.get("reason")
            }
        )
        resource_queue_line = f"Resource queue: {int(snap.get('queued_resource_tasks', 0))}"
        if waiting_reasons:
            resource_queue_line += f" (waiting: {', '.join(waiting_reasons)})"
        overloaded = bool(snap.get("overloaded"))
        cpu_val = float(snap.get("cpu_percent", 0))
        ram_val = float(snap.get("available_memory_percent", 0))
        cpu_pause = float(limits.get("cpu_pause_percent", 0))
        cpu_resume = float(limits.get("cpu_resume_percent", 0))
        ram_pause = float(limits.get("min_available_ram_percent", 0))
        ram_resume = float(limits.get("resume_ram_percent", 0))
        # #274: label the overload reason from the governor's own snapshot
        # (overload_reason) instead of a blind "cpu_high" fallback — and for
        # the "neither metric is over ITS pause line right now" case, spell
        # out which resume threshold hasn't been met yet, since the hysteresis
        # requires BOTH cpu<=cpu_resume AND ram>=resume_ram to clear.
        reason_labels = {
            "cpu_high": "CPU above pause threshold",
            "memory_low": "RAM below pause threshold",
            "waiting_resume": "waiting to clear resume thresholds",
        }
        if overloaded:
            reason_label = reason_labels.get(str(snap.get("overload_reason") or ""), "")
            load_line = "System Load: OVERLOAD — new heavy work paused"
            if reason_label:
                load_line += f" ({reason_label})"
        else:
            load_line = "System Load: Normal"
        lines = [
            load_line,
            f"CPU: {cpu_val:.1f}%",
            f"Available RAM: {ram_val:.1f}% ({available_gb:.1f}/{total_gb:.1f} GiB)",
            "Thresholds: CPU pause ≥"
            f"{cpu_pause:.0f}% / resume ≤{cpu_resume:.0f}% · "
            f"RAM pause <{ram_pause:.0f}% / resume ≥{ram_resume:.0f}%",
        ]
        if overloaded:
            still_needed = []
            if cpu_val > cpu_resume:
                still_needed.append(f"CPU ≤{cpu_resume:.0f}% (now {cpu_val:.1f}%)")
            if ram_val < ram_resume:
                still_needed.append(f"RAM ≥{ram_resume:.0f}% (now {ram_val:.1f}%)")
            if still_needed:
                lines.append("Needed to resume: " + " · ".join(still_needed))
        lines += [
            f"Heavy agents: {int(snap.get('active_heavy_tasks', 0))}/{limits.get('max_heavy_global', '—')}",
            f"Browser agents: {int(by_class.get('browser', 0))}/{limits.get('max_browser_global', '—')}",
            f"Builds: {int(by_class.get('build', 0))}/{limits.get('max_build_global', '—')}",
            f"Tests: {int(by_class.get('test', 0))}/{limits.get('max_test_global', '—')}",
            resource_queue_line,
            f"Spawn queue: {int(snap.get('spawn_queue_depth', 0))}",
            f"Fan-out queue: {int(snap.get('fanout_queue_depth', 0))}",
            f"Writer depth: {writer_depth} · stale drops: {stale_drops} · queue full: {queue_full}",
            f"Duplicate notices prevented: {int(snap.get('duplicate_notices_prevented', 0))}",
            f"Main-thread stalls: {int(snap.get('main_thread_stall_count', 0))}",
            f"Processes observed: {int(snap.get('process_count', 0))}",
        ]
        QMessageBox.information(self, "สถานะประสิทธิภาพ", "\n".join(lines))

    # ──────────────────────────────────────────────────────────────
    # ⚠ Usage-overage chip
    # ──────────────────────────────────────────────────────────────

    def _refresh_overage_chip(self) -> None:
        """Repaint the ⚠ overage chip from the LimitStore cache for the
        ACTIVE project tab — never triggers a new fetch (LimitStore's own
        background poller, registered per-tab in limit_panel.py, keeps that
        cache warm on its own schedule).

        Uses the same `__dict__`-membership guard as `_refresh_remote_chip`
        so tests exercising a bare `MainWindow.__new__()`
        stub (Qt C++ side never constructed) don't hit the sip `hasattr`
        quirk documented there. Silently hides (never raises) when there's no
        store yet — the 3s boot window before `_init_limit_store` runs — or
        no active project.
        """
        if "_chip_overage" not in self.__dict__:
            return
        store = getattr(self, "_limit_store", None)
        if store is None:
            self._chip_overage.hide()
            return
        from . import user_profile
        from .config import active_project
        from .limit_status import is_in_overage

        proj, _ = active_project()
        if not proj:
            self._chip_overage.hide()
            return
        data = store.get(user_profile.config_dir_for(proj))
        self._chip_overage.setVisible(is_in_overage(data))

    def _refresh_plan_badge(self) -> None:
        """Repaint the read-only plan badge (#505) for the ACTIVE project's
        claude account. Cache-only on the Qt thread: LimitStore's cached
        usage data first (it already carries the account's plan label), then
        this mixin's own per-config-dir probe cache; a cache miss fires ONE
        off-thread `_PlanProbeWorker` — never a credential read here (#488).
        Same `__dict__` guard as `_refresh_overage_chip`."""
        if "_plan_badge" not in self.__dict__:
            return
        from . import user_profile
        from .config import active_project

        try:
            proj, _ = active_project()
        except Exception:
            proj = None
        if not proj:
            self._plan_badge.setText("Plan: —")
            self._plan_badge.setToolTip("ยังไม่มีโปรเจคที่เปิดอยู่")
            return
        account = user_profile.profile_for(proj)
        config_dir = user_profile.config_dir_for(proj)
        key = str(config_dir)

        plan: str | None = None
        store = getattr(self, "_limit_store", None)
        if store is not None:
            data = store.get(config_dir)
            plan = getattr(data, "plan", None)
            if plan == "Unknown":
                plan = None
        if not plan:
            if key in self._plan_badge_cache:
                plan = self._plan_badge_cache[key]
            elif not self._plan_badge_probe_busy:
                self._plan_badge_probe_busy = True
                worker = _PlanProbeWorker(key, is_default=account == "default")
                worker.signals.finished.connect(self._on_plan_probe_done)
                QThreadPool.globalInstance().start(worker)

        self._plan_badge.setText(f"Plan: {plan}" if plan else "Plan: ไม่ทราบ")
        self._plan_badge.setToolTip(
            f"แผนการใช้งานของบัญชี claude '{account}' ที่โปรเจคนี้ใช้\n"
            "อ่านจาก credential ของบัญชี (read-only) — เปลี่ยนบัญชีของโปรเจคได้ที่ Settings → Accounts"
        )

    def _on_plan_probe_done(self, config_dir: str, plan: object) -> None:
        self._plan_badge_probe_busy = False
        self._plan_badge_cache[config_dir] = plan if isinstance(plan, str) else None
        self._refresh_plan_badge()

    # #732: `_update_status` runs every 2s plus on every statusChanged; the
    # periodic repaint re-reads team_preset.json at most this often. Real
    # changes still repaint at once: `teamPresetChanged` and the initial
    # build call with `periodic=False`, and a project switch is detected
    # below before the throttle applies.
    _TEAM_PRESET_CHIP_MIN_INTERVAL_S = 15.0

    def _refresh_team_preset_chip(self, *, periodic: bool = False) -> None:
        """Repaint "ทีม: <preset>" for the ACTIVE project's EFFECTIVE team
        preset (#512) — the per-task override when one is active, else the
        project's standing preset (same resolution `team_preset.current`
        already does). One local-JSON read via `team_preset.snapshot`; the
        periodic `_update_status` path is additionally throttled (#732 — a
        2.9s main-thread stall was traced to this file read every tick)."""
        if "_chip_team_preset" not in self.__dict__:
            return
        from . import team_preset
        from .config import active_project

        try:
            proj, _ = active_project()
        except Exception:
            proj = None
        now = time.monotonic()
        last = self.__dict__.get("_team_preset_chip_last")
        if (
            periodic
            and last is not None
            and last[0] == proj
            and now - last[1] < self._TEAM_PRESET_CHIP_MIN_INTERVAL_S
        ):
            return
        self._team_preset_chip_last = (proj, now)
        if not proj:
            self._chip_team_preset.setText("ตั้งค่า: —")
            self._chip_team_preset.setToolTip("ยังไม่มีโปรเจคที่เปิดอยู่")
            return
        cfg, override, standing = team_preset.snapshot(proj)
        label = team_preset.label(cfg["preset"])
        # No trailing dropdown glyph ("▾" tofus on Inter, 2026-07-24
        # design review #4) — matches the sibling 👥 Team/🤖 Accounts chips'
        # plain-text style; the tooltip below already says "คลิกเพื่อเปลี่ยน".
        self._chip_team_preset.setText(f"ตั้งค่า: {label}")
        tooltip = f"ขนาดทีมของโปรเจคนี้ตอนนี้: {label} — ตรวจงานด้วย: {team_preset.verify_mode(cfg)}"
        if override:
            tooltip += f"\noverride เฉพาะงานนี้ (ค่าโปรเจคจริง: {team_preset.label(standing)})"
        tooltip += "\nคลิกเพื่อเปลี่ยน"
        self._chip_team_preset.setToolTip(tooltip)

    # ──────────────────────────────────────────────────────────────
    # 🌐 Remote chip visibility + state
    # ──────────────────────────────────────────────────────────────

    def _refresh_remote_chip(self) -> None:
        """Repaint the 🌐 Remote chip from live state, or hide it silently
        if the `remote/` bolt-on isn't importable (deleted / broken install
        — B4/separability). Dynamic import only, per the
        remote-bolt-on-isolation import-linter contract.

        Uses a plain `__dict__` membership check rather than `hasattr` —
        this is called from `_boot()`, which some tests exercise on a
        `MainWindow.__new__()` stub whose Qt C++ side was never
        constructed; `hasattr`/`getattr` on a truly absent attribute in
        that state raises `RuntimeError` instead of behaving like a normal
        missing-attribute check (PyQt6/sip quirk), which `__dict__` access
        alone doesn't trigger.
        """
        self._refresh_tunnel_indicator()
        if "_chip_remote" not in self.__dict__:
            return
        import importlib

        try:
            importlib.import_module("agent_takkub.remote")
        except Exception:
            self._chip_remote.hide()
            return

        self._chip_remote.show()
        enabled = getattr(self, "_remote", None) is not None
        self._chip_remote.setText("🌐 Remote ●" if enabled else "🌐 Remote")
        self._chip_remote.setStyleSheet(self._remote_chip_style(enabled))
        self._chip_remote.setToolTip(self._remote_chip_tooltip(enabled))

    def _refresh_tunnel_indicator(self) -> None:
        """Repaint the sidebar's top-left tunnel dot (`project_nav.py`)
        from live `RemoteControl` state — deliberately separate from the
        🌐 Remote status-bar chip (bottom of the window): that chip answers
        "is remote control on", this dot answers "is the tunnel itself
        actually up right now". A friend's fresh-install bug once had the
        named tunnel exit right after start with zero surfacing (fixed via
        `tunnel.py`'s `_verify_named_started` + `RemoteControl.tunnel_error`)
        — this reuses that same state rather than tracking a duplicate copy,
        plus `Tunnel.is_alive` for the (rarer) case of a tunnel dying well
        after a clean start, which `tunnel_error` alone can't catch since
        it's only ever set on the initial `start()` failure path.

        Reads `self.__dict__` (not `getattr`/`hasattr`) for the same reason
        `_refresh_remote_chip` does — tests exercise a bare
        `MainWindow.__new__()` stub whose `tabs` may not exist yet.
        """
        tabs = self.__dict__.get("tabs")
        if tabs is None or not hasattr(tabs, "set_tunnel_status"):
            return
        remote = getattr(self, "_remote", None)
        if remote is None:
            tabs.set_tunnel_status("off", "Tunnel: remote control is off.")
            return
        tunnel = getattr(remote, "_tunnel", None)
        if tunnel is not None and getattr(tunnel, "is_alive", False):
            pid = getattr(tunnel, "pid", None)
            pid_note = f" (pid {pid})" if pid else ""
            tabs.set_tunnel_status(
                "running", f"Tunnel: running{pid_note} — reachable from outside this machine."
            )
            return
        error = getattr(remote, "tunnel_error", None)
        if not error and tunnel is not None:
            # Started fine but the process is gone now — the silent-death
            # case. No fresh tunnel_error was ever set for this path (that
            # field only covers the initial start() failure), so fall back
            # to whatever tail output the named-tunnel drain thread kept.
            detail = (getattr(tunnel, "last_output", "") or "").strip()
            error = f"stopped unexpectedly{': ' + detail if detail else ''}"
        if error:
            tabs.set_tunnel_status("error", f"Tunnel: {error}")
            return
        tabs.set_tunnel_status(
            "off", "Tunnel: not running (remote control is on, no tunnel configured/started)."
        )

    def _refresh_rtk_button(self) -> None:
        """Central rtk toggle UI removed — rtk is forced enabled when binary is present."""
        pass
