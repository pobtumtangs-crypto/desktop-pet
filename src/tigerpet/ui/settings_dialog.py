"""The Settings window."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QLineEdit, QSpinBox, QVBoxLayout)

from tigerpet.config import ACTIVITY_LEVELS, NAME_MAX, SIZES, Settings, clean_name
from tigerpet.platforms.base import PlatformAdapter


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, adapter: PlatformAdapter, can_move: bool, parent=None,
                 skins: list[tuple[str, str]] | None = None):
        super().__init__(parent)
        self.setWindowTitle("TigerPet Settings")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.original = settings
        form = QFormLayout()

        self.name = QLineEdit(settings.name)
        self.name.setMaxLength(NAME_MAX)
        form.addRow("Name", self.name)

        self.skin = QComboBox()
        for skin_id, skin_name in skins or [(settings.skin, settings.skin)]:
            self.skin.addItem(skin_name, skin_id)
        self.skin.setCurrentIndex(max(0, self.skin.findData(settings.skin)))
        form.addRow("Animal", self.skin)

        self.size = QComboBox()
        for s in SIZES:
            self.size.addItem(f"{s} px", s)
        self.size.setCurrentIndex(SIZES.index(settings.size))
        form.addRow("Size", self.size)

        self.activity = QComboBox()
        for level in ACTIVITY_LEVELS:
            self.activity.addItem(level.capitalize(), level)
        self.activity.setCurrentIndex(ACTIVITY_LEVELS.index(settings.activity))
        form.addRow("Activity", self.activity)

        def check(text, value, enabled=True, why=""):
            box = QCheckBox(text)
            box.setChecked(value)
            box.setEnabled(enabled)
            if not enabled and why:
                box.setToolTip(why)
                box.setText(f"{text} (not available: {why})")
            form.addRow(box)
            return box

        stationary = "the window cannot be positioned on this desktop"
        self.movement = check("Walk around the screen", settings.movement, can_move, stationary)
        self.chasing = check("Sometimes chase the mouse cursor", settings.cursor_chasing,
                             can_move and adapter.has_global_cursor(), stationary)
        self.on_top = check("Always on top", settings.always_on_top)
        self.sleep = check("Fall asleep when I'm away", settings.sleep_when_inactive,
                           adapter.has_global_cursor(), "the cursor cannot be read here")
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 120)
        self.minutes.setSuffix(" min")
        self.minutes.setValue(settings.inactivity_minutes)
        form.addRow("Away after", self.minutes)
        self.fullscreen = check("Hide while a fullscreen app is focused", settings.hide_in_fullscreen,
                                adapter.fullscreen_supported(), "not supported on this system")
        self.startup = check("Launch at startup", settings.launch_at_startup,
                             adapter.autostart_supported(), "not supported on this system")

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        notes = adapter.notes()
        if notes:
            label = QLabel("\n".join(notes))
            label.setWordWrap(True)
            label.setStyleSheet("color: gray;")
            layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_settings(self) -> Settings:
        return replace(
            self.original,
            name=clean_name(self.name.text()) or self.original.name,
            skin=self.skin.currentData() or self.original.skin,
            size=self.size.currentData(),
            activity=self.activity.currentData(),
            movement=self.movement.isChecked(),
            cursor_chasing=self.chasing.isChecked(),
            always_on_top=self.on_top.isChecked(),
            sleep_when_inactive=self.sleep.isChecked(),
            inactivity_minutes=self.minutes.value(),
            hide_in_fullscreen=self.fullscreen.isChecked(),
            launch_at_startup=self.startup.isChecked(),
        )
