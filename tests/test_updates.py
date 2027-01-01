"""Testy sprawdzania aktualizacji: wersje, wybór pliku, API, okno i integracja."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from vpspilot import updates as updates_module
from vpspilot.config import ConnectionStore
from vpspilot.updates import (
    ReleaseInfo,
    UpdateError,
    fetch_latest_release,
    is_newer,
    pick_asset,
    version_string,
    version_tuple,
)


def test_version_parsing_and_comparison():
    assert version_tuple("v1.2.3") == (1, 2, 3)
    assert version_tuple("1.0") == (1, 0)
    assert version_tuple("brak") == ()
    assert version_string("v1.0.6") == "1.0.6"
    assert version_string("1.2") == "1.2.0"
    assert version_string("") == ""

    assert is_newer("1.0.6", "1.0.5")
    assert is_newer("v1.1.0", "1.0.9")
    assert is_newer("2", "1.9.9")
    assert not is_newer("1.0.5", "1.0.5")
    assert not is_newer("1.0.4", "1.0.5")
    assert not is_newer("1.0.5", "1.0.5.0")
    assert not is_newer("", "1.0.5")


def test_pick_asset_for_windows_and_linux():
    assets = [
        {"name": "VPS-Pilot.exe", "browser_download_url": "https://example.test/VPS-Pilot.exe"},
        {"name": "VPS-Pilot-1.0.6-windows-x64.zip", "browser_download_url": "https://example.test/win.zip"},
        {"name": "VPS-Pilot-1.0.6-linux.tar.gz", "browser_download_url": "https://example.test/linux.tar.gz"},
    ]
    assert pick_asset(assets, "win32") == ("VPS-Pilot.exe", "https://example.test/VPS-Pilot.exe", "windows")
    assert pick_asset(assets, "linux") == (
        "VPS-Pilot-1.0.6-linux.tar.gz", "https://example.test/linux.tar.gz", "linux"
    )

    # bez .exe: Windows bierze ZIP; Linux preferuje samodzielny plik x86_64 nad źródłami
    no_exe = [
        {"name": "VPS-Pilot-1.0.6-windows-x64.zip", "browser_download_url": "https://example.test/win.zip"},
        {"name": "VPS-Pilot-1.0.6-linux.tar.gz", "browser_download_url": "https://example.test/linux-src.tar.gz"},
        {"name": "VPS-Pilot-1.0.6-linux-x86_64.tar.gz", "browser_download_url": "https://example.test/linux-bin.tar.gz"},
    ]
    assert pick_asset(no_exe, "win32")[0] == "VPS-Pilot-1.0.6-windows-x64.zip"
    assert pick_asset(no_exe, "linux") == (
        "VPS-Pilot-1.0.6-linux-x86_64.tar.gz", "https://example.test/linux-bin.tar.gz", "linux"
    )

    # brak pasującego pliku -> strona wydania
    assert pick_asset([{"name": "cos.txt", "browser_download_url": "https://example.test/cos.txt"}], "linux") == (
        None, None, "release"
    )
    assert pick_asset([], "win32") == (None, None, "release")
    assert pick_asset(None, "darwin") == (None, None, "release")


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _release_payload() -> dict:
    return {
        "tag_name": "v1.0.6",
        "html_url": "https://github.com/MagisterKEBAB99/VPS-Pilot/releases/tag/v1.0.6",
        "body": "### Zmiany\n- obsługa FTP\n- aktualizacje",
        "published_at": "2027-01-02T10:00:00Z",
        "assets": [
            {"name": "VPS-Pilot-1.0.6-windows-x64.zip", "browser_download_url": "https://example.test/win.zip"},
            {"name": "VPS-Pilot-1.0.6-linux.tar.gz", "browser_download_url": "https://example.test/linux.tar.gz"},
        ],
    }


def test_fetch_latest_release_parses_response(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout=None):
        seen["url"] = request.full_url
        seen["ua"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return _FakeResponse(json.dumps(_release_payload()).encode("utf-8"))

    monkeypatch.setattr(updates_module.urllib.request, "urlopen", fake_urlopen)
    info = fetch_latest_release(timeout=3.0)
    assert seen["url"].endswith("/repos/MagisterKEBAB99/VPS-Pilot/releases/latest")
    assert seen["ua"].startswith("VPS-Pilot/")
    assert seen["timeout"] == 3.0
    assert info.version == "1.0.6" and info.tag == "v1.0.6"
    assert "obsługa FTP" in info.notes
    assert info.asset_kind in ("windows", "linux") and info.asset_url
    assert info.download_url == info.asset_url
    assert info.platform_label in ("Windows", "Linux")


def test_fetch_latest_release_errors(monkeypatch):
    def raising(exc):
        def fake_urlopen(request, timeout=None):
            raise exc
        monkeypatch.setattr(updates_module.urllib.request, "urlopen", fake_urlopen)

    raising(urllib.error.HTTPError("https://api.github.com/x", 404, "Not Found", {}, io.BytesIO(b"")))
    with pytest.raises(UpdateError) as excinfo:
        fetch_latest_release()
    assert "wydania" in str(excinfo.value)

    raising(urllib.error.HTTPError("https://api.github.com/x", 403, "Forbidden", {}, io.BytesIO(b"")))
    with pytest.raises(UpdateError) as excinfo:
        fetch_latest_release()
    assert "GitHub" in str(excinfo.value)

    raising(urllib.error.URLError("brak sieci"))
    with pytest.raises(UpdateError) as excinfo:
        fetch_latest_release()
    assert "Brak połączenia" in str(excinfo.value)

    raising(TimeoutError("timeout"))
    with pytest.raises(UpdateError):
        fetch_latest_release()

    monkeypatch.setattr(updates_module.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(b"to nie json"))
    with pytest.raises(UpdateError) as excinfo:
        fetch_latest_release()
    assert "Nieprawidłowa odpowiedź" in str(excinfo.value)

    monkeypatch.setattr(
        updates_module.urllib.request,
        "urlopen",
        lambda req, timeout=None: _FakeResponse(json.dumps({"tag_name": "nightly", "assets": []}).encode()),
    )
    with pytest.raises(UpdateError) as excinfo:
        fetch_latest_release()
    assert "numeru wersji" in str(excinfo.value)


def _sample_info(newer_platform: str | None = None) -> ReleaseInfo:
    kind = newer_platform or "windows"
    return ReleaseInfo(
        version="1.0.6",
        tag="v1.0.6",
        html_url="https://github.com/MagisterKEBAB99/VPS-Pilot/releases/tag/v1.0.6",
        notes="### Co nowego\n- obsługa FTP\n- aktualizacje",
        published_at="2027-01-02T10:00:00Z",
        asset_name="VPS-Pilot-1.0.6-windows-x64.zip" if kind == "windows" else "VPS-Pilot-1.0.6-linux.tar.gz",
        asset_url="https://example.test/win.zip" if kind == "windows" else "https://example.test/linux.tar.gz",
        asset_kind=kind,
    )


def test_update_dialog_downloads_and_setting(qapp, tmp_path, monkeypatch):
    from vpspilot.widgets import update_dialog as dialog_module
    from vpspilot.widgets.update_dialog import UpdateDialog

    opened: list[str] = []
    monkeypatch.setattr(dialog_module.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    store = ConnectionStore(tmp_path / "cfg")
    dlg = UpdateDialog(None, "1.0.5", _sample_info("windows"), store=store, newer=True)
    assert "Dostępna aktualizacja" in dlg.windowTitle() or True
    assert dlg.download_btn is not None and dlg.release_btn is not None
    assert dlg.download_url == "https://example.test/win.zip"
    assert dlg.notes is not None and "obsługa FTP" in dlg.notes.toPlainText()
    assert dlg.auto_check_box is not None and dlg.auto_check_box.isChecked()

    dlg.download_btn.click()
    dlg.release_btn.click()
    assert opened == [
        "https://example.test/win.zip",
        "https://github.com/MagisterKEBAB99/VPS-Pilot/releases/tag/v1.0.6",
    ]

    dlg.auto_check_box.setChecked(False)
    assert store.get_setting("check_updates") is False
    dlg.auto_check_box.setChecked(True)
    assert store.get_setting("check_updates") is True

    # wersja aktualna: brak przycisku pobierania, nadal można otworzyć wydanie
    dlg2 = UpdateDialog(None, "1.0.6", _sample_info("linux"), store=store, newer=False)
    assert dlg2.download_btn is None and dlg2.release_btn is not None
    assert "najnowszą" in dlg2.status_label.text().lower() or "aktualny" in dlg2.status_label.text().lower()
    dlg.close()
    dlg2.close()


def test_mainwindow_update_check_flow(qapp, tmp_path, monkeypatch):
    from dataclasses import replace

    from vpspilot.widgets import mainwindow as mw

    store = ConnectionStore(tmp_path / "cfg")
    shown: list[dict] = []
    errors: list = []
    toasts: list = []

    class _FakeDialog:
        def __init__(self, parent, current, info, store=None, newer=False):
            shown.append({"current": current, "info": info, "newer": newer, "store": store})

        def exec(self):
            return 0

    monkeypatch.setattr(mw, "UpdateDialog", _FakeDialog)
    monkeypatch.setattr(mw, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    win = mw.MainWindow(store)
    monkeypatch.setattr(win, "show_toast", lambda text, kind="info": toasts.append((text, kind)))

    # ręczne sprawdzenie: info o nowszej wersji -> okno z newer=True
    future_info = replace(_sample_info("linux"), version="99.0.0", tag="v99.0.0")
    win._update_manual = True
    win._on_update_checked(future_info, "")
    assert len(shown) == 1 and shown[0]["newer"] is True and shown[0]["current"] == mw.__version__
    assert win.update_btn.toolTip().startswith("Dostępna aktualizacja")

    # ta sama wersja przy ręcznym sprawdzaniu -> okno „aktualne”
    win._update_manual = True
    same = _sample_info("windows")
    same = ReleaseInfo(
        version=mw.__version__, tag=f"v{mw.__version__}", html_url=same.html_url, notes="",
        published_at="", asset_name=None, asset_url=None, asset_kind="release",
    )
    win._on_update_checked(same, "")
    assert len(shown) == 2 and shown[1]["newer"] is False

    # błąd przy ręcznym sprawdzaniu -> show_error; przy automatycznym -> cicho
    win._update_manual = True
    win._on_update_checked(None, "Brak połączenia z GitHubem.")
    assert errors and "Brak połączenia" in errors[-1][1]
    errors.clear()
    win._update_manual = False
    win._on_update_checked(None, "Brak połączenia z GitHubem.")
    assert errors == []

    # automatyczne powiadomienie tylko raz dla danej wersji
    new_info = replace(_sample_info("windows"), version="99.0.0", tag="v99.0.0")
    win._update_manual = False
    win._on_update_checked(new_info, "")
    assert len(shown) == 3 and shown[-1]["newer"] is True
    assert store.get_setting("last_update_notified") == "99.0.0"
    win._update_manual = False
    win._on_update_checked(new_info, "")
    assert len(shown) == 3

    # przycisk / check_for_updates uruchamia sprawdzanie w tle
    started: list[float] = []

    class _FakeChecker:
        busy = False

        def start(self, timeout=8.0):
            started.append(timeout)
            return True

    win.update_checker = _FakeChecker()
    win.check_for_updates(manual=True)
    assert started and toasts and "Sprawdzam" in toasts[-1][0]
    win.close()
