"""Wspólny model wpisu plikowego (lokalny i zdalny)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class FileEntry:
    name: str
    path: str
    is_dir: bool
    is_link: bool = False
    size: int = 0
    mtime: float = 0.0
    mode: int = 0
    owner: str = ""
    group: str = ""
