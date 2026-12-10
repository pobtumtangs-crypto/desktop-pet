"""State machine behaviour of PetController (no Qt needed)."""

import random

import pytest

from tigerpet.config import Settings
from tigerpet.pet import PetController
from tigerpet.physics import Rect, World
from conftest import run


def run_until(pet, t, pred, limit_ms=60_000):
    end = t + limit_ms
    while t < end:
        pet.tick(t)
        if pred(pet):
            return t
        t += pet.next_wakeup_ms(t)
    raise AssertionError(f"condition not reached; state={pet.state}")


def test_starts_idle_on_the_floor(make_pet, world):
    pet = make_pet()
    assert pet.state == "idle"
    assert pet.body.y == world.screens[0].bottom and pet.body.on_ground


def test_autonomous_life_visits_many_states(make_pet):
    pet = make_pet(seed=3)
    seen = set()
    t = 0.0
    while t < 30 * 60_000:  # half an hour of pet life
        pet.tick(t)
        seen.add(pet.state)
        t += pet.next_wakeup_ms(t)
    assert {"idle", "walk", "sit", "look", "blink"} <= seen
    assert len(seen) >= 10, seen


@pytest.mark.parametrize("activity", ["lazy", "balanced", "energetic"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_never_leaves_the_screen(make_pet, two_screens, activity, seed):
    pet = make_pet(seed=seed, w=two_screens, activity=activity)
    rng = random.Random(seed)
    t = 0.0
    while t < 20 * 60_000:
        pet.tick(t)
        if rng.random() < 0.01:
            getattr(pet, rng.choice(["on_click", "on_double_click", "pet", "on_hover"]))(t)
        if rng.random() < 0.003:
            pet.start_play(t)
        if rng.random() < 0.003:  # occasionally the user throws the pet
            pet.on_drag_start(t)
            pet.on_drag_move(rng.uniform(-300, 3400), rng.uniform(-300, 1300))
            pet.on_drop(t, rng.uniform(-3000, 3000), rng.uniform(-3000, 3000))
        scr = pet.world.screen_at(pet.body.x, pet.body.y - 1)
        assert scr.left + pet.body.half_width - 1e-6 <= pet.body.x <= scr.right - pet.body.half_width + 1e-6
        assert pet.body.y <= scr.bottom + 1e-6
        if pet.ball:
            bs = pet.world.screen_at(pet.ball.x, pet.ball.y)
            assert bs.left <= pet.ball.x <= bs.right
        t += pet.next_wakeup_ms(t)


def test_movement_disabled_keeps_position(make_pet):
    pet = make_pet(seed=5, movement=False)
    x0 = pet.body.x
    run(pet, 0, 20 * 60_000)
    assert pet.body.x == x0
    assert pet.state not in ("walk", "run", "chase")


def test_cooldown_prevents_back_to_back_runs(make_pet):
    pet = make_pet(seed=7, activity="energetic")
    run_times = []
    t, prev = 0.0, None
    while t < 30 * 60_000:
        pet.tick(t)
        if pet.state == "run" and prev != "run":
            run_times.append(t)
        prev = pet.state
        t += pet.next_wakeup_ms(t)
    assert run_times, "an energetic tiger should run at least once in 30 min"
    gaps = [b - a for a, b in zip(run_times, run_times[1:])]
    assert all(g >= 25_000 for g in gaps)


def test_activity_level_changes_behaviour():
    from tigerpet.skin import default_skin_dir, load_manifest
    skin = load_manifest(default_skin_dir())
    world = World([Rect(0, 0, 1920, 1040)])

    def moving_share(level):
        total = moving = 0
        for seed in range(4):
            pet = PetController(skin, Settings(activity=level), world, rng=random.Random(seed))
            pet.place(900)
            pet.start(0)
            t = 0.0
            while t < 15 * 60_000:
                pet.tick(t)
                dt = pet.next_wakeup_ms(t)
                total += dt
                if pet.state in ("walk", "run", "chase", "pounce"):
                    moving += dt
                t += dt
        return moving / total

    assert moving_share("lazy") < moving_share("balanced") < moving_share("energetic")


def test_click_makes_happy_with_hearts(make_pet):
    pet = make_pet()
    pet.on_click(100)
    assert pet.state == "happy"
    assert any(e.kind == "heart" for e in pet.effects)
    run_until(pet, 100, lambda p: p.state != "happy")


def test_repeated_clicks_annoy(make_pet):
    pet = make_pet()
    for i in range(5):
        pet.on_click(100 + i * 300)
    assert pet.state == "annoyed"
    assert any(e.kind == "anger" for e in pet.effects)
    t = run_until(pet, 1500, lambda p: p.state != "annoyed")
    assert pet.state == "idle"


def test_double_click_jump_fall_land(make_pet, world):
    pet = make_pet()
    pet.on_double_click(100)
    assert pet.state == "jump"
    t = run_until(pet, 100, lambda p: not p.body.on_ground)
    peak = pet.body.y
    t = run_until(pet, t, lambda p: p.body.vy > 0)
    peak = min(peak, pet.body.y)
    assert peak < world.screens[0].bottom - 30  # it really left the floor
    t = run_until(pet, t, lambda p: p.state == "land")
    assert pet.body.on_ground and pet.body.y == world.screens[0].bottom
    run_until(pet, t, lambda p: p.state == "idle")


def test_drag_drop_from_height_falls_and_lands(make_pet, world):
    pet = make_pet()
    pet.on_drag_start(100)
    assert pet.state == "drag"
    pet.on_drag_move(400, 300)
    pet.tick(200)
    assert (pet.body.x, pet.body.y) == (400, 300)  # gravity is off while held
    pet.on_drop(300, 500, -200)
    assert pet.state == "fall"
    t = run_until(pet, 300, lambda p: p.state == "land")
    assert pet.body.y == world.screens[0].bottom
    assert any(e.kind == "dust" for e in pet.effects)


def test_drop_on_the_floor_lands_immediately(make_pet, world):
    pet = make_pet()
    pet.on_drag_start(0)
    pet.on_drag_move(600, world.screens[0].bottom)
    pet.on_drop(10, 0, 0)
    assert pet.state == "land" and pet.body.on_ground


def test_drop_onto_other_monitor_uses_its_floor(make_pet, two_screens):
    pet = make_pet(w=two_screens)
    pet.on_drag_start(0)
    pet.on_drag_move(2500, 400)
    pet.on_drop(10, 0, 0)
    run_until(pet, 10, lambda p: p.state == "land")
    assert pet.body.y == 960


def test_sleeps_when_user_inactive_and_wakes_on_return(make_pet):
    pet = make_pet(seed=2, inactivity_minutes=1)
    t = 0.0
    idle_since = 0.0
    while t < 10 * 60_000 and pet.state != "sleep":
        pet.on_cursor(t, (100, 100), t - idle_since)
        pet.tick(t)
        t += pet.next_wakeup_ms(t)
    assert pet.state == "sleep"
    assert pet.sleep_reason == "inactive"
    # stays asleep while the user is away
    t2 = run(pet, t, t + 5 * 60_000)
    pet.on_cursor(t2, (100, 100), t2)
    assert pet.state == "sleep"
    # user moves the mouse -> wakes up
    pet.on_cursor(t2 + 10, (500, 500), 0)
    assert pet.state == "wake"


def test_click_wakes_a_sleeping_pet(make_pet):
    pet = make_pet()
    pet.enter("sleep", 0, 60)
    pet.on_click(100)
    assert pet.state == "wake"


def test_sleep_spawns_z_effects(make_pet):
    pet = make_pet()
    pet.enter("sleep", 0, 60)
    seen = set()
    t = 0.0
    while t < 8000:
        pet.tick(t)
        seen |= {e.kind for e in pet.visible_effects(t)}
        t += pet.next_wakeup_ms(t)
    assert seen & {"z_small", "z_big"}


def test_hover_and_stroke_reactions(make_pet):
    pet = make_pet()
    pet.on_hover(100)
    assert pet.state in ("alert", "look")
    pet.on_hover(200)  # cooldown: no restart
    pet.on_stroke(300)
    assert pet.state == "love"
    assert sum(e.kind == "heart" for e in pet.effects) >= 3


def test_cursor_nearby_is_noticed_and_faced(make_pet):
    pet = make_pet()
    pet.facing = -1
    pet.on_cursor(100, (pet.body.x + 80, pet.body.y - 40), 0)
    assert pet.state in ("look", "alert")
    assert pet.facing == 1


def test_cursor_chase_only_when_enabled(make_pet):
    def chased(**kw):
        pet = make_pet(seed=11, activity="energetic", **kw)
        t = 0.0
        while t < 20 * 60_000:
            pet.on_cursor(t, (200, 900), 0)
            pet.tick(t)
            if pet.state == "chase":
                return True
            t += pet.next_wakeup_ms(t)
        return False

    assert chased(cursor_chasing=True)
    assert not chased(cursor_chasing=False)


def test_play_with_ball_then_cleanup(make_pet):
    pet = make_pet(seed=4)
    assert pet.start_play(0)
    assert pet.ball is not None and pet.state == "play"
    t = run_until(pet, 0, lambda p: p.ball_hits >= 1, limit_ms=30_000)
    t = run_until(pet, t, lambda p: p.state == "happy", limit_ms=30_000)
    run_until(pet, t, lambda p: p.ball is None, limit_ms=10_000)


def test_play_not_available_when_stationary(skin, world):
    pet = PetController(skin, Settings(), world, rng=random.Random(1), can_move=False)
    pet.place(500)
    pet.start(0)
    assert not pet.start_play(0)
    pet.on_double_click(100)
    assert pet.state != "jump"
    x0 = pet.body.x
    run(pet, 100, 10 * 60_000)
    assert pet.body.x == x0


def test_display_change_moves_pet_back_on_screen(make_pet, two_screens):
    pet = make_pet(w=two_screens)
    pet.place(2500, "side")
    pet.set_world(World([Rect(0, 0, 1366, 728, "laptop")]))
    pet.tick(0)
    s = pet.world.screens[0]
    assert s.left <= pet.body.x <= s.right and pet.body.y == s.bottom


def test_size_change_rescales_body(make_pet):
    pet = make_pet(size=32)
    hw = pet.body.half_width
    pet.set_size(128)
    assert pet.body.half_width == hw * 4


def test_calm_pet_ticks_rarely(make_pet):
    """Idle CPU budget: a calm pet needs only a few wakeups per second."""
    pet = make_pet(seed=9, movement=False)
    pet.enter("sit", 0, 600)
    ticks = 0
    t = 0.0
    while t < 60_000:
        pet.tick(t)
        ticks += 1
        t += pet.next_wakeup_ms(t)
    assert ticks < 60 * 6  # under 6 wakeups/s on average


def test_moving_pet_ticks_at_30hz(make_pet):
    pet = make_pet()
    pet._start_move("walk", 0)
    assert pet.next_wakeup_ms(0) == 33


def test_mirroring_follows_facing(make_pet):
    pet = make_pet()
    pet.facing = -1
    assert pet.frame()[2] is False  # art faces left
    pet.facing = 1
    assert pet.frame()[2] is True


def test_set_skin_keeps_the_current_animation(make_pet):
    from tigerpet.skin import load_manifest, skin_dir_for
    pet = make_pet()
    pet.enter("sit", 0.0)
    pet.animator.index = 1
    bunny = load_manifest(skin_dir_for("bunny"))
    pet.set_skin(bunny)
    assert pet.skin is bunny
    assert pet.animator.anim is bunny.animations["sit"]
    assert pet.animator.index == 1
    assert pet.state == "sit"  # switching fur does not interrupt what it was doing

def advance(pet, t, ms, watch=None):
    """Run the pet for ``ms``; True if ``watch`` was ever true on the way."""
    end, seen = t + ms, False
    while t < end:
        pet.tick(t)
        seen = seen or bool(watch and watch(pet))
        t += pet.next_wakeup_ms(t)
    return seen


def test_stop_playing_takes_the_ball_away_at_once(make_pet):
    pet = make_pet(seed=4)
    assert pet.start_play(0)
    advance(pet, 0, 1500)
    assert pet.stop_play(1500)
    assert pet.ball is None and pet.state != "play"
    seen = advance(pet, 1500, 20_000, watch=lambda p: p.state == "play" or p.ball is not None)
    assert not seen


def test_clicking_a_playing_pet_stops_the_game(make_pet):
    pet = make_pet(seed=4)
    pet.start_play(0)
    advance(pet, 0, 1000)
    pet.on_click(1000)
    assert pet.ball is None and pet.state != "play"


def test_interrupting_play_does_not_leave_the_ball_behind(make_pet):
    pet = make_pet(seed=4)
    pet.start_play(0)
    advance(pet, 0, 800)
    pet.pet(800)                                     # 'Pet' from the menu while it plays
    assert pet.state == "love"
    run_until(pet, 800, lambda p: p.ball is None, limit_ms=6000)
    assert pet.ball is None
    assert not advance(pet, 7000, 20_000, watch=lambda p: p.state == "play")


def test_play_always_ends_on_its_own(make_pet):
    for seed in range(12):
        pet = make_pet(seed=seed)
        pet.start_play(0)
        run_until(pet, 0, lambda p: p.ball is None and p.state != "play", limit_ms=40_000)
