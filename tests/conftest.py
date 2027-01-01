"""Konfiguracja pytest: aplikacja Qt w trybie offscreen, czcionki, serwer testowy."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("VPS_PILOT_DISABLE_UPDATE_CHECK", "1")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.util import pump, wait_remote, wait_until  # noqa: E402
from vpspilot import theme  # noqa: E402
from vpspilot.config import ConnectionProfile, ConnectionStore  # noqa: E402
from vpspilot.icons import logo_icon  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if sys.platform == "win32" and not QFontDatabase.families():
        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for filename in ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "seguisb.ttf", "consola.ttf", "consolab.ttf", "consolai.ttf"):
            if (font_dir / filename).exists():
                QFontDatabase.addApplicationFont(str(font_dir / filename))
        theme.UI_FONT_FAMILY = "Segoe UI"
        theme.MONO_FONT_FAMILY = "Consolas"
    else:
        theme.init_fonts()
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(13, 400))
    app.setPalette(theme.build_palette())
    app.setWindowIcon(logo_icon())
    app.setStyleSheet(theme.build_stylesheet())
    yield app


@pytest.fixture
def gui_env(qapp, tmp_path, monkeypatch):
    from tests.ssh_test_server import LocalSSHServer
    from vpspilot.widgets import session as session_module
    from vpspilot.widgets.session import SessionPage

    srv_root = tmp_path / "srv"
    www = srv_root / "var" / "www"
    (www / "assets").mkdir(parents=True)
    (www / "index.html").write_text("<h1>Hello</h1>", encoding="utf-8")
    (www / "style.css").write_text("body { color: red; }", encoding="utf-8")
    (www / "assets" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"logo" * 100)
    (www / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    local_root = tmp_path / "local"
    local_root.mkdir()
    (local_root / "lokalny.txt").write_text("lokalny plik", encoding="utf-8")

    server = LocalSSHServer(str(srv_root))
    store = ConnectionStore(tmp_path / "config")
    profile = ConnectionProfile(
        name="Test VPS",
        host="127.0.0.1",
        port=server.port,
        username="tester",
        password="secret",
        remote_dir="/var/www",
        local_dir=str(local_root),
    )

    errors: list[tuple] = []
    texts: list[str] = []
    conflicts: list[str | None] = []
    perms: list[int] = []
    confirms: list[bool] = []

    monkeypatch.setattr(session_module, "show_error", lambda parent, title, message, detail="": errors.append((title, message, detail)))
    monkeypatch.setattr(session_module, "ask_text", lambda *a, **k: texts.pop(0) if texts else None)
    monkeypatch.setattr(session_module, "ask_conflict", lambda parent, names: conflicts.pop(0) if conflicts else None)
    monkeypatch.setattr(session_module, "ask_permissions", lambda parent, name, mode, is_dir=False: perms.pop(0) if perms else None)
    monkeypatch.setattr(session_module, "confirm", lambda *a, **k: confirms.pop(0) if confirms else True)

    page = SessionPage(profile, store, lambda *a, **k: True)
    page.resize(1280, 800)
    page.show()
    pump(0.04)
    page.connect_session()
    pump(0.03)
    assert wait_until(lambda: page.remote_path is not None, 8.0)
    wait_remote(page)

    env = SimpleNamespace(
        app=qapp, page=page, server=server, store=store, profile=profile,
        local=local_root, srv=srv_root, www=www, errors=errors, texts=texts,
        conflicts=conflicts, perms=perms, confirms=confirms,
    )
    try:
        yield env
    finally:
        try:
            page.shutdown()
        except Exception:
            pass
        page.close()
        page.deleteLater()
        pump(0.04)
        server.stop()
