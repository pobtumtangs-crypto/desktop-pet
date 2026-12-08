"""Pick the adapter for the current operating system."""

from __future__ import annotations

import sys

from tigerpet.platforms.base import PlatformAdapter


def get_adapter(qt_platform: str = "", system: str | None = None) -> PlatformAdapter:
    system = system or sys.platform
    if system.startswith("win"):
        from tigerpet.platforms.windows import WindowsAdapter
        return WindowsAdapter(qt_platform or "windows")
    if system == "darwin":
        from tigerpet.platforms.macos import MacAdapter
        return MacAdapter(qt_platform or "cocoa")
    if system.startswith("linux") or "bsd" in system:
        from tigerpet.platforms.linux import LinuxAdapter
        return LinuxAdapter(qt_platform or "xcb")
    return PlatformAdapter(qt_platform)


__all__ = ["get_adapter", "PlatformAdapter"]
