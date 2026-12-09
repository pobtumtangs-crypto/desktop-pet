"""The small control window shown during a minigame.

The panel is an ordinary focusable window (the pet and stage never take focus). It shows the
rules, the clock and the score, and has buttons plus keys for every input the game accepts:
arrow keys move, space does the main action. Players can also switch on automatic play.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

# kind -> (buttons: (label, input kind), primary action)
CONTROLS = {
    "tag": ([("Jump", "jump")], "jump"),
    "race": ([("Jump", "jump")], "jump"),
    "football": ([("Jump", "jump"), ("Kick", "kick")], "kick"),
    "hide_seek": ([], None),
    "tug": ([("Pull!", "pull")], "pull"),
    "treasure": ([("Dig", "collect")], "collect"),
}
MOVING = {"tag", "football", "treasure"}
MOVE_STEP = 70.0


class GamePanel(QWidget):
    def __init__(self, controller):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.ctl = controller
        self.kind = ""
        self.info: dict = {}
        self.setWindowTitle("TigerPet game")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QVBoxLayout(self)
        self.title = QLabel()
        f = self.title.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 2)
        self.title.setFont(f)
        self.rules = QLabel()
        self.rules.setWordWrap(True)
        self.rules.setMinimumWidth(300)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.controls_hint = QLabel()
        self.controls_hint.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addWidget(self.rules)
        lay.addWidget(self.status)
        self.grid = QGridLayout()
        lay.addLayout(self.grid)
        lay.addWidget(self.controls_hint)
        row = QHBoxLayout()
        self.auto = QCheckBox("Play automatically")
        self.auto.toggled.connect(self._auto_toggled)
        self.stop = QPushButton("Stop game")
        self.stop.clicked.connect(lambda: self.ctl.send({"t": "activity", "op": "cancel"}))
        row.addWidget(self.auto)
        row.addStretch(1)
        row.addWidget(self.stop)
        lay.addLayout(row)
        self.buttons: list[QPushButton] = []
        self.spot_buttons: list[QPushButton] = []
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(200)
        self.refresh_timer.timeout.connect(self.refresh)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)

    # --------------------------------------------------------------- life cycle
    def begin(self, payload: dict) -> None:
        self.hide_timer.stop()
        self.kind = payload["kind"]
        self.info = payload.get("info", {})
        self.title.setText(self.info.get("title", self.kind))
        self.rules.setText(self.info.get("rules", ""))
        self.controls_hint.setText(self.info.get("controls", ""))
        for b in self.buttons + self.spot_buttons:
            b.deleteLater()
        self.buttons, self.spot_buttons = [], []
        col = 0
        if self.kind in MOVING:
            for label, dx in (("◀ Left", -MOVE_STEP), ("Right ▶", MOVE_STEP)):
                b = QPushButton(label)
                b.clicked.connect(lambda _=False, dx=dx: self.move_by(dx))
                self.grid.addWidget(b, 0, col)
                self.buttons.append(b)
                col += 1
        for label, kind in CONTROLS.get(self.kind, ([], None))[0]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=kind: self.ctl.send({"t": "input", "k": k}))
            self.grid.addWidget(b, 0, col)
            self.buttons.append(b)
            col += 1
        for i, _x in enumerate(self.info.get("spots", [])):
            b = QPushButton(f"Spot {i + 1}")
            b.clicked.connect(lambda _=False, n=i: self.spot(n))
            self.grid.addWidget(b, 1 + i // 4, i % 4)
            self.spot_buttons.append(b)
        self.auto.blockSignals(True)
        self.auto.setChecked(self.ctl.settings.mp_auto_play)
        self.auto.blockSignals(False)
        self.stop.setEnabled(True)
        self.refresh_timer.start()
        self.refresh()
        self.adjustSize()

    def finish(self, payload: dict) -> None:
        self.refresh_timer.stop()
        result = payload.get("result", {})
        names = self.ctl.state.name_of
        if result.get("cancelled"):
            text = "The game was cancelled."
        elif result.get("draw"):
            text = "It's a draw!"
        elif result.get("winners"):
            text = "Winner: " + ", ".join(names(u) for u in result["winners"])
        elif result.get("winner"):
            text = f"Winner: {names(result['winner'])}"
        elif result.get("found") is not None:
            text = f"Treasure found: {result['found']}"
        else:
            text = "Game over."
        self.status.setText(text)
        self.stop.setEnabled(False)
        self.hide_timer.start(6000)

    # ------------------------------------------------------------------ actions
    def my_x(self) -> float:
        me = self.ctl.state.you.get("id")
        poses = self.ctl.state.sample(self.ctl.now())
        return poses[me].x if me in poses else 300.0

    def move_by(self, dx: float) -> None:
        self.ctl.send({"t": "input", "k": "move", "x": max(0.0, min(600.0, self.my_x() + dx))})

    def spot(self, n: int) -> None:
        g = self.ctl.state.game
        me = self.ctl.state.you.get("id")
        kind = "seek" if g.get("seeker") == me else "hide"
        self.ctl.send({"t": "input", "k": kind, "n": n})

    def _auto_toggled(self, on: bool) -> None:
        self.ctl.set_auto_play(on)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Left and self.kind in MOVING:
            self.move_by(-MOVE_STEP)
        elif key == Qt.Key.Key_Right and self.kind in MOVING:
            self.move_by(MOVE_STEP)
        elif key == Qt.Key.Key_Space:
            primary = CONTROLS.get(self.kind, ([], None))[1]
            if primary:
                self.ctl.send({"t": "input", "k": primary})
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self.refresh_timer.stop()
        super().closeEvent(event)

    # ------------------------------------------------------------------- status
    def refresh(self) -> None:
        g = self.ctl.state.game or {}
        if not g:
            return
        names = self.ctl.state.name_of
        phase = g.get("ph", "")
        left = g.get("left", 0)
        bits = []
        if phase == "countdown":
            bits.append(f"Get ready… {int(left) + 1}")
        elif phase == "play":
            bits.append(f"Time left: {int(left)} s")
        k = self.kind
        if k == "football":
            sc = g.get("sc", [0, 0])
            bits.append(f"Score {sc[0]} – {sc[1]}")
        elif k == "tag":
            bits.append(f"{names(g['c'])} is it" if g.get("c") else "")
        elif k == "race":
            bits.append(f"Finished: {len(g.get('fin', []))}")
        elif k == "hide_seek":
            me = self.ctl.state.you.get("id")
            role = "You are the seeker" if g.get("seeker") == me else "You are hiding"
            bits.append(f"{role} · stage: {g.get('stage', '')} · left to find: {g.get('left', '?')}")
        elif k == "tug":
            bits.append("Pull as fast as you can!")
        elif k == "treasure":
            me = self.ctl.state.you.get("id")
            warm = g.get("warm", {}).get(me)
            hint = "" if warm is None else ("🔥 Very hot!" if warm <= 20 else "Warm" if warm <= 60 else "Cold")
            bits.append(f"Found {g.get('found', 0)} of {g.get('total', '?')} {hint}")
        self.status.setText("   ".join(b for b in bits if b))
