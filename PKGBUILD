# Maintainer: VPS Pilot <vps-pilot@localhost>
pkgname=vps-pilot
pkgver=1.0.11
pkgrel=1
pkgdesc="Dwupanelowy klient SFTP i SSH z terminalem, w stylu WinSCP (PySide6)"
arch=('any')
license=('MIT')
depends=('python' 'pyside6' 'python-paramiko' 'python-pyte' 'python-cryptography')
source=()
sha256sums=()

package() {
  local src="$startdir"

  # Pakiet Pythona (bez testĂłw i skryptĂłw deweloperskich)
  install -d "$pkgdir/usr/lib/vps-pilot"
  cp -r "$src/vpspilot" "$pkgdir/usr/lib/vps-pilot/vpspilot"
  find "$pkgdir/usr/lib/vps-pilot/vpspilot" -type d -name '__pycache__' -prune -exec rm -rf {} +
  find "$pkgdir/usr/lib/vps-pilot/vpspilot" -type f -name '*.pyc' -delete

  # Launcher systemowy
  install -Dm755 "$src/packaging/vps-pilot" "$pkgdir/usr/bin/vps-pilot"

  # Wpis w menu aplikacji
  install -d "$pkgdir/usr/share/applications"
  sed 's|@EXEC@|/usr/bin/vps-pilot|g' "$src/packaging/vps-pilot.desktop.in" > "$pkgdir/usr/share/applications/vps-pilot.desktop"
  chmod 644 "$pkgdir/usr/share/applications/vps-pilot.desktop"

  # Ikony
  install -Dm644 "$src/vpspilot/resources/vps-pilot.svg" "$pkgdir/usr/share/icons/hicolor/scalable/apps/vps-pilot.svg"
  install -Dm644 "$src/vpspilot/resources/vps-pilot-256.png" "$pkgdir/usr/share/icons/hicolor/256x256/apps/vps-pilot.png"

  # Licencja i dokumentacja
  install -Dm644 "$src/LICENSE" "$pkgdir/usr/share/licenses/vps-pilot/LICENSE"
  install -Dm644 "$src/THIRD_PARTY_NOTICES.md" "$pkgdir/usr/share/licenses/vps-pilot/THIRD_PARTY_NOTICES.md"
  install -Dm644 "$src/README.md" "$pkgdir/usr/share/doc/vps-pilot/README.md"
}
