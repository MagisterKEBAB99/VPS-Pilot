"""Motyw graficzny VPS Pilot: paleta, czcionki i arkusz stylów Qt."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtSvg import QSvgRenderer

from .config import config_dir

# Paleta
BG = "#0a111d"
BG_DEEP = "#080e18"
SIDEBAR = "#0c1524"
SURFACE = "#0e192b"
SURFACE_ALT = "#111f33"
SURFACE_HOVER = "#15263d"
BORDER = "#1c2e47"
BORDER_STRONG = "#2a4261"
TEXT = "#e7eef9"
TEXT_SOFT = "#c4d3e6"
MUTED = "#8ba0be"
FAINT = "#617692"
ACCENT = "#38bdf8"
ACCENT_HOVER = "#5fcbfa"
ACCENT_PRESSED = "#0ea5e9"
ACCENT_DARK = "#061722"
TEAL = "#2dd4bf"
GREEN = "#34d399"
AMBER = "#fbbf24"
RED = "#f87171"
VIOLET = "#a78bfa"
SELECTION = "#173a5c"

UI_FONT_FAMILY = "Noto Sans"
MONO_FONT_FAMILY = "DejaVu Sans Mono"

_UI_FONT_CANDIDATES = (
    "Inter", "Noto Sans", "Cantarell", "Adwaita Sans", "DejaVu Sans", "Liberation Sans", "Segoe UI", "Arial",
)
_MONO_FONT_CANDIDATES = (
    "JetBrains Mono", "Fira Code", "Cascadia Mono", "Noto Sans Mono", "DejaVu Sans Mono",
    "Liberation Mono", "Consolas", "Courier New",
)


def init_fonts() -> None:
    """Wybiera najlepiej dostępną czcionkę UI oraz monospace."""
    global UI_FONT_FAMILY, MONO_FONT_FAMILY
    try:
        available = set(QFontDatabase.families())
    except Exception:
        return
    for name in _UI_FONT_CANDIDATES:
        if name in available:
            UI_FONT_FAMILY = name
            break
    for name in _MONO_FONT_CANDIDATES:
        if name in available:
            MONO_FONT_FAMILY = name
            break


def ui_font(size_px: int = 13, weight: int = 400) -> QFont:
    f = QFont(UI_FONT_FAMILY)
    f.setPixelSize(size_px)
    f.setWeight(QFont.Weight(weight))
    return f


def mono_font(size_px: int = 12) -> QFont:
    f = QFont(MONO_FONT_FAMILY)
    f.setPixelSize(size_px)
    f.setStyleHint(QFont.Monospace)
    f.setFixedPitch(True)
    return f


def build_palette() -> QPalette:
    p = QPalette()
    p.setColor(QPalette.Window, QColor(SURFACE))
    p.setColor(QPalette.WindowText, QColor(TEXT))
    p.setColor(QPalette.Base, QColor("#0d1727"))
    p.setColor(QPalette.AlternateBase, QColor("#0f1b2d"))
    p.setColor(QPalette.Text, QColor(TEXT))
    p.setColor(QPalette.Button, QColor("#14233a"))
    p.setColor(QPalette.ButtonText, QColor("#dce8f8"))
    p.setColor(QPalette.Highlight, QColor(SELECTION))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    p.setColor(QPalette.ToolTipBase, QColor("#18263c"))
    p.setColor(QPalette.ToolTipText, QColor(TEXT))
    p.setColor(QPalette.PlaceholderText, QColor(FAINT))
    p.setColor(QPalette.Link, QColor(ACCENT))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(FAINT))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(FAINT))
    return p


def _write_ui_asset(name: str, svg: str) -> Path:
    cache = config_dir() / "ui"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / name
    renderer = QSvgRenderer(svg.encode("utf-8"))
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter

    image = QImage(16, 16, QImage.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, 16, 16))
    painter.end()
    try:
        image.save(str(path), "PNG")
    except Exception:
        pass
    return path


def _assets() -> dict[str, str]:
    check = _write_ui_asset(
        "check.png",
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#061722" '
        'stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    )
    up = _write_ui_asset(
        "sort_up.png",
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8ba0be" '
        'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m6 15 6-6 6 6"/></svg>',
    )
    down = _write_ui_asset(
        "sort_down.png",
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8ba0be" '
        'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>',
    )
    return {k: v.as_posix() for k, v in {"check": check, "up": up, "down": down}.items()}


_QSS = r"""
* { outline: none; }
QWidget { color: #dce7f5; font-size: 13px; }
QMainWindow, QWidget#appRoot { background: #0a111d; }
QWidget#contentArea { background: #0a111d; }
QStackedWidget#mainStack, QStackedWidget#sessionStack { background: transparent; border: none; }
QDialog { background: transparent; }
QToolTip {
    background: #18283f; color: #e9f1fb; border: 1px solid #2d4868;
    padding: 6px 9px; border-radius: 6px; font-size: 12px;
}
QLabel { background: transparent; }

/* ---------------- Sidebar ---------------- */
QFrame#sidebar { background: #0c1524; border-right: 1px solid #17273d; }
QLabel#brandTitle { font-size: 20px; font-weight: 800; color: #f5f9ff; }
QLabel#brandSub { font-size: 11px; color: #7088a8; font-weight: 500; }
QLabel#sectionLabel { font-size: 11px; font-weight: 700; color: #7e94b3; }
QLabel#countBadge {
    background: #14243a; color: #8fb2d8; border: 1px solid #203a58;
    border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 600;
}
QLineEdit#sidebarSearch {
    background: #101d30; border: 1px solid #1d304a; border-radius: 9px;
    padding: 8px 8px 8px 6px; color: #e7eef9; font-size: 13px;
}
QLineEdit#sidebarSearch:focus { border-color: #2f7fb8; background: #112036; }
QListWidget#connectionList { background: transparent; border: none; padding: 0px; }
QListWidget#connectionList::item { border: none; background: transparent; }
QWidget#emptyConnectionsBox { background: transparent; }
QLabel#emptyTitle { color: #a9bcd6; font-size: 13px; font-weight: 600; }
QLabel#emptyDesc { color: #6c82a1; font-size: 12px; }
QFrame#sidebarDivider { background: #17273d; max-height: 1px; min-height: 1px; border: none; }
QPushButton#sidebarPrimary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3cc8ff, stop:1 #2dd4bf);
    color: #051622; border: none; border-radius: 9px; padding: 10px 14px;
    font-size: 13px; font-weight: 700;
}
QPushButton#sidebarPrimary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #62d5ff, stop:1 #52e2d0);
}
QPushButton#sidebarPrimary:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #24b4ec, stop:1 #1fbfae);
}
QPushButton#sidebarSecondary {
    background: #111e31; color: #d7e6f7; border: 1px solid #223a58;
    border-radius: 9px; padding: 9px 14px; font-size: 13px; font-weight: 600;
}
QPushButton#sidebarSecondary:hover { background: #162840; border-color: #315273; }
QPushButton#sidebarSecondary:pressed { background: #0f1c2e; }
QLabel#sidebarHint { color: #5f7592; font-size: 11px; }

