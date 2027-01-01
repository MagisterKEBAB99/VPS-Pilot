"""Kopiowanie i przenoszenie plików oraz katalogów w tle (lokalnie i zdalnie)."""

from __future__ import annotations

import os
import posixpath
import shutil
import stat
import threading
import time
from contextlib import nullcontext

from PySide6.QtCore import QObject, Signal

from .formatting import friendly_fs_error
from .sshcore import VpsError, ensure_remote_dir, norm_remote_abs, remote_remove_tree

CHUNK_SIZE = 64 * 1024


class _Cancelled(Exception):
    pass


class FileOperationJob(QObject):
    """Wykonuje kopiowanie lub przenoszenie w wątku tła.

    ``items`` to lista słowników: ``path`` (ścieżka źródłowa), ``name`` (nazwa
    w katalogu docelowym), ``is_dir``, ``size``. Obsługuje wszystkie kombinacje
    lokalny/zdalny (local↔local, remote↔remote, local↔remote, remote↔local).
    """

    progress = Signal(int, int, str)   # pliki, bajty, bieżąca ścieżka
    finished = Signal(object)          # słownik z wynikiem

    def __init__(
        self,
        mode: str,
        src_side: str,
        dest_side: str,
        dest_dir: str,
        items: list[dict],
        core=None,
        overwrite: bool = False,
    ):
        super().__init__()
        self.mode = "move" if mode == "move" else "copy"
        self.src_side = src_side
        self.dest_side = dest_side
        self.dest_dir = dest_dir
        self.items = [dict(it) for it in items]
        self._core = core
        self._overwrite = bool(overwrite)
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._files = 0
        self._bytes = 0
        self._items_done = 0
        self._errors: list[str] = []
        self._last_emit = 0.0
        self._job_tag = f"{os.getpid()}-{int(time.time() * 1000) & 0xFFFFFF}"

    # -- sterowanie ----------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="vpspilot-fileop", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    # -- pomocnicze ----------------------------------------------------------
    def _emit_progress(self, path: str, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit < 0.06:
            return
        self._last_emit = now
        try:
            self.progress.emit(self._files, self._bytes, path)
        except RuntimeError:
            pass

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled()

    def _lock(self):
        lock = getattr(self._core, "sftp_lock", None) if self._core is not None else None
        return lock if lock is not None else nullcontext()

    def _sftp(self):
        sftp = getattr(self._core, "sftp", None) if self._core is not None else None
        if sftp is None or self._core is None or not self._core.is_alive():
            raise VpsError("Połączenie z serwerem zostało utracone.")
        return sftp

    @staticmethod
    def _local_abs(path: str) -> str:
        return os.path.abspath(os.path.expanduser(path))

    @staticmethod
    def _remote_abs(path: str) -> str:
        return norm_remote_abs(path)

    def _norm(self, side: str, path: str) -> str:
        return self._local_abs(path) if side == "local" else self._remote_abs(path)

    def _join(self, side: str, directory: str, name: str) -> str:
        if side == "local":
            return os.path.join(directory, name)
        return posixpath.join(directory, name)

    # -- usuwanie miejsca docelowego (nadpisywanie) -------------------------
    def _remove_local(self, path: str) -> None:
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
            shutil.rmtree(path)
        else:
            os.unlink(path)

    def _remove_remote(self, path: str) -> None:
        sftp = self._sftp()
        with self._lock():
            remote_remove_tree(sftp, path)

    def _prepare_dest(self, dest_path: str) -> None:
        if not self._overwrite:
            return
        if self.dest_side == "local":
            self._remove_local(dest_path)
        else:
            self._remove_remote(dest_path)

    # -- główna pętla --------------------------------------------------------
    def _run(self) -> None:
        started = time.monotonic()
        try:
            for item in self.items:
                if self._cancel.is_set():
                    break
                src = str(item.get("path") or "")
                name = str(item.get("name") or os.path.basename(src.rstrip("/")) or src)
                if not src:
                    continue
                dest = self._join(self.dest_side, self.dest_dir, name)
                try:
                    self._process_item(item, src, dest)
                except _Cancelled:
                    break
                except VpsError as exc:
                    self._errors.append(f"{name}: {exc}")
                except Exception as exc:  # noqa: BLE001
                    self._errors.append(f"{name}: {friendly_fs_error(exc, src)}")
                else:
                    self._items_done += 1
                self._emit_progress(dest, force=True)
        except Exception as exc:  # noqa: BLE001
            self._errors.append(str(exc) if isinstance(exc, VpsError) else f"Błąd operacji: {exc}")
        result = {
            "mode": self.mode,
            "src_side": self.src_side,
            "dest_side": self.dest_side,
            "dest_dir": self.dest_dir,
            "files": self._files,
            "bytes": self._bytes,
            "items_done": self._items_done,
            "errors": list(self._errors),
            "cancelled": self._cancel.is_set(),
            "elapsed": time.monotonic() - started,
            "top_count": len(self.items),
        }
        try:
            self.finished.emit(result)
        except RuntimeError:
            pass

    def _process_item(self, item: dict, src: str, dest: str) -> None:
        self._check_cancel()
        self._prepare_dest(dest)
        if self.src_side == "local" and self.dest_side == "local":
            self._op_local_local(src, dest)
        elif self.src_side == "local" and self.dest_side == "remote":
            self._op_local_remote(src, dest)
        elif self.src_side == "remote" and self.dest_side == "local":
            self._op_remote_local(src, dest)
        elif self.src_side == "remote" and self.dest_side == "remote":
            self._op_remote_remote(src, dest)
        else:
            raise VpsError("Nieobsługiwany kierunek operacji.")

    # -- local ↔ local -------------------------------------------------------
    def _op_local_local(self, src: str, dest: str) -> None:
        if self.mode == "move":
            if os.path.normcase(src) == os.path.normcase(dest):
                return
            self._check_cancel()
            shutil.move(src, dest)
            try:
                size = self._local_size(dest)
            except OSError:
                size = 0
            self._bytes += size
            self._files += 1 if os.path.isfile(dest) or os.path.islink(dest) else 0
            self._emit_progress(dest, force=True)
            return
        self._copy_local_recursive(src, dest)

    def _local_size(self, path: str) -> int:
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                total = 0
                for root, _dirs, files in os.walk(path):
                    for name in files:
                        try:
                            total += os.path.getsize(os.path.join(root, name))
                        except OSError:
                            pass
                return total
            return os.path.getsize(path)
        except OSError:
            return 0

    def _copy_local_recursive(self, src: str, dest: str) -> None:
        self._check_cancel()
        if os.path.islink(src):
            target = os.readlink(src)
            if os.path.lexists(dest):
                self._remove_local(dest)
            try:
                os.symlink(target, dest)
            except OSError:
                # Windows bez uprawnień do tworzenia dowiązań — kopiujemy zawartość, jeśli to plik
                if os.path.isfile(src):
                    shutil.copy2(src, dest)
                    self._files += 1
                    self._bytes += os.path.getsize(dest)
            self._emit_progress(dest)
            return
        if os.path.isdir(src):
            os.makedirs(dest, exist_ok=True)
            with os.scandir(src) as it:
                children = sorted(it, key=lambda e: e.name)
            for child in children:
                self._check_cancel()
                self._copy_local_recursive(child.path, os.path.join(dest, child.name))
            self._emit_progress(dest, force=True)
            return
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        temp = dest + f".vpspilot-part-{self._job_tag}"
        try:
            with open(src, "rb") as reader, open(temp, "wb") as writer:
                while True:
                    self._check_cancel()
                    chunk = reader.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    writer.write(chunk)
                    self._bytes += len(chunk)
                    self._emit_progress(src)
            try:
                shutil.copystat(src, temp)
            except OSError:
                pass
            os.replace(temp, dest)
        finally:
            if os.path.exists(temp):
                try:
                    os.unlink(temp)
                except OSError:
                    pass
        self._files += 1
        self._emit_progress(src, force=True)

    # -- local → remote ------------------------------------------------------
    def _op_local_remote(self, src: str, dest: str) -> None:
        dest = self._remote_abs(dest)
        self._check_cancel()
        if os.path.isdir(src) and not os.path.islink(src):
            sftp = self._sftp()
            with self._lock():
                ensure_remote_dir(sftp, dest, set())
            with os.scandir(src) as it:
                children = sorted(it, key=lambda e: e.name)
            for child in children:
                self._check_cancel()
                self._op_local_remote(child.path, posixpath.join(dest, child.name))
            if self.mode == "move":
                self._check_cancel()
                shutil.rmtree(src)
            self._emit_progress(dest, force=True)
            return
        if os.path.islink(src) and os.path.isdir(src):
            raise VpsError("Dowiązania do katalogów nie są kopiowane.")
        self._copy_local_file_to_remote(src, dest)
        if self.mode == "move":
            try:
                os.unlink(src)
            except OSError:
                pass

    def _copy_local_file_to_remote(self, src: str, dest: str) -> None:
        sftp = self._sftp()
        temp = posixpath.join(posixpath.dirname(dest), f".vpspilot-part-{self._job_tag}-{posixpath.basename(dest)}")
        remote_file = None
        try:
            with self._lock():
                remote_file = sftp.open(temp, "wb")
            with open(src, "rb") as local_file:
                while True:
                    self._check_cancel()
                    chunk = local_file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    with self._lock():
                        remote_file.write(chunk)
                    self._bytes += len(chunk)
                    self._emit_progress(src)
            with self._lock():
                remote_file.close()
                remote_file = None
                self._replace_remote(sftp, temp, dest)
        except BaseException:
            if remote_file is not None:
                try:
                    with self._lock():
                        remote_file.close()
                except Exception:
                    pass
            try:
                with self._lock():
                    sftp.remove(temp)
            except Exception:
                pass
            raise
        self._files += 1
        self._emit_progress(src, force=True)

    # -- remote → local ------------------------------------------------------
    def _op_remote_local(self, src: str, dest: str) -> None:
        src = self._remote_abs(src)
        sftp = self._sftp()
        with self._lock():
            attr = sftp.lstat(src)
        mode = int(attr.st_mode or 0)
        if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
            os.makedirs(dest, exist_ok=True)
            with self._lock():
                listing = sftp.listdir_attr(src)
            for child_attr in listing:
                self._check_cancel()
                name = child_attr.filename
                if name in (".", ".."):
                    continue
                self._op_remote_local(posixpath.join(src, name), os.path.join(dest, name))
            if self.mode == "move":
                self._check_cancel()
                with self._lock():
                    sftp.rmdir(src)
            self._emit_progress(dest, force=True)
            return
        self._copy_remote_file_to_local(src, dest)
        if self.mode == "move":
            self._check_cancel()
            with self._lock():
                sftp.remove(src)

    def _copy_remote_file_to_local(self, src: str, dest: str) -> None:
        sftp = self._sftp()
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        temp = dest + f".vpspilot-part-{self._job_tag}"
        remote_file = None
        try:
            with self._lock():
                remote_file = sftp.open(src, "rb")
            with open(temp, "wb") as local_file:
                while True:
                    self._check_cancel()
                    with self._lock():
                        chunk = remote_file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    local_file.write(chunk)
                    self._bytes += len(chunk)
                    self._emit_progress(src)
            os.replace(temp, dest)
        finally:
            if remote_file is not None:
                try:
                    with self._lock():
                        remote_file.close()
                except Exception:
                    pass
            if os.path.exists(temp):
                try:
                    os.unlink(temp)
                except OSError:
                    pass
        self._files += 1
        self._emit_progress(src, force=True)

    # -- remote → remote -----------------------------------------------------
    def _op_remote_remote(self, src: str, dest: str) -> None:
        src = self._remote_abs(src)
        dest = self._remote_abs(dest)
        if src == dest and self.mode == "move":
            return
        sftp = self._sftp()
        with self._lock():
            attr = sftp.lstat(src)
        mode = int(attr.st_mode or 0)
        if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
            with self._lock():
                ensure_remote_dir(sftp, dest, set())
                listing = sftp.listdir_attr(src)
            for child_attr in listing:
                self._check_cancel()
                name = child_attr.filename
                if name in (".", ".."):
                    continue
                self._op_remote_remote(posixpath.join(src, name), posixpath.join(dest, name))
            if self.mode == "move":
                self._check_cancel()
                with self._lock():
                    sftp.rmdir(src)
            self._emit_progress(dest, force=True)
            return
        self._copy_remote_file_to_remote(src, dest)
        if self.mode == "move":
            self._check_cancel()
            with self._lock():
                sftp.remove(src)

    def _copy_remote_file_to_remote(self, src: str, dest: str) -> None:
        sftp = self._sftp()
        ddir = posixpath.dirname(dest)
        if ddir:
            with self._lock():
                ensure_remote_dir(sftp, ddir, set())
        temp = posixpath.join(ddir, f".vpspilot-part-{self._job_tag}-{posixpath.basename(dest)}")
        reader = None
        writer = None
        try:
            with self._lock():
                reader = sftp.open(src, "rb")
                writer = sftp.open(temp, "wb")
            while True:
                self._check_cancel()
                with self._lock():
                    chunk = reader.read(CHUNK_SIZE)
                if not chunk:
                    break
                with self._lock():
                    writer.write(chunk)
                self._bytes += len(chunk)
                self._emit_progress(src)
            with self._lock():
                writer.close()
                writer = None
                reader.close()
                reader = None
                self._replace_remote(sftp, temp, dest)
        except BaseException:
            for handle in (writer, reader):
                if handle is not None:
                    try:
                        with self._lock():
                            handle.close()
                    except Exception:
                        pass
            try:
                with self._lock():
                    sftp.remove(temp)
            except Exception:
                pass
            raise
        self._files += 1
        self._emit_progress(src, force=True)

    @staticmethod
    def _replace_remote(sftp, temp: str, dest: str) -> None:
        try:
            sftp.posix_rename(temp, dest)
            return
        except (IOError, OSError, AttributeError):
            pass
        try:
            sftp.remove(dest)
        except (IOError, OSError):
            pass
        sftp.rename(temp, dest)
