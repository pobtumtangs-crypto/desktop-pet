# TigerPet playdates (optional online play)

A playdate is your pet and your friends' pets hanging out together on everyone's desktop. It is
**off until you start or join one**: with no playdate, TigerPet makes no network connection at all.
There is no TigerPet company server. The computer that starts a playdate runs a small server inside
the app, only while the playdate lasts.

No AI model is involved anywhere: pets are driven by the same rule-based behaviour as offline, and
the server runs plain deterministic rules.

## Start or join

**Start (the host):** right-click the pet → **Online…** → **Start a playdate**. A 6-letter code
appears, such as `K7QM2X`, with **Copy invite link**. Tell your friend the code or send the link.
The first time on Windows or macOS, the system may ask whether TigerPet may use the network:
choose **Allow** (private networks), or friends will not be able to reach you.

**Join (a friend):** **Online…** → **Join a playdate**. Playdates on the same Wi-Fi show up in the
list by name ("Mia's playdate"); pick one and type its code. If the list stays empty (some networks
block the "anyone hosting?" broadcast, and VPNs never carry it), paste the invite link instead.
Playdates you joined before are listed first next time.

**Leave / end:** a guest presses **Leave**; the others carry on. The host presses **End playdate**
(it asks first): everyone gets "Mia ended the playdate" and their pet goes back to normal. Quitting
the host's app ends the playdate too.

Up to eight pets fit in one playdate. Each playdate gets a new code and a new random server key, so
an old code never lets anyone back in.

## What happens in a playdate

Friends' pets walk along a thin transparent strip at the bottom of your screen, drawn by your own
TigerPet from your own copy of the art. Only the pets themselves take clicks; every empty pixel of
the strip passes clicks through to whatever is underneath. Friends' pets cannot be dragged, and they
can never click, type or move anything on your computer.

**The pets live together on their own.** Every 8 to 20 seconds or so two calm pets do something
together: they walk up, touch noses and rub heads (the greeting), head-bump, groom each other,
share food, cuddle, nap side by side, run together, play-fight, chase, follow or copy each other.
Pets that are friends cuddle and groom more often. A pet that is asleep or being dragged is left
alone, and **⚙ Settings → Let my pet play with other pets by itself** turns it off for your pet.

**Right-click** your pet, or a friend's pet:

| Menu | What it does |
| --- | --- |
| **Play with ▸ Mia ▸** | Cuddle, Nuzzle, Play together, Run together, Sit together, Nap together, Wave, Follow, Dance. If Mia's pet is asleep, busy or has opted out, your pet shows a small "?" and nothing happens. |
| **Play with ▸ Everyone ▸** | (host) Dance together, Nap together, Celebrate. |
| **Say ▸** | heart, wave, happy, laugh and other emotes above your pet. |
| **Give ▸ Mia ▸** | fish, yarn, star, flower or a gift box (free, just for fun). |

**The Online window** in a playdate shows the code, who is here, and three folded sections:

| Section | What is in it |
| --- | --- |
| **Chat** | short messages (120 characters) to someone here, or to everyone here. |
| **Together** | (chosen by the host) dance, nap, celebrate, group photo, a shared toy, a focus timer and quiet movie time (pets sit still and watch). The group photo is composed from sprites and saved to a `photos` folder; no screenshot is ever taken. |
| **Friends** | **Be friends** with someone here in one tap, friend requests and invitations, your friends with their **friendship level** (Stranger → Acquaintance → Friend → Close friend → Best friend, earned by spending time together; nothing to buy, no streaks), and under **…**: invite to this playdate, desktop visits, mute, block, remove. |

**⚙ Settings** holds the privacy choices (play by itself, who may invite you, whether pets may
visit your desktop), blocked and muted people, **Delete my online data**, and, folded under
**Advanced**, **Connect to a server address** for groups that run an always-on server (see
[DEPLOYMENT.md](DEPLOYMENT.md)).

## Privacy

What leaves your computer, and nothing else: your name, your pet's name, its animal, and, **only
while you are in a playdate**, ten times a second your pet's position on a 600-unit-wide logical
floor, which way it faces, its current animation name and activity word. Emotes, gifts and chat
messages are sent when you send them. That is all: **no screenshots, no files, no keyboard input,
no raw mouse movement, no list of your windows, no desktop contents.** A desktop visit is drawn on
the visitor's own computer from sprites; it is not remote desktop.

- Nothing listens on the network until you press **Start a playdate**, and it stops when the
  playdate ends.
- The "anyone hosting?" answer on the Wi-Fi says only the playdate's name ("Mia's playdate") and
  port. It never says who is in it. Entering needs the code; wrong codes are counted per address,
  and after a few, that address has to wait.
- People in the same playdate can chat and give gifts to each other without being friends (they
  were let in with the code). Mute and block work as always: a blocked person cannot reach you.
- The host's computer keeps the playdate's small database (`playdate.db` in TigerPet's settings
  folder): random account ids, hashed keys, names, pet names, animals, friend codes, friendships
  with a time-together counter, blocks, mutes and last-seen times. Chat text is relayed, never
  stored. Each guest keeps a random id and key per host in `multiplayer_account.json`, and the
  names and addresses of recent playdates in `playdates.json` (no codes).
