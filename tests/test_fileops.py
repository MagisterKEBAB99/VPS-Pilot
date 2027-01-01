"""Testy kopiowania, przenoszenia, wycinania/wklejania i drag & drop."""

from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, QMimeData, Qt

from tests.util import pump, wait_queue, wait_remote, wait_until
from vpspilot.fileops import FileOperationJob
from vpspilot.models import FileEntry
from vpspilot.widgets.filepane import MIME_TYPE


def wait_fileop(page, timeout: float = 12.0) -> None:
    assert wait_until(lambda: page._fileop_job is None, timeout), "Operacja plikowa nie zakończyła się na czas"
    pump(0.3)
    if page.connected and page.remote_path is not None:
        wait_remote(page, timeout)


def test_local_clipboard_copy_cut_paste(gui_env):
    page = gui_env.page
    local = gui_env.local
    src = local / "lokalny.txt"
    toasts: list[tuple[str, str]] = []
    page.toast.connect(lambda text, kind: toasts.append((text, kind)))

    # kopiowanie w tym samym katalogu -> automatyczna nazwa „(kopia)”
    page.local_pane.select_paths([str(src)])
    page.copy_selection("local")
    assert page._clipboard is not None and page._clipboard["mode"] == "copy"
    assert page.local_pane.model._cut_paths == set()
    assert any("Skopiowano do schowka" in text for text, _kind in toasts)

    page.paste_clipboard("local")
    wait_fileop(page)
    assert (local / "lokalny (kopia).txt").read_text(encoding="utf-8") == "lokalny plik"
    assert src.exists() and page._clipboard is not None

    # druga kopia dostaje „(kopia 2)”
    page.paste_clipboard("local")
    wait_fileop(page)
    assert (local / "lokalny (kopia 2).txt").exists()

    # wycięcie i przeniesienie do podkatalogu
    sub = local / "podkatalog"
    sub.mkdir()
    page.refresh_local()
    page.local_pane.select_paths([str(src)])
    page.cut_selection("local")
    assert page._clipboard is not None and page._clipboard["mode"] == "cut"
    assert page.local_pane.model._cut_paths == {str(src)}
    assert page.remote_pane.model._cut_paths == set()
    assert any("Przygotowano do przeniesienia" in text for text, _kind in toasts)

    page.navigate_local(str(sub), silent=True)
    page.paste_clipboard("local")
    wait_fileop(page)
    assert not src.exists()
    assert (sub / "lokalny.txt").read_text(encoding="utf-8") == "lokalny plik"
    # po przeniesieniu schowek i podświetlenie wyciętych są czyszczone
    assert page._clipboard is None
    assert page.local_pane.model._cut_paths == set()
    assert any("Przeniesiono" in text and kind == "success" for text, kind in toasts)


def test_remote_clipboard_copy_cut_paste(gui_env):
    page = gui_env.page
    www = gui_env.www

    # kopiowanie pliku w obrębie serwera do podkatalogu
    page.remote_pane.select_paths(["/var/www/style.css"])
    page.copy_selection("remote")
    assert page.remote_pane.model._cut_paths == set()
    page.navigate_remote("/var/www/assets")
    wait_remote(page)
    page.paste_clipboard("remote")
    wait_fileop(page)
    assert (www / "assets" / "style.css").read_text(encoding="utf-8") == "body { color: red; }"
    assert (www / "style.css").exists()

    # wycięcie pliku i przeniesienie do katalogu nadrzędnego
    page.remote_pane.select_paths(["/var/www/assets/logo.png"])
    page.cut_selection("remote")
    assert page.remote_pane.model._cut_paths == {"/var/www/assets/logo.png"}
    page.navigate_remote("/var/www")
    wait_remote(page)
    page.paste_clipboard("remote")
    wait_fileop(page)
    assert (www / "logo.png").is_file() and not (www / "assets" / "logo.png").exists()
    assert page._clipboard is None
    assert page.remote_pane.model._cut_paths == set()


