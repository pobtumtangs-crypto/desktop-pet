"""The online window: Friends, Rooms, Activities, Games and Settings tabs.

Online play is opt-in. While it is off (or the server is unreachable) every tab except
Settings is disabled and the pet carries on exactly as before. The Disconnect button is
always one click away and always works.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from tigerpet.config import MP_INVITES, MP_VISITS
from tigerpet_net.friendship import level_name
from tigerpet_net.protocol import ACCESS_MODES, EMOTES, GIFT_ITEMS, MAX_TEXT

GAMES = (("tag", "Tag", "One pet chases the others."),
         ("race", "Race", "Run and jump the hurdles."),
         ("football", "Football", "Two teams, one ball."),
         ("hide_seek", "Hide and seek", "Hide, then be found."),
         ("tug", "Tug of war", "Pull the rope your way."),
         ("treasure", "Treasure hunt", "Dig together for chests."))
ACTIVITIES = (("pomodoro", "Pomodoro together", True), ("movie", "Quiet movie mode", True),
              ("group_sleep", "Group nap", False), ("group_dance", "Group dance", False),
              ("celebrate", "Celebration", False), ("photo", "Group photo", False), ("toy", "Shared toy", False))


def _list(selection_mode=QListWidget.SelectionMode.SingleSelection, height: int = 110) -> QListWidget:
    w = QListWidget()
    w.setSelectionMode(selection_mode)
    w.setMaximumHeight(height)
    return w


def _selected_id(lst: QListWidget) -> str | None:
    item = lst.currentItem()
    return item.data(Qt.ItemDataRole.UserRole) if item else None


def show_online_window(app) -> None:
    ctl = app.ensure_mp()
    if ctl.window is None:
        ctl.window = MultiplayerWindow(ctl)
    ctl.window.refresh()
    ctl.window.show()
    ctl.window.raise_()
    ctl.window.activateWindow()


class MultiplayerWindow(QWidget):
    def __init__(self, ctl):
        super().__init__(None, Qt.WindowType.Window)
        self.ctl = ctl
        self.app = ctl.app
        self.setWindowTitle("TigerPet Online")
        self.setWindowIcon(self.app.icon)
        self.setMinimumWidth(430)
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.status = QLabel()
        self.status.setStyleSheet("font-weight: bold;")
        self.toggle = QPushButton("Disconnect")
        self.toggle.clicked.connect(self._toggle_connection)
        top.addWidget(self.status, 1)
        top.addWidget(self.toggle)
        root.addLayout(top)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        root.addWidget(self.banner)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        self._build_friends()
        self._build_rooms()
        self._build_activities()
        self._build_games()
        self._build_settings()
        self.log_line = QLabel()
        self.log_line.setWordWrap(True)
        root.addWidget(self.log_line)
        ctl.listen(self._on_event)
        self._pending = False
        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._update_status)
        self.tick.start()
        self.refresh()

    # ------------------------------------------------------------------ events
    def _on_event(self, name: str, payload) -> None:
        if name == "toast":
            self.log_line.setText(str(payload))
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._deferred)

    def _deferred(self) -> None:
        self._pending = False
        self.refresh()

    def _toggle_connection(self) -> None:
        ctl = self.ctl
        if ctl.status in ("online", "connecting", "reconnecting"):
            ctl.disconnect()
        else:
            self.start_connect()
        self.refresh()

    def start_connect(self) -> None:
        ctl = self.ctl
        result = ctl.connect()
        if result == "no_account":
            ctl.create_account(self.key_edit.text().strip() or None)
        elif result:
            self.banner.setText(result)

    # ------------------------------------------------------------------ friends
    def _build_friends(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.my_code = QLabel()
        self.my_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.ctl.state.you.get("code", "")))
        row.addWidget(self.my_code, 1)
        row.addWidget(copy)
        lay.addLayout(row)
        add = QHBoxLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("Friend code, e.g. ABCD-2346")
        self.code_edit.setMaxLength(9)
        btn = QPushButton("Send request")
        btn.clicked.connect(self._friend_request)
        add.addWidget(self.code_edit, 1)
        add.addWidget(btn)
        lay.addLayout(add)
        lay.addWidget(QLabel("Requests"))
        self.incoming = _list(height=70)
        lay.addWidget(self.incoming)
        rrow = QHBoxLayout()
        for label, kind in (("Accept", "friend_accept"), ("Decline", "friend_decline")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=kind: self._send_user(k, self.incoming))
            rrow.addWidget(b)
        lay.addLayout(rrow)
        lay.addWidget(QLabel("Friends"))
        self.friends = _list(height=150)
        lay.addWidget(self.friends)
        grid = QGridLayout()
        actions = (("Invite to my room", self._invite_room), ("Ask to visit them", self._ask_visit),
                   ("Invite to my desktop", self._invite_visit), ("Mute", lambda: self._send_user("mute", self.friends)),
                   ("Block", self._block), ("Remove", self._remove))
        for i, (label, fn) in enumerate(actions):
            b = QPushButton(label)
            b.clicked.connect(fn)
            grid.addWidget(b, i // 3, i % 3)
        lay.addLayout(grid)
        say = QHBoxLayout()
        self.say_edit = QLineEdit()
        self.say_edit.setMaxLength(MAX_TEXT)
        self.say_edit.setPlaceholderText("Short message to the selected friend")
        sb = QPushButton("Send")
        sb.clicked.connect(self._say)
        self.say_edit.returnPressed.connect(self._say)
        say.addWidget(self.say_edit, 1)
        say.addWidget(sb)
        lay.addLayout(say)
        self.tabs.addTab(w, "Friends")

    def _friend_request(self) -> None:
        code = self.code_edit.text().strip().upper()
        if code:
            self.ctl.send({"t": "friend_request", "code": code})
            self.code_edit.clear()

    def _send_user(self, kind: str, lst: QListWidget) -> None:
        uid = _selected_id(lst)
        if uid:
            self.ctl.send({"t": kind, "user": uid})

    def _invite_room(self) -> None:
        self._send_user("invite", self.friends)

    def _ask_visit(self) -> None:
        self._send_user("visit_request", self.friends)

    def _invite_visit(self) -> None:
        uid = _selected_id(self.friends)
        if uid:
            # "send your pet to my desktop" -> I host a visit room; the friend's pet comes over
            self.ctl.send({"t": "visit_invite", "user": uid})

    def _block(self) -> None:
        uid = _selected_id(self.friends)
        if uid and QMessageBox.question(self, "Block", "Block this player? They will be removed from your friends "
                                                      "and can no longer reach you.") == QMessageBox.StandardButton.Yes:
            self.ctl.send({"t": "block", "user": uid})

    def _remove(self) -> None:
        uid = _selected_id(self.friends)
        if uid and QMessageBox.question(self, "Remove friend", "Remove this friend?") == QMessageBox.StandardButton.Yes:
            self.ctl.send({"t": "friend_remove", "user": uid})

    def _say(self) -> None:
        uid, text = _selected_id(self.friends), self.say_edit.text().strip()
        if uid and text:
            self.ctl.send({"t": "say", "to": uid, "text": text})
            self.ctl.state.chat.append({"from": self.ctl.state.you.get("id"), "name": "You", "text": text, "mine": True})
            self.say_edit.clear()
            self.log_line.setText(f"You: {text}")

    # -------------------------------------------------------------------- rooms
    def _build_rooms(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Invitations"))
        self.invites = _list(height=80)
        lay.addWidget(self.invites)
        irow = QHBoxLayout()
        for label, accept in (("Accept", True), ("Reject", False)):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=accept: self._reply(a))
            irow.addWidget(b)
        lay.addLayout(irow)
        self.room_box = QGroupBox("Not in a room")
        rb = QVBoxLayout(self.room_box)
        self.room_info = QLabel()
        self.room_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rb.addWidget(self.room_info)
        self.members = _list(height=130)
        rb.addWidget(self.members)
        host = QHBoxLayout()
        self.access = QComboBox()
        for a in ACCESS_MODES:
            self.access.addItem({"invite": "Invite only", "friends": "My friends", "code": "Anyone with the code"}[a], a)
        self.access.activated.connect(lambda _i: self.ctl.send({"t": "room_settings", "access": self.access.currentData()}))
        self.kick = QPushButton("Remove")
        self.kick.clicked.connect(lambda: self._send_user("room_kick", self.members))
        self.transfer = QPushButton("Make host")
        self.transfer.clicked.connect(lambda: self._send_user("room_transfer", self.members))
        host.addWidget(self.access, 1)
        host.addWidget(self.kick)
        host.addWidget(self.transfer)
        rb.addLayout(host)
        leave = QHBoxLayout()
        self.leave_btn = QPushButton("Leave room")
        self.leave_btn.clicked.connect(lambda: self.ctl.send({"t": "room_leave"}))
        self.close_btn = QPushButton("Close room")
        self.close_btn.clicked.connect(lambda: self.ctl.send({"t": "room_close"}))
        self.home_btn = QPushButton("Return home")
        self.home_btn.clicked.connect(self.ctl.return_home)
        leave.addWidget(self.leave_btn)
        leave.addWidget(self.close_btn)
        leave.addWidget(self.home_btn)
        rb.addLayout(leave)
        lay.addWidget(self.room_box)
        create = QGroupBox("Start or join")
        cl = QGridLayout(create)
        self.room_name = QLineEdit()
        self.room_name.setPlaceholderText("Room name (optional)")
        self.room_name.setMaxLength(24)
        self.create_access = QComboBox()
        for a in ACCESS_MODES:
            self.create_access.addItem({"invite": "Invite only", "friends": "My friends", "code": "Anyone with the code"}[a], a)
        self.create_access.setCurrentIndex(ACCESS_MODES.index("friends"))
        cb = QPushButton("Create room")
        cb.clicked.connect(lambda: self.ctl.send({"t": "room_create", "name": self.room_name.text().strip(),
                                                  "access": self.create_access.currentData()}))
        self.join_code = QLineEdit()
        self.join_code.setPlaceholderText("Room code")
        self.join_code.setMaxLength(6)
        jb = QPushButton("Join")
        jb.clicked.connect(lambda: self.ctl.send({"t": "room_join", "code": self.join_code.text().strip().upper()}))
        cl.addWidget(self.room_name, 0, 0)
        cl.addWidget(self.create_access, 0, 1)
        cl.addWidget(cb, 0, 2)
        cl.addWidget(self.join_code, 1, 0, 1, 2)
        cl.addWidget(jb, 1, 2)
        lay.addWidget(create)
        lay.addStretch(1)
        self.tabs.addTab(w, "Rooms")

    def _reply(self, accept: bool) -> None:
        iid = _selected_id(self.invites)
        if iid:
            self.ctl.reply_invite(iid, accept)

    # --------------------------------------------------------------- activities
    def _build_activities(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("Shared activities (in a room)")
        grid = QGridLayout(box)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 60)
        self.minutes.setValue(25)
        self.minutes.setSuffix(" min")
        grid.addWidget(QLabel("Length for timers:"), 0, 0)
        grid.addWidget(self.minutes, 0, 1)
        self.activity_buttons = []
        for i, (kind, label, timed) in enumerate(ACTIVITIES):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=kind, t=timed: self._start_activity(k, t))
            grid.addWidget(b, 1 + i // 2, i % 2)
            self.activity_buttons.append(b)
        cancel = QPushButton("Stop activity")
        cancel.clicked.connect(lambda: self.ctl.send({"t": "activity", "op": "cancel"}))
        grid.addWidget(cancel, 5, 0, 1, 2)
        lay.addWidget(box)
        em = QGroupBox("Emotes")
        eg = QGridLayout(em)
        for i, name in enumerate(EMOTES):
            b = QPushButton(name.capitalize())
            b.clicked.connect(lambda _=False, n=name: self._emote(n))
            eg.addWidget(b, i // 4, i % 4)
        lay.addWidget(em)
        gb = QGroupBox("Gifts (free, just for fun)")
        gl = QHBoxLayout(gb)
        self.gift_to = QComboBox()
        self.gift_item = QComboBox()
        for it in GIFT_ITEMS:
            self.gift_item.addItem(it.replace("_", " ").capitalize(), it)
        send = QPushButton("Give")
        send.clicked.connect(self._gift)
        gl.addWidget(self.gift_to, 1)
        gl.addWidget(self.gift_item)
        gl.addWidget(send)
        lay.addWidget(gb)
        self.scene_log = QPlainTextEdit()
        self.scene_log.setReadOnly(True)
        self.scene_log.setMaximumHeight(80)
        lay.addWidget(self.scene_log)
        lay.addStretch(1)
        self.tabs.addTab(w, "Activities")

    def _start_activity(self, kind: str, timed: bool) -> None:
        msg = {"t": "activity", "op": "start", "kind": kind}
        if timed:
            msg["minutes"] = self.minutes.value()
        self.ctl.send(msg)

    def _emote(self, name: str) -> None:
        self.ctl.send({"t": "emote", "name": name})
        me = self.ctl.state.you.get("id")
        self.ctl.state.emotes[me] = (name, self.ctl.now() + 2.5)

    def _gift(self) -> None:
        uid = self.gift_to.currentData()
        if uid:
            self.ctl.send({"t": "gift", "to": uid, "item": self.gift_item.currentData()})

    # -------------------------------------------------------------------- games
    def _build_games(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Pick a game for everyone in your room. Games need two or more pets "
                             "(the treasure hunt works with one)."))
        self.game_buttons = []
        for kind, title, blurb in GAMES:
            b = QPushButton(f"{title} – {blurb}")
            b.setStyleSheet("text-align: left; padding: 6px;")
            b.clicked.connect(lambda _=False, k=kind: self.ctl.send({"t": "activity", "op": "start", "kind": k}))
            lay.addWidget(b)
            self.game_buttons.append(b)
        self.auto_play = QCheckBox("Let my pet play automatically")
        self.auto_play.toggled.connect(lambda on: self._apply(mp_auto_play=on))
        lay.addWidget(self.auto_play)
        stop = QPushButton("Stop the current game")
        stop.clicked.connect(lambda: self.ctl.send({"t": "activity", "op": "cancel"}))
        lay.addWidget(stop)
        lay.addStretch(1)
        self.tabs.addTab(w, "Games")

    # ----------------------------------------------------------------- settings
    def _build_settings(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.enable = QCheckBox("Turn on online play")
        self.enable.toggled.connect(self._enable_toggled)
        lay.addWidget(self.enable)
        info = QLabel("Online play is optional. When it is on, your pet's name, animal, position and "
                      "what it is doing are shared with the friends in your rooms through the server below. "
                      "Nothing from your screen, files or keyboard is ever sent, and other pets cannot control "
                      "your computer. Everything works offline without it.")
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://tigerpet.example.com")
        self.server_edit.editingFinished.connect(lambda: self._apply(mp_server=self.server_edit.text().strip()))
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("only if the server asks for one")
        self.insecure = QCheckBox("Allow an unencrypted (http) server on the internet – not recommended")
        self.insecure.toggled.connect(lambda on: self._apply(mp_allow_insecure=on))
        self.social = QCheckBox("Let my pet greet and play with other pets by itself")
        self.social.toggled.connect(lambda on: self._apply(mp_social=on))
        self.invites_policy = QComboBox()
        self.invites_policy.addItem("Friends may invite me", "friends")
        self.invites_policy.addItem("Nobody may invite me", "nobody")
        self.invites_policy.activated.connect(lambda _i: self._apply(mp_invites=self.invites_policy.currentData()))
        self.visits_policy = QComboBox()
        self.visits_policy.addItem("Ask me before a pet visits", "ask")
        self.visits_policy.addItem("Never allow visits", "nobody")
        self.visits_policy.activated.connect(lambda _i: self._apply(mp_visits=self.visits_policy.currentData()))
        form.addRow("Server", self.server_edit)
        form.addRow("Registration key", self.key_edit)
        form.addRow(self.insecure)
        form.addRow(self.social)
        form.addRow("Invitations", self.invites_policy)
        form.addRow("Desktop visits", self.visits_policy)
        lay.addLayout(form)
        self.blocked = _list(height=70)
        lay.addWidget(QLabel("Blocked and muted players"))
        lay.addWidget(self.blocked)
        ub = QPushButton("Unblock / unmute selected")
        ub.clicked.connect(self._unblock)
        lay.addWidget(ub)
        self.stats = QLabel()
        lay.addWidget(self.stats)
        delete = QPushButton("Delete my online account and data…")
        delete.clicked.connect(self._delete_account)
        lay.addWidget(delete)
        lay.addStretch(1)
        self.tabs.addTab(w, "Settings")

    def _apply(self, **changes) -> None:
        self.app.apply_settings(replace(self.app.settings, **changes))
        self.refresh()

    def _enable_toggled(self, on: bool) -> None:
        if on == self.app.settings.mp_enabled:
            return
        self._apply(mp_enabled=on, mp_server=self.server_edit.text().strip() or self.app.settings.mp_server)
        if on:
            self.start_connect()
        else:
            self.ctl.disconnect()
        self.refresh()

    def _unblock(self) -> None:
        item = self.blocked.currentItem()
        if item:
            kind, uid = item.data(Qt.ItemDataRole.UserRole)
            self.ctl.send({"t": kind, "user": uid})

    def _delete_account(self) -> None:
        if QMessageBox.question(self, "Delete online account",
                                "This removes your online account, friendships and stored data from the server "
                                "and from this computer. Your offline pet is not affected. Continue?"
                                ) == QMessageBox.StandardButton.Yes:
            self.ctl.delete_account()
            self.refresh()

    # ------------------------------------------------------------------ refresh
    def _update_status(self) -> None:
        self.status.setText(self.ctl.status_text())
        busy = self.ctl.status in ("online", "connecting", "reconnecting")
        self.toggle.setText("Disconnect" if busy else "Connect")
        self.toggle.setEnabled(self.app.settings.mp_enabled)
        c = self.ctl.client
        if c is not None:
            self.stats.setText(f"Sent {c.bytes_out / 1024:.1f} KB, received {c.bytes_in / 1024:.1f} KB"
                               + (f" · {c.latency_ms:.0f} ms" if c.latency_ms is not None else ""))
        else:
            self.stats.setText("")

    def refresh(self) -> None:
        ctl, st, s = self.ctl, self.ctl.state, self.app.settings
        self._update_status()
        online = ctl.status == "online"
        for i in range(4):
            self.tabs.setTabEnabled(i, online)
        if not s.mp_enabled:
            self.banner.setText("Online play is off. TigerPet works fully offline; turn it on in Settings when you want to play with friends.")
            self.tabs.setCurrentIndex(4)
        elif ctl.status == "error":
            self.banner.setText(f"Could not connect: {ctl.detail}. Your pet keeps working offline.")
        elif ctl.status == "reconnecting":
            self.banner.setText("Connection lost. Your pet keeps working while TigerPet reconnects.")
        else:
            self.banner.setText("")
        for widget, value in ((self.enable, s.mp_enabled), (self.insecure, s.mp_allow_insecure),
                              (self.social, s.mp_social), (self.auto_play, s.mp_auto_play)):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        if not self.server_edit.hasFocus():
            self.server_edit.setText(s.mp_server)
        for combo, value in ((self.invites_policy, s.mp_invites), (self.visits_policy, s.mp_visits)):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self.my_code.setText(f"Your friend code: <b>{st.you.get('code', '—')}</b>")
        self._fill_friends(st)
        self._fill_rooms(st)
        self._fill_blocked(st)
        self.scene_log.setPlainText("\n".join(
            f"{', '.join(st.pet_name_of(u) for u in sc.get('users', []))}: {sc.get('kind', '').replace('_', ' ')}"
            for sc in st.scenes[-6:]))

    def _keep_selection(self, lst: QListWidget, build) -> None:
        keep = _selected_id(lst) if lst is not self.blocked else None
        lst.clear()
        build()
        if keep:
            for i in range(lst.count()):
                if lst.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                    lst.setCurrentRow(i)

    @staticmethod
    def _add(lst: QListWidget, text: str, data) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        lst.addItem(item)

    def _fill_friends(self, st) -> None:
        def build_in():
            for r in st.incoming:
                self._add(self.incoming, f"{r['name']} wants to be friends", r["id"])
        self._keep_selection(self.incoming, build_in)

        def build_friends():
            for f in st.friends:
                state = "in a room" if f.get("room") else "online" if f.get("online") else "offline"
                self._add(self.friends, f"{f['name']} · {level_name(f['level'])} · {state}", f["id"])
        self._keep_selection(self.friends, build_friends)
        self.gift_to.clear()
        for m in st.other_members():
            self.gift_to.addItem(m["pet"], m["id"])

    def _fill_rooms(self, st) -> None:
        now = self.ctl.now()

        def build_inv():
            for iid, inv in st.invites.items():
                left = max(0, int(inv.get("expires", now) - now))
                self._add(self.invites, f"{self.ctl._invite_text(inv)} ({left} s)", iid)
        self._keep_selection(self.invites, build_inv)
        room = st.room
        in_room, is_host = room is not None, st.is_host
        self.room_box.setTitle(room["name"] if in_room else "Not in a room")
        if in_room:
            kind = "Visit" if room["kind"] == "visit" else "Room"
            self.room_info.setText(f"{kind} code: <b>{room['code']}</b> · {len(room['members'])}/{room['max']} pets")
            self.access.setCurrentIndex(max(0, self.access.findData(room["access"])))
        else:
            self.room_info.setText("Create a room, join with a code, or accept an invitation.")

        def build_members():
            for m in (room or {}).get("members", []):
                tag = {"host": " (host)", "visitor": " (visiting)"}.get(m["role"], "")
                state = "" if m["connected"] else " – reconnecting"
                self._add(self.members, f"{m['pet']}{tag}{state}", m["id"])
        self._keep_selection(self.members, build_members)
        visit = in_room and room["kind"] == "visit"
        for w, on in ((self.access, is_host and not visit), (self.kick, is_host), (self.transfer, is_host and not visit),
                      (self.close_btn, is_host), (self.leave_btn, in_room and not is_host),
                      (self.home_btn, visit)):
            w.setEnabled(bool(on))
        for b in self.activity_buttons + self.game_buttons:
            b.setEnabled(in_room)

    def _fill_blocked(self, st) -> None:
        self.blocked.clear()
        for b in st.blocked:
            self._add(self.blocked, f"{b['name']} (blocked)", ("unblock", b["id"]))
        for m in st.muted:
            self._add(self.blocked, f"{m['name']} (muted)", ("unmute", m["id"]))

    def closeEvent(self, event) -> None:
        event.accept()
