"""Shared loading / empty / no-results / error widgets (mockup ``states-*``).

Every page that shows data uses these instead of its own ad-hoc label, so the
five states look identical everywhere. Tokens are read at build time from
``cockpit_theme``; call ``retheme()`` after a theme switch.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import cockpit_theme as ct


def _btn(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("secondaryButton")
    b.setProperty("small", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class SkeletonRows(QWidget):
    """Loading placeholder: ``rows`` grey rounded bars (mockup ``.sk`` 10px)."""

    def __init__(self, rows: int = 3, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self._bars: list[QFrame] = []
        for _ in range(rows):
            bar = QFrame()
            bar.setFixedHeight(10)
            lay.addWidget(bar)
            self._bars.append(bar)
        self.retheme()

    def retheme(self) -> None:
        for bar in self._bars:
            bar.setStyleSheet(f"background:{ct.GROUND_PANEL_ALT};border:none;border-radius:5px;")


class EmptyState(QWidget):
    """Centered title + hint + optional action. Used for both the *empty* and
    *no search result* states (pass ``action_text`` e.g. "ล้างคำค้น")."""

    action_clicked = pyqtSignal()

    def __init__(
        self,
        title: str,
        hint: str = "",
        action_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 28, 16, 28)
        lay.setSpacing(6)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title = QLabel(title)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint = QLabel(hint)
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setVisible(bool(hint))
        lay.addWidget(self._title)
        lay.addWidget(self._hint)
        self._action: QPushButton | None = None
        if action_text:
            self._action = _btn(action_text)
            self._action.clicked.connect(self.action_clicked)
            lay.addSpacing(6)
            lay.addWidget(self._action, 0, Qt.AlignmentFlag.AlignCenter)
        self.retheme()

    def retheme(self) -> None:
        self._title.setStyleSheet(f"color:{ct.TEXT_PRIMARY};font-weight:600;")
        self._hint.setStyleSheet(f"color:{ct.TEXT_SECONDARY};")


class StateBanner(QFrame):
    """Bordered notice with title, detail and an optional right-hand action.
    ``kind`` = "error" (red border) or "warn" (amber border)."""

    action_clicked = pyqtSignal()

    def __init__(
        self,
        kind: str,
        title: str,
        detail: str = "",
        action_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("stateBanner")
        self._kind = kind
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(2)
        self._title = QLabel(title)
        self._detail = QLabel(detail)
        self._detail.setVisible(bool(detail))
        self._detail.setWordWrap(True)
        col.addWidget(self._title)
        col.addWidget(self._detail)
        row.addLayout(col, 1)
        self._action: QPushButton | None = None
        if action_text:
            self._action = _btn(action_text)
            self._action.clicked.connect(self.action_clicked)
            row.addWidget(self._action, 0, Qt.AlignmentFlag.AlignVCenter)
        self.retheme()

    def retheme(self) -> None:
        edge = ct.STATE_ERROR if self._kind == "error" else ct.STATE_WARN
        self.setStyleSheet(
            f"QFrame#stateBanner{{background:transparent;border:1px solid {edge};"
            f"border-radius:{ct.RADIUS_MD}px;}}"
        )
        self._title.setStyleSheet(f"color:{ct.TEXT_PRIMARY};font-weight:600;border:none;")
        self._detail.setStyleSheet(f"color:{ct.TEXT_SECONDARY};border:none;")
