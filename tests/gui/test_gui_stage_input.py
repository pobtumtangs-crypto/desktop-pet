"""The party band along the bottom of the screen must never swallow clicks meant for other apps.

On X11 it is cut to the drawn pixels with a window mask. Where there is no mask (macOS, Windows)
it ignores the mouse except while the pointer is over a friend's pet. That second mode is checked
here on X11 by turning the mask off, with real pointer moves and clicks from xdotool.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not sys.platform.startswith("linux"),
    reason="needs an X11 display and xdotool (run tools/run_gui_tests.sh)")

from test_gui_smoke import pump, qapp, wait_for  # noqa: E402,F401


def xdo(*args):
    subprocess.run(["xdotool", *map(str, args)], check=True)


@pytest.fixture
def band(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QWidget

    from tigerpet.ui.stage import Item, StageWindow

    class Below(QWidget):                      # stands in for the Dock / another app under the band
        def __init__(self):
            super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            self.presses = 0

        def mousePressEvent(self, e):
            self.presses += 1

    below = Below()
    below.setGeometry(0, 780, 1200, 300)
    below.show()
    stage = StageWindow(use_mask=False, follow_cursor=True)
    stage.fit_to(0, 1080, 1200, 200, 2, 1.0, 2.0)
    img = QImage(32, 48, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    for x in range(8, 24):                     # a small opaque "pet" in the middle of the sprite
        for y in range(16, 48):
            img.setPixelColor(x, y, QColor(200, 120, 40, 255))
    stage.set_items([Item(img, 600, 200 - 96, uid="u-friend")])
    stage.show()
    pump(400)
    yield stage, below
    stage.hide()
    below.hide()
    stage.deleteLater()
    below.deleteLater()
    pump(100)


def test_clicks_on_empty_parts_of_the_band_reach_the_app_below(band):
    stage, below = band
    clicked = []
    stage.pet_clicked.connect(lambda *a: clicked.append(a))
    xdo("mousemove", 150, 1040)
    assert wait_for(lambda: stage.passes_clicks_through(), 2000)
    xdo("click", 1)
    assert wait_for(lambda: below.presses == 1, 2000), below.presses
    assert clicked == []


def test_a_friends_pet_on_the_band_can_still_be_clicked(band):
    stage, below = band
    clicked = []
    stage.pet_clicked.connect(lambda *a: clicked.append(a))
    xdo("mousemove", 600 + 32, 980 + 70)        # over the opaque pixels (sprite x 16, y 35, unit 2)
    assert wait_for(lambda: not stage.passes_clicks_through(), 2000)
    xdo("click", 1)
    assert wait_for(lambda: clicked, 2000)
    assert clicked[0][0] == "u-friend" and below.presses == 0
    xdo("mousemove", 150, 1040)                 # and moving away lets clicks through again
    assert wait_for(lambda: stage.passes_clicks_through(), 2000)
