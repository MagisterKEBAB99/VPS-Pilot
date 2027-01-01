"""Sesja połączenia: dwupanelowy menedżer plików, terminal, transfery i operacje."""

from __future__ import annotations

import errno
import os
import posixpath
import socket
import stat
import uuid
from typing import Callable

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import localfs
from ..config import ConnectionProfile, ConnectionStore
from ..deletion import DeleteJob
from ..editors import EditorController, EditorSpec, editor_icon
from ..fileops import FileOperationJob
from ..ftpclient import FTPSession
from ..formatting import (
    format_size,
    format_speed,
    friendly_fs_error,
    plural_pl,
    safe_local_name,
)
from ..icons import (
    ACCENT,
    ACCENT_AMBER,
    ACCENT_GREEN,
    ACCENT_RED,
    MUTED,
    dot_pixmap,
    icon as make_icon,
    pixmap,
)
from ..models import FileEntry
from ..remotebrowser import RemoteBrowser
from ..sshcore import (
    SSHSession,
    ensure_remote_dir,
    norm_remote_abs,
    remote_exists,
    remote_existing_paths,
)
from ..transfers import TransferManager
from .common import ElidedLabel, SegmentedControl, icon_button, style_menu
from .delete_dialog import DeleteProgressDialog
from .fileop_dialog import FileOperationDialog
from .dialogs import (
    ask_conflict,
    ask_permissions,
    ask_text,
    confirm,
    show_error,
)
from .filepane import FilePane
from .terminal import TerminalPage
from .transfers_panel import TransferPanel


