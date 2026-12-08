"""Frame timing for one animation, independent of movement.

The Animator only answers "which frame is showing now?" and "when does it
change next?". The app asks it after every timer tick, so no timer runs
faster than the animation actually needs.
"""

from __future__ import annotations

from tigerpet.skin import AnimationDef


class Animator:
    def __init__(self):
        self.anim: AnimationDef | None = None
        self.index = 0
        self.frame_started = 0.0  # ms timestamp when the current frame began
        self.finished = False
        self.loops_done = 0

    def play(self, anim: AnimationDef, now_ms: float, restart: bool = False) -> bool:
        """Start `anim`. Returns True if something changed."""
        if self.anim is not None and anim.name == self.anim.name and not restart:
            return False
        self.anim = anim
        self.index = 0
        self.frame_started = now_ms
        self.finished = False
        self.loops_done = 0
        return True

    @property
    def name(self) -> str | None:
        return self.anim.name if self.anim else None

    def update(self, now_ms: float) -> bool:
        """Advance frames whose time is up. Returns True if the frame changed.

        Several frames can be skipped at once if the app was busy, so the
        animation never drifts behind real time.
        """
        if self.anim is None or self.finished:
            return False
        changed = False
        durs = self.anim.durations_ms
        while now_ms - self.frame_started >= durs[self.index]:
            if self.index + 1 < len(durs):
                self.frame_started += durs[self.index]
                self.index += 1
                changed = True
            elif self.anim.loop:
                self.frame_started += durs[self.index]
                self.index = 0
                self.loops_done += 1
                changed = True
                if len(durs) == 1:
                    # a single looping frame never changes: stop spinning
                    self.frame_started = now_ms
                    changed = False
                    break
            else:
                self.finished = True
                break
        return changed

    def ms_until_change(self, now_ms: float) -> float | None:
        """Time until the next frame change (None when nothing will change)."""
        if self.anim is None or self.finished:
            return None
        if self.anim.loop and len(self.anim.durations_ms) == 1:
            return None
        remaining = self.anim.durations_ms[self.index] - (now_ms - self.frame_started)
        return max(0.0, remaining)
