"""The six minigames, shared activities and social director, simulated without any network."""

import random

import pytest

from tigerpet_net import autoplay, sim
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


def play(act, seconds=200.0, auto=None, every=0.15):
    """Run to the end. ``auto`` = set of uids whose pets use automatic play."""
    mem = {u: {} for u in act.members}
    rng = random.Random(7)
    t = clock = 0.0
    while not act.finished and t < seconds:
        act.step(DT)
        t += DT
        clock += DT
        poses_ok(act)
        if auto and clock >= every:
            clock = 0.0
            snap = act.pets()
            state = act.state()
            pets = {u: (p["x"], p["y"]) for u, p in snap.items()}
            for uid in list(auto):
                if uid not in act.members:
                    continue
                for msg in autoplay.decide(act.kind, uid, state, act.summary(), pets, mem[uid], rng):
                    act.input(uid, msg["k"], {k: v for k, v in msg.items() if k != "k"})
    assert act.finished, f"{act.kind} never finished"
    return t


def test_every_kind_is_registered():
    assert set(sim.REGISTRY) >= {"tag", "race", "football", "hide_seek", "tug", "treasure", "pomodoro", "movie",
                                 "group_sleep", "group_dance", "celebrate", "photo", "toy"}


@pytest.mark.parametrize("kind", ["tag", "race", "football", "hide_seek", "tug", "treasure"])
def test_each_game_has_clear_start_end_and_results(kind):
    act = make(kind, 4)
    assert act.state()["ph"] == "countdown" and act.summary()["rules"] and act.summary()["controls"]
    play(act, auto=set(act.members))
    assert act.state()["ph"] == "results" and act.result and not act.result.get("cancelled")
    assert "winners" in act.result


def test_tag_transfers_chaser_and_ranks_by_time_as_it():
    act = make("tag", 3, seed=3)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    assert act.state()["ph"] == "play"
    chaser = act.state()["c"]
    prey = next(u for u in act.members if u != chaser)
    act.bodies[prey].x = act.bodies[chaser].x + 5
    act.step(DT)
    assert act.state()["c"] == prey                           # touch transfers the role
    assert chaser in act.state()["imm"]                       # no instant tag-back
    # jumping over the chaser avoids a tag
    act.immune.clear()
    c, other = act.state()["c"], chaser
    act.bodies[other].x = act.bodies[c].x + 4
    act.bodies[other].y = 20.0
    act.step(DT)
    assert act.state()["c"] == c
    play(act)
    assert act.result["ranking"] and set(act.result["times"]) == set(act.members)


def test_tag_chaser_leaving_hands_over_and_two_player_minimum_cancels():
    act = make("tag", 2)
    for _ in range(80):
        act.step(DT)
    act.drop(act.state()["c"])
    assert act.finished and act.result["cancelled"]


def test_race_hurdles_stumble_when_not_jumped_and_finish_order():
    act = make("race", 2)
    # nobody jumps: both stumble but the race still ends by the timer with a ranking
    play(act)
    assert set(act.result["ranking"]) == set(act.members)
    assert act.state()["ph"] == "results"
    # with automatic jumping everyone finishes, results carry times
    act = make("race", 4)
    play(act, auto=set(act.members))
    assert len(act.result["times"]) == 4
    assert act.result["winners"][0] == act.result["ranking"][0]
    # a clean run beats a clumsy one
    act = make("race", 2)
    play(act, auto={act.members[0]})
    assert act.result["ranking"][0] == act.members[0]


def test_football_goals_score_and_teams():
    act = make("football", 4)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    team0 = [u for u in act.members if act.team[u] == 0][0]
    b = act.bodies[team0]
    act.ball = [b.x + 6, 0.0, 0.0, 0.0]
    act.input(team0, "kick", {})
    assert act.ball[2] > 0                                    # team 0 kicks toward the right goal
    for _ in range(200):
        act.step(DT)
        if act.score[0]:
            break
    assert act.score == [1, 0], act.score
    assert act.state()["goal"] == 0
    play(act, auto=set(act.members))
    assert act.result["score"] and set(act.result["teams"]) == set(act.members)


