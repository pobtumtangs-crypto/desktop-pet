"""macOS adapter (Intel and Apple Silicon).

* Launch at startup: a per-user LaunchAgent plist in
  ``~/Library/LaunchAgents`` (no admin rights, removable at any time).
* Fullscreen detection is not implemented in V1 (it needs the Quartz
  window list); the setting is shown as unsupported.
* There is no X11-style input mask. The party band (stage.py) ignores the
  mouse except while the pointer is over a friend's pet, because clicks on
  its see-through parts are not reliably passed to the apps below.
"""

from __future__ import annotations

import plistlib
from pathlib import Path

from tigerpet.platforms.base import PlatformAdapter, launch_command

LABEL = "io.github.tigerpet.desktoppet"


class MacAdapter(PlatformAdapter):
    name = "macos"

    def __init__(self, qt_platform: str = "cocoa", home: Path | None = None):
        super().__init__(qt_platform)
        self.home = home or Path.home()

    @property
    def plist_path(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    def autostart_supported(self) -> bool:
        return True

    def autostart_enabled(self) -> bool:
        return self.plist_path.exists()

    def set_autostart(self, enabled: bool) -> None:
        if not enabled:
            self.plist_path.unlink(missing_ok=True)
            return
        self.plist_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "Label": LABEL,
            "ProgramArguments": launch_command(),
            "RunAtLoad": True,
            "ProcessType": "Interactive",
        }
        with open(self.plist_path, "wb") as fh:
            plistlib.dump(data, fh)

    def notes(self) -> list[str]:
        return ["Hiding during fullscreen apps is not available on macOS in this version."]
