"""Message validation: nothing hostile gets through, and nothing but ProtocolError ever comes out."""

import json
import random
import time

import pytest

from tigerpet_net.protocol import (CLIENT_SCHEMAS, MAX_MESSAGE_BYTES, ProtocolError, clean_name, parse,
                                   validate_client_message)


def valid(**m):
    return validate_client_message(m)


def test_realistic_heartbeat_timestamps_validate():
    assert valid(t="ping", c=round(time.time() * 1000.0, 1))["t"] == "ping"
    assert valid(t="pong", c=round(time.time() * 1000.0, 1))["t"] == "pong"


def test_cleaning_and_whitelisting():
    m = valid(t="say", to="a" * 32, text="  hi \x00there\x07 ")
    assert m == {"t": "say", "to": "a" * 32, "text": "hi there"}
    assert valid(t="friend_request", code="abcd-2346")["code"] == "ABCD-2346"
    assert valid(t="room_join", code="abc234")["code"] == "ABC234"
    assert valid(t="pet", x=10, y=0, d=1, a="walk")["x"] == 10.0


@pytest.mark.parametrize("bad", [
    {"t": "pet", "x": float("nan"), "y": 0, "d": 1, "a": "idle"},
    {"t": "pet", "x": 0, "y": 0, "d": 2, "a": "idle"},
    {"t": "pet", "x": True, "y": 0, "d": 1, "a": "idle"},
    {"t": "say", "to": "g" * 32, "text": "x"},                      # ids are hex
    {"t": "say", "to": "a" * 32, "text": ""},
    {"t": "say", "to": "a" * 32, "text": "x" * 121},
    {"t": "say", "to": "a" * 32, "text": ["x"]},
    {"t": "friend_request", "code": "OOOO-0000"},                   # look-alike characters are not in the alphabet
    {"t": "room_join", "code": "ABC23"},
    {"t": "emote", "name": "middle_finger"},
    {"t": "activity", "op": "start", "kind": "rm -rf"},
    {"t": "settings", "invites": "everyone"},
    {"t": "profile", "name": "x" * 25},
    {"t": "delete_account", "confirm": "yes"},
    {"t": "input", "k": "jump", "n": -1},
    {"t": "auth", "user": "a" * 32, "secret": "short", "v": 1},
    {"t": "ping", "extra": 1},
    {"t": ["pet"]},
    {"t": "__proto__"},
    {},
])
def test_hostile_messages_are_refused(bad):
    with pytest.raises(ProtocolError):
        validate_client_message(bad)


def test_parse_limits():
    with pytest.raises(ProtocolError, match="too_large"):
        parse("x" * (MAX_MESSAGE_BYTES + 1))
    with pytest.raises(ProtocolError):
        parse(b"binary")
    with pytest.raises(ProtocolError):
        parse("[1,2,3]")
    with pytest.raises(ProtocolError):
        parse("{" * 3000)
    with pytest.raises(ProtocolError):
        parse("[" * 1500 + "]" * 1500)                               # deep nesting is not a crash


def test_fuzzing_never_raises_anything_else():
    rng = random.Random(1234)
    junk = [None, True, False, 0, -1, 1.5, 1e308, "", "x", "a" * 32, "ABCD-2346", [], {}, [1], {"a": 1}, "\x00", "é" * 30]
    types = list(CLIENT_SCHEMAS) + ["nope", None, 3]
    accepted = 0
    for _ in range(20000):
        msg = {"t": rng.choice(types)}
        for _ in range(rng.randint(0, 5)):
            msg[rng.choice(["user", "code", "x", "y", "d", "a", "text", "to", "name", "kind", "op", "k", "id",
                            "accept", "c", "secret", "v", "rid", "zzz"])] = rng.choice(junk)
        try:
            out = validate_client_message(msg)
            accepted += 1
            json.dumps(out)
        except ProtocolError:
            pass
    assert accepted < 20000


def test_clean_name():
    assert clean_name("  Mochi \n the   Tiger ") == "Mochi the Tiger"
    assert clean_name("x" * 99) == "x" * 24
    assert clean_name(None, "Tiger") == "Tiger" and clean_name("\x00\x01") == "Tiger"


@pytest.mark.parametrize("msg", [
    {"t": "activity", "op": "start", "kind": "tag"},
    {"t": "activity", "op": "start", "kind": "race"},
    {"t": "activity", "op": "start", "kind": "pomodoro", "teams": True},
    {"t": "auto", "on": True},
    {"t": "input", "k": "jump"},
])
def test_minigame_messages_are_gone(msg):
    with pytest.raises(ProtocolError):
        validate_client_message(msg)


def test_shared_toy_input_still_accepted_and_protocol_bumped():
    from tigerpet_net.protocol import PROTOCOL_VERSION
    assert valid(t="input", k="toy", x=200)["k"] == "toy"
    assert PROTOCOL_VERSION == 2
    import tigerpet.net.client as client
    assert client.PROTOCOL_VERSION == PROTOCOL_VERSION
