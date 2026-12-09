# Pet playdates: easy, uncluttered online play

Supersedes the first draft of this file (which framed it as hosting a *game*).

## Why

Ben wants online play to be a **pet playdate**, not a game: friends join the same room and their
pets share the desktop and live together on their own (walk, run together, cuddle, play with each
other). A user *can* right-click to ask their pet to do something with a friend's pet; otherwise the
pets do their own thing. Today it is too hard for a normal person (a blank "Server" box, talk of
http and keys, no server to point at) and too cluttered (five tabs, most of them about minigames).

## Decisions from Ben

- **Hosting on this computer** (option 2 of 3): one click turns the computer into the server;
  friends on the same Wi-Fi join with a code. No shared internet server.
  Rejected: a shared server run by Ben (cost, looking after strangers' accounts); both.
- **Remove the minigames completely** (tag, race, football, hide-and-seek, tug of war, treasure hunt).
- **Keep everything else** (friends and friendship levels, chat, emotes, gifts, shared activities,
  desktop visits, privacy controls) **but without clutter**.

## Goals

- From "Online…" to two pets together on screen in under a minute, typing only a 6-letter code.
- Pets in a playdate visibly socialise on their own often enough to be charming.
- A right-click on any pet offers things to do with friends' pets.
- The Online window reads as a small friendly panel, not a settings form or game menu.

## Non-goals

- Playing across the internet without a VPN (the app says: "Friends need to be on the same Wi-Fi").
- Public lobbies or meeting strangers; port forwarding, relays.

## Anti-goals

- Pets in a playdate interrupting the user constantly or blocking their clicks on other windows.
- Anyone on a shared network (school, café) entering a playdate without the code, or seeing who is in it.
- Any of: server address, http/WSS, keys, in the normal path.
- Hosting making the offline pet heavier when nobody is online.

## Design

### 1. Start / join a playdate

- **Start a playdate** runs the existing `tigerpet_server` inside the app (background thread,
  all network interfaces, port 8765 or the next free one, database in the settings folder),
  creates the host's account and a room, and shows a big **6-letter code** plus **Copy invite link**.
- Each playdate gets a fresh random registration key. A joiner proves they know the room code to
  get it (registration accepts a valid open room code in place of the key), so the code is the
  only thing anyone types.
- **Join a playdate** lists playdates found on this Wi-Fi: the joiner broadcasts a small "anyone
  hosting?" UDP query while that screen is open and hosts reply with name, port and protocol
  version only (no key, no list of who is there). Pick one, type the code, done.
  **Paste an invite link** covers networks that block broadcasts and VPNs (Tailscale's 100.64/10
  addresses are treated as private, like home networks).
- Remembered playdates are listed first next time.
- **End playdate** / quitting the app ends it for everyone, with a confirmation first.
- First time hosting on Windows/macOS: the app warns that the system will ask to allow TigerPet on
  private networks, and to press Allow.
- The server libraries are bundled into the desktop packages (~+12 MB). From source on Python 3.10
  the Start button is disabled with the reason.
- Accounts are stored per host, so joining Mia's playdate does not replace the account for Ben's.

### 2. Pets living together (the heart of it)

- Social scenes happen much more often: about every 8 to 20 s in a room (now 25 to 60 s), the
  same pair can go again after about 30 s (now 150 s), and each pet rests about 10 s (now 45 s).
  Pets still only join scenes when calm (not asleep, not dragged), and the per-pet "let my pet play
  with others by itself" opt-out stays.
- **All scenes are available from the start**, cuddle included. Friendship levels stay as a
  fun label and still choose *which* scenes are likelier (closer friends cuddle and groom more),
  but no longer lock anything.
- **Greeting is animal-like, not a wave** (Ben): the two pets walk up face to face, touch noses,
  then rub heads/cheeks together a few times (a new `nuzzle` animation for all five animals, head
  lowered and tilted, rubbing up and down), then step back. The paw-wave stays only as an emote and a
  right-click choice, and is no longer something pets do to each other on their own.
- New scene: **run together** (the pair runs side by side across the floor and stops together).
  Other scenes kept: head-bump, groom, share food, dance, play-fight, cuddle, follow, chase, copy.
- Group activities the pets do together stay (group sleep, group dance, celebrate), started from
  the right-click menu or Online window.

### 3. Right-click

Right-click **your pet**:

```
Ben
──────────────
Pet
Play
Play with  ▸  Mia  ▸  Cuddle
              Sam      Play together
              Everyone Run together
                       Wave · Follow · Dance
Say ▸  (emotes: heart, wave, happy, laugh…)
Give ▸  Mia ▸ fish, yarn, star, flower, gift
──────────────
Rename… / Animal / Size / Activity / Settings… / Online…
Hide / Quit
```

- "Play with" and "Say"/"Give" appear only while in a playdate with someone in it.
- Asking runs the same server-side scene as the autonomous ones (both screens agree). If the
  other pet is asleep, being dragged or has opted out, the pet shows a small "?" and nothing happens.
- **Right-click a friend's pet** offers the same list aimed at that pet. To make that possible, the
  strip that draws friends' pets accepts clicks on the pets themselves only; every transparent pixel
  stays click-through, as now. Dragging friends' pets is not allowed.

### 4. The Online window (uncluttered)

Not in a playdate:

```
┌ TigerPet Online ───────────────────────┐
│   🐯  Ben                    [change]   │
│   [  Start a playdate  ]                │
│   [  Join a playdate   ]                │
│   Friends need to be on the same Wi-Fi. │
│   Nothing from your screen, files or    │
│   keyboard is ever shared.              │
│                               ⚙ Settings│
└─────────────────────────────────────────┘
```

In a playdate:

```
┌ Ben's playdate ─────────── ● Connected ┐
│ Code  K7QM2X   [Copy invite link]       │
│ Here: 🐯 Ben (you) · 🐰 Mia · 🦊 Sam      │
│ [Chat ▾]  [Together ▾]  [Friends ▾]     │
│                          [Leave]        │
└─────────────────────────────────────────┘
```

- **Chat ▾** expands the existing short messages; **Together ▾** holds the shared activities
  (Pomodoro, movie, group sleep/dance/celebrate, photo, toy); **Friends ▾** holds friend code,
  requests, list with friendship labels, block and mute. Each is collapsed by default.
- **⚙ Settings** (a small separate dialog): privacy choices as today, "Delete my online data", and
  a collapsed **Advanced** section with "Connect to a server address" for people running a real
  server (DEPLOYMENT.md keeps working).
- Status in words: "Connected", "Lost connection – trying again…", "Ben ended the playdate".

### 5. Removing the minigames

Delete the six minigames end to end: `tigerpet_net/games.py`, `autoplay.py`, the game parts of the
server and protocol (`GAME_KINDS`, `INPUT_KINDS`, game inputs, game state in snapshots), the game
panel window, auto-play setting, game-only world props (goal, hurdle, flag, marker, chest, barrel,
bush, rope, football) and animations only games use if nothing else uses them (`kick`, `pull`),
their tests and their docs. Keep puppet mode (social scenes need it), the yarn/ball toy, the portal.
Bump the protocol version so old clients get a clear "please update" message.

## Constraints

- The offline pet is unchanged unless the user starts or joins a playdate; nothing listens on the
  network until they press Start.
- Python 3.10 still supported for the offline app.
- Server changes are additive except for the minigame removal.
- Real testing is on Linux; Windows/macOS hosting is covered by CI only (system firewall prompts
  cannot be answered in CI and will be reported as untested).

## Left to the builder

- Broadcast port and packet format; how long a quiet playdate stays listed.
- Exact cooldown numbers within the ranges above, tuned by watching it.
- The run-together choreography; icons and wording.
- Tests: two apps host/join by code and by link; wrong code refused; ending a playdate; discovery
  ignores junk packets; right-click scene request accepted/refused; clicks on transparent strip
  pixels still pass through; no game messages accepted by the server.

## Calls made without asking Ben

- The code gates entry; being on the same Wi-Fi only shows that a playdate exists.
- Discovery reveals only "Ben's playdate", not who is in it.
- Friendship levels stop locking scenes but still flavour them.
- Friends' pets become right-clickable (not draggable).
- The autonomous "wave" scene is dropped (waving isn't animal-like); waving stays as an emote.
- Server libraries ship in every desktop package.
