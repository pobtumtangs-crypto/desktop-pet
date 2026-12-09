"""Simple one-dimensional movement shared by the server-scripted activities and social scenes.

x runs along the room floor (0..ROOM_W), y is height above it. d = +1 faces right, -1 faces left.
"""

from __future__ import annotations

from tigerpet_net.protocol import ROOM_W

GRAVITY = 600.0
JUMP_V = 210.0           # apex about 37 units, about 0.7 s in the air
EDGE = 24.0              # pets stay this far from the walls


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


class Body:
    """A pet's physical state inside a shared activity."""

    def __init__(self, x: float):
        self.x, self.y, self.vy, self.d = x, 0.0, 0.0, 1
        self.vx = 0.0
        self.target: float | None = None
        self.stun = 0.0
        self.hold = 0.0           # seconds a special animation is held
        self.anim_hold = ""
        self.hidden = False

    @property
    def airborne(self) -> bool:
        return self.y > 0.5

    def jump(self) -> bool:
        if not self.airborne and self.stun <= 0:
            self.vy = JUMP_V
            return True
        return False

    def step(self, dt: float, speed: float, lo: float = EDGE, hi: float = ROOM_W - EDGE) -> None:
        self.hold = max(0.0, self.hold - dt)
        self.stun = max(0.0, self.stun - dt)
        self.vx = 0.0
        if self.target is not None and self.stun <= 0:
            gap = self.target - self.x
            move = clamp(gap, -speed * dt, speed * dt)
            self.x = clamp(self.x + move, lo, hi)
            self.vx = move / dt if dt else 0.0
            if abs(gap) > 0.5:
                self.d = 1 if gap > 0 else -1
            if abs(self.target - self.x) < 0.5:
                self.target = None
        if self.airborne or self.vy > 0:
            self.vy -= GRAVITY * dt
            self.y += self.vy * dt
            if self.y <= 0:
                self.y, self.vy = 0.0, 0.0

    def anim(self) -> str:
        if self.hold > 0 and self.anim_hold:
            return self.anim_hold
        if self.stun > 0:
            return "annoyed"
        if self.airborne:
            return "jump"
        speed = abs(self.vx)
        return "run" if speed > 60 else "walk" if speed > 1 else "idle"

    def pose(self, act: str = "") -> dict:
        return {"x": self.x, "y": self.y, "d": self.d, "a": self.anim(), "act": act}
