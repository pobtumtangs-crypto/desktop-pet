"""Autonomous social interactions between pets that share a room.

A ``SocialDirector`` lives in every room. Every 8 to 20 seconds it may choose
two calm, willing pets and run a short, scripted, coordinated scene between
them: a nose touch and head rub, cuddling, sitting together, running side by
side, a snuggly nap... The server runs the script and forces the poses, so both
screens show the same thing. Choices use weighted randomness from the room's
seeded generator, so a room's behaviour is reproducible in tests. Rules:

* both pets must have "social interactions" switched on (the opt-out);
* only calm pets are drawn in (not asleep, being dragged, jumping, in an activity);
* per-room, per-pair and per-pet cooldowns keep it lively without being constant;
* every scene is open to everyone; closer friends are simply more affectionate
  (see friendship.affection);
* the meeting spot is chosen away from the other pets so scenes do not overlap;
* an owner can ask for a scene (``request``): it starts at once, unless the
  other pet is asleep, busy or has opted out.

Pets never wave at each other on their own: waving is not something animals do.
"""

from __future__ import annotations

import math
import random
from typing import Callable

from tigerpet_net.friendship import affection
from tigerpet_net.motion import EDGE, clamp
from tigerpet_net.protocol import ROOM_W

WALK = 44.0
CALM_ANIMS = frozenset({"idle", "blink", "look", "walk", "sit", "lie", "yawn", "scratch", "think", "stretch"})

# Face-to-face scenes as beats: kind -> [(seconds, anim a, anim b, gap, act word, facing)].
# A gap is in room units, about one sprite pixel: 27 puts two lowered heads cheek to cheek.
# facing "face": they look at each other; "same": side by side, looking the same way.
BEATS = {
    # walk up, touch noses, rub heads and cheeks, then step back happy
    "greet": [(0.9, "headbump", "headbump", 30.0, "love", "face"), (3.5, "nuzzle", "nuzzle", 27.0, "love", "face"),
              (0.7, "happy", "happy", 34.0, "love", "face")],
    "wave": [(2.2, "wave", "wave", 46.0, "wave", "face")],                 # only when an owner asks
    "headbump": [(1.6, "headbump", "headbump", 26.0, "headbump", "face")],
    "groom": [(4.5, "groom", "sit", 14.0, "groom", "face")],
    "share_food": [(4.0, "eat", "eat", 20.0, "fish", "face")],
    "dance": [(6.0, "dance", "dance", 32.0, "dance", "face")],
    "play_fight": [(4.0, "playfight", "playfight", 16.0, "playfight", "face")],
    "cuddle": [(5.0, "cuddle", "cuddle", 14.0, "love", "face")],
    # sit shoulder to shoulder, turn for a little head rub, then sit together again
    "sit_together": [(3.5, "sit", "sit", 18.0, "love", "same"), (2.0, "nuzzle", "nuzzle", 27.0, "love", "face"),
                     (3.5, "sit", "sit", 18.0, "love", "same")],
    # curl up nose to nose and fall asleep together
    "snuggle_nap": [(1.5, "lie", "lie", 20.0, "love", "face"), (12.0, "sleep", "sleep", 20.0, "love", "face"),
                    (0.8, "wake", "wake", 22.0, "love", "face")],
}
OTHER_KINDS = ("follow", "chase", "copy", "run_together")
WEIGHTS = {"greet": 1.5, "follow": 1.5, "dance": 1.0, "chase": 1.2, "copy": 0.8, "run_together": 1.5,
           "headbump": 1.5, "groom": 1.0, "share_food": 1.0, "play_fight": 1.3, "cuddle": 1.2,
           "sit_together": 1.2, "snuggle_nap": 0.6}
# what an owner can ask for (protocol.REQUEST_KINDS) -> the scene that runs
REQUESTS = {"nuzzle": "greet"}
COPY_STEPS = ((1.2, "walk", 36.0, 0), (0.8, "jump", 0.0, 1), (1.6, "dance", 0.0, 0),
              (1.2, "happy", 0.0, 0), (1.2, "walk", -36.0, 0))


