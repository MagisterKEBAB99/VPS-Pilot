"""Obsługa zwykłego FTP (vsftpd, hosting shared) dla VPS Pilot.

Udostępnia sesję i obiekt ``sftp`` o interfejsie zgodnym z podzbiorem API
Paramiko używanym przez resztę aplikacji (listowanie, stat, rename, otwieranie
plików do odczytu/zapisu). Każdy otwarty plik korzysta z osobnego połączenia
FTP tylko do przesłania danych, więc listowanie i transfery się nie blokują.
"""

from __future__ import annotations

import errno
import ftplib
import posixpath
import re
import socket
import stat
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from .sshcore import AuthError, VpsError, list_remote_dir

FTP_DEFAULT_PORT = 21

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_UNIX_LIST_RE = re.compile(
    r"^(?P<type>[\-dlbcps])(?P<perms>[rwxstST\-]{9})[.+@]?\s+"
    r"(?P<links>\d+)\s+(?P<owner>\S+)\s+(?P<group>\S+)\s+"
    r"(?P<size>\d+)\s+(?P<month>[A-Za-z]{3})\s+(?P<day>\d{1,2})\s+"
    r"(?P<year_or_time>\d{2}:\d{2}|\d{4})\s+(?P<name>.+)$"
)


@dataclass
class FTPAttr:
    """Atrybuty wpisu zdalnego — zgodne z tym, czego używa ``list_remote_dir``."""

    filename: str
    st_mode: int
    st_size: int = 0
    st_mtime: float = 0.0
    st_uid: int | None = None
    st_gid: int | None = None


def _parse_list_line(line: str, now: datetime | None = None) -> FTPAttr | None:
    """Parsuje linię ``LIST`` w formacie Uniksa (vsftpd, proftpd, pure-ftpd…)."""
    m = _UNIX_LIST_RE.match(line.rstrip("\r\n"))
    if not m:
        return None
    kind = m.group("type")
    perms = m.group("perms")
    bits = 0
    for idx, ch in enumerate(perms):
        if ch in "rwxstST":
            bits |= 1 << (8 - idx)
    if kind == "d":
        type_bits = stat.S_IFDIR
        bits |= 0o700
    elif kind == "l":
        type_bits = stat.S_IFLNK
    else:
        type_bits = stat.S_IFREG

    name = m.group("name")
    if kind == "l" and " -> " in name:
        name = name.split(" -> ", 1)[0]
    if not name or name in (".", ".."):
        return None

    now = now or datetime.now()
    month = _MONTHS.get(m.group("month").lower())
    if not month:
        return None
    try:
        day = int(m.group("day"))
        yt = m.group("year_or_time")
        if ":" in yt:
            hour, minute = (int(x) for x in yt.split(":"))
            date = datetime(now.year, month, day, hour, minute)
            if date.timestamp() > now.timestamp() + 86400:
                date = date.replace(year=now.year - 1)
        else:
            date = datetime(int(yt), month, day)
        mtime = date.timestamp()
    except (ValueError, OverflowError, OSError):
        mtime = 0.0

    owner, group = m.group("owner"), m.group("group")
    try:
        uid: int | None = int(owner)
    except ValueError:
        uid = None
    try:
        gid: int | None = int(group)
    except ValueError:
        gid = None
    return FTPAttr(
        filename=name,
        st_mode=type_bits | bits,
        st_size=int(m.group("size")),
        st_mtime=mtime,
        st_uid=uid,
        st_gid=gid,
    )


def _error_perm_kind(text: str) -> str:
    low = text.lower()
    if "permission denied" in low or "access denied" in low or "not allowed" in low:
        return "denied"
    if "exists" in low:
        return "exists"
    if "not empty" in low:
        return "notempty"
    if "not a directory" in low:
        return "notdir"
    if any(k in low for k in (
        "no such file", "not found", "not exist", "failed to open directory",
        "failed to list", "failed to change directory", "could not get file size",
    )):
        return "missing"
    return "other"


