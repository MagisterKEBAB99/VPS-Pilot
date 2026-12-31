"""Testy warstwy SSH/SFTP, kluczy, znanych hostów i menedżera transferów."""

from __future__ import annotations

import os
import stat
import time

import paramiko
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, Encoding, NoEncryption, PrivateFormat

from tests.ssh_test_server import LocalSSHServer
from vpspilot.config import ConnectionProfile
from vpspilot.sshcore import (
    AuthError,
    HostKeyRejected,
    PassphraseRequired,
    SSHSession,
    VpsError,
    ensure_remote_dir,
    list_remote_dir,
    load_private_key,
    remote_existing_paths,
    remote_remove_tree,
)
from vpspilot.transfers import TransferManager


def poll(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "srv"
    (root / "var" / "www").mkdir(parents=True)
    (root / "var" / "www" / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")
    srv = LocalSSHServer(str(root))
    yield srv, root
    srv.stop()


def make_profile(port: int, **kwargs) -> ConnectionProfile:
    base = dict(name="Test", host="127.0.0.1", port=port, username="tester", password="secret")
    base.update(kwargs)
    return ConnectionProfile(**base)


def test_host_key_accept_reject_and_persist(server, tmp_path):
    srv, _root = server
    known = tmp_path / "cfg" / "known_hosts"

    # odrzucenie klucza przez użytkownika
    core = SSHSession(make_profile(srv.port), known, lambda host, kt, fp: False)
    with pytest.raises(HostKeyRejected):
        core.connect()
    assert not known.exists()

    # akceptacja i zapis odcisku w known_hosts
    seen = []

    def accept(host, key_type, fingerprint):
        seen.append((host, key_type, fingerprint))
        return True

    core = SSHSession(make_profile(srv.port), known, accept)
    core.connect()
    try:
        assert len(seen) == 1
        host, key_type, fingerprint = seen[0]
        assert thread_safe_host(host, srv.port)
        assert key_type == "ssh-rsa"
        assert fingerprint.startswith("SHA256:")
        assert known.exists()
        if os.name != "nt":
            assert stat.S_IMODE(os.stat(known).st_mode) == 0o600
        # kolejne połączenie nie pyta ponownie o znany klucz
        calls = []
        core2 = SSHSession(make_profile(srv.port), known, lambda *a: calls.append(a) or True)
        core2.connect()
        core2.close()
        assert calls == []
    finally:
        core.close()


def thread_safe_host(host: str, port: int) -> bool:
    return host in (f"[127.0.0.1]:{port}", "127.0.0.1")


def test_wrong_password_and_key_auth(server, tmp_path):
    srv, _root = server
    known = tmp_path / "known_hosts"

    bad = SSHSession(make_profile(srv.port, password="zle"), known, lambda *a: True)
    with pytest.raises(VpsError) as excinfo:
        bad.connect()
    assert "Nieprawid" in str(excinfo.value)  # "Nieprawidłowy login, hasło..."

    # klucz RSA w formacie PEM zaszyfrowany hasłem
    rsa_key = paramiko.RSAKey.generate(2048)
    pem_path = tmp_path / "id_rsa_enc"
    rsa_key.write_private_key_file(str(pem_path), password="keypass")

    with pytest.raises(PassphraseRequired):
        load_private_key(str(pem_path), "")
    with pytest.raises(AuthError):
        load_private_key(str(pem_path), "zle-haslo")
    assert load_private_key(str(pem_path), "keypass").get_name() == "ssh-rsa"

    # klucz Ed25519 w formacie OpenSSH zaszyfrowany hasłem
    ed_key = ed25519.Ed25519PrivateKey.generate()
    ssh_pem = ed_key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, BestAvailableEncryption(b"keypass"))
    ed_path = tmp_path / "id_ed25519_enc"
    ed_path.write_bytes(ssh_pem)
    with pytest.raises(PassphraseRequired):
        load_private_key(str(ed_path), "")
    with pytest.raises(AuthError):
        load_private_key(str(ed_path), "zle-haslo")
    assert load_private_key(str(ed_path), "keypass").get_name() == "ssh-ed25519"
    # niezaszyfrowany klucz z podanym niepotrzebnie hasłem nadal działa
    plain = ed_key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption())
    plain_path = tmp_path / "id_ed25519"
    plain_path.write_bytes(plain)
    assert load_private_key(str(plain_path), "cokolwiek").get_name() == "ssh-ed25519"

    # logowanie kluczem przez SSH
    key_profile = make_profile(srv.port, password="", auth_type="key", private_key=str(pem_path), passphrase="keypass")
    client = SSHSession(key_profile, known, lambda *a: True)
    client.connect()
    try:
        norm, entries = client.list_dir("/var/www")
        assert norm == "/var/www"
        assert [e.name for e in entries] == ["index.html"]
    finally:
        client.close()

    # brak pliku klucza
    with pytest.raises(VpsError) as missing:
        load_private_key(str(tmp_path / "nie-ma"), "")
    assert "Nie znaleziono" in str(missing.value)


