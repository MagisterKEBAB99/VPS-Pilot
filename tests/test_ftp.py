"""Testy obsługi FTP: parser listingu, sesja FTP, transfery i przepływ w GUI."""

from __future__ import annotations

import stat

import pytest

from tests.ftp_test_server import LocalFTPServer
from tests.util import pump, wait_delete, wait_queue, wait_remote, wait_until
from vpspilot.config import ConnectionProfile, ConnectionStore
from vpspilot.ftpclient import FTPSession, _parse_list_line, describe_ftp_error
from vpspilot.sshcore import AuthError, VpsError, ensure_remote_dir, remote_exists, remote_remove_tree


def test_parse_unix_list_lines():
    now = __import__("datetime").datetime(2026, 6, 15, 12, 0, 0)
    attr = _parse_list_line("-rw-r--r--    1 1629     60        3602330 Jun 04  2026 ANATHEMIA - utwór (remix).mp3", now)
    assert attr is not None
    assert attr.filename == "ANATHEMIA - utwór (remix).mp3"
    assert stat.S_ISREG(attr.st_mode) and not stat.S_ISDIR(attr.st_mode)
    assert attr.st_mode & 0o644 == 0o644
    assert attr.st_size == 3602330
    assert attr.st_uid == 1629 and attr.st_gid == 60
    assert attr.st_mtime > 0

    folder = _parse_list_line("drwxr-xr-x    4 1629     0              50 Dec 26 15:35 katalog ze spacjami", now)
    assert folder is not None and folder.filename == "katalog ze spacjami"
    assert stat.S_ISDIR(folder.st_mode) and folder.st_mode & 0o755 == 0o755

    link = _parse_list_line("lrwxrwxrwx    1 1629     0              10 Jan 02 10:00 skrot -> /var/www", now)
    assert link is not None and link.filename == "skrot" and stat.S_ISLNK(link.st_mode)

    # czas bez roku (bieżący rok) i pomijanie wpisów . / ..
    recent = _parse_list_line("-rw-r--r--    1 0        0              12 Jun 10 09:30 plik.txt", now)
    assert recent is not None and recent.filename == "plik.txt" and recent.st_mtime > 0
    assert _parse_list_line("drwxr-xr-x 4 0 0 50 Dec 26 15:35 .", now) is None
    assert _parse_list_line("total 48", now) is None
    assert _parse_list_line("", now) is None


