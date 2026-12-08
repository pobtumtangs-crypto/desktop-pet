"""Telling clicks, double-clicks and drags apart.

Qt reports raw presses, moves and releases. PointerTracker turns them into
one of: ``click``, ``double_click``, ``drag_start``, ``drag_move`` and
``drop``. A single click is only reported once the double-click time has
passed without a second click, so a double-click never also counts as a
click. Times are in milliseconds.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass


@dataclass
class PointerEvent:
    kind: str  # click | double_click | drag_start | drag_move | drop
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0  # release velocity (px/s) for drops
    vy: float = 0.0


class PointerTracker:
    def __init__(self, drag_threshold: float = 6.0, double_click_ms: float = 400.0):
        self.drag_threshold = drag_threshold
        self.double_click_ms = double_click_ms
        self.pressed = False
        self.dragging = False
        self.press_pos = (0.0, 0.0)
        self.pending_click_at: float | None = None  # release time of a lone click
        self.pending_pos = (0.0, 0.0)
        self.second_press = False
        self.trail: deque[tuple[float, float, float]] = deque(maxlen=6)

    def press(self, t: float, x: float, y: float) -> list[PointerEvent]:
        self.pressed = True
        self.dragging = False
        self.press_pos = (x, y)
        self.trail.clear()
        self.trail.append((t, x, y))
        near = math.dist((x, y), self.pending_pos) <= self.drag_threshold * 2
        self.second_press = (self.pending_click_at is not None
                             and t - self.pending_click_at <= self.double_click_ms and near)
        return []

    def move(self, t: float, x: float, y: float) -> list[PointerEvent]:
        if not self.pressed:
            return []
        self.trail.append((t, x, y))
        if not self.dragging:
            if math.dist((x, y), self.press_pos) < self.drag_threshold:
                return []
            self.dragging = True
            out = []
            if self.pending_click_at is not None:  # a click before the drag still counts
                out.append(PointerEvent("click", *self.pending_pos))
                self.pending_click_at = None
            self.second_press = False
            out.append(PointerEvent("drag_start", x, y))
            return out
        return [PointerEvent("drag_move", x, y)]

    def release(self, t: float, x: float, y: float) -> list[PointerEvent]:
        if not self.pressed:
            return []
        self.pressed = False
        self.trail.append((t, x, y))
        if self.dragging:
            self.dragging = False
            vx, vy = self._velocity()
            return [PointerEvent("drop", x, y, vx, vy)]
        if self.second_press:
            self.second_press = False
            self.pending_click_at = None
            return [PointerEvent("double_click", x, y)]
        self.pending_click_at = t
        self.pending_pos = (x, y)
        return []

    def poll(self, t: float) -> list[PointerEvent]:
        """Call after the double-click interval to flush a waiting click."""
        if self.pending_click_at is not None and not self.pressed \
                and t - self.pending_click_at > self.double_click_ms:
            self.pending_click_at = None
            return [PointerEvent("click", *self.pending_pos)]
        return []

    def _velocity(self) -> tuple[float, float]:
        """Average velocity over the last ~100 ms of the drag."""
        if len(self.trail) < 2:
            return 0.0, 0.0
        t1, x1, y1 = self.trail[-1]
        for t0, x0, y0 in self.trail:
            if t1 - t0 <= 120:
                break
        dt = (t1 - t0) / 1000.0
        if dt <= 0.005:
            return 0.0, 0.0
        return (x1 - x0) / dt, (y1 - y0) / dt


class ClickCounter:
    """Counts recent clicks to notice when the pet is being pestered."""

    def __init__(self, window_ms: float = 2500.0, limit: int = 5):
        self.window_ms = window_ms
        self.limit = limit
        self.times: deque[float] = deque()

    def add(self, t: float) -> bool:
        """Register a click; True when the limit was reached (then resets)."""
        self.times.append(t)
        while self.times and t - self.times[0] > self.window_ms:
            self.times.popleft()
        if len(self.times) >= self.limit:
            self.times.clear()
            return True
        return False
