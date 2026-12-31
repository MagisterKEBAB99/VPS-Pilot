"""Lokalny serwer SSH/SFTP dla testów integracyjnych (Paramiko, tylko localhost).

Nie jest częścią aplikacji - używany wyłącznie przez pytest i skrypty z katalogu scripts/.
"""

from __future__ import annotations

import errno
import os
import posixpath
import socket
import stat
import threading
import time

import paramiko
from paramiko import (
    AUTH_FAILED,
    AUTH_SUCCESSFUL,
    OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED,
    OPEN_SUCCEEDED,
    SFTP_FAILURE,
    SFTP_OK,
    SFTPAttributes,
    SFTPHandle,
    SFTPServer,
    SFTPServerInterface,
    ServerInterface,
)


class _Handle(SFTPHandle):
    def __init__(self, flags: int, fobj, real_path: str):
        super().__init__(flags)
        self.filename = real_path
        self.readfile = fobj
        self.writefile = fobj

    def stat(self):
        try:
            return SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def chattr(self, attr):
        try:
            SFTPServer.set_file_attr(self.filename, attr)
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)


class RootedSFTPServer(SFTPServerInterface):
    ROOT = "."
    LIST_DELAY = 0.0

    def _real(self, path: str) -> str:
        raw = path or "/"
        if not raw.startswith("/"):
            raw = "/" + raw
        norm = posixpath.normpath(raw)
        rel = norm.lstrip("/")
        root = os.path.abspath(self.ROOT)
        full = os.path.abspath(os.path.join(root, *rel.split("/"))) if rel else root
        try:
            common = os.path.commonpath([root, full])
        except ValueError:
            common = ""
        if os.path.normcase(common) != os.path.normcase(root):
            raise OSError(errno.EACCES, "Path escapes test root")
        return full

    def canonicalize(self, path: str) -> str:
        raw = (path or "/").replace("\\", "/")
        if not raw.startswith("/"):
            raw = "/" + raw
        norm = posixpath.normpath(raw)
        while norm.startswith("//"):
            norm = "/" + norm.lstrip("/")
        return norm or "/"

    def list_folder(self, path: str):
        try:
            if self.LIST_DELAY:
                time.sleep(self.LIST_DELAY)
            real = self._real(path)
            out = []
            for name in os.listdir(real):
                attr = SFTPAttributes.from_stat(os.lstat(os.path.join(real, name)))
                attr.filename = name
                out.append(attr)
            return out
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def stat(self, path: str):
        try:
            return SFTPAttributes.from_stat(os.stat(self._real(path)))
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def lstat(self, path: str):
        try:
            return SFTPAttributes.from_stat(os.lstat(self._real(path)))
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def open(self, path: str, flags: int, attr):
        real = self._real(path)
        flags |= getattr(os, "O_BINARY", 0)
        mode = 0o666
        if attr is not None and attr.st_mode is not None:
            mode = stat.S_IMODE(attr.st_mode) or 0o666
        try:
            fd = os.open(real, flags, mode)
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)
        if (flags & os.O_CREAT) and attr is not None and attr.st_mode is not None:
            try:
                os.chmod(real, mode)
            except OSError:
                pass
        if (flags & os.O_WRONLY) and (flags & os.O_APPEND):
            fmode = "ab"
        elif flags & os.O_WRONLY:
            fmode = "wb"
        elif (flags & os.O_RDWR) and (flags & os.O_APPEND):
            fmode = "a+b"
        elif (flags & os.O_RDWR) and (flags & os.O_CREAT) and (flags & os.O_TRUNC):
            fmode = "w+b"
        elif flags & os.O_RDWR:
            fmode = "r+b"
        else:
            fmode = "rb"
        try:
            fobj = os.fdopen(fd, fmode)
        except OSError as exc:
            os.close(fd)
            return SFTPServer.convert_errno(exc.errno)
        return _Handle(flags, fobj, real)

    def remove(self, path: str):
        try:
            os.unlink(self._real(path))
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def rename(self, oldpath: str, newpath: str):
        try:
            old = self._real(oldpath)
            new = self._real(newpath)
            if os.path.lexists(new):
                return SFTP_FAILURE
            os.rename(old, new)
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def posix_rename(self, oldpath: str, newpath: str):
        try:
            os.replace(self._real(oldpath), self._real(newpath))
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def mkdir(self, path: str, attr):
        try:
            real = self._real(path)
            os.mkdir(real)
            if attr is not None and attr.st_mode is not None:
                try:
                    os.chmod(real, stat.S_IMODE(attr.st_mode))
                except OSError:
                    pass
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def rmdir(self, path: str):
        try:
            os.rmdir(self._real(path))
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def chattr(self, path: str, attr):
        try:
            SFTPServer.set_file_attr(self._real(path), attr)
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def readlink(self, path: str):
        try:
            return os.readlink(self._real(path))
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)

    def symlink(self, target_path: str, path: str):
        try:
            os.symlink(target_path, self._real(path))
            return SFTP_OK
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno)