def test_football_ball_stays_in_bounds_and_kick_needs_proximity():
    act = make("football", 2)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    u = act.members[0]
    act.bodies[u].x = 100.0
    act.ball = [400.0, 0.0, 0.0, 0.0]
    act.input(u, "kick", {})
    assert act.ball[2] == 0                                   # too far away
    for _ in range(int(60 / DT)):
        act.step(DT)
        assert -1 <= act.ball[0] <= ROOM_W + 1


def test_hide_and_seek_never_leaks_hiders_and_finds_them():
    act = make("hide_seek", 4, seed=5)
    mem = {}
    seeker = act.seeker
    hiders = act.hiders()
    t = 0.0
    revealed_early = False
    while not act.finished and t < 120:
        act.step(DT)
        t += DT
        if act.state()["ph"] == "play" and act.stage == "hide":
            for h in hiders:
                act.input(h, "hide", {"n": hiders.index(h) % 6})
        if act.stage == "seek" and act.look is None:
            todo = [i for i in range(6) if i not in act.checked]
            if todo:
                act.input(seeker, "seek", {"n": todo[0]})
        if act.stage == "seek":
            for h, p in act.pets().items():
                if h in hiders and h not in act.found and act.state()["ph"] == "play":
                    revealed_early |= p["x"] > 0                 # a hidden pet must never report a position
    assert not revealed_early
    assert act.finished and act.result["seeker"] == seeker
    assert set(act.result["found"]) <= set(hiders)
    st = act.state() if not act.finished else None
    # the public state never names where anyone hides
    for key in ("spot", "spots", "hidden"):
        assert key not in act.state()


def test_hide_and_seek_timeout_gives_hiders_the_win():
    act = make("hide_seek", 3, seed=2)
    play(act)                                                # nobody does anything
    assert act.result["seeker_wins"] is False and len(act.result["winners"]) == 2


def test_hide_and_seek_seeker_leaving_cancels():
    act = make("hide_seek", 3)
    act.drop(act.seeker)
    assert act.finished and act.result["cancelled"]


def test_tug_of_war_pulls_decide_the_winner():
    act = make("tug", 4)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    t0 = [u for u in act.members if act.team[u] == 0]
    t1 = [u for u in act.members if act.team[u] == 1]
    for _ in range(400):
        for u in t0:
            act.input(u, "pull", {})
        for u in t1[:1]:
            act.input(u, "pull", {})
        act.step(0.05)
        if act.state()["ph"] == "results":
            break
    assert act.result["winners"] and set(act.result["winners"]) == set(t0)
    assert act.result["r"] < -0.9
    # pull rate is limited per player, so button mashing past the limit does not help
    act = make("tug", 2)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    u = act.members[0]
    r0 = act.r
    for _ in range(100):
        act.input(u, "pull", {})
    assert abs(act.r - r0) < 0.05


def test_treasure_hunt_needs_digging_in_range_and_ends_when_all_found():
    act = make("treasure", 2, seed=4)
    for _ in range(int(3.2 / DT)):
        act.step(DT)
    u = act.members[0]
    far = max(range(0, 600, 10), key=lambda x: min(abs(x - c) for c in act.chests))
    act.bodies[u].x = float(far)
    act.input(u, "collect", {})
    assert act.state()["found"] == 0                          # nothing buried there
    # the public state never lists unfound treasure
    assert all(c in act.dug for c in act.state()["chests"]) and act.state()["chests"] == []
    play(act, auto=set(act.members))
    assert act.result["found"] >= 1


def test_treasure_cooperative_team_can_win():
    wins = 0
    for seed in range(4):
        act = make("treasure", 4, seed=seed)
        play(act, auto=set(act.members))
        wins += act.result["complete"]
    assert wins >= 2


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
    act = make("football", 3)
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
