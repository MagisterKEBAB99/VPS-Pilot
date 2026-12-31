"""Kolejka transferów SFTP (wątki robocze, postęp, anulowanie, wznawianie).

Wszystkie transfery korzystają z jednego, współdzielonego kanału SFTP sesji
(``core.sftp``) i zamka ``core.sftp_lock``. Dzięki temu działają także na
serwerach ograniczających liczbę kanałów SFTP na połączenie. Zamek jest
zwalniany po każdym bloku danych, więc listowanie katalogów i operacje na
plikach mogą być przeplatane z transferem.
"""

from __future__ import annotations

import os
import posixpath
import stat
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, replace

import paramiko
from PySide6.QtCore import QObject, Signal

from .formatting import friendly_fs_error
from .sshcore import VpsError

CHUNK_SIZE = 64 * 1024


class TransferCancelled(Exception):
    pass


@dataclass
class TransferTask:
    id: str
    direction: str  # "upload" | "download"
    name: str
    local_path: str
    remote_path: str
    total: int = 0
    transferred: int = 0
    status: str = "pending"  # pending | running | done | error | cancelled
    error: str = ""
    speed: float = 0.0
    created_at: float = 0.0
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def progress(self) -> float:
        if self.status == "done":
            return 1.0
        if self.total <= 0:
            return 0.0
        return max(0.0, min(1.0, self.transferred / self.total))

    @property
    def active(self) -> bool:
        return self.status in ("pending", "running")


