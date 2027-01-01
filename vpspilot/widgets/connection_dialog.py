"""Dialog tworzenia / edycji połączenia oraz szybkiego łączenia."""

from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import ConnectionProfile
from ..icons import MUTED, icon
from .common import SegmentedControl, make_button
from .dialogs import BaseDialog


def _password_edit(initial: str = "", placeholder: str = "") -> QLineEdit:
    edit = QLineEdit(initial)
    edit.setObjectName("dialogInput")
    edit.setEchoMode(QLineEdit.Password)
    edit.setPlaceholderText(placeholder)
    action = edit.addAction(icon("eye", MUTED, 16), QLineEdit.TrailingPosition)
    action.setToolTip("Pokaż hasło")

    def toggle() -> None:
        if edit.echoMode() == QLineEdit.Password:
            edit.setEchoMode(QLineEdit.Normal)
            action.setIcon(icon("eye-off", MUTED, 16))
            action.setToolTip("Ukryj hasło")
        else:
            edit.setEchoMode(QLineEdit.Password)
            action.setIcon(icon("eye", MUTED, 16))
            action.setToolTip("Pokaż hasło")

    action.triggered.connect(toggle)
    return edit


def _labeled(text: str, widget: QWidget, hint: str | None = None) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    label = QLabel(text)
    label.setObjectName("fieldLabel")
    lay.addWidget(label)
    lay.addWidget(widget)
    if hint:
        hl = QLabel(hint)
        hl.setObjectName("fieldHint")
        hl.setWordWrap(True)
        lay.addWidget(hl)
    return box


