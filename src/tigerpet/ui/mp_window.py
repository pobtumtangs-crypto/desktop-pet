"""The Online window: start or join a playdate, then a small panel while you are in one.

Not in a playdate it is two big buttons. In a playdate it shows the code, an invite link, who is
here, and three folded sections (Chat, Together, Friends). Privacy, blocking, deleting your data
and connecting to a real server live in the separate ⚙ Settings dialog.
"""

from __future__ import annotations

import re
import sys
from html import escape
import threading
from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QToolButton, QVBoxLayout, QWidget)

from tigerpet.net.invite import InviteError, make_link, parse_code, parse_link
from tigerpet.ui.online_settings import OnlineSettingsDialog, Section
from tigerpet_net.friendship import level_name
from tigerpet_net.protocol import MAX_TEXT

ACTIVITIES = (("group_dance", "Dance together", False), ("group_sleep", "Nap together", False),
              ("celebrate", "Celebrate", False), ("photo", "Group photo", False), ("toy", "Play with a toy", False),
              ("pomodoro", "Focus timer", True), ("movie", "Quiet movie time", True))
FIREWALL_TEXT = ("Your computer may ask whether TigerPet can use the network. Choose Allow (for private "
                 "networks) so friends on your Wi-Fi can join your playdate.")
HINT = ("Friends need to be on the same Wi-Fi.\n"
        "Nothing from your screen, files or keyboard is ever shared.")
SCAN_EVERY_MS = 3000
BIG = "QPushButton { font-size: 15px; padding: 10px; }"


def friendly_error(text: str) -> str:
    """Turn a technical failure into something a person can act on."""
    t = (text or "").lower()
    if "needs its code" in t or "code is wrong" in t or "no such room" in t or "no_such_room" in t:
        return "That code didn't work. Check it with your friend – it changes each time a playdate starts."
    if "too many" in t:
        return "Too many tries. Wait a few minutes, then try again."
    if "is full" in t:
        return "That playdate is full."
    if "could not reach" in t or "refused" in t or "timed out" in t or "unreachable" in t:
        return "Couldn't reach that playdate. Check you're on the same Wi-Fi and it's still running."
    text = re.sub(r"\b[a-z][a-z0-9+.-]*://\S+", "the playdate", text or "")
    return (text[:1].upper() + text[1:]) if text else "Something went wrong."


def status_words(ctl) -> str:
    status, detail, role = ctl.status, ctl.detail or "", (ctl.playdate or {}).get("role")
    if status == "online":
        return "Connected"
    if status == "reconnecting":
        return "Lost connection – trying again…"
    if status == "connecting":
        if role == "host":
            return "Starting…"
        if role == "guest":
            return "Joining…"
        return (detail[:1].upper() + detail[1:]) if detail else "Connecting…"
    if status == "error":
        return friendly_error(detail)
    return (detail[:1].upper() + detail[1:]) if detail else ""


def show_online_window(app) -> None:
    ctl = app.ensure_mp()
    if ctl.window is None:
        ctl.window = MultiplayerWindow(ctl)
        ctl.window.refresh()
        ctl.window.fit()
    ctl.window.refresh()
    ctl.window.show()
    ctl.window.raise_()
    ctl.window.activateWindow()


class _Pages(QWidget):
    """One page on show at a time. Hidden pages take no room, so the window fits the page on show
    (a QStackedWidget always takes the room of its largest page)."""

    def __init__(self):
        super().__init__()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._current = None

    def addWidget(self, w: QWidget) -> None:
        self._lay.addWidget(w)
        if self._current is None:
            self._current = w
        else:
            w.hide()

    def currentWidget(self):
        return self._current

    def setCurrentWidget(self, w: QWidget) -> None:
        if w is self._current:
            return
        if self._current is not None:
            self._current.hide()
        self._current = w
        w.show()


class _Scanner(QObject):
    found = Signal(object)
    tailscale = Signal(str)


FAR_STEPS = (
    "Play with a friend who is not on your Wi-Fi\n\n"
    "1.  You and your friend both install Tailscale (free): tailscale.com/download\n"
    "     Open it and sign in. Any Google, Microsoft or Apple account works.\n\n"
    "2.  Put your two computers on one private network. Easiest: the host opens\n"
    "     login.tailscale.com/admin/machines, clicks the ⋯ beside this computer, chooses\n"
    "     Share, and sends the friend that link. The friend opens it and accepts.\n"
    "     (Or both sign in to the same Tailscale account.)\n\n"
    "3.  Host: come back here and press Check again, then Copy link for a friend far away\n"
    "     and send it to your friend.\n\n"
    "4.  Friend: Online… ▸ Join a playdate ▸ paste the link.\n\n"
    "Only the two of you can reach it, and the playdate still needs its code.")


