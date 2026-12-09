"""The six multiplayer minigames, simulated on the server.

Every game is one-dimensional along the room (x in 0..ROOM_W) with jumping
(y above the floor). Clients send only high-level inputs: ``move`` (a target x),
``jump``, ``kick``, ``pull``, ``hide``/``seek`` (a hiding-spot number) and
``collect``. The server decides everything else, so nobody can cheat by
editing their own client, and hidden information (who hides where, where the
treasure is) is never put into the snapshots that go to every player.

d = +1 faces right, -1 faces left (the art faces left; clients mirror it).
"""

from __future__ import annotations

import math

from tigerpet_net.protocol import ROOM_W
from tigerpet_net.sim import Activity, register

GRAVITY = 600.0
JUMP_V = 210.0           # apex about 37 units, about 0.7 s in the air
EDGE = 24.0              # pets stay this far from the walls


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


class Body:
    """A pet's physical state inside a game."""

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


class Game(Activity):
    """Countdown -> play -> results, with a clear start and end for every game."""

    title = "Game"
    min_players = 2
    rules = ""
    controls = ""
    countdown = 3.0
    result_time = 5.0
    round_time = 45.0
    speed = 90.0

    def __init__(self, members, rng, **params):
        super().__init__(members, rng, **params)
        self.phase = "countdown"
        self.phase_t = 0.0
        self.bodies: dict[str, Body] = {}
        self.setup()

    # ---- hooks -----------------------------------------------------------
    def setup(self) -> None:
        self.slots = {uid: self.slot_x(i) for i, uid in enumerate(self.members)}
        for uid in self.members:                 # pets walk from where they were to their start spots
            self.bodies[uid] = Body(self.starts.get(uid, self.slots[uid]))
            self.bodies[uid].target = self.slots[uid]

    def slot_x(self, i: int) -> float:
        n = max(1, len(self.members))
        return 90.0 + (ROOM_W - 180.0) * (i + 0.5) / n

    def begin(self) -> None: ...
    def play(self, dt: float) -> None: ...
    def over(self) -> bool:
        return self.t_play >= self.round_time
    def conclude(self) -> dict:
        return {}
    def extra_state(self) -> dict:
        return {}
    def extra_summary(self) -> dict:
        return {}

    # ---- engine ----------------------------------------------------------
    t_play = 0.0
    slots: dict = {}

    def step(self, dt: float) -> None:
        if self.finished:
            return
        self.t += dt
        self.phase_t += dt
        if self.phase == "countdown":
            for b in self.bodies.values():
                b.step(dt, self.speed * 1.6)
            if self.phase_t >= self.countdown:
                for uid, b in self.bodies.items():          # whoever is not there yet is placed
                    b.x, b.target = self.slots.get(uid, b.x), None
                self.phase, self.phase_t, self.t_play = "play", 0.0, 0.0
                self.begin()
        elif self.phase == "play":
            self.t_play += dt
            self.play(dt)
            if self.over():
                self.result = self.conclude()
                self.phase, self.phase_t = "results", 0.0
        else:
            for b in self.bodies.values():
                b.step(dt, self.speed)
            if self.phase_t >= self.result_time:
                self.finished = True

    def input(self, uid: str, kind: str, params: dict) -> None:
        b = self.bodies.get(uid)
        if b is None or self.phase != "play":
            return
        if kind == "move" and "x" in params:
            b.target = clamp(float(params["x"]), EDGE, ROOM_W - EDGE)
        elif kind == "jump":
            b.jump()
        else:
            self.on_input(uid, b, kind, params)

    def on_input(self, uid: str, body: Body, kind: str, params: dict) -> None: ...

    def drop(self, uid: str) -> None:
        super().drop(uid)
        self.bodies.pop(uid, None)
        self.on_drop(uid)

    def on_drop(self, uid: str) -> None: ...

    def pets(self) -> dict[str, dict]:
        out = {}
        winners = set((self.result or {}).get("winners", [])) if self.phase == "results" else set()
        for uid, b in self.bodies.items():
            pose = self.pose_for(uid, b)
            if self.phase == "results" and not b.airborne:
                pose["a"] = "celebrate" if uid in winners else "sit"
            out[uid] = pose
        return out

    def pose_for(self, uid: str, b: Body) -> dict:
        return b.pose()

    def state(self) -> dict:
        if self.phase == "countdown":
            left = self.countdown - self.phase_t
        elif self.phase == "play":
            left = self.round_time - self.t_play
        else:
            left = self.result_time - self.phase_t
        left = max(0.0, left)
        base = {"k": self.kind, "ph": self.phase, "left": round(left, 1)}
        base.update(self.extra_state())
        if self.phase == "results":
            base["result"] = self.result
        return base

    def summary(self) -> dict:
        return {"title": self.title, "rules": self.rules, "controls": self.controls,
                "round": self.round_time, **self.extra_summary()}


