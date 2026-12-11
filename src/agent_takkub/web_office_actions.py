"""What the 3D office can ask the cockpit to do, plus its picture-in-picture view.

Every action goes through a handler the chrome already uses (``orch.send``,
project/view switching); nothing here writes to a PTY."""

from __future__ import annotations

import base64
import binascii
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QRect, QTimer, QUrl
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWidgets import QWidget

from . import bg_pool, web_office
from .dialog_web import _HANDSHAKE_MS, _MAX_RELOADS
from .web_lock import lock_page

_log = logging.getLogger(__name__)
_PIP_HTML = Path(__file__).resolve().parent / "static" / "ui" / "pip.html"
_SAY_MAX = 1000
_PHOTO_MAX = 16 * 1024 * 1024
PIP_W, PIP_H, _PIP_GAP = 320, 200, 8


def pip_rect(area: QRect, corner: int) -> QRect:
    """The small view inside *area*; corners 0..3 = TL, TR, BL, BR."""
    w = min(PIP_W, area.width() - 2 * _PIP_GAP)
    h = min(PIP_H, area.height() - 2 * _PIP_GAP)
    x = area.right() + 1 - _PIP_GAP - w if corner in (1, 3) else area.left() + _PIP_GAP
    y = area.bottom() + 1 - _PIP_GAP - h if corner in (2, 3) else area.top() + _PIP_GAP
    return QRect(x, y, w, h)


class OfficePip:
    """A second, small web view of the office floating over the terminal.

    A mask never clips the terminal's QQuickWidget, so the page cannot show
    through it; a sibling raised above it can. It exists only while the view
    mode is ``pip``."""

    def __init__(self, parent: QWidget, bridge: Any, on_dead: Any) -> None:
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        self.view = QWebEngineView(parent)
        self._channel = QWebChannel(self.view)
        self._channel.registerObject("Cockpit", bridge)
        lock_page(self.view)
        self.view.page().setWebChannel(self._channel)
        self._ready = False
        self._data = ""
        self._on_dead = on_dead
        self._reloads = 0
        self.view.page().renderProcessTerminated.connect(
            lambda *_a: on_dead(self, "render process terminated")
        )
        self._watchdog = QTimer(self.view)  # stops on the page's `pipReady`
        self._watchdog.setInterval(_HANDSHAKE_MS)
        self._watchdog.timeout.connect(self._check_handshake)
        self._watchdog.start()
        self.view.loadFinished.connect(self._loaded)
        self.view.load(QUrl.fromLocalFile(str(_PIP_HTML)))
        self.view.hide()

    def _loaded(self, ok: bool) -> None:
        self._ready = ok
        if not ok:
            self._on_dead(self, "pip.html load failed")
            return
        self._send()

    def handshake(self) -> None:
        self._watchdog.stop()

    def _check_handshake(self) -> None:
        self._reloads += 1
        if self._reloads > _MAX_RELOADS:
            self._watchdog.stop()
            self._on_dead(self, "page never became ready")
            return
        _log.warning("pip page not ready, reloading (%d)", self._reloads)
        self.view.reload()

    def push(self, data: dict, dark: bool) -> None:
        blob = f"{json.dumps(data, ensure_ascii=False, default=str)}, {json.dumps(dark)}"
        if blob != self._data:
            self._data = blob
            self._send()

    def _send(self) -> None:
        if self._ready and self._data:
            self.view.page().runJavaScript(f"window.pipShow && window.pipShow({self._data});")

    def run(self, js: str) -> None:
        if self._ready:
            self.view.page().runJavaScript(js)

    def place(self, rect: QRect | None) -> None:
        if rect is None:
            self.view.hide()
            return
        if self.view.geometry() != rect:
            self.view.setGeometry(rect)
        self.view.show()
        self.view.raise_()

    def close(self) -> None:
        self._watchdog.stop()
        self.view.hide()
        self.view.deleteLater()


