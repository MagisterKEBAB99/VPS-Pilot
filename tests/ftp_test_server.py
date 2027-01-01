"""Minimalny lokalny serwer FTP dla testów integracyjnych (tylko 127.0.0.1).

Obsługuje podzbiór poleceń FTP potrzebny VPS Pilot: logowanie, PASV, LIST,
SIZE, MDTM, CWD, PWD, RETR, STOR, DELE, MKD, RMD, RNFR/RNTO, TYPE, NOOP.
"""

from __future__ import annotations

import os
import posixpath
import socket
import socketserver
import stat
import threading
import time
from pathlib import Path


class _FTPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _FTPHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        super().setup()
        self._pasv: socket.socket | None = None
        self._pending_rename: str | None = None
        self._cwd = "/"
        self._logged_in = False
        self._username = ""

    def finish(self) -> None:
        if self._pasv is not None:
            try:
                self._pasv.close()
            except Exception:
                pass
        super().finish()

    # -- pomocnicze ---------------------------------------------------------
    def _reply(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode("utf-8"))
        self.wfile.flush()

    def _resolve(self, arg: str) -> str:
        raw = (arg or "").strip() or "/"
        if not raw.startswith("/"):
            raw = posixpath.join(self._cwd, raw)
        norm = posixpath.normpath("/" + raw.lstrip("/"))
        config = self.server.config  # type: ignore[attr-defined]
        return str(Path(config.root) / norm.lstrip("/"))

    def _virtual(self, real: str) -> str:
        config = self.server.config  # type: ignore[attr-defined]
        rel = Path(real).relative_to(Path(config.root)).as_posix()
        return "/" if rel in ("", ".") else "/" + rel

    def _stat_line(self, real: str) -> str | None:
        try:
            st = os.lstat(real)
        except OSError:
            return None
        name = os.path.basename(real)
        mode = stat.filemode(st.st_mode)
        size = 0 if stat.S_ISDIR(st.st_mode) else st.st_size
        mt = time.localtime(st.st_mtime)
        now = time.time()
        if abs(now - st.st_mtime) < 180 * 24 * 3600 and st.st_mtime <= now + 3600:
            date = time.strftime("%b %d %H:%M", mt)
        else:
            date = time.strftime("%b %d  %Y", mt)
        return f"{mode}    1 {st.st_uid:<8} {st.st_gid:<8} {size:>12} {date} {name}"

    def _accept_data(self) -> socket.socket:
        if self._pasv is None:
            raise OSError("brak połączenia PASV")
        conn, _addr = self._pasv.accept()
        try:
            self._pasv.close()
        except Exception:
            pass
        self._pasv = None
        conn.settimeout(15)
        return conn

    # -- obsługa poleceń ----------------------------------------------------
    def handle(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        self._reply("220 (vsFTPd test server)")
        while True:
            raw = self.rfile.readline()
            if not raw:
                break
            try:
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
            except Exception:
                break
            cmd, _sep, arg = text.partition(" ")
            cmd = cmd.upper()
            if cmd == "USER":
                self._username = arg.strip()
                self._reply("331 Please specify the password.")
            elif cmd == "PASS":
                if self._username == config.username and arg == config.password:
                    self._logged_in = True
                    self._reply("230 Login successful.")
                else:
                    self._logged_in = False
                    self._reply("530 Login incorrect.")
            elif cmd == "QUIT":
                self._reply("221 Goodbye.")
                break
            elif cmd == "NOOP":
                self._reply("200 NOOP ok.")
            elif not self._logged_in:
                self._reply("530 Please login with USER and PASS.")
            elif cmd == "PWD":
                self._reply(f'257 "{self._cwd}" is the current directory')
            elif cmd == "TYPE":
                self._reply("200 Switching to Binary mode.")
            elif cmd == "PASV":
                self._pasv_command()
            elif cmd == "CWD":
                real = self._resolve(arg)
                if os.path.isdir(real):
                    self._cwd = self._virtual(real)
                    self._reply("250 Directory successfully changed.")
                else:
                    self._reply("550 Failed to change directory.")
            elif cmd in ("LIST", "NLST"):
                self._list_command(arg, names_only=cmd == "NLST")
            elif cmd == "SIZE":
                real = self._resolve(arg)
                if os.path.isfile(real):
                    self._reply(f"213 {os.path.getsize(real)}")
                else:
                    self._reply("550 Could not get file size.")
            elif cmd == "MDTM":
                real = self._resolve(arg)
                if os.path.exists(real):
                    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime(os.path.getmtime(real)))
                    self._reply(f"213 {stamp}")
                else:
                    self._reply("550 Could not get file modification time.")
            elif cmd == "RETR":
                self._retr_command(arg)
            elif cmd == "STOR":
                self._stor_command(arg)
            elif cmd == "DELE":
                real = self._resolve(arg)
                if os.path.isfile(real):
                    try:
                        os.remove(real)
                        self._reply("250 Delete operation successful.")
                    except OSError:
                        self._reply("550 Delete operation failed.")
                else:
                    self._reply("550 No such file or directory.")
            elif cmd == "MKD":
                real = self._resolve(arg)
                try:
                    os.mkdir(real)
                    self._reply(f'257 "{self._virtual(real)}" created')
                except FileExistsError:
                    self._reply("550 File exists.")
                except OSError:
                    self._reply("550 Create directory operation failed.")
            elif cmd == "RMD":
                real = self._resolve(arg)
                try:
                    os.rmdir(real)
                    self._reply("250 Remove directory operation successful.")
                except OSError:
                    self._reply("550 Remove directory operation failed.")
            elif cmd == "RNFR":
                real = self._resolve(arg)
                if os.path.exists(real):
                    self._pending_rename = real
                    self._reply("350 Ready for RNTO.")
                else:
                    self._pending_rename = None
                    self._reply("550 No such file or directory.")
            elif cmd == "RNTO":
                if self._pending_rename is None:
                    self._reply("503 RNFR required first.")
                else:
                    dst = self._resolve(arg)
                    src = self._pending_rename
                    self._pending_rename = None
                    if os.path.exists(dst):
                        self._reply("550 File exists.")
                    else:
                        try:
                            os.rename(src, dst)
                            self._reply("250 Rename successful.")
                        except OSError:
                            self._reply("550 Rename failed.")
            else:
                self._reply(f"502 Command {cmd} not implemented.")

    def _pasv_command(self) -> None:
        if self._pasv is not None:
            try:
                self._pasv.close()
            except Exception:
                pass
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        sock.settimeout(15)
        self._pasv = sock
        port = sock.getsockname()[1]
        p1, p2 = divmod(port, 256)
        self._reply(f"227 Entering Passive Mode (127,0,0,1,{p1},{p2}).")

    def _list_command(self, arg: str, names_only: bool = False) -> None:
        real = self._resolve(arg)
        if not os.path.exists(real):
            self._reply("550 Failed to list directory.")
            return
        names: list[str] = []
        if os.path.isdir(real):
            names = sorted(os.listdir(real))
        else:
            names = [os.path.basename(real)]
        parent = real if os.path.isdir(real) else os.path.dirname(real)
        lines: list[str] = []
        for name in names:
            path = os.path.join(parent, name)
            if names_only:
                lines.append(name)
            else:
                line = self._stat_line(path)
                if line:
                    lines.append(line)
        if self._pasv is None:
            self._reply("425 Use PASV first.")
            return
        self._reply("150 Here comes the directory listing.")
        try:
            conn = self._accept_data()
        except Exception:
            self._reply("425 Failed to establish connection.")
            return
        try:
            for line in lines:
                conn.sendall((line + "\r\n").encode("utf-8"))
        finally:
            conn.close()
        self._reply("226 Directory send OK.")

    def _retr_command(self, arg: str) -> None:
        real = self._resolve(arg)
        if not os.path.isfile(real):
            self._reply("550 Failed to open file.")
            return
        if self._pasv is None:
            self._reply("425 Use PASV first.")
            return
        self._reply("150 Opening BINARY mode data connection.")
        try:
            conn = self._accept_data()
        except Exception:
            self._reply("425 Failed to establish connection.")
            return
        try:
            with open(real, "rb") as fh:
                while True:
                    chunk = fh.read(65536)
                    if not chunk:
                        break
                    conn.sendall(chunk)
        finally:
            conn.close()
        self._reply("226 Transfer complete.")

    def _stor_command(self, arg: str) -> None:
        real = self._resolve(arg)
        parent = os.path.dirname(real)
        if not os.path.isdir(parent):
            self._reply("550 No such directory.")
            return
        if self._pasv is None:
            self._reply("425 Use PASV first.")
            return
        self._reply("150 Ok to send data.")
        try:
            conn = self._accept_data()
        except Exception:
            self._reply("425 Failed to establish connection.")
            return
        try:
            with open(real, "wb") as fh:
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
        except OSError:
            conn.close()
            self._reply("550 Failed to write file.")
            return
        finally:
            try:
                conn.close()
            except Exception:
                pass
        self._reply("226 Transfer complete.")


class LocalFTPServer:
    """Serwer FTP w tle dla testów (katalog główny = ``root``)."""

    def __init__(self, root: str | Path, username: str = "tester", password: str = "secret"):
        self.root = str(root)
        self.username = username
        self.password = password
        self._server = _FTPServer(("127.0.0.1", 0), _FTPHandler)
        self._server.config = self  # type: ignore[attr-defined]
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, name="ftp-test-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        try:
            self._server.shutdown()
        except Exception:
            pass
        try:
            self._server.server_close()
        except Exception:
            pass
