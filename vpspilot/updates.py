"""Sprawdzanie aktualizacji VPS Pilot na podstawie wydań GitHub."""

from __future__ import annotations

import json
import re
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from . import __version__

GITHUB_REPO = "MagisterKEBAB99/VPS-Pilot"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
API_LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = f"VPS-Pilot/{__version__}"


class UpdateError(Exception):
    """Błąd sprawdzania aktualizacji z komunikatem dla użytkownika."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    html_url: str
    notes: str
    published_at: str
    asset_name: str | None
    asset_url: str | None
    asset_kind: str  # "windows" | "linux" | "release"
    asset_size: int = 0

    @property
    def download_url(self) -> str:
        return self.asset_url or self.html_url

    @property
    def platform_label(self) -> str:
        if self.asset_kind == "windows":
            return "Windows"
        if self.asset_kind == "linux":
            return "Linux"
        return ""


def version_tuple(text: str) -> tuple[int, ...]:
    """Wyciąga numer wersji jako krotkę liczb (np. "v1.2.3" -> (1, 2, 3))."""
    match = re.search(r"\d+(?:\.\d+)*", str(text or ""))
    if not match:
        return ()
    return tuple(int(part) for part in match.group(0).split("."))


def version_string(text: str) -> str:
    parts = version_tuple(text)
    if not parts:
        return ""
    # zachowaj co najmniej trzy człony (1.0.5), jeśli tag ma ich mniej
    while len(parts) < 3:
        parts += (0,)
    return ".".join(str(p) for p in parts)


def is_newer(latest: str, current: str) -> bool:
    """Czy wersja ``latest`` jest nowsza od ``current``?"""
    a, b = version_tuple(latest), version_tuple(current)
    if not a or not b:
        return False
    length = max(len(a), len(b), 3)
    return a + (0,) * (length - len(a)) > b + (0,) * (length - len(b))


def pick_asset(assets: list[dict], platform: str | None = None) -> tuple[str | None, str | None, str]:
    """Wybiera najlepszy plik do pobrania dla systemu (Windows/Linux)."""
    platform = (platform or sys.platform).lower()
    items: list[tuple[str, str]] = []
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name and url:
            items.append((name, url))

    if platform.startswith("win"):
        # najpierw instalator (automatyczna aktualizacja), potem przenośny EXE, na końcu ZIP
        installers = [
            (n, u) for n, u in items
            if n.lower().endswith(".exe") and "setup" in n.lower()
        ]
        if installers:
            installers.sort(key=lambda item: (0 if "windows" in item[0].lower() or "win" in item[0].lower() else 1, len(item[0])))
            return installers[0][0], installers[0][1], "windows"
        for name, url in items:
            if name.lower() == "vps-pilot.exe":
                return name, url, "windows"
        exe = [(n, u) for n, u in items if n.lower().endswith(".exe")]
        if exe:
            exe.sort(key=lambda item: (0 if "windows" in item[0].lower() else 1, len(item[0])))
            return exe[0][0], exe[0][1], "windows"
        zips = [
            (n, u) for n, u in items
            if n.lower().endswith(".zip") and ("windows" in n.lower() or "win" in n.lower())
        ]
        if zips:
            zips.sort(key=lambda item: (0 if "x64" in item[0].lower() or "64" in item[0].lower() else 1, len(item[0])))
            return zips[0][0], zips[0][1], "windows"
    elif platform.startswith("linux"):
        archive_suffixes = (".tar.gz", ".tar.xz", ".tgz", ".appimage")
        candidates = [
            (n, u) for n, u in items
            if "linux" in n.lower() and n.lower().endswith(archive_suffixes)
        ]
        if candidates:
            # preferuj samodzielny plik binarny (x86_64/amd64) nad archiwum źródeł
            candidates.sort(key=lambda item: (
                0 if ("x86_64" in item[0].lower() or "amd64" in item[0].lower()) else 1,
                0 if item[0].lower().endswith((".tar.gz", ".tar.xz")) else 1,
                len(item[0]),
            ))
            return candidates[0][0], candidates[0][1], "linux"
    return None, None, "release"


def fetch_latest_release(timeout: float = 8.0) -> ReleaseInfo:
    """Pobiera informacje o najnowszym wydaniu z GitHub API."""
    request = urllib.request.Request(
        API_LATEST_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("Repozytorium nie ma jeszcze opublikowanego wydania.") from exc
        if exc.code in (403, 429):
            raise UpdateError("GitHub API ograniczył liczbę zapytań. Spróbuj ponownie za chwilę.") from exc
        raise UpdateError(f"GitHub zwrócił błąd HTTP {exc.code}.") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise UpdateError("Brak połączenia z GitHubem. Sprawdź internet i spróbuj ponownie.") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdateError("Nieprawidłowa odpowiedź z GitHub API.") from exc
    if not isinstance(data, dict):
        raise UpdateError("Nieprawidłowa odpowiedź z GitHub API.")

    tag = str(data.get("tag_name") or "").strip()
    version = version_string(tag)
    if not version:
        raise UpdateError("Najnowsze wydanie na GitHubie nie ma poprawnego numeru wersji.")
    asset_name, asset_url, asset_kind = pick_asset(data.get("assets") or [])
    asset_size = 0
    if asset_name:
        for candidate in data.get("assets") or []:
            if isinstance(candidate, dict) and candidate.get("name") == asset_name:
                try:
                    asset_size = int(candidate.get("size") or 0)
                except (TypeError, ValueError):
                    asset_size = 0
                break
    return ReleaseInfo(
        version=version,
        tag=tag,
        html_url=str(data.get("html_url") or RELEASES_URL),
        notes=str(data.get("body") or "").strip(),
        published_at=str(data.get("published_at") or ""),
        asset_name=asset_name,
        asset_url=asset_url,
        asset_kind=asset_kind,
        asset_size=asset_size,
    )


class UpdateCheck(QObject):
    """Sprawdza aktualizacje w wątku tła i emituje sygnał ``finished``."""

    finished = Signal(object, str)  # ReleaseInfo | None, komunikat błędu

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.busy = False

    def start(self, timeout: float = 8.0) -> bool:
        if self.busy:
            return False
        self.busy = True
        thread = threading.Thread(
            target=self._worker, args=(timeout,), name="vpspilot-update-check", daemon=True
        )
        thread.start()
        return True

    def _worker(self, timeout: float) -> None:
        info: ReleaseInfo | None = None
        error = ""
        try:
            info = fetch_latest_release(timeout)
        except UpdateError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001
            error = f"Nie udało się sprawdzić aktualizacji: {exc}"
        self.busy = False
        try:
            self.finished.emit(info, error)
        except RuntimeError:
            pass
