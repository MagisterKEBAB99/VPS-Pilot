# VPS Pilot

**Nowoczesny, dwupanelowy klient SFTP i SSH dla Arch Linux** — w duchu WinSCP, napisany w Pythonie z PySide6 (Qt 6).
Zarządzaj plikami na VPS po SFTP, przesyłaj je w obie strony z kolejką i postępem, a równolegle pracuj w terminalu SSH — wszystko w jednym ciemnym interfejsie.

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

Po uruchomieniu: **Nowe połączenie** → host, port, użytkownik i hasło lub klucz SSH → **Połącz**. Szczegółowe instrukcje, skróty i rozwiązywanie problemów znajdziesz w dalszej części README.

![Główne okno VPS Pilot](screenshots/main.png)

## Funkcje

- **Profile połączeń** — nazwa, host, port, użytkownik, hasło lub klucz prywatny (OpenSSH/PEM: RSA, ECDSA, Ed25519), katalog startowy lokalny i zdalny, szyfrowane zapamiętywanie haseł, wyszukiwanie, edycja, duplikowanie i usuwanie profili.
- **Szybkie połączenie** — połączenie bez zapisywania profilu (opcjonalnie można je zapisać).
- **Dwupanelowy menedżer plików** — komputer lokalny po lewej, serwer VPS po prawej; osobne stosy nawigacji, pasek ścieżki (wpisywanie ścieżek, `~`, ścieżki względne), sortowanie po kolumnach, zaznaczanie wielokrotne, skrót do katalogu domowego.
- **Pełen zestaw operacji** — nowy folder, **nowy plik** (pusty plik w bieżącym katalogu panelu lokalnego lub zdalnego), zmiana nazwy, trwałe usuwanie rekurencyjne (w tle, z oknem postępu i przyciskiem **Anuluj** — również dużych katalogów), uprawnienia `chmod` w wygodnym oknie (checkboxy + tryb ósemkowy), kopiowanie ścieżek, otwieranie plików lokalnych w aplikacji systemowej, wolne miejsce na dysku lokalnym i zdalnym (`df`).
- **Otwórz w… (edytory jak w Dolphinie)** — menu „Otwórz w: &lt;domyślny edytor&gt;” oraz podmenu z Kate, Code - OSS/VSCodium, KWrite, Gedit, GNOME Text Editor, Mousepad, Micro, Vim, Neovim i „Inny program…”. Pliki zdalne są pobierane do katalogu roboczego, a każdy zapis w edytorze jest automatycznie wysyłany na serwer.
- **Transfery** — wysyłanie i pobieranie plików oraz całych katalogów (również pustych), dwa równoległe transfery, pasek postępu, prędkość, anulowanie, ponawianie, czyszczenie ukończonych, obsługa konfliktów nazw (pomiń / nadpisz wszystkie / anuluj). Pliki są przesyłane przez plik tymczasowy i atomowo podmieniane, więc przerwany transfer nie uszkadza istniejącego pliku. Kolejka obsługuje też tysiące plików naraz — panel pokazuje ograniczone okno zadań (aktywne + najnowsze zakończone/błędy), a wszystkie pliki są przetwarzane w tle.
- **Drag & drop** — przeciągnij pliki z menedżera systemowego na prawy panel (wysyłka), z lewego panelu na prawy (wysyłka), z prawego na lewy (pobieranie). Działa też w drugą stronę: pliki zdalne można przeciągnąć na panel lokalny.
- **Terminal SSH** — pełny emulator ANSI/VT (pyte) na kanale powłoki: 16 kolorów, 256 kolorów i truecolor, pogrubienie/kursywa/podkreślenie, historia 5000 linii, przewijanie kółkiem, zaznaczanie tekstu myszą (także dwuklikiem), kopiowanie/wklejanie, obsługa `SIGWINCH` przy zmianie rozmiaru okna.
- **Wiele sesji** — wiele otwartych połączeń w zakładkach, osobny stan każdej sesji, zamykanie z ostrzeżeniem przy aktywnych transferach, przywracanie geometrii okna.
- **Bezpieczeństwo** — weryfikacja kluczy hostów (TOFU z odciskiem SHA-256 i zapisem w `known_hosts`), hasła szyfrowane lokalnie (Fernet), restrykcyjne uprawnienia plików konfiguracji.
- **Arch Linux** — instalator użytkownika (`install.sh`), natywny `PKGBUILD` (`makepkg -si`), wpis `.desktop`, ikony hicolor, launcher w `/usr/bin` lub `~/.local/bin`.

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

