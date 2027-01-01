"""Okno importu zapisanych serwerów z WinSCP i FileZilla."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem

from ..importers import ImportedServer
from .dialogs import BaseDialog


class ImportDialog(BaseDialog):
    """Pokazuje znalezione serwery z zaznaczaniem i pozwala wybrać do importu."""

    def __init__(
        self,
        parent,
        servers: list[ImportedServer],
        existing_keys: set[tuple[str, str, int, str]] | None = None,
        problems: list[str] | None = None,
    ):
        self._servers = list(servers)
        self._existing_keys = set(existing_keys or set())
        self._problems = list(problems or [])

        found = len(self._servers)
        importable = sum(1 for s in self._servers if self._is_importable(s))
        existing_count = sum(1 for s in self._servers if s.supported and s.key() in self._existing_keys)
        unsupported_count = sum(1 for s in self._servers if not s.supported)
        subtitle = f"Znaleziono {found} zapisanych serwerów (WinSCP / FileZilla)."
        super().__init__(parent, "Importuj serwery", subtitle, "download", "accent", width=860)

        summary_parts = [f"do zaimportowania: {importable}"]
        if existing_count:
            summary_parts.append(f"już w VPS Pilot: {existing_count}")
        if unsupported_count:
            summary_parts.append(f"nieobsługiwane: {unsupported_count}")
        self.summary_label = QLabel("  •  ".join(summary_parts) + ".")
        self.summary_label.setObjectName("dialogMessage")
        self.summary_label.setWordWrap(True)
        self.body.addWidget(self.summary_label)

        if self._problems:
            warn = QLabel("Uwagi: " + "; ".join(self._problems[:3]))
            warn.setObjectName("fieldHint")
            warn.setWordWrap(True)
            self.body.addWidget(warn)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.select_all_btn = self._small_button("Zaznacz wszystkie", self._select_all)
        self.select_none_btn = self._small_button("Odznacz wszystkie", self._select_none)
        tools.addWidget(self.select_all_btn)
        tools.addWidget(self.select_none_btn)
        tools.addStretch(1)
        self.body.addLayout(tools)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("importList")
        self.list_widget.setMinimumHeight(280)
        self.list_widget.setMaximumHeight(360)
        self.list_widget.setWordWrap(True)
        self.list_widget.setTextElideMode(Qt.ElideRight)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_widget.setStyleSheet(
            "QListWidget#importList { background: #0d1727; border: 1px solid #1e314a; border-radius: 8px; "
            "color: #dce7f5; outline: none; font-size: 12px; } "
            "QListWidget#importList::item { padding: 7px 8px; border-bottom: 1px solid #16263d; } "
            "QListWidget#importList::item:selected { background: #17395a; color: #ffffff; }"
        )
        self._items: list[tuple[QListWidgetItem, ImportedServer]] = []
        for server in self._servers:
            item = QListWidgetItem(self._format_item(server))
            item.setData(Qt.UserRole, server)
            item.setToolTip(self._tooltip(server))
            if self._is_importable(server):
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
            else:
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                item.setForeground(QColor("#617692"))
            self.list_widget.addItem(item)
            self._items.append((item, server))
        self.list_widget.itemChanged.connect(lambda _item: self._update_import_button())
        self.body.addWidget(self.list_widget)

        self.remember_box = QCheckBox("Zapamiętaj hasła z importu (szyfrowane lokalnie)")
        self.remember_box.setChecked(True)
        self.body.addWidget(self.remember_box)
        hint = QLabel(
            "Hasła z WinSCP i FileZilla są przenoszone do szyfrowanego sejfu VPS Pilot. "
            "Jeśli odznaczysz tę opcję, program zapyta o hasło przy pierwszym połączeniu."
        )
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)
        self.body.addWidget(hint)

        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.import_btn = self.add_footer_button(
            "Importuj zaznaczone", "primary", icon_name="download", default=True, on_click=self._on_import
        )
        self._update_import_button()

    def _small_button(self, text: str, callback):
        from PySide6.QtWidgets import QPushButton

        btn = QPushButton(text)
        btn.setObjectName("ghostBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(callback)
        return btn

    def _is_importable(self, server: ImportedServer) -> bool:
        return bool(server.supported and server.key() not in self._existing_keys)

    def _format_item(self, server: ImportedServer) -> str:
        proto = server.protocol.upper()
        user_at = f"{server.username}@{server.host}:{server.port}"
        if not server.supported:
            reason = server.note or "nieobsługiwany protokół"
            return f"{server.base_name}  —  {user_at}  [{server.source_label}]  —  pominięto: {reason}"
        if server.key() in self._existing_keys:
            return f"{server.base_name}  —  {user_at}  [{proto}, {server.source_label}]  —  już jest w VPS Pilot"
        pwd = "hasło zapisane" if server.has_password else "brak hasła"
        extra = f"  •  {server.note}" if server.note else ""
        return f"{server.base_name}  —  {user_at}  [{proto}, {pwd}, {server.source_label}]{extra}"

    def _tooltip(self, server: ImportedServer) -> str:
        lines = [
            f"Nazwa: {server.base_name}",
            f"Źródło: {server.source_label}",
            f"Protokół: {server.protocol.upper()}" + (f" ({server.note})" if server.note else ""),
            f"Serwer: {server.host}:{server.port}",
            f"Użytkownik: {server.username}",
            f"Hasło: {'zapisane (zostanie zaimportowane)' if server.has_password else 'brak'}",
        ]
        if server.remote_dir:
            lines.append(f"Katalog zdalny: {server.remote_dir}")
        if server.local_dir:
            lines.append(f"Katalog lokalny: {server.local_dir}")
        return "\n".join(lines)

    def _select_all(self) -> None:
        for item, server in self._items:
            if self._is_importable(server):
                item.setCheckState(Qt.Checked)

    def _select_none(self) -> None:
        for item, server in self._items:
            if self._is_importable(server):
                item.setCheckState(Qt.Unchecked)

    def _update_import_button(self) -> None:
        count = len(self.selected_servers())
        self.import_btn.setEnabled(count > 0)
        self.import_btn.setText(f"Importuj zaznaczone ({count})" if count else "Importuj zaznaczone")

    def _on_import(self) -> None:
        if not self.selected_servers():
            return
        self.accept()

    def selected_servers(self) -> list[ImportedServer]:
        selected: list[ImportedServer] = []
        for item, server in self._items:
            if self._is_importable(server) and item.checkState() == Qt.Checked:
                selected.append(server)
        return selected

    def remember_passwords(self) -> bool:
        return bool(self.remember_box.isChecked())