def _translate_error(exc: BaseException, path: str) -> OSError:
    if isinstance(exc, ftplib.error_perm):
        text = str(exc)
        kind = _error_perm_kind(text)
        if kind == "denied":
            return PermissionError(errno.EACCES, text, path)
        if kind == "exists":
            return FileExistsError(errno.EEXIST, text, path)
        if kind == "notempty":
            return OSError(errno.ENOTEMPTY, text, path)
        if kind == "notdir":
            return NotADirectoryError(errno.ENOTDIR, text, path)
        if kind == "missing":
            return FileNotFoundError(errno.ENOENT, text, path)
        return OSError(errno.EIO, text, path)
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return OSError(errno.ETIMEDOUT, "Przekroczono czas oczekiwania na serwer FTP.", path)
    if isinstance(exc, ftplib.error_proto):
        return OSError(errno.EPROTO, f"Nieprawidłowa odpowiedź serwera FTP: {exc}", path)
    if isinstance(exc, ftplib.Error):
        return OSError(errno.EIO, f"Błąd serwera FTP: {exc}", path)
    if isinstance(exc, OSError):
        return exc
    return OSError(errno.EIO, str(exc), path)


def describe_ftp_error(exc: BaseException, host: str, port: int) -> str:
    target = f"{host}:{port}"
    if isinstance(exc, AuthError):
        return str(exc)
    if isinstance(exc, socket.gaierror):
        return f"Nie można rozpoznać nazwy hosta „{host}”. Sprawdź adres serwera."
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"Przekroczono czas połączenia z {target}. Sprawdź adres, port i zaporę sieciową."
    if isinstance(exc, ConnectionRefusedError):
        return (
            f"Serwer {target} odrzucił połączenie FTP. Sprawdź, czy usługa FTP działa i port jest otwarty "
            "(dla FTP domyślnie 21, dla SFTP/SSH 22)."
        )
    if isinstance(exc, ftplib.error_proto):
        return (
            f"Host {target} nie wygląda na serwer FTP (nieprawidłowa odpowiedź powitalna). "
            "Jeśli łączysz się z serwerem SFTP/SSH, wybierz protokół SFTP / SSH."
        )
    if isinstance(exc, ftplib.error_perm):
        text = str(exc)
        if text.startswith("530"):
            return "Nieprawidłowy login lub hasło FTP (serwer odrzucił dane logowania)."
        return f"Serwer FTP odrzucił połączenie: {text}"
    if isinstance(exc, OSError):
        if exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
            return f"Brak trasy sieciowej do {target}. Sprawdź połączenie z internetem."
        return f"Nie udało się połączyć z {target}: {exc.strerror or exc}"
    return f"Nie udało się połączyć z {target}: {exc}"


def _check_path(path: str) -> str:
    if any(ch in path for ch in ("\r", "\n", "\x00")):
        raise OSError(errno.EINVAL, "Ścieżka zawiera niedozwolone znaki.", path)
    return path


class _FTPReader:
    """Strumień odczytu pliku zdalnego (własne połączenie FTP, tryb binarny)."""

    def __init__(self, session: "FTPSession", path: str):
        _check_path(path)
        self._path = path
        self._session = session
        self._sock: socket.socket | None = None
        self._ftp: ftplib.FTP | None = None
        self._closed = False
        self._eof = False
        ftp = session._open_data_connection()
        try:
            ftp.voidcmd("TYPE I")
            self._sock = ftp.transfercmd(f"RETR {path}")
            self._sock.settimeout(30)
            self._ftp = ftp
        except Exception as exc:  # noqa: BLE001
            self._abort()
            try:
                ftp.close()
            except Exception:
                pass
            raise _translate_error(exc, path) from exc

    def read(self, size: int = 65536) -> bytes:
        if self._closed or self._eof or self._sock is None:
            return b""
        if not size or size < 0:
            size = 65536
        try:
            data = self._sock.recv(size)
        except Exception as exc:  # noqa: BLE001
            self._abort()
            raise _translate_error(exc, self._path) from exc
        if not data:
            self._eof = True
            self._finish()
            return b""
        return data

    def _finish(self) -> None:
        ftp, sock = self._ftp, self._sock
        self._ftp = None
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if ftp is not None:
            try:
                ftp.voidresp()
            except Exception:
                pass
            try:
                ftp.close()
            except Exception:
                pass

    def _abort(self) -> None:
        sock, ftp = self._sock, self._ftp
        self._sock = None
        self._ftp = None
        self._eof = True
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if ftp is not None:
            try:
                ftp.close()
            except Exception:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._ftp is not None or self._sock is not None:
            self._abort()

    def __enter__(self) -> "_FTPReader":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


