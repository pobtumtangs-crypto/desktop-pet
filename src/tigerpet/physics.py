"""Very small physics: gravity, floors, walls and a bouncing ball.

Everything is in logical screen pixels and seconds. The pet's position is
its *feet* (bottom centre), which makes "standing on the floor" trivial.
The floor of each monitor is the bottom of its available area (above the
taskbar / dock). No Qt here, so it can be unit tested.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    name: str = ""

    @property
    def left(self):
        return self.x

    @property
    def right(self):
        return self.x + self.w

    @property
    def top(self):
        return self.y

    @property
    def bottom(self):
        return self.y + self.h

    def contains(self, px, py) -> bool:
        return self.left <= px < self.right and self.top <= py < self.bottom


class World:
    """The set of monitor work areas the pet may live in."""

    def __init__(self, screens: list[Rect]):
        if not screens:
            screens = [Rect(0, 0, 1280, 720, "fallback")]
        self.screens = list(screens)

    def screen_at(self, x: float, y: float) -> Rect:
        """Monitor containing the point, or the nearest one."""
        for s in self.screens:
            if s.contains(x, y):
                return s
        for s in self.screens:  # a point just below a work area (feet on floor)
            if s.left <= x < s.right and s.top <= y <= s.bottom + 1:
                return s

        def dist(s: Rect) -> float:
            dx = max(s.left - x, 0, x - s.right)
            dy = max(s.top - y, 0, y - s.bottom)
            return math.hypot(dx, dy)

        return min(self.screens, key=dist)

    def screen_named(self, name: str | None) -> Rect | None:
        for s in self.screens:
            if name and s.name == name:
                return s
        return None

    def clamp_x(self, screen: Rect, x: float, half_width: float) -> float:
        lo = screen.left + half_width
        hi = screen.right - half_width
        if lo > hi:
            return (screen.left + screen.right) / 2
        return min(hi, max(lo, x))


GRAVITY = 2400.0  # px/s^2 at 64 px pet size; scaled by size


@dataclass
class Body:
    """The pet's physical state (feet position)."""

    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    on_ground: bool = True
    half_width: float = 16.0  # half of the visible sprite width
    height: float = 32.0

    def step(self, world: World, dt: float, gravity: float = GRAVITY) -> str | None:
        """Advance airborne motion. Returns 'landed', 'wall' or None."""
        event = None
        screen = world.screen_at(self.x, self.y - 1)
        if not self.on_ground:
            self.vy += gravity * dt
            self.x += self.vx * dt
            self.y += self.vy * dt
            # walls: bounce softly
            lo, hi = screen.left + self.half_width, screen.right - self.half_width
            if self.x < lo or self.x > hi:
                self.x = min(hi, max(lo, self.x))
                self.vx = -self.vx * 0.4
                event = "wall"
            # ceiling
            if self.y - self.height < screen.top:
                self.y = screen.top + self.height
                self.vy = max(0.0, self.vy)
            floor = screen.bottom
            if self.y >= floor and self.vy >= 0:
                self.y = floor
                self.vy = 0.0
                self.vx = 0.0
                self.on_ground = True
                event = "landed"
        else:
            # keep standing on the floor of the current monitor
            self.y = screen.bottom
            self.x = world.clamp_x(screen, self.x, self.half_width)
        return event

    def floor(self, world: World) -> float:
        return world.screen_at(self.x, self.y - 1).bottom

    def launch(self, vx: float, vy: float) -> None:
        self.vx, self.vy = vx, vy
        self.on_ground = False

    def walk_toward(self, target_x: float, speed: float, dt: float) -> bool:
        """Move horizontally toward target. Returns True when it arrives."""
        dx = target_x - self.x
        step = speed * dt
        if abs(dx) <= step:
            self.x = target_x
            return True
        self.x += math.copysign(step, dx)
        return False


@dataclass
class Ball:
    """A bouncy yarn ball."""

    x: float
    y: float  # centre
    radius: float
    vx: float = 0.0
    vy: float = 0.0
    spin: float = 0.0  # distance rolled, used to pick the frame
    resting: bool = False

    RESTITUTION = 0.55
    WALL_RESTITUTION = 0.7
    ROLL_FRICTION = 0.8  # fraction of speed lost per second on the floor

    def step(self, world: World, dt: float, gravity: float = GRAVITY) -> None:
        screen = world.screen_at(self.x, self.y)
        floor = screen.bottom - self.radius
        on_floor = self.y >= floor - 0.5
        if not (on_floor and abs(self.vy) < 1):
            self.vy += gravity * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.spin += abs(self.vx * dt)
        lo, hi = screen.left + self.radius, screen.right - self.radius
        if self.x < lo:
            self.x, self.vx = lo, abs(self.vx) * self.WALL_RESTITUTION
        elif self.x > hi:
            self.x, self.vx = hi, -abs(self.vx) * self.WALL_RESTITUTION
        if self.y - self.radius < screen.top:
            self.y, self.vy = screen.top + self.radius, abs(self.vy) * 0.5
        if self.y >= floor:
            self.y = floor
            if self.vy > 60:
                self.vy = -self.vy * self.RESTITUTION
            else:
                self.vy = 0.0
                self.vx *= max(0.0, 1.0 - self.ROLL_FRICTION * dt)
                if abs(self.vx) < 5:
                    self.vx = 0.0
        self.resting = self.vy == 0.0 and self.vx == 0.0 and self.y >= floor

    def kick(self, vx: float, vy: float) -> None:
        self.vx, self.vy = vx, vy
        self.resting = False