def _pose(x, y, d, a, act=""):
    return {"x": x, "y": y, "d": d, "a": a, "act": act}


def _face(frm: float, to: float, keep: int = 1) -> int:
    return 1 if to > frm + 0.5 else -1 if to < frm - 0.5 else keep


class Walker:
    def __init__(self, x: float):
        self.x, self.d = x, 1

    def go(self, target: float, speed: float, dt: float) -> bool:
        gap = target - self.x
        step = clamp(gap, -speed * dt, speed * dt)
        self.x = clamp(self.x + step, EDGE, ROOM_W - EDGE)
        if abs(gap) > 0.5:
            self.d = 1 if gap > 0 else -1
        return abs(target - self.x) < 0.8


class Scene:
    kind = ""
    uids: tuple[str, ...] = ()
    done = False
    duration = 0.0
    asked_by: frozenset = frozenset()     # owners who asked for it: their own opt-out does not stop it

    def step(self, dt: float) -> dict[str, dict]:
        raise NotImplementedError


class PairScene(Scene):
    """Walk to a meeting point, then act out the scene's beats together."""

    def __init__(self, kind, a, b, xa, xb, meet):
        self.kind, self.uids = kind, (a, b)
        self.beats = BEATS[kind]
        self.duration = self.hold = sum(beat[0] for beat in self.beats)
        gap = self.beats[0][3]
        self.wa, self.wb = Walker(xa), Walker(xb)
        self.spot_a = clamp(meet - gap / 2.0, EDGE, ROOM_W - EDGE)
        self.spot_b = clamp(meet + gap / 2.0, EDGE, ROOM_W - EDGE)
        if self.spot_b - self.spot_a < gap - 0.5:        # squeezed against a wall
            self.spot_a, self.spot_b = (EDGE, EDGE + gap) if meet < ROOM_W / 2 else (ROOM_W - EDGE - gap, ROOM_W - EDGE)
        self.centre = (self.spot_a + self.spot_b) / 2.0
        self.flip = xa > xb                               # never make the pair walk through each other
        if self.flip:
            self.spot_a, self.spot_b = self.spot_b, self.spot_a
        self.phase, self.t, self.waited = "approach", 0.0, 0.0

    def _beat(self):
        start, prev_gap = 0.0, self.beats[0][3]
        for i, beat in enumerate(self.beats):
            if self.t < start + beat[0] or i == len(self.beats) - 1:
                return beat, self.t - start, prev_gap
            start += beat[0]
            prev_gap = beat[3]
        raise AssertionError("unreachable")

    def step(self, dt):
        a, b = self.uids
        self.t += dt
        if self.phase == "approach":
            self.waited += dt
            ra = self.wa.go(self.spot_a, WALK, dt)
            rb = self.wb.go(self.spot_b, WALK, dt)
            if ra and rb:
                self.phase, self.t = "act", 0.0
            elif self.waited > 9.0:
                self.done = True
            return {a: _pose(self.wa.x, 0.0, self.wa.d, "walk"), b: _pose(self.wb.x, 0.0, self.wb.d, "walk")}
        if self.t >= self.hold:
            self.done = True
        (secs, anim_a, anim_b, gap, act, facing), into, prev_gap = self._beat()
        gap = prev_gap + (gap - prev_gap) * min(1.0, into / 0.3)      # ease between beats
        wob = 0.0
        ya = yb = 0.0
        if anim_a == "nuzzle":                            # rub heads: lean in and out, a little out of step
            wob = 1.5 * math.sin(into * 7.0)
        elif self.kind == "headbump":                     # lunge together at the middle of the scene
            wob = 5.0 * math.sin(math.pi * min(1.0, into / secs)) ** 2
        elif self.kind == "play_fight":
            wob = 3.0 * math.sin(into * 11.0)
            ya = max(0.0, 5.0 * math.sin(into * 9.0))
            yb = max(0.0, 5.0 * math.sin(into * 9.0 + 2.0))
        sign = -1 if self.flip else 1
        left = clamp(self.centre - gap / 2.0, EDGE, ROOM_W - EDGE)
        right = clamp(self.centre + gap / 2.0, EDGE, ROOM_W - EDGE)
        xa, xb = (right, left) if self.flip else (left, right)
        if facing == "face":
            da, db = sign, -sign
        else:
            da = db = 1 if self.centre < ROOM_W / 2 else -1
        return {a: _pose(xa + sign * wob, ya, da, anim_a, act),
                b: _pose(xb - sign * wob, yb, db, anim_b, act)}


