"""Dwupanelowy menedżer plików: model tabeli, widok z drag & drop i panel."""

from __future__ import annotations

import json
import os
import socket
from typing import Callable

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import localfs
from ..formatting import file_kind, format_date, format_date_full, format_mode, format_size, plural_pl
from ..icons import ACCENT, ACCENT_TEAL, FAINT, MUTED, icon as make_icon, pixmap
from ..models import FileEntry
from ..theme import ui_font
from .common import ElidedLabel, icon_button, make_badge, menu_button

MIME_TYPE = "application/x-vpspilot-entries"
_COL_WIDTHS_REMOTE = (0, 82, 98, 132)
_COL_WIDTHS_LOCAL = (0, 78, 102, 132)


class FileTableModel(QAbstractTableModel):
    def __init__(self, side: str, session_id: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.side = side
        self.session_id = session_id
        self._entries: list[FileEntry] = []
        self._cut_paths: set[str] = set()
        self._sort_col = 0
        self._sort_order = Qt.AscendingOrder
        self._dir_font = QFont(QApplication.font())
        self._dir_font.setWeight(QFont.DemiBold)
        self._icon_cache: dict[tuple[str, str], object] = {}

    # -- QAbstractTableModel -------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        return 4

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            if self.side == "local":
                return ("NAZWA", "ROZMIAR", "TYP", "MODYFIKACJA")[section]
            return ("NAZWA", "ROZMIAR", "UPRAWNIENIA", "MODYFIKACJA")[section]
        if role == Qt.TextAlignmentRole:
            if section == 1:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.ItemIsEnabled
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled

    def mimeTypes(self) -> list[str]:  # type: ignore[override]
        return [MIME_TYPE]

    def mimeData(self, indexes) -> QMimeData:  # type: ignore[override]
        rows = sorted({idx.row() for idx in indexes if idx.isValid()})
        items: list[dict] = []
        for row in rows:
            entry = self.entry_at(row)
            if entry is None:
                continue
            items.append({"path": entry.path, "name": entry.name, "is_dir": bool(entry.is_dir), "size": int(entry.size)})
        payload = {"session": self.session_id, "side": self.side, "items": items}
        mime = QMimeData()
        mime.setData(MIME_TYPE, QByteArray(json.dumps(payload).encode("utf-8")))
        return mime

    def supportedDragActions(self) -> Qt.DropAction:  # type: ignore[override]
        return Qt.CopyAction | Qt.MoveAction

    def supportedDropActions(self) -> Qt.DropAction:  # type: ignore[override]
        return Qt.CopyAction | Qt.MoveAction

    def set_cut_paths(self, paths: set[str] | list[str]) -> None:
        new_paths = set(paths)
        if new_paths == self._cut_paths:
            return
        self._cut_paths = new_paths
        if self._entries:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._entries) - 1, 3), [Qt.ForegroundRole])

    # -- dane ----------------------------------------------------------------
    def set_entries(self, entries: list[FileEntry]) -> None:
        self.beginResetModel()
        self._entries = list(entries)
        self._apply_sort()
        self.endResetModel()

    def entry_at(self, row: int) -> FileEntry | None:
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def _sort_value(self, entry: FileEntry, column: int):
        if column == 0:
            return entry.name.casefold()
        if column == 1:
            return entry.size
        if column == 2:
            if self.side == "local":
                return file_kind(entry.name, entry.is_dir, entry.is_link)[2].casefold()
            return format_mode(entry.mode)
        return entry.mtime

    def _apply_sort(self) -> None:
        reverse = self._sort_order == Qt.DescendingOrder
        col = self._sort_col
        dirs = sorted((e for e in self._entries if e.is_dir), key=lambda e: self._sort_value(e, col), reverse=reverse)
        files = sorted((e for e in self._entries if not e.is_dir), key=lambda e: self._sort_value(e, col), reverse=reverse)
        self._entries = dirs + files

    def sort(self, column: int, order: Qt.SortOrder = Qt.AscendingOrder) -> None:  # type: ignore[override]
        self._sort_col = column
        self._sort_order = order
        self.layoutAboutToBeChanged.emit()
        self._apply_sort()
        self.layoutChanged.emit()

    def _icon_for(self, kind: tuple[str, str, str]):
        key = (kind[0], kind[1])
        ic = self._icon_cache.get(key)
        if ic is None:
            ic = make_icon(kind[0], kind[1], 18)
            self._icon_cache[key] = ic
        return ic

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        entry = self._entries[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return entry.name
            if col == 1:
                return "—" if entry.is_dir else format_size(entry.size)
            if col == 2:
                if self.side == "local":
                    return file_kind(entry.name, entry.is_dir, entry.is_link)[2]
                return format_mode(entry.mode)
            return format_date(entry.mtime)
        if role == Qt.DecorationRole and col == 0:
            kind = file_kind(entry.name, entry.is_dir, entry.is_link)
            return self._icon_for(kind)
        if role == Qt.TextAlignmentRole:
            if col == 1:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if entry.path in self._cut_paths:
                return QBrush(QColor("#7187a6"))
            if col == 0:
                return QBrush(QColor("#f2f8ff" if entry.is_dir else "#dbe7f6"))
            if col == 1:
                return QBrush(QColor("#9fb6d4"))
            return QBrush(QColor("#7f95b4"))
        if role == Qt.FontRole and col == 0 and entry.is_dir:
            return self._dir_font
        if role == Qt.ToolTipRole:
            if col == 0:
                return entry.path
            if col == 1:
                return "Katalog" if entry.is_dir else f"Rozmiar: {entry.size:,} B".replace(",", " ")
            if col == 2:
                if self.side == "local":
                    return file_kind(entry.name, entry.is_dir, entry.is_link)[2]
                owner = f"  •  {entry.owner}:{entry.group}" if entry.owner or entry.group else ""
                return f"{format_mode(entry.mode)}  ({format_mode(entry.mode)[1:]}){owner}\nWłaściciel: {entry.owner or '—'}  Grupa: {entry.group or '—'}"
            return format_date_full(entry.mtime)
        if role == Qt.UserRole:
            return entry
        return None


class FileTableView(QTableView):
    contextMenuRequested = Signal(QPoint)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._drop_accept: Callable[[QMimeData], bool] | None = None
        self._drop_perform: Callable[[QMimeData, Qt.DropAction, object], None] | None = None
        self._drop_action_fn: Callable[[QMimeData], Qt.DropAction] | None = None
        self._drag_over = False
        self._loading = False
        self._loading_frame = 0
        self._loading_timer = QTimer(self)
        self._loading_timer.setInterval(80)
        self._loading_timer.timeout.connect(self._tick_loading)
        self.empty_text = "Ten katalog jest pusty"
        self.empty_hint = ""
        self.empty_icon = "folder-open"
        self.drop_hint = "Upuść, aby przesłać"

        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        self.setIconSize(QSize(18, 18))
        self.setSortingEnabled(True)
        self.setCornerButtonEnabled(False)
        self.setTabKeyNavigation(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setFixedHeight(34)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setMinimumSectionSize(64)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setDragDropOverwriteMode(False)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)

    def set_drop_handlers(
        self,
        accept_fn: Callable[[QMimeData], bool],
        perform_fn: Callable[[QMimeData, Qt.DropAction, object], None],
        action_fn: Callable[[QMimeData], Qt.DropAction] | None = None,
    ) -> None:
        self._drop_accept = accept_fn
        self._drop_perform = perform_fn
        self._drop_action_fn = action_fn

    def set_loading_state(self, loading: bool) -> None:
        loading = bool(loading)
        if self._loading == loading:
            return
        self._loading = loading
        self._loading_frame = 0
        if loading:
            self._loading_timer.start()
        else:
            self._loading_timer.stop()
        self.viewport().update()

    def is_loading(self) -> bool:
        return self._loading

    def _tick_loading(self) -> None:
        self._loading_frame = (self._loading_frame + 1) % 24
        self.viewport().update()

    def _accepts(self, mime: QMimeData) -> bool:
        return bool(self._drop_accept is not None and self._drop_accept(mime))

    def _resolve_drop_action(self, mime: QMimeData) -> Qt.DropAction:
        default = Qt.CopyAction
        if self._drop_action_fn is not None:
            try:
                default = self._drop_action_fn(mime)
            except Exception:
                default = Qt.CopyAction
        if not mime.hasFormat(MIME_TYPE):
            return Qt.CopyAction
        modifiers = QApplication.keyboardModifiers()
        if modifiers & Qt.ControlModifier:
            return Qt.CopyAction
        if modifiers & Qt.ShiftModifier:
            return Qt.MoveAction
        return default

    # -- drag & drop ---------------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if self._accepts(event.mimeData()):
            self._drag_over = True
            self.viewport().update()
            event.setDropAction(self._resolve_drop_action(event.mimeData()))
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._accepts(event.mimeData()):
            event.setDropAction(self._resolve_drop_action(event.mimeData()))
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_over:
            self._drag_over = False
            self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[override]
        if self._accepts(event.mimeData()):
            self._drag_over = False
            self.viewport().update()
            action = self._resolve_drop_action(event.mimeData())
            event.setDropAction(action)
            event.accept()
            if self._drop_perform is not None:
                target = None
                try:
                    model = self.model()
                    pos = event.position().toPoint()
                    index = self.indexAt(pos)
                    if index.isValid() and model is not None and hasattr(model, "entry_at"):
                        entry = model.entry_at(index.row())
                        if entry is not None and entry.is_dir:
                            target = entry
                except Exception:
                    target = None
                self._drop_perform(event.mimeData(), action, target)
        else:
            event.ignore()

    # -- menu kontekstowe ----------------------------------------------------
    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        index = self.indexAt(event.pos())
        if index.isValid():
            if not self.selectionModel().isSelected(index):
                self.clearSelection()
                self.selectRow(index.row())
                self.setCurrentIndex(index.siblingAtColumn(0))
        else:
            self.clearSelection()
        self.contextMenuRequested.emit(event.globalPos())
        event.accept()

    # -- rysowanie tła / pustego stanu --------------------------------------
    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        viewport = self.viewport().rect()
        model = self.model()
        empty = model is None or model.rowCount() == 0
        if empty:
            cx = viewport.center().x()
            cy = viewport.center().y()
            pix = pixmap(self.empty_icon, "#2d4868", 38)
            painter.drawPixmap(cx - 19, cy - 64, pix)
            painter.setFont(ui_font(13, 600))
            painter.setPen(QColor("#7f96b6"))
            text_rect = QRect(20, cy - 14, viewport.width() - 40, 24)
            painter.drawText(text_rect, Qt.AlignHCenter | Qt.AlignVCenter, self.empty_text)
            if self.empty_hint:
                painter.setFont(ui_font(11, 400))
                painter.setPen(QColor("#5c7391"))
                hint_rect = QRect(24, cy + 12, viewport.width() - 48, 40)
                painter.drawText(hint_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self.empty_hint)
        if self._drag_over:
            r = viewport.adjusted(8, 8, -8, -8)
            painter.setBrush(QColor(56, 189, 248, 22))
            pen = QPen(QColor(56, 189, 248, 200), 2, Qt.DashLine)
            pen.setDashPattern([5, 4])
            painter.setPen(pen)
            painter.drawRoundedRect(r, 10, 10)
            font = ui_font(12, 700)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(self.drop_hint) + 28
            pill = QRect(viewport.center().x() - tw // 2, viewport.bottom() - 46, tw, 28)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ACCENT))
            painter.drawRoundedRect(pill, 14, 14)
            painter.setPen(QColor("#061722"))
            painter.drawText(pill, Qt.AlignCenter, self.drop_hint)
        if self._loading:
            # nakładka na czas listowania zdalnego katalogu (UI pozostaje responsywne)
            painter.fillRect(viewport, QColor("#0d1727"))
            cx, cy = viewport.center().x(), viewport.center().y()
            ring = QRectF(cx - 17, cy - 56, 34, 34)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#233a56"), 3.5))
            painter.drawEllipse(ring)
            painter.setPen(QPen(QColor(ACCENT), 3.5, Qt.SolidLine, Qt.RoundCap))
            start_angle = int((-self._loading_frame * 15) * 16)
            painter.drawArc(ring, start_angle, 100 * 16)
            dots = "." * (1 + (self._loading_frame // 4) % 3)
            painter.setFont(ui_font(13, 600))
            painter.setPen(QColor("#cbdcef"))
            painter.drawText(QRect(20, cy - 4, max(1, viewport.width() - 40), 24), Qt.AlignHCenter | Qt.AlignVCenter, "Wczytywanie katalogu" + dots)
            painter.setFont(ui_font(11, 400))
            painter.setPen(QColor("#6f86a5"))
            painter.drawText(QRect(20, cy + 20, max(1, viewport.width() - 40), 22), Qt.AlignHCenter | Qt.AlignVCenter, "Serwer może potrzebować chwili…")
        painter.end()


class FilePane(QFrame):
    selectionChanged = Signal()
    pathSubmitted = Signal(str)
    upRequested = Signal()
    refreshRequested = Signal()
    homeRequested = Signal()
    rootRequested = Signal(str)
    newFolderRequested = Signal()
    newFileRequested = Signal()
    activateRequested = Signal(object)
    contextMenuRequested = Signal(object)
    dropReceived = Signal(dict)

    def __init__(self, side: str, session_id: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.side = side
        self.session_id = session_id
        self._free: int | None = None
        self._connected = False
        self._loading = False
        self.setObjectName("paneCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # -- nagłówek panelu
        header = QWidget()
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 12, 10, 8)
        hl.setSpacing(10)
        if side == "local":
            badge_icon, badge_color = "monitor", ACCENT
            title_text, subtitle_text = "KOMPUTER LOKALNY", socket.gethostname() or "Komputer lokalny"
        else:
            badge_icon, badge_color = "server", ACCENT_TEAL
            title_text, subtitle_text = "SERWER VPS", "SFTP"
        badge = make_badge(badge_icon, badge_color, box=32, icon_size=17, object_name="paneIcon", prop=("side", side))
        hl.addWidget(badge)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(1)
        title = QLabel(title_text)
        title.setObjectName("paneTitle")
        tf = ui_font(11, 700)
        tf.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        title.setFont(tf)
        titles.addWidget(title)
        self.subtitle_label = ElidedLabel(subtitle_text)
        self.subtitle_label.setObjectName("paneSubtitle")
        self.subtitle_label.setFont(ui_font(11, 400))
        titles.addWidget(self.subtitle_label)
        hl.addLayout(titles, 1)
        self.new_file_btn = icon_button("file-plus", "Nowy plik (Shift+F7)", MUTED, 16, 30)
        self.new_btn = icon_button("folder-plus", "Nowy folder (F7)", MUTED, 16, 30)
        self.refresh_btn = icon_button("refresh", "Odśwież (Ctrl+R)", MUTED, 16, 30)
        self.new_file_btn.clicked.connect(self.newFileRequested.emit)
        self.new_btn.clicked.connect(self.newFolderRequested.emit)
        self.refresh_btn.clicked.connect(self.refreshRequested.emit)
        hl.addWidget(self.new_file_btn, 0, Qt.AlignVCenter)
        hl.addWidget(self.new_btn, 0, Qt.AlignVCenter)
        hl.addWidget(self.refresh_btn, 0, Qt.AlignVCenter)
        root.addWidget(header)

        # -- pasek ścieżki
        path_row = QWidget()
        pl = QHBoxLayout(path_row)
        pl.setContentsMargins(12, 0, 12, 10)
        pl.setSpacing(6)
        if side == "local":
            self.root_btn = menu_button("hard-drive", "Szybki wybór lokalizacji", MUTED, 16, 30)
            self._roots_menu = QMenu(self.root_btn)
            self._roots_menu.aboutToShow.connect(self._fill_roots_menu)
            self.root_btn.setMenu(self._roots_menu)
            pl.addWidget(self.root_btn)
            self.home_btn = None
        else:
            self.root_btn = None
            self.home_btn = icon_button("home", "Katalog domowy na serwerze", MUTED, 16, 30)
            self.home_btn.clicked.connect(self.homeRequested.emit)
            pl.addWidget(self.home_btn)
        self.up_btn = icon_button("arrow-up", "Katalog nadrzędny", MUTED, 16, 30)
        self.up_btn.clicked.connect(self.upRequested.emit)
        pl.addWidget(self.up_btn)
        self.path_edit = QLineEdit()
        self.path_edit.setObjectName("pathEdit")
        self.path_edit.addAction(make_icon("folder" if side == "local" else "server", FAINT, 14), QLineEdit.LeadingPosition)
        self.path_edit.setPlaceholderText("Ścieżka katalogu…")
        self.path_edit.returnPressed.connect(lambda: self.pathSubmitted.emit(self.path_edit.text()))
        pl.addWidget(self.path_edit, 1)
        root.addWidget(path_row)

        # -- tabela
        self.model = FileTableModel(side, session_id, self)
        self.table = FileTableView()
        self.table.setModel(self.model)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.empty_text = "Ten katalog jest pusty"
        self.table.empty_hint = "Przeciągnij i upuść pliki tutaj, aby je przesłać na serwer." if side == "remote" else ""
        self.table.drop_hint = "Upuść, aby przesłać na serwer" if side == "remote" else "Upuść, aby pobrać na komputer"
        header_view = self.table.horizontalHeader()
        widths = _COL_WIDTHS_LOCAL if side == "local" else _COL_WIDTHS_REMOTE
        header_view.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            header_view.setSectionResizeMode(col, QHeaderView.Fixed)
            header_view.resizeSection(col, widths[col])
        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.table.activated.connect(self._on_activated)
        self.table.contextMenuRequested.connect(self.contextMenuRequested.emit)
        self.table.set_drop_handlers(self._can_drop, self._perform_drop, self._default_drop_action)
        root.addWidget(self.table, 1)

        # -- stopka
        footer = QFrame()
        footer.setObjectName("paneFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(14, 7, 14, 8)
        fl.setSpacing(8)
        self.footer_left = QLabel("0 elementów")
        self.footer_left.setObjectName("paneFooterText")
        self.footer_right = QLabel("")
        self.footer_right.setObjectName("paneFooterText")
        self.footer_right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fl.addWidget(self.footer_left, 1)
        fl.addWidget(self.footer_right, 0)
        root.addWidget(footer)

    # -- API -----------------------------------------------------------------
    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)

    def set_listing(self, path: str, entries: list[FileEntry], free_bytes: int | None = None, select_paths: list[str] | None = None) -> None:
        self._free = free_bytes
        self.path_edit.setText(path)
        self.model.set_entries(entries)
        if select_paths:
            self.select_paths(select_paths)
        self._update_footer()

    def selected_entries(self) -> list[FileEntry]:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows(0)})
        result: list[FileEntry] = []
        for row in rows:
            entry = self.model.entry_at(row)
            if entry is not None:
                result.append(entry)
        return result

    def selected_paths(self) -> list[str]:
        return [e.path for e in self.selected_entries()]

    def current_entry(self) -> FileEntry | None:
        idx = self.table.currentIndex()
        if idx.isValid():
            return self.model.entry_at(idx.row())
        return None

    def select_paths(self, paths: list[str]) -> None:
        wanted = set(paths)
        if not wanted:
            return
        selection = self.table.selectionModel()
        first_index = None
        selection.clearSelection()
        for row in range(self.model.rowCount()):
            entry = self.model.entry_at(row)
            if entry is not None and entry.path in wanted:
                idx = self.model.index(row, 0)
                selection.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
                if first_index is None:
                    first_index = idx
        if first_index is not None:
            # setCurrentIndex() na widoku potrafi skasować zaznaczenie, gdy w danym
            # momencie wciśnięty jest Ctrl/Shift (np. podczas Ctrl+R) — ustawiamy
            # bieżący indeks bezpośrednio w modelu zaznaczenia, z NoUpdate.
            selection.setCurrentIndex(first_index, QItemSelectionModel.NoUpdate)
            self.table.scrollTo(first_index, QAbstractItemView.EnsureVisible)

    def focus_table(self) -> None:
        self.table.setFocus()

    def focus_path(self) -> None:
        self.path_edit.setFocus()
        self.path_edit.selectAll()

    def is_loading(self) -> bool:
        return self._loading

    def set_loading(self, loading: bool) -> None:
        """Włącz/wyłącz nakładkę „Wczytywanie…” (panel pozostaje responsywny)."""
        loading = bool(loading)
        self._loading = loading
        self.table.set_loading_state(loading)
        self._apply_enabled_state()
        self._update_footer()

    def set_free_space(self, free_bytes: int | None) -> None:
        self._free = free_bytes
        self._update_footer()

    def _apply_enabled_state(self) -> None:
        connected = self._connected
        busy = self._loading
        self.table.setEnabled(connected and not busy)
        self.path_edit.setEnabled(connected)
        self.up_btn.setEnabled(connected)
        self.new_file_btn.setEnabled(connected and not busy)
        self.new_btn.setEnabled(connected and not busy)
        self.refresh_btn.setEnabled(connected)
        if self.home_btn is not None:
            self.home_btn.setEnabled(connected)
        if self.root_btn is not None:
            self.root_btn.setEnabled(connected)

    def set_connected(self, connected: bool) -> None:
        self._connected = bool(connected)
        if not self._connected and self._loading:
            self._loading = False
            self.table.set_loading_state(False)
        self._apply_enabled_state()

    # -- zdarzenia wewnętrzne ------------------------------------------------
    def _fill_roots_menu(self) -> None:
        menu = self._roots_menu
        menu.clear()
        for label, path, icon_name in localfs.local_roots():
            if label == path or path in label:
                text = label
            else:
                text = f"{label}   ({localfs.display_path(path)})"
            act = menu.addAction(make_icon(icon_name, ACCENT if icon_name == "home" else MUTED, 15), text)
            act.triggered.connect(lambda _checked=False, p=path: self.rootRequested.emit(p))

    def _on_selection_changed(self, *_args) -> None:
        self._update_footer()
        self.selectionChanged.emit()

    def _on_activated(self, index: QModelIndex) -> None:
        entry = self.model.entry_at(index.row())
        if entry is not None:
            self.activateRequested.emit(entry)

    def _update_footer(self) -> None:
        if self._loading:
            self.footer_left.setText("Wczytywanie katalogu…")
            self.footer_right.setText("")
            self.footer_right.setVisible(False)
            return
        count = self.model.rowCount()
        selected = len(self.table.selectionModel().selectedRows(0))
        text = f"{count} {plural_pl(count, 'element', 'elementy', 'elementów')}"
        if selected:
            text += f"  •  zaznaczono {selected}"
        self.footer_left.setText(text)
        if self._free is not None:
            self.footer_right.setText(f"Wolne: {format_size(self._free)}")
            self.footer_right.setVisible(True)
        else:
            self.footer_right.setText("")
            self.footer_right.setVisible(False)

    # -- drag & drop ---------------------------------------------------------
    @staticmethod
    def _payload(mime: QMimeData) -> dict | None:
        if not mime.hasFormat(MIME_TYPE):
            return None
        try:
            raw = bytes(mime.data(MIME_TYPE)).decode("utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _default_drop_action(self, mime: QMimeData) -> Qt.DropAction:
        payload = self._payload(mime)
        if payload is not None and payload.get("session") == self.session_id:
            return Qt.MoveAction if payload.get("side") == self.side else Qt.CopyAction
        return Qt.CopyAction

    def _can_drop(self, mime: QMimeData) -> bool:
        payload = self._payload(mime)
        if payload is not None:
            return payload.get("session") == self.session_id and bool(payload.get("items"))
        if mime.hasUrls():
            return any(u.isLocalFile() and os.path.exists(u.toLocalFile()) for u in mime.urls())
        return False

    def _perform_drop(self, mime: QMimeData, action: Qt.DropAction = Qt.CopyAction, target_entry=None) -> None:
        target_dir = target_entry.path if target_entry is not None and getattr(target_entry, "is_dir", False) else None
        payload = self._payload(mime)
        if payload is not None and payload.get("session") == self.session_id:
            self.dropReceived.emit({
                "kind": "internal",
                "side": payload.get("side"),
                "items": payload.get("items") or [],
                "action": "move" if action == Qt.MoveAction else "copy",
                "target_dir": target_dir,
            })
            return
        if mime.hasUrls():
            paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and os.path.exists(u.toLocalFile())]
            if paths:
                self.dropReceived.emit({
                    "kind": "external",
                    "paths": paths,
                    "target_dir": target_dir,
                })

    def set_clipboard_cut(self, paths: set[str] | list[str]) -> None:
        self.model.set_cut_paths(paths)
