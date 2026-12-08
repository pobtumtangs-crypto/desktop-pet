"""Common interface for operating-system specific features.

Each adapter answers capability questions honestly so the UI can disable
what will not work (for example window positioning on native Wayland).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def launch_command() -> list[str]:
    """Command that starts TigerPet again (used for "launch at startup")."""
    if getattr(sys, "frozen", False):  # PyInstaller build
        return [sys.executable]
    exe = sys.executable
    if sys.platform.startswith("win"):
        # pythonw.exe avoids flashing a console window at login
        candidate = Path(exe).with_name("pythonw.exe")
        if candidate.exists():
            exe = str(candidate)
    return [exe, "-m", "tigerpet"]


class PlatformAdapter:
    name = "generic"

    def __init__(self, qt_platform: str = ""):
        self.qt_platform = qt_platform  # QGuiApplication.platformName()

    # --- window system capabilities -------------------------------------
    def can_position_windows(self) -> bool:
        return True

    def has_global_cursor(self) -> bool:
        return True

    def needs_input_mask(self) -> bool:
        """True when clicks on transparent pixels must be released with a mask."""
        return False

    # --- fullscreen detection ---------------------------------------------
    def fullscreen_supported(self) -> bool:
        return False

    def fullscreen_app_active(self) -> bool | None:
        """True/False, or None when it cannot be detected on this system."""
        return None

    # --- launch at login ----------------------------------------------------
    def autostart_supported(self) -> bool:
        return False

    def autostart_enabled(self) -> bool:
        return False

    def set_autostart(self, enabled: bool) -> None:
        raise NotImplementedError("launch at startup is not supported here")

    # --- diagnostics ----------------------------------------------------------
    def notes(self) -> list[str]:
        return []

    def describe(self) -> dict:
        return {
            "adapter": self.name,
            "qt_platform": self.qt_platform,
            "positioning": self.can_position_windows(),
            "global_cursor": self.has_global_cursor(),
            "input_mask": self.needs_input_mask(),
            "fullscreen_detection": self.fullscreen_supported(),
            "autostart": self.autostart_supported(),
            "notes": self.notes(),
        }


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")
