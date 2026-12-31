from __future__ import annotations

import time
import uuid

from PySide6.QtWidgets import QApplication


def pump(seconds: float = 0.05) -> None:
    """Przetwarza zdarzenia Qt i oddaje GIL wątkom tła (inaczej niż sam QTest.qWait)."""
    app = QApplication.instance()
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        if app is not None:
            app.processEvents()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.01, remaining))
    if app is not None:
        app.processEvents()


def wait_until(predicate, timeout: float = 8.0, step: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return bool(predicate())
        pump(step)


def wait_remote(page, timeout: float = 8.0) -> None:
    """Czeka na zakończenie asynchronicznego wczytywania katalogu zdalnego."""
    ok = wait_until(lambda: not page.remote_pane.is_loading(), timeout)
    assert ok, "Wczytywanie katalogu zdalnego nie zakończyło się na czas"
    pump(0.04)


def remote_goto(page, path: str, timeout: float = 8.0) -> None:
    """Zleca przejście do katalogu zdalnego i czeka na wynik."""
    page.navigate_remote(path)
    wait_remote(page, timeout)


def wait_delete(page, timeout: float = 15.0) -> None:
    """Czeka na zakończenie asynchronicznego usuwania (i odświeżenie paneli)."""
    ok = wait_until(lambda: page._delete_job is None, timeout)
    assert ok, "Usuwanie nie zakończyło się na czas"
    pump(0.25)
    if page.remote_path is not None and page.connected:
        wait_remote(page, timeout)


def wait_queue(page, timeout: float = 12.0) -> None:
    """Czeka na opróżnienie kolejki transferów i odświeżenie paneli."""
    tr = page.transfers
    assert tr is not None
    ok = wait_until(lambda: not tr.has_active(), timeout)
    assert ok, "Kolejka transferów nie zakończyła się na czas"
    pump(0.7)  # timer odświeżający panele (450 ms)
    wait_remote(page, timeout)


def unique_name(prefix: str = "plik") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}.txt"
