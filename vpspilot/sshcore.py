"""Warstwa SSH/SFTP oparta o Paramiko: połączenie, klucze hostów, operacje na plikach."""

from __future__ import annotations

import base64
import errno
import hashlib
import io
import posixpath
import shlex
import socket
import stat
import threading
from functools import lru_cache
from pathlib import Path
from typing import Callable

import paramiko
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from paramiko.ssh_exception import (
    AuthenticationException,
    BadHostKeyException,
    PasswordRequiredException,
)

from .config import ConnectionProfile
from .models import FileEntry

try:  # moduły dostępne tylko na Linuksie
    import grp
    import pwd
except ImportError:  # pragma: no cover - Windows
    grp = None  # type: ignore[assignment]
    pwd = None  # type: ignore[assignment]

HostKeyCallback = Callable[[str, str, str], bool]


# ---------------------------------------------------------------------------
# Wyjątki
# ---------------------------------------------------------------------------

class VpsError(Exception):
    """Błąd z komunikatem gotowym do pokazania użytkownikowi."""


class AuthError(VpsError):
    """Nieprawidłowe dane uwierzytelniające."""


class PassphraseRequired(VpsError):
    """Klucz prywatny wymaga podania hasła."""


class HostKeyRejected(VpsError):
    """Użytkownik odrzucił klucz hosta."""


# ---------------------------------------------------------------------------
# Klucz hosta
# ---------------------------------------------------------------------------

def fingerprint_sha256(key: paramiko.PKey) -> str:
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


class _PromptHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    """Zapytaj użytkownika o nieznany klucz hosta i zapamiętaj zaakceptowany."""

    _lock = threading.Lock()

    def __init__(self, callback: HostKeyCallback | None, known_hosts_path: Path):
        self.callback = callback
        self.known_hosts_path = Path(known_hosts_path)

    def missing_host_key(self, client, hostname, key):  # type: ignore[override]
        fp = fingerprint_sha256(key)
        key_type = key.get_name()
        accepted = False
        if self.callback is not None:
            accepted = bool(self.callback(hostname, key_type, fp))
        if not accepted:
            raise HostKeyRejected("Klucz hosta nie został zaakceptowany.")
        client.get_host_keys().add(hostname, key_type, key)
        with self._lock:
            keys = paramiko.HostKeys()
            try:
                if self.known_hosts_path.exists() and self.known_hosts_path.stat().st_size > 0:
                    keys.load(str(self.known_hosts_path))
            except Exception:
                keys = paramiko.HostKeys()
            keys.add(hostname, key_type, key)
            self.known_hosts_path.parent.mkdir(parents=True, exist_ok=True)
            keys.save(str(self.known_hosts_path))
            try:
                self.known_hosts_path.chmod(0o600)
            except OSError:
                pass


def describe_connect_error(exc: BaseException, host: str, port: int) -> str:
    target = f"{host}:{port}"
    if isinstance(exc, BadHostKeyException):
        return (
            f"Klucz hosta dla {host} nie zgadza się z zapisanym w known_hosts. "
            "Połączenie przerwano ze względów bezpieczeństwa. Jeśli zmiana klucza jest oczekiwana, "
            "usuń stary wpis z ~/.ssh/known_hosts lub z known_hosts w katalogu konfiguracji VPS Pilot."
        )
    if isinstance(exc, AuthenticationException):
        return "Nieprawidłowy login, hasło lub hasło klucza prywatnego."
    if isinstance(exc, PasswordRequiredException):
        return "Klucz prywatny jest zabezpieczony hasłem."
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"Przekroczono czas połączenia z {target}. Sprawdź adres, port i zaporę sieciową."
    if isinstance(exc, socket.gaierror):
        return f"Nie można rozpoznać nazwy hosta „{host}”. Sprawdź adres serwera."
    if isinstance(exc, ConnectionRefusedError):
        return f"Serwer {target} odrzucił połączenie. Sprawdź, czy usługa SSH działa i port jest otwarty."
    if isinstance(exc, ConnectionResetError):
        return f"Serwer {target} przerwał połączenie."
    if isinstance(exc, paramiko.SSHException):
        low = str(exc).lower()
        if "banner" in low:
            return (
                f"Host {target} nie wygląda na serwer SSH (nieprawidłowa odpowiedź powitalna). "
                "Jeśli to serwer FTP, wybierz protokół FTP w ustawieniach połączenia."
            )
        if "no authentication methods" in low or "authentication" in low:
            return "Serwer odrzucił uwierzytelnianie. Sprawdź login, hasło lub klucz."
        return f"Błąd protokołu SSH ({target}): {exc}"
    if isinstance(exc, OSError):
        if exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
            return f"Brak trasy sieciowej do {target}. Sprawdź połączenie z internetem."
        detail = exc.strerror or str(exc)
        return f"Nie udało się połączyć z {target}: {detail}"
    return f"Nie udało się połączyć z {target}: {exc}"


