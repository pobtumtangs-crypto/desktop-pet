"""Shared activities and the social director, simulated without any network."""

import random

import pytest

from tigerpet_net import sim
from tigerpet_net import activities  # noqa: F401
from tigerpet_net.protocol import ROOM_H, ROOM_W

DT = 0.05
IDS = [f"p{i}" for i in range(8)]


def make(kind, n=3, seed=1, **params):
    return sim.create(kind, IDS[:n], random.Random(seed), starts={u: 100.0 + 40 * i for i, u in enumerate(IDS[:n])},
                      **params)


def poses_ok(act):
    for uid, p in act.pets().items():
        assert -120 <= p["x"] <= ROOM_W + 1 and 0 <= p["y"] <= ROOM_H, (uid, p)
        assert p["d"] in (-1, 1) and isinstance(p["a"], str)


def play(act, seconds=200.0):
    """Run to the end."""
    t = 0.0
    while not act.finished and t < seconds:
        act.step(DT)
        t += DT
        poses_ok(act)
    assert act.finished, f"{act.kind} never finished"
    return t


def test_every_kind_is_registered():
    assert set(sim.REGISTRY) == {"pomodoro", "movie", "group_sleep", "group_dance", "celebrate", "photo", "toy"}


def test_pomodoro_and_movie_are_quiet_shared_timers():
    p = make("pomodoro", 2, minutes=1)
    assert p.state()["ph"] == "focus" and p.summary()["quiet"] and p.pets() == {}
    for _ in range(int(61 / DT)):
        p.step(DT)
    assert p.state()["ph"] == "break"
    play(p, 200)
    assert p.result["completed"]
    m = make("movie", 3, minutes=1)
    assert m.pets() == {} and m.state()["left"] > 50
    play(m, 100)
    assert m.result["completed"]


@pytest.mark.parametrize("kind,anim", [("group_sleep", "sleep"), ("group_dance", "dance"), ("celebrate", "celebrate"),
                                       ("photo", "sit")])
def test_group_activities_gather_then_hold_a_pose(kind, anim):
    act = make(kind, 4)
    seen = set()
    for _ in range(int(120 / DT)):
        act.step(DT)
        poses_ok(act)
        seen |= {p["a"] for p in act.pets().values()}
        if act.finished:
            break
    assert act.finished and anim in seen and "walk" in seen or kind == "photo"
    xs = sorted(p["x"] for p in act.pets().values())
    assert all(b - a >= 20 for a, b in zip(xs, xs[1:])), xs             # nobody stands on anybody


def test_group_photo_countdown_and_flash():
    act = make("photo", 3)
    states = []
    for _ in range(int(20 / DT)):
        act.step(DT)
        states.append(act.state())
        if act.finished:
            break
    assert any(s.get("n") == 3 for s in states) and any(s.get("shot") for s in states)
    assert set(states[-1]["spots"]) == set(act.members)


def test_shared_toy_moves_and_ends():
    act = make("toy", 3)
    xs = set()
    for _ in range(int(20 / DT)):
        act.step(DT)
        xs.add(round(act.state()["ball"][0] / 20))
    assert len(xs) > 2
    u = act.members[0]
    act.bodies[u].x = act.ball[0]
    target = 580.0 if act.ball[0] < 300 else 20.0
    act.input(u, "toy", {"x": target})
    assert (act.ball[2] > 0) == (target > 300)
    play(act, 100)
    assert act.result["completed"]


def test_cancelling_and_dropping_players():
    act = make("celebrate", 3)
    act.cancel("cancelled by the host")
    assert act.finished and act.result["cancelled"]
    act = make("group_dance", 3)
    act.drop(act.members[0])
    assert not act.finished                                      # 2 players are still enough
    act.drop(act.members[0])
    assert act.finished


# ---------------------------------------------------------------- social
from tigerpet_net.social import CALM_ANIMS, SocialDirector  # noqa: E402


def views(n, x0=100.0, step=120.0, social=True, **kw):
    return [{"uid": IDS[i], "x": x0 + i * step, "y": 0.0, "d": 1, "a": "idle", "act": "", "social": social,
             "locked": False, **kw} for i in range(n)]


