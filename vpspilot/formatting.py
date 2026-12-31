"""Formatowanie wartości, ikon i komunikatów błędów."""

from __future__ import annotations

import errno
import os
import stat
from datetime import datetime

# ---------------------------------------------------------------------------
# Rozmiary, czas, uprawnienia
# ---------------------------------------------------------------------------

def format_size(num, decimals: bool = True) -> str:
    """Czytelny rozmiar w jednostkach binarnych, z polskim przecinkiem."""
    if num is None:
        return "—"
    try:
        value = float(num)
    except (TypeError, ValueError):
        return "—"
    if value < 0:
        return "—"
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= 1024.0
        if value < 1024 or unit == "PB":
            if not decimals or value >= 100:
                text = f"{value:.0f}"
            else:
                text = f"{value:.1f}"
            return f"{text.replace('.', ',')} {unit}"
    return f"{value:.1f} {unit}"


def format_speed(bytes_per_second) -> str:
    if not bytes_per_second or bytes_per_second <= 0:
        return "—"
    return format_size(bytes_per_second) + "/s"


def format_date(timestamp) -> str:
    if not timestamp:
        return "—"
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "—"


def format_date_full(timestamp) -> str:
    if not timestamp:
        return "—"
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return "—"


def format_mode(mode: int) -> str:
    try:
        return stat.filemode(int(mode))
    except (TypeError, ValueError):
        return "??????????"


def format_octal(perms: int) -> str:
    return f"{int(perms) & 0o7777:03o}"


def plural_pl(n: int, one: str, few: str, many: str) -> str:
    """Polska odmiana: 1 plik, 2 pliki, 5 plików, 12 plików, 22 pliki."""
    n = abs(int(n))
    if n == 1:
        return one
    last = n % 10
    tens = n % 100
    if 2 <= last <= 4 and not 12 <= tens <= 14:
        return few
    return many


# ---------------------------------------------------------------------------
# Rozpoznawanie typów plików (ikona + etykieta)
# ---------------------------------------------------------------------------

_IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico", "avif", "tiff", "tif", "psd"}
_ARCHIVES = {"zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar", "zst", "lz4", "iso", "deb", "rpm", "pkg"}
_CODE = {
    "py", "js", "mjs", "cjs", "ts", "tsx", "jsx", "php", "html", "htm", "css", "scss", "sass",
    "sh", "bash", "zsh", "fish", "ps1", "bat", "sql", "go", "rs", "c", "h", "cpp", "hpp", "cs",
    "java", "kt", "rb", "lua", "pl", "vue", "svelte", "xml", "json", "twig", "blade.php",
}
_CONFIG = {"conf", "cfg", "ini", "yml", "yaml", "toml", "env", "htaccess", "service", "socket", "timer", "rules", "properties"}
_TEXT = {"txt", "md", "markdown", "rst", "log", "csv", "tsv"}
_DOCS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "rtf", "epub"}


def file_extension(name: str) -> str:
    base = name
    if base.startswith(".") and base.count(".") == 1:
        return ""
    if "." not in base:
        return ""
    return base.rsplit(".", 1)[1].lower()


def file_kind(name: str, is_dir: bool, is_link: bool = False) -> tuple[str, str, str]:
    """Zwraca (nazwa_ikony, kolor, etykieta_typu)."""
    if is_dir:
        if is_link:
            return "link", "#2dd4bf", "Katalog (link)"
        return "folder", "#5cb8ff", "Katalog"
    if is_link:
        return "link", "#2dd4bf", "Dowiązanie"

    ext = file_extension(name)
    lower = name.lower()
    upper = ext.upper() if ext else ""
    if ext == "jpeg":
        upper = "JPEG"
    if ext in _IMAGES:
        return "file-image", "#c084fc", f"Obraz {upper}".strip()
    if lower.endswith((".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")):
        return "file-archive", "#fbbf24", "Archiwum"
    if ext in _ARCHIVES:
        return "file-archive", "#fbbf24", "Archiwum"
    if lower.endswith(".blade.php") or ext in _CODE:
        return "file-code", "#34d399", f"Kod {upper}".strip()
    if ext in _CONFIG or lower in {".env", ".htaccess", "dockerfile", "makefile", "nginx.conf"}:
        return "file-text", "#f0b86e", "Konfiguracja"
    if ext in _TEXT:
        return "file-text", "#9fb3d1", f"Plik {upper}".strip()
    if ext in _DOCS:
        return "file-text", "#8fb3e0", f"Dokument {upper}".strip()
    return "file", "#7f96b8", f"Plik {upper}".strip() if ext else "Plik"