# ---------------------------------------------------------------------------
# Klucze prywatne
# ---------------------------------------------------------------------------

def _wrap_crypto_key(loaded) -> paramiko.PKey:
    """Opakowuje klucz cryptography w obiekt Paramiko (bez zapisu na dysk)."""
    if isinstance(loaded, rsa.RSAPrivateKey):
        return paramiko.RSAKey(key=loaded)
    if isinstance(loaded, ec.EllipticCurvePrivateKey):
        return paramiko.ECDSAKey(vals=(loaded, loaded.public_key()))
    if isinstance(loaded, ed25519.Ed25519PrivateKey):
        pem = loaded.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode("ascii")
        return paramiko.Ed25519Key(file_obj=io.StringIO(pem))
    raise VpsError(f"Nieobsługiwany typ klucza prywatnego: {type(loaded).__name__}.")


def _load_crypto_private_key(data: bytes, passphrase: str):
    """Wczytuje klucz OpenSSH/PEM (RSA, ECDSA, Ed25519), rozpoznając szyfrowanie."""
    password = passphrase.encode("utf-8") if passphrase else None
    if b"BEGIN OPENSSH PRIVATE KEY" in data:
        try:
            return serialization.load_ssh_private_key(data, password=None)
        except Exception:
            if not passphrase:
                raise PassphraseRequired("Klucz prywatny jest zabezpieczony hasłem.")
            try:
                return serialization.load_ssh_private_key(data, password=password)
            except (ValueError, TypeError) as exc:
                # cryptography przy złym haśle zgłasza np. "Corrupt data: broken checksum"
                raise AuthError("Nieprawidłowe hasło do klucza prywatnego.") from exc
            except Exception as exc:  # np. nieobsługiwany algorytm szyfru
                raise VpsError(f"Nie udało się odszyfrować klucza prywatnego: {exc}") from exc
    # Klucze PEM (PKCS#8, tradycyjny OpenSSL) - najpierw sprawdź, czy nie są jawne.
    try:
        return serialization.load_pem_private_key(data, password=None)
    except TypeError as exc:
        low = str(exc).lower()
        if "encrypted" not in low and "password" not in low:
            raise VpsError("Nieprawidłowy format klucza prywatnego.") from exc
        if not passphrase:
            raise PassphraseRequired("Klucz prywatny jest zabezpieczony hasłem.") from exc
        try:
            return serialization.load_pem_private_key(data, password=password)
        except (ValueError, TypeError) as exc2:
            raise AuthError("Nieprawidłowe hasło do klucza prywatnego.") from exc2
    except ValueError as exc:
        # Może to być OpenSSH w innym wariancie nagłówka - spróbuj jeszcze raz odpowiednim loaderem.
        try:
            return serialization.load_ssh_private_key(data, password=password)
        except (ValueError, TypeError) as exc2:
            low = str(exc2).lower()
            if passphrase and ("incorrect" in low or "decrypt" in low or "password" in low):
                raise AuthError("Nieprawidłowe hasło do klucza prywatnego.") from exc2
            raise VpsError(
                "Nie udało się wczytać klucza prywatnego. Obsługiwane są klucze OpenSSH i PEM (RSA, ECDSA, Ed25519)."
            ) from exc


