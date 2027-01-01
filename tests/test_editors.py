"""Testy funkcji „Otwórz w…” (edytory, menu, auto-upload plików zdalnych)."""

from __future__ import annotations

import sys
from types import SimpleNamespace

from PySide6.QtWidgets import QMenu

from tests.util import pump, wait_remote, wait_until
from vpspilot import editors as editor_module
from vpspilot.config import ConnectionStore
from vpspilot.editors import EditorSpec, build_command, detect_editors, parse_custom_command
from vpspilot.models import FileEntry


def test_detect_editors_lists_dolphin_like_editors(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(editor_module, "_is_windows", lambda: False)
    fake = {
        "kate": "/usr/bin/kate",
        "code": "/usr/bin/code",
        "kwrite": "/usr/bin/kwrite",
        "micro": "/usr/bin/micro",
        "vim": "/usr/bin/vim",
        "konsole": "/usr/bin/konsole",
    }
    monkeypatch.setattr(editor_module, "_which", lambda name: fake.get(name))
    store = ConnectionStore(tmp_path / "cfg")
    specs = detect_editors(store)
    assert [s.name for s in specs] == ["Kate", "Code - OSS", "KWrite", "Micro", "Vim"]
    assert [s.tui for s in specs] == [False, False, False, True, True]

    # Vim/Micro są uruchamiane w emulatorze terminala (jak w Dolphinie)
    cmd, err = build_command(specs[4], "/tmp/plik.txt")
    assert err is None
    assert cmd == ["/usr/bin/konsole", "-e", "/usr/bin/vim", "/tmp/plik.txt"]
    cmd, err = build_command(specs[0], "/tmp/plik.txt")
    assert err is None and cmd == ["/usr/bin/kate", "/tmp/plik.txt"]

    # bez terminala edytory TUI znikają z listy, GUI zostaje
    monkeypatch.setattr(editor_module, "find_terminal", lambda: None)
    specs_no_term = detect_editors(store)
    assert [s.name for s in specs_no_term] == ["Kate", "Code - OSS", "KWrite"]
    cmd, err = build_command(EditorSpec("Vim", ("/usr/bin/vim",), tui=True), "/tmp/x")
    assert cmd is None and "terminala" in (err or "")


def test_custom_program_parsing_and_persistence(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(editor_module, "_is_windows", lambda: False)
    fake = {"gedit": "/usr/bin/gedit", "vim": "/usr/bin/vim", "konsole": "/usr/bin/konsole"}
    monkeypatch.setattr(editor_module, "_which", lambda name: fake.get(name))

    spec, err = parse_custom_command("")
    assert spec is None and err
    spec, err = parse_custom_command("nie-ma-takiego-programu")
    assert spec is None and "Nie znaleziono" in (err or "")

    spec, err = parse_custom_command("gedit --new-window")
    assert err is None and spec is not None
    assert spec.name == "gedit" and spec.argv == ("gedit", "--new-window") and spec.custom and not spec.tui

    spec_vim, err = parse_custom_command("vim -u NONE")
    assert err is None and spec_vim is not None and spec_vim.tui
    cmd, err = build_command(spec_vim, "/tmp/plik.txt")
    assert err is None and cmd == ["/usr/bin/konsole", "-e", "vim", "-u", "NONE", "/tmp/plik.txt"]

    store = ConnectionStore(tmp_path / "cfg2")
    # „Inny program…” zapisuje polecenie w ustawieniach i pojawia się w kolejnych menu
    import vpspilot.widgets.dialogs as dialogs_module

    monkeypatch.setattr(dialogs_module, "ask_text", lambda *a, **k: "gedit --new-window")
    dummy = SimpleNamespace(_store=store)
    chosen = editor_module.EditorController.choose_custom_editor(dummy, None)
    assert chosen is not None and chosen.name == "gedit"
    assert store.get_setting("custom_editors") == ["gedit --new-window"]
    names = [s.name for s in detect_editors(store)]
    assert names[-1] == "gedit"


def test_open_with_menu_and_local_editor(gui_env, tmp_path, monkeypatch):
    page = gui_env.page
    local_file = gui_env.local / "notatka.txt"
    local_file.write_text("abc", encoding="utf-8")
    marker = local_file.with_name(local_file.name + ".opened")
    script = tmp_path / "fake_editor.py"
    script.write_text(
        "import sys, pathlib\n"
        "p = pathlib.Path(sys.argv[1])\n"
        "pathlib.Path(str(p) + '.opened').write_text('ok', encoding='utf-8')\n",
        encoding="utf-8",
    )
    kate = EditorSpec("Kate", (sys.executable, str(script)), icon_theme="kate")
    kwrite = EditorSpec("KWrite", (sys.executable, str(script)))
    monkeypatch.setattr(editor_module, "detect_editors", lambda store=None: [kate, kwrite])

    menu = QMenu()
    entry = FileEntry(name=local_file.name, path=str(local_file), is_dir=False, size=3)
    page._add_open_with_actions(menu, "local", entry)
    actions = menu.actions()
    assert [a.text() for a in actions][:2] == ["Otwórz w: Kate", "Otwórz w"]
    submenu = actions[1].menu()
    assert submenu is not None
    labels = [a.text() for a in submenu.actions() if not a.isSeparator()]
    assert labels == ["Kate", "KWrite", "Inny program…"]

    # wybór „KWrite” uruchamia program z plikiem jako argumentem
    kwrite_action = next(a for a in submenu.actions() if a.text() == "KWrite")
    kwrite_action.trigger()
    assert wait_until(marker.exists, 5.0)
    assert marker.read_text(encoding="utf-8") == "ok"

    # katalog nie dostaje „Otwórz w”
    menu2 = QMenu()
    page._add_open_with_actions(menu2, "local", FileEntry(name="folder", path=str(gui_env.local), is_dir=True))
    assert menu2.actions() == []


def test_remote_edit_auto_uploads_changes(qapp, tmp_path, monkeypatch):
    from tests.test_responsiveness import cleanup, make_page
    from vpspilot.widgets import session as session_module

    errors: list = []
    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setenv("VPS_PILOT_CACHE_DIR", str(tmp_path / "cache"))
    server, page = make_page(tmp_path, "editor", list_delay=0.02, exec_mode="reject", single_sftp=True)
    try:
        page.connect_session()
        assert wait_until(lambda: not page.remote_pane.is_loading(), 5.0)
        remote_file = tmp_path / "srv_editor" / "var" / "www" / "notatka.txt"
        remote_file.write_text("wersja 1", encoding="utf-8")
        page.refresh_remote()
        wait_remote(page)

        script = tmp_path / "edit_once.py"
        script.write_text(
            "import sys, pathlib\n"
            "p = pathlib.Path(sys.argv[1])\n"
            "p.write_text(p.read_text(encoding='utf-8') + ' + edycja', encoding='utf-8')\n",
            encoding="utf-8",
        )
        spec = EditorSpec("FakeEdit", (sys.executable, str(script)))
        toasts: list[tuple[str, str]] = []
        page.toast.connect(lambda text, kind: toasts.append((text, kind)))
        assert page.editors is not None

        page.editors.open_remote(spec, "/var/www/notatka.txt", 8)
        # pobranie do katalogu roboczego, edycja i automatyczny upload po wykryciu zapisu
        assert wait_until(lambda: remote_file.read_text(encoding="utf-8") == "wersja 1 + edycja", 12.0), (
            [(t.status, t.error) for t in (page.transfers.get(tid) for tid in page.transfers.task_ids())],
            toasts,
        )
        pump(0.35)
        assert any("Zapisano zmiany na serwerze" in text and kind == "success" for text, kind in toasts)
        state = page.editors._states["/var/www/notatka.txt"]
        assert state["local_path"].startswith(str(tmp_path / "cache"))
        assert remote_file.read_text(encoding="utf-8") == "wersja 1 + edycja"

        # kolejny zapis w tym samym pliku roboczym też jest wysyłany
        import pathlib

        pathlib.Path(state["local_path"]).write_text("wersja 3", encoding="utf-8")
        assert wait_until(lambda: remote_file.read_text(encoding="utf-8") == "wersja 3", 8.0)
        pump(0.35)
        assert errors == []
        statuses = {page.transfers.get(tid).status for tid in page.transfers.task_ids()}
        assert statuses == {"done"}
    finally:
        cleanup(page, server)
    # katalog roboczy sesji jest sprzątany przy zamykaniu
    cache_dir = tmp_path / "cache" / "edit"
    pump(0.05)
    assert not any(cache_dir.glob("*/*")) if cache_dir.exists() else True
