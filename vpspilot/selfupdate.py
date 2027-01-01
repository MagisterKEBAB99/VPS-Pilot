"""Pobieranie i automatyczne instalowanie aktualizacji VPS Pilot."""

from __future__ import annotations

import errno
import hashlib
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .updates import ReleaseInfo, USER_AGENT

WINDOWS_INSTALLER_FLAGS = (
    "/VERYSILENT",
    "/SUPPRESSMSGBOXES",
    "/NORESTART",
    "/CLOSEAPPLICATIONS",
    "/FORCECLOSEAPPLICATIONS",
    "/SP-",
)


class _Cancelled(Exception):
    pass


def is_windows_setup(info: ReleaseInfo) -> bool:
    name = (info.asset_name or "").lower()
    return bool(info.asset_kind == "windows" and name.endswith(".exe") and "setup" in name)


def can_auto_install(info: ReleaseInfo, platform: str | None = None, frozen: bool | None = None) -> bool:
    """Czy tę aktualizację można pobrać i zainstalować automatycznie w programie?"""
    platform = (platform or sys.platform).lower()
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    name = (info.asset_name or "").lower()
    if platform.startswith("win"):
        return is_windows_setup(info)
    if platform.startswith("linux"):
        # samodzielny plik binarny Linux (PyInstaller) można podmienić na działającym systemie
        return bool(
            frozen
            and name.endswith(".tar.gz")
            and "linux" in name
            and ("x86_64" in name or "amd64" in name)
        )
    return False


def expected_sha256_from_notes(info: ReleaseInfo, asset_name: str | None = None) -> str:
    """Odczytuje sumę SHA-256 pliku z treści wydania (linia z nazwą pliku i 64 znakami hex)."""
    name = asset_name or info.asset_name or ""
    for line in (info.notes or "").splitlines():
        if name and name.lower() in line.lower():
            match = re.search(r"\b([0-9a-fA-F]{64})\b", line)
            if match:
                return match.group(1).lower()
    return ""


def _is_pyi_temp_path(path: str) -> bool:
    part = (path or "").strip().strip('"')
    if not part:
        return False
    base = part.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"_MEI[0-9A-Za-z]{6,}", base))


def _strip_pyi_paths(value: str, separator: str) -> str:
    parts = [p for p in value.split(separator) if p]
    return separator.join(p for p in parts if not _is_pyi_temp_path(p))


def clean_environment(environ: dict[str, str] | None = None, platform: str | None = None) -> dict[str, str]:
    """Kopiuje środowisko bez zmiennych PyInstaller onefile.

    Dzięki temu instalator i nowa wersja programu uruchomione z działającej
    aplikacji (PyInstaller) nie dziedziczą ``_PYI_*`` ani katalogu ``_MEI``
    poprzedniej wersji — inaczej nowy proces nie potrafi wczytać Pythona.
    """
    src = dict(os.environ if environ is None else environ)
    platform = (platform or sys.platform).lower()
    for key in list(src):
        upper = key.upper()
        if upper.startswith("_PYI_") or upper in ("_MEIPASS", "_MEIPASS2"):
            src.pop(key, None)

    separator = ":" if platform.startswith(("linux", "darwin")) else ";"
    for key in list(src):
        if key.upper() == "PATH":
            src[key] = _strip_pyi_paths(src[key], separator)

    if platform.startswith("linux"):
        orig_key = None
        for key in list(src):
            if key == "LD_LIBRARY_PATH_ORIG":
                orig_key = key
                break
        if orig_key is not None:
            orig_value = src.pop(orig_key)
            src["LD_LIBRARY_PATH"] = orig_value
        elif "LD_LIBRARY_PATH" in src:
            cleaned = _strip_pyi_paths(src["LD_LIBRARY_PATH"], separator)
            if cleaned:
                src["LD_LIBRARY_PATH"] = cleaned
            else:
                src.pop("LD_LIBRARY_PATH", None)
    return src


def safe_download_filename(name: str) -> str:
    base = posixpath.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^A-Za-z0-9._ +()-]", "_", base).strip(" .")
    return base or "VPS-Pilot-update.bin"


def update_download_dir() -> Path:
    return Path(tempfile.gettempdir()) / "VPS-Pilot-update"