class RunTogetherScene(Scene):
    """Line up side by side, run across the floor together, then stop together."""

    kind = "run_together"
    GAP = 22.0
    SPEED = 80.0

    def __init__(self, a, b, xa, xb):
        self.uids = (a, b)
        mid = (xa + xb) / 2.0
        self.dir = 1 if ROOM_W - mid > mid else -1        # towards the roomier side
        # the pet further along leads, so nobody runs through the other
        lead_first = (xa - xb) * self.dir >= 0
        self.lead, self.tail = (a, b) if lead_first else (b, a)
        self.wl = Walker(xa if lead_first else xb)
        self.wt = Walker(xb if lead_first else xa)
        self.target = clamp(self.wl.x + self.dir * 170.0, EDGE + 30.0, ROOM_W - EDGE - 30.0)
        self.phase, self.t = "line_up", 0.0
        self.duration = 170.0 / self.SPEED + 1.2

    def step(self, dt):
        self.t += dt
        lead, tail = self.lead, self.tail
        if self.phase == "line_up":
            ready = self.wt.go(self.wl.x - self.dir * self.GAP, WALK, dt)
            self.wl.d = self.dir
            if ready or self.t > 6.0:
                self.phase, self.t = "run", 0.0
            return {lead: _pose(self.wl.x, 0.0, self.dir, "look", "run"),
                    tail: _pose(self.wt.x, 0.0, self.wt.d, "walk", "run")}
        if self.phase == "run":
            arrived = self.wl.go(self.target, self.SPEED, dt)
            jostle = 5.0 * math.sin(self.t * 4.0)          # they bump along, now one nose ahead, now the other
            self.wt.x = clamp(self.wl.x - self.dir * (self.GAP + jostle), EDGE, ROOM_W - EDGE)
            if arrived or self.t > 6.0:
                self.phase, self.t = "stop", 0.0
            return {lead: _pose(self.wl.x, 0.0, self.dir, "run", "run"),
                    tail: _pose(self.wt.x, 0.0, self.dir, "run", "run")}
        if self.t >= 1.2:
            self.done = True
        return {lead: _pose(self.wl.x, 0.0, -self.dir, "happy", "run"),     # turn to each other, pleased
                tail: _pose(self.wt.x, 0.0, self.dir, "happy", "run")}


class FollowScene(Scene):
    kind = "follow"

    def __init__(self, a, b, xa, xb, rng):
        self.uids = (a, b)
        self.wa, self.wb = Walker(xa), Walker(xb)
        direction = 1 if (xa < ROOM_W / 2) else -1
        self.target = clamp(xa + direction * rng.uniform(110.0, 190.0), 60.0, ROOM_W - 60.0)
        self.t, self.settle = 0.0, 0.0
        self.duration = 9.0

    def step(self, dt):
        a, b = self.uids
        self.t += dt
        arrived = self.wa.go(self.target, 38.0, dt)
        behind = self.wa.x - self.wa.d * 24.0
        self.wb.go(behind, 42.0, dt)
        close = abs(self.wb.x - behind) < 3.0
        if arrived and close:
            self.settle += dt
            if self.settle > 1.2 or self.t > self.duration:
                self.done = True
        elif self.t > self.duration + 4.0:
            self.done = True
        moving_a = not arrived
        moving_b = abs(self.wb.x - behind) > 1.5
        return {a: _pose(self.wa.x, 0.0, self.wa.d, "walk" if moving_a else "happy", "follow"),
                b: _pose(self.wb.x, 0.0, self.wb.d if moving_b else self.wa.d, "walk" if moving_b else "happy", "follow")}