def run_director(d, pets, seconds, level=lambda a, b: 4):
    events, posed = [], {}
    for _ in range(int(seconds / DT)):
        poses, ev = d.step(DT, pets, level)
        events += ev
        for u, p in poses.items():
            posed[u] = p
            assert 0 <= p["x"] <= ROOM_W and 0 <= p["y"] < 60, p
    return events, posed


def test_pets_greet_the_first_time_they_meet():
    d = SocialDirector(random.Random(1))
    events, _ = run_director(d, views(2), 40)
    assert events and events[0]["kind"] == "greet"
    assert set(events[0]["users"]) == {IDS[0], IDS[1]}


def test_interactions_are_rare_not_constant():
    d = SocialDirector(random.Random(2))
    events, _ = run_director(d, views(2), 600)                   # ten minutes
    assert 3 <= len(events) <= 20, len(events)
    starts = [e for e in events]
    assert len(starts) < 600 / 25                                # never more often than the room cooldown


def test_disabled_social_never_runs_and_stops_a_scene():
    d = SocialDirector(random.Random(3))
    events, _ = run_director(d, views(3, social=False), 200)
    assert events == []
    d = SocialDirector(random.Random(3))
    pets = views(2)
    run_director(d, pets, 14)                                    # a scene is under way
    assert d.scenes or d.met
    pets[0]["social"] = False
    d.step(DT, pets)
    assert d.scenes == []                                        # the opt-out takes effect at once


def test_busy_pets_are_left_alone():
    d = SocialDirector(random.Random(4))
    pets = views(2, a="sleep")
    assert run_director(d, pets, 120)[0] == []
    pets = views(2, locked=True)
    assert run_director(d, pets, 120)[0] == []


def test_strangers_only_get_polite_interactions_and_best_friends_get_cuddles():
    kinds_stranger, kinds_best = set(), set()
    for seed in range(25):
        d = SocialDirector(random.Random(seed))
        ev, _ = run_director(d, views(2), 900, level=lambda a, b: 0)
        kinds_stranger |= {e["kind"] for e in ev}
        d = SocialDirector(random.Random(seed))
        ev, _ = run_director(d, views(2), 900, level=lambda a, b: 4)
        kinds_best |= {e["kind"] for e in ev}
    assert kinds_stranger <= {"greet", "wave", "celebrate"}, kinds_stranger
    assert {"cuddle", "headbump", "groom", "share_food", "play_fight", "follow", "chase", "copy", "dance"} <= kinds_best


def test_scenes_never_overlap_and_meeting_points_keep_clear_of_bystanders():
    d = SocialDirector(random.Random(6))
    pets = views(3, x0=200.0, step=150.0)
    seen = 0
    for _ in range(int(400 / DT)):
        poses, ev = d.step(DT, pets, lambda a, b: 4)
        for e in ev:
            seen += 1
            if len(e["users"]) != 2:
                continue
            bystander = next(u for u in IDS[:3] if u not in e["users"])
            if e["kind"] not in ("follow", "chase", "group_sleep", "celebrate"):
                scene = d.scenes[0]
                spot = (getattr(scene, "spot_a", None) or getattr(scene, "base_a", None))
                if spot is not None:
                    assert abs(spot - pets[IDS[:3].index(bystander)]["x"]) > 14
        assert len(d.scenes) <= 1
    assert seen >= 3


def test_group_scenes_with_three_or_more():
    kinds = set()
    for seed in range(40):
        d = SocialDirector(random.Random(seed))
        ev, _ = run_director(d, views(4, x0=150, step=90), 600)
        kinds |= {e["kind"] for e in ev}
    assert {"celebrate", "group_sleep"} <= kinds


def test_pair_scene_poses_face_each_other_without_crossing():
    d = SocialDirector(random.Random(1))
    pets = views(2, x0=400.0, step=-300.0)                       # initiator starts on the right
    _, posed = run_director(d, pets, 25)
    a, b = IDS[0], IDS[1]
    # whoever started on the right ends on the right: they never walk through each other
    assert posed[a]["x"] > posed[b]["x"]
