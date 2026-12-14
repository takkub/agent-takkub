"""UserActionsMixin — toolbar/button handlers (refactor round 4, step A).

Extracted from ``MainWindow`` as a mixin. All methods access ``self.*``
attributes (``orch``, ``_status``, ``_btn_pipelines``, ``_limit_store``,
etc.) initialised in ``MainWindow.__init__``.

**Import constraint:** this module MUST NOT import ``app`` or ``cli``.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from . import cockpit_theme
from .config import active_project, list_project_names
from .orchestrator import _log_event


class _DoctorThread(QThread):
    """Run doctor checks (and optional auto-fixes) OFF the Qt main thread.

    ``doctor.run_all_checks()`` chains ~9 subprocess probes (claude/node/npx
    ``--version``, plugin + mcp scans) plus a ``git fetch`` (up to ~8 s on a
    slow/unreachable network). Calling it straight from the 🩺 button slot
    blocked the Qt event loop for that whole duration, freezing the entire
    cockpit. The field symptom "cockpit ดับ" was the user force-killing a UI
    that was wedged here — boot.log's main-thread stack pinned it exactly:
    ``_on_doctor_clicked → run_all_checks → check_version → fetch_remote →
    subprocess.communicate``. Doing the work in this thread keeps the UI live.

    Signals
    -------
    ready(object) — emits ``list[Finding]`` when the checks finish (never raises;
                    emits ``[]`` on unexpected error so the dialog can recover).
    """

    ready: pyqtSignal = pyqtSignal(object)

    def __init__(self, apply_fixes_to: object | None = None, parent=None) -> None:
        super().__init__(parent)
        # When set, run_auto_fixes(these) runs before the re-check (Fix button).
        self._apply_fixes_to = apply_fixes_to

    def run(self) -> None:
        from . import doctor as _doctor

        try:
            if self._apply_fixes_to is not None:
                _doctor.run_auto_fixes(self._apply_fixes_to)
            findings = _doctor.run_all_checks()
        except Exception as e:
            # Surface the crash as a FAIL finding rather than blanking the whole
            # report — a silent findings=[] renders as a clean/healthy env, the
            # exact opposite of the truth. run_all_checks already isolates each
            # check, so this only fires on an unexpected top-level error.
            _log_event("doctor_run_error", error=str(e))
            findings = [
                _doctor.Finding(
                    "doctor",
                    "self-check",
                    _doctor.Status.FAIL,
                    f"diagnostics crashed before completing: {e}",
                )
            ]
        self.ready.emit(findings)


class _PluginInstallThread(QThread):
    """Install a list of recommended plugins OFF the Qt main thread.

    Each install is a ``claude plugin marketplace add`` + ``claude plugin
    install`` (git clone + network) — bounded by per-call timeouts but still
    multi-second, so it must not run on the Qt event loop. Emits ``progress``
    before each plugin and ``done`` with the per-plugin results.

    Signals
    -------
    progress(str)  — human label of the plugin about to install
    done(object)   — list of (RecommendedPlugin, ok: bool, message: str)
    """

    progress: pyqtSignal = pyqtSignal(str)
    done: pyqtSignal = pyqtSignal(object)

    def __init__(self, plugins: list, parent=None) -> None:
        super().__init__(parent)
        self._plugins = plugins

    def run(self) -> None:
        from . import plugin_installer

        results: list = []
        # Add each shared marketplace once up front (claude-plugins-official
        # backs 4 of the 5), then install each plugin without re-adding it. Keep
        # the per-repo result so a failed marketplace add surfaces as ONE clear
        # "marketplace unavailable" per plugin instead of a cryptic install error.
        mp_results = plugin_installer.ensure_marketplaces(self._plugins)
        for p in self._plugins:
            self.progress.emit(p.label)
            mp_ok, mp_msg = mp_results.get(p.marketplace_repo, (True, ""))
            if not mp_ok:
                results.append((p, False, f"marketplace unavailable ({mp_msg})"))
                continue
            try:
                ok, msg = plugin_installer.install_plugin(p, ensure_marketplace=False)
            except Exception as e:  # pragma: no cover - defensive
                ok, msg = False, str(e)
            results.append((p, ok, msg))
        self.done.emit(results)


# Background workers (_DoctorThread / _PluginInstallThread) are held HERE at
# module level, NOT parented to the window. A worker parented to the window gets
# destroyed when the user closes the cockpit mid-run, aborting with "QThread:
# Destroyed while thread is still running" (a hard crash) whenever a check/install
# outlives a short close-time wait. Keeping the only strong ref here means window
# teardown never deletes a running thread; each worker removes itself on
# `finished` (then deleteLater), so the sets stay small.
_DOCTOR_THREADS: set = set()
_PLUGIN_THREADS: set = set()

_DOCTOR_ROW_STATUS = {"ok": "ok", "warn": "warn", "fail": "err"}  # skip/info → no icon


def _doctor_schema(st: dict) -> dict:
    """WebDialog schema for the Doctor window from its state dict (pure).

    st keys: findings, busy, installing, progress[list[str]], notes[list[(ok,label,msg)]],
    has_fixes, missing[int], foot."""
    buttons: list[dict] = []
    blocks: list[dict] = []
    if st["installing"]:
        blocks.append(
            {
                "type": "text",
                "text": "กำลังติดตั้ง plugins (git clone + network อาจใช้ 1–2 นาที) "
                "— เปิดหน้าต่างนี้ค้างไว้จนกว่าผลจะขึ้น",
                "muted": True,
            }
        )
        if st["progress"]:
            blocks.append({"type": "list", "items": st["progress"]})
        blocks.append({"type": "skeleton"})
    elif st["busy"]:
        blocks.append(
            {
                "type": "text",
                "text": "กำลังตรวจ claude / node / npx / plugins / mcps / projects / providers / "
                "hooks / git version — ทำงานเบื้องหลัง cockpit ยังใช้งานได้ตามปกติ",
                "muted": True,
            }
        )
        blocks.append({"type": "skeleton"})
    else:
        rows = []
        counts = {"ok": 0, "warn": 0, "fail": 0}
        for f in st["findings"]:
            key = str(f.status.value)
            if key in counts:
                counts[key] += 1
            detail = f.detail or ""
            if f.fix_hint:
                detail += f"{' · ' if detail else ''}→ fix: {f.fix_hint}"
            rows.append(
                {"status": _DOCTOR_ROW_STATUS.get(key, ""), "name": f.name, "detail": detail}
            )
        blocks.append({"type": "rows", "rows": rows})
        blocks.append(
            {
                "type": "text",
                "muted": True,
                "text": f"{counts['ok']} ผ่าน · {counts['warn']} เตือน · {counts['fail']} ล้มเหลว",
            }
        )
        if st["notes"]:
            blocks.append({"type": "text", "text": "ผลติดตั้ง plugin ล่าสุด", "muted": True})
            blocks.append(
                {
                    "type": "rows",
                    "rows": [
                        {"status": "ok" if ok else "err", "name": label, "detail": msg}
                        for ok, label, msg in st["notes"]
                    ],
                }
            )
        buttons.append(
            {"id": "copy", "text": "คัดลอกรายงาน", "kind": "ghost", "side": "left", "icon": "copy"}
        )
        if st["missing"]:
            buttons.append({"id": "plugins", "text": f"ติดตั้ง plugins ({st['missing']})", "kind": ""})
        if st["has_fixes"]:
            buttons.append({"id": "fix", "text": "Fix", "kind": ""})
        buttons.append({"id": "recheck", "text": "ตรวจใหม่", "kind": "", "icon": "sync"})
    buttons.append({"id": "close", "text": "ปิด", "kind": "primary"})
    return {
        "title": "Cockpit Doctor",
        "width": 640,
        "blocks": blocks,
        "buttons": buttons,
        "default": "close",
        "cancel": "close",
        "foot": st.get("foot", ""),
    }


# 🌐 Remote quick-tunnel mode: how long _apply_remote_config blocks the
# Enable click waiting for cloudflared to print its *.trycloudflare.com URL.
_QUICK_TUNNEL_WAIT_S = 6.0
_QUICK_TUNNEL_POLL_S = 0.2


class UserActionsMixin:
    """Mixin for cockpit toolbar / status-bar button handlers."""

    # ──────────────────────────────────────────────────────────────
    # user-profile menu
    # ──────────────────────────────────────────────────────────────

    def _show_pipelines_menu(self) -> None:
        """Accounts / Provider menu (left-click on 🤖 Accounts).
        Built fresh on every click so user-profile state is always current.
        Menu sections:
          1. per provider that can hold a second account: which account this
             project uses (picking one changes ONLY the account — 2026-09-17,
             it used to also switch Lead to that provider)
          2. "Lead ใช้ provider" submenu — the Lead provider switch
          ─────────────────
          3. Manage Accounts… (opens Settings)
        """
        from PyQt6.QtGui import QAction
        from PyQt6.QtWidgets import QMenu

        from . import accounts_adapter, user_profile
        from .provider_spec import PROVIDER_REGISTRY

        try:
            from .config import active_project as _active_project

            _proj, _ = _active_project()
        except Exception:
            _proj = None

        menu = QMenu(self)

        for prov, spec in PROVIDER_REGISTRY.items():
            profiles = user_profile.profiles_for_provider(prov)
            addable, _hint = accounts_adapter.can_add_account(prov)
            if len(profiles) < 2 and not addable:
                continue  # nothing to pick between

            display = spec.display_name or prov.capitalize()
            cat_act = QAction(f"บัญชี {display} ที่โปรเจคนี้ใช้", self)
            cat_act.setEnabled(False)
            menu.addAction(cat_act)

            current_for_prov = user_profile.profile_for(_proj or "", provider=prov)

            for profile in profiles:
                name = profile["name"]
                act = QAction(f"  {name}", self)
                act.setCheckable(True)
                act.setChecked(name == current_for_prov)
                act.setEnabled(bool(_proj))
                act.triggered.connect(
                    lambda _checked, n=name, p=prov: self._on_account_selected(n, p)
                )
                menu.addAction(act)

            menu.addSeparator()

        if _proj:
            from . import provider_state
            from .provider_config import _provider_available, effective_provider_for

            lead_provider = effective_provider_for("lead", _proj)
            lead_menu = menu.addMenu("Lead ใช้ provider")
            for prov, spec in PROVIDER_REGISTRY.items():
                act = QAction(spec.display_name or prov.capitalize(), self)
                if provider_state.is_disabled(prov):
                    act.setText(f"{act.text()} (ปิดอยู่ใน Settings)")
                    act.setEnabled(False)
                elif _provider_available(prov) is False:
                    act.setText(f"{act.text()} (ยังไม่ได้ติดตั้ง)")
                    act.setEnabled(False)
                act.setCheckable(True)
                act.setChecked(prov == lead_provider)
                act.triggered.connect(
                    lambda _checked, p=prov: self._on_user_changed(
                        user_profile.profile_for(_proj, provider=p), p
                    )
                )
                lead_menu.addAction(act)
            menu.addSeparator()

        act_manage = QAction("⚙️ Manage Accounts…", self)
        act_manage.triggered.connect(self._on_add_user_clicked)
        menu.addAction(act_manage)

        if hasattr(self, "_btn_provider"):
            menu.exec(self._btn_provider.mapToGlobal(self._btn_provider.rect().bottomLeft()))
        else:
            menu.exec(self._btn_pipelines.mapToGlobal(self._btn_pipelines.rect().bottomLeft()))

    # ──────────────────────────────────────────────────────────────
    # broadcast actions (UI review, shell, bug check, doctor)
    # ──────────────────────────────────────────────────────────────

    def _on_team_chip_clicked(self) -> None:
        """👥 Team chip: open the gold/IBM-Plex Settings window straight to
        "Providers & Roles" (design system, 2026-07-10 — fully supersedes the
        old standalone "🔧 Tools" PaneToolsDialog, removed the same day; this
        SettingsWindow is now the single place for MCP/Plugins/Team&Roles
        editing, see settings_window.py's module docstring).
        Right-click on the same chip still reaches user profile switch /
        Add-Remove-user via ``_show_pipelines_menu`` ("Pipeline Settings…"
        used to be the first section there — removed 2026-07-10, redundant
        with this same window's Pipeline Builder / Templates views)."""
        from .settings_window import VIEW_PROVIDERS_ROLES

        self._open_settings_window(VIEW_PROVIDERS_ROLES)

    def _on_team_preset_chip_clicked(self) -> None:
        """👥 team-size chip (#512, the spot #505 freed by making the plan
        badge read-only): a quick-pick menu of the 4 built-in presets
        (solo-lead/pair/full/auto) — writes through `orch.set_team_preset`
        on pick (the project's STANDING preset, same as choosing a card in
        Settings → "ทีม & ตำแหน่ง" and hitting Save & Apply, just one click).
        "custom" needs a roles/checker payload this one-line menu can't
        carry, so it routes to Settings instead of being a 5th choice —
        same reasoning as the CLI's `--team` flag rejecting it."""
        from PyQt6.QtGui import QAction, QActionGroup
        from PyQt6.QtWidgets import QMenu

        from . import team_preset
        from .settings_window import VIEW_PROVIDERS_ROLES

        try:
            proj, _ = active_project()
        except Exception:
            proj = None

        menu = QMenu(self)
        if not proj:
            act = QAction("ยังไม่มีโปรเจคที่เปิดอยู่", self)
            act.setEnabled(False)
            menu.addAction(act)
            menu.exec(
                self._chip_team_preset.mapToGlobal(self._chip_team_preset.rect().bottomLeft())
            )
            return

        standing_id = team_preset.current_preset_id(proj)
        override_id = team_preset.active_override(proj)
        effective_id = override_id or standing_id

        group = QActionGroup(self)
        group.setExclusive(True)
        for pid in team_preset.QUICK_PRESET_IDS:
            label = team_preset.label(pid)
            desc = team_preset.description(pid)
            pane_note = team_preset.pane_note(pid)
            act = QAction(f"{label} — {desc} ({pane_note})", self)
            act.setCheckable(True)
            act.setChecked(pid == effective_id)
            group.addAction(act)
            act.triggered.connect(
                lambda _checked, p=pid, proj_ns=proj: self._on_team_preset_menu_pick(p, proj_ns)
            )
            menu.addAction(act)

        menu.addSeparator()
        act_custom = QAction("ตั้งค่าละเอียด (custom)…", self)
        act_custom.triggered.connect(lambda: self._open_settings_window(VIEW_PROVIDERS_ROLES))
        menu.addAction(act_custom)

        if override_id:
            menu.addSeparator()
            act_note = QAction(
                f"override งานนี้: {team_preset.label(override_id)}"
                f" (ค่าโปรเจค: {team_preset.label(standing_id)})",
                self,
            )
            act_note.setEnabled(False)
            menu.addAction(act_note)
            act_clear = QAction("ล้าง override งานนี้", self)
            act_clear.triggered.connect(
                lambda proj_ns=proj: self._on_team_preset_clear_override(proj_ns)
            )
            menu.addAction(act_clear)

        menu.exec(self._chip_team_preset.mapToGlobal(self._chip_team_preset.rect().bottomLeft()))

    def _on_team_preset_menu_pick(self, preset_id: str, project: str) -> None:
        ok, msg = self.orch.set_team_preset(preset_id, project)
        if not ok:
            self._status.showMessage(f"ตั้งค่าทีมไม่สำเร็จ: {msg}", 6_000)

    def _on_team_preset_clear_override(self, project: str) -> None:
        ok, msg = self.orch.clear_team_preset_override(project)
        if not ok:
            self._status.showMessage(f"ล้าง override ไม่สำเร็จ: {msg}", 6_000)

    def _open_settings_window(self, initial_view: int) -> None:
        """Single choke point every entry point calls (👥 Team chip →
        Providers & Roles, "Add / Remove user…" menu entry → Users tab).
        Resolves ``TAKKUB_SETTINGS_UI`` (feature_flags.resolve()) and routes
        to whichever Settings surface owns *initial_view*: the redesigned
        ``SettingsManagementWindow`` only covers Roles/Skills/MCP/Plugins/
        Providers so far — anything legacy-only (Pipeline Builder/Templates/
        Users/Role Overlap/matrix) still opens the old window directly,
        flag or no flag, so none of those features go missing."""
        from .settings_management import feature_flags
        from .settings_window import VIEW_PROVIDERS_ROLES

        if (
            feature_flags.resolve() is feature_flags.SettingsUI.NEW
            and initial_view == VIEW_PROVIDERS_ROLES
        ):
            self._open_settings_management_window()
            return
        self._open_legacy_settings_window(initial_view)

    def _open_settings_management_window(self) -> None:
        """The redesigned Settings window (gold/IBM-Plex, list-detail CRUD
        shell) — a plain top-level QWidget, not a modal QDialog, so it's kept
        alive on ``self`` to survive past this method returning (nothing
        else would hold a reference and PyQt would garbage-collect + close
        it immediately). "Open legacy settings" inside it (SPEC.md
        "Coexistence") jumps back to the old window at the same landing
        view for anything this window doesn't cover yet."""
        from .settings_management.window import SettingsManagementWindow
        from .settings_window import VIEW_PROVIDERS_ROLES

        win = SettingsManagementWindow()
        win.setWindowFlag(Qt.WindowType.Window, True)
        win.open_legacy_requested = lambda: self._open_legacy_settings_window(VIEW_PROVIDERS_ROLES)
        self._settings_management_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _open_legacy_settings_window(self, initial_view: int) -> None:
        """Open the gold/IBM-Plex legacy Settings window at *initial_view*,
        then apply any staged provider on/off toggle exactly like a
        status-bar chip click would — a provider toggled from a non-default
        landing view (e.g. the user navigates away from Users to Providers &
        Roles mid-visit) still gets applied on Save & Apply."""
        from .provider_state import is_disabled
        from .settings_window import SettingsWindow

        try:
            from .config import active_project as _active_project

            _proj, _ = _active_project()
        except Exception:
            _proj = None

        # #510: snapshot rolesEnabled BEFORE the dialog runs so a role
        # toggled off/on can be diffed after Save & Apply and broadcast to a
        # live Lead — the dialog itself only persists rolesEnabled straight
        # to disk (no pending_* staging like the provider toggle below), so
        # this is the one place able to notice the change without touching
        # the Settings page widget itself.
        from . import pipeline_config as _pipeline_config

        _roles_before = dict(_pipeline_config.load(_proj).get("rolesEnabled", {}))

        dlg = None
        from . import settings_web

        if settings_web.enabled():
            try:
                dlg = settings_web.SettingsWebDialog(self, _proj, initial_view)
                dlg.exec()
                if dlg.fell_back:  # page failed / not ported → the original window
                    if dlg.qt_view is not None:
                        initial_view = dlg.qt_view
                    dlg = None
            except Exception:
                _log_event("web_settings_failed")
                dlg = None
            if dlg is not None and dlg.result() != dlg.DialogCode.Accepted:
                return
        if dlg is None:
            dlg = SettingsWindow(self, project=_proj, initial_view=initial_view)
            if dlg.exec() != dlg.DialogCode.Accepted:
                return
        _roles_after = dict(_pipeline_config.load(_proj).get("rolesEnabled", {}))
        _role_disabled_changes = {
            role: (not enabled)
            for role, enabled in _roles_after.items()
            if _roles_before.get(role, True) != enabled
        }
        if _role_disabled_changes:
            self.orch.notify_roles_changed(_proj, _role_disabled_changes)
        # Same apply pattern as _open_pipeline_settings_dialog: only route
        # providers whose target state differs from disk through
        # orchestrator.toggle_provider (it always broadcasts, so a no-op call
        # would spam Lead panes spuriously).
        errors: list[str] = []
        for provider, target_disabled in dlg.pending_provider_disabled.items():
            if target_disabled != is_disabled(provider):
                ok, msg = self.orch.toggle_provider(provider, target_disabled)
                if not ok:
                    errors.append(msg)
        if dlg.pending_performance_reload:
            self.orch.reload_performance_settings()
            self._status.showMessage("Performance settings applied to live cockpit", 5_000)
        if errors:
            self._status.showMessage("Provider toggle ไม่สำเร็จบางส่วน: " + "; ".join(errors), 8_000)

    def _on_open_shell_clicked(self) -> None:
        """💻 Shell button: spawn (or focus) a plain PowerShell pane.

        Routes through `orch.spawn('shell', ...)` which hits the non-claude
        shell branch added in orchestrator.spawn(). Re-clicking when the
        pane is already alive surfaces it instead of double-spawning —
        orchestrator returns "already running" and we just nudge focus.
        """
        try:
            from .config import active_project as _active_project

            project_name, _ = _active_project()
        except Exception:
            project_name = None

        ok, msg = self.orch.spawn("shell", project=project_name)
        _log_event("ui_open_shell", project=project_name or "", ok=ok, msg=msg)
        if not ok:
            self._status.showMessage(f"💻 Shell: {msg}", 7_000)
            return

        # Focus the freshly-spawned (or already-running) pane so the
        # user's next keystroke lands in the shell, not the Lead.
        tab = self._tab_for_project(project_name) if project_name else self._current_tab()
        if tab is not None:
            pane = tab.teammate_panes.get("shell")
            if pane is not None:
                pane.setFocus()
                try:
                    pane._terminal.setFocus()
                except Exception:
                    pass
        self._status.showMessage(f"💻 {msg}", 5_000)

    def _on_open_pm_clicked(self) -> None:
        """🧭 PM bar (above PROJECTS): open the cross-project PM tab, or go to
        it when it is already open.

        The PM is a registered project (`pm_project.ensure_pm_project`) whose
        Lead pane reads docs/pm/role.md, so opening it is the same path as any
        project tab — and its provider is chosen the same way as a Lead's.
        Its list row is hidden: the PM bar stands in for it (owner: PM must
        not look like a project)."""
        from . import pm_project

        try:
            name = pm_project.ensure_pm_project()
        except Exception as exc:
            _log_event("ui_open_pm_failed", error=str(exc)[:200])
            self._status.showMessage(f"🧭 PM: {exc}", 8_000)
            self._sync_pm_toggle()
            return
        tab = self._tab_for_project(name)
        if tab is not None:
            self.tabs.setCurrentIndex(self.tabs.indexOf(tab))
        else:
            self._open_project_tab(name, make_current=True)
            _log_event("ui_open_pm")
        self._sync_pm_toggle()

    def _on_close_pm_clicked(self) -> None:
        """⏻ on the PM bar: close the PM tab and its session when not in use."""
        from . import pm_project

        ok, msg = self._close_project_tab(pm_project.PM_PROJECT, confirm=False)
        _log_event("ui_close_pm", ok=ok, msg=msg)
        self._status.showMessage("🧭 ปิด PM แล้ว" if ok else f"🧭 PM: {msg}", 5_000)
        self._sync_pm_toggle()

    def _sync_pm_toggle(self) -> None:
        sync = getattr(self.tabs, "_sync_pm_button", None)
        if callable(sync):
            sync()

    def _doctor_web(self) -> bool:
        """Doctor as an HTML dialog (flag TAKKUB_WEB_DIALOGS). Same worker threads
        (`_DoctorThread` / `_PluginInstallThread`) and same doctor/plugin_installer
        calls as the Qt dialog — only the display differs. False → caller uses Qt."""
        from . import dialog_web

        if not dialog_web.enabled():
            return False
        try:
            return self._doctor_web_run(dialog_web)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("web doctor failed; using Qt")
            return False

    def _doctor_web_run(self, dialog_web) -> bool:
        from PyQt6.QtWidgets import QApplication

        from . import doctor as _doctor

        st: dict = {
            "findings": [],
            "busy": True,
            "installing": False,
            "progress": [],
            "notes": [],
            "has_fixes": False,
            "missing": 0,
            "foot": "",
            "closed": False,
        }

        class _DoctorWeb(dialog_web.WebDialog):
            # Only "close" ends the dialog; copy/fix/plugins/recheck keep it open.
            def _finish(self, button_id: str, values: dict) -> None:
                if button_id in ("close", ""):
                    st["closed"] = True
                    super()._finish(button_id, values)
                    return
                if self._on_action is not None:
                    self._on_action(self, button_id, values)

        dlg_ref: list = []

        def _push() -> None:
            if st["closed"] or not dlg_ref:
                return
            try:
                dlg_ref[0].update_schema(_doctor_schema(st))
            except RuntimeError:
                st["closed"] = True

        def _missing() -> list:
            from . import plugin_installer

            try:
                return plugin_installer.missing_plugins()
            except Exception:
                return []

        def _start(apply_fixes_to=None) -> None:
            st["busy"] = True
            st["foot"] = ""
            _push()
            worker = _DoctorThread(apply_fixes_to=apply_fixes_to)
            _DOCTOR_THREADS.add(worker)

            def _on_ready(findings: object) -> None:
                st["findings"] = list(findings)  # type: ignore[call-overload]
                st["busy"] = False
                st["installing"] = False
                st["has_fixes"] = any(f.auto_fix is not None for f in st["findings"])
                st["missing"] = len(_missing())
                if apply_fixes_to is not None:
                    self._status.showMessage("🩺 Auto-fixes applied", 4_000)
                _push()

            worker.ready.connect(_on_ready)
            worker.finished.connect(lambda w=worker: _DOCTOR_THREADS.discard(w))
            worker.finished.connect(worker.deleteLater)
            worker.start()

        def _install_plugins() -> None:
            missing = _missing()
            if not missing:
                return
            st["installing"] = True
            st["busy"] = True
            st["progress"] = [p.label for p in missing]
            st["foot"] = ""
            _push()
            worker = _PluginInstallThread(missing)  # no parent — see _PLUGIN_THREADS
            _PLUGIN_THREADS.add(worker)

            def _prog(label: str) -> None:
                self._status.showMessage(f"🧩 installing {label}…", 4_000)
                st["progress"].append(f"installing {label}…")
                _push()

            def _plugins_done(results_obj: object) -> None:
                results = list(results_obj)  # type: ignore[call-overload]
                ok_n = sum(1 for _p, ok, _m in results if ok)
                st["notes"] = [(ok, p.label, msg) for p, ok, msg in results]
                _log_event("ui_plugin_install", ok=ok_n, total=len(results))
                self._status.showMessage(f"🧩 Plugins: {ok_n}/{len(results)} installed", 6_000)
                _start()  # re-run diagnostics so [plugins] findings refresh

            worker.progress.connect(_prog)
            worker.done.connect(_plugins_done)
            worker.finished.connect(lambda w=worker: _PLUGIN_THREADS.discard(w))
            worker.finished.connect(worker.deleteLater)
            worker.start()

        def _copy() -> None:
            text = _doctor.format_report(st["findings"])
            if st["notes"]:
                text += "\n\n[plugin install — last run]\n" + "\n".join(
                    f"  {'✓' if ok else '✗'} {label} — {msg}" for ok, label, msg in st["notes"]
                )
            QApplication.clipboard().setText(text)
            st["foot"] = "คัดลอกแล้ว"
            _push()

        def _on_action(_dlg, name: str, _args: dict) -> None:
            if st["busy"] and name != "copy":
                return
            if name == "copy":
                _copy()
            elif name == "fix":
                _start(apply_fixes_to=st["findings"])
            elif name == "plugins":
                _install_plugins()
            elif name == "recheck":
                _start()

        self._status.showMessage("🩺 Running diagnostics…", 2_000)
        dlg = _DoctorWeb(self, _doctor_schema(st), on_action=_on_action)
        dlg_ref.append(dlg)
        _start()
        _log_event("ui_doctor_opened")
        dlg.run(self)
        st["closed"] = True
        failed = dlg.failed
        dlg.deleteLater()
        return not failed

    def _on_doctor_clicked(self) -> None:
        """🩺 Doctor button: run environment checks and display a report dialog.

        The checks (`doctor.run_all_checks()`) run in a background `_DoctorThread`
        so the multi-second `git fetch` + subprocess probes never block the Qt
        main thread — see `_DoctorThread` for why that freeze used to read as the
        cockpit "dying". The dialog opens immediately showing a "running" state
        and is populated when the worker emits its findings. A Fix button appears
        when at least one finding has auto_fix set; clicking it runs the fixes +
        re-check on the same background thread.
        """
        from . import doctor as _doctor

        if self._doctor_web():
            return

        self._status.showMessage("🩺 Running diagnostics…", 2_000)

        dlg = QDialog(self)
        dlg.setWindowTitle("🩺 Cockpit Doctor")
        dlg.setMinimumSize(560, 480)
        dlg.resize(640, 540)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        report_view = QPlainTextEdit(dlg)
        report_view.setReadOnly(True)
        report_view.setFont(dlg.font())
        _mono = cockpit_theme.ensure_fonts_loaded()["mono"]
        report_view.setStyleSheet(
            f"QPlainTextEdit {{ background:{cockpit_theme.GROUND_PANEL}; "
            f"color:{cockpit_theme.TEXT_SECONDARY}; "
            f"border:1px solid {cockpit_theme.BORDER_STRONG}; border-radius:4px; padding:6px; "
            f'font-family: "{_mono}"; font-size:12px; }}'
        )
        report_view.setPlainText(
            "🩺 Running diagnostics…\n\n"
            "  checking claude / node / npx / plugins / mcps / projects /\n"
            "  providers / hooks / ready-markers / git version…\n\n"
            "  (running in the background — the cockpit stays responsive)"
        )
        layout.addWidget(report_view, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_fix = QPushButton("Fix", dlg)
        btn_fix.setEnabled(False)
        btn_fix.setToolTip("Running checks…")
        # Primary action → gold (was a green fill — the design system has one
        # primary accent, gold).
        btn_fix.setStyleSheet(
            f"QPushButton {{ background:{cockpit_theme.GOLD_GRAD_BOTTOM}; "
            f"color:{cockpit_theme.GOLD_TEXT_ON}; border:none; "
            "border-radius:5px; padding:4px 14px; font-weight:700; }"
            f"QPushButton:hover {{ background:{cockpit_theme.GOLD_GRAD_TOP}; }}"
            f"QPushButton:disabled {{ background:{cockpit_theme.GROUND_SELECT}; "
            f"color:{cockpit_theme.TEXT_FAINT}; }}"
        )

        # 🧩 Install plugins — the old standalone Plugins button folded into
        # Doctor. Installs any missing recommended dev-team plugins on the same
        # background-thread pattern as everything else here (a `claude plugin
        # install` git-clone must never touch the Qt event loop), then re-runs
        # the checks so the [plugins] findings refresh in place.
        btn_plugins = QPushButton("Install plugins", dlg)
        # Secondary action → bordered secondary treatment (was a blue #2563eb
        # fill competing with the primary button).
        btn_plugins.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{cockpit_theme.TEXT_SECONDARY}; "
            f"border:1px solid {cockpit_theme.BORDER_STRONG}; "
            "border-radius:5px; padding:4px 14px; font-weight:600; }"
            f"QPushButton:hover {{ background:rgba(255,255,255,0.05); "
            f"color:{cockpit_theme.TEXT_PRIMARY}; }}"
            f"QPushButton:disabled {{ background:{cockpit_theme.GROUND_SELECT}; "
            f"color:{cockpit_theme.TEXT_FAINT}; }}"
        )

        def _refresh_plugins_btn() -> None:
            """Label the plugins button with the live missing-count (disk scan,
            main-thread-safe). No missing → disabled 'Plugins ✓'."""
            from . import plugin_installer

            try:
                missing = plugin_installer.missing_plugins()
            except Exception:
                missing = []
            if missing:
                btn_plugins.setEnabled(True)
                btn_plugins.setText(f"Install plugins ({len(missing)})")
                btn_plugins.setToolTip(
                    "Install the missing recommended dev-team plugins:\n  "
                    + "\n  ".join(p.label for p in missing)
                    + "\n(restart cockpit for panes to pick them up)"
                )
            else:
                btn_plugins.setEnabled(False)
                btn_plugins.setText("Plugins ✓")
                btn_plugins.setToolTip("All recommended dev-team plugins are installed.")

        # Per-plugin install results, shown inside the dialog. The status-bar
        # toast alone proved invisible in the field: the doctor dialog covers
        # the main window's status bar, so a user who clicks Install sees only
        # a grayed button for the 15s–2min git clone and reads it as "dead"
        # (then closes the app, killing the install mid-clone).
        plugin_notes: list[str] = []

        def _install_plugins() -> None:
            from . import plugin_installer

            try:
                missing = plugin_installer.missing_plugins()
            except Exception:
                missing = []
            if not missing:
                _refresh_plugins_btn()
                return
            btn_plugins.setEnabled(False)
            btn_plugins.setText("Installing…")
            report_view.setPlainText(
                "🧩 Installing recommended plugins…\n\n  "
                + "\n  ".join(f"· {p.label}" for p in missing)
                + "\n\n  (git clone + network — may take 1–2 minutes;\n"
                "   keep this dialog open until results appear)"
            )
            worker = _PluginInstallThread(missing)  # no parent — see _PLUGIN_THREADS
            _PLUGIN_THREADS.add(worker)

            def _prog(label: str) -> None:
                try:
                    self._status.showMessage(f"🧩 installing {label}…", 4_000)
                    report_view.appendPlainText(f"\n  → installing {label}…")
                except RuntimeError:
                    pass

            def _plugins_done(results: object) -> None:
                try:
                    ok_n = sum(1 for _p, ok, _m in results if ok)
                    plugin_notes.clear()
                    plugin_notes.extend(
                        f"  {'✓' if ok else '✗'} {p.label} — {msg}" for p, ok, msg in results
                    )
                    _log_event("ui_plugin_install", ok=ok_n, total=len(results))
                    self._status.showMessage(f"🧩 Plugins: {ok_n}/{len(results)} installed", 6_000)
                    report_view.setPlainText(
                        f"🧩 Plugin install finished — {ok_n}/{len(results)} ok\n\n"
                        + "\n".join(plugin_notes)
                        + "\n\n🩺 Re-running diagnostics…"
                    )
                    _refresh_plugins_btn()
                    _start()  # re-run diagnostics so [plugins] findings refresh
                except RuntimeError:
                    pass

            worker.progress.connect(_prog)
            worker.done.connect(_plugins_done)
            worker.finished.connect(lambda w=worker: _PLUGIN_THREADS.discard(w))
            worker.finished.connect(worker.deleteLater)
            worker.start()

        btn_plugins.clicked.connect(_install_plugins)

        # Track the running worker so it isn't garbage-collected mid-run and so a
        # Workers are held in a MODULE-LEVEL set (not parented to the window) so
        # closing the cockpit while a check runs can't destroy a live QThread —
        # see _DOCTOR_THREADS. Each removes itself on `finished`.
        def _start(apply_fixes_to=None) -> None:
            btn_fix.setEnabled(False)
            btn_fix.setToolTip("Running checks…")
            worker = _DoctorThread(apply_fixes_to=apply_fixes_to)
            _DOCTOR_THREADS.add(worker)

            def _on_ready(findings: object) -> None:
                # The dialog may have been closed while the worker ran; guard the
                # C++-object access so a late signal can't raise in the slot.
                try:
                    report_view.setPlainText(_doctor.format_report(findings))
                    if plugin_notes:
                        report_view.appendPlainText(
                            "\n[plugin install — last run]\n" + "\n".join(plugin_notes)
                        )
                    has_fixes = any(f.auto_fix is not None for f in findings)
                    btn_fix.setEnabled(has_fixes)
                    btn_fix.setToolTip(
                        "Run auto-fixes for all fixable findings."
                        if has_fixes
                        else "No auto-fixable findings in this report."
                    )
                    # Rebind Fix to operate on the freshest findings.
                    try:
                        btn_fix.clicked.disconnect()
                    except (TypeError, RuntimeError):
                        pass
                    btn_fix.clicked.connect(lambda: _start(apply_fixes_to=findings))
                    if apply_fixes_to is not None:
                        self._status.showMessage("🩺 Auto-fixes applied", 4_000)
                except RuntimeError:
                    pass

            worker.ready.connect(_on_ready)
            worker.finished.connect(lambda w=worker: _DOCTOR_THREADS.discard(w))
            worker.finished.connect(worker.deleteLater)
            worker.start()

        _start()
        _refresh_plugins_btn()

        btn_close = QPushButton("Close", dlg)
        btn_close.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{cockpit_theme.TEXT_MUTED}; "
            f"border:1px solid {cockpit_theme.BORDER_STRONG}; border-radius:5px; "
            "padding:4px 14px; }"
            f"QPushButton:hover {{ background:{cockpit_theme.GROUND_SELECT}; "
            f"color:{cockpit_theme.TEXT_SECONDARY}; }}"
        )
        btn_close.clicked.connect(dlg.accept)

        btn_row.addStretch()
        btn_row.addWidget(btn_plugins)
        btn_row.addWidget(btn_fix)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        _log_event("ui_doctor_opened")
        dlg.exec()

    # ──────────────────────────────────────────────────────────────
    # 🌐 Remote chip: settings dialog + live enable/disable
    # ──────────────────────────────────────────────────────────────

    def _on_remote_chip_clicked(self) -> None:
        """🌐 Remote chip: open the phone-pairing settings dialog.

        Dynamic import only (import-linter's remote-bolt-on-isolation
        contract, pyproject.toml) — a deleted `remote/` package degrades
        this to a status-bar message instead of an ImportError.
        """
        import importlib

        try:
            _dialog_mod = importlib.import_module("agent_takkub.remote.settings_dialog")
            _config_mod = importlib.import_module("agent_takkub.remote.config")
        except ModuleNotFoundError:
            self._status.showMessage("Remote control unavailable — remote/ package not found", 4000)
            self._refresh_remote_chip()
            return

        existing = getattr(self, "_remote_settings_dialog", None)
        if existing is not None:
            existing.raise_()
            existing.activateWindow()
            return
        dlg = _dialog_mod.RemoteSettingsDialog(
            self,
            is_live=getattr(self, "_remote", None) is not None,
            current=_config_mod.RemoteConfig.load(),
            on_apply=self._apply_remote_config,
            on_logout_all=self._logout_all_remote_sessions,
            on_stop_tunnel=self._stop_remote_tunnel_only,
        )
        self._remote_settings_dialog = dlg

        # #1066: modeless on purpose. exec() made it Qt's activeModalWidget,
        # which closes the ConPTY spawn gate (spawn_gate layer 1) — a dialog
        # left open parked every assign/spawn silently for 30+ min.
        def _closed(_result: int = 0) -> None:
            self._remote_settings_dialog = None
            self._refresh_remote_chip()

        dlg.finished.connect(_closed)
        dlg.show()

    def _on_remote_auto_suspended(self) -> None:
        """#252: `RemoteControl`'s idle watchdog already tore its own server
        down by the time this fires — this just drops MainWindow's now-dead
        `self._remote` handle and repaints the 🌐 chip so the UI stops
        claiming remote control is live. `config.enabled` was deliberately
        left untouched on disk (see `_check_idle_expire`'s docstring), so
        nothing here needs to persist anything — the next boot (or manual
        Enable) picks remote control back up on its own."""
        self._remote = None
        self._refresh_remote_chip()
        self._status.showMessage(
            "🌐 Remote control auto-suspended (idle) — back on next launch", 6000
        )

    def _stop_remote_tunnel_only(self) -> None:
        """#197 item 5: `RemoteSettingsDialog`'s "Stop tunnel only" button —
        kills just the tunnel subprocess, keeps the HTTP server/notifier
        live. Injected the same way `_apply_remote_config` is."""
        remote = getattr(self, "_remote", None)
        if remote is not None:
            remote.stop_tunnel_only()
        self._refresh_remote_chip()

    def _poll_remote_public_url(self, tunnel_obj, remote_obj) -> None:
        """Poll a quick tunnel without blocking Qt's event loop."""
        old_timer = getattr(self, "_remote_url_poll_timer", None)
        if old_timer is not None:
            old_timer.stop()

        timer = QTimer()
        timer.setInterval(int(_QUICK_TUNNEL_POLL_S * 1000))
        max_attempts = max(1, int(_QUICK_TUNNEL_WAIT_S / _QUICK_TUNNEL_POLL_S))
        attempts = 0

        def _poll() -> None:
            nonlocal attempts
            attempts += 1
            if getattr(self, "_remote", None) is not remote_obj:
                timer.stop()
                return
            public_url = tunnel_obj.captured_url
            if public_url:
                remote_obj.config.public_url = public_url
                remote_obj.config.save()
                dialog = getattr(self, "_remote_settings_dialog", None)
                if dialog is not None and hasattr(dialog, "_render_state"):
                    dialog._render_state(pairing_url=remote_obj.config.pairing_url())
                timer.stop()
            elif attempts >= max_attempts:
                timer.stop()

        timer.timeout.connect(_poll)
        self._remote_url_poll_timer = timer
        timer.start()

    def _warn_reports_need_relink(self) -> None:
        """Record affected report links when Remote is disabled.

        Disabling Remote must not inject notices into running agents.
        Counts only; never logs the pairing secret.
        """
        try:
            import importlib

            reports_mod = importlib.import_module("agent_takkub.remote.reports")
            affected = sum(
                1
                for name in list_project_names()
                for r in reports_mod.list_shares(name)
                if reports_mod.is_active(r)
            )
        except Exception:
            return
        if not affected:
            return
        _log_event("remote_secret_rotated", reports_affected=affected)

    def _apply_remote_config(self, config, enable: bool) -> tuple[bool, str, str]:
        """Enable/disable the live remote-control server. Injected into
        `RemoteSettingsDialog` as `on_apply` so `remote/` never needs to
        import (or even know the shape of) MainWindow. Dynamic import only,
        same contract as `_on_remote_chip_clicked`.

        Re-enabling while already live (or flipping settings) always stops
        the old handle first, then starts fresh from whatever was just
        saved to disk — `RemoteControl.maybe_start` reloads config from
        disk rather than trusting the `config` argument directly.
        """
        import importlib

        try:
            _remote_mod = importlib.import_module("agent_takkub.remote")
        except ModuleNotFoundError:
            return False, "remote/ package not found", ""

        old = getattr(self, "_remote", None)
        if old is not None:
            old.stop()
            self._remote = None

        if not enable:
            try:
                _config_mod = importlib.import_module("agent_takkub.remote.config")
                _session_store_mod = importlib.import_module("agent_takkub.remote.session_store")
                cfg = _config_mod.RemoteConfig.load()
                cfg.enabled = False
                # #260: a user-clicked Disable is a revocation boundary, not
                # an idle pause. Removing both halves of the pairing identity
                # makes the lost/stolen phone's old URL permanently useless;
                # `_start()` mints a new pair on the next Enable. The idle
                # watchdog never enters this branch, so #252's restart-without-
                # re-pair behavior remains intact.
                cfg.secret_path = ""
                cfg.token = ""
                cfg.save()
                # #196 requirement 3: disabling remote invalidates every
                # session outright and immediately, rather than leaning on
                # the fingerprint mismatch a later re-enable would produce
                # anyway (see session_store.py's module docstring) — "ปิด
                # remote" is its own explicit invalidation trigger.
                _session_store_mod.clear()
                self._warn_reports_need_relink()
            except ModuleNotFoundError:
                pass
            return True, "", ""

        config.enabled = True
        config.save()
        self._remote = _remote_mod.RemoteControl.maybe_start(
            self.orch, on_auto_suspend=self._on_remote_auto_suspended
        )
        if self._remote is None:
            return False, "Failed to start the remote server — check logs.", ""

        # A tunnel was requested (named/quick/ngrok, per `RemoteControl._start`'s
        # own gate) but never came up — e.g. a `credentials_json` that doesn't
        # exist on this machine (a `remote.json` copied from another install),
        # a bad/expired cert, cloudflared not on PATH. `self._remote._tunnel`
        # being None here already means `RemoteControl._start()` swallowed a
        # `TunnelError` — surface the real reason instead of handing back a
        # pairing URL that will never actually connect (#fresh-install-guard).
        tunnel_cfg = self._remote.config.tunnel
        tunnel_requested = self._remote.config.auto_start_tunnel and (
            tunnel_cfg.type in ("quick", "ngrok") or tunnel_cfg.credentials_json
        )
        if tunnel_requested and self._remote._tunnel is None:
            reason = getattr(self._remote, "tunnel_error", None) or "unknown error — check logs"
            self._remote.stop()
            self._remote = None
            return (
                False,
                f"The tunnel couldn't start ({reason}). Fix the credentials/domain in "
                "🌐 Remote settings, or switch to Quick tunnel (no domain/credentials "
                "needed) for a public URL that works right away.",
                "",
            )

        # Quick-tunnel (cloudflared) and ngrok-random mode: the public URL
        # isn't known until the provider prints it, a second or two after
        # start(). ngrok-fixed already knows its URL upfront (set at
        # build_config time) so it's excluded here — `captured_url` is
        # already non-None for it and this loop would just no-op anyway.
        tunnel_obj = getattr(self._remote, "_tunnel", None)
        tunnel_cfg = self._remote.config.tunnel
        needs_url_scrape = tunnel_cfg.type == "quick" or (
            tunnel_cfg.type == "ngrok" and tunnel_cfg.url_mode == "random"
        )
        if tunnel_obj is not None and needs_url_scrape:
            if tunnel_obj.captured_url:
                self._remote.config.public_url = tunnel_obj.captured_url
                self._remote.config.save()
            else:
                self._poll_remote_public_url(tunnel_obj, self._remote)

        warning = self._remote_start_warning(self._remote, probe_public=not needs_url_scrape)
        return True, warning, self._remote.config.pairing_url()

    def _remote_start_warning(self, remote_obj, *, probe_public: bool) -> str:
        """#193: collect `RemoteControl._start()`'s non-fatal diagnostics
        (port fallback, stale ingress hostname, failed loopback probe) plus,
        when the public URL is already known (named-tunnel/ngrok-fixed —
        `probe_public=False` skips it for quick/ngrok-random, whose URL
        isn't captured yet), a real probe THROUGH the tunnel edge — into one
        message for the Settings dialog to show next to a pairing URL that
        DID come up but may not actually work. Never blocks longer than the
        public probe's own timeout; never raises."""
        notes = [
            n
            for n in (
                getattr(remote_obj, "port_conflict_note", None),
                getattr(remote_obj, "hostname_mismatch_note", None),
                getattr(remote_obj, "local_probe_note", None),
            )
            # isinstance guard, not just truthiness: a test double (MagicMock)
            # without these attrs explicitly set returns a truthy Mock, not a
            # real string — must not leak into the joined message.
            if isinstance(n, str) and n
        ]
        public_url = getattr(remote_obj.config, "public_url", None)
        secret_path = getattr(remote_obj.config, "secret_path", None)
        if (
            probe_public
            and isinstance(public_url, str)
            and public_url
            and isinstance(secret_path, str)
            and secret_path
        ):
            try:
                import importlib

                diagnostics = importlib.import_module("agent_takkub.remote.diagnostics")
                ok, detail = diagnostics.probe_public(public_url, secret_path)
                if not ok:
                    notes.append(f"Could not verify the public URL is reachable yet: {detail}")
            except ModuleNotFoundError:
                pass
        return "\n".join(notes)

    def _logout_all_remote_sessions(self) -> None:
        """ "Log out all devices" (#196 requirement 4), wired into
        `RemoteSettingsDialog` the same way `_apply_remote_config` is.
        Clears the live server's in-memory sessions when the server is
        actually running (so already-connected phones are cut off on their
        very next request, not just after a restart), and always clears the
        on-disk store either way."""
        import importlib

        remote = getattr(self, "_remote", None)
        server = getattr(remote, "_server", None)
        if server is not None:
            server.auth.logout_all_sessions()
            return
        try:
            _session_store_mod = importlib.import_module("agent_takkub.remote.session_store")
        except ModuleNotFoundError:
            return
        _session_store_mod.clear()

    # ──────────────────────────────────────────────────────────────
    # per-project user profile selector (accessed via 👥 Team chip's right-click menu)
    # ──────────────────────────────────────────────────────────────

    def _on_account_selected(self, name: str, provider: str) -> None:
        """Pick which *provider* account the active project uses — nothing
        else (Lead's provider stays as is). Panes already running on that
        provider still hold the old login, so they are restarted: Lead via
        the normal restart when Lead itself runs *provider*, otherwise only
        the teammate panes on *provider* are closed (the next assign spawns
        them with the new account)."""
        if not name:
            return
        project = active_project()[0] or ""
        if not project:
            return
        from . import user_profile
        from .provider_config import effective_provider_for

        provider = user_profile.normalize_provider(provider)
        if user_profile.profile_for(project, provider=provider) == name:
            return
        lead_on_provider = effective_provider_for("lead", project) == provider
        panes = self.orch._project_panes(project)
        teammates = [
            role
            for role, pane in panes.items()
            if role != "lead"
            and getattr(getattr(pane, "model", None), "provider_name", None) == provider
        ]
        if lead_on_provider:
            effect = "Lead และทุก pane ของโปรเจคนี้จะเริ่มใหม่"
        elif teammates:
            effect = f"pane ที่ใช้ {provider} ({', '.join(teammates)}) จะถูกปิด แล้วเปิดใหม่ตอนสั่งงานครั้งถัดไป"
        else:
            effect = f"pane {provider} ที่เปิดหลังจากนี้จะใช้บัญชีนี้"
        from . import dialog_web

        dialog_web.confirm_verb("เปลี่ยนบัญชี")
        confirm = QMessageBox.question(
            self,
            "เปลี่ยนบัญชี",
            f"ให้ '{project}' ใช้บัญชี {provider} '{name}'?\n\n{effect}",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Ok,
        )
        if confirm != QMessageBox.StandardButton.Ok:
            return
        old_cd = user_profile.config_dir_for(project)
        try:
            user_profile.set_profile(project, name, provider=provider)
        except ValueError as exc:
            QMessageBox.warning(self, "เปลี่ยนบัญชีไม่สำเร็จ", str(exc))
            return
        if provider == "claude" and self._limit_store is not None:
            new_cd = user_profile.config_dir_for(project)
            if old_cd.resolve() != new_cd.resolve():
                self._limit_store.unregister(old_cd)
                self._limit_store.register(new_cd)
            self._refresh_limit_label(self._limit_store.get(new_cd))
        self._status.showMessage(f"{project} → บัญชี {provider}/{name}", 6_000)
        if lead_on_provider:
            self._restart_lead_for_active_project()
            return
        for role in teammates:
            self.orch.close(role, project=project, reason="account_switch")

    def _on_user_changed(self, name: str, provider: str = "claude") -> None:
        """Switch Lead's provider/account and restart the Lead pane only (#987)."""
        if not name:
            return
        project = active_project()[0] or ""
        if not project:
            return
        from . import provider_config, user_profile

        provider = user_profile.normalize_provider(provider)
        old_provider = provider_config.provider_for("lead", project)
        old_name = user_profile.profile_for(project, provider=provider)
        old_cd = user_profile.config_dir_for(project)
        lead = self.orch._project_panes(project).get("lead")
        live_provider = getattr(getattr(lead, "model", None), "provider_name", None)
        changed = (
            old_provider != provider
            or old_name != name
            or (isinstance(live_provider, str) and live_provider != provider)
        )
        if not changed:
            return

        from . import dialog_web

        dialog_web.confirm_verb("สลับบัญชี")
        confirm = QMessageBox.question(
            self,
            "สลับบัญชี provider",
            f"สลับ Lead ของ '{project}' ไปใช้บัญชี {provider.capitalize()} '{name}'?\n\n"
            "รีสตาร์ทเฉพาะ pane ของ Lead ด้วย provider/บัญชีใหม่ — "
            "pane ของทีมทำงานต่อและรายงานกลับ Lead ตัวใหม่",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Ok,
        )
        if confirm != QMessageBox.StandardButton.Ok:
            return

        try:
            user_profile.set_profile(project, name, provider=provider)
            user_profile.set_default_provider(project, provider)
            provider_config.save_role_overrides({"lead": provider}, project, scope=["lead"])
        except ValueError as exc:
            QMessageBox.warning(self, "สลับบัญชีไม่สำเร็จ", str(exc))
            return

        new_cd = user_profile.config_dir_for(project)
        config_changed = old_cd.resolve() != new_cd.resolve()

        if self._limit_store is not None:
            if config_changed:
                self._limit_store.unregister(old_cd)
                self._limit_store.register(new_cd)
            self._refresh_limit_label(self._limit_store.get(new_cd))

        self._status.showMessage(
            f"switching {project} → {provider}/{name} · restarting Lead…", 6_000
        )
        self._restart_only_lead_for_active_project()

    def _on_add_user_clicked(self) -> None:
        """ "Add / Remove user…" right-click menu entry: jump straight to the
        Settings window's Users tab (2026-07-11) — same not-a-popup pattern
        as the "+ New Role" button's ``_goto_view(VIEW_NEW_ROLE)``, just
        entered from outside an already-open window instead of from within
        one. Supersedes the old standalone ``open_user_profiles_dialog``
        modal QDialog (removed the same day — its Profiles/Claude Auth
        content now lives in ``settings_window.SettingsWindow``'s Users
        view)."""
        from .settings_window import VIEW_USERS

        self._open_settings_window(VIEW_USERS)
