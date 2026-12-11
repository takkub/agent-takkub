"""Keep a QWebChannel-bound page on its own document.

A link or file dragged onto the view (or a script-driven redirect) would load a
foreign page that still holds the channel to the cockpit. Call ``lock_page`` right
before ``setWebChannel``: it swaps in a page that refuses to navigate anywhere but
the first local document it loaded (so ``load()`` and ``reload()`` pass).
"""

from __future__ import annotations

from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView


class _LockedPage(QWebEnginePage):
    home = ""  # path of the first document loaded

    def acceptNavigationRequest(self, url, kind, is_main_frame) -> bool:
        if not is_main_frame:
            return url.scheme() in ("qrc", "about", "data")
        if url.toString() == "about:blank":  # pooled view being parked
            return True
        if not url.isLocalFile():
            return False
        if not self.home:
            self.home = url.toLocalFile()
        return url.toLocalFile() == self.home


def lock_page(view: QWebEngineView) -> None:
    view.setPage(_LockedPage(view))
