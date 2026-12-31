"""Test przepływu głównego okna: profil -> sesja -> zakładki -> zamykanie."""

from __future__ import annotations

import os

from tests.ssh_test_server import LocalSSHServer
from tests.util import pump, wait_until
from vpspilot.config import ConnectionProfile, ConnectionStore


def test_mainwindow_saved_profile_flow(qapp, tmp_path, monkeypatch):
    from vpspilot.widgets import mainwindow as mw

    srv_root = tmp_path / "srv"
    (srv_root / "var" / "www").mkdir(parents=True)
    (srv_root / "var" / "www" / "index.html").write_text("hello", encoding="utf-8")
    local_root = tmp_path / "local"
    local_root.mkdir()
    server = LocalSSHServer(str(srv_root))
    try:
        store = ConnectionStore(tmp_path / "cfg")
        prof = ConnectionProfile(
            name="Produkcja — VPS", host="127.0.0.1", port=server.port, username="tester",
            password="secret", save_password=True, remote_dir="/var/www", local_dir=str(local_root),
        )
        store.save(prof)

        errors: list = []
        monkeypatch.setattr(mw, "show_error", lambda *a, **k: errors.append(a))

        win = mw.MainWindow(store)
        assert errors == []  # nieoczekiwane wywołanie show_error
        win._confirm_host_key = lambda *a, **k: True  # type: ignore[method-assign]
        win.resize(1320, 840)
        win.show()
        pump(0.12)

        assert win.stack.currentWidget() is win.welcome
        assert not win.tab_strip.isVisible()
        assert win.sidebar.list.count() == 1
        assert win.sidebar.count_badge.text() == "1"
        assert win.sidebar.selected_id() is None
        assert win.status_left.text().startswith("Gotowe")

        # połączenie z zapisanym profilem (jak dwuklik na liście połączeń)
        win.connect_profile(prof.id)
        assert wait_until(lambda: len(win._sessions) == 1 and win._sessions[0].connected, 10.0)
        pump(0.3)
        page = win._sessions[0]
        assert win.tab_strip.isVisible()
        assert win.tabs.count() == 1
        assert win.tabs.tabText(0) == "Produkcja — VPS"
        assert win.stack.currentWidget() is page
        assert page.upload_btn.isEnabled() is False
        assert win.status_left.text().startswith("Połączono: tester@127.0.0.1")
        assert "SFTP" in win.status_right.text()
        assert win.sidebar.selected_id() == prof.id
        assert store.get_setting("recent")[0] == prof.id
        assert os.path.normcase(store.get_setting("last_local_dir")) == os.path.normcase(str(local_root))

        # ponowne połączenie otwiera drugą zakładkę
        win._launch_profile(store.get(prof.id))
        assert wait_until(lambda: len(win._sessions) == 2 and all(s.connected for s in win._sessions), 10.0)
        pump(0.15)
        assert win.tabs.count() == 2
        assert win.tabs.currentIndex() == 1
        win.tabs.setCurrentIndex(0)
        pump(0.08)
        assert win.stack.currentWidget() is win._sessions[0]
        assert win.status_left.text().startswith("Połączono")

        # zamknięcie przy aktywnych transferach wymaga potwierdzenia
        page = win._sessions[0]
        page.has_active_transfers = lambda: True  # type: ignore[method-assign]
        page.active_transfer_count = lambda: 2  # type: ignore[method-assign]
        monkeypatch.setattr(mw, "confirm", lambda *a, **k: False)
        win.close_session(0)
        pump(0.08)
        assert len(win._sessions) == 2
        monkeypatch.setattr(mw, "confirm", lambda *a, **k: True)
        win.close_session(0)
        pump(0.15)
        assert len(win._sessions) == 1
        assert win.tabs.count() == 1
        assert page not in win._sessions

        # zamknięcie ostatniej sesji wraca do ekranu powitalnego
        last = win._sessions[0]
        last.has_active_transfers = lambda: False  # type: ignore[method-assign]
        win.close_session(0)
        pump(0.2)
        assert win._sessions == []
        assert win.tabs.count() == 0
        assert not win.tab_strip.isVisible()
        assert win.stack.currentWidget() is win.welcome
        assert win.welcome.recent_wrap.isVisible()
        assert win.status_left.text().startswith("Gotowe")
        assert win.sidebar._connected_ids == set()
        assert errors == []

        # usuwanie profilu z panelu (po zamknięciu sesji)
        monkeypatch.setattr(mw, "confirm", lambda *a, **k: True)
        win.delete_profile(prof.id)
        pump(0.05)
        assert store.get(prof.id) is None
        assert win.sidebar.list.count() == 0
        assert win.sidebar.empty_box.isVisible()

        win.close()
        pump(0.08)
        saved_geometry = store.get_setting("window_geometry")
        assert isinstance(saved_geometry, str) and len(saved_geometry) > 20
    finally:
        server.stop()
