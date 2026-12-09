"""Friendship levels.

Points come only from time spent together in a room and from finishing shared
activities. They never decay, there are no streaks and nothing here is a
purchase. Levels lock nothing: closer friends are simply more affectionate.
"""

from __future__ import annotations

from tigerpet_net.protocol import FRIEND_LEVELS

# points needed for levels 1..4 (level 0 is "Stranger": no friendship yet)
THRESHOLDS = (0, 30, 120, 400)
POINTS_PER_MINUTE = 1.0
POINTS_PER_ACTIVITY = 5.0

# the cosy, affectionate scenes grow likelier as two pets become closer friends
AFFECTIONATE = frozenset({"greet", "cuddle", "groom", "sit_together", "snuggle_nap", "headbump"})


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


def affection(behaviour: str, level: int) -> float:
    """Weight multiplier for a social scene: 1 for new friends, up to 3 for best friends."""
    return 1.0 + 0.5 * max(0, min(level, 4)) if behaviour in AFFECTIONATE else 1.0
