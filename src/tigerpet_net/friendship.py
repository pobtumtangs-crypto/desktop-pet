"""Friendship levels.

Points come only from time spent together in a room and from finishing shared
activities. They never decay, there are no streaks and nothing here is a
purchase: higher levels simply unlock a few more social behaviours.
"""

from __future__ import annotations

from tigerpet_net.protocol import FRIEND_LEVELS

# points needed for levels 1..4 (level 0 is "Stranger": no friendship yet)
THRESHOLDS = (0, 30, 120, 400)
POINTS_PER_MINUTE = 1.0
POINTS_PER_ACTIVITY = 5.0

# the lowest level at which each social behaviour may happen
UNLOCK_LEVEL = {
    "greet": 0, "wave": 0, "follow": 1, "dance": 1, "chase": 1, "copy": 1, "celebrate": 0,
    "headbump": 2, "groom": 2, "share_food": 2, "play_fight": 2,
    "cuddle": 3, "group_sleep": 3,
}


def level_for(points: float, friends: bool = True) -> int:
    """0 Stranger .. 4 Best friend. Accepted friends start at Acquaintance."""
    if not friends:
        return 0
    level = 1
    for i, need in enumerate(THRESHOLDS[1:], start=2):
        if points >= need:
            level = i
    return level


def level_name(level: int) -> str:
    return FRIEND_LEVELS[max(0, min(level, len(FRIEND_LEVELS) - 1))]


def progress(points: float) -> tuple[int, float, float | None]:
    """(level, points, next threshold or None) for display."""
    level = level_for(points)
    nxt = THRESHOLDS[level] if level < len(THRESHOLDS) else None
    return level, points, nxt


def allowed(behaviour: str, level: int) -> bool:
    return level >= UNLOCK_LEVEL.get(behaviour, 99)
