"""„Otwórz w…” — uruchamianie plików w edytorach i auto-upload z edycji zdalnej.

Dla plików lokalnych edytor dostaje ścieżkę lokalną. Dla plików zdalnych plik
jest pobierany do katalogu roboczego w ``~/.cache/vps-pilot/edit``, otwierany
w wybranym edytorze, a każdy zapis (zmiana zawartości) jest automatycznie
wysyłany z powrotem na serwer przez kolejkę transferów (atomowa podmiana).
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import shlex
import shutil
import subprocess
import threading
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QIcon

from .config import cache_dir
from .formatting import friendly_fs_error
from .icons import ACCENT, icon as make_icon
from .sshcore import VpsError

EDIT_CHUNK_SIZE = 64 * 1024
POLL_INTERVAL_MS = 700

# Emulatory terminala do edytorów TUI (Micro, Vim, Neovim) — jak w Dolphinie.
_TERMINALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("konsole", ("-e",)),
    ("alacritty", ("-e",)),
    ("kitty", ()),
    ("foot", ()),
    ("wezterm", ("start", "--")),
    ("xterm", ("-e",)),
    ("gnome-terminal", ("--",)),
    ("xfce4-terminal", ("-x",)),
    ("x-terminal-emulator", ("-e",)),
)

# Kolejność jak w menu Dolphin: Kate, Code - OSS, KWrite, Micro, Vim (+ przydatne dodatki).
_KNOWN_EDITORS: tuple[tuple[str, str, bool, str], ...] = (
    ("Kate", "kate", False, "kate"),
    ("Code - OSS", "code", False, "vscode"),
    ("VSCodium", "codium", False, "vscodium"),
    ("KWrite", "kwrite", False, "kwrite"),
    ("Gedit", "gedit", False, "org.gnome.gedit"),
    ("GNOME Text Editor", "gnome-text-editor", False, "org.gnome.TextEditor"),
    ("Mousepad", "mousepad", False, "accessories-text-editor"),
    ("Micro", "micro", True, "micro"),
    ("Vim", "vim", True, "vim"),
    ("Neovim", "nvim", True, "nvim"),
)

# Edytory rozpoznawane na Windows (kolejność = kolejność w menu „Otwórz w”).
_WINDOWS_EDITORS: tuple[tuple[str, str, bool, str], ...] = (
    ("Visual Studio Code", "code", False, "vscode"),
    ("VSCodium", "codium", False, "vscodium"),
    ("Notepad++", "notepad++", False, None),
    ("Sublime Text", "sublime_text", False, None),
    ("Notatnik", "notepad", False, None),
    ("Micro", "micro", True, "micro"),
    ("Vim", "vim", True, "vim"),
    ("Neovim", "nvim", True, "nvim"),
)

# Typowe lokalizacje instalacji programów na Windows (gdy nie ma ich w PATH).
_WINDOWS_EDITOR_PATHS: dict[str, tuple[str, ...]] = {
    "code": (
        r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
        r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
        r"%PROGRAMFILES(X86)%\Microsoft VS Code\Code.exe",
    ),
    "codium": (
        r"%LOCALAPPDATA%\Programs\VSCodium\VSCodium.exe",
        r"%PROGRAMFILES%\VSCodium\VSCodium.exe",
    ),
    "notepad++": (
        r"%PROGRAMFILES%\Notepad++\notepad++.exe",
        r"%PROGRAMFILES(X86)%\Notepad++\notepad++.exe",
    ),
    "sublime_text": (
        r"%PROGRAMFILES%\Sublime Text\sublime_text.exe",
        r"%PROGRAMFILES%\Sublime Text 3\sublime_text.exe",
        r"%PROGRAMFILES(X86)%\Sublime Text\sublime_text.exe",
    ),
}
_TUI_NAMES = {"vim", "nvim", "vi", "micro", "nano", "hx", "helix"}


def _is_windows() -> bool:
    return os.name == "nt"


def _windows_editor_path(exe: str) -> str | None:
    """Szuka programu w typowych katalogach instalacji na Windows."""
    if not _is_windows():
        return None
    for template in _WINDOWS_EDITOR_PATHS.get(exe.lower(), ()):
        candidate = os.path.expandvars(template)
        if "%" not in candidate and os.path.isfile(candidate):
            return candidate
    return None


@dataclass(frozen=True)
class EditorSpec:
    name: str
    argv: tuple[str, ...]
    tui: bool = False
    icon_theme: str | None = None
    custom: bool = False


# ---------------------------------------------------------------------------
# Wykrywanie edytorów
# ---------------------------------------------------------------------------

def _which(name: str) -> str | None:
    return shutil.which(name)


def find_terminal() -> list[str] | None:
    """Zwraca polecenie emulatora terminala (z argumentem wykonania), jeśli jest dostępny."""
    for name, args in _TERMINALS:
        path = _which(name)
        if path:
            return [path, *args]
    if _is_windows():
        # Windows Terminal, a gdy go brak — nowe okno konsoli przez cmd /c start.
        wt = _which("wt")
        if wt:
            return [wt, "new-tab", "--"]
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/c", "start", ""]
    return None


def _is_executable(token: str) -> bool:
    if os.sep in token or (os.altsep and os.altsep in token) or (os.name == "nt" and ":" in token):
        return os.path.isfile(token) and (os.access(token, os.X_OK) or os.name == "nt")
    return _which(token) is not None


def parse_custom_command(text: str) -> tuple[EditorSpec | None, str | None]:
    """Parsuje polecenie użytkownika; zwraca (spec, komunikat_błędu)."""
    raw = (text or "").strip()
    if not raw:
        return None, "Podaj nazwę programu lub pełną ścieżkę (np. gedit, mousepad)."
    try:
        if _is_windows():
            # posix=False zachowuje backslashe w ścieżkach Windows; zdejmujemy cudzysłowy.
            parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in shlex.split(raw, posix=False)]
        else:
            parts = shlex.split(raw, posix=True)
    except ValueError as exc:
        return None, f"Nieprawidłowe polecenie: {exc}"
    if not parts:
        return None, "Podaj nazwę programu."
    exe = parts[0]
    if not _is_executable(exe):
        return None, f"Nie znaleziono programu „{exe}” w PATH."
    base = os.path.basename(exe)
    stem = os.path.splitext(base)[0].lower()
    tui = stem in _TUI_NAMES
    return EditorSpec(name=base or exe, argv=tuple(parts), tui=tui, icon_theme=None, custom=True), None


def detect_editors(store=None) -> list[EditorSpec]:
    """Lista dostępnych edytorów: znane programy z PATH + zapisane programy własne."""
    terminal = find_terminal()
    editors: list[EditorSpec] = []
    seen_paths: set[str] = set()
    known = _WINDOWS_EDITORS if _is_windows() else _KNOWN_EDITORS
    for name, exe, tui, icon_theme in known:
        if tui and terminal is None:
            continue
        path = _which(exe) or _windows_editor_path(exe)
        if not path:
            continue
        real = os.path.normcase(os.path.realpath(path))
        if real in seen_paths:
            continue
        seen_paths.add(real)
        editors.append(EditorSpec(name=name, argv=(path,), tui=tui, icon_theme=icon_theme))
    if store is not None:
        for raw in store.get_setting("custom_editors", []) or []:
            spec, err = parse_custom_command(str(raw))
            if spec is None or err:
                continue
            if any(tuple(e.argv) == tuple(spec.argv) for e in editors):
                continue
            editors.append(spec)
    return editors


def editor_icon(spec: EditorSpec) -> QIcon:
    if spec.icon_theme:
        for theme_name in (spec.icon_theme, "accessories-text-editor"):
            ic = QIcon.fromTheme(theme_name)
            if not ic.isNull():
                return ic
    return make_icon("pencil", ACCENT, 15)


def build_command(spec: EditorSpec, path: str) -> tuple[list[str] | None, str | None]:
    """Buduje polecenie uruchomienia edytora dla pliku (opakowuje TUI w terminal)."""
    argv = [str(a) for a in spec.argv]
    if spec.tui:
        terminal = find_terminal()
        if terminal is None:
            return None, (
                "Brak emulatora terminala (np. konsole, alacritty, kitty, xterm) "
                f"potrzebnego do uruchomienia edytora {spec.name}."
            )
        return [*terminal, *argv, str(path)], None
    return [*argv, str(path)], None


def _spawn(cmd: list[str], cwd: str | None) -> str:
    """Uruchamia program w tle; zwraca komunikat błędu lub pusty napis."""
    try:
        kwargs: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "cwd": cwd or None,
            "close_fds": True,
        }
        if _is_windows():
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
            cmd = list(cmd)
            if cmd and cmd[0].lower().endswith((".cmd", ".bat")):
                # Pliki wsadowe (np. code.cmd) trzeba uruchomić przez cmd.exe.
                cmd = [os.environ.get("COMSPEC") or "cmd.exe", "/c", *cmd]
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)
    except OSError as exc:
        return f"Nie udało się uruchomić programu „{cmd[0]}”: {exc}"
    return ""


# ---------------------------------------------------------------------------
# Kontroler edycji (otwieranie + auto-upload)
# ---------------------------------------------------------------------------

class EditorController(QObject):
    toast = Signal(str, str)
    error = Signal(str, str, str)        # tytuł, komunikat, szczegóły
    fetchFinished = Signal(int, str, str)  # token, zdalna ścieżka, błąd

    def __init__(self, core, manager, store, session_id: str, parent: QObject | None = None):
        super().__init__(parent)
        self._core = core
        self._manager = manager
        self._store = store
        self._closing = False
        self._states: dict[str, dict] = {}
        self._uploads: dict[str, tuple[str, str]] = {}
        self._token = 0
        self._work_dir = cache_dir() / "edit" / session_id
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll)
        self.fetchFinished.connect(self._on_fetch_finished)
        self._manager.taskUpdated.connect(self._on_task_updated)

    # -- API -----------------------------------------------------------------
    def available_editors(self) -> list[EditorSpec]:
        return detect_editors(self._store)

    def launch_local(self, spec: EditorSpec, path: str) -> str:
        cmd, err = build_command(spec, path)
        if err or cmd is None:
            return err or "Nie można zbudować polecenia edytora."
        return _spawn(cmd, os.path.dirname(os.path.abspath(path)))

    def open_local(self, spec: EditorSpec, path: str) -> None:
        err = self.launch_local(spec, path)
        if err:
            self.error.emit("Nie udało się otworzyć pliku w edytorze", err, "")
            return
        self.toast.emit(f"Otwarto w {spec.name}: {os.path.basename(path)}", "info")

    def open_remote(self, spec: EditorSpec, remote_path: str, size: int = 0) -> None:
        """Pobiera plik zdalny do katalogu roboczego i otwiera w edytorze (auto-upload)."""
        if self._closing:
            return
        state = self._states.get(remote_path)
        if state is not None:
            if state.get("fetching"):
                self.toast.emit(f"Plik „{posixpath.basename(remote_path)}” jest już pobierany do edycji…", "info")
                return
            if os.path.isfile(state["local_path"]):
                err = self.launch_local(spec, state["local_path"])
                if err:
                    self.error.emit("Nie udało się otworzyć pliku w edytorze", err, "")
                    return
                self.toast.emit(
                    f"Plik „{posixpath.basename(remote_path)}” jest już w edycji — używam tego samego pliku roboczego.",
                    "info",
                )
                return
            self._states.pop(remote_path, None)
        local_path = self._local_path_for(remote_path)
        try:
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
        except OSError as exc:
            self.error.emit("Nie udało się przygotować katalogu roboczego", str(exc), "")
            return
        self._token += 1
        token = self._token
        self._states[remote_path] = {
            "spec": spec,
            "local_path": local_path,
            "fetching": True,
            "fetch_token": token,
            "uploaded_digest": "",
            "last_fp": None,
            "pending_digest": None,
        }
        self.toast.emit(f"Pobieranie do edycji: {posixpath.basename(remote_path)}…", "info")
        thread = threading.Thread(
            target=self._fetch_worker,
            args=(token, remote_path, local_path),
            name="vpspilot-edit-fetch",
            daemon=True,
        )
        thread.start()

    def choose_custom_editor(self, parent) -> EditorSpec | None:
        """Pyta o polecenie programu, zapamiętuje je i zwraca spec edytora."""
        from .widgets.dialogs import ask_text

        def validator(text: str) -> str | None:
            _spec, err = parse_custom_command(text)
            return err

        hint = (
            "Wpisz nazwę programu z PATH lub pełną ścieżkę (np. notepad++, code). Plik zostanie dodany jako argument."
            if _is_windows()
            else "Wpisz nazwę programu z PATH lub pełną ścieżkę (np. gedit, mousepad, code). Plik zostanie dodany jako argument."
        )
        text = ask_text(
            parent,
            "Otwórz w innym programie",
            hint,
            "Polecenie programu",
            text="",
            ok_text="Otwórz",
            icon_name="pencil",
            validator=validator,
        )
        if text is None:
            return None
        spec, err = parse_custom_command(text)
        if spec is None or err:
            return None
        raw = text.strip()
        commands = list(self._store.get_setting("custom_editors", []) or [])
        if raw not in commands:
            commands.append(raw)
            self._store.set_setting("custom_editors", commands)
        return spec

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._timer.stop()
        try:
            self._manager.taskUpdated.disconnect(self._on_task_updated)
        except Exception:
            pass
        self._uploads.clear()
        self._states.clear()
        try:
            shutil.rmtree(self._work_dir, ignore_errors=True)
        except Exception:
            pass

    # -- pobieranie do edycji ------------------------------------------------
    def _local_path_for(self, remote_path: str) -> str:
        digest = hashlib.sha1(remote_path.encode("utf-8", "replace")).hexdigest()[:12]
        name = posixpath.basename(remote_path.rstrip("/")) or "plik"
        name = name.replace("/", "_").replace("\\", "_").replace("\x00", "_")
        if name in ("", ".", ".."):
            name = "plik"
        return str(self._work_dir / digest / name)

    def _fetch_worker(self, token: int, remote_path: str, local_path: str) -> None:
        error = ""
        remote_file = None
        temp_path = local_path + ".part"
        sftp = getattr(self._core, "sftp", None)
        lock = getattr(self._core, "sftp_lock", None)
        try:
            if sftp is None or lock is None or not self._core.is_alive():
                raise IOError("Brak połączenia z serwerem.")
            with lock:
                remote_file = sftp.open(remote_path, "rb")
            with open(temp_path, "wb") as local_file:
                while True:
                    with lock:
                        chunk = remote_file.read(EDIT_CHUNK_SIZE)
                    if not chunk:
                        break
                    local_file.write(chunk)
            if self._closing:
                raise IOError("Przerwano pobieranie pliku.")
            os.replace(temp_path, local_path)
        except Exception as exc:  # noqa: BLE001
            error = str(exc) if isinstance(exc, VpsError) else friendly_fs_error(exc, remote_path)
        finally:
            if remote_file is not None and lock is not None:
                try:
                    with lock:
                        remote_file.close()
                except Exception:
                    pass
            if error:
                try:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                except OSError:
                    pass
        try:
            self.fetchFinished.emit(token, remote_path, error)
        except RuntimeError:
            pass

    def _on_fetch_finished(self, token: int, remote_path: str, error: str) -> None:
        state = self._states.get(remote_path)
        if state is None or state.get("fetch_token") != token:
            return
        state["fetching"] = False
        if self._closing:
            self._states.pop(remote_path, None)
            return
        if error:
            self._states.pop(remote_path, None)
            self.error.emit("Nie udało się pobrać pliku do edycji", error, "")
            return
        local_path = state["local_path"]
        spec: EditorSpec = state["spec"]
        try:
            st = os.stat(local_path)
            state["uploaded_digest"] = self._digest(local_path)
            state["last_fp"] = (st.st_mtime_ns, st.st_size)
        except OSError as exc:
            self._states.pop(remote_path, None)
            self.error.emit("Nie udało się przygotować pliku do edycji", str(exc), "")
            return
        err = self.launch_local(spec, local_path)
        if err:
            self._states.pop(remote_path, None)
            self.error.emit("Nie udało się uruchomić edytora", err, "")
            return
        if not self._timer.isActive():
            self._timer.start()
        self.toast.emit(
            f"Otwarto w {spec.name}: {posixpath.basename(remote_path)}. Zapis w edytorze automatycznie zaktualizuje plik na serwerze.",
            "info",
        )

    # -- wykrywanie zapisów i auto-upload -----------------------------------
    @staticmethod
    def _digest(path: str) -> str:
        h = hashlib.sha1()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def _poll(self) -> None:
        if self._closing:
            return
        for remote_path, state in list(self._states.items()):
            if state.get("fetching"):
                continue
            local_path = state["local_path"]
            try:
                st = os.stat(local_path)
            except OSError:
                continue
            fp = (st.st_mtime_ns, st.st_size)
            if fp == state.get("last_fp"):
                continue
            try:
                digest = self._digest(local_path)
            except OSError:
                continue
            if digest == state.get("uploaded_digest") or digest == state.get("pending_digest"):
                state["last_fp"] = fp
                continue
            try:
                alive = bool(self._core.is_alive())
            except Exception:
                alive = False
            if not alive:
                continue
            state["last_fp"] = fp
            state["pending_digest"] = digest
            task_id = self._manager.add_upload(local_path, remote_path, st.st_size)
            self._uploads[task_id] = (remote_path, digest)
            self.toast.emit(
                f"Zapisano w edytorze — wysyłam zmiany: {posixpath.basename(remote_path)}…",
                "info",
            )
        if not self._states and self._timer.isActive() and not self._uploads:
            self._timer.stop()

    def _on_task_updated(self, task_id: str) -> None:
        info = self._uploads.get(task_id)
        if info is None:
            return
        task = self._manager.get(task_id)
        if task is None:
            self._uploads.pop(task_id, None)
            return
        if task.active:
            return
        self._uploads.pop(task_id, None)
        remote_path, digest = info
        state = self._states.get(remote_path)
        name = posixpath.basename(remote_path)
        if task.status == "done":
            if state is not None:
                state["uploaded_digest"] = digest
                if state.get("pending_digest") == digest:
                    state["pending_digest"] = None
                # wymuś ponowne sprawdzenie pliku przy następnym pollu (np. gdy edytor
                # zdążył zapisać kolejną wersję, zanim poprzedni upload się zakończył)
                state["last_fp"] = None
            self.toast.emit(f"Zapisano zmiany na serwerze: {name}.", "success")
        elif task.status == "error":
            if state is not None and state.get("pending_digest") == digest:
                state["pending_digest"] = None
            self.toast.emit(f"Nie udało się zapisać zmian: {name}. Szczegóły w kolejce transferów.", "error")
        else:
            if state is not None and state.get("pending_digest") == digest:
                state["pending_digest"] = None
