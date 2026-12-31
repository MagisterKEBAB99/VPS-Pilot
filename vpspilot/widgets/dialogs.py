"""Okna dialogowe VPS Pilot (spójne, ciemne, bez natywnej ramki)."""

from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..formatting import format_mode, plural_pl
from ..icons import ACCENT, ACCENT_AMBER, ACCENT_RED, MUTED, icon, pixmap
from .common import make_badge, make_button


# ---------------------------------------------------------------------------
# Bazowe okno
# ---------------------------------------------------------------------------

class BaseDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        subtitle: str = "",
        icon_name: str | None = None,
        level: str = "accent",
        width: int = 500,
        closable: bool = True,
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self._positioned = False
        self._drag_offset: QPoint | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(0)

        self.card = QFrame()
        self.card.setObjectName("dialogCard")
        self.card.setFixedWidth(width)
        outer.addWidget(self.card)

        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(42)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 160))
        self.card.setGraphicsEffect(shadow)

        self.vbox = QVBoxLayout(self.card)
        self.vbox.setContentsMargins(24, 22, 24, 20)
        self.vbox.setSpacing(0)

        self._header: QWidget | None = None
        if icon_name is not None or title:
            self._header = QWidget()
            header_layout = QHBoxLayout(self._header)
            header_layout.setContentsMargins(0, 0, 0, 0)
            header_layout.setSpacing(12)
            if icon_name:
                icon_color = {"danger": ACCENT_RED, "warning": ACCENT_AMBER}.get(level, ACCENT)
                badge = make_badge(icon_name, icon_color, box=40, icon_size=20, object_name="dialogIconBadge")
                if level in ("danger", "warning"):
                    badge.setProperty("level", level)
                header_layout.addWidget(badge, 0, Qt.AlignTop)
            titles = QVBoxLayout()
            titles.setContentsMargins(0, 0, 0, 0)
            titles.setSpacing(3)
            self.title_label = QLabel(title)
            self.title_label.setObjectName("dialogTitle")
            self.title_label.setWordWrap(True)
            titles.addWidget(self.title_label)
            self.subtitle_label = QLabel(subtitle)
            self.subtitle_label.setObjectName("dialogSubtitle")
            self.subtitle_label.setWordWrap(True)
            self.subtitle_label.setVisible(bool(subtitle))
            titles.addWidget(self.subtitle_label)
            header_layout.addLayout(titles, 1)
            if closable:
                close_btn = make_button("", "icon", "x", MUTED)
                close_btn.setIconSize(QSize(16, 16))
                close_btn.setFixedSize(30, 30)
                close_btn.setToolTip("Zamknij (Esc)")
                close_btn.clicked.connect(self.reject)
                header_layout.addWidget(close_btn, 0, Qt.AlignTop)
            self._header = self._header
            self.vbox.addWidget(self._header)
            self.vbox.addSpacing(18)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        self.vbox.addLayout(self.body)

        self.vbox.addSpacing(20)
        self.footer = QHBoxLayout()
        self.footer.setContentsMargins(0, 0, 0, 0)
        self.footer.setSpacing(8)
        self.footer.addStretch(1)
        self.vbox.addLayout(self.footer)

    # -- stopka --------------------------------------------------------------
    def add_footer_button(
        self,
        text: str,
        variant: str = "secondary",
        icon_name: str | None = None,
        icon_color: str | None = None,
        default: bool = False,
        on_click: Callable[[], None] | None = None,
    ) -> QPushButton:
        btn = make_button(text, variant, icon_name, icon_color)
        btn.setAutoDefault(default)
        btn.setDefault(default)
        if on_click is not None:
            btn.clicked.connect(on_click)
        self.footer.addWidget(btn)
        return btn

    def _error_widget(self, text: str = "") -> QFrame:
        frame = QFrame()
        frame.setObjectName("errorBanner")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(pixmap("alert-circle", ACCENT_RED, 16))
        ic.setFixedSize(18, 18)
        lay.addWidget(ic, 0, Qt.AlignTop)
        label = QLabel(text)
        label.setObjectName("errorText")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(label, 1)
        frame.setVisible(bool(text))
        frame._label = label  # type: ignore[attr-defined]
        return frame

    # -- pozycjonowanie / przeciąganie --------------------------------------
    def _center_on_parent(self) -> None:
        parent = self.parentWidget()
        screen = None
        if parent is not None:
            top = parent.window()
            screen = top.screen() or QGuiApplication.primaryScreen()
            geo = top.frameGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
        else:
            screen = QGuiApplication.primaryScreen()
            geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left(), min(x, avail.right() - self.width()))
            y = max(avail.top(), min(y, avail.bottom() - self.height()))
        self.move(x, y)

    def showEvent(self, event) -> None:  # type: ignore[override]
        self.adjustSize()
        if not self._positioned:
            self._positioned = True
            self._center_on_parent()
        super().showEvent(event)

    def _in_header(self, global_pos: QPoint) -> bool:
        if self._header is None:
            return False
        tl = self._header.mapToGlobal(QPoint(0, 0))
        return QRect(tl, self._header.size()).contains(global_pos)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton and self._in_header(event.globalPosition().toPoint()):
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                return
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        self._drag_offset = None
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# Komunikaty i potwierdzenia
# ---------------------------------------------------------------------------