def load_private_key(path: str, passphrase: str = "") -> paramiko.PKey:
    text_path = (path or "").strip()
    if not text_path:
        raise VpsError("Nie wybrano pliku klucza prywatnego.")
    key_path = Path(text_path).expanduser()
    cert_path: Path | None = None
    if str(key_path).endswith("-cert.pub"):
        cert_path = key_path
        key_path = Path(str(key_path)[: -len("-cert.pub")])
    elif Path(str(key_path) + "-cert.pub").is_file():
        cert_path = Path(str(key_path) + "-cert.pub")
    if not key_path.is_file():
        raise VpsError(f"Nie znaleziono pliku klucza prywatnego: {key_path}")
    try:
        data = key_path.read_bytes()
    except OSError as exc:
        raise VpsError(f"Nie można odczytać pliku klucza prywatnego: {exc}") from exc
    if b"BEGIN PUTTY PRIVATE KEY" in data or b"PuTTY-User-Key-File" in data:
        raise VpsError(
            "Format PuTTY (PPK) nie jest obsługiwany bezpośrednio. Przekonwertuj klucz: "
            "puttygen klucz.ppk -O private-openssh -o ~/.ssh/id_ed25519"
        )
    try:
        loaded = _load_crypto_private_key(data, passphrase or "")
        key = _wrap_crypto_key(loaded)
    except (PassphraseRequired, AuthError, VpsError):
        raise
    except Exception as exc:  # noqa: BLE001
        raise VpsError(
            f"Nie udało się wczytać klucza prywatnego „{key_path.name}”. "
            "Obsługiwane są klucze OpenSSH i PEM (RSA, ECDSA, Ed25519)."
        ) from exc
    if cert_path is not None and cert_path.is_file():
        try:
            key.load_certificate(str(cert_path))
        except Exception:
            pass
    return key


# ---------------------------------------------------------------------------
# Ścieżki i listing zdalny
# ---------------------------------------------------------------------------

def norm_remote_abs(path: str) -> str:
    """Normalizuje absolutną ścieżkę POSIX (pojedynczy wiodący ukośnik)."""
    if not path:
        return "/"
    if path.startswith("/"):
        return posixpath.normpath("/" + path.lstrip("/"))
    return posixpath.normpath(path)


def resolve_remote_path(text: str, cwd: str | None, home: str) -> str:
    t = (text or "").strip()
    if not t:
        return home or "/"
    if t == "~":
        return home or "/"
    if t.startswith("~/"):
        return posixpath.normpath(posixpath.join(home or "/", t[2:]))
    if t.startswith("/"):
        return posixpath.normpath("/" + t.lstrip("/"))
    base = cwd or home or "/"
    return posixpath.normpath(posixpath.join(base, t))


@lru_cache(maxsize=512)
def _uid_name(uid: int) -> str:
    if pwd is not None:
        try:
            return pwd.getpwuid(uid).pw_name
        except (KeyError, OverflowError):
            pass
    return str(uid)


@lru_cache(maxsize=512)
def _gid_name(gid: int) -> str:
    if grp is not None:
        try:
            return grp.getgrgid(gid).gr_name
        except (KeyError, OverflowError):
            pass
    return str(gid)


def list_remote_dir(sftp: paramiko.SFTPClient, path: str, home: str) -> tuple[str, list[FileEntry]]:
    """Listuje katalog zdalny. Zwraca (kanoniczna_ścieżka, wpisy)."""
    target = resolve_remote_path(path, home, home)
    norm = sftp.normalize(target)
    norm = posixpath.normpath(norm) if norm else target
    entries: list[FileEntry] = []
    for attr in sftp.listdir_attr(norm):
        name = attr.filename
        if name in (".", ".."):
            continue
        full = posixpath.join(norm, name)
        mode = int(attr.st_mode or 0)
        is_link = stat.S_ISLNK(mode)
        is_dir = stat.S_ISDIR(mode)
        size = int(attr.st_size or 0)
        mtime = float(attr.st_mtime or 0.0)
        if is_link:
            # Dla dowiązania sprawdzamy cel, aby wiedzieć, czy można do niego wejść.
            try:
                target_attr = sftp.stat(full)
                target_mode = int(target_attr.st_mode or 0)
                is_dir = stat.S_ISDIR(target_mode)
                size = int(target_attr.st_size or 0)
                mtime = float(target_attr.st_mtime or mtime)
            except IOError:
                is_dir = False
        entries.append(
            FileEntry(
                name=name,
                path=full,
                is_dir=is_dir,
                is_link=is_link,
                size=size,
                mtime=mtime,
                mode=mode,
                owner=_uid_name(attr.st_uid) if attr.st_uid is not None else "",
                group=_gid_name(attr.st_gid) if attr.st_gid is not None else "",
            )
        )
    return norm, entries