# ------------------------------------------------------------------- tag
@register("tag")
class Tag(Game):
    title = "Tag"
    rules = "One pet is It. Touch someone to pass it on. Jump over the chaser to stay safe. Least time as It wins."
    controls = "Click where to run. Jump to dodge."
    round_time = 45.0
    TOUCH = 14.0
    IMMUNITY = 1.5

    def begin(self):
        self.chaser = self.rng.choice(self.members)
        self.it_time = {u: 0.0 for u in self.members}
        self.immune: dict[str, float] = {}

    chaser = ""
    it_time: dict = {}
    immune: dict = {}

    def play(self, dt):
        for uid, b in self.bodies.items():
            b.step(dt, self.speed * (1.06 if uid == self.chaser else 1.0))
        for u in list(self.immune):
            self.immune[u] -= dt
            if self.immune[u] <= 0:
                del self.immune[u]
        if self.chaser in self.it_time:
            self.it_time[self.chaser] += dt
        c = self.bodies.get(self.chaser)
        if c is None:
            return
        for uid, b in self.bodies.items():
            if uid == self.chaser or uid in self.immune or b.airborne or c.airborne:
                continue
            if abs(b.x - c.x) < self.TOUCH:
                self.immune[self.chaser] = self.IMMUNITY       # the old chaser cannot tag straight back
                self.chaser = uid
                break

    def on_drop(self, uid):
        self.it_time.pop(uid, None)
        if uid == self.chaser and self.bodies:
            self.chaser = self.rng.choice(sorted(self.bodies))

    def conclude(self):
        ranking = sorted(self.it_time, key=lambda u: self.it_time[u])
        best = self.it_time[ranking[0]] if ranking else 0.0
        return {"ranking": ranking, "times": {u: round(t, 1) for u, t in self.it_time.items()},
                "winners": [u for u in ranking if abs(self.it_time[u] - best) < 0.05]}

    def pose_for(self, uid, b):
        pose = b.pose("it" if uid == self.chaser and self.phase == "play" else "")
        if uid == self.chaser and self.phase == "play" and pose["a"] == "walk":
            pose["a"] = "run"
        return pose

    def extra_state(self):
        return {"c": self.chaser, "s": {u: round(t, 1) for u, t in self.it_time.items()},
                "imm": sorted(self.immune)}