class MessageDialog(BaseDialog):
    def __init__(self, parent, title: str, message: str, detail: str = "", level: str = "accent", icon_name: str = "info", ok_text: str = "Zamknij"):
        default_icon = {"danger": "alert-circle", "warning": "alert-triangle"}.get(level, "info")
        super().__init__(parent, title, "", icon_name or default_icon, level, width=500)
        msg = QLabel(message)
        msg.setObjectName("dialogMessage")
        msg.setWordWrap(True)
        msg.setTextFormat(Qt.PlainText)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.addWidget(msg)
        if detail:
            det = QLabel(detail)
            det.setObjectName("dialogDetail")
            det.setWordWrap(True)
            det.setTextFormat(Qt.PlainText)
            det.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.body.addSpacing(4)
            self.body.addWidget(det)
        self.add_footer_button(ok_text, "primary", default=True, on_click=self.accept)


def show_error(parent, title: str, message: str, detail: str = "") -> None:
    dlg = MessageDialog(parent, title, message, detail, level="danger", icon_name="alert-circle", ok_text="Zamknij")
    dlg.exec()


def show_info(parent, title: str, message: str, detail: str = "", level: str = "accent") -> None:
    dlg = MessageDialog(parent, title, message, detail, level=level, icon_name="info", ok_text="Zamknij")
    dlg.exec()


class ConfirmDialog(BaseDialog):
    def __init__(
        self,
        parent,
        title: str,
        message: str,
        detail: str = "",
        confirm_text: str = "OK",
        cancel_text: str = "Anuluj",
        danger: bool = False,
        icon_name: str | None = None,
        level: str | None = None,
    ):
        lvl = level or ("danger" if danger else "accent")
        super().__init__(parent, title, "", icon_name or ("alert-triangle" if danger else "info"), lvl, width=490)
        msg = QLabel(message)
        msg.setObjectName("dialogMessage")
        msg.setWordWrap(True)
        msg.setTextFormat(Qt.PlainText)
        self.body.addWidget(msg)
        if detail:
            det = QLabel(detail)
            det.setObjectName("dialogDetail")
            det.setWordWrap(True)
            det.setTextFormat(Qt.PlainText)
            if danger:
                box = QFrame()
                box.setObjectName("warningBanner")
                bl = QHBoxLayout(box)
                bl.setContentsMargins(10, 8, 10, 8)
                det.setObjectName("warningText")
                bl.addWidget(det)
                self.body.addSpacing(4)
                self.body.addWidget(box)
            else:
                self.body.addSpacing(4)
                self.body.addWidget(det)
        self.add_footer_button(cancel_text, "secondary", on_click=self.reject)
        self.add_footer_button(confirm_text, "danger" if danger else "primary", default=not danger, on_click=self.accept)


def confirm(
    parent,
    title: str,
    message: str,
    detail: str = "",
    confirm_text: str = "OK",
    cancel_text: str = "Anuluj",
    danger: bool = False,
) -> bool:
    dlg = ConfirmDialog(parent, title, message, detail, confirm_text, cancel_text, danger)
    return dlg.exec() == QDialog.Accepted


# ---------------------------------------------------------------------------
# Pole tekstowe
# ---------------------------------------------------------------------------

