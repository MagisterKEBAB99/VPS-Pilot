"""Testy importu serwerów z WinSCP i FileZilla."""

from __future__ import annotations

import base64

from vpspilot.config import ConnectionProfile, ConnectionStore
from vpspilot.importers import (
    ImportedServer,
    collect_all_servers,
    decrypt_winscp_password,
    merge_imported_servers,
    parse_filezilla_xml_text,
    parse_winscp_ini_text,
)


def _enc(byte: int) -> int:
    return (~(byte ^ 0xA3)) & 0xFF


def _winscp_password(user: str, host: str, password: str) -> str:
    text = (user + host + password).encode("utf-8")
    data = bytes([_enc(0xFF), _enc(0x00), _enc(len(text)), _enc(0)]) + bytes(_enc(b) for b in text)
    return data.hex()


def test_winscp_password_decrypt_roundtrip():
    enc = _winscp_password("srv81010", "w20.example.pl", "TajneHasło123!")
    assert decrypt_winscp_password(enc, "srv81010", "w20.example.pl") == "TajneHasło123!"
    # klucz (użytkownik+host) nie pasuje -> nie zwracamy śmieci
    assert decrypt_winscp_password(enc, "inny", "host.pl") == ""
    assert decrypt_winscp_password("", "u", "h") == ""
    assert decrypt_winscp_password("zz", "u", "h") == ""
    assert decrypt_winscp_password("nie hex!", "u", "h") == ""


def test_parse_winscp_ini():
    pwd_hex = _winscp_password("srv1", "w20.example.pl", "sekret")
    text = f"""
[Configuration\\Security]
UseMasterPassword=0

[Sessions\\serwer%201s1k%20ftp]
HostName=w20.example.pl
PortNumber=21
UserName=srv1
Password={pwd_hex}
FSProtocol=5
LocalDirectory=E:%5Cpobrane
RemoteDirectory=%2Fpublic_html

[Sessions\\Moja%20sesja%20SFTP]
HostName=sftp.example.com
UserName=admin
FSProtocol=2

[Sessions\\Default%20Settings]
HostName=ignored.example.com
UserName=root

[Sessions\\M%C3%B3j%20obszar%20roboczy]
IsWorkspace=1
HostName=workspace.example.com

[Sessions\\webdav]
HostName=dav.example.com
UserName=user
FSProtocol=3
"""
    entries = parse_winscp_ini_text(text)
    by_name = {e.name: e for e in entries}
    assert set(by_name) == {"serwer 1s1k ftp", "Moja sesja SFTP", "webdav"}
    ftp = by_name["serwer 1s1k ftp"]
    assert ftp.source == "WinSCP" and ftp.protocol == "ftp" and ftp.supported
    assert (ftp.host, ftp.port, ftp.username) == ("w20.example.pl", 21, "srv1")
    assert ftp.password == "sekret" and ftp.has_password
    assert ftp.local_dir == r"E:\pobrane" and ftp.remote_dir == "/public_html"

    sftp = by_name["Moja sesja SFTP"]
    assert sftp.protocol == "sftp" and sftp.port == 22 and sftp.password == ""
    assert sftp.has_password is False

    webdav = by_name["webdav"]
    assert webdav.supported is False and "WebDAV" in webdav.note


def test_parse_winscp_ini_master_password_hides_secret():
    pwd_hex = _winscp_password("srv1", "host.pl", "sekret")
    text = (
        "[Configuration\\Security]\nUseMasterPassword=1\n\n"
        f"[Sessions\\sesja]\nHostName=host.pl\nPortNumber=21\nUserName=srv1\nPassword={pwd_hex}\nFSProtocol=5\n"
    )
    entries = parse_winscp_ini_text(text)
    assert len(entries) == 1
    assert entries[0].password == "" and "hasłem głównym" in entries[0].note


def test_parse_filezilla_xml():
    def b64(value: str) -> str:
        return base64.b64encode(value.encode("utf-8")).decode("ascii")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<FileZilla3 version="3.60.0" platform="windows">
  <Servers>
    <Server>
      <Host>w20.example.pl</Host><Port>21</Port><Protocol>0</Protocol><Type>0</Type>
      <User>srv1</User><Pass encoding="base64">{b64("haslo-ftp")}</Pass><Logontype>1</Logontype>
      <Name>serwer FTP</Name><RemoteDir>/public_html</RemoteDir><LocalDir>C:\\www</LocalDir>
    </Server>
    <Server>
      <Host>sftp.example.com</Host><Port>2222</Port><Protocol>1</Protocol>
      <User>root</User><Pass encoding="base64">{b64("haslo-sftp")}</Pass><Logontype>1</Logontype>
      <Name>VPS SFTP</Name>
    </Server>
    <Server>
      <Host>ftps.example.com</Host><Port>21</Port><Protocol>4</Protocol>
      <User>user</User><Pass encoding="base64">{b64("x")}</Pass><Logontype>1</Logontype>
      <Name>FTPES</Name>
    </Server>
    <Server>
      <Host>anon.example.com</Host><Port>21</Port><Protocol>0</Protocol>
      <User></User><Logontype>0</Logontype><Name>Anonim</Name>
    </Server>
    <Server>
      <Host>sftp2.example.com</Host><Port>22</Port><Protocol>1</Protocol>
      <User>admin</User><Logontype>1</Logontype><Name>Bez hasła</Name>
    </Server>
  </Servers>