## Pierwsze kroki

1. Kliknij **Nowe połączenie** (lub **Szybkie połączenie**, jeśli nie chcesz zapisywać profilu).
2. Podaj nazwę, host/IP, port (domyślnie 22), użytkownika oraz sposób uwierzytelniania:
   - **Hasło** — możesz zaznaczyć „Zapamiętaj hasło (szyfrowane lokalnie)”;
   - **Klucz SSH** — wskaż plik klucza (np. `~/.ssh/id_ed25519`) i ewentualne hasło klucza.
3. Przy pierwszym połączeniu z nowym hostem pojawi się okno z **odciskiem SHA-256 klucza hosta** — porównaj go z kluczem na serwerze i zaufaj tylko, jeśli się zgadza.
4. Po połączeniu zobaczysz dwa panele plików. Zaznacz elementy po lewej i użyj przycisku **Wyślij** (lub `F5`), albo po prawej i **Pobierz** (`F6`). Dwuklik na pliku zdalnym pobiera go do bieżącego katalogu lokalnego; dwuklik na katalogu wchodzi do niego.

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
| `Ctrl+L` | Fokus na pasku ścieżki aktywnego panelu |
| `Ctrl+R` | Odśwież oba panele |
| `Ctrl+N` | Nowe połączenie (w terminalu wysyła `Ctrl+N` do powłoki) |
| `Ctrl+K` | Szybkie połączenie (w terminalu wysyła `Ctrl+K`) |
| `Ctrl+F` | Wyszukiwanie w panelu połączeń (w terminalu wysyła `Ctrl+F`) |
| `Ctrl+Shift+W` | Zamknij bieżącą sesję |
| `Ctrl+Shift+C` / `Ctrl+Shift+V` | Kopiuj zaznaczenie / wklej w terminalu |
| `Ctrl+Insert` / `Shift+Insert` | Kopiuj / wklej w terminalu |

Skróty `F2`, `F5`–`F7`, `Delete` i `Backspace` działają tylko wtedy, gdy fokus jest w tabeli plików — dzięki temu w terminalu klawisze funkcyjne (np. `F5`/`F6` w `htop` lub `mc`) trafiają do aplikacji na serwerze. Menu kontekstowe paneli (prawy przycisk myszy) zawiera wszystkie operacje na plikach.

## Bezpieczeństwo

- **Hasła** są zapisywane wyłącznie po zaznaczeniu odpowiedniej opcji. Trafiają do `~/.config/vps-pilot/secrets.json` w postaci zaszyfrowanej (Fernet: AES-128-CBC + HMAC-SHA256). Klucz szyfrujący leży w `~/.config/vps-pilot/secret.key` z uprawnieniami `0600`; katalog konfiguracji ma `0700`. Plik `connections.json` nigdy nie zawiera haseł ani fraz kluczy.
- Hasła można w ogóle nie zapisywać — aplikacja zapyta o nie przy każdym połączeniu (z opcją zapamiętania).
- **Klucze prywatne** nie są kopiowane ani modyfikowane — aplikacja wczytuje je tylko do pamięci. Obsługiwane są klucze OpenSSH i PEM (RSA, ECDSA, Ed25519), także zaszyfrowane hasłem, oraz certyfikaty `*-cert.pub`. Pliki PuTTY `.ppk` trzeba przekonwertować: `puttygen klucz.ppk -O private-openssh -o ~/.ssh/id_ed25519`.
- **Klucze hostów** są weryfikowane. Nieznany host wymaga potwierdzenia odcisku SHA-256; zaakceptowane klucze trafiają do `~/.config/vps-pilot/known_hosts` (0600). Zmiana klucza hosta jest traktowana jako błąd bezpieczeństwa (jak w OpenSSH). Aplikacja honoruje też `~/.ssh/known_hosts` i systemowy `/etc/ssh/ssh_known_hosts`.
- Uwaga: klucz sejfu chroni hasła przed przypadkowym odczytem (np. w kopii zapasowej lub przez innego użytkownika systemu), ale nie przed złośliwym kodem działającym jako zalogowany użytkownik. Do ochrony sprzętowej/agentowej używaj `ssh-agent` lub zewnętrznego menedżera sekretów.