class TextPromptDialog(BaseDialog):
    def __init__(
        self,
        parent,
        title: str,
        subtitle: str,
        label: str,
        text: str = "",
        ok_text: str = "OK",
        icon_name: str = "folder-plus",
        placeholder: str = "",
        validator: Callable[[str], str | None] | None = None,
        select_stem: bool = False,
    ):
        super().__init__(parent, title, subtitle, icon_name, "accent", width=470)
        self._validator = validator
        self._select_stem = select_stem
        self._value = ""

        field_label = QLabel(label)
        field_label.setObjectName("fieldLabel")
        self.body.addWidget(field_label)
        self.input = QLineEdit()
        self.input.setObjectName("dialogInput")
        self.input.setText(text)
        self.input.setPlaceholderText(placeholder)
        self.input.setClearButtonEnabled(False)
        self.body.addWidget(self.input)
        self.error_frame = self._error_widget()
        self.body.addWidget(self.error_frame)
        self.input.textEdited.connect(lambda _t: self.error_frame.setVisible(False))
        self.input.returnPressed.connect(self.accept)

        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.add_footer_button(ok_text, "primary", icon_name="check", default=True, on_click=self.accept)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.input.setFocus()
        if self._select_stem:
            name = self.input.text()
            dot = name.rfind(".")
            if 0 < dot < len(name) - 1 and not (name.startswith(".") and name.count(".") == 1):
                self.input.setSelection(0, dot)
            else:
                self.input.selectAll()
        else:
            self.input.selectAll()

    def accept(self) -> None:  # type: ignore[override]
        value = self.input.text().strip()
        error = None
        if not value:
            error = "Nazwa nie może być pusta."
        elif self._validator is not None:
            error = self._validator(value)
        if error:
            self.error_frame._label.setText(error)  # type: ignore[attr-defined]
            self.error_frame.setVisible(True)
            self.adjustSize()
            self.input.setFocus()
            return
        self._value = value
        super().accept()

    def value(self) -> str:
        return self._value


def ask_text(parent, title: str, subtitle: str, label: str, text: str = "", ok_text: str = "OK", icon_name: str = "folder-plus", validator=None, select_stem: bool = False) -> str | None:
    dlg = TextPromptDialog(parent, title, subtitle, label, text, ok_text, icon_name, validator=validator, select_stem=select_stem)
    if dlg.exec() == QDialog.Accepted:
        return dlg.value()
    return None


# ---------------------------------------------------------------------------
# Hasło
# ---------------------------------------------------------------------------

class PasswordDialog(BaseDialog):
    def __init__(self, parent, title: str, message: str, label: str = "Hasło", subtitle: str = "", icon_name: str = "lock", remember_available: bool = False, remember_text: str = "Zapamiętaj hasło (szyfrowane lokalnie)"):
        super().__init__(parent, title, subtitle, icon_name, "accent", width=470)
        msg = QLabel(message)
        msg.setObjectName("dialogMessage")
        msg.setWordWrap(True)
        self.body.addWidget(msg)
        field_label = QLabel(label)
        field_label.setObjectName("fieldLabel")
        self.body.addSpacing(2)
        self.body.addWidget(field_label)
        self.input = QLineEdit()
        self.input.setObjectName("dialogInput")
        self.input.setEchoMode(QLineEdit.Password)
        self.input.setPlaceholderText("Wpisz hasło…")
        self._eye = self.input.addAction(icon("eye", MUTED, 16), QLineEdit.TrailingPosition)
        self._eye.setToolTip("Pokaż hasło")
        self._eye.triggered.connect(self._toggle_eye)
        self.body.addWidget(self.input)
        if remember_available:
            self.remember_box = QCheckBox(remember_text)
            self.body.addSpacing(2)
            self.body.addWidget(self.remember_box)
        else:
            self.remember_box = None
        self.input.returnPressed.connect(self.accept)
        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.add_footer_button("Połącz", "primary", icon_name="plug", default=True, on_click=self.accept)

    def _toggle_eye(self) -> None:
        if self.input.echoMode() == QLineEdit.Password:
            self.input.setEchoMode(QLineEdit.Normal)
            self._eye.setIcon(icon("eye-off", MUTED, 16))
            self._eye.setToolTip("Ukryj hasło")
        else:
            self.input.setEchoMode(QLineEdit.Password)
            self._eye.setIcon(icon("eye", MUTED, 16))
            self._eye.setToolTip("Pokaż hasło")

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.input.setFocus()

    def value(self) -> str:
        return self.input.text()

    def remember(self) -> bool:
        return bool(self.remember_box is not None and self.remember_box.isChecked())


def ask_password(parent, title: str, message: str, label: str = "Hasło", subtitle: str = "", icon_name: str = "lock", remember_available: bool = False, remember_text: str = "Zapamiętaj hasło (szyfrowane lokalnie)") -> tuple[str, bool] | None:
    dlg = PasswordDialog(parent, title, message, label, subtitle, icon_name, remember_available, remember_text)
    if dlg.exec() == QDialog.Accepted:
        return dlg.value(), dlg.remember()
    return None


# ---------------------------------------------------------------------------
# Klucz hosta
# ---------------------------------------------------------------------------

