"""Backlog board drawn as HTML (static/ui/backlog.html|js) in a QWebEngineView.

Display layer only. The original ``BacklogDialog`` is built (never shown) as the
*model*: the page's clicks drive its own handlers (``_set_filter`` /
``_on_search_changed`` / ``_on_click`` / ``_quick`` / ``_confirm`` /
``_toggle_order_mode``) and every value shown is read back from the model, so
the dispatch / done / defer / order-mode logic exists once. ``BacklogDialog.exec``
opens this window when ``TAKKUB_WEB_DIALOGS`` is on and falls back to the Qt
window if the page cannot load.

Add-task is a ``WebDialog`` form that calls the same ``orch.backlog_command("add")``
the CLI uses (the Qt window has no add button).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QWidget

from . import backlog, cockpit_theme
from .dialog_web import _HANDSHAKE_MS, _MAX_RELOADS
from .web_lock import lock_page

_log = logging.getLogger(__name__)
_HTML = Path(__file__).resolve().parent / "static" / "ui" / "backlog.html"

# board column of each status (display grouping only; storage keeps the 9 statuses)
_COL = {"doing": "doing", "done": "done", "wont": "done", "cancelled": "done"}


class _Bridge(QObject):
    """Talks to whichever dialog currently holds the pooled view (``_dlg``)."""

    def __init__(self) -> None:
        super().__init__()
        self._dlg: BacklogWebDialog | None = None

    @pyqtSlot()
    def ready(self) -> None:
        if self._dlg is not None:
            self._dlg.on_ready()

    @pyqtSlot(str, str)
    def command(self, name: str, args_json: str) -> None:
        try:
            args = json.loads(args_json) if args_json else {}
        except ValueError:
            args = {}
        # leave the channel callback before a nested modal loop can open
        d = self._dlg
        if d is not None:
            QTimer.singleShot(0, lambda: d.run_command(name, args))


class _Shared:
    """ONE QWebEngineView reused by every Backlog window: a view per open left its
    renderer process running (see ``settings_web._Shared``)."""

    def __init__(self) -> None:
        self.view = QWebEngineView()
        self.channel = QWebChannel(self.view)
        self.bridge = _Bridge()
        self.channel.registerObject("Backlog", self.bridge)
        lock_page(self.view)
        page = self.view.page()
        page.setWebChannel(self.channel)
        page.setBackgroundColor(QColor(cockpit_theme.GROUND_WINDOW))
        self.dead = False
        page.renderProcessTerminated.connect(lambda *_a: self._died())

    def _died(self) -> None:
        self.dead = True
        d = self.bridge._dlg
        if d is not None:
            d._fail("render process terminated")


_SHARED: list[_Shared] = []


class BacklogWebDialog(QDialog):
    def __init__(self, parent: QWidget | None, model) -> None:
        super().__init__(parent)
        self.setWindowTitle(model.windowTitle())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumSize(880, 560)
        w, h = 1200, 780
        scr = self.screen()
        if scr is not None:
            av = scr.availableGeometry()
            w, h = min(w, int(av.width() * 0.9)), min(h, int(av.height() * 0.9))
        self.resize(w, h)
        self.failed = False
        self._m = model
        self._done = False
        # the board shows every status in columns (the Qt window's chip filter is
        # replaced by the columns), so the model lists everything
        model._set_filter("")
        model.finished.connect(self._model_finished)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._lay = lay
        self._shared: _Shared | None = _SHARED.pop() if _SHARED else _Shared()
        self._view = self._shared.view
        self._view.setParent(self)
        lay.addWidget(self._view)
        self._view.show()
        self._shared.bridge._dlg = self
        self._view.loadFinished.connect(self._on_load)
        # the QWebChannel handshake can be lost: reload, then give up to Qt
        self._ready = False
        self._reloads = 0
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(_HANDSHAKE_MS)
        self._watchdog.timeout.connect(self._check_handshake)
        self._watchdog.start()
        self._view.load(QUrl.fromLocalFile(str(_HTML)))
        self._center(parent)

    def _on_load(self, ok: bool) -> None:
        if not ok:
            self._fail("backlog.html load failed")

    def on_ready(self) -> None:
        self._ready = True
        self._watchdog.stop()
        self.push()

    def _check_handshake(self) -> None:
        if self._ready or self._done:
            self._watchdog.stop()
            return
        self._reloads += 1
        if self._reloads > _MAX_RELOADS:
            self._watchdog.stop()
            if self._shared is not None:
                self._shared.dead = True  # never hand a blank view to the next open
            self._fail("page never became ready")
            return
        _log.warning("backlog page not ready, reloading (%d)", self._reloads)
        self._view.reload()

    def done(self, r: int) -> None:
        self._watchdog.stop()
        super().done(r)
        self._release_view()

    def _release_view(self) -> None:
        sh, self._shared = self._shared, None
        if sh is None:
            return
        try:
            sh.view.loadFinished.disconnect(self._on_load)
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

    def _center(self, parent: QWidget | None) -> None:
        p = parent.window() if parent is not None else None
        if p is None or not p.isVisible():
            return
        g = self.frameGeometry()
        g.moveCenter(p.frameGeometry().center())
        self.move(g.topLeft())

    def run(self) -> int:
        return self.exec()

    # ── lifecycle ──────────────────────────────────────────────────────
    def _fail(self, reason: str) -> None:
        if self._done:
            return
        _log.error("web backlog disabled, using Qt: %s", reason)
        self.failed = True
        self._done = True
        self.reject()

    def _model_finished(self, code: int) -> None:  # the model's own _confirm() accepted
        if not self._done:
            self._done = True
            self.done(code)

    # ── state read back from the model ─────────────────────────────────
    def _state(self) -> dict[str, Any]:
        m = self._m
        vis = set()
        for i in range(m._list.count()):
            vis.add(m._list.item(i).data(Qt.ItemDataRole.UserRole))
        from .backlog_dialog import card_age_text, card_subline

        items = []
        for it in m._items:
            iid = str(it.get("id") or "")
            if iid not in vis:
                continue
            st = it.get("status", "")
            sub, sub_reason = card_subline(it)
            sev = (it.get("severity") or "med").lower()
            items.append(
                {
                    "id": iid,
                    "title": it.get("title", ""),
                    "status": st,
                    "status_label": backlog.STATUS_LABELS.get(st, st),
                    "col": "doing" if st == "doing" else _COL.get(st, "wait"),
                    "sev": sev,
                    "customer": it.get("impact") == "customer",
                    "age": card_age_text(it),
                    "sub": sub,
                    "sub_reason": sub_reason,
                    "order": (m._picked.index(iid) + 1)
                    if (m._order_mode and iid in m._picked)
                    else 0,
                }
            )
        cur = m._current_item()
        selected = None
        if cur is not None and str(cur.get("id")) in vis:
            cells = (
                ("ผลกระทบ", m._meta_impact_val, m._cell_impact),
                ("ระยะเวลาในคลัง", m._meta_age_val, m._cell_age),
                ("ที่มา", m._meta_src_val, m._cell_src),
                ("ไฟล์ที่แตะ", m._meta_files_val, m._cell_files),
                ("ผู้รับงาน (ROLE)", m._meta_links_val, m._cell_links),
                ("เหตุผล", m._meta_reason_val, m._cell_reason),
            )
            selected = {
                "id": str(cur.get("id")),
                "meta": [[lbl, w.text()] for lbl, w, cell in cells if not cell.isHidden()],
                "detail": m._detail.toPlainText(),
            }
        pct = round(m._done / m._total * 100) if m._total > 0 else 0
        return {
            "theme": cockpit_theme.current_variant(),
            "project": m._project,
            "done": m._done,
            "total": m._total,
            "pct": pct,
            "order_mode": m._order_mode,
            "pick_label": m._pick_lbl.text(),
            "ok_text": m._btn_ok.text(),
            "ok_enabled": m._btn_ok.isEnabled(),
            "items": items,
            "selected": selected,
        }

    def push(self) -> None:
        st = json.dumps(self._state(), ensure_ascii=False)
        self._view.page().runJavaScript(f"window.__set({st})")

    # ── commands from the page ─────────────────────────────────────────
    def run_command(self, name: str, a: dict) -> None:
        try:
            fn = getattr(self, f"cmd_{name}", None)
            if fn is not None:
                fn(a)
        except Exception:
            _log.exception("backlog command %s failed", name)
        if not self._done:
            self.push()

    def _row(self, item_id: str):
        lst = self._m._list
        for i in range(lst.count()):
            if lst.item(i).data(Qt.ItemDataRole.UserRole) == item_id:
                return lst.item(i)
        return None

    def cmd_close(self, _a: dict) -> None:
        self._done = True
        self.reject()

    def cmd_select(self, a: dict) -> None:
        # same two steps as a click on a Qt card: make it current, then the
        # model's own click handler toggles the pick in order mode
        row = self._row(str(a.get("id")))
        if row is None:
            return
        self._m._list.setCurrentItem(row)
        self._m._on_click(row)

    def cmd_deselect(self, _a: dict) -> None:
        self._m._list.setCurrentItem(None)

    def cmd_search(self, a: dict) -> None:
        self._m._search_input.setText(str(a.get("text") or ""))

    def cmd_order(self, a: dict) -> None:
        self._m._order_cb.setChecked(bool(a.get("on")))

    def cmd_quick(self, a: dict) -> None:
        verb = str(a.get("verb"))
        if verb in ("defer", "done"):
            self._m._quick(verb)

    def cmd_confirm(self, _a: dict) -> None:
        self._m._confirm()

    def cmd_add(self, _a: dict) -> None:
        from .dialog_web import WebDialog

        schema = {
            "title": "เพิ่มงานเข้า Backlog",
            "width": 520,
            "blocks": [
                {
                    "type": "field",
                    "id": "title",
                    "label": "ชื่องาน",
                    "placeholder": "สั้น ๆ ว่าต้องทำอะไร",
                },
                {
                    "type": "field",
                    "id": "detail",
                    "label": "รายละเอียด (ไม่บังคับ)",
                    "placeholder": "บริบท / ข้อสังเกต",
                },
                {
                    "type": "segmented",
                    "id": "severity",
                    "label": "ความสำคัญ",
                    "value": "med",
                    "options": [["low", "LOW"], ["med", "MED"], ["high", "HIGH"]],
                },
                {
                    "type": "segmented",
                    "id": "impact",
                    "label": "ผลกระทบ",
                    "value": "internal",
                    "options": [["internal", "ภายใน"], ["customer", "ลูกค้า"]],
                },
            ],
            "buttons": [
                {"id": "cancel", "text": "ยกเลิก"},
                {"id": "add", "text": "เพิ่มงาน", "kind": "primary"},
            ],
            "default": "add",
            "cancel": "cancel",
        }
        dlg = WebDialog(self, schema)
        btn, vals = dlg.run(self)
        dlg.deleteLater()
        if dlg.failed or btn != "add":
            return
        title = str(vals.get("title") or "").strip()
        if not title:
            return
        m = self._m
        ok, _msg, payload = m._orch.backlog_command(
            "add",
            {
                "title": title,
                "detail": vals.get("detail", ""),
                "source": "owner",
                "impact": vals.get("impact", "internal"),
                "severity": vals.get("severity", "med"),
                "from": "lead",
            },
            project=m._project,
        )
        m._reload(keep_id=(payload or {}).get("id") if ok else None)