def test_ftp_session_operations_and_errors(tmp_path):
    root = tmp_path / "ftp_root"
    www = root / "var" / "www"
    www.mkdir(parents=True)
    (www / "index.html").write_text("<h1>Hello FTP</h1>", encoding="utf-8")
    (www / "assets").mkdir()
    (www / "assets" / "app.js").write_text("console.log(1);", encoding="utf-8")

    server = LocalFTPServer(root)
    try:
        profile = ConnectionProfile(
            name="Hosting FTP", protocol="ftp", host="127.0.0.1", port=server.port,
            username="tester", password="secret", remote_dir="/var/www",
        )
        core = FTPSession(profile)
        core.connect()
        try:
            assert core.is_alive() and core.home == "/" and core.protocol == "ftp"
            assert not core.supports_shell and not core.supports_chmod

            norm, entries = core.list_dir("/var/www")
            assert norm == "/var/www"
            by_name = {e.name: e for e in entries}
            assert set(by_name) == {"index.html", "assets"}
            assert by_name["assets"].is_dir and not by_name["index.html"].is_dir
            assert by_name["index.html"].size == len("<h1>Hello FTP</h1>")
            assert by_name["index.html"].owner == "0" or by_name["index.html"].owner.isdigit()

            # względna ścieżka i normalizacja
            norm2, entries2 = core.list_dir("var/www")
            assert norm2 == "/var/www" and len(entries2) == 2
            assert core.sftp.normalize("/var/www/../www") == "/var/www"

            # stat / lstat / remote_exists
            assert stat.S_ISDIR(core.sftp.lstat("/var/www").st_mode)
            st = core.sftp.lstat("/var/www/index.html")
            assert st.st_size == len("<h1>Hello FTP</h1>")
            assert remote_exists(core.sftp, "/var/www/index.html")
            assert not remote_exists(core.sftp, "/var/www/nie-ma.txt")
            with pytest.raises(FileNotFoundError):
                core.sftp.lstat("/var/www/nie-ma.txt")

            # tworzenie katalogów (rekurencyjnie)
            ensure_remote_dir(core.sftp, "/var/www/nowy/podkatalog")
            assert (www / "nowy" / "podkatalog").is_dir()

            # zapis i odczyt przez otwarte pliki
            with core.sftp.open("/var/www/nowy/plik.bin", "wb") as fh:
                fh.write(b"abc" * 1000)
                fh.write(b"koniec")
            assert (www / "nowy" / "plik.bin").read_bytes() == b"abc" * 1000 + b"koniec"
            with core.sftp.open("/var/www/nowy/plik.bin", "rb") as fh:
                chunks = []
                while True:
                    chunk = fh.read(777)
                    if not chunk:
                        break
                    chunks.append(chunk)
            assert b"".join(chunks) == b"abc" * 1000 + b"koniec"

            # rename i posix_rename z nadpisaniem
            core.sftp.rename("/var/www/nowy/plik.bin", "/var/www/nowy/plik2.bin")
            assert (www / "nowy" / "plik2.bin").is_file()
            with core.sftp.open("/var/www/nowy/plik3.bin", "wb") as fh:
                fh.write(b"nowsza wersja")
            core.sftp.posix_rename("/var/www/nowy/plik3.bin", "/var/www/nowy/plik2.bin")
            assert (www / "nowy" / "plik2.bin").read_bytes() == b"nowsza wersja"
            assert not (www / "nowy" / "plik3.bin").exists()

            # chmod nie jest obsługiwany
            with pytest.raises(OSError):
                core.sftp.chmod("/var/www/index.html", 0o600)

            # usuwanie drzewa
            remote_remove_tree(core.sftp, "/var/www/nowy")
            assert not (www / "nowy").exists()
            with pytest.raises(VpsError):
                remote_remove_tree(core.sftp, "/")
        finally:
            core.close()
        assert not core.is_alive()

        # błędne hasło -> AuthError z czytelnym komunikatem
        bad = FTPSession(ConnectionProfile(protocol="ftp", host="127.0.0.1", port=server.port, username="tester", password="zle"))
        with pytest.raises(AuthError) as excinfo:
            bad.connect()
        assert "FTP" in str(excinfo.value) and "hasło" in str(excinfo.value).lower()
        bad.close()
    finally:
        server.stop()

    assert "FTP" in describe_ftp_error(ConnectionRefusedError(), "host", 21)
    assert "SFTP" in describe_ftp_error(__import__("ftplib").error_proto("-"), "host", 21)


def test_ftp_gui_session_flow(qapp, tmp_path, monkeypatch):
    from vpspilot.widgets import session as session_module
    from vpspilot.widgets.session import SessionPage

    root = tmp_path / "ftp_srv"
    www = root / "var" / "www"
    (www / "assets").mkdir(parents=True)
    (www / "index.html").write_text("<h1>Hello FTP</h1>", encoding="utf-8")
    (www / "assets" / "logo.txt").write_text("logo", encoding="utf-8")
    local = tmp_path / "local"
    local.mkdir()
    (local / "upload.txt").write_text("z lokalnego na FTP", encoding="utf-8")

    server = LocalFTPServer(root)
    store = ConnectionStore(tmp_path / "config")
    profile = ConnectionProfile(
        name="Hosting FTP", protocol="ftp", host="127.0.0.1", port=server.port,
        username="tester", password="secret", remote_dir="/var/www", local_dir=str(local),
    )

    errors: list = []
    texts: list[str] = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "ask_text", lambda *a, **k: texts.pop(0) if texts else None)
    monkeypatch.setattr(session_module, "ask_conflict", lambda parent, names: "overwrite")
    monkeypatch.setattr(session_module, "confirm", lambda *a, **k: True)

    page = SessionPage(profile, store, lambda *a, **k: True)
    page.resize(1280, 800)
    page.show()
    pump(0.05)
    try:
        page.connect_session()
        assert page.connected
        assert wait_until(lambda: page.remote_path == "/var/www", 8.0)
        wait_remote(page)
        assert page.profile.is_ftp and page.core.protocol == "ftp"
        assert page.view_seg.isHidden()
        assert not page.terminal_page.isVisible() or page.stack.currentIndex() == 0
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert set(names) == {"index.html", "assets"}

        # wysyłanie pliku na FTP
        page.upload_paths([str(local / "upload.txt")])
        wait_queue(page)
        assert (www / "upload.txt").read_text(encoding="utf-8") == "z lokalnego na FTP"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert "upload.txt" in names

        # pobieranie pliku z FTP
        target = local / "index.html"
        page.remote_pane.select_paths(["/var/www/index.html"])
        page.download_selected()
        wait_queue(page)
        assert target.read_text(encoding="utf-8") == "<h1>Hello FTP</h1>"
        assert errors == []

        # nowy plik i nowy folder na FTP
        texts.append("nowy.txt")
        page.new_file("remote")
        assert (www / "nowy.txt").is_file() and (www / "nowy.txt").read_bytes() == b""
        wait_remote(page)
        texts.append("katalog")
        page.new_folder("remote")
        wait_remote(page)
        assert (www / "katalog").is_dir()

        # zmiana nazwy
        page.remote_pane.select_paths(["/var/www/nowy.txt"])
        texts.append("zmieniony.txt")
        page.rename_selected("remote")
        wait_remote(page)
        assert (www / "zmieniony.txt").is_file() and not (www / "nowy.txt").exists()

        # usuwanie w tle
        page.remote_pane.select_paths(["/var/www/zmieniony.txt"])
        page.delete_selected("remote")
        wait_delete(page)
        assert not (www / "zmieniony.txt").exists()

        # uprawnienia: czytelny komunikat zamiast błędu FTP
        page.remote_pane.select_paths(["/var/www/index.html"])
        page.change_permissions()
        assert errors and "niedostępna" in errors[-1][0].lower()
        assert page.remote_pane.selected_paths() == ["/var/www/index.html"]
        assert page.terminal_page is not None
    finally:
        try:
            page.shutdown()
        except Exception:
            pass
        page.close()
        page.deleteLater()
        pump(0.05)
        server.stop()