/* ---------------- Przyciski ---------------- */
QPushButton {
    background: #14233a; border: 1px solid #243b59; border-radius: 8px;
    padding: 7px 13px; color: #dce8f8; font-weight: 600; font-size: 13px;
}
QPushButton:hover { background: #1a2d48; border-color: #345371; }
QPushButton:pressed { background: #101c2f; }
QPushButton:disabled { color: #536782; background: #101a2b; border-color: #18283e; }
QPushButton#primaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3cc8ff, stop:1 #2dd4bf);
    color: #051622; border: 1px solid transparent; font-weight: 700; padding: 8px 16px;
}
QPushButton#primaryBtn:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6bd6ff, stop:1 #5fe5d4); }
QPushButton#primaryBtn:pressed { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #24b4ec, stop:1 #1fbfae); }
QPushButton#primaryBtn:disabled { background: #1b3247; color: #5b748f; border-color: #1e364f; }
QPushButton#secondaryBtn { background: #14233a; color: #dce8f8; border: 1px solid #263f5f; }
QPushButton#secondaryBtn:hover { background: #1b2f4b; border-color: #3a5b7d; }
QPushButton#ghostBtn { background: transparent; color: #a9bedb; border: 1px solid transparent; padding: 6px 10px; }
QPushButton#ghostBtn:hover { background: #162841; color: #eef5ff; border-color: #223a58; }
QPushButton#ghostBtn:pressed { background: #101c2e; }
QPushButton#ghostBtn:disabled { color: #4f637e; background: transparent; border-color: transparent; }
QPushButton#dangerBtn { background: #dc4c5a; color: #ffffff; border: 1px solid #e5626e; font-weight: 700; }
QPushButton#dangerBtn:hover { background: #ea5d6a; border-color: #f07a85; }
QPushButton#dangerBtn:pressed { background: #c43d4b; }
QPushButton#iconBtn {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 0px; min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px;
}
QPushButton#iconBtn:hover { background: #172941; border-color: #243e5d; }
QPushButton#iconBtn:pressed { background: #101d2f; }
QPushButton#iconBtn:disabled { background: transparent; border-color: transparent; }
QToolButton#iconMenuBtn {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 0px; min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px;
}
QToolButton#iconMenuBtn:hover { background: #172941; border-color: #243e5d; }
QToolButton#iconMenuBtn::menu-indicator { image: none; width: 0px; height: 0px; }
QToolButton#tabCloseBtn { background: transparent; border: none; border-radius: 5px; padding: 2px; }
QToolButton#tabCloseBtn:hover { background: #263f5e; }
QPushButton#railPrimary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3cc8ff, stop:1 #2dd4bf);
    border: none; border-radius: 24px; min-width: 48px; max-width: 48px; min-height: 48px; max-height: 48px; padding: 0px;
}
QPushButton#railPrimary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6bd6ff, stop:1 #5fe5d4); }
QPushButton#railPrimary:pressed { background: #23b5ea; }
QPushButton#railPrimary:disabled { background: #172940; border: 1px solid #213752; }
QPushButton#railSecondary {
    background: #13243a; border: 1px solid #2a4a6c; border-radius: 24px;
    min-width: 48px; max-width: 48px; min-height: 48px; max-height: 48px; padding: 0px;
}
QPushButton#railSecondary:hover { background: #1a3250; border-color: #3a6590; }
QPushButton#railSecondary:pressed { background: #0f1d30; }
QPushButton#railSecondary:disabled { background: #111d2e; border-color: #1b2d44; }
QLabel#railCaption { color: #7a91b1; font-size: 10px; font-weight: 700; }
QLabel#railSep { background: #1d314b; max-height: 1px; min-height: 1px; }