## Terminal — szczegóły i ograniczenia

- Emulacja przez `pyte` z terminalem `xterm-256color`: obsługa kolorów 16/256/truecolor, atrybutów tekstu, przewijania, historii 5000 linii, zmiany rozmiaru (`window-change` + `SIGWINCH`).
- Zaznaczanie: przeciągnij myszą; dwuklik zaznacza słowo; `Ctrl+Shift+C` kopiuje, `Ctrl+Shift+V` wkleja. Menu kontekstowe ma też „Zaznacz wszystko” i „Przewiń do dołu”.
- Kółko myszy przewija historię. Kursor jest statyczny (bez animacji migania), więc nie rozprasza.
- Brak obsługi raportowania myszy w aplikacjach TUI (np. klikanie w `htop`/`vim` myszą) oraz wklejania bracketed-paste — `vim`, `nano`, `htop`, `systemctl`, `mc` działają klawiaturowo. To świadome ograniczenie lekkiego emulatora; do zaawansowanych TUI można użyć zwykłego `ssh` w osobnym oknie.
- Terminal uruchamia się leniwie przy pierwszym przełączeniu na zakładkę **Terminal**; po zerwaniu połączenia można go uruchomić ponownie przyciskiem **Uruchom ponownie**.

## Otwórz w… (edytory) i edycja plików zdalnych

W menu kontekstowym pliku (prawy przycisk myszy) dostępne są pozycje jak w Dolphinie:

- **`Otwórz w: <domyślny edytor>`** — uruchamia pierwszy wykryty edytor (np. `Otwórz w: Kate`),
- **`Otwórz w ›`** — podmenu z zainstalowanymi edytorami: **Kate**, **Code - OSS**, **VSCodium**, **KWrite**, **Gedit**, **GNOME Text Editor**, **Mousepad**, **Micro**, **Vim**, **Neovim** oraz **Inny program…**.

Wykrywane są tylko programy obecne w `PATH`. Edytory tekstowe (Micro, Vim, Neovim) są uruchamiane w emulatorze terminala — tak jak w Dolphinie — wybieranym spośród Konsole, Alacritty, Kitty, Foot, WezTerm, XTerm, GNOME Terminal, Xfce Terminal. Jeśli żaden emulator nie jest zainstalowany, te pozycje są ukrywane.

**Inny program…** pozwala wpisać dowolne polecenie (np. `gedit --new-window` lub pełną ścieżkę). Program jest sprawdzany, zapamiętywany w `settings.json` (`custom_editors`) i od tej pory pojawia się w podmenu.

- **Pliki lokalne** — edytor dostaje bezpośrednio ścieżkę lokalną.
- **Pliki zdalne** — plik jest pobierany do katalogu roboczego `~/.cache/vps-pilot/edit/<sesja>/<hash>/<nazwa>`, otwierany w wybranym edytorze, a aplikacja obserwuje go (mtime, rozmiar, SHA-1). Po każdym zapisie zmiany są automatycznie wysyłane z powrotem na serwer przez kolejkę transferów (atomowa podmiana pliku, powiadomienie toast, błąd widoczny w kolejce). Ponowne „Otwórz w” dla tego samego pliku używa tego samego pliku roboczego, więc nie nadpisuje niezapisanych zmian. Katalog roboczy sesji jest usuwany przy zamykaniu karty.

## Wydajność

