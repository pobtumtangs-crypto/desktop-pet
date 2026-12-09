"""Logical room coordinates <-> screen pixels.

The room is ROOM_W units wide whatever the monitor. Horizontal positions are
fractions of the screen's work area; heights are in sprite pixels (so a jump
looks the same size relative to the pet on every display and at every pet size).
"""

from __future__ import annotations

from tigerpet_net.protocol import ROOM_H, ROOM_W


def x_to_logical(px: float, left: float, width: float) -> float:
    return min(max((px - left) / max(width, 1.0) * ROOM_W, 0.0), ROOM_W)


def x_to_screen(x: float, left: float, width: float) -> float:
    return left + x / ROOM_W * width


def height_to_logical(height_px: float, scale: float) -> float:
    return min(max(height_px / max(scale, 0.01), 0.0), ROOM_H)


def height_to_screen(y: float, scale: float) -> float:
    return y * scale
