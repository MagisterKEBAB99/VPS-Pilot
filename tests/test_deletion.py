"""Testy nieblokującego usuwania dużych katalogów (postęp, anulowanie, UI)."""

from __future__ import annotations

import time

from tests.test_responsiveness import Ticker, cleanup, make_page
from tests.util import pump, wait_remote, wait_until
from vpspilot.widgets import session as session_module


def _connect(page):
    page.connect_session()
    assert wait_until(lambda: not page.remote_pane.is_loading(), 6.0)


def test_remote_large_folder_delete_does_not_freeze_ui(qapp, tmp_path, monkeypatch):
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "confirm", lambda *a, **k: True)
    server, page = make_page(tmp_path, "delremote", list_delay=0.25, exec_mode="reject")
    try:
        _connect(page)
        www = tmp_path / "srv_delremote" / "var" / "www"
        world = www / "world"
        (world / "region").mkdir(parents=True)
        (world / "region" / "r.0.0.mca").write_bytes(b"x" * 2048)
        (world / "region" / "r.0.1.mca").write_bytes(b"x" * 2048)
        (world / "level.dat").write_text("level", encoding="utf-8")
        page.refresh_remote()
        wait_remote(page)
        page.remote_pane.select_paths(["/var/www/world"])

        toasts: list[tuple[str, str]] = []
        page.toast.connect(lambda text, kind: toasts.append((text, kind)))
        ticker = Ticker()
        ticker.start()
        t0 = time.monotonic()
        page.delete_selected("remote")
        call_time = time.monotonic() - t0
        assert call_time < 0.25, f"delete_selected zablokowało UI na {call_time:.2f}s"
        assert page._delete_job is not None
        assert page._delete_dialog is not None
        assert page._delete_dialog.isVisible()
        assert wait_until(lambda: page._delete_job is None, 12.0), "usuwanie nie zakończyło się na czas"
        ticker.stop()
        assert not world.exists()
        assert ticker.max_gap() < 0.4, f"pętla UI zamarła na {ticker.max_gap():.2f}s"
        pump(0.4)
        wait_remote(page)
        assert "world" not in [page.remote_pane.model.entry_at(r).name for r in range(page.remote_pane.model.rowCount())]
        assert any(kind == "success" and "Usunięto" in text for text, kind in toasts)
        assert errors == []
    finally:
        cleanup(page, server)


def test_remote_delete_can_be_cancelled(qapp, tmp_path, monkeypatch):
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "confirm", lambda *a, **k: True)
    server, page = make_page(tmp_path, "delcancel", list_delay=0.25, exec_mode="reject")
    try:
        _connect(page)
        www = tmp_path / "srv_delcancel" / "var" / "www"
        big = www / "big"
        for i in range(8):
            d = big / f"dir{i}"
            d.mkdir(parents=True)
            (d / "plik.txt").write_text("x", encoding="utf-8")
        page.refresh_remote()
        wait_remote(page)
        page.remote_pane.select_paths(["/var/www/big"])
        toasts: list[tuple[str, str]] = []
        page.toast.connect(lambda text, kind: toasts.append((text, kind)))

        page.delete_selected("remote")
        assert page._delete_job is not None and page._delete_dialog is not None
        pump(0.45)  # pierwsze katalogi zdążyły zostać częściowo przetworzone
        page._delete_dialog._cancel_clicked()
        assert page._delete_dialog is not None and page._delete_dialog.cancel_btn.isEnabled() is False
        assert wait_until(lambda: page._delete_job is None, 10.0), "anulowanie nie zakończyło usuwania"
        assert any(kind == "warning" and "Anulowano" in text for text, kind in toasts)
        # przy anulowaniu część drzewa może pozostać — ale katalog nadrzędny nie może zniknąć w całości
        # (albo został, albo został częściowo; usunięcie całości przed anulowaniem nie powinno nastąpić)
        remaining = list(big.rglob("*")) if big.exists() else []
        assert big.exists(), "anulowano zbyt późno — test wymaga wolniejszego serwera"
        assert remaining, "po anulowaniu powinny pozostać jakieś elementy"
        pump(0.4)
        wait_remote(page)
        assert errors == []
    finally:
        cleanup(page, server)


def test_large_local_folder_delete_is_async(qapp, tmp_path, monkeypatch):
    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "confirm", lambda *a, **k: True)
    server, page = make_page(tmp_path, "dellocal", list_delay=0.02, exec_mode="reject")
    try:
        _connect(page)
        local = tmp_path / "local_dellocal"
        big = local / "duzy_katalog"
        for i in range(10):
            d = big / f"podkatalog_{i}"
            d.mkdir(parents=True)
            for j in range(70):
                (d / f"plik_{j}.txt").write_bytes(b"dane")
        page.refresh_local()
        page.local_pane.select_paths([str(big)])
        assert page.local_pane.selected_paths() == [str(big)]
        ticker = Ticker()
        ticker.start()
        t0 = time.monotonic()
        page.delete_selected("local")
        call_time = time.monotonic() - t0
        assert call_time < 0.25, f"delete_selected zablokowało UI na {call_time:.2f}s"
        assert wait_until(lambda: page._delete_job is None, 15.0)
        ticker.stop()
        assert not big.exists()
        pump(0.1)
        assert ticker.max_gap() < 0.4, f"pętla UI zamarła na {ticker.max_gap():.2f}s"
        assert "duzy_katalog" not in [page.local_pane.model.entry_at(r).name for r in range(page.local_pane.model.rowCount())]
        assert errors == []
    finally:
        cleanup(page, server)
