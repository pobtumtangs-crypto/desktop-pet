"""Shared world art: props, portal frames, hearts and so on, loaded from ``assets/world``.

Every file there is a separate transparent PNG so a skin or a pack can swap any of them.
Frame sequences are numbered (``portal_0.png``, ``portal_1.png`` ...). If a file is missing the
art falls back to a plain coloured shape so a damaged install never crashes a game.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "world"
_FALLBACK_COLOURS = {
    "ball": "#f2f2f2", "rope": "#b5835a", "fish": "#79b8e8", "gift_box": "#e0527a", "chest": "#c8913a",
    "portal": "#8a5cf6", "heart": "#ff5c8a", "star": "#ffd23f", "note": "#6ad0f0", "bush": "#4f9d4f",
    "box": "#b88a55", "barrel": "#8a5a32", "hurdle": "#e8e8e8", "goal": "#ffffff", "flag": "#e24a4a",
    "yarn": "#e07ab8", "flower": "#f08ac0", "marker": "#e24a4a",
}
FRAME_RE = re.compile(r"^(?P<name>[a-z_]+?)_(?P<n>\d+)\.png$")


class WorldArt:
    def __init__(self, directory: Path | None = None):
        self.dir = Path(directory) if directory else ASSET_DIR
        self.images: dict[str, list[QImage]] = {}
        self.missing: set[str] = set()
        fmt = QImage.Format.Format_ARGB32_Premultiplied
        if self.dir.is_dir():
            frames: dict[str, dict[int, QImage]] = {}
            for path in sorted(self.dir.glob("*.png")):
                img = QImage(str(path))
                if img.isNull():
                    continue
                img = img.convertToFormat(fmt)
                m = FRAME_RE.match(path.name)
                if m:
                    frames.setdefault(m["name"], {})[int(m["n"])] = img
                else:
                    self.images[path.stem] = [img]
            for name, by_index in frames.items():
                self.images[name] = [by_index[i] for i in sorted(by_index)]

    def frames(self, name: str) -> list[QImage]:
        if name in self.images:
            return self.images[name]
        self.missing.add(name)
        self.images[name] = [self._placeholder(name)]
        return self.images[name]

    def get(self, name: str, t: float = 0.0, fps: float = 8.0) -> QImage:
        fr = self.frames(name)
        return fr[int(t * fps) % len(fr)] if len(fr) > 1 else fr[0]

    def _placeholder(self, name: str) -> QImage:
        img = QImage(10, 10, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(_FALLBACK_COLOURS.get(name, "#cccccc")))
        p.drawEllipse(1, 1, 8, 8)
        p.end()
        return img