- **Listowanie katalogów zdalnych działa w tle.** Panel zdalny pokazuje wtedy nakładkę „Wczytywanie katalogu…”, a okno pozostaje responsywne. Stare odpowiedzi są ignorowane, więc szybkie klikanie po katalogach nie cofa widoku do wcześniejszej ścieżki.
- **Jeden kanał SFTP na sesję.** Listowanie, operacje na plikach, transfery i edycja korzystają z jednego kanału `core.sftp` z zamkiem `core.sftp_lock`. Transfery są dzielone na bloki 64 KiB i zamek jest zwalniany między blokami, więc listowanie i interfejs nie czekają na cały transfer.
- **Wolne miejsce (`df`)** jest liczone w tle z limitem 3 s. Jeśli informacji nie da się pobrać, pole „Wolne” jest ukryte, a nawigacja działa normalnie.
- **Terminal SSH** otwiera kanał powłoki w tle; nieudane otwarcie kończy się komunikatem i przyciskiem **Uruchom ponownie**.
- **Duże kolejki transferów:** konflikty nazw są sprawdzane zbiorczo, a panel kolejki pokazuje ograniczone okno zadań (do 40 aktywnych oraz najnowsze zakończone i błędy, łącznie do 90 wierszy) z oznaczeniem „pokazano X z Y”. Wszystkie zadania są wykonywane i można je anulować przyciskiem **Anuluj wszystkie**.
- **Usuwanie dużych katalogów w tle:** usuwanie lokalne i zdalne (rekurencyjne) działa w osobnym wątku z oknem postępu (niepokazującym się w pasku zadań). Okno można zostawić w tle i dalej korzystać z programu; przycisk **Anuluj** (lub `Esc`) zatrzymuje usuwanie po zakończeniu bieżącej operacji. Zdalnie każda operacja SFTP używa wspólnego kanału z zamkiem, więc usuwanie przeplata się z listowaniem i transferami.

## Konfiguracja i pliki

```
~/.config/vps-pilot/
├── connections.json   # profile połączeń (bez sekretów, 0600)
├── secrets.json       # zaszyfrowane hasła/frazy kluczy (0600)
├── secret.key         # klucz Fernet (0600)
├── known_hosts        # zaakceptowane klucze hostów (0600)
├── settings.json      # ostatnie katalogi, ostatnio używane profile, geometria okna, custom_editors
└── ui/                # wygenerowane obrazki QSS (checkbox, strzałki sortowania)

~/.cache/vps-pilot/
└── edit/<sesja>/…     # pliki robocze do edycji zdalnej (sprzątane przy zamknięciu sesji)
```

Katalog konfiguracji można zmienić zmienną `VPS_PILOT_CONFIG_DIR`, opcją `--config-dir KATALOG` lub przez `XDG_CONFIG_HOME`; katalog cache — przez `VPS_PILOT_CACHE_DIR` lub `XDG_CACHE_HOME`.
Flagi uruchomienia: `vps-pilot --version`, `vps-pilot --help`.

## Architektura projektu

```
VpsPilot/
├── vpspilot/
│   ├── app.py                 # QApplication, motyw, start
│   ├── config.py              # profile, ustawienia, sejf Fernet
│   ├── sshcore.py             # Paramiko: połączenie, klucze hostów, SFTP, df
│   ├── remotebrowser.py       # asynchroniczne listowanie SFTP (wspólny kanał) i wolne miejsce (df)
│   ├── editors.py             # „Otwórz w…”: wykrywanie edytorów, uruchamianie, auto-upload edycji
│   ├── transfers.py           # kolejka transferów (wspólny kanał SFTP, bloki 64 KiB, atomowa podmiana)
│   ├── localfs.py             # lokalny FS, montowania Linuksa (/proc/self/mounts)
│   ├── formatting.py          # rozmiary, daty, uprawnienia, polska odmiana
│   ├── icons.py, theme.py     # ikony SVG i motyw QSS
│   ├── resources/             # logo SVG + ikony PNG
│   └── widgets/
│       ├── mainwindow.py      # okno główne, zakładki sesji, pasek statusu
│       ├── sidebar.py         # lista profili (delegat rysujący karty)
│       ├── welcome.py         # ekran powitalny
│       ├── connection_dialog.py
│       ├── filepane.py        # model tabeli, widok drag&drop, panel plików
│       ├── session.py         # logika sesji i operacji na plikach
│       ├── terminal.py        # emulator ANSI + kanał powłoki
│       ├── transfers_panel.py # dolny panel kolejki
│       ├── dialogs.py         # dialogi (błędy, potwierdzenia, chmod, klucz hosta)
│       └── common.py          # przyciski, etykiety, toast, przełącznik
├── tests/                     # testy jednostkowe i integracyjne
├── scripts/                   # ikony i zrzuty ekranu
├── packaging/                 # launcher systemowy i szablon .desktop
├── install.sh                 # instalator dla Arch (użytkownik)
├── PKGBUILD                   # pakiet Arch (makepkg -si)
├── requirements.txt / pyproject.toml
└── screenshots/
```

