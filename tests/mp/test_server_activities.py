"""Shared activities and social scenes running inside the real server."""

import asyncio

import pytest

from helpers import TestClient
from test_server_rooms import close_all, group, make_room, run

async def joined_room(server, n):
    clients = await group(server, n)
    room = await make_room(clients[0])
    for c in clients[1:]:
        await c.request(t="room_join", code=room["code"])
    await clients[0].expect("room", where=lambda m: m["room"] and len(m["room"]["members"]) == n)
    return clients, room


def test_start_rules_and_host_only(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        assert (await a.request(t="activity", op="start", kind="group_dance"))["code"] == "host_only"
        assert (await host.request(t="activity", op="start", kind="tag"))["t"] == "error"   # minigames are gone
        h, = await group(server, 1)
        await make_room(h)
        assert (await h.request(t="activity", op="start", kind="group_dance"))["code"] == "not_enough_players"
        assert (await host.request(t="activity", op="start", kind="movie"))["t"] == "ok"
        assert (await host.request(t="activity", op="start", kind="group_dance"))["code"] == "busy"
        r = await host.request(t="activity", op="cancel")
        assert r["t"] == "ok", r
        end = await a.expect("activity", where=lambda m: m["op"] == "end")
        assert end["result"]["cancelled"] is True
        await close_all(host, a, h)
    run(go())


def test_group_celebration_and_photo_force_poses(server):
    async def go():
        clients, _ = await joined_room(server, 3)
        host = clients[0]
        await host.request(t="activity", op="start", kind="photo")
        shot = None
        for _ in range(400):
            await asyncio.sleep(0.05)
            for m in [m for m in host.inbox if m["t"] == "snap" and m.get("g", {}).get("shot")]:
                shot = m
            if shot:
                break
        assert shot and len(shot["g"]["spots"]) == 3
        assert {p[4] for p in shot["p"]} == {"sit"}
        await host.expect("activity", where=lambda m: m["op"] == "end", timeout=10)
        await close_all(*clients)
    run(go())


def test_player_disconnect_mid_activity_is_handled(make_server):
    s = make_server(reconnect_grace=0.4)

    async def go():
        clients, _ = await joined_room(s, 2)
        host, other = clients
        await host.request(t="activity", op="start", kind="group_dance")
        await host.expect("activity", where=lambda m: m["op"] == "start")
        await other.close()
        end = await host.expect("activity", where=lambda m: m["op"] == "end", timeout=5)
        assert end["result"]["cancelled"] is True               # a 2-pet dance cannot go on with 1
        await close_all(host)
    run(go())


def test_eight_pets_dance_together(server):
    async def go():
        clients, room = await joined_room(server, 8)
        await clients[0].request(t="activity", op="start", kind="group_dance")
        for c in clients:
            await c.expect("activity", where=lambda m: m["op"] == "start")
        await asyncio.sleep(1.0)
        snap = [m for m in clients[7].inbox if m["t"] == "snap"][-1]
        assert len(snap["p"]) == 8
        await clients[0].request(t="activity", op="cancel")
        await clients[7].expect("activity", where=lambda m: m["op"] == "end")
        await close_all(*clients)
    run(go())


def test_friendship_points_grow_from_shared_activities_not_streaks(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        before = server.db.friendship_points(host.id, a.id)
        await host.request(t="activity", op="start", kind="celebrate")
        await host.expect("activity", where=lambda m: m["op"] == "end", timeout=12)
        after = server.db.friendship_points(host.id, a.id)
        assert after == before + 5.0
        await close_all(host, a)
    run(go())


def test_social_scenes_run_in_the_server_and_respect_the_opt_out(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        room = next(iter(server.hub.rooms.values()))
        room.social.next_at = 0.0
        ev = await host.expect("social", timeout=5)
        assert ev["kind"] == "greet" and set(ev["users"]) == {host.id, a.id}
        snap = await host.expect("snap", where=lambda m: any(p[4] == "nuzzle" for p in m["p"]), timeout=8)
        assert snap
        await close_all(host, a)
    run(go())

    async def opt_out():
        (host, a), _ = await joined_room(server, 2)
        await a.request(t="settings", social=False)
        room = [r for r in server.hub.rooms.values() if a.id in r.members][0]
        room.social.next_at = 0.0
        await host.none("social", wait=1.5)
        await close_all(host, a)
    run(opt_out())


def test_asking_my_pet_to_play_with_a_friend(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        r = await host.request(t="play_with", user=a.id, kind="cuddle")
        assert r["t"] == "ok" and r["ok"] is True
        ev = await a.expect("social", where=lambda m: m["kind"] == "cuddle")
        assert set(ev["users"]) == {host.id, a.id} and ev["asked"] is True
        assert (await host.expect("play_with"))["ok"] is True
        await host.expect("snap", where=lambda m: sum(p[4] == "cuddle" for p in m["p"]) == 2, timeout=8)
        assert (await host.request(t="play_with", user="b" * 32, kind="dance"))["why"] == "not_here"
        await a.request(t="settings", social=False)
        r = await host.request(t="play_with", user=a.id, kind="run_together")
        assert r["ok"] is False and r["why"] == "opted_out"
        await a.request(t="settings", social=True)
        await host.request(t="activity", op="start", kind="movie")
        await asyncio.sleep(2.1)                                 # 0.5 asks a second, 3 at once
        r = await host.request(t="play_with", user=a.id, kind="dance")
        assert r.get("why") == "busy", r
        assert (await host.request(t="play_with", user=a.id, kind="tag"))["t"] == "error"
        await close_all(host, a)
    run(go())

    async def alone():
        h, = await group(server, 1)
        assert (await h.request(t="play_with", user="c" * 32, kind="cuddle"))["code"] == "not_in_room"
        await close_all(h)
    run(alone())


def test_gifts_and_emotes_in_a_room(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        assert (await host.request(t="gift", to=a.id, item="fish"))["t"] == "ok"
        g = await a.expect("gift")
        assert g["item"] == "fish" and g["from"] == host.id
        assert (await host.request(t="gift", to=a.id, item="gold"))["code"] == "bad_field"
        await close_all(host, a)
    run(go())
