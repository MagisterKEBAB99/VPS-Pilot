"""Testy jednostkowe: formatowanie, konfiguracja, sejf haseł, lokalny system plików."""

from __future__ import annotations

import os
import stat

from vpspilot import localfs
from vpspilot.config import ConnectionProfile, ConnectionStore, SecretVault
from vpspilot.formatting import (
    file_kind,
    format_mode,
    format_octal,
    format_size,
    format_speed,
    friendly_fs_error,
    plural_pl,
    safe_local_name,
)


def test_format_size_and_speed():
    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1,0 KB"
    assert format_size(1536) == "1,5 KB"
    assert format_size(1024**2 * 1.4) == "1,4 MB"
    assert format_size(1024**3 * 121) == "121 GB"
    assert format_size(None) == "—"
    assert format_speed(0) == "—"
    assert format_speed(1024 * 1024 * 2.5) == "2,5 MB/s"


def test_polish_plural():
    assert plural_pl(1, "plik", "pliki", "plików") == "plik"
    assert plural_pl(2, "plik", "pliki", "plików") == "pliki"
    assert plural_pl(4, "plik", "pliki", "plików") == "pliki"
    assert plural_pl(5, "plik", "pliki", "plików") == "plików"
    assert plural_pl(12, "plik", "pliki", "plików") == "plików"
    assert plural_pl(22, "plik", "pliki", "plików") == "pliki"
    assert plural_pl(112, "plik", "pliki", "plików") == "plików"


def test_file_kind_labels_and_modes():
    assert file_kind("assets", True) == ("folder", "#5cb8ff", "Katalog")
    assert file_kind("link", True, True) == ("link", "#2dd4bf", "Katalog (link)")
    assert file_kind("foto.PNG", False)[2] == "Obraz PNG"
    assert file_kind("backup.tar.gz", False)[2] == "Archiwum"
    assert file_kind("app.py", False)[2] == "Kod PY"
    assert file_kind("nginx.conf", False)[2] == "Konfiguracja"
    assert file_kind("README.md", False)[2] == "Plik MD"
    assert file_kind("bezrozszerzenia", False)[2] == "Plik"
    assert format_mode(0o100644) == "-rw-r--r--"
    assert format_mode(0o040755) == "drwxr-xr-x"
    assert format_octal(0o644) == "644"
    assert safe_local_name("plik.txt")
    assert not safe_local_name("")
    assert not safe_local_name("..")
    assert not safe_local_name("a/b")
    assert "Nie znaleziono" in friendly_fs_error(FileNotFoundError("x"), "/tmp/abc")
    assert "Brak uprawnień" in friendly_fs_error(PermissionError("x"), "/tmp/abc")


