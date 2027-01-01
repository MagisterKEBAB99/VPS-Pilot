#!/usr/bin/env bash
# Buduje samodzielny plik VPS-Pilot (Linux x86_64, PyInstaller) i pakuje go do tar.gz.
# Użycie (z katalogu głównego repozytorium):
#   ./packaging/linux/build.sh
# Wynik: dist-linux/VPS-Pilot-<wersja>-linux-x86_64.tar.gz
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
    echo "Tworzę środowisko .venv i instaluję zależności..."
    "$PYTHON" -m venv .venv
    .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt pyinstaller
fi

VERSION="$(.venv/bin/python -c 'import vpspilot; print(vpspilot.__version__)')"
echo "Buduję VPS Pilot ${VERSION} (Linux x86_64)..."

.venv/bin/python -m PyInstaller packaging/linux/vps-pilot-linux.spec \
    --noconfirm --distpath dist-linux --workpath build/linux

BIN="dist-linux/VPS-Pilot-${VERSION}-linux-x86_64"
mv -f dist-linux/VPS-Pilot "$BIN"
chmod +x "$BIN"
"$BIN" --version

ARCHIVE="dist-linux/VPS-Pilot-${VERSION}-linux-x86_64.tar.gz"
rm -f "$ARCHIVE"
tar -C dist-linux -czf "$ARCHIVE" "VPS-Pilot-${VERSION}-linux-x86_64"
sha256sum "$ARCHIVE" | tee "${ARCHIVE}.sha256"
echo "Gotowe: $ARCHIVE"
