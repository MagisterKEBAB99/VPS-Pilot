"""Okno sprawdzania i pobierania aktualizacji VPS Pilot."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPlainTextEdit, QProgressBar

from ..selfupdate import DownloadWorker, can_auto_install, expected_sha256_from_notes, install_downloaded_update
from ..updates import ReleaseInfo
from .dialogs import BaseDialog


class UpdateDialog(BaseDialog):
    """Pokazuje informację o nowej wersji (lub o aktualności) i pobiera aktualizację."""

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
        self.auto_install = bool(newer and can_auto_install(info))
        self._worker: DownloadWorker | None = None
        self._downloading = False
        self._close_after_cancel = False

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
            if self.auto_install:
                target = platform or info.platform_label
                size = f" ({info.asset_size / 1_048_576:.1f} MB)" if info.asset_size else ""
                self.asset_hint.setText(
                    f"Plik dla systemu {target}: {info.asset_name}{size}. Kliknij „Pobierz i zainstaluj” — "
                    "program pobierze aktualizację, zamknie się, zainstaluje nową wersję i uruchomi ją ponownie."
                )
            elif info.asset_url and info.asset_kind in ("windows", "linux"):
                target = platform or info.platform_label
                self.asset_hint.setText(
                    f"Plik dla systemu {target}: {info.asset_name}. Kliknij „Pobierz aktualizację”, aby otworzyć go w przeglądarce."
                )
            else:
                self.asset_hint.setText(
                    "Kliknij „Otwórz wydanie”, aby wybrać plik odpowiedni dla swojego systemu."
                )
            self.body.addWidget(self.asset_hint)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("transferBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setProperty("state", "running")
        self.progress_bar.hide()
        self.body.addWidget(self.progress_bar)
        self.download_label = QLabel("")
        self.download_label.setObjectName("fieldHint")
        self.download_label.setWordWrap(True)
        self.download_label.hide()
        self.body.addWidget(self.download_label)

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
        self.close_btn = self.add_footer_button("Zamknij", "secondary", on_click=self._close_clicked)
        if info.html_url:
            self.release_btn = self.add_footer_button(
                "Otwórz wydanie", "secondary", icon_name="external-link", on_click=self._open_release
            )
        if newer and self.download_url:
            label = "Pobierz i zainstaluj" if self.auto_install else "Pobierz aktualizację"
            self.download_btn = self.add_footer_button(
                label, "primary", icon_name="download", default=True, on_click=self._on_download_clicked
            )

    # -- ustawienia ----------------------------------------------------------
    def _on_auto_check_toggled(self, checked: bool) -> None:
        if self.store is not None:
            try:
                self.store.set_setting("check_updates", bool(checked))
            except Exception:
                pass

    # -- akcje pobierania ----------------------------------------------------
    def _open_release(self) -> None:
        if self.info.html_url:
            QDesktopServices.openUrl(QUrl(self.info.html_url))

    def _open_download(self) -> None:
        if self.download_url:
            QDesktopServices.openUrl(QUrl(self.download_url))

    def _on_download_clicked(self) -> None:
        if self.auto_install:
            self._start_download()
        else:
            self._open_download()

    def _start_download(self) -> None:
        if self._downloading or self._worker is not None:
            return
        url = self.download_url or ""
        if not url.lower().startswith(("http://", "https://")):
            self._open_download()
            return
        self._downloading = True
        self._worker = DownloadWorker(
            url,
            self.info.asset_name or "VPS-Pilot-update.bin",
            expected_sha256=expected_sha256_from_notes(self.info),
            expected_size=self.info.asset_size,
            parent=self,
        )
        self._worker.progress.connect(self._on_download_progress)
        self._worker.finished.connect(self._on_download_finished)
        self._worker.failed.connect(self._on_download_failed)
        self._worker.cancelled.connect(self._on_download_cancelled)
        self.progress_bar.setProperty("state", "running")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.download_label.setText("Pobieranie aktualizacji…")
        self.download_label.show()
        if self.download_btn is not None:
            self.download_btn.setEnabled(False)
            self.download_btn.setText("Pobieranie…")
        if self.release_btn is not None:
            self.release_btn.setEnabled(False)
        if self.auto_check_box is not None:
            self.auto_check_box.setEnabled(False)
        self._worker.start()

    def _on_download_progress(self, done: int, total: int) -> None:
        if total and total > 0:
            percent = min(100, int(done * 100 / total))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(percent)
            self.download_label.setText(
                f"Pobieranie… {done / 1_048_576:.1f} / {total / 1_048_576:.1f} MB ({percent}%)"
            )
        else:
            self.download_label.setText(f"Pobieranie… {done / 1_048_576:.1f} MB")

    def _on_download_finished(self, path: str) -> None:
        self._downloading = False
        self._worker = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.download_label.setText("Pobrano. Uruchamianie instalatora…")
        ok, error = install_downloaded_update(self.info, path)
        if not ok:
            self._show_download_error(error)
            return
        self._finished_install = True
        self.status_label.setText(
            "Instalowanie aktualizacji — program za chwilę zostanie zamknięty i uruchomiony ponownie."
        )
        if self.download_btn is not None:
            self.download_btn.setText("Instalowanie…")
            self.download_btn.setEnabled(False)
        self.close_btn.setEnabled(False)
        if self.release_btn is not None:
            self.release_btn.setEnabled(False)
        QTimer.singleShot(300, self._quit_for_update)

    def _quit_for_update(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        # Najpierw zamknij modalne okno i okna główne, żeby pętla zdarzeń na pewno się zakończyła.
        try:
            self.accept()
        except Exception:
            pass
        for widget in list(app.topLevelWidgets()):
            try:
                widget.hide()
            except Exception:
                pass
        app.quit()
        # Awaryjne wyjście, gdyby pętla Qt nie zdążyła się zakończyć (instalator już działa).
        QTimer.singleShot(400, lambda: os._exit(0))

    def _show_download_error(self, message: str) -> None:
        self._downloading = False
        self._worker = None
        self.progress_bar.setProperty("state", "error")
        self.progress_bar.style().unpolish(self.progress_bar)
        self.progress_bar.style().polish(self.progress_bar)
        self.download_label.setText(message)
        self.download_label.show()
        self.status_label.setText("Nie udało się zaktualizować programu.")
        if self.download_btn is not None:
            self.download_btn.setEnabled(True)
            self.download_btn.setText("Pobierz i zainstaluj")
        if self.release_btn is not None:
            self.release_btn.setEnabled(True)
        if self.auto_check_box is not None:
            self.auto_check_box.setEnabled(True)
        self.close_btn.setEnabled(True)

    def _on_download_failed(self, message: str) -> None:
        self._show_download_error(message)

    def _on_download_cancelled(self) -> None:
        self._downloading = False
        self._worker = None
        self.progress_bar.hide()
        self.download_label.hide()
        if self.download_btn is not None:
            self.download_btn.setEnabled(True)
            self.download_btn.setText("Pobierz i zainstaluj")
        if self.release_btn is not None:
            self.release_btn.setEnabled(True)
        if self.auto_check_box is not None:
            self.auto_check_box.setEnabled(True)
        if self._close_after_cancel:
            self._close_after_cancel = False
            super().reject()

    def _close_clicked(self) -> None:
        self.reject()

    def reject(self) -> None:  # type: ignore[override]
        if self._downloading and self._worker is not None:
            self._close_after_cancel = True
            self._worker.cancel()
            self.download_label.setText("Anulowanie pobierania…")
            self.close_btn.setEnabled(False)
            return
        super().reject()
