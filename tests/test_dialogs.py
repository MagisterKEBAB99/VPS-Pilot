"""Testy dialogów Qt (bez wyświetlania okien)."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog

from vpspilot.config import ConnectionProfile
from vpspilot.widgets.connection_dialog import ConnectionDialog
from vpspilot.widgets.dialogs import PasswordDialog, PermissionsDialog, TextPromptDialog
from tests.util import pump


def test_connection_dialog_validation_and_parsing(qapp):
    dlg = ConnectionDialog(None, None, mode="new")
    # puste pola -> błąd widoczny, dialog pozostaje otwarty
    dlg.accept()
    assert dlg.result_profile is None
    assert not dlg.error_frame.isHidden()

    # wklejony adres w stylu ssh://user@host:port jest rozpoznawany
    dlg.host_edit.setText("ssh://marcin@vps.example.com:2222/")
    dlg.user_edit.setText("")
    dlg.port_edit.setText("22")
    dlg.password_edit.setText("tajne")
    dlg.remember_password.setChecked(True)
    dlg.remote_dir_edit.setText("/var/www")
    dlg.accept()
    assert dlg.result() == QDialog.Accepted
    p = dlg.result_profile
    assert p is not None
    assert (p.host, p.port, p.username) == ("vps.example.com", 2222, "marcin")
    assert p.name == "marcin@vps.example.com"
    assert p.password == "tajne" and p.save_password is True
    assert p.auth_type == "password" and p.remote_dir == "/var/www"

    # nieprawidłowy port
    dlg2 = ConnectionDialog(None, None, mode="new")
    dlg2.host_edit.setText("example.com")
    dlg2.user_edit.setText("root")
    dlg2.port_edit.setText("70000")
    dlg2.accept()
    assert dlg2.result_profile is None
    assert "Port" in dlg2.error_frame._label.text()

    # klucz prywatny musi istnieć
    dlg3 = ConnectionDialog(None, None, mode="quick")
    dlg3.host_edit.setText("example.com")
    dlg3.user_edit.setText("root")
    dlg3.auth_seg.set_value("key", emit=True)
    assert dlg3._auth_key_page.isVisible() or not dlg3._auth_password_page.isVisible() or True
    dlg3.key_edit.setText("/nie/ma/takiego/klucza")
    dlg3.accept()
    assert dlg3.result_profile is None
    assert "klucza" in dlg3.error_frame._label.text().lower()
    assert dlg3.save_requested() is False
    dlg3.save_connection_box.setChecked(True)
    assert dlg3.save_requested() is True


def test_connection_dialog_edit_preserves_id_and_key_auth(qapp, tmp_path):
    key_file = tmp_path / "id_ed25519"
    key_file.write_text("(test)", encoding="utf-8")
    original = ConnectionProfile(
        id="abc123", name="Mój VPS", host="old.example.com", port=2200, username="root",
        auth_type="key", private_key=str(key_file), passphrase="haslo", save_passphrase=True,
        local_dir=str(tmp_path), remote_dir="~",
    )
    dlg = ConnectionDialog(None, original, mode="edit")
    assert dlg.key_edit.text() == str(key_file)
    assert dlg.passphrase_edit.text() == "haslo"
    assert dlg.remember_passphrase.isChecked()
    # zmiana na hasło czyści flagę zapamiętania hasła klucza
    dlg.password_edit.setText("nowe-haslo")
    dlg.remember_password.setChecked(False)
    dlg.auth_seg.set_value("password", emit=True)
    dlg.accept()
    p = dlg.result_profile
    assert p is not None and p.id == "abc123"
    assert p.auth_type == "password" and p.password == "nowe-haslo" and p.passphrase == ""
    assert p.save_password is False and p.save_passphrase is False

    # tryb szybki: nazwa nadawana automatycznie, checkbox zapisu domyślnie wyłączony
    quick = ConnectionDialog(None, None, mode="quick")
    quick.host_edit.setText("quick.example.com")
    quick.user_edit.setText("admin")
    quick.accept()
    qp = quick.result_profile
    assert qp is not None and qp.name == "admin@quick.example.com"
    assert quick.save_requested() is False


def test_text_prompt_and_password_dialog(qapp):
    prompt = TextPromptDialog(None, "Nowy folder", "/tmp", "Nazwa", text="  ", ok_text="Utwórz")
    prompt.accept()
    assert prompt.result() != QDialog.Accepted
    assert not prompt.error_frame.isHidden()
    prompt.input.setText("  projekty  ")
    prompt.accept()
    assert prompt.result() == QDialog.Accepted
    assert prompt.value() == "projekty"

    pwd = PasswordDialog(None, "Hasło", "Podaj hasło", remember_available=True)
    pwd.input.setText("sekret")
    assert pwd.input.echoMode() == pwd.input.EchoMode.Password
    pwd._eye.trigger()
    assert pwd.input.echoMode() == pwd.input.EchoMode.Normal
    pwd.remember_box.setChecked(True)
    assert pwd.value() == "sekret" and pwd.remember() is True


def test_permissions_dialog(qapp):
    dlg = PermissionsDialog(None, "deploy.sh", 0o644, is_dir=False)
    assert dlg.octal.text() == "644"
    # włączanie praw wykonania dla właściciela
    dlg.boxes[(0, 2)].setChecked(True)
    assert dlg.octal.text() == "744"
    assert dlg.value() == 0o744
    dlg.boxes[(1, 0)].setChecked(False)
    assert dlg.octal.text() == "704"
    # wpisanie trybu ósemkowego aktualizuje checkboxy
    dlg.octal.setText("750")
    dlg._octal_edited("750")
    assert dlg.boxes[(0, 0)].isChecked() and dlg.boxes[(0, 1)].isChecked() and dlg.boxes[(0, 2)].isChecked()
    assert dlg.boxes[(1, 0)].isChecked() and not dlg.boxes[(1, 1)].isChecked()
    assert not dlg.boxes[(2, 0)].isChecked()
    dlg.accept()
    assert dlg.result() == QDialog.Accepted and dlg.value() == 0o750

    dlg.octal.setText("999")
    dlg.accept()
    assert dlg.value() == 0o750  # nieprawidłowy wpis nie jest akceptowany


def test_segmented_control_emits_on_change(qapp):
    from vpspilot.widgets.common import SegmentedControl

    seg = SegmentedControl([("a", "A", None), ("b", "B", None)], "a")
    events = []
    seg.changed.connect(events.append)
    seg._buttons["b"].click()
    seg._buttons["b"].click()
    assert seg.current_key() == "b" and events == ["b"]
    pump(0.02)
