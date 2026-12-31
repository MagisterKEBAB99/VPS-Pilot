"""Emulowany terminal ANSI/VT (pyte) + kanał powłoki SSH (Paramiko)."""

from __future__ import annotations

import codecs
import socket
import threading
from typing import Callable

import paramiko
import pyte
from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..formatting import plural_pl
from ..icons import ACCENT, ACCENT_AMBER, ACCENT_GREEN, ACCENT_RED, MUTED, dot_pixmap, pixmap
from ..sshcore import VpsError
from .common import make_badge, make_button, style_menu

# ---------------------------------------------------------------------------
# Paleta terminala (Tokyo Night-ish)
# ---------------------------------------------------------------------------
TERM_BG = "#080f1b"
TERM_FG = "#c9d5ea"
TERM_CURSOR = "#38bdf8"
TERM_SEL = "#1d4a73"

ANSI_COLORS = {
    "black": "#1c2434", "red": "#f7768e", "green": "#9ece6a", "brown": "#e0af68", "yellow": "#e0af68",
    "blue": "#7aa2f7", "magenta": "#bb9af7", "cyan": "#7dcfff", "white": "#c0caf5",
    "brightblack": "#4b5875", "brightred": "#ff8a9d", "brightgreen": "#b9f27c", "brightbrown": "#f4b860",
    "brightyellow": "#f4b860", "brightblue": "#8fb1ff", "brightmagenta": "#cba6ff",
    "bfightmagenta": "#cba6ff", "brightcyan": "#9ed9ff", "brightwhite": "#ffffff",
}
NORMAL_TO_BRIGHT = {
    "black": "brightblack", "red": "brightred", "green": "brightgreen", "brown": "brightbrown",
    "yellow": "brightyellow", "blue": "brightblue", "magenta": "brightmagenta", "cyan": "brightcyan",
    "white": "brightwhite",
}
_BLANK = pyte.screens.Char(
    data=" ", fg="default", bg="default", bold=False, italics=False, underscore=False,
    strikethrough=False, reverse=False, blink=False,
)
_HEX = set("0123456789abcdef")

PAD_X = 12.0
PAD_Y = 10.0
SCROLLBACK = 5000


def _resolve_color(value, default_hex: str, bold: bool = False) -> str:
    if value is None or value == "default":
        return default_hex
    name = str(value).lower()
    if name in ANSI_COLORS:
        if bold and name in NORMAL_TO_BRIGHT:
            return ANSI_COLORS[NORMAL_TO_BRIGHT[name]]
        return ANSI_COLORS[name]
    raw = name.lstrip("#")
    if len(raw) == 6 and all(c in _HEX for c in raw):
        return "#" + raw
    if len(raw) == 3 and all(c in _HEX for c in raw):
        return "#" + "".join(c * 2 for c in raw)
    return default_hex


def _cell(line, x: int):
    if line is None:
        return _BLANK
    try:
        ch = line.get(x)
    except Exception:
        ch = None
    return ch if ch is not None else _BLANK


