"""Shared, non-competitive activities, plus registration of the minigames.

Pomodoro and movie mode do not move anybody: they publish a shared timer and
every client switches its own pet to calm behaviour. Group sleep, dance and
celebration, group photos and the shared toy are simulated here and the poses
are forced on the pets.
"""

from __future__ import annotations

import math

from tigerpet_net import games  # noqa: F401  (registers the six minigames)
from tigerpet_net.games import EDGE, Body, clamp
from tigerpet_net.protocol import ROOM_W
from tigerpet_net.sim import Activity, register

WALK = 48.0


def line_up(n: int, centre: float = ROOM_W / 2, gap: float = 34.0) -> list[float]:
    """n evenly spaced x positions centred on the room."""
    return [clamp(centre + (i - (n - 1) / 2.0) * gap, EDGE, ROOM_W - EDGE) for i in range(n)]


class Gather(Activity):
    """Pets walk to assigned spots, then hold a pose for ``hold`` seconds."""

    title = ""
    pose_anim = "idle"
    pose_act = ""
    hold = 10.0
    gap = 34.0
    min_players = 2

    def __init__(self, members, rng, **params):
        super().__init__(members, rng, **params)
        self.spots = dict(zip(self.members, line_up(len(self.members), gap=self.gap)))
        self.bodies: dict[str, Body] = {}
        self.t_hold = 0.0
        self.arrived = False
        for uid in self.members:
            self.bodies[uid] = Body(self.starts.get(uid, ROOM_W / 2))

    def step(self, dt):
        super().step(dt)
        everyone_there = True
        for uid, b in self.bodies.items():
            b.target = self.spots.get(uid, b.x)
            b.step(dt, WALK)
            if abs(b.x - self.spots.get(uid, b.x)) > 1.0:
                everyone_there = False
        if everyone_there:
            self.arrived = True
        if self.arrived:
            self.t_hold += dt
            if self.t_hold >= self.hold:
                self.finished = True
                self.result = {"completed": True}

    def drop(self, uid):
        self.bodies.pop(uid, None)
        self.spots.pop(uid, None)
        super().drop(uid)

    def pets(self):
        out = {}
        for uid, b in self.bodies.items():
            if self.arrived:
                out[uid] = {"x": b.x, "y": 0.0, "d": 1 if b.x < ROOM_W / 2 else -1,
                            "a": self.pose_anim, "act": self.pose_act}
            else:
                out[uid] = b.pose()
        return out

    def state(self):
        return {"k": self.kind, "left": round(max(0.0, self.hold - self.t_hold), 1) if self.arrived else self.hold,
                "there": self.arrived}

    def summary(self):
        return {"title": self.title}


@register("group_sleep")
class GroupSleep(Gather):
    title = "Group nap"
    pose_anim = "sleep"
    pose_act = "sleep"
    hold = 20.0
    gap = 26.0


@register("group_dance")
class GroupDance(Gather):
    title = "Group dance"
    pose_anim = "dance"
    pose_act = "dance"
    hold = 14.0
    gap = 36.0


@register("celebrate")
class Celebrate(Gather):
    title = "Celebration"
    pose_anim = "celebrate"
    pose_act = "celebrate"
    hold = 5.0
    gap = 40.0
    min_players = 1


@register("photo")
class Photo(Gather):
    """Everyone lines up and the clients draw a picture of the pets (never of a desktop)."""

    title = "Group photo"
    pose_anim = "sit"
    pose_act = "pose"
    hold = 5.0
    gap = 42.0
    min_players = 1
    COUNT = 3.0

    def state(self):
        n = self.t_hold
        shot = self.arrived and n >= self.COUNT
        return {"k": "photo", "there": self.arrived,
                "n": 0 if shot else (int(math.ceil(self.COUNT - n)) if self.arrived else 3),
                "shot": shot, "spots": {u: round(x, 1) for u, x in self.spots.items()}}


class Timer(Activity):
    """Shared timer: nobody is moved, clients switch their pets to calm behaviour."""

    title = ""
    min_players = 1
    quiet = True

    def __init__(self, members, rng, **params):
        super().__init__(members, rng, **params)
        self.minutes = int(params.get("minutes", self.default_minutes))

    default_minutes = 25

    def summary(self):
        return {"title": self.title, "quiet": self.quiet, "minutes": self.minutes}


