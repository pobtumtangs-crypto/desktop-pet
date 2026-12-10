# Changelog

## 1.2.2

- **Playdates are now called parties.** The Online window's buttons are **Create party** and **Join
  party**, and everything else that said "playdate" on screen says "party".
- **Play can be stopped.** While the pet chases the yarn ball, the right-click menu shows **Stop
  playing**, and clicking the pet ends the game too.
- **Fixed (macOS, likely Windows too): during a party the bottom of the screen stopped taking
  clicks.** The see-through band the friends' pets walk in caught every click over it, Dock
  included. It now ignores the mouse unless the pointer is over a friend's pet.
- **Fixed: the yarn ball could stay forever.** If play was interrupted (for example by **Pet** from
  the menu), the ball never went away and the pet went back to chasing it after every jump. Play
  now always ends within 30 seconds, even mid-pounce.

## 1.2.1

- **Playdates with a friend far away, using Tailscale.** When Tailscale is running, the playdate page
  has **Copy link for a friend far away** (a link with your Tailscale address). Without it, **Friend
  far away? Set it up** shows the four steps, and the Join page points a far-away guest to the same
  help. Hosting is unchanged: still no server to rent.

## 1.2.0

- **Playdates replace the online setup.** Right-click → Online… → **Start a playdate** runs a small
  server inside the app and shows a 6-letter code; friends on the same Wi-Fi press **Join a
  playdate**, pick it from the list and type the code (or paste the invite link). No server address,
  http, or keys in the normal path. Nothing listens on the network until you press Start.
- **Pets live together on their own**, much more often (every 8 to 20 s or so), and every scene is
  available from the start; closer friends cuddle and groom more. The greeting is now animal-like:
  the pets touch noses and **rub heads** (a new `nuzzle` animation for all five animals) instead of
  waving. New scene: **run together**.
- **Right-click** your pet or a friend's pet: **Play with ▸ Mia ▸ Cuddle / Play together / Run together…**,
  **Say ▸** emotes and **Give ▸** gifts. Friends' pets take clicks on their own pixels only; the rest
  of the strip stays click-through.
- **A much simpler Online window**: two big buttons, then a small playdate panel with the code, who
  is here and folded Chat / Together / Friends sections. Privacy, blocking, **Delete my online data**
  and the server address (under Advanced) moved to a small ⚙ Settings dialog.
- People in the same playdate can chat, give gifts and become friends with one tap, without codes.
- **The minigames are gone** (tag, race, football, hide-and-seek, tug of war, treasure hunt), with
  their animations (`kick`, `pull`, `carry`), props and the auto-play setting. Protocol version 2:
  1.1 clients get a clear "please update" message.
- The desktop packages now include the server parts so they can host (the Linux package built here
  is 65.6 MB). From source, hosting needs Python 3.11+ and `requirements-server.txt`; the offline
  pet still runs on 3.10.
- Accounts are kept per host, so joining one friend's playdate does not replace your account for
  another's.

## 1.1.0

- **Online play (optional, off by default).** Friend codes and requests, private rooms of up to eight,
  desktop visits through a pixel-art portal, six minigames (tag, race, football, hide-and-seek, tug of
  war, treasure hunt) with manual and automatic play, shared Pomodoro / movie / group activities,
  emotes, short messages, gifts and friendship levels. Only a pet's name, skin, position, animation and
  activity are sent; never screenshots, files or input. See docs/MULTIPLAYER.md.
- **Self-hostable server** (`tigerpet-server`): FastAPI + SQLite, Docker image, Compose file with automatic
  HTTPS, backup and restore commands. See docs/DEPLOYMENT.md.
- Twelve new animations per animal and a separate set of world props.
- One-line installers for Windows, macOS and Linux (docs/INSTALL.md).
- The desktop app now depends on `websockets` and `certifi`; they are only used after you turn online play on.

## 1.0.0

- First release: the white tiger plus bunny, red fox, grey wolf and capybara, fully offline.
