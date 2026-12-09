"""Accounts, authentication, friends, blocking, presence, limits (real server, real sockets)."""

import asyncio
import json
import urllib.error
import urllib.request

import pytest
import websockets

from helpers import TestClient, befriend


def run(coro):
    return asyncio.run(coro)


def test_register_and_connect(server):
    acct = server.register("Ana", "Mochi", "bunny")
    assert len(acct["user"]) == 32 and len(acct["secret"]) >= 40
    assert len(acct["friend_code"]) == 9 and acct["friend_code"][4] == "-"

    async def go():
        c = TestClient(server, acct)
        w = await c.connect()
        assert w["you"]["name"] == "Ana" and w["you"]["pet"] == "Mochi" and w["you"]["skin"] == "bunny"
        assert w["friends"] == [] and w["room"] is None
        await c.close()
    run(go())


def test_secret_is_not_stored_in_plain_text(server):
    acct = server.register("Ana")
    row = server.db._one("SELECT * FROM users WHERE id=?", (acct["user"],))
    assert acct["secret"] not in json.dumps(dict(row))


def test_bad_credentials_and_lockout(make_server):
    s = make_server(auth_failures_per_10min=3)
    acct = s.register("Ana")

    async def go():
        for _ in range(3):
            c = TestClient(s, acct)
            with pytest.raises(AssertionError):
                await c.connect(secret="x" * 40)
            closed = await c.wait_closed()
            assert closed.rcvd.code == 4003
        # the address is now locked out, even with the right secret
        c = TestClient(s, acct)
        with pytest.raises(AssertionError):
            await c.connect()
        assert (await c.wait_closed()).rcvd.code == 4008
    run(go())


def test_must_authenticate_first_and_timeout(make_server):
    s = make_server(auth_timeout=0.5)

    async def go():
        c = TestClient(s, {"user": "0" * 32, "friend_code": "", "secret": ""})
        await c.connect_raw()
        await c.send(t="emote", name="heart")
        assert (await c.wait_closed()).rcvd.code == 4002
        c2 = TestClient(s, {"user": "0" * 32, "friend_code": "", "secret": ""})
        await c2.connect_raw()
        assert (await c2.wait_closed(3)).rcvd.code == 4001
    run(go())


def test_version_mismatch(server):
    acct = server.register("Ana")

    async def go():
        c = TestClient(server, acct)
        with pytest.raises(AssertionError):
            await c.connect(v=99)
        assert (await c.wait_closed()).rcvd.code == 4005
    run(go())


def test_browser_origins_are_refused(server):
    async def go():
        with pytest.raises(websockets.exceptions.InvalidStatus):
            await websockets.connect(server.ws, origin="https://evil.example")
    run(go())


def test_registration_limits_and_key(make_server):
    s = make_server(register_per_hour=3, registration_key="letmein")  # failed attempts count too
    with pytest.raises(urllib.error.HTTPError) as e:
        s.register("Ana")
    assert e.value.code == 403
    s.register("Ana", key="letmein")
    s.register("Bo", key="letmein")
    with pytest.raises(urllib.error.HTTPError) as e:
        s.register("Cy", key="letmein")
    assert e.value.code == 429


