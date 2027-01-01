"""Import zapisanych serwerów z WinSCP i FileZilla do profili VPS Pilot."""

from __future__ import annotations

import base64
import binascii
import os
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ImportedServer:
    source: str
    name: str
    protocol: str  # "sftp" | "ftp"
    host: str
    port: int
    username: str
    password: str = ""
    remote_dir: str = ""
    local_dir: str = ""
    supported: bool = True
    note: str = ""
    remote_protocol: str = ""
    sources: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.sources:
            self.sources = [self.source]

    @property
    def has_password(self) -> bool:
        return bool(self.password)

    def key(self) -> tuple[str, str, int, str]:
        return (self.protocol, self.host.strip().lower(), int(self.port), self.username.strip().lower())

    @property
    def source_label(self) -> str:
        return " + ".join(dict.fromkeys(self.sources))

    @property
    def base_name(self) -> str:
        return self.name.strip() or f"{self.username}@{self.host}"


# ---------------------------------------------------------------------------
# WinSCP: odszyfrowanie hasła (prosty algorytm XOR/negacja z rejestru/INI)
# ---------------------------------------------------------------------------

def _winscp_byte(value: int) -> int:
    return (~(value ^ 0xA3)) & 0xFF


def decrypt_winscp_password(hex_text: str, username: str, hostname: str) -> str:
    """Odszyfrowuje hasło zapisane przez WinSCP (format rejestru/INI).

    Zwraca pusty napis, jeśli dane są uszkodzone albo chronione hasłem głównym.
    """
    raw_hex = (hex_text or "").strip()
    if not raw_hex:
        return ""
    try:
        data = bytes.fromhex(raw_hex)
    except ValueError:
        return ""
    if len(data) < 4:
        return ""
    try:
        flag = _winscp_byte(data[0])
        pos = 1
        if flag == 0xFF:
            pos += 1  # zarezerwowany bajt
            length = _winscp_byte(data[pos])
            pos += 1
        else:
            length = flag
        offset = _winscp_byte(data[pos])
        pos += 1
        start = pos + offset
        if length <= 0 or start + length > len(data):
            return ""
        plain = bytes(_winscp_byte(b) for b in data[start:start + length])
        text = plain.decode("utf-8")
        if flag == 0xFF:
            key = f"{username or ''}{hostname or ''}"
            if key and text.lower().startswith(key.lower()):
                text = text[len(key):]
            elif key:
                return ""
        return text
    except (IndexError, UnicodeDecodeError):
        return ""


def _winscp_protocol(fs_protocol: str, port: int | None) -> tuple[str, bool, str]:
    """Mapuje FSProtocol WinSCP na protokół VPS Pilot: (protokół, obsługiwany, uwaga)."""
    value = str(fs_protocol or "").strip()
    if value == "5":
        return "ftp", True, ""
    if value in ("", "0", "1", "2"):
        # 0/1/2 to warianty SSH (SCP/SFTP) — łączymy przez SFTP
        return "sftp", True, ""
    if value in ("3", "6"):
        return "sftp", False, "WebDAV nie jest obsługiwany"
    if value == "4":
        return "sftp", False, "Amazon S3 nie jest obsługiwany"
    return "sftp", False, f"nieznany protokół WinSCP (FSProtocol={value})"


