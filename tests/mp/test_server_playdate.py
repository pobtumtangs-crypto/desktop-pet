"""Hosting a playdate on this computer, and joining it with only the room code."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

import pytest

from helpers import TestClient
from test_server_rooms import close_all, run
from tigerpet.net.host import HostError, LocalHost


def post(base, body):
    req = urllib.request.Request(base + "/v1/register", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


async def open_room(server, access="code"):
    host = TestClient(server, server.register("Mia", key=server.cfg.registration_key))
    await host.connect()
    await host.send(t="room_create", access=access)
    room = (await host.expect("room"))["room"]
    return host, room


def test_the_room_code_lets_a_friend_sign_up(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, room = await open_room(s)
        status, acct = post(s.http, {"name": "Ben", "pet": "Biscuit", "skin": "bunny", "code": room["code"].lower()})
        assert status == 201 and acct["secret"]
        ben = TestClient(s, acct)
        await ben.connect()
        await ben.request(t="room_join", code=room["code"])
        await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
        await close_all(ben, host)
    run(go())


@pytest.mark.parametrize("body", [{"name": "Ben"}, {"name": "Ben", "code": "ZZZZZZ"}, {"name": "Ben", "code": 5},
                                  {"name": "Ben", "key": "wrong"}, {"name": "Ben", "code": "x" * 400}])
def test_without_the_right_code_signing_up_is_refused(make_server, body):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, _ = await open_room(s)
        status, _ = post(s.http, body)
        assert status in (400, 403, 413)
        await close_all(host)
    run(go())


def test_a_friends_only_room_code_does_not_open_sign_up(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, room = await open_room(s, access="friends")
        assert post(s.http, {"name": "Ben", "code": room["code"]})[0] == 403
        await close_all(host)
    run(go())


def test_guessing_codes_is_cut_off(make_server):
    s = make_server(registration_key="k" * 20, auth_failures_per_10min=3)

    async def go():
        host, room = await open_room(s)
        for code in ("AAAAAA", "BBBBBB", "CCCCCC"):
            assert post(s.http, {"name": "Ben", "code": code})[0] == 403
        assert post(s.http, {"name": "Ben", "code": room["code"]})[0] == 429   # even the right one, for a while
        await close_all(host)
    run(go())


# ------------------------------------------------------------------ hosting
def get(url):
    with urllib.request.urlopen(url, timeout=3) as r:
        return r.read().decode()


def test_hosting_starts_serves_and_stops(tmp_path):
    h = LocalHost(tmp_path, discover=False)
    assert not h.running
    info = h.start("Mia")
    try:
        assert h.running and 8765 <= info.port <= 8775 and len(info.key) >= 16
        assert get(f"http://127.0.0.1:{info.port}/healthz") == "ok"
        assert (tmp_path / "playdate.db").exists()
        status, acct = post(f"http://127.0.0.1:{info.port}", {"name": "Mia", "key": info.key})
        assert status == 201
    finally:
        h.stop()
    assert not h.running
    with pytest.raises(OSError):
        get(f"http://127.0.0.1:{info.port}/healthz")


def test_a_busy_port_moves_hosting_to_the_next_one(tmp_path):
    blocker = socket.socket()
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        blocker.bind(("0.0.0.0", 8765))
        blocker.listen()
    except OSError:
        blocker.close()
        pytest.skip("port 8765 is already taken on this machine")
    h = LocalHost(tmp_path, discover=False)
    try:
        assert h.start("Mia").port > 8765
    finally:
        h.stop()
        blocker.close()


def test_each_playdate_gets_a_fresh_key(tmp_path):
    h = LocalHost(tmp_path, discover=False)
    k1 = h.start("Mia").key
    h.stop()
    k2 = h.start("Mia").key
    h.stop()
    assert k1 != k2


def test_hosting_twice_is_refused(tmp_path):
    h = LocalHost(tmp_path, discover=False)
    h.start("Mia")
    try:
        with pytest.raises(HostError):
            h.start("Mia")
    finally:
        h.stop()


# --------------------------------------------------------------- people in the same playdate
async def two_in_a_room(server):
    host, room = await open_room(server)
    guest = TestClient(server, server.register("Ben", key=server.cfg.registration_key))
    await guest.connect()
    await guest.request(t="room_join", code=room["code"])
    await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
    return host, guest


def test_people_in_the_same_playdate_can_chat_and_give_without_being_friends(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, guest = await two_in_a_room(s)
        assert (await guest.request(t="say", to=host.id, text="hi Mia"))["t"] == "ok"
        assert (await host.expect("message"))["text"] == "hi Mia"
        assert (await guest.request(t="gift", to=host.id, item="fish"))["t"] == "ok"
        assert (await host.expect("gift"))["item"] == "fish"
        await guest.request(t="room_leave")
        assert (await guest.request(t="say", to=host.id, text="still?"))["code"] == "not_friends"
        await close_all(guest, host)
    run(go())


def test_a_block_stops_chat_inside_a_playdate(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, guest = await two_in_a_room(s)
        await host.request(t="block", user=guest.id)
        assert (await guest.request(t="say", to=host.id, text="hey"))["code"] == "not_friends"
        await close_all(guest, host)
    run(go())


def test_be_friends_with_someone_in_the_playdate_without_their_code(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, guest = await two_in_a_room(s)
        assert (await guest.request(t="friend_request", user=host.id))["result"] == "sent"
        await host.expect("friends", where=lambda m: any(r["id"] == guest.id for r in m.get("incoming", [])))
        await host.request(t="friend_accept", user=guest.id)
        await guest.expect("friends", where=lambda m: any(f["id"] == host.id for f in m.get("friends", [])))
        assert (await guest.request(t="friend_request"))["code"] == "missing_field"
        await close_all(guest, host)
    run(go())


def test_be_friends_by_id_needs_the_same_room(make_server):
    s = make_server(registration_key="k" * 20)

    async def go():
        host, _ = await open_room(s)
        other = TestClient(s, s.register("Cy", key=s.cfg.registration_key))
        await other.connect()
        assert (await other.request(t="friend_request", user=host.id))["code"] == "not_a_member"
        await close_all(other, host)
    run(go())