# ------------------------------------------------------------------ race
@register("race")
class Race(Game):
    title = "Race"
    rules = "Run to the flag. Jump the hurdles, or you stumble. Fastest wins."
    controls = "Jump (space) over the hurdles."
    round_time = 45.0
    START, FINISH = 40.0, 560.0
    HURDLES = (150.0, 230.0, 300.0, 380.0, 450.0, 510.0)
    RUN = 52.0

    def slot_x(self, i):
        return self.START

    def setup(self):
        super().setup()
        self.mult = {u: 0.96 + 0.08 * self.rng.random() for u in self.members}
        self.done: dict[str, float] = {}
        self.cleared: dict[str, int] = {u: 0 for u in self.members}

    mult: dict = {}
    done: dict = {}
    cleared: dict = {}

    def play(self, dt):
        for uid, b in self.bodies.items():
            if uid in self.done:
                b.target = None
                b.step(dt, 0)
                continue
            before = b.x
            speed = self.RUN * self.mult[uid]
            b.d = 1
            b.target = ROOM_W                         # always running forward
            b.step(dt, speed, hi=ROOM_W)
            for h in self.HURDLES:
                if before < h <= b.x:
                    if b.y >= 12.0:
                        self.cleared[uid] += 1
                    else:                             # clipped it
                        b.stun = 0.7
                        b.x = h - 8.0
            if b.x >= self.FINISH:
                self.done[uid] = round(self.t_play, 2)
                b.x = self.FINISH
                b.target = None
                b.hold, b.anim_hold = 99.0, "celebrate"

    def over(self):
        return len(self.done) >= len(self.bodies) or self.t_play >= self.round_time

    def conclude(self):
        finished = sorted(self.done, key=lambda u: self.done[u])
        rest = sorted((u for u in self.bodies if u not in self.done), key=lambda u: -self.bodies[u].x)
        ranking = finished + rest
        return {"ranking": ranking, "times": self.done, "winners": ranking[:1]}

    def extra_summary(self):
        return {"hurdles": list(self.HURDLES), "start": self.START, "finish": self.FINISH}

    def extra_state(self):
        return {"pos": {u: round(b.x, 1) for u, b in self.bodies.items()}, "fin": sorted(self.done, key=self.done.get)}

    def pose_for(self, uid, b):
        pose = b.pose()
        if self.phase == "play" and uid not in self.done and pose["a"] == "walk":
            pose["a"] = "run"
        return pose


# -------------------------------------------------------------- football
@register("football")
class Football(Game):
    title = "Football"
    rules = "Two teams. Kick the ball into the other team's goal. Most goals in the time wins."
    controls = "Click where to run. Kick when you are next to the ball."
    round_time = 60.0
    GOAL_H = 40.0
    KICK_RANGE = 17.0

    def setup(self):
        super().setup()
        self.team = {u: i % 2 for i, u in enumerate(self.members)}   # 0 defends the left goal
        self.score = [0, 0]
        self.ball = [ROOM_W / 2, 0.0, 0.0, 0.0]                     # x, y, vx, vy
        self.freeze = 0.0
        self.last_goal = -1
        self.kick_cd: dict[str, float] = {}

    team: dict = {}
    score: list = [0, 0]
    ball: list = [300.0, 0.0, 0.0, 0.0]
    freeze = 0.0
    last_goal = -1
    kick_cd: dict = {}

    def slot_x(self, i):
        side = i % 2
        row = i // 2
        return (150.0 - 25.0 * row) if side == 0 else (450.0 + 25.0 * row)

    def on_input(self, uid, body, kind, params):
        if kind != "kick" or self.freeze > 0 or self.kick_cd.get(uid, 0) > 0:
            return
        bx, by = self.ball[0], self.ball[1]
        if abs(bx - body.x) <= self.KICK_RANGE and by < 28.0:
            direction = 1 if self.team[uid] == 0 else -1
            self.ball[2] = direction * 260.0
            self.ball[3] = 80.0
            body.d = direction
            body.hold, body.anim_hold = 0.3, "kick"
            self.kick_cd[uid] = 0.4

    def play(self, dt):
        for u in list(self.kick_cd):
            self.kick_cd[u] = max(0.0, self.kick_cd[u] - dt)
        for b in self.bodies.values():
            b.step(dt, self.speed)
        if self.freeze > 0:
            self.freeze -= dt
            if self.freeze <= 0:
                self.reset_positions()
            return
        bx, by, vx, vy = self.ball
        vy -= 500.0 * dt
        by += vy * dt
        if by <= 0:
            by = 0.0
            vy = -vy * 0.45 if abs(vy) > 20 else 0.0
            vx *= max(0.0, 1.0 - 0.4 * dt)
        bx += vx * dt
        for b in self.bodies.values():                   # dribbling: walking into the ball nudges it
            if abs(bx - b.x) < 9.0 and by < 10.0 and abs(b.vx) > 5 and (bx - b.x) * b.vx > 0:
                if abs(vx) < abs(b.vx) * 1.15:
                    vx = b.vx * 1.15
        if bx < 0:
            if by < self.GOAL_H:
                return self.goal(1)
            bx, vx = 0.0, -vx * 0.6
        elif bx > ROOM_W:
            if by < self.GOAL_H:
                return self.goal(0)
            bx, vx = ROOM_W, -vx * 0.6
        self.ball = [bx, by, vx, vy]

    def goal(self, team: int) -> None:
        self.score[team] += 1
        self.last_goal = team
        self.freeze = 1.8
        self.ball = [ROOM_W / 2, 0.0, 0.0, 0.0]
        for u, b in self.bodies.items():
            if self.team[u] == team:
                b.hold, b.anim_hold = 1.8, "celebrate"
                b.jump()

    def reset_positions(self):
        for i, u in enumerate(self.members):
            if u in self.bodies:
                self.bodies[u].x = self.slot_x(i)
                self.bodies[u].target = None
                self.bodies[u].hold = 0.0

    def conclude(self):
        a, b = self.score
        win = 0 if a > b else 1 if b > a else None
        winners = [u for u in self.members if win is not None and self.team.get(u) == win]
        return {"score": list(self.score), "winners": winners, "draw": win is None,
                "teams": dict(self.team)}

    def extra_summary(self):
        return {"goal_h": self.GOAL_H, "teams": dict(self.team)}

    def extra_state(self):
        return {"ball": [round(self.ball[0], 1), round(self.ball[1], 1)], "sc": list(self.score),
                "tm": dict(self.team), "goal": self.last_goal if self.freeze > 0 else -1}

    def pose_for(self, uid, b):
        pose = b.pose()
        pose["d"] = pose["d"] if b.vx else (1 if self.ball[0] >= b.x else -1)
        return pose


