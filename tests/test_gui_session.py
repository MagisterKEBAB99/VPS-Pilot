"""Testy integracyjne sesji VPS Pilot (GUI offscreen + lokalny serwer SSH/SFTP)."""

from __future__ import annotations

import os
import stat

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.util import pump, remote_goto, wait_delete, wait_queue, wait_remote, wait_until


def names_of(pane) -> list[str]:
    model = pane.model
    return [model.entry_at(row).name for row in range(model.rowCount())]


def mode_of(path: str) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_connect_and_navigation(gui_env):
    page = gui_env.page
    assert page.connected
    assert page.status_state == "connected"
    assert page.remote_path == "/var/www"
    assert os.path.normcase(page.local_path) == os.path.normcase(str(gui_env.local))
    assert names_of(page.remote_pane) == ["assets", "index.html", "style.css"]
    assert names_of(page.local_pane) == ["lokalny.txt"]
    assert wait_until(lambda: page.remote_pane.footer_right.text().startswith("Wolne:"), 3.0)
    assert page.remote_pane.footer_left.text() == "3 elementy"

    remote_goto(page, "assets")
    assert page.remote_path == "/var/www/assets"
    assert set(names_of(page.remote_pane)) == {"app.js", "logo.png"}
    page.go_up("remote")
    wait_remote(page)
    assert page.remote_path == "/var/www"

    remote_goto(page, "~")
    assert page.remote_path == "/"
    page.go_up("remote")
    wait_remote(page)
    assert page.remote_path == "/"
    assert page.navigate_remote("nie-ma-takiego", silent=True) is True  # żądanie przyjęte asynchronicznie
    wait_remote(page)
    assert page.remote_path == "/"
    assert page.remote_pane.path_edit.text() == "/"
    remote_goto(page, "/var/www")

    # wpisanie ścieżki względnej w pasek adresu
    page.remote_pane.path_edit.setText("assets")
    page.remote_pane.path_edit.returnPressed.emit()
    wait_remote(page)
    assert page.remote_path == "/var/www/assets"
    page.go_up("remote")
    wait_remote(page)

    # lokalnie: wejście do podkatalogu i powrót
    sub = gui_env.local / "podkatalog"
    sub.mkdir()
    (sub / "plik.txt").write_text("x", encoding="utf-8")
    page.refresh_local()
    page.local_pane.path_edit.setText("podkatalog")
    page.local_pane.path_edit.returnPressed.emit()
    assert os.path.normcase(page.local_path) == os.path.normcase(str(sub.resolve()))
    assert "plik.txt" in names_of(page.local_pane)
    page.go_up("local")
    assert os.path.normcase(page.local_path) == os.path.normcase(str(gui_env.local))

    assert gui_env.errors == []


def test_new_file_local_and_remote(gui_env):
    page = gui_env.page
    local = gui_env.local
    www = gui_env.www
    assert page.local_pane.new_file_btn.isEnabled()
    assert page.remote_pane.new_file_btn.isEnabled()
    assert "Nowy plik" in page.local_pane.new_file_btn.toolTip()

    # przycisk w panelu lokalnym tworzy pusty plik i zaznacza go
    gui_env.texts.append("z_przycisku.txt")
    page.local_pane.new_file_btn.click()
    created = local / "z_przycisku.txt"
    assert created.is_file() and created.read_bytes() == b""
    assert page.local_pane.selected_paths() == [str(created)]

    # przycisk w panelu zdalnym tworzy plik na serwerze
    gui_env.texts.append("config.yml")
    page.remote_pane.new_file_btn.click()
    assert (www / "config.yml").is_file() and (www / "config.yml").read_bytes() == b""
    wait_remote(page)
    assert page.remote_pane.selected_paths() == ["/var/www/config.yml"]

    # plik z kropką na początku nazwy i w podkatalogu lokalnym
    gui_env.texts.append(".env.local")
    page.new_file("local")
    assert (local / ".env.local").is_file()
    assert page.local_pane.selected_paths() == [str(local / ".env.local")]

    # walidacja nazw: istniejące elementy są odrzucane
    assert page._validate_local_new_name("z_przycisku.txt", str(local)) is not None
    assert page._validate_remote_new_name("config.yml", "/var/www") is not None
    assert page._validate_remote_new_name("nowy.txt", "/var/www") is None
    assert gui_env.errors == []


