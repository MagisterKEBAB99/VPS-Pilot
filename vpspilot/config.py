"""Konfiguracja aplikacji: profile połączeń, ustawienia i sejf haseł.

Dane trafiają do ``~/.config/vps-pilot`` na Linuksie (lub $XDG_CONFIG_HOME)
i do ``%APPDATA%\\vps-pilot`` na Windows. Hasła są szyfrowane algorytmem
Fernet (AES-128-CBC + HMAC), a klucz jest przechowywany w pliku
``secret.key`` (na systemach uniksowych z uprawnieniami 0600).
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)

APP_ID = "vps-pilot"
APP_NAME = "VPS Pilot"
APP_VERSION = "1.0.0"

_PUBLIC_FIELDS = (
    "id", "name", "protocol", "host", "port", "username", "auth_type", "private_key",
    "local_dir", "remote_dir", "save_password", "save_passphrase",
)


def config_dir() -> Path:
    override = os.environ.get("VPS_PILOT_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / APP_ID
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / APP_ID


def cache_dir() -> Path:
    override = os.environ.get("VPS_PILOT_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / APP_ID / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / APP_ID


@dataclass
class ConnectionProfile:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    protocol: str = "sftp"  # "sftp" (SSH) | "ftp" (plain FTP)
    host: str = ""
    port: int = 22
    username: str = ""
    auth_type: str = "password"  # "password" | "key"
    private_key: str = ""
    local_dir: str = ""
    remote_dir: str = ""
    save_password: bool = False
    save_passphrase: bool = False
    # Sekrety - tylko w pamięci, nigdy w connections.json
    password: str = ""
    passphrase: str = ""

    @property
    def display_name(self) -> str:
        return self.name.strip() or f"{self.username}@{self.host}"

    @property
    def is_ftp(self) -> bool:
        return self.protocol == "ftp"

    @property
    def default_port(self) -> int:
        return 21 if self.is_ftp else 22

    @property
    def endpoint(self) -> str:
        host = self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        default = self.default_port
        port = f":{self.port}" if int(self.port) != default else ""
        return f"{self.username}@{host}{port}"

    def public_dict(self) -> dict[str, Any]:
        data = {key: getattr(self, key) for key in _PUBLIC_FIELDS}
        data["port"] = int(self.port)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConnectionProfile":
        clean: dict[str, Any] = {}
        for key in _PUBLIC_FIELDS:
            if key in data:
                clean[key] = data[key]
        if not clean.get("id"):
            clean["id"] = uuid.uuid4().hex
        if clean.get("protocol") not in ("sftp", "ftp"):
            clean["protocol"] = "sftp"
        default_port = 21 if clean["protocol"] == "ftp" else 22
        try:
            clean["port"] = int(clean.get("port", default_port))
        except (TypeError, ValueError):
            clean["port"] = default_port
        if clean.get("auth_type") not in ("password", "key"):
            clean["auth_type"] = "password"
        if clean["protocol"] == "ftp":
            clean["auth_type"] = "password"
            clean["private_key"] = ""
            clean["save_passphrase"] = False
        clean["save_password"] = bool(clean.get("save_password", False))
        clean["save_passphrase"] = bool(clean.get("save_passphrase", False))
        return cls(**clean)

    def copy(self) -> "ConnectionProfile":
        return replace(self)


def _mkdir_private(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def write_private(path: Path, data: bytes | str, mode: int = 0o600) -> None:
    """Atomowy zapis pliku z restrykcyjnymi uprawnieniami."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


