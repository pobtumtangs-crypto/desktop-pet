# TigerPet

A tiny pixel-art white tiger that lives on your desktop. It walks along the
bottom of the screen, naps, stretches, chases your cursor, plays with a
yarn ball, and reacts when you click, pet or pick it up.

Not a tiger person? Pick another animal from the right-click menu: a
**Bunny**, a **Red Fox**, a **Grey Wolf** or a **Capybara**, all drawn in the
same style with the same 25 animations.

![TigerPet poses: white tiger, bunny, red fox, grey wolf and capybara](docs/preview.png)

- Plain Python + PySide6 (Qt). Fully offline by default: no network access, no accounts, no AI or external APIs.
- Optional **parties**: your pet and a friend's pet hang out together on both desktops (see below).
- Pixel-perfect: art is drawn at 32 x 32 and only ever scaled by whole numbers,
  nearest-neighbour, also on HiDPI screens.
- Light: about 0.4–0.7 % of one CPU core while active and ~78 MB RSS in our
  measurements (see [Performance](#performance)).
- Works on its own; it does not need or talk to any other application.

**Download and install:** see [docs/INSTALL.md](docs/INSTALL.md) for one-line
installers (Windows, macOS, Linux), manual downloads and running from source.

Platform support is **not** equal. Only Linux/X11 has been tested
interactively; read [COMPATIBILITY.md](COMPATIBILITY.md) before relying on
Windows or macOS.

## Run it from source

Requires Python 3.10 or newer for the desktop app (the optional multiplayer server needs 3.11+). Development used 3.13; CI also runs the unit tests on 3.10.

```bash
git clone <this repository> desktop-pet && cd desktop-pet
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt      # pinned PySide6-Essentials
pip install -e . --no-deps
python -m tigerpet                   # or just: tigerpet
```

Without installing, `PYTHONPATH=src python -m tigerpet` from the repository
root works too.

**Linux system libraries.** Qt's X11 plugin needs a few libraries that minimal
installs lack. On Debian/Ubuntu:

```bash
sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libegl1
```

Without a compositor (picom, KWin, Mutter, ...) X11 cannot draw transparent
windows, so the tiger would sit on a black box. Every mainstream desktop
environment runs one already.

## Parties (optional online play)

Have a friend on the same Wi-Fi? Right-click the pet → **Online…** → **Create party**.
TigerPet shows a 6-letter code; your friend presses **Join party**, picks your party from
the list and types the code (or pastes the invite link you sent them). Your pets now share both
desktops and live together on their own: they touch noses and rub heads when they meet, cuddle,
groom, run side by side, play-fight, nap and dance together. Right-click any pet to ask for
something (**Play with ▸ Mia ▸ Cuddle**), send a heart (**Say**) or a little gift (**Give**).

- No server to set up, no address to type: "Start" runs a small server inside the app, only
  while the party is open. **End party** stops it for everyone.
- Friends on the same Wi-Fi find it in a list. A friend far away installs the free Tailscale too, and the
  host sends them the **Copy link for a friend far away** link (the window explains the steps). The code is what lets
  someone in; being on the network only shows that a party exists.
- Nothing from your screen, files or keyboard is ever shared: only names, the animal, and where your
  pet is and what it is doing. With no party, TigerPet does not use the network at all.

How it works, privacy and limits: [docs/MULTIPLAYER.md](docs/MULTIPLAYER.md). People who want an
always-on server for a group can still run one ([docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)) and
connect under Online → ⚙ Settings → Advanced.

## Playing with it

| You do | The tiger |
| --- | --- |
| Click it | looks happy (heart); wakes up if asleep |
| Double-click | jumps |
| Click it a lot (5 clicks in 2.5 s) | gets annoyed and flattens its ears |
| Rub the cursor back and forth over it | enjoys being petted (hearts); purrs in its sleep |
| Drag it | dangles from your cursor; let go and it falls, with gravity, and lands |
| Move the cursor near it | notices you and looks over |
| Right-click → **Play** | a yarn ball appears; the tiger stalks, pounces and bats it. Click the ball to kick it yourself. Click the tiger, or right-click → **Stop playing**, to end the game; it also ends by itself within 30 s |
| Leave the mouse alone (5 min) | lies down and falls asleep; it wakes when the mouse moves again |

On its own it idles, blinks, looks around, sits, lies down, walks, runs,
stretches, yawns, grooms, gets curious or thoughtful, chases the cursor
(if enabled) and naps. The activity level changes how often and how fast it
moves.

### Right-click menu and tray

Right-clicking the tiger opens **Pet**, **Play** (in a party also **Play with**, **Say** and
**Give**), **Rename…**, **Animal**
(White Tiger, Bunny, Red Fox, Grey Wolf, Capybara), **Size**
(32, 64, 96, 128 px), **Activity** (lazy, balanced, energetic),
**Settings…**, **Online…**, **Hide** and **Quit**. The tray icon's menu has
**Hide/Show**, **Summon** (bring the tiger to the screen your mouse is on),
**Settings…** and **Quit**; clicking the tray icon toggles the tiger.

If the desktop has no system tray, the right-click menu is the way in, and
**Hide** becomes **Hide for 10 minutes** so the tiger can never be lost.
`tigerpet --show` or `tigerpet --summon` also bring it back.

### Settings

**Settings…** covers name, size, activity, movement on/off, cursor chasing,
always on top, sleep when you are inactive, hide while a fullscreen app is
active, and launch at startup. Options the current platform cannot do are
greyed out with the reason.

Settings are saved as JSON:

| OS | File |
| --- | --- |
| Windows | `%APPDATA%\TigerPet\settings.json` |
| macOS | `~/Library/Application Support/TigerPet/settings.json` |
| Linux | `$XDG_CONFIG_HOME/tigerpet/settings.json` (usually `~/.config/tigerpet/`) |

A corrupt settings file is renamed to `settings.json.corrupt-<time>` and the
defaults are used. `TIGERPET_CONFIG_DIR` or `--config-dir` puts it elsewhere.

**Launch at startup** writes a per-user entry only: the `TigerPet` value under
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` on Windows,
`~/Library/LaunchAgents/io.github.tigerpet.desktoppet.plist` on macOS, and
`~/.config/autostart/tigerpet.desktop` on Linux. Turning the option off
removes it again.

### Command line

```
tigerpet [--summon | --show | --hide]   # control the running copy
         [--diagnostics]                # print what this platform supports, as JSON
         [--smoke-test SECONDS]         # run briefly, print a status line, exit
         [--report FILE]                # also write that JSON to FILE
         [--config-dir DIR] [--no-tray] [--no-single-instance]
```

Only one copy runs per user (and settings file). Starting a second one summons the first;
a copy started with its own `--config-dir` is a separate pet.

## Wayland

The pet has to place its own window, track the global cursor and pass clicks
through transparent pixels. Wayland deliberately allows none of these to
ordinary apps. So on Linux:

- **Wayland with XWayland** (GNOME, KDE and most others by default): TigerPet runs
  through XWayland (`QT_QPA_PLATFORM=xcb`) and everything works as on X11,
  except that fullscreen detection only sees XWayland apps.
- **Native Wayland** (no XWayland, or `TIGERPET_NATIVE_WAYLAND=1`): *stationary
  mode*. The tiger stays where the compositor puts it, animates, reacts to
  clicks and petting, and can be moved with a drag (handed to the compositor).
  Walking, gravity, the ball and cursor chasing are off. This was tested with
  headless Weston only.

## Building packages

```bash
pip install -r requirements-dev.txt
python packaging/build.py --smoke     # build, archive, then launch it for 3 s
```

| OS | Output in `dist/` |
| --- | --- |
| Windows | `TigerPet-1.2.2-windows-x64.zip` with a single `TigerPet.exe` |
| macOS | `TigerPet-1.2.2-macos-<arch>.zip` with `TigerPet.app` (menu-bar app, no Dock icon) |
| Linux | `TigerPet-1.2.2-linux-x64.tar.gz`, a portable folder; run `TigerPet/TigerPet` |

PyInstaller does not cross-compile: each package is built on its own OS.
GitHub Actions ([.github/workflows/build.yml](.github/workflows/build.yml))
does that for all three on every push, smoke-tests each package, and uploads
it as a workflow artifact. Pushing a `v*` tag also creates a draft release.

The packages are **not code-signed**. Windows SmartScreen will warn, and on
macOS you have to right-click → Open the first time. See
[docs/SIGNING.md](docs/SIGNING.md) for how to sign and notarise.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # unit tests: skin, physics, behaviour, settings, platforms
bash tools/run_gui_tests.sh  # Linux: real-window tests on a throw-away X11 desktop
```

The GUI tests need `xvfb`, `openbox`, `picom`, `stalonetray`, `xdotool`
(and `weston` for the Wayland test). They start real windows and use real
X input to check transparency, click-through, no focus stealing, dragging
and gravity, jumping, the ball, hiding, the tray, fullscreen hiding, HiDPI
scaling, autostart files, single-instance behaviour and settings persistence.

`tools/measure_perf.py` measures CPU and memory, and
`tools/soak_test.py --minutes 15` pokes the pet with random input for a while
and records memory.

## Performance

Measured with `tools/measure_perf.py`: 120 s per scenario, Linux X11 (Xvfb +
picom) in a 4-CPU container, Python 3.13, PySide6 6.12.1. CPU is a share of
**one** core, for the pet process only. The raw numbers are in
[docs/perf_results.json](docs/perf_results.json).

| Scenario | CPU | RSS | USS |
| --- | --- | --- | --- |
| Calm (movement off) | 0.39 % | 78.3 MB | 61.1 MB |
| Default (balanced, walking) | 0.58 % | 78.5 MB | 61.2 MB |
| Energetic | 0.66 % | 78.4 MB | 61.2 MB |
| Hidden | 0.01 % | 78.4 MB | 61.3 MB |

There is no fixed frame loop. One timer wakes exactly when the next frame
change is due: about 30 fps while the tiger is moving, a few times a second
when it sits, and not at all while it is hidden. Numbers on other machines
and on Windows/macOS have not been measured.

A 15-minute soak test (`tools/soak_test.py`, energetic, 474 random clicks,
drags, hovers and summons with real X input) ended with no crash and a clean
exit. RSS stayed flat between 63.1 and 64.0 MB
([docs/soak_results.json](docs/soak_results.json)).

## Online performance

Measured with `tools/measure_multiplayer.py` for 1.2.0 (20 s per scenario), Linux, a 4-CPU container,
Python 3.13. The server runs as its own process; scripted bots connect over **real WebSockets on
loopback**, so there is **no real network delay** in these numbers. Everything (server, bots, and the
desktop app) shares one machine. Raw results: [docs/mp_perf_results.json](docs/mp_perf_results.json).

**Server** (CPU is a share of one core; RSS is the server process):

| Scenario | Latency p50 / p95 / p99 | Snapshots per client | Down / up per client | CPU | RSS |
| --- | --- | --- | --- | --- | --- |
| 1 room, 8 players | 33 / 90 / 92 ms | 9.8 / s | 5.6 / 0.6 KB/s | 1.5 % | 50 MB |
| 1 room, 8 players, group dance | (see below) | 9.9 / s | 6.2 / 0.6 KB/s | 2.0 % | 51 MB |
| 1 room, 8 players, + simulated 40 ms ± 20 ms each way | 138 / 188 / 201 ms | 9.8 / s | 5.6 / 0.4 KB/s | 1.9 % | 51 MB |
| 10 rooms, 80 connections | 57 / 100 / 103 ms | 9.8 / s | 5.6 / 0.6 KB/s | 8.1 % | 57 MB |
| 10 rooms, all dancing together | (see below) | 9.8 / s | 6.1 / 0.6 KB/s | 7.8 % | 61 MB |
| 25 rooms, 200 connections | 56 / 102 / 107 ms | 9.7 / s | 5.5 / 0.6 KB/s | 18.6 % | 74 MB |

Latency means: one bot changes its pet's position, and another bot in the room sees that position
in a snapshot. It includes the server's 10 Hz snapshot interval (up to 100 ms by design), so a
~50-100 ms floor is expected; it is not network time. The simulated-delay row adds a client-side
artificial delay and jitter in the bots; it models a slow link but is **not** a real WAN. During a
group activity the server scripts the pets' movement, so that probe sees too few samples to report
percentiles (group dance: median ~43-80 ms from 11-100 samples).

**Desktop app** (the real TigerPet in this process; CPU share of one core, RSS of the app):

| Scenario | CPU | RSS |
| --- | --- | --- |
| Online play off | 0.8 % | 92 MB |
| Online, not in a room | 1.65 % | 93 MB |
| In a room with 7 other pets | 8.6 % | 105 MB |
| Group dance, 8 pets | 7.6 % | 105 MB |

The offline baseline here (0.8 %) is higher than the 0.58 % in [Performance](#performance)
because this harness polls from inside the app process and shares the CPU with the server and 7
bots; compare rows with each other, not with the table above. The room cost is mostly drawing
seven extra animated pets at ~30 fps on a software-rendered virtual X11 display; it is
**not** measured on real graphics hardware, Windows or macOS. These figures are for a separate
server process; a party host runs the same server inside the app, so add the server's share to
the host's app.

Also covered by tests rather than load figures: a full eight-player room and a ninth player being
refused, reconnection after a dropped connection and after a server restart, rate limiting and
invalid-message handling (`tests/mp`, 140+ tests, real sockets), and two real desktop apps
starting and joining a party, asking each other's pets to cuddle and ending it, on X11
(`tests/gui/test_gui_playdate.py`, `test_gui_online_window.py`, `test_gui_multiplayer.py`). Not
measured: more than 200 connections, two physical computers on a real Wi-Fi, long-running soak
with a party open.

## Project layout

```
src/tigerpet/
  pet.py, behavior.py      the tiger's brain: a state machine with weighted, cooldown-limited actions
  physics.py               gravity, floors, walls, the ball
  animation.py, skin.py    frame timing; loading and validating skin manifests
  interaction.py           click / double-click / drag recognition, pestering counter
  config.py                settings and their JSON file
  platforms/               Windows, macOS and Linux specifics (autostart, fullscreen, Wayland)
  ui/                      Qt windows, sprite drawing, settings dialog
  app.py                   wires it all together: timer, menus, tray, command line
  assets/skins/<animal>/   frames and skin.json for each animal
  net/, mp.py, ui/stage.py, ui/mp_window.py, ui/online_settings.py   parties (opt-in)
src/tigerpet_net/          protocol, social scenes and activities shared by client and server (no Qt)
src/tigerpet_server/       the party server (FastAPI + SQLite), run inside the app or on its own
tools/build_sprites.py     regenerates every sprite from code (see ASSETS.md)
packaging/                 PyInstaller spec, build script, icons
```

Everything except `ui/` and `app.py` is plain Python without Qt, so the
behaviour is unit-tested quickly and deterministically.

### Skins

A skin is a folder with PNG frames and a `skin.json` manifest. The manifest
lists animations (frames, per-frame durations, looping, emote anchor), effect
sprites and props, plus the frame size and the feet anchor. Art faces one way
and is mirrored at runtime. `load_manifest()` checks that the required
animations exist and that no path leaves the folder.

Five skins are bundled under `src/tigerpet/assets/skins/`: `white_tiger` (the
default), `bunny`, `red_fox`, `grey_wolf` and `capybara`. The **Animal** menu
and the Settings window list every folder there and switch animal on the fly,
without interrupting what the pet is doing; the choice is saved as `"skin"` in
settings.json. An unknown or broken skin falls back to the white tiger. All
five are generated by `tools/build_sprites.py`, which shares the bodies, poses
and palette between species and swaps in each animal's head, ears, tail,
markings and colours. Contact sheets of every frame are in
[`docs/sprites/`](docs/sprites/).

## Known limitations

- Inactivity is judged from mouse movement only: typing without moving the
  mouse counts as inactive.
- Fullscreen hiding: works on Windows and on X11/XWayland; not implemented on
  macOS (greyed out).
- Native Wayland runs in stationary mode, as described above.
- Packages are unsigned.
- Windows and macOS have only been exercised in CI. See COMPATIBILITY.md.
- Parties: see "Honest limitations" in docs/MULTIPLAYER.md. Notably they need the same Wi-Fi or
  Tailscale/VPN, the party ends when the host quits, there is no end-to-end encryption, and parties
  have been run for real only on Linux. On Windows and macOS hosting is checked in CI, but the
  system's "allow network access" prompt there has not been seen by a person.

## Licence

MIT, copyright (c) 2026 Ben; see [LICENSE](LICENSE). That covers the code
and all the art, including the reference design. Where the art came from is
documented in [ASSETS.md](ASSETS.md).