def ensure_remote_dir(sftp: paramiko.SFTPClient, path: str, known: set[str] | None = None) -> None:
    """Tworzy katalog (i brakujących rodziców) na serwerze, z pamięcią podręczną."""
    cache = known if known is not None else set()
    current = norm_remote_abs(path)
    if not current or current == "/":
        cache.add("/")
        return
    if current in cache:
        return
    try:
        attr = sftp.stat(current)
        if stat.S_ISDIR(int(attr.st_mode or 0)):
            cache.add(current)
            return
        raise VpsError(f"„{current}” istnieje na serwerze, ale nie jest katalogiem.")
    except FileNotFoundError:
        pass
    except IOError as exc:
        if getattr(exc, "errno", None) not in (None, errno.ENOENT):
            raise
    parent = posixpath.dirname(current)
    if parent == current:
        raise VpsError(f"Nie można utworzyć katalogu „{current}”.")
    ensure_remote_dir(sftp, parent, cache)
    try:
        sftp.mkdir(current)
    except IOError as exc:
        # Wyścig: katalog mógł zostać utworzony w międzyczasie.
        try:
            attr = sftp.stat(current)
            if not stat.S_ISDIR(int(attr.st_mode or 0)):
                raise
        except IOError:
            raise exc
    cache.add(current)


def remote_exists(sftp: paramiko.SFTPClient, path: str) -> bool:
    try:
        sftp.lstat(path)
        return True
    except IOError:
        return False


def remote_existing_paths(sftp: paramiko.SFTPClient, paths: list[str]) -> set[str]:
    """Zwraca podzbiór ścieżek, które już istnieją na serwerze.

    Zamiast wykonywać ``lstat`` dla każdego pliku osobno (co przy setkach
    plików na wolnym łączu zamraża UI), listuje każdy katalog docelowy tylko raz.
    """
    by_dir: dict[str, set[str]] = {}
    for path in paths:
        directory = posixpath.dirname(path) or "/"
        name = posixpath.basename(path)
        if name:
            by_dir.setdefault(directory, set()).add(name)
    existing: set[str] = set()
    for directory, names in by_dir.items():
        try:
            listing = sftp.listdir_attr(directory)
        except IOError as exc:
            err = getattr(exc, "errno", None)
            if err in (None, errno.ENOENT) and ("no such file" in str(exc).lower() or err == errno.ENOENT):
                # katalog docelowy jeszcze nie istnieje - żaden plik w nim nie istnieje
                continue
            # brak listowania (np. uprawnienia) - sprawdź pojedynczo
            for name in names:
                full = posixpath.join(directory, name)
                if remote_exists(sftp, full):
                    existing.add(full)
            continue
        present = {attr.filename for attr in listing}
        for name in names & present:
            existing.add(posixpath.join(directory, name))
    return existing


def remote_remove_tree(sftp: paramiko.SFTPClient, path: str) -> None:
    """Rekurencyjnie usuwa plik/katalog/dowiązanie na serwerze."""
    norm = norm_remote_abs(path)
    if norm == "/":
        raise VpsError("Nie można usunąć katalogu głównego serwera.")
    st = sftp.lstat(norm)
    mode = int(st.st_mode or 0)
    if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
        for attr in sftp.listdir_attr(norm):
            child = posixpath.join(norm, attr.filename)
            _remote_remove_child(sftp, child, attr)
        sftp.rmdir(norm)
    else:
        sftp.remove(norm)


def _remote_remove_child(sftp: paramiko.SFTPClient, path: str, attr: paramiko.SFTPAttributes) -> None:
    mode = int(attr.st_mode or 0)
    if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
        for sub in sftp.listdir_attr(path):
            _remote_remove_child(sftp, posixpath.join(path, sub.filename), sub)
        sftp.rmdir(path)
    else:
        sftp.remove(path)


def remote_makedirs_simple(sftp: paramiko.SFTPClient, path: str) -> None:
    ensure_remote_dir(sftp, path, set())


# ---------------------------------------------------------------------------
# Sesja SSH
# ---------------------------------------------------------------------------

