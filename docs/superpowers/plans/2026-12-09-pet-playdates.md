# Pet Playdates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn online play into easy, cozy pet playdates: host on this computer, join with a code, pets socialise affectionately on their own, right-click to ask for something, no minigames, uncluttered UI.

**Architecture:** The existing FastAPI server runs inside the desktop app when hosting; discovery is a tiny UDP query/answer; the server's SocialDirector gets more frequent, affectionate scenes plus a request path; the Qt Online window is rebuilt as a small two-state panel.

**Tech Stack:** Python 3.10+ (hosting 3.11+), PySide6, FastAPI/uvicorn, websockets, SQLite, pytest, PyInstaller.

**Spec:** `docs/superpowers/specs/2026-12-09-easy-online-play-design.md`

## Global Constraints

- Nothing listens on the network unless the user presses Start a playdate; hosting stops when the app quits.
- Offline app keeps Python 3.10 support; hosting needs 3.11+ (button disabled with reason otherwise).
- Normal path never shows server addresses, http/WSS, keys. Copy is plain and friendly.
- The tone is natural, extremely cute, cozy and affectionate (couples and friends).
- `PROTOCOL_VERSION` becomes 2 (minigame messages removed).

## Review Focus

1. Two apps on one machine: host, join with code; second join with a wrong code is refused with a friendly message.
2. Host quits while a friend is connected: friend sees "Ben ended the playdate", pet returns to normal, no crash.
3. Stage clicks: transparent pixels pass through; clicking a friend's pet opens its menu; it cannot be dragged.
4. Discovery packet junk/oversize/wrong version is ignored without exceptions.
5. Right-click request on a sleeping/opted-out/busy pet is refused gracefully ("?" on the pet), never queued forever.

---

### Task 1: Remove the minigames
Files: delete `src/tigerpet_net/games.py`, `src/tigerpet_net/autoplay.py`, `src/tigerpet/ui/game_panel.py`; create `src/tigerpet_net/motion.py` (Body, EDGE, clamp, GRAVITY, JUMP_V moved from games.py); modify `activities.py`, `social.py`, `protocol.py` (drop GAME_KINDS, INPUT_KINDS except "toy", `auto`, `teams`, bump version), `hub.py` (drop h_auto, MIN_PLAYERS for games, member.auto), `mp.py`, `mp_window.py`, `stage.py`/`world_art.py` (game props), `config.py` (`mp_auto_play` ignored on load), `tools/build_sprites.py` world props, tests, docs.
- [ ] Tests: `test_protocol.py::test_game_messages_are_rejected` (activity kind "tag" → ProtocolError, "auto" → unknown_type); existing sims/server tests minus game ones pass.
- [ ] Remove, run full suite, commit.

### Task 2: Cozy social life (server)
Files: `src/tigerpet_net/social.py`, `friendship.py`, `protocol.py`, `hub.py`; tests `tests/mp/test_sims.py`, `tests/mp/test_server_activities.py`.
- Cooldowns: ROOM (8, 20) s, PAIR 30 s, PET 10 s, first scene 3–6 s after two pets meet.
- `allowed()` no longer gates; `UNLOCK_LEVEL` replaced by `AFFECTION` weights by level (cuddle/groom/nuzzle/snuggle more likely at higher levels).
- Scenes: `greet` = approach, nose touch, `nuzzle` anim both (3.5 s, act "love"); drop autonomous `wave`; new `run_together` (side by side run ~150 units, stop, `happy`); `sit_together` (sit side by side 8 s, short nuzzle in the middle); `snuggle_nap` (lie close, then `sleep` 12 s, act "love"). Keep headbump, groom, share_food, dance, play_fight, cuddle, follow, chase, copy.
- Client message `"play_with": {"user": uid, "kind": one_of(REQUEST_KINDS)}` with REQUEST_KINDS = cuddle, play_fight ("Play together"), run_together, wave (pair wave scene kept for requests only), follow, dance, nuzzle(greet), sit_together, snuggle_nap; rate limit (0.5/s, burst 3). `SocialDirector.request(a, b, kind, views) -> str|None` returns refusal reason ("busy", "asleep", "opted_out", "not_here") or starts the scene now (pre-empting cooldowns). Server answers `{"t":"play_with","ok":bool,"why":...}` to the requester.
- [ ] Tests: frequency (two calm pets get a scene within 25 s), greet uses nuzzle, no autonomous wave, request accepted starts scene immediately, request refused for sleeping/opted-out, run_together ends with both stopped.

