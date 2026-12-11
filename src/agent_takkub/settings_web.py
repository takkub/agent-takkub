"""Settings window drawn as HTML (static/ui/settings.html|js) in a QWebEngineView.

The page is only a display layer. The original Qt ``SettingsWindow`` is built
(never shown) as the *model*: values are read from its widgets and written by
driving them, so its own handlers and its Save & Apply transaction stay the
only save path (no second copy of any save logic). Pages are modules under
``settings_web_pages`` (schema / get_values / apply).

Flag: ``TAKKUB_WEB_SETTINGS=0`` keeps the Qt window (default is on, all 8 pages
ported). A page that fails to load / a dead renderer closes the dialog with
``fell_back=True`` and the caller opens the Qt window instead.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QSettings, QSize, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QWidget

from . import cockpit_theme, settings_web_pages
from .web_lock import lock_page

_log = logging.getLogger(__name__)
_HTML = Path(__file__).resolve().parent / "static" / "ui" / "settings.html"


def enabled() -> bool:
    return os.environ.get("TAKKUB_WEB_SETTINGS", "1").strip().lower() in ("1", "true", "yes", "on")


class _Bridge(QObject):
    """Talks to whichever dialog currently holds the pooled view (``_dlg``)."""

    def __init__(self) -> None:
        super().__init__()
        self._dlg: SettingsWebDialog | None = None

    @pyqtSlot()
    def ready(self) -> None:
        if self._dlg is not None:
            self._dlg.push()

    @pyqtSlot(str, str)
    def command(self, name: str, args_json: str) -> None:
        try:
            args = json.loads(args_json) if args_json else {}
        except ValueError:
            args = {}
        # leave the channel callback before anything can open a nested loop
        d = self._dlg
        if d is not None:
            QTimer.singleShot(0, lambda: d.run_command(name, args))


class _Shared:
    """ONE QWebEngineView reused by every Settings window. A view per open left its
    renderer process running (children +1 per open; the ~12th page never loaded)."""

    def __init__(self) -> None:
        self.view = QWebEngineView()
        self.channel = QWebChannel(self.view)
        self.bridge = _Bridge()
        self.channel.registerObject("Settings", self.bridge)
        lock_page(self.view)
        self.view.page().setWebChannel(self.channel)
        self.view.page().setBackgroundColor(QColor(cockpit_theme.GROUND_WINDOW))
        self.dead = False
        self.view.page().renderProcessTerminated.connect(lambda *_a: self._died())

    def _died(self) -> None:
        self.dead = True
        d = self.bridge._dlg
        if d is not None:
            d._fall_back("render process terminated")


_SHARED: list[_Shared] = []


_SIZE_KEY = "settingsweb/size"


def _initial_size(parent: QWidget | None) -> QSize:
    """Last size the owner left it at, else ~88% of the main window."""
    saved = QSettings("agent-takkub", "cockpit").value(_SIZE_KEY)
    if isinstance(saved, QSize) and saved.isValid():
        return saved
    if parent is None:
        return QSize(1180, 760)
    base = parent.window().size()
    return QSize(max(900, int(base.width() * 0.88)), max(600, int(base.height() * 0.88)))


class SettingsWebDialog(QDialog):
    def __init__(self, parent: QWidget | None, project: str | None, initial_view: int) -> None:
        super().__init__(parent)
        from . import settings_window as sw

        self.setWindowTitle("Takkub Cockpit — Settings")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumSize(900, 600)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(_initial_size(parent))
        self.fell_back = False
        self.qt_view: int | None = None  # page to open in the Qt window after a hand-over
        self._project = project
        self._ready = False
        self._error = ""
        self._saved = False

        # the model (the real Qt window, hidden — all handlers live there) takes ~2 s
        # to build, so it is built AFTER the window is on screen showing the
        # skeleton from settings.html (see showEvent / _build_model)
        self._sw = sw
        self._initial_view = initial_view
        self._model: Any = None

        self._page = "general"
        for pid, view_name in settings_web_pages.VIEW_OF.items():
            if getattr(sw, view_name, None) == initial_view:
                self._page = pid

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._lay = lay
        self._shared: _Shared | None
        self._shared = _SHARED.pop() if _SHARED else _Shared()
        self._view = self._shared.view
        self._view.setParent(self)
        lay.addWidget(self._view)
        self._view.show()
        self._shared.bridge._dlg = self
        self._view.loadFinished.connect(self._on_load)
        url = QUrl.fromLocalFile(str(_HTML))
        if cockpit_theme.current_variant() == "light":
            url.setFragment("light")
        self._view.load(url)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._model is None:
            QTimer.singleShot(40, self._build_model)  # let the skeleton paint first

    def _build_model(self) -> None:
        if self._model is not None or self.fell_back:
            return
        self._model = self._sw.SettingsWindow(
            self, project=self._project, initial_view=self._initial_view
        )
        self._model.finished.connect(self._model_finished)
        if self._ready:  # the page was already waiting for its state
            self.push()

    # ── what the caller reads after exec() (same names as SettingsWindow) ──
    @property
    def pending_provider_disabled(self) -> dict[str, bool]:
        return self._model.pending_provider_disabled if self._model else {}

    @property
    def pending_performance_reload(self) -> bool:
        return self._model.pending_performance_reload if self._model else False

    @property
    def pending_team_preset(self) -> str | None:
        return self._model.pending_team_preset if self._model else None

    # ── lifecycle ──────────────────────────────────────────────────────
    def _on_load(self, ok: bool) -> None:
        if not ok:
            self._fall_back("settings.html load failed")
            return
        # the page's QWebChannel handshake can be lost under load (seen 1 in ~30 opens:
        # blank window, ready() never arrives) → reload it once, then give up to Qt
        QTimer.singleShot(6000, self._check_handshake)

    def _check_handshake(self) -> None:
        if self._ready or self.fell_back or self._saved:
            return
        self._reloads = getattr(self, "_reloads", 0) + 1
        if self._reloads > 2:
            self._fall_back("page never became ready")
            return
        _log.warning("settings page not ready after 6 s, reloading (%d)", self._reloads)
        self._view.reload()

    def _fall_back(self, reason: str) -> None:
        if self.fell_back or self._saved:
            return
        _log.error("web settings disabled, opening Qt settings: %s", reason)
        self.fell_back = True
        self.reject()

    def _model_finished(self, code: int) -> None:
        # the model's own Save & Apply ended with accept()
        if code == int(QDialog.DialogCode.Accepted):
            self._saved = True
            self.accept()

    def done(self, r: int) -> None:
        if not self.isMaximized():
            QSettings("agent-takkub", "cockpit").setValue(_SIZE_KEY, self.size())
        try:
            if self._model is not None:
                self._model.close()  # schedules its deleteLater (WA_DeleteOnClose)
        except Exception:
            _log.exception("settings model close failed")
        super().done(r)
        self._release_view()
        self.deleteLater()

    def _release_view(self) -> None:
        sh, self._shared = self._shared, None
        if sh is None:
            return
        try:
            self._view.loadFinished.disconnect(self._on_load)
        except TypeError:
            pass
        sh.bridge._dlg = None
        self._lay.removeWidget(sh.view)
        sh.view.hide()
        sh.view.setParent(None)
        if sh.dead or _SHARED:
            sh.view.deleteLater()
        else:
            sh.view.setUrl(QUrl("about:blank"))  # drop the old page state; next open reloads
            _SHARED.append(sh)

    # ── state ──────────────────────────────────────────────────────────
    def _page_payload(self, pid: str) -> dict[str, Any]:
        mod = settings_web_pages.module_for(pid)
        if mod is None:
            return {"ported": False}
        try:
            return {
                "ported": True,
                "schema": mod.schema(self._model),
                "values": mod.get_values(self._model),
            }
        except Exception as exc:  # a broken page must not take the window down
            _log.exception("settings page %s failed", pid)
            return {"ported": True, "error": str(exc)[:300]}

    def build_state(self) -> dict[str, Any]:
        pages = {}
        ported = {}
        for pid, _l, _s, _m in settings_web_pages.PAGES:
            pages[pid] = self._page_payload(pid)
            ported[pid] = pages[pid].get("ported", False)
        return {
            "theme": cockpit_theme.current_variant(),
            "project": self._project or "",
            "page": self._page,
            "nav": [
                {"id": p, "label": label, "section": sec, "ported": ported[p]}
                for p, label, sec, _m in settings_web_pages.PAGES
            ],
            "pages": pages,
            "error": self._error,
        }

    def push(self, keep_stage: bool = False) -> None:
        if self._shared is None:
            return
        self._ready = True
        if self._model is None:  # still building: _build_model pushes when done
            return
        st = json.dumps(self.build_state(), ensure_ascii=False)
        self._view.page().runJavaScript(f"window.__set({st},{'true' if keep_stage else 'false'})")

    # ── commands from the page ─────────────────────────────────────────
    def run_command(self, name: str, a: dict) -> None:
        if self._model is None and name not in ("close", "page"):
            return  # still loading; the page has nothing to send yet
        try:
            fn = getattr(self, f"cmd_{name}", None)
            if fn is not None:
                fn(a)
        except Exception:
            _log.exception("settings command %s failed", name)
            self._error = f"{name} ล้มเหลว"
            self.push()

    def cmd_close(self, _a: dict) -> None:
        self.reject()

    def cmd_openQt(self, a: dict) -> None:
        """A page not ported yet: hand over to the original window at that page."""
        from . import settings_window as sw

        self.qt_view = getattr(sw, settings_web_pages.VIEW_OF.get(str(a.get("page")), ""), None)
        self._fall_back("page not ported: " + str(a.get("page")))

    def cmd_act(self, a: dict) -> None:
        """A page button / custom control: ``module.act(model, name, args)`` runs the
        original handler, then the page state is re-read (staged edits kept)."""
        mod = settings_web_pages.module_for(str(a.get("page")))
        fn = getattr(mod, "act", None)
        if fn is not None:
            fn(self._model, str(a.get("name")), a.get("args") or {})
        self.push(keep_stage=True)

    def cmd_page(self, a: dict) -> None:
        self._page = str(a.get("id") or "general")

    def cmd_save(self, a: dict) -> None:
        """{changes: {page_id: {field: value}}} — drive the model's widgets (its
        handlers persist), then close as Accepted so the caller applies the
        pending_* it reads from us. A page that stages edits in the model
        (roles / pipeline / tools) additionally runs the model's own Save & Apply."""
        changes = a.get("changes") or {}
        for pid, ch in changes.items():
            mod = settings_web_pages.module_for(pid)
            if mod is not None and ch:
                mod.apply(self._model, ch)
        if any(getattr(settings_web_pages.module_for(p), "STAGED", False) for p in changes):
            self._model._on_save_apply_clicked()  # accepts the model → _model_finished
            return
        self._saved = True
        self.accept()