class HostKeyDialog(BaseDialog):
    def __init__(self, parent, host_display: str, key_type: str, fingerprint: str):
        super().__init__(parent, "Nieznany klucz hosta", f"Pierwsze połączenie z {host_display}", "shield", "warning", width=560)
        msg = QLabel(
            "Nie można jeszcze potwierdzić autentyczności tego serwera. Sprawdź odcisk klucza SHA-256, "
            "zanim zaufasz hostowi."
        )
        msg.setObjectName("dialogMessage")
        msg.setWordWrap(True)
        self.body.addWidget(msg)

        type_label = QLabel(f"Typ klucza: {key_type}")
        type_label.setObjectName("fieldHint")
        self.body.addWidget(type_label)
        fp = QLabel(fingerprint)
        fp.setObjectName("fingerprintBox")
        fp.setWordWrap(True)
        fp.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fp.setFont(_mono())
        self.body.addWidget(fp)

        warn = QFrame()
        warn.setObjectName("warningBanner")
        wl = QHBoxLayout(warn)
        wl.setContentsMargins(10, 8, 10, 8)
        wl.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(pixmap("alert-triangle", ACCENT_AMBER, 15))
        ic.setFixedSize(17, 17)
        wl.addWidget(ic, 0, Qt.AlignTop)
        wt = QLabel(
            "Jeśli to pierwsze połączenie, odcisk powinien zgadzać się z kluczem hosta na serwerze "
            "(np. ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub). Niezgodność może oznaczać atak man-in-the-middle."
        )
        wt.setObjectName("warningText")
        wt.setWordWrap(True)
        wl.addWidget(wt, 1)
        self.body.addWidget(warn)

        self.add_footer_button("Odrzuć", "secondary", icon_name="x", on_click=self.reject)
        self.add_footer_button("Zaufaj i połącz", "primary", icon_name="shield-check", default=True, on_click=self.accept)


def _mono():
    from ..theme import mono_font
    return mono_font(12)


def confirm_host_key(parent, host_display: str, key_type: str, fingerprint: str) -> bool:
    dlg = HostKeyDialog(parent, host_display, key_type, fingerprint)
    return dlg.exec() == QDialog.Accepted


# ---------------------------------------------------------------------------
# Konflikt przy transferze
# ---------------------------------------------------------------------------

class ConflictDialog(BaseDialog):
    def __init__(self, parent, count: int, names: list[str]):
        super().__init__(parent, "Pliki już istnieją", "", "alert-triangle", "warning", width=500)
        self.choice: str | None = None
        word = plural_pl(count, "plik", "pliki", "plików")
        msg_text = (
            f"W katalogu docelowym istnieje już {count} {word} o takich samych nazwach."
            if count != 1
            else "W katalogu docelowym istnieje już plik o takiej samej nazwie."
        )
        msg = QLabel(msg_text)
        msg.setObjectName("dialogMessage")
        msg.setWordWrap(True)
        self.body.addWidget(msg)
        shown = names[:5]
        detail = "\n".join(shown)
        if len(names) > 5:
            detail += f"\n… i {len(names) - 5} więcej"
        detail_label = QLabel(detail)
        detail_label.setObjectName("fingerprintBox")
        detail_label.setFont(_mono())
        detail_label.setWordWrap(True)
        self.body.addWidget(detail_label)
        hint = QLabel("Nadpisanie trwale zastąpi istniejące pliki ich nowymi wersjami.")
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)
        self.body.addWidget(hint)

        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.add_footer_button("Pomiń istniejące", "secondary", icon_name="check", default=True, on_click=self._skip)
        self.add_footer_button("Nadpisz wszystkie", "primary", icon_name="upload", on_click=self._overwrite)

    def _skip(self) -> None:
        self.choice = "skip"
        self.accept()

    def _overwrite(self) -> None:
        self.choice = "overwrite"
        self.accept()


def ask_conflict(parent, names: list[str]) -> str | None:
    dlg = ConflictDialog(parent, len(names), names)
    if dlg.exec() == QDialog.Accepted:
        return dlg.choice
    return None


# ---------------------------------------------------------------------------
# Uprawnienia (chmod)
# ---------------------------------------------------------------------------

