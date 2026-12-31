#!/usr/bin/env bash
# Instalator VPS Pilot dla Arch Linux (instalacja użytkownika, bez roota).
# Używa pakietów systemowych, jeśli są zainstalowane, albo tworzy .venv przez pip.
set -euo pipefail

APP_ID="vps-pilot"
APP_NAME="VPS Pilot"
SCRIPT_PATH="$0"
SCRIPT_DIR="$(dirname -- "$SCRIPT_PATH")"
APP_DIR="$(cd -- "$SCRIPT_DIR" >/dev/null 2>&1; pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
BIN_DIR="$PREFIX/bin"
DESKTOP_DIR="$PREFIX/share/applications"
ICON_SCALABLE_DIR="$PREFIX/share/icons/hicolor/scalable/apps"
ICON_256_DIR="$PREFIX/share/icons/hicolor/256x256/apps"

SYSTEM_DEPS=0
UNINSTALL=0
PYTHON="${PYTHON:-python}"

usage() {
  cat <<EOF
$APP_NAME — instalator dla Arch Linux

Użycie: ./install.sh [OPCJE]

Opcje:
  --system-deps   zainstaluj zależności przez pacman (sudo) i używaj Pythona systemowego
                  (szybkie; zalecane na Arch: python, pyside6, python-paramiko, python-pyte,
                  python-cryptography) zamiast pobierać PySide6 przez pip do .venv
  --uninstall     usuń launcher, wpis w menu i ikony z \$PREFIX (domyślnie ~/.local)
  -h, --help      ten tekst

Domyślnie: jeśli systemowy Python ma już wymagane biblioteki, instalator ich użyje.
W przeciwnym razie utworzy środowisko .venv w katalogu projektu i zainstaluje
zależności z requirements.txt (pip). Nie wymaga uprawnień roota.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --system-deps) SYSTEM_DEPS=1 ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Nieznana opcja: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

refresh_caches() {
  if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "$PREFIX/share/icons/hicolor" ]; then
    gtk-update-icon-cache -q -t "$PREFIX/share/icons/hicolor" >/dev/null 2>&1 || true
  fi
  if command -v update-desktop-database >/dev/null 2>&1 && [ -d "$DESKTOP_DIR" ]; then
    update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
  fi
}

if [ "$UNINSTALL" -eq 1 ]; then
  rm -f "$BIN_DIR/$APP_ID" "$DESKTOP_DIR/$APP_ID.desktop" "$ICON_SCALABLE_DIR/$APP_ID.svg" "$ICON_256_DIR/$APP_ID.png"
  refresh_caches
  echo "Usunięto $APP_NAME z $PREFIX."
  echo "Pliki projektu i środowisko .venv (jeśli było używane) pozostały w: $APP_DIR"
  echo "Aby usunąć także .venv: rm -rf \"$APP_DIR/.venv\""
  exit 0
fi

# Wykrywanie Arch Linux / pochodnych (EndeavourOS, CachyOS, Manjaro itd.)
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  case " ${ID:-} ${ID_LIKE:-} " in
    *" arch "*) ;;
    *) echo "Uwaga: instalator jest przygotowany dla Arch Linux (wykryto: ${PRETTY_NAME:-nieznany system})." ;;
  esac
fi

PYTHON_BIN="$(command -v "$PYTHON" 2>/dev/null || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "Nie znaleziono Pythona. Na Arch zainstaluj: sudo pacman -S --needed python python-pip" >&2
  exit 1
fi

have_deps() {
  "$1" - <<'PY' >/dev/null 2>&1
import PySide6  # noqa: F401
import cryptography  # noqa: F401
import paramiko  # noqa: F401
import pyte  # noqa: F401
PY
}

USE_SYSTEM=0
if have_deps "$PYTHON_BIN"; then
  USE_SYSTEM=1
fi

