"""Small token-bucket rate limiter."""

from __future__ import annotations

import time
from collections import defaultdict, deque


class Bucket:
    """Allows ``rate`` events per second with bursts of up to ``burst``."""

    __slots__ = ("rate", "burst", "tokens", "stamp")

    def __init__(self, rate: float, burst: float, now: float | None = None):
        self.rate, self.burst = rate, burst
        self.tokens = burst
        self.stamp = time.monotonic() if now is None else now

    def take(self, now: float | None = None, cost: float = 1.0) -> bool:
        now = time.monotonic() if now is None else now
        self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
        self.stamp = now
        if self.tokens >= cost:
            self.tokens -= cost
            return True
        return False


class SlidingWindow:
    """At most ``limit`` events per key within ``window`` seconds (used per IP)."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.events: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None, *, record: bool = True) -> bool:
        now = time.monotonic() if now is None else now
        q = self.events[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        if record:
            q.append(now)
        return True

    def hit(self, key: str, now: float | None = None) -> None:
        self.events[key].append(time.monotonic() if now is None else now)

    def blocked(self, key: str, now: float | None = None) -> bool:
        return not self.allow(key, now, record=False)

    def prune(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        for key in [k for k, q in self.events.items() if not q or now - q[-1] > self.window]:
            del self.events[key]


# per-connection budgets: message type -> (events/second, burst)
LIMITS = {
    "pet": (15.0, 30.0),
    "input": (30.0, 60.0),
    "emote": (1.0, 4.0),
    "play_with": (0.5, 3.0),
    "say": (0.6, 4.0),
    "gift": (0.3, 3.0),
    "friend_request": (0.1, 5.0),
    "invite": (0.5, 5.0),
    "visit_invite": (0.5, 5.0),
    "visit_request": (0.5, 5.0),
    "room_join": (0.2, 5.0),
    "room_create": (0.2, 3.0),
    "activity": (0.5, 4.0),
    "profile": (0.2, 3.0),
    "delete_account": (0.05, 1.0),
}
DEFAULT_LIMIT = (10.0, 30.0)