# ------------------------------------------------------------ hide and seek
@register("hide_seek")
class HideSeek(Game):
    title = "Hide and seek"
    rules = "Hiders run to a hiding spot while the seeker counts. Then the seeker checks the spots. Find everyone to win."
    controls = "Hiders: click a spot to hide. Seeker: click a spot to look there."
    HIDE_TIME, SEEK_TIME = 12.0, 40.0
    SPOTS = (70.0, 160.0, 250.0, 350.0, 440.0, 530.0)
    KINDS = ("bush", "box", "barrel", "bush", "box", "barrel")

    def setup(self):
        super().setup()
        self.seeker = self.rng.choice(self.members)
        self.stage = "hide"
        self.spot: dict[str, int] = {}          # hider -> spot (secret)
        self.found: list[str] = []
        self.checked: list[int] = []
        self.look: int | None = None
        centre = ROOM_W / 2
        for uid, b in self.bodies.items():
            b.x = centre if uid == self.seeker else self.rng.choice(self.SPOTS) + self.rng.uniform(-30, 30)
            b.target = None
            self.slots[uid] = b.x

    seeker = ""
    stage = "hide"
    spot: dict = {}
    found: list = []
    checked: list = []
    look = None

    @property
    def round_time(self):  # type: ignore[override]
        return self.HIDE_TIME + self.SEEK_TIME

    def hiders(self):
        return [u for u in self.bodies if u != self.seeker]

    def on_input(self, uid, body, kind, params):
        n = params.get("n")
        if n is None or not 0 <= n < len(self.SPOTS):
            return
        if kind == "hide" and uid != self.seeker and self.stage == "hide" and uid not in self.found:
            self.spot[uid] = n
            body.target = self.SPOTS[n]
            body.hidden = False
        elif kind == "seek" and uid == self.seeker and self.stage == "seek" and self.look is None:
            self.look = n
            body.target = self.SPOTS[n]

    def input(self, uid, kind, params):
        if kind == "move":                      # hiders and the seeker use spots, not free movement
            return
        super().input(uid, kind, params)

    def play(self, dt):
        if self.stage == "hide" and self.t_play >= self.HIDE_TIME:
            for u in self.hiders():             # anyone undecided gets a random free spot
                if u not in self.spot:
                    self.spot[u] = self.rng.randrange(len(self.SPOTS))
            self.stage = "seek"
        for uid, b in self.bodies.items():
            fast = 1.25 if uid == self.seeker else 1.0
            if uid == self.seeker and self.stage == "hide":
                b.target = None                 # the seeker is counting, eyes closed
            b.step(dt, self.speed * fast)
            if uid in self.spot and uid not in self.found:
                arrived = b.target is None and abs(b.x - self.SPOTS[self.spot[uid]]) < 2.0
                if arrived or self.stage == "seek":
                    b.hidden = True
        if self.stage == "seek" and self.look is not None:
            s = self.bodies.get(self.seeker)
            if s is not None and s.target is None:
                for u, n in list(self.spot.items()):
                    if n == self.look and u not in self.found:
                        self.found.append(u)
                        hb = self.bodies[u]
                        hb.hidden, hb.x = False, self.SPOTS[n] + 14.0
                        hb.hold, hb.anim_hold = 1.5, "happy"
                if self.look not in self.checked:
                    self.checked.append(self.look)
                s.hold, s.anim_hold = 0.5, "alert"
                self.look = None

    def over(self):
        return self.t_play >= self.round_time or (self.stage == "seek" and len(self.found) >= len(self.hiders()))

    def on_drop(self, uid):
        self.spot.pop(uid, None)
        if uid in self.found:
            self.found.remove(uid)
        if uid == self.seeker:
            self.cancel("the seeker left")

    def conclude(self):
        hiders = self.hiders()
        for u, n in self.spot.items():                  # everyone comes out of hiding for the results
            if u in self.bodies and u not in self.found:
                self.bodies[u].hidden = False
                self.bodies[u].x = self.SPOTS[n] + 14.0
        seeker_wins = len(self.found) >= len(hiders)
        return {"seeker": self.seeker, "found": list(self.found), "hiders": hiders,
                "winners": [self.seeker] if seeker_wins else [u for u in hiders if u not in self.found],
                "seeker_wins": seeker_wins}

    def pose_for(self, uid, b):
        if b.hidden:                            # never reveal where a hider is
            return {"x": -100.0, "y": 0.0, "d": 1, "a": "idle", "act": "hidden"}
        if uid == self.seeker and self.stage == "hide":
            return {"x": b.x, "y": 0.0, "d": 1, "a": "think", "act": "counting"}
        return b.pose()

    def extra_summary(self):
        return {"spots": list(self.SPOTS), "kinds": list(self.KINDS), "hide_time": self.HIDE_TIME}

    def extra_state(self):
        return {"seeker": self.seeker, "stage": self.stage, "found": list(self.found), "chk": list(self.checked),
                "left": len(self.hiders()) - len(self.found), "look": self.look,
                "ready": sum(1 for u in self.hiders() if u in self.spot)}