def test_remote_operations_and_free_space(server, tmp_path):
    srv, root = server
    core = SSHSession(make_profile(srv.port), tmp_path / "known", lambda *a: True)
    core.connect()
    try:
        assert core.is_alive()
        free = core.remote_free_space("/var/www")
        assert free == 26151240 * 1024
        www = root / "var" / "www"
        assert core.list_dir("/var/www")[0] == "/var/www"

        # tworzenie zagnieżdżonych katalogów
        ensure_remote_dir(core.sftp, "/var/www/a/b/c")
        assert (www / "a" / "b" / "c").is_dir()
        ensure_remote_dir(core.sftp, "/var/www/a/b/c")  # idempotentne

        # zapis pliku przez SFTP i ponowne listowanie
        with core.sftp.open("/var/www/a/b/plik.txt", "w") as fh:
            fh.write("treść")
        norm, entries = list_remote_dir(core.sftp, "/var/www/a/b", core.home)
        by_name = {e.name: e for e in entries}
        assert set(by_name) == {"c", "plik.txt"}
        assert by_name["plik.txt"].size == len("treść".encode("utf-8"))
        assert by_name["c"].is_dir and not by_name["plik.txt"].is_dir
        assert by_name["plik.txt"].mode & 0o100000

        # zmiana nazwy
        core.sftp.rename("/var/www/a/b/plik.txt", "/var/www/a/b/nowy.txt")
        assert (www / "a" / "b" / "nowy.txt").exists()

        # zbiorcze sprawdzanie konfliktów: istniejące, brakujące i katalog jeszcze nieistniejący
        existing = remote_existing_paths(
            core.sftp,
            [
                "/var/www/index.html",
                "/var/www/a/b/nowy.txt",
                "/var/www/nie-ma.txt",
                "/var/www/nowy-katalog/plik.txt",
                "/var/www/a/b/c/tez-nie-ma.txt",
            ],
        )
        assert existing == {"/var/www/index.html", "/var/www/a/b/nowy.txt"}

        # usuwanie rekurencyjne
        remote_remove_tree(core.sftp, "/var/www/a")
        assert not (www / "a").exists()
        with pytest.raises(VpsError):
            remote_remove_tree(core.sftp, "/")

        if os.name != "nt":
            core.sftp.chmod("/var/www/index.html", 0o600)
            assert stat.S_IMODE(os.stat(www / "index.html").st_mode) == 0o600
    finally:
        core.close()
        assert not core.is_alive()


def test_transfer_manager_parallel_cancel_and_cleanup(server, tmp_path):
    srv, root = server
    www = root / "var" / "www"
    core = SSHSession(make_profile(srv.port), tmp_path / "known", lambda *a: True)
    core.connect()
    try:
        big = tmp_path / "big.bin"
        payload = os.urandom(3 * 1024 * 1024)
        big.write_bytes(payload)
        local_out = tmp_path / "out" / "big-download.bin"

        manager = TransferManager(core, max_parallel=1)
        first = manager.add_upload(str(big), "/var/www/big1.bin", len(payload))
        second = manager.add_upload(str(big), "/var/www/big2.bin", len(payload))
        manager.cancel(second)  # jeszcze oczekuje w kolejce
        assert manager.get(second).status == "cancelled"

        assert poll(lambda: not manager.has_active(), 15.0)
        t1 = manager.get(first)
        t2 = manager.get(second)
        assert t1.status == "done", t1.error
        assert t1.progress == 1.0 and t1.transferred == len(payload)
        assert t2.status == "cancelled"
        assert (www / "big1.bin").read_bytes() == payload
        assert not (www / "big2.bin").exists()
        # brak plików tymczasowych po transferze
        assert not [p.name for p in www.iterdir() if "vpspilot" in p.name or p.name.endswith(".part")]

        # pobieranie z weryfikacją zawartości
        dl = manager.add_download("/var/www/big1.bin", str(local_out), len(payload))
        assert poll(lambda: not manager.has_active(), 15.0)
        td = manager.get(dl)
        assert td.status == "done", td.error
        assert local_out.read_bytes() == payload
        assert not [p.name for p in local_out.parent.iterdir() if ".part" in p.name]

        # błędny transfer -> status error z komunikatem, bez wyjątku
        bad = manager.add_download("/var/www/nie-ma.bin", str(tmp_path / "out" / "brak.bin"), 10)
        assert poll(lambda: manager.get(bad).status == "error", 8.0)
        assert manager.get(bad).error

        # retry + remove + clear
        manager.remove(bad)
        assert bad not in manager.task_ids()
        manager.clear_finished()
        assert manager.task_ids() == []
        summary = manager.summary()
        assert summary["total"] == 0 and summary["active"] == 0
    finally:
        core.close()