def test_local_and_remote_file_operations(gui_env):
    page = gui_env.page
    local = gui_env.local
    www = gui_env.www

    # nowy folder lokalny
    gui_env.texts.append("Projekty")
    page.new_folder("local")
    proj = local / "Projekty"
    assert proj.is_dir()
    assert page.local_pane.selected_paths() == [str(proj)]

    # nowy folder zdalny
    gui_env.texts.append("nowy")
    page.new_folder("remote")
    assert (www / "nowy").is_dir()
    wait_remote(page)
    assert page.remote_pane.selected_paths() == ["/var/www/nowy"]

    # zmiana nazwy zdalna
    gui_env.texts.append("zmieniony")
    page.rename_selected("remote")
    assert (www / "zmieniony").is_dir()
    assert not (www / "nowy").exists()
    wait_remote(page)
    assert page.remote_pane.selected_paths() == ["/var/www/zmieniony"]

    # uprawnienia zdalne
    page.remote_pane.select_paths(["/var/www/index.html"])
    gui_env.perms.append(0o640)
    page.change_permissions()
    if os.name != "nt":
        assert mode_of(str(www / "index.html")) == 0o640
    wait_remote(page)
    assert page.remote_pane.selected_paths() == ["/var/www/index.html"]

    # usuwanie zdalne
    page.remote_pane.select_paths(["/var/www/zmieniony"])
    gui_env.confirms.append(True)
    page.delete_selected("remote")
    wait_delete(page)
    assert not (www / "zmieniony").exists()

    # zmiana nazwy i usuwanie lokalne
    old = local / "stary.txt"
    old.write_text("do zmiany", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(old)])
    gui_env.texts.append("nowy.txt")
    page.rename_selected("local")
    new = local / "nowy.txt"
    assert new.exists() and not old.exists()
    assert page.local_pane.selected_paths() == [str(new)]
    gui_env.confirms.append(True)
    page.delete_selected("local")
    wait_delete(page)
    assert not new.exists()

    # anulowanie usuwania nie zmienia niczego
    keep = local / "zostaw.txt"
    keep.write_text("x", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(keep)])
    gui_env.confirms.append(False)
    page.delete_selected("local")
    assert keep.exists()

    assert gui_env.errors == []


def test_transfers_conflicts_and_drag_drop(gui_env):
    page = gui_env.page
    local = gui_env.local
    www = gui_env.www

    hello = local / "hello.txt"
    hello.write_text("v1", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(hello)])
    assert page.upload_btn.isEnabled()
    page.upload_selected()
    wait_queue(page)
    assert (www / "hello.txt").read_text(encoding="utf-8") == "v1"
    assert "hello.txt" in names_of(page.remote_pane)
    statuses = [page.transfers.get(tid).status for tid in page.transfers.task_ids()]
    assert statuses and all(s == "done" for s in statuses)
    # odświeżenie po transferze zachowuje zaznaczenie, więc przycisk nadal pozwala wysłać ponownie
    assert page.local_pane.selected_paths() == [str(hello)]
    assert page.upload_btn.isEnabled() is True

    # katalog z podkatalogami i pustym folderem
    site = local / "site"
    (site / "sub").mkdir(parents=True)
    (site / "empty").mkdir()
    (site / "sub" / "page.html").write_text("<p>site</p>", encoding="utf-8")
    page.upload_paths([str(site)])
    wait_queue(page)
    assert (www / "site" / "sub" / "page.html").read_text(encoding="utf-8") == "<p>site</p>"
    assert (www / "site" / "empty").is_dir()
    assert "site" in names_of(page.remote_pane)

    # konflikt: pomiń istniejące
    hello.write_text("v2", encoding="utf-8")
    gui_env.conflicts.append("skip")
    page.upload_paths([str(hello)])
    wait_queue(page)
    assert (www / "hello.txt").read_text(encoding="utf-8") == "v1"

    # konflikt: nadpisz
    gui_env.conflicts.append("overwrite")
    page.upload_paths([str(hello)])
    wait_queue(page)
    assert (www / "hello.txt").read_text(encoding="utf-8") == "v2"

    # konflikt: anuluj
    hello.write_text("v3", encoding="utf-8")
    gui_env.conflicts.append(None)
    page.upload_paths([str(hello)])
    pump(0.15)
    assert (www / "hello.txt").read_text(encoding="utf-8") == "v2"
    assert not page.transfers.has_active()

    # pobieranie pojedynczego pliku (dwuklik / przycisk)
    page.refresh_remote()
    wait_remote(page)
    page.remote_pane.select_paths(["/var/www/index.html"])
    assert page.download_btn.isEnabled()
    page.download_selected()
    wait_queue(page)
    assert (local / "index.html").read_text(encoding="utf-8") == "<h1>Hello</h1>"
    assert "index.html" in names_of(page.local_pane)

    # pobieranie z nadpisaniem istniejącego pliku
    with page.core.sftp.open("/var/www/index.html", "w") as fh:
        fh.write("REMOTE NEW")
    page.refresh_remote()
    wait_remote(page)
    page.remote_pane.select_paths(["/var/www/index.html"])
    gui_env.conflicts.append("overwrite")
    page.download_selected()
    wait_queue(page)
    assert (local / "index.html").read_text(encoding="utf-8") == "REMOTE NEW"

    # pobieranie katalogu z zawartością
    page.refresh_remote()
    wait_remote(page)
    page.remote_pane.select_paths(["/var/www/assets"])
    page.download_selected()
    wait_queue(page)
    assert (local / "assets" / "logo.png").read_bytes().startswith(b"\x89PNG")
    assert (local / "assets" / "app.js").read_text(encoding="utf-8") == "console.log('ok');"
    assert "assets" in names_of(page.local_pane)

    # błędny transfer trafia do kolejki jako błąd (bez wyjątku w UI)
    problem_id = page.transfers.add_download("/var/www/nie-ma.txt", str(local / "x.txt"), 5)
    assert wait_until(lambda: page.transfers.get(problem_id).status == "error")
    task = page.transfers.get(problem_id)
    assert task.error
    assert page.transfer_panel.isVisible()
    page.transfers.remove(problem_id)
    assert wait_until(lambda: problem_id not in page.transfers.task_ids())

    # drag & drop: plik z zewnątrz na panel zdalny
    drop_file = local / "drop.txt"
    drop_file.write_text("drop", encoding="utf-8")
    page.handle_drop("remote", {"kind": "external", "paths": [str(drop_file)]})
    wait_queue(page)
    assert (www / "drop.txt").read_text(encoding="utf-8") == "drop"
    assert "drop.txt" in names_of(page.remote_pane)

    # drag & drop: plik zdalny na panel lokalny
    gui_env.conflicts.append("overwrite")
    page.handle_drop(
        "local",
        {"kind": "internal", "side": "remote", "items": [{"path": "/var/www/drop.txt", "is_dir": False, "size": 4}]},
    )
    wait_queue(page)
    assert (local / "drop.txt").read_text(encoding="utf-8") == "drop"

    # drag & drop: plik lokalny na panel zdalny (uchwyt MIME)
    local_other = local / "drag.txt"
    local_other.write_text("drag", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(local_other)])
    model = page.local_pane.model
    drag_row = next(r for r in range(model.rowCount()) if model.entry_at(r).name == "drag.txt")
    mime = model.mimeData([model.index(drag_row, 0)])
    assert page.remote_pane._can_drop(mime)
    page.remote_pane._perform_drop(mime)
    wait_queue(page)
    assert (www / "drag.txt").read_text(encoding="utf-8") == "drag"

    assert gui_env.errors == []