if [ "$USE_SYSTEM" -eq 0 ] && [ "$SYSTEM_DEPS" -eq 1 ]; then
  if ! command -v pacman >/dev/null 2>&1; then
    echo "Nie znaleziono pacman - opcja --system-deps wymaga Arch Linux." >&2
    exit 1
  fi
  echo "Instalowanie zależności systemowych przez pacman..."
  if [ "${EUID:-$(id -u)}" -eq 0 ]; then
    pacman -S --needed python pyside6 python-paramiko python-pyte python-cryptography
  else
    sudo pacman -S --needed python pyside6 python-paramiko python-pyte python-cryptography
  fi
  PYTHON_BIN="$(command -v "$PYTHON" 2>/dev/null || true)"
  if [ -z "$PYTHON_BIN" ] || ! have_deps "$PYTHON_BIN"; then
    echo "Błąd: zależności systemowe nadal nie są dostępne dla $PYTHON." >&2
    exit 1
  fi
  USE_SYSTEM=1
fi

if [ "$USE_SYSTEM" -eq 1 ]; then
  RUN_PY="$PYTHON_BIN"
  MODE="systemowe pakiety Arch ($PYTHON_BIN)"
else
  VENV_DIR="$APP_DIR/.venv"
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "Tworzę środowisko wirtualne w $VENV_DIR ..."
    if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
      echo "Nie udało się utworzyć środowiska .venv." >&2
      echo "Na Arch zainstaluj python-pip lub użyj: ./install.sh --system-deps" >&2
      exit 1
    fi
  fi
  echo "Instaluję zależności Pythona w .venv (PySide6 może chwilę się pobierać)..."
  if ! "$VENV_DIR/bin/python" -m pip install --disable-pip-version-check -r "$APP_DIR/requirements.txt"; then
    echo "Nie udało się zainstalować zależności przez pip." >&2
    echo "Spróbuj: ./install.sh --system-deps  (pakiety z repozytoriów Arch)" >&2
    exit 1
  fi
  if ! have_deps "$VENV_DIR/bin/python"; then
    echo "Błąd: zależności nie zostały poprawnie zainstalowane w .venv." >&2
    exit 1
  fi
  RUN_PY="$VENV_DIR/bin/python"
  MODE="środowisko .venv ($VENV_DIR)"
fi

if [ ! -f "$APP_DIR/packaging/vps-pilot.desktop.in" ]; then
  echo "Błąd: brak pliku $APP_DIR/packaging/vps-pilot.desktop.in" >&2
  exit 1
fi

mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_SCALABLE_DIR" "$ICON_256_DIR"

# Launcher uruchamiany z dowolnego katalogu
cat > "$BIN_DIR/$APP_ID" <<EOF
#!/bin/sh
# Launcher $APP_NAME - wygenerowany przez install.sh
export PYTHONPATH="$APP_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$RUN_PY" -m vpspilot "\$@"
EOF
chmod 755 "$BIN_DIR/$APP_ID"

# Wpis w menu aplikacji
sed "s|@EXEC@|\"$BIN_DIR/$APP_ID\"|g" "$APP_DIR/packaging/vps-pilot.desktop.in" > "$DESKTOP_DIR/$APP_ID.desktop"
chmod 644 "$DESKTOP_DIR/$APP_ID.desktop"

# Ikony
install -m 644 "$APP_DIR/vpspilot/resources/vps-pilot.svg" "$ICON_SCALABLE_DIR/$APP_ID.svg"
install -m 644 "$APP_DIR/vpspilot/resources/vps-pilot-256.png" "$ICON_256_DIR/$APP_ID.png"
refresh_caches

echo
echo "Zainstalowano $APP_NAME ($MODE)."
echo "  Launcher:  $BIN_DIR/$APP_ID"
echo "  Menu:      $DESKTOP_DIR/$APP_ID.desktop"
echo "  Ikony:     $ICON_SCALABLE_DIR/$APP_ID.svg, $ICON_256_DIR/$APP_ID.png"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo
    echo "Uwaga: katalog $BIN_DIR nie jest w Twoim PATH."
    echo "Dodaj do ~/.bashrc lub ~/.zshrc:"
    echo "  export PATH=\"$BIN_DIR:\$PATH\""
    ;;
esac
echo
echo "Uruchom z terminala:  $BIN_DIR/$APP_ID"
echo "albo znajdź „VPS Pilot” w menu aplikacji."
