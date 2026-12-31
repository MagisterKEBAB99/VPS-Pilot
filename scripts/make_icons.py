"""Generuje ikony PNG (256 px i 512 px) z pliku SVG."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from vpspilot.icons import RESOURCE_DIR, render_svg_file  # noqa: E402


def main() -> int:
    QApplication(sys.argv[:1])
    svg = RESOURCE_DIR / "vps-pilot.svg"
    for size, filename in ((256, "vps-pilot-256.png"), (512, "vps-pilot.png")):
        target = RESOURCE_DIR / filename
        if not render_svg_file(svg, size, size).save(str(target), "PNG"):
            print(f"Nie udało się zapisać {target}", file=sys.stderr)
            return 1
        print(f"Zapisano {target} ({size}x{size})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
