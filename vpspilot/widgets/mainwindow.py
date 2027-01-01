"""Główne okno VPS Pilot: panel boczny, zakładki sesji, ekran powitalny i pasek statusu."""

from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import ConnectionProfile, ConnectionStore
from ..formatting import plural_pl
from ..importers import collect_all_servers
from ..icons import (
    ACCENT_AMBER,
    ACCENT_GREEN,
    ACCENT_RED,
    MUTED,
    dot_icon,
    dot_pixmap,
    icon as make_icon,
    logo_icon,
)
from ..sshcore import AuthError, HostKeyRejected, PassphraseRequired, VpsError
from ..updates import UpdateCheck, is_newer
from .common import Toast, icon_button
from .connection_dialog import ConnectionDialog
from .dialogs import ask_password, confirm, confirm_host_key, show_error
from .import_dialog import ImportDialog
from .session import SessionPage
from .sidebar import Sidebar
from .terminal import TerminalWidget
from .update_dialog import UpdateDialog
from .welcome import WelcomePage


class MainWindow(QMainWindow):
    def __init__(self, store: ConnectionStore):
        super().__init__()
        self.store = store
        self._sessions: list[SessionPage] = []
        self._shortcuts: list[QShortcut] = []

        self.setWindowTitle("VPS Pilot — SFTP, FTP & SSH")
        self.setWindowIcon(logo_icon())
        self.setMinimumSize(1140, 700)
        self.resize(1440, 900)

        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar(store)
        layout.addWidget(self.sidebar)

        content = QWidget()
        content.setObjectName("contentArea")
        content.setAttribute(Qt.WA_StyledBackground, True)
        self.content = content
        layout.addWidget(content, 1)
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        # -- pasek zakładek
        self.tab_strip = QWidget()
        self.tab_strip.setObjectName("tabStrip")
        self.tab_strip.setFixedHeight(46)
        tsl = QHBoxLayout(self.tab_strip)
        tsl.setContentsMargins(10, 4, 12, 0)
        tsl.setSpacing(6)
        self.tabs = QTabBar()
        self.tabs.setObjectName("sessionTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setElideMode(Qt.ElideRight)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        tsl.addWidget(self.tabs, 0)
        tsl.addStretch(1)
        plus_btn = icon_button("plus", "Nowe połączenie (Ctrl+N)", MUTED, 15, 28)
        plus_btn.clicked.connect(self.new_connection)
        tsl.addWidget(plus_btn, 0, Qt.AlignVCenter)
        self.tab_strip.hide()
        cl.addWidget(self.tab_strip)

        # -- stos widoków
        self.stack = QStackedWidget()
        self.stack.setObjectName("mainStack")
        self.welcome = WelcomePage()
        self.stack.addWidget(self.welcome)
        cl.addWidget(self.stack, 1)

        # -- pasek statusu
        status = QFrame()
        status.setObjectName("statusStrip")
        status.setFixedHeight(32)
        stl = QHBoxLayout(status)
        stl.setContentsMargins(14, 0, 14, 0)
        stl.setSpacing(8)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setPixmap(dot_pixmap(MUTED, 7))
        stl.addWidget(self.status_dot, 0, Qt.AlignVCenter)
        self.status_left = QLabel("Gotowe")
        self.status_left.setObjectName("statusText")
        stl.addWidget(self.status_left, 1)
        self.update_btn = icon_button("download", "Sprawdź aktualizacje", MUTED, 14, 26)
        self.update_btn.clicked.connect(lambda: self.check_for_updates(manual=True))
        stl.addWidget(self.update_btn, 0, Qt.AlignVCenter)
        self.status_right = QLabel(f"VPS Pilot {__version__}")
        self.status_right.setObjectName("statusRight")
        stl.addWidget(self.status_right, 0)
        cl.addWidget(status)

        self.toast = Toast(root)
        self.update_checker = UpdateCheck(self)
        self.update_checker.finished.connect(self._on_update_checked)
        self._update_manual = False

        # -- sygnały
        self.sidebar.connectRequested.connect(self.connect_profile)
        self.sidebar.editRequested.connect(self.edit_profile)
        self.sidebar.duplicateRequested.connect(self.duplicate_profile)
        self.sidebar.deleteRequested.connect(self.delete_profile)
        self.sidebar.newRequested.connect(self.new_connection)
        self.sidebar.quickRequested.connect(self.quick_connect)
        self.sidebar.importRequested.connect(self.import_connections)
        self.welcome.newRequested.connect(self.new_connection)
        self.welcome.quickRequested.connect(self.quick_connect)
        self.welcome.importRequested.connect(self.import_connections)
        self.welcome.profileRequested.connect(self.connect_profile)

        self._bind_shortcuts()
        self._refresh_welcome_recent()
        self._restore_geometry()
        self._update_status()
        QTimer.singleShot(2500, self._auto_check_updates)

    # ------------------------------------------------------------- skróty ----
    def _bind_shortcuts(self) -> None:
        for seq, handler in (("Ctrl+N", self._shortcut_new), ("Ctrl+K", self._shortcut_quick), ("Ctrl+F", self._shortcut_search)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts.append(sc)

    def _forward_to_terminal(self, data: str) -> bool:
        focus = QApplication.focusWidget()
        if isinstance(focus, TerminalWidget):
            focus._send_text(data)
            return True
        return False

    def _shortcut_new(self) -> None:
        if not self._forward_to_terminal("\x0e"):
            self.new_connection()

    def _shortcut_quick(self) -> None:
        if not self._forward_to_terminal("\x0b"):
            self.quick_connect()

    def _shortcut_search(self) -> None:
        if not self._forward_to_terminal("\x06"):
            self.sidebar.focus_search()

    # --------------------------------------------------------- okno / stan ----
    def _restore_geometry(self) -> None:
        data = self.store.get_setting("window_geometry")
        if isinstance(data, str) and data:
            try:
                self.restoreGeometry(QByteArray.fromBase64(data.encode("ascii")))
            except Exception:
                pass

    def _refresh_welcome_recent(self) -> None:
        self.welcome.set_recent(self.store.recent_profiles(4))

    def _current_session(self) -> SessionPage | None:
        if not self._sessions or not self.tab_strip.isVisible():
            return None
        idx = self.tabs.currentIndex()
        if 0 <= idx < len(self._sessions):
            return self._sessions[idx]
        return None

    def _connected_profile_ids(self) -> set[str]:
        return {p.profile.id for p in self._sessions if p.connected or p.connecting}

    def _update_status(self) -> None:
        session = self._current_session()
        if session is None:
            self.status_dot.setPixmap(dot_pixmap(MUTED, 7))
            self.status_left.setText("Gotowe — wybierz połączenie lub utwórz nowe.")
            self.status_right.setText(f"VPS Pilot {__version__}  •  SFTP • FTP • SSH")
            return
        state = session.status_state
        color = {"connected": ACCENT_GREEN, "connecting": ACCENT_AMBER, "disconnected": ACCENT_RED}.get(state, MUTED)
        self.status_dot.setPixmap(dot_pixmap(color, 7))
        endpoint = session.profile.endpoint
        if state == "connected":
            left = f"Połączono: {endpoint}"
        elif state == "connecting":
            left = f"Łączenie z {endpoint}…"
        else:
            left = f"{session.status_message}: {endpoint}"
        self.status_left.setText(left)
        summary = session.transfer_summary()
        if summary:
            self.status_right.setText(summary)
        elif state == "connected":
            if session.profile.is_ftp:
                self.status_right.setText("FTP  •  połączenie jawne")
            else:
                self.status_right.setText("SFTP  •  SSH  •  szyfrowanie")
        else:
            self.status_right.setText(f"VPS Pilot {__version__}")

    def _on_session_status(self, session: SessionPage) -> None:
        try:
            idx = self._sessions.index(session)
        except ValueError:
            return
        color = {"connected": ACCENT_GREEN, "connecting": ACCENT_AMBER, "disconnected": ACCENT_RED}.get(session.status_state, MUTED)
        self.tabs.setTabIcon(idx, dot_icon(color, 8))
        self.tabs.setTabToolTip(idx, f"{session.profile.display_name}\n{session.profile.endpoint}\nStatus: {session.status_message}")
        self.sidebar.set_connected(self._connected_profile_ids())
        if session is self._current_session():
            self._update_status()

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self._sessions):
            self.stack.setCurrentWidget(self._sessions[index])
        elif not self._sessions:
            self.stack.setCurrentWidget(self.welcome)
        self._update_status()

    def _tab_title(self, profile: ConnectionProfile) -> str:
        name = profile.display_name
        return name if len(name) <= 26 else name[:25].rstrip() + "…"

    # ------------------------------------------------------------- sesje ------
    def _make_close_button(self, page: SessionPage) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("tabCloseBtn")
        btn.setIcon(make_icon("x", "#7f95b4", 12))
        btn.setIconSize(QSize(12, 12))
        btn.setFixedSize(18, 18)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("Zamknij sesję")
        btn.clicked.connect(lambda _c=False, p=page: self.close_session_page(p))
        return btn

    def _launch_profile(self, profile: ConnectionProfile) -> None:
        if not self._ensure_credentials(profile):
            return
        self._start_session(profile)

    def _start_session(self, profile: ConnectionProfile) -> None:
        page = SessionPage(profile, self.store, self._confirm_host_key)
        page.statusChanged.connect(self._on_session_status)
        page.closeRequested.connect(self.close_session_page)
        page.toast.connect(self.show_toast)
        self._sessions.append(page)
        self.stack.addWidget(page)
        idx = self.tabs.addTab(dot_icon(ACCENT_AMBER, 8), self._tab_title(profile))
        self.tabs.setTabToolTip(idx, profile.endpoint)
        btn = self._make_close_button(page)
        self.tabs.setTabButton(idx, QTabBar.RightSide, btn)
        self.tab_strip.show()
        self.tabs.setCurrentIndex(idx)
        self.stack.setCurrentWidget(page)
        self.sidebar.set_connected(self._connected_profile_ids())
        self._update_status()
        QTimer.singleShot(40, lambda p=page: self._connect_page(p))

    def _connect_page(self, page: SessionPage) -> None:
        if page not in self._sessions:
            return
        attempts = 0
        while True:
            try:
                page.connect_session()
                break
            except PassphraseRequired as exc:
                attempts += 1
                if attempts > 3:
                    self._fail_session(page, str(exc))
                    return
                result = ask_password(
                    self,
                    "Hasło klucza prywatnego",
                    f"Klucz prywatny dla połączenia „{page.profile.display_name}” jest zabezpieczony hasłem.",
                    label="Hasło klucza",
                    subtitle=page.profile.private_key,
                    icon_name="key",
                    remember_available=self.store.is_saved(page.profile.id),
                    remember_text="Zapamiętaj hasło klucza (szyfrowane lokalnie)",
                )
                if result is None:
                    self._fail_session(page, None)
                    return
                passphrase, remember = result
                page.profile.passphrase = passphrase
                page.core.profile.passphrase = passphrase
                if remember and self.store.is_saved(page.profile.id):
                    self.store.set_secret(page.profile.id, "passphrase", passphrase)
            except HostKeyRejected:
                self._fail_session(page, None)
                return
            except AuthError as exc:
                self._fail_session(page, str(exc), "Sprawdź login, hasło lub klucz prywatny w ustawieniach połączenia.")
                return
            except VpsError as exc:
                self._fail_session(page, str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self._fail_session(page, "Wystąpił nieoczekiwany błąd podczas łączenia.", str(exc))
                return

        if self.store.is_saved(page.profile.id):
            self.store.push_recent(page.profile.id)
        self._refresh_welcome_recent()
        self._on_session_status(page)
        if page is self._current_session():
            self._update_status()
        QTimer.singleShot(0, page.local_pane.focus_table)

    def _fail_session(self, page: SessionPage, message: str | None, detail: str = "") -> None:
        if message:
            show_error(self, "Nie udało się połączyć", message, detail)
        self._remove_session_page(page)

    def _remove_session_page(self, page: SessionPage) -> None:
        if page not in self._sessions:
            return
        idx = self._sessions.index(page)
        was_current = self.tabs.currentIndex() == idx
        try:
            page.shutdown()
        except Exception:
            pass
        self._sessions.pop(idx)
        self.tabs.blockSignals(True)
        self.tabs.removeTab(idx)
        self.tabs.blockSignals(False)
        self.stack.removeWidget(page)
        page.deleteLater()
        if not self._sessions:
            self.tab_strip.hide()
            self.stack.setCurrentWidget(self.welcome)
            self._refresh_welcome_recent()
        else:
            if was_current:
                self.tabs.setCurrentIndex(min(idx, len(self._sessions) - 1))
            current_idx = self.tabs.currentIndex()
            if 0 <= current_idx < len(self._sessions):
                self.stack.setCurrentWidget(self._sessions[current_idx])
        self.sidebar.set_connected(self._connected_profile_ids())
        self._update_status()

    def close_session_page(self, page: SessionPage) -> None:
        if page not in self._sessions:
            return
        self.close_session(self._sessions.index(page))

    def close_session(self, index: int) -> None:
        if not 0 <= index < len(self._sessions):
            return
        page = self._sessions[index]
        if page.has_active_transfers():
            n = page.active_transfer_count()
            if not confirm(
                self,
                "Trwają transfery",
                f"Zamknięcie połączenia przerwie {n} {plural_pl(n, 'transfer', 'transfery', 'transferów')}.",
                "Niedokończone pliki częściowe zostaną usunięte.",
                confirm_text="Przerwij i zamknij",
                cancel_text="Pozostaw otwarte",
                danger=True,
            ):
                return
        self._remove_session_page(page)

    # --------------------------------------------------------- poświadczenia ---
    def _ensure_credentials(self, profile: ConnectionProfile) -> bool:
        if profile.auth_type != "password":
            return True
        if profile.password:
            return True
        saved = self.store.is_saved(profile.id)
        result = ask_password(
            self,
            "Hasło do serwera",
            f"Podaj hasło dla użytkownika {profile.username} na serwerze {profile.host}.",
            label="Hasło",
            subtitle=profile.display_name,
            icon_name="lock",
            remember_available=saved,
            remember_text="Zapamiętaj hasło (szyfrowane lokalnie)",
        )
        if result is None:
            return False
        password, remember = result
        profile.password = password
        if remember and saved:
            self.store.set_secret(profile.id, "password", password)
        return True

    def _confirm_host_key(self, profile: ConnectionProfile, hostname: str, key_type: str, fingerprint: str) -> bool:
        display = profile.endpoint
        return confirm_host_key(self, display, key_type, fingerprint)

    # ------------------------------------------------------------- akcje UI ---
    def show_toast(self, text: str, kind: str = "info") -> None:
        # Odłóż prezentację do następnej pętli zdarzeń, żeby panel transferów zdążył zmienić wysokość.
        QTimer.singleShot(0, lambda t=text, k=kind: self._present_toast(t, k))

    def _present_toast(self, text: str, kind: str) -> None:
        if not self.isVisible():
            return
        margin = 44
        session = self._current_session()
        if (
            session is not None
            and session.stack.currentIndex() == 0
            and session.transfer_panel is not None
            and session.transfer_panel.isVisible()
        ):
            panel = session.transfer_panel
            if panel.layout() is not None:
                panel.layout().activate()
            if session.files_layout is not None:
                session.files_layout.activate()
            margin += panel.height() + 8
        self.toast.show_message(text, kind, bottom_margin=margin)
        if session is not None:
            # po zakończeniu zmian geometrii panelu transferów popraw pozycję powiadomienia
            QTimer.singleShot(30, self._reposition_toast)

    def _reposition_toast(self) -> None:
        if not self.toast.isVisible():
            return
        margin = 44
        session = self._current_session()
        if (
            session is not None
            and session.stack.currentIndex() == 0
            and session.transfer_panel is not None
            and session.transfer_panel.isVisible()
        ):
            margin += session.transfer_panel.height() + 8
        self.toast._bottom_margin = margin
        self.toast._reposition()

    def new_connection(self) -> None:
        dlg = ConnectionDialog(self, None, mode="new")
        if dlg.exec() != ConnectionDialog.Accepted or dlg.result_profile is None:
            return
        profile = dlg.result_profile
        try:
            self.store.save(profile)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Nie udało się zapisać połączenia", "Nie można zapisać profilu na dysku.", str(exc))
            return
        self.sidebar.refresh()
        self.sidebar.select_profile(profile.id)
        self._refresh_welcome_recent()
        self._launch_profile(profile)

    def quick_connect(self) -> None:
        dlg = ConnectionDialog(self, None, mode="quick")
        if dlg.exec() != ConnectionDialog.Accepted or dlg.result_profile is None:
            return
        profile = dlg.result_profile
        if dlg.save_requested():
            try:
                self.store.save(profile)
            except Exception as exc:  # noqa: BLE001
                show_error(self, "Nie udało się zapisać połączenia", "Nie można zapisać profilu na dysku.", str(exc))
                return
            self.sidebar.refresh()
            self.sidebar.select_profile(profile.id)
            self._refresh_welcome_recent()
        self._launch_profile(profile)

    def connect_profile(self, profile_id: str) -> None:
        profile = self.store.get(profile_id, include_secrets=True)
        if profile is None:
            show_error(self, "Nie znaleziono połączenia", "Wybrany profil nie istnieje już w konfiguracji.")
            self.sidebar.refresh()
            return
        self.sidebar.select_profile(profile_id)
        self._launch_profile(profile)

    def edit_profile(self, profile_id: str) -> None:
        profile = self.store.get(profile_id, include_secrets=True)
        if profile is None:
            self.sidebar.refresh()
            return
        dlg = ConnectionDialog(self, profile, mode="edit")
        if dlg.exec() != ConnectionDialog.Accepted or dlg.result_profile is None:
            return
        try:
            self.store.save(dlg.result_profile)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "Nie udało się zapisać zmian", "Nie można zapisać profilu na dysku.", str(exc))
            return
        self.sidebar.refresh()
        self.sidebar.select_profile(profile_id)
        self._refresh_welcome_recent()
        self.show_toast("Zapisano zmiany w połączeniu.", "success")

    def duplicate_profile(self, profile_id: str) -> None:
        clone = self.store.duplicate(profile_id)
        if clone is None:
            return
        self.sidebar.refresh()
        self.sidebar.select_profile(clone.id)
        self._refresh_welcome_recent()
        self.show_toast(f"Zduplikowano połączenie jako „{clone.display_name}”.", "success")

    def delete_profile(self, profile_id: str) -> None:
        profile = self.store.get(profile_id, include_secrets=False)
        if profile is None:
            return
        active = any(p.profile.id == profile_id and p.connected for p in self._sessions)
        detail = "Profil i zapisane hasło zostaną trwale usunięte."
        if active:
            detail += " Otwarte sesje pozostaną aktywne do czasu ich zamknięcia."
        if not confirm(
            self,
            "Usunąć zapisane połączenie?",
            f"Usunąć połączenie „{profile.display_name}” ({profile.endpoint})?",
            detail,
            confirm_text="Usuń połączenie",
            cancel_text="Anuluj",
            danger=True,
        ):
            return
        self.store.delete(profile_id)
        self.sidebar.refresh()
        self._refresh_welcome_recent()
        self._on_session_status_for_sidebar()
        self.show_toast(f"Usunięto połączenie „{profile.display_name}”.", "info")

    def _on_session_status_for_sidebar(self) -> None:
        self.sidebar.set_connected(self._connected_profile_ids())

    # --------------------------------------------------------------- import ---
    def _existing_profile_keys(self) -> set[tuple[str, str, int, str]]:
        return {
            (p.protocol, p.host.strip().lower(), int(p.port), p.username.strip().lower())
            for p in self.store.list_profiles(include_secrets=False)
        }

    @staticmethod
    def _unique_profile_name(base: str, existing_names: set[str]) -> str:
        candidate = (base or "").strip() or "Serwer"
        if candidate.casefold() not in existing_names:
            return candidate
        counter = 2
        while f"{candidate} ({counter})".casefold() in existing_names:
            counter += 1
        return f"{candidate} ({counter})"

    def import_connections(self) -> None:
        """Importuje wybrane profile z WinSCP / FileZilla."""
        try:
            servers, problems = collect_all_servers()
        except Exception as exc:  # noqa: BLE001
            show_error(
                self,
                "Nie udało się odczytać konfiguracji",
                "Nie udało się odczytać zapisanych serwerów z WinSCP ani FileZilla.",
                str(exc),
            )
            return
        existing_keys = self._existing_profile_keys()
        if not servers:
            detail = "\n".join(problems[:6]) if problems else (
                "Brak sesji w rejestrze WinSCP oraz w plikach FileZilla "
                "(sitemanager.xml, recentservers.xml)."
            )
            show_error(self, "Brak serwerów do importu", "Nie znaleziono zapisanych serwerów w WinSCP ani FileZilla.", detail)
            return

        dlg = ImportDialog(self, servers, existing_keys, problems)
        if dlg.exec() != ImportDialog.Accepted:
            return
        selected = dlg.selected_servers()
        remember = dlg.remember_passwords()
        existing_names = {p.name.casefold() for p in self.store.list_profiles(include_secrets=False)}
        imported = 0
        skipped = 0
        for server in selected:
            key = server.key()
            if not server.supported or key in existing_keys:
                skipped += 1
                continue
            name = self._unique_profile_name(server.base_name, existing_names)
            profile = ConnectionProfile(
                name=name,
                protocol=server.protocol,
                host=server.host,
                port=int(server.port),
                username=server.username,
                auth_type="password",
                password=server.password if remember else "",
                save_password=bool(remember and server.password),
                local_dir=server.local_dir,
                remote_dir=server.remote_dir,
            )
            try:
                self.store.save(profile)
            except Exception:  # noqa: BLE001
                skipped += 1
                continue
            existing_names.add(name.casefold())
            existing_keys.add(key)
            imported += 1

        if imported:
            self.sidebar.refresh()
            self._refresh_welcome_recent()
            self._on_session_status_for_sidebar()
            word = plural_pl(imported, "serwer", "serwery", "serwerów")
            message = f"Zaimportowano {imported} {word} z WinSCP / FileZilla."
            if skipped:
                message += f" Pominięto: {skipped}."
            self.show_toast(message, "success")
        elif skipped:
            self.show_toast("Nie zaimportowano żadnych serwerów (już istnieją lub są nieobsługiwane).", "warning")

    # ----------------------------------------------------------- aktualizacje ---
    def _auto_check_updates(self) -> None:
        if os.environ.get("VPS_PILOT_DISABLE_UPDATE_CHECK"):
            return
        if self.store.get_setting("check_updates", True) is False:
            return
        self.check_for_updates(manual=False)

    def check_for_updates(self, manual: bool = True) -> None:
        if self.update_checker.busy:
            if manual:
                self.show_toast("Sprawdzanie aktualizacji już trwa…", "info")
            return
        self._update_manual = bool(manual)
        self.update_checker.start()
        if manual:
            self.show_toast("Sprawdzam aktualizacje…", "info")

    def _on_update_checked(self, info, error: str) -> None:
        manual = self._update_manual
        self._update_manual = False
        if error:
            if manual:
                show_error(self, "Nie udało się sprawdzić aktualizacji", str(error))
            return
        if info is None:
            return
        newer = is_newer(info.version, __version__)
        if newer:
            self.update_btn.setToolTip(f"Dostępna aktualizacja VPS Pilot {info.version}")
            if not manual and self.store.get_setting("last_update_notified") == info.version:
                return
            if not manual:
                self.store.set_setting("last_update_notified", info.version)
            UpdateDialog(self, __version__, info, store=self.store, newer=True).exec()
        elif manual:
            UpdateDialog(self, __version__, info, store=self.store, newer=False).exec()

    # ------------------------------------------------------------- zamykanie ---
    def closeEvent(self, event) -> None:  # type: ignore[override]
        active = sum(p.active_transfer_count() for p in self._sessions)
        if active:
            if not confirm(
                self,
                "Zamknąć VPS Pilot?",
                f"Trwa {active} {plural_pl(active, 'transfer', 'transfery', 'transferów')}. Zamknięcie programu przerwie aktywne transfery.",
                "Niedokończone pliki częściowe zostaną usunięte.",
                confirm_text="Zamknij i przerwij",
                cancel_text="Wróć do programu",
                danger=True,
            ):
                event.ignore()
                return
        try:
            self.store.set_setting("window_geometry", bytes(self.saveGeometry().toBase64()).decode("ascii"))
        except Exception:
            pass
        for page in list(self._sessions):
            try:
                page.shutdown()
            except Exception:
                pass
        event.accept()
