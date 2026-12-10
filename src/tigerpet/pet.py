"""PetController: the tiger's brain, body and animation in one place.

This is a timer-driven finite state machine with no Qt in it. The app:

1. calls ``tick(now_ms)`` whenever its single timer fires,
2. reads ``frame()``, ``effects`` and the body position to draw,
3. waits ``next_wakeup_ms(now_ms)`` before the next tick (adaptive: about
   30 Hz while moving, only at frame changes while calm),
4. forwards user input with the ``on_*`` methods.

States (each plays the animation of the same name unless noted):

  calm, timed:      idle, sit, lie, sleep
  one-shot:         blink, look, happy, love, wake, stretch, yawn, scratch,
                    think, confused, alert, annoyed, land
  moving:           walk, run, chase (run animation), pounce
  airborne:         jump, fall          held by the user: drag
  toy:              play (approach / pounce / bat sub-steps around the ball)
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from tigerpet import behavior as B
from tigerpet.animation import Animator
from tigerpet.config import Settings
from tigerpet.interaction import ClickCounter
from tigerpet.physics import GRAVITY, Ball, Body, World
from tigerpet.skin import SkinManifest

CANVAS_TOP = 16  # sprite pixels of headroom above the frame for emotes
CANVAS_H = 48    # canvas = 32 x 48 sprite pixels (frame + headroom)
PLAY_LIMIT_MS = 30_000  # a yarn-ball game never runs longer than this, whatever happens

CALM_STATES = {"idle", "sit"}
TIMED_STATES = {"idle", "sit", "lie", "sleep"}
ONE_SHOT_STATES = {"blink", "look", "happy", "love", "wake", "stretch", "yawn", "scratch",
                   "think", "confused", "alert", "annoyed", "land", "eat"}
MOVING_STATES = {"walk", "run", "chase"}
AIR_STATES = {"jump", "fall"}

# Animations added for online play fall back to the nearest classic one until a skin draws them.
FALLBACK_ANIMATION = {
    "wave": "happy", "cuddle": "love", "headbump": "happy", "groom": "scratch", "dance": "happy",
    "playfight": "pounce", "nuzzle": "love", "portal_in": "land",
    "portal_out": "jump", "celebrate": "happy",
}

FRAME_MS_MOVING = 33      # ~30 Hz while something moves
FRAME_MS_EFFECTS = 60     # emotes drift smoothly enough at ~16 Hz
CURSOR_POLL_AWAKE = 300
CURSOR_POLL_ASLEEP = 1000
Z_EVERY_MS = 2500


@dataclass
class Effect:
    kind: str
    x: float          # canvas sprite-pixel position (top-left of the effect)
    y: float
    vx: float
    vy: float
    born: float       # ms
    life: float       # ms
    delay: float = 0  # ms before it appears
    sticky: bool = False  # belongs to the current state (!, ?, ..., anger)

    def visible(self, now: float) -> bool:
        return self.born + self.delay <= now < self.born + self.delay + self.life


class PetController:
    def __init__(self, skin: SkinManifest, settings: Settings, world: World,
                 rng: random.Random | None = None, can_move: bool = True):
        self.skin = skin
        self.settings = settings
        self.world = world
        self.rng = rng or random.Random()
        self.can_move = can_move          # False on native Wayland (stationary mode)
        self.body = Body()
        self.animator = Animator()
        self.unit = settings.size / 32.0  # logical px per sprite px
        self.state = "idle"
        self.state_started = 0.0
        self.state_until: float | None = None
        self.facing = -1                  # -1 left (art default), +1 right
        self.target_x: float | None = None
        self.speed = 0.0
        self.effects: list[Effect] = []
        self.cooldown_until: dict[str, float] = {}  # seconds
        self.clicks = ClickCounter()
        self.cursor: tuple[float, float] | None = None
        self.user_idle_ms: float | None = None
        self.sleep_reason: str | None = None
        self.launched = False             # pounce/jump took off already
        self.last_tick: float | None = None
        self.last_z = 0.0
        self.next_poll = 0.0
        self.dirty = True                 # frame/effects changed -> repaint
        # toy
        self.ball: Ball | None = None
        self.ball_started = 0.0
        self.ball_hits = 0
        self.ball_goal = 3
        self.ball_finished_at: float | None = None
        self.play_step = "approach"
        self.swiped = False
        # Puppet mode: while an online activity scripts this pet, the server's pose is shown
        # instead of the local behaviour. Nothing here runs in offline mode.
        self.puppet = False
        self.quiet = False        # shared quiet activities (movie, pomodoro): no wandering
        self.set_size(settings.size)

    # ------------------------------------------------------------------ setup
    def set_size(self, size: int, unit: float | None = None) -> None:
        """`unit` = logical screen px per sprite px (defaults to size / 32)."""
        self.unit = unit if unit else size / 32.0
        self.body.half_width = 15 * self.unit
        self.body.height = 30 * self.unit
        if self.ball:
            self.ball.radius = 4.5 * self.unit
        self.dirty = True

    def set_world(self, world: World) -> None:
        """Monitors changed: keep the pet on a real screen."""
        self.world = world
        screen = world.screen_at(self.body.x, self.body.y - 1)
        self.body.x = world.clamp_x(screen, self.body.x, self.body.half_width)
        if self.body.on_ground or self.body.y > screen.bottom:
            self.body.y = screen.bottom
        if self.state in MOVING_STATES:
            self.target_x = world.clamp_x(screen, self.target_x or self.body.x, self.body.half_width)

    def place(self, x: float | None = None, screen_name: str | None = None) -> None:
        screen = self.world.screen_named(screen_name) or self.world.screens[0]
        if x is None or not (screen.left <= x <= screen.right):
            x = screen.left + screen.w * 0.75
        self.body.x = self.world.clamp_x(screen, x, self.body.half_width)
        self.body.y = screen.bottom
        self.body.on_ground = True

    @property
    def gravity(self) -> float:
        return GRAVITY * self.unit / 2.0

    def profile(self) -> dict:
        return B.activity_profile(self.settings.activity)

    # ------------------------------------------------------------ state core
    def enter(self, state: str, now: float, duration_s: float | None = None,
              anim: str | None = None) -> None:
        self.state = state
        self.state_started = now
        self.state_until = now + duration_s * 1000 if duration_s else None
        self.launched = False
        self.swiped = False
        if any(e.sticky for e in self.effects):  # "!" or "..." belong to the old state
            self.effects = [e for e in self.effects if not e.sticky]
        anim = anim or self._anim_for(state)
        self.animator.play(self.skin.animations[anim], now, restart=True)
        self.dirty = True
        self._on_enter(state, now)

    def _anim_for(self, state: str) -> str:
        if state == "chase":
            return "run"
        if state == "play":
            return "run"
        return state if self.skin.has(state) else "idle"

    def _on_enter(self, state: str, now: float) -> None:
        if state in ("happy",):
            self.spawn_emote("heart", now, count=2)
            self.spawn_emote("sparkle", now, count=1, delay=150, dx=-9)
        elif state == "love":
            self.spawn_emote("heart", now, count=3)
        elif state == "alert":
            self.spawn_emote("exclaim", now, rise=False, life=900)
        elif state == "confused":
            self.spawn_emote("question", now, rise=False, life=1100)
        elif state == "think":
            self.spawn_emote("dots", now, rise=False, life=1300)
        elif state == "annoyed":
            self.spawn_emote("anger", now, rise=False, life=1000)
        elif state == "land":
            self.spawn_dust(now)
        elif state == "sleep":
            self.last_z = now

    def set_cooldown(self, name: str, now: float) -> None:
        self.cooldown_until[name] = now / 1000.0 + B.COOLDOWNS.get(name, 0)

    def ready(self, name: str, now: float) -> bool:
        return self.cooldown_until.get(name, 0.0) <= now / 1000.0

    def start(self, now: float) -> None:
        idle = self.profile()["idle_s"]
        self.enter("idle", now, self.rng.uniform(*idle))

    # ---------------------------------------------------------------- puppet
    def set_puppet(self, x: float, y_above_floor: float, facing: int, anim: str, now: float) -> None:
        """Show a server-given pose: feet at ``x`` (screen px), ``y_above_floor`` px up."""
        screen = self.world.screen_at(x, self.body.y - 1)
        if not self.puppet:
            self.puppet = True
            self.ball = None
            self.effects = [e for e in self.effects if not e.sticky]
        self.body.x = self.world.clamp_x(screen, x, self.body.half_width)
        self.body.y = screen.bottom - y_above_floor
        self.body.vx = self.body.vy = 0.0
        self.body.on_ground = y_above_floor <= 0.5
        self.state = "puppet"
        if facing != self.facing:
            self.facing = 1 if facing > 0 else -1
            self.dirty = True
        name = anim if self.skin.has(anim) else FALLBACK_ANIMATION.get(anim, "idle")
        if self.animator.play(self.skin.animations[name], now):
            self.dirty = True

    def release_puppet(self, now: float) -> None:
        """Hand control back to the local behaviour (the pet keeps its place)."""
        if not self.puppet:
            return
        self.puppet = False
        self.body.y = self.world.screen_at(self.body.x, self.body.y - 1).bottom
        self.body.on_ground = True
        self.enter("idle", now, 2)

    # ----------------------------------------------------------------- tick
    def tick(self, now: float) -> None:
        dt = 0.0 if self.last_tick is None else min(0.1, max(0.0, (now - self.last_tick) / 1000.0))
        self.last_tick = now
        if self.animator.update(now):
            self.dirty = True
        if self.puppet:
            self._update_effects(now, dt)
            return
        self._update_state(now, dt)
        self._update_ball(now, dt)
        self._update_effects(now, dt)

    def _update_state(self, now: float, dt: float) -> None:
        s = self.state
        if s == "drag":
            return
        if s in AIR_STATES or (s == "pounce" or (s == "play" and self.play_step == "pounce")):
            self._update_air(now, dt)
            return
        if s in MOVING_STATES:
            if s == "chase":
                if self.cursor is None or (self.state_until and now >= self.state_until):
                    self.enter("idle", now, 1.5)
                    return
                screen = self.world.screen_at(self.body.x, self.body.y - 1)
                stop = 1.6 * self.body.half_width
                cx = self.cursor[0]
                self.target_x = self.world.clamp_x(screen, cx - math.copysign(stop, cx - self.body.x),
                                                   self.body.half_width)
            self._face(self.target_x - self.body.x)
            arrived = self.body.walk_toward(self.target_x, self.speed, dt)
            self.body.step(self.world, dt, self.gravity)
            if arrived:
                if s == "chase":
                    self.enter("pounce" if self.can_move and self.rng.random() < 0.5 else "happy", now)
                else:
                    self.enter("idle", now, self.rng.uniform(*self.profile()["idle_s"]) * 0.6)
            return
        if s == "play":
            self._update_play(now, dt)
            return
        if s == "sleep":
            if now - self.last_z > Z_EVERY_MS:
                self.last_z = now
                self.spawn_emote("z_small" if self.rng.random() < 0.5 else "z_big", now,
                                 life=2000, vx=3.0, count=1, speed=5.0)
        self.body.step(self.world, dt, self.gravity)
        if s in TIMED_STATES and self.state_until and now >= self.state_until:
            self._timed_out(now)
        elif s in ONE_SHOT_STATES and self.animator.finished:
            self._one_shot_done(now)

    def _update_air(self, now: float, dt: float) -> None:
        s = self.state
        idx = self.animator.index
        if s == "jump" and not self.launched and idx >= 1:
            self.launched = True
            self.body.launch(0.0, -math.sqrt(2 * self.gravity * 34 * self.unit))
        pouncing = s == "pounce" or (s == "play" and self.play_step == "pounce")
        if pouncing and not self.launched and idx >= 2:
            self.launched = True
            if self.can_move:
                dist = 30 * self.unit
                if s == "play" and self.ball:
                    dist = min(46 * self.unit, max(8 * self.unit, abs(self.ball.x - self.body.x)))
                hop = math.sqrt(2 * self.gravity * 10 * self.unit)
                flight = 2 * hop / self.gravity
                self.body.launch(self.facing * dist / flight, -hop)
        event = self.body.step(self.world, dt, self.gravity)
        if s == "jump" and self.animator.finished and not self.body.on_ground:
            self.animator.play(self.skin.animations["fall"], now)
            self.dirty = True
        if s == "fall" and self.body.on_ground and event != "landed":
            event = "landed"
        if event == "landed" or (self.body.on_ground and self.launched and s == "jump"):
            if s in AIR_STATES:
                self.enter("land", now)
                return
        if pouncing:
            if s == "play" and self.launched and self.body.on_ground and not self.swiped:
                self.swiped = True
                self._hit_ball(now, strong=True)
            if self.animator.finished and self.body.on_ground:
                if s == "play":
                    self.play_step = "approach"
                    self.animator.play(self.skin.animations["run"], now, restart=True)
                else:
                    self.enter("idle", now, self.rng.uniform(*self.profile()["idle_s"]))

    def _timed_out(self, now: float) -> None:
        s = self.state
        rng = self.rng
        if s == "idle":
            self._choose_from_idle(now)
        elif s == "sit":
            nxt = rng.choices(["idle", "lie", "yawn", "scratch"], [4, 3, 1.5, 1.5])[0]
            self._go(nxt, now)
        elif s == "lie":
            if rng.random() < self.profile()["sleep_chance"] or self._user_away():
                self.sleep_reason = "inactive" if self._user_away() else "tired"
                self._go("sleep", now)
            else:
                self._go(rng.choice(["stretch", "idle", "sit"]), now)
        elif s == "sleep":
            if self.sleep_reason == "inactive" and self._user_away():
                self.state_until = now + 30_000  # keep napping while the user is away
            else:
                self.enter("wake", now)

    def _one_shot_done(self, now: float) -> None:
        s = self.state
        if s == "wake":
            self.sleep_reason = None
            self._go(self.rng.choices(["stretch", "yawn", "idle"], [4, 3, 3])[0], now)
        elif s == "land" and self.playing:
            self.enter("play", now)
        else:
            self._go("idle", now)

    def _go(self, name: str, now: float) -> None:
        """Enter `name` with a sensible duration."""
        scale = {"lazy": 1.4, "balanced": 1.0, "energetic": 0.7}.get(self.settings.activity, 1.0)
        if name == "idle":
            self.enter("idle", now, self.rng.uniform(*self.profile()["idle_s"]))
        elif name in B.DURATIONS:
            lo, hi = B.DURATIONS[name]
            self.enter(name, now, self.rng.uniform(lo, hi) * scale)
        else:
            self.enter(name, now)

    def _user_away(self) -> bool:
        return (self.settings.sleep_when_inactive and self.user_idle_ms is not None
                and self.user_idle_ms >= self.settings.inactivity_minutes * 60_000)

    def _choose_from_idle(self, now: float) -> None:
        if self.quiet:
            self._go(self.rng.choices(["idle", "sit", "lie", "blink"], [3, 4, 3, 1])[0], now)
            return
        if self._user_away():
            self._go("lie", now)
            return
        allow_moving = self.settings.movement and self.can_move
        allow_chase = (allow_moving and self.settings.cursor_chasing and self.cursor is not None
                       and self._cursor_on_my_screen())
        action = B.pick_action(self.rng, self.settings.activity, now / 1000.0,
                               self.cooldown_until, allow_moving, allow_chase)
        self.set_cooldown(action, now)
        if action == "stay":
            self.enter("idle", now, self.rng.uniform(*self.profile()["idle_s"]))
        elif action in ("walk", "run"):
            self._start_move(action, now)
        elif action == "chase":
            self.speed = B.CHASE_SPEED * self.unit * self.profile()["speed"]
            self.target_x = self.body.x
            self.enter("chase", now, self.rng.uniform(*B.DURATIONS["chase"]))
        elif action == "pounce":
            self._face(self.rng.choice([-1, 1]))
            self.enter("pounce", now)
        else:
            self._go(action, now)

    def _start_move(self, kind: str, now: float) -> None:
        screen = self.world.screen_at(self.body.x, self.body.y - 1)
        w = 2 * self.body.half_width
        for _ in range(6):
            dist = self.rng.uniform(1.5, 6.0 if kind == "walk" else 10.0) * w
            tx = self.world.clamp_x(screen, self.body.x + self.rng.choice([-1, 1]) * dist,
                                    self.body.half_width)
            if abs(tx - self.body.x) >= w:
                break
        else:
            self.enter("idle", now, 2.0)
            return
        self.target_x = tx
        base = B.WALK_SPEED if kind == "walk" else B.RUN_SPEED
        self.speed = base * self.unit * self.profile()["speed"]
        self._face(tx - self.body.x)
        self.enter(kind, now)

    def _face(self, dx: float) -> None:
        if dx and (dx > 0) != (self.facing > 0):
            self.facing = 1 if dx > 0 else -1
            self.dirty = True

    def _cursor_on_my_screen(self) -> bool:
        if self.cursor is None:
            return False
        mine = self.world.screen_at(self.body.x, self.body.y - 1)
        return self.world.screen_at(*self.cursor) == mine

    # ------------------------------------------------------------- effects
    def emote_origin(self) -> tuple[float, float]:
        ax, ay = self.skin.emote_anchor(self.animator.name or "idle")
        if self.facing > 0:
            ax = self.skin.frame_size[0] - ax
        return ax, ay + CANVAS_TOP

    def spawn_emote(self, kind: str, now: float, count: int = 1, rise: bool = True,
                    life: float = 1200, vx: float = 0.0, delay: float = 0,
                    speed: float = 12.0, dx: float = 0.0) -> None:
        if kind not in self.skin.effects:
            return
        ox, oy = self.emote_origin()
        for i in range(count):
            jitter = self.rng.uniform(-5, 3) if count > 1 else 0
            self.effects.append(Effect(kind, ox + jitter - 3 + dx * -self.facing, oy - 7, vx * self.facing,
                                       -speed if rise else 0.0, now, life, delay + i * 220,
                                       sticky=not rise))
        self.dirty = True

    def spawn_dust(self, now: float) -> None:
        if "dust" in self.skin.effects:
            self.effects.append(Effect("dust", 4, CANVAS_TOP + 27, -10, -3, now, 400))
            self.effects.append(Effect("dust", 18, CANVAS_TOP + 27, 10, -3, now, 400))

    def _update_effects(self, now: float, dt: float) -> None:
        if not self.effects:
            return
        alive = []
        for e in self.effects:
            if now < e.born + e.delay + e.life:
                if now >= e.born + e.delay:
                    e.x += e.vx * dt
                    e.y += e.vy * dt
                alive.append(e)
        self.effects = alive
        self.dirty = True

    def _effects_wait(self, now: float) -> float:
        """Wake only when an emote appears, expires or moves a whole sprite pixel."""
        wait = 1000.0
        for e in self.effects:
            start, end = e.born + e.delay, e.born + e.delay + e.life
            if now < start:
                wait = min(wait, start - now)
                continue
            wait = min(wait, end - now)
            speed = max(abs(e.vx), abs(e.vy))
            if speed > 0:
                wait = min(wait, max(FRAME_MS_EFFECTS, 1000.0 / speed))
        return max(1.0, wait)

    def visible_effects(self, now: float) -> list[Effect]:
        return [e for e in self.effects if e.visible(now)]

    # ---------------------------------------------------------------- ball
    def start_play(self, now: float) -> bool:
        """Throw the yarn ball in. Returns False if play is not possible."""
        if not self.can_move or self.state in ("drag",) or self.state in AIR_STATES:
            return False
        screen = self.world.screen_at(self.body.x, self.body.y - 1)
        side = self.facing if self.rng.random() < 0.7 else -self.facing
        bx = self.body.x + side * self.rng.uniform(4, 7) * 2 * self.body.half_width
        if not (screen.left + 20 < bx < screen.right - 20):
            side = -side
            bx = self.body.x + side * 5 * 2 * self.body.half_width
        r = 4.5 * self.unit
        bx = min(screen.right - r, max(screen.left + r, bx))
        self.ball = Ball(bx, screen.bottom - 40 * self.unit, r)
        self.ball.kick(-side * 40 * self.unit, 0)
        self.ball_started = now
        self.ball_hits = 0
        self.ball_goal = self.rng.randint(3, 5)
        self.ball_finished_at = None
        self.sleep_reason = None
        self.play_step = "approach"
        self.enter("play", now)
        return True

    def stop_play(self, now: float) -> bool:
        """End the yarn-ball game now (menu "Stop playing", or a click). False if not playing."""
        if self.ball is None and self.state != "play":
            return False
        self.ball = None                                 # the app fades and closes the ball window
        self.ball_finished_at = None
        self.play_step = "approach"
        if self.state == "play":
            self.enter("idle", now, 2)
        return True

    @property
    def playing(self) -> bool:
        return self.ball is not None and self.ball_finished_at is None

    def _update_play(self, now: float, dt: float) -> None:
        ball = self.ball
        if ball is None:
            self.enter("happy", now)
            return
        done = self.ball_hits >= self.ball_goal or now - self.ball_started > 25_000 \
            or self.ball_finished_at is not None
        if done:
            self.ball_finished_at = now
            self.enter("happy", now)
            return
        reach = 1.2 * self.body.half_width
        dx = ball.x - self.body.x
        self._face(dx)
        if self.play_step == "approach":
            if abs(dx) > 3.2 * self.body.half_width and self.ready("pounce", now) \
                    and ball.resting and self.rng.random() < 0.02:
                self.set_cooldown("pounce", now)
                self.play_step = "pounce"
                self.launched = False
                self.swiped = False
                self.animator.play(self.skin.animations["pounce"], now, restart=True)
                return
            if abs(dx) > reach:
                self.speed = B.RUN_SPEED * self.unit * self.profile()["speed"]
                target = ball.x - math.copysign(reach * 0.8, dx)
                if abs(dx) < 3 * self.body.half_width:
                    self.speed *= 0.5
                    self.animator.play(self.skin.animations["walk"], now)
                else:
                    self.animator.play(self.skin.animations["run"], now)
                self.body.walk_toward(target, self.speed, dt)
                self.body.step(self.world, dt, self.gravity)
            elif ball.y >= ball_floor(ball, self.world) - 2 and abs(ball.vx) < 60 * self.unit:
                self.play_step = "bat"
                self.swiped = False
                self.animator.play(self.skin.animations["play"], now, restart=True)
            else:
                self.animator.play(self.skin.animations["idle"], now)
        elif self.play_step == "bat":
            if self.animator.index >= 1 and not self.swiped:
                self.swiped = True
                self._hit_ball(now, strong=False)
            if self.animator.finished:
                self.play_step = "approach"
        self.dirty = True

    def _hit_ball(self, now: float, strong: bool) -> None:
        ball = self.ball
        if ball is None:
            return
        if abs(ball.x - self.body.x) > 2.6 * self.body.half_width:
            return
        u = self.unit
        if strong:
            ball.kick(self.facing * self.rng.uniform(260, 420) * u, -self.rng.uniform(260, 380) * u)
        else:
            ball.kick(self.facing * self.rng.uniform(140, 260) * u, -self.rng.uniform(120, 260) * u)
        self.ball_hits += 1
        if self.rng.random() < 0.5:
            self.spawn_emote("note", now, life=900)

    def _update_ball(self, now: float, dt: float) -> None:
        if self.ball is None:
            return
        self.ball.step(self.world, dt, self.gravity)
        if self.ball_finished_at is None and (
                now - self.ball_started > PLAY_LIMIT_MS                     # even mid-pounce
                or self.state not in ("play", "drag", "fall", "land")):     # play was interrupted
            self.ball_finished_at = now
            if self.state == "play" and self.play_step != "pounce":
                self.enter("happy", now)
        if self.ball_finished_at is not None and now - self.ball_finished_at > 2500:
            self.ball = None  # the app fades and closes the ball window

    def kick_ball_from(self, px: float, py: float) -> None:
        """The user clicked the ball: knock it away from the cursor."""
        if self.ball is None:
            return
        dx = self.ball.x - px
        self.ball.kick(math.copysign(220 * self.unit, dx or 1), -260 * self.unit)

    # --------------------------------------------------------------- input
    def on_click(self, now: float) -> None:
        if self.state in ("drag",) or self.state in AIR_STATES:
            return
        if self.clicks.add(now):
            self.enter("annoyed", now)
            return
        if self.state == "annoyed":
            return
        if self.state == "sleep":
            self.enter("wake", now)
            return
        if self.state == "play":
            self.stop_play(now)                          # a click is how you say "that's enough"
            self.enter("happy", now)
            return
        self.enter("happy", now)

    def on_double_click(self, now: float) -> None:
        if self.state in ("drag",) or self.state in AIR_STATES:
            return
        pestered = self.clicks.add(now)          # a double-click is two clicks
        pestered = self.clicks.add(now) or pestered
        if pestered:
            self.enter("annoyed", now)
            return
        if self.state == "sleep":
            self.enter("wake", now)
            return
        if self.body.on_ground and self.can_move:
            self.enter("jump", now)
        else:
            self.enter("happy", now)

    def on_drag_start(self, now: float) -> None:
        self.sleep_reason = None
        self.body.on_ground = False
        self.body.vx = self.body.vy = 0.0
        if self.state == "play":
            self.play_step = "approach"
        self.enter("drag", now)

    def on_drag_move(self, feet_x: float, feet_y: float) -> None:
        """Called with the requested feet position while held."""
        self.body.x, self.body.y = feet_x, feet_y
        self.body.on_ground = False

    def on_drop(self, now: float, vx: float, vy: float) -> None:
        if self.state != "drag":
            return
        screen = self.world.screen_at(self.body.x, self.body.y - 1)
        self.body.x = self.world.clamp_x(screen, self.body.x, self.body.half_width)
        limit = 900 * self.unit
        vx = max(-limit, min(limit, vx))
        vy = max(-limit, min(limit, vy))
        if self.body.y >= screen.bottom - 2 * self.unit:
            self.body.y = screen.bottom
            self.body.on_ground = True
            self.enter("land", now)
        else:
            self.body.launch(vx, vy)
            self.enter("fall", now)

    def on_hover(self, now: float) -> None:
        """The cursor entered the pet."""
        if self.state in CALM_STATES and self.ready("hover", now):
            self.set_cooldown("hover", now)
            self.enter(self.rng.choice(["alert", "look"]), now)

    def on_stroke(self, now: float) -> None:
        """The cursor was rubbed back and forth over the pet (petting)."""
        if not self.ready("love", now):
            return
        self.set_cooldown("love", now)
        if self.state == "sleep":
            self.spawn_emote("heart_small", now, count=1)  # purrs in its sleep
        elif self.state in CALM_STATES or self.state in ONE_SHOT_STATES - {"annoyed", "land"}:
            self.enter("love", now)

    def pet(self, now: float) -> None:
        """'Pet' from the menu."""
        if self.state in AIR_STATES or self.state == "drag":
            return
        self.enter("love", now)

    def on_cursor(self, now: float, pos: tuple[float, float] | None, idle_ms: float | None) -> None:
        """Feed the global cursor position and user idle time (None = unknown)."""
        self.cursor = pos
        was_away = self._user_away()
        self.user_idle_ms = idle_ms
        if self.state == "sleep" and self.sleep_reason == "inactive" and was_away and not self._user_away():
            self.enter("wake", now)
            return
        if pos is None or self.state not in CALM_STATES or not self.ready("notice", now):
            return
        dx = pos[0] - self.body.x
        dy = pos[1] - (self.body.y - self.body.height / 2)
        if math.hypot(dx, dy) < 5 * self.body.half_width:
            self.set_cooldown("notice", now)
            self._face(dx)
            self.enter("look" if self.rng.random() < 0.6 else "alert", now)

    def set_skin(self, skin: SkinManifest) -> None:
        """Swap to another animal without interrupting what the pet is doing.

        Every skin has the same animation names, so the current animation
        simply continues with the new frames (clamped if it has fewer).
        """
        self.skin = skin
        current = self.animator.anim
        if current is not None:
            new = skin.animations.get(current.name) or skin.animations["idle"]
            self.animator.anim = new
            self.animator.index = min(self.animator.index, len(new.durations_ms) - 1)

    def summon(self, now: float, x: float, screen_name: str | None = None) -> None:
        self.place(x, screen_name)
        self.sleep_reason = None
        self.enter("happy", now)

    # ------------------------------------------------------------- output
    def frame(self) -> tuple[str, int, bool]:
        """(animation, frame index, mirrored) to draw."""
        mirrored = (self.facing > 0) == (self.skin.facing == "left")
        return self.animator.name or "idle", self.animator.index, mirrored

    def needs_fast_ticks(self) -> bool:
        return (self.puppet or self.state in MOVING_STATES or self.state in AIR_STATES or self.state == "pounce"
                or self.state == "play" or self.ball is not None)

    def next_wakeup_ms(self, now: float) -> float:
        """How long the app may sleep before the next tick."""
        if self.needs_fast_ticks():
            return FRAME_MS_MOVING
        waits = []
        change = self.animator.ms_until_change(now)
        if change is not None:
            waits.append(change)
        if self.animator.finished:
            waits.append(0)
        if self.state_until is not None:
            waits.append(max(0.0, self.state_until - now))
        if self.effects:
            waits.append(self._effects_wait(now))
        if self.state == "sleep":
            waits.append(max(0.0, Z_EVERY_MS - (now - self.last_z)))
            waits.append(CURSOR_POLL_ASLEEP)
        else:
            waits.append(CURSOR_POLL_AWAKE)
        return max(1.0, min(waits)) if waits else CURSOR_POLL_AWAKE


def ball_floor(ball: Ball, world: World) -> float:
    return world.screen_at(ball.x, ball.y).bottom - ball.radius