class _ServerInterface(ServerInterface):
    def __init__(
        self,
        username: str,
        password: str,
        exec_mode: str = "ok",
        shell_mode: str = "ok",
        shell_delay: float = 0.0,
        single_sftp: bool = False,
    ):
        self.username = username
        self.password = password
        self.shell_events: dict[int, bool] = {}
        self.exec_commands: dict[int, str] = {}
        self.window_changes: dict[int, tuple[int, int]] = {}
        self.exec_mode = exec_mode  # ok | reject | hang
        self.shell_mode = shell_mode  # ok | reject
        self.shell_delay = float(shell_delay)
        self.single_sftp = bool(single_sftp)
        self._sftp_requests = 0
        self._sftp_count_lock = threading.Lock()
        self.event = threading.Event()

    def check_channel_subsystem_request(self, channel, name):
        if name == "sftp" and self.single_sftp:
            with self._sftp_count_lock:
                self._sftp_requests += 1
                count = self._sftp_requests
            if count > 1:
                # serwer obsługuje tylko jeden kanał SFTP na połączenie
                return False
        return super().check_channel_subsystem_request(channel, name)

    def get_allowed_auths(self, username: str) -> str:
        return "password,publickey"

    def check_auth_password(self, username: str, password: str) -> int:
        if username == self.username and password == self.password:
            return AUTH_SUCCESSFUL
        return AUTH_FAILED

    def check_auth_publickey(self, username: str, key) -> int:
        return AUTH_SUCCESSFUL if username == self.username and key is not None else AUTH_FAILED

    def check_channel_request(self, kind: str, chanid: int) -> int:
        if kind == "session":
            return OPEN_SUCCEEDED
        return OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_pty_request(self, channel, term, width, height, pixelwidth, pixelheight, modes) -> bool:
        return True

    def check_channel_shell_request(self, channel) -> bool:
        if self.shell_mode == "reject":
            return False
        if self.shell_delay:
            # symuluj wolny serwer, który długo otwiera powłokę
            time.sleep(self.shell_delay)
        self.shell_events[id(channel)] = True
        self.event.set()
        return True

    def check_channel_window_change_request(self, channel, width, height, pixelwidth, pixelheight) -> bool:
        self.window_changes[id(channel)] = (width, height)
        return True

    def check_channel_exec_request(self, channel, command) -> bool:
        if self.exec_mode == "reject":
            return False
        try:
            text = command.decode("utf-8", "replace") if isinstance(command, bytes) else str(command)
        except Exception:
            text = str(command)
        self.exec_commands[id(channel)] = text
        self.event.set()
        return True