@register("pomodoro")
class Pomodoro(Timer):
    """One focus period then a short break (about a fifth as long)."""

    title = "Study together"
    default_minutes = 25

    def __init__(self, members, rng, **params):
        super().__init__(members, rng, **params)
        self.focus = self.minutes * 60.0
        self.rest = max(60.0, round(self.minutes / 5.0) * 60.0)

    def step(self, dt):
        super().step(dt)
        if self.t >= self.focus + self.rest:
            self.finished = True
            self.result = {"completed": True, "focus_minutes": self.minutes}

    @property
    def phase(self):
        return "focus" if self.t < self.focus else "break"

    def state(self):
        if self.t < self.focus:
            return {"k": "pomodoro", "ph": "focus", "left": round(self.focus - self.t, 1)}
        return {"k": "pomodoro", "ph": "break", "left": round(self.focus + self.rest - self.t, 1)}


@register("movie")
class Movie(Timer):
    title = "Movie night"
    default_minutes = 30

    def step(self, dt):
        super().step(dt)
        if self.t >= self.minutes * 60.0:
            self.finished = True
            self.result = {"completed": True}

    def state(self):
        return {"k": "movie", "left": round(max(0.0, self.minutes * 60.0 - self.t), 1)}


@register("toy")
class SharedToy(Activity):
    """A ball of yarn everyone can bat around. Pets near it play; anyone can throw it."""

    title = "Shared toy"
    min_players = 1
    duration = 60.0
    REACH = 14.0

    def __init__(self, members, rng, **params):
        super().__init__(members, rng, **params)
        self.bodies = {u: Body(self.starts.get(u, ROOM_W * (0.25 + 0.5 * rng.random()))) for u in members}
        self.ball = [ROOM_W / 2, 20.0, 0.0, 60.0]
        self.cd = {u: 0.0 for u in members}          # a pet's own batting cooldown
        self.toss_cd = {u: 0.0 for u in members}     # a player's throw cooldown

    def input(self, uid, kind, params):
        b = self.bodies.get(uid)
        if b is None or kind != "toy" or "x" not in params:
            return
        if self.toss_cd[uid] <= 0.0 and abs(self.ball[0] - b.x) < 60.0:   # a gentle toss toward x
            direction = 1.0 if params["x"] >= self.ball[0] else -1.0
            self.ball[2] = direction * 110.0
            self.ball[3] = 90.0
            self.toss_cd[uid] = 0.5

    def step(self, dt):
        super().step(dt)
        bx, by, vx, vy = self.ball
        vy -= 480.0 * dt
        by += vy * dt
        if by <= 0:
            by, vy = 0.0, (-vy * 0.5 if abs(vy) > 25 else 0.0)
            vx *= max(0.0, 1.0 - 1.2 * dt)
        bx += vx * dt
        if bx < EDGE or bx > ROOM_W - EDGE:
            bx, vx = clamp(bx, EDGE, ROOM_W - EDGE), -vx * 0.7
        self.ball = [bx, by, vx, vy]
        # the pet nearest the toy runs over and bats it now and then
        if self.bodies:
            near = min(self.bodies, key=lambda u: abs(self.bodies[u].x - bx))
        for uid, b in self.bodies.items():
            self.cd[uid] = max(0.0, self.cd[uid] - dt)
            self.toss_cd[uid] = max(0.0, self.toss_cd[uid] - dt)
            b.target = bx if uid == near and abs(bx - b.x) > 8.0 else None
            b.step(dt, 70.0)
            if uid == near and abs(bx - b.x) <= self.REACH and by < 14.0 and self.cd[uid] <= 0.0 and abs(vx) < 30.0:
                self.ball[2] = (1 if self.rng.random() < 0.5 else -1) * self.rng.uniform(60.0, 120.0)
                self.ball[3] = 70.0
                self.cd[uid] = 1.2
                b.hold, b.anim_hold = 0.5, "play"
        if self.t >= self.duration:
            self.finished = True
            self.result = {"completed": True}

    def drop(self, uid):
        self.bodies.pop(uid, None)
        super().drop(uid)

    def pets(self):
        return {u: b.pose("toy") for u, b in self.bodies.items()}

    def state(self):
        return {"k": "toy", "ball": [round(self.ball[0], 1), round(self.ball[1], 1)],
                "left": round(max(0.0, self.duration - self.t), 1)}

    def summary(self):
        return {"title": self.title}