# ------------------------------------------------------------- tug of war
@register("tug")
class Tug(Game):
    title = "Tug of war"
    rules = "Two teams pull the rope. Pull faster than the other team to drag the marker over your line."
    controls = "Press Pull (space) as fast as you can."
    round_time = 30.0
    STEP = 0.022
    PULL_CD = 0.14

    def setup(self):
        super().setup()
        self.team = {u: i % 2 for i, u in enumerate(self.members)}
        self.r = 0.0
        self.cd: dict[str, float] = {}
        self.pulls = {u: 0 for u in self.members}
        self.place()

    team: dict = {}
    r = 0.0
    cd: dict = {}
    pulls: dict = {}
    decided = False

    def place(self):
        centre = ROOM_W / 2 + self.r * 140.0
        rows = [0, 0]
        for u in self.members:
            if u not in self.bodies:
                continue
            side = self.team[u]
            b = self.bodies[u]
            b.x = clamp(centre + (-34.0 - 17.0 * rows[side] if side == 0 else 34.0 + 17.0 * rows[side]), EDGE, ROOM_W - EDGE)
            b.d = 1 if side == 0 else -1
            rows[side] += 1
            b.target = None
            self.slots[u] = b.x

    def on_input(self, uid, body, kind, params):
        if kind == "pull" and self.cd.get(uid, 0.0) <= 0.0 and not self.decided:
            self.cd[uid] = self.PULL_CD
            self.r = clamp(self.r + (-self.STEP if self.team[uid] == 0 else self.STEP), -1.0, 1.0)
            self.decided = abs(self.r) >= 1.0          # the first team over the line wins; later pulls are ignored
            self.pulls[uid] = self.pulls.get(uid, 0) + 1
            body.hold, body.anim_hold = 0.25, "pull"

    def input(self, uid, kind, params):
        if kind in ("move", "jump"):
            return
        super().input(uid, kind, params)

    def play(self, dt):
        for u in list(self.cd):
            self.cd[u] = max(0.0, self.cd[u] - dt)
        for b in self.bodies.values():
            b.hold = max(0.0, b.hold - dt)
        self.place()

    def over(self):
        return self.t_play >= self.round_time or self.decided

    def conclude(self):
        winner = 0 if self.r < -0.05 else 1 if self.r > 0.05 else None
        return {"r": round(self.r, 2), "winners": [u for u in self.members if winner is not None and self.team.get(u) == winner],
                "draw": winner is None, "teams": dict(self.team), "pulls": dict(self.pulls)}

    def pose_for(self, uid, b):
        a = "pull" if self.phase == "play" else b.anim()
        return {"x": b.x, "y": 0.0, "d": b.d, "a": a, "act": "pull"}

    def extra_summary(self):
        return {"teams": dict(self.team)}

    def extra_state(self):
        return {"r": round(self.r, 3), "tm": dict(self.team)}


