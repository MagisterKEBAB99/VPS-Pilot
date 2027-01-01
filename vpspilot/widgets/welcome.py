"""Ekran powitalny widoczny, gdy nie ma otwartych sesji."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import ConnectionProfile
from ..icons import ACCENT, ACCENT_TEAL, ACCENT_VIOLET, pixmap
from .common import make_button


class WelcomePage(QWidget):
    newRequested = Signal()
    quickRequested = Signal()
    importRequested = Signal()
    profileRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._recent_profiles: list[ConnectionProfile] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 26)
        root.setSpacing(0)
        root.addStretch(1)

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.setSpacing(0)
        center_row.addStretch(1)
        self.container = QWidget()
        self.container.setFixedWidth(880)
        center_row.addWidget(self.container, 0)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        box = QVBoxLayout(self.container)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)

        # -- pigułka
        pill_row = QHBoxLayout()
        pill_row.addStretch(1)
        pill = QLabel("SFTP   •   FTP   •   SSH   •   TERMINAL")
        pill.setObjectName("welcomePill")
        pill_row.addWidget(pill)
        pill_row.addStretch(1)
        box.addLayout(pill_row)
        box.addSpacing(16)

        # -- nagłówek
        title = QLabel("Twój VPS pod <span style='color:#38bdf8;'>pełną kontrolą.</span>")
        title.setObjectName("welcomeTitle")
        title.setTextFormat(Qt.RichText)
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        box.addWidget(title)
        box.addSpacing(12)

        sub_wrap = QWidget()
        sub_wrap.setFixedWidth(690)
        sub_wrap.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        sub_layout = QVBoxLayout(sub_wrap)
        sub_layout.setContentsMargins(0, 0, 0, 0)
        sub_layout.setSpacing(0)
        subtitle = QLabel(
            "Przeglądaj pliki serwera przez SFTP lub FTP, przesyłaj je w obie strony i pracuj w terminalu SSH —\n"
            "wszystko w jednym, szybkim programie."
        )
        subtitle.setObjectName("welcomeSubtitle")
        subtitle.setWordWrap(False)
        subtitle.setAlignment(Qt.AlignCenter)
        sub_layout.addWidget(subtitle)
        box.addWidget(sub_wrap, 0, Qt.AlignHCenter)
        box.addSpacing(24)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        self.connect_btn = make_button("Połącz z serwerem", "primary", "plug", "#061722")
        self.connect_btn.clicked.connect(self.newRequested.emit)
        buttons.addWidget(self.connect_btn)
        self.quick_btn = make_button("Szybkie połączenie", "secondary", "zap", "#7dd3fc")
        self.quick_btn.clicked.connect(self.quickRequested.emit)
        buttons.addWidget(self.quick_btn)
        self.import_btn = make_button("Importuj serwery", "ghost", "download", "#7dd3fc")
        self.import_btn.setToolTip("Importuj zapisane serwery z WinSCP lub FileZilla")
        self.import_btn.clicked.connect(self.importRequested.emit)
        buttons.addWidget(self.import_btn)
        buttons.addStretch(1)
        box.addLayout(buttons)
        box.addSpacing(34)

        # -- karty funkcji
        cards = QHBoxLayout()
        cards.setSpacing(14)
        features = [
            ("folder", ACCENT, "Dwupanelowy SFTP i FTP", "Przeglądaj pliki lokalne i zdalne obok siebie. Przeciągaj, kopiuj, zmieniaj nazwy i uprawnienia."),
            ("terminal", ACCENT_TEAL, "Terminal SSH", "Pełny terminal ANSI w osobnej zakładce — z historią, zaznaczaniem i schowkiem."),
            ("arrow-up-down", ACCENT_VIOLET, "Kolejka transferów", "Postęp, prędkość i anulowanie w czasie rzeczywistym. Przesyłaj równolegle wiele plików."),
        ]
        for icon_name, color, heading, desc in features:
            card = QFrame()
            card.setObjectName("featureCard")
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(18, 18, 18, 18)
            cl.setSpacing(8)
            ic = QLabel()
            ic.setObjectName("featureIcon")
            ic.setFixedSize(42, 42)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(pixmap(icon_name, color, 20))
            cl.addWidget(ic, 0, Qt.AlignLeft)
            cl.addSpacing(2)
            ht = QLabel(heading)
            ht.setObjectName("featureTitle")
            cl.addWidget(ht)
            dt = QLabel(desc)
            dt.setObjectName("featureDesc")
            dt.setWordWrap(True)
            dt.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            cl.addWidget(dt, 1)
            cards.addWidget(card, 1)
        box.addLayout(cards)

        # -- ostatnio używane
        box.addSpacing(20)
        self.recent_wrap = QWidget()
        self.recent_layout = QHBoxLayout(self.recent_wrap)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(8)
        self.recent_wrap.hide()
        box.addWidget(self.recent_wrap, 0, Qt.AlignHCenter)

    def set_recent(self, profiles: list[ConnectionProfile]) -> None:
        self._recent_profiles = list(profiles)
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not profiles:
            self.recent_wrap.hide()
            return
        label = QLabel("Ostatnio używane:")
        label.setObjectName("recentLabel")
        self.recent_layout.addWidget(label)
        for prof in profiles[:4]:
            btn = make_button(prof.display_name, "ghost", "server", "#7dd3fc")
            btn.clicked.connect(lambda _checked=False, pid=prof.id: self.profileRequested.emit(pid))
            btn.setToolTip(prof.endpoint)
            self.recent_layout.addWidget(btn)
        self.recent_wrap.show()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        width = min(920, max(560, self.width() - 96))
        self.container.setFixedWidth(width)
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        gradient = QLinearGradient(0, 0, w, h)
        gradient.setColorAt(0.0, QColor("#0a121f"))
        gradient.setColorAt(0.55, QColor("#0c1829"))
        gradient.setColorAt(1.0, QColor("#09111d"))
        p.fillRect(self.rect(), gradient)

        glow = QRadialGradient(QPointF(w * 0.82, h * 0.16), max(300.0, w * 0.36))
        glow.setColorAt(0.0, QColor(56, 189, 248, 38))
        glow.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.fillRect(self.rect(), glow)

        glow2 = QRadialGradient(QPointF(w * 0.12, h * 0.86), max(260.0, w * 0.32))
        glow2.setColorAt(0.0, QColor(45, 212, 191, 24))
        glow2.setColorAt(1.0, QColor(45, 212, 191, 0))
        p.fillRect(self.rect(), glow2)

        # delikatna siatka punktów w górnej części tła
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(124, 164, 214, 20))
        step = 34
        limit = int(h * 0.62)
        y = 22
        while y < limit:
            x = 18
            while x < w - 10:
                p.drawEllipse(QPointF(x, y), 1.1, 1.1)
                x += step
            y += step
        p.end()