class _FTPWriter:
    """Strumień zapisu pliku zdalnego (własne połączenie FTP, tryb binarny)."""

    def __init__(self, session: "FTPSession", path: str):
        _check_path(path)
        self._path = path
        self._sock: socket.socket | None = None
        self._ftp: ftplib.FTP | None = None
        self._closed = False
        self._aborted = False
        ftp = session._open_data_connection()
        try:
            ftp.voidcmd("TYPE I")
            self._sock = ftp.transfercmd(f"STOR {path}")
            self._sock.settimeout(30)
            self._ftp = ftp
        except Exception as exc:  # noqa: BLE001
            self._abort()
            try:
                ftp.close()
            except Exception:
                pass
            raise _translate_error(exc, path) from exc

    def write(self, data: bytes) -> int:
        if self._closed or self._aborted or self._sock is None:
            raise OSError(errno.EBADF, "Plik do zapisu jest już zamknięty.", self._path)
        if not data:
            return 0
        try:
            self._sock.sendall(data)
        except Exception as exc:  # noqa: BLE001
            self._abort()
            raise _translate_error(exc, self._path) from exc
        return len(data)

    def _abort(self) -> None:
        self._aborted = True
        sock, ftp = self._sock, self._ftp
        self._sock = None
        self._ftp = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if ftp is not None:
            try:
                ftp.close()
            except Exception:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._aborted:
            return
        sock, ftp = self._sock, self._ftp
        self._sock = None
        self._ftp = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if ftp is None:
            return
        error: Exception | None = None
        try:
            ftp.voidresp()
        except Exception as exc:  # noqa: BLE001
            error = exc
        finally:
            try:
                ftp.close()
            except Exception:
                pass
        if error is not None:
            raise _translate_error(error, self._path) from error

    def __enter__(self) -> "_FTPWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self._closed = True
            self._abort()
        else:
            self.close()


