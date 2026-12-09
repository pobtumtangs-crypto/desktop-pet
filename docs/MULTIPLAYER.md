# TigerPet Online (optional multiplayer)

Online play is **off by default**. With it off, TigerPet makes no network
connection at all and nothing in this document applies. Turning it on lets your
pet meet friends' pets on a server you choose. There is no central TigerPet
service: you either use a server someone you trust runs, or you run your own
(see [DEPLOYMENT.md](DEPLOYMENT.md); it takes one command).

No AI model is involved anywhere: pets are driven by the same rule-based
behaviour as offline, and the server runs plain deterministic game logic.

## Getting started

1. Right-click the pet (or use the tray menu) → **Online…** → tab **Settings** →
   tick **Turn on online play**, and type the server address, for example
   `https://pets.example.com` or, for a server on your own machine,
   `http://localhost:8765`.
2. Pick a name. TigerPet creates an account on that server; the account is just
   a random id and secret key kept in `multiplayer_account.json` in TigerPet's
   settings folder (owner-only permissions on Linux/macOS). There is no
   email, password or personal data.
3. Tab **Friends** shows your **friend code** (like `K7QM-2XTR`). Send it to a
   friend, and type theirs into *Add friend*. They get a request they can accept
   or decline.
4. Tab **Rooms**: *Create room* gives a six-letter room code. Invite
   a friend from the list or give them the code. Up to eight pets fit in a room.
5. You can leave a room or press **Disconnect** at any time; the pet goes back
   to being a normal offline pet instantly. If the server is unreachable the
   app keeps working and retries quietly in the background.

## What you can do

| Tab | What it does |
| --- | --- |
| **Friends** | friend code, requests (send, accept, decline), friends list with presence (online / in a room / offline) and **friendship level** (Stranger → Acquaintance → Friend → Close friend → Best friend, earned by playing together; no streaks, no decay, nothing to buy), remove, block, mute, eight emotes, short text messages (120 characters) between accepted friends, free gifts (fish, yarn, star, flower, gift box). |
| **Rooms** | create or join private rooms (access: invite only, friends, or anyone with the code), host controls (remove a player, hand over host, close the room), invitations you can accept or reject, **desktop visits**: ask to visit a friend's desktop (they must approve); a pixel-art portal opens, your pet walks on their desktop and goes home through the portal when you leave. |
| **Activities** | shared Pomodoro timer, quiet movie mode (pets sit still and watch), group sleep, group dance, group celebration, shared toy (a yarn ball everyone can bat), group photo (composed locally from sprites and saved to a `photos` folder; no screenshot is ever taken). |
| **Games** | tag, racing, football, hide-and-seek, tug of war, treasure hunt. You can steer your pet from the panel or tick *Let my pet play automatically* and just watch. |
| **Settings** | on/off, server, friendly greetings between pets (opt-out), who can invite you (friends / nobody), who can ask to visit (ask / nobody), blocked and muted people, **Delete my online account and data**. |

While you are in a room, friends' pets walk along a thin transparent strip at
the bottom of your screen, drawn by your own TigerPet from your own copy of the
art. The strip ignores the mouse, so it never gets in your way, and remote
pets can never click, type or move anything on your computer.

## Privacy

What leaves your computer, and nothing else: your display name, pet name,
animal skin, and, **only while you are in a room**, ten times a second your
pet's position on a 600-unit-wide logical floor, which way it faces, its
current animation name and activity word. Emotes, gifts and text messages are
sent when you send them. That is all: **no screenshots, no files, no
keyboard input, no raw mouse movement, no list of your windows, no desktop
contents.** A desktop visit is rendered on the visitor's own computer from
sprites; it is not remote desktop and gives the visitor no view of your screen.

- Default settings: online play off; invites from friends only; visit requests
  need your approval; friendly greetings on (but only inside rooms you chose to
  join).
- Rooms are private. They are never listed anywhere. Joining needs the code
  *and* passing the room's access rule; a blocked player cannot join a room
  you are in, and blocking removes you from each other's friend lists.
- Server memory only: rooms, positions, chat text and games. Chat text is
  relayed, never stored. The server stores, in SQLite: account id, hashed
  secret, display name, pet name, skin, friend code, friendships (with a
  play-time counter used for levels), blocks, mutes and last-seen time.
- **Delete my online account and data** (Settings tab) removes all of that from
  the server and deletes the key file from your computer. A server operator can
  also delete accounts, and you can ask them to.
- The operator of a server can see everything the server sees (above), and
  could modify their server. Only use servers you trust. Text messages are
  encrypted in transit with TLS (`wss://`), **not** end-to-end encrypted.

## Security model and honest limitations

What the server does about abuse: every message is parsed with a strict
schema (unknown types, wrong types, out-of-range numbers, control
characters and oversize payloads are rejected; the first message must be a
valid sign-in or the socket is closed), every action is authorised on the server
(only the host can kick; only room members' inputs count; visits need
approval; blocked users are dropped), per-connection token-bucket limits per
message type, per-IP limits on registration and failed sign-ins, a cap on
connections and users, 12-hour session expiry, heartbeats, and a 30 s
reconnect grace window. Positions are speed-limited and clamped on the server,
and in minigames the server alone decides scores, positions and winners.

Limitations you should know about:

- **Accounts are bearer keys.** Whoever has `multiplayer_account.json` is you.
  There is no password reset: lose the file and you start a new account.
- **No end-to-end encryption**, no moderation tooling beyond block/mute and
  operator-side account deletion, no message history or reporting UI.
- **Registration is open** unless the operator sets `TIGERPET_REGISTRATION_KEY`.
  IP-based limits are weak against someone with many addresses; for a public
  server put it behind a proxy with its own protections.
- Plain `http`/`ws` is accepted only for this computer or private networks
  (and only with a visible override for anything else). Everything on the
  internet must be `https`/`wss`; the server itself does not terminate TLS
  unless you give it certificates; use a reverse proxy (see DEPLOYMENT.md).
- A malicious modified *client* can lie about its own pet's position within
  the speed limit and can spam within the rate limits. It cannot gain
  anything in server-run games, and cannot affect other people's computers.
- Rooms live in server memory: a server restart closes all rooms (clients
  reconnect and re-sign-in automatically; you re-create or re-join the room).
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
locked]`; `locked` means the server is scripting that pet (it is in a minigame
or a visit transition) and the client should just play back what it sees.
Clients interpolate over ~150 ms. Close codes 4001–4010 name the reason
(for example failed sign-in 4003 and signed in from another place 4004; see
`hub.py`), 1008 is a protocol violation.

Logical coordinates: x runs 0–600 along the floor and y 0–120 above it;
each desktop maps this to its own width, so pets line up whatever the
screen sizes.

## Troubleshooting

- *"Could not connect"*: check the address (include `https://` for internet
  servers), that the server is up (`curl https://your-server/healthz` should
  print `ok`), and that your network allows WebSockets.
- *Server on your own PC, friend cannot connect*: they need an address that
  reaches your PC (same LAN, VPN, or a public HTTPS address via a proxy); the
  default setup listens on `127.0.0.1` only.
- Native **Wayland** sessions cannot draw an always-on-top click-through strip,
  so TigerPet shows remote pets in a small framed panel instead (see README).
