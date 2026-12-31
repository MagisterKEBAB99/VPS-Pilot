"""Nieblokujące usuwanie plików i katalogów (lokalnie i zdalnie).

Usuwanie odbywa się w wątku tła. Dla katalogów zdalnych każda pojedyncza
operacja SFTP jest wykonywana pod współdzielonym zamkiem ``core.sftp_lock``,
dzięki czemu usuwanie może być przeplatane z listowaniem i transferami.
"""

from __future__ import annotations

import errno
import os
import posixpath
import stat
import threading
import time

from PySide6.QtCore import QObject, Signal

from .formatting import friendly_fs_error
from .models import FileEntry
from .sshcore import VpsError


class DeleteJob(QObject):
    """Usuwa listę elementów w tle, raportując postęp i honorując anulowanie."""

    progress = Signal(int, str)   # liczba usuniętych elementów, bieżąca ścieżka
    finished = Signal(object)     # słownik z wynikiem

    def __init__(self, side: str, entries: list[FileEntry], core=None):
        super().__init__()
        self.side = side
        self._entries = list(entries)
        self._core = core
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._removed = 0
        self._last_emit = 0.0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="vpspilot-delete", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    # -- wątek roboczy -------------------------------------------------------
    def _emit_progress(self, path: str) -> None:
        self._removed += 1
        now = time.monotonic()
        if now - self._last_emit >= 0.08:
            self._last_emit = now
            try:
                self.progress.emit(self._removed, path)
            except RuntimeError:
                pass

    def _run(self) -> None:
        errors: list[str] = []
        started = time.monotonic()
        try:
            for entry in self._entries:
                if self._cancel.is_set():
                    break
                if self.side == "local":
                    self._delete_local(entry.path, errors)
                else:
                    self._delete_remote(entry.path, errors)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc) if isinstance(exc, VpsError) else f"Błąd usuwania: {exc}")
        result = {
            "side": self.side,
            "cancelled": self._cancel.is_set(),
            "removed": self._removed,
            "errors": errors,
            "elapsed": time.monotonic() - started,
            "top_count": len(self._entries),
        }
        try:
            self.finished.emit(result)
        except RuntimeError:
            pass

    # -- lokalnie ------------------------------------------------------------
    def _delete_local(self, path: str, errors: list[str]) -> bool:
        if self._cancel.is_set():
            return False
        try:
            lst = os.lstat(path)
        except FileNotFoundError:
            return True
        except OSError as exc:
            errors.append(f"{os.path.basename(path) or path}: {friendly_fs_error(exc, path)}")
            return False
        if stat.S_ISDIR(lst.st_mode) and not stat.S_ISLNK(lst.st_mode):
            try:
                with os.scandir(path) as it:
                    children = [de.path for de in it]
            except OSError as exc:
                errors.append(f"{os.path.basename(path) or path}: {friendly_fs_error(exc, path)}")
                return False
            all_ok = True
            for child in children:
                if self._cancel.is_set():
                    return False
                if not self._delete_local(child, errors):
                    all_ok = False
            if not all_ok or self._cancel.is_set():
                return False
            try:
                os.rmdir(path)
            except OSError as exc:
                errors.append(f"{os.path.basename(path) or path}: {friendly_fs_error(exc, path)}")
                return False
            self._emit_progress(path)
            return True
        try:
            os.unlink(path)
        except FileNotFoundError:
            return True
        except OSError as exc:
            errors.append(f"{os.path.basename(path) or path}: {friendly_fs_error(exc, path)}")
            return False
        self._emit_progress(path)
        return True

    # -- zdalnie -------------------------------------------------------------
    def _delete_remote(self, path: str, errors: list[str], mode: int | None = None) -> bool:
        if self._cancel.is_set():
            return False
        core = self._core
        sftp = getattr(core, "sftp", None)
        lock = getattr(core, "sftp_lock", None)
        if sftp is None or lock is None:
            raise VpsError("Brak połączenia z serwerem.")
        name = posixpath.basename(path) or path
        if mode is None:
            try:
                with lock:
                    attr = sftp.lstat(path)
                mode = int(attr.st_mode or 0)
            except FileNotFoundError:
                return True
            except IOError as exc:
                if getattr(exc, "errno", None) == errno.ENOENT:
                    return True
                errors.append(f"{name}: {friendly_fs_error(exc, path)}")
                return False
        if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
            try:
                with lock:
                    attrs = sftp.listdir_attr(path)
            except FileNotFoundError:
                return True
            except IOError as exc:
                if getattr(exc, "errno", None) == errno.ENOENT:
                    return True
                errors.append(f"{name}: {friendly_fs_error(exc, path)}")
                return False
            all_ok = True
            for child_attr in attrs:
                if self._cancel.is_set():
                    return False
                child_name = child_attr.filename
                if child_name in (".", ".."):
                    continue
                child = posixpath.join(path, child_name)
                if not self._delete_remote(child, errors, int(child_attr.st_mode or 0)):
                    if self._cancel.is_set():
                        return False
                    all_ok = False
            if not all_ok or self._cancel.is_set():
                return False
            try:
                with lock:
                    sftp.rmdir(path)
            except FileNotFoundError:
                return True
            except IOError as exc:
                if getattr(exc, "errno", None) == errno.ENOENT:
                    return True
                errors.append(f"{name}: {friendly_fs_error(exc, path)}")
                return False
            self._emit_progress(path)
            return True
        try:
            with lock:
                sftp.remove(path)
        except FileNotFoundError:
            return True
        except IOError as exc:
            if getattr(exc, "errno", None) == errno.ENOENT:
                return True
            errors.append(f"{name}: {friendly_fs_error(exc, path)}")
            return False
        self._emit_progress(path)
        return True
