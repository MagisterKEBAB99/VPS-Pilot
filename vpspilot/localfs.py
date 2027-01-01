"""Operacje na lokalnym systemie plików (Linux i Windows)."""

from __future__ import annotations

import os
import shutil
import stat

from .models import FileEntry

# Systemy plików, których nie pokazujemy w menu szybkiego wyboru lokalizacji.
_PSEUDO_FS = {
    "proc", "sysfs", "tmpfs", "devtmpfs", "devpts", "cgroup", "cgroup2", "pstore", "securityfs",
    "debugfs", "tracefs", "configfs", "fusectl", "mqueue", "hugetlbfs", "rpc_pipefs", "autofs",
    "binfmt_misc", "efivarfs", "bpf", "nsfs", "ramfs", "fuse.gvfsd-fuse", "fuse.portal",
    "squashfs", "selinuxfs", "fdescfs", "fugen", "overlay",
}


def normalize_local_path(path: str, base: str | None = None) -> str:
    """Zamienia wpisany tekst na absolutną, rozwiniętą ścieżkę lokalną."""
    text = (path or "").strip()
    if not text:
        return os.path.expanduser("~")
    text = os.path.expandvars(os.path.expanduser(text))
    if base and not os.path.isabs(text):
        text = os.path.join(base, text)
    return os.path.abspath(text)


def local_parent(path: str) -> str:
    p = os.path.abspath(path)
    parent = os.path.dirname(p)
    return parent if parent and parent != p else p


def list_local(path: str) -> list[FileEntry]:
    """Listuje katalog lokalny. Rzuca OSError przy braku dostępu."""
    entries: list[FileEntry] = []
    with os.scandir(path) as it:
        for de in it:
            try:
                lst = de.stat(follow_symlinks=False)
            except OSError:
                continue
            is_link = stat.S_ISLNK(lst.st_mode)
            is_dir = stat.S_ISDIR(lst.st_mode)
            eff = lst
            if is_link:
                try:
                    eff = de.stat(follow_symlinks=True)
                    is_dir = stat.S_ISDIR(eff.st_mode)
                except OSError:
                    # dowiązanie zerwane / bez dostępu
                    is_dir = False
            entries.append(
                FileEntry(
                    name=de.name,
                    path=os.path.join(path, de.name),
                    is_dir=is_dir,
                    is_link=is_link,
                    size=0 if is_dir else int(eff.st_size),
                    mtime=float(eff.st_mtime),
                    mode=int(lst.st_mode),
                )
            )
    return entries


def local_free_space(path: str) -> int | None:
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return None


def _unescape_mount(value: str) -> str:
    # /proc/mounts escapuje spacje i znaki specjalne jako \040 itd.
    out = value
    for code in ("040", "011", "012", "134"):
        out = out.replace("\\" + code, chr(int(code, 8)))
    return out


def local_roots() -> list[tuple[str, str, str]]:
    """Lista (etykieta, ścieżka, ikona) do szybkiego wyboru lokalizacji."""
    home = os.path.expanduser("~")
    roots: list[tuple[str, str, str]] = []

    def add(label: str, path: str, icon: str = "hard-drive") -> None:
        path = os.path.abspath(path)
        if any(p == path for _, p, _ in roots):
            return
        roots.append((label, path, icon))

    if os.name == "nt":
        add("Katalog domowy", home, "home")
        for sub, label in (("Desktop", "Pulpit"), ("Documents", "Dokumenty"), ("Downloads", "Pobrane")):
            candidate = os.path.join(home, sub)
            if os.path.isdir(candidate):
                add(label, candidate, "folder")
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                add(f"Dysk {letter}:", drive, "hard-drive")
        return roots

    # Linux (Arch i pochodne)
    add("Katalog domowy", home, "home")
    add("System plików /", "/", "hard-drive")
    for common, label in (("/home", "/home"), ("/mnt", "/mnt"), ("/media", "/media"), ("/run/media", "/run/media")):
        if os.path.isdir(common):
            add(label, common, "folder")

    # Montowania z /proc/self/mounts (pamięci USB, dyski, udziały sieciowe).
    try:
        with open("/proc/self/mounts", "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        lines = []

    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        device = _unescape_mount(parts[0])
        mountpoint = _unescape_mount(parts[1])
        fstype = parts[2]
        if fstype in _PSEUDO_FS or mountpoint in ("/", "/home", "/mnt", "/media", "/run/media"):
            continue
        if not os.path.isdir(mountpoint):
            continue
        interesting = (
            mountpoint.startswith(("/mnt/", "/media/", "/run/media/", "/home/"))
            or device.startswith(("/dev/sd", "/dev/nvme", "/dev/mmcblk", "/dev/disk/by-label/", "/dev/disk/by-uuid/"))
        )
        if not interesting:
            continue
        if device.startswith("/dev/loop"):
            continue
        label = mountpoint
        if len(roots) < 16:
            add(label, mountpoint, "hard-drive")
    return roots


def local_mkdir(path: str) -> None:
    os.mkdir(path)


def local_rename(old: str, new: str) -> None:
    os.rename(old, new)


def local_delete(path: str) -> None:
    """Trwale usuwa plik, dowiązanie lub katalog rekurencyjnie."""
    lst = os.lstat(path)
    if stat.S_ISDIR(lst.st_mode) and not stat.S_ISLNK(lst.st_mode):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def local_exists(path: str) -> bool:
    return os.path.lexists(path)


def default_local_dir() -> str:
    home = os.path.expanduser("~")
    return home if os.path.isdir(home) else (os.path.expanduser("~") or os.getcwd())


def display_path(path: str) -> str:
    """Skraca katalog domowy do ~ na potrzeby UI."""
    try:
        home = os.path.expanduser("~")
        if path == home:
            return "~"
        if path.startswith(home + os.sep):
            return "~" + path[len(home):]
    except Exception:
        pass
    return path
