"""Punkt wejścia dla PyInstaller (Linux) — uruchamia pakiet vpspilot."""

from vpspilot.app import main

if __name__ == "__main__":
    raise SystemExit(main())
