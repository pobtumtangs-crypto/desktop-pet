# Compatibility

How much each platform has actually been checked, and what each one supports.
Nothing below is claimed beyond the evidence listed.

## Evidence levels

| Level | Meaning |
| --- | --- |
| **Verified** | Real windows driven by real input events, with automated assertions on the result |
| **CI launch** | Built or installed on a GitHub-hosted runner, started, ran for a few seconds and reported a healthy status. Nobody looked at it or clicked it |
| **Headless** | Ran under a headless compositor or Qt's offscreen platform |
| **Untested** | Expected to work from the code and Qt's documentation, but never run |

## Platforms

| Platform | Level | What was run |
| --- | --- | --- |
| Linux X11 (Xvfb + openbox + picom + stalonetray) | **Verified** | 25 GUI tests with real XTEST input: transparency, click-through, no focus stealing, hover, click, double-click jump, annoyed, drag + gravity + landing, ball, hide/summon, tray and no-tray fallback, menus, settings dialog, always-on-top, fullscreen hiding, HiDPI scaling, autostart file, single instance, SIGTERM save, corrupt settings. Also a 15-minute soak (474 random interactions, no crash, RSS flat at ~64 MB) and the performance runs in the README. Locally and in CI (Ubuntu 24.04) |
| Linux packaged build (`TigerPet/TigerPet`) | **CI launch** + local | Built on Ubuntu 22.04 in CI and launched there; built and launched locally on X11 and under native Wayland (Weston) |
| Linux, native Wayland | **Headless** | Headless Weston: starts in stationary mode, diagnostics correct, smoke test passes |
| Linux, Wayland with XWayland (GNOME, KDE, …) | **Untested** | Uses the same X11 code path through XWayland. Never run on a real GNOME/KDE session |
| Multiple monitors, mixed DPI | **Headless** | Qt offscreen platform with two screens (dpr 1 and 2): the pet lands on the right screen's floor and switches scale. Never run on real multi-monitor hardware |
| Windows (Server 2025 runner, `windows-latest`) | **CI launch** | Unit tests, including writing and removing a real `HKCU\…\Run` value and calling `SHQueryUserNotificationState`; launch from source; `TigerPet.exe` built and launched |
| Windows 10 / 11 desktop | **Untested** | Not run on a desktop edition. Transparency, click-through, dragging, the tray menu and 125/150 % scaling have not been seen working by anyone |
| macOS 26, Apple silicon (`macos-latest`) | **CI launch** | Unit tests (LaunchAgent plist passes `plutil -lint`); diagnostics report Cocoa with window positioning, global cursor and a menu-bar tray available; launch from source; `TigerPet.app` built and launched |
| macOS 15, Intel (`macos-15-intel`) | **CI launch** | `TigerPet.app` built and launched |
| macOS on a real Mac | **Untested** | Menu-bar icon, click-through, Spaces, fullscreen apps and Retina scaling have not been checked by a person. The app is unsigned (see docs/SIGNING.md) |
| Windows on ARM, Linux arm64, BSDs | **Untested** | No builds are produced |

### Playdates (online play)

| What | Level | Evidence |
| --- | --- | --- |
| Server and protocol (rooms, friends, social scenes, limits, restarts) | **Verified** on Linux | `tests/mp`: real sockets, multiple clients, eight-player room, invalid messages, rate limits, reconnection, server restart. The same tests run in CI on Linux, Windows and macOS (see the Actions tab for the current result) |
| Two real apps: start a playdate, join by code, by link and from the Wi-Fi list; right-click Play with / Say / Give; ending it | **Verified** on Linux X11 only | `tests/gui/test_gui_playdate.py`, `tests/gui/test_gui_online_window.py` (real windows, the in-app server, real sockets, UDP discovery on loopback) |
| Desktop client against a separate server: visits, activities, portals | **Verified** on Linux X11 only | `tests/gui/test_gui_multiplayer.py` |
| Playdate between two physical computers on a real Wi-Fi | **Untested** | Discovery broadcasts and firewall behaviour on real routers have not been tried |
| Packaged Linux app signing in to a local server, and hosting a playdate with its bundled server | **Verified** locally | `packaging/build.py --online-smoke` (includes `--host-smoke`) |
| Packaged Windows / macOS apps connecting to a server and hosting a playdate | **CI launch** | The same `--online-smoke` runs in the package job on those runners; nobody has seen a Windows or macOS desktop show a friend's pet, or seen the system's firewall prompt |
| Native Wayland | **Untested** | Remote pets are drawn in a small framed panel instead of an overlay strip; that path has not been run |
| Server Docker image | **CI launch** | The `server-image` CI job builds, starts and health-checks it. Not run locally (no Docker daemon in the dev environment) |
| `wss://` through a TLS proxy | **Untested** | Client and server TLS handling are by-the-book but have not been run against a real certificate |

The "CI launch" rows refer to the GitHub Actions workflow in
`.github/workflows/build.yml`; each run's logs and packages are under the
repository's *Actions* tab.

## Features by platform

✓ supported · ◐ partial · ✗ not available. This is what the code does on each
platform. How well each case has been tested is in the table above.

| Feature | Windows | macOS | Linux X11 / XWayland | Linux native Wayland |
| --- | --- | --- | --- | --- |
| Transparent, frameless, no taskbar entry | ✓ | ✓ (no Dock icon) | ✓ needs a compositor | ✓ |
| Clicks pass through transparent pixels | ✓ (native) | ✓ (native) | ✓ (input mask) | ✓ (input mask) |
| Never steals keyboard focus | ✓ | ✓ | ✓ | ✓ |
| Walking, gravity, jumping, the ball | ✓ | ✓ | ✓ | ✗ stationary mode |
| Drag and drop | ✓ | ✓ | ✓ | ◐ moved by the compositor, no gravity |
| Cursor noticing and chasing | ✓ | ✓ | ✓ | ✗ no global cursor |
| Sleep when inactive (mouse idle) | ✓ | ✓ | ✓ | ✗ |
| Always on top (optional) | ✓ | ✓ | ✓ | ◐ compositor decides |
| Hide while a fullscreen app is active | ✓ | ✗ greyed out | ✓ (X11 / XWayland apps only) | ✗ |
| Tray / menu-bar icon | ✓ | ✓ | ✓ when the desktop has a tray (GNOME needs the AppIndicator extension) | ◐ same |
| No-tray fallback (right-click menu, timed hide) | ✓ | ✓ | ✓ | ✓ |
| Launch at startup | ✓ HKCU Run key | ✓ LaunchAgent | ✓ XDG autostart | ✓ XDG autostart |
| Whole-number HiDPI scaling | ✓ | ✓ | ✓ | ✓ |
| One copy per user and settings file | ✓ | ✓ | ✓ | ✓ |

Options a platform cannot do are greyed out in **Settings…** with the reason,
and `tigerpet --diagnostics` prints the detected capabilities as JSON.
