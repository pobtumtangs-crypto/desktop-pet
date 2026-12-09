"""Platform adapters, tested with fakes so they run on any OS."""

import plistlib
import sys

import pytest

from tigerpet.platforms import get_adapter
from tigerpet.platforms.base import PlatformAdapter, launch_command
from tigerpet.platforms.linux import LinuxAdapter, choose_qt_platform, desktop_exec
from tigerpet.platforms.macos import MacAdapter
from tigerpet.platforms.windows import WindowsAdapter


def test_adapter_selection():
    assert get_adapter(system="win32").name == "windows"
    assert get_adapter(system="darwin").name == "macos"
    assert get_adapter(system="linux").name == "linux"
    assert type(get_adapter(system="haiku")) is PlatformAdapter


def test_generic_fallback_is_safe():
    a = PlatformAdapter()
    assert a.fullscreen_app_active() is None and not a.autostart_supported()
    with pytest.raises(NotImplementedError):
        a.set_autostart(True)
    assert a.describe()["adapter"] == "generic"


def test_launch_command_from_source():
    cmd = launch_command()
    assert cmd[1:] == ["-m", "tigerpet"]
    if sys.platform == "win32":  # pythonw.exe, so autostart does not open a console window
        assert cmd[0].lower().endswith("pythonw.exe")
    else:
        assert cmd[0] == sys.executable


def test_launch_command_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert launch_command() == [sys.executable]


# ---------------------------------------------------------------- Wayland
@pytest.mark.parametrize("env,expected", [
    ({}, {}),
    ({"DISPLAY": ":0"}, {}),
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, {"QT_QPA_PLATFORM": "xcb"}),
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":1"}, {"QT_QPA_PLATFORM": "xcb"}),
    ({"WAYLAND_DISPLAY": "wayland-0"}, {}),  # no XWayland -> native, stationary
    ({"WAYLAND_DISPLAY": "w", "DISPLAY": ":0", "TIGERPET_NATIVE_WAYLAND": "1"},
     {"QT_QPA_PLATFORM": "wayland"}),
    ({"WAYLAND_DISPLAY": "w", "DISPLAY": ":0", "QT_QPA_PLATFORM": "wayland"}, {}),  # user choice wins
])
def test_choose_qt_platform(env, expected):
    assert choose_qt_platform(env)[0] == expected


def test_native_wayland_is_stationary():
    a = LinuxAdapter("wayland", environ={"WAYLAND_DISPLAY": "w"}, fullscreen_probe=lambda: None)
    assert not a.can_position_windows() and not a.has_global_cursor()
    assert a.needs_input_mask()
    assert any("stationary" in n for n in a.notes())


def test_xwayland_notes_are_honest():
    a = LinuxAdapter("xcb", environ={"WAYLAND_DISPLAY": "w", "DISPLAY": ":0"},
                     fullscreen_probe=lambda: False)
    assert a.can_position_windows()
    assert any("XWayland" in n for n in a.notes())


# ------------------------------------------------------------ fullscreen
def test_linux_fullscreen_probe_used():
    state = {"v": False}
    a = LinuxAdapter("xcb", environ={}, fullscreen_probe=lambda: state["v"])
    assert a.fullscreen_supported() and a.fullscreen_app_active() is False
    state["v"] = True
    assert a.fullscreen_app_active() is True


def test_linux_without_probe_reports_unknown():
    a = LinuxAdapter("wayland", environ={})
    assert a.fullscreen_app_active() is None and not a.fullscreen_supported()


@pytest.mark.parametrize("state,expected", [(2, True), (3, True), (4, True), (5, False),
                                            (1, False), (None, None)])
def test_windows_fullscreen_from_notification_state(state, expected):
    a = WindowsAdapter(run_key=object(), notification_state=lambda: state)
    assert a.fullscreen_app_active() is expected


def test_macos_fullscreen_unsupported(tmp_path):
    a = MacAdapter(home=tmp_path)
    assert not a.fullscreen_supported() and a.fullscreen_app_active() is None


# --------------------------------------------------------------- autostart
def test_linux_autostart_desktop_file(tmp_path):
    a = LinuxAdapter("xcb", environ={"XDG_CONFIG_HOME": str(tmp_path)}, fullscreen_probe=lambda: False)
    assert not a.autostart_enabled()
    a.set_autostart(True)
    text = (tmp_path / "autostart" / "tigerpet.desktop").read_text()
    assert "[Desktop Entry]" in text and "-m tigerpet" in text
    assert a.autostart_enabled()
    a.set_autostart(False)
    assert not a.autostart_enabled()
    a.set_autostart(False)  # idempotent


def test_desktop_exec_quoting():
    assert desktop_exec(["/usr/bin/python3", "-m", "tigerpet"]) == "/usr/bin/python3 -m tigerpet"
    assert desktop_exec(["/home/a b/py$"]) == '"/home/a b/py\\$"'
    assert desktop_exec(["/x/100%"]) == '"/x/100%%"'


def test_macos_launch_agent(tmp_path):
    a = MacAdapter(home=tmp_path)
    a.set_autostart(True)
    data = plistlib.loads(a.plist_path.read_bytes())
    assert data["RunAtLoad"] is True and data["ProgramArguments"][-1] == "tigerpet"
    assert a.autostart_enabled()
    a.set_autostart(False)
    assert not a.plist_path.exists()


class FakeRunKey:
    def __init__(self):
        self.value = None

    def get(self):
        return self.value

    def set(self, v):
        self.value = v

    def delete(self):
        self.value = None


def test_windows_run_key():
    key = FakeRunKey()
    a = WindowsAdapter(run_key=key, notification_state=lambda: 5)
    a.set_autostart(True)
    assert "tigerpet" in key.value and a.autostart_enabled()
    a.set_autostart(False)
    assert key.value is None and not a.autostart_enabled()


def test_real_x11_probe_never_crashes():
    """On a machine with an X server this talks to it; otherwise reports None."""
    from tigerpet.platforms.linux import X11Fullscreen
    probe = X11Fullscreen()
    result = probe.active_is_fullscreen()
    assert result in (True, False, None)


# ------------------------------------------- real OS APIs (each runs on its OS)

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_real_windows_registry_and_notification_state():
    """Writes and removes a throw-away Run value (not the real TigerPet one)."""
    from tigerpet.platforms.windows import RunKey, query_notification_state
    key = RunKey("TigerPetTestSuite")
    try:
        a = WindowsAdapter(run_key=key, notification_state=lambda: 5)
        a.set_autostart(True)
        assert a.autostart_enabled() and "tigerpet" in key.get().lower()
        a.set_autostart(False)
        assert key.get() is None and not a.autostart_enabled()
    finally:
        key.delete()
    state = query_notification_state()
    assert state is None or 1 <= state <= 7


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_real_macos_launch_agent_passes_plutil(tmp_path):
    import subprocess
    a = MacAdapter(home=tmp_path)
    a.set_autostart(True)
    lint = subprocess.run(["plutil", "-lint", str(a.plist_path)], capture_output=True, text=True)
    assert lint.returncode == 0, lint.stdout + lint.stderr