/* ---------------- Formularze ---------------- */
QLineEdit {
    background: #0c1728; border: 1px solid #223752; border-radius: 8px;
    padding: 6px 10px; color: #e7eef9; selection-background-color: #1f5985;
    selection-color: #ffffff; font-size: 13px;
}
QLineEdit:hover { border-color: #2b4566; }
QLineEdit:focus { border-color: #3aa7e8; background: #0d1a2d; }
QLineEdit:disabled { color: #617692; background: #0d1625; border-color: #1a2a40; }
QLineEdit#pathEdit {
    background: #0a1423; border: 1px solid #1b2f49; border-radius: 7px;
    padding: 6px 6px; font-size: 12px; color: #d5e3f5;
}
QLineEdit#pathEdit:focus { border-color: #2f8fc9; background: #0b1728; }
QCheckBox { spacing: 8px; color: #bfd0e5; font-size: 12px; }
QCheckBox:disabled { color: #5d728e; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #3a5577; background: #0d192b;
}
QCheckBox::indicator:hover { border-color: #4f86b8; }
QCheckBox::indicator:checked {
    background: #38bdf8; border-color: #38bdf8; image: url(@CHECK@);
}
QCheckBox::indicator:checked:disabled { background: #2a506c; border-color: #2a506c; }
QFrame#segmentedControl { background: #0c1727; border: 1px solid #1e314a; border-radius: 10px; }
QPushButton#segBtn {
    background: transparent; border: 1px solid transparent; border-radius: 7px;
    color: #8ea5c3; padding: 6px 13px; font-weight: 600; font-size: 12px;
}
QPushButton#segBtn:hover { color: #dbe9fa; background: #132338; }
QPushButton#segBtn:checked { background: #1b3652; border-color: #2e5b82; color: #f3f9ff; }

/* ---------------- Tabele ---------------- */
QTableView {
    background: #0d1727; alternate-background-color: #0f1b2d; border: none;
    gridline-color: transparent; selection-background-color: #17395a; selection-color: #ffffff;
    color: #dce7f5; font-size: 13px;
}
QTableView::item { padding: 0px 10px; border: none; }
QTableView::item:hover { background: #13233a; }
QTableView::item:selected { background: #17395a; color: #ffffff; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section {
    background: #0d1727; color: #8197b5; border: none; border-bottom: 1px solid #1b2d46;
    padding: 8px 10px; font-size: 10px; font-weight: 700;
}
QHeaderView::section:hover { color: #b9cce5; }
QHeaderView::up-arrow { image: url(@UP@); width: 10px; height: 10px; subcontrol-position: center right; }
QHeaderView::down-arrow { image: url(@DOWN@); width: 10px; height: 10px; subcontrol-position: center right; }
QTableCornerButton::section { background: #0d1727; border: none; }

/* ---------------- Paski przewijania ---------------- */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #263d5b; min-height: 28px; border-radius: 4px; margin: 0px 2px; }
QScrollBar::handle:vertical:hover { background: #385b82; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #263d5b; min-width: 28px; border-radius: 4px; margin: 2px 0px; }
QScrollBar::handle:horizontal:hover { background: #385b82; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QScrollArea { background: transparent; border: none; }
QAbstractScrollArea::corner { background: transparent; }

/* ---------------- Menu ---------------- */
QMenu { background: #111e31; border: 1px solid #273f5e; border-radius: 9px; padding: 6px; }
QMenu::item { padding: 7px 28px 7px 10px; border-radius: 6px; color: #dce8f8; font-size: 13px; background: transparent; }
QMenu::item:selected { background: #1a3150; color: #ffffff; }
QMenu::item:disabled { color: #5a6e89; }
QMenu::separator { height: 1px; background: #1f334e; margin: 5px 8px; }
QMenu::icon { padding-left: 8px; }

/* ---------------- Zakładki sesji ---------------- */
QWidget#tabStrip { background: #0a111d; }
QTabBar#sessionTabs { background: transparent; }
QTabBar#sessionTabs::tab {
    background: transparent; color: #8398b6; padding: 8px 8px 8px 10px; margin: 6px 4px 0px 0px;
    border: 1px solid transparent; border-bottom: none; border-top-left-radius: 9px; border-top-right-radius: 9px;
    font-weight: 600; font-size: 12px;
}
QTabBar#sessionTabs::tab:hover { background: #101d30; color: #dbe8f8; }
QTabBar#sessionTabs::tab:selected { background: #0d1829; color: #f4f9ff; border-color: #1d314b; }

/* ---------------- Panel powitalny ---------------- */
QLabel#welcomePill {
    background: #102338; color: #6ed4f7; border: 1px solid #1e415f; border-radius: 12px;
    padding: 5px 14px; font-size: 11px; font-weight: 700;
}
QLabel#welcomeTitle { font-size: 38px; font-weight: 800; color: #f6faff; }
QLabel#welcomeSubtitle { font-size: 15px; color: #95abc9; line-height: 150%; }
QFrame#featureCard {
    background: #0f1b2d; border: 1px solid #1d314a; border-radius: 14px;
}
QFrame#featureCard:hover { background: #122035; border-color: #2a4667; }
QLabel#featureIcon {
    background: #112840; border: 1px solid #1d4264; border-radius: 11px;
}
QLabel#featureTitle { font-size: 14px; font-weight: 700; color: #edf5ff; }
QLabel#featureDesc { font-size: 12px; color: #8ea4c2; }
QLabel#recentLabel { font-size: 12px; color: #6f86a5; font-weight: 600; }

/* ---------------- Nagłówek sesji ---------------- */
QWidget#sessionPage { background: #0d1829; }
QFrame#sessionHeader { background: #0d1829; border-bottom: 1px solid #182a42; }
QLabel#sessionAvatar {
    background: #102a42; border: 1px solid #1e4568; border-radius: 11px;
}
QLabel#sessionTitle { font-size: 16px; font-weight: 700; color: #f3f8ff; }
QLabel#sessionAddr { font-size: 12px; color: #8398b6; }
QFrame#statusPill { border-radius: 11px; border: 1px solid #1e3d59; background: #0f2235; }
QFrame#statusPill[state="connecting"] { border-color: #5a4a1c; background: #2a2413; }
QFrame#statusPill[state="disconnected"] { border-color: #5e2a34; background: #2b1720; }
QLabel#statusPillText { font-size: 11px; font-weight: 700; color: #7dd3fc; }
QLabel#statusPillText[state="connected"] { color: #86efac; }
QLabel#statusPillText[state="connecting"] { color: #fcd34d; }
QLabel#statusPillText[state="disconnected"] { color: #fda4af; }

/* ---------------- Panele plików ---------------- */
QFrame#paneCard { background: #0f1a2c; border: 1px solid #1d314b; border-radius: 12px; }
QLabel#paneIcon { background: #11263e; border: 1px solid #1d3c5b; border-radius: 8px; }
QLabel#paneIcon[side="remote"] { background: #0f2a32; border-color: #1b4a52; }
QLabel#paneTitle { font-size: 11px; font-weight: 700; color: #a8bdd9; }
QLabel#paneSubtitle { font-size: 11px; color: #6d84a3; }
QFrame#paneFooter { background: transparent; border-top: 1px solid #182a41; }
QLabel#paneFooterText { font-size: 11px; color: #7489a7; }

/* ---------------- Terminal ---------------- */
QFrame#terminalCard { background: #080f1b; border: 1px solid #1c2e47; border-radius: 12px; }
QFrame#terminalTopBar { background: transparent; border-bottom: 1px solid #14243a; }
QLabel#terminalIcon { background: #10263c; border: 1px solid #1d3d5c; border-radius: 8px; }
QLabel#terminalTitle { font-size: 13px; font-weight: 700; color: #edf5ff; }
QLabel#terminalAddr { font-size: 12px; color: #7f95b4; }
QLabel#terminalHint { font-size: 11px; color: #5e7492; }
QLabel#terminalStatus { font-size: 11px; font-weight: 700; color: #86efac; }
QLabel#terminalStatus[state="connecting"] { color: #fcd34d; }
QLabel#terminalStatus[state="disconnected"] { color: #fda4af; }

/* ---------------- Kolejka transferów ---------------- */
QFrame#transferPanel { background: #0c1626; border-top: 1px solid #1b2e48; }
QLabel#transferTitle { font-size: 13px; font-weight: 700; color: #e9f2fd; }
QLabel#transferCountBadge {
    background: #14314b; color: #8fd7fb; border: 1px solid #214b6e; border-radius: 9px;
    padding: 1px 8px; font-size: 11px; font-weight: 700;
}
QLabel#transferSummary { font-size: 12px; color: #8198b7; }
QFrame#transferRow { background: #101d30; border: 1px solid #1c314b; border-radius: 9px; }
QFrame#transferIconBadge { background: #10283f; border: 1px solid #1e4263; border-radius: 8px; }
QFrame#transferIconBadge[direction="download"] { background: #102a33; border-color: #1d4a54; }
QLabel#transferName { font-size: 13px; font-weight: 600; color: #eef5ff; }
QLabel#transferPercent { font-size: 12px; font-weight: 700; color: #a9d8f8; }
QLabel#transferMeta { font-size: 11px; color: #7f95b3; }
QProgressBar#transferBar {
    background: #162740; border: none; border-radius: 3px; height: 6px; min-height: 6px; max-height: 6px;
    text-align: center; color: transparent;
}
QProgressBar#transferBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #38bdf8, stop:1 #2dd4bf);
    border-radius: 3px;
}
QProgressBar#transferBar[state="done"]::chunk { background: #34d399; }
QProgressBar#transferBar[state="error"]::chunk { background: #f87171; }
QProgressBar#transferBar[state="cancelled"]::chunk { background: #64748b; }
QProgressBar#transferBar[state="pending"]::chunk { background: #3b5677; }

/* ---------------- Pasek statusu ---------------- */
QFrame#statusStrip { background: #0a111d; border-top: 1px solid #16263d; }
QLabel#statusText { font-size: 11px; color: #7f95b4; }
QLabel#statusRight { font-size: 11px; color: #647b9c; }

/* ---------------- Okna dialogowe ---------------- */
QFrame#dialogCard { background: #101c2e; border: 1px solid #29425f; border-radius: 14px; }
QLabel#dialogIconBadge { background: #112a44; border: 1px solid #204769; border-radius: 11px; }
QLabel#dialogIconBadge[level="danger"] { background: #331923; border-color: #6e2c3d; }
QLabel#dialogIconBadge[level="warning"] { background: #2e2514; border-color: #6b5424; }
QLabel#dialogTitle { font-size: 18px; font-weight: 800; color: #f5f9ff; }
QLabel#dialogSubtitle { font-size: 12px; color: #8ba0be; }
QLabel#fieldLabel { font-size: 11px; font-weight: 700; color: #98aecb; }
QLabel#fieldHint { font-size: 11px; color: #6f84a3; }
QLabel#dialogMessage { font-size: 13px; color: #c8d7ea; }
QLabel#dialogDetail { font-size: 12px; color: #8da2c0; }
QFrame#errorBanner { background: #341822; border: 1px solid #743043; border-radius: 8px; }
QLabel#errorText { color: #fecdd3; font-size: 12px; }
QFrame#infoBanner { background: #10263b; border: 1px solid #1f4668; border-radius: 8px; }
QLabel#infoText { color: #a9cbe8; font-size: 12px; }
QFrame#warningBanner { background: #2c2414; border: 1px solid #604c20; border-radius: 8px; }
QLabel#warningText { color: #fde6a6; font-size: 12px; }
QLabel#fingerprintBox {
    background: #0a1423; border: 1px solid #223a57; border-radius: 8px; padding: 10px 12px;
    color: #8fdcff; font-size: 12px;
}
QLabel#dialogSectionLabel { font-size: 11px; font-weight: 700; color: #7f96b6; }
QFrame#dialogDivider { background: #1d314a; max-height: 1px; min-height: 1px; }

/* ---------------- Toast ---------------- */
QLabel#toast {
    background: #14273e; color: #eaf3ff; border: 1px solid #2c4b6e; border-radius: 9px;
    padding: 9px 16px; font-size: 12px; font-weight: 600;
}
QLabel#toast[kind="success"] { background: #0f2b24; border-color: #23634f; color: #b8f5dc; }
QLabel#toast[kind="error"] { background: #331922; border-color: #763346; color: #ffd3da; }
QLabel#toast[kind="warning"] { background: #2d2515; border-color: #665124; color: #fbe5a8; }
"""


def build_stylesheet() -> str:
    assets = _assets()
    return (
        _QSS.replace("@CHECK@", assets["check"])
        .replace("@UP@", assets["up"])
        .replace("@DOWN@", assets["down"])
    )