def test_clipboard_cross_side_copy_and_move(gui_env):
    page = gui_env.page
    local = gui_env.local
    www = gui_env.www

    # kopiowanie lokalny -> serwer (kolejka transferów)
    upload = local / "do_wyslania.txt"
    upload.write_text("z lokalnego", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(upload)])
    page.copy_selection("local")
    page.navigate_remote("/var/www/assets")
    wait_remote(page)
    page.paste_clipboard("remote")
    wait_queue(page)
    assert (www / "assets" / "do_wyslania.txt").read_text(encoding="utf-8") == "z lokalnego"
    assert upload.exists() and page._clipboard is not None

    # wycięcie na serwerze i wklejenie lokalnie (przeniesienie w tle)
    page.remote_pane.select_paths(["/var/www/assets/app.js"])
    page.cut_selection("remote")
    page.paste_clipboard("local")
    wait_fileop(page)
    assert (local / "app.js").read_text(encoding="utf-8") == "console.log('ok');"
    assert not (www / "assets" / "app.js").exists()
    assert page._clipboard is None

    # kopiowanie w drugą stronę: serwer -> komputer (kolejka pobierania)
    page.navigate_remote("/var/www")
    wait_remote(page)
    page.remote_pane.select_paths(["/var/www/index.html"])
    page.copy_selection("remote")
    page.local_pane.select_paths([])
    page.paste_clipboard("local")
    wait_queue(page)
    assert (local / "index.html").read_text(encoding="utf-8") == "<h1>Hello</h1>"
    assert (www / "index.html").exists()


def test_drag_and_drop_move_copy_and_target_folder(gui_env):
    page = gui_env.page
    local = gui_env.local
    www = gui_env.www

    # panel lokalny: upuszczenie na własny panel = przeniesienie do folderu docelowego
    target = local / "cel"
    target.mkdir()
    drag_file = local / "przeciagnij.txt"
    drag_file.write_text("dnd", encoding="utf-8")
    page.refresh_local()
    page.handle_drop(
        "local",
        {
            "kind": "internal", "side": "local", "action": "move",
            "items": [{"path": str(drag_file), "name": "drag.txt", "is_dir": False, "size": 3}],
            "target_dir": str(target),
        },
    )
    wait_fileop(page)
    assert (target / "drag.txt").read_text(encoding="utf-8") == "dnd"
    assert not drag_file.exists()

    # upuszczenie pliku z komputera na folder w panelu zdalnym -> wysyłka do tego folderu
    drop_file = local / "drop.txt"
    drop_file.write_text("drop", encoding="utf-8")
    page.handle_drop("remote", {"kind": "external", "paths": [str(drop_file)], "target_dir": "/var/www/assets"})
    wait_queue(page)
    assert (www / "assets" / "drop.txt").read_text(encoding="utf-8") == "drop"

    # przeniesienie zdalnego pliku na folder lokalny (upuszczenie z Shift) = job w tle
    page.navigate_remote("/var/www/assets")
    wait_remote(page)
    page.handle_drop(
        "local",
        {
            "kind": "internal", "side": "remote", "action": "move",
            "items": [{"path": "/var/www/assets/drop.txt", "name": "drop.txt", "is_dir": False, "size": 4}],
            "target_dir": str(target),
        },
    )
    wait_fileop(page)
    assert (target / "drop.txt").read_text(encoding="utf-8") == "drop"
    assert not (www / "assets" / "drop.txt").exists()

    # domyślna akcja: ten sam panel = przeniesienie, drugi panel = kopiowanie
    mime = QMimeData()
    mime.setData(
        MIME_TYPE,
        QByteArray(json.dumps({"session": page.session_id, "side": "local", "items": [{"path": "x"}]}).encode("utf-8")),
    )
    assert page.local_pane._default_drop_action(mime) == Qt.MoveAction
    assert page.remote_pane._default_drop_action(mime) == Qt.CopyAction
    assert page.local_pane._can_drop(mime)
    assert page.remote_pane._can_drop(mime)

    # upuszczenie na folder w tym samym panelu przekazuje action i target_dir
    received: list[dict] = []
    page.local_pane.dropReceived.connect(received.append)
    folder_entry = FileEntry(name="cel", path=str(target), is_dir=True, size=0)
    page.local_pane._perform_drop(mime, Qt.MoveAction, folder_entry)
    assert received and received[-1]["action"] == "move" and received[-1]["target_dir"] == str(target)

    # zrzut z Ctrl (kopiowanie) między panelami
    assert page.remote_pane._can_drop(mime)
    model = page.local_pane.table.model()
    assert bool(model.supportedDragActions() & Qt.MoveAction)
    assert bool(model.supportedDragActions() & Qt.CopyAction)


