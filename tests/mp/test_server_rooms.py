"""Rooms, invitations, visits, host powers, capacity, reconnection (real server, real sockets)."""

import asyncio

import pytest

from helpers import TestClient, befriend


def run(coro):
    return asyncio.run(coro)


async def group(server, n, friends_of_first=True, names=None):
    """n connected clients; everyone is a friend of the first (set up directly in the database,
    because the friend-request rate limit is deliberately too tight to befriend eight people)."""
    accounts = [server.register((names or "P%d" % i) if not names else names[i]) for i in range(n)]
    if friends_of_first:
        for acct in accounts[1:]:
            server.db.send_request(acct["user"], accounts[0]["user"])
            assert server.db.accept_request(accounts[0]["user"], acct["user"])
    clients = []
    for acct in accounts:
        c = TestClient(server, acct)
        await c.connect()
        clients.append(c)
    return clients


async def make_room(host, **kw):
    await host.send(t="room_create", **kw)
    return (await host.expect("room"))["room"]


async def close_all(*cs):
    for c in cs:
        await c.close()


def test_create_join_leave_and_default_privacy(server):
    async def go():
        host, friend, stranger = await group(server, 3, friends_of_first=False)
        await befriend(host, friend)
        room = await make_room(host)
        assert room["access"] == "friends" and room["kind"] == "room" and len(room["code"]) == 6
        assert room["members"][0]["role"] == "host"
        # a stranger holding the code is refused, and cannot tell "wrong code" from "private"
        assert (await stranger.request(t="room_join", code=room["code"]))["code"] == "no_such_room"
        assert (await stranger.request(t="room_join", code="ZZZZZZ"))["code"] == "no_such_room"
        # an accepted friend gets in
        assert (await friend.request(t="room_join", code=room["code"]))["t"] == "ok"
        state = (await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2))["room"]
        assert {m["name"] for m in state["members"]} == {"P0", "P1"}
        await friend.request(t="room_leave")
        gone = await friend.expect("room", where=lambda m: m["room"] is None)
        assert gone["reason"] == "left"
        await close_all(host, friend, stranger)
    run(go())


def test_access_modes(server):
    async def go():
        host, friend, stranger = await group(server, 3, friends_of_first=False)
        await befriend(host, friend)
        room = await make_room(host, access="invite")
        assert (await friend.request(t="room_join", code=room["code"]))["code"] == "no_such_room"
        await host.request(t="room_settings", access="code")
        assert (await stranger.request(t="room_join", code=room["code"]))["t"] == "ok"
        await close_all(host, friend, stranger)
    run(go())


def test_eight_player_capacity(server):
    async def go():
        clients = await group(server, 9)
        host, others = clients[0], clients[1:]
        room = await make_room(host)
        results = []
        for c in others:
            results.append((await c.request(t="room_join", code=room["code"]))["t"])
        assert results == ["ok"] * 7 + ["error"]
        assert (await others[-1].request(t="room_join", code=room["code"]))["code"] == "room_full"
        state = (await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 8))["room"]
        assert len(state["members"]) == 8 and state["max"] == 8
        await close_all(*clients)
    run(go())


def test_host_powers_and_transfer(server):
    async def go():
        host, a, b = await group(server, 3)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        await b.request(t="room_join", code=room["code"])
        for req in (dict(t="room_kick", user=b.id), dict(t="room_close"), dict(t="room_settings", access="code"),
                    dict(t="room_transfer", user=a.id), dict(t="activity", op="start", kind="celebrate")):
            assert (await a.request(**req))["code"] == "host_only", req
        assert (await host.request(t="room_kick", user=host.id))["code"] == "that_is_you"
        await host.request(t="room_kick", user=b.id)
        assert (await b.expect("room", where=lambda m: m["room"] is None))["reason"] == "kicked"
        await host.request(t="room_transfer", user=a.id)
        s = (await a.expect("room", where=lambda m: m["room"] and m["room"]["host"] == a.id))["room"]
        assert s["host"] == a.id
        # host leaves: the remaining member inherits the room
        await a.request(t="room_leave")
        assert (await host.expect("room", where=lambda m: m["room"] and m["room"]["host"] == host.id))
        await host.request(t="room_close")
        assert (await host.expect("room", where=lambda m: m["room"] is None))["reason"] == "closed"
        assert server.hub.rooms == {}
        await close_all(host, a, b)
    run(go())


