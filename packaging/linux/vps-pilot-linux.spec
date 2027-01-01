# -*- mode: python ; coding: utf-8 -*-
"""Specyfikacja PyInstaller dla VPS Pilot (Linux, pojedynczy plik VPS-Pilot).

Budowanie (z katalogu głównego repozytorium):
    pyinstaller packaging/linux/vps-pilot-linux.spec --noconfirm --distpath dist-linux --workpath build/linux
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent.parent
RESOURCES = ROOT / "vpspilot" / "resources"

a = Analysis(
    [str(Path(SPECPATH) / "entry.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(RESOURCES / "vps-pilot.png"), "vpspilot/resources"),
        (str(RESOURCES / "vps-pilot.svg"), "vpspilot/resources"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VPS-Pilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
