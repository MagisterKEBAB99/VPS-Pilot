# VPS Pilot

**Nowoczesny, dwupanelowy klient SFTP, FTP i SSH dla Arch Linux i Windows** — w duchu WinSCP, napisany w Pythonie z PySide6 (Qt 6).
Zarządzaj plikami na VPS lub hostingu (SFTP albo FTP), przesyłaj je w obie strony z kolejką i postępem, a równolegle pracuj w terminalu SSH — wszystko w jednym ciemnym interfejsie. Program sam sprawdza też, czy na GitHubie jest nowsza wersja.

## Szybki start (Windows)

Pobierz **[instalator `VPS-Pilot-1.0.12-setup.exe` z najnowszego wydania](https://github.com/MagisterKEBAB99/VPS-Pilot/releases/latest)** i uruchom go — zainstaluje program w `%LOCALAPPDATA%\Programs\VPS Pilot`, doda skróty w menu Start i na pulpicie oraz włączy automatyczne aktualizacje (instalacja per-user, bez uprawnień administratora). Wersja przenośna bez instalacji: `VPS-Pilot-1.0.12-windows-x64.zip` lub sam `VPS-Pilot.exe`.

> Plik nie jest podpisany certyfikatem, więc SmartScreen może pokazać „Windows chronił komputer”. Wybierz **Więcej informacji → Uruchom mimo to**.

Konfiguracja i zapisane połączenia trafiają do `%APPDATA%\vps-pilot`, a pliki robocze edycji do `%LOCALAPPDATA%\vps-pilot\cache` (aktualizacje i deinstalacja ich nie usuwają). Szczegóły: [Instalacja na Windows](#instalacja-na-windows).

## Szybki start (Arch Linux)

```bash
git clone https://github.com/MagisterKEBAB99/VPS-Pilot.git
cd VPS-Pilot

# Wariant 1 (zalecany): zbuduj i zainstaluj pakiet Arch
makepkg -si

# Wariant 2 (bez roota): instalator użytkownika korzystający z pakietów systemowych
chmod +x install.sh && ./install.sh --system-deps

vps-pilot
```

W [wydaniach na GitHubie](https://github.com/MagisterKEBAB99/VPS-Pilot/releases/latest) jest też archiwum źródeł dla Linuksa `VPS-Pilot-1.0.12-linux.tar.gz` (z instalatorem `install.sh`, `PKGBUILD` oraz skryptem budującym samodzielny plik binarny `VPS-Pilot-1.0.12-linux-x86_64` przez PyInstaller) — szczegóły w sekcji [Instalacja na Arch Linux](#instalacja-na-arch-linux).

Po uruchomieniu: **Nowe połączenie** → wybierz protokół **SFTP / SSH** albo **FTP** → host, port (22 dla SFTP lub 21 dla FTP), użytkownik i hasło (dla SFTP też klucz SSH) → **Połącz**. Szczegółowe instrukcje, skróty i rozwiązywanie problemów znajdziesz w dalszej części README.

![Główne okno VPS Pilot](screenshots/main.png)

## Funkcje

- **Profile połączeń** — protokół **SFTP / SSH** lub **FTP**, nazwa, host, port (domyślnie 22 dla SFTP, 21 dla FTP), użytkownik, hasło lub klucz prywatny (OpenSSH/PEM: RSA, ECDSA, Ed25519), katalog startowy lokalny i zdalny, szyfrowane zapamiętywanie haseł, wyszukiwanie, edycja, duplikowanie i usuwanie profili.
- **Szybkie połączenie** — połączenie bez zapisywania profilu (opcjonalnie można je zapisać).
- **Obsługa FTP** — zwykły FTP (np. hosting shared z vsftpd), osobne połączenie danych dla każdego transferu (listowanie i transfery się nie blokują), obsługa polskich znaków w nazwach, tworzenie plików i katalogów, zmiana nazwy, usuwanie rekurencyjne, pobieranie i wysyłanie w tle. Dla FTP terminal SSH i `chmod` są niedostępne (serwer FTP ich nie obsługuje).
- **Import serwerów z WinSCP i FileZilla** — jeden przycisk „Importuj serwery…”, który odczytuje zapisane sesje z obu programów (wraz z hasłami), scala duplikaty, pomija już istniejące i nieobsługiwane protokoły, a wybrane serwery zapisuje jako profile VPS Pilot. Szczegóły w sekcji [Import serwerów z WinSCP i FileZilla](#import-serwerów-z-winscp-i-filezilla).
- **Dwupanelowy menedżer plików** — komputer lokalny po lewej, serwer VPS po prawej; osobne stosy nawigacji, pasek ścieżki (wpisywanie ścieżek, `~`, ścieżki względne), sortowanie po kolumnach, zaznaczanie wielokrotne, skrót do katalogu domowego.
- **Pełen zestaw operacji** — nowy folder, **nowy plik** (pusty plik w bieżącym katalogu panelu lokalnego lub zdalnego), zmiana nazwy, trwałe usuwanie rekurencyjne (w tle, z oknem postępu i przyciskiem **Anuluj** — również dużych katalogów), uprawnienia `chmod` w wygodnym oknie (checkboxy + tryb ósemkowy), kopiowanie ścieżek, otwieranie plików lokalnych w aplikacji systemowej, wolne miejsce na dysku lokalnym i zdalnym (`df`).
- **Kopiowanie, przenoszenie, wytnij/wklej** — `Ctrl+C` (kopiuj), `Ctrl+X` (wytnij), `Ctrl+V` (wklej) oraz pozycje w menu kontekstowym paneli. Działa dla plików i folderów: lokalnie, zdalnie (SFTP/FTP) oraz między komputerem a serwerem; wycięte elementy są wyszarzone, a operacja przenoszenia lub kopiowania w tle ma okno postępu i **Anuluj**.
- **Otwórz w… (edytory jak w Dolphinie)** — menu „Otwórz w: &lt;domyślny edytor&gt;” oraz podmenu z edytorami zainstalowanymi na komputerze: na Linuksie Kate, Code - OSS/VSCodium, KWrite, Gedit, GNOME Text Editor, Mousepad, Micro, Vim, Neovim; na Windows Visual Studio Code, VSCodium, Notepad++, Sublime Text, Notatnik, Micro, Vim, Neovim (w Windows Terminal) oraz „Inny program…”. Pliki zdalne są pobierane do katalogu roboczego, a każdy zapis w edytorze jest automatycznie wysyłany na serwer.
- **Transfery** — wysyłanie i pobieranie plików oraz całych katalogów (również pustych), dwa równoległe transfery, pasek postępu, prędkość, anulowanie, ponawianie, czyszczenie ukończonych, obsługa konfliktów nazw (pomiń / nadpisz wszystkie / anuluj). Pliki są przesyłane przez plik tymczasowy i atomowo podmieniane, więc przerwany transfer nie uszkadza istniejącego pliku. Kolejka obsługuje też tysiące plików naraz — panel pokazuje ograniczone okno zadań (aktywne + najnowsze zakończone/błędy), a wszystkie pliki są przetwarzane w tle.
- **Drag & drop** — przeciągnij pliki z menedżera systemowego na panel serwera (wysyłka) lub lokalny (kopiowanie), z panelu lokalnego na serwer (kopiowanie), z serwera na komputer (pobieranie). W obrębie tego samego panelu przeciągnięcie **przenosi** (`Shift` lub domyślnie), a `Ctrl` wymusza kopiowanie; między panelami domyślnie kopiuje, a `Shift` przenosi. Upuszczenie na folder przenosi/kopiuje do tego folderu; konflikty nazw obsługuje okno „Pomiń / Nadpisz wszystkie”.
- **Terminal SSH** — pełny emulator ANSI/VT (pyte) na kanale powłoki: 16 kolorów, 256 kolorów i truecolor, pogrubienie/kursywa/podkreślenie, historia 5000 linii, przewijanie kółkiem, zaznaczanie tekstu myszą (także dwuklikiem), kopiowanie/wklejanie, obsługa `SIGWINCH` przy zmianie rozmiaru okna.
- **Wiele sesji** — wiele otwartych połączeń w zakładkach, osobny stan każdej sesji, zamykanie z ostrzeżeniem przy aktywnych transferach, przywracanie geometrii okna.
- **Bezpieczeństwo** — weryfikacja kluczy hostów (TOFU z odciskiem SHA-256 i zapisem w `known_hosts`), hasła szyfrowane lokalnie (Fernet), restrykcyjne uprawnienia plików konfiguracji. Uwaga: zwykły FTP przesyła login, hasło i pliki jawnie (bez szyfrowania) — wybieraj go tylko, gdy serwer nie oferuje SFTP/SSH.
- **Aktualizacje** — program sprawdza przy starcie GitHub Releases i pokazuje okno z informacją o nowej wersji. Na Windows przycisk **Pobierz i zainstaluj** pobiera instalator w programie (z paskiem postępu i weryfikacją SHA-256), zamyka program, instaluje nową wersję i uruchamia ją ponownie. Przycisk sprawdzania jest też na pasku statusu, a automatyczne sprawdzanie można wyłączyć w oknie aktualizacji.
- **Arch Linux i Linux** — instalator użytkownika (`install.sh`), natywny `PKGBUILD` (`makepkg -si`), wpis `.desktop`, ikony hicolor, launcher w `/usr/bin` lub `~/.local/bin`, archiwum źródeł w wydaniu oraz skrypt `packaging/linux/build.sh` budujący samodzielny plik binarny (PyInstaller, bez instalacji Pythona).
- **Windows** — instalator Inno Setup (`VPS-Pilot-<wersja>-setup.exe`: instalacja per-user w `%LOCALAPPDATA%\Programs\VPS Pilot`, skróty w menu Start i na pulpicie, deinstalator, bez UAC), a także przenośny `VPS-Pilot.exe` i ZIP (PyInstaller, jeden plik, bez konsoli), ikona i metadane wersji EXE oraz skrypt `packaging\windows\build.ps1` budujący EXE, ZIP i instalator.

### Zrzuty ekranu

| Terminal SSH | Kolejka transferów |
| --- | --- |
| ![Terminal SSH](screenshots/terminal.png) | ![Kolejka transferów](screenshots/transfers.png) |

![Nowe połączenie](screenshots/connection.png)

## Instalacja na Arch Linux

Wymagania: Arch Linux (lub pochodny: EndeavourOS, CachyOS, Manjaro…), Python ≥ 3.10 (w repozytorium Arch obecnie 3.14), sieć do pobrania pakietów. W repozytoriach Arch dostępne są wszystkie zależności:

| Zależność | Pakiet Arch | Wersja w repo (testowana) |
| --- | --- | --- |
| Qt 6 dla Pythona | `pyside6` | 6.12.1 |
| SSH/SFTP | `python-paramiko` | 5.1.0 |
| Emulator terminala | `python-pyte` | 0.8.2 |
| Kryptografia (Fernet, klucze) | `python-cryptography` | 51.0.1 |

### Sposób 0 — archiwum źródeł z wydania (Linux)

W [najnowszym wydaniu](https://github.com/MagisterKEBAB99/VPS-Pilot/releases/latest) obok wersji dla Windows jest `VPS-Pilot-1.0.12-linux.tar.gz` — kompletne źródła z `install.sh`, `PKGBUILD` i skryptem budującym samodzielny plik binarny:

```bash
tar -xzf VPS-Pilot-1.0.12-linux.tar.gz
cd VPS-Pilot-1.0.12

# instalacja jak na Arch Linux (z pakietów systemowych lub z .venv):
./install.sh --system-deps     # albo: ./install.sh / makepkg -si

# opcjonalnie: samodzielny plik binarny na Twojej dystrybucji (PyInstaller):
./packaging/linux/build.sh     # wynik: dist-linux/VPS-Pilot-1.0.12-linux-x86_64
```

Skrypt `packaging/linux/build.sh` tworzy w razie potrzeby `.venv`, instaluje zależności i PyInstaller, a następnie buduje jednoplikowy program dla x86_64 (obok niego powstaje archiwum `.tar.gz`). Zbudowany plik nie wymaga Pythona ani Qt w systemie; konfiguracja trafia do `~/.config/vps-pilot`.

### Sposób 1 — pakiet Arch (`PKGBUILD`, zalecany)

```bash
cd VpsPilot
sudo pacman -S --needed base-devel python pyside6 python-paramiko python-pyte python-cryptography
makepkg -si
vps-pilot
```

`PKGBUILD` instaluje aplikację do `/usr/lib/vps-pilot`, launcher `/usr/bin/vps-pilot`, wpis w menu i ikony. Odinstalowanie: `sudo pacman -Rns vps-pilot`.

### Sposób 2 — `install.sh` z pakietami systemowymi

Instaluje launcher i wpis w menu w `~/.local` (bez roota); jedynie `pacman` poprosi o hasło, jeśli brakuje pakietów:

```bash
chmod +x install.sh
./install.sh --system-deps
```

Jeśli zależności systemowe są już zainstalowane, wystarczy `./install.sh` — skrypt użyje systemowego Pythona i nie pobierze niczego przez `pip`.

### Sposób 3 — `install.sh` z izolowanym środowiskiem `.venv`

Gdy nie chcesz korzystać z `pacman`/`sudo` (np. brak uprawnień administratora):

```bash
chmod +x install.sh
./install.sh
```

Skrypt utworzy `.venv` w katalogu projektu i zainstaluje z `requirements.txt` pakiet `PySide6` (przez `pip`, może to zająć kilka minut i ~300 MB). Pozostałe biblioteki są znacznie mniejsze.

Po instalacji uruchom `vps-pilot` (lub `~/.local/bin/vps-pilot`, jeśli katalog nie jest w `PATH`) albo znajdź **VPS Pilot** w menu aplikacji.

### Odinstalowanie instalacji użytkownika

```bash
./install.sh --uninstall
rm -rf .venv            # opcjonalnie: usuń środowisko utworzone przez instalator
```

Konfiguracja i zapisane połączenia znajdują się w `~/.config/vps-pilot` i nie są usuwane automatycznie.

## Instalacja na Windows

Wymagania: Windows 10/11 (x64). Do instalacji nie są potrzebne uprawnienia administratora ani Python.

### Sposób 1 — instalator (zalecany)

1. Otwórz [najnowsze wydanie](https://github.com/MagisterKEBAB99/VPS-Pilot/releases/latest) i pobierz `VPS-Pilot-1.0.12-setup.exe`.
2. Uruchom instalator. Jeśli SmartScreen pokaże ostrzeżenie o niepodpisanym pliku, wybierz **Więcej informacji → Uruchom mimo to**.
3. Instalator (Inno Setup) instaluje program per-user w `%LOCALAPPDATA%\Programs\VPS Pilot\VPS-Pilot.exe`, tworzy skrót w menu Start i (opcjonalnie, domyślnie zaznaczone) na pulpicie, dodaje wpis do „Aplikacje i funkcje” oraz od razu uruchamia VPS Pilot.
4. Kolejne wersje pobierają się i instalują w programie: okno aktualizacji → **Pobierz i zainstaluj** → program zamyka się, instalator po cichu podmienia pliki i uruchamia nową wersję.
5. Odinstalowanie: **Ustawienia → Aplikacje → VPS Pilot → Odinstaluj** (albo `%LOCALAPPDATA%\Programs\VPS Pilot\unins000.exe`). Konfiguracja w `%APPDATA%\vps-pilot` zostaje.

### Sposób 2 — wersja przenośna (bez instalacji) z wydania

1. Pobierz `VPS-Pilot-1.0.12-windows-x64.zip` (albo sam `VPS-Pilot.exe`) z [najnowszego wydania](https://github.com/MagisterKEBAB99/VPS-Pilot/releases/latest).
2. Rozpakuj w dowolnym katalogu i uruchom `VPS-Pilot.exe` (SmartScreen — jak wyżej).
3. Wersja przenośna też sprawdza aktualizacje, ale przycisk pobierania otwiera instalator w przeglądarce (auto-instalacja działa dla wydania z plikiem `setup.exe`).

### Sposób 3 — uruchomienie ze źródeł (Python 3.10+)

```powershell
git clone https://github.com/MagisterKEBAB99/VPS-Pilot.git
cd VPS-Pilot

py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m vpspilot
```

### Sposób 4 — zbudowanie EXE, ZIP i instalatora

```powershell
git clone https://github.com/MagisterKEBAB99/VPS-Pilot.git
cd VPS-Pilot

# opcjonalnie: Inno Setup 6 (potrzebny do instalatora)
winget install JRSoftware.InnoSetup --scope user

powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

Skrypt tworzy w razie potrzeby `.venv`, instaluje zależności i PyInstaller, a następnie buduje:

- `dist\VPS-Pilot.exe` — przenośny program (PyInstaller, jeden plik, ok. 50 MB, bez konsoli),
- `dist\VPS-Pilot-1.0.12-windows-x64.zip` — archiwum wersji przenośnej,
- `dist\VPS-Pilot-1.0.12-setup.exe` — instalator Inno Setup (jeśli `ISCC.exe` jest w `PATH` lub w typowej lokalizacji Inno Setup 6).

Konfiguracja i zapisane połączenia na Windows trafiają do `%APPDATA%\vps-pilot` (pliki robocze edycji: `%LOCALAPPDATA%\vps-pilot\cache`) i nie są usuwane automatycznie przy aktualizacji, deinstalacji ani usunięciu EXE.

## Pierwsze kroki

1. Kliknij **Nowe połączenie** (lub **Szybkie połączenie**, jeśli nie chcesz zapisywać profilu).
2. Wybierz protokół: **SFTP / SSH** (port 22) albo **FTP** (port 21).
3. Podaj nazwę, host/IP, port, użytkownika oraz sposób uwierzytelniania:
   - **Hasło** — możesz zaznaczyć „Zapamiętaj hasło (szyfrowane lokalnie)” (dla FTP dostępne jest tylko logowanie hasłem);
   - **Klucz SSH** (tylko SFTP) — wskaż plik klucza (np. `~/.ssh/id_ed25519`) i ewentualne hasło klucza.
4. Przy pierwszym połączeniu z nowym hostem pojawi się okno z **odciskiem SHA-256 klucza hosta** — porównaj go z kluczem na serwerze i zaufaj tylko, jeśli się zgadza (dotyczy SFTP/SSH).
5. Po połączeniu zobaczysz dwa panele plików. Zaznacz elementy po lewej i użyj przycisku **Wyślij** (lub `F5`), albo po prawej i **Pobierz** (`F6`). Dwuklik na pliku zdalnym pobiera go do bieżącego katalogu lokalnego; dwuklik na katalogu wchodzi do niego.

## Skróty klawiszowe

| Skrót | Działanie |
| --- | --- |
| `F5` | Wyślij zaznaczone na serwer (gdy aktywna tabela plików) |
| `F6` | Pobierz zaznaczone z serwera |
| `F7` | Nowy folder w aktywnym panelu |
| `Shift+F7` | Nowy plik w aktywnym panelu |
| `F2` | Zmień nazwę zaznaczonego elementu (jeden) |
| `Delete` | Usuń zaznaczone elementy (z potwierdzeniem) |
| `Backspace` | Katalog nadrzędny w aktywnym panelu |
| `Ctrl+C` | Kopiuj zaznaczone pliki/foldery do schowka (gdy aktywna tabela plików) |
| `Ctrl+X` | Wytnij zaznaczone pliki/foldery (przygotuj do przeniesienia) |
| `Ctrl+V` | Wklej schowek do bieżącego katalogu aktywnego panelu |
| `Ctrl+L` | Fokus na pasku ścieżki aktywnego panelu |
| `Ctrl+R` | Odśwież oba panele |
| `Ctrl+N` | Nowe połączenie (w terminalu wysyła `Ctrl+N` do powłoki) |
| `Ctrl+K` | Szybkie połączenie (w terminalu wysyła `Ctrl+K`) |
| `Ctrl+F` | Wyszukiwanie w panelu połączeń (w terminalu wysyła `Ctrl+F`) |
| `Ctrl+Shift+W` | Zamknij bieżącą sesję |
| `Ctrl+Shift+C` / `Ctrl+Shift+V` | Kopiuj zaznaczenie / wklej w terminalu |
| `Ctrl+Insert` / `Shift+Insert` | Kopiuj / wklej w terminalu |

Skróty `F2`, `F5`–`F7`, `Delete` i `Backspace` działają tylko wtedy, gdy fokus jest w tabeli plików — dzięki temu w terminalu klawisze funkcyjne (np. `F5`/`F6` w `htop` lub `mc`) trafiają do aplikacji na serwerze. Menu kontekstowe paneli (prawy przycisk myszy) zawiera wszystkie operacje na plikach.

## Kopiowanie, przenoszenie i drag & drop

- **Schowek plików (Ctrl+C / Ctrl+X / Ctrl+V):** wybierz jeden lub wiele plików/folderów w panelu lokalnym albo zdalnym, naciśnij `Ctrl+C` (kopiuj) lub `Ctrl+X` (wytnij — elementy zostają wyszarzone), przejdź do katalogu docelowego w dowolnym panelu i naciśnij `Ctrl+V`. Te same akcje są w menu kontekstowym paneli („Kopiuj”, „Wytnij”, „Wklej”).
- **Kierunki:** lokalnie→lokalnie, zdalnie→zdalnie (SFTP i FTP), komputer→serwer (kopiowanie przez kolejkę transferów, przenoszenie w tle z usuwaniem źródła) oraz serwer→komputer (kopiowanie przez kolejkę, przenoszenie w tle). Pliki są kopiowane przez plik tymczasowy i podmieniane atomowo.
- **Kopiowanie do tego samego katalogu** tworzy „nazwa (kopia)”, „nazwa (kopia 2)”… (również dla folderów). Przenoszenie w to samo miejsce jest ignorowane, a próba skopiowania folderu do jego wnętrza jest blokowana z komunikatem.
- **Konflikty nazw:** jeśli w katalogu docelowym istnieje już element o tej samej nazwie, pojawia się okno „Pomiń istniejące / Nadpisz wszystkie / Anuluj”; nadpisanie folderu zastępuje całe istniejące drzewo.
- **Operacje w tle:** kopiowanie i przenoszenie (poza kopiowaniem między panelem a serwerem, które idzie przez kolejkę transferów) pokazuje niemieszczające się w pasku zadań okno postępu z licznikiem plików, rozmiarem, bieżącą ścieżką i przyciskiem **Anuluj**. Po zakończeniu panele się odświeżają, a wynik (sukces / anulowanie / błędy) pokazuje toast lub okno błędu. Schowek „wytnij” jest czyszczony po przeniesieniu.
- **Drag & drop:** w tym samym panelu przeciągnięcie domyślnie **przenosi**, a z wciśniętym `Ctrl` kopiuje; między panelami domyślnie **kopiuje** (wysyła/pobiera), a z `Shift` przenosi. Upuszczenie na wiersz folderu kieruje operację do tego folderu; pliki przeciągnięte z Eksploratora Windows na panel zdalny są wysyłane, a na panel lokalny — kopiowane do bieżącego katalogu. Schowek plików działa w obrębie jednej karty sesji.

## Bezpieczeństwo

- **Hasła** są zapisywane wyłącznie po zaznaczeniu odpowiedniej opcji. Na Linuksie trafiają do `~/.config/vps-pilot/secrets.json` (na Windows: `%APPDATA%\vps-pilot\secrets.json`) w postaci zaszyfrowanej (Fernet: AES-128-CBC + HMAC-SHA256). Klucz szyfrujący leży w `secret.key` w tym samym katalogu; na Linuksie pliki sekretów mają uprawnienia `0600`, a katalog konfiguracji `0700` (na Windows pliki są chronione uprawnieniami profilu użytkownika w `%APPDATA%`). Plik `connections.json` nigdy nie zawiera haseł ani fraz kluczy.
- Hasła można w ogóle nie zapisywać — aplikacja zapyta o nie przy każdym połączeniu (z opcją zapamiętania).
- **Klucze prywatne** nie są kopiowane ani modyfikowane — aplikacja wczytuje je tylko do pamięci. Obsługiwane są klucze OpenSSH i PEM (RSA, ECDSA, Ed25519), także zaszyfrowane hasłem, oraz certyfikaty `*-cert.pub`. Pliki PuTTY `.ppk` trzeba przekonwertować: `puttygen klucz.ppk -O private-openssh -o ~/.ssh/id_ed25519`.
- **Klucze hostów** są weryfikowane. Nieznany host wymaga potwierdzenia odcisku SHA-256; zaakceptowane klucze trafiają do `known_hosts` w katalogu konfiguracji (`~/.config/vps-pilot/known_hosts` na Linuksie, `%APPDATA%\vps-pilot\known_hosts` na Windows; na Linuksie `0600`). Zmiana klucza hosta jest traktowana jako błąd bezpieczeństwa (jak w OpenSSH). Aplikacja honoruje też `~/.ssh/known_hosts` (na Windows `%USERPROFILE%\.ssh\known_hosts`) i systemowy `/etc/ssh/ssh_known_hosts` na Linuksie.
- Uwaga: klucz sejfu chroni hasła przed przypadkowym odczytem (np. w kopii zapasowej lub przez innego użytkownika systemu), ale nie przed złośliwym kodem działającym jako zalogowany użytkownik. Do ochrony sprzętowej/agentowej używaj `ssh-agent` lub zewnętrznego menedżera sekretów.
- **FTP** to protokół bez szyfrowania: login, hasło i przesyłane pliki idą jawnie. Aplikacja ostrzega o tym w oknie połączenia — używaj FTP tylko wtedy, gdy serwer (np. hosting shared) nie oferuje SFTP/SSH. Hasło FTP jest przechowywane w tym samym szyfrowanym sejfie Fernet.

## Terminal — szczegóły i ograniczenia

- Emulacja przez `pyte` z terminalem `xterm-256color`: obsługa kolorów 16/256/truecolor, atrybutów tekstu, przewijania, historii 5000 linii, zmiany rozmiaru (`window-change` + `SIGWINCH`).
- Zaznaczanie: przeciągnij myszą; dwuklik zaznacza słowo; `Ctrl+Shift+C` kopiuje, `Ctrl+Shift+V` wkleja. Menu kontekstowe ma też „Zaznacz wszystko” i „Przewiń do dołu”.
- Kółko myszy przewija historię. Kursor jest statyczny (bez animacji migania), więc nie rozprasza.
- Brak obsługi raportowania myszy w aplikacjach TUI (np. klikanie w `htop`/`vim` myszą) oraz wklejania bracketed-paste — `vim`, `nano`, `htop`, `systemctl`, `mc` działają klawiaturowo. To świadome ograniczenie lekkiego emulatora; do zaawansowanych TUI można użyć zwykłego `ssh` w osobnym oknie.
- Terminal uruchamia się leniwie przy pierwszym przełączeniu na zakładkę **Terminal**; po zerwaniu połączenia można go uruchomić ponownie przyciskiem **Uruchom ponownie**.
- Terminal SSH (`Pliki` / `Terminal`) jest dostępny tylko dla połączeń SFTP/SSH — dla FTP przełącznik jest ukryty, bo FTP nie ma kanału powłoki.

## Otwórz w… (edytory) i edycja plików zdalnych

W menu kontekstowym pliku (prawy przycisk myszy) dostępne są pozycje jak w Dolphinie:

- **`Otwórz w: <domyślny edytor>`** — uruchamia pierwszy wykryty edytor (np. `Otwórz w: Kate` lub `Otwórz w: Visual Studio Code`),
- **`Otwórz w ›`** — podmenu z zainstalowanymi edytorami i pozycją **Inny program…**:
  - **Linux:** Kate, Code - OSS, VSCodium, KWrite, Gedit, GNOME Text Editor, Mousepad, Micro, Vim, Neovim,
  - **Windows:** Visual Studio Code, VSCodium, Notepad++, Sublime Text, Notatnik, Micro, Vim, Neovim.

Na Linuksie wykrywane są programy obecne w `PATH`. Edytory tekstowe (Micro, Vim, Neovim) są uruchamiane w emulatorze terminala — tak jak w Dolphinie — wybieranym spośród Konsole, Alacritty, Kitty, Foot, WezTerm, XTerm, GNOME Terminal, Xfce Terminal; jeśli żaden emulator nie jest zainstalowany, te pozycje są ukrywane. Na Windows wykrywane są programy z `PATH` oraz z typowych lokalizacji instalacji (np. `%LOCALAPPDATA%\Programs\Microsoft VS Code`, `%PROGRAMFILES%\Notepad++`, `Program Files\Sublime Text`); edytory TUI startują w **Windows Terminal** (`wt`), a gdy go brak — w nowym oknie konsoli (`cmd /c start`).

**Inny program…** pozwala wpisać dowolne polecenie (np. `gedit --new-window` lub pełną ścieżkę; na Windows np. `notepad++ -multiInst` albo cytowaną ścieżkę `"C:\Program Files\...\program.exe"`). Program jest sprawdzany, zapamiętywany w `settings.json` (`custom_editors`) i od tej pory pojawia się w podmenu.

- **Pliki lokalne** — edytor dostaje bezpośrednio ścieżkę lokalną.
- **Pliki zdalne** — plik jest pobierany do katalogu roboczego (`~/.cache/vps-pilot/edit/<sesja>/<hash>/<nazwa>` na Linuksie, `%LOCALAPPDATA%\vps-pilot\cache\edit\<sesja>\<hash>\<nazwa>` na Windows), otwierany w wybranym edytorze, a aplikacja obserwuje go (mtime, rozmiar, SHA-1). Po każdym zapisie zmiany są automatycznie wysyłane z powrotem na serwer przez kolejkę transferów (atomowa podmiana pliku, powiadomienie toast, błąd widoczny w kolejce). Ponowne „Otwórz w” dla tego samego pliku używa tego samego pliku roboczego, więc nie nadpisuje niezapisanych zmian. Katalog roboczy sesji jest usuwany przy zamykaniu karty.

## Import serwerów z WinSCP i FileZilla

W panelu bocznym (nad przyciskiem „Szybkie połączenie”) oraz na ekranie powitalnym jest przycisk **Importuj serwery…**. Program sam wyszukuje zapisane sesje:

- **WinSCP** — sesje z rejestru Windows `HKCU\Software\Martin Prikryl\WinSCP 2\Sessions` oraz plików `WinSCP.ini` (m.in. `%APPDATA%\WinSCP.ini`, `%LOCALAPPDATA%\WinSCP.ini`, `%ProgramFiles(x86)%\WinSCP\WinSCP.ini`, a na Linuksie `~/.config/WinSCP.ini`).
- **FileZilla** — `sitemanager.xml` (Site Manager) i `recentservers.xml` (ostatnie serwery) z `%APPDATA%\FileZilla` na Windows, `~/.config/FileZilla` na Linuksie lub `~/Library/Application Support/FileZilla` na macOS.

Co robi import:

- **Protokoły:** FTP (`FSProtocol=5` w WinSCP, `Protocol=0` w FileZilla) i SFTP/SSH (`FSProtocol=0/1/2`, `Protocol=1`) — mapowane na profile FTP (port 21) i SFTP (port 22) z portem z konfiguracji źródłowej.
- **Hasła:** hasła FileZilla są dekodowane z base64; hasła WinSCP są odszyfrowywane algorytmem WinSCP (działa dla zapisanych haseł bez hasła głównego). Domyślnie są przenoszone do szyfrowanego sejfu VPS Pilot (Fernet); można odznaczyć „Zapamiętaj hasła z importu”, wtedy program zapyta o hasło przy pierwszym połączeniu. Hasła chronione hasłem głównym WinSCP trzeba będzie wpisać ręcznie — import pokaże taką uwagę.
- **Scalanie duplikatów:** ten sam serwer zapisany w WinSCP i FileZille (protokół + host + port + użytkownik) jest scalany w jeden wpis (z hasłem, jeśli którekolwiek źródło je ma), a wpisy już obecne w VPS Pilot są oznaczone jako „już jest w VPS Pilot” i domyślnie pomijane.
- **Nieobsługiwane wpisy:** FTPS/FTPES (TLS), WebDAV, S3 oraz logowanie anonimowe są pokazywane jako pominięte z powodem (VPS Pilot obsługuje SFTP/SSH i zwykły FTP).
- **Katalogi:** importowane są ścieżki startowe (katalog lokalny i zdalny), jeśli były zapisane; klucze prywatne SSH nie są przenoszone — profil można potem edytować i wskazać klucz ręcznie.
- Zaznaczanie: każdy wpis ma checkbox; przyciski **Zaznacz wszystkie** / **Odznacz wszystkie** ułatwiają wybór, a **Importuj zaznaczone (N)** zapisuje profile (w razie kolizji nazw dodawany jest sufiks `(2)`, `(3)`…).

## Aktualizacje

- Po uruchomieniu (po ok. 2,5 s) program w tle sprawdza `releases/latest` w repozytorium GitHub i porównuje wersję z zainstalowaną. Gdy pojawi się nowsza wersja, otwiera się okno **Dostępna aktualizacja** z opisem zmian oraz przyciskami pobierania i **Otwórz wydanie**.
- **Windows — automatyczna aktualizacja:** gdy wydanie zawiera instalator `VPS-Pilot-<wersja>-setup.exe`, przycisk nazywa się **Pobierz i zainstaluj**. Program pobiera instalator w tle z paskiem postępu i procentem, weryfikuje rozmiar oraz sumę SHA-256 z opisu wydania, a następnie uruchamia instalator po cichu (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS`), zamyka się i po instalacji instalator automatycznie uruchamia nową wersję. Profile i hasła w `%APPDATA%\vps-pilot` zostają nietknięte.
- **Linux — automatyczna aktualizacja** działa dla samodzielnego pliku binarnego (PyInstaller): gdy wydanie ma archiwum `…-linux-x86_64.tar.gz`, program pobiera je, podmienia plik binarny i uruchamia nową wersję. Dla archiwum źródeł (`…-linux.tar.gz`) przycisk **Pobierz aktualizację** otwiera plik w przeglądarce (jak dotychczas).
- **Gdy auto-instalacja nie jest dostępna** (wersja przenośna Windows bez `setup.exe`, Linux ze źródeł, inny system): przycisk **Pobierz aktualizację** otwiera w przeglądarce właściwy plik z wydania; można też pobrać instalator ręcznie ze strony wydania.
- **Błąd pobierania lub instalacji** (brak sieci, zła suma SHA-256, niepełny plik, błąd uruchomienia instalatora) jest pokazywany w oknie aktualizacji — program nie zamyka się i można spróbować ponownie. Podczas pobierania przycisk **Zamknij** anuluje pobieranie.
- Ręczne sprawdzanie: ikona pobierania na pasku statusu (obok numeru wersji). Gdy wersja jest aktualna, okno pokazuje „Masz najnowszą wersję”.
- Automatyczne powiadomienie o danej wersji pojawia się raz; można je wyłączyć odznaczając „Sprawdzaj automatycznie aktualizacje przy starcie programu” w oknie aktualizacji (zapis w `settings.json`: `check_updates`).
- W testach/środowiskach bez sieci można wyłączyć sprawdzanie zmienną `VPS_PILOT_DISABLE_UPDATE_CHECK=1`.

## Wydajność

- **Listowanie katalogów zdalnych działa w tle.** Panel zdalny pokazuje wtedy nakładkę „Wczytywanie katalogu…”, a okno pozostaje responsywne. Stare odpowiedzi są ignorowane, więc szybkie klikanie po katalogach nie cofa widoku do wcześniejszej ścieżki.
- **Jeden kanał SFTP na sesję.** Listowanie, operacje na plikach, transfery i edycja korzystają z jednego kanału `core.sftp` z zamkiem `core.sftp_lock`. Transfery są dzielone na bloki 64 KiB i zamek jest zwalniany między blokami, więc listowanie i interfejs nie czekają na cały transfer.
- **Wolne miejsce (`df`)** jest liczone w tle z limitem 3 s. Jeśli informacji nie da się pobrać, pole „Wolne” jest ukryte, a nawigacja działa normalnie.
- **Terminal SSH** otwiera kanał powłoki w tle; nieudane otwarcie kończy się komunikatem i przyciskiem **Uruchom ponownie**.
- **Duże kolejki transferów:** konflikty nazw są sprawdzane zbiorczo, a panel kolejki pokazuje ograniczone okno zadań (do 40 aktywnych oraz najnowsze zakończone i błędy, łącznie do 90 wierszy) z oznaczeniem „pokazano X z Y”. Wszystkie zadania są wykonywane i można je anulować przyciskiem **Anuluj wszystkie**.
- **Usuwanie dużych katalogów w tle:** usuwanie lokalne i zdalne (rekurencyjne) działa w osobnym wątku z oknem postępu (niepokazującym się w pasku zadań). Okno można zostawić w tle i dalej korzystać z programu; przycisk **Anuluj** (lub `Esc`) zatrzymuje usuwanie po zakończeniu bieżącej operacji. Zdalnie każda operacja SFTP używa wspólnego kanału z zamkiem, więc usuwanie przeplata się z listowaniem i transferami.
- **Kopiowanie i przenoszenie w tle:** operacje lokalne, zdalne i między panelem a serwerem (poza kopiowaniem przez kolejkę transferów) działają w osobnym wątku z oknem postępu i **Anuluj**; każdy blok danych jest przesyłany przez wspólny kanał SFTP z zamkiem, więc interfejs i listowanie pozostają responsywne.

## Konfiguracja i pliki

```
Linux: ~/.config/vps-pilot/                      Windows: %APPDATA%\vps-pilot\
├── connections.json   # profile połączeń (bez sekretów)   ├── connections.json
├── secrets.json       # zaszyfrowane hasła/frazy kluczy    ├── secrets.json
├── secret.key         # klucz Fernet                       ├── secret.key
├── known_hosts        # zaakceptowane klucze hostów        ├── known_hosts
├── settings.json      # ustawienia, ostatnie katalogi      ├── settings.json
└── ui/                # wygenerowane obrazki QSS           └── ui/

Linux: ~/.cache/vps-pilot/        Windows: %LOCALAPPDATA%\vps-pilot\cache\
└── edit/<sesja>/…                └── edit\<sesja>\…   # pliki robocze edycji zdalnej
```

Katalog konfiguracji można zmienić zmienną `VPS_PILOT_CONFIG_DIR` lub opcją `--config-dir KATALOG`; na Linuksie działa też `XDG_CONFIG_HOME`, a na Windows domyślnie używane są `%APPDATA%` / `%LOCALAPPDATA%`. Katalog cache można zmienić przez `VPS_PILOT_CACHE_DIR` (na Linuksie też `XDG_CACHE_HOME`).
Flagi uruchomienia: `vps-pilot --version`, `vps-pilot --help` (w wersji EXE: `VPS-Pilot.exe --version`).

## Architektura projektu

```
VpsPilot/
├── vpspilot/
│   ├── app.py                 # QApplication, motyw, start
│   ├── config.py              # profile, ustawienia, sejf Fernet
│   ├── sshcore.py             # Paramiko: połączenie, klucze hostów, SFTP, df
│   ├── ftpclient.py           # FTP: sesja, parser LIST, odczyt/zapis plików, adapter API SFTP
│   ├── importers.py           # import sesji WinSCP (rejestr/INI) i FileZilla (XML), scalanie duplikatów
│   ├── updates.py             # sprawdzanie wydań GitHub (Windows/Linux), porównanie wersji, wybór pliku
│   ├── selfupdate.py          # pobieranie aktualizacji z SHA-256, instalator Windows / podmiana binarki Linux
│   ├── remotebrowser.py       # asynchroniczne listowanie zdalne (wspólny kanał) i wolne miejsce (df)
│   ├── editors.py             # „Otwórz w…”: wykrywanie edytorów, uruchamianie, auto-upload edycji
│   ├── transfers.py           # kolejka transferów (wspólny kanał SFTP, bloki 64 KiB, atomowa podmiana)
│   ├── fileops.py             # kopiowanie/przenoszenie w tle (lokalnie, zdalnie i między panelami)
│   ├── localfs.py             # lokalny FS: Linux (/proc/self/mounts), Windows (dyski, foldery użytkownika)
│   ├── deletion.py            # nieblokujące usuwanie w tle (postęp, anulowanie)
│   ├── formatting.py          # rozmiary, daty, uprawnienia, polska odmiana
│   ├── icons.py, theme.py     # ikony SVG i motyw QSS
│   ├── resources/             # logo SVG, ikony PNG, ikona Windows .ico
│   └── widgets/
│       ├── mainwindow.py      # okno główne, zakładki sesji, pasek statusu
│       ├── sidebar.py         # lista profili (delegat rysujący karty)
│       ├── welcome.py         # ekran powitalny
│       ├── connection_dialog.py
│       ├── filepane.py        # model tabeli, widok drag&drop, panel plików
│       ├── session.py         # logika sesji i operacji na plikach
│       ├── terminal.py        # emulator ANSI + kanał powłoki
│       ├── transfers_panel.py # dolny panel kolejki
│       ├── delete_dialog.py   # okno postępu usuwania
│       ├── fileop_dialog.py   # okno postępu kopiowania / przenoszenia
│       ├── update_dialog.py   # okno dostępnej aktualizacji i pobierania
│       ├── import_dialog.py   # okno importu serwerów z WinSCP / FileZilla
│       ├── dialogs.py         # dialogi (błędy, potwierdzenia, chmod, klucz hosta)
│       └── common.py          # przyciski, etykiety, toast, przełącznik
├── tests/                     # testy jednostkowe i integracyjne (Linux i Windows, w tym lokalny serwer FTP)
├── scripts/                   # ikony i zrzuty ekranu
├── packaging/                 # launcher systemowy i szablon .desktop (Linux)
│   ├── windows/               # PyInstaller: VPS-Pilot.spec, entry.py, build.ps1; Inno Setup: VPS-Pilot.iss, ikona/version_info
│   └── linux/                 # PyInstaller: vps-pilot-linux.spec, entry.py, build.sh
├── install.sh                 # instalator dla Arch (użytkownik)
├── PKGBUILD                   # pakiet Arch (makepkg -si)
├── requirements.txt / pyproject.toml
└── screenshots/
```

## Testy

Projekt zawiera testy jednostkowe i integracyjne oparte o `pytest` (opcjonalne dla użytkownika aplikacji):

```bash
# Linux / Arch
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install pytest pillow
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

```powershell
# Windows (PowerShell)
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest pillow pyinstaller
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q
```

Jeśli platforma `offscreen` nie uruchomi się w Twoim środowisku na Linuksie (np. brak bibliotek GL), użyj wirtualnego ekranu: `sudo pacman -S --needed xorg-server-xvfb`, a potem `xvfb-run -a .venv/bin/python -m pytest -q`. Na Windows testy uruchamiają się bezpośrednio z `QT_QPA_PLATFORM=offscreen` (offscreen jest też używany przez skrypt zrzutów ekranu).

Zrzuty ekranu w `screenshots/` są generowane przez `scripts/screenshot.py`. Ikony: `scripts/make_icons.py`.

## Rozwiązywanie problemów

- **Import z WinSCP / FileZilla nie pokazuje moich serwerów** — WinSCP swoje sesje trzyma w rejestrze `HKCU\Software\Martin Prikryl\WinSCP 2\Sessions` lub w `WinSCP.ini`, a FileZilla w `sitemanager.xml` i `recentservers.xml` (`%APPDATA%\FileZilla` na Windows, `~/.config/FileZilla` na Linuksie). Upewnij się, że profile są zapisane w tych programach (nie tylko w otwartej sesji „szybkiego połączenia”). Jeśli WinSCP używa hasła głównego, hasła nie zostaną odszyfrowane — uzupełnij je po imporcie.
- **Nie mogę połączyć się z serwerem FTP („odrzucono połączenie”, „nie wygląda na serwer SSH”)** — w oknie połączenia wybierz protokół **FTP** i port **21** (SFTP/SSH używa portu 22 i kluczy hosta). Jeśli serwer odrzuca port 22, najprawdopodobniej oferuje tylko FTP. Dane logowania do FTP (host, login, hasło) wpisz w pola host/użytkownik/hasło; ścieżkę katalogu pozostaw pustą (katalog główny `/`).
- **Terminal lub „Uprawnienia…” nie działa dla połączenia FTP** — to normalne: FTP nie ma powłoki ani `chmod`. Funkcje te są dostępne tylko dla profili SFTP/SSH.
- **Nie pojawia się informacja o nowej wersji** — sprawdzenie działa w tle i wymaga połączenia z GitHubem; kliknij ikonę pobierania na pasku statusu, aby sprawdzić ręcznie. Automatyczne sprawdzanie można włączyć/wyłączyć w oknie aktualizacji (opcja `check_updates` w `settings.json`); w sieciach bez dostępu do GitHuba ustaw `VPS_PILOT_DISABLE_UPDATE_CHECK=1`.
- **Gdzie jest zainstalowany VPS Pilot po instalatorze i jak go odinstalować** — program trafia do `%LOCALAPPDATA%\Programs\VPS Pilot\VPS-Pilot.exe` (skróty w menu Start i na pulpicie). Odinstalowanie: **Ustawienia → Aplikacje → VPS Pilot** lub `unins000.exe` w tym katalogu; konfiguracja i profile zostają w `%APPDATA%\vps-pilot`.
- **Aktualizacja otwiera przeglądarkę zamiast instalować się sama** — auto-instalacja na Windows wymaga, aby wydanie zawierało plik `VPS-Pilot-<wersja>-setup.exe`. Wersja przenośna, Linux ze źródeł lub wydanie bez instalatora otwierają plik w przeglądarce. Jeśli pobieranie/instalacja się nie uda, okno aktualizacji pokaże powód (np. niezgodna suma SHA-256 albo brak sieci) i pozwoli spróbować ponownie.
- **Aktualizacja kończy się błędem „Odmowa dostępu (kod 5)” / nie można zamienić pliku `VPS-Pilot.exe`** — w wersjach 1.0.8–1.0.11 instalator korzystał z Restart Managera, który przy działającym VPS Pilot mógł czekać ok. 30 s; ponowne uruchomienie programu w tym czasie blokowało plik EXE i aktualizacja się wycofywała. W 1.0.12 instalator sam zamyka działającą kopię VPS Pilot (`taskkill`) tuż przed podmianą plików, instaluje nową wersję w ~2 s i uruchamia ją ponownie; program również szybciej się zamyka po uruchomieniu instalatora. Wystarczy zainstalować `VPS-Pilot-1.0.12-setup.exe` (lub nowszy) — kolejne aktualizacje działają automatycznie.
- **Po aktualizacji okno „Error: Failed to load Python DLL …\_MEI…\python311.dll”** — błąd występujący w wersjach 1.0.8–1.0.9, gdy nowy program był uruchamiany przez instalator z środowiska PyInstaller starej wersji (dziedziczone zmienne `_PYI_*`). Naprawione w 1.0.12: program i instalator czyszczą te zmienne przed uruchomieniem nowej wersji. Wystarczy zainstalować `VPS-Pilot-1.0.12-setup.exe` (lub nowszy) — kolejne aktualizacje działają już automatycznie.
- **Długo wczytuje się katalog zdalny** — operacje sieciowe działają w tle; poczekaj na zakończenie wczytywania lub przejdź do innego katalogu. Jeśli informacja o wolnym miejscu się nie pojawia, serwer nie udostępnia `df` — nie wpływa to na przeglądanie plików.
- **„Otwórz w” nie pokazuje Kate / Vima / Micro (Linux)** — pokazywane są tylko programy znalezione w `PATH`; Micro/Vim/Neovim wymagają też emulatora terminala (np. `sudo pacman -S --needed konsole vim micro`). Inne programy dodasz przez „Inny program…”.
- **„Otwórz w” na Windows nie pokazuje VS Code / Notepad++** — program musi być w `PATH` lub w standardowej lokalizacji instalacji (`%LOCALAPPDATA%\Programs\Microsoft VS Code`, `%PROGRAMFILES%\Notepad++`, `Program Files\Sublime Text`). Inne programy dodasz przez „Inny program…”, wpisując pełną ścieżkę w cudzysłowie, np. `"C:\Program Files\Notepad++\notepad++.exe"`.
- **SmartScreen blokuje `VPS-Pilot.exe` lub instalator `VPS-Pilot-…-setup.exe`** — pliki nie są podpisane certyfikatem; wybierz **Więcej informacji → Uruchom mimo to** albo zbuduj je samodzielnie skryptem `packaging\windows\build.ps1`.
- **Edycja pliku zdalnego nie zapisuje zmian** — sprawdź kolejkę transferów (błąd zapisu) i uprawnienia pliku na serwerze; zmiany są wysyłane automatycznie po każdym zapisie w edytorze.
- **`vps-pilot: command not found`** — dodaj `~/.local/bin` do `PATH` (`export PATH="$HOME/.local/bin:$PATH"` w `~/.bashrc`/`~/.zshrc`) lub uruchom `/usr/bin/vps-pilot` po instalacji przez `makepkg`.
- **Brak polskich znaków / kwadraty zamiast liter** — zainstaluj czcionki: `sudo pacman -S --needed noto-fonts ttf-dejavu`. Aplikacja preferuje Inter / Noto Sans / Cantarell / DejaVu Sans.
- **Dziwny wygląd okna na Waylandzie** — wymuś X11: `QT_QPA_PLATFORM=xcb vps-pilot` (wymaga `libxcb`/`xorg-xwayland`). Na X11 działa natywnie.
- **`pip` długo pobiera PySide6** — użyj `./install.sh --system-deps` albo `makepkg -si`; pakiety systemowe są znacznie szybsze do zainstalowania.
- **Klucz `.ppk` nie działa** — przekonwertuj: `puttygen klucz.ppk -O private-openssh -o ~/.ssh/id_ed25519`.
- **„Klucz hosta nie zgadza się z zapisanym”** — host ma nowy klucz (np. reinstalacja VPS) albo doszło do ataku MITM. Zweryfikuj odcisk na serwerze, a potem usuń stary wpis z `known_hosts` w katalogu konfiguracji (`~/.config/vps-pilot/known_hosts` na Linuksie, `%APPDATA%\vps-pilot\known_hosts` na Windows) lub z `~/.ssh/known_hosts`.
- **Terminal pokazuje „Brak aktywnego połączenia SSH”** — połącz się ponownie i uruchom terminal przyciskiem **Uruchom ponownie**.
- **`Permission denied (publickey)`** — sprawdź, czy klucz publiczny jest w `~/.ssh/authorized_keys` na serwerze, a plik prywatny ma uprawnienia `600`.
- **Błąd `ValueError: badly formed help string` / `unsupported format character` przy starcie na Pythonie 3.14** — naprawione w 1.0.12: znak `%` w opisie opcji `--config-dir` (`%APPDATA%`) jest poprawnie escapowany dla `argparse`.

## Licencja

MIT — szczegóły w pliku [LICENSE](LICENSE). Wybrane ikony SVG pochodzą z zestawu [Lucide](https://lucide.dev) (licencja ISC / MIT dla części Feather) — pełne notice w [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); logo i kod aplikacji — MIT.