class LocalSSHServer:
    """Serwer SSH w tle: hasło lub dowolny klucz, SFTP w katalogu root, prosta powłoka echo."""

    def __init__(
        self,
        root: str,
        username: str = "tester",
        password: str = "secret",
        host_key=None,
        exec_mode: str = "ok",
        shell_mode: str = "ok",
        list_delay: float = 0.0,
        shell_delay: float = 0.0,
        single_sftp: bool = False,
    ):
        self.root = os.path.abspath(root)
        self.username = username
        self.password = password
        self.host_key = host_key or paramiko.RSAKey.generate(2048)
        self.exec_mode = exec_mode
        self.shell_mode = shell_mode
        self.list_delay = float(list_delay)
        self.shell_delay = float(shell_delay)
        self.single_sftp = bool(single_sftp)
        self._stop = threading.Event()
        self._transports: list[paramiko.Transport] = []
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(32)
        self.port = self._sock.getsockname()[1]
        self._accept_thread = threading.Thread(target=self._accept_loop, name="test-ssh-accept", daemon=True)
        self._accept_thread.start()

    @property
    def host(self) -> str:
        return "127.0.0.1"

    def _accept_loop(self) -> None:
        self._sock.settimeout(0.3)
        while not self._stop.is_set():
            try:
                client, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(client,), name="test-ssh-client", daemon=True).start()

    def _handle_client(self, client: socket.socket) -> None:
        transport = paramiko.Transport(client)
        transport.add_server_key(self.host_key)
        sftp_cls = type(
            f"RootedSFTP_{id(client)}",
            (RootedSFTPServer,),
            {"ROOT": self.root, "LIST_DELAY": self.list_delay},
        )
        transport.set_subsystem_handler("sftp", SFTPServer, sftp_cls)
        server = _ServerInterface(self.username, self.password, self.exec_mode, self.shell_mode, self.shell_delay, self.single_sftp)
        with self._lock:
            self._transports.append(transport)
        try:
            transport.start_server(server=server)
        except Exception:
            transport.close()
            return
        try:
            while not self._stop.is_set() and transport.is_active():
                chan = transport.accept(0.3)
                if chan is None:
                    continue
                threading.Thread(target=self._serve_channel, args=(server, chan), name="test-ssh-chan", daemon=True).start()
        except Exception:
            pass
        finally:
            if self._stop.is_set():
                try:
                    transport.close()
                except Exception:
                    pass

    def _serve_channel(self, server: _ServerInterface, chan) -> None:
        key = id(chan)
        deadline = time.time() + 2.0
        while time.time() < deadline and not self._stop.is_set():
            if key in server.exec_commands:
                cmd = server.exec_commands.pop(key)
                if getattr(server, "exec_mode", "ok") == "hang":
                    # symuluj serwer, który przyjmuje exec, ale nigdy nie odpowiada
                    return
                try:
                    if "df" in cmd:
                        chan.sendall(
                            b"Filesystem     1024-blocks     Used Available Capacity Mounted on\n"
                            b"/dev/vda1         41152736 12893456  26151240      34% /\n"
                        )
                    chan.send_exit_status(0)
                except Exception:
                    pass
                try:
                    chan.close()
                except Exception:
                    pass
                return
            if key in server.shell_events:
                server.shell_events.pop(key, None)
                self._serve_shell(chan, server, key)
                return
            time.sleep(0.02)
        # kanał SFTP jest obsługiwany przez SFTPServer - nic nie robimy

    def _prompt(self, chan) -> None:
        try:
            chan.sendall(
                f"\x1b[32m{self.username}@vps-pilot\x1b[0m:\x1b[34m~\x1b[0m$ ".encode("utf-8")
            )
        except Exception:
            pass

    def _serve_shell(self, chan, server: _ServerInterface | None = None, key: int | None = None) -> None:
        buf = ""
        try:
            self._prompt(chan)
            while not self._stop.is_set() and not chan.closed:
                if server is not None and key is not None:
                    change = server.window_changes.pop(key, None)
                    if change is not None:
                        buf = ""
                        try:
                            chan.sendall(b"\r\n")
                            self._prompt(chan)
                        except Exception:
                            break
                        continue
                try:
                    data = chan.recv(4096)
                except socket.timeout:
                    continue
                except Exception:
                    break
                if not data:
                    break
                text = data.decode("utf-8", "replace")
                if "\x03" in text:
                    buf = ""
                    chan.sendall(b"^C\r\n")
                    self._prompt(chan)
                    continue
                if "\r" in text or "\n" in text:
                    sep = "\r" if "\r" in text else "\n"
                    line, _sep, rest = text.partition(sep)
                    buf += line
                    echo = (line + "\r\n").encode("utf-8")
                    chan.sendall(echo)
                    cmd = buf.strip()
                    buf = ""
                    if cmd == "exit":
                        chan.sendall(b"logout\r\n")
                        break
                    elif cmd.startswith("echo "):
                        chan.sendall((cmd[5:] + "\r\n").encode("utf-8"))
                    elif cmd == "whoami":
                        chan.sendall((self.username + "\r\n").encode("utf-8"))
                    elif cmd == "pwd":
                        chan.sendall(b"/\r\n")
                    elif cmd.startswith("df"):
                        chan.sendall(b"/dev/vda1 41152736 12893456 26151240 34% /\r\n")
                    elif cmd:
                        chan.sendall(f"sh: {cmd}: nie znaleziono polecenia (serwer testowy)\r\n".encode("utf-8"))
                    self._prompt(chan)
                    if rest:
                        # pozostała część (np. kilka komend w jednym pakiecie) - obsłuż uproszczone echo
                        cleaned = rest.replace("\r", "").replace("\n", "")
                        if cleaned:
                            buf += cleaned
                else:
                    for ch in text:
                        if ch in ("\x7f", "\b"):
                            if buf:
                                buf = buf[:-1]
                                chan.sendall(b"\b \b")
                        elif ch.isprintable():
                            buf += ch
                            chan.sendall(ch.encode("utf-8"))
        except Exception:
            pass
        finally:
            try:
                chan.close()
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass
        with self._lock:
            transports = list(self._transports)
        for transport in transports:
            try:
                transport.close()
            except Exception:
                pass
        self._accept_thread.join(timeout=1.0)