## Testy

Projekt zawiera testy jednostkowe i integracyjne oparte o `pytest` (opcjonalne dla użytkownika aplikacji):

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install pytest pillow
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

Jeśli platforma `offscreen` nie uruchomi się w Twoim środowisku (np. brak bibliotek GL), użyj wirtualnego ekranu: `sudo pacman -S --needed xorg-server-xvfb`, a potem `xvfb-run -a .venv/bin/python -m pytest -q`.

Zrzuty ekranu w `screenshots/` są generowane przez `scripts/screenshot.py`. Ikony: `scripts/make_icons.py`.

## Rozwiązywanie problemów

- **Długo wczytuje się katalog zdalny** — operacje sieciowe działają w tle; poczekaj na zakończenie wczytywania lub przejdź do innego katalogu. Jeśli informacja o wolnym miejscu się nie pojawia, serwer nie udostępnia `df` — nie wpływa to na przeglądanie plików.
- **„Otwórz w” nie pokazuje Kate / Vima / Micro** — pokazywane są tylko programy znalezione w `PATH`; Micro/Vim/Neovim wymagają też emulatora terminala (np. `sudo pacman -S --needed konsole vim micro`). Inne programy dodasz przez „Inny program…”.
- **Edycja pliku zdalnego nie zapisuje zmian** — sprawdź kolejkę transferów (błąd zapisu) i uprawnienia pliku na serwerze; zmiany są wysyłane automatycznie po każdym zapisie w edytorze.
- **`vps-pilot: command not found`** — dodaj `~/.local/bin` do `PATH` (`export PATH="$HOME/.local/bin:$PATH"` w `~/.bashrc`/`~/.zshrc`) lub uruchom `/usr/bin/vps-pilot` po instalacji przez `makepkg`.
- **Brak polskich znaków / kwadraty zamiast liter** — zainstaluj czcionki: `sudo pacman -S --needed noto-fonts ttf-dejavu`. Aplikacja preferuje Inter / Noto Sans / Cantarell / DejaVu Sans.
- **Dziwny wygląd okna na Waylandzie** — wymuś X11: `QT_QPA_PLATFORM=xcb vps-pilot` (wymaga `libxcb`/`xorg-xwayland`). Na X11 działa natywnie.
- **`pip` długo pobiera PySide6** — użyj `./install.sh --system-deps` albo `makepkg -si`; pakiety systemowe są znacznie szybsze do zainstalowania.
- **Klucz `.ppk` nie działa** — przekonwertuj: `puttygen klucz.ppk -O private-openssh -o ~/.ssh/id_ed25519`.
- **„Klucz hosta nie zgadza się z zapisanym”** — host ma nowy klucz (np. reinstalacja VPS) albo doszło do ataku MITM. Zweryfikuj odcisk na serwerze, a potem usuń stary wpis z `~/.config/vps-pilot/known_hosts` lub `~/.ssh/known_hosts`.
- **Terminal pokazuje „Brak aktywnego połączenia SSH”** — połącz się ponownie i uruchom terminal przyciskiem **Uruchom ponownie**.
- **`Permission denied (publickey)`** — sprawdź, czy klucz publiczny jest w `~/.ssh/authorized_keys` na serwerze, a plik prywatny ma uprawnienia `600`.

## Licencja

MIT — szczegóły w pliku [LICENSE](LICENSE). Wybrane ikony SVG pochodzą z zestawu [Lucide](https://lucide.dev) (licencja ISC / MIT dla części Feather) — pełne notice w [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); logo i kod aplikacji — MIT.
