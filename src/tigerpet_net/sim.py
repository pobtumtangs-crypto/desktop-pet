"""Interfaces for server-authoritative shared activities.

An Activity owns the truth about the pets that take part: while it runs, the
server overwrites each participant's position and animation from
``pets()`` and ignores what their client reports. Clients send only
high-level inputs (jump, kick, pull...) and render the state they are given.
"""

from __future__ import annotations

import random
from typing import Callable


class Activity:
    kind = "base"
    min_players = 1
    duration = 60.0

    def __init__(self, members: list[str], rng: random.Random, starts: dict[str, float] | None = None,
                 **params):
        self.members = list(members)
        self.rng = rng
        self.starts = dict(starts or {})   # where each pet is standing when the activity begins
        self.params = params
        self.t = 0.0
        self.finished = False
        self.result: dict | None = None
        self.cancel_reason: str | None = None

    # -- lifecycle -------------------------------------------------------
    def step(self, dt: float) -> None:
        self.t += dt

    def input(self, uid: str, kind: str, params: dict) -> None:
        """A participant's high-level input; unknown inputs are ignored."""

    def drop(self, uid: str) -> None:
        """A participant left or timed out."""
        if uid in self.members:
            self.members.remove(uid)
        if len(self.members) < self.min_players and not self.finished:
            self.cancel("not enough players")

    def cancel(self, reason: str) -> None:
        self.finished = True
        self.cancel_reason = reason
        self.result = {"cancelled": True, "reason": reason}

    # -- what the server and clients see ---------------------------------
    def pets(self) -> dict[str, dict]:
        """uid -> {x, y, d, a, act}: the pose the server forces on that pet."""
        return {}

    def state(self) -> dict:
        """Compact JSON state, sent to every room member with each snapshot."""
        return {}

    def summary(self) -> dict:
        """Static facts sent once when the activity starts (title, rules, roles)."""
        return {}


Factory = Callable[..., Activity]
REGISTRY: dict[str, Factory] = {}


def register(kind: str):
    def wrap(cls):
        cls.kind = kind
        REGISTRY[kind] = cls
        return cls
    return wrap


def create(kind: str, members: list[str], rng: random.Random, **params) -> Activity:
    if kind not in REGISTRY:
        raise KeyError(kind)
    return REGISTRY[kind](members, rng, **params)