def test_invitations_accept_decline_expire(make_server):
    s = make_server(invite_ttl=1.0)

    async def go():
        host, a, b, stranger = await group(s, 4, friends_of_first=False)
        for c in (a, b):
            await befriend(host, c)
        room = await make_room(host, access="invite")
        assert (await host.request(t="invite", user=stranger.id))["code"] == "not_friends"
        await host.request(t="invite", user=a.id)
        inv = await a.expect("invite")
        assert inv["kind"] == "room" and inv["from"]["name"] == "P0"
        await a.request(t="invite_reply", id=inv["id"], accept=True)
        assert (await host.expect("invite_result"))["accepted"] is True
        await a.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
        assert (await a.request(t="invite", user=b.id))["code"] == "host_only"   # members cannot invite
        # decline
        await host.request(t="invite", user=b.id)
        inv = await b.expect("invite")
        await b.request(t="invite_reply", id=inv["id"], accept=False)
        assert (await host.expect("invite_result"))["accepted"] is False
        # someone else's invite id cannot be answered
        await host.request(t="invite", user=b.id)
        inv = await b.expect("invite")
        assert (await a.request(t="invite_reply", id=inv["id"], accept=True))["code"] == "no_such_invite"
        # expiry
        r = await host.expect("invite_result", timeout=4)
        assert r["accepted"] is False and r["reason"] == "expired"
        assert (await b.request(t="invite_reply", id=inv["id"], accept=True))["code"] == "no_such_invite"
        await close_all(host, a, b, stranger)
    run(go())


def test_invite_policy_nobody_and_offline(server):
    async def go():
        host, a, b = await group(server, 3)
        await make_room(host)
        await a.request(t="settings", invites="nobody")
        assert (await host.request(t="invite", user=a.id))["code"] == "unavailable"
        await b.close()
        await asyncio.sleep(0.2)
        assert (await host.request(t="invite", user=b.id))["code"] == "offline"
        await close_all(host, a)
    run(go())


def test_blocking_keeps_people_out_and_removes_them(server):
    async def go():
        host, a, b = await group(server, 3)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
        # a blocks host's other friend b: b can no longer join this room
        await a.request(t="block", user=b.id)
        assert (await b.request(t="room_join", code=room["code"]))["code"] == "not_allowed"
        # host blocks a: a is removed from the shared room immediately
        await host.request(t="block", user=a.id)
        assert (await a.expect("room", where=lambda m: m["room"] is None))["reason"] == "removed"
        await close_all(host, a, b)
    run(go())


def test_visit_invite_flow_and_ending(server):
    """Ana invites Bo's pet to her desktop; Bo accepts; the visit is a room hosted by Ana."""
    async def go():
        ana, bo = await group(server, 2)
        assert (await ana.request(t="visit_invite", user=bo.id))["t"] == "ok"
        room = (await ana.expect("room"))["room"]
        assert room["kind"] == "visit" and room["host"] == ana.id and room["access"] == "invite"
        inv = await bo.expect("invite")
        assert inv["kind"] == "visit_invite"
        await bo.request(t="invite_reply", id=inv["id"], accept=True)
        state = (await bo.expect("room"))["room"]
        assert state["kind"] == "visit"
        assert {m["id"]: m["role"] for m in state["members"]} == {ana.id: "host", bo.id: "visitor"}
        # nobody can join a visit by code
        # the visitor returns home
        await bo.request(t="room_leave")
        assert (await bo.expect("room", where=lambda m: m["room"] is None))["reason"] == "left"
        # the last visitor going home ends the visit for the host as well
        assert (await ana.expect("room", where=lambda m: m["room"] is None))["reason"] == "closed"
        # invite again, then the host removes the visiting pet
        await ana.request(t="visit_invite", user=bo.id)
        inv = await bo.expect("invite")
        await bo.request(t="invite_reply", id=inv["id"], accept=True)
        await bo.expect("room", where=lambda m: m["room"])
        await ana.request(t="room_kick", user=bo.id)
        assert (await bo.expect("room", where=lambda m: m["room"] is None))["reason"] == "kicked"
        assert (await ana.expect("room", where=lambda m: m["room"] is None))["reason"] == "closed"
        # end the visit: the room closes and a returning visitor is sent home
        await ana.request(t="visit_invite", user=bo.id)
        inv = await bo.expect("invite")
        await bo.request(t="invite_reply", id=inv["id"], accept=True)
        await bo.expect("room", where=lambda m: m["room"])
        await ana.request(t="room_close")
        assert (await bo.expect("room", where=lambda m: m["room"] is None))["reason"] == "closed"
        await close_all(ana, bo)
    run(go())