def test_fileop_conflicts_and_folder_into_itself(gui_env):
    page = gui_env.page
    local = gui_env.local
    src = local / "konflikt.txt"
    src.write_text("nowa wersja", encoding="utf-8")
    dest = local / "katalog_cel"
    dest.mkdir()
    (dest / "konflikt.txt").write_text("stara wersja", encoding="utf-8")
    page.refresh_local()
    page.local_pane.select_paths([str(src)])
    page.copy_selection("local")
    page.navigate_local(str(dest), silent=True)

    # Pomiń istniejące -> plik docelowy zostaje bez zmian, job nie startuje
    gui_env.conflicts.append("skip")
    page.paste_clipboard("local")
    assert page._fileop_job is None
    assert (dest / "konflikt.txt").read_text(encoding="utf-8") == "stara wersja"

    # Nadpisz wszystkie -> plik docelowy zostaje zastąpiony
    gui_env.conflicts.append("overwrite")
    page.paste_clipboard("local")
    wait_fileop(page)
    assert (dest / "konflikt.txt").read_text(encoding="utf-8") == "nowa wersja"
    assert src.exists()

    # kopiowanie folderu do jego własnego wnętrza jest blokowane
    folder = local / "folder_zrodlowy"
    folder.mkdir()
    (folder / "plik.txt").write_text("x", encoding="utf-8")
    page.navigate_local(str(local), silent=True)
    page.local_pane.select_paths([str(folder)])
    page.copy_selection("local")
    page.navigate_local(str(folder), silent=True)
    toasts: list[tuple[str, str]] = []
    page.toast.connect(lambda text, kind: toasts.append((text, kind)))
    page.paste_clipboard("local")
    assert page._fileop_job is None
    assert not (folder / "folder_zrodlowy").exists()
    assert any("własnego wnętrza" in text for text, _kind in toasts)


def test_fileop_job_cancel_and_queue_guard(gui_env, tmp_path):
    page = gui_env.page
    # job anulowany przed startem niczego nie kopiuje
    src = tmp_path / "zrodlo.txt"
    src.write_text("dane", encoding="utf-8")
    dst = tmp_path / "cel"
    dst.mkdir()
    job = FileOperationJob(
        "copy", "local", "local", str(dst),
        [{"path": str(src), "name": "zrodlo.txt", "is_dir": False, "size": 4}],
    )
    job.cancel()

    # uruchomienie w wątku bez QObject-owego pętli zdarzeń: czekamy na wynik przez kolejkę
    results: list = []
    job.finished.connect(results.append)
    job.start()
    assert wait_until(lambda: bool(results), 5.0)
    assert results[0]["cancelled"] is True and results[0]["items_done"] == 0
    pump(0.1)
    assert not (dst / "zrodlo.txt").exists()

    # drugi job w trakcie -> _start_fileop odmawia i pokazuje toast
    page._fileop_job = object()  # symulacja trwającej operacji
    toasts: list[tuple[str, str]] = []
    page.toast.connect(lambda text, kind: toasts.append((text, kind)))
    started = page._start_fileop(
        "local", "local",
        [{"path": str(src), "name": "zrodlo.txt", "is_dir": False, "size": 4}],
        str(dst), "copy",
    )
    assert started is False
    assert any("Trwa już kopiowanie" in text for text, _kind in toasts)
    page._fileop_job = None