class ChaseScene(Scene):
    kind = "chase"

    def __init__(self, a, b, xa, xb, rng):
        self.uids = (a, b)
        self.wa, self.wb = Walker(xa), Walker(xb)
        self.t = 0.0
        self.duration = 5.0
        self.dir = 1 if xb >= xa else -1

    def step(self, dt):
        a, b = self.uids
        self.t += dt
        if self.t < self.duration:
            gap = self.wb.x - self.wa.x
            # the runner flees away from the chaser and turns around at the walls
            away = 1 if gap >= 0 else -1
            if (away > 0 and self.wb.x > ROOM_W - EDGE - 8) or (away < 0 and self.wb.x < EDGE + 8):
                away = -away
                self.wb.d = away
            self.wb.go(self.wb.x + away * 40.0, 78.0, dt)
            self.wa.go(self.wb.x, 74.0, dt)
            anims = ("run", "run")
        else:
            anims = ("happy", "happy")
            if self.t > self.duration + 1.4:
                self.done = True
        return {a: _pose(self.wa.x, 0.0, self.wa.d, anims[0], "chase"),
                b: _pose(self.wb.x, 0.0, self.wb.d, anims[1], "chase")}


class CopyScene(Scene):
    """The partner copies the leader's little routine a moment later."""

    kind = "copy"
    DELAY = 0.8
    GAP = 30.0

    def __init__(self, a, b, xa, xb, meet):
        self.uids = (a, b)
        self.wa, self.wb = Walker(xa), Walker(xb)
        self.base_a = clamp(meet - self.GAP / 2.0, 70.0, ROOM_W - 70.0 - self.GAP)
        self.base_b = self.base_a + self.GAP
        self.phase, self.t = "approach", 0.0
        self.total = sum(s[0] for s in COPY_STEPS)
        self.duration = self.total + self.DELAY

    def routine(self, t: float, x0: float):
        """(x, y, d, anim) of someone performing the routine, t seconds in."""
        x, start = x0, 0.0
        d = 1
        for dur, anim, dx, hop in COPY_STEPS:
            if t < start + dur:
                frac = (t - start) / dur
                return x + dx * frac, (26.0 * math.sin(math.pi * frac) if hop else 0.0), (1 if dx >= 0 else -1) if dx else d, anim
            x += dx
            d = 1 if dx > 0 else -1 if dx < 0 else d
            start += dur
        return x, 0.0, d, "happy"

    def step(self, dt):
        a, b = self.uids
        self.t += dt
        if self.phase == "approach":
            ra = self.wa.go(self.base_a, WALK, dt)
            rb = self.wb.go(self.base_b, WALK, dt)
            if (ra and rb) or self.t > 9.0:
                self.phase, self.t = "perform", 0.0
                self.done = not (ra and rb)
            return {a: _pose(self.wa.x, 0.0, self.wa.d, "walk"), b: _pose(self.wb.x, 0.0, self.wb.d, "walk")}
        if self.t >= self.duration:
            self.done = True
        xa, ya, da, aa = self.routine(self.t, self.base_a)
        xb, yb, db, ab = self.routine(max(0.0, self.t - self.DELAY), self.base_b)
        return {a: _pose(clamp(xa, EDGE, ROOM_W - EDGE), ya, da, aa, "copy"),
                b: _pose(clamp(xb, EDGE, ROOM_W - EDGE), yb, db, ab if self.t >= self.DELAY else "look", "copy")}