class TerminalWidget(QWidget):
    inputBytes = Signal(bytes)
    resized = Signal(int, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.IBeamCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(360, 180)
        self._font_size = 11.0
        self._init_fonts()
        self._cols = 80
        self._rows = 24
        self._new_screen(80, 24)
        self._scroll_offset = 0
        self._sel_start: tuple[int, int] | None = None
        self._sel_end: tuple[int, int] | None = None
        self._selecting = False
        self._paint_timer = QTimer(self)
        self._paint_timer.setSingleShot(True)
        self._paint_timer.setInterval(12)
        self._paint_timer.timeout.connect(self.update)

    # -- czcionki i geometria ------------------------------------------------
    def _init_fonts(self) -> None:
        base = QFont(theme.MONO_FONT_FAMILY)
        base.setPointSizeF(self._font_size)
        base.setStyleHint(QFont.Monospace)
        base.setFixedPitch(True)
        base.setKerning(False)
        self._font = base
        self._bold_font = QFont(base)
        self._bold_font.setBold(True)
        self._italic_font = QFont(base)
        self._italic_font.setItalic(True)
        self._bold_italic_font = QFont(base)
        self._bold_italic_font.setBold(True)
        self._bold_italic_font.setItalic(True)
        from PySide6.QtGui import QFontMetricsF
        fm = QFontMetricsF(base)
        self._cell_w = max(6.0, fm.horizontalAdvance("M"))
        self._cell_h = max(12.0, fm.lineSpacing())
        self._ascent = fm.ascent()

    @property
    def cols(self) -> int:
        return self._cols

    @property
    def rows(self) -> int:
        return self._rows

    def _new_screen(self, cols: int, rows: int) -> None:
        self.screen = pyte.HistoryScreen(cols, rows, history=SCROLLBACK)
        self.stream = pyte.Stream(self.screen)
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._cols = cols
        self._rows = rows
        self._scroll_offset = 0
        self._sel_start = None
        self._sel_end = None

    def reset_screen(self, cols: int | None = None, rows: int | None = None) -> None:
        self._new_screen(int(cols or self._cols), int(rows or self._rows))
        self.update()

    def _recompute_grid(self) -> None:
        if not hasattr(self, "screen"):
            return
        cols = max(20, int((self.width() - 2 * PAD_X) // self._cell_w))
        rows = max(5, int((self.height() - 2 * PAD_Y) // self._cell_h))
        if cols != self._cols or rows != self._rows:
            self._cols = cols
            self._rows = rows
            self._resize_emulator(rows, cols)
            self._clamp_scroll()
            self.resized.emit(cols, rows)
            self.update()

    def _resize_emulator(self, rows: int, cols: int) -> None:
        """Zmiana rozmiaru bez gubienia górnych linii (trafiają do historii)."""
        old_rows = self.screen.lines
        if rows < old_rows:
            for r in range(old_rows - rows):
                line = self.screen.buffer.get(r)
                if line is not None:
                    self.screen.history.top.append(line)
            while len(self.screen.history.top) > SCROLLBACK:
                self.screen.history.top.popleft()
        try:
            self.screen.resize(rows, cols)
        except Exception:
            pass
        try:
            cursor = self.screen.cursor
            if cursor.y >= rows:
                cursor.y = rows - 1
            if cursor.x >= cols:
                cursor.x = cols - 1
        except Exception:
            pass

    def _clamp_scroll(self) -> None:
        max_scroll = len(self.screen.history.top)
        self._scroll_offset = max(0, min(self._scroll_offset, max_scroll))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._recompute_grid()

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(900, 440)

    # -- wejście z serwera ---------------------------------------------------
    def feed(self, data: bytes) -> None:
        try:
            text = self._decoder.decode(bytes(data))
        except Exception:
            return
        if not text:
            return
        try:
            self.stream.feed(text)
        except Exception:
            return
        self._clamp_scroll()
        self._paint_timer.start()

    def write_text(self, text: str) -> None:
        """Pomocnicze: dopisuje tekst (np. komunikat) przez emulator."""
        self.feed(text.encode("utf-8"))

    # -- kolor / zaznaczenie -------------------------------------------------
    @staticmethod
    def _colors(ch) -> tuple[str, str]:
        fg = _resolve_color(ch.fg, TERM_FG, bold=bool(ch.bold))
        bg = _resolve_color(ch.bg, TERM_BG, bold=False)
        if ch.reverse:
            fg, bg = bg, fg
        return fg, bg

    def _bounds(self) -> tuple[tuple[int, int], tuple[int, int]] | None:
        if self._sel_start is None or self._sel_end is None:
            return None
        return (self._sel_start, self._sel_end) if self._sel_start <= self._sel_end else (self._sel_end, self._sel_start)

    def _is_selected(self, line_no: int, x: int) -> bool:
        bounds = self._bounds()
        if bounds is None:
            return False
        a, b = bounds
        return a <= (line_no, x) <= b

    def _line_at(self, line_no: int, hist_list: list | None = None):
        hist_len = len(self.screen.history.top)
        if line_no < 0:
            return None
        if line_no < hist_len:
            if hist_list is not None:
                return hist_list[line_no]
            return list(self.screen.history.top)[line_no]
        buf_line = line_no - hist_len
        if 0 <= buf_line < self._rows:
            return self.screen.buffer.get(buf_line)
        return None

    # -- renderowanie --------------------------------------------------------
    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        w = float(self.width())
        h = float(self.height())
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0)), 11.0, 11.0)
        painter.setClipPath(clip)
        painter.fillRect(QRectF(0, 0, w, h), QColor(TERM_BG))

        cols = self._cols
        rows = self._rows
        cw = self._cell_w
        ch_h = self._cell_h
        hist_len = len(self.screen.history.top)
        total = hist_len + rows
        offset = max(0, min(self._scroll_offset, hist_len))
        start_line = total - rows - offset
        hist = list(self.screen.history.top) if start_line < hist_len else None

        for r in range(rows):
            line_no = start_line + r
            if line_no < 0 or line_no >= total:
                continue
            line = hist[line_no] if (line_no < hist_len and hist is not None) else (self.screen.buffer.get(line_no - hist_len) if line_no >= hist_len else None)
            y = PAD_Y + r * ch_h
            # tła
            for x in range(cols):
                ch = _cell(line, x)
                _fg, bg = self._colors(ch)
                if self._is_selected(line_no, x):
                    bg = TERM_SEL
                if bg != TERM_BG:
                    painter.fillRect(QRectF(PAD_X + x * cw, y, cw + 0.7, ch_h + 0.7), QColor(bg))
            # znaki i dekoracje
            for x in range(cols):
                ch = _cell(line, x)
                data = ch.data
                fg, _bg = self._colors(ch)
                selected = self._is_selected(line_no, x)
                if selected and fg.lower() == TERM_SEL:
                    fg = "#ffffff"
                px = PAD_X + x * cw
                if data and data != " " and data != "\x00":
                    if ch.bold and ch.italics:
                        font = self._bold_italic_font
                    elif ch.bold:
                        font = self._bold_font
                    elif ch.italics:
                        font = self._italic_font
                    else:
                        font = self._font
                    painter.setFont(font)
                    painter.setPen(QColor(fg))
                    painter.drawText(QPointF(px, y + self._ascent), data)
                if ch.underscore:
                    painter.setPen(QPen(QColor(fg), 1.0))
                    yy = y + ch_h - 2.5
                    painter.drawLine(QPointF(px, yy), QPointF(px + cw, yy))
                if ch.strikethrough:
                    painter.setPen(QPen(QColor(fg), 1.0))
                    yy = y + ch_h * 0.55
                    painter.drawLine(QPointF(px, yy), QPointF(px + cw, yy))

        # kursor (tylko gdy widok nie jest przewinięty)
        if offset == 0 and not self.screen.cursor.hidden:
            cx = int(self.screen.cursor.x)
            cy = int(self.screen.cursor.y)
            if 0 <= cx < cols and 0 <= cy < rows:
                px = PAD_X + cx * cw
                py = PAD_Y + cy * ch_h
                cursor_cell = _cell(self.screen.buffer.get(cy), cx)
                if self.hasFocus():
                    painter.fillRect(QRectF(px, py + 1, cw, ch_h - 2), QColor(TERM_CURSOR))
                    if cursor_cell.data and cursor_cell.data != " ":
                        painter.setFont(self._bold_font)
                        painter.setPen(QColor("#04131f"))
                        painter.drawText(QPointF(px, py + self._ascent), cursor_cell.data)
                else:
                    painter.setPen(QPen(QColor(TERM_CURSOR), 1.4))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRect(QRectF(px + 0.8, py + 1.8, cw - 1.6, ch_h - 3.6))

        # wskaźnik przewijania
        if hist_len > 0:
            track_top = PAD_Y
            track_bottom = h - PAD_Y
            track_h = max(10.0, track_bottom - track_top)
            thumb_h = max(20.0, track_h * (rows / max(1, total)))
            denom = max(1, hist_len)
            thumb_y = track_top + (offset / denom) * (track_h - thumb_h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 22))
            painter.drawRoundedRect(QRectF(w - 8.0, track_top, 3.0, track_h), 1.5, 1.5)
            painter.setBrush(QColor(56, 189, 248, 150))
            painter.drawRoundedRect(QRectF(w - 8.0, thumb_y, 3.0, thumb_h), 1.5, 1.5)

        if offset > 0:
            label = f"↑ {offset} {plural_pl(offset, 'linia', 'linie', 'linii')} historii"
            painter.setFont(theme.ui_font(10, 600))
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(label) + 20
            pill = QRectF(w - tw - 16, 8, tw, 22)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(18, 43, 68, 238))
            painter.drawRoundedRect(pill, 11, 11)
            painter.setPen(QColor("#bde3ff"))
            painter.drawText(pill, Qt.AlignCenter, label)
        painter.end()

    # -- mysz / zaznaczanie --------------------------------------------------
    def _cell_at(self, pos: QPoint | QPointF) -> tuple[int, int]:
        hist_len = len(self.screen.history.top)
        total = hist_len + self._rows
        offset = max(0, min(self._scroll_offset, hist_len))
        start_line = total - self._rows - offset
        col = int((pos.x() - PAD_X) // self._cell_w)
        row = int((pos.y() - PAD_Y) // self._cell_h)
        col = max(0, min(self._cols - 1, col))
        row = max(0, min(self._rows - 1, row))
        line_no = max(0, min(total - 1, start_line + row))
        return line_no, col

    def _word_bounds(self, line_no: int, col: int) -> tuple[int, int] | None:
        line = self._line_at(line_no)

        def is_word(x: int) -> bool:
            data = _cell(line, x).data or " "
            return data.strip() != ""

        if not is_word(col):
            return None
        start = col
        end = col
        while start > 0 and is_word(start - 1):
            start -= 1
        while end + 1 < self._cols and is_word(end + 1):
            end += 1
        return start, end

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            pos = self._cell_at(event.position())
            self._selecting = True
            self._sel_start = pos
            self._sel_end = pos
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._selecting and event.buttons() & Qt.LeftButton:
            self._sel_end = self._cell_at(event.position())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton and self._selecting:
            self._selecting = False
            if self._sel_start == self._sel_end:
                self._sel_start = None
                self._sel_end = None
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            line_no, col = self._cell_at(event.position())
            bounds = self._word_bounds(line_no, col)
            if bounds is None:
                self._sel_start = None
                self._sel_end = None
            else:
                self._sel_start = (line_no, bounds[0])
                self._sel_end = (line_no, bounds[1])
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        delta = event.angleDelta().y()
        if delta == 0:
            return
        step = max(1, int(abs(delta) / 120.0) * 3)
        max_scroll = len(self.screen.history.top)
        if delta > 0:
            self._scroll_offset = min(max_scroll, self._scroll_offset + step)
        else:
            self._scroll_offset = max(0, self._scroll_offset - step)
        self.update()
        event.accept()

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        menu = style_menu(QMenu(self))
        bounds = self._bounds()
        has_sel = bool(bounds and bounds[0] != bounds[1])
        act_copy = menu.addAction(pixmap("copy", "#9db4d3" if has_sel else "#4c5f7a", 15), "Kopiuj", self.copy_selection)
        act_copy.setShortcut("Ctrl+Shift+C")
        act_copy.setEnabled(has_sel)
        act_paste = menu.addAction(pixmap("file-text", "#9db4d3", 15), "Wklej", self.paste)
        act_paste.setShortcut("Ctrl+Shift+V")
        menu.addSeparator()
        menu.addAction("Zaznacz wszystko", self.select_all)
        act_clear = menu.addAction("Wyczyść zaznaczenie", self._clear_selection)
        act_clear.setEnabled(has_sel)
        menu.addSeparator()
        act_bottom = menu.addAction("Przewiń do dołu", self._scroll_to_bottom)
        act_bottom.setEnabled(self._scroll_offset > 0)
        menu.exec(event.globalPos())

    # -- schowek / zaznaczanie ----------------------------------------------
    def selected_text(self) -> str:
        bounds = self._bounds()
        if bounds is None:
            return ""
        (l1, c1), (l2, c2) = bounds
        hist_list = list(self.screen.history.top) if l1 < len(self.screen.history.top) else None
        lines: list[str] = []
        for line_no in range(l1, l2 + 1):
            line = self._line_at(line_no, hist_list)
            first = c1 if line_no == l1 else 0
            last = c2 if line_no == l2 else self._cols - 1
            chars = []
            for x in range(first, last + 1):
                ch = _cell(line, x)
                data = ch.data or " "
                chars.append(data if data else " ")
            lines.append("".join(chars).rstrip())
        return "\n".join(lines).rstrip("\n")

    def copy_selection(self) -> bool:
        text = self.selected_text()
        if not text:
            return False
        QApplication.clipboard().setText(text)
        return True

    def _clear_selection(self) -> None:
        self._sel_start = None
        self._sel_end = None
        self.update()

    def select_all(self) -> None:
        hist_len = len(self.screen.history.top)
        self._sel_start = (0, 0)
        self._sel_end = (hist_len + self._rows - 1, self._cols - 1)
        self.update()

    def _scroll_to_bottom(self) -> None:
        self._scroll_offset = 0
        self.update()

    def paste(self) -> None:
        text = QApplication.clipboard().text()
        if not text:
            return
        normalized = text.replace("\r\n", "\r").replace("\n", "\r")
        self._sel_start = None
        self._sel_end = None
        self._scroll_offset = 0
        self.update()
        self.inputBytes.emit(normalized.encode("utf-8"))

    # -- klawiatura ----------------------------------------------------------
    def focusNextPrevChild(self, next_widget: bool) -> bool:  # type: ignore[override]
        return False

    def focusInEvent(self, event) -> None:  # type: ignore[override]
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:  # type: ignore[override]
        super().focusOutEvent(event)
        self.update()

    def inputMethodEvent(self, event) -> None:  # type: ignore[override]
        text = event.commitString()
        if text:
            self._send_text(text)
        event.accept()

    def _send_text(self, text: str) -> None:
        if not text:
            return
        self._sel_start = None
        self._sel_end = None
        self._scroll_offset = 0
        self.update()
        self.inputBytes.emit(text.encode("utf-8"))

    def _key_sequence(self, event) -> str | None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        alt = bool(mods & Qt.AltModifier)
        shift = bool(mods & Qt.ShiftModifier)
        meta = bool(mods & Qt.MetaModifier)
        app_cursor = 32 in self.screen.mode  # DECCKM
        mod_code = 1 + (1 if shift else 0) + (2 if alt else 0) + (4 if ctrl else 0)

        if key in (Qt.Key_Return, Qt.Key_Enter):
            return "\r"
        if key == Qt.Key_Backspace:
            if ctrl:
                return "\x08"
            return ("\x1b" if alt else "") + "\x7f"
        if key == Qt.Key_Tab:
            return "\x1b[Z" if (shift and not ctrl and not alt) else "\t"
        if key == Qt.Key_Backtab:
            return "\x1b[Z"
        if key == Qt.Key_Escape:
            return "\x1b"
        if key == Qt.Key_Insert:
            return f"\x1b[2;{mod_code}~" if mod_code > 1 else "\x1b[2~"
        if key == Qt.Key_Delete:
            return f"\x1b[3;{mod_code}~" if mod_code > 1 else "\x1b[3~"
        if key == Qt.Key_PageUp:
            return f"\x1b[5;{mod_code}~" if mod_code > 1 else "\x1b[5~"
        if key == Qt.Key_PageDown:
            return f"\x1b[6;{mod_code}~" if mod_code > 1 else "\x1b[6~"

        arrows = {Qt.Key_Up: "A", Qt.Key_Down: "B", Qt.Key_Right: "C", Qt.Key_Left: "D"}
        if key in arrows:
            final = arrows[key]
            if mod_code > 1:
                return f"\x1b[1;{mod_code}{final}"
            return ("\x1bO" if app_cursor else "\x1b[") + final
        if key in (Qt.Key_Home, Qt.Key_End):
            final = "H" if key == Qt.Key_Home else "F"
            if mod_code > 1:
                return f"\x1b[1;{mod_code}{final}"
            return ("\x1bO" if app_cursor else "\x1b[") + final

        fn_ss3 = {Qt.Key_F1: "P", Qt.Key_F2: "Q", Qt.Key_F3: "R", Qt.Key_F4: "S"}
        fn_csi = {Qt.Key_F5: 15, Qt.Key_F6: 17, Qt.Key_F7: 18, Qt.Key_F8: 19, Qt.Key_F9: 20, Qt.Key_F10: 21, Qt.Key_F11: 23, Qt.Key_F12: 24}
        if key in fn_ss3:
            if mod_code > 1:
                return f"\x1b[1;{mod_code}{fn_ss3[key]}"
            return "\x1bO" + fn_ss3[key]
        if key in fn_csi:
            code = fn_csi[key]
            return f"\x1b[{code};{mod_code}~" if mod_code > 1 else f"\x1b[{code}~"

        # Ctrl+litera / znaki kontrolne (bez Alt, bo AltGr = Ctrl+Alt)
        if ctrl and not alt and not meta:
            if Qt.Key_A <= key <= Qt.Key_Z:
                return chr(key - Qt.Key_A + 1)
            ctrl_map = {
                Qt.Key_Space: "\x00", Qt.Key_At: "\x00", Qt.Key_2: "\x00",
                Qt.Key_BracketLeft: "\x1b", Qt.Key_3: "\x1b",
                Qt.Key_Backslash: "\x1c", Qt.Key_4: "\x1c",
                Qt.Key_BracketRight: "\x1d", Qt.Key_5: "\x1d",
                Qt.Key_AsciiCircum: "\x1e", Qt.Key_6: "\x1e",
                Qt.Key_Underscore: "\x1f", Qt.Key_Slash: "\x1f", Qt.Key_7: "\x1f", Qt.Key_Minus: "\x1f",
                Qt.Key_Question: "\x7f",
            }
            if key in ctrl_map:
                return ctrl_map[key]
            return None

        text = event.text()
        # AltGr (Ctrl+Alt) na polskiej klawiaturze - traktuj jak zwykły znak
        if alt and not ctrl and not meta:
            if text and text.isprintable():
                return "\x1b" + text
            return None
        if text and text.isprintable():
            return text
        return None

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        alt = bool(mods & Qt.AltModifier)

        if ctrl and shift and key == Qt.Key_C:
            self.copy_selection()
            event.accept()
            return
        if ctrl and shift and key == Qt.Key_V:
            self.paste()
            event.accept()
            return
        if ctrl and not shift and not alt and key == Qt.Key_Insert:
            self.copy_selection()
            event.accept()
            return
        if shift and not ctrl and not alt and key == Qt.Key_Insert:
            self.paste()
            event.accept()
            return

        sequence = self._key_sequence(event)
        if sequence is not None:
            self._send_text(sequence)
            event.accept()
            return
        event.ignore()


# ---------------------------------------------------------------------------
# Kanał powłoki SSH
# ---------------------------------------------------------------------------

class SshTerminal(QObject):
    dataReceived = Signal(bytes)
    closed = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._cols = 80
        self._rows = 24
        self._stop = threading.Event()
        self._closed_emitted = False
        self._send_lock = threading.Lock()
        self._channel: paramiko.Channel | None = None
        self._thread: threading.Thread | None = None

    def open(self, transport: paramiko.Transport, cols: int, rows: int) -> None:
        """Blokująco otwiera kanał powłoki. Wywoływać z wątku tła (nie z UI)."""
        self._cols = int(cols)
        self._rows = int(rows)
        chan: paramiko.Channel | None = None
        try:
            if transport is None or not transport.is_active():
                raise IOError("Połączenie z serwerem zostało utracone.")
            chan = transport.open_session(timeout=4)
            chan.get_pty(term="xterm-256color", width=self._cols, height=self._rows, width_pixels=0, height_pixels=0)
            if self._stop.is_set():
                raise IOError("przerwano otwieranie terminala")
            chan.invoke_shell()
            if self._stop.is_set():
                raise IOError("przerwano otwieranie terminala")
            try:
                chan.settimeout(0.3)
            except Exception:
                pass
            self._channel = chan
        except VpsError:
            if chan is not None:
                try:
                    chan.close()
                except Exception:
                    pass
            raise
        except Exception as exc:
            if chan is not None:
                try:
                    chan.close()
                except Exception:
                    pass
            raise VpsError(f"Nie udało się otworzyć powłoki: {exc}") from exc

    def start(self) -> None:
        """Uruchamia wątek czytający (po podłączeniu sygnałów przez odbiorcę)."""
        if self._channel is None:
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._reader, name="vpspilot-terminal", daemon=True)
        if not self._thread.is_alive():
            self._thread.start()

    def _reader(self) -> None:
        chan = self._channel
        reason = ""
        try:
            while chan is not None and not self._stop.is_set():
                try:
                    data = chan.recv(65536)
                except socket.timeout:
                    continue
                except Exception as exc:
                    if not self._stop.is_set():
                        reason = str(exc) or "błąd odczytu"
                    break
                if not data:
                    reason = "połączenie zamknięte przez serwer"
                    break
                self.dataReceived.emit(data)
        finally:
            if not self._stop.is_set() and not self._closed_emitted:
                self._closed_emitted = True
                self.closed.emit(reason or "połączenie zamknięte")

    def send(self, data: bytes) -> None:
        chan = self._channel
        if chan is None or self._stop.is_set():
            return
        try:
            with self._send_lock:
                chan.sendall(data)
        except Exception:
            pass

    def resize(self, cols: int, rows: int) -> None:
        cols, rows = int(cols), int(rows)
        self._cols, self._rows = cols, rows
        chan = self._channel
        if chan is not None and not self._stop.is_set():
            try:
                # zawsze wyślij: wymiary mogły się zmienić, zanim kanał zdążył się otworzyć
                chan.resize_pty(width=cols, height=rows)
            except Exception:
                pass

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        chan = self._channel
        if chan is not None:
            try:
                chan.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=0.5)


