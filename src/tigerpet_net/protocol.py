"""Wire protocol shared by the TigerPet client and server.

Pure Python, no dependencies. Every message is a JSON object with a type
field ``t``. Clients may only send the types in ``CLIENT_SCHEMAS``; the server
runs ``validate_client_message`` on everything before acting on it, so a
malformed or oversized message can never reach game logic.

Nothing here carries screenshots, files, keystrokes or raw mouse input. A pet
is described by a skin id, a name, a position in logical room coordinates, a
facing, an animation name and an activity word, and that is all.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

PROTOCOL_VERSION = 2              # 2: minigames removed, playdates

# ----------------------------------------------------------------- limits
MAX_MESSAGE_BYTES = 4096            # one JSON message, either direction (server snapshots excepted)
MAX_ROOM_PLAYERS = 8
MAX_TEXT = 120                      # direct message length
MAX_NAME = 24
MAX_FRIENDS = 200
MAX_PENDING_REQUESTS = 50
SESSION_SECONDS = 12 * 3600         # a connection must re-authenticate after this
HEARTBEAT_SECONDS = 10.0            # server pings this often
HEARTBEAT_TIMEOUT = 30.0            # no pong for this long -> connection dropped
INVITE_TTL = 120.0

# --------------------------------------------------------- logical room
ROOM_W = 600.0                      # logical width; every desktop maps this to its own width
ROOM_H = 120.0                      # highest a pet may be above the floor
PET_SPEED_MAX = 420.0               # units per second a client may claim (jumps/falls included)
FLOOR_Y = 0.0

# ------------------------------------------------------------- vocab
EMOTES = ("heart", "wave", "happy", "laugh", "confused", "sleepy", "angry", "celebrate")
GIFT_ITEMS = ("fish", "yarn", "star", "flower", "gift_box")
ACCESS_MODES = ("invite", "friends", "code")  # who may join a room that has a code
INVITE_POLICIES = ("friends", "nobody")
VISIT_POLICIES = ("ask", "nobody")

ANIMATIONS = (
    "idle", "blink", "look", "walk", "run", "sit", "lie", "sleep", "wake", "happy", "pounce",
    "play", "eat", "scratch", "yawn", "love", "confused", "alert", "think", "jump", "fall",
    "land", "drag", "annoyed", "stretch",
    # multiplayer additions
    "wave", "cuddle", "headbump", "groom", "dance", "playfight", "nuzzle",
    "portal_in", "portal_out", "celebrate",
)
ACTIVITY_KINDS = ("pomodoro", "movie", "group_sleep", "group_dance", "celebrate", "photo",
                  "toy")
# what an owner can ask their pet to do with another pet (right-click "Play with")
REQUEST_KINDS = ("cuddle", "nuzzle", "play_fight", "run_together", "sit_together", "snuggle_nap",
                 "wave", "follow", "dance")
INPUT_KINDS = ("toy",)             # batting the shared toy is the only input left

FRIEND_LEVELS = ("Stranger", "Acquaintance", "Friend", "Close friend", "Best friend")

# ------------------------------------------------------------ regexes
UID_RE = re.compile(r"[0-9a-f]{32}")
# friend codes avoid look-alike characters (no 0/O, 1/I/L, 5/S)
CODE_ALPHABET = "ABCDEFGHJKMNPQRTUVWXYZ2346789"
FRIEND_CODE_RE = re.compile(r"[ABCDEFGHJKMNPQRTUVWXYZ2346789]{4}-[ABCDEFGHJKMNPQRTUVWXYZ2346789]{4}")
ROOM_CODE_RE = re.compile(r"[ABCDEFGHJKMNPQRTUVWXYZ2346789]{6}")
SKIN_RE = re.compile(r"[a-z0-9_]{1,40}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class ProtocolError(ValueError):
    """A message was rejected. ``code`` is safe to send back to the client."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# ------------------------------------------------------- field checkers
Check = Callable[[Any], Any]


def text(max_len: int, min_len: int = 0, *, multiline: bool = False) -> Check:
    def check(v):
        if not isinstance(v, str):
            raise ProtocolError("bad_field", "expected text")
        v = v.replace("\r", "") if multiline else v
        v = _CONTROL.sub("", v).strip() if not multiline else _CONTROL.sub("", v)
        if len(v) > max_len:
            raise ProtocolError("too_long", f"at most {max_len} characters")
        if len(v) < min_len:
            raise ProtocolError("too_short", f"at least {min_len} characters")
        return v
    return check


def integer(lo: int, hi: int) -> Check:
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ProtocolError("bad_field", f"integer {lo}..{hi}")
        return v
    return check


def number(lo: float, hi: float) -> Check:
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi:
            raise ProtocolError("bad_field", f"number {lo}..{hi}")
        return float(v)
    return check


def boolean(v):
    if not isinstance(v, bool):
        raise ProtocolError("bad_field", "expected true or false")
    return v


def one_of(*options) -> Check:
    def check(v):
        if v not in options:
            raise ProtocolError("bad_field", "unknown value")
        return v
    return check


def pattern(rx: re.Pattern, normalise: Callable[[str], str] = lambda s: s) -> Check:
    def check(v):
        if not isinstance(v, str):
            raise ProtocolError("bad_field", "expected text")
        v = normalise(v.strip())
        if not rx.fullmatch(v):
            raise ProtocolError("bad_field", "wrong format")
        return v
    return check