- **⚙ Settings → Delete my online data** ends any playdate, deletes your account on the server you
  are connected to, and removes those files from your computer.
- The host's computer sees everything its server sees (above). Only play with people you trust.
  Traffic inside a playdate is plain `ws://` on your home network, **not encrypted**; anyone who
  can watch your Wi-Fi traffic could read chat messages. Servers on the internet must use
  `https`/`wss` (TigerPet refuses plain http there unless you override it under Advanced).

## Security model and honest limitations

What the server does about abuse: every message is parsed with a strict
schema (unknown types, wrong types, out-of-range numbers, control
characters and oversize payloads are rejected; the first message must be a
valid sign-in or the socket is closed), every action is authorised on the server
(only the host can remove someone or start group activities; visits need
approval; blocked users are dropped), per-connection token-bucket limits per
message type, per-IP limits on registration and failed sign-ins, a cap on
connections and users, 12-hour session expiry, heartbeats, and a 30 s
reconnect grace window. Positions are speed-limited and clamped on the server,
and during shared activities and social scenes the server alone decides positions.

Limitations you should know about:

- **Accounts are bearer keys.** Whoever has `multiplayer_account.json` is you.
  There is no password reset: lose the file and you start a new account.
- **No end-to-end encryption**, no moderation tooling beyond block/mute and
  operator-side account deletion, no message history or reporting UI.
- **Same Wi-Fi, or a friend far away through Tailscale** (free). Playdates do not cross the plain
  internet: no port forwarding, no relays. With Tailscale running, the playdate page offers **Copy link
  for a friend far away**; both of you need Tailscale and to be on one Tailscale network (the host
  shares their computer with the friend, or you sign in to the same account). The far-away friend
  pastes the link; far-away playdates do not appear in the Join list. Some networks (schools, cafés, guest Wi-Fi) stop devices from reaching
  each other at all; then playdates cannot work there.
- **The host's computer is the server.** If it sleeps, loses Wi-Fi or quits, the playdate ends for
  everyone (guests' pets go home and a short message says so).
- On a server you run yourself, **registration is open** unless you set
  `TIGERPET_REGISTRATION_KEY`. IP-based limits are weak against someone with many addresses; for a
  public server put it behind a proxy with its own protections.
- Windows and macOS hosting is checked automatically in CI, but the system's firewall prompt there
  has not been seen by a person, and playdates between two real computers were only tried on Linux.
- Plain `http`/`ws` is accepted only for this computer or private networks
  (and only with a visible override for anything else). Everything on the
  internet must be `https`/`wss`; the server itself does not terminate TLS
  unless you give it certificates; use a reverse proxy (see DEPLOYMENT.md).
- A malicious modified *client* can lie about its own pet's position within
  the speed limit and can spam within the rate limits. It cannot affect other
  people's computers.
- Rooms live in server memory: a server restart closes all rooms (clients
  reconnect and sign in again automatically; you start or join again).
- Scale: one server process on one machine. See
  [mp_perf_results.json](mp_perf_results.json) for what we measured; we have
  not tested beyond what is reported there.

## Protocol (for people running their own client or server)

Everything is JSON over a WebSocket at `/v1/ws`; `GET /healthz` and
`GET /v1/info` are plain HTTP, and `POST /v1/register` creates an account.
Each message is an object with a type field `t`. The full vocabulary,
schemas and limits are in `src/tigerpet_net/protocol.py` (pure Python, shared
by client and server). The first message must be `auth`; the server answers
`welcome` and then sends `ping` every 10 s (reply `pong`; 30 s silence closes
the connection). Room snapshots (`snap`) are broadcast at 10 Hz, from a 20 Hz
server tick, as rows `[uid, x, y, facing, animation, activity, connected,
locked]`; `locked` means the server is scripting that pet (it is in a shared activity,
a social scene or a visit transition) and the client should just play back what it sees.
Clients interpolate over ~150 ms. Close codes 4001–4010 name the reason
(for example failed sign-in 4003 and signed in from another place 4004; see
`hub.py`), 1008 is a protocol violation.

Logical coordinates: x runs 0–600 along the floor and y 0–120 above it;
each desktop maps this to its own width, so pets line up whatever the
screen sizes.

## Troubleshooting

- *My friend's playdate is not in the list*: make sure you are on the same Wi-Fi (not a guest
  network), then ask them for the invite link (**Copy invite link**) and paste it.
- *"Couldn't reach that playdate"*: the host's firewall may be blocking TigerPet. On Windows, allow
  TigerPet on private networks (Windows Security → Firewall → Allow an app); on macOS, System
  Settings → Network → Firewall → Options. Also check the host's computer is awake.
- *"That code didn't work"*: the code changes every time a playdate starts; ask for the current one.
  After several wrong codes, wait a few minutes.
- *Start a playdate is greyed out*: running from source on Python 3.10, or without
  `requirements-server.txt` installed. The downloadable app includes everything.
- Native **Wayland** sessions cannot draw an always-on-top click-through strip,
  so TigerPet shows friends' pets in a small framed panel instead (see README).