# ------------------------------------------------------------ treasure hunt
@register("treasure")
class Treasure(Game):
    title = "Treasure hunt"
    min_players = 1
    rules = "Everyone searches together. The closer you are to buried treasure the warmer you get. Dig it up before time runs out."
    controls = "Click where to walk. Press Dig (space) when you are hot."
    round_time = 75.0
    DIG_RANGE = 14.0

    def setup(self):
        super().setup()
        self.total = 3 + len(self.members)
        self.chests: list[float] = []
        while len(self.chests) < self.total:
            x = self.rng.uniform(50.0, ROOM_W - 50.0)
            if all(abs(x - c) > 45.0 for c in self.chests):
                self.chests.append(x)
        self.dug: list[float] = []

    total = 0
    chests: list = []
    dug: list = []

    def on_input(self, uid, body, kind, params):
        if kind != "collect" or body.hold > 0:
            return
        body.hold, body.anim_hold = 0.6, "scratch"          # digging
        for c in list(self.chests):
            if abs(c - body.x) <= self.DIG_RANGE:
                self.chests.remove(c)
                self.dug.append(round(c, 1))
                body.hold, body.anim_hold = 0.9, "happy"
                break

    def play(self, dt):
        for b in self.bodies.values():
            b.step(dt, self.speed)

    def over(self):
        return self.t_play >= self.round_time or not self.chests

    def conclude(self):
        got = len(self.dug)
        return {"found": got, "total": self.total, "complete": got >= self.total,
                "winners": list(self.members) if got >= self.total else []}

    def warmth(self, x: float) -> int:
        if not self.chests:
            return 0
        return int(min(abs(c - x) for c in self.chests) // 10 * 10)

    def extra_summary(self):
        return {"total": self.total}

    def extra_state(self):
        return {"found": len(self.dug), "total": self.total, "chests": list(self.dug),
                "warm": {u: self.warmth(b.x) for u, b in self.bodies.items()}}
