"""The transparent, frameless window that shows the tiger.

The window never takes keyboard focus, has no taskbar entry (Qt.Tool) and
only draws what the app hands it. Mouse input is classified by
PointerTracker and forwarded to the app as high-level events.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from tigerpet.interaction import PointerEvent, PointerTracker


def base_flags(on_top: bool) -> Qt.WindowType:
    flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
             | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
    if on_top:
        flags |= Qt.WindowType.WindowStaysOnTopHint
    return flags


class SpriteWindow(QWidget):
    """Shared setup for the pet and the ball."""

    def __init__(self, on_top: bool, use_mask: bool):
        super().__init__(None, base_flags(on_top))
        for attr in (Qt.WidgetAttribute.WA_TranslucentBackground,
                     Qt.WidgetAttribute.WA_ShowWithoutActivating,
                     Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow,
                     Qt.WidgetAttribute.WA_NoSystemBackground):
            self.setAttribute(attr, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.use_mask = use_mask
        self.pixmap: QPixmap | None = None
        self._mask: QRegion | None = None

    def set_on_top(self, on_top: bool) -> None:
        visible = self.isVisible()
        pos = self.pos()
        self.setWindowFlags(base_flags(on_top))  # hides the window
        self.move(pos)
        if visible:
            self.show()

    def set_image(self, pixmap: QPixmap, logical_size: tuple[int, int], mask: QRegion | None) -> None:
        self.pixmap = pixmap
        if (self.width(), self.height()) != logical_size:
            self.setFixedSize(*logical_size)
        if self.use_mask and mask is not None and mask != self._mask:
            self._mask = mask
            # an empty mask would make the window vanish completely on X11
            self.setMask(mask if not mask.isEmpty() else QRegion(0, 0, 1, 1))
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        if self.pixmap is not None:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawPixmap(0, 0, self.pixmap)
        p.end()


class PetWindow(SpriteWindow):
    pointer = Signal(object)        # PointerEvent
    hovered = Signal()
    stroked = Signal()
    menu_requested = Signal(QPoint)
    system_move_started = Signal()

    def __init__(self, on_top: bool, use_mask: bool, system_move: bool = False):
        super().__init__(on_top, use_mask)
        self.setMouseTracking(True)
        self.system_move = system_move  # native Wayland: let the compositor move us
        hints = QGuiApplication.styleHints()
        self.tracker = PointerTracker(
            drag_threshold=max(4, QApplication.startDragDistance()),
            double_click_ms=hints.mouseDoubleClickInterval())
        self.click_timer = QTimer(self)
        self.click_timer.setSingleShot(True)
        self.click_timer.timeout.connect(self._flush_click)
        self._stroke_x: float | None = None
        self._stroke_dir = 0
        self._stroke_turns: list[float] = []
        self.setWindowTitle("TigerPet")

    @staticmethod
    def _now() -> float:
        return time.monotonic() * 1000.0

    def _emit(self, events: list[PointerEvent]) -> None:
        for ev in events:
            self.pointer.emit(ev)

    # --- mouse ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        g = event.globalPosition()
        self._emit(self.tracker.press(self._now(), g.x(), g.y()))

    def mouseMoveEvent(self, event) -> None:
        g = event.globalPosition()
        if self.tracker.pressed:
            events = self.tracker.move(self._now(), g.x(), g.y())
            if self.system_move and any(e.kind == "drag_start" for e in events):
                handle = self.windowHandle()
                if handle is not None and handle.startSystemMove():
                    self.tracker.pressed = False
                    self.tracker.dragging = False
                    self.system_move_started.emit()
                    return
            self._emit(events)
        else:
            self._track_stroke(g.x())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        g = event.globalPosition()
        self._emit(self.tracker.release(self._now(), g.x(), g.y()))
        if self.tracker.pending_click_at is not None:
            self.click_timer.start(int(self.tracker.double_click_ms) + 30)

    def _flush_click(self) -> None:
        self._emit(self.tracker.poll(self._now()))

    def contextMenuEvent(self, event) -> None:
        self.menu_requested.emit(event.globalPos())

    def enterEvent(self, event) -> None:
        self._stroke_x = None
        self._stroke_turns.clear()
        self.hovered.emit()
        super().enterEvent(event)

    def _track_stroke(self, x: float) -> None:
        """Rubbing the cursor back and forth over the tiger counts as petting."""
        now = self._now()
        if self._stroke_x is None:
            self._stroke_x = x
            return
        dx = x - self._stroke_x
        if abs(dx) < 3:
            return
        direction = 1 if dx > 0 else -1
        self._stroke_x = x
        if self._stroke_dir and direction != self._stroke_dir:
            self._stroke_turns = [t for t in self._stroke_turns if now - t < 1500] + [now]
            if len(self._stroke_turns) >= 3:
                self._stroke_turns.clear()
                self.stroked.emit()
        self._stroke_dir = direction


class BallWindow(SpriteWindow):
    clicked = Signal(float, float)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            g = event.globalPosition()
            self.clicked.emit(g.x(), g.y())