class GroupScene(Scene):
    """Three or more pets gather: a group nap or a small celebration."""

    def __init__(self, kind, uids, xs):
        self.kind, self.uids = kind, tuple(uids)
        n = len(self.uids)
        centre = ROOM_W / 2 + (sum(xs.values()) / n - ROOM_W / 2) * 0.4
        gap = 24.0 if kind == "group_sleep" else 34.0
        spots = [clamp(centre + (i - (n - 1) / 2.0) * gap, EDGE, ROOM_W - EDGE) for i in range(n)]
        self.walkers = {u: Walker(xs[u]) for u in self.uids}
        self.spots = dict(zip(self.uids, spots))
        self.hold = 10.0 if kind == "group_sleep" else 3.0
        self.duration = self.hold
        self.phase, self.t = "approach", 0.0

    def step(self, dt):
        self.t += dt
        out = {}
        if self.phase == "approach":
            arrived = [self.walkers[u].go(self.spots[u], WALK, dt) for u in self.uids]
            for u in self.uids:
                out[u] = _pose(self.walkers[u].x, 0.0, self.walkers[u].d, "walk")
            if all(arrived):
                self.phase, self.t = "act", 0.0
            elif self.t > 10.0:
                self.done = True
            return out
        if self.t >= self.hold:
            self.done = True
        for i, u in enumerate(self.uids):
            x = self.spots[u]
            if self.kind == "group_sleep":
                out[u] = _pose(x, 0.0, 1 if x < ROOM_W / 2 else -1, "sleep", "sleep")
            else:
                out[u] = _pose(x, max(0.0, 12.0 * math.sin(self.t * 7.0 + i)), 1, "celebrate", "celebrate")
        return out


