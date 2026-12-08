"""Behaviour tables: what the tiger likes to do and how often.

Tweak the numbers here to change its personality. Weights are relative
chances when the tiger finishes idling; cooldowns stop it repeating the
same trick too often; activity profiles scale everything for the
lazy / balanced / energetic setting.
"""

from __future__ import annotations

import random

# Relative chance of each action picked from idle.
BASE_WEIGHTS = {
    "stay": 8,       # keep idling a bit longer
    "walk": 24,
    "run": 5,
    "sit": 12,
    "lie": 6,
    "look": 9,
    "blink": 10,
    "stretch": 3,
    "yawn": 3,
    "scratch": 4,
    "think": 2,
    "confused": 1,
    "pounce": 4,     # pounce at an imaginary bug
    "chase": 5,      # run after the mouse cursor (if enabled)
}

# Seconds before the same action may be picked again.
COOLDOWNS = {
    "walk": 2, "run": 25, "sit": 10, "lie": 50, "look": 8, "blink": 2,
    "stretch": 45, "yawn": 40, "scratch": 30, "think": 40, "confused": 60,
    "pounce": 30, "chase": 80,
    # reactions
    "notice": 20, "hover": 12, "love": 4,
}

# Actions that move the pet across the screen.
MOVING_ACTIONS = {"walk", "run", "pounce", "chase"}

ACTIVITY = {
    "lazy": {
        "idle_s": (5.0, 12.0), "speed": 0.8, "sleep_chance": 0.65,
        "mult": {"walk": 0.5, "run": 0.15, "pounce": 0.3, "chase": 0.3,
                 "sit": 1.6, "lie": 2.5, "yawn": 1.5, "stretch": 1.2, "stay": 1.5},
    },
    "balanced": {
        "idle_s": (3.0, 8.0), "speed": 1.0, "sleep_chance": 0.4, "mult": {},
    },
    "energetic": {
        "idle_s": (1.5, 4.5), "speed": 1.25, "sleep_chance": 0.15,
        "mult": {"walk": 1.4, "run": 2.5, "pounce": 2.0, "chase": 1.6,
                 "sit": 0.6, "lie": 0.35, "yawn": 0.5, "stay": 0.6},
    },
}

# How long the calm states last (seconds), before activity scaling.
DURATIONS = {
    "sit": (6.0, 15.0),
    "lie": (8.0, 20.0),
    "sleep": (30.0, 120.0),
    "chase": (3.0, 6.0),
}

# Speeds in sprite pixels per second (multiplied by the display scale).
WALK_SPEED = 22.0
RUN_SPEED = 75.0
CHASE_SPEED = 80.0


def activity_profile(level: str) -> dict:
    return ACTIVITY.get(level, ACTIVITY["balanced"])


def pick_action(rng: random.Random, level: str, now_s: float, cooldown_until: dict,
                allow_moving: bool, allow_chase: bool, extra: dict | None = None) -> str:
    """Pick the next action from idle using weights, cooldowns and settings."""
    mult = activity_profile(level)["mult"]
    choices, weights = [], []
    for name, w in BASE_WEIGHTS.items():
        if name in MOVING_ACTIONS and not allow_moving:
            continue
        if name == "chase" and not allow_chase:
            continue
        if cooldown_until.get(name, 0.0) > now_s:
            continue
        w = w * mult.get(name, 1.0) * (extra or {}).get(name, 1.0)
        if w > 0:
            choices.append(name)
            weights.append(w)
    if not choices:
        return "stay"
    return rng.choices(choices, weights=weights, k=1)[0]
