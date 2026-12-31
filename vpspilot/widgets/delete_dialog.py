"""Nieblokujące okno postępu usuwania (można dalej korzystać z programu)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QProgressBar

from ..formatting import plural_pl
from .common import ElidedLabel
from .dialogs import BaseDialog


class DeleteProgressDialog(BaseDialog):
    def __init__(self, parent, side: str, names: list[str], on_cancel: Callable[[], None]):
        if side == "remote":
            title = "Usuwanie z serwera"
            where = "na serwerze"
        else:
            title = "Usuwanie z komputera"
            where = "na komputerze"
        if len(names) == 1:
            subtitle = names[0]
        else:
            shown = ", ".join(names[:3])
            more = f" i {len(names) - 3} więcej" if len(names) > 3 else ""
            subtitle = f"{len(names)} {plural_pl(len(names), 'element', 'elementy', 'elementów')}: {shown}{more}"
        super().__init__(parent, title, subtitle, icon_name="trash", level="danger", width=520, closable=False)
        # okno narzędziowe: nie pokazuje się w pasku zadań i nie blokuje aplikacji
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self._on_cancel = on_cancel
        self._cancel_requested = False

        self.count_label = QLabel("Przygotowywanie do usunięcia…")
        self.count_label.setObjectName("dialogMessage")
        self.body.addWidget(self.count_label)
        self.bar = QProgressBar()
        self.bar.setObjectName("transferBar")
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setProperty("state", "running")
        self.body.addWidget(self.bar)
        self.current_label = ElidedLabel("", mode=Qt.ElideMiddle)
        self.current_label.setObjectName("dialogDetail")
        self.current_label.setMinimumWidth(200)
        self.body.addWidget(self.current_label)
        hint = QLabel(f"Usuwanie {where} jest nieodwracalne. Możesz dalej korzystać z programu — okno można zostawić w tle.")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)
        self.body.addWidget(hint)

        self.cancel_btn = self.add_footer_button("Anuluj", "secondary", icon_name="x", on_click=self._cancel_clicked)

    def _cancel_clicked(self) -> None:
        if self._cancel_requested:
            return
        self._cancel_requested = True
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Anulowanie…")
        self.bar.setProperty("state", "cancelled")
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.count_label.setText("Anulowanie — kończę bieżącą operację…")
        try:
            self._on_cancel()
        except Exception:
            pass

    def reject(self) -> None:  # type: ignore[override]
        # Esc / zamknięcie okna = anulowanie, ale okno znika dopiero po zakończeniu wątku
        self._cancel_clicked()

    def set_progress(self, removed: int, path: str) -> None:
        self.count_label.setText(f"Usunięto: {removed} {plural_pl(removed, 'element', 'elementy', 'elementów')}")
        self.current_label.setText(path or "")

    def dismiss(self) -> None:
        self.hide()
        self.deleteLater()