class FarAwayDialog(QDialog):
    """Step-by-step help for a playdate with someone who is not on the same Wi-Fi."""

    def __init__(self, window: "MultiplayerWindow"):
        super().__init__(window)
        self.win = window
        self.setWindowTitle("A friend far away")
        lay = QVBoxLayout(self)
        self._body = _plain(FAR_STEPS)
        self._body.setWordWrap(True)
        lay.addWidget(self._body)
        self.status = _small("")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        get = QPushButton("Get Tailscale")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://tailscale.com/download")))
        self.check_btn = QPushButton("Check again")
        self.check_btn.clicked.connect(self._check)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(get)
        row.addWidget(self.check_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

    def text(self) -> str:
        return self._body.text()

    def _check(self) -> None:
        self.status.setText("Looking for Tailscale…")
        self.win.check_far()

    def found(self, ip: str) -> None:
        self.status.setText("Tailscale is ready. Close this and press Copy link for a friend far away."
                            if ip else "Tailscale is not running here yet. Open it and sign in, then check again.")


def _plain(text: str = "") -> QLabel:
    """A label that shows text exactly as typed: names and messages from other people are never
    read as formatting (Qt would otherwise render "<h1>…" as HTML)."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _small(text: str = "") -> QLabel:
    label = _plain(text)
    label.setWordWrap(True)
    label.setStyleSheet("font-size: 11px;")
    return label


def _row_widget(layout) -> QWidget:
    layout.setContentsMargins(0, 0, 0, 0)
    w = QWidget()
    w.setLayout(layout)
    return w


class MultiplayerWindow(QWidget):
    def __init__(self, ctl):
        super().__init__(None, Qt.WindowType.Window)
        self.ctl = ctl
        self.app = ctl.app
        self.platform = sys.platform
        self.settings_dialog = None
        self._join_open = False
        self._scanning = False
        self._scan_results: list = []
        self._here: list[str] = []
        self._here_key = None
        self._icons: dict[str, QPixmap] = {}
        import tigerpet.net.host as host
        self._can_host = host.available()
        self.setWindowTitle("TigerPet Online")
        self.setWindowIcon(self.app.icon)
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        self.stack = _Pages()
        root.addWidget(self.stack)
        self._ts: str | None = None
        self._ts_checking = False
        self.far_dialog = FarAwayDialog(self)
        self._build_welcome()
        self._build_join()
        self._build_playdate()
        foot = QHBoxLayout()
        self.toast_line = _small()
        self.settings_btn = QPushButton("⚙ Settings")
        self.settings_btn.setFlat(True)
        self.settings_btn.clicked.connect(self.open_settings)
        foot.addWidget(self.toast_line, 1)
        foot.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignRight)
        root.addLayout(foot)
        self._scanner = _Scanner()
        self._scanner.found.connect(self._scanned)
        self._scanner.tailscale.connect(self._tailscaled)
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(SCAN_EVERY_MS)
        self.scan_timer.timeout.connect(self._scan)
        self._pending = False
        ctl.listen(self._on_event)
        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._update_status)
        self.tick.start()
        self.refresh()

    # ================================================================ pages
    def page(self) -> str:
        ctl = self.ctl
        if self._join_open and not ctl.state.in_room and ctl.playdate.get("role") != "host":
            return "join"
        if ctl.playdate or ctl.hosting is not None or ctl.status in ("online", "connecting", "reconnecting"):
            return "playdate"
        return "welcome"

    def _build_welcome(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.face = QLabel()
        self.name_label = _plain()
        self.name_label.setStyleSheet("font-size: 16px; font-weight: bold;")
        self.rename_btn = QPushButton("Change")
        self.rename_btn.setFlat(True)
        self.rename_btn.clicked.connect(self._rename)
        top.addWidget(self.face)
        top.addWidget(self.name_label, 1)
        top.addWidget(self.rename_btn)
        lay.addLayout(top)
        self.start_btn = QPushButton("Start a playdate")
        self.start_btn.setStyleSheet(BIG)
        self.start_btn.clicked.connect(self._start)
        self.start_reason = _small()
        self.join_btn = QPushButton("Join a playdate")
        self.join_btn.setStyleSheet(BIG)
        self.join_btn.clicked.connect(self._open_join)
        lay.addWidget(self.start_btn)
        lay.addWidget(self.start_reason)
        lay.addWidget(self.join_btn)
        self.notice = _plain()
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet("font-weight: bold;")
        lay.addWidget(self.notice)
        self.hint = _small(HINT)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        self.stack.addWidget(w)
        self.welcome_page = w

    def _build_join(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        head = QLabel("Join a playdate")
        head.setStyleSheet("font-size: 16px; font-weight: bold;")
        lay.addWidget(head)
        lay.addWidget(_small("Playdates on this Wi-Fi:"))
        self.found = QListWidget()
        self.found.setMaximumHeight(110)
        lay.addWidget(self.found)
        self.searching = _small("Looking…")
        lay.addWidget(self.searching)
        row = QHBoxLayout()
        row.addWidget(QLabel("Code"))
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("e.g. K7MPQ2")
        self.code_edit.setMaxLength(9)
        self.code_edit.setStyleSheet("font-size: 15px; letter-spacing: 2px;")
        self.code_edit.returnPressed.connect(self._join)
        row.addWidget(self.code_edit, 1)
        lay.addLayout(row)
        lay.addWidget(_small("Not listed? Paste the invite link your friend sent:"))
        self.link_edit = QLineEdit()
        self.link_edit.setPlaceholderText("tigerpet://…")
        self.link_edit.returnPressed.connect(self._join)
        lay.addWidget(self.link_edit)
        farrow = QHBoxLayout()
        self.far_hint = _small("Friend not on your Wi-Fi? Both install Tailscale (free), then paste "
                               "the far-away link they send you.")
        self.far_help_btn = QPushButton("How?")
        self.far_help_btn.clicked.connect(self.far_dialog.show)
        farrow.addWidget(self.far_hint, 1)
        farrow.addWidget(self.far_help_btn)
        lay.addLayout(farrow)
        self.join_error = _plain()
        self.join_error.setWordWrap(True)
        lay.addWidget(self.join_error)
        buttons = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.back_btn.clicked.connect(self._close_join)
        self.join_go = QPushButton("Join")
        self.join_go.setDefault(True)
        self.join_go.setStyleSheet(BIG)
        self.join_go.clicked.connect(self._join)
        buttons.addWidget(self.back_btn)
        buttons.addWidget(self.join_go, 1)
        lay.addLayout(buttons)
        lay.addStretch(1)
        self.stack.addWidget(w)
        self.join_page = w

    def _build_playdate(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.title = _plain()
        self.title.setStyleSheet("font-size: 16px; font-weight: bold;")
        self.status_dot = QLabel("●")
        self.status = _plain()
        top.addWidget(self.title, 1)
        top.addWidget(self.status_dot)
        top.addWidget(self.status)
        lay.addLayout(top)
        coderow = QHBoxLayout()
        self.code_label = QLabel()
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_link = QPushButton("Copy invite link")
        self.copy_link.clicked.connect(self._copy_link)
        coderow.addWidget(self.code_label, 1)
        coderow.addWidget(self.copy_link)
        self.code_row = _row_widget(coderow)
        lay.addWidget(self.code_row)
        self.far_btn = QPushButton("Friend far away? Set it up")
        self.far_btn.clicked.connect(self._far_clicked)
        lay.addWidget(self.far_btn)
        # a real server (Advanced) without a playdate: start or join a room by its code
        srow = QHBoxLayout()
        self.room_code_edit = QLineEdit()
        self.room_code_edit.setPlaceholderText("Room code")
        self.room_code_edit.setMaxLength(9)
        join_room = QPushButton("Join room")
        join_room.clicked.connect(self._join_server_room)
        new_room = QPushButton("Start a room")
        new_room.clicked.connect(lambda: self.ctl.send({"t": "room_create", "access": "code",
                                                        "name": f"{self.app.settings.name}'s room"[:24]}))
        srow.addWidget(self.room_code_edit, 1)
        srow.addWidget(join_room)
        srow.addWidget(new_room)
        self.server_row = _row_widget(srow)
        lay.addWidget(self.server_row)
        self.here_row = QHBoxLayout()
        self.here_row.setSpacing(6)
        lay.addWidget(_row_widget(self.here_row))
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(line)
        self.chat = Section("Chat", self._build_chat())
        self.together = Section("Together", self._build_together())
        self.friends = Section("Friends", self._build_friends())
        for sec in (self.chat, self.together, self.friends):
            lay.addWidget(sec)
        bottom = QHBoxLayout()
        self.home_btn = QPushButton("Go home")
        self.home_btn.clicked.connect(self.ctl.return_home)
        self.leave_btn = QPushButton("Leave")
        self.leave_btn.clicked.connect(self._leave)
        bottom.addWidget(self.home_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.leave_btn)
        lay.addLayout(bottom)
        lay.addStretch(1)
        self.stack.addWidget(w)
        self.playdate_page = w

    def _build_chat(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 0, 0, 0)
        self.chat_log = QPlainTextEdit()
        self.chat_log.setReadOnly(True)
        self.chat_log.setMaximumHeight(110)
        lay.addWidget(self.chat_log)
        row = QHBoxLayout()
        self.chat_to = QComboBox()
        self.chat_edit = QLineEdit()
        self.chat_edit.setMaxLength(MAX_TEXT)
        self.chat_edit.setPlaceholderText("Say something nice")
        self.chat_edit.returnPressed.connect(self._send_chat)
        self.chat_send = QPushButton("Send")
        self.chat_send.clicked.connect(self._send_chat)
        row.addWidget(self.chat_to)
        row.addWidget(self.chat_edit, 1)
        row.addWidget(self.chat_send)
        lay.addLayout(row)
        return w

    def _build_together(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 0, 0, 0)
        self.together_note = _small()
        lay.addWidget(self.together_note)
        grid = QGridLayout()
        self.activity_buttons: dict[str, QPushButton] = {}
        for i, (kind, label, timed) in enumerate(ACTIVITIES):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=kind, t=timed: self._start_activity(k, t))
            grid.addWidget(b, i // 2, i % 2)
            self.activity_buttons[kind] = b
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel("Timers last"))
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 60)
        self.minutes.setValue(25)
        self.minutes.setSuffix(" min")
        row.addWidget(self.minutes)
        row.addStretch(1)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(lambda: self.ctl.send({"t": "activity", "op": "cancel"}))
        row.addWidget(self.stop_btn)
        lay.addLayout(row)
        return w

    def _build_friends(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 0, 0, 0)
        self.requests_label = QLabel("Waiting for you")
        lay.addWidget(self.requests_label)
        self.requests = QListWidget()
        self.requests.setMaximumHeight(70)
        lay.addWidget(self.requests)
        rrow = QHBoxLayout()
        self.accept_btn = QPushButton("Accept")
        self.accept_btn.clicked.connect(lambda: self._answer(True))
        self.decline_btn = QPushButton("No thanks")
        self.decline_btn.clicked.connect(lambda: self._answer(False))
        rrow.addWidget(self.accept_btn)
        rrow.addWidget(self.decline_btn)
        self.requests_row = _row_widget(rrow)
        lay.addWidget(self.requests_row)
        self.people_label = QLabel("Here, not friends yet")
        lay.addWidget(self.people_label)
        prow = QHBoxLayout()
        self.people_here = QListWidget()
        self.people_here.setMaximumHeight(60)
        self.befriend_btn = QPushButton("Be friends")
        self.befriend_btn.clicked.connect(self._befriend)
        prow.addWidget(self.people_here, 1)
        prow.addWidget(self.befriend_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.people_row = _row_widget(prow)
        lay.addWidget(self.people_row)
        lay.addWidget(QLabel("Friends"))
        self.no_friends = _small("No friends yet. Tap Be friends next to someone here, or add a friend code.")
        lay.addWidget(self.no_friends)
        frow = QHBoxLayout()
        self.friends_list = QListWidget()
        self.friends_list.setMaximumHeight(110)
        self.friend_more = QToolButton()
        self.friend_more.setText("…")
        self.friend_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more = QMenu(self.friend_more)
        for label, fn in (("Invite to this playdate", lambda: self._to_friend("invite")),
                          ("Ask to visit their desktop", lambda: self._to_friend("visit_request")),
                          ("Invite their pet to my desktop", lambda: self._to_friend("visit_invite")),
                          ("Mute", lambda: self._to_friend("mute")),
                          ("Block…", self._block), ("Remove friend…", self._remove)):
            more.addAction(label, fn)
        self.friend_more.setMenu(more)
        frow.addWidget(self.friends_list, 1)
        frow.addWidget(self.friend_more, 0, Qt.AlignmentFlag.AlignTop)
        self.friends_row = _row_widget(frow)
        lay.addWidget(self.friends_row)
        crow = QHBoxLayout()
        self.my_code = QLabel()
        self.my_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.add_code = QLineEdit()
        self.add_code.setPlaceholderText("Friend code")
        self.add_code.setMaxLength(9)
        add = QPushButton("Add")
        add.clicked.connect(self._add_by_code)
        crow.addWidget(self.my_code, 1)
        crow.addWidget(self.add_code)
        crow.addWidget(add)
        lay.addLayout(crow)
        return w

    # ================================================================ actions
    def _rename(self) -> None:
        self.app.rename()
        self.refresh()

    def _start(self) -> None:
        if self.platform in ("win32", "darwin") and not self.app.settings.mp_firewall_noted:
            QMessageBox.information(self, "One quick thing", FIREWALL_TEXT)
            self.app.apply_settings(replace(self.app.settings, mp_firewall_noted=True))
        why = self.ctl.start_playdate()
        self.notice.setText(friendly_error(why) if why else "")
        self.refresh()

    def _open_join(self) -> None:
        self._join_open = True
        self.join_error.setText("")
        self._scan_results = []
        self._fill_found()
        self.refresh()
        self._scan()
        self.scan_timer.start()

    def _close_join(self) -> None:
        self._join_open = False
        self.scan_timer.stop()
        self.refresh()

    def _join(self) -> None:
        link = self.link_edit.text().strip()
        try:
            if link:
                host, port, code = parse_link(link)
            else:
                code = parse_code(self.code_edit.text())
                item = self.found.currentItem()
                if item is None:
                    self.join_error.setText("Pick a playdate from the list, or paste the invite link.")
                    return
                host, port = item.data(Qt.ItemDataRole.UserRole)
        except InviteError as exc:
            self.join_error.setText(friendly_error(str(exc)))
            return
        why = self.ctl.join_playdate(host, port, code)
        self.join_error.setText(friendly_error(why) if why else "")
        if not why:
            self.searching.setText("Joining…")
        self.refresh()

    def _join_server_room(self) -> None:
        try:
            code = parse_code(self.room_code_edit.text())
        except InviteError as exc:
            self.toast_line.setText(str(exc))
            return
        self.ctl.send({"t": "room_join", "code": code})
        self.room_code_edit.clear()

    def _leave(self) -> None:
        ctl, st = self.ctl, self.ctl.state
        role = ctl.playdate.get("role")
        if role == "host" or ctl.hosting is not None:
            if QMessageBox.question(self, "End playdate", "End the playdate for everyone?"
                                    ) == QMessageBox.StandardButton.Yes:
                ctl.end_playdate()
        elif role == "guest":
            ctl.leave()
        elif st.in_room:
            ctl.send({"t": "room_close" if st.is_host else "room_leave"})
        else:
            ctl.disconnect()
            self.app.apply_settings(replace(self.app.settings, mp_enabled=False))
        self.refresh()

    def _copy_link(self) -> None:
        from tigerpet.net.host import lan_address
        pd = self.ctl.playdate
        if not pd.get("code"):
            return
        host = lan_address() if pd.get("role") == "host" else pd["host"]
        QApplication.clipboard().setText(make_link(host, pd["port"], pd["code"]))
        self.copy_link.setText("Copied ✓")
        QTimer.singleShot(1500, lambda: self.copy_link.setText("Copy invite link"))

    def check_far(self) -> None:
        """Look for Tailscale off the UI thread (the tailscale command can take a moment)."""
        if self._ts_checking:
            return
        self._ts_checking = True
        from tigerpet.net import host

        def work():
            try:
                ip = host.tailscale_address()
            except Exception:
                ip = ""
            self._scanner.tailscale.emit(ip)

        threading.Thread(target=work, name="tigerpet-tailscale", daemon=True).start()

    def _tailscaled(self, ip: str) -> None:
        self._ts_checking = False
        self._ts = ip
        self.far_dialog.found(ip)
        self._update_far()

    def _update_far(self) -> None:
        self.far_btn.setText("Copy link for a friend far away" if self._ts else "Friend far away? Set it up")

    def _far_clicked(self) -> None:
        pd = self.ctl.playdate
        if self._ts and pd.get("code"):
            QApplication.clipboard().setText(make_link(self._ts, pd["port"], pd["code"]))
            self.far_btn.setText("Copied ✓")
            QTimer.singleShot(1500, self._update_far)
        else:
            self.far_dialog.show()

    def open_settings(self) -> None:
        if self.settings_dialog is None:
            self.settings_dialog = OnlineSettingsDialog(self.ctl, self)
        self.settings_dialog.refresh()
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def _send_chat(self) -> None:
        text = self.chat_edit.text().strip()
        target = self.chat_to.currentData()
        if not text or target is None:
            return
        st = self.ctl.state
        targets = [m["id"] for m in st.other_members()] if target == "*" else [target]
        for uid in targets:
            self.ctl.send({"t": "say", "to": uid, "text": text})
        st.chat.append({"from": st.you.get("id"), "name": "You", "text": text, "mine": True})
        self.chat_edit.clear()
        self._fill_chat()

    def _start_activity(self, kind: str, timed: bool) -> None:
        msg = {"t": "activity", "op": "start", "kind": kind}
        if timed:
            msg["minutes"] = self.minutes.value()
        self.ctl.send(msg)

    def _answer(self, yes: bool) -> None:
        item = self.requests.currentItem() or self.requests.item(0)
        if item is None:
            return
        kind, ident = item.data(Qt.ItemDataRole.UserRole)
        if kind == "friend":
            self.ctl.send({"t": "friend_accept" if yes else "friend_decline", "user": ident})
        else:
            self.ctl.reply_invite(ident, yes)

    def _befriend(self) -> None:
        item = self.people_here.currentItem() or self.people_here.item(0)
        if item is not None:
            self.ctl.send({"t": "friend_request", "user": item.data(Qt.ItemDataRole.UserRole)})
            self.toast_line.setText(f"Friend request sent to {item.text()}")

    def _selected_friend(self) -> str | None:
        item = self.friends_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _to_friend(self, kind: str) -> None:
        uid = self._selected_friend()
        if uid:
            self.ctl.send({"t": kind, "user": uid})

    def _block(self) -> None:
        uid = self._selected_friend()
        if uid and QMessageBox.question(self, "Block", "Block this person? They are removed from your friends "
                                                      "and can't reach you any more.") == QMessageBox.StandardButton.Yes:
            self.ctl.send({"t": "block", "user": uid})

    def _remove(self) -> None:
        uid = self._selected_friend()
        if uid and QMessageBox.question(self, "Remove friend", "Remove this friend?") == QMessageBox.StandardButton.Yes:
            self.ctl.send({"t": "friend_remove", "user": uid})

    def _add_by_code(self) -> None:
        code = self.add_code.text().strip().upper()
        if code:
            self.ctl.send({"t": "friend_request", "code": code})
            self.add_code.clear()

    # ================================================================ discovery
    def _scan(self) -> None:
        if self._scanning or not self._join_open:
            return
        self._scanning = True
        from tigerpet.net.discovery import scan

        def work():
            try:
                found = scan(timeout=1.5)
            except Exception:
                found = []
            self._scanner.found.emit(found)

        threading.Thread(target=work, name="tigerpet-scan", daemon=True).start()

    def _scanned(self, found) -> None:
        self._scanning = False
        self._scan_results = list(found)
        if self._join_open:
            self._fill_found()

    def _fill_found(self) -> None:
        current = self.found.currentItem()
        keep = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.found.clear()
        seen: set = set()
        live = {(f.host, f.port) for f in self._scan_results} | {(f.name, f.port) for f in self._scan_results}
        for p in self.ctl.recent.load():
            key = (p["host"], p["port"])
            on = key in live or (p["name"], p["port"]) in live
            self._add(self.found, f"{p['name']}  ·  {'here now' if on else 'last time'}", key)
            seen |= {key, (p["name"], p["port"])}
        for f in self._scan_results:
            if (f.host, f.port) in seen or (f.name, f.port) in seen:
                continue
            seen |= {(f.host, f.port), (f.name, f.port)}
            self._add(self.found, f.name, (f.host, f.port))
        for i in range(self.found.count()):
            if self.found.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                self.found.setCurrentRow(i)
        if self.found.currentItem() is None and self.found.count() == 1:
            self.found.setCurrentRow(0)
        self.searching.setText("Pick one and type its code." if self.found.count() else "Looking…")

    # ================================================================ events
    def _on_event(self, name: str, payload) -> None:
        if name == "toast":
            self.toast_line.setText(str(payload))
        elif name == "register_failed":
            (self.join_error if self._join_open else self.notice).setText(friendly_error(str(payload)))
        elif name == "room" and self._join_open and self.ctl.state.in_room:
            self._join_open = False
            self.scan_timer.stop()
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._deferred)

    def _deferred(self) -> None:
        self._pending = False
        self.refresh()

    # ================================================================ refresh
    def fit(self) -> None:
        """Shrink or grow the window to the page on show."""
        self.stack.updateGeometry()
        self.layout().invalidate()
        self.adjustSize()

    def here_names(self) -> list[str]:
        return list(self._here)

    def _icon(self, skin: str) -> QPixmap:
        if skin not in self._icons:
            try:
                self._icons[skin] = QPixmap.fromImage(self.ctl._skin(skin)[1].tray_icon_image(18))
            except Exception:
                self._icons[skin] = QPixmap()
        return self._icons[skin]

    def _update_status(self) -> None:
        ctl = self.ctl
        words = status_words(ctl)
        self.status.setText(words)
        color = {"online": "#3a3", "reconnecting": "#d90", "connecting": "#d90"}.get(ctl.status, "#c33")
        self.status_dot.setStyleSheet(f"color: {color};")
        if ctl.status in ("off", "error") and not self._join_open and words and not self.notice.text():
            self.notice.setText(words)
            self.notice.setVisible(self.page() == "welcome")

    def refresh(self) -> None:
        ctl, st, s = self.ctl, self.ctl.state, self.app.settings
        page = self.page()
        current = {"welcome": self.welcome_page, "join": self.join_page, "playdate": self.playdate_page}[page]
        if self.stack.currentWidget() is not current:
            self.stack.setCurrentWidget(current)
            QTimer.singleShot(0, self.fit)
        if page != "welcome" or ctl.status not in ("off", "error"):
            self.notice.setText("")
        self._update_status()
        self.face.setPixmap(self._icon(s.skin))
        self.name_label.setText(s.name)
        ok, why = self._can_host
        self.start_btn.setEnabled(ok)
        self.start_reason.setText("" if ok else f"Starting a playdate isn't available here: {why.rstrip('.')}.")
        self.start_reason.setVisible(not ok)
        self.notice.setVisible(bool(self.notice.text()))
        if page == "playdate":
            self._refresh_playdate(st)
        else:
            self.setWindowTitle("TigerPet Online")
        if self.settings_dialog is not None and self.settings_dialog.isVisible():
            self.settings_dialog.refresh()

    def _refresh_playdate(self, st) -> None:
        ctl = self.ctl
        pd = ctl.playdate
        room = st.room
        title = pd.get("name") or (room or {}).get("name") or ("Your playdate" if pd else "Online")
        self.title.setText(title)
        self.setWindowTitle(title)
        code = pd.get("code") or (room or {}).get("code", "")
        self.code_label.setText(f"Code  <b style='font-size:16px; letter-spacing:2px'>{escape(code)}</b>" if code
                                else "Getting your code…" if pd else "")
        self.code_row.setVisible(bool(pd) or room is not None)
        self.copy_link.setVisible(bool(pd))
        self.copy_link.setEnabled(bool(code))
        host_pd = pd.get("role") == "host"
        self.far_btn.setVisible(host_pd)
        if not pd:
            self._ts = None
        elif host_pd and self._ts is None and not self._ts_checking:
            self.check_far()
        self.server_row.setVisible(not pd and room is None and ctl.status == "online")
        self._fill_here(st)
        in_room = room is not None
        self.chat.setVisible(in_room)
        self.together.setVisible(in_room)
        self.friends.setVisible(ctl.status == "online")
        self._fill_chat()
        self._fill_together(st)
        self._fill_friends(st)
        role = pd.get("role")
        if role == "host" or ctl.hosting is not None:
            leave = "End playdate"
        elif role:
            leave = "Leave"
        else:
            leave = "Leave room" if in_room else "Disconnect"
        self.leave_btn.setText(leave)
        self.home_btn.setVisible(st.visiting)

    def _fill_here(self, st) -> None:
        me = st.you.get("id")
        members = (st.room or {}).get("members", [])
        key = tuple((m["id"], m["name"], m["skin"], m.get("connected", True)) for m in members)
        if key == self._here_key:
            return
        self._here_key = key
        while self.here_row.count():
            item = self.here_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._here = []
        if not members:
            return
        self.here_row.addWidget(QLabel("Here:"))
        for m in members:
            name = f"{m['name']} (you)" if m["id"] == me else m["name"]
            if not m.get("connected", True):
                name += " – reconnecting"
            self._here.append(name)
            icon = QLabel()
            icon.setPixmap(self._icon(m["skin"]))
            self.here_row.addWidget(icon)
            self.here_row.addWidget(_plain(name))
        self.here_row.addStretch(1)

    def _fill_chat(self) -> None:
        st = self.ctl.state
        text = "\n".join(f"{m['name']}: {m['text']}" for m in st.chat[-30:])
        if self.chat_log.toPlainText() != text:
            self.chat_log.setPlainText(text)
            bar = self.chat_log.verticalScrollBar()
            bar.setValue(bar.maximum())
        others = st.other_members()
        choices = ([("Everyone here", "*")] if len(others) > 1 else []) + [(m["name"], m["id"]) for m in others]
        if [(self.chat_to.itemText(i), self.chat_to.itemData(i)) for i in range(self.chat_to.count())] != choices:
            keep = self.chat_to.currentData()
            self.chat_to.clear()
            for label, data in choices:
                self.chat_to.addItem(label, data)
            self.chat_to.setCurrentIndex(max(0, self.chat_to.findData(keep)))
        self.chat_to.setVisible(len(choices) > 1)
        self.chat_send.setEnabled(bool(choices))

    def _fill_together(self, st) -> None:
        host = st.is_host
        for b in self.activity_buttons.values():
            b.setEnabled(host)
        self.minutes.setEnabled(host)
        self.stop_btn.setEnabled(host)
        if host:
            self.together_note.setText("Everyone's pets join in.")
        else:
            who = st.name_of(st.room["host"]) if st.room else "the host"
            self.together_note.setText(f"{who} started this playdate, so {who} picks what everyone does together.")

    def _fill_friends(self, st) -> None:
        now = self.ctl.now()

        def build_requests():
            for r in st.incoming:
                self._add(self.requests, f"{r['name']} wants to be friends", ("friend", r["id"]))
            for iid, inv in st.invites.items():
                left = max(0, int(inv.get("expires", now) - now))
                self._add(self.requests, f"{self.ctl._invite_text(inv)} ({left} s)", ("invite", iid))
        self._keep(self.requests, build_requests)
        waiting = self.requests.count()
        for w in (self.requests_label, self.requests, self.requests_row):
            w.setVisible(waiting > 0)
        self.friends.set_badge(waiting)

        def build_people():
            for m in st.other_members():
                if not st.friend(m["id"]):
                    self._add(self.people_here, m["name"], m["id"])
        self._keep(self.people_here, build_people)
        has_people = self.people_here.count() > 0
        self.people_label.setVisible(has_people)
        self.people_row.setVisible(has_people)
        here = {m["id"] for m in st.other_members()}

        def build_friends():
            for f in st.friends:
                where = "here" if f["id"] in here else "online" if f.get("online") else "away"
                self._add(self.friends_list, f"{f['name']} · {level_name(f['level'])} · {where}", f["id"])
        self._keep(self.friends_list, build_friends)
        self.friends_row.setVisible(self.friends_list.count() > 0)
        self.no_friends.setVisible(self.friends_list.count() == 0)
        self.friends_list.setMaximumHeight(min(110, 8 + 22 * max(1, self.friends_list.count())))
        self.people_here.setMaximumHeight(min(60, 8 + 22 * max(1, self.people_here.count())))
        self.my_code.setText(f"Your code: <b>{escape(str(st.you.get('code', '—')))}</b>")

    def _keep(self, lst: QListWidget, build) -> None:
        current = lst.currentItem()
        keep = current.data(Qt.ItemDataRole.UserRole) if current else None
        lst.clear()
        build()
        for i in range(lst.count()):
            if lst.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                lst.setCurrentRow(i)

    @staticmethod
    def _add(lst: QListWidget, text: str, data) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        lst.addItem(item)

    def closeEvent(self, event) -> None:
        self.scan_timer.stop()
        self._join_open = False
        event.accept()