def _decode_winscp_path(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        text = urllib.parse.unquote(text)
    except Exception:
        pass
    return text


def _winscp_entry(source_data: dict, name: str, master_password: bool = False) -> ImportedServer | None:
    host = str(source_data.get("HostName") or "").strip()
    if not host:
        return None
    username = str(source_data.get("UserName") or "").strip()
    if not username:
        return None
    port_raw = source_data.get("PortNumber")
    try:
        port = int(port_raw) if port_raw not in (None, "") else 0
    except (TypeError, ValueError):
        port = 0
    protocol, supported, note = _winscp_protocol(str(source_data.get("FSProtocol") or ""), port or None)
    if port <= 0:
        port = 21 if protocol == "ftp" else 22
    password = ""
    enc_password = str(source_data.get("Password") or "").strip()
    if enc_password:
        if master_password:
            note = (note + "; " if note else "") + "hasło chronione hasłem głównym WinSCP — wpisz ręcznie"
        else:
            password = decrypt_winscp_password(enc_password, username, host)
            if not password:
                note = (note + "; " if note else "") + "nie udało się odszyfrować hasła — wpisz ręcznie"
    local_dir = _decode_winscp_path(source_data.get("LocalDirectory"))
    remote_dir = _decode_winscp_path(source_data.get("RemoteDirectory"))
    return ImportedServer(
        source="WinSCP",
        name=name.strip() or f"{username}@{host}",
        protocol=protocol,
        host=host,
        port=port,
        username=username,
        password=password,
        remote_dir=remote_dir,
        local_dir=local_dir,
        supported=supported,
        note=note,
        remote_protocol=f"FSProtocol={source_data.get('FSProtocol') or ''}",
    )


def parse_winscp_ini_text(text: str) -> list[ImportedServer]:
    """Parsuje plik WinSCP.ini (przenośna konfiguracja WinSCP)."""
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw_line in text.lstrip("\ufeff").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            sections.setdefault(current, {})
        elif current is not None and "=" in line:
            key, value = line.split("=", 1)
            sections.setdefault(current, {})[key.strip()] = value.strip()
    security = sections.get("Configuration\\Security", {})
    try:
        master = int(security.get("UseMasterPassword", "0") or "0") == 1
    except ValueError:
        master = False
    out: list[ImportedServer] = []
    for section, data in sections.items():
        if not section.lower().startswith("sessions\\"):
            continue
        raw_name = section.split("\\", 1)[1]
        name = urllib.parse.unquote(raw_name).lstrip("\ufeff")
        if data.get("IsWorkspace", "0") in ("1", "true", "True", "yes"):
            continue
        if name.lower() in ("default settings", "default"):
            continue
        entry = _winscp_entry(data, name, master_password=master)
        if entry is not None:
            out.append(entry)
    return out


def read_winscp_ini_file(path: str | Path) -> list[ImportedServer]:
    return parse_winscp_ini_text(Path(path).read_text(encoding="utf-8", errors="replace"))


def load_winscp_registry() -> tuple[list[ImportedServer], list[str]]:
    """Odczytuje sesje z rejestru WinSCP (tylko Windows)."""
    if os.name != "nt":
        return [], []
    import winreg

    base = r"Software\Martin Prikryl\WinSCP 2\Sessions"
    master = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Martin Prikryl\WinSCP 2\Configuration\Security") as key:
            try:
                value, _kind = winreg.QueryValueEx(key, "UseMasterPassword")
                master = int(value) == 1
            except (FileNotFoundError, ValueError, TypeError):
                pass
    except FileNotFoundError:
        pass

    results: list[ImportedServer] = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"WinSCP: nie można odczytać rejestru ({exc})"]
    try:
        index = 0
        while True:
            try:
                raw_name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            name = urllib.parse.unquote(raw_name).lstrip("\ufeff")
            if name.lower() in ("default settings", "default"):
                continue
            try:
                with winreg.OpenKey(root, raw_name) as key:
                    data: dict[str, object] = {}
                    i = 0
                    while True:
                        try:
                            value_name, value, _kind = winreg.EnumValue(key, i)
                        except OSError:
                            break
                        data[value_name] = value
                        i += 1
            except OSError:
                continue
            if str(data.get("IsWorkspace", "0")) in ("1", "true", "True", "yes"):
                continue
            entry = _winscp_entry({k: (str(v) if v is not None else "") for k, v in data.items()}, name, master_password=master)
            if entry is not None:
                results.append(entry)
    finally:
        try:
            winreg.CloseKey(root)
        except Exception:
            pass
    return results, []


# ---------------------------------------------------------------------------
# FileZilla: sitemanager.xml i recentservers.xml (hasła base64)
# ---------------------------------------------------------------------------

def _decode_filezilla_password(text: str, encoding: str | None) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    if (encoding or "").lower() != "base64":
        return ""
    padded = raw + "=" * (-len(raw) % 4)
    try:
        return base64.b64decode(padded).decode("utf-8", errors="replace")
    except (binascii.Error, ValueError):
        return ""


def _filezilla_entry(server: ET.Element, default_source: str) -> ImportedServer | None:
    host = (server.findtext("Host") or "").strip()
    if not host:
        return None
    name = (server.findtext("Name") or "").strip()
    if not name:
        name = f"{server.findtext('User') or ''}@{host}".strip("@")
    protocol_raw = (server.findtext("Protocol") or "0").strip()
    port_raw = (server.findtext("Port") or "").strip()
    try:
        port = int(port_raw) if port_raw else 0
    except ValueError:
        port = 0
    supported = True
    note = ""
    if protocol_raw == "0":
        protocol = "ftp"
        if port <= 0:
            port = 21
    elif protocol_raw == "1":
        protocol = "sftp"
        if port <= 0:
            port = 22
    elif protocol_raw == "3":
        protocol = "ftp"
        port = port or 990
        supported = False
        note = "FTPS (TLS) nie jest obsługiwany"
    elif protocol_raw == "4":
        protocol = "ftp"
        port = port or 21
        supported = False
        note = "FTPES (TLS) nie jest obsługiwany"
    else:
        protocol = "ftp"
        port = port or 21
        supported = False
        note = f"nieobsługiwany protokół FileZilla ({protocol_raw})"

    logon = (server.findtext("Logontype") or "1").strip()
    username = (server.findtext("User") or "").strip()
    if logon == "0":
        username = username or "anonymous"
        supported = False
        note = (note + "; " if note else "") + "logowanie anonimowe nie jest obsługiwane"
    if not username:
        return None
    pass_el = server.find("Pass")
    password = ""
    if pass_el is not None:
        password = _decode_filezilla_password(pass_el.text or "", pass_el.get("encoding"))
        if pass_el.text and not password:
            note = (note + "; " if note else "") + "hasła FileZilla nie udało się odczytać"
    remote_dir = (server.findtext("RemoteDir") or "").strip()
    local_dir = (server.findtext("LocalDir") or "").strip()
    return ImportedServer(
        source=default_source,
        name=name or f"{username}@{host}",
        protocol=protocol,
        host=host,
        port=port,
        username=username,
        password=password,
        remote_dir=remote_dir,
        local_dir=local_dir,
        supported=supported,
        note=note,
        remote_protocol=f"Protocol={protocol_raw}",
    )


