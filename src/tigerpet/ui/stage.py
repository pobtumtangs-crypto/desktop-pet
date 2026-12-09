"""The stage: one transparent, click-through strip along the bottom of the screen.

Remote pets, activity props, portals and name labels are drawn here as ordinary local
sprites. Nothing on this window is a picture of anyone's desktop, and it never takes
input: the other players' pets cannot click, type or move anything on this computer.

On native Wayland (no window positioning) the stage becomes a small floating panel
instead, because a compositor will not let an overlay place itself.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from tigerpet.ui.sprites import to_pixmap

PANEL_SIZE = (640, 200)
CACHE_MAX = 300


@dataclass
class Item:
    """Something to draw: a composed sprite image placed in stage (logical) pixels."""
    img: QImage
    x: float
    y: float
    alpha: float = 1.0
    label: str = ""
    label_x: float = 0.0       # centre of the label
    label_y: float = 0.0
    sprite_scale: float = 1.0  # extra size factor (portal pop-in / pop-out)


class StageWindow(QWidget):
    def __init__(self, framed: bool = False, on_top: bool = True):
        flags = Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
        if framed:
            flags |= Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint
        else:
            flags |= (Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                      | Qt.WindowType.WindowTransparentForInput)
        if on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.framed = framed
        if not framed:
            for attr in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_NoSystemBackground):
                self.setAttribute(attr, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("TigerPet room")
        self.items: list[Item] = []
        self.scale = 1
        self.dpr = 1.0
        self.unit = 1.0
        self._cache: dict[tuple, QPixmap] = {}
        self._key = None
        self.paints = 0
        self._font = QFont()
        self._font.setPointSize(8)
        self._font.setBold(True)

    # ------------------------------------------------------------- geometry
    def fit_to(self, left: float, bottom: float, width: float, height: float,
               scale: int, dpr: float, unit: float) -> None:
        """Cover ``width`` x ``height`` logical px whose bottom edge is at ``bottom``."""
        if (scale, dpr) != (self.scale, self.dpr):
            self._cache.clear()
        self.scale, self.dpr, self.unit = scale, dpr, unit
        if self.framed:
            self.setFixedSize(*PANEL_SIZE)
            return
        rect = QRect(int(left), int(bottom - height), int(width), int(height))
        if rect != self.geometry():
            self.setGeometry(rect)

    def floor_y(self) -> float:
        """Logical y of the floor inside this window."""
        return float(self.height())

    # ------------------------------------------------------------- scene
    def set_items(self, items: list[Item]) -> None:
        key = tuple((id(i.img), i.img.cacheKey(), round(i.x), round(i.y), round(i.alpha, 2), i.label,
                     round(i.sprite_scale, 2)) for i in items)
        if key == self._key:
            return
        self._key = key
        self.items = items
        self.update()

    def _pixmap(self, img: QImage) -> QPixmap:
        key = (img.cacheKey(), self.scale)
        pm = self._cache.get(key)
        if pm is None:
            if len(self._cache) > CACHE_MAX:
                self._cache.clear()
            pm = self._cache[key] = to_pixmap(img, self.scale, self.dpr)
        return pm

    def paintEvent(self, _event) -> None:
        self.paints += 1
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), QColor(30, 34, 44) if self.framed else Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.setFont(self._font)
        for it in self.items:
            pm = self._pixmap(it.img)
            w, h = pm.width() / self.dpr, pm.height() / self.dpr
            p.setOpacity(max(0.0, min(1.0, it.alpha)))
            if it.sprite_scale != 1.0:
                p.save()
                cx, cy = it.x + w / 2, it.y + h
                p.translate(cx, cy)
                p.scale(it.sprite_scale, it.sprite_scale)
                p.drawPixmap(int(-w / 2), int(-h), pm)
                p.restore()
            else:
                p.drawPixmap(int(round(it.x)), int(round(it.y)), pm)
            if it.label:
                self._label(p, it)
        p.end()

    def _label(self, p: QPainter, it: Item) -> None:
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(it.label)
        x = int(it.label_x - w / 2)
        y = int(it.label_y)
        p.setOpacity(max(0.0, min(1.0, it.alpha)) * 0.9)
        p.setPen(QColor(20, 20, 30))
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p.drawText(x + dx, y + dy, it.label)
        p.setPen(QColor(255, 255, 255))
        p.drawText(x, y, it.label)

