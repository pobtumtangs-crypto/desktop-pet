"""The client network layer against a real server: connect, reconnect, failure handling, state model."""

import time

import pytest

from helpers import LiveServer
from tigerpet.net import mapping
from tigerpet.net.client import CONNECTING, OFFLINE, ONLINE, RECONNECTING, NetClient
from tigerpet.net.model import MultiplayerState, Pose
from tigerpet.net.urls import UrlError, normalise


def wait_for(cond, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def collect(client, kinds, timeout=6.0, hold=None):
    """Poll until a message of one of ``kinds`` arrives (messages are kept in ``hold``)."""
    hold = hold if hold is not None else []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        hold += client.poll()
        for m in hold:
            if m.get("t") in kinds:
                hold.remove(m)
                return m
        time.sleep(0.02)
    raise AssertionError(f"no {kinds} within {timeout}s; got {[m.get('t') for m in hold]}")


@pytest.fixture
def net():
    clients = []

    def make():
        c = NetClient()
        c.min_backoff = 0.2
        c.max_backoff = 0.6
        clients.append(c)
        return c
    yield make
    for c in clients:
        c.stop()


def test_connects_authenticates_and_measures_latency(server, net):
    acct = server.register("Ana", "Mochi", "capybara")
    c = net()
    c.ping_interval = 0.2
    c.start(server.ws, acct["user"], acct["secret"])
    w = collect(c, {"welcome"})
    assert w["you"]["name"] == "Ana" and w["you"]["skin"] == "capybara"
    assert c.status == ONLINE and c.online
    assert wait_for(lambda: c.latency_ms is not None)
    assert 0 <= c.latency_ms < 500
    assert c.send({"t": "room_create"}) is True
    assert collect(c, {"room"})["room"]["kind"] == "room"
    c.stop()
    assert c.status == OFFLINE and c.send({"t": "emote", "name": "heart"}) is False


def test_sending_while_offline_drops_quietly_and_never_blocks():
    c = NetClient()
    t0 = time.monotonic()
    assert c.send({"t": "ping"}) is False
    assert c.poll() == []
    c.stop()
    assert time.monotonic() - t0 < 0.2


def test_wrong_key_is_fatal_and_not_retried(server, net):
    acct = server.register("Ana")
    c = net()
    c.start(server.ws, acct["user"], "x" * 40)
    assert wait_for(lambda: c.status == OFFLINE and c.reason == "auth_failed", 6)
    time.sleep(1.0)
    assert c.status == OFFLINE and c.attempts <= 1            # it does not hammer the server


def test_server_down_then_up_reconnects_and_resumes(make_server, net, tmp_path):
    s = make_server()
    acct = s.register("Ana")
    port = s.port
    c = net()
    c.start(s.ws, acct["user"], acct["secret"])
    collect(c, {"welcome"})
    s.stop()
    assert wait_for(lambda: c.status == RECONNECTING, 6), c.status      # a drop is always 'reconnecting'
    assert c.reason, "the user should be told why we are offline"
    assert c.send({"t": "ping"}) is False                      # nothing is queued while offline
    s2 = LiveServer(tmp_path, port=port).start()               # same database, same address
    try:
        assert wait_for(lambda: c.status == ONLINE, 15), (c.status, c.reason)
        collect(c, {"welcome"}, hold=[])
    finally:
        s2.stop()


def test_unreachable_server_does_not_crash_or_hang(net):
    c = net()
    t0 = time.monotonic()
    c.start("ws://127.0.0.1:9/v1/ws", "0" * 32, "y" * 40)
    assert time.monotonic() - t0 < 3.0                          # start() returns at once
    assert wait_for(lambda: c.status == RECONNECTING, 5)
    assert "reach" in c.reason or c.reason
    t0 = time.monotonic()
    c.stop()
    assert time.monotonic() - t0 < 3.0 and c.status == OFFLINE


def test_signed_in_elsewhere_stops_without_fighting(server, net):
    acct = server.register("Ana")
    c1, c2 = net(), net()
    c1.start(server.ws, acct["user"], acct["secret"])
    collect(c1, {"welcome"})
    c2.start(server.ws, acct["user"], acct["secret"])
    collect(c2, {"welcome"})
    assert wait_for(lambda: c1.status == OFFLINE and c1.reason == "replaced", 6)
    assert c2.status == ONLINE


def test_session_expiry_reconnects_by_itself(make_server, net):
    s = make_server(session_seconds=1.0, heartbeat=0.2)
    acct = s.register("Ana")
    c = net()
    c.start(s.ws, acct["user"], acct["secret"])
    hold = []
    collect(c, {"welcome"}, hold=hold)
    second = collect(c, {"welcome"}, timeout=8, hold=hold)       # signed in again without the user noticing
    assert second["you"]["name"] == "Ana"


def test_server_heartbeat_is_answered_by_the_client(make_server, net):
    s = make_server(heartbeat=0.2, heartbeat_timeout=0.8)
    acct = s.register("Ana")
    c = net()
    c.start(s.ws, acct["user"], acct["secret"])
    collect(c, {"welcome"})
    time.sleep(2.0)
    assert c.status == ONLINE                                  # pongs kept it alive past the timeout
    assert not any(m.get("t") == "ping" for m in c.poll())     # pings never reach the UI


def test_account_deletion_is_final(server, net):
    acct = server.register("Ana")
    c = net()
    c.start(server.ws, acct["user"], acct["secret"])
    collect(c, {"welcome"})
    c.send({"t": "delete_account", "confirm": "DELETE"})
    assert wait_for(lambda: c.status == OFFLINE and c.reason == "deleted", 6)


def test_idle_bandwidth_is_tiny(make_server, net):
    s = make_server(heartbeat=1.0)
    acct = s.register("Ana")
    c = net()
    c.start(s.ws, acct["user"], acct["secret"])
    collect(c, {"welcome"})
    b0 = c.bytes_in + c.bytes_out
    time.sleep(5)
    per_sec = (c.bytes_in + c.bytes_out - b0) / 5
    assert per_sec < 400, per_sec


# ------------------------------------------------------------- pure pieces
def test_url_normalisation_and_security():
    assert normalise("https://pets.example.com")[1] == "wss://pets.example.com/v1/ws"
    assert normalise("pets.example.com")[1] == "wss://pets.example.com/v1/ws"
    assert normalise("http://localhost:8765/")[0] == "http://localhost:8765"
    assert normalise("ws://192.168.1.20:8765/v1/ws")[1] == "ws://192.168.1.20:8765/v1/ws"
    assert normalise("https://pets.example.com/tiger/")[1] == "wss://pets.example.com/tiger/v1/ws"
    for bad in ("", "ftp://x.com", "http://pets.example.com", "ws://8.8.8.8:80", "https://", "https://a b.com"):
        with pytest.raises(UrlError):
            normalise(bad)
    assert normalise("http://pets.example.com", allow_insecure=True)[2] is False


def test_mapping_is_resolution_independent():
    x = 300.0                                                   # the middle of the room
    assert mapping.x_to_screen(x, 0, 1920) == 960
    assert round(mapping.x_to_screen(x, 0, 1366)) == 683
    assert mapping.x_to_screen(x, 1920, 1280) == 1920 + 640      # a second monitor
    for left, width in ((0, 1920), (0, 1366), (1920, 1280), (0, 3840)):
        back = mapping.x_to_logical(mapping.x_to_screen(123.4, left, width), left, width)
        assert abs(back - 123.4) < 1e-6
    assert mapping.height_to_logical(64, 2) == 32 and mapping.height_to_screen(32, 4) == 128


def snap(n, pets, g=None):
    return {"t": "snap", "n": n, "p": [[u, x, y, d, a, "", 1] for u, x, y, d, a in pets], **({"g": g} if g else {})}


def test_model_interpolates_between_snapshots_and_survives_gaps():
    m = MultiplayerState()
    m.apply({"t": "snap", "n": 1, "p": [["a" * 32, 100.0, 0.0, 1, "walk", "", 1]]}, now=10.0)
    m.apply({"t": "snap", "n": 2, "p": [["a" * 32, 140.0, 10.0, 1, "walk", "", 1]]}, now=10.1)
    mid = m.sample(now=10.2)["a" * 32]                          # 0.15 s delay -> 10.05: halfway
    assert 115 < mid.x < 125 and 3 < mid.y < 7
    assert m.sample(now=11.0)["a" * 32].x == 140.0              # a stalled stream holds the last pose
    m.apply({"t": "snap", "n": 5, "p": [["a" * 32, 150.0, 0.0, 1, "walk", "", 1]]}, now=10.4)
    assert m.seq_gaps == 2
    m.apply({"t": "snap", "n": 4, "p": [["a" * 32, 0.0, 0.0, 1, "walk", "", 1]]}, now=10.5)   # stale: ignored
    assert m.snaps[-1].seq == 5
    # a pet that teleports (script) is not smeared across the room
    m.apply({"t": "snap", "n": 6, "p": [["a" * 32, 500.0, 0.0, 1, "walk", "", 1]]}, now=10.5)
    assert m.sample(now=10.6)["a" * 32].x in (150.0, 500.0)


def test_model_tracks_room_friends_invites_and_mutes():
    m = MultiplayerState()
    you = {"id": "u" * 32, "name": "Ana", "pet": "Mochi", "skin": "bunny"}
    ev = m.apply({"t": "welcome", "you": you, "friends": [{"id": "b" * 32, "name": "Bo", "online": True, "room": False}],
                  "incoming": [], "outgoing": [], "blocked": [], "muted": [], "room": None}, 0.0)
    assert ev[0][0] == "welcome" and m.name_of("b" * 32) == "Bo" and not m.in_room
    m.apply({"t": "presence", "user": "b" * 32, "online": False, "room": False}, 1.0)
    assert m.friend("b" * 32)["online"] is False
    room = {"id": "r1", "code": "ABCDEF", "name": "x", "host": "b" * 32, "kind": "visit", "access": "invite",
            "members": [{"id": "u" * 32, "name": "Ana", "pet": "Mochi", "skin": "bunny", "role": "visitor"},
                        {"id": "b" * 32, "name": "Bo", "pet": "Kuro", "skin": "red_fox", "role": "host"}]}
    m.apply({"t": "room", "room": room}, 2.0)
    assert m.visiting and not m.hosting_visit and m.pet_name_of("b" * 32) == "Kuro" and m.skin_of("b" * 32) == "red_fox"
    m.apply({"t": "invite", "id": "i1", "kind": "room", "ttl": 5, "from": {"id": "b" * 32, "name": "Bo"}}, 3.0)
    assert "i1" in m.invites
    m.expire(9.0)
    assert m.invites == {}
    m.apply({"t": "friends", "muted": [{"id": "b" * 32, "name": "Bo"}]}, 4.0)
    assert m.apply({"t": "emote", "from": "b" * 32, "name": "heart"}, 5.0) == []
    ev = m.apply({"t": "room", "room": None, "reason": "kicked"}, 6.0)
    assert ev[0][0] == "left_room" and ev[0][1]["reason"] == "kicked" and not m.in_room