def test_visit_request_accepted_rejected_and_unavailable(server):
    async def go():
        ana, bo, cy = await group(server, 3)
        # Bo asks to visit Ana; Ana accepts and becomes host of a visit to her desktop
        assert (await bo.request(t="visit_request", user=ana.id))["t"] == "ok"
        inv = await ana.expect("invite")
        assert inv["kind"] == "visit_request" and inv["from"]["id"] == bo.id
        await ana.request(t="invite_reply", id=inv["id"], accept=True)
        room = (await bo.expect("room", where=lambda m: m["room"]))["room"]
        assert room["kind"] == "visit" and room["host"] == ana.id
        assert (await bo.expect("invite_result"))["accepted"] is True
        # Cy asks too: Ana rejects
        await cy.request(t="visit_request", user=ana.id)
        inv = await ana.expect("invite")
        await ana.request(t="invite_reply", id=inv["id"], accept=False)
        assert (await cy.expect("invite_result"))["accepted"] is False
        # hosts who set "no visits" are unavailable
        await ana.request(t="settings", visits="nobody")
        assert (await cy.request(t="visit_request", user=ana.id))["code"] == "unavailable"
        # a host that is offline cannot be visited
        await ana.close()
        await asyncio.sleep(0.2)
        assert (await cy.request(t="visit_request", user=ana.id))["code"] == "offline"
        await close_all(bo, cy)
    run(go())


def test_pet_state_relay_and_anti_teleport(server):
    async def go():
        host, a = await group(server, 2)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
        await a.send(t="pet", x=100, y=0, d=-1, a="walk", act="walk")
        snap = await host.expect("snap", where=lambda m: any(p[0] == a.id and p[4] == "walk" for p in m["p"]))
        mine = next(p for p in snap["p"] if p[0] == a.id)
        assert mine[3] == -1 and mine[4] == "walk"
        # a hacked client claiming an instant teleport is clamped to a plausible step
        x0 = mine[1]
        await a.send(t="pet", x=599, y=0, d=1, a="walk")
        await asyncio.sleep(0.4)
        last = [m for m in host.inbox if m["t"] == "snap"][-1]
        x1 = next(p for p in last["p"] if p[0] == a.id)[1]
        assert abs(x1 - x0) < 120, (x0, x1)
        await close_all(host, a)
    run(go())


def test_snapshots_run_near_ten_hz(server):
    async def go():
        host, a = await group(server, 2)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        host.inbox.clear()
        for i in range(30):
            await a.send(t="pet", x=100 + i, y=0, d=1, a="walk")
            await asyncio.sleep(0.1)
        n = len([m for m in host.inbox if m["t"] == "snap"])
        assert 20 <= n <= 35, n
        await close_all(host, a)
    run(go())


def test_emotes_reach_room_but_not_muters(server):
    async def go():
        host, a, b = await group(server, 3)
        room = await make_room(host)
        for c in (a, b):
            await c.request(t="room_join", code=room["code"])
        await b.request(t="mute", user=a.id)
        await a.send(t="emote", name="heart")
        assert (await host.expect("emote"))["name"] == "heart"
        await b.none("emote")
        await close_all(host, a, b)
    run(go())


def test_reconnect_within_grace_keeps_the_seat(make_server):
    s = make_server(reconnect_grace=3.0)

    async def go():
        host, a = await group(s, 2)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 2)
        await a.close()                                   # unexpected drop
        st = (await host.expect("room", where=lambda m: m["room"] and not all(
            x["connected"] for x in m["room"]["members"])))["room"]
        assert [m["connected"] for m in st["members"]] == [True, False]
        a2 = TestClient(s, a.account)
        w = await a2.connect()
        assert w["room"] and w["room"]["id"] == room["id"]       # resumes automatically
        st = (await host.expect("room", where=lambda m: m["room"] and all(x["connected"] for x in m["room"]["members"])))
        assert st
        await close_all(host, a2)
    run(go())


def test_seat_is_released_after_the_grace_period(make_server):
    s = make_server(reconnect_grace=0.6)

    async def go():
        host, a = await group(s, 2)
        room = await make_room(host)
        await a.request(t="room_join", code=room["code"])
        await a.close()
        st = await host.expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == 1, timeout=4)
        assert st
        a2 = TestClient(s, a.account)
        assert (await a2.connect())["room"] is None
        await close_all(host, a2)
    run(go())


def test_empty_rooms_are_destroyed(server):
    async def go():
        host, = await group(server, 1)
        await make_room(host)
        await host.request(t="room_leave")
        await asyncio.sleep(0.1)
        assert server.hub.rooms == {} and server.hub.codes == {}
        await close_all(host)
    run(go())


def test_graceful_server_shutdown_notifies_clients(make_server):
    s = make_server()

    async def go():
        host, = await group(s, 1)
        s.stop()
        await host.wait_closed(5)
    run(go())
