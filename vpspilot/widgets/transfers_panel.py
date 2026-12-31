"""Panel kolejki transferów (dolna sekcja sesji)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..formatting import format_size, format_speed, plural_pl
from ..icons import ACCENT_TEAL, MUTED, icon, pixmap
from ..transfers import TransferManager, TransferTask
from .common import ElidedLabel, icon_button, make_badge, make_button

# Przy dużych kolejkach (katalog z tysiącami plików) nie tworzymy tysięcy
# widgetów wierszy — okno pokazuje ograniczoną listę roboczą.
_MAX_ACTIVE_ROWS = 40
_MAX_TOTAL_ROWS = 90


class TransferRow(QFrame):
    def __init__(self, manager: TransferManager, task: TransferTask, parent: QWidget | None = None):
        super().__init__(parent)
        self.manager = manager
        self.task_id = task.id
        self._state = ""
        self.setObjectName("transferRow")
        self.setFixedHeight(56)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 7, 6, 7)
        layout.setSpacing(10)

        self.badge = make_badge("upload", ACCENT_TEAL, box=32, icon_size=16, object_name="transferIconBadge", prop=("direction", task.direction))
        layout.addWidget(self.badge, 0, Qt.AlignVCenter)

        middle = QVBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(5)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)
        self.name_label = ElidedLabel(task.name)
        self.name_label.setObjectName("transferName")
        self.name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top_row.addWidget(self.name_label, 1)
        self.percent_label = QLabel("0%")
        self.percent_label.setObjectName("transferPercent")
        self.percent_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top_row.addWidget(self.percent_label, 0)
        middle.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(10)
        self.bar = QProgressBar()
        self.bar.setObjectName("transferBar")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setFixedHeight(6)
        self.bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bottom_row.addWidget(self.bar, 1)
        self.meta_label = QLabel("")
        self.meta_label.setObjectName("transferMeta")
        self.meta_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.meta_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.meta_label.setMaximumWidth(320)
        bottom_row.addWidget(self.meta_label, 0)
        middle.addLayout(bottom_row)
        layout.addLayout(middle, 1)

        self.cancel_btn = icon_button("x", "Anuluj transfer", "#f0a9b3", 14, 30)
        self.retry_btn = icon_button("rotate-ccw", "Spróbuj ponownie", "#93c5fd", 14, 30)
        self.remove_btn = icon_button("trash", "Usuń z listy", MUTED, 14, 30)
        self.cancel_btn.clicked.connect(lambda: self.manager.cancel(self.task_id))
        self.retry_btn.clicked.connect(lambda: self.manager.retry(self.task_id))
        self.remove_btn.clicked.connect(lambda: self.manager.remove(self.task_id))
        layout.addWidget(self.cancel_btn, 0, Qt.AlignVCenter)
        layout.addWidget(self.retry_btn, 0, Qt.AlignVCenter)
        layout.addWidget(self.remove_btn, 0, Qt.AlignVCenter)

        self.update_task(task)

    def update_task(self, task: TransferTask) -> None:
        self.name_label.setText(task.name)
        self.name_label.setToolTip(f"{task.local_path}\n↔ {task.remote_path}")
        state = task.status
        self.bar.setProperty("state", state)
        if state != self._state:
            self.bar.style().unpolish(self.bar)
            self.bar.style().polish(self.bar)
            self._state = state

        self.cancel_btn.setVisible(state in ("pending", "running"))
        self.retry_btn.setVisible(state in ("error", "cancelled"))
        self.remove_btn.setVisible(state in ("done", "error", "cancelled"))

        if state == "pending":
            self.bar.setRange(0, 1000)
            self.bar.setValue(0)
            self.percent_label.setText("0%")
            total = format_size(task.total) if task.total > 0 else ""
            self.meta_label.setText(f"Oczekuje w kolejce{(' • ' + total) if total else ''}")
            self.meta_label.setToolTip("")
        elif state == "running":
            if task.total > 0:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(task.progress * 1000))
                self.percent_label.setText(f"{int(task.progress * 100)}%")
                self.meta_label.setText(f"{format_size(task.transferred)} / {format_size(task.total)}  •  {format_speed(task.speed)}")
            else:
                self.bar.setRange(0, 0)
                self.percent_label.setText("…")
                self.meta_label.setText(f"{format_size(task.transferred)}  •  {format_speed(task.speed)}")
            self.meta_label.setToolTip("")
        elif state == "done":
            self.bar.setRange(0, 1000)
            self.bar.setValue(1000)
            self.percent_label.setText("100%")
            self.meta_label.setText(f"Ukończono  •  {format_size(max(task.total, task.transferred))}")
            self.meta_label.setToolTip("")
        elif state == "error":
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(task.progress * 1000))
            self.percent_label.setText("Błąd")
            text = task.error or "Wystąpił błąd transferu"
            self.meta_label.setText(text if len(text) <= 46 else text[:43].rstrip() + "…")
            self.meta_label.setToolTip(text)
        else:  # cancelled
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(task.progress * 1000))
            self.percent_label.setText("Anulowano")
            self.meta_label.setText(f"Przerwano  •  {format_size(task.transferred)}")
            self.meta_label.setToolTip("")


class TransferPanel(QFrame):
    def __init__(self, manager: TransferManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.manager = manager
        self._rows: dict[str, TransferRow] = {}
        self._row_status: dict[str, str] = {}
        self._collapsed = False
        self.setObjectName("transferPanel")
        # Koalescencja odświeżeń nagłówka przy setkach/tysiącach zadań w kolejce.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(35)
        self._refresh_timer.timeout.connect(self.refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget()
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 9, 14, 8)
        hl.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(pixmap("arrow-up-down", ACCENT_TEAL, 16))
        ic.setFixedSize(18, 18)
        hl.addWidget(ic)
        title = QLabel("Kolejka transferów")
        title.setObjectName("transferTitle")
        hl.addWidget(title)
        self.count_badge = QLabel("0")
        self.count_badge.setObjectName("transferCountBadge")
        self.count_badge.setAlignment(Qt.AlignCenter)
        hl.addWidget(self.count_badge)
        self.summary_label = ElidedLabel("")
        self.summary_label.setObjectName("transferSummary")
        self.summary_label.setMinimumWidth(60)
        hl.addWidget(self.summary_label, 1)
        self.clear_btn = make_button("Wyczyść ukończone", "ghost", "check", "#7dd3fc")
        self.clear_btn.clicked.connect(self.manager.clear_finished)
        hl.addWidget(self.clear_btn)
        self.cancel_all_btn = make_button("Anuluj wszystkie", "ghost", "square", "#f0a9b3")
        self.cancel_all_btn.clicked.connect(self.manager.cancel_all)
        hl.addWidget(self.cancel_all_btn)
        self.collapse_btn = icon_button("chevron-down", "Zwiń kolejkę", MUTED, 16, 30)
        self.collapse_btn.clicked.connect(self._toggle_collapse)
        hl.addWidget(self.collapse_btn)
        root.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(68)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.body = QWidget()
        self.body.setObjectName("transferBody")
        self.body.setStyleSheet("QWidget#transferBody { background: transparent; }")
        self.rows_layout = QVBoxLayout(self.body)
        self.rows_layout.setContentsMargins(14, 0, 14, 12)
        self.rows_layout.setSpacing(7)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(self.body)
        root.addWidget(self.scroll)

        self.manager.taskAdded.connect(self._on_task_added)
        self.manager.taskUpdated.connect(self._on_task_updated)
        self.manager.taskRemoved.connect(self._on_task_removed)
        self.manager.queueChanged.connect(self._schedule_refresh)
        for task_id in self.manager.task_ids():
            self._on_task_added(task_id)
        self.refresh()

    def _schedule_refresh(self) -> None:
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    # -- reakcje -------------------------------------------------------------
    def _update_body_height(self) -> None:
        visible_rows = max(1, min(len(self._rows), 3))
        # 56 px wiersz + 7 px odstępu + 12 px dolnego marginesu
        self.scroll.setFixedHeight(visible_rows * 56 + (visible_rows - 1) * 7 + 12)

    def _create_row(self, task_id: str, task: TransferTask) -> TransferRow:
        row = TransferRow(self.manager, task)
        self._rows[task_id] = row
        self._row_status[task_id] = task.status
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)
        return row

    def _remove_row(self, task_id: str) -> bool:
        row = self._rows.pop(task_id, None)
        self._row_status.pop(task_id, None)
        if row is None:
            return False
        self.rows_layout.removeWidget(row)
        row.setParent(None)
        row.deleteLater()
        return True

    def _active_shown(self) -> int:
        return sum(1 for status in self._row_status.values() if status in ("pending", "running"))

    def _ensure_row_capacity(self) -> bool:
        if len(self._rows) < _MAX_TOTAL_ROWS:
            return True
        # zwolnij miejsce: najpierw najstarsze zakończone/anulowane, potem najstarszy błąd
        for statuses in (("done", "cancelled"), ("error",)):
            for tid in list(self._rows.keys()):
                if self._row_status.get(tid) in statuses:
                    self._remove_row(tid)
                    return True
        return False

    def _fill_active_slots(self) -> bool:
        """Uzupełnia okno aktywnych zadań, gdy w kolejce jest ich więcej niż limit."""
        created = False
        while self._active_shown() < _MAX_ACTIVE_ROWS:
            candidate: tuple[str, TransferTask] | None = None
            for tid in self.manager.task_ids():
                if tid in self._rows:
                    continue
                task = self.manager.get(tid)
                if task is not None and task.active:
                    candidate = (tid, task)
                    break
            if candidate is None:
                break
            if not self._ensure_row_capacity():
                break
            self._create_row(candidate[0], candidate[1])
            created = True
        if created:
            self._update_body_height()
        return created

    def _on_task_added(self, task_id: str) -> None:
        if task_id in self._rows:
            return
        task = self.manager.get(task_id)
        if task is None:
            return
        created = False
        if task.active:
            if self._active_shown() < _MAX_ACTIVE_ROWS and self._ensure_row_capacity():
                self._create_row(task_id, task)
                created = True
        elif self._ensure_row_capacity():
            self._create_row(task_id, task)
            created = True
        self.setVisible(True)
        if created:
            self._update_body_height()
            QTimer.singleShot(0, self._scroll_to_bottom)

    def _on_task_updated(self, task_id: str) -> None:
        task = self.manager.get(task_id)
        if task is None:
            return
        row = self._rows.get(task_id)
        if row is not None:
            row.update_task(task)
            self._row_status[task_id] = task.status
        elif task.status == "error" and self._ensure_row_capacity():
            # błędy pokazujemy także dla zadań spoza okna, żeby można było je ponowić
            self._create_row(task_id, task)
            self._update_body_height()
        if not task.active:
            if self._fill_active_slots():
                self.setVisible(True)
        elif row is None:
            self._fill_active_slots()

    def _on_task_removed(self, task_id: str) -> None:
        self._remove_row(task_id)
        self._fill_active_slots()
        self._update_body_height()
        self._schedule_refresh()

    def _scroll_to_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        self.scroll.setVisible(not self._collapsed)
        self.collapse_btn.setIcon(icon("chevron-up" if self._collapsed else "chevron-down", MUTED, 16))
        self.collapse_btn.setToolTip("Rozwiń kolejkę" if self._collapsed else "Zwiń kolejkę")

    def refresh(self) -> None:
        s = self.manager.summary()
        total = s["total"]
        self.count_badge.setText(str(total))
        self.setVisible(total > 0)
        if total == 0:
            self.summary_label.setText("Brak transferów")
            self.clear_btn.setEnabled(False)
            self.cancel_all_btn.setEnabled(False)
            return
        parts: list[str] = []
        if s["running"]:
            parts.append(f"{s['running']} {plural_pl(s['running'], 'w toku', 'w toku', 'w toku')}")
        if s["pending"]:
            parts.append(f"{s['pending']} w kolejce")
        if s["running"] and s["speed"] > 0:
            parts.append(format_speed(s["speed"]))
        if not parts:
            if s["done"]:
                parts.append(f"Ukończono: {s['done']}")
            if s["error"]:
                parts.append(f"Błędy: {s['error']}")
            if s["cancelled"]:
                parts.append(f"Anulowane: {s['cancelled']}")
        summary = "  •  ".join(parts)
        hidden = total - len(self._rows)
        if hidden > 0:
            summary += f"  •  pokazano {len(self._rows)} z {total}"
        self.summary_label.setText(summary)
        self.clear_btn.setEnabled(s["finished"] > 0)
        self.cancel_all_btn.setEnabled(s["active"] > 0)