class PermissionsDialog(BaseDialog):
    _COLS = ("Odczyt", "Zapis", "Wykonanie")
    _ROWS = ("Właściciel", "Grupa", "Inni")
    _BITS = ((0o400, 0o200, 0o100), (0o040, 0o020, 0o010), (0o004, 0o002, 0o001))

    def __init__(self, parent, name: str, mode: int, is_dir: bool = False):
        super().__init__(parent, "Uprawnienia", name, "sliders", "accent", width=500)
        self._is_dir = is_dir
        self._mode = int(mode) & 0o777
        self._sync = False

        info = QLabel("Zaznacz prawa dostępu. Zmiany zostaną zastosowane przez chmod na serwerze.")
        info.setObjectName("dialogDetail")
        info.setWordWrap(True)
        self.body.addWidget(info)

        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        for col, text in enumerate(self._COLS):
            head = QLabel(text)
            head.setObjectName("fieldLabel")
            head.setAlignment(Qt.AlignCenter)
            grid.addWidget(head, 0, col + 1)
        self.boxes: dict[tuple[int, int], QCheckBox] = {}
        for r, row_name in enumerate(self._ROWS):
            lbl = QLabel(row_name)
            lbl.setObjectName("dialogMessage")
            grid.addWidget(lbl, r + 1, 0)
            for c in range(3):
                cb = QCheckBox()
                cb.setChecked(bool(self._mode & self._BITS[r][c]))
                cb.toggled.connect(self._boxes_changed)
                grid.addWidget(cb, r + 1, c + 1, Qt.AlignCenter)
                self.boxes[(r, c)] = cb
        self.body.addLayout(grid)

        self.body.addSpacing(2)
        octal_row = QHBoxLayout()
        octal_row.setSpacing(10)
        ol = QLabel("Tryb ósemkowy")
        ol.setObjectName("fieldLabel")
        octal_row.addWidget(ol)
        self.octal = QLineEdit(f"{self._mode:03o}")
        self.octal.setObjectName("octalInput")
        self.octal.setFixedWidth(86)
        self.octal.setMaxLength(3)
        self.octal.setAlignment(Qt.AlignCenter)
        self.octal.setFont(_mono())
        self.octal.textEdited.connect(self._octal_edited)
        octal_row.addWidget(self.octal)
        self.preview = QLabel("")
        self.preview.setObjectName("fieldHint")
        self.preview.setFont(_mono())
        octal_row.addWidget(self.preview, 1)
        self.body.addLayout(octal_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        ql = QLabel("Szybko:")
        ql.setObjectName("fieldHint")
        quick_row.addWidget(ql)
        for label, val in (("Pliki 644", "644"), ("Katalog 755", "755"), ("Prywatny 600", "600"), ("Skrypt 755", "755")):
            b = make_button(label, "ghost")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, v=val: self._set_mode_text(v))
            quick_row.addWidget(b)
        quick_row.addStretch(1)
        self.body.addLayout(quick_row)

        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.add_footer_button("Zastosuj", "primary", icon_name="check", default=True, on_click=self.accept)
        self._update_preview()

    def _set_mode_text(self, text: str) -> None:
        self.octal.setText(text)
        self._octal_edited(text)

    def _octal_edited(self, text: str) -> None:
        if self._sync:
            return
        if not re.fullmatch(r"[0-7]{3}", text):
            self._update_preview(invalid=True)
            return
        self._sync = True
        value = int(text, 8)
        for (r, c), cb in self.boxes.items():
            cb.setChecked(bool(value & self._BITS[r][c]))
        self._sync = False
        self._mode = value
        self._update_preview()

    def _boxes_changed(self, _checked: bool = False) -> None:
        if self._sync:
            return
        value = 0
        for (r, c), cb in self.boxes.items():
            if cb.isChecked():
                value |= self._BITS[r][c]
        self._mode = value
        self._sync = True
        self.octal.setText(f"{value:03o}")
        self._sync = False
        self._update_preview()

    def _update_preview(self, invalid: bool = False) -> None:
        if invalid:
            self.preview.setText("Nieprawidłowy tryb (użyj 3 cyfr ósemkowych)")
            return
        type_bits = 0o040000 if self._is_dir else 0o100000
        self.preview.setText(format_mode(type_bits | self._mode))

    def accept(self) -> None:  # type: ignore[override]
        text = self.octal.text().strip()
        if not re.fullmatch(r"[0-7]{3}", text):
            self.octal.setFocus()
            self.octal.selectAll()
            self.preview.setText("Nieprawidłowy tryb (użyj 3 cyfr ósemkowych)")
            return
        self._mode = int(text, 8)
        super().accept()

    def value(self) -> int:
        return self._mode


def ask_permissions(parent, name: str, mode: int, is_dir: bool = False) -> int | None:
    dlg = PermissionsDialog(parent, name, mode, is_dir)
    if dlg.exec() == QDialog.Accepted:
        return dlg.value()
    return None
