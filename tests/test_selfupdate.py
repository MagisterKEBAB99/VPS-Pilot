"""Testy automatycznej aktualizacji: pobieranie, instalacja, okno aktualizacji."""

from __future__ import annotations

import hashlib
import io
import os
import tarfile
import tempfile
import urllib.error

from PySide6.QtCore import QObject, Signal

from tests.util import wait_until
from vpspilot import selfupdate as selfupdate_module
from vpspilot.selfupdate import (
    WINDOWS_INSTALLER_FLAGS,
    DownloadWorker,
    can_auto_install,
    clean_environment,
    expected_sha256_from_notes,
    install_downloaded_update,
    safe_download_filename,
)
from vpspilot.updates import ReleaseInfo, pick_asset


def _info(name="VPS-Pilot-1.0.8-setup.exe", kind="windows", notes="", size=0) -> ReleaseInfo:
    return ReleaseInfo(
        version="1.0.8", tag="v1.0.8",
        html_url="https://github.com/MagisterKEBAB99/VPS-Pilot/releases/tag/v1.0.8",
        notes=notes, published_at="", asset_name=name,
        asset_url="https://example.test/" + name, asset_kind=kind, asset_size=size,
    )


def test_pick_asset_prefers_windows_installer():
    assets = [
        {"name": "VPS-Pilot.exe", "browser_download_url": "https://example.test/VPS-Pilot.exe"},
        {"name": "VPS-Pilot-1.0.8-windows-x64.zip", "browser_download_url": "https://example.test/win.zip"},
        {"name": "VPS-Pilot-1.0.8-setup.exe", "browser_download_url": "https://example.test/setup.exe"},
        {"name": "VPS-Pilot-1.0.8-linux-x86_64.tar.gz", "browser_download_url": "https://example.test/linux.tar.gz"},
    ]
    assert pick_asset(assets, "win32") == ("VPS-Pilot-1.0.8-setup.exe", "https://example.test/setup.exe", "windows")
    assert pick_asset(assets, "linux")[0] == "VPS-Pilot-1.0.8-linux-x86_64.tar.gz"


def test_can_auto_install_detection():
    setup = _info()
    portable = _info("VPS-Pilot.exe")
    linux_bin = _info("VPS-Pilot-1.0.8-linux-x86_64.tar.gz", "linux")
    linux_src = _info("VPS-Pilot-1.0.8-linux.tar.gz", "linux")
    assert can_auto_install(setup, platform="win32") is True
    assert can_auto_install(portable, platform="win32") is False
    assert can_auto_install(setup, platform="linux", frozen=True) is False
    assert can_auto_install(linux_bin, platform="linux", frozen=True) is True
    assert can_auto_install(linux_bin, platform="linux", frozen=False) is False
    assert can_auto_install(linux_src, platform="linux", frozen=True) is False
    assert can_auto_install(setup, platform="darwin", frozen=True) is False


def test_expected_sha256_from_notes_and_safe_filename():
    digest = "a" * 64
    info = _info(
        notes=f"Zmiany\nSumy SHA-256:\n- `VPS-Pilot-1.0.8-setup.exe`: `{digest.upper()}`\n- `VPS-Pilot.exe`: `{'b'*64}`",
    )
    assert expected_sha256_from_notes(info) == digest
    assert expected_sha256_from_notes(info, "VPS-Pilot.exe") == "b" * 64
    assert expected_sha256_from_notes(_info(notes="bez sum"), "VPS-Pilot-1.0.8-setup.exe") == ""
    assert safe_download_filename(r"..\..\zły/plik?.exe") == "plik_.exe"
    assert safe_download_filename("") == "VPS-Pilot-update.bin"


class _FakeResponse:
    def __init__(self, data: bytes, chunk: int = 128):
        self._data = data
        self._pos = 0
        self._chunk = chunk
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        n = self._chunk if size is None or size < 0 else min(size, self._chunk)
        out = self._data[self._pos:self._pos + n]
        self._pos += len(out)
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _run_worker(worker: DownloadWorker):
    events = {"progress": [], "finished": [], "failed": [], "cancelled": []}
    worker.progress.connect(lambda done, total: events["progress"].append((done, total)))
    worker.finished.connect(lambda path: events["finished"].append(path))
    worker.failed.connect(lambda msg: events["failed"].append(msg))
    worker.cancelled.connect(lambda: events["cancelled"].append(True))
    worker.start()
    assert wait_until(lambda: events["finished"] or events["failed"] or events["cancelled"], 6.0)
    return events


