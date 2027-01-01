"""Punkt wejścia aplikacji VPS Pilot."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__


def _ensure_std_streams() -> None:
    """Tryb okienkowy na Windows (PyInstaller) nie ma stdout/stderr — podmień na devnull."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vps-pilot",
        description="VPS Pilot — dwupanelowy klient SFTP, FTP i terminala SSH dla Linuksa i Windows.",
    )
    parser.add_argument("--version", action="version", version=f"VPS Pilot {__version__}")
    parser.add_argument(
        "--config-dir",
        metavar="KATALOG",
        help="niestandardowy katalog konfiguracji (domyślnie ~/.config/vps-pilot lub %%APPDATA%%\\vps-pilot)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    args = build_parser().parse_args(argv)
    if args.config_dir:
        os.environ["VPS_PILOT_CONFIG_DIR"] = os.path.abspath(os.path.expanduser(args.config_dir))

    from PySide6.QtWidgets import QApplication

    from . import theme
    from .config import ConnectionStore
    from .icons import logo_icon
    from .widgets.mainwindow import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("vps-pilot")
    app.setApplicationDisplayName("VPS Pilot")
    app.setOrganizationName("vps-pilot")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("vps-pilot")
    app.setStyle("Fusion")

    theme.init_fonts()
    app.setFont(theme.ui_font(13, 400))
    app.setPalette(theme.build_palette())
    app.setWindowIcon(logo_icon())
    app.setStyleSheet(theme.build_stylesheet())

    store = ConnectionStore(args.config_dir)
    window = MainWindow(store)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