def test_registration_rejects_oversized_and_garbage(server):
    req = urllib.request.Request(server.http + "/v1/register", data=b"x" * 5000, method="POST",
                                 headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 413
    req = urllib.request.Request(server.http + "/v1/register", data=b"[1,2]", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 400


def test_no_api_explorer_exposed(server):
    for path in ("/docs", "/openapi.json", "/redoc"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(server.http + path)
        assert e.value.code == 404


def test_friend_flow_presence_and_levels(server):
    a, b = server.register("Ana"), server.register("Bo")

    async def go():
        ca, cb = TestClient(server, a), TestClient(server, b)
        await ca.connect()
        await cb.connect()
        await befriend(ca, cb)
        # presence: Bo goes offline, Ana is told
        await cb.close()
        p = await ca.expect("presence", where=lambda m: m["user"] == cb.id and not m["online"])
        assert p["online"] is False
        # reconnect and see the friendship, the level and that Ana is online
        cb2 = TestClient(server, b)
        w = await cb2.connect()
        assert [f["name"] for f in w["friends"]] == ["Ana"]
        assert w["friends"][0]["online"] is True and w["friends"][0]["level"] == 1
        await ca.expect("presence", where=lambda m: m["user"] == cb.id and m["online"])
        await ca.close()
        await cb2.close()
    run(go())


def test_mutual_requests_auto_accept_and_errors(server):
    a, b = server.register("Ana"), server.register("Bo")

    async def go():
        ca, cb = TestClient(server, a), TestClient(server, b)
        await ca.connect()
        await cb.connect()
        assert (await ca.request(t="friend_request", code=ca.code))["code"] == "that_is_you"
        assert (await ca.request(t="friend_request", code="ZZZZ-ZZZZ"))["code"] == "no_such_code"
        assert (await ca.request(t="friend_request", code="not a code"))["code"] == "bad_field"
        assert (await ca.request(t="friend_request", code=cb.code))["result"] == "sent"
        assert (await cb.request(t="friend_request", code=ca.code))["result"] == "accepted"
        assert (await ca.request(t="friend_request", code=cb.code))["code"] == "already_friends"
        await ca.close()
        await cb.close()
    run(go())


def test_decline_remove_and_block(server):
    a, b = server.register("Ana"), server.register("Bo")

    async def go():
        ca, cb = TestClient(server, a), TestClient(server, b)
        await ca.connect()
        await cb.connect()
        await ca.request(t="friend_request", code=cb.code)
        await cb.expect("friends", where=lambda m: m["incoming"])
        await cb.request(t="friend_decline", user=ca.id)
        m = await ca.expect("friends", where=lambda m: not m["outgoing"])
        assert m["friends"] == []
        await befriend(ca, cb)
        await ca.request(t="friend_remove", user=cb.id)
        m = await cb.expect("friends", where=lambda m: not m["friends"])
        # blocking: Bo blocks Ana; her new request is silently swallowed and never shown
        await cb.request(t="block", user=ca.id)
        r = await ca.request(t="friend_request", code=cb.code)
        assert r["t"] == "ok" and r["result"] == "sent"          # she is not told
        await cb.none("friends", where=lambda m: m["incoming"], wait=0.3)
        assert server.db.has_block(ca.id, cb.id)
        await cb.request(t="unblock", user=ca.id)
        await ca.close()
        await cb.close()
    run(go())


def test_direct_messages_friends_only_mute_and_limits(server):
    a, b, c = server.register("Ana"), server.register("Bo"), server.register("Cy")

    async def go():
        ca, cb, cc = TestClient(server, a), TestClient(server, b), TestClient(server, c)
        for x in (ca, cb, cc):
            await x.connect()
        await befriend(ca, cb)
        assert (await ca.request(t="say", to=cc.id, text="hi"))["code"] == "not_friends"
        assert (await ca.request(t="say", to=cb.id, text="x" * 121))["code"] == "too_long"
        assert (await ca.request(t="say", to=cb.id, text="hello\x00 there"))["t"] == "ok"
        m = await cb.expect("message")
        assert m["text"] == "hello there" and m["name"] == "Ana"
        # muted: delivery silently stops, sender still sees ok
        await cb.request(t="mute", user=ca.id)
        assert (await ca.request(t="say", to=cb.id, text="still there?"))["t"] == "ok"
        await cb.none("message")
        await cb.request(t="unmute", user=ca.id)
        # rate limit: 4 burst then refused
        codes = []
        for i in range(8):
            codes.append((await ca.request(t="say", to=cb.id, text=f"m{i}"))["t"])
        assert "error" in codes
        for x in (ca, cb, cc):
            await x.close()
    run(go())


def test_invalid_and_hostile_messages(server):
    a = server.register("Ana")

    async def go():
        c = TestClient(server, a)
        await c.connect()
        for bad in ("not json", "[1]", json.dumps({"t": "nope"}), json.dumps({"t": "emote"}),
                    json.dumps({"t": "emote", "name": "heart", "extra": 1}),
                    json.dumps({"t": "pet", "x": "NaN", "y": 0, "d": 1, "a": "idle"}),
                    json.dumps({"t": "pet", "x": 1e99, "y": 0, "d": 1, "a": "idle"}),
                    json.dumps({"t": "pet", "x": 1, "y": 0, "d": 1, "a": "rm -rf"}),
                    json.dumps({"t": "friend_request", "code": {"$ne": 1}}),
                    json.dumps({"t": "say", "to": "../x", "text": "hi"})):
            await c.raw(bad)
            err = await c.expect("error")
            assert err["code"], bad
        # connection survives all of that
        assert (await c.request(t="ping"))["t"] == "ok"
        await c.close()
    run(go())


def test_oversized_frames_close_the_connection(server):
    a = server.register("Ana")

    async def go():
        c = TestClient(server, a)
        await c.connect()
        await c.raw("x" * 20000)         # uvicorn's ws_max_size (8 KB) closes the socket
        closed = await c.wait_closed()
        assert closed.rcvd.code == 1009
    run(go())


def test_binary_frames_are_rejected(server):
    a = server.register("Ana")

    async def go():
        c = TestClient(server, a)
        await c.connect()
        await c.raw(b"\x00\x01")
        assert (await c.expect("error"))["code"] == "binary_not_allowed"
        await c.close()
    run(go())


def test_flood_is_rate_limited_then_disconnected(server):
    a = server.register("Ana")

    async def go():
        c = TestClient(server, a)
        await c.connect()
        for _ in range(200):
            await c.send(t="emote", name="heart")
        closed = await c.wait_closed(5)
        assert closed.rcvd.code == 1008
        assert server.hub.stats["rate_limited"] > 0
    run(go())


def test_heartbeat_drops_silent_clients_and_keeps_live_ones(make_server):
    s = make_server(heartbeat=0.3, heartbeat_timeout=1.0)
    a, b = s.register("Ana"), s.register("Bo")

    async def go():
        live, dead = TestClient(s, a), TestClient(s, b)
        dead.auto_pong = False
        await live.connect()
        await dead.connect()
        await asyncio.sleep(2.0)
        assert dead.closed is not None and dead.closed.rcvd.code == 4007
        assert live.closed is None
        # the live client's pongs are what keep it alive; it got several pings
        assert any(m["t"] == "ping" for m in live.inbox)
        await live.close()
    run(go())


def test_session_expires_and_client_can_sign_in_again(make_server):
    s = make_server(session_seconds=0.8, heartbeat=0.2)
    a = s.register("Ana")

    async def go():
        c = TestClient(s, a)
        await c.connect()
        await c.expect("session_expired", timeout=3)
        assert (await c.wait_closed()).rcvd.code == 4006
        c2 = TestClient(s, a)
        await c2.connect()
        await c2.close()
    run(go())


def test_second_login_replaces_the_first(server):
    a = server.register("Ana")

    async def go():
        c1, c2 = TestClient(server, a), TestClient(server, a)
        await c1.connect()
        await c2.connect()
        await c1.expect("replaced")
        assert (await c1.wait_closed()).rcvd.code == 4004
        assert c2.closed is None
        await c2.close()
    run(go())


def test_delete_account_removes_everything(server):
    a, b = server.register("Ana"), server.register("Bo")

    async def go():
        ca, cb = TestClient(server, a), TestClient(server, b)
        await ca.connect()
        await cb.connect()
        await befriend(ca, cb)
        await cb.request(t="mute", user=ca.id)
        assert (await ca.request(t="delete_account", confirm="nope"))["code"] == "bad_field"
        await ca.send(t="delete_account", confirm="DELETE")
        await ca.expect("account_deleted")
        await cb.expect("friends", where=lambda m: not m["friends"])
        assert server.db.user(ca.id) is None
        assert server.db.friends_of(cb.id) == []
        assert server.db._one("SELECT COUNT(*) n FROM mutes")["n"] == 0
        c = TestClient(server, a)
        with pytest.raises(AssertionError):
            await c.connect()
        await cb.close()
    run(go())


def test_data_survives_a_server_restart(make_server, tmp_path):
    s = make_server()
    a, b = s.register("Ana"), s.register("Bo")

    async def phase1():
        ca, cb = TestClient(s, a), TestClient(s, b)
        await ca.connect()
        await cb.connect()
        await befriend(ca, cb)
        await ca.close()
        await cb.close()
    run(phase1())
    s.stop()
    s2 = make_server()          # same database file, new process-equivalent

    async def phase2():
        ca = TestClient(s2, a)
        w = await ca.connect()
        assert [f["name"] for f in w["friends"]] == ["Bo"]
        await ca.close()
    run(phase2())