# ---------------------------------------------------------------------------
# Strona terminala w sesji
# ---------------------------------------------------------------------------

class TerminalPage(QFrame):
    openFinished = Signal(int, object, str)

    def __init__(
        self,
        transport_provider: Callable[[], paramiko.Transport | None],
        title: str,
        address: str,
        parent: QWidget | None = None,
        unavailable_provider: Callable[[], str | None] | None = None,
        report_blocked: Callable[[], None] | None = None,
    ):
        super().__init__(parent)
        self._transport_provider = transport_provider
        self._unavailable_provider = unavailable_provider
        self._report_blocked = report_blocked
        self._engine: SshTerminal | None = None
        self._started_once = False
        self._closing = False
        self._opening = False
        self._open_token = 0
        self.setObjectName("terminalCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("terminalTopBar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 12, 10)
        tl.setSpacing(9)
        badge = make_badge("terminal", ACCENT, box=30, icon_size=16, object_name="terminalIcon")
        tl.addWidget(badge)
        title_label = QLabel("Terminal SSH")
        title_label.setObjectName("terminalTitle")
        tl.addWidget(title_label)
        addr_label = QLabel(address)
        addr_label.setObjectName("terminalAddr")
        tl.addWidget(addr_label)
        tl.addStretch(1)
        hint = QLabel("Ctrl+Shift+C kopiuj  •  Ctrl+Shift+V wklej")
        hint.setObjectName("terminalHint")
        tl.addWidget(hint)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setPixmap(dot_pixmap(MUTED, 7))
        tl.addWidget(self.status_dot, 0, Qt.AlignVCenter)
        self.status_label = QLabel("Nie uruchomiono")
        self.status_label.setObjectName("terminalStatus")
        self.status_label.setProperty("state", "disconnected")
        tl.addWidget(self.status_label)
        self.restart_btn = make_button("Uruchom ponownie", "ghost", "rotate-ccw")
        self.restart_btn.clicked.connect(self.restart)
        self.restart_btn.setVisible(False)
        tl.addWidget(self.restart_btn)
        root.addWidget(top)

        self.terminal = TerminalWidget()
        self.terminal.inputBytes.connect(self._on_input)
        self.terminal.resized.connect(self._on_resized)
        root.addWidget(self.terminal, 1)

        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.setInterval(25)
        self._start_timer.timeout.connect(self._start)
        self.openFinished.connect(self._on_open_finished)

    @property
    def engine(self) -> SshTerminal | None:
        return self._engine

    @property
    def is_ready(self) -> bool:
        return self._engine is not None and not self._opening and self._engine._channel is not None

    def ensure_started(self) -> None:
        self.terminal._recompute_grid()
        if self._started_once:
            self.terminal.setFocus()
            return
        self._started_once = True
        # poczekaj aż layout ustabilizuje wymiary terminala, żeby nie zmieniać siatki tuż po starcie
        self._start_timer.start()

    def _start(self) -> None:
        self._closing = False
        self._open_token += 1
        token = self._open_token
        self.terminal.reset_screen(self.terminal.cols, self.terminal.rows)
        unavailable = None
        if self._unavailable_provider is not None:
            try:
                unavailable = self._unavailable_provider()
            except Exception:
                unavailable = None
        if unavailable:
            self._opening = False
            self.terminal.write_text(f"\r\n\x1b[33m[Terminal: {unavailable}]\x1b[0m\r\n")
            self._set_status("disconnected", "Terminal niedostępny")
            self.restart_btn.setVisible(False)
            return
        transport = self._transport_provider()
        if transport is None or not transport.is_active():
            self._opening = False
            self.terminal.write_text("\r\n\x1b[31mBrak aktywnego połączenia SSH. Uruchom ponownie terminal po ponownym połączeniu.\x1b[0m\r\n")
            self._set_status("disconnected", "Brak połączenia")
            self.restart_btn.setVisible(False)
            return
        if self._engine is not None:
            old = self._engine
            self._engine = None
            old.close()
        engine = SshTerminal(self)
        engine.dataReceived.connect(self.terminal.feed)
        engine.closed.connect(lambda reason, e=engine: self._on_closed_for(e, reason))
        self._engine = engine
        self._opening = True
        cols, rows = self.terminal.cols, self.terminal.rows
        self.restart_btn.setVisible(False)
        self._set_status("connecting", "Łączenie…")

        def worker() -> None:
            error = ""
            try:
                engine.open(transport, cols, rows)
            except Exception as exc:  # noqa: BLE001
                error = str(exc) or exc.__class__.__name__
            try:
                self.openFinished.emit(token, engine, error)
            except RuntimeError:
                # okno zostało zamknięte w trakcie otwierania kanału
                pass

        threading.Thread(target=worker, name="vpspilot-term-open", daemon=True).start()

    def _on_open_finished(self, token: int, engine: object, error: str) -> None:
        if token != self._open_token or self._closing or engine is not self._engine:
            if not error and isinstance(engine, SshTerminal):
                try:
                    engine.close()
                except Exception:
                    pass
            return
        self._opening = False
        if error:
            self._engine = None
            try:
                engine.close()  # type: ignore[union-attr]
            except Exception:
                pass
            if "timeout opening channel" in error.lower() and self._report_blocked is not None:
                try:
                    self._report_blocked()
                except Exception:
                    pass
            self.terminal.write_text(f"\r\n\x1b[31mNie udało się uruchomić terminala: {error}\x1b[0m\r\n")
            self._set_status("disconnected", "Błąd terminala")
            self.restart_btn.setVisible(True)
            return
        assert isinstance(engine, SshTerminal)
        # dopasuj wymiary, jeśli widget zmienił rozmiar w trakcie otwierania kanału
        engine.resize(self.terminal.cols, self.terminal.rows)
        engine.start()
        self._set_status("connected", "Połączono")
        self.restart_btn.setVisible(False)
        self.terminal.setFocus()

    def _on_input(self, data: bytes) -> None:
        if self._engine is not None:
            self._engine.send(data)

    def _on_resized(self, cols: int, rows: int) -> None:
        if self._engine is not None:
            self._engine.resize(cols, rows)

    def _on_closed_for(self, engine: SshTerminal, reason: str) -> None:
        if self._closing or engine is not self._engine:
            return
        self._engine = None
        self._opening = False
        detail = reason or "połączenie zamknięte"
        self.terminal.write_text(
            f"\r\n\x1b[33m[Terminal: {detail}. Kliknij „Uruchom ponownie”, aby otworzyć nową sesję.]\x1b[0m\r\n"
        )
        self._set_status("disconnected", "Rozłączono")
        self.restart_btn.setVisible(True)

    def restart(self) -> None:
        self._open_token += 1
        self._start_timer.stop()
        if self._engine is not None:
            old = self._engine
            self._engine = None
            old.close()
        self._start()

    def connection_lost(self) -> None:
        """Wywoływane, gdy połączenie SSH sesji zostanie utracone (karta pozostaje otwarta)."""
        self._start_timer.stop()
        self._open_token += 1
        self._opening = False
        engine = self._engine
        self._engine = None
        if engine is not None:
            engine.close()
        if self._started_once:
            self.terminal.write_text(
                "\r\n\x1b[33m[Połączenie z serwerem zostało utracone. Zamknij kartę i połącz się ponownie.]\x1b[0m\r\n"
            )
            self._set_status("disconnected", "Rozłączono")
        self.restart_btn.setVisible(False)

    def shutdown(self) -> None:
        self._closing = True
        self._start_timer.stop()
        self._open_token += 1
        self._opening = False
        engine = self._engine
        self._engine = None
        if engine is not None:
            engine.close()

    def _set_status(self, state: str, text: str) -> None:
        self.status_label.setProperty("state", state)
        self.status_label.setText(text)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        color = {"connected": ACCENT_GREEN, "connecting": ACCENT_AMBER, "disconnected": ACCENT_RED}.get(state, MUTED)
        self.status_dot.setPixmap(dot_pixmap(color, 7))
