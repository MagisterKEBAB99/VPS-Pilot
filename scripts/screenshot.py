"""Generuje zrzuty ekranu do README na podstawie lokalnego serwera testowego SSH.

Uruchomienie (tryb bez okna, np. w CI):
    QT_QPA_PLATFORM=offscreen python scripts/screenshot.py
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("VPS_PILOT_DISABLE_UPDATE_CHECK", "1")
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

from PySide6.QtGui import QColor, QFontDatabase, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.ssh_test_server import LocalSSHServer  # noqa: E402
from vpspilot import theme  # noqa: E402
from vpspilot.config import ConnectionProfile, ConnectionStore  # noqa: E402
from vpspilot.icons import logo_icon  # noqa: E402
from vpspilot.models import FileEntry  # noqa: E402
from vpspilot.widgets.connection_dialog import ConnectionDialog  # noqa: E402
from vpspilot.widgets import mainwindow as mw_module  # noqa: E402
from vpspilot.widgets import session as session_module  # noqa: E402


def setup_app() -> QApplication:
    app = QApplication(sys.argv[:1])
    if sys.platform == "win32" and not QFontDatabase.families():
        for filename in ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "seguisb.ttf", "consola.ttf", "consolab.ttf", "consolai.ttf"):
            path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / filename
            if path.exists():
                QFontDatabase.addApplicationFont(str(path))
        theme.UI_FONT_FAMILY = "Segoe UI"
        theme.MONO_FONT_FAMILY = "Consolas"
    else:
        theme.init_fonts()
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(13, 400))
    app.setPalette(theme.build_palette())
    app.setWindowIcon(logo_icon())
    app.setStyleSheet(theme.build_stylesheet())
    return app


def make_demo_tree(root: Path) -> None:
    www = root / "var" / "www"
    files = {
        "index.html": "<!doctype html><html><body><h1>VPS Pilot</h1></body></html>\n",
        "style.css": "body { font-family: sans-serif; background: #0b1220; color: #e7eef9; }\n",
        "app.js": "document.addEventListener('DOMContentLoaded', () => console.log('VPS Pilot demo'));\n",
        "config.php": "<?php return ['env' => 'production', 'debug' => false];\n",
        ".env": "APP_ENV=production\nAPP_DEBUG=false\nAPP_URL=https://example.com\n",
        "deploy.sh": "#!/usr/bin/env bash\nset -euo pipefail\ngit pull --ff-only\ncomposer install --no-dev -o\nphp artisan migrate --force\n",
        "README.md": "# Strona produkcyjna\n\nRepozytorium wdrożeniowe dla strony firmowej.\n",
        "nginx.conf": "server {\n    listen 80;\n    root /var/www;\n    index index.html;\n}\n",
        "api/index.php": "<?php\nheader('Content-Type: application/json');\necho json_encode(['status' => 'ok']);\n",
        "api/v1/router.php": "<?php\nrequire __DIR__ . '/../index.php';\n",
        "assets/logo.png": b"\x89PNG\r\n\x1a\n" + b"demo" * 1024,
        "assets/hero.jpg": b"\xff\xd8\xff\xe0" + b"demo" * 4096,
        "logs/access.log": "10.0.0.5 - - [29/Dec/2026:12:00:01 +0100] \"GET / HTTP/1.1\" 200 5120\n" * 40,
        "logs/error.log": "2026/12/29 12:04:11 [warn] 1421#0: upstream response is buffered\n" * 12,
        "backups/db-2026-12-29.sql.gz": b"\x1f\x8b" + b"backup" * 20000,
    }
    for rel, content in files.items():
        target = www / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    old = time.time() - 86400 * 2
    for path in sorted(www.rglob("*"))[::-1]:
        os.utime(path, (old, old))
        old += 1800
    os.utime(www, (time.time() - 3600, time.time() - 3600))


def local_demo_entries() -> list[FileEntry]:
    now = time.time()
    base = "/home/marci/projekty"
    specs = [
        ("src", True, 0, 0o40755, 3 * 3600),
        ("assets", True, 0, 0o40755, 26 * 3600),
        ("docs", True, 0, 0o40755, 3 * 86400),
        ("tests", True, 0, 0o40755, 5 * 86400),
        ("deploy.sh", False, 2048, 0o100755, 520),
        ("nginx.conf", False, 1340, 0o100644, 1900),
        (".env.local", False, 186, 0o100600, 2400),
        ("backup-2026-12-29.tar.gz", False, 48_234_496, 0o100644, 2 * 3600),
        ("README.md", False, 4210, 0o100644, 2 * 86400),
        ("logo.png", False, 18_234, 0o100644, 26 * 3600),
        ("app.py", False, 9120, 0o100644, 720),
        ("composer.json", False, 1120, 0o100644, 4 * 86400),
    ]
    entries = []
    for name, is_dir, size, mode, ago in specs:
        entries.append(FileEntry(name=name, path=f"{base}/{name}", is_dir=is_dir, size=size, mtime=now - ago, mode=mode))
    return entries


def pump(seconds: float = 0.1) -> None:
    """Przetwarza zdarzenia Qt, oddając GIL wątkom tła (serwer testowy, transfery, terminal)."""
    app = QApplication.instance()
    deadline = time.monotonic() + seconds
    while True:
        if app is not None:
            app.processEvents()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.01, remaining))
    if app is not None:
        app.processEvents()


def wait_until(app: QApplication, predicate, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        pump(0.02)
    return bool(predicate())


def feed_terminal_demo(term) -> None:
    staged = (
        "ls -lah /var/www\r\n"
        "\x1b[1;34mdrwxr-xr-x\x1b[0m 4 marcin staff 4,0K 29 gru 10:12 \x1b[1;34m.\x1b[0m\r\n"
        "\x1b[1;34mdrwxr-xr-x\x1b[0m 3 root   root  4,0K 28 gru 09:40 \x1b[1;34m..\x1b[0m\r\n"
        "\x1b[1;34mdrwxr-xr-x\x1b[0m 2 marcin staff 4,0K 29 gru 10:12 \x1b[1;34mapi\x1b[0m\r\n"
        "\x1b[1;34mdrwxr-xr-x\x1b[0m 2 marcin staff 4,0K 29 gru 10:12 \x1b[1;34massets\x1b[0m\r\n"
        "\x1b[1;34mdrwxr-xr-x\x1b[0m 2 marcin staff 4,0K 29 gru 10:12 \x1b[1;34mlogs\x1b[0m\r\n"
        "\x1b[0;32m-rw-r--r--\x1b[0m 1 marcin staff 1,3K 29 gru 10:12 nginx.conf\r\n"
        "\x1b[0;32m-rwxr-xr-x\x1b[0m 1 marcin staff 1,7K 29 gru 10:12 \x1b[1;32mdeploy.sh\x1b[0m\r\n"
        "-rw-r--r-- 1 marcin staff  14K 29 gru 10:12 index.html\r\n"
        "\r\n"
    ).encode("utf-8")
    term.feed(staged)
    rest = (
        "\x1b[32mtester@vps-pilot\x1b[0m:\x1b[34m/var/www\x1b[0m$ systemctl status nginx --no-pager -l\r\n"
        "\x1b[1;32m●\x1b[0m nginx.service - A high performance web server and a reverse proxy server\r\n"
        "     Loaded: loaded (\x1b[0;32menabled\x1b[0m; preset: enabled)\r\n"
        "     Active: \x1b[1;32mactive (running)\x1b[0m since Tue 2026-12-29 10:12:04 CET; 2h 14min ago\r\n"
        "   Main PID: 1421 (nginx)\r\n"
        "      Tasks: 5 (limit: 4656)\r\n"
        "     Memory: 14.2M\r\n"
        "        CPU: 182ms\r\n"
        "     CGroup: /system.slice/nginx.service\r\n"
        "             \x1b[2m├─\x1b[0m1421 \"nginx: master process /usr/bin/nginx -g daemon on; master_process on;\"\r\n"
        "             \x1b[2m├─\x1b[0m1422 \"nginx: worker process\"\r\n"
        "             \x1b[2m└─\x1b[0m1423 \"nginx: worker process\"\r\n\r\n"
        "\x1b[32mtester@vps-pilot\x1b[0m:\x1b[34m/var/www\x1b[0m$ df -h /\r\n"
        "Filesystem      Size  Used Avail Use% Mounted on\r\n"
        "/dev/vda1        \x1b[1m40G\x1b[0m   13G   \x1b[1;32m26G\x1b[0m  \x1b[1;33m34%\x1b[0m /\r\n\r\n"
        "\x1b[32mtester@vps-pilot\x1b[0m:\x1b[34m/var/www\x1b[0m$ "
    )
    term.feed(rest.encode("utf-8"))


def main() -> int:
    app = setup_app()
    out_dir = ROOT / "screenshots"
    out_dir.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="vpspilot_shot_"))
    srv_root = tmp / "srv"
    srv_root.mkdir()
    make_demo_tree(srv_root)
    local_real = tmp / "local"
    local_real.mkdir()

    # w trybie offscreen nie chcemy blokujących okien błędów
    def fake_error(parent, title, message, detail=""):
        print(f"[error-dialog] {title}: {message} {detail}")

    session_module.show_error = fake_error
    mw_module.show_error = fake_error

    server = LocalSSHServer(str(srv_root))
    cfg_dir = tmp / "config"
    store = ConnectionStore(cfg_dir)
    prof = ConnectionProfile(
        name="Produkcja — VPS",
        host="127.0.0.1",
        port=server.port,
        username="tester",
        password="secret",
        save_password=True,
        remote_dir="/var/www",
        local_dir=str(local_real),
    )
    store.save(prof)
    saved = store.get(prof.id)

    win = mw_module.MainWindow(store)
    win._confirm_host_key = lambda *args, **kwargs: True  # type: ignore[method-assign]
    win.resize(1440, 900)
    win.show()
    pump(120 / 1000.0)
    win.grab().save(str(out_dir / "welcome.png"))

    win._launch_profile(saved)
    ok = wait_until(app, lambda: len(win._sessions) == 1 and win._sessions[0].connected, 10.0)
    if not ok:
        print("Nie udało się połączyć sesji demo")
        server.stop()
        return 1
    session = win._sessions[0]
    pump(350 / 1000.0)

    # Demo wyglądu panelu lokalnego w stylu linuksowym (na potrzeby zrzutu).
    local_display = "/home/marci/projekty"
    session.local_path = local_display
    session.local_pane.set_listing(local_display, local_demo_entries(), free_bytes=214_300_000_000)
    session.local_pane.select_paths([f"{local_display}/deploy.sh"])
    pump(120 / 1000.0)
    win.grab().save(str(out_dir / "main.png"))

    # Terminal
    session.view_seg.set_value("terminal")
    session._switch_view("terminal")
    wait_until(app, lambda: session.terminal_page.is_ready, 6.0)
    pump(350 / 1000.0)
    feed_terminal_demo(session.terminal_page.terminal)
    pump(180 / 1000.0)
    win.grab().save(str(out_dir / "terminal.png"))

    # Kolejka transferów: kilka udanych wysyłań + jeden błędny (wizualny test panelu)
    session.view_seg.set_value("files")
    session._switch_view("files")
    pump(0.15)
    upload_dir = tmp / "upload"
    upload_dir.mkdir()
    demo_uploads = [
        ("release-1.4.2.tar.gz", 48_200),
        ("db-backup-2026-12-30.sql.gz", 132_000),
        ("assets-v2.zip", 19_400),
    ]
    upload_paths = []
    for name, size in demo_uploads:
        path = upload_dir / name
        path.write_bytes(b"VPSPILOT" * (size // 8))
        upload_paths.append(str(path))
    session.upload_paths(upload_paths)
    wait_until(app, lambda: not session.transfers.has_active(), 15.0)
    pump(0.75)
    err_id = session.transfers.add_download("/var/www/nie-istnieje.sql.gz", str(upload_dir / "nie-istnieje.sql.gz"), 10)
    wait_until(app, lambda: session.transfers.get(err_id).status == "error", 8.0)
    pump(0.25)
    win.grab().save(str(out_dir / "transfers.png"))
    session.transfers.clear_finished()
    pump(0.1)

    # Okno nowego połączenia
    demo_profile = ConnectionProfile(
        name="Produkcja — VPS",
        host="vps.example.com",
        port=22,
        username="marcin",
        password="tajne-haslo",
        save_password=True,
        remote_dir="/var/www",
        local_dir="/home/marci/projekty",
    )
    dlg = ConnectionDialog(win, demo_profile, mode="new")
    dlg.show()
    pump(200 / 1000.0)
    shot = dlg.grab()
    canvas = QPixmap(shot.width() + 80, shot.height() + 80)
    canvas.fill(QColor("#0a111d"))
    p = QPainter(canvas)
    p.drawPixmap(40, 40, shot)
    p.end()
    canvas.save(str(out_dir / "connection.png"))
    dlg.close()

    win.close()
    server.stop()
    print("Zapisano zrzuty w", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