def parse_filezilla_xml_text(text: str, source: str = "FileZilla") -> list[ImportedServer]:
    try:
        root = ET.fromstring(text.lstrip("\ufeff"))
    except ET.ParseError as exc:
        raise ValueError(f"nieprawidłowy plik XML: {exc}") from exc
    out: list[ImportedServer] = []
    for server in root.iter("Server"):
        entry = _filezilla_entry(server, source)
        if entry is not None:
            out.append(entry)
    return out


def read_filezilla_xml(path: str | Path, source: str = "FileZilla") -> list[ImportedServer]:
    return parse_filezilla_xml_text(Path(path).read_text(encoding="utf-8", errors="replace"), source)


def filezilla_config_dirs() -> list[Path]:
    dirs: list[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            dirs.append(Path(appdata) / "FileZilla")
    elif sys.platform == "darwin":
        dirs.append(Path.home() / "Library" / "Application Support" / "FileZilla")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
        dirs.append(base / "FileZilla")
    return dirs


def filezilla_config_files() -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for directory in filezilla_config_dirs():
        for filename, label in (("sitemanager.xml", "FileZilla"), ("recentservers.xml", "FileZilla")):
            path = directory / filename
            if path.is_file():
                out.append((path, label))
    return out


def load_filezilla_servers() -> tuple[list[ImportedServer], list[str]]:
    entries: list[ImportedServer] = []
    problems: list[str] = []
    seen_paths: set[str] = set()
    for path, label in filezilla_config_files():
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        try:
            entries.extend(read_filezilla_xml(path, label))
        except (OSError, ValueError) as exc:
            problems.append(f"FileZilla ({path.name}): {exc}")
    return entries, problems


def winscp_ini_candidates() -> list[Path]:
    candidates: list[Path] = []
    if os.name == "nt":
        for env_name in ("APPDATA", "LOCALAPPDATA"):
            base = os.environ.get(env_name)
            if base:
                candidates.append(Path(base) / "WinSCP.ini")
        program_files = os.environ.get("ProgramFiles(x86)") or os.environ.get("ProgramFiles")
        if program_files:
            candidates.append(Path(program_files) / "WinSCP" / "WinSCP.ini")
    else:
        for name in ("winscp.ini", "WinSCP.ini"):
            candidates.append(Path.home() / ".config" / name)
    out: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            out.append(path)
    return out


# ---------------------------------------------------------------------------
# Zbieranie i scalanie wyników
# ---------------------------------------------------------------------------

def merge_imported_servers(entries: list[ImportedServer]) -> list[ImportedServer]:
    """Scala duplikaty z różnych programów (ten sam protokół, host, port, użytkownik)."""
    merged: list[ImportedServer] = []
    index: dict[tuple[str, str, int, str], int] = {}
    for entry in entries:
        key = entry.key()
        if key not in index:
            index[key] = len(merged)
            merged.append(entry)
            continue
        existing = merged[index[key]]
        for src in entry.sources:
            if src not in existing.sources:
                existing.sources.append(src)
        if entry.supported and not existing.supported:
            # preferuj wpis obsługiwanego protokołu, zachowując scalone źródła
            entry.sources = list(existing.sources)
            merged[index[key]] = entry
            existing = entry
        if not existing.password and entry.password:
            existing.password = entry.password
        if entry.remote_dir and (
            not existing.remote_dir or (existing.remote_dir == "/" and entry.remote_dir != "/")
        ):
            existing.remote_dir = entry.remote_dir
        if not existing.local_dir and entry.local_dir:
            existing.local_dir = entry.local_dir
        if not existing.note and entry.note:
            existing.note = entry.note
    return merged


def collect_all_servers(
    include_registry: bool = True,
    include_winscp_ini: bool = True,
    filezilla_files: list[tuple[Path, str]] | None = None,
) -> tuple[list[ImportedServer], list[str]]:
    """Zbiera serwery z WinSCP (rejestr/INI) i FileZilla (XML)."""
    entries: list[ImportedServer] = []
    problems: list[str] = []
    if include_registry:
        reg_entries, reg_problems = load_winscp_registry()
        entries.extend(reg_entries)
        problems.extend(reg_problems)
    if include_winscp_ini:
        for path in winscp_ini_candidates():
            try:
                entries.extend(read_winscp_ini_file(path))
            except (OSError, ValueError) as exc:
                problems.append(f"WinSCP ({path.name}): {exc}")
    if filezilla_files is None:
        fz_entries, fz_problems = load_filezilla_servers()
        entries.extend(fz_entries)
        problems.extend(fz_problems)
    else:
        for path, label in filezilla_files:
            try:
                entries.extend(read_filezilla_xml(path, label))
            except (OSError, ValueError) as exc:
                problems.append(f"{label} ({Path(path).name}): {exc}")
    return merge_imported_servers(entries), problems