### Task 3: Nuzzle art
Files: `tools/build_sprites.py`, generated skins, `tests/test_online_art.py`, `pet.py` FALLBACK_ANIMATION, protocol ANIMATIONS.
- `nuzzle`: 4 frames, head lowered and tilted, cheek rubbing up/down, eyes closed happy, blush; all five species; frames inspected visually.
- [ ] Tests: every skin has `nuzzle` with 4 distinct frames on the shared foot line.

### Task 4: Hosting, joining, discovery (no UI)
Files: create `src/tigerpet/net/host.py`, `src/tigerpet/net/discovery.py`, `src/tigerpet/net/invite.py`; modify `account.py` (per-server store), `urls.py` (CGNAT private), server `app.py` register accepts `code`, `hub.py` (`room_by_code` helper), `config.py` server `registration_key`.
- `LocalHost(config_dir).start(name) -> HostInfo(port, key)`, `.stop()`, `.running`; uvicorn in thread, host "0.0.0.0", ports 8765.. 8775.
- `discovery`: port 48765, query `b"TIGERPET?1"`, answer JSON ≤ 256 bytes `{"tp":2,"name":..,"port":..}`; `Responder(name, port)`, `scan(timeout=1.5) -> list[Found(name, host, port)]`; junk ignored.
- `invite`: `make_link(host, port, code) -> "tigerpet://<host>:<port>/<CODE>"`, `parse_link(text) -> (host, port, code)`; also accepts a bare code with a host chosen from the list.
- Register: `POST /v1/register` with `{"code": ROOMCODE}` accepted when registration_key is set and code matches an open room (failed codes count as auth failures per IP).
- [ ] Tests: host starts/stops and serves /healthz; register with right code OK, wrong code 403; discovery round trip on loopback + junk ignored; link parse/format round trip and rejection of garbage; per-server accounts coexist.

### Task 5: Playdate controller + right-click
Files: `src/tigerpet/mp.py`, `src/tigerpet/app.py`, `src/tigerpet/ui/stage.py`.
- `MultiplayerController.start_playdate() -> str|None`, `join_playdate(host, port, code) -> str|None`, `end_playdate()`, `leave()`, `play_with(uid, kind)`, `members() -> list[(uid, name, skin)]`, event "ended" with host name.
- App menu: "Play with ▸ <friend> ▸ Cuddle / Play together / Run together / Nuzzle / Sit together / Nap together / Follow / Dance / Wave", "Say ▸ emotes", "Give ▸ <friend> ▸ items" only in a playdate with others.
- Stage: input mask = union of friends' pet rects (+ labels excluded); right-click on a friend's pet → same menu aimed at that pet; left-click → small heart emote; no drag.
- Refusal shows "?" over own pet.
- [ ] GUI tests: two apps host/join by code; request cuddle from menu → both pets in cuddle within 6 s; stage transparent pixel click-through; host ends → guest sees ended.

### Task 6: Uncluttered Online window
Files: rewrite `src/tigerpet/ui/mp_window.py`; create `src/tigerpet/ui/online_settings.py`.
- Welcome state (name, Start a playdate, Join a playdate → list + code / paste link), playdate state (code + copy invite, who's here with skin icons, collapsible Chat / Together / Friends, Leave/End), ⚙ Settings dialog with privacy, delete data, Advanced server address.
- Friendly status words. Firewall heads-up before first hosting.
- [ ] GUI tests updated to the new window.

### Task 7: Packaging, docs, CI
- Spec: bundle fastapi/uvicorn/starlette/pydantic/tigerpet_server; `--online-smoke` exercises hosting from the frozen app (`--host-smoke`).
- Docs: MULTIPLAYER.md rewritten as "Playdates", README section, COMPATIBILITY rows, ASSETS (nuzzle, props removed), CHANGELOG 1.2.0, remove game references.
- [ ] Full suite + GUI suite green locally; push; CI green by head_sha.
