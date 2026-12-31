"""Wspólne komponenty interfejsu: przyciski, etykiety, toast, przełącznik segmentowy."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from ..icons import MUTED, icon, pixmap

VARIANT_NAMES = {
    "primary": "primaryBtn",
    "secondary": "secondaryBtn",
    "ghost": "ghostBtn",
    "danger": "dangerBtn",
    "icon": "iconBtn",
}

_VARIANT_ICON_COLORS = {
    "primary": "#061722",
    "secondary": "#a9cdf2",
    "ghost": "#9db4d3",
    "danger": "#ffffff",
    "icon": MUTED,
}


def style_menu(menu: QMenu) -> QMenu:
    """Zaokrąglone menu na ciemnym tle (przezroczyste narożniki)."""
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground, True)
    return menu


def make_button(
    text: str = "",
    variant: str = "secondary",
    icon_name: str | None = None,
    icon_color: str | None = None,
    tooltip: str | None = None,
    icon_size: int = 16,
) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(VARIANT_NAMES.get(variant, variant))
    if icon_name:
        btn.setIcon(icon(icon_name, icon_color or _VARIANT_ICON_COLORS.get(variant, MUTED), icon_size))
        btn.setIconSize(QSize(icon_size, icon_size))
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def icon_button(
    icon_name: str,
    tooltip: str = "",
    color: str = MUTED,
    icon_size: int = 16,
    button_size: int = 30,
    variant: str = "icon",
) -> QPushButton:
    btn = QPushButton()
    btn.setObjectName(VARIANT_NAMES.get(variant, variant))
    btn.setIcon(icon(icon_name, color, icon_size))
    btn.setIconSize(QSize(icon_size, icon_size))
    btn.setFixedSize(button_size, button_size)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFocusPolicy(Qt.TabFocus)
    return btn


def menu_button(icon_name: str, tooltip: str = "", color: str = MUTED, icon_size: int = 16, button_size: int = 30) -> QToolButton:
    btn = QToolButton()
    btn.setObjectName("iconMenuBtn")
    btn.setIcon(icon(icon_name, color, icon_size))
    btn.setIconSize(QSize(icon_size, icon_size))
    btn.setFixedSize(button_size, button_size)
    btn.setPopupMode(QToolButton.InstantPopup)
    btn.setCursor(Qt.PointingHandCursor)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setFocusPolicy(Qt.TabFocus)
    return btn


def make_badge(
    icon_name: str,
    color: str,
    box: int = 34,
    icon_size: int = 18,
    object_name: str | None = None,
    prop: tuple[str, str] | None = None,
) -> QLabel:
    label = QLabel()
    if object_name:
        label.setObjectName(object_name)
    label.setFixedSize(box, box)
    label.setAlignment(Qt.AlignCenter)
    label.setPixmap(pixmap(icon_name, color, icon_size))
    if prop:
        label.setProperty(prop[0], prop[1])
    return label


class ElidedLabel(QLabel):
    """QLabel z automatycznym skracaniem tekstu (pełna treść w tooltipie)."""

    def __init__(self, text: str = "", parent: QWidget | None = None, mode: Qt.TextElideMode = Qt.ElideRight):
        super().__init__(parent)
        self._full_text = ""
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setText(text)

    def setText(self, text: str) -> None:  # type: ignore[override]
        self._full_text = text or ""
        self._refresh()

    def fullText(self) -> str:
        return self._full_text

    def setMode(self, mode: Qt.TextElideMode) -> None:
        self._mode = mode
        self._refresh()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._refresh()

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(24, super().minimumSizeHint().height())

    def _refresh(self) -> None:
        fm = self.fontMetrics()
        available = max(0, self.width() - 2)
        if available <= 0:
            QLabel.setText(self, self._full_text)
        else:
            QLabel.setText(self, fm.elidedText(self._full_text, self._mode, available))
        if self._full_text and len(self._full_text) > 18:
            self.setToolTip(self._full_text)


class Toast(QLabel):
    """Lekkie powiadomienie na dole okna."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMaximumWidth(680)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()
        self._bottom_margin = 46
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        parent.installEventFilter(self)

    def show_message(self, text: str, kind: str = "info", duration_ms: int = 3200, bottom_margin: int = 46) -> None:
        self._bottom_margin = bottom_margin
        self.setProperty("kind", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setText(text)
        self.setMaximumWidth(min(680, max(220, self.parentWidget().width() - 80)) if self.parentWidget() else 680)
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        self._timer.start(duration_ms)

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        x = max(12, (parent.width() - self.width()) // 2)
        y = max(12, parent.height() - self.height() - self._bottom_margin)
        self.move(x, y)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.parentWidget() and event.type() == QEvent.Resize and self.isVisible():
            self._reposition()
        return super().eventFilter(watched, event)


class SegmentedControl(QFrame):
    """Segmentowany przełącznik (np. Pliki / Terminal, Hasło / Klucz)."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str, str | None]], current: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("segmentedControl")
        self._buttons: dict[str, QPushButton] = {}
        self._current = current or options[0][0]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, label, icon_name in options:
            btn = QPushButton(label)
            btn.setObjectName("segBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            if icon_name:
                ic = QIcon()
                ic.addPixmap(pixmap(icon_name, "#8ea5c3", 15), QIcon.Normal, QIcon.Off)
                ic.addPixmap(pixmap(icon_name, "#f3f9ff", 15), QIcon.Normal, QIcon.On)
                btn.setIcon(ic)
                btn.setIconSize(QSize(15, 15))
            group.addButton(btn)
            self._buttons[key] = btn
            layout.addWidget(btn)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_click(k))
        if self._current in self._buttons:
            self._buttons[self._current].setChecked(True)

    def _on_click(self, key: str) -> None:
        if key != self._current:
            self._current = key
            self.changed.emit(key)

    def current_key(self) -> str:
        return self._current

    def set_value(self, key: str, emit: bool = False) -> None:
        if key not in self._buttons:
            return
        changed = key != self._current
        self._current = key
        self._buttons[key].setChecked(True)
        if emit and changed:
            self.changed.emit(key)