class FTPFileSystem:
    """Adapter FTP o metodach zgodnych z podzbiorem ``paramiko.SFTPClient``."""

    def __init__(self, session: "FTPSession"):
        self._session = session
        self._lock = session.sftp_lock

    # -- pomocnicze ----------------------------------------------------------
    def _ftp(self) -> ftplib.FTP:
        ftp = self._session.ftp
        if ftp is None or not self._session.is_alive():
            raise ConnectionError(errno.ECONNRESET, "Brak połączenia z serwerem FTP.")
        return ftp

    def _abs(self, path: str) -> str:
        raw = (path or "").strip() or "/"
        _check_path(raw)
        if raw == "~":
            raw = self._session.home or "/"
        elif raw.startswith("~/"):
            raw = posixpath.join(self._session.home or "/", raw[2:])
        if not raw.startswith("/"):
            raw = posixpath.join(self._session.home or "/", raw)
        return posixpath.normpath("/" + raw.lstrip("/"))

    def normalize(self, path: str) -> str:
        return self._abs(path)

    # -- listowanie ----------------------------------------------------------
    def listdir_attr(self, path: str) -> list[FTPAttr]:
        target = self._abs(path)
        with self._lock:
            ftp = self._ftp()
            lines: list[str] = []
            try:
                ftp.retrlines(f"LIST {target}", lines.append)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc
        now = datetime.now()
        attrs: list[FTPAttr] = []
        for line in lines:
            attr = _parse_list_line(line, now)
            if attr is not None:
                attrs.append(attr)
        return attrs

    def _mdtm(self, ftp: ftplib.FTP, path: str) -> float:
        try:
            resp = ftp.sendcmd(f"MDTM {path}")
            raw = resp[4:].strip().split(".")[0]
            if len(raw) >= 14 and raw[:14].isdigit():
                date = datetime.strptime(raw[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                return date.timestamp()
        except Exception:
            pass
        return 0.0

    def lstat(self, path: str) -> FTPAttr:
        target = self._abs(path)
        if target == "/":
            return FTPAttr(filename="/", st_mode=stat.S_IFDIR | 0o755, st_size=0, st_mtime=0.0)
        if any(ch in target for ch in ("\r", "\n", "\x00")):
            raise OSError(errno.EINVAL, "Ścieżka zawiera niedozwolone znaki.", target)
        name = posixpath.basename(target.rstrip("/")) or target
        with self._lock:
            ftp = self._ftp()
            try:
                size = ftp.size(target)
                if size is not None:
                    return FTPAttr(
                        filename=name,
                        st_mode=stat.S_IFREG | 0o644,
                        st_size=int(size),
                        st_mtime=self._mdtm(ftp, target),
                    )
            except ftplib.error_perm as exc:
                if _error_perm_kind(str(exc)) == "denied":
                    raise PermissionError(errno.EACCES, str(exc), target) from exc
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc
            try:
                old = ftp.pwd()
            except Exception:
                old = "/"
            try:
                ftp.cwd(target)
            except ftplib.error_perm as exc:
                # katalog nie istnieje albo to plik — sprawdź plik w listingu katalogu nadrzędnego
                parent = posixpath.dirname(target.rstrip("/")) or "/"
                base = posixpath.basename(target.rstrip("/"))
                try:
                    lines: list[str] = []
                    ftp.retrlines(f"LIST {parent}", lines.append)
                except Exception:
                    raise FileNotFoundError(errno.ENOENT, str(exc), target) from exc
                for line in lines:
                    attr = _parse_list_line(line)
                    if attr is not None and attr.filename == base:
                        return attr
                raise FileNotFoundError(errno.ENOENT, str(exc), target) from exc
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc
            try:
                ftp.cwd(old)
            except Exception:
                pass
            return FTPAttr(filename=name, st_mode=stat.S_IFDIR | 0o755, st_size=0, st_mtime=0.0)

    stat = lstat

    # -- operacje na plikach i katalogach -----------------------------------
    def mkdir(self, path: str) -> None:
        target = _check_path(self._abs(path))
        with self._lock:
            ftp = self._ftp()
            try:
                ftp.mkd(target)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc

    def rmdir(self, path: str) -> None:
        target = _check_path(self._abs(path))
        with self._lock:
            ftp = self._ftp()
            try:
                ftp.rmd(target)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc

    def remove(self, path: str) -> None:
        target = _check_path(self._abs(path))
        with self._lock:
            ftp = self._ftp()
            try:
                ftp.delete(target)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, target) from exc

    def rename(self, src: str, dst: str) -> None:
        src_abs, dst_abs = _check_path(self._abs(src)), _check_path(self._abs(dst))
        with self._lock:
            ftp = self._ftp()
            try:
                ftp.rename(src_abs, dst_abs)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, src_abs) from exc

    def posix_rename(self, src: str, dst: str) -> None:
        """Podmienia plik docelowy: FTP nie ma atomowego rename z nadpisaniem."""
        src_abs, dst_abs = _check_path(self._abs(src)), _check_path(self._abs(dst))
        with self._lock:
            ftp = self._ftp()
            try:
                ftp.rename(src_abs, dst_abs)
                return
            except ftplib.error_perm as exc:
                if _error_perm_kind(str(exc)) == "missing":
                    raise FileNotFoundError(errno.ENOENT, str(exc), src_abs) from exc
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, src_abs) from exc
            # Serwer nie nadpisał istniejącego pliku — usuń stary i ponów.
            try:
                ftp.delete(dst_abs)
            except Exception:
                pass
            try:
                ftp.rename(src_abs, dst_abs)
            except Exception as exc:  # noqa: BLE001
                raise _translate_error(exc, src_abs) from exc

    def chmod(self, path: str, mode: int) -> None:
        raise OSError(errno.ENOSYS, "Serwer FTP nie obsługuje zmiany uprawnień (chmod).", path)

    def open(self, path: str, mode: str = "rb"):
        target = _check_path(self._abs(path))
        if not self._session.is_alive():
            raise ConnectionError(errno.ECONNRESET, "Brak połączenia z serwerem FTP.")
        if mode in ("rb", "r"):
            return _FTPReader(self._session, target)
        if mode in ("wb", "w"):
            return _FTPWriter(self._session, target)
        raise OSError(errno.EINVAL, f"Nieobsługiwany tryb otwarcia pliku: {mode}", target)


