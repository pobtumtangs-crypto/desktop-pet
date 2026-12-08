"""Animation timing, physics/bounds, pointer classification."""

import pytest

from tigerpet.animation import Animator
from tigerpet.interaction import ClickCounter, PointerTracker
from tigerpet.physics import Ball, Body, Rect, World
from tigerpet.skin import AnimationDef


def anim(durs, loop=True, name="a"):
    return AnimationDef(name, tuple(f"{i}.png" for i in range(len(durs))), tuple(durs), loop)


# ------------------------------------------------------------------ animation
def test_animator_advances_and_loops():
    a = Animator()
    a.play(anim([100, 200]), 0)
    assert a.index == 0 and a.ms_until_change(0) == 100
    assert not a.update(99)
    assert a.update(100) and a.index == 1
    assert a.ms_until_change(150) == 150
    assert a.update(300) and a.index == 0 and a.loops_done == 1


def test_animator_catches_up_after_a_stall():
    a = Animator()
    a.play(anim([100, 100, 100]), 0)
    a.update(250)  # app was busy: skip straight to the right frame
    assert a.index == 2
    assert a.ms_until_change(250) == 50


def test_one_shot_finishes_and_stops():
    a = Animator()
    a.play(anim([50, 50], loop=False), 0)
    a.update(60)
    assert a.index == 1 and not a.finished
    a.update(100)
    assert a.finished and a.index == 1
    assert a.ms_until_change(200) is None


def test_single_frame_loop_needs_no_timer():
    a = Animator()
    a.play(anim([350]), 0)
    assert a.ms_until_change(0) is None
    assert not a.update(10_000)


def test_play_same_animation_does_not_restart():
    a = Animator()
    a.play(anim([100, 100]), 0)
    a.update(150)
    assert not a.play(anim([100, 100]), 160)
    assert a.index == 1
    assert a.play(anim([100, 100]), 160, restart=True) and a.index == 0


# -------------------------------------------------------------------- physics
def test_screen_lookup_and_nearest(two_screens):
    w = two_screens
    assert w.screen_at(100, 100).name == "main"
    assert w.screen_at(2000, 500).name == "side"
    # feet exactly on the floor still belong to that screen
    assert w.screen_at(2000, 960).name == "side"
    # in the dead zone above the side monitor -> nearest is the side monitor
    assert w.screen_at(2500, 50).name == "side"
    # far off-screen -> nearest
    assert w.screen_at(-500, 500).name == "main"


def test_clamp_keeps_whole_sprite_on_screen(world):
    s = world.screens[0]
    assert world.clamp_x(s, -50, 30) == 30
    assert world.clamp_x(s, 5000, 30) == s.right - 30
    tiny = Rect(0, 0, 20, 20)
    assert world.clamp_x(tiny, 3, 30) == 10


def test_gravity_lands_on_the_floor(world):
    b = Body(x=500, y=300, on_ground=False)
    events = []
    for _ in range(200):
        events.append(b.step(world, 1 / 60))
        if b.on_ground:
            break
    assert "landed" in events
    assert b.y == world.screens[0].bottom and b.vy == 0


def test_floor_depends_on_monitor(two_screens):
    b = Body(x=2200, y=300, on_ground=False)
    for _ in range(300):
        b.step(two_screens, 1 / 60)
    assert b.on_ground and b.y == 960  # side monitor's floor, not the main one


def test_walls_bounce_inside_bounds(world):
    b = Body(x=100, y=200, vx=-3000, on_ground=False, half_width=30)
    for _ in range(120):
        b.step(world, 1 / 60)
        assert 30 <= b.x <= 1920 - 30


def test_walk_toward_arrives_exactly():
    b = Body(x=0)
    steps = 0
    while not b.walk_toward(100, 50, 0.1):
        steps += 1
        assert steps < 100
    assert b.x == 100


def test_ball_bounces_then_rests(world):
    ball = Ball(500, 300, radius=9)
    ball.kick(300, 0)
    bounced = False
    for _ in range(60 * 20):
        prev_vy = ball.vy
        ball.step(world, 1 / 60)
        if prev_vy > 0 and ball.vy < 0:
            bounced = True
        assert 9 <= ball.x <= 1920 - 9
    assert bounced and ball.resting
    assert ball.y == pytest.approx(1040 - 9)


# --------------------------------------------------------------- interaction
def kinds(events):
    return [e.kind for e in events]


def test_single_click_waits_for_double_click_time():
    p = PointerTracker(drag_threshold=5, double_click_ms=400)
    p.press(0, 10, 10)
    assert p.release(80, 10, 10) == []
    assert p.poll(300) == []
    assert kinds(p.poll(481)) == ["click"]


def test_double_click_is_not_two_clicks():
    p = PointerTracker(drag_threshold=5, double_click_ms=400)
    p.press(0, 10, 10)
    p.release(60, 10, 10)
    p.press(200, 11, 10)
    assert kinds(p.release(260, 11, 10)) == ["double_click"]
    assert p.poll(1000) == []


def test_slow_second_click_is_two_clicks():
    p = PointerTracker(drag_threshold=5, double_click_ms=400)
    p.press(0, 10, 10)
    p.release(60, 10, 10)
    assert kinds(p.poll(500)) == ["click"]
    p.press(600, 10, 10)
    p.release(650, 10, 10)
    assert kinds(p.poll(1100)) == ["click"]


def test_small_jitter_is_still_a_click():
    p = PointerTracker(drag_threshold=6)
    p.press(0, 10, 10)
    assert p.move(20, 13, 12) == []
    p.release(50, 13, 12)
    assert kinds(p.poll(1000)) == ["click"]


def test_drag_and_throw_velocity():
    p = PointerTracker(drag_threshold=5)
    p.press(0, 0, 0)
    assert kinds(p.move(10, 10, 0)) == ["drag_start"]
    assert kinds(p.move(20, 20, 0)) == ["drag_move"]
    for i in range(3, 10):
        p.move(i * 10, i * 10, 0)
    ev = p.release(100, 100, 0)
    assert kinds(ev) == ["drop"]
    assert ev[0].vx == pytest.approx(1000, rel=0.15) and ev[0].vy == 0
    assert p.poll(2000) == []  # a drag never produces a click


def test_click_counter_detects_pestering():
    c = ClickCounter(window_ms=2500, limit=5)
    assert not any(c.add(t) for t in (0, 3000, 6000))
    hits = [c.add(t) for t in (10000, 10200, 10400, 10600, 10800)]
    assert hits == [False, False, False, False, True]