</FileZilla3>"""
    entries = parse_filezilla_xml_text(xml)
    by_name = {e.name: e for e in entries}
    assert set(by_name) == {"serwer FTP", "VPS SFTP", "FTPES", "Anonim", "Bez hasła"}

    ftp = by_name["serwer FTP"]
    assert ftp.source == "FileZilla" and ftp.protocol == "ftp" and ftp.supported
    assert (ftp.host, ftp.port, ftp.username) == ("w20.example.pl", 21, "srv1")
    assert ftp.password == "haslo-ftp" and ftp.remote_dir == "/public_html" and ftp.local_dir == r"C:\www"

    sftp = by_name["VPS SFTP"]
    assert sftp.protocol == "sftp" and sftp.port == 2222 and sftp.password == "haslo-sftp"

    ftpes = by_name["FTPES"]
    assert ftpes.supported is False and "TLS" in ftpes.note

    anon = by_name["Anonim"]
    assert anon.supported is False and "anonimowe" in anon.note

    no_pw = by_name["Bez hasła"]
    assert no_pw.supported and no_pw.password == "" and no_pw.has_password is False


def test_merge_imported_servers():
    w = ImportedServer(
        source="WinSCP", name="serwer 1s1k ftp", protocol="ftp", host="W20.example.pl", port=21,
        username="srv1", password="", remote_dir="/", local_dir=r"E:\pobrane",
    )
    f = ImportedServer(
        source="FileZilla", name="serwer FTP", protocol="ftp", host="w20.example.pl", port=21,
        username="SRV1", password="haslo", remote_dir="/public_html", local_dir="",
    )
    unsupported = ImportedServer(
        source="FileZilla", name="FTPES", protocol="ftp", host="w20.example.pl", port=21,
        username="srv1", password="x", supported=False, note="FTPES nieobsługiwany",
    )
    other = ImportedServer(
        source="WinSCP", name="Inny", protocol="sftp", host="other.pl", port=22, username="root", password="p",
    )
    merged = merge_imported_servers([w, f, unsupported, other])
    assert len(merged) == 2
    first = merged[0]
    assert first.source_label == "WinSCP + FileZilla"
    assert first.password == "haslo" and first.remote_dir == "/public_html"
    assert first.local_dir == r"E:\pobrane" and first.supported
    assert merged[1].name == "Inny" and merged[1].key() != first.key()


def test_collect_all_servers_reads_filezilla_and_reports_problems(tmp_path, monkeypatch):
    from vpspilot import importers as importers_module

    monkeypatch.setattr(importers_module, "load_winscp_registry", lambda: ([], []))
    monkeypatch.setattr(importers_module, "winscp_ini_candidates", lambda: [])
    good = tmp_path / "sitemanager.xml"
    good.write_text(
        """<FileZilla3><Servers><Server><Host>ftp.example.com</Host><Port>21</Port><Protocol>0</Protocol>
        <User>u</User><Pass encoding="base64">cGFzcw==</Pass><Logontype>1</Logontype><Name>FTP</Name></Server></Servers></FileZilla3>""",
        encoding="utf-8",
    )
    bad = tmp_path / "recentservers.xml"
    bad.write_text("<FileZilla3><broken", encoding="utf-8")
    servers, problems = collect_all_servers(
        include_registry=False, include_winscp_ini=False,
        filezilla_files=[(good, "FileZilla"), (bad, "FileZilla")],
    )
    assert [s.name for s in servers] == ["FTP"]
    assert servers[0].password == "pass"
    assert problems and "XML" in problems[0]


def test_import_dialog_selection(qapp):
    from PySide6.QtCore import Qt

    from vpspilot.widgets.import_dialog import ImportDialog

    s1 = ImportedServer("WinSCP", "FTP 1", "ftp", "a.pl", 21, "u1", password="p1")
    s2 = ImportedServer("FileZilla", "SFTP 2", "sftp", "b.pl", 22, "u2", password="")
    s3 = ImportedServer("WinSCP", "Już jest", "sftp", "c.pl", 22, "u3", password="p3")
    s4 = ImportedServer("FileZilla", "FTPS", "ftp", "d.pl", 21, "u4", supported=False, note="FTPS nieobsługiwany")
    existing = {s3.key()}
    dlg = ImportDialog(None, [s1, s2, s3, s4], existing, problems=["ostrzeżenie"])
    assert [s.name for s in dlg.selected_servers()] == ["FTP 1", "SFTP 2"]
    assert dlg.remember_passwords() is True
    assert dlg.import_btn.isEnabled() and "(2)" in dlg.import_btn.text()

    # niezaznaczone/nieobsługiwane elementy nie mają checkboxa
    items = [dlg.list_widget.item(i) for i in range(dlg.list_widget.count())]
    assert items[0].flags() & Qt.ItemIsUserCheckable
    assert not (items[2].flags() & Qt.ItemIsUserCheckable)
    assert not (items[3].flags() & Qt.ItemIsUserCheckable)
    assert "już jest" in items[2].text()
    assert "pominięto" in items[3].text()

    dlg._select_none()
    assert dlg.selected_servers() == [] and not dlg.import_btn.isEnabled()
    dlg._select_all()
    assert len(dlg.selected_servers()) == 2 and dlg.import_btn.isEnabled()
    items[1].setCheckState(Qt.Unchecked)
    assert [s.name for s in dlg.selected_servers()] == ["FTP 1"]
    assert "(1)" in dlg.import_btn.text()
    dlg.remember_box.setChecked(False)
    assert dlg.remember_passwords() is False
    dlg.close()


def test_mainwindow_import_flow(qapp, tmp_path, monkeypatch):
    from vpspilot.widgets import mainwindow as mw

    store = ConnectionStore(tmp_path / "cfg")
    # istniejący profil o tej samej nazwie i ten sam serwer (powinien zostać pominięty)
    existing = ConnectionProfile(name="Mój FTP", protocol="ftp", host="dup.pl", port=21, username="u0", password="x")
    store.save(existing)
    same_name = ConnectionProfile(name="Nowy serwer", protocol="sftp", host="other-name.pl", port=22, username="root")
    store.save(same_name)

    imported = ImportedServer(
        "WinSCP", "Nowy serwer", "ftp", "new.pl", 21, "srv1", password="haslo1",
        remote_dir="/www", local_dir=r"C:\pobrane",
    )
    duplicate = ImportedServer("FileZilla", "Duplikat", "ftp", "dup.pl", 21, "u0", password="haslo2")
    without_password = ImportedServer("FileZilla", "Bez hasła", "sftp", "nopass.pl", 22, "admin")

    monkeypatch.setattr(mw, "collect_all_servers", lambda: ([imported, duplicate, without_password], []))

    class _FakeDialog:
        Accepted = 1

        def __init__(self, parent, servers, existing_keys, problems):
            self.servers = servers

        def exec(self):
            return self.Accepted

        def selected_servers(self):
            return [imported, duplicate, without_password]

        def remember_passwords(self):
            return True

    monkeypatch.setattr(mw, "ImportDialog", _FakeDialog)
    toasts: list[tuple[str, str]] = []
    errors: list = []
    monkeypatch.setattr(mw, "show_error", lambda *a, **k: errors.append(a))

    win = mw.MainWindow(store)
    monkeypatch.setattr(win, "show_toast", lambda text, kind="info": toasts.append((text, kind)))
    win.import_connections()
    assert errors == []

    profiles = {p.name: p for p in store.list_profiles(include_secrets=True)}
    # nazwa „Nowy serwer” była zajęta przez profil o innym hoście -> dostaje sufiks (2)
    assert "Nowy serwer (2)" in profiles
    p = profiles["Nowy serwer (2)"]
    assert p.protocol == "ftp" and p.host == "new.pl" and p.port == 21 and p.username == "srv1"
    assert p.password == "haslo1" and p.save_password is True
    assert p.remote_dir == "/www" and p.local_dir == r"C:\pobrane"
    # duplikat istniejącego serwera pominięty
    assert len([x for x in store.list_profiles() if x.host == "dup.pl"]) == 1
    # bez hasła: profil zapisany, ale bez zapamiętanego hasła
    nopass = profiles["Bez hasła"]
    assert nopass.protocol == "sftp" and nopass.port == 22 and nopass.password == "" and nopass.save_password is False
    assert toasts and toasts[-1][1] == "success" and "Zaimportowano 2" in toasts[-1][0] and "Pominięto: 1" in toasts[-1][0]
    assert win.sidebar.list.count() >= 3

    # brak serwerów -> czytelny komunikat, nic nie importujemy
    monkeypatch.setattr(mw, "collect_all_servers", lambda: ([], ["FileZilla: błąd"]))
    called = []
    monkeypatch.setattr(mw, "show_error", lambda *a, **k: called.append(a))
    win.import_connections()
    assert called and "Brak serwerów" in called[-1][1] and "FileZilla" in called[-1][3]

    # odznaczona opcja zapamiętywania haseł -> profil bez zapisanego hasła
    only = ImportedServer("WinSCP", "Hasło opcjonalne", "ftp", "opt.pl", 21, "u", password="sekret")

    class _NoRememberDialog(_FakeDialog):
        def __init__(self, parent, servers, existing_keys, problems):
            pass

        def selected_servers(self):
            return [only]

        def remember_passwords(self):
            return False

    monkeypatch.setattr(mw, "collect_all_servers", lambda: ([only], []))
    monkeypatch.setattr(mw, "ImportDialog", _NoRememberDialog)
    win.import_connections()
    saved = next(p for p in store.list_profiles(include_secrets=True) if p.name == "Hasło opcjonalne")
    assert saved.password == "" and saved.save_password is False
    win.close()
