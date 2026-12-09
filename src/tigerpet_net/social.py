"""Autonomous social interactions between pets sharing a room."""

from __future__ import annotations

import random


class SocialDirector:
    def __init__(self, rng: random.Random):
        self.rng = rng

    def step(self, dt: float, pets: list[dict]) -> tuple[dict, list[dict]]:
        return {}, []
