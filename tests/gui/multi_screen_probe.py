"""Helper for test_multi_monitor_bounds: run inside a two-screen X server."""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tigerpet.app import TigerPetApp  # noqa: E402
from tigerpet.config import Settings, SettingsStore  # noqa: E402
from tigerpet.platforms import get_adapter  # noqa: E402

def step(msg):  # progress markers, so a crash on CI shows where it happened
    print(f"probe: {msg}", file=sys.stderr, flush=True)


step("start")
qapp = QApplication([])
step(f"qapp {qapp.platformName()} screens={len(QGuiApplication.screens())}")
store = SettingsStore()
store.save(Settings(movement=False, last_x=300.0))
app = TigerPetApp(qapp, store, get_adapter(qapp.platformName()), rng=random.Random(1), force_no_tray=True)
step("app created")
app.start()
step("app started")
QTest.qWait(300)
scale_before = app.scale
screens = QGuiApplication.screens()
second = screens[1].availableGeometry()
now = app.now()
app.pet.on_drag_start(now)
app.pet.on_drag_move(second.x() + second.width() / 2, second.y() + 100)
app.pet.on_drop(now, 0, 0)
step("dropped")
for _ in range(200):
    QTest.qWait(20)
    if app.pet.state in ("land", "idle") and app.pet.body.on_ground:
        break
step("landed")
x, y = app.pet.body.x, app.pet.body.y
landed = next(i for i, s in enumerate(screens) if s.geometry().contains(int(x), int(y) - 2))
geo = app.window.geometry()
print(json.dumps({
    "screens": len(screens),
    "landed_screen": landed,
    "floor_ok": y == second.y() + second.height(),
    "inside": second.x() <= geo.x() and geo.x() + geo.width() <= second.x() + second.width(),
    "scale_before": scale_before,
    "scale_after": app.scale,
}))
app.shutdown()