def test_store_secrets_and_crud(tmp_path):
    store = ConnectionStore(tmp_path / "cfg")
    prof = ConnectionProfile(name="", host="vps.example.com", port=2222, username="marcin", password="supersecret", save_password=True)
    store.save(prof)
    assert prof.name == "marcin@vps.example.com"
    assert prof.endpoint == "marcin@vps.example.com:2222"

    connections_raw = store.connections_path.read_text(encoding="utf-8")
    secrets_raw = store.secrets_path.read_text(encoding="utf-8")
    assert "supersecret" not in connections_raw
    assert "supersecret" not in secrets_raw
    assert '"password":' not in connections_raw and '"passphrase":' not in connections_raw

    if os.name != "nt":
        assert stat.S_IMODE(os.stat(store.connections_path).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(store.secrets_path).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(store.vault.key_path).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(store.dir).st_mode) == 0o700

    # świeża instancja store odczytuje zaszyfrowane hasło
    store2 = ConnectionStore(tmp_path / "cfg")
    loaded = store2.get(prof.id)
    assert loaded is not None and loaded.password == "supersecret"
    public = store2.list_profiles(include_secrets=False)[0]
    assert public.password == ""
    assert getattr(public, "_has_secret", False) is True
    assert store2.get(prof.id, include_secrets=False).password == ""

    # wyłączenie zapamiętywania usuwa sekret z sejfu
    loaded.save_password = False
    loaded.password = "w pamięci, ale nie na dysku"
    store2.save(loaded)
    again = store2.get(prof.id)
    assert again.password == ""
    assert getattr(again, "_has_secret", False) is False
    assert "supersecret" not in store2.secrets_path.read_text(encoding="utf-8")

    # set_secret zapisuje pojedyncze pole i włącza flagę
    store2.set_secret(prof.id, "password", "nowe-haslo")
    assert store2.get(prof.id).password == "nowe-haslo"
    assert next(p for p in store2.list_profiles() if p.id == prof.id).save_password is True

    # połączenie z kluczem i hasłem klucza
    key_prof = ConnectionProfile(
        name="Klucz SSH", host="key.example.com", username="root", auth_type="key",
        private_key="/home/marcin/.ssh/id_ed25519", passphrase="tajne-haslo-klucza", save_passphrase=True,
    )
    store2.save(key_prof)
    loaded_key = store2.get(key_prof.id)
    assert loaded_key.passphrase == "tajne-haslo-klucza"
    assert loaded_key.password == ""

    # duplikowanie profilu (z sekretem)
    clone = store2.duplicate(key_prof.id)
    assert clone is not None and clone.id != key_prof.id
    assert clone.display_name == "Klucz SSH (kopia)"
    assert clone.passphrase == "tajne-haslo-klucza"

    # ustawienia i ostatnio używane
    store2.set_setting("last_local_dir", "/home/marcin")
    store2.push_recent(prof.id)
    store2.push_recent(key_prof.id)
    assert store2.get_setting("last_local_dir") == "/home/marcin"
    assert [p.id for p in store2.recent_profiles()][:2] == [key_prof.id, prof.id]

    # usuwanie
    store2.delete(key_prof.id)
    store2.delete(clone.id)
    assert store2.get(key_prof.id) is None
    assert store2.get(clone.id) is None
    assert [p.id for p in store2.recent_profiles()] == [prof.id]

    # ponowne otwarcie zachowuje ustawienia
    store3 = ConnectionStore(tmp_path / "cfg")
    assert store3.get_setting("last_local_dir") == "/home/marcin"
    assert store3.get(prof.id).password == "nowe-haslo"


def test_secret_vault_roundtrip(tmp_path):
    vault = SecretVault(tmp_path / "vault")
    vault.set("id1", {"password": "zażółć gęślą jaźń"})
    assert vault.get("id1") == {"password": "zażółć gęślą jaźń"}
    assert vault.get("missing") == {}
    raw = vault.secrets_path.read_text(encoding="utf-8")
    assert "zażółć" not in raw
    # nowa instancja z tym samym kluczem odszyfrowuje dane
    vault2 = SecretVault(tmp_path / "vault")
    assert vault2.get("id1")["password"] == "zażółć gęślą jaźń"
    vault2.delete("id1")
    assert vault2.get("id1") == {}


def test_corrupted_connections_file_recovers(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "connections.json").write_text("{to nie jest json", encoding="utf-8")
    store = ConnectionStore(cfg)
    assert store.list_profiles() == []
    assert (cfg / "connections.json.bak").exists()


def test_local_filesystem_operations(tmp_path):
    root = tmp_path / "lokal"
    root.mkdir()
    (root / "plik.txt").write_text("abc", encoding="utf-8")
    (root / "katalog").mkdir()
    (root / "katalog" / "wewnatrz.bin").write_bytes(b"12345")

    entries = {e.name: e for e in localfs.list_local(str(root))}
    assert entries["plik.txt"].size == 3 and not entries["plik.txt"].is_dir
    assert entries["katalog"].is_dir and entries["katalog"].size == 0
    assert entries["katalog"].mode & 0o040000

    localfs.local_mkdir(str(root / "nowy"))
    assert (root / "nowy").is_dir()
    localfs.local_rename(str(root / "nowy"), str(root / "zmieniony"))
    assert (root / "zmieniony").is_dir() and not (root / "nowy").exists()
    localfs.local_delete(str(root / "katalog"))
    assert not (root / "katalog").exists()
    localfs.local_delete(str(root / "plik.txt"))
    assert not (root / "plik.txt").exists()

    roots = localfs.local_roots()
    assert any(p == os.path.abspath(os.path.expanduser("~")) for _, p, _ in roots)
    assert localfs.normalize_local_path("~/x") == os.path.abspath(os.path.join(os.path.expanduser("~"), "x"))
    assert localfs.local_parent(os.path.abspath(os.sep)) == os.path.abspath(os.sep)
    assert localfs.local_free_space(str(root)) and localfs.local_free_space(str(root)) > 0
