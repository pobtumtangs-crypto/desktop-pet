"""Linux adapter (KDE / GNOME / others, X11 and Wayland).

* Launch at startup: an XDG autostart entry in
  ``$XDG_CONFIG_HOME/autostart/tigerpet.desktop``.
* X11: windows can be positioned freely; clicks on transparent pixels are
  released with a window shape (QWidget.setMask). Fullscreen apps are
  detected through the EWMH properties ``_NET_ACTIVE_WINDOW`` and
  ``_NET_WM_STATE_FULLSCREEN`` (read with libX11 via ctypes).
* Wayland: compositors do not let ordinary windows choose their position
  or read the global cursor. By default TigerPet therefore runs through
  XWayland (see ``choose_qt_platform``). With ``TIGERPET_NATIVE_WAYLAND=1``
  it runs natively in a documented *stationary mode*: the pet animates in
  place, dragging uses the compositor's own window move, and walking,
  gravity, cursor chasing and the ball are turned off.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from pathlib import Path

from tigerpet.platforms.base import PlatformAdapter, launch_command

DESKTOP_FILE = "tigerpet.desktop"


def _desktop_quote(arg: str) -> str:
    """Quote one argument for a .desktop Exec= line (XDG spec)."""
    if arg and all(c.isalnum() or c in "-_./=:+," for c in arg):
        return arg
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"'


def desktop_exec(args: list[str]) -> str:
    return " ".join(_desktop_quote(a) for a in args).replace("%", "%%")


class X11Fullscreen:
    """Asks the X server whether the focused window is fullscreen."""

    def __init__(self):
        self.ok = False
        name = ctypes.util.find_library("X11")
        if not name or not os.environ.get("DISPLAY"):
            return
        try:
            x = ctypes.cdll.LoadLibrary(name)
        except OSError:
            return
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XGetWindowProperty.restype = ctypes.c_int
        x.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
            ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p)]
        x.XFree.argtypes = [ctypes.c_void_p]
        # A window can vanish between two calls; without a handler Xlib would
        # terminate the whole process on the resulting BadWindow error.
        handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        self._handler = handler_type(lambda d, e: 0)
        x.XSetErrorHandler.argtypes = [handler_type]
        x.XSetErrorHandler(self._handler)
        dpy = x.XOpenDisplay(None)
        if not dpy:
            return
        self.x, self.dpy = x, dpy
        self.root = x.XDefaultRootWindow(dpy)
        atom = lambda n: x.XInternAtom(dpy, n, 0)
        self.a_active = atom(b"_NET_ACTIVE_WINDOW")
        self.a_state = atom(b"_NET_WM_STATE")
        self.a_full = atom(b"_NET_WM_STATE_FULLSCREEN")
        self.ok = True

    def _longs(self, window: int, prop: int) -> list[int] | None:
        x = self.x
        atype, afmt = ctypes.c_ulong(), ctypes.c_int()
        nitems, after = ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        status = x.XGetWindowProperty(self.dpy, window, prop, 0, 64, 0, 0, ctypes.byref(atype),
                                      ctypes.byref(afmt), ctypes.byref(nitems), ctypes.byref(after),
                                      ctypes.byref(data))
        if status != 0 or not data.value:
            return None
        try:
            if afmt.value != 32:
                return []
            arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return [arr[i] for i in range(nitems.value)]
        finally:
            x.XFree(data)

    def active_is_fullscreen(self) -> bool | None:
        if not self.ok:
            return None
        active = self._longs(self.root, self.a_active)
        if active is None:
            return None  # window manager does not publish the active window
        if not active or not active[0]:
            return False
        states = self._longs(active[0], self.a_state) or []
        return self.a_full in states


class LinuxAdapter(PlatformAdapter):
    name = "linux"

    def __init__(self, qt_platform: str = "xcb", environ: dict | None = None,
                 fullscreen_probe=None):
        super().__init__(qt_platform)
        self.env = os.environ if environ is None else environ
        self._probe = fullscreen_probe
        self._probe_ready = fullscreen_probe is not None

    @property
    def wayland_native(self) -> bool:
        return self.qt_platform.startswith("wayland")

    @property
    def under_wayland_session(self) -> bool:
        return bool(self.env.get("WAYLAND_DISPLAY")) or self.env.get("XDG_SESSION_TYPE") == "wayland"

    def can_position_windows(self) -> bool:
        return not self.wayland_native

    def has_global_cursor(self) -> bool:
        return not self.wayland_native

    def needs_input_mask(self) -> bool:
        return True

    def _fs(self):
        if not self._probe_ready:
            self._probe_ready = True
            if self.qt_platform == "xcb":
                probe = X11Fullscreen()
                self._probe = probe.active_is_fullscreen if probe.ok else None
        return self._probe

    def fullscreen_supported(self) -> bool:
        return self.qt_platform == "xcb" and self._fs() is not None

    def fullscreen_app_active(self) -> bool | None:
        probe = self._fs()
        return probe() if probe else None

    # --- autostart --------------------------------------------------------------
    @property
    def autostart_path(self) -> Path:
        base = self.env.get("XDG_CONFIG_HOME") or str(Path(self.env.get("HOME", str(Path.home()))) / ".config")
        return Path(base) / "autostart" / DESKTOP_FILE

    def autostart_supported(self) -> bool:
        return True

    def autostart_enabled(self) -> bool:
        return self.autostart_path.exists()

    def set_autostart(self, enabled: bool) -> None:
        path = self.autostart_path
        if not enabled:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=TigerPet\n"
            "Comment=A small pixel-art tiger that lives on your desktop\n"
            f"Exec={desktop_exec(launch_command())}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )

    def notes(self) -> list[str]:
        out = []
        if self.wayland_native:
            out.append("Native Wayland: stationary mode (the compositor controls window "
                       "position; walking, gravity, cursor chasing and the ball are off).")
        elif self.under_wayland_session:
            out.append("Running through XWayland. Cursor reactions only see the cursor "
                       "while it is over X11 windows; fullscreen detection only sees X11 apps.")
        if self.qt_platform == "xcb" and not self.fullscreen_supported():
            out.append("The window manager does not report the active window, so "
                       "fullscreen hiding is unavailable.")
        return out


def choose_qt_platform(environ: dict) -> tuple[dict, str | None]:
    """Decide how to run under Wayland before the QApplication exists.

    Returns (environment changes, note). Prefers XWayland because ordinary
    Wayland clients may not position their own windows; the user can opt
    out with TIGERPET_NATIVE_WAYLAND=1 or by setting QT_QPA_PLATFORM.
    """
    if environ.get("QT_QPA_PLATFORM"):
        return {}, None
    wayland = bool(environ.get("WAYLAND_DISPLAY")) or environ.get("XDG_SESSION_TYPE") == "wayland"
    if not wayland:
        return {}, None
    if environ.get("TIGERPET_NATIVE_WAYLAND", "").lower() in ("1", "true", "yes", "on"):
        return {"QT_QPA_PLATFORM": "wayland"}, "native Wayland (stationary mode) requested"
    if environ.get("DISPLAY"):
        return {"QT_QPA_PLATFORM": "xcb"}, "Wayland session: using XWayland for free window positioning"
    return {}, "Wayland session without XWayland: stationary mode"


__all__ = ["LinuxAdapter", "choose_qt_platform", "desktop_exec"]