def test_connection_dialog_ftp_protocol(qapp, tmp_path):
    from PySide6.QtWidgets import QDialog

    from vpspilot.widgets.connection_dialog import ConnectionDialog

    dlg = ConnectionDialog(None, None, mode="new")
    assert dlg.protocol_seg.current_key() == "sftp"
    assert dlg.port_edit.text() == "22"
    assert dlg.protocol_hint.isHidden()

    dlg.protocol_seg.set_value("ftp", emit=True)
    assert dlg.port_edit.text() == "21"
    assert not dlg.protocol_hint.isHidden()
    assert not dlg.auth_seg._buttons["key"].isEnabled()
    assert dlg.auth_seg.current_key() == "password"

    # wklejony adres ftp://user@host:port/katalog
    dlg.host_edit.setText("ftp://srv81010@w20.example.pl:2121/public")
    dlg.user_edit.setText("")
    dlg.password_edit.setText("tajne")
    dlg.remember_password.setChecked(True)
    dlg.remote_dir_edit.setText("/public")
    dlg.accept()
    assert dlg.result() == QDialog.Accepted
    p = dlg.result_profile
    assert p is not None
    assert p.protocol == "ftp"
    assert (p.host, p.port, p.username) == ("w20.example.pl", 2121, "srv81010")
    assert p.auth_type == "password" and p.private_key == "" and p.password == "tajne"
    assert p.endpoint == "srv81010@w20.example.pl:2121"

    # bez portu: ftp:// -> domyślnie 21; przełączenie na SFTP wraca do 22
    dlg2 = ConnectionDialog(None, None, mode="quick")
    dlg2.protocol_seg.set_value("ftp", emit=True)
    dlg2.host_edit.setText("ftp://host.example.pl")
    dlg2.user_edit.setText("user")
    dlg2.password_edit.setText("pw")
    dlg2.accept()
    assert dlg2.result_profile is not None and dlg2.result_profile.port == 21
    dlg3 = ConnectionDialog(None, None, mode="new")
    dlg3.protocol_seg.set_value("ftp", emit=True)
    assert dlg3.port_edit.text() == "21"
    dlg3.protocol_seg.set_value("sftp", emit=True)
    assert dlg3.port_edit.text() == "22"
    assert dlg3.auth_seg._buttons["key"].isEnabled()

    # zapis i odczyt profilu FTP z magazynu
    store = ConnectionStore(tmp_path / "cfg")
    store.save(p)
    loaded = store.get(p.id)
    assert loaded is not None and loaded.protocol == "ftp" and loaded.port == 2121
    assert loaded.endpoint == "srv81010@w20.example.pl:2121"
    raw = store.connections_path.read_text(encoding="utf-8")
    assert '"protocol": "ftp"' in raw and "tajne" not in raw
