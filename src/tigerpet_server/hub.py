"""Connections, presence, friends, rooms, invitations and the room tick.

Everything here runs on one asyncio event loop, so room and connection state
needs no locking. SQLite holds the durable social graph; rooms, invitations
and messages are deliberately kept in memory only.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from tigerpet_net import activities as _activities  # noqa: F401  (registers the shared activities)
from tigerpet_net import sim
from tigerpet_net.friendship import level_for
from tigerpet_net.protocol import (ANIMATIONS, CODE_ALPHABET, MAX_ROOM_PLAYERS, PET_SPEED_MAX, PROTOCOL_VERSION,
                                   ROOM_H, ROOM_W, ProtocolError, clean_name, dumps, parse,
                                   validate_client_message)
from tigerpet_net.social import SocialDirector
from tigerpet_server.config import ServerConfig
from tigerpet_server.db import Database
from tigerpet_server.ratelimit import DEFAULT_LIMIT, LIMITS, Bucket, SlidingWindow

log = logging.getLogger("tigerpet.server")

MIN_PLAYERS = {"group_sleep": 2, "group_dance": 2}
ANIM_SET = frozenset(ANIMATIONS)


@dataclass
class Member:
    uid: str
    name: str
    pet: str
    skin: str
    social: bool = True
    x: float = ROOM_W / 2
    y: float = 0.0
    d: int = 1
    a: str = "idle"
    act: str = ""
    t: float = 0.0
    connected: bool = True
    lost_at: float = 0.0
    locked: bool = False
    joined: float = 0.0
    dirty: bool = True

    def public(self, room: "Room") -> dict:
        return {"id": self.uid, "name": self.name, "pet": self.pet, "skin": self.skin,
                "connected": self.connected,
                "role": "host" if room.host == self.uid else ("visitor" if room.kind == "visit" else "member")}


@dataclass
class Room:
    id: str
    code: str
    name: str
    host: str
    kind: str = "room"                 # "room" or "visit" (host is the desktop owner)
    access: str = "friends"
    members_invite: bool = False
    members: dict[str, Member] = field(default_factory=dict)
    activity: sim.Activity | None = None
    activity_kind: str = ""
    social: SocialDirector | None = None
    rng: random.Random = field(default_factory=random.Random)
    seq: int = 0
    last_points: float = 0.0
    last_state_sent: str = ""

    def public(self) -> dict:
        data = {"id": self.id, "code": self.code, "name": self.name, "host": self.host, "kind": self.kind,
                "access": self.access, "members_invite": self.members_invite, "max": MAX_ROOM_PLAYERS,
                "members": [m.public(self) for m in self.members.values()]}
        if self.activity is not None:
            data["activity"] = {"kind": self.activity_kind, "info": self.activity.summary()}
        return data


@dataclass
class Invite:
    id: str
    kind: str                    # "room", "visit_invite" or "visit_request"
    sender: str
    target: str
    room_id: str | None
    created: float


class Conn:
    def __init__(self, ws, ip: str, now: float):
        self.ws = ws
        self.ip = ip
        self.uid: str | None = None
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=512)
        self.buckets: dict[str, Bucket] = {}
        self.last_seen = now
        self.session_end = float("inf")
        self.bad = deque(maxlen=40)
        self.closing = False
        self.last_ping_sent = 0.0
        self.rtt_ms = 0.0

    def send(self, message) -> bool:
        """Queue a message. A client too slow to keep up is dropped, not waited for."""
        if self.closing:
            return False
        data = message if isinstance(message, str) else dumps(message)
        try:
            self.queue.put_nowait(data)
            return True
        except asyncio.QueueFull:
            self.closing = True
            return False


class Hub:
    def __init__(self, cfg: ServerConfig, db: Database, rng: random.Random | None = None):
        self.cfg = cfg
        self.db = db
        self.rng = rng or random.Random()
        self.conns: dict[str, Conn] = {}
        self.rooms: dict[str, Room] = {}
        self.codes: dict[str, str] = {}
        self.member_room: dict[str, str] = {}
        self.invites: dict[str, Invite] = {}
        self.auth_fail = SlidingWindow(cfg.auth_failures_per_10min, 600.0)
        self.register_hits = SlidingWindow(cfg.register_per_hour, 3600.0)
        self.join_fail = SlidingWindow(20, 600.0)
        self.tasks: list[asyncio.Task] = []
        self.started = time.monotonic()
        self.stats = {"messages": 0, "rejected": 0, "rate_limited": 0, "connections": 0}
        self.handlers = {
            "ping": self.h_ping, "pong": self.h_pong, "profile": self.h_profile, "settings": self.h_settings,
            "friend_request": self.h_friend_request, "friend_accept": self.h_friend_accept,
            "friend_decline": self.h_friend_decline, "friend_remove": self.h_friend_remove,
            "block": self.h_block, "unblock": self.h_unblock, "mute": self.h_mute, "unmute": self.h_unmute,
            "room_create": self.h_room_create, "room_join": self.h_room_join, "room_leave": self.h_room_leave,
            "room_kick": self.h_room_kick, "room_close": self.h_room_close,
            "room_transfer": self.h_room_transfer, "room_settings": self.h_room_settings,
            "invite": self.h_invite, "visit_invite": self.h_visit_invite, "visit_request": self.h_visit_request,
            "invite_reply": self.h_invite_reply, "pet": self.h_pet, "emote": self.h_emote, "play_with": self.h_play_with, "say": self.h_say,
            "gift": self.h_gift, "activity": self.h_activity, "input": self.h_input,
            "delete_account": self.h_delete_account,
        }

    # ================================================================ lifecycle
    async def start(self) -> None:
        self.tasks = [asyncio.create_task(self._tick_loop()), asyncio.create_task(self._health_loop())]

    async def stop(self) -> None:
        for conn in list(self.conns.values()):
            conn.send({"t": "server_shutdown"})
        await asyncio.sleep(0.05)
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        self.tasks = []

    # ============================================================= connections
    async def serve(self, ws, ip: str) -> None:
        """Run one accepted WebSocket until it closes."""
        now = time.monotonic()
        conn = Conn(ws, ip, now)
        self.stats["connections"] += 1
        writer = asyncio.create_task(self._writer(conn))
        try:
            await self._authenticate(conn)
            while not conn.closing:
                frame = await ws.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                raw = frame.get("text")
                if raw is None:
                    self._strike(conn, "binary_not_allowed")
                    continue
                await self._on_text(conn, raw)
        except _Close as c:
            await self._close(conn, c.code, c.reason)
        except Exception as exc:  # network errors end the loop quietly
            if not _is_disconnect(exc):
                log.exception("connection error: %s", exc)
        finally:
            await self._drop(conn)
            writer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await writer

    async def _writer(self, conn: Conn) -> None:
        try:
            while True:
                data = await conn.queue.get()
                await conn.ws.send_text(data)
        except asyncio.CancelledError:
            raise
        except Exception:
            conn.closing = True

    async def _close(self, conn: Conn, code: int, reason: str = "") -> None:
        conn.closing = True
        # flush what is queued (error messages) before closing
        for _ in range(20):
            if conn.queue.empty():
                break
            await asyncio.sleep(0.01)
        with contextlib.suppress(Exception):
            await conn.ws.close(code=code, reason=reason[:100])

    async def _authenticate(self, conn: Conn) -> None:
        if self.auth_fail.blocked(conn.ip):
            conn.send({"t": "error", "code": "too_many_attempts"})
            raise _Close(4008, "too many attempts")
        try:
            frame = await asyncio.wait_for(conn.ws.receive(), self.cfg.auth_timeout)
        except asyncio.TimeoutError:
            raise _Close(4001, "auth timeout") from None
        if frame["type"] == "websocket.disconnect":
            raise _Close(1000)
        try:
            msg = validate_client_message(parse(frame.get("text") or b""))
            if msg["t"] != "auth":
                raise ProtocolError("auth_required")
        except ProtocolError as exc:
            self.auth_fail.hit(conn.ip)
            conn.send({"t": "error", "code": exc.code})
            raise _Close(4002, exc.code) from None
        if msg["v"] != PROTOCOL_VERSION:
            conn.send({"t": "error", "code": "version_mismatch", "detail": f"server speaks v{PROTOCOL_VERSION}"})
            raise _Close(4005, "version")
        if not self.db.verify(msg["user"], msg["secret"]):
            self.auth_fail.hit(conn.ip)
            conn.send({"t": "error", "code": "auth_failed"})
            raise _Close(4003, "auth failed")
        uid = msg["user"]
        old = self.conns.get(uid)
        if old is not None:
            old.send({"t": "replaced"})
            await self._close(old, 4004, "signed in elsewhere")
            await self._detach(old)
        if len(self.conns) >= self.cfg.max_connections:
            conn.send({"t": "error", "code": "server_full"})
            raise _Close(4009, "full")
        conn.uid = uid
        conn.session_end = time.monotonic() + self.cfg.session_seconds
        self.conns[uid] = conn
        self.db.touch(uid)
        member = self._member_of(uid)
        if member is not None:
            member.connected = True
            member.dirty = True
        conn.send(self._welcome(uid))
        self._presence(uid, True)
        room = self._room_of(uid)
        if room is not None:
            self._send_room_state(room)

    async def _drop(self, conn: Conn) -> None:
        conn.closing = True
        await self._detach(conn)

    async def _detach(self, conn: Conn) -> None:
        uid = conn.uid
        if uid is None or self.conns.get(uid) is not conn:
            return
        del self.conns[uid]
        self._presence(uid, False)
        # keep the room seat for a short grace period so a reconnect resumes
        member = self._member_of(uid)
        if member is not None:
            member.connected = False
            member.lost_at = time.monotonic()
            member.dirty = True
            room = self._room_of(uid)
            if room:
                self._send_room_state(room)
        for inv in [i for i in self.invites.values() if i.sender == uid or i.target == uid]:
            self._resolve_invite(inv, False, reason="offline")

    # ================================================================ plumbing
    def _strike(self, conn: Conn, code: str, detail: str = "", rid=None) -> None:
        now = time.monotonic()
        self.stats["rejected"] += 1
        conn.bad.append(now)
        conn.send({"t": "error", "code": code, **({"detail": detail} if detail else {}),
                   **({"rid": rid} if rid is not None else {})})
        if len(conn.bad) >= 30 and now - conn.bad[0] < 60:
            conn.send({"t": "error", "code": "abuse"})
            conn.closing = True
            raise _Close(1008, "too many invalid messages")

    def _allowed(self, conn: Conn, kind: str) -> bool:
        bucket = conn.buckets.get(kind)
        if bucket is None:
            rate, burst = LIMITS.get(kind, DEFAULT_LIMIT)
            bucket = conn.buckets[kind] = Bucket(rate, burst)
        return bucket.take()

    async def _on_text(self, conn: Conn, raw: str) -> None:
        conn.last_seen = time.monotonic()
        self.stats["messages"] += 1
        rid = None
        try:
            data = parse(raw)
            candidate = data.get("rid")
            if isinstance(candidate, (int, str)) and not isinstance(candidate, bool) and len(str(candidate)) <= 16:
                rid = candidate                     # so even a rejected request gets its reply
            msg = validate_client_message(data)
        except ProtocolError as exc:
            self._strike(conn, exc.code, exc.detail, rid=rid)
            return
        kind = msg["t"]
        if kind == "auth":
            self._strike(conn, "already_authenticated", rid=rid)
            return
        if not self._allowed(conn, kind):
            self.stats["rate_limited"] += 1
            conn.bad.append(time.monotonic())
            conn.send({"t": "error", "code": "rate_limited", "of": kind, **({"rid": rid} if rid else {})})
            if len(conn.bad) >= 30 and time.monotonic() - conn.bad[0] < 60:
                raise _Close(1008, "rate limit abuse")
            return
        try:
            result = self.handlers[kind](conn, msg)
            if asyncio.iscoroutine(result):
                result = await result
        except ProtocolError as exc:
            conn.send({"t": "error", "code": exc.code, **({"detail": exc.detail} if exc.detail else {}),
                       **({"rid": rid} if rid is not None else {})})
            return
        if rid is not None:
            conn.send({"t": "ok", "rid": rid, **(result if isinstance(result, dict) else {})})

    def send_to(self, uid: str, message) -> None:
        conn = self.conns.get(uid)
        if conn:
            conn.send(message)

    # ================================================================= presence
    def _presence(self, uid: str, online: bool) -> None:
        in_room = uid in self.member_room
        payload = dumps({"t": "presence", "user": uid, "online": online, "room": in_room})
        for fid in self.db.friend_ids(uid):
            self.send_to(fid, payload)

    def _friend_entries(self, uid: str) -> list[dict]:
        entries = []
        for f in self.db.friends_of(uid):
            entries.append({"id": f["id"], "code": f["friend_code"], "name": f["name"], "pet": f["pet"],
                            "skin": f["skin"], "level": f["level"], "points": round(f["points"], 1),
                            "online": f["id"] in self.conns, "room": f["id"] in self.member_room})
        return entries

    def _lists(self, uid: str) -> dict:
        def card(r):
            return {"id": r["id"], "code": r["friend_code"], "name": r["name"], "pet": r["pet"], "skin": r["skin"]}
        blocked = [{"id": b, "name": (self.db.user(b) or {}).get("name", "?")} for b in self.db.blocked_by(uid)]
        muted = [{"id": b, "name": (self.db.user(b) or {}).get("name", "?")} for b in self.db.muted_by(uid)]
        return {"friends": self._friend_entries(uid),
                "incoming": [card(r) for r in self.db.incoming_requests(uid)],
                "outgoing": [card(r) for r in self.db.outgoing_requests(uid)],
                "blocked": blocked, "muted": muted}

    def _push_lists(self, *uids: str) -> None:
        for uid in uids:
            if uid in self.conns:
                self.send_to(uid, {"t": "friends", **self._lists(uid)})

    def _welcome(self, uid: str) -> dict:
        me = self.db.user(uid)
        room = self._room_of(uid)
        return {"t": "welcome", "v": PROTOCOL_VERSION, "you": {
                    "id": me["id"], "code": me["friend_code"], "name": me["name"], "pet": me["pet"],
                    "skin": me["skin"], "invites": me["invites"], "visits": me["visits"],
                    "social": bool(me["social"])},
                **self._lists(uid), "room": room.public() if room else None,
                "session": self.cfg.session_seconds, "heartbeat": self.cfg.heartbeat}

    # ============================================================ simple handlers
    def h_ping(self, conn, msg):
        conn.send({"t": "pong", **({"c": msg["c"]} if "c" in msg else {}), "n": len(self.conns)})

    def h_pong(self, conn, msg):
        if "c" in msg:
            conn.rtt_ms = max(0.0, (time.time() * 1000.0 - msg["c"]))

    def h_profile(self, conn, msg):
        fields = {k: v for k, v in (("name", msg.get("name")), ("pet", msg.get("pet")), ("skin", msg.get("skin"))) if v}
        if fields:
            self.db.update_profile(conn.uid, **fields)
            member = self._member_of(conn.uid)
            if member:
                member.name = fields.get("name", member.name)
                member.pet = fields.get("pet", member.pet)
                member.skin = fields.get("skin", member.skin)
                room = self._room_of(conn.uid)
                self._send_room_state(room)
            for fid in self.db.friend_ids(conn.uid):
                self._push_lists(fid)

    def h_settings(self, conn, msg):
        fields = {k: msg[k] for k in ("invites", "visits", "social") if k in msg}
        self.db.update_profile(conn.uid, **fields)
        member = self._member_of(conn.uid)
        if member and "social" in fields:
            member.social = bool(fields["social"])

    # ================================================================== friends
    def h_friend_request(self, conn, msg):
        if "code" in msg:
            target = self.db.user_by_code(msg["code"])
            if target is None:
                raise ProtocolError("no_such_code")
        elif "user" in msg:
            if not self._same_room(conn.uid, msg["user"]):
                raise ProtocolError("not_a_member")
            target = self.db.user(msg["user"])
        else:
            raise ProtocolError("missing_field", "code")
        result = self.db.send_request(conn.uid, target["id"])
        if result == "self":
            raise ProtocolError("that_is_you")
        if result == "friends":
            raise ProtocolError("already_friends")
        if result == "limit":
            raise ProtocolError("limit_reached")
        if result == "blocked":
            result = "sent"          # never reveal that someone blocked you
        else:
            self._push_lists(conn.uid, target["id"])
        return {"result": result}

    def h_friend_accept(self, conn, msg):
        if not self.db.accept_request(conn.uid, msg["user"]):
            raise ProtocolError("no_such_request")
        self._push_lists(conn.uid, msg["user"])
        for u in (conn.uid, msg["user"]):
            self._presence(u, u in self.conns)

    def h_friend_decline(self, conn, msg):
        self.db.decline_request(conn.uid, msg["user"])
        self.db.cancel_request(conn.uid, msg["user"])    # also lets you withdraw your own request
        self._push_lists(conn.uid, msg["user"])

    def h_friend_remove(self, conn, msg):
        if self.db.remove_friend(conn.uid, msg["user"]):
            self._after_relationship_change(conn.uid, msg["user"])
            self._push_lists(conn.uid, msg["user"])

    def h_block(self, conn, msg):
        if msg["user"] == conn.uid:
            raise ProtocolError("that_is_you")
        if self.db.user(msg["user"]) is None:
            raise ProtocolError("no_such_user")
        self.db.block(conn.uid, msg["user"])
        self._after_relationship_change(conn.uid, msg["user"], blocked=True)
        self._push_lists(conn.uid, msg["user"])

    def h_unblock(self, conn, msg):
        self.db.unblock(conn.uid, msg["user"])
        self._push_lists(conn.uid)

    def h_mute(self, conn, msg):
        if msg["user"] != conn.uid:
            self.db.mute(conn.uid, msg["user"])
            self._push_lists(conn.uid)

    def h_unmute(self, conn, msg):
        self.db.unmute(conn.uid, msg["user"])
        self._push_lists(conn.uid)

    def _after_relationship_change(self, a: str, b: str, blocked: bool = False) -> None:
        """Pending invitations die; after a block the blocked user leaves a shared room."""
        for inv in [i for i in self.invites.values() if {i.sender, i.target} == {a, b}]:
            self._resolve_invite(inv, False, reason="declined")
        if blocked:
            ra, rb = self._room_of(a), self._room_of(b)
            if ra is not None and ra is rb:
                self._remove_member(ra, b, "removed")
        self._presence(a, a in self.conns)
        self._presence(b, b in self.conns)

    # =================================================================== rooms
    def _member_of(self, uid: str) -> Member | None:
        room = self._room_of(uid)
        return room.members.get(uid) if room else None

    def _room_of(self, uid: str) -> Room | None:
        rid = self.member_room.get(uid)
        return self.rooms.get(rid) if rid else None

    def _same_room(self, a: str, b: str) -> bool:
        """True while both are in the same room (people in one playdate may chat without being friends)."""
        rid = self.member_room.get(a)
        return rid is not None and rid == self.member_room.get(b)

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if code not in self.codes:
                return code

    def _create_room(self, host: str, kind: str = "room", name: str | None = None, access: str = "friends") -> Room:
        me = self.db.user(host)
        room = Room(id=secrets.token_hex(6), code=self._new_code(), host=host, kind=kind,
                    name=clean_name(name, f"{me['name']}'s " + ("desktop" if kind == "visit" else "room")),
                    access="invite" if kind == "visit" else access, rng=random.Random(self.rng.random()))
        room.social = SocialDirector(room.rng)
        self.rooms[room.id] = room
        self.codes[room.code] = room.id
        self._add_member(room, host)
        return room

    def _add_member(self, room: Room, uid: str) -> None:
        me = self.db.user(uid)
        now = time.monotonic()
        spot = ROOM_W * (0.2 + 0.6 * self.rng.random())
        member = Member(uid, me["name"], me["pet"], me["skin"], social=bool(me["social"]), x=spot,
                        joined=now, t=now)
        room.members[uid] = member
        self.member_room[uid] = room.id
        self._presence(uid, uid in self.conns)

    def _remove_member(self, room: Room, uid: str, reason: str) -> None:
        if uid not in room.members:
            return
        del room.members[uid]
        self.member_room.pop(uid, None)
        if room.activity is not None:
            room.activity.drop(uid)
        self.send_to(uid, {"t": "room", "room": None, "reason": reason})
        self._presence(uid, uid in self.conns)
        for inv in [i for i in self.invites.values() if i.sender == uid and i.room_id == room.id]:
            self._resolve_invite(inv, False, reason="cancelled")
        if not room.members:
            self._destroy_room(room)
            return
        if room.kind == "visit" and room.host != uid and set(room.members) <= {room.host}:
            self._close_room(room, "closed")         # the last visitor went home: the visit is over
            return
        if room.host == uid:
            if room.kind == "visit":                 # the desktop's owner left: the visit ends
                self._close_room(room, "closed")
                return
            nxt = min((m for m in room.members.values() if m.connected), key=lambda m: m.joined,
                      default=None) or next(iter(room.members.values()))
            room.host = nxt.uid
        self._send_room_state(room)

    def _close_room(self, room: Room, reason: str) -> None:
        for uid in list(room.members):
            self.member_room.pop(uid, None)
            self.send_to(uid, {"t": "room", "room": None, "reason": reason})
            self._presence(uid, uid in self.conns)
        room.members.clear()
        self._destroy_room(room)

    def _destroy_room(self, room: Room) -> None:
        self.rooms.pop(room.id, None)
        self.codes.pop(room.code, None)
        for inv in [i for i in self.invites.values() if i.room_id == room.id]:
            self._resolve_invite(inv, False, reason="cancelled")

    def _send_room_state(self, room: Room | None) -> None:
        if room is None:
            return
        payload = dumps({"t": "room", "room": room.public()})
        for uid in room.members:
            self.send_to(uid, payload)

    def _can_share_room(self, uid: str, room: Room) -> bool:
        return not any(self.db.has_block(uid, other) for other in room.members)

    def _join(self, uid: str, room: Room) -> None:
        if uid in room.members:
            return
        if len(room.members) >= MAX_ROOM_PLAYERS:
            raise ProtocolError("room_full")
        if not self._can_share_room(uid, room):
            raise ProtocolError("not_allowed")
        old = self._room_of(uid)
        if old is not None:
            self._remove_member(old, uid, "left")
        self._add_member(room, uid)
        self._send_room_state(room)

    def h_room_create(self, conn, msg):
        if self._room_of(conn.uid):
            raise ProtocolError("already_in_room")
        room = self._create_room(conn.uid, "room", msg.get("name"), msg.get("access", "friends"))
        self._send_room_state(room)

    def room_by_code(self, code) -> Room | None:
        """An open room anyone with its code may join (used to sign up to a playdate), or None."""
        if not isinstance(code, str) or len(code) > 16:
            return None
        room = self.rooms.get(self.codes.get(code.strip().upper(), ""))
        if room is None or room.kind != "room" or room.access != "code":
            return None
        return room

    def h_room_join(self, conn, msg):
        room = self.rooms.get(self.codes.get(msg["code"], ""))
        if self.join_fail.blocked(conn.ip):
            raise ProtocolError("too_many_attempts")
        if room is None:
            self.join_fail.hit(conn.ip)
            raise ProtocolError("no_such_room")
        if self._room_of(conn.uid) is room:
            return
        if room.kind == "visit" or room.access == "invite":
            self.join_fail.hit(conn.ip)
            raise ProtocolError("no_such_room")      # indistinguishable from a wrong code
        if room.access == "friends" and not self.db.are_friends(conn.uid, room.host):
            self.join_fail.hit(conn.ip)
            raise ProtocolError("no_such_room")
        if self._room_of(conn.uid):
            raise ProtocolError("already_in_room")
        self._join(conn.uid, room)

    def h_room_leave(self, conn, msg):
        room = self._room_of(conn.uid)
        if room:
            self._remove_member(room, conn.uid, "left")

    def _host_room(self, conn) -> Room:
        room = self._room_of(conn.uid)
        if room is None:
            raise ProtocolError("not_in_room")
        if room.host != conn.uid:
            raise ProtocolError("host_only")
        return room

    def h_room_kick(self, conn, msg):
        room = self._host_room(conn)
        if msg["user"] == conn.uid:
            raise ProtocolError("that_is_you")
        if msg["user"] not in room.members:
            raise ProtocolError("not_a_member")
        self._remove_member(room, msg["user"], "kicked")

    def h_room_close(self, conn, msg):
        self._close_room(self._host_room(conn), "closed")

    def h_room_transfer(self, conn, msg):
        room = self._host_room(conn)
        if msg["user"] not in room.members or room.kind == "visit":
            raise ProtocolError("not_a_member")
        room.host = msg["user"]
        self._send_room_state(room)

    def h_room_settings(self, conn, msg):
        room = self._host_room(conn)
        if room.kind == "visit":
            raise ProtocolError("not_allowed")
        room.access = msg.get("access", room.access)
        room.members_invite = msg.get("members_invite", room.members_invite)
        self._send_room_state(room)

    # ============================================================== invitations
    def _make_invite(self, kind: str, sender: str, target: str, room: Room | None) -> Invite:
        inv = Invite(secrets.token_hex(4), kind, sender, target, room.id if room else None, time.monotonic())
        self.invites[inv.id] = inv
        return inv

    def _check_friend_target(self, conn, uid: str) -> dict:
        if uid == conn.uid:
            raise ProtocolError("that_is_you")
        if not self.db.are_friends(conn.uid, uid) or self.db.has_block(conn.uid, uid):
            raise ProtocolError("not_friends")
        if uid not in self.conns:
            raise ProtocolError("offline")
        return self.db.user(uid)

    def _announce_invite(self, inv: Invite) -> None:
        sender = self.db.user(inv.sender)
        room = self.rooms.get(inv.room_id) if inv.room_id else None
        self.send_to(inv.target, {"t": "invite", "id": inv.id, "kind": inv.kind, "ttl": self.cfg.invite_ttl,
                                  "from": {"id": sender["id"], "name": sender["name"], "pet": sender["pet"],
                                           "skin": sender["skin"]},
                                  **({"room": room.name} if room else {})})

    def h_invite(self, conn, msg):
        room = self._room_of(conn.uid)
        if room is None:
            raise ProtocolError("not_in_room")
        if room.host != conn.uid and not room.members_invite:
            raise ProtocolError("host_only")
        target = self._check_friend_target(conn, msg["user"])
        if msg["user"] in room.members:
            raise ProtocolError("already_in_room")
        if len(room.members) >= MAX_ROOM_PLAYERS:
            raise ProtocolError("room_full")
        if target["invites"] == "nobody" or not self._can_share_room(msg["user"], room):
            raise ProtocolError("unavailable")
        self._announce_invite(self._make_invite("room", conn.uid, msg["user"], room))

    def h_visit_invite(self, conn, msg):
        """The sender invites a friend's pet to the sender's own desktop."""
        target = self._check_friend_target(conn, msg["user"])
        room = self._room_of(conn.uid)
        if room is not None and (room.host != conn.uid or room.kind != "visit"):
            raise ProtocolError("already_in_room")       # busy visiting or in a normal room
        if target["visits"] == "nobody":
            raise ProtocolError("unavailable")
        if room is None:
            room = self._create_room(conn.uid, "visit")
            self._send_room_state(room)
        if len(room.members) >= MAX_ROOM_PLAYERS:
            raise ProtocolError("room_full")
        self._announce_invite(self._make_invite("visit_invite", conn.uid, msg["user"], room))

    def h_visit_request(self, conn, msg):
        """The sender asks to bring their pet to a friend's desktop."""
        target = self._check_friend_target(conn, msg["user"])
        if self._room_of(conn.uid):
            raise ProtocolError("already_in_room")
        if target["visits"] == "nobody":
            raise ProtocolError("unavailable")
        self._announce_invite(self._make_invite("visit_request", conn.uid, msg["user"], None))

    def _resolve_invite(self, inv: Invite, accepted: bool, reason: str = "") -> None:
        if self.invites.pop(inv.id, None) is None:
            return
        notify = inv.sender if inv.kind != "visit_request" else inv.sender
        self.send_to(notify, {"t": "invite_result", "id": inv.id, "user": inv.target, "kind": inv.kind,
                              "accepted": accepted, **({"reason": reason} if reason else {})})
        if not accepted and reason in ("expired", "cancelled", "offline"):
            self.send_to(inv.target, {"t": "invite_result", "id": inv.id, "user": inv.sender, "kind": inv.kind,
                                      "accepted": False, "reason": reason})

    def h_invite_reply(self, conn, msg):
        inv = self.invites.get(msg["id"])
        if inv is None or inv.target != conn.uid:
            raise ProtocolError("no_such_invite")
        if not msg["accept"]:
            self._resolve_invite(inv, False, "declined")
            return
        if inv.sender not in self.conns or self.db.has_block(inv.sender, conn.uid):
            self._resolve_invite(inv, False, "offline")
            raise ProtocolError("offline")
        if inv.kind == "visit_request":
            # the target becomes the host of a visit to their own desktop
            room = self._room_of(conn.uid)
            if room is not None and (room.host != conn.uid or room.kind != "visit"):
                self._resolve_invite(inv, False, "busy")
                raise ProtocolError("busy")
            if room is None:
                room = self._create_room(conn.uid, "visit")
            guest = inv.sender
        else:
            room = self.rooms.get(inv.room_id or "")
            if room is None:
                self._resolve_invite(inv, False, "cancelled")
                raise ProtocolError("room_gone")
            guest = conn.uid
        try:
            self._join(guest, room)
        except ProtocolError as exc:
            self._resolve_invite(inv, False, exc.code)
            raise
        self._resolve_invite(inv, True)

    # ================================================================ pet state
    def h_pet(self, conn, msg):
        member = self._member_of(conn.uid)
        if member is None or member.locked:
            return
        now = time.monotonic()
        dt = max(now - member.t, 0.03)
        reach = PET_SPEED_MAX * min(dt, 1.0) + 6.0
        x = min(max(msg["x"], member.x - reach), member.x + reach)
        y = min(max(msg["y"], member.y - reach), member.y + reach)
        member.x = min(max(x, 0.0), ROOM_W)
        member.y = min(max(y, 0.0), ROOM_H)
        member.d = 1 if msg["d"] >= 0 else -1
        member.a = msg["a"] if msg["a"] in ANIM_SET else "idle"
        member.act = msg.get("act", "")
        member.t = now
        member.dirty = True

    def h_emote(self, conn, msg):
        room = self._room_of(conn.uid)
        if room is None:
            raise ProtocolError("not_in_room")
        payload = dumps({"t": "emote", "from": conn.uid, "name": msg["name"]})
        for uid in room.members:
            if uid != conn.uid and not self.db.is_muted(uid, conn.uid):
                self.send_to(uid, payload)

    def h_play_with(self, conn, msg):
        """Right-click "Play with": run a scene between my pet and another pet in the room now."""
        room = self._room_of(conn.uid)
        if room is None:
            raise ProtocolError("not_in_room")
        if room.activity is not None or room.social is None:
            why = "busy"
        else:
            why = room.social.request(conn.uid, msg["user"], msg["kind"], self._social_view(room))
        reply = {"ok": why is None, "why": why or "", "user": msg["user"], "kind": msg["kind"]}
        conn.send({"t": "play_with", **reply})
        return reply

    def h_say(self, conn, msg):
        target = msg["to"]
        if target == conn.uid:
            raise ProtocolError("that_is_you")
        close = self.db.are_friends(conn.uid, target) or self._same_room(conn.uid, target)
        if not close or self.db.has_block(conn.uid, target):
            raise ProtocolError("not_friends")
        if target not in self.conns:
            raise ProtocolError("offline")
        if self.db.is_muted(target, conn.uid):
            return                                       # the sender is not told
        me = self.db.user(conn.uid)
        self.send_to(target, {"t": "message", "from": conn.uid, "name": me["name"], "text": msg["text"]})

    def h_gift(self, conn, msg):
        room = self._room_of(conn.uid)
        if room is None or msg["to"] not in room.members or msg["to"] == conn.uid:
            raise ProtocolError("not_a_member")
        if self.db.has_block(conn.uid, msg["to"]):
            raise ProtocolError("not_friends")
        payload = dumps({"t": "gift", "from": conn.uid, "to": msg["to"], "item": msg["item"]})
        for uid in room.members:
            self.send_to(uid, payload)

    # ============================================================== activities
    def h_activity(self, conn, msg):
        room = self._host_room(conn)
        if msg["op"] == "cancel":
            if room.activity is not None:
                room.activity.cancel("cancelled by the host")
            return
        if room.activity is not None:
            raise ProtocolError("busy")
        kind = msg.get("kind")
        if kind is None:
            raise ProtocolError("missing_field", "kind")
        members = [m.uid for m in room.members.values() if m.connected]
        if len(members) < MIN_PLAYERS.get(kind, 1):
            raise ProtocolError("not_enough_players", f"{kind} needs {MIN_PLAYERS.get(kind, 1)}")
        params = {k: msg[k] for k in ("minutes",) if k in msg}
        try:
            starts = {uid: room.members[uid].x for uid in members}
            room.activity = sim.create(kind, members, room.rng, starts=starts, **params)
        except KeyError:
            raise ProtocolError("unsupported") from None
        room.activity_kind = kind
        if room.social is not None:
            room.social.reset()
        for uid in members:
            room.members[uid].locked = True
        payload = dumps({"t": "activity", "op": "start", "kind": kind, "players": members,
                         "info": room.activity.summary(), "state": room.activity.state()})
        for uid in room.members:
            self.send_to(uid, payload)
        self._send_room_state(room)

    def h_input(self, conn, msg):
        room = self._room_of(conn.uid)
        if room is None or room.activity is None:
            return
        extra = {k: v for k, v in msg.items() if k in ("x", "y", "n")}
        room.activity.input(conn.uid, msg["k"], extra)

    # =============================================================== account
    async def h_delete_account(self, conn, msg):
        uid = conn.uid
        friends = self.db.friend_ids(uid)
        room = self._room_of(uid)
        if room:
            self._remove_member(room, uid, "left")
        self.db.delete_user(uid)
        conn.send({"t": "account_deleted"})
        for fid in friends:
            self._push_lists(fid)
        raise _Close(4010, "account deleted")

    # =================================================================== loops
    async def _tick_loop(self) -> None:
        dt = 1.0 / self.cfg.tick_hz
        snap_every = max(1, round(self.cfg.tick_hz / self.cfg.snapshot_hz))
        n = 0
        last = time.monotonic()
        while True:
            await asyncio.sleep(dt)
            now = time.monotonic()
            step, last = min(now - last, 0.25), now
            n += 1
            try:
                for room in list(self.rooms.values()):
                    self._tick_room(room, step, now, send=(n % snap_every == 0))
                if n % int(self.cfg.tick_hz) == 0:
                    self._expire(now)
            except Exception:  # one bad room must not stop the server
                log.exception("tick failed")

    def _tick_room(self, room: Room, dt: float, now: float, send: bool) -> None:
        # seats of dropped connections time out
        for m in [m for m in room.members.values() if not m.connected and now - m.lost_at > self.cfg.reconnect_grace]:
            self._remove_member(room, m.uid, "timeout")
        if room.id not in self.rooms:
            return
        act = room.activity
        if act is not None:
            act.step(dt)
            for uid, pose in act.pets().items():
                m = room.members.get(uid)
                if m:
                    m.locked = True
                    m.x, m.y, m.d, m.a, m.act = pose["x"], pose["y"], pose["d"], pose["a"], pose.get("act", "")
                    m.dirty = True
            if act.finished:
                self._end_activity(room)
        elif room.social is not None:
            overrides, events = room.social.step(dt, self._social_view(room), self.level_between)
            for m in room.members.values():
                m.locked = m.uid in overrides
            for uid, pose in overrides.items():
                m = room.members.get(uid)
                if m:
                    m.x, m.y, m.d, m.a, m.act = pose["x"], pose["y"], pose["d"], pose["a"], pose.get("act", "")
                    m.dirty = True
            for ev in events:
                payload = dumps({"t": "social", **ev})
                for uid in room.members:
                    self.send_to(uid, payload)
        if now - room.last_points >= 30.0:
            if room.last_points:
                self._award_time(room)
            room.last_points = now
        if send:
            self._broadcast_snapshot(room)

    def _social_view(self, room: Room) -> list[dict]:
        view = []
        for m in room.members.values():
            if not m.connected:
                continue
            view.append({"uid": m.uid, "x": m.x, "y": m.y, "d": m.d, "a": m.a, "act": m.act, "social": m.social,
                         "locked": m.locked})
        return view

    def level_between(self, a: str, b: str) -> int:
        pts = self.db.friendship_points(a, b)
        return level_for(pts) if pts is not None else 0

    def _award_time(self, room: Room) -> None:
        ids = [m.uid for m in room.members.values() if m.connected]
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if self.db.are_friends(a, b):
                    self.db.add_points(a, b, minutes=0.5)

    def _end_activity(self, room: Room) -> None:
        act = room.activity
        room.activity = None
        for m in room.members.values():
            m.locked = False
        payload = dumps({"t": "activity", "op": "end", "kind": room.activity_kind,
                         "result": act.result or {}})
        for uid in room.members:
            self.send_to(uid, payload)
        if not (act.result or {}).get("cancelled"):
            ids = list(act.members)
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    if self.db.are_friends(a, b):
                        self.db.add_points(a, b, activities=1)
        room.activity_kind = ""
        self._send_room_state(room)

    def _broadcast_snapshot(self, room: Room) -> None:
        act = room.activity
        if not any(m.dirty for m in room.members.values()) and act is None:
            return
        room.seq += 1
        pets = [[m.uid, round(m.x, 1), round(m.y, 1), m.d, m.a, m.act, 1 if m.connected else 0,
                 1 if m.locked else 0]
                for m in room.members.values()]
        for m in room.members.values():
            m.dirty = False
        payload = {"t": "snap", "n": room.seq, "ts": round(time.time(), 3), "p": pets}
        if act is not None:
            payload["g"] = act.state()
        text = dumps(payload)
        for uid in room.members:
            self.send_to(uid, text)

    def _expire(self, now: float) -> None:
        for inv in [i for i in self.invites.values() if now - i.created > self.cfg.invite_ttl]:
            self._resolve_invite(inv, False, "expired")
        self.auth_fail.prune()
        self.register_hits.prune()
        self.join_fail.prune()

    async def _health_loop(self) -> None:
        """Application-level heartbeat: ping everyone, drop the silent, expire sessions."""
        while True:
            await asyncio.sleep(max(0.2, self.cfg.heartbeat))
            now = time.monotonic()
            for conn in list(self.conns.values()):
                if now >= conn.session_end:
                    conn.send({"t": "session_expired"})
                    conn.closing = True
                    asyncio.create_task(self._close(conn, 4006, "session expired"))
                    continue
                if now - conn.last_seen > self.cfg.heartbeat_timeout:
                    conn.closing = True
                    asyncio.create_task(self._close(conn, 4007, "heartbeat timeout"))
                    continue
                conn.send({"t": "ping", "c": round(time.time() * 1000.0, 1)})


class _Close(Exception):
    def __init__(self, code: int, reason: str = ""):
        super().__init__(reason)
        self.code, self.reason = code, reason


def _is_disconnect(exc: Exception) -> bool:
    name = type(exc).__name__
    return name in ("WebSocketDisconnect", "ConnectionClosed", "ConnectionClosedError", "RuntimeError",
                    "ConnectionResetError", "CancelledError")
