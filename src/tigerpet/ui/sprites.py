"""Loading frames into Qt images and drawing pixel-perfect output.

Everything is first composed at the art's own resolution (a 32 x 48 canvas:
16 rows of headroom for emotes above the 32 x 32 frame) and only then
scaled by a whole number with nearest-neighbour sampling. That keeps every
sprite pixel square and sharp at every size, and emotes snap to the same
pixel grid as the tiger.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBitmap, QImage, QPainter, QPixmap, QRegion

from tigerpet.pet import CANVAS_H, CANVAS_TOP
from tigerpet.skin import SkinManifest


def device_scale(size: int, dpr: float, frame: int = 32) -> int:
    """Whole-number sprite scale in *device* pixels for a nominal size.

    With 150 % Windows scaling a 64 px pet becomes 96 device px (3x), so the
    art stays sharp instead of being resampled by 1.5x.
    """
    return max(1, round(size * dpr / frame))


def flip_h(img: QImage) -> QImage:
    if hasattr(img, "flipped"):  # Qt >= 6.9
        return img.flipped(Qt.Orientation.Horizontal)
    return img.mirrored(True, False)


class SpriteBank:
    def __init__(self, skin: SkinManifest):
        self.skin = skin
        fmt = QImage.Format.Format_ARGB32_Premultiplied
        self.frames: dict[str, list[QImage]] = {}
        for name, anim in skin.animations.items():
            imgs = []
            for path in anim.frames:
                img = QImage(str(path))
                if img.isNull():
                    raise ValueError(f"cannot load image {path}")
                imgs.append(img.convertToFormat(fmt))
            self.frames[name] = imgs
        self._mirrored: dict[tuple[str, int], QImage] = {}
        self.effects = {k: QImage(str(p)).convertToFormat(fmt) for k, p in skin.effects.items()}
        ball = skin.props.get("ball")
        self.ball = [QImage(str(p)).convertToFormat(fmt) for p in ball.frames] if ball else []
        self.canvas_w = skin.frame_size[0]
        self.canvas_h = CANVAS_H

    def frame(self, anim: str, index: int, mirrored: bool) -> QImage:
        imgs = self.frames.get(anim) or self.frames["idle"]
        index = min(index, len(imgs) - 1)
        if not mirrored:
            return imgs[index]
        key = (anim, index)
        if key not in self._mirrored:
            self._mirrored[key] = flip_h(imgs[index])
        return self._mirrored[key]

    def compose(self, anim: str, index: int, mirrored: bool, effects) -> QImage:
        canvas = QImage(self.canvas_w, self.canvas_h, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        p = QPainter(canvas)
        p.drawImage(0, CANVAS_TOP, self.frame(anim, index, mirrored))
        for e in effects:
            img = self.effects.get(e.kind)
            if img is not None:
                p.drawImage(QPoint(int(round(e.x)), int(round(e.y))), img)
        p.end()
        return canvas

    def tray_icon_image(self, px: int = 64) -> QImage:
        """The animal's face (with ears), cropped from the first idle frame."""
        idle = self.frames["idle"][0]
        top = next((y for y in range(idle.height())
                    if any(idle.pixelColor(x, y).alpha() for x in range(idle.width()))), 8)
        top = max(0, min(top - 1, 7))  # one row of air above the ears
        face = idle.copy(6, top, 19, 22 - top)
        side = max(face.width(), face.height())
        square = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
        square.fill(Qt.GlobalColor.transparent)
        p = QPainter(square)
        p.drawImage((side - face.width()) // 2, (side - face.height()) // 2, face)
        p.end()
        k = max(1, px // side)
        return square.scaled(side * k, side * k, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.FastTransformation)


def to_pixmap(img: QImage, scale: int, dpr: float) -> QPixmap:
    """Nearest-neighbour upscale by an integer factor for the given screen."""
    big = img.scaled(img.width() * scale, img.height() * scale,
                     Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    pm = QPixmap.fromImage(big)
    pm.setDevicePixelRatio(dpr)
    return pm


def alpha_region(img: QImage, unit: float) -> QRegion:
    """Region of non-transparent sprite pixels, scaled to logical window pixels.

    Used as the window mask on X11/Wayland so clicks on transparent pixels
    reach the windows underneath.
    """
    mask = QBitmap.fromImage(img.createAlphaMask())
    region = QRegion(mask)
    if region.isEmpty():
        return region
    if unit == 1:
        return region
    # scale each rectangle outward so the edges cover whole logical pixels
    out = QRegion()
    for r in region:
        x0, y0 = math.floor(r.x() * unit), math.floor(r.y() * unit)
        x1 = math.ceil((r.x() + r.width()) * unit)
        y1 = math.ceil((r.y() + r.height()) * unit)
        out = out.united(QRegion(x0, y0, x1 - x0, y1 - y0))
    return out


__all__ = ["SpriteBank", "to_pixmap", "alpha_region", "device_scale", "flip_h"]