# ---------------------------------------------------------------------------
# Przyjazne komunikaty błędów
# ---------------------------------------------------------------------------

def friendly_fs_error(exc: BaseException, path: str | None = None) -> str:
    """Tłumaczy typowe wyjątki systemowe / SFTP na czytelny komunikat."""
    target = f"„{path}”" if path else "wybranego elementu"
    if isinstance(exc, FileNotFoundError):
        return f"Nie znaleziono {target}. Element mógł zostać usunięty lub zmieniono jego nazwę."
    if isinstance(exc, PermissionError):
        return f"Brak uprawnień do {target}."
    if isinstance(exc, IsADirectoryError):
        return f"{target.capitalize()} jest katalogiem."
    if isinstance(exc, NotADirectoryError):
        return f"{target.capitalize()} nie jest katalogiem."
    if isinstance(exc, FileExistsError):
        return f"Element {target} już istnieje."
    if isinstance(exc, InterruptedError):
        return "Operacja została przerwana."

    err = getattr(exc, "errno", None)
    messages = {
        errno.ENOENT: f"Nie znaleziono {target}.",
        errno.EACCES: f"Brak uprawnień do {target}.",
        errno.EPERM: "Operacja niedozwolona (brak uprawnień).",
        errno.ENOSPC: "Brak wolnego miejsca na dysku docelowym.",
        errno.EROFS: "System plików jest tylko do odczytu.",
        errno.EEXIST: f"Element {target} już istnieje.",
        errno.ENOTEMPTY: f"Katalog {target} nie jest pusty.",
        errno.EISDIR: f"{target.capitalize()} jest katalogiem.",
        errno.ENOTDIR: f"{target.capitalize()} nie jest katalogiem.",
        errno.ENAMETOOLONG: "Nazwa pliku jest zbyt długa.",
        errno.EMFILE: "Zbyt wiele otwartych plików.",
        errno.EIO: "Błąd wejścia/wyjścia.",
        errno.ECONNRESET: "Połączenie zostało zerwane przez serwer.",
        errno.EPIPE: "Połączenie zostało przerwane.",
        errno.ETIMEDOUT: "Przekroczono czas operacji.",
    }
    if err in messages:
        return messages[err]

    text = str(exc).strip()
    low = text.lower()
    if "no such file" in low:
        return f"Nie znaleziono {target}."
    if "permission denied" in low:
        return f"Brak uprawnień do {target}."
    if "failure" == low:
        return f"Serwer odrzucił operację na {target}."
    if "timed out" in low or "timeout" in low:
        return "Przekroczono czas operacji."
    if "connection" in low and ("reset" in low or "closed" in low or "lost" in low):
        return "Połączenie z serwerem zostało utracone."
    return f"Nie udało się wykonać operacji na {target}: {text or exc.__class__.__name__}"


def safe_local_name(name: str) -> bool:
    """Czy nazwa jest bezpieczną, pojedynczą nazwą pliku/katalogu."""
    if not name or name in (".", ".."):
        return False
    if "/" in name or "\x00" in name:
        return False
    if os.sep and os.sep in name:
        return False
    if os.altsep and os.altsep in name:
        return False
    return True