uid = pattern(UID_RE, str.lower)
friend_code = pattern(FRIEND_CODE_RE, str.upper)
room_code = pattern(ROOM_CODE_RE, str.upper)
skin_id = pattern(SKIN_RE)
display_name = text(MAX_NAME, 1)

# Schema: message type -> {field: (checker, required)}
CLIENT_SCHEMAS: dict[str, dict[str, tuple[Check, bool]]] = {
    "auth": {"user": (uid, True), "secret": (text(128, 16), True),
             "v": (integer(1, 1000), True), "client": (text(40), False)},
    "ping": {"c": (number(0, 1e14), False)},
    "pong": {"c": (number(0, 1e14), False)},
    "profile": {"name": (display_name, False), "pet": (display_name, False),
                "skin": (skin_id, False)},
    "settings": {"invites": (one_of(*INVITE_POLICIES), False),
                 "visits": (one_of(*VISIT_POLICIES), False),
                 "social": (boolean, False)},
    "friend_request": {"code": (friend_code, False), "user": (uid, False)},   # user: someone in your room
    "friend_accept": {"user": (uid, True)},
    "friend_decline": {"user": (uid, True)},
    "friend_remove": {"user": (uid, True)},
    "block": {"user": (uid, True)},
    "unblock": {"user": (uid, True)},
    "mute": {"user": (uid, True)},
    "unmute": {"user": (uid, True)},
    "room_create": {"name": (text(MAX_NAME), False), "access": (one_of(*ACCESS_MODES), False)},
    "room_join": {"code": (room_code, True)},
    "room_leave": {},
    "room_kick": {"user": (uid, True)},
    "room_close": {},
    "room_transfer": {"user": (uid, True)},
    "room_settings": {"access": (one_of(*ACCESS_MODES), False),
                      "members_invite": (boolean, False)},
    "invite": {"user": (uid, True)},
    "visit_invite": {"user": (uid, True)},      # "send your pet to my desktop"
    "visit_request": {"user": (uid, True)},     # "may my pet visit your desktop?"
    "invite_reply": {"id": (text(16, 1), True), "accept": (boolean, True)},
    "pet": {"x": (number(-50, 700), True), "y": (number(-5, 400), True),
            "d": (one_of(-1, 1), True), "a": (one_of(*ANIMATIONS), True),
            "act": (text(16), False)},
    "emote": {"name": (one_of(*EMOTES), True)},
    "play_with": {"user": (uid, True), "kind": (one_of(*REQUEST_KINDS), True)},
    "say": {"to": (uid, True), "text": (text(MAX_TEXT, 1), True)},
    "gift": {"to": (uid, True), "item": (one_of(*GIFT_ITEMS), True)},
    "activity": {"op": (one_of("start", "cancel"), True),
                 "kind": (one_of(*ACTIVITY_KINDS), False),   # required for "start"
                 "minutes": (integer(1, 60), False)},
    "input": {"k": (one_of(*INPUT_KINDS), True), "x": (number(-50, 700), False),
              "y": (number(-5, 400), False), "n": (integer(0, 64), False)},
    "delete_account": {"confirm": (one_of("DELETE"), True)},
}


def parse(raw: str | bytes) -> dict:
    """Decode one frame. Raises ProtocolError for anything that is not a JSON object."""
    if isinstance(raw, bytes):
        raise ProtocolError("binary_not_allowed")
    if len(raw.encode("utf-8", "ignore")) > MAX_MESSAGE_BYTES:
        raise ProtocolError("too_large")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:      # RecursionError: absurdly deep nesting
        raise ProtocolError("bad_json") from exc
    if not isinstance(data, dict):
        raise ProtocolError("bad_json", "expected an object")
    return data


def validate_client_message(data: dict) -> dict:
    """Return a cleaned copy containing only known fields, or raise ProtocolError."""
    kind = data.get("t")
    schema = CLIENT_SCHEMAS.get(kind) if isinstance(kind, str) else None
    if schema is None:
        raise ProtocolError("unknown_type")
    out: dict[str, Any] = {"t": kind}
    request_id = data.get("rid")
    if request_id is not None:
        if not isinstance(request_id, (int, str)) or isinstance(request_id, bool) or len(str(request_id)) > 16:
            raise ProtocolError("bad_field", "rid")
        out["rid"] = request_id
    extra = set(data) - set(schema) - {"t", "rid"}
    if extra:
        raise ProtocolError("unknown_field", sorted(extra)[0][:20])
    for name, (check, required) in schema.items():
        if name in data and data[name] is not None:
            try:
                out[name] = check(data[name])
            except ProtocolError as exc:
                raise ProtocolError(exc.code, f"{name}: {exc.detail}") from None
        elif required:
            raise ProtocolError("missing_field", name)
    return out


def dumps(message: dict) -> str:
    return json.dumps(message, separators=(",", ":"), ensure_ascii=False)


def clean_name(raw: str | None, fallback: str = "Tiger") -> str:
    """Display names: printable, trimmed, at most MAX_NAME characters."""
    if not isinstance(raw, str):
        return fallback
    cleaned = " ".join(_CONTROL.sub("", raw).split())[:MAX_NAME]
    return cleaned or fallback