class OfficeCommands:
    """Mixin of :class:`web_chrome.ChromeHost`: the ``office*`` commands."""

    _mw: Any
    _bridge: Any
    notice: Any  # pyqtSignal(str) on the host: a toast from any thread
    _holes: list[QRect]
    _pip: OfficePip | None = None

    def _office_project(self) -> str:
        return self._mw._active_project_name() or ""

    def _meant_project(self, a: dict) -> str:
        """The active project, or "" when the page spoke about another one."""
        project = self._office_project()
        return project if a.get("project") == project else ""

    def cmd_officeSay(self, a: dict) -> None:
        """Say something to one pane: the same path as `takkub send`."""
        role = str(a.get("role") or "")
        text = " ".join(str(a.get("text") or "").split())[:_SAY_MAX]
        if not text:
            return
        project = self._meant_project(a)
        if not project:
            self.toast("สลับโปรเจคแล้ว — ข้อความไม่ได้ส่ง")
            return
        pane = self._pane(role)
        if pane is None or not getattr(getattr(pane, "session", None), "is_alive", False):
            self.toast("ยังไม่มี pane — สั่งงานผ่าน Lead")
            return
        ok, message = self._mw.orch.send(role, text, from_role="user", project=project)
        self.toast(f"ส่งถึง {role} แล้ว" if ok else f"ส่งไม่ได้: {message}")

    def cmd_officeProject(self, a: dict) -> None:
        index = int(a["index"])
        if not 0 <= index < self._mw.tabs.count():
            return
        mode = self.view_mode()
        self.cmd_switchProject({"index": index})
        self.cmd_viewMode({"mode": mode})  # the office follows into that project

    def cmd_officeLook(self, a: dict) -> None:
        project = self._meant_project(a)
        if project:
            web_office.save_look(project, a)

    def cmd_officePipCorner(self, a: dict) -> None:
        project = self._meant_project(a)
        if project:
            look = dict(web_office.look_of(project), pipCorner=a.get("corner"))
            web_office.save_look(project, look)
            self._apply_slot()

    def cmd_officePhoto(self, a: dict) -> None:
        from .config import RUNTIME_DIR
        from .path_safe import safe_segment

        try:
            png = base64.b64decode(str(a.get("b64") or ""), validate=True)
        except (binascii.Error, ValueError):
            return
        if not png.startswith(b"\x89PNG") or len(png) > _PHOTO_MAX:
            self.toast("บันทึกภาพไม่ได้: ข้อมูลภาพไม่ถูกต้อง")
            return
        now = datetime.now()
        folder = (
            RUNTIME_DIR
            / "exports"
            / now.strftime("%Y-%m-%d")
            / safe_segment(self._office_project() or "cockpit")
        )
        path = folder / f"office-photo-{now.strftime('%H%M%S')}.png"

        def _write() -> None:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
            except OSError as e:
                _log.exception("office photo: write failed")
                self.notice.emit(f"บันทึกภาพไม่สำเร็จ: {e.strerror or e}")
            else:
                self.notice.emit(f"บันทึกภาพหมู่: {path}")

        bg_pool.submit(_write)

    # ── picture-in-picture ─────────────────────────────────────────
    def sync_pip(self, state: dict) -> None:
        """Create, feed or drop the small view to match the view mode."""
        if state.get("viewMode") != "pip" or "office" not in state:
            if self._pip is not None:
                self._pip.close()
                self._pip = None
            return
        if self._pip is None:
            self._pip = OfficePip(self, self._bridge, self._pip_dead)
        self._pip.push(state["office"], state.get("theme") != "light")

    def cmd_pipReady(self, _a: dict) -> None:
        if self._pip is not None:
            self._pip.handshake()

    def _pip_dead(self, pip: OfficePip, reason: str) -> None:
        """A dead small view is an empty box over the terminal: drop it."""
        if pip is not self._pip:
            return
        _log.error("office pip dropped: %s", reason)
        pip.close()
        self._pip = None
        self.cmd_viewMode({"mode": "text"})
        self.toast("มุมมองย่อขัดข้อง — กลับเป็นโหมดข้อความ")
        self.schedule_push()

    def place_pip(self, area: QRect | None) -> None:
        """*area* is the terminal rect; None (3D view, popup over it) hides."""
        if self._pip is None:
            return
        rect = None
        if area is not None:
            corner = web_office.look_of(self._office_project())["pipCorner"]
            rect = pip_rect(area, corner)
            if any(hole.intersects(rect) for hole in self._holes):
                rect = None
        self._pip.place(rect)