class SecretVault:
    """Szyfrowany lokalny magazyn sekretów (Fernet)."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.key_path = self.directory / "secret.key"
        self.secrets_path = self.directory / "secrets.json"
        _mkdir_private(self.directory)
        self._secrets: dict[str, str] = {}
        self._fernet = Fernet(self._load_or_create_key())
        self._load()

    def _load_or_create_key(self) -> bytes:
        if self.key_path.exists():
            data = self.key_path.read_bytes().strip()
            try:
                Fernet(data)
                try:
                    os.chmod(self.key_path, 0o600)
                except OSError:
                    pass
                return data
            except Exception:
                log.warning("Uszkodzony klucz sejfu - tworzę nowy (zapisane hasła będą wymagać ponownego wprowadzenia).")
                try:
                    self.key_path.replace(self.key_path.with_suffix(".key.bak"))
                except OSError:
                    pass
        key = Fernet.generate_key()
        write_private(self.key_path, key, 0o600)
        return key

    def _load(self) -> None:
        if not self.secrets_path.exists():
            return
        try:
            raw = json.loads(self.secrets_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._secrets = {str(k): str(v) for k, v in raw.items()}
        except (OSError, ValueError, TypeError):
            log.warning("Nie udało się odczytać secrets.json - ignoruję uszkodzony plik.")
            self._secrets = {}
        try:
            os.chmod(self.secrets_path, 0o600)
        except OSError:
            pass

    def _save(self) -> None:
        write_private(self.secrets_path, json.dumps(self._secrets, ensure_ascii=False, indent=2), 0o600)

    def set(self, profile_id: str, payload: dict[str, str]) -> None:
        token = self._fernet.encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
        self._secrets[profile_id] = token
        self._save()

    def get(self, profile_id: str) -> dict[str, str]:
        token = self._secrets.get(profile_id)
        if not token:
            return {}
        try:
            raw = self._fernet.decrypt(token.encode("ascii"))
            data = json.loads(raw.decode("utf-8"))
            return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (InvalidToken, ValueError, TypeError):
            return {}

    def delete(self, profile_id: str) -> None:
        if profile_id in self._secrets:
            self._secrets.pop(profile_id, None)
            self._save()

    def ids(self) -> set[str]:
        return set(self._secrets.keys())


class ConnectionStore:
    """Trwały magazyn profili i ustawień aplikacji."""

    def __init__(self, directory: str | os.PathLike | None = None):
        self.dir = Path(directory).expanduser() if directory else config_dir()
        _mkdir_private(self.dir)
        self.connections_path = self.dir / "connections.json"
        self.settings_path = self.dir / "settings.json"
        self.known_hosts_path = self.dir / "known_hosts"
        self.vault = SecretVault(self.dir)
        self._connections: list[dict[str, Any]] = []
        self._settings: dict[str, Any] = {}
        self._load_connections()
        self._load_settings()

    @property
    def secrets_path(self) -> Path:
        return self.vault.secrets_path

    @property
    def key_path(self) -> Path:
        return self.vault.key_path

    # -- ładowanie / zapis ---------------------------------------------------
    def _load_connections(self) -> None:
        if not self.connections_path.exists():
            return
        try:
            raw = json.loads(self.connections_path.read_text(encoding="utf-8"))
            items = raw.get("connections", []) if isinstance(raw, dict) else raw
            if isinstance(items, list):
                self._connections = [ConnectionProfile.from_dict(x).public_dict() for x in items if isinstance(x, dict)]
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Nie udało się odczytać connections.json: %s", exc)
            try:
                self.connections_path.replace(self.connections_path.with_suffix(".json.bak"))
            except OSError:
                pass
            self._connections = []

    def _save_connections(self) -> None:
        payload = {"version": 1, "connections": self._connections}
        write_private(self.connections_path, json.dumps(payload, ensure_ascii=False, indent=2), 0o600)

    def _load_settings(self) -> None:
        if not self.settings_path.exists():
            return
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._settings = raw
        except (OSError, ValueError, TypeError):
            self._settings = {}

    def _save_settings(self) -> None:
        write_private(self.settings_path, json.dumps(self._settings, ensure_ascii=False, indent=2), 0o600)

    # -- ustawienia ----------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        if self._settings.get(key) == value:
            return
        self._settings[key] = value
        try:
            self._save_settings()
        except OSError:
            log.warning("Nie udało się zapisać ustawień.")

    def push_recent(self, profile_id: str, limit: int = 6) -> None:
        recent = [pid for pid in self._settings.get("recent", []) if pid != profile_id and isinstance(pid, str)]
        recent.insert(0, profile_id)
        self.set_setting("recent", recent[:limit])

    def recent_profiles(self, limit: int = 4) -> list[ConnectionProfile]:
        out: list[ConnectionProfile] = []
        for pid in self._settings.get("recent", []):
            prof = self.get(pid, include_secrets=False)
            if prof is not None:
                out.append(prof)
            if len(out) >= limit:
                break
        return out

    # -- profile -------------------------------------------------------------
    def list_profiles(self, include_secrets: bool = False) -> list[ConnectionProfile]:
        saved = self.vault.ids()
        result: list[ConnectionProfile] = []
        for raw in self._connections:
            prof = ConnectionProfile.from_dict(raw)
            has_secret = bool(saved and prof.id in saved and self.vault.get(prof.id))
            if include_secrets and has_secret:
                self._fill_secrets(prof)
            setattr(prof, "_has_secret", has_secret)  # dynamiczny atrybut pomocniczy dla UI
            result.append(prof)
        result.sort(key=lambda p: p.display_name.casefold())
        return result

    def get(self, profile_id: str, include_secrets: bool = True) -> ConnectionProfile | None:
        for raw in self._connections:
            if raw.get("id") == profile_id:
                prof = ConnectionProfile.from_dict(raw)
                has_secret = bool(self.vault.get(profile_id))
                setattr(prof, "_has_secret", has_secret)
                if include_secrets and has_secret:
                    self._fill_secrets(prof)
                return prof
        return None

    def _fill_secrets(self, prof: ConnectionProfile) -> None:
        data = self.vault.get(prof.id)
        if prof.auth_type == "password":
            prof.password = data.get("password", "")
        else:
            prof.passphrase = data.get("passphrase", "")

    def is_saved(self, profile_id: str) -> bool:
        return any(raw.get("id") == profile_id for raw in self._connections)

    def save(self, prof: ConnectionProfile) -> None:
        """Dodaje lub aktualizuje profil (z sejfem haseł)."""
        if not prof.name.strip():
            prof.name = f"{prof.username}@{prof.host}"
        public = prof.public_dict()
        for idx, raw in enumerate(self._connections):
            if raw.get("id") == prof.id:
                self._connections[idx] = public
                break
        else:
            self._connections.append(public)
        self._save_connections()

        secret: dict[str, str] = {}
        if prof.auth_type == "password":
            if prof.save_password and prof.password:
                secret["password"] = prof.password
        else:
            if prof.save_passphrase and prof.passphrase:
                secret["passphrase"] = prof.passphrase
        if secret:
            self.vault.set(prof.id, secret)
        else:
            self.vault.delete(prof.id)
        setattr(prof, "_has_secret", bool(secret))

    def delete(self, profile_id: str) -> None:
        self._connections = [raw for raw in self._connections if raw.get("id") != profile_id]
        self._save_connections()
        self.vault.delete(profile_id)
        recent = [pid for pid in self._settings.get("recent", []) if pid != profile_id]
        if recent != self._settings.get("recent", []):
            self.set_setting("recent", recent)

    def duplicate(self, profile_id: str) -> ConnectionProfile | None:
        original = self.get(profile_id, include_secrets=True)
        if original is None:
            return None
        clone = original.copy()
        clone.id = uuid.uuid4().hex
        base = original.display_name
        existing_names = {p.display_name for p in self.list_profiles()}
        candidate = f"{base} (kopia)"
        counter = 2
        while candidate in existing_names:
            candidate = f"{base} (kopia {counter})"
            counter += 1
        clone.name = candidate
        self.save(clone)
        return clone

    def set_secret(self, profile_id: str, field_name: str, value: str) -> None:
        """Zapisuje pojedynczy sekret (np. hasło podane przy połączeniu)."""
        prof = self.get(profile_id, include_secrets=False)
        if prof is None:
            return
        data = self.vault.get(profile_id)
        prof_public = next((raw for raw in self._connections if raw.get("id") == profile_id), None)
        auth = prof_public.get("auth_type") if prof_public else "password"
        if field_name == "password" and auth != "password":
            return
        if field_name == "passphrase" and auth != "key":
            return
        data[field_name] = value
        self.vault.set(profile_id, data)
        if prof_public is not None:
            key = "save_password" if field_name == "password" else "save_passphrase"
            prof_public[key] = True
        self._save_connections()