class TransferManager(QObject):
    """Zarządza transferami pojedynczych plików przez współdzielony kanał SFTP."""

    taskAdded = Signal(str)
    taskUpdated = Signal(str)
    taskRemoved = Signal(str)
    queueChanged = Signal()

    def __init__(self, core, max_parallel: int = 2):
        super().__init__()
        self._core = core
        self._max_parallel = max(1, int(max_parallel))
        self._lock = threading.RLock()
        self._tasks: "OrderedDict[str, TransferTask]" = OrderedDict()
        self._pending: deque[str] = deque()
        self._running = 0
        self._cancels: dict[str, threading.Event] = {}
        self._stopping = False

    # -- publiczne API (wątek UI) -------------------------------------------
    def add_upload(self, local_path: str, remote_path: str, total: int) -> str:
        task = TransferTask(
            id=uuid.uuid4().hex[:12],
            direction="upload",
            name=os.path.basename(local_path) or posixpath.basename(remote_path),
            local_path=local_path,
            remote_path=remote_path,
            total=max(0, int(total or 0)),
            created_at=time.time(),
        )
        self._add(task)
        return task.id

    def add_download(self, remote_path: str, local_path: str, total: int) -> str:
        task = TransferTask(
            id=uuid.uuid4().hex[:12],
            direction="download",
            name=os.path.basename(local_path) or posixpath.basename(remote_path),
            local_path=local_path,
            remote_path=remote_path,
            total=max(0, int(total or 0)),
            created_at=time.time(),
        )
        self._add(task)
        return task.id

    def get(self, task_id: str) -> TransferTask | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return replace(task) if task is not None else None

    def task_ids(self) -> list[str]:
        with self._lock:
            return list(self._tasks.keys())

    def has_active(self) -> bool:
        with self._lock:
            return any(t.active for t in self._tasks.values())

    def summary(self) -> dict:
        with self._lock:
            statuses = [t.status for t in self._tasks.values()]
            speed = sum(t.speed for t in self._tasks.values() if t.status == "running")
            return {
                "running": statuses.count("running"),
                "pending": statuses.count("pending"),
                "done": statuses.count("done"),
                "error": statuses.count("error"),
                "cancelled": statuses.count("cancelled"),
                "total": len(statuses),
                "speed": speed,
                "active": statuses.count("running") + statuses.count("pending"),
                "finished": statuses.count("done") + statuses.count("error") + statuses.count("cancelled"),
            }

    def cancel(self, task_id: str) -> None:
        changed = False
        notify = False
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            if task.status == "pending":
                task.status = "cancelled"
                task.finished_at = time.time()
                task.speed = 0.0
                changed = True
                notify = True
            elif task.status == "running":
                ev = self._cancels.get(task_id)
                if ev is not None:
                    ev.set()
                notify = True
        if changed:
            self.taskUpdated.emit(task_id)
        if notify:
            self.queueChanged.emit()

    def cancel_all(self) -> None:
        with self._lock:
            ids = [tid for tid, t in self._tasks.items() if t.active]
        for tid in ids:
            self.cancel(tid)

    def retry(self, task_id: str) -> None:
        updated = False
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None and task.status in ("error", "cancelled"):
                task.status = "pending"
                task.transferred = 0
                task.speed = 0.0
                task.error = ""
                task.started_at = 0.0
                task.finished_at = 0.0
                self._pending.append(task_id)
                updated = True
        if updated:
            self.taskUpdated.emit(task_id)
            self.queueChanged.emit()
            self._pump()

    def remove(self, task_id: str) -> None:
        removed = False
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None and task.status in ("done", "error", "cancelled"):
                self._tasks.pop(task_id, None)
                removed = True
        if removed:
            self.taskRemoved.emit(task_id)
            self.queueChanged.emit()

    def clear_finished(self) -> None:
        with self._lock:
            ids = [tid for tid, t in self._tasks.items() if t.status in ("done", "error", "cancelled")]
            for tid in ids:
                self._tasks.pop(tid, None)
        for tid in ids:
            self.taskRemoved.emit(tid)
        if ids:
            self.queueChanged.emit()

    def shutdown(self) -> None:
        """Zatrzymuje kolejkę (przy zamykaniu sesji)."""
        with self._lock:
            self._stopping = True
            pending = [tid for tid, t in self._tasks.items() if t.status == "pending"]
            for tid in pending:
                task = self._tasks[tid]
                task.status = "cancelled"
                task.finished_at = time.time()
                task.speed = 0.0
            running = list(self._cancels.values())
        for ev in running:
            ev.set()
        for tid in pending:
            self.taskUpdated.emit(tid)
        self.queueChanged.emit()

    # -- wewnętrzne ----------------------------------------------------------
    def _add(self, task: TransferTask) -> None:
        with self._lock:
            if self._stopping:
                return
            self._tasks[task.id] = task
            self._pending.append(task.id)
        self.taskAdded.emit(task.id)
        self.queueChanged.emit()
        self._pump()

    def _pump(self) -> None:
        threads: list[threading.Thread] = []
        started: list[str] = []
        with self._lock:
            if self._stopping:
                return
            while self._running < self._max_parallel and self._pending:
                tid = self._pending.popleft()
                task = self._tasks.get(tid)
                if task is None or task.status != "pending":
                    continue
                task.status = "running"
                task.started_at = time.monotonic()
                task.finished_at = 0.0
                task.error = ""
                task.speed = 0.0
                ev = threading.Event()
                self._cancels[tid] = ev
                self._running += 1
                thread = threading.Thread(target=self._run, args=(tid, ev), name=f"vpspilot-transfer-{tid}", daemon=True)
                threads.append(thread)
                started.append(tid)
        for tid in started:
            self.taskUpdated.emit(tid)
        if started:
            self.queueChanged.emit()
        for thread in threads:
            thread.start()

    def _set_running(self, task_id: str, transferred: int, total: int, speed: float) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None or task.status != "running":
                return
            task.transferred = max(0, int(transferred))
            if total and total > 0:
                task.total = int(total)
            task.speed = max(0.0, float(speed))
        self.taskUpdated.emit(task_id)

    def _finish(self, task_id: str, status: str, error: str = "", transferred: int | None = None, total: int | None = None) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            task.status = status
            task.error = error
            task.finished_at = time.time()
            task.speed = 0.0
            if status == "done":
                if total is not None:
                    task.total = max(0, int(total))
                if transferred is not None:
                    task.transferred = max(0, int(transferred))
                if task.total == 0 and task.transferred > 0:
                    task.total = task.transferred
                task.transferred = max(task.transferred, task.total)
            elif transferred is not None:
                task.transferred = max(0, int(transferred))
        self.taskUpdated.emit(task_id)
        self.queueChanged.emit()

    def _run(self, task_id: str, cancel_event: threading.Event) -> None:
        task = self.get(task_id)
        if task is None:
            self._decrement_running()
            return
        core = self._core
        sftp: paramiko.SFTPClient | None = getattr(core, "sftp", None)
        sftp_lock = getattr(core, "sftp_lock", None)
        local_file = None
        remote_file = None
        temp_remote: str | None = None
        temp_local: str | None = None

        def cleanup_files() -> None:
            nonlocal local_file, remote_file, temp_remote, temp_local
            if local_file is not None:
                try:
                    local_file.close()
                except Exception:
                    pass
                local_file = None
            if remote_file is not None:
                if sftp_lock is not None:
                    try:
                        with sftp_lock:
                            remote_file.close()
                    except Exception:
                        pass
                remote_file = None
            if temp_remote is not None and sftp is not None and sftp_lock is not None:
                try:
                    with sftp_lock:
                        sftp.remove(temp_remote)
                except Exception:
                    pass
                temp_remote = None
            if temp_local is not None:
                try:
                    if os.path.exists(temp_local):
                        os.unlink(temp_local)
                except OSError:
                    pass
                temp_local = None

        try:
            if cancel_event.is_set():
                raise TransferCancelled()
            if sftp is None or sftp_lock is None or not core.is_alive():
                raise VpsError("Połączenie z serwerem zostało utracone.")

            started = time.monotonic()
            last_emit = started
            transferred = 0
            total_hint = int(task.total or 0)

            def report_progress() -> None:
                nonlocal last_emit
                now = time.monotonic()
                if now - last_emit >= 0.08:
                    speed = transferred / max(now - started, 0.001)
                    self._set_running(task_id, transferred, total_hint, speed)
                    last_emit = now

            if task.direction == "upload":
                parent = posixpath.dirname(task.remote_path.rstrip("/")) or "/"
                with sftp_lock:
                    self._ensure_remote_dir(sftp, parent)
                base = posixpath.basename(task.remote_path)
                temp_remote = posixpath.join(parent, f".{base}.vpspilot-{task_id}.part")
                if cancel_event.is_set():
                    raise TransferCancelled()
                with sftp_lock:
                    remote_file = sftp.open(temp_remote, "wb")
                local_file = open(task.local_path, "rb")
                while True:
                    if cancel_event.is_set():
                        raise TransferCancelled()
                    chunk = local_file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    with sftp_lock:
                        remote_file.write(chunk)
                    transferred += len(chunk)
                    report_progress()
                local_file.close()
                local_file = None
                with sftp_lock:
                    remote_file.close()
                    remote_file = None
                if cancel_event.is_set():
                    raise TransferCancelled()
                with sftp_lock:
                    self._replace_remote(sftp, temp_remote, task.remote_path)
                temp_remote = None
                try:
                    actual = os.path.getsize(task.local_path)
                except OSError:
                    actual = max(total_hint, transferred)
                self._finish(task_id, "done", transferred=actual, total=actual)
            else:
                local_parent = os.path.dirname(task.local_path)
                if local_parent:
                    os.makedirs(local_parent, exist_ok=True)
                temp_local = task.local_path + f".vpspilot-{task_id}.part"
                if cancel_event.is_set():
                    raise TransferCancelled()
                with sftp_lock:
                    remote_file = sftp.open(task.remote_path, "rb")
                local_file = open(temp_local, "wb")
                while True:
                    if cancel_event.is_set():
                        raise TransferCancelled()
                    with sftp_lock:
                        chunk = remote_file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    local_file.write(chunk)
                    transferred += len(chunk)
                    report_progress()
                local_file.flush()
                local_file.close()
                local_file = None
                with sftp_lock:
                    remote_file.close()
                    remote_file = None
                if cancel_event.is_set():
                    raise TransferCancelled()
                os.replace(temp_local, task.local_path)
                temp_local = None
                actual = os.path.getsize(task.local_path)
                self._finish(task_id, "done", transferred=actual, total=actual)
        except TransferCancelled:
            cleanup_files()
            self._finish(task_id, "cancelled")
        except Exception as exc:  # noqa: BLE001
            cleanup_files()
            if isinstance(exc, VpsError):
                message = str(exc)
            else:
                target = task.remote_path if task.direction == "upload" else task.local_path
                message = friendly_fs_error(exc, target)
            self._finish(task_id, "error", message)
        finally:
            cleanup_files()
            self._decrement_running(task_id)
            self.queueChanged.emit()
            self._pump()

    def _decrement_running(self, task_id: str | None = None) -> None:
        with self._lock:
            self._running = max(0, self._running - 1)
            if task_id is not None:
                self._cancels.pop(task_id, None)

    @staticmethod
    def _replace_remote(sftp: paramiko.SFTPClient, tmp: str, final: str) -> None:
        try:
            sftp.posix_rename(tmp, final)
            return
        except (IOError, OSError):
            pass
        try:
            sftp.remove(final)
        except (IOError, OSError):
            pass
        sftp.rename(tmp, final)

    def _ensure_remote_dir(self, sftp: paramiko.SFTPClient, path: str) -> None:
        norm = "/" + path.lstrip("/") if path.startswith("/") else path
        norm = posixpath.normpath(norm)
        if not norm or norm == "/":
            return
        try:
            attr = sftp.stat(norm)
            if stat.S_ISDIR(int(attr.st_mode or 0)):
                return
            raise VpsError(f"„{norm}” istnieje na serwerze, ale nie jest katalogiem.")
        except IOError:
            pass
        parent = posixpath.dirname(norm)
        if parent and parent != norm:
            self._ensure_remote_dir(sftp, parent)
        try:
            sftp.mkdir(norm)
        except IOError:
            try:
                sftp.stat(norm)
            except IOError as exc:
                raise exc
