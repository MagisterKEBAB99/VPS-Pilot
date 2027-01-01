"""Testy punktu wejścia i argparse."""
from __future__ import annotations
import pytest
from vpspilot.app import build_parser

def test_help_formats_without_percent_errors(capsys):
    parser = build_parser()
    text = parser.format_help()
    assert "--config-dir" in text and "%APPDATA%" in text and "~/.config/vps-pilot" in text
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--config-dir" in out and "%APPDATA%\\vps-pilot" in out

def test_version_flag(capsys):
    from vpspilot import __version__
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--version"])
    assert exc.value.code == 0
    assert f"VPS Pilot {__version__}" in capsys.readouterr().out
