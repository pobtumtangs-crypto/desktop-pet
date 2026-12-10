# Download and run TigerPet

TigerPet runs on **Windows 10/11 (64-bit)**, **macOS (Apple silicon and Intel)** and
**Linux (x64, X11 or XWayland)**. Pick whichever way suits you. Read
[COMPATIBILITY.md](../COMPATIBILITY.md) for what has actually been tested on
each system (short version: Linux X11 interactively; Windows and macOS only in
automated CI runs).

> **Releases.** The one-line installers and the download links below fetch the
> newest *published* release from this repository's Releases page. They only work
> once a release has been published (a draft is invisible), and only while the
> repository is public. Until then, use "Run from source" at the bottom.

## 1. One-line install

**Linux / macOS** (Terminal):

```bash
curl -fsSL https://raw.githubusercontent.com/pobtumtangs-crypto/desktop-pet/main/install/install.sh | sh
```

Installs under your home folder (Linux: `~/.local/share/TigerPet`, with a menu
entry and a `tigerpet` command; macOS: `~/Applications/TigerPet.app`). No `sudo`.
Remove with `sh install.sh --uninstall` (download the script first to run it).

**Windows** (PowerShell, no administrator needed):

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/pobtumtangs-crypto/desktop-pet/main/install/install.ps1)))
```

Installs to `%LOCALAPPDATA%\TigerPet`, adds a Start menu entry and starts the pet.
Remove with `.\install.ps1 -Uninstall`.

You can read both scripts first; they are short and only download the release
package, unpack it into your home folder and create the shortcut.

## 2. Download by hand

From the repository's **Releases** page download the file for your system:

| System | File | Then |
| --- | --- | --- |
| Windows | `TigerPet-windows-x64.zip` | unzip, double-click `TigerPet.exe` |
| macOS, Apple silicon | `TigerPet-macos-arm64.zip` | unzip, move `TigerPet.app` to Applications, open it |
| macOS, Intel | `TigerPet-macos-x64.zip` | same |
| Linux | `TigerPet-linux-x64.tar.gz` | `tar xzf` it, run `TigerPet/TigerPet` |

The builds are **not code-signed** (see [SIGNING.md](SIGNING.md)):

- Windows SmartScreen: *More info → Run anyway*.
- macOS: right-click the app → *Open* the first time (or *System Settings →
  Privacy & Security → Open Anyway*).
- Linux needs a few system libraries for Qt on minimal installs:
  `sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libegl1`
  and a compositing desktop (every mainstream one) for transparency.

TigerPet lives in the system tray / menu bar. Right-click the pet or the tray
icon for the menu (choose your animal, play, settings, **Online…**, quit).

## 3. Run from source (any system with Python 3.10+)

```bash
git clone https://github.com/pobtumtangs-crypto/desktop-pet.git
cd desktop-pet
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
PYTHONPATH=src python -m tigerpet    # Windows PowerShell: $env:PYTHONPATH="src"; python -m tigerpet
```

(Private repository: clone with your GitHub credentials, or download the ZIP
from the *Code* button while signed in.)

## 4. Phones and tablets

TigerPet is a desktop app (it draws a window on top of other windows and follows
your desktop). **There is no Android or iOS version**, and none is planned
here; browsers cannot do this either.

## Where your data lives

| | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Settings, online account key, photos | `%APPDATA%\TigerPet` | `~/Library/Application Support/TigerPet` | `~/.config/tigerpet` |

Uninstalling does not touch it. To delete everything TigerPet ever stored,
first use *Online… → ⚙ Settings → Delete my online data* (if you
used playdates), then delete that folder.

## Updating

Run the one-line installer again (it replaces the old copy and keeps your
settings), or download the new package.

## Playing with friends

Playdates are optional: nothing uses the network until you start or join one. See
[MULTIPLAYER.md](MULTIPLAYER.md) for how they work and [DEPLOYMENT.md](DEPLOYMENT.md) to run an
always-on server for a group.
