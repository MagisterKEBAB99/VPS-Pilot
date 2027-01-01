"""Panel boczny z listą zapisanych połączeń."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ..config import ConnectionStore
from ..icons import ACCENT, FAINT, MUTED, icon, logo_pixmap, pixmap
from .common import icon_button, make_button, style_menu

_ACCENTS = ("#38bdf8", "#2dd4bf", "#a78bfa", "#fbbf24", "#fb7185", "#60a5fa")


class ConnectionDelegate(QStyledItemDelegate):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.connected_ids: set[str] = set()

    def sizeHint(self, option, index) -> QSize:  # type: ignore[override]
        return QSize(220, 68)

    def paint(self, painter: QPainter, option, index) -> None:  # type: ignore[override]
        data = index.data(Qt.UserRole + 1) or {}
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        rect = option.rect.adjusted(8, 4, -8, -4)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        focused = bool(option.state & QStyle.State_HasFocus)
        if selected and focused:
            bg = QColor("#17314d")
            border = QColor("#2f5a85")
        elif hovered or selected:
            bg = QColor("#14263d")
            border = QColor("#254563")
        else:
            bg = QColor("#101c2e")
            border = QColor("#1a2d45")
        painter.setPen(QPen(border, 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 11, 11)

        name = str(data.get("name") or "Połączenie")
        accent = _ACCENTS[sum(ord(c) for c in name) % len(_ACCENTS)]

        avatar = QRectF(rect.left() + 10, rect.center().y() - 19, 38, 38)
        tint = QColor(accent)
        tint.setAlpha(34)
        edge = QColor(accent)
        edge.setAlpha(85)
        painter.setBrush(tint)
        painter.setPen(QPen(edge, 1))
        painter.drawRoundedRect(avatar, 10, 10)
        pix = pixmap("server", accent, 19)
        painter.drawPixmap(int(avatar.center().x() - 9.5), int(avatar.center().y() - 9.5), pix)

        text_left = rect.left() + 58
        text_width = rect.width() - 58 - 30

        font = QFont(option.font)
        font.setPixelSize(13)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#eef5ff"))
        fm = painter.fontMetrics()
        name_rect = QRect(text_left, rect.top() + 10, text_width, 20)
        painter.drawText(name_rect, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideRight, text_width))

        font2 = QFont(option.font)
        font2.setPixelSize(11)
        font2.setWeight(QFont.Normal)
        painter.setFont(font2)
        painter.setPen(QColor("#8298b6"))
        fm2 = painter.fontMetrics()
        endpoint = str(data.get("endpoint") or "")
        sub_rect = QRect(text_left, rect.top() + 31, text_width + 8, 18)
        painter.drawText(sub_rect, Qt.AlignLeft | Qt.AlignVCenter, fm2.elidedText(endpoint, Qt.ElideRight, sub_rect.width()))

        pid = str(data.get("id") or "")
        right = rect.right() - 11
        if pid in self.connected_ids:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#34d399"))
            painter.drawEllipse(QRectF(right - 7, rect.top() + 14, 8, 8))
        elif data.get("auth_type") == "key":
            painter.drawPixmap(right - 13, rect.top() + 11, pixmap("key", "#5f7fa3", 14))
        elif data.get("has_secret"):
            painter.drawPixmap(right - 13, rect.top() + 11, pixmap("lock", "#5f7fa3", 14))
        painter.restore()


class ConnectionListWidget(QListWidget):
    deletePressed = Signal(str)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        item = self.currentItem()
        if item is not None and event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.deletePressed.emit(str(item.data(Qt.UserRole)))
            event.accept()
            return
        if item is not None and event.key() == Qt.Key_F2:
            self.editPressed.emit(str(item.data(Qt.UserRole)))
            event.accept()
            return
        super().keyPressEvent(event)

    editPressed = Signal(str)


class Sidebar(QFrame):
    connectRequested = Signal(str)
    editRequested = Signal(str)
    duplicateRequested = Signal(str)
    deleteRequested = Signal(str)
    newRequested = Signal()
    quickRequested = Signal()
    importRequested = Signal()

    def __init__(self, store: ConnectionStore, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self._connected_ids: set[str] = set()
        self.setObjectName("sidebar")
        self.setFixedWidth(286)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # -- marka
        brand = QWidget()
        bl = QHBoxLayout(brand)
        bl.setContentsMargins(18, 20, 16, 14)
        bl.setSpacing(11)
        logo = QLabel()
        logo.setFixedSize(38, 38)
        logo.setPixmap(logo_pixmap(38))
        bl.addWidget(logo)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(1)
        brand_title = QLabel("VPS Pilot")
        brand_title.setObjectName("brandTitle")
        titles.addWidget(brand_title)
        brand_sub = QLabel("SFTP, FTP & SSH Manager")
        brand_sub.setObjectName("brandSub")
        titles.addWidget(brand_sub)
        bl.addLayout(titles, 1)
        root.addWidget(brand)

        # -- wyszukiwanie
        search_wrap = QWidget()
        sl = QHBoxLayout(search_wrap)
        sl.setContentsMargins(16, 0, 16, 10)
        self.search = QLineEdit()
        self.search.setObjectName("sidebarSearch")
        self.search.setPlaceholderText("Szukaj połączeń…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", FAINT, 15), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.refresh)
        sl.addWidget(self.search)
        root.addWidget(search_wrap)

        # -- nagłówek sekcji
        section = QWidget()
        secl = QHBoxLayout(section)
        secl.setContentsMargins(18, 4, 12, 6)
        secl.setSpacing(7)
        sec_label = QLabel("POŁĄCZENIA")
        sec_label.setObjectName("sectionLabel")
        sec_label.setFont(_section_font())
        secl.addWidget(sec_label)
        self.count_badge = QLabel("0")
        self.count_badge.setObjectName("countBadge")
        self.count_badge.setAlignment(Qt.AlignCenter)
        secl.addWidget(self.count_badge)
        secl.addStretch(1)
        add_btn = icon_button("plus", "Nowe połączenie (Ctrl+N)", ACCENT, 15, 28)
        add_btn.clicked.connect(self.newRequested.emit)
        secl.addWidget(add_btn)
        root.addWidget(section)

        # -- lista
        self.list = ConnectionListWidget()
        self.list.setObjectName("connectionList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(0)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.setFocusPolicy(Qt.StrongFocus)
        self.list.setStyleSheet("QListWidget#connectionList { background: transparent; border: none; }")
        self._delegate = ConnectionDelegate(self.list)
        self.list.setItemDelegate(self._delegate)
        self.list.itemActivated.connect(self._on_activated)
        self.list.customContextMenuRequested.connect(self._show_context_menu)
        self.list.deletePressed.connect(self.deleteRequested.emit)
        self.list.editPressed.connect(self.editRequested.emit)
        root.addWidget(self.list, 1)

        # -- pusty stan
        self.empty_box = QWidget()
        self.empty_box.setObjectName("emptyConnectionsBox")
        el = QVBoxLayout(self.empty_box)
        el.setContentsMargins(26, 20, 26, 20)
        el.setSpacing(8)
        el.addStretch(1)
        empty_icon = QLabel()
        empty_icon.setAlignment(Qt.AlignCenter)
        empty_icon.setPixmap(pixmap("server", "#385a80", 36))
        el.addWidget(empty_icon)
        self.empty_title = QLabel("Brak połączeń")
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(Qt.AlignCenter)
        el.addWidget(self.empty_title)
        self.empty_desc = QLabel("Dodaj pierwszy serwer VPS,\naby rozpocząć pracę.")
        self.empty_desc.setObjectName("emptyDesc")
        self.empty_desc.setAlignment(Qt.AlignCenter)
        self.empty_desc.setWordWrap(True)
        el.addWidget(self.empty_desc)
        el.addStretch(2)
        self.empty_box.hide()
        root.addWidget(self.empty_box, 1)

        # -- dolne akcje
        bottom = QWidget()
        bl2 = QVBoxLayout(bottom)
        bl2.setContentsMargins(16, 10, 16, 14)
        bl2.setSpacing(8)
        line = QFrame()
        line.setObjectName("sidebarDivider")
        line.setFixedHeight(1)
        bl2.addWidget(line)
        bl2.addSpacing(2)
        self.import_btn = make_button("Importuj serwery…", "ghost", "download", "#7dd3fc")
        self.import_btn.setToolTip("Importuj zapisane serwery z WinSCP lub FileZilla")
        self.import_btn.clicked.connect(self.importRequested.emit)
        bl2.addWidget(self.import_btn)
        self.quick_btn = make_button("Szybkie połączenie", "secondary", "zap", "#7dd3fc")
        self.quick_btn.setObjectName("sidebarSecondary")
        self.quick_btn.setIcon(icon("zap", "#7dd3fc", 16))
        self.quick_btn.clicked.connect(self.quickRequested.emit)
        bl2.addWidget(self.quick_btn)
        self.new_btn = make_button("Nowe połączenie", "primary", "plus", "#061722")
        self.new_btn.setObjectName("sidebarPrimary")
        self.new_btn.setIcon(icon("plus", "#061722", 16))
        self.new_btn.clicked.connect(self.newRequested.emit)
        bl2.addWidget(self.new_btn)
        hint = QLabel("Kliknij dwukrotnie połączenie, aby się połączyć.")
        hint.setObjectName("sidebarHint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        bl2.addWidget(hint)
        root.addWidget(bottom)

        self.refresh()

    # -- API -----------------------------------------------------------------
    def refresh(self) -> None:
        current_id = self.selected_id()
        profiles = self.store.list_profiles(include_secrets=False)
        query = self.search.text().strip().casefold()
        filtered = [p for p in profiles if not query or query in p.display_name.casefold() or query in p.host.casefold() or query in p.username.casefold()]
        self.list.blockSignals(True)
        self.list.clear()
        restore_row = -1
        for row, p in enumerate(filtered):
            item = QListWidgetItem()
            item.setSizeHint(QSize(220, 68))
            item.setData(Qt.UserRole, p.id)
            item.setData(
                Qt.UserRole + 1,
                {
                    "id": p.id,
                    "name": p.display_name,
                    "endpoint": p.endpoint,
                    "auth_type": p.auth_type,
                    "has_secret": bool(getattr(p, "_has_secret", False)),
                },
            )
            item.setToolTip(f"{p.display_name}\n{p.endpoint}")
            self.list.addItem(item)
            if p.id == current_id:
                restore_row = row
        self.list.blockSignals(False)
        if restore_row >= 0:
            self.list.setCurrentRow(restore_row)

        total = len(profiles)
        self.count_badge.setText(str(len(filtered) if query else total))
        if not profiles:
            self.list.hide()
            self.empty_box.show()
            self.empty_title.setText("Brak połączeń")
            self.empty_desc.setText("Dodaj pierwszy serwer VPS,\naby rozpocząć pracę.")
        elif not filtered:
            self.list.hide()
            self.empty_box.show()
            self.empty_title.setText("Brak wyników")
            self.empty_desc.setText(f"Nie znaleziono połączeń pasujących do „{self.search.text().strip()}”.")
        else:
            self.empty_box.hide()
            self.list.show()

    def selected_id(self) -> str | None:
        item = self.list.currentItem()
        if item is not None and item.isSelected():
            return str(item.data(Qt.UserRole))
        return None

    def set_connected(self, ids: set[str]) -> None:
        self._connected_ids = set(ids)
        self._delegate.connected_ids = self._connected_ids
        self.list.viewport().update()

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def select_profile(self, profile_id: str) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.UserRole) == profile_id:
                self.list.setCurrentRow(row)
                self.list.scrollToItem(item)
                break

    # -- zdarzenia -----------------------------------------------------------
    def _on_activated(self, item: QListWidgetItem) -> None:
        self.connectRequested.emit(str(item.data(Qt.UserRole)))

    def _show_context_menu(self, pos: QPoint) -> None:
        item = self.list.itemAt(pos)
        if item is None:
            return
        self.list.setCurrentItem(item)
        pid = str(item.data(Qt.UserRole))
        menu = style_menu(QMenu(self))
        act_connect = menu.addAction(icon("plug", ACCENT, 15), "Połącz")
        font = act_connect.font()
        font.setBold(True)
        act_connect.setFont(font)
        act_edit = menu.addAction(icon("pencil", MUTED, 15), "Edytuj")
        act_dup = menu.addAction(icon("copy", MUTED, 15), "Duplikuj")
        menu.addSeparator()
        act_del = menu.addAction(icon("trash", "#f87171", 15), "Usuń")
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        if chosen is act_connect:
            self.connectRequested.emit(pid)
        elif chosen is act_edit:
            self.editRequested.emit(pid)
        elif chosen is act_dup:
            self.duplicateRequested.emit(pid)
        elif chosen is act_del:
            self.deleteRequested.emit(pid)


def _section_font():
    from ..theme import ui_font
    f = ui_font(11, 700)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
    return f
