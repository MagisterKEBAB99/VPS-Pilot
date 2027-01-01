"""Testy obsługi Windows: katalogi danych, lokalne lokalizacje, edytory i ścieżki."""

from __future__ import annotations

from types import SimpleNamespace

from vpspilot import config as config_module
from vpspilot import editors as editor_module
from vpspilot import localfs as localfs_module
from vpspilot.editors import build_command, detect_editors, parse_custom_command


def test_windows_config_and_cache_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module.os, "name", "nt")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.delenv("VPS_PILOT_CONFIG_DIR", raising=False)
    monkeypatch.delenv("VPS_PILOT_CACHE_DIR", raising=False)
    assert config_module.config_dir() == tmp_path / "Roaming" / "vps-pilot"
    assert config_module.cache_dir() == tmp_path / "Local" / "vps-pilot" / "cache"

    # jawne nadpisanie środowiskiem ma pierwszeństwo
    monkeypatch.setenv("VPS_PILOT_CONFIG_DIR", str(tmp_path / "custom-cfg"))
    monkeypatch.setenv("VPS_PILOT_CACHE_DIR", str(tmp_path / "custom-cache"))
    assert config_module.config_dir() == tmp_path / "custom-cfg"
    assert config_module.cache_dir() == tmp_path / "custom-cache"


def test_windows_local_roots_include_user_folders_and_drives(tmp_path, monkeypatch):
    home = tmp_path / "user"
    (home / "Desktop").mkdir(parents=True)
    (home / "Documents").mkdir()
    (home / "Downloads").mkdir()
    monkeypatch.setattr(localfs_module.os, "name", "nt")
    monkeypatch.setattr(localfs_module.os.path, "expanduser", lambda p: str(home) if p == "~" else p)
    roots = localfs_module.local_roots()
    labels = [label for label, _path, _icon in roots]
    assert labels[:4] == ["Katalog domowy", "Pulpit", "Dokumenty", "Pobrane"]
    assert [icon for _label, _path, icon in roots[:4]] == ["home", "folder", "folder", "folder"]
    assert any(label.startswith("Dysk ") for label in labels)


def test_windows_editors_and_commands(monkeypatch):
    code_exe = r"C:\Users\me\AppData\Local\Programs\Microsoft VS Code\Code.exe"
    notepad = r"C:\Windows\System32\notepad.exe"
    vim = r"C:\Program Files\Vim\vim.exe"
    wt = r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\wt.exe"
    fake = {"notepad": notepad, "vim": vim, "wt": wt}
    monkeypatch.setattr(editor_module, "_is_windows", lambda: True)
    monkeypatch.setattr(editor_module, "_which", lambda name: fake.get(name))
    monkeypatch.setattr(editor_module, "_windows_editor_path", lambda exe: code_exe if exe == "code" else None)

    specs = detect_editors(None)
    assert [s.name for s in specs] == ["Visual Studio Code", "Notatnik", "Vim"]

    cmd, err = build_command(specs[0], r"C:\Temp\plik.txt")
    assert err is None and cmd == [code_exe, r"C:\Temp\plik.txt"]

    # edytor TUI na Windows startuje w Windows Terminal, gdy jest dostępny
    cmd, err = build_command(specs[2], r"C:\Temp\plik.txt")
    assert err is None and cmd == [wt, "new-tab", "--", vim, r"C:\Temp\plik.txt"]

    # bez Windows Terminala awaryjnie nowe okno konsoli przez cmd /c start
    monkeypatch.setattr(editor_module, "_which", lambda name: fake.get(name) if name != "wt" else None)
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
    cmd, err = build_command(specs[2], r"C:\Temp\plik.txt")
    assert err is None and cmd == [r"C:\Windows\System32\cmd.exe", "/c", "start", "", vim, r"C:\Temp\plik.txt"]

    # polecenie własne z cytowaną ścieżką zawierającą spacje i backslashe
    monkeypatch.setattr(editor_module, "_is_executable", lambda token: True)
    spec, err = parse_custom_command(r'"C:\Program Files\Notepad++\notepad++.exe" -multiInst')
    assert err is None and spec is not None
    assert spec.argv == (r"C:\Program Files\Notepad++\notepad++.exe", "-multiInst")
    assert spec.name == "notepad++.exe" and spec.custom and not spec.tui


def test_windows_spawn_wraps_batch_files(monkeypatch):
    calls = []
    monkeypatch.setattr(editor_module, "_is_windows", lambda: True)
    monkeypatch.setattr(
        editor_module.subprocess,
        "Popen",
        lambda cmd, **kwargs: calls.append((cmd, kwargs)) or SimpleNamespace(),
    )
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
    err = editor_module._spawn([r"C:\Tools\code.cmd", r"C:\Temp\plik.txt"], None)
    assert err == ""
    assert calls[0][0] == [r"C:\Windows\System32\cmd.exe", "/c", r"C:\Tools\code.cmd", r"C:\Temp\plik.txt"]
    assert calls[0][1]["creationflags"] == getattr(editor_module.subprocess, "DETACHED_PROCESS", 0)