def test_terminal_emulator_and_ssh_shell(gui_env):
    page = gui_env.page
    term_page = page.terminal_page
    widget = term_page.terminal

    page.view_seg.set_value("terminal")
    page._switch_view("terminal")
    assert wait_until(lambda: term_page.engine is not None, 5.0)
    assert wait_until(lambda: any("tester@vps-pilot" in line for line in widget.screen.display), 6.0), "\n".join(widget.screen.display)

    pump(0.15)
    widget.setFocus()
    QTest.keyClicks(widget, "whoami")
    QTest.keyClick(widget, Qt.Key_Return)
    assert wait_until(lambda: any(line.strip() == "tester" for line in widget.screen.display), 6.0), "\n".join(widget.screen.display)

    # kolorowy prompt (ANSI) jest renderowany w buforze
    colored = False
    for row in range(widget.screen.lines):
        for col in range(widget.screen.columns):
            ch = widget.screen.buffer[row].get(col)
            if ch is not None and ch.fg not in ("default", None):
                colored = True
                break
        if colored:
            break
    assert colored

    # przełączenie z powrotem na pliki nie ubija terminala
    page.view_seg.set_value("files")
    page._switch_view("files")
    assert page.stack.currentIndex() == 0
    assert term_page.engine is not None

    # niezależny emulator: zaznaczanie, kopiowanie, klawisze specjalne
    w = __import__("vpspilot.widgets.terminal", fromlist=["TerminalWidget"]).TerminalWidget()
    w.resize(720, 420)
    w.show()
    pump(0.05)
    w.feed(b"hello world\r\nsecond line")
    pump(0.05)
    w._sel_start = (0, 0)
    w._sel_end = (0, 5)
    assert w.selected_text() == "hello"
    assert w.copy_selection() is True
    assert QApplication.clipboard().text() == "hello"
    emitted: list[bytes] = []
    w.inputBytes.connect(emitted.append)
    QTest.keyClick(w, Qt.Key_Left)
    assert emitted and emitted[-1] == b"\x1b[D"
    QTest.keyClick(w, Qt.Key_C, Qt.ControlModifier)
    assert emitted[-1] == b"\x03"
    w.close()
    w.deleteLater()
    assert gui_env.errors == []
