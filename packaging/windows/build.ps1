# Buduje samodzielny plik VPS-Pilot.exe (Windows x64) i pakuje go do ZIP.
# Użycie (z katalogu głównego repozytorium, w PowerShell):
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Wynik: dist\VPS-Pilot.exe oraz dist\VPS-Pilot-<wersja>-windows-x64.zip

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root

$Version = (& "$Root\.venv\Scripts\python.exe" -c "import vpspilot; print(vpspilot.__version__)" 2>$null)
if (-not $Version) {
    Write-Host "Tworze srodowisko .venv i instaluje zaleznosci..."
    py -m venv "$Root\.venv"
    & "$Root\.venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "$Root\requirements.txt" pyinstaller
    $Version = (& "$Root\.venv\Scripts\python.exe" -c "import vpspilot; print(vpspilot.__version__)")
}

Write-Host "Buduje VPS Pilot $Version (Windows x64)..."
& "$Root\.venv\Scripts\python.exe" -m PyInstaller "$Root\packaging\windows\VPS-Pilot.spec" --noconfirm --distpath "$Root\dist" --workpath "$Root\build\pyinstaller"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller zakonczyl sie bledem." }

$Exe = Join-Path $Root "dist\VPS-Pilot.exe"
if (-not (Test-Path $Exe)) { throw "Nie znaleziono pliku dist\VPS-Pilot.exe" }

$Zip = Join-Path $Root "dist\VPS-Pilot-$Version-windows-x64.zip"
Remove-Item -Force $Zip -ErrorAction SilentlyContinue
$Readme = Join-Path $Root "build\windows-README.txt"
@"
VPS Pilot $Version - wersja dla Windows (x64)

Uruchomienie: rozpakuj archiwum i uruchom VPS-Pilot.exe (nie wymaga instalacji Pythona).

Konfiguracja i zapisane polaczenia: %APPDATA%\vps-pilot
Pliki tymczasowe edycji: %LOCALAPPDATA%\vps-pilot\cache

Szczegoly i skroty: https://github.com/MagisterKEBAB99/VPS-Pilot
"@ | Set-Content -Path $Readme -Encoding UTF8
Compress-Archive -Path $Exe, $Readme -DestinationPath $Zip -Force
Write-Host "Gotowe: $Zip"
