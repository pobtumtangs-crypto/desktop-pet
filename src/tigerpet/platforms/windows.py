"""Windows 10/11 adapter.

* Launch at startup: a per-user value under
  ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` (no admin rights).
* Fullscreen detection: ``SHQueryUserNotificationState`` - the documented
  shell API that reports when a full-screen app, game or presentation runs.
* Clicks on fully transparent pixels already pass through layered windows,
  so no input mask is needed.
"""

from __future__ import annotations

import subprocess

from tigerpet.platforms.base import PlatformAdapter, launch_command

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "TigerPet"

# QUERY_USER_NOTIFICATION_STATE values that mean "something is fullscreen"
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4


class RunKey:
    """Thin wrapper around the registry Run key (replaceable in tests)."""

    def __init__(self, value_name: str = VALUE_NAME):
        self.value_name = value_name

    def get(self) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return winreg.QueryValueEx(key, self.value_name)[0]
        except OSError:
            return None

    def set(self, command: str) -> None:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, command)

    def delete(self) -> None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, self.value_name)
        except OSError:
            pass


def query_notification_state() -> int | None:
    try:
        import ctypes
        state = ctypes.c_int(0)
        hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        return state.value if hr == 0 else None
    except Exception:
        return None


class WindowsAdapter(PlatformAdapter):
    name = "windows"

    def __init__(self, qt_platform: str = "windows", run_key: RunKey | None = None,
                 notification_state=query_notification_state):
        super().__init__(qt_platform)
        self.run_key = run_key or RunKey()
        self._notification_state = notification_state

    def fullscreen_supported(self) -> bool:
        return True

    def fullscreen_app_active(self) -> bool | None:
        state = self._notification_state()
        if state is None:
            return None
        return state in (QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE)

    def autostart_supported(self) -> bool:
        return True

    def command_line(self) -> str:
        return subprocess.list2cmdline(launch_command())

    def autostart_enabled(self) -> bool:
        return self.run_key.get() is not None

    def set_autostart(self, enabled: bool) -> None:
        if enabled:
            self.run_key.set(self.command_line())
        else:
            self.run_key.delete()
