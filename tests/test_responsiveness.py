"""Testy responsywności UI przy wolnym SFTP, zawieszonym df i wolnym otwieraniu terminala.

Listowanie katalogu trwa w tle, a ``df`` przez exec może wisieć lub nie być
obsługiwane — operacje te nie mogą blokować wątku Qt ani zamrażać okna.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QTimer

from tests.ssh_test_server import LocalSSHServer
from tests.util import pump, wait_remote, wait_until
from vpspilot.config import ConnectionProfile, ConnectionStore
from vpspilot.widgets import session as session_module
from vpspilot.widgets.session import SessionPage


class Ticker:
    """Rejestruje przerwy w pętli zdarzeń Qt (20 ms tick)."""

    def __init__(self):
        self.ticks: list[float] = []
        self.timer = QTimer()
        self.timer.setInterval(20)
        self.timer.timeout.connect(lambda: self.ticks.append(time.monotonic()))

    def start(self) -> None:
        self.ticks.clear()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()

    def max_gap(self) -> float:
        if len(self.ticks) < 2:
            return 0.0
        return max(b - a for a, b in zip(self.ticks, self.ticks[1:]))


def make_page(tmp_path, name: str, **server_kwargs):
    root = tmp_path / f"srv_{name}"
    www = root / "var" / "www"
    (www / "assets").mkdir(parents=True)
    (www / "index.html").write_text("hello", encoding="utf-8")
    (www / "assets" / "logo.png").write_bytes(b"\x89PNG" + b"x" * 64)
    local = tmp_path / f"local_{name}"
    local.mkdir()
    server = LocalSSHServer(str(root), **server_kwargs)
    store = ConnectionStore(tmp_path / f"cfg_{name}")
    profile = ConnectionProfile(
        name="Test VPS",
        host="127.0.0.1",
        port=server.port,
        username="tester",
        password="secret",
        remote_dir="/var/www",
        local_dir=str(local),
    )
    page = SessionPage(profile, store, lambda *a, **k: True)
    page.resize(1280, 800)
    page.show()
    pump(0.04)
    return server, page


def cleanup(page, server) -> None:
    try:
        page.shutdown()
    except Exception:
        pass
    page.close()
    page.deleteLater()
    pump(0.06)
    server.stop()


def test_slow_sftp_and_hanging_df_do_not_freeze_ui(qapp, tmp_path, monkeypatch):
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    server, page = make_page(tmp_path, "slow", list_delay=1.0, exec_mode="hang")
    try:
        ticker = Ticker()
        ticker.start()
        t0 = time.monotonic()
        page.connect_session()
        connect_time = time.monotonic() - t0
        # połączenie nie może czekać na listowanie (1,0 s) ani na df (do 4 s)
        assert connect_time < 1.2, f"connect_session zablokował UI na {connect_time:.2f}s"
        assert page.connected
        assert page.remote_pane.is_loading()
        assert page.remote_pane.footer_left.text().startswith("Wczytywanie")

        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        listing_time = time.monotonic() - t0
        assert listing_time >= 0.9, "listowanie powinno odbywać się w tle"
        assert page.remote_path == "/var/www"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert names == ["assets", "index.html"]
        # df wisi w tle (exec_mode=hang) — wolne miejsce pozostaje nieznane, bez zamrażania
        assert not page.remote_pane.footer_right.isVisible()

        # kolejne przejście do katalogu również jest asynchroniczne
        t1 = time.monotonic()
        assert page.navigate_remote("assets") is True
        assert time.monotonic() - t1 < 0.2
        assert page.remote_pane.is_loading()
        assert page.remote_path == "/var/www"  # stara zawartość do czasu wyniku
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        assert page.remote_path == "/var/www/assets"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert names == ["logo.png"]

        # błąd katalogu: komunikat i powrót paska ścieżki do ostatniego poprawnego katalogu
        page.navigate_remote("nie-ma-takiego")
        assert page.remote_pane.is_loading()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        assert errors and errors[-1][0] == "Nie można otworzyć katalogu zdalnego"
        assert page.remote_path == "/var/www/assets"
        assert page.remote_pane.path_edit.text() == "/var/www/assets"

        ticker.stop()
        assert len(ticker.ticks) >= 20
        assert ticker.max_gap() < 0.75, f"pętla UI zamarła na {ticker.max_gap():.2f}s"
    finally:
        cleanup(page, server)


def test_rapid_navigation_ignores_stale_results_and_free_space_is_async(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(session_module, "show_error", lambda *a, **k: None)
    server, page = make_page(tmp_path, "rapid", list_delay=0.45, exec_mode="ok")
    try:
        page.connect_session()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 5.0)
        assert wait_until(lambda: page.remote_pane.footer_right.text().startswith("Wolne:"), 4.0)
        assert page.remote_path == "/var/www"

        # pierwsze żądanie zdąży wystartować, drugie (najnowsze) ma wygrać
        page.navigate_remote("assets")
        pump(0.1)
        page.navigate_remote("~")
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        pump(0.8)  # gdyby spóźniony wynik "assets" przyszedł później, nadpisałby ścieżkę
        assert page.remote_path == "/"
        assert page.remote_pane.path_edit.text() == "/"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert names == ["var"]
    finally:
        cleanup(page, server)


def test_terminal_on_sftp_only_server_fails_gracefully(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(session_module, "show_error", lambda *a, **k: None)
    server, page = make_page(tmp_path, "sftponly", list_delay=0.02, exec_mode="reject", shell_mode="reject")
    try:
        page.connect_session()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 5.0)
        term_page = page.terminal_page
        page.view_seg.set_value("terminal")
        page._switch_view("terminal")
        assert wait_until(lambda: term_page.status_label.text() == "Błąd terminala", 5.0)
        assert term_page.engine is None and not term_page._opening
        assert term_page.restart_btn.isVisible()
        screen_text = "\n".join(term_page.terminal.screen.display)
        assert "Nie udało się uruchomić terminala" in screen_text
        # panel plików nadal działa po nieudanym otwarciu terminala
        assert page.connected
        assert not page.remote_pane.is_loading()
    finally:
        cleanup(page, server)


def test_single_sftp_channel_server_browsing_and_transfer(qapp, tmp_path, monkeypatch):
    """Serwer obsługujący tylko jeden kanał SFTP na połączenie.

    Cały ruch (listowanie, upload, download) musi iść jednym kanałem.
    """
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "ask_conflict", lambda parent, names: "overwrite")
    server, page = make_page(tmp_path, "singlechan", list_delay=0.05, exec_mode="reject", single_sftp=True)
    try:
        page.connect_session()
        assert page.connected
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        assert page.remote_path == "/var/www"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert names == ["assets", "index.html"]

        page.navigate_remote("assets")
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)
        assert page.remote_path == "/var/www/assets"
        names = [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert names == ["logo.png"]
        page.go_up("remote")
        assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)

        local = tmp_path / "local_singlechan"
        local.mkdir(exist_ok=True)
        src = local / "dane.bin"
        payload = b"test-payload" * 9000
        src.write_bytes(payload)
        page.refresh_local()
        page.local_pane.select_paths([str(src)])
        assert page.local_pane.selected_paths() == [str(src)]
        page.upload_selected()
        from tests.util import wait_queue

        wait_queue(page)
        assert (tmp_path / "srv_singlechan" / "var" / "www" / "dane.bin").read_bytes() == payload
        assert "dane.bin" in [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]

        # pobranie tego samego pliku z serwera z weryfikacją zawartości
        page.remote_pane.select_paths(["/var/www/dane.bin"])
        page.download_selected()
        wait_queue(page)
        assert (local / "dane.bin").read_bytes() == payload
        statuses = {page.transfers.get(tid).status for tid in page.transfers.task_ids()}
        assert statuses == {"done"}
        assert errors == []
    finally:
        cleanup(page, server)


def test_bulk_upload_does_not_create_thousands_of_rows(qapp, tmp_path, monkeypatch):
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    server, page = make_page(tmp_path, "bulk", list_delay=0.02, exec_mode="reject")
    try:
        page.connect_session()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 5.0)
        folder = (tmp_path / "local_bulk") / "world" / "region"
        folder.mkdir(parents=True)
        total = 400
        for i in range(total):
            (folder / f"r.{i}.mca").write_bytes(b"x" * 16)

        t0 = time.monotonic()
        page.upload_paths([str(tmp_path / "local_bulk" / "world")])
        blocking = time.monotonic() - t0
        assert blocking < 0.7, f"dodanie {total} plików do kolejki zablokowało UI na {blocking:.2f}s"
        assert len(page.transfers.task_ids()) == total
        assert len(page.transfer_panel._rows) <= 90
        pump(0.12)
        assert "pokazano" in page.transfer_panel.summary_label.fullText()

        assert wait_until(lambda: not page.transfers.has_active(), 30.0)
        pump(0.8)
        wait_remote(page)
        assert all(page.transfers.get(tid).status == "done" for tid in page.transfers.task_ids())
        assert len(page.transfer_panel._rows) <= 90
        assert errors == []
    finally:
        cleanup(page, server)


def test_terminal_opening_does_not_block_ui(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(session_module, "show_error", lambda *a, **k: None)
    server, page = make_page(tmp_path, "term", list_delay=0.05, exec_mode="reject", shell_delay=0.9)
    try:
        page.connect_session()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 5.0)
        term_page = page.terminal_page
        widget = term_page.terminal
        ticker = Ticker()
        ticker.start()

        t0 = time.monotonic()
        page.view_seg.set_value("terminal")
        page._switch_view("terminal")
        assert time.monotonic() - t0 < 0.25
        pump(0.12)  # timer startu terminala (25 ms) + początek otwierania kanału w tle
        assert term_page.engine is not None
        assert term_page._opening is True
        # UI żyje, mimo że serwer zwleka z otwarciem powłoki (0,9 s)
        assert wait_until(lambda: term_page.is_ready, 6.0)
        assert wait_until(lambda: any("tester@vps-pilot" in line for line in widget.screen.display), 6.0), "\n".join(widget.screen.display)
        ticker.stop()
        assert term_page.status_label.text() == "Połączono"
        assert len(ticker.ticks) >= 15
        assert ticker.max_gap() < 0.7, f"pętla UI zamarła na {ticker.max_gap():.2f}s"
    finally:
        cleanup(page, server)