class FTPSession:
    """Sesja FTP — interfejs zgodny z ``SSHSession`` używanym przez SessionPage."""

    protocol = "ftp"
    supports_shell = False
    supports_chmod = False

    def __init__(self, profile):
        self.profile = profile
        self.ftp: ftplib.FTP | None = None
        self.sftp: FTPFileSystem | None = None
        self.sftp_lock = threading.RLock()
        self.home: str = "/"
        self.extra_channels_blocked = True
        self.transport = None
        self._alive = False
        self._welcome = ""
        self._stop = threading.Event()
        self._keepalive_thread: threading.Thread | None = None

    @property
    def host(self) -> str:
        return self.profile.host.strip()

    @property
    def port(self) -> int:
        try:
            return int(self.profile.port or FTP_DEFAULT_PORT)
        except (TypeError, ValueError):
            return FTP_DEFAULT_PORT

    @property
    def username(self) -> str:
        return self.profile.username.strip()

    @property
    def password(self) -> str:
        return self.profile.password

    # -- połączenie ----------------------------------------------------------
    def connect(self) -> None:
        self.close()
        profile = self.profile
        if not profile.host.strip():
            raise VpsError("Nie podano adresu serwera.")
        if not profile.username.strip():
            raise VpsError("Nie podano nazwy użytkownika FTP.")
        ftp = ftplib.FTP(encoding="utf-8")
        try:
            ftp.connect(profile.host.strip(), self.port, timeout=15)
            self._welcome = str(ftp.getwelcome() or "")
            ftp.login(profile.username.strip(), profile.password)
            ftp.set_pasv(True)
        except ftplib.error_perm as exc:
            try:
                ftp.close()
            except Exception:
                pass
            text = str(exc)
            if text.startswith("530"):
                raise AuthError("Nieprawidłowy login lub hasło FTP (serwer odrzucił dane logowania).") from exc
            raise VpsError(f"Serwer FTP odrzucił logowanie: {text}") from exc
        except (AuthError, VpsError):
            raise
        except Exception as exc:  # noqa: BLE001
            try:
                ftp.close()
            except Exception:
                pass
            raise VpsError(describe_ftp_error(exc, profile.host.strip(), self.port)) from exc

        self.ftp = ftp
        self._alive = True
        self.sftp = FTPFileSystem(self)
        try:
            self.home = ftp.pwd() or "/"
        except Exception:
            self.home = "/"
        self._stop = threading.Event()
        self._keepalive_thread = threading.Thread(
            target=self._keepalive, name="vpspilot-ftp-keepalive", daemon=True
        )
        self._keepalive_thread.start()

    def _keepalive(self) -> None:
        while not self._stop.wait(30.0):
            with self.sftp_lock:
                ftp = self.ftp
                if ftp is None or not self._alive:
                    return
                try:
                    ftp.voidcmd("NOOP")
                except Exception:
                    self._alive = False
                    return

    def is_alive(self) -> bool:
        return bool(self.ftp is not None and self._alive)

    def close(self) -> None:
        self._stop.set()
        thread, self._keepalive_thread = self._keepalive_thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.2)
        ftp, self.ftp = self.ftp, None
        self.sftp = None
        self._alive = False
        if ftp is not None:
            try:
                ftp.close()
            except Exception:
                pass

    def _open_data_connection(self) -> ftplib.FTP:
        """Nowe, osobne połączenie FTP wyłącznie do przesyłania jednego pliku."""
        ftp = ftplib.FTP(encoding="utf-8")
        try:
            ftp.connect(self.host, self.port, timeout=20)
            ftp.login(self.username, self.password)
            ftp.set_pasv(True)
            return ftp
        except ftplib.error_perm as exc:
            try:
                ftp.close()
            except Exception:
                pass
            text = str(exc)
            if text.startswith("530"):
                raise PermissionError(
                    errno.EACCES, "Serwer FTP odrzucił ponowne logowanie do transferu pliku.", self.host
                ) from exc
            raise _translate_error(exc, self.host) from exc
        except Exception as exc:  # noqa: BLE001
            try:
                ftp.close()
            except Exception:
                pass
            raise _translate_error(exc, self.host) from exc

    # -- operacje ------------------------------------------------------------
    def list_dir(self, path: str):
        if self.sftp is None:
            raise VpsError("Brak połączenia z serwerem.")
        with self.sftp_lock:
            return list_remote_dir(self.sftp, path, self.home)

    def remote_free_space(self, path: str) -> int | None:
        return None

    def server_banner(self) -> str:
        return self._welcome