class SocialDirector:
    ROOM_COOLDOWN = (8.0, 20.0)        # seconds between scene starts in one room
    PAIR_COOLDOWN = 30.0               # the same two pets, after their last scene ended
    PET_COOLDOWN = 10.0                # a little rest for each pet
    FIRST_MEETING = (3.0, 6.0)         # two pets say hello this soon after meeting

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.clock = 0.0
        self.next_at = rng.uniform(*self.FIRST_MEETING)
        self.last_start = -1e9
        self.scenes: list[Scene] = []
        self.pair_cd: dict[frozenset, float] = {}
        self.pet_cd: dict[str, float] = {}
        self.met: set[frozenset] = set()
        self.seen: set[str] = set()
        self.pending: list[dict] = []
        self.enabled = True

    def reset(self) -> None:
        """An activity took over the room: drop any scene in progress."""
        self.scenes.clear()

    # ------------------------------------------------------------------
    def busy(self) -> set[str]:
        return {u for s in self.scenes for u in s.uids}

    def step(self, dt: float, pets: list[dict], level_of: Callable[[str, str], int] | None = None):
        """Advance scenes. Returns ({uid: pose} to force, [events to tell clients])."""
        self.clock += dt
        views = {p["uid"]: p for p in pets}
        if set(views) - self.seen:                       # someone new arrived: say hello soon
            if self.seen:
                soon = self.clock + self.rng.uniform(*self.FIRST_MEETING)
                self.next_at = max(min(self.next_at, soon), self.last_start + self.ROOM_COOLDOWN[0])
            self.seen |= set(views)
        poses: dict[str, dict] = {}
        events, self.pending = self.pending, []
        for scene in list(self.scenes):
            ok = all(u in views and (views[u]["social"] or u in scene.asked_by) for u in scene.uids)
            if not ok or not self.enabled:
                self.scenes.remove(scene)
                self._cool(scene)
                continue
            poses.update(scene.step(dt))
            if scene.done:
                self.scenes.remove(scene)
                self._cool(scene)
        if self.enabled and self.clock >= self.next_at and not self.scenes:
            scene = self._choose(views, level_of or (lambda a, b: 2))
            if scene is not None:
                self._start(scene)
                poses.update(scene.step(0.0))
                events.append(self._event(scene))
                self.next_at = self.clock + self.rng.uniform(*self.ROOM_COOLDOWN)
            else:
                self.next_at = self.clock + 1.0
        return poses, events

    def request(self, a: str, b: str, kind: str, pets: list[dict]) -> str | None:
        """Owner ``a`` asks their pet to do ``kind`` with pet ``b``.

        Returns None when the scene starts (now, whatever the cooldowns), or why not:
        "not_here", "opted_out", "asleep" or "busy".
        """
        views = {p["uid"]: p for p in pets}
        if a == b or a not in views or b not in views:
            return "not_here"
        mine, theirs = views[a], views[b]
        if not theirs["social"]:
            return "opted_out"
        if theirs["a"] == "sleep":
            return "asleep"
        in_scene = self.busy()
        for uid, v in ((a, mine), (b, theirs)):
            if v["a"] == "drag" or (v.get("locked") and uid not in in_scene):
                return "busy"
        for scene in [s for s in self.scenes if a in s.uids or b in s.uids]:
            self.scenes.remove(scene)
        scene = self._pair_scene(REQUESTS.get(kind, kind), a, b, views)
        scene.asked_by = frozenset((a,))
        self._start(scene)
        self.pending.append({**self._event(scene), "asked": True})
        return None

    def _start(self, scene: Scene) -> None:
        self.scenes.append(scene)
        self.last_start = self.clock
        if len(scene.uids) == 2:
            self.met.add(frozenset(scene.uids))

    @staticmethod
    def _event(scene: Scene) -> dict:
        return {"kind": scene.kind, "users": list(scene.uids), "dur": round(scene.duration, 1), "phase": "start"}

    def _cool(self, scene: Scene) -> None:
        for u in scene.uids:
            self.pet_cd[u] = self.clock + self.PET_COOLDOWN
        if len(scene.uids) == 2:
            self.pair_cd[frozenset(scene.uids)] = self.clock + self.PAIR_COOLDOWN

    def _eligible(self, views: dict[str, dict]) -> list[str]:
        busy = self.busy()
        return [u for u, v in views.items()
                if v["social"] and u not in busy and not v.get("locked") and v["a"] in CALM_ANIMS
                and self.pet_cd.get(u, 0.0) <= self.clock]

    def _meeting_point(self, a: dict, b: dict, views: dict[str, dict], uids: set[str]) -> float:
        """A spot near the pair that keeps clear of every other pet."""
        mid = (a["x"] + b["x"]) / 2.0
        others = [v["x"] for u, v in views.items() if u not in uids]
        best, best_score = mid, -1e9
        for cand in [mid] + [clamp(mid + self.rng.uniform(-120.0, 120.0), 60.0, ROOM_W - 60.0) for _ in range(6)]:
            clear = min((abs(cand - x) for x in others), default=80.0)
            score = min(clear, 70.0) - 0.15 * abs(cand - mid)
            if score > best_score:
                best, best_score = cand, score
        return clamp(best, 60.0, ROOM_W - 60.0)

    def _choose(self, views: dict[str, dict], level_of) -> Scene | None:
        eligible = self._eligible(views)
        if len(eligible) < 2:
            return None
        # a group scene now and then when there are three or more calm pets
        if len(eligible) >= 3 and self.rng.random() < 0.15:
            kind = self.rng.choice(["celebrate", "group_sleep"])
            return GroupScene(kind, eligible, {u: views[u]["x"] for u in eligible})
        pairs = [(a, b) for i, a in enumerate(eligible) for b in eligible[i + 1:]
                 if self.pair_cd.get(frozenset((a, b)), 0.0) <= self.clock]
        if not pairs:
            return None
        fresh = [p for p in pairs if frozenset(p) not in self.met]
        if fresh:                                        # first meeting: always say hello
            a, b = self.rng.choice(fresh)
            return self._pair_scene("greet", a, b, views)
        weights = [1.0 / (1.0 + abs(views[a]["x"] - views[b]["x"]) / 150.0) for a, b in pairs]
        a, b = self.rng.choices(pairs, weights)[0]
        if self.rng.random() < 0.5:
            a, b = b, a
        level = level_of(a, b)
        kinds = list(WEIGHTS)
        kind = self.rng.choices(kinds, [WEIGHTS[k] * affection(k, level) for k in kinds])[0]
        return self._pair_scene(kind, a, b, views)

    def _pair_scene(self, kind: str, a: str, b: str, views: dict[str, dict]) -> Scene:
        xa, xb = views[a]["x"], views[b]["x"]
        if kind == "follow":
            return FollowScene(a, b, xa, xb, self.rng)
        if kind == "chase":
            return ChaseScene(a, b, xa, xb, self.rng)
        if kind == "run_together":
            return RunTogetherScene(a, b, xa, xb)
        meet = self._meeting_point(views[a], views[b], views, {a, b})
        if kind == "copy":
            return CopyScene(a, b, xa, xb, meet)
        return PairScene(kind, a, b, xa, xb, meet)