class DownloadWorker(QObject):
    """Pobiera plik aktualizacji w tle, raportując postęp (bajty)."""

    progress = Signal(int, int)   # pobrane, łącznie (0 = nieznany rozmiar)
    finished = Signal(str)        # ścieżka pobranego pliku
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        url: str,
        filename: str,
        dest_dir: str | Path | None = None,
        expected_sha256: str = "",
        expected_size: int = 0,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.url = url
        self.filename = safe_download_filename(filename)
        self.dest_dir = Path(dest_dir) if dest_dir is not None else update_download_dir()
        self.expected_sha256 = (expected_sha256 or "").strip().lower()
        self.expected_size = int(expected_size or 0)
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="vpspilot-update-download", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def _emit(self, signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def _run(self) -> None:
        part: Path | None = None
        try:
            self.dest_dir.mkdir(parents=True, exist_ok=True)
            target = self.dest_dir / self.filename
            part = target.with_name(target.name + ".part")
            request = urllib.request.Request(
                self.url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"},
            )
            digest = hashlib.sha256()
            done = 0
            with urllib.request.urlopen(request, timeout=30) as response:
                headers = getattr(response, "headers", None)
                total = 0
                try:
                    total = int(headers.get("Content-Length") or 0) if headers is not None else 0
                except (TypeError, ValueError):
                    total = 0
                if total <= 0:
                    total = self.expected_size
                self._emit(self.progress, 0, total)
                last_emit = 0.0
                with open(part, "wb") as handle:
                    while True:
                        if self._cancel.is_set():
                            raise _Cancelled()
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        now = time.monotonic()
                        if now - last_emit >= 0.05:
                            self._emit(self.progress, done, total)
                            last_emit = now
            if self._cancel.is_set():
                raise _Cancelled()
            if self.expected_size and done != self.expected_size:
                raise RuntimeError(
                    f"Pobrano niepełny plik ({done} z {self.expected_size} B). Spróbuj ponownie."
                )
            if self.expected_sha256 and digest.hexdigest() != self.expected_sha256:
                raise RuntimeError(
                    "Suma kontrolna SHA-256 pobranego pliku nie zgadza się z wydaniem. "
                    "Pobieranie przerwane dla bezpieczeństwa."
                )
            os.replace(part, target)
            part = None
            self._emit(self.progress, done, total or done)
            self._emit(self.finished, str(target))
        except _Cancelled:
            if part is not None:
                try:
                    part.unlink()
                except OSError:
                    pass
            self._emit(self.cancelled)
        except Exception as exc:  # noqa: BLE001
            if part is not None:
                try:
                    part.unlink()
                except OSError:
                    pass
            self._emit(self.failed, _download_error_message(exc))


def _download_error_message(exc: BaseException) -> str:
    if isinstance(exc, RuntimeError):
        return str(exc)
    if isinstance(exc, (TimeoutError, OSError)) and getattr(exc, "errno", None) in (errno.ETIMEDOUT, None):
        if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
            return "Przekroczono czas pobierania aktualizacji. Spróbuj ponownie."
    if isinstance(exc, urllib.error.HTTPError):
        return f"Serwer aktualizacji zwrócił błąd HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Nie udało się pobrać aktualizacji: {exc.reason}"
    return f"Nie udało się pobrać aktualizacji: {exc}"


def install_downloaded_update(
    info: ReleaseInfo,
    path: str | Path,
    *,
    executable: str | Path | None = None,
    spawn=None,
    platform: str | None = None,
) -> tuple[bool, str]:
    """Uruchamia pobrany instalator (Windows) lub podmienia plik binarny (Linux)."""
    platform = (platform or sys.platform).lower()
    download = Path(path)
    if not download.is_file() or download.stat().st_size == 0:
        return False, "Pobrany plik aktualizacji jest pusty lub nie istnieje."
    runner = spawn or subprocess.Popen

    if platform.startswith("win"):
        if not is_windows_setup(info):
            return False, "To wydanie nie zawiera instalatora Windows (setup.exe)."
        cmd = [str(download), *WINDOWS_INSTALLER_FLAGS]
        try:
            # Środowisko bez _PYI_* / _MEI: instalator (i uruchomiona przez niego
            # nowa wersja) nie może dziedziczyć środowiska onefile starego programu.
            kwargs: dict = {"close_fds": True, "env": clean_environment(platform="win32")}
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            if flags:
                kwargs["creationflags"] = flags
            runner(cmd, **kwargs)
        except OSError as exc:
            return False, f"Nie udało się uruchomić instalatora aktualizacji: {exc}"
        return True, ""

    if platform.startswith("linux"):
        if not can_auto_install(info, platform="linux", frozen=True):
            return False, "To wydanie nie zawiera samodzielnego pliku binarnego Linux do automatycznej aktualizacji."
        if executable is None:
            if not getattr(sys, "frozen", False):
                return False, "Automatyczna aktualizacja działa tylko dla samodzielnego pliku binarnego Linux."
            executable = sys.executable
        return _install_linux_archive(download, Path(executable), runner)

    return False, "Automatyczna aktualizacja nie jest dostępna na tej platformie."


def _install_linux_archive(archive: Path, executable: Path, runner) -> tuple[bool, str]:
    target = executable.expanduser()
    try:
        target = target.resolve()
    except OSError:
        pass
    if not os.access(str(target.parent), os.W_OK):
        return False, (
            f"Brak uprawnień do zapisu w katalogu {target.parent}. "
            "Uruchom program z katalogu użytkownika lub zaktualizuj ręcznie."
        )
    temp_target = target.with_name(f".{target.name}.update-{os.getpid()}")
    try:
        with tarfile.open(archive, "r:gz") as tar:
            candidate = None
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                base = posixpath.basename(member.name)
                lower = base.lower()
                if not lower.startswith("vps-pilot"):
                    continue
                if not ("linux" in lower or base == "VPS-Pilot"):
                    continue
                if lower.endswith((".txt", ".md", ".sha256", ".desktop", ".png", ".svg", ".tar.gz")):
                    continue
                candidate = member
                break
            if candidate is None:
                return False, "Archiwum aktualizacji nie zawiera samodzielnego pliku binarnego Linux."
            source = tar.extractfile(candidate)
            if source is None:
                return False, "Nie udało się odczytać pliku binarnego z archiwum aktualizacji."
            with open(temp_target, "wb") as handle:
                shutil.copyfileobj(source, handle)
        os.chmod(temp_target, 0o755)
        os.replace(temp_target, target)
        temp_target = None
    except Exception as exc:  # noqa: BLE001
        return False, f"Nie udało się zainstalować aktualizacji: {exc}"
    finally:
        if temp_target is not None:
            try:
                temp_target.unlink()
            except OSError:
                pass
    try:
        runner([str(target), *sys.argv[1:]], close_fds=True, start_new_session=True, env=clean_environment(platform="linux"))
    except OSError as exc:
        return False, f"Nie udało się uruchomić nowej wersji programu: {exc}"
    return True, ""
