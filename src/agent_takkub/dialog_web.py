"""One host for every cockpit dialog drawn as HTML (static/ui/dialog.html|js).

The page is only a display layer: a *schema* (title, blocks, buttons) goes in,
the pressed button id + field values come out. The caller's own handler runs on
the result, so there is no second copy of any logic. ``message_box`` is a
drop-in for the ``QMessageBox`` static helpers (installed once by ``install()``
so every existing call site is covered); ``WebDialog`` is for bespoke dialogs
(blocks: text / field / segmented / radio / progress / rows / list).

Flag ``TAKKUB_WEB_DIALOGS`` (default 1; 0 = Qt). Any
failure (page load, dead renderer, bad schema) falls back to the original Qt
dialog — callers that use ``try_exec`` / the QMessageBox shim never break.

Modality: ``exec()`` is modal exactly like the QMessageBox it replaces, so the
spawn_gate behaviour is unchanged; ``open_nonblocking`` (window-modal-less,
callback) is what a caller should use where the Qt original was not modal.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox, QVBoxLayout, QWidget

from . import cockpit_theme
from .web_lock import lock_page

_log = logging.getLogger(__name__)
_HTML = Path(__file__).resolve().parent / "static" / "ui" / "dialog.html"
_FAILED = False  # one hard failure (renderer dead) → Qt for the rest of the run
_HANDSHAKE_MS = 6000  # ready() not in by then → reload, then Qt
_MAX_RELOADS = 2


def enabled() -> bool:
    if _FAILED:
        return False
    return os.environ.get("TAKKUB_WEB_DIALOGS", "1").strip().lower() in ("1", "true", "yes", "on")


class _Bridge(QObject):
    """Talks to whichever dialog currently holds the pooled view (``dlg``)."""

    def __init__(self) -> None:
        super().__init__()
        self._dlg: WebDialog | None = None
        self.loaded = False

    @pyqtSlot()
    def ready(self) -> None:
        self.loaded = True
        if self._dlg is not None:
            self._dlg._push()

    @pyqtSlot(int)
    def size(self, h: int) -> None:
        if self._dlg is not None:
            self._dlg._fit(h)

    @pyqtSlot()
    def drag(self) -> None:
        w = self._dlg.windowHandle() if self._dlg is not None else None
        if w is not None:
            w.startSystemMove()

    @pyqtSlot(str, str)
    def result(self, button_id: str, values_json: str) -> None:
        try:
            vals = json.loads(values_json) if values_json else {}
        except ValueError:
            vals = {}
        d = self._dlg
        if d is not None:
            QTimer.singleShot(0, lambda: d._finish(button_id, vals))

    @pyqtSlot(str, str)
    def action(self, name: str, args_json: str) -> None:
        try:
            a = json.loads(args_json) if args_json else {}
        except ValueError:
            a = {}
        d = self._dlg
        if d is not None:
            QTimer.singleShot(0, lambda: d._action(name, a))


class _Shared:
    """One QWebEngineView + channel + bridge, reused by every dialog: creating a view
    per dialog exhausted Chromium's renderer-process limit after ~12 dialogs."""

    def __init__(self) -> None:
        self.view = QWebEngineView()
        self.view.setStyleSheet("background: transparent")
        self.channel = QWebChannel(self.view)
        self.bridge = _Bridge()
        self.channel.registerObject("Dialog", self.bridge)
        lock_page(self.view)
        page = self.view.page()
        page.setWebChannel(self.channel)
        # opaque, square window: a translucent frameless one came out with black
        # corners on a real Windows machine
        page.setBackgroundColor(QColor(cockpit_theme.GROUND_WINDOW))
        self.view.load(QUrl.fromLocalFile(str(_HTML)))

    def destroy(self) -> None:
        self.bridge._dlg = None
        self.view.setParent(None)
        self.view.deleteLater()


_POOL: list[_Shared] = []
_POOL_KEEP = 2


def _acquire() -> _Shared:
    return _POOL.pop() if _POOL else _Shared()