def test_download_worker_success_and_checksum(qapp, tmp_path, monkeypatch):
    data = b"instalator-vps-pilot-" * 500
    monkeypatch.setattr(selfupdate_module.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(data))
    worker = DownloadWorker(
        "https://example.test/VPS-Pilot-1.0.8-setup.exe", "VPS-Pilot-1.0.8-setup.exe",
        dest_dir=tmp_path, expected_sha256=hashlib.sha256(data).hexdigest(), expected_size=len(data),
    )
    events = _run_worker(worker)
    assert events["failed"] == [] and events["cancelled"] == []
    assert events["finished"] == [str(tmp_path / "VPS-Pilot-1.0.8-setup.exe")]
    assert (tmp_path / "VPS-Pilot-1.0.8-setup.exe").read_bytes() == data
    assert not list(tmp_path.glob("*.part"))
    assert events["progress"][0][0] == 0 and events["progress"][-1][0] == len(data)

    # zła suma kontrolna -> plik nie powstaje
    monkeypatch.setattr(selfupdate_module.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(data))
    bad = DownloadWorker("https://example.test/x.exe", "x.exe", dest_dir=tmp_path, expected_sha256="0" * 64)
    events = _run_worker(bad)
    assert events["failed"] and "SHA-256" in events["failed"][0]
    assert not (tmp_path / "x.exe").exists() and not list(tmp_path.glob("*.part"))

    # niepełny plik (rozmiar się nie zgadza)
    monkeypatch.setattr(selfupdate_module.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(data))
    short = DownloadWorker("https://example.test/y.exe", "y.exe", dest_dir=tmp_path, expected_size=len(data) + 10)
    events = _run_worker(short)
    assert events["failed"] and "niepełny" in events["failed"][0].lower()
    assert not (tmp_path / "y.exe").exists()

    # błędy sieci / HTTP
    def raising(exc):
        def fake(req, timeout=None):
            raise exc
        monkeypatch.setattr(selfupdate_module.urllib.request, "urlopen", fake)

    raising(urllib.error.HTTPError("https://example.test/z.exe", 404, "Not Found", {}, io.BytesIO(b"")))
    events = _run_worker(DownloadWorker("https://example.test/z.exe", "z.exe", dest_dir=tmp_path))
    assert events["failed"] and "HTTP 404" in events["failed"][0]

    raising(urllib.error.URLError("brak sieci"))
    events = _run_worker(DownloadWorker("https://example.test/z.exe", "z.exe", dest_dir=tmp_path))
    assert events["failed"] and "Nie udało się pobrać" in events["failed"][0]

    raising(TimeoutError("timed out"))
    events = _run_worker(DownloadWorker("https://example.test/z.exe", "z.exe", dest_dir=tmp_path))
    assert events["failed"] and "czas" in events["failed"][0].lower()