class SSHSession:
    """Otwarte połączenie SSH + kanał SFTP używany przez wątek UI."""

    def __init__(self, profile: ConnectionProfile, known_hosts_path: Path, host_key_callback: HostKeyCallback | None = None):
        self.profile = profile
        self.known_hosts_path = Path(known_hosts_path)
        self.host_key_callback = host_key_callback
        self.client: paramiko.SSHClient | None = None
        self.transport: paramiko.Transport | None = None
        self.sftp: paramiko.SFTPClient | None = None
        # Cały ruch SFTP idzie jednym kanałem, serializowany tym zamkiem.
        # Jest to zgodne z serwerami ograniczającymi liczbę kanałów SFTP
        # na jedno połączenie.
        self.sftp_lock = threading.RLock()
        # Ustawiane, gdy serwer nie przyjmuje dodatkowych kanałów SSH (exec/powłoka).
        self.extra_channels_blocked = False
        self.home: str = "/"

    # -- połączenie ----------------------------------------------------------
    def connect(self) -> None:
        self.close()
        profile = self.profile
        if not profile.host.strip():
            raise VpsError("Nie podano adresu serwera.")
        if not profile.username.strip():
            raise VpsError("Nie podano nazwy użytkownika.")

        client = paramiko.SSHClient()
        try:
            client.load_system_host_keys()
        except Exception:
            pass
        if self.known_hosts_path.exists() and self.known_hosts_path.stat().st_size > 0:
            try:
                client.load_host_keys(str(self.known_hosts_path))
            except Exception:
                pass
        client.set_missing_host_key_policy(_PromptHostKeyPolicy(self.host_key_callback, self.known_hosts_path))

        kwargs = dict(
            hostname=profile.host,
            port=int(profile.port),
            username=profile.username,
            timeout=12,
            banner_timeout=12,
            auth_timeout=15,
            allow_agent=False,
            look_for_keys=False,
        )
        try:
            if profile.auth_type == "key":
                key = load_private_key(profile.private_key, profile.passphrase)
                client.connect(pkey=key, **kwargs)
            else:
                client.connect(password=profile.password, **kwargs)
        except (PassphraseRequired, AuthError, HostKeyRejected, VpsError):
            client.close()
            raise
        except Exception as exc:
            client.close()
            raise VpsError(describe_connect_error(exc, profile.host, int(profile.port))) from exc

        try:
            transport = client.get_transport()
            if transport is None or not transport.is_active():
                raise VpsError("Serwer zamknął połączenie tuż po uwierzytelnieniu.")
            transport.set_keepalive(30)
            sftp = client.open_sftp()
            try:
                sftp.get_channel().settimeout(30)
            except Exception:
                pass
            try:
                home = sftp.normalize(".")
            except Exception:
                home = "/"
        except VpsError:
            client.close()
            raise
        except Exception as exc:
            client.close()
            raise VpsError(f"Połączono, ale nie udało się uruchomić podsystemu SFTP: {exc}") from exc

        self.client = client
        self.transport = transport
        self.sftp = sftp
        self.home = home or "/"

    def is_alive(self) -> bool:
        try:
            return bool(self.transport is not None and self.transport.is_active() and self.client is not None)
        except Exception:
            return False

    def close(self) -> None:
        sftp, client = self.sftp, self.client
        self.sftp = None
        self.client = None
        self.transport = None
        if sftp is not None:
            try:
                sftp.close()
            except Exception:
                pass
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    # -- operacje ------------------------------------------------------------
    def list_dir(self, path: str) -> tuple[str, list[FileEntry]]:
        if self.sftp is None:
            raise VpsError("Brak połączenia z serwerem.")
        with self.sftp_lock:
            return list_remote_dir(self.sftp, path, self.home)

    def open_sftp(self) -> paramiko.SFTPClient:
        if self.transport is None or not self.transport.is_active():
            raise VpsError("Połączenie z serwerem zostało utracone.")
        return paramiko.SFTPClient.from_transport(self.transport)

    def remote_free_space(self, path: str) -> int | None:
        """Wolne miejsce na serwerze przez ``df -Pk`` (SFTP nie ma statvfs)."""
        if self.client is None or self.extra_channels_blocked:
            return None
        stdout = None
        try:
            cmd = f"LC_ALL=C df -Pk -- {shlex.quote(path)} 2>/dev/null"
            _stdin, stdout, _stderr = self.client.exec_command(cmd, timeout=3)
            output = stdout.read(4096).decode("utf-8", "replace").strip().splitlines()
            if not output:
                return None
            parts = output[-1].split()
            if len(parts) >= 6:
                return int(parts[3]) * 1024
        except Exception as exc:
            # Serwer nie przyjmuje kolejnego kanału na połączeniu - nie próbuj ponownie.
            if "timeout opening channel" in str(exc).lower():
                self.extra_channels_blocked = True
            return None
        finally:
            # zamknij kanał polecenia (zwalnia zawieszony df i wątek)
            if stdout is not None:
                try:
                    stdout.channel.close()
                except Exception:
                    pass
        return None

    def server_banner(self) -> str:
        if self.transport is not None:
            return str(getattr(self.transport, "remote_version", "") or "")
        return ""
