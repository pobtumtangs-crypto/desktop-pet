"""Client-side multiplayer state: everything the UI shows, with no Qt in sight.

``apply`` folds one server message into the state and returns UI events;
``sample`` returns every remote pet's interpolated pose for the current frame.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

INTERP_DELAY = 0.15        # render this far in the past so there are always two snapshots to blend
EMOTE_SECONDS = 2.5
CHAT_KEEP = 50


@dataclass
class Pose:
    x: float
    y: float
    d: int
    a: str
    act: str = ""
    connected: bool = True
    locked: bool = False        # the server is scripting this pet (activity or social scene)


@dataclass
class Snap:
    t: float
    seq: int
    pets: dict
    game: dict | None = None


@dataclass
class MultiplayerState:
    you: dict = field(default_factory=dict)
    friends: list = field(default_factory=list)
    incoming: list = field(default_factory=list)
    outgoing: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    muted: list = field(default_factory=list)
    room: dict | None = None
    invites: dict = field(default_factory=dict)
    snaps: deque = field(default_factory=lambda: deque(maxlen=16))
    activity: dict | None = None
    game: dict = field(default_factory=dict)
    last_result: dict | None = None
    emotes: dict = field(default_factory=dict)             # uid -> (name, expires)
    chat: list = field(default_factory=list)
    gifts: list = field(default_factory=list)
    scenes: list = field(default_factory=list)
    welcomed: bool = False
    last_error: str = ""
    seq_gaps: int = 0
    snaps_seen: int = 0

    def reset_session(self) -> None:
        """Forget everything tied to a connection (the account itself stays)."""
        self.room = None
        self.snaps.clear()
        self.activity = None
        self.game = {}
        self.invites.clear()
        self.emotes.clear()
        self.welcomed = False

    # --------------------------------------------------------------- helpers
    def friend(self, uid: str) -> dict | None:
        return next((f for f in self.friends if f["id"] == uid), None)

    def name_of(self, uid: str) -> str:
        if uid == self.you.get("id"):
            return self.you.get("name", "You")
        if self.room:
            for m in self.room["members"]:
                if m["id"] == uid:
                    return m["name"]
        f = self.friend(uid)
        return f["name"] if f else "Someone"

    def pet_name_of(self, uid: str) -> str:
        if self.room:
            for m in self.room["members"]:
                if m["id"] == uid:
                    return m["pet"]
        return self.name_of(uid)

    def skin_of(self, uid: str) -> str:
        if self.room:
            for m in self.room["members"]:
                if m["id"] == uid:
                    return m["skin"]
        return "white_tiger"

    @property
    def in_room(self) -> bool:
        return self.room is not None

    @property
    def is_host(self) -> bool:
        return bool(self.room and self.room["host"] == self.you.get("id"))

    @property
    def hosting_visit(self) -> bool:
        return bool(self.room and self.room["kind"] == "visit" and self.is_host)

    @property
    def visiting(self) -> bool:
        return bool(self.room and self.room["kind"] == "visit" and not self.is_host)

    def other_members(self) -> list[dict]:
        me = self.you.get("id")
        return [m for m in (self.room or {}).get("members", []) if m["id"] != me]

    def is_muted(self, uid: str) -> bool:
        return any(m["id"] == uid for m in self.muted)

    # ----------------------------------------------------------------- apply
    def apply(self, msg: dict, now: float) -> list[tuple[str, dict]]:
        kind = msg.get("t")
        events: list[tuple[str, dict]] = []
        if kind == "welcome":
            self.you = msg["you"]
            self._lists(msg)
            self.room = msg.get("room")
            self.snaps.clear()
            self.welcomed = True
            events.append(("welcome", msg))
            if self.room:
                events.append(("room", {"room": self.room, "resumed": True}))
        elif kind == "friends":
            self._lists(msg)
            events.append(("friends", msg))
        elif kind == "presence":
            f = self.friend(msg["user"])
            if f is not None:
                f["online"], f["room"] = msg["online"], msg.get("room", False)
            events.append(("presence", msg))
        elif kind == "room":
            before = self.room
            self.room = msg["room"]
            if self.room is None:
                self.snaps.clear()
                self.activity = None
                self.game = {}
                events.append(("left_room", {"reason": msg.get("reason", ""), "room": before}))
            else:
                if before is None or before["id"] != self.room["id"]:
                    self.snaps.clear()
                if "activity" not in self.room:
                    self.activity = None
                events.append(("room", {"room": self.room, "before": before}))
        elif kind == "snap":
            self._snap(msg, now)
        elif kind == "invite":
            msg = dict(msg, expires=now + msg.get("ttl", 120))
            self.invites[msg["id"]] = msg
            events.append(("invite", msg))
        elif kind == "invite_result":
            self.invites.pop(msg["id"], None)
            events.append(("invite_result", msg))
        elif kind == "emote":
            if not self.is_muted(msg["from"]):
                self.emotes[msg["from"]] = (msg["name"], now + EMOTE_SECONDS)
                events.append(("emote", msg))
        elif kind == "message":
            if not self.is_muted(msg["from"]):
                self.chat.append({"from": msg["from"], "name": msg["name"], "text": msg["text"], "mine": False})
                del self.chat[:-CHAT_KEEP]
                events.append(("message", msg))
        elif kind == "gift":
            self.gifts.append(dict(msg, t0=now))
            del self.gifts[:-8]
            events.append(("gift", msg))
        elif kind == "play_with":
            events.append(("play_with", msg))
        elif kind == "social":
            self.scenes.append(dict(msg, t0=now))
            del self.scenes[:-8]
            events.append(("social", msg))
        elif kind == "activity":
            if msg["op"] == "start":
                self.activity = {"kind": msg["kind"], "info": msg.get("info", {}), "players": msg.get("players", []),
                                 "state": msg.get("state", {}), "started": now}
                self.game = msg.get("state", {})
                self.last_result = None
                events.append(("activity_start", msg))
            else:
                self.last_result = {"kind": msg["kind"], "result": msg.get("result", {})}
                self.activity = None
                self.game = {}
                events.append(("activity_end", msg))
        elif kind == "error":
            self.last_error = msg.get("code", "")
            events.append(("error", msg))
        elif kind in ("replaced", "session_expired", "server_shutdown", "account_deleted"):
            events.append((kind, msg))
        return events

    def _lists(self, msg: dict) -> None:
        for key in ("friends", "incoming", "outgoing", "blocked", "muted"):
            if key in msg:
                setattr(self, key, msg[key])

    def _snap(self, msg: dict, now: float) -> None:
        if self.snaps and msg["n"] > self.snaps[-1].seq + 1:
            self.seq_gaps += msg["n"] - self.snaps[-1].seq - 1
        if self.snaps and msg["n"] <= self.snaps[-1].seq:
            return                                       # out of order or duplicate
        pets = {p[0]: Pose(p[1], p[2], p[3], p[4], p[5], bool(p[6]), bool(p[7]) if len(p) > 7 else False) for p in msg["p"]}
        self.snaps.append(Snap(now, msg["n"], pets, msg.get("g")))
        self.snaps_seen += 1
        if "g" in msg:
            self.game = msg["g"]
            if self.activity is not None:
                self.activity["state"] = msg["g"]

    # ---------------------------------------------------------------- frames
    def expire(self, now: float) -> None:
        for uid in [u for u, (_, t) in self.emotes.items() if t <= now]:
            del self.emotes[uid]
        for iid in [i for i, inv in self.invites.items() if inv["expires"] <= now]:
            del self.invites[iid]
        self.gifts = [g for g in self.gifts if now - g["t0"] < 3.0]

    def sample(self, now: float, delay: float = INTERP_DELAY) -> dict[str, Pose]:
        """Interpolated poses at ``now - delay``; holds the last pose if the stream stalls."""
        if not self.snaps:
            return {}
        target = now - delay
        prev = nxt = None
        for s in self.snaps:
            if s.t <= target:
                prev = s
            else:
                nxt = s
                break
        if prev is None:                                 # everything is newer than the target
            return dict(self.snaps[0].pets)
        if nxt is None:
            return dict(prev.pets)
        span = max(nxt.t - prev.t, 1e-6)
        k = min(max((target - prev.t) / span, 0.0), 1.0)
        out = {}
        for uid, b in nxt.pets.items():
            a = prev.pets.get(uid)
            if a is None or abs(b.x - a.x) > 250.0:      # just arrived, or teleported by a script
                out[uid] = b
                continue
            out[uid] = Pose(a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k, b.d, b.a, b.act, b.connected, b.locked)
        return out