def test_download_worker_cancel(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(selfupdate_module.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(b"dane" * 100))
    worker = DownloadWorker("https://example.test/cancel.exe", "cancel.exe", dest_dir=tmp_path)
    worker.cancel()
    events = _run_worker(worker)
    assert events["cancelled"] == [True] and events["finished"] == []
    assert not (tmp_path / "cancel.exe").exists() and not list(tmp_path.glob("*.part"))


def test_install_downloaded_update_windows_args(tmp_path):
    installer = tmp_path / "VPS-Pilot-1.0.8-setup.exe"
    installer.write_bytes(b"MZ-fake-installer")
    calls = []

    def spawn(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return object()

    ok, err = install_downloaded_update(_info(), installer, platform="win32", spawn=spawn)
    assert ok and err == ""
    assert calls == [([str(installer), *WINDOWS_INSTALLER_FLAGS], calls[0][1])]
    assert "/VERYSILENT" in calls[0][0] and "/NORESTART" in calls[0][0]
    assert "/CLOSEAPPLICATIONS" not in calls[0][0]  # zamykanie robi PrepareToInstall w instalatorze

    # przenośny EXE nie jest instalatorem — nie uruchamiamy go automatycznie
    ok, err = install_downloaded_update(_info("VPS-Pilot.exe"), installer, platform="win32", spawn=spawn)
    assert ok is False and "instalatora" in err

    # pusty plik
    empty = tmp_path / "empty-setup.exe"
    empty.write_bytes(b"")
    ok, err = install_downloaded_update(_info(), empty, platform="win32", spawn=spawn)
    assert ok is False and "pusty" in err


def _make_linux_archive(path, binary_member: str | None) -> None:
    with tarfile.open(path, "w:gz") as tar:
        if binary_member:
            payload = b"#!/bin/sh\necho new\n"
            info = tarfile.TarInfo(binary_member)
            info.size = len(payload)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(payload))
        readme = b"readme"
        info = tarfile.TarInfo("VPS-Pilot-1.0.8/README.md")
        info.size = len(readme)
        tar.addfile(info, io.BytesIO(readme))


def test_clean_environment_removes_pyinstaller_onefile_vars(tmp_path):
    temp = tempfile.gettempdir()
    mei = os.path.join(temp, "_MEI1234abcd")
    env = {
        "PATH": os.pathsep.join([mei, os.path.join(temp, "_MEI0000a42c2"), r"C:\Windows\System32"]),
        "TEMP": temp,
        "_PYI_PARENT_PROCESS_LEVEL": "1",
        "_PYI_APPLICATION_HOME_DIR": mei,
        "_PYI_ARCHIVE_FILE": r"C:\Program Files\VPS Pilot\VPS-Pilot.exe",
        "_PYI_SPLASH_IPC": "123",
        "_MEIPASS2": mei,
        "_MEIPASS": mei,
        "QT_QPA_PLATFORM": "offscreen",
    }
    cleaned = clean_environment(env, platform="win32")
    for key in list(cleaned):
        assert not key.startswith("_PYI_") and key not in ("_MEIPASS", "_MEIPASS2")
    assert "QT_QPA_PLATFORM" in cleaned
    path_parts = cleaned["PATH"].split(os.pathsep)
    assert all("_MEI" not in part for part in path_parts)
    assert any("System32" in part for part in path_parts)
    # oryginalny słownik nie jest modyfikowany
    assert "_PYI_PARENT_PROCESS_LEVEL" in env

    # Linux: przywracamy LD_LIBRARY_PATH z LD_LIBRARY_PATH_ORIG (i usuwamy _MEI)
    linux_env = {
        "LD_LIBRARY_PATH": os.path.join("/tmp", "_MEI1234xyz") + ":/usr/lib",
        "LD_LIBRARY_PATH_ORIG": "/opt/lib",
    }
    cleaned_linux = clean_environment(linux_env, platform="linux")
    assert cleaned_linux["LD_LIBRARY_PATH"] == "/opt/lib"
    assert "LD_LIBRARY_PATH_ORIG" not in cleaned_linux
    linux_env2 = {"LD_LIBRARY_PATH": os.path.join("/tmp", "_MEI1234xyz") + ":/usr/lib"}
    cleaned_linux2 = clean_environment(linux_env2, platform="linux")
    assert "_MEI" not in cleaned_linux2.get("LD_LIBRARY_PATH", "")
    assert "/usr/lib" in cleaned_linux2.get("LD_LIBRARY_PATH", "")


def test_install_passes_clean_environment_to_installer(tmp_path, monkeypatch):
    installer = tmp_path / "VPS-Pilot-1.0.10-setup.exe"
    installer.write_bytes(b"MZ")
    monkeypatch.setenv("_PYI_PARENT_PROCESS_LEVEL", "1")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", os.path.join(tempfile.gettempdir(), "_MEIdeadbeef"))
    calls = []
    ok, err = install_downloaded_update(_info(), installer, platform="win32", spawn=lambda cmd, **kw: calls.append((cmd, kw)))
    assert ok and err == ""
    env = calls[0][1]["env"]
    assert "_PYI_PARENT_PROCESS_LEVEL" not in env and "_PYI_APPLICATION_HOME_DIR" not in env


def test_install_downloaded_update_linux_replaces_binary(tmp_path):
    exe = tmp_path / "VPS-Pilot"
    exe.write_bytes(b"OLD-BINARY")
    archive = tmp_path / "VPS-Pilot-1.0.8-linux-x86_64.tar.gz"
    _make_linux_archive(archive, "VPS-Pilot-1.0.8-linux-x86_64")
    info = _info("VPS-Pilot-1.0.8-linux-x86_64.tar.gz", "linux")
    calls = []

    def spawn(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return object()

    ok, err = install_downloaded_update(info, archive, executable=exe, spawn=spawn, platform="linux")
    assert ok and err == ""
    assert exe.read_bytes() == b"#!/bin/sh\necho new\n"
    assert calls and calls[0][0][0] == str(exe.resolve())
    assert calls[0][1].get("start_new_session") is True

    # archiwum źródeł (bez pliku binarnego) -> czytelny błąd, nic nie nadpisujemy
    exe.write_bytes(b"OLD-BINARY")
    src_archive = tmp_path / "VPS-Pilot-1.0.8-linux.tar.gz"
    _make_linux_archive(src_archive, None)
    src_info = _info("VPS-Pilot-1.0.8-linux.tar.gz", "linux")
    ok, err = install_downloaded_update(src_info, src_archive, executable=exe, spawn=spawn, platform="linux")
    assert ok is False and "samodzielnego pliku binarnego" in err
    assert exe.read_bytes() == b"OLD-BINARY"

    # nieobsługiwany system
    ok, err = install_downloaded_update(_info(), archive, executable=exe, platform="darwin", spawn=spawn)
    assert ok is False and "nie jest dostępna" in err


def test_update_dialog_auto_install_flow(qapp, tmp_path, monkeypatch):
    from vpspilot.widgets import update_dialog as dialog_module

    created = []
    installed = []
    scheduled = []

    class FakeWorker(QObject):
        progress = Signal(int, int)
        finished = Signal(str)
        failed = Signal(str)
        cancelled = Signal()

        def __init__(self, url, filename, **kwargs):
            super().__init__(kwargs.get("parent"))
            self.url = url
            self.filename = filename
            self.kwargs = kwargs
            self.started = False
            self.cancel_called = False
            created.append(self)

        def start(self):
            self.started = True

        def cancel(self):
            self.cancel_called = True
            self.cancelled.emit()

    monkeypatch.setattr(dialog_module, "can_auto_install", lambda info: True)
    monkeypatch.setattr(dialog_module, "DownloadWorker", FakeWorker)
    monkeypatch.setattr(dialog_module, "install_downloaded_update", lambda info, path: installed.append((info.version, path)) or (True, ""))
    monkeypatch.setattr(
        dialog_module, "expected_sha256_from_notes", lambda info: "f" * 64
    )
    monkeypatch.setattr(dialog_module.QTimer, "singleShot", staticmethod(lambda ms, fn: scheduled.append((ms, fn))))

    digest = "a" * 64
    info = _info(notes=f"- `VPS-Pilot-1.0.8-setup.exe`: `{digest}`", size=12_000_000)
    dlg = dialog_module.UpdateDialog(None, "1.0.7", info, store=None, newer=True)
    assert dlg.auto_install is True
    assert dlg.download_btn is not None and dlg.download_btn.text() == "Pobierz i zainstaluj"

    dlg.download_btn.click()
    assert len(created) == 1 and created[0].started
    assert created[0].url == "https://example.test/VPS-Pilot-1.0.8-setup.exe"
    assert created[0].filename == "VPS-Pilot-1.0.8-setup.exe"
    assert dlg.download_btn.isEnabled() is False and dlg.download_btn.text() == "Pobieranie…"
    assert not dlg.progress_bar.isHidden()

    worker = created[0]
    worker.progress.emit(6_000_000, 12_000_000)
    assert dlg.progress_bar.value() == 50
    assert "50%" in dlg.download_label.text()
    worker.progress.emit(1024, 0)
    assert "1,0 MB" not in dlg.download_label.text() or "Pobieranie" in dlg.download_label.text()

    target = tmp_path / "VPS-Pilot-1.0.8-setup.exe"
    target.write_bytes(b"MZ")
    worker.finished.emit(str(target))
    assert installed == [("1.0.8", str(target))]
    assert "Instalowanie" in dlg.status_label.text()
    assert dlg.close_btn.isEnabled() is False
    assert scheduled and scheduled[0][0] == 300 and callable(scheduled[0][1])
    dlg.close()

    # błąd pobierania -> komunikat i ponowna możliwość pobrania
    dlg2 = dialog_module.UpdateDialog(None, "1.0.7", info, store=None, newer=True)
    dlg2.download_btn.click()
    worker2 = created[-1]
    worker2.failed.emit("Brak połączenia z GitHubem.")
    assert "Brak połączenia" in dlg2.download_label.text()
    assert dlg2.download_btn.isEnabled() and dlg2.download_btn.text() == "Pobierz i zainstaluj"
    assert "Nie udało się" in dlg2.status_label.text()

    # anulowanie zamyka okno po anulowaniu pobierania
    dlg2.download_btn.click()
    worker3 = created[-1]
    dlg2._close_clicked()
    assert worker3.cancel_called is True
    assert dlg2.close_btn.isEnabled() is False
    dlg2.close()