class WebDialog(QDialog):
    """schema = {title, width?, blocks:[...], buttons:[{id,text,kind,needs?}],
    default?, cancel?, foot?, left?}. ``button`` / ``values`` hold the result."""

    def __init__(
        self,
        parent: QWidget | None,
        schema: dict[str, Any],
        on_action: Callable[[WebDialog, str, dict], None] | None = None,
        on_finish: Callable[[str, dict], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("cockpitWebDialog")
        self.setWindowTitle(str(schema.get("title") or "Takkub Cockpit"))
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._schema = schema
        self._on_action = on_action
        self._on_finish = on_finish
        self.button = ""
        self.values: dict[str, Any] = {}
        self.failed = False
        self._done = False
        self._dead = False
        w = int(schema.get("width") or 520)
        self.setFixedWidth(w)
        self.resize(w, 220)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._lay = lay
        self._shared = _acquire()
        self._view = self._shared.view
        self._view.setParent(self)
        lay.addWidget(self._view)
        # lay the page out at the real width before it is measured; stay invisible
        # until the height is known (1 s at most, so it can never stay hidden)
        self._view.resize(w, 220)
        self._view.page().setBackgroundColor(QColor(cockpit_theme.GROUND_WINDOW))
        self._view.show()
        self.setWindowOpacity(0.0)
        reveal = QTimer(self)  # dies with the dialog
        reveal.setSingleShot(True)
        reveal.timeout.connect(lambda: self.setWindowOpacity(1.0))
        reveal.start(1000)
        self._shared.bridge._dlg = self
        self._view.loadFinished.connect(self._on_load)
        self._view.page().renderProcessTerminated.connect(self._on_dead)
        self._reloads = 0
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(_HANDSHAKE_MS)
        self._watchdog.timeout.connect(self._check_handshake)
        # Esc for the time the page cannot take it (blank frameless box)
        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc.activated.connect(self.close)
        if self._shared.bridge.loaded:
            self._push()
        else:
            # the QWebChannel handshake can be lost under load: reload, then
            # give up to Qt
            self._watchdog.start()

    def _check_handshake(self) -> None:
        sh = self._shared
        if sh is None or sh.bridge.loaded or self._done:
            self._watchdog.stop()
            return
        self._reloads += 1
        if self._reloads > _MAX_RELOADS:
            self._watchdog.stop()
            self._fail("page never became ready")
            return
        _log.warning("dialog page not ready, reloading (%d)", self._reloads)
        self._view.reload()

    def _on_load(self, ok: bool) -> None:
        if not ok:
            self._fail("dialog.html load failed")

    def _on_dead(self, *_a) -> None:
        self._shared.bridge.loaded = False  # a dead view is never returned to the pool
        self._dead = True
        self._fail("render process terminated")

    def _release(self) -> None:
        sh, self._shared = self._shared, None
        if sh is None:
            return
        for sig, slot in (
            (sh.view.loadFinished, self._on_load),
            (sh.view.page().renderProcessTerminated, self._on_dead),
        ):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass
        sh.bridge._dlg = None
        self._lay.removeWidget(sh.view)
        sh.view.hide()
        sh.view.setParent(None)
        # a view that never finished its handshake would hand the next dialog the
        # same blank page: drop it
        if self._dead or not sh.bridge.loaded or len(_POOL) >= _POOL_KEEP:
            sh.destroy()
        else:
            sh.view.page().runJavaScript("window.__reset&&window.__reset()")
            _POOL.append(sh)

    def done(self, r: int) -> None:
        super().done(r)
        self._release()

    # ── page <-> python ───────────────────────────────────────────────
    def _push(self) -> None:
        self._esc.setEnabled(False)  # the page handles Esc from here on
        st = {"theme": cockpit_theme.current_variant(), "schema": self._schema}
        self._js(f"window.__set({json.dumps(st, ensure_ascii=False)})")

    def _js(self, code: str) -> None:
        if self._shared is not None:
            self._view.page().runJavaScript(code)

    def update_schema(self, patch: dict[str, Any]) -> None:
        """Merge ``patch`` into the schema and re-render (live progress, results)."""
        self._schema.update(patch)
        self._js(f"window.__patch({json.dumps(patch, ensure_ascii=False)})")

    def _fit(self, h: int) -> None:
        h = max(120, min(int(h), 760))
        if h != self.height():
            centre = self.geometry().center()
            self.resize(self.width(), h)
            if self.isVisible():
                g = self.geometry()
                g.moveCenter(centre)
                self.setGeometry(g)
        self.setWindowOpacity(1.0)

    def _action(self, name: str, args: dict) -> None:
        if self._on_action is not None:
            try:
                self._on_action(self, name, args)
            except Exception:
                _log.exception("web dialog action %s failed", name)

    def _finish(self, button_id: str, values: dict) -> None:
        if self._done:
            return
        self._done = True
        self.button, self.values = button_id, values
        if self._on_finish is not None:
            try:
                self._on_finish(button_id, values)
            except Exception:
                _log.exception("web dialog finish handler failed")
        cancel = str(self._schema.get("cancel") or "")
        self.done(
            int(
                QDialog.DialogCode.Rejected
                if button_id in ("", cancel, "close")
                else QDialog.DialogCode.Accepted
            )
        )

    def _fail(self, reason: str) -> None:
        global _FAILED
        if self._done:
            return
        _log.error("web dialogs disabled, falling back to Qt: %s", reason)
        _FAILED = True
        self.failed = True
        self._done = True
        self.reject()

    def keyPressEvent(self, e) -> None:  # window lost page focus: Esc still cancels
        if e.key() == Qt.Key.Key_Escape:
            self._finish(str(self._schema.get("cancel") or ""), {})
            return
        super().keyPressEvent(e)

    def closeEvent(self, e) -> None:
        if not self._done:
            self._finish(str(self._schema.get("cancel") or ""), {})
        super().closeEvent(e)

    # ── showing ───────────────────────────────────────────────────────
    def center_on(self, parent: QWidget | None) -> None:
        p = parent.window() if parent is not None else None
        scr = (p.screen() if p is not None else QApplication.primaryScreen()).availableGeometry()
        base = p.frameGeometry().center() if p is not None and p.isVisible() else scr.center()
        g = self.frameGeometry()
        g.moveCenter(base)
        self.move(g.topLeft())

    def run(self, parent: QWidget | None = None) -> tuple[str, dict]:
        """Modal (same as QMessageBox.exec — spawn_gate unchanged)."""
        self.center_on(parent)
        self.exec()
        return self.button, self.values

    def open_nonblocking(self, parent: QWidget | None = None) -> None:
        """Not modal; ``on_finish`` receives the result. Does not park spawns."""
        self.setModal(False)
        self.center_on(parent)
        self.show()
        self.raise_()
        self.activateWindow()


# ── QMessageBox drop-in ───────────────────────────────────────────────
_SB = QMessageBox.StandardButton
_LABEL = {
    _SB.Ok: "OK",
    _SB.Cancel: "ยกเลิก",
    _SB.Yes: "ใช่",
    _SB.No: "ไม่",
    _SB.Close: "ปิด",
    _SB.Save: "บันทึก",
    _SB.Discard: "ทิ้ง",
    _SB.Apply: "ใช้",
    _SB.Retry: "ลองใหม่",
    _SB.Ignore: "ข้าม",
    _SB.Open: "เปิด",
    _SB.Abort: "ยกเลิก",
    _SB.Reset: "รีเซ็ต",
    _SB.YesToAll: "ใช่ทั้งหมด",
    _SB.NoToAll: "ไม่ทั้งหมด",
    _SB.Help: "ช่วยเหลือ",
}
_ORDER = [
    _SB.Help,
    _SB.Reset,
    _SB.Discard,
    _SB.No,
    _SB.NoToAll,
    _SB.Abort,
    _SB.Ignore,
    _SB.Retry,
    _SB.Cancel,
    _SB.Close,
    _SB.Apply,
    _SB.Open,
    _SB.Save,
    _SB.Ok,
    _SB.YesToAll,
    _SB.Yes,
]
_CANCELISH = (_SB.Cancel, _SB.No, _SB.Close, _SB.Abort, _SB.Discard, _SB.Ignore)
_ICON = {"info": "info", "question": "info", "warning": "warn", "critical": "err"}


def _bid(b: Any) -> str:
    return str(int(getattr(b, "value", b)))


_verb = ""


def confirm_verb(label: str) -> None:
    """The NEXT message box confirms something destructive: its accept button
    reads *label* in the danger style and Cancel is the default. Qt fallback
    keeps the plain box."""
    global _verb
    _verb = label


def _take_verb() -> str:
    global _verb
    label, _verb = _verb, ""
    return label


def message_schema(
    kind: str, title: str, text: str, buttons: Any, default: Any, verb: str = ""
) -> dict[str, Any]:
    flags = int(getattr(buttons, "value", buttons))
    present = [b for b in _ORDER if flags & int(b.value)]
    if not present:
        present = [_SB.Ok]
    # StandardButton and a bare int both compare by value here
    dflt = next((b for b in present if b == default), None)
    if dflt is None:  # Qt default: the first accept-role button (Ok/Yes/Save/…), else last
        dflt = next((b for b in reversed(present) if b not in _CANCELISH), present[-1])
    # Qt's Esc order: Cancel/Abort/Close first, No only when there is none of those
    cancel = next((b for b in (_SB.Cancel, _SB.Abort, _SB.Close, _SB.No) if b in present), None)
    if cancel is None and len(present) == 1:
        cancel = present[0]
    btns = []
    for b in present:
        k = ""
        if b == dflt:
            k = "primary"
            if kind in ("warning", "critical") and b in (_SB.Yes, _SB.Discard):
                k = "danger"
        elif kind in ("warning", "critical") and b in (_SB.Yes, _SB.Discard):
            k = "danger"
        btns.append({"id": _bid(b), "text": _LABEL.get(b, b.name), "kind": k})
    accept = next((b for b in (_SB.Yes, _SB.Ok, _SB.Discard) if b in present), None)
    if verb and accept is not None:
        dflt = cancel if cancel is not None else dflt
        for b, row in zip(present, btns, strict=True):
            row["text"] = verb if b == accept else row["text"]
            row["kind"] = "danger" if b == accept else ""
        kind = "warning"
    return {
        "title": title,
        "icon": _ICON.get(kind, "info"),
        "blocks": [{"type": "text", "text": text}],
        "buttons": btns,
        "default": _bid(dflt),
        "cancel": _bid(cancel) if cancel is not None else "",
    }


def default_buttons(kind: str) -> Any:
    """PyQt6's own default for the static helper of that name."""
    return _SB.Yes | _SB.No if kind == "question" else _SB.Ok


def message_box(parent, kind, title, text, buttons=None, default=_SB.NoButton):
    """-> the pressed ``QMessageBox.StandardButton`` (Qt original on any failure)."""
    if buttons is None:
        buttons = default_buttons(kind)
    schema = message_schema(kind, str(title), str(text), buttons, default, _take_verb())
    dlg = WebDialog(parent, schema)
    bid, _vals = dlg.run(parent)
    dlg.deleteLater()
    if dlg.failed:
        raise RuntimeError("web dialog failed")
    if not bid:
        c = dlg._schema.get("cancel")
        bid = c or dlg._schema["default"]
    return _SB(int(bid))


def exec_box(box: Any) -> Any:
    """``box.exec()`` for a confirm built as an instance, drawn as HTML when the
    web host is on. The accept button's own text is the verb."""
    if enabled() and isinstance(box, QMessageBox):
        accept = box.button(_SB.Ok) or box.button(_SB.Yes)
        if accept is not None:
            confirm_verb(accept.text())
            try:
                return message_box(
                    box.parentWidget(),
                    "warning",
                    box.windowTitle(),
                    box.text(),
                    box.standardButtons(),
                )
            except Exception:
                _log.exception("web confirm failed; using Qt")
    return box.exec()


_orig: dict[str, Callable] = {}


def install() -> bool:
    """Route ``QMessageBox.question/information/warning/critical`` through the web
    host (flag on). The original is called when the host fails. Idempotent."""
    if _orig or not enabled():
        return bool(_orig)

    def wrap(kind: str) -> Callable:
        orig = getattr(QMessageBox, kind)
        _orig[kind] = orig

        def fn(parent, title, text, buttons=None, defaultButton=_SB.NoButton):
            if buttons is None:
                buttons = default_buttons(kind)
            if enabled() and QApplication.instance() is not None:
                try:
                    return message_box(parent, kind, title, text, buttons, defaultButton)
                except Exception:
                    _log.exception("web message box failed; using Qt")
            _take_verb()  # never let a label leak into a later box
            return orig(parent, title, text, buttons, defaultButton)

        return staticmethod(fn)

    for k in ("question", "information", "warning", "critical"):
        setattr(QMessageBox, k, wrap(k))
    return True
