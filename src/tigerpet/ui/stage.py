"""The stage: one transparent strip along the bottom of the screen.

Remote pets, activity props, portals and name labels are drawn here as ordinary local
sprites. Nothing on this window is a picture of anyone's desktop. Only the friends' pets
themselves take clicks (left: pet them, right: things to do together); every transparent
pixel stays click-through, and the pets cannot be dragged. The other players' pets cannot
click, type or move anything on this computer.

On native Wayland (no window positioning) the stage becomes a small floating panel
instead, because a compositor will not let an overlay place itself.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from tigerpet.ui.sprites import alpha_region, to_pixmap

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
    uid: str = ""              # set on a friend's pet: it can be clicked


class StageWindow(QWidget):
    pet_clicked = Signal(str, str, object)      # (uid, "left" | "right", global QPoint)

    def __init__(self, framed: bool = False, on_top: bool = True, use_mask: bool = True,
                 follow_cursor: bool = False):
        flags = Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
        if framed:
            flags |= Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint
        else:
            # Windows and macOS pass clicks on fully transparent pixels through by themselves;
            # on X11 a window mask of the drawn pixels does the same (``use_mask``).
            flags |= Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        if on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.framed = framed
        self.use_mask = use_mask and not framed
        self._regions: dict[tuple, QRegion] = {}
        self._hits: list[tuple[str, QRegion]] = []
        self._mask = QRegion()
        # Without a mask (macOS, Windows) the see-through band would swallow every click over it:
        # it ignores the mouse unless the pointer is over a friend's pet.
        self.follow_cursor = follow_cursor and not framed and not self.use_mask
        self._through: bool | None = None               # unknown until the first check after showing
        self._track_timer = QTimer(self)
        self._track_timer.setInterval(60)
        self._track_timer.timeout.connect(self._track_cursor)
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
        self._update_hits()
        self.update()

    # ------------------------------------------------------------- clicks
    def _region(self, it: Item) -> QRegion:
        """The item's drawn pixels, in stage coordinates."""
        if it.sprite_scale != 1.0:                      # popping through a portal: its box will do
            w, h = it.img.width() * self.unit * it.sprite_scale, it.img.height() * self.unit * it.sprite_scale
            full_w = it.img.width() * self.unit
            return QRegion(int(it.x + (full_w - w) / 2), int(it.y + it.img.height() * self.unit - h),
                           max(1, int(w)), max(1, int(h)))
        key = (it.img.cacheKey(), round(self.unit, 3))
        region = self._regions.get(key)
        if region is None:
            if len(self._regions) > CACHE_MAX:
                self._regions.clear()
            region = self._regions[key] = alpha_region(it.img, self.unit)
        return region.translated(int(round(it.x)), int(round(it.y)))

    def _update_hits(self) -> None:
        hits, drawn = [], QRegion()
        for it in self.items:
            if it.alpha <= 0.02:
                continue
            region = self._region(it)
            if it.uid and it.alpha >= 0.5:
                hits.append((it.uid, region))
            if self.use_mask:
                drawn = drawn.united(region)
                if it.label:
                    w = len(it.label) * 7 + 8
                    drawn = drawn.united(QRegion(int(it.label_x - w / 2), int(it.label_y - 12), w, 16))
        self._hits = hits
        if self.use_mask:
            if drawn.isEmpty():
                drawn = QRegion(0, 0, 1, 1)            # an empty mask would mean "no mask": the whole strip
            if drawn != self._mask:
                self._mask = drawn
                self.setMask(drawn)

    # ------------------------------------------------------------- pass clicks through
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.follow_cursor:
            # set on the first check, once the window is really on screen: some systems ignore
            # the flag on a window that is still being shown
            self._through = None
            self._track_timer.start()

    def hideEvent(self, event) -> None:
        self._track_timer.stop()
        super().hideEvent(event)

    def passes_clicks_through(self) -> bool:
        return bool(self._through)

    def _set_through(self, through: bool) -> None:
        handle = self.windowHandle()
        if handle is None:
            return
        handle.setFlag(Qt.WindowType.WindowTransparentForInput, through)
        self._through = through

    def _track_cursor(self) -> None:
        over_pet = self.pet_at(self.mapFromGlobal(QCursor.pos())) is not None
        if self._through is None or over_pet == self._through:
            self._set_through(not over_pet)

    def pet_at(self, point: QPoint) -> str | None:
        """The friend's pet drawn at ``point`` (stage coordinates), if any; the front one wins."""
        for uid, region in reversed(self._hits):
            if region.contains(point):
                return uid
        return None

    def accepts_click(self, point: QPoint) -> bool:
        return self.pet_at(point) is not None

    def pet_rect(self, uid: str) -> QRect | None:
        for u, region in self._hits:
            if u == uid:
                return region.boundingRect()
        return None

    def mousePressEvent(self, event) -> None:
        point = event.position().toPoint()
        uid = self.pet_at(point)
        if uid is None:
            event.ignore()
            return
        button = "right" if event.button() == Qt.MouseButton.RightButton else "left"
        self.pet_clicked.emit(uid, button, event.globalPosition().toPoint())
        event.accept()

    def contextMenuEvent(self, event) -> None:
        event.accept()                                  # handled on press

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