class SessionPage(QWidget):
    statusChanged = Signal(object)
    closeRequested = Signal(object)
    toast = Signal(str, str)

    def __init__(
        self,
        profile: ConnectionProfile,
        store: ConnectionStore,
        host_key_callback: Callable[[ConnectionProfile, str, str, str], bool] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.profile = profile.copy()
        self.store = store
        self.host_key_callback = host_key_callback
        self.session_id = uuid.uuid4().hex
        if self.profile.is_ftp:
            self.core = FTPSession(self.profile)
        else:
            self.core = SSHSession(self.profile, store.known_hosts_path, self._on_host_key)
        self.connected = False
        self.connecting = False
        self._shut_down = False
        self.local_path: str | None = None
        self.remote_path: str | None = None
        self.transfers: TransferManager | None = None
        self.transfer_panel: TransferPanel | None = None
        self.editors: EditorController | None = None
        self.browser: RemoteBrowser | None = None
        self._delete_job: DeleteJob | None = None
        self._delete_dialog: DeleteProgressDialog | None = None
        self._fileop_job: FileOperationJob | None = None
        self._fileop_dialog: FileOperationDialog | None = None
        self._clipboard: dict | None = None
        self._remote_req_seq = 0
        self._pending_remote: dict | None = None
        self.status_state = "connecting"
        self.status_message = "Łączenie…"
        self._shortcuts: list[QShortcut] = []

        self.setObjectName("sessionPage")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._build_ui()
        self._bind_signals()
        self._bind_shortcuts()
        self._set_status("connecting", "Łączenie…")

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(450)
        self._refresh_timer.timeout.connect(self._refresh_after_transfers)
        # koalescencja masowych zmian w kolejce (np. dodanie 1000 plików naraz)
        self._queue_update_timer = QTimer(self)
        self._queue_update_timer.setSingleShot(True)
        self._queue_update_timer.setInterval(40)
        self._queue_update_timer.timeout.connect(self._process_queue_change)

    # ------------------------------------------------------------------ UI --
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # -- nagłówek sesji
        header = QFrame()
        header.setObjectName("sessionHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 12, 20, 12)
        hl.setSpacing(10)
        avatar = QLabel()
        avatar.setObjectName("sessionAvatar")
        avatar.setFixedSize(40, 40)
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setPixmap(pixmap("server", ACCENT, 20))
        hl.addWidget(avatar)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(2)
        self.title_label = ElidedLabel(self.profile.display_name)
        self.title_label.setObjectName("sessionTitle")
        self.title_label.setMinimumWidth(120)
        titles.addWidget(self.title_label)
        protocol_label = "FTP" if self.profile.is_ftp else "SFTP + SSH"
        addr = QLabel(f"{self.profile.endpoint}  •  {protocol_label}")
        addr.setObjectName("sessionAddr")
        titles.addWidget(addr)
        hl.addLayout(titles, 1)

        self.status_pill = QFrame()
        self.status_pill.setObjectName("statusPill")
        pl = QHBoxLayout(self.status_pill)
        pl.setContentsMargins(10, 5, 11, 5)
        pl.setSpacing(6)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setPixmap(dot_pixmap(ACCENT_AMBER, 7))
        pl.addWidget(self.status_dot, 0, Qt.AlignVCenter)
        self.status_label = QLabel("Łączenie…")
        self.status_label.setObjectName("statusPillText")
        self.status_label.setProperty("state", "connecting")
        pl.addWidget(self.status_label)
        hl.addWidget(self.status_pill, 0, Qt.AlignVCenter)

        self.view_seg = SegmentedControl([("files", "Pliki", "folder"), ("terminal", "Terminal", "terminal")], "files")
        self.view_seg.changed.connect(self._switch_view)
        if self.profile.is_ftp:
            # FTP nie ma kanału powłoki — terminal SSH jest niedostępny.
            self.view_seg.hide()
        hl.addWidget(self.view_seg, 0, Qt.AlignVCenter)

        self.disconnect_btn = icon_button("power", "Zamknij połączenie (Ctrl+Shift+W)", "#f0a9b3", 16, 32)
        self.disconnect_btn.clicked.connect(lambda: self.closeRequested.emit(self))
        hl.addWidget(self.disconnect_btn, 0, Qt.AlignVCenter)
        root.addWidget(header)

        # -- stos widoków
        self.stack = QStackedWidget()
        self.stack.setObjectName("sessionStack")
        root.addWidget(self.stack, 1)

        # ---- strona plików
        self.files_page = QWidget()
        self.files_layout = QVBoxLayout(self.files_page)
        self.files_layout.setContentsMargins(18, 14, 18, 12)
        self.files_layout.setSpacing(12)

        split = QHBoxLayout()
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(0)

        self.local_pane = FilePane("local", self.session_id)
        self.local_pane.set_subtitle(_local_endpoint())
        self.remote_pane = FilePane("remote", self.session_id)
        self.remote_pane.set_subtitle(self.profile.endpoint)

        rail = QWidget()
        rail.setFixedWidth(76)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addStretch(1)

        self.upload_btn = QPushButton()
        self.upload_btn.setObjectName("railPrimary")
        self.upload_btn.setIcon(make_icon("arrow-right", "#051622", 21))
        self.upload_btn.setIconSize(_sz(21))
        self.upload_btn.setFixedSize(48, 48)
        self.upload_btn.setCursor(Qt.PointingHandCursor)
        self.upload_btn.setToolTip("Wyślij zaznaczone na serwer (F5)")
        self.upload_btn.clicked.connect(lambda: self.upload_selected())
        rl.addWidget(self.upload_btn, 0, Qt.AlignHCenter)
        rl.addSpacing(5)
        self.upload_caption = QLabel("Wyślij")
        self.upload_caption.setObjectName("railCaption")
        self.upload_caption.setAlignment(Qt.AlignCenter)
        rl.addWidget(self.upload_caption)
        rl.addSpacing(16)

        self.download_btn = QPushButton()
        self.download_btn.setObjectName("railSecondary")
        self.download_btn.setIcon(make_icon("arrow-left", ACCENT, 21))
        self.download_btn.setIconSize(_sz(21))
        self.download_btn.setFixedSize(48, 48)
        self.download_btn.setCursor(Qt.PointingHandCursor)
        self.download_btn.setToolTip("Pobierz zaznaczone na komputer (F6)")
        self.download_btn.clicked.connect(lambda: self.download_selected())
        rl.addWidget(self.download_btn, 0, Qt.AlignHCenter)
        rl.addSpacing(5)
        self.download_caption = QLabel("Pobierz")
        self.download_caption.setObjectName("railCaption")
        self.download_caption.setAlignment(Qt.AlignCenter)
        rl.addWidget(self.download_caption)
        rl.addSpacing(18)

        sep = QFrame()
        sep.setObjectName("railSep")
        sep.setFixedSize(26, 1)
        rl.addWidget(sep, 0, Qt.AlignHCenter)
        rl.addSpacing(12)
        self.refresh_all_btn = icon_button("refresh", "Odśwież oba panele (Ctrl+R)", MUTED, 16, 34)
        self.refresh_all_btn.clicked.connect(self.refresh_all)
        rl.addWidget(self.refresh_all_btn, 0, Qt.AlignHCenter)
        rl.addStretch(1)

        split.addWidget(self.local_pane, 1)
        split.addWidget(rail, 0)
        split.addWidget(self.remote_pane, 1)
        self.files_layout.addLayout(split, 1)

        self.stack.addWidget(self.files_page)

        # ---- strona terminala
        self.terminal_wrapper = QWidget()
        tl = QVBoxLayout(self.terminal_wrapper)
        tl.setContentsMargins(18, 14, 18, 16)
        tl.setSpacing(0)
        self.terminal_page = TerminalPage(
            lambda: self.core.transport,
            self.profile.display_name,
            self.profile.endpoint,
            unavailable_provider=lambda: (
                "Terminal SSH jest niedostępny dla połączeń FTP."
                if self.profile.is_ftp
                else (
                    "Serwer nie obsługuje dodatkowych kanałów SSH — terminal jest niedostępny."
                    if self.core.extra_channels_blocked
                    else None
                )
            ),
            report_blocked=lambda: setattr(self.core, "extra_channels_blocked", True),
        )
        tl.addWidget(self.terminal_page)
        self.stack.addWidget(self.terminal_wrapper)

        self.local_pane.set_connected(False)
        self.remote_pane.set_connected(False)
        self._update_action_buttons()

    def _bind_signals(self) -> None:
        lp, rp = self.local_pane, self.remote_pane
        lp.pathSubmitted.connect(self._on_local_path_submitted)
        rp.pathSubmitted.connect(self._on_remote_path_submitted)
        lp.upRequested.connect(lambda: self.go_up("local"))
        rp.upRequested.connect(lambda: self.go_up("remote"))
        lp.refreshRequested.connect(lambda: self.refresh_local())
        rp.refreshRequested.connect(lambda: self.refresh_remote())
        lp.newFileRequested.connect(lambda: self.new_file("local"))
        rp.newFileRequested.connect(lambda: self.new_file("remote"))
        lp.newFolderRequested.connect(lambda: self.new_folder("local"))
        rp.newFolderRequested.connect(lambda: self.new_folder("remote"))
        lp.rootRequested.connect(self._on_local_root_requested)
        rp.homeRequested.connect(lambda: self.navigate_remote("~"))
        lp.activateRequested.connect(lambda e: self.activate("local", e))
        rp.activateRequested.connect(lambda e: self.activate("remote", e))
        lp.contextMenuRequested.connect(lambda pos: self.show_context_menu("local", pos))
        rp.contextMenuRequested.connect(lambda pos: self.show_context_menu("remote", pos))
        lp.selectionChanged.connect(self._update_action_buttons)
        rp.selectionChanged.connect(self._update_action_buttons)
        lp.dropReceived.connect(lambda p: self.handle_drop("local", p))
        rp.dropReceived.connect(lambda p: self.handle_drop("remote", p))

    def _bind_shortcuts(self) -> None:
        for pane, side in ((self.local_pane, "local"), (self.remote_pane, "remote")):
            bindings = (
                ("F5", self.upload_selected),
                ("F6", self.download_selected),
                ("F7", lambda s=side: self.new_folder(s)),
                ("Shift+F7", lambda s=side: self.new_file(s)),
                ("F2", lambda s=side: self.rename_selected(s)),
                ("Delete", lambda s=side: self.delete_selected(s)),
                ("Backspace", lambda s=side: self.go_up(s)),
                ("Ctrl+L", pane.focus_path),
                ("Ctrl+C", lambda s=side: self.copy_selection(s)),
                ("Ctrl+X", lambda s=side: self.cut_selection(s)),
                ("Ctrl+V", lambda s=side: self.paste_clipboard(s)),
            )
            for key, callback in bindings:
                sc = QShortcut(QKeySequence(key), pane.table)
                sc.setContext(Qt.WidgetShortcut)
                sc.activated.connect(callback)
                self._shortcuts.append(sc)
        sc = QShortcut(QKeySequence("Ctrl+R"), self.files_page)
        sc.setContext(Qt.WidgetWithChildrenShortcut)
        sc.activated.connect(self.refresh_all)
        self._shortcuts.append(sc)
        sc_close = QShortcut(QKeySequence("Ctrl+Shift+W"), self)
        sc_close.setContext(Qt.WidgetWithChildrenShortcut)
        sc_close.activated.connect(lambda: self.closeRequested.emit(self))
        self._shortcuts.append(sc_close)

    # ------------------------------------------------------------- połączenie --
    def _on_host_key(self, hostname: str, key_type: str, fingerprint: str) -> bool:
        if self.host_key_callback is None:
            return False
        return bool(self.host_key_callback(self.profile, hostname, key_type, fingerprint))

    def connect_session(self) -> None:
        """Łączy się z serwerem. Rzuca VpsError / PassphraseRequired."""
        if self.connected:
            return
        self.connecting = True
        self._set_status("connecting", "Łączenie…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.core.connect()
        except Exception:
            self.connecting = False
            self._set_status("disconnected", "Nie połączono")
            raise
        finally:
            QApplication.restoreOverrideCursor()
        self.connecting = False
        self.connected = True

        self.browser = RemoteBrowser(self.core)
        self.browser.listed.connect(self._on_remote_listed)
        self.browser.listFailed.connect(self._on_remote_failed)
        self.browser.freeSpace.connect(self._on_remote_free_space)

        self.transfers = TransferManager(self.core)
        self.transfer_panel = TransferPanel(self.transfers)
        self.transfer_panel.hide()
        self.files_layout.addWidget(self.transfer_panel)
        self.transfers.queueChanged.connect(self._on_queue_changed)
        self.transfers.taskUpdated.connect(self._on_task_updated)
        self.editors = EditorController(self.core, self.transfers, self.store, self.session_id, parent=self)
        self.editors.toast.connect(self.toast.emit)
        self.editors.error.connect(lambda title, message, detail="": show_error(self, title, message, detail))

        self.local_pane.set_connected(True)
        self.remote_pane.set_connected(True)
        self.remote_pane.set_subtitle(self.profile.endpoint)

        # katalog startowy lokalny
        local_target = self.profile.local_dir or self.store.get_setting("last_local_dir") or "~"
        if not self.navigate_local(local_target, silent=True):
            self.navigate_local("~", silent=True)

        # katalog startowy zdalny — listowanie w tle, żeby nie blokować UI
        remote_target = self.profile.remote_dir or "~"
        self._start_initial_remote(remote_target)

        self._set_status("connected", "Połączono")
        self._update_action_buttons()

    def _start_initial_remote(self, target: str) -> None:
        target_res = self._resolve_remote_input(target)
        home = posixpath.normpath(self.core.home or "/")
        fallbacks: list[str] = []
        if target_res != home:
            fallbacks.append("~")
        if target_res != "/":
            fallbacks.append("/")
        self.navigate_remote(
            target,
            silent=True,
            fallback_paths=fallbacks,
            fallback_warning=(target_res not in (home, "/")),
        )

    def _set_status(self, state: str, message: str) -> None:
        self.status_state = state
        self.status_message = message
        self.status_label.setText(message)
        self.status_label.setProperty("state", state)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.status_pill.setProperty("state", state)
        self.status_pill.style().unpolish(self.status_pill)
        self.status_pill.style().polish(self.status_pill)
        color = {"connected": ACCENT_GREEN, "connecting": ACCENT_AMBER, "disconnected": ACCENT_RED}.get(state, MUTED)
        self.status_dot.setPixmap(dot_pixmap(color, 7))
        self.statusChanged.emit(self)

    def _mark_disconnected(self) -> None:
        if not self.connected:
            return
        self.connected = False
        self._cancel_remote_request()
        self._shutdown_editors()
        self._cancel_delete_job()
        self._cancel_fileop_job()
        # panel lokalny pozostaje użyteczny; panel zdalny i operacje SSH są niedostępne
        self.remote_pane.set_connected(False)
        try:
            self.terminal_page.connection_lost()
        except Exception:
            pass
        self._set_status("disconnected", "Połączenie utracone")
        self._update_action_buttons()
        self.toast.emit("Połączenie z serwerem zostało utracone.", "error")

    def _ensure_connected(self, silent: bool = False) -> bool:
        if not self.connected:
            return False
        try:
            alive = self.core.is_alive()
        except Exception:
            alive = False
        if not alive:
            self._mark_disconnected()
            if not silent:
                show_error(
                    self,
                    "Połączenie utracone",
                    "Połączenie z serwerem zostało przerwane.",
                    "Zamknij tę kartę i połącz się ponownie.",
                )
            return False
        return True

    def _check_io_error(self, exc: BaseException) -> None:
        if not self.connected:
            return
        try:
            alive = self.core.is_alive()
        except Exception:
            alive = False
        if not alive or isinstance(exc, (EOFError, ConnectionError, BrokenPipeError)):
            self._mark_disconnected()

    def has_active_transfers(self) -> bool:
        return bool(self.transfers is not None and self.transfers.has_active())

    def active_transfer_count(self) -> int:
        if self.transfers is None:
            return 0
        return int(self.transfers.summary()["active"])

    def transfer_summary(self) -> str:
        if self.transfers is None:
            return ""
        s = self.transfers.summary()
        if s["active"] == 0:
            return ""
        parts = []
        if s["running"]:
            parts.append(f"{s['running']} {plural_pl(s['running'], 'w toku', 'w toku', 'w toku')}")
        if s["pending"]:
            parts.append(f"{s['pending']} w kolejce")
        if s["speed"] > 0:
            parts.append(format_speed(s["speed"]))
        return "  •  ".join(parts)

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._refresh_timer.stop()
        self._queue_update_timer.stop()
        self.connected = False
        self._cancel_remote_request()
        self._shutdown_editors()
        self._cancel_delete_job()
        self._cancel_fileop_job()
        if self.browser is not None:
            try:
                self.browser.stop()
            except Exception:
                pass
            self.browser = None
        if self.transfers is not None:
            try:
                self.transfers.shutdown()
            except Exception:
                pass
        try:
            self.terminal_page.shutdown()
        except Exception:
            pass
        try:
            self.core.close()
        except Exception:
            pass
        self.local_pane.set_connected(False)
        self.remote_pane.set_connected(False)
        self._update_action_buttons()

    def _shutdown_editors(self) -> None:
        if self.editors is not None:
            try:
                self.editors.shutdown()
            except Exception:
                pass
            self.editors = None

    # ------------------------------------------------------------ widok / UI --
    def _switch_view(self, key: str) -> None:
        if key == "terminal":
            self.stack.setCurrentIndex(1)
            QTimer.singleShot(0, self.terminal_page.ensure_started)
        else:
            self.stack.setCurrentIndex(0)
            self._update_action_buttons()
            if self.local_pane.isVisible():
                self.local_pane.focus_table()

    def show_files_view(self) -> None:
        self.view_seg.set_value("files")
        self._switch_view("files")

    def _update_action_buttons(self) -> None:
        can_upload = bool(self.connected and self.local_pane.selected_entries())
        can_download = bool(
            self.connected
            and not self.remote_pane.is_loading()
            and self.remote_pane.selected_entries()
        )
        self.upload_btn.setEnabled(can_upload)
        self.download_btn.setEnabled(can_download)

    def _on_queue_changed(self) -> None:
        if self.transfers is None:
            return
        if not self._queue_update_timer.isActive():
            self._queue_update_timer.start()

    def _process_queue_change(self) -> None:
        if self.transfers is None or self._shut_down:
            return
        s = self.transfers.summary()
        self.statusChanged.emit(self)
        if s["total"] > 0 and s["active"] == 0:
            self._refresh_timer.start()

    def _on_task_updated(self, _task_id: str) -> None:
        self.statusChanged.emit(self)

    def _refresh_after_transfers(self) -> None:
        if not self.connected:
            return
        if self.local_path and not self.local_pane.path_edit.hasFocus():
            self.navigate_local(self.local_path, silent=True, keep_selection=True)
        if self.remote_path and not self.remote_pane.path_edit.hasFocus() and not self.remote_pane.is_loading():
            self.refresh_remote(fallback=True, quiet=True)

    # ------------------------------------------------------------- nawigacja --
    def _on_local_path_submitted(self, text: str) -> None:
        if self.navigate_local(text):
            self.local_pane.focus_table()

    def _on_remote_path_submitted(self, text: str) -> None:
        self.navigate_remote(text, focus_table=True)

    def _on_local_root_requested(self, path: str) -> None:
        if self.navigate_local(path):
            self.local_pane.focus_table()

    def navigate_local(self, path: str, silent: bool = False, select_paths: list[str] | None = None, keep_selection: bool = False) -> bool:
        text = (path or "").strip() if isinstance(path, str) else ""
        if not text:
            text = self.local_path or "~"
        target = localfs.normalize_local_path(text, base=self.local_path)
        try:
            if not os.path.exists(target):
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), target)
            if not os.path.isdir(target):
                raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), target)
            entries = localfs.list_local(target)
            free = localfs.local_free_space(target)
        except Exception as exc:  # noqa: BLE001
            if not silent:
                show_error(self, "Nie można otworzyć katalogu", friendly_fs_error(exc, target))
            return False
        if keep_selection and select_paths is None:
            select_paths = self.local_pane.selected_paths()
        self.local_path = target
        self.local_pane.set_listing(target, entries, free, select_paths=select_paths)
        self.store.set_setting("last_local_dir", target)
        self._update_action_buttons()
        return True

    def _resolve_remote_input(self, text: str) -> str:
        t = (text or "").strip() if isinstance(text, str) else ""
        if not t:
            return self.remote_path or self.core.home or "/"
        if t == "~":
            return posixpath.normpath(self.core.home or "/")
        if t.startswith("~/"):
            return posixpath.normpath(posixpath.join(self.core.home or "/", t[2:]))
        if t.startswith("/"):
            return posixpath.normpath("/" + t.lstrip("/"))
        return posixpath.normpath(posixpath.join(self.remote_path or self.core.home or "/", t))

    def navigate_remote(
        self,
        path: str,
        silent: bool = False,
        select_paths: list[str] | None = None,
        keep_selection: bool = False,
        focus_table: bool = False,
        fallback_paths: list[str] | None = None,
        fallback_warning: bool = False,
    ) -> bool:
        """Zleca asynchroniczne wczytanie katalogu zdalnego (nie blokuje interfejsu).

        Zwraca True, jeśli żądanie zostało przyjęte; wynik trafia do
        ``_on_remote_listed`` albo ``_on_remote_failed``.
        """
        if not self._ensure_connected(silent=silent) or self.browser is None:
            return False
        text = (path or "").strip() if isinstance(path, str) else ""
        if not text:
            text = self.remote_path or "~"
        resolved = self._resolve_remote_input(text)
        if keep_selection and select_paths is None:
            select_paths = self.remote_pane.selected_paths()
        self._remote_req_seq += 1
        token = self._remote_req_seq
        fallbacks: list[str] = []
        for candidate in fallback_paths or []:
            resolved_fallback = self._resolve_remote_input(candidate)
            if resolved_fallback != resolved and resolved_fallback not in fallbacks:
                fallbacks.append(resolved_fallback)
        self._pending_remote = {
            "token": token,
            "label": text,
            "silent": bool(silent),
            "select_paths": list(select_paths) if select_paths else None,
            "focus_table": bool(focus_table),
            "fallbacks": fallbacks,
            "fallback_warning": bool(fallback_warning),
            "was_fallback": False,
        }
        self.remote_pane.path_edit.setText(resolved)
        self.remote_pane.set_loading(True)
        self._update_action_buttons()
        self.browser.request_listing(token, resolved)
        return True

    def _cancel_remote_request(self) -> None:
        self._remote_req_seq += 1
        self._pending_remote = None
        if self.remote_pane.is_loading():
            self.remote_pane.set_loading(False)
        self.remote_pane.set_free_space(None)

    def _on_remote_listed(self, token: int, payload: object) -> None:
        pending = self._pending_remote
        if pending is None or token != pending["token"] or token != self._remote_req_seq or not self.connected:
            return
        try:
            norm, entries = payload  # type: ignore[misc]
        except Exception:
            return
        self._pending_remote = None
        self.remote_path = norm
        self.remote_pane.set_loading(False)
        self.remote_pane.set_listing(norm, entries, free_bytes=None, select_paths=pending["select_paths"])
        self._update_action_buttons()
        if self.browser is not None:
            self.browser.request_free_space(token, norm)
        if pending["was_fallback"] and pending["fallback_warning"]:
            self.toast.emit("Poprzedni katalog był niedostępny — otwarto katalog domowy na serwerze.", "warning")
        if pending["focus_table"]:
            self.remote_pane.focus_table()

    def _on_remote_failed(self, token: int, exc: object) -> None:
        pending = self._pending_remote
        if pending is None or token != pending["token"] or token != self._remote_req_seq:
            return
        if not self.connected:
            self._pending_remote = None
            self.remote_pane.set_loading(False)
            return
        if isinstance(exc, BaseException):
            self._check_io_error(exc)
        if not self.connected:
            self._pending_remote = None
            return
        if pending["fallbacks"]:
            next_path = pending["fallbacks"].pop(0)
            pending["was_fallback"] = True
            pending["silent"] = True
            pending["select_paths"] = None
            pending["focus_table"] = False
            self.remote_pane.path_edit.setText(next_path)
            if self.browser is not None:
                self.browser.request_listing(token, next_path)
            return
        self._pending_remote = None
        self.remote_pane.set_loading(False)
        self.remote_pane.path_edit.setText(self.remote_path or "~")
        if not pending["silent"]:
            message = (
                friendly_fs_error(exc, pending["label"])
                if isinstance(exc, BaseException)
                else "Nie udało się wczytać katalogu."
            )
            show_error(
                self,
                "Nie można otworzyć katalogu zdalnego",
                message,
                "Sprawdź, czy katalog istnieje i czy masz do niego odpowiednie uprawnienia.",
            )
        elif pending["fallback_warning"]:
            self.toast.emit("Nie udało się odświeżyć katalogu zdalnego.", "warning")

    def _on_remote_free_space(self, token: int, free: object) -> None:
        if token != self._remote_req_seq or not self.connected or self._pending_remote is not None:
            return
        self.remote_pane.set_free_space(free if isinstance(free, int) else None)

    def go_up(self, side: str) -> None:
        if side == "local":
            if not self.local_path:
                return
            parent = localfs.local_parent(self.local_path)
            if parent != self.local_path:
                self.navigate_local(parent)
        else:
            if not self._ensure_connected() or not self.remote_path:
                return
            parent = posixpath.dirname(self.remote_path.rstrip("/")) or "/"
            if parent != self.remote_path:
                self.navigate_remote(parent)

    def refresh_local(self, fallback: bool = True) -> None:
        if not self.local_path:
            return
        if not self.navigate_local(self.local_path, silent=not fallback, keep_selection=True):
            if fallback:
                home = os.path.expanduser("~")
                if self.navigate_local(home, silent=True):
                    self.toast.emit("Poprzedni katalog był niedostępny — otwarto katalog domowy.", "warning")
                else:
                    show_error(self, "Nie można odświeżyć katalogu", "Bieżący katalog lokalny nie jest już dostępny.")

    def refresh_remote(self, fallback: bool = True, quiet: bool = False) -> None:
        if not self._ensure_connected():
            return
        if not self.remote_path or self.remote_pane.is_loading():
            return
        self.navigate_remote(
            self.remote_path,
            silent=True,
            keep_selection=True,
            fallback_paths=["~"] if fallback else None,
            fallback_warning=bool(fallback and not quiet),
        )

    def refresh_all(self) -> None:
        self.refresh_local()
        self.refresh_remote()

    # -------------------------------------------------------------- aktywacja --
    def activate(self, side: str, entry: FileEntry) -> None:
        if side == "local":
            if entry.is_dir:
                self.navigate_local(entry.path)
            else:
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(entry.path)):
                    self.toast.emit(f"Nie udało się otworzyć pliku „{entry.name}” w aplikacji systemowej.", "error")
        else:
            if not self._ensure_connected():
                return
            if entry.is_dir:
                self.navigate_remote(entry.path)
            else:
                # Dwuklik pliku zdalnego = pobierz do bieżącego katalogu lokalnego
                self.download_entries([entry])

    # -------------------------------------------------------- operacje lokalne --
    def _validate_local_new_name(self, name: str, directory: str, ignore_path: str | None = None) -> str | None:
        if not safe_local_name(name):
            return "Nazwa nie może zawierać znaku „/” ani być kropką."
        target = os.path.join(directory, name)
        if ignore_path is not None and os.path.abspath(target) == os.path.abspath(ignore_path):
            return "Nowa nazwa jest taka sama jak obecna."
        if os.path.lexists(target):
            return "Element o tej nazwie już istnieje."
        return None

    def _validate_remote_new_name(self, name: str, directory: str, ignore_path: str | None = None) -> str | None:
        if "/" in name or "\x00" in name or name in (".", ".."):
            return "Nazwa nie może zawierać znaku „/” ani być kropką."
        if not name.strip():
            return "Nazwa nie może być pusta."
        target = posixpath.join(directory, name)
        if ignore_path is not None and target == ignore_path:
            return "Nowa nazwa jest taka sama jak obecna."
        if self.connected and self.core.sftp is not None:
            try:
                with self.core.sftp_lock:
                    exists = remote_exists(self.core.sftp, target)
                if exists:
                    return "Element o tej nazwie już istnieje na serwerze."
            except Exception:
                pass
        return None

    # --------------------------------------------------------------- nowy plik --
    def new_file(self, side: str) -> None:
        """Tworzy pusty plik w bieżącym katalogu panelu lokalnego lub zdalnego."""
        if side == "local":
            if not self.local_path:
                return
            directory = self.local_path
            name = ask_text(
                self,
                "Nowy plik",
                directory,
                "Nazwa nowego pliku",
                text="nowy-plik.txt",
                ok_text="Utwórz",
                icon_name="file-plus",
                validator=lambda v: self._validate_local_new_name(v, directory),
            )
            if name is None:
                return
            target = os.path.join(directory, name)
            try:
                with open(target, "xb"):
                    pass
            except Exception as exc:  # noqa: BLE001
                show_error(self, "Nie udało się utworzyć pliku", friendly_fs_error(exc, target))
                return
            self.navigate_local(self.local_path, silent=True, select_paths=[target])
            self.toast.emit(f"Utworzono plik „{name}”.", "success")
            self.local_pane.focus_table()
            return

        if not self._ensure_connected() or not self.remote_path:
            return
        directory = self.remote_path
        name = ask_text(
            self,
            "Nowy plik na serwerze",
            directory,
            "Nazwa nowego pliku",
            text="nowy-plik.txt",
            ok_text="Utwórz",
            icon_name="file-plus",
            validator=lambda v: self._validate_remote_new_name(v, directory),
        )
        if name is None or not self._ensure_connected():
            return
        target = posixpath.join(directory, name)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            with self.core.sftp_lock:
                if remote_exists(self.core.sftp, target):
                    raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
                handle = self.core.sftp.open(target, "wb")
                handle.close()
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._check_io_error(exc)
            show_error(self, "Nie udało się utworzyć pliku na serwerze", friendly_fs_error(exc, target))
            return
        QApplication.restoreOverrideCursor()
        self.navigate_remote(directory, silent=True, select_paths=[target], focus_table=True)
        self.toast.emit(f"Utworzono plik „{name}” na serwerze.", "success")

    # ------------------------------------------------------------- nowy folder --
    def new_folder(self, side: str) -> None:
        if side == "local":
            if not self.local_path:
                return
            directory = self.local_path
            name = ask_text(
                self,
                "Nowy folder",
                directory,
                "Nazwa nowego folderu",
                text="Nowy folder",
                ok_text="Utwórz",
                icon_name="folder-plus",
                validator=lambda v: self._validate_local_new_name(v, directory),
            )
            if name is None:
                return
            target = os.path.join(directory, name)
            try:
                localfs.local_mkdir(target)
            except Exception as exc:  # noqa: BLE001
                show_error(self, "Nie udało się utworzyć folderu", friendly_fs_error(exc, target))
                return
            self.navigate_local(self.local_path, silent=True, select_paths=[target])
            self.toast.emit(f"Utworzono folder „{name}”.", "success")
            self.local_pane.focus_table()
            return

        if not self._ensure_connected() or not self.remote_path:
            return
        directory = self.remote_path
        name = ask_text(
            self,
            "Nowy folder na serwerze",
            directory,
            "Nazwa nowego folderu",
            text="nowy-folder",
            ok_text="Utwórz",
            icon_name="folder-plus",
            validator=lambda v: self._validate_remote_new_name(v, directory),
        )
        if name is None or not self._ensure_connected():
            return
        target = posixpath.join(directory, name)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            with self.core.sftp_lock:
                self.core.sftp.mkdir(target)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._check_io_error(exc)
            show_error(self, "Nie udało się utworzyć folderu na serwerze", friendly_fs_error(exc, target))
            return
        QApplication.restoreOverrideCursor()
        self.navigate_remote(directory, silent=True, select_paths=[target], focus_table=True)
        self.toast.emit(f"Utworzono folder „{name}” na serwerze.", "success")

    # -------------------------------------------------------------- zmiana nazwy --
    def rename_selected(self, side: str) -> None:
        pane = self.local_pane if side == "local" else self.remote_pane
        entries = pane.selected_entries()
        if len(entries) != 1:
            return
        entry = entries[0]
        directory = os.path.dirname(entry.path) if side == "local" else posixpath.dirname(entry.path)
        if side == "local":
            new_name = ask_text(
                self,
                "Zmień nazwę",
                entry.path,
                "Nowa nazwa",
                text=entry.name,
                ok_text="Zmień nazwę",
                icon_name="pencil",
                validator=lambda v: self._validate_local_new_name(v, directory, ignore_path=entry.path),
                select_stem=not entry.is_dir,
            )
            if new_name is None:
                return
            new_path = os.path.join(directory, new_name)
            try:
                localfs.local_rename(entry.path, new_path)
            except Exception as exc:  # noqa: BLE001
                show_error(self, "Nie udało się zmienić nazwy", friendly_fs_error(exc, entry.path))
                return
            if self.local_path:
                self.navigate_local(self.local_path, silent=True, select_paths=[new_path])
            self.toast.emit(f"Zmieniono nazwę na „{new_name}”.", "success")
            self.local_pane.focus_table()
            return

        if not self._ensure_connected():
            return
        new_name = ask_text(
            self,
            "Zmień nazwę na serwerze",
            entry.path,
            "Nowa nazwa",
            text=entry.name,
            ok_text="Zmień nazwę",
            icon_name="pencil",
            validator=lambda v: self._validate_remote_new_name(v, directory, ignore_path=entry.path),
            select_stem=not entry.is_dir,
        )
        if new_name is None or not self._ensure_connected():
            return
        new_path = posixpath.join(directory, new_name)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            with self.core.sftp_lock:
                self.core.sftp.rename(entry.path, new_path)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._check_io_error(exc)
            show_error(self, "Nie udało się zmienić nazwy na serwerze", friendly_fs_error(exc, entry.path))
            return
        QApplication.restoreOverrideCursor()
        if self.remote_path:
            self.navigate_remote(self.remote_path, silent=True, select_paths=[new_path], focus_table=True)
        self.toast.emit(f"Zmieniono nazwę na „{new_name}”.", "success")

    # ------------------------------------------------------------------ usuwanie --
    def delete_selected(self, side: str) -> None:
        pane = self.local_pane if side == "local" else self.remote_pane
        entries = pane.selected_entries()
        if not entries:
            return
        if side == "remote" and not self._ensure_connected():
            return
        count = len(entries)
        where = "z komputera" if side == "local" else "z serwera"
        if count == 1:
            title = "Usunąć ten element?"
            message = f"Trwale usuniesz „{entries[0].name}” {where}."
        else:
            title = "Usunąć zaznaczone elementy?"
            message = f"Trwale usuniesz {count} {plural_pl(count, 'element', 'elementy', 'elementów')} {where}."
        preview = "\n".join(f"• {e.name}{'/' if e.is_dir and not e.is_link else ''}" for e in entries[:6])
        if count > 6:
            preview += f"\n… i {count - 6} więcej"
        detail = "Tej operacji nie można cofnąć. Zawartość zaznaczonych katalogów również zostanie usunięta.\n\n" + preview
        if self._delete_job is not None:
            self.toast.emit("Trwa już usuwanie elementów — poczekaj na zakończenie lub anuluj.", "info")
            return
        if not confirm(self, title, message, detail, confirm_text="Usuń trwale", cancel_text="Anuluj", danger=True):
            return
        self._start_delete_job(side, entries)

    def _start_delete_job(self, side: str, entries: list[FileEntry]) -> None:
        job = DeleteJob(side, entries, core=self.core)
        dialog = DeleteProgressDialog(self, side, [e.name for e in entries], on_cancel=job.cancel)
        job.progress.connect(self._on_delete_progress)
        job.finished.connect(self._on_delete_finished)
        self._delete_job = job
        self._delete_dialog = dialog
        dialog.show()
        dialog.raise_()
        job.start()

    def _on_delete_progress(self, removed: int, path: str) -> None:
        if self._delete_dialog is not None:
            self._delete_dialog.set_progress(removed, path)

    def _on_delete_finished(self, result: object) -> None:
        self._delete_job = None
        dialog, self._delete_dialog = self._delete_dialog, None
        if dialog is not None:
            try:
                dialog.dismiss()
            except Exception:
                pass
        if not isinstance(result, dict):
            return
        side = str(result.get("side") or "")
        removed = int(result.get("removed") or 0)
        errors = list(result.get("errors") or [])
        cancelled = bool(result.get("cancelled"))
        word = plural_pl(removed, "element", "elementy", "elementów")

        if side == "local":
            if self.local_path:
                self.navigate_local(self.local_path, silent=True, keep_selection=True)
                self.local_pane.focus_table()
        elif self.connected and self.remote_path:
            self.navigate_remote(self.remote_path, silent=True, keep_selection=True, focus_table=True)

        if errors:
            if cancelled:
                message = f"Anulowano usuwanie. Usunięto {removed} {word}; wystąpiły błędy:"
            else:
                message = f"Usunięto {removed} {word}, ale część operacji zakończyła się błędem:"
            show_error(self, "Nie udało się usunąć wszystkich elementów", message, "\n".join(str(e) for e in errors[:10]))
        elif cancelled:
            self.toast.emit(f"Anulowano usuwanie — usunięto {removed} {word}.", "warning")
        else:
            self.toast.emit(f"Usunięto {removed} {word}.", "success")

    def _cancel_delete_job(self) -> None:
        """Zatrzymuje usuwanie w tle (przy zamykaniu sesji lub utracie połączenia)."""
        job, self._delete_job = self._delete_job, None
        dialog, self._delete_dialog = self._delete_dialog, None
        if job is not None:
            try:
                job.cancel()
            except Exception:
                pass
            for sig, slot in ((job.progress, self._on_delete_progress), (job.finished, self._on_delete_finished)):
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass
        if dialog is not None:
            try:
                dialog.dismiss()
            except Exception:
                pass

    # ---------------------------------------------------------------- uprawnienia --
    def change_permissions(self) -> None:
        entries = self.remote_pane.selected_entries()
        if not entries or not self._ensure_connected():
            return
        if not getattr(self.core, "supports_chmod", True):
            show_error(
                self,
                "Zmiana uprawnień niedostępna",
                "Serwer FTP nie obsługuje zmiany uprawnień (chmod).",
                "Uprawnienia plików możesz zmienić w panelu hostingu lub przez SFTP/SSH.",
            )
            return
        first = entries[0]
        mode = ask_permissions(self, first.name, first.mode & 0o777, first.is_dir)
        if mode is None or not self._ensure_connected():
            return
        errors: list[str] = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        for entry in entries:
            try:
                with self.core.sftp_lock:
                    self.core.sftp.chmod(entry.path, mode)
            except Exception as exc:  # noqa: BLE001
                self._check_io_error(exc)
                errors.append(f"{entry.name}: {friendly_fs_error(exc, entry.path)}")
        QApplication.restoreOverrideCursor()
        if self.connected and self.remote_path:
            self.navigate_remote(self.remote_path, silent=True, keep_selection=True, focus_table=True)
        if errors:
            show_error(self, "Nie udało się zmienić uprawnień wszystkich elementów", "Część operacji chmod zakończyła się błędem.", "\n".join(errors[:10]))
        else:
            count = len(entries)
            self.toast.emit(
                f"Ustawiono uprawnienia {mode:03o} dla {count} {plural_pl(count, 'elementu', 'elementów', 'elementów')}.",
                "success",
            )

    # ------------------------------------------------------------- schowek / menu --
    def copy_paths(self, side: str) -> None:
        pane = self.local_pane if side == "local" else self.remote_pane
        entries = pane.selected_entries()
        if entries:
            paths = [e.path for e in entries]
        else:
            current = self.local_path if side == "local" else self.remote_path
            if not current:
                return
            paths = [current]
        QApplication.clipboard().setText("\n".join(paths))
        count = len(paths)
        if count == 1:
            self.toast.emit("Skopiowano ścieżkę do schowka.", "info")
        else:
            self.toast.emit(f"Skopiowano {count} {plural_pl(count, 'ścieżkę', 'ścieżki', 'ścieżek')} do schowka.", "info")

    def _add_open_with_actions(self, menu: QMenu, side: str, entry: FileEntry | None) -> None:
        """Dodaje „Otwórz w: <domyślny>” oraz podmenu edytorów (jak w Dolphinie)."""
        if entry is None or entry.is_dir or self.editors is None:
            return
        if side == "remote" and not self.connected:
            return
        editors = self.editors.available_editors()
        default = editors[0] if editors else None
        if default is not None:
            act_default = menu.addAction(editor_icon(default), f"Otwórz w: {default.name}")
            act_default.triggered.connect(lambda _c=False, s=default: self.open_with(s, side, entry))
        submenu = style_menu(QMenu("Otwórz w", menu))
        submenu.setIcon(make_icon("pencil", MUTED, 15))
        for spec in editors:
            act = submenu.addAction(editor_icon(spec), spec.name)
            act.triggered.connect(lambda _c=False, s=spec: self.open_with(s, side, entry))
        if editors:
            submenu.addSeparator()
        act_other = submenu.addAction(make_icon("pencil", MUTED, 15), "Inny program…")
        act_other.triggered.connect(lambda _c=False: self.open_with_custom(side, entry))
        menu.addMenu(submenu)

    def open_with(self, spec: EditorSpec, side: str, entry: FileEntry) -> None:
        if self.editors is None or entry.is_dir:
            return
        if side == "local":
            self.editors.open_local(spec, entry.path)
            return
        if not self._ensure_connected():
            return
        self.editors.open_remote(spec, entry.path, entry.size)

    def open_with_custom(self, side: str, entry: FileEntry) -> None:
        if self.editors is None:
            return
        spec = self.editors.choose_custom_editor(self)
        if spec is None:
            return
        self.open_with(spec, side, entry)

    def show_context_menu(self, side: str, global_pos) -> None:
        pane = self.local_pane if side == "local" else self.remote_pane
        entries = pane.selected_entries()
        single = entries[0] if len(entries) == 1 else None
        menu = style_menu(QMenu(self))

        if side == "local":
            if entries:
                act_send = menu.addAction(make_icon("arrow-right", ACCENT, 15), "Wyślij na serwer")
                act_send.triggered.connect(lambda _c=False: self.upload_selected())
                if single is not None:
                    act_open = menu.addAction(make_icon("external-link", MUTED, 15), "Otwórz")
                    act_open.triggered.connect(lambda _c=False: self.activate("local", single))
                    self._add_open_with_actions(menu, "local", single)
                menu.addSeparator()
                act_copy_items = menu.addAction(make_icon("copy", MUTED, 15), "Kopiuj")
                act_copy_items.setShortcut(QKeySequence("Ctrl+C"))
                act_copy_items.triggered.connect(lambda _c=False: self.copy_selection("local"))
                act_cut_items = menu.addAction(make_icon("scissors", MUTED, 15), "Wytnij")
                act_cut_items.setShortcut(QKeySequence("Ctrl+X"))
                act_cut_items.triggered.connect(lambda _c=False: self.cut_selection("local"))
            menu.addSeparator()
            act_new_file = menu.addAction(make_icon("file-plus", ACCENT, 15), "Nowy plik")
            act_new_file.triggered.connect(lambda _c=False: self.new_file("local"))
            act_new = menu.addAction(make_icon("folder-plus", ACCENT, 15), "Nowy folder")
            act_new.triggered.connect(lambda _c=False: self.new_folder("local"))
            act_paste = menu.addAction(make_icon("clipboard", MUTED, 15), "Wklej")
            act_paste.setShortcut(QKeySequence("Ctrl+V"))
            act_paste.setEnabled(bool(self._clipboard and self.local_path))
            act_paste.triggered.connect(lambda _c=False: self.paste_clipboard("local"))
            if entries:
                act_rename = menu.addAction(make_icon("pencil", MUTED, 15), "Zmień nazwę")
                act_rename.setEnabled(single is not None)
                act_rename.triggered.connect(lambda _c=False: self.rename_selected("local"))
                act_del = menu.addAction(make_icon("trash", ACCENT_RED, 15), "Usuń")
                act_del.triggered.connect(lambda _c=False: self.delete_selected("local"))
            menu.addSeparator()
            copy_label = "Kopiuj ścieżkę" if single is not None else ("Kopiuj ścieżki" if entries else "Kopiuj ścieżkę katalogu")
            act_copy = menu.addAction(make_icon("copy", MUTED, 15), copy_label)
            act_copy.triggered.connect(lambda _c=False: self.copy_paths("local"))
            act_refresh = menu.addAction(make_icon("refresh", MUTED, 15), "Odśwież")
            act_refresh.triggered.connect(lambda _c=False: self.refresh_local())
        else:
            if entries:
                act_get = menu.addAction(make_icon("arrow-left", ACCENT, 15), "Pobierz na komputer")
                act_get.triggered.connect(lambda _c=False: self.download_selected())
            if single is not None and not single.is_dir:
                self._add_open_with_actions(menu, "remote", single)
            if entries:
                menu.addSeparator()
                act_copy_items = menu.addAction(make_icon("copy", MUTED, 15), "Kopiuj")
                act_copy_items.setShortcut(QKeySequence("Ctrl+C"))
                act_copy_items.triggered.connect(lambda _c=False: self.copy_selection("remote"))
                act_cut_items = menu.addAction(make_icon("scissors", MUTED, 15), "Wytnij")
                act_cut_items.setShortcut(QKeySequence("Ctrl+X"))
                act_cut_items.triggered.connect(lambda _c=False: self.cut_selection("remote"))
            menu.addSeparator()
            act_new_file = menu.addAction(make_icon("file-plus", ACCENT, 15), "Nowy plik")
            act_new_file.triggered.connect(lambda _c=False: self.new_file("remote"))
            act_new = menu.addAction(make_icon("folder-plus", ACCENT, 15), "Nowy folder")
            act_new.triggered.connect(lambda _c=False: self.new_folder("remote"))
            act_paste = menu.addAction(make_icon("clipboard", MUTED, 15), "Wklej")
            act_paste.setShortcut(QKeySequence("Ctrl+V"))
            act_paste.setEnabled(bool(self._clipboard and self.connected and self.remote_path))
            act_paste.triggered.connect(lambda _c=False: self.paste_clipboard("remote"))
            if entries:
                act_rename = menu.addAction(make_icon("pencil", MUTED, 15), "Zmień nazwę")
                act_rename.setEnabled(single is not None)
                act_rename.triggered.connect(lambda _c=False: self.rename_selected("remote"))
                act_perm = menu.addAction(make_icon("sliders", MUTED, 15), "Uprawnienia…")
                act_perm.triggered.connect(lambda _c=False: self.change_permissions())
                if not getattr(self.core, "supports_chmod", True):
                    act_perm.setVisible(False)
                act_del = menu.addAction(make_icon("trash", ACCENT_RED, 15), "Usuń")
                act_del.triggered.connect(lambda _c=False: self.delete_selected("remote"))
            menu.addSeparator()
            copy_label = "Kopiuj ścieżkę" if single is not None else ("Kopiuj ścieżki" if entries else "Kopiuj ścieżkę katalogu")
            act_copy = menu.addAction(make_icon("copy", MUTED, 15), copy_label)
            act_copy.triggered.connect(lambda _c=False: self.copy_paths("remote"))
            act_refresh = menu.addAction(make_icon("refresh", MUTED, 15), "Odśwież")
            act_refresh.triggered.connect(lambda _c=False: self.refresh_remote())
        menu.exec(global_pos)

    # ---------------------------------------------------- schowek plików ---
    def _selected_file_items(self, side: str) -> list[dict]:
        pane = self.local_pane if side == "local" else self.remote_pane
        return [
            {
                "path": e.path,
                "name": e.name,
                "is_dir": bool(e.is_dir),
                "size": int(e.size),
            }
            for e in pane.selected_entries()
        ]

    def copy_selection(self, side: str) -> None:
        items = self._selected_file_items(side)
        if not items:
            return
        self._clipboard = {"mode": "copy", "side": side, "items": items, "session": self.session_id}
        self._update_clipboard_markers()
        count = len(items)
        word = plural_pl(count, "element", "elementy", "elementów")
        self.toast.emit(f"Skopiowano do schowka: {count} {word}. Wklej przez Ctrl+V.", "info")

    def cut_selection(self, side: str) -> None:
        items = self._selected_file_items(side)
        if not items:
            return
        self._clipboard = {"mode": "cut", "side": side, "items": items, "session": self.session_id}
        self._update_clipboard_markers()
        count = len(items)
        word = plural_pl(count, "element", "elementy", "elementów")
        self.toast.emit(f"Przygotowano do przeniesienia: {count} {word}. Wklej przez Ctrl+V.", "info")

    def _update_clipboard_markers(self) -> None:
        cut_paths: set[str] = set()
        cut_side = None
        clip = self._clipboard
        if clip and clip.get("session") == self.session_id and clip.get("mode") == "cut":
            cut_side = clip.get("side")
            cut_paths = {str(it.get("path")) for it in clip.get("items") or []}
        self.local_pane.set_clipboard_cut(cut_paths if cut_side == "local" else set())
        self.remote_pane.set_clipboard_cut(cut_paths if cut_side == "remote" else set())

    def paste_clipboard(self, side: str) -> None:
        clip = self._clipboard
        if not clip or clip.get("session") != self.session_id or not clip.get("items"):
            self.toast.emit("Schowek jest pusty — skopiuj lub wytnij elementy (Ctrl+C / Ctrl+X).", "info")
            return
        if side == "remote" and not self._ensure_connected():
            return
        dest_dir = self.remote_path if side == "remote" else self.local_path
        if not dest_dir:
            return
        src_side = str(clip.get("side") or "")
        items = [dict(it) for it in clip.get("items") or []]
        if not items:
            return
        mode = "move" if clip.get("mode") == "cut" else "copy"
        if mode == "copy" and src_side != side:
            # kopiowanie między komputerem a serwerem korzysta z kolejki transferów
            if side == "remote" and src_side == "local":
                self.upload_paths([str(it.get("path")) for it in items if it.get("path")], dest_dir=dest_dir)
                return
            if side == "local" and src_side == "remote":
                entries = [
                    FileEntry(
                        name=str(it.get("name") or ""),
                        path=str(it.get("path")),
                        is_dir=bool(it.get("is_dir")),
                        is_link=False,
                        size=int(it.get("size") or 0),
                    )
                    for it in items
                    if it.get("path")
                ]
                if entries:
                    self.download_entries(entries, dest_dir=dest_dir)
                return
        self._start_fileop(src_side, side, items, dest_dir, mode)

    # -- kopiowanie / przenoszenie w tle ------------------------------------
    @staticmethod
    def _norm_side_path(side: str, path: str) -> str:
        if side == "local":
            return os.path.normcase(os.path.abspath(os.path.expanduser(path)))
        return posixpath.normpath("/" + str(path).lstrip("/"))

    @classmethod
    def _paths_equal(cls, side: str, a: str, b: str) -> bool:
        return cls._norm_side_path(side, a) == cls._norm_side_path(side, b)

    @staticmethod
    def _join_side(side: str, directory: str, name: str) -> str:
        if side == "local":
            return os.path.join(directory, name)
        return posixpath.join(directory, name)

    @staticmethod
    def _path_is_within(side: str, child: str, parent: str) -> bool:
        if child == parent:
            return True
        sep = os.sep if side == "local" else "/"
        prefix = parent if parent.endswith(sep) else parent + sep
        return child.startswith(prefix)

    @staticmethod
    def _unique_copy_name(name: str, is_dir: bool, occupied: set[str]) -> str:
        if is_dir:
            stem, ext = name, ""
        else:
            stem, ext = os.path.splitext(name)
            if not stem:
                stem, ext = name, ""
        candidate = f"{stem} (kopia){ext}"
        if candidate.casefold() not in occupied:
            return candidate
        counter = 2
        while f"{stem} (kopia {counter}){ext}".casefold() in occupied:
            counter += 1
        return f"{stem} (kopia {counter}){ext}"

    def _start_fileop(self, src_side: str, dest_side: str, items: list[dict], dest_dir: str, mode: str) -> bool:
        if self._fileop_job is not None:
            self.toast.emit("Trwa już kopiowanie lub przenoszenie — poczekaj na zakończenie lub anuluj.", "info")
            return False
        if (src_side == "remote" or dest_side == "remote") and not self._ensure_connected():
            return False
        if src_side not in ("local", "remote") or dest_side not in ("local", "remote") or not items:
            return False
        if dest_side == "local":
            dest_dir = os.path.abspath(os.path.expanduser(dest_dir))
            if not os.path.isdir(dest_dir):
                show_error(
                    self,
                    "Katalog docelowy nie istnieje",
                    f"Nie można kopiować do „{dest_dir}”, ponieważ ten katalog nie istnieje.",
                )
                return False
        else:
            dest_dir = norm_remote_abs(dest_dir)
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            if dest_side == "local":
                occupied = {name.casefold() for name in os.listdir(dest_dir)}
            else:
                with self.core.sftp_lock:
                    occupied = {attr.filename.casefold() for attr in self.core.sftp.listdir_attr(dest_dir)}
        except Exception as exc:  # noqa: BLE001
            self._check_io_error(exc)
            show_error(self, "Nie można odczytać katalogu docelowego", friendly_fs_error(exc, dest_dir))
            return False
        finally:
            QApplication.restoreOverrideCursor()

        planned: list[dict] = []
        conflicts: list[str] = []
        skipped_inside: list[str] = []
        dest_norm = self._norm_side_path(dest_side, dest_dir)
        for item in items:
            path = str(item.get("path") or "")
            if not path:
                continue
            name = str(item.get("name") or os.path.basename(path.rstrip("/")) or path)
            is_dir = bool(item.get("is_dir"))
            size = int(item.get("size") or 0)
            src_norm = self._norm_side_path(src_side, path)
            if src_side == dest_side and is_dir and self._path_is_within(dest_side, dest_norm, src_norm):
                skipped_inside.append(name)
                continue
            dest_path = self._join_side(dest_side, dest_dir, name)
            same_path = src_side == dest_side and self._paths_equal(dest_side, path, dest_path)
            if same_path:
                if mode == "move":
                    continue
                new_name = self._unique_copy_name(name, is_dir, occupied)
                occupied.add(new_name.casefold())
                planned.append({"path": path, "name": new_name, "is_dir": is_dir, "size": size})
                continue
            if name.casefold() in occupied:
                conflicts.append(name)
            planned.append({"path": path, "name": name, "is_dir": is_dir, "size": size})

        overwrite = False
        if conflicts:
            choice = ask_conflict(self, conflicts)
            if choice is None:
                return False
            if choice == "skip":
                conflict_names = {n.casefold() for n in conflicts}
                planned = [p for p in planned if p["name"].casefold() not in conflict_names]
            else:
                overwrite = True
        if skipped_inside:
            self.toast.emit(
                "Pominięto foldery, których nie można skopiować do własnego wnętrza: "
                + ", ".join(skipped_inside[:3]) + ".",
                "warning",
            )
        if not planned:
            if not skipped_inside:
                self.toast.emit("Brak elementów do skopiowania lub przeniesienia.", "info")
            return False
        job = FileOperationJob(mode, src_side, dest_side, dest_dir, planned, core=self.core, overwrite=overwrite)
        dialog = FileOperationDialog(self, mode, src_side, dest_side, [p["name"] for p in planned], on_cancel=job.cancel)
        job.progress.connect(self._on_fileop_progress)
        job.finished.connect(self._on_fileop_finished)
        self._fileop_job = job
        self._fileop_dialog = dialog
        dialog.show()
        dialog.raise_()
        job.start()
        return True

    def _on_fileop_progress(self, files_done: int, total_bytes: int, path: str) -> None:
        if self._fileop_dialog is not None:
            self._fileop_dialog.set_progress(files_done, total_bytes, path)

    def _on_fileop_finished(self, result: object) -> None:
        self._fileop_job = None
        dialog, self._fileop_dialog = self._fileop_dialog, None
        if dialog is not None:
            try:
                dialog.dismiss()
            except Exception:
                pass
        if not isinstance(result, dict):
            return
        mode = str(result.get("mode") or "copy")
        moved = mode == "move"
        if moved:
            self._clipboard = None
            self._update_clipboard_markers()
        if self.local_path:
            self.navigate_local(self.local_path, silent=True, keep_selection=True)
        if self.connected and self.remote_path:
            self.navigate_remote(self.remote_path, silent=True, keep_selection=True, focus_table=True)
        errors = [str(e) for e in result.get("errors") or []]
        cancelled = bool(result.get("cancelled"))
        items_done = int(result.get("items_done") or 0)
        total_bytes = int(result.get("bytes") or 0)
        verb = "Przeniesiono" if moved else "Skopiowano"
        word = plural_pl(items_done, "element", "elementy", "elementów")
        if errors:
            if cancelled:
                message = f"Anulowano operację. {verb} {items_done} {word}."
            else:
                message = f"{verb} {items_done} {word}, ale część operacji zakończyła się błędem:"
            show_error(self, "Nie udało się wykonać operacji na wszystkich elementach", message, "\n".join(errors[:10]))
        elif cancelled:
            self.toast.emit(f"Anulowano — {verb.lower()} {items_done} {word}.", "warning")
        else:
            extra = f" ({format_size(total_bytes)})" if total_bytes else ""
            self.toast.emit(f"{verb} {items_done} {word}{extra}.", "success")

    def _cancel_fileop_job(self) -> None:
        job, self._fileop_job = self._fileop_job, None
        dialog, self._fileop_dialog = self._fileop_dialog, None
        if job is not None:
            try:
                job.cancel()
            except Exception:
                pass
            for sig, slot in ((job.progress, self._on_fileop_progress), (job.finished, self._on_fileop_finished)):
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass
        if dialog is not None:
            try:
                dialog.dismiss()
            except Exception:
                pass

    # ------------------------------------------------------------- upload / download --
    def upload_selected(self) -> None:
        entries = self.local_pane.selected_entries()
        if not entries:
            return
        self.upload_paths([e.path for e in entries])

    def download_selected(self) -> None:
        entries = self.remote_pane.selected_entries()
        if not entries:
            return
        self.download_entries(entries)

    def upload_paths(self, paths: list[str], dest_dir: str | None = None) -> None:
        if not paths or not self._ensure_connected() or self.remote_path is None:
            return
        dest_root = norm_remote_abs(dest_dir or self.remote_path)
        dirs_to_create: list[str] = []
        files: list[tuple[str, str, int]] = []
        skipped_links = 0
        missing: list[str] = []

        for raw in paths:
            if not raw:
                continue
            src = os.path.abspath(os.path.expanduser(raw))
            if os.path.isdir(src) and not os.path.islink(src):
                base = os.path.basename(src.rstrip(os.sep)) or "folder"
                rbase = posixpath.join(dest_root, base)
                for root, dirnames, filenames in os.walk(src, followlinks=False):
                    keep = []
                    for d in dirnames:
                        if os.path.islink(os.path.join(root, d)):
                            skipped_links += 1
                        else:
                            keep.append(d)
                    dirnames[:] = keep
                    rel = os.path.relpath(root, src)
                    rel_posix = "" if rel == "." else rel.replace(os.sep, "/")
                    rdir = rbase if not rel_posix else posixpath.join(rbase, rel_posix)
                    dirs_to_create.append(rdir)
                    for fname in filenames:
                        lp = os.path.join(root, fname)
                        rp = posixpath.join(rdir, fname)
                        try:
                            size = os.path.getsize(lp)
                        except OSError:
                            size = 0
                        files.append((lp, rp, size))
            elif os.path.isfile(src):
                rp = posixpath.join(dest_root, os.path.basename(src))
                try:
                    size = os.path.getsize(src)
                except OSError:
                    size = 0
                files.append((src, rp, size))
            else:
                missing.append(os.path.basename(src) or src)
        dirs_to_create = list(dict.fromkeys(dirs_to_create))

        existing_paths: set[str] = set()
        existing_names: list[str] = []
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            with self.core.sftp_lock:
                ensure_remote_dir(self.core.sftp, dest_root, set())
                existing_paths = remote_existing_paths(self.core.sftp, [rp for _lp, rp, _size in files])
            existing_names = [posixpath.basename(rp) for rp in existing_paths]
        except Exception as exc:  # noqa: BLE001
            self._check_io_error(exc)
            show_error(self, "Nie można przygotować wysyłki", friendly_fs_error(exc, dest_root))
            return
        finally:
            QApplication.restoreOverrideCursor()

        skipped_existing = 0
        if existing_names:
            choice = ask_conflict(self, existing_names)
            if choice is None:
                return
            if choice == "skip":
                before = len(files)
                files = [item for item in files if item[1] not in existing_paths]
                skipped_existing = before - len(files)
            if not self._ensure_connected():
                return

        if dirs_to_create:
            try:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                known: set[str] = set()
                with self.core.sftp_lock:
                    for d in dirs_to_create:
                        ensure_remote_dir(self.core.sftp, d, known)
            except Exception as exc:  # noqa: BLE001
                self._check_io_error(exc)
                show_error(self, "Nie udało się utworzyć katalogów na serwerze", friendly_fs_error(exc, dest_root))
                return
            finally:
                QApplication.restoreOverrideCursor()
            if self.connected and self.remote_path:
                self.navigate_remote(self.remote_path, silent=True, keep_selection=True)

        if not files:
            if dirs_to_create and not existing_names:
                self.toast.emit("Utworzono foldery na serwerze.", "success")
            else:
                self.toast.emit("Brak nowych plików do wysłania.", "info")
            self._report_skips(skipped_existing, skipped_links, missing)
            return

        total_bytes = sum(size for _lp, _rp, size in files)
        for lp, rp, size in files:
            self.transfers.add_upload(lp, rp, size)
        count = len(files)
        message = f"Dodano do kolejki: {count} {plural_pl(count, 'plik', 'pliki', 'plików')} ({format_size(total_bytes)})."
        if skipped_existing:
            message += f" Pominięto istniejące: {skipped_existing}."
        self.toast.emit(message, "info")
        if skipped_links or missing:
            self._report_skips(0, skipped_links, missing, quiet_zero=True)

    def _report_skips(self, skipped_existing: int, skipped_links: int, missing: list[str], quiet_zero: bool = False) -> None:
        notes: list[str] = []
        if skipped_existing:
            notes.append(f"pominięto istniejące: {skipped_existing}")
        if skipped_links:
            notes.append(f"pominięto dowiązania do katalogów: {skipped_links}")
        if missing:
            notes.append("pominięto niedostępne: " + ", ".join(missing[:3]))
        if notes and (not quiet_zero or skipped_links or missing):
            self.toast.emit("Uwaga: " + "; ".join(notes) + ".", "warning")

    def handle_drop(self, side: str, payload: dict) -> None:
        kind = payload.get("kind")
        src_side = payload.get("side")
        action = payload.get("action") or "copy"
        target_dir = payload.get("target_dir")
        if kind == "external":
            paths = [str(p) for p in payload.get("paths") or [] if p]
            if not paths:
                return
            if side == "remote":
                self.upload_paths(paths, dest_dir=target_dir)
                return
            if not self.local_path:
                return
            dest = target_dir or self.local_path
            items: list[dict] = []
            for raw_path in paths:
                path = os.path.abspath(os.path.expanduser(raw_path))
                if not os.path.exists(path):
                    continue
                is_dir = os.path.isdir(path)
                try:
                    size = 0 if is_dir else os.path.getsize(path)
                except OSError:
                    size = 0
                items.append({
                    "path": path,
                    "name": os.path.basename(path.rstrip(os.sep)) or path,
                    "is_dir": is_dir,
                    "size": size,
                })
            if items:
                self._start_fileop("local", "local", items, dest, "copy")
            return

        if kind != "internal" or src_side not in ("local", "remote"):
            return
        items = []
        for it in payload.get("items") or []:
            path = str(it.get("path") or "")
            if not path:
                continue
            if src_side == "remote":
                name = posixpath.basename(path.rstrip("/")) or path
            else:
                name = os.path.basename(path.rstrip("/\\")) or path
            provided_name = str(it.get("name") or "").strip()
            if provided_name:
                name = os.path.basename(provided_name) if src_side == "local" else posixpath.basename(provided_name)
            is_dir = bool(it.get("is_dir"))
            try:
                size = int(it.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            if not is_dir and src_side == "local":
                try:
                    size = os.path.getsize(path)
                except OSError:
                    pass
            items.append({"path": path, "name": name, "is_dir": is_dir, "size": size})
        if not items:
            return
        dest_dir = target_dir or (self.remote_path if side == "remote" else self.local_path)
        if not dest_dir:
            return
        mode = "move" if action == "move" else "copy"
        if src_side == side or mode == "move":
            self._start_fileop(src_side, side, items, dest_dir, mode)
            return
        # kopiowanie między panelami (domyślne przeciąganie): dotychczasowa kolejka transferów
        if side == "remote" and src_side == "local":
            self.upload_paths([it["path"] for it in items], dest_dir=dest_dir)
        elif side == "local" and src_side == "remote":
            entries = [
                FileEntry(
                    name=it["name"],
                    path=it["path"],
                    is_dir=it["is_dir"],
                    is_link=False,
                    size=it["size"],
                )
                for it in items
            ]
            if entries:
                self.download_entries(entries, dest_dir=dest_dir)

    def download_entries(self, entries: list[FileEntry], dest_dir: str | None = None) -> None:
        if not entries or not self._ensure_connected():
            return
        dest_root = localfs.normalize_local_path(dest_dir or self.local_path or "~")
        if not os.path.isdir(dest_root):
            show_error(self, "Katalog docelowy nie istnieje", f"Nie można pobierać plików do „{dest_root}”, ponieważ ten katalog nie istnieje.")
            return

        files: list[tuple[str, str, int]] = []  # remote, local, size
        dirs_to_create: list[str] = []
        skipped_dir_links = 0

        def collect_dir(remote_dir: str, local_dir: str) -> None:
            nonlocal skipped_dir_links
            dirs_to_create.append(local_dir)
            with self.core.sftp_lock:
                listing = self.core.sftp.listdir_attr(remote_dir)
            for attr in listing:
                name = attr.filename
                if name in (".", ".."):
                    continue
                rpath = posixpath.join(remote_dir, name)
                lpath = os.path.join(local_dir, name)
                mode = int(attr.st_mode or 0)
                if stat.S_ISLNK(mode):
                    try:
                        with self.core.sftp_lock:
                            target = self.core.sftp.stat(rpath)
                        tmode = int(target.st_mode or 0)
                    except IOError:
                        continue
                    if stat.S_ISDIR(tmode):
                        skipped_dir_links += 1
                        continue
                    files.append((rpath, lpath, int(target.st_size or 0)))
                elif stat.S_ISDIR(mode):
                    collect_dir(rpath, lpath)
                else:
                    files.append((rpath, lpath, int(attr.st_size or 0)))

        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            for entry in entries:
                local_target = os.path.join(dest_root, entry.name)
                if entry.is_dir and entry.is_link:
                    skipped_dir_links += 1
                elif entry.is_dir:
                    collect_dir(entry.path, local_target)
                else:
                    files.append((entry.path, local_target, int(entry.size)))
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._check_io_error(exc)
            show_error(self, "Nie udało się odczytać katalogu na serwerze", friendly_fs_error(exc, self.remote_path or ""))
            return
        finally:
            QApplication.restoreOverrideCursor()

        dirs_to_create = list(dict.fromkeys(dirs_to_create))
        existing_paths = {lp for _rp, lp, _size in files if os.path.lexists(lp)}
        existing_names = [os.path.basename(lp) for lp in existing_paths]
        skipped_existing = 0
        if existing_names:
            choice = ask_conflict(self, existing_names)
            if choice is None:
                return
            if choice == "skip":
                before = len(files)
                files = [item for item in files if item[1] not in existing_paths]
                skipped_existing = before - len(files)
            if not self._ensure_connected():
                return

        try:
            for d in dirs_to_create:
                os.makedirs(d, exist_ok=True)
        except OSError as exc:
            show_error(self, "Nie udało się utworzyć katalogów lokalnych", friendly_fs_error(exc, dest_root))
            return
        if dirs_to_create and self.local_path:
            self.navigate_local(self.local_path, silent=True, keep_selection=True)

        if not files:
            if dirs_to_create and not existing_names:
                self.toast.emit("Utworzono foldery na komputerze.", "success")
            else:
                self.toast.emit("Brak nowych plików do pobrania.", "info")
            if skipped_dir_links:
                self.toast.emit(f"Pominięto dowiązania do katalogów: {skipped_dir_links}.", "warning")
            return

        total_bytes = sum(size for _rp, _lp, size in files)
        for rp, lp, size in files:
            self.transfers.add_download(rp, lp, size)
        count = len(files)
        message = f"Dodano do kolejki: {count} {plural_pl(count, 'plik', 'pliki', 'plików')} ({format_size(total_bytes)})."
        if skipped_existing:
            message += f" Pominięto istniejące: {skipped_existing}."
        self.toast.emit(message, "info")
        if skipped_dir_links:
            self.toast.emit(f"Pominięto dowiązania do katalogów: {skipped_dir_links}.", "warning")


def _local_endpoint() -> str:
    try:
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        host = socket.gethostname()
        return f"{user}@{host}" if user else host
    except Exception:
        return "Ten komputer"


def _sz(value: int):
    from PySide6.QtCore import QSize
    return QSize(value, value)
