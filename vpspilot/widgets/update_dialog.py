"""Okno sprawdzania i pobierania aktualizacji VPS Pilot."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QLabel, QPlainTextEdit

from ..updates import ReleaseInfo
from .dialogs import BaseDialog


class UpdateDialog(BaseDialog):
    """Pokazuje informację o nowej wersji (lub o aktualności) i link do pobrania."""

    def __init__(
        self,
        parent,
        current_version: str,
        info: ReleaseInfo,
        store=None,
        newer: bool = False,
    ):
        self.info = info
        self.current_version = current_version
        self.newer = bool(newer)
        self.store = store
        self.download_url = info.download_url if newer else None

        if newer:
            title = "Dostępna aktualizacja"
            subtitle = f"Dostępna jest VPS Pilot {info.version} — masz wersję {current_version}."
            icon_name = "download"
        else:
            title = "Aktualizacja"
            subtitle = f"Masz najnowszą wersję VPS Pilot ({current_version})."
            icon_name = "check"

        super().__init__(parent, title, subtitle, icon_name, "accent", width=640)

        self.status_label = QLabel()
        self.status_label.setObjectName("dialogMessage")
        self.status_label.setWordWrap(True)
        if newer:
            self.status_label.setText(
                f"Dostępna jest nowsza wersja: <b>VPS Pilot {info.version}</b> (Twoja wersja: {current_version})."
            )
        else:
            self.status_label.setText(
                f"VPS Pilot {current_version} jest aktualny. Najnowsze wydanie na GitHubie: {info.version}."
            )
        self.status_label.setTextFormat(Qt.RichText)
        self.body.addWidget(self.status_label)

        if newer:
            self.asset_hint = QLabel()
            self.asset_hint.setObjectName("fieldHint")
            self.asset_hint.setWordWrap(True)
            platform = "Windows" if sys.platform.startswith("win") else ("Linux" if sys.platform.startswith("linux") else "")
            if info.asset_url and info.asset_kind in ("windows", "linux"):
                target = platform or info.platform_label
                self.asset_hint.setText(
                    f"Plik dla systemu {target}: {info.asset_name}. Kliknij „Pobierz aktualizację”, aby otworzyć go w przeglądarce."
                )
            else:
                self.asset_hint.setText(
                    "Kliknij „Otwórz wydanie na GitHubie” i wybierz plik odpowiedni dla swojego systemu."
                )
            self.body.addWidget(self.asset_hint)

        if info.notes:
            notes_label = QLabel(f"Informacje o wydaniu {info.version}:")
            notes_label.setObjectName("fieldLabel")
            self.body.addWidget(notes_label)
            self.notes = QPlainTextEdit()
            self.notes.setReadOnly(True)
            self.notes.setPlainText(info.notes)
            self.notes.setFixedHeight(190)
            self.notes.setStyleSheet(
                "QPlainTextEdit { background: #0c1728; border: 1px solid #223752; border-radius: 8px; "
                "padding: 8px; color: #c8d7ea; font-size: 12px; }"
            )
            self.body.addWidget(self.notes)
        else:
            self.notes = None

        self.auto_check_box: QCheckBox | None = None
        if store is not None:
            self.auto_check_box = QCheckBox("Sprawdzaj automatycznie aktualizacje przy starcie programu")
            self.auto_check_box.setChecked(store.get_setting("check_updates", True) is not False)
            self.auto_check_box.toggled.connect(self._on_auto_check_toggled)
            self.body.addWidget(self.auto_check_box)

        self.release_btn = None
        self.download_btn = None
        self.add_footer_button("Zamknij", "secondary", on_click=self.reject)
        if info.html_url:
            self.release_btn = self.add_footer_button(
                "Otwórz wydanie", "secondary", icon_name="external-link", on_click=self._open_release
            )
        if newer and self.download_url:
            self.download_btn = self.add_footer_button(
                "Pobierz aktualizację", "primary", icon_name="download", default=True, on_click=self._open_download
            )

    def _on_auto_check_toggled(self, checked: bool) -> None:
        if self.store is not None:
            try:
                self.store.set_setting("check_updates", bool(checked))
            except Exception:
                pass

    def _open_release(self) -> None:
        if self.info.html_url:
            QDesktopServices.openUrl(QUrl(self.info.html_url))

    def _open_download(self) -> None:
        if self.download_url:
            QDesktopServices.openUrl(QUrl(self.download_url))
