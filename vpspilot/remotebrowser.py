"""Asynchroniczne listowanie katalogów zdalnych i odczyt wolnego miejsca.

Wszystkie blokujące operacje SSH/SFTP są wykonywane poza wątkiem interfejsu.
Listowanie korzysta z tego samego, jedynego kanału SFTP co reszta aplikacji
(serializowanego ``core.sftp_lock``) — dzięki temu działa również na serwerach
ograniczających liczbę kanałów SFTP na połączenie.
"""

from __future__ import annotations

import queue
import threading
from typing import Any

from PySide6.QtCore import QObject, Signal


class RemoteBrowser(QObject):
    """Kolejka żądań listowania (wątek tła) + osobne wątki dla ``df``."""

    listed = Signal(int, object)       # token, (kanoniczna_ścieżka, lista FileEntry)
    listFailed = Signal(int, object)   # token, wyjątek
    freeSpace = Signal(int, object)    # token, wolne_bajty lub None

    def __init__(self, core: Any):
        super().__init__()
        self._core = core
        self._stop = threading.Event()
        self._queue: "queue.Queue[tuple[str, int, str] | None]" = queue.Queue()
        self._latest_token = -1
        self._worker = threading.Thread(target=self._loop, name="vpspilot-browse", daemon=True)
        self._worker.start()

    # -- API wywoływane z wątku UI ------------------------------------------
    def request_listing(self, token: int, path: str) -> None:
        if self._stop.is_set():
            return
        self._latest_token = int(token)
        self._queue.put(("list", int(token), path))

    def request_free_space(self, token: int, path: str) -> None:
        if self._stop.is_set():
            return
        thread = threading.Thread(
            target=self._free_space_worker,
            args=(int(token), path),
            name="vpspilot-df",
            daemon=True,
        )
        thread.start()

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass

    # -- wątek listowania ----------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            item = self._queue.get()
            if item is None:
                break
            _kind, token, path = item
            if self._stop.is_set():
                break
            # Pomiń nieaktualne żądania, które zdążyły się ustawić w kolejce,
            # zanim worker zdążył je rozpocząć (szybkie klikanie po katalogach).
            if token != self._latest_token:
                continue
            try:
                norm, entries = self._core.list_dir(path)
            except Exception as exc:  # noqa: BLE001
                if not self._stop.is_set() and token == self._latest_token:
                    try:
                        self.listFailed.emit(token, exc)
                    except RuntimeError:
                        pass
                continue
            if not self._stop.is_set() and token == self._latest_token:
                try:
                    self.listed.emit(token, (norm, entries))
                except RuntimeError:
                    pass

    # -- wątki wolnego miejsca (df) -----------------------------------------
    def _free_space_worker(self, token: int, path: str) -> None:
        if self._stop.is_set() or token != self._latest_token:
            return
        if getattr(self._core, "extra_channels_blocked", False):
            return
        free = None
        try:
            free = self._core.remote_free_space(path)
        except Exception:
            free = None
        if not self._stop.is_set() and token == self._latest_token:
            try:
                self.freeSpace.emit(token, free)
            except RuntimeError:
                pass
