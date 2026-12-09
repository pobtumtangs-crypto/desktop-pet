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


def run_poses(d, pets, seconds, level=lambda a, b: 4):
    """Every forced pose, as (t, uid, pose)."""
    out = []
    for i in range(int(seconds / DT)):
        poses, _ = d.step(DT, pets, level)
        out += [(i * DT, u, p) for u, p in poses.items()]
    return out


def test_pets_greet_the_first_time_they_meet():
    d = SocialDirector(random.Random(1))
    events, _ = run_director(d, views(2), 8)                     # within a few seconds of meeting
    assert events and events[0]["kind"] == "greet"
    assert set(events[0]["users"]) == {IDS[0], IDS[1]}


def test_the_greeting_is_a_nose_touch_and_head_rub_not_a_wave():
    d = SocialDirector(random.Random(1))
    poses = run_poses(d, views(2), 14)
    nuzzling = {}
    for t, u, p in poses:
        assert p["a"] != "wave"
        if p["a"] == "nuzzle":
            nuzzling.setdefault(round(t, 2), {})[u] = p
    together = [v for v in nuzzling.values() if len(v) == 2]
    assert len(together) * DT >= 2.5                             # both rub heads for a few seconds
    for pair in together:
        a, b = pair[IDS[0]], pair[IDS[1]]
        assert 23 <= abs(a["x"] - b["x"]) <= 31 and a["d"] == -b["d"]   # face to face, cheek to cheek
        assert a["act"] == b["act"] == "love"


def test_calm_pets_play_together_often_but_not_constantly():
    d = SocialDirector(random.Random(2))
    events, _ = run_director(d, views(2), 600)                   # ten minutes
    assert 10 <= len(events) <= 600 / 8, len(events)
    d = SocialDirector(random.Random(2))
    starts = []
    for i in range(int(300 / DT)):
        _, ev = d.step(DT, views(3, x0=150, step=150), lambda a, b: 2)
        starts += [i * DT for _ in ev]
    assert all(b - a >= 8.0 - 1e-6 for a, b in zip(starts, starts[1:]))   # room cooldown
    assert starts and starts[0] < 7.0


def test_pets_never_wave_at_each_other_on_their_own():
    for seed in range(15):
        d = SocialDirector(random.Random(seed))
        for _, _, p in run_poses(d, views(3, x0=150, step=140), 400, level=lambda a, b: seed % 5):
            assert p["a"] != "wave"


def test_every_scene_is_open_to_new_friends_and_closer_friends_are_more_affectionate():
    kinds_new, counts = set(), {0: 0, 4: 0}
    cozy = {"cuddle", "groom", "greet", "snuggle_nap", "sit_together"}
    for seed in range(25):
        for level in (0, 4):
            d = SocialDirector(random.Random(seed))
            ev, _ = run_director(d, views(2), 900, level=lambda a, b, lv=level: lv)
            kinds = [e["kind"] for e in ev]
            if level == 0:
                kinds_new |= set(kinds)
            counts[level] += sum(k in cozy for k in kinds)
    assert {"cuddle", "headbump", "groom", "play_fight", "run_together", "sit_together", "snuggle_nap"} <= kinds_new
    assert counts[4] > counts[0] * 1.3, counts


def test_asking_starts_the_scene_right_away():
    d = SocialDirector(random.Random(5))
    pets = views(2)
    run_director(d, pets, 12)                                    # the greeting just ran: cooldowns are on
    assert d.request(IDS[0], IDS[1], "cuddle", pets) is None
    poses, ev = d.step(DT, pets, lambda a, b: 0)
    assert [e["kind"] for e in ev] == ["cuddle"] and set(poses) == {IDS[0], IDS[1]}


def test_asking_preempts_a_scene_in_progress():
    d = SocialDirector(random.Random(5))
    pets = views(2)
    for _ in range(int(8 / DT)):
        d.step(DT, pets)
        if d.scenes:
            break
    assert d.scenes and d.scenes[0].kind == "greet"
    assert d.request(IDS[1], IDS[0], "dance", pets) is None
    assert [s.kind for s in d.scenes] == ["dance"]


@pytest.mark.parametrize("change, why", [({"a": "sleep"}, "asleep"), ({"social": False}, "opted_out"),
                                         ({"a": "drag"}, "busy"), ({"locked": True}, "busy")])
def test_asking_is_refused_when_the_other_pet_cannot_play(change, why):
    d = SocialDirector(random.Random(5))
    pets = views(2)
    pets[1].update(change)
    assert d.request(IDS[0], IDS[1], "cuddle", pets) == why
    assert d.scenes == []


def test_asking_a_pet_that_is_not_here_is_refused():
    d = SocialDirector(random.Random(5))
    assert d.request(IDS[0], "nobody", "cuddle", views(2)) == "not_here"
    assert d.request(IDS[0], IDS[0], "cuddle", views(2)) == "not_here"


def test_asking_still_works_when_my_own_pet_has_the_opt_out():
    d = SocialDirector(random.Random(5))
    pets = views(2)
    pets[0]["social"] = False                                    # I said no to *automatic* scenes, not to asking
    assert d.request(IDS[0], IDS[1], "cuddle", pets) is None
    for _ in range(20):
        d.step(DT, pets)
    assert d.scenes and d.scenes[0].kind == "cuddle"


def test_running_together_side_by_side_then_stopping_together():
    d = SocialDirector(random.Random(8))
    pets = views(2, x0=300.0, step=60.0)
    assert d.request(IDS[0], IDS[1], "run_together", pets) is None
    poses = run_poses(d, pets, 15)
    by_t = {}
    for t, u, p in poses:
        by_t.setdefault(round(t, 2), {})[u] = p
    running = [v for v in by_t.values() if len(v) == 2 and v[IDS[0]]["a"] == v[IDS[1]]["a"] == "run"]
    assert len(running) * DT >= 1.5
    for v in running:
        assert abs(v[IDS[0]]["x"] - v[IDS[1]]["x"]) <= 34 and v[IDS[0]]["d"] == v[IDS[1]]["d"]
    xs = [v[IDS[0]]["x"] for v in running]
    assert max(xs) - min(xs) >= 120
    last = by_t[max(by_t)]
    assert last[IDS[0]]["a"] == last[IDS[1]]["a"] == "happy" and not d.scenes


def test_sitting_together_and_a_snuggle_nap():
    d = SocialDirector(random.Random(9))
    pets = views(2)
    assert d.request(IDS[0], IDS[1], "sit_together", pets) is None
    anims = {p["a"] for _, _, p in run_poses(d, pets, 16)}
    assert {"sit", "nuzzle"} <= anims
    d = SocialDirector(random.Random(9))
    assert d.request(IDS[0], IDS[1], "snuggle_nap", pets) is None
    poses = run_poses(d, pets, 22)
    sleeping = [p for _, _, p in poses if p["a"] == "sleep"]
    assert len(sleeping) * DT / 2 >= 8 and all(p["act"] == "love" for p in sleeping)


def test_every_request_kind_runs_a_scene():
    from tigerpet_net.protocol import REQUEST_KINDS
    for kind in REQUEST_KINDS:
        d = SocialDirector(random.Random(1))
        pets = views(2)
        assert d.request(IDS[0], IDS[1], kind, pets) is None, kind
        _, ev = d.step(DT, pets)
        assert ev and set(ev[0]["users"]) == {IDS[0], IDS[1]}, kind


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
