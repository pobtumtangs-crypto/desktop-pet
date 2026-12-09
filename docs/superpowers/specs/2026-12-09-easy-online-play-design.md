# Easy online play: host a game on this computer

## Why

Online play works, but a normal person cannot use it: the Online window opens on a blank
"Server" box, talks about http and registration keys, and there is no server for them to point
at anyway. Ben wants it to feel like any other game: open it, press a button, play with a friend.

## What Ben chose

Option 2 of three offered: **a "Host a game" button inside the app.** One click turns that
computer into the server; friends on the same network join with an invite link or by picking the
game from a list. No shared internet server, no monthly cost, no setup.

Approaches that were considered:

| Approach | Trade-off | Outcome |
| --- | --- | --- |
| 1. One shared server run by Ben, address built in | easiest for players over the internet; costs ~$5/month, Ben looks after strangers' accounts | not chosen |
| **2. Host a game on this computer** | free and zero setup; only reaches the same Wi-Fi/LAN (or a VPN such as Tailscale) | **chosen** |
| 3. Both | most work; needs approach 1's server anyway | not chosen |

## Goals

- A first-time player gets from "Online…" to playing with a friend in the same house/school
  network in under a minute, without reading anything or typing an address.
- The Online window reads as a game menu, not a settings form.
- Everything that exists today (friends, rooms, games, activities, visits, privacy controls)
  stays reachable.

## Non-goals

- Playing across the internet without a VPN. (Say so plainly in the app: "Friends must be on
  the same Wi-Fi as you.")
- A public lobby or matchmaking with strangers.
- Port forwarding / UPnP, NAT traversal, relays.

## Anti-goals (would be a failure even if it works)

- Anyone on a shared network (school Wi-Fi, café) can walk into a hosted game or see who is in it.
- The app asks for an address, a key, or mentions http/WSS in the normal path.
- Hosting makes the offline pet heavier or less reliable when nobody plays online.

## Design

### Hosting

- **Host a game** starts the existing `tigerpet_server` inside the app, in a background thread
  (uvicorn), listening on all network interfaces, port 8765 (next free port if taken). Its
  database lives in the app's settings folder, so friends and friendship levels survive restarts.
- Starting it also: creates the host's own account on it, creates a room, and turns on
  online play. One click.
- The host's window shows a big **6-character join code** (the room code) and a **Copy invite
  link** button.
- Each hosted game gets a fresh random **registration key**; it is part of the invite link and of
  what the join code unlocks (see Joining). Without it nobody can create an account on that
  computer's server.
- **Stop hosting** (and quitting the app) ends the game for everyone; the window says so before
  it happens.
- The first time, Windows and macOS will show their own firewall prompt ("allow TigerPet on
  private networks?"). The app tells the user beforehand to press Allow.
- Hosting needs the server libraries, so they are now bundled into the desktop packages
  (about +12 MB). Running from source on Python 3.10, the Host button is greyed out with the reason.

### Finding and joining

- **Join a game** sends a small "anyone hosting?" UDP broadcast on the local network every couple
  of seconds while that screen is open; a hosting app answers with a small fixed-format packet
  (game name, port, protocol version; never the key, never who is playing). Asking rather than
  having hosts shout means only the host needs a firewall allowance (it already gets one for
  hosting), not every player who joins. The host stops answering the moment hosting stops.
- **Join a game** lists games found on this network. Picking one asks for the **join code**
  shown on the host's screen. Code + game = the client fetches the registration key from the host
  with that code, creates its account, and joins the room.
  - The code is the gate: being on the same Wi-Fi lets you see that a game exists, not enter it.
  - Wrong codes are rate-limited (the server already limits per address).
- **Paste an invite link** also works (for when broadcast is blocked, e.g. some school/office
  networks, or over a VPN): the link holds the host address, port, key and room code.
- Remembered hosts appear at the top of the Join list next time ("Ben's game — last played
  yesterday").

### The new Online window

One window, three tabs instead of five:

```
┌ TigerPet Online ─────────────────────────────┐
│  ● Playing in Ben's game        [Leave]      │
│ ┌ Play ┬ Friends ┬ Settings ┐                 │
│  Join code:  K7QM2X   [Copy invite link]     │
│  Pets here:  🐯 Ben  🐰 Mia  🦊 Sam            │
│  [Games ▸]  [Activities ▸]  [Emotes ▸]       │
│  Chat: ______________________ [Send]         │
└──────────────────────────────────────────────┘
```

- **Not playing yet:** a welcome screen with the pet's name (editable), and two big buttons,
  **Host a game** and **Join a game**, plus one line: "Friends must be on the same Wi-Fi as you.
  Nothing from your screen, files or keyboard is shared."
- **Play:** join code / invite (host only), pets here, and the existing games, activities, emotes,
  gifts and chat behind clear buttons. Host controls (remove player) on the player list.
- **Friends:** as today (friend code, requests, list, block, mute), worded plainly.
- **Settings:** privacy choices as today, "Delete my online data", and an **Advanced** section,
  collapsed, holding "Connect to a server address" for people who do run a real server
  (`docs/DEPLOYMENT.md` keeps working).
- Status is shown in words ("Connected", "Lost connection – trying again…", "Ben stopped the
  game"), never error codes.

### Accounts

- Accounts become **per host**: the account file holds one entry per server address, so joining
  Mia's game does not throw away the account on Ben's computer.

## Constraints

- Desktop app still runs fully offline; nothing listens on the network unless the user presses
  Host. Hosting stops when the app quits.
- Keep the existing protocol and server; changes to the server are additive (an endpoint to
  exchange join code for key; the broadcast lives in the app, not the server).
- Python 3.10 support for the offline app stays.
- Tested on Linux for real; Windows/macOS hosting only in CI (firewall prompts cannot be clicked in
  CI and will be reported as untested).

## Left to the builder

- Exact broadcast port and packet format; how long a found game stays listed after it goes quiet.
- Layout details, wording and icons in the Online window (keep it plain and friendly).
- Whether the code-for-key exchange is a new HTTP endpoint or part of registration (my call:
  registration accepts `room code` in place of the key when it matches an open room on that server).
- Which existing tests move; new tests: two apps on one machine host/join via code, via invite link,
  wrong code refused, stop hosting ends the game, discovery packet parsing ignores junk.

## Calls I made (not discussed with Ben)

- Join code gates entry; being on the same Wi-Fi only shows that a game exists.
- Discovery shows the game's name only (the host's pet name + "'s game"), not who is playing.
- Server libraries are bundled into every desktop package (+~12 MB) rather than an optional add-on.
- The Advanced server-address option stays, hidden, for people with a real server.
