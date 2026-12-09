"""Games, shared activities and social scenes running inside the real server."""

import asyncio

import pytest

from helpers import TestClient
from test_server_rooms import close_all, group, make_room, run
from tigerpet_net import games


@pytest.fixture(autouse=True)
def quick_games(monkeypatch):
    monkeypatch.setattr(games.Game, "countdown", 0.3)
    monkeypatch.setattr(games.Game, "result_time", 0.4)
    monkeypatch.setattr(games.Tug, "round_time", 1.5)
    monkeypatch.setattr(games.Tag, "round_time", 1.5)
    monkeypatch.setattr(games.Football, "round_time", 1.5)
    monkeypatch.setattr(games.Treasure, "round_time", 1.5)
    monkeypatch.setattr(games.Race, "round_time", 2.0)
    monkeypatch.setattr(games.HideSeek, "HIDE_TIME", 0.6)
    monkeypatch.setattr(games.HideSeek, "SEEK_TIME", 1.4)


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
        assert (await a.request(t="activity", op="start", kind="tug"))["code"] == "host_only"
        h, = await group(server, 1)
        await make_room(h)
        assert (await h.request(t="activity", op="start", kind="tag"))["code"] == "not_enough_players"
        assert (await host.request(t="activity", op="start", kind="movie"))["t"] == "ok"
        assert (await host.request(t="activity", op="start", kind="tug"))["code"] == "busy"
        r = await host.request(t="activity", op="cancel")
        assert r["t"] == "ok", r
        end = await a.expect("activity", where=lambda m: m["op"] == "end")
        assert end["result"]["cancelled"] is True
        await close_all(host, a, h)
    run(go())


def test_tug_of_war_over_the_network(server):
    async def go():
        clients, _ = await joined_room(server, 4)
        host = clients[0]
        await host.request(t="activity", op="start", kind="tug")
        for c in clients:
            start = await c.expect("activity", where=lambda m: m["op"] == "start")
            assert start["kind"] == "tug" and start["info"]["rules"] and len(start["players"]) == 4
        # during the game the server owns the pets: a client's own pet reports are ignored
        await asyncio.sleep(0.5)
        await clients[1].send(t="pet", x=5, y=0, d=1, a="idle")
        for _ in range(60):
            for c in clients:
                await c.send(t="input", k="pull")
            await asyncio.sleep(0.05)
        end = await host.expect("activity", where=lambda m: m["op"] == "end", timeout=8)
        assert end["result"]["winners"] is not None and end["kind"] == "tug"
        snaps = [m for m in host.inbox if m["t"] == "snap" and "g" in m]
        assert snaps and snaps[-1]["g"]["k"] == "tug"
        assert any(p[4] == "pull" for s in snaps for p in s["p"])
        # the room is back to normal and pets are free again
        st = (await host.expect("room", where=lambda m: m["room"] and "activity" not in m["room"]))["room"]
        assert st
        await close_all(*clients)
    run(go())


@pytest.mark.parametrize("kind", ["tag", "race", "football", "hide_seek", "treasure"])
def test_every_game_starts_and_ends_through_the_server(server, kind):
    async def go():
        clients, _ = await joined_room(server, 3)
        await clients[0].request(t="activity", op="start", kind=kind)
        end = await clients[0].expect("activity", where=lambda m: m["op"] == "end", timeout=30)
        assert end["kind"] == kind
        assert "winners" in end["result"] or end["result"].get("cancelled")
        await close_all(*clients)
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


def test_player_disconnect_mid_game_is_handled(make_server):
    s = make_server(reconnect_grace=0.4)

    async def go():
        clients, _ = await joined_room(s, 2)
        host, other = clients
        await host.request(t="activity", op="start", kind="tag")
        await host.expect("activity", where=lambda m: m["op"] == "start")
        await other.close()
        end = await host.expect("activity", where=lambda m: m["op"] == "end", timeout=5)
        assert end["result"]["cancelled"] is True               # a 2-player game cannot go on with 1
        await close_all(host)
    run(go())


def test_hide_and_seek_snapshots_never_contain_hider_positions(server):
    async def go():
        clients, _ = await joined_room(server, 3)
        await clients[0].request(t="activity", op="start", kind="hide_seek")
        await asyncio.sleep(0.8)
        for c in clients:
            await c.send(t="input", k="hide", n=2)
        await asyncio.sleep(1.5)
        snaps = [m for m in clients[0].inbox if m["t"] == "snap" and "g" in m]
        text = repr(snaps)
        assert "'spot'" not in text and "hidden_at" not in text
        await clients[0].request(t="activity", op="cancel")
        await close_all(*clients)
    run(go())


def test_eight_players_play_together(server):
    async def go():
        clients, room = await joined_room(server, 8)
        await clients[0].request(t="activity", op="start", kind="race")
        for c in clients:
            await c.expect("activity", where=lambda m: m["op"] == "start")
        for _ in range(20):
            for c in clients:
                await c.send(t="input", k="jump")
            await asyncio.sleep(0.1)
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
        snap = await host.expect("snap", where=lambda m: any(p[5] == "greet" for p in m["p"]), timeout=5)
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


def test_gifts_and_emotes_in_a_room(server):
    async def go():
        (host, a), _ = await joined_room(server, 2)
        assert (await host.request(t="gift", to=a.id, item="fish"))["t"] == "ok"
        g = await a.expect("gift")
        assert g["item"] == "fish" and g["from"] == host.id
        assert (await host.request(t="gift", to=a.id, item="gold"))["code"] == "bad_field"
        await close_all(host, a)
    run(go())