class ConnectionDialog(BaseDialog):
    def __init__(self, parent, profile: ConnectionProfile | None = None, mode: str = "new"):
        self.mode = mode
        self._original = profile.copy() if profile is not None else ConnectionProfile()
        self.result_profile: ConnectionProfile | None = None

        titles = {
            "new": ("Nowe połączenie", "Zapisz dane serwera, aby łączyć się z nim jednym kliknięciem.", "server", "Zapisz połączenie"),
            "edit": ("Edytuj połączenie", "Zaktualizuj dane logowania i katalogi startowe.", "pencil", "Zapisz zmiany"),
            "quick": ("Szybkie połączenie", "Połącz się z serwerem bez zapisywania profilu na stałe.", "zap", "Połącz"),
        }
        title, subtitle, icon_name, ok_text = titles.get(mode, titles["new"])
        super().__init__(parent, title, subtitle, icon_name, "accent", width=620)
        self._build_ui(profile or ConnectionProfile(), ok_text)
        self._apply_profile(profile or ConnectionProfile())

    # -- budowa --------------------------------------------------------------
    def _build_ui(self, initial: ConnectionProfile, ok_text: str) -> None:
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("dialogInput")
        self.name_edit.setPlaceholderText("np. Produkcja — mój VPS (opcjonalnie)")
        if self.mode != "quick":
            self.body.addWidget(_labeled("Nazwa połączenia", self.name_edit))

        self.protocol_seg = SegmentedControl([("sftp", "SFTP / SSH", "terminal"), ("ftp", "FTP", "globe")], "sftp")
        self.protocol_seg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.body.addWidget(_labeled("Protokół", self.protocol_seg))
        self.protocol_hint = QLabel(
            "FTP przesyła login, hasło i pliki jawnie (bez szyfrowania) — używaj tylko, gdy serwer nie oferuje SFTP/SSH. "
            "Terminal SSH i zmiana uprawnień są niedostępne dla połączeń FTP."
        )
        self.protocol_hint.setObjectName("fieldHint")
        self.protocol_hint.setWordWrap(True)
        self.protocol_hint.hide()
        self.body.addWidget(self.protocol_hint)

        self.host_edit = QLineEdit()
        self.host_edit.setObjectName("dialogInput")
        self.host_edit.setPlaceholderText("np. 203.0.113.10 lub vps.example.com")
        self.port_edit = QLineEdit("22")
        self.port_edit.setObjectName("dialogInput")
        self.port_edit.setValidator(QIntValidator(1, 65535, self))
        self.port_edit.setAlignment(Qt.AlignCenter)
        self.port_edit.setPlaceholderText("22")
        self.port_edit.setFixedWidth(82)
        host_row = QHBoxLayout()
        host_row.setSpacing(10)
        host_box = _labeled("Host / adres IP", self.host_edit)
        host_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        host_row.addWidget(host_box, 1)
        port_box = _labeled("Port", self.port_edit)
        port_box.setFixedWidth(82)
        host_row.addWidget(port_box, 0)
        self.body.addLayout(host_row)

        self.user_edit = QLineEdit()
        self.user_edit.setObjectName("dialogInput")
        self.user_edit.setPlaceholderText("np. root lub marcin")
        self.auth_seg = SegmentedControl([("password", "Hasło", "lock"), ("key", "Klucz SSH", "key")], "password")
        self.auth_seg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        user_row = QHBoxLayout()
        user_row.setSpacing(10)
        user_row.addWidget(_labeled("Użytkownik", self.user_edit), 1)
        user_row.addWidget(_labeled("Uwierzytelnianie", self.auth_seg), 1)
        self.body.addLayout(user_row)

        self.auth_container = QWidget()
        self.auth_layout = QVBoxLayout(self.auth_container)
        self.auth_layout.setContentsMargins(0, 0, 0, 0)
        self.auth_layout.setSpacing(0)
        # -- strona: hasło
        pwd_page = QWidget()
        pl = QVBoxLayout(pwd_page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(7)
        self.password_edit = _password_edit(placeholder="Hasło do konta SSH")
        pl.addWidget(_labeled("Hasło", self.password_edit))
        self.remember_password = QCheckBox("Zapamiętaj hasło (szyfrowane lokalnie)")
        pl.addWidget(self.remember_password)
        hint_p = QLabel("Bez zapamiętania hasło będzie trzeba podać przy każdym połączeniu.")
        hint_p.setObjectName("fieldHint")
        hint_p.setWordWrap(True)
        pl.addWidget(hint_p)
        self.auth_layout.addWidget(pwd_page)
        self._auth_password_page = pwd_page

        # -- strona: klucz
        key_page = QWidget()
        kl = QVBoxLayout(key_page)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.setSpacing(7)
        self.key_edit = QLineEdit()
        self.key_edit.setObjectName("dialogInput")
        self.key_edit.setPlaceholderText("~/.ssh/id_ed25519")
        pick_btn = make_button("Wybierz…", "secondary", "folder-open")
        pick_btn.clicked.connect(self._pick_key)
        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(pick_btn, 0)
        key_wrap = QWidget()
        key_wrap_l = QVBoxLayout(key_wrap)
        key_wrap_l.setContentsMargins(0, 0, 0, 0)
        key_label = QLabel("Klucz prywatny")
        key_label.setObjectName("fieldLabel")
        key_wrap_l.addWidget(key_label)
        key_wrap_l.addLayout(key_row)
        kl.addWidget(key_wrap)
        self.passphrase_edit = _password_edit(placeholder="Pozostaw puste, jeśli klucz nie ma hasła")
        kl.addWidget(_labeled("Hasło klucza (opcjonalne)", self.passphrase_edit))
        self.remember_passphrase = QCheckBox("Zapamiętaj hasło klucza (szyfrowane lokalnie)")
        kl.addWidget(self.remember_passphrase)
        hint_k = QLabel("Obsługiwane formaty: OpenSSH oraz PEM (RSA, ECDSA, Ed25519).")
        hint_k.setObjectName("fieldHint")
        hint_k.setWordWrap(True)
        kl.addWidget(hint_k)
        self.auth_layout.addWidget(key_page)
        self._auth_key_page = key_page
        self.auth_seg.changed.connect(self._on_auth_changed)
        self.protocol_seg.changed.connect(self._on_protocol_changed)
        self.body.addWidget(self.auth_container)

        self.local_dir_edit = QLineEdit()
        self.local_dir_edit.setObjectName("dialogInput")
        self.local_dir_edit.setPlaceholderText("~ (katalog domowy)")
        self.remote_dir_edit = QLineEdit()
        self.remote_dir_edit.setObjectName("dialogInput")
        self.remote_dir_edit.setPlaceholderText("~ (katalog domowy)")
        dirs_row = QHBoxLayout()
        dirs_row.setSpacing(10)
        dirs_row.addWidget(_labeled("Katalog lokalny", self.local_dir_edit), 1)
        dirs_row.addWidget(_labeled("Katalog zdalny", self.remote_dir_edit), 1)
        self.body.addLayout(dirs_row)
        dir_hint = QLabel("Pozostaw puste, aby użyć katalogu domowego. Przykłady: /var/www, ~/projekty")
        dir_hint.setObjectName("fieldHint")
        dir_hint.setWordWrap(True)
        self.body.addWidget(dir_hint)

        self.save_connection_box = QCheckBox("Zapisz to połączenie na liście")
        if self.mode == "quick":
            self.body.addWidget(self.save_connection_box)

        self.error_frame = self._error_widget()
        self.body.addWidget(self.error_frame)

        self.add_footer_button("Anuluj", "secondary", on_click=self.reject)
        self.add_footer_button(ok_text, "primary", icon_name="plug" if self.mode == "quick" else "check", default=True, on_click=self.accept)

    # -- wypełnienie ---------------------------------------------------------
    def _apply_profile(self, p: ConnectionProfile) -> None:
        protocol = "ftp" if p.protocol == "ftp" else "sftp"
        default_port = 21 if protocol == "ftp" else 22
        self.protocol_seg.set_value(protocol, emit=False)
        self.name_edit.setText(p.name)
        self.host_edit.setText(p.host)
        self.port_edit.setText(str(p.port or default_port))
        self.port_edit.setPlaceholderText(str(default_port))
        self.user_edit.setText(p.username)
        self.password_edit.setText(p.password)
        self.remember_password.setChecked(bool(p.save_password and p.password))
        self.key_edit.setText(p.private_key)
        self.passphrase_edit.setText(p.passphrase)
        self.remember_passphrase.setChecked(bool(p.save_passphrase and p.passphrase))
        self.local_dir_edit.setText(p.local_dir)
        self.remote_dir_edit.setText(p.remote_dir)
        idx = 1 if (p.auth_type == "key" and protocol == "sftp") else 0
        self.auth_seg.set_value("password" if idx == 0 else "key", emit=False)
        self._show_auth_page(idx)
        self._update_protocol_ui(protocol)
        self.save_connection_box.setChecked(False)

    def _show_auth_page(self, idx: int) -> None:
        self._auth_password_page.setVisible(idx == 0)
        self._auth_key_page.setVisible(idx == 1)

    def _update_protocol_ui(self, protocol: str) -> None:
        is_ftp = protocol == "ftp"
        self.protocol_hint.setVisible(is_ftp)
        key_btn = self.auth_seg._buttons.get("key")
        if key_btn is not None:
            key_btn.setEnabled(not is_ftp)
        if is_ftp:
            self.auth_seg.set_value("password", emit=False)
            self._show_auth_page(0)
        self.password_edit.setPlaceholderText("Hasło do konta FTP" if is_ftp else "Hasło do konta SSH")
        self.remote_dir_edit.setPlaceholderText("/ (katalog FTP)" if is_ftp else "~ (katalog domowy)")

    def _on_protocol_changed(self, key: str) -> None:
        is_ftp = key == "ftp"
        old_default = "22" if is_ftp else "21"
        new_default = "21" if is_ftp else "22"
        if self.port_edit.text().strip() in ("", old_default):
            self.port_edit.setText(new_default)
        self.port_edit.setPlaceholderText(new_default)
        self._update_protocol_ui(key)
        self.error_frame.setVisible(False)
        self.adjustSize()

    def _on_auth_changed(self, key: str) -> None:
        if key == "key" and self.protocol_seg.current_key() == "ftp":
            self.auth_seg.set_value("password", emit=False)
            self._show_auth_page(0)
            return
        self._show_auth_page(1 if key == "key" else 0)
        self.error_frame.setVisible(False)
        self.adjustSize()

    def _pick_key(self) -> None:
        start = os.path.expanduser("~/.ssh")
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Wybierz klucz prywatny",
            start,
            "Klucze SSH (*.pem *.key id_*);;Wszystkie pliki (*)",
        )
        if path:
            self.key_edit.setText(path)

    # -- walidacja -----------------------------------------------------------
    def _show_error(self, text: str) -> None:
        self.error_frame._label.setText(text)  # type: ignore[attr-defined]
        self.error_frame.setVisible(True)
        self.adjustSize()

    def _parse_host(self, raw_host: str, raw_user: str, raw_port: str, default_port: str = "22") -> tuple[str, str, str]:
        host = raw_host.strip()
        user = raw_user.strip()
        port = raw_port.strip()
        match = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", host)
        if match:
            host = host[match.end():]
            if "/" in host:
                host = host.split("/", 1)[0]
        else:
            host = host.rstrip("/")
        if "@" in host:
            left, right = host.rsplit("@", 1)
            if left and not user:
                user = left
            host = right
        if host.startswith("[") and "]:" in host:
            end = host.find("]")
            rest = host[end + 1:]
            host = host[1:end]
            if rest.startswith(":") and rest[1:].isdigit() and (not port or port == default_port):
                port = rest[1:]
        elif host.count(":") == 1:
            left, right = host.split(":", 1)
            if right.isdigit() and (not port or port == default_port):
                host, port = left, right
        return host, user, port

    def accept(self) -> None:  # type: ignore[override]
        protocol = self.protocol_seg.current_key() if hasattr(self, "protocol_seg") else "sftp"
        is_ftp = protocol == "ftp"
        default_port = "21" if is_ftp else "22"
        host, username, port_text = self._parse_host(
            self.host_edit.text(), self.user_edit.text(), self.port_edit.text(), default_port
        )
        if not host:
            self._show_error("Podaj adres serwera (host lub adres IP).")
            self.host_edit.setFocus()
            return
        if any(ch.isspace() for ch in host):
            self._show_error("Adres hosta nie może zawierać spacji.")
            self.host_edit.setFocus()
            return
        if not username:
            self._show_error("Podaj nazwę użytkownika FTP." if is_ftp else "Podaj nazwę użytkownika SSH.")
            self.user_edit.setFocus()
            return
        if any(ch.isspace() for ch in username):
            self._show_error("Nazwa użytkownika nie może zawierać spacji.")
            self.user_edit.setFocus()
            return
        try:
            port = int(port_text or default_port)
        except ValueError:
            port = -1
        if not 1 <= port <= 65535:
            self._show_error("Port musi być liczbą z zakresu 1–65535.")
            self.port_edit.setFocus()
            return

        auth_type = "key" if (not is_ftp and self.auth_seg.current_key() == "key") else "password"
        key_path = self.key_edit.text().strip()
        if auth_type == "key":
            if not key_path:
                self._show_error("Wskaż plik klucza prywatnego.")
                self.key_edit.setFocus()
                return
            expanded_key = os.path.abspath(os.path.expanduser(key_path))
            if not os.path.isfile(expanded_key):
                self._show_error(f"Nie znaleziono pliku klucza prywatnego: {expanded_key}")
                self.key_edit.setFocus()
                return
            key_path = expanded_key

        local_dir = self.local_dir_edit.text().strip()
        if local_dir:
            expanded_local = os.path.abspath(os.path.expanduser(local_dir))
            if not os.path.isdir(expanded_local):
                self._show_error(f"Katalog lokalny nie istnieje: {expanded_local}")
                self.local_dir_edit.setFocus()
                return
            local_dir = expanded_local

        remote_dir = self.remote_dir_edit.text().strip()
        if any(ch in remote_dir for ch in ("\n", "\r", "\x00")):
            self._show_error("Katalog zdalny zawiera niedozwolone znaki.")
            self.remote_dir_edit.setFocus()
            return

        name = self.name_edit.text().strip()
        if not name:
            name = f"{username}@{host}"

        profile = self._original.copy()
        profile.name = name
        profile.protocol = protocol
        profile.host = host
        profile.port = port
        profile.username = username
        profile.auth_type = auth_type
        if auth_type == "key":
            profile.private_key = key_path
        else:
            profile.private_key = "" if is_ftp else self.key_edit.text().strip()
        profile.local_dir = local_dir
        profile.remote_dir = remote_dir
        profile.save_password = bool(auth_type == "password" and self.remember_password.isChecked())
        profile.save_passphrase = bool(auth_type == "key" and self.remember_passphrase.isChecked())
        profile.password = self.password_edit.text() if auth_type == "password" else ""
        profile.passphrase = self.passphrase_edit.text() if auth_type == "key" else ""
        self.result_profile = profile
        super().accept()

    def save_requested(self) -> bool:
        """Czy użytkownik chce zapisać profil (quick: checkbox, new/edit: zawsze)."""
        if self.mode == "quick":
            return self.save_connection_box.isChecked()
        return True
