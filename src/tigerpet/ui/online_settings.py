"""The small ⚙ Settings dialog of the Online window, and the fold-open Section used by both.

Privacy choices, blocked and muted people, "Delete my online data", and, folded away under
Advanced, "Connect to a server address" for people who run a real TigerPet server.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)


class Section(QWidget):
    """A heading that folds its body open and shut. Folded by default."""

    def __init__(self, title: str, body: QWidget, parent=None):
        super().__init__(parent)
        self.title = title
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setAutoRaise(True)
        self.button.setArrowType(Qt.ArrowType.RightArrow)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setStyleSheet("QToolButton { font-weight: bold; border: none; }")
        self.button.toggled.connect(self._toggled)
        self.body = body
        body.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.button)
        lay.addWidget(body)

    @property
    def expanded(self) -> bool:
        return self.button.isChecked()

    def set_badge(self, count: int) -> None:
        text = f"{self.title} ({count})" if count else self.title
        if self.button.text() != text:
            self.button.setText(text)

    def _toggled(self, on: bool) -> None:
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.body.setVisible(on)
        top = self.window()
        if top is not None and top is not self:
            fit = getattr(top, "fit", None)
            fit() if fit else top.adjustSize()


class OnlineSettingsDialog(QDialog):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.app = ctl.app
        self.setWindowTitle("Online settings")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)

        self.social = QCheckBox("Let my pet play with other pets by itself")
        self.social.toggled.connect(lambda on: self._apply(mp_social=on))
        root.addWidget(self.social)
        form = QFormLayout()
        self.invites_policy = QComboBox()
        self.invites_policy.addItem("Friends may invite me", "friends")
        self.invites_policy.addItem("Nobody may invite me", "nobody")
        self.invites_policy.activated.connect(lambda _i: self._apply(mp_invites=self.invites_policy.currentData()))
        self.visits_policy = QComboBox()
        self.visits_policy.addItem("Ask me first", "ask")
        self.visits_policy.addItem("Never", "nobody")
        self.visits_policy.activated.connect(lambda _i: self._apply(mp_visits=self.visits_policy.currentData()))
        form.addRow("Invitations", self.invites_policy)
        form.addRow("Pets visiting my desktop", self.visits_policy)
        root.addLayout(form)
        privacy = QLabel("Only your name, your pet's animal and what it is doing are shared with the people in "
                         "your playdate. Nothing from your screen, files or keyboard is ever shared.")
        privacy.setWordWrap(True)
        privacy.setStyleSheet("font-size: 11px;")
        root.addWidget(privacy)

        self.blocked_label = QLabel("Blocked and muted")
        root.addWidget(self.blocked_label)
        self.blocked = QListWidget()
        self.blocked.setMaximumHeight(70)
        root.addWidget(self.blocked)
        self.unblock_btn = QPushButton("Unblock / unmute")
        self.unblock_btn.clicked.connect(self._unblock)
        root.addWidget(self.unblock_btn)

        self.delete_btn = QPushButton("Delete my online data…")
        self.delete_btn.clicked.connect(self._delete)
        root.addWidget(self.delete_btn)

        adv = QWidget()
        al = QVBoxLayout(adv)
        al.setContentsMargins(16, 0, 0, 0)
        note = QLabel("Connect to a server address – only for people who run their own TigerPet server "
                      "(see DEPLOYMENT.md). Playdates do not need this.")
        note.setWordWrap(True)
        al.addWidget(note)
        aform = QFormLayout()
        self.server_edit = QLineEdit()
        self.server_edit.setPlaceholderText("https://tigerpet.example.com")
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("only if the server asks for one")
        aform.addRow("Server", self.server_edit)
        aform.addRow("Key", self.key_edit)
        al.addLayout(aform)
        self.insecure = QCheckBox("Allow an unencrypted (http) server on the internet – not recommended")
        self.insecure.toggled.connect(lambda on: self._apply(mp_allow_insecure=on))
        al.addWidget(self.insecure)
        row = QHBoxLayout()
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self._connect)
        self.adv_status = QLabel()
        self.adv_status.setTextFormat(Qt.TextFormat.PlainText)
        self.adv_status.setWordWrap(True)
        self.adv_status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row.addWidget(self.adv_status, 1)
        row.addWidget(self.connect_btn)
        al.addLayout(row)
        self.advanced = Section("Advanced", adv)
        root.addWidget(self.advanced)
        root.addStretch(1)
        ctl.listen(self._on_event)
        self.refresh()

    # ------------------------------------------------------------------ actions
    def _apply(self, **changes) -> None:
        self.app.apply_settings(replace(self.app.settings, **changes))

    def _server_session(self) -> bool:
        return not self.ctl.playdate and self.ctl.status in ("online", "connecting", "reconnecting")

    def _connect(self) -> None:
        ctl = self.ctl
        if self._server_session():
            ctl.disconnect()
            self._apply(mp_enabled=False)
            self.refresh()
            return
        if ctl.playdate or ctl.hosting is not None:
            self.adv_status.setText("Leave the playdate first.")
            return
        self._apply(mp_server=self.server_edit.text().strip(), mp_enabled=True)
        from tigerpet.ui.mp_window import friendly_error
        result = ctl.connect()
        if result == "no_account":
            result = ctl.create_account(self.key_edit.text().strip() or None)
        if result:
            self.adv_status.setText(friendly_error(result))
        self.refresh()

    def _unblock(self) -> None:
        item = self.blocked.currentItem()
        if item:
            kind, uid = item.data(Qt.ItemDataRole.UserRole)
            self.ctl.send({"t": kind, "user": uid})

    def _delete(self) -> None:
        if QMessageBox.question(self, "Delete my online data",
                                "This ends any playdate, removes your online name, friends and the playdates "
                                "this computer remembers, and deletes your account on the server you are "
                                "connected to. Your pet itself is not affected. Continue?"
                                ) == QMessageBox.StandardButton.Yes:
            self.ctl.delete_online_data()
            self.adv_status.setText("Your online data was deleted.")
            self.refresh()

    # ------------------------------------------------------------------ refresh
    def _on_event(self, name: str, payload) -> None:
        if self.isVisible() and name in ("status", "friends", "welcome", "register_failed"):
            self.refresh()

    def refresh(self) -> None:
        s, st = self.app.settings, self.ctl.state
        for box, value in ((self.social, s.mp_social), (self.insecure, s.mp_allow_insecure)):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        for combo, value in ((self.invites_policy, s.mp_invites), (self.visits_policy, s.mp_visits)):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        if not self.server_edit.hasFocus():
            self.server_edit.setText(s.mp_server)
        self.blocked.clear()
        for b in st.blocked:
            self._add(f"{b['name']} (blocked)", ("unblock", b["id"]))
        for m in st.muted:
            self._add(f"{m['name']} (muted)", ("unmute", m["id"]))
        has = self.blocked.count() > 0
        for w in (self.blocked_label, self.blocked, self.unblock_btn):
            w.setVisible(has)
        session = self._server_session()
        self.connect_btn.setText("Disconnect" if session else "Connect")
        if session:
            from tigerpet.ui.mp_window import status_words
            self.adv_status.setText(status_words(self.ctl))

    def _add(self, text: str, data) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        self.blocked.addItem(item)
