"""Graphical smoke tests on a real X11 desktop.

They need an X server with a window manager, a compositor and a tray host;
``tools/run_gui_tests.sh`` starts a disposable one (Xvfb + openbox + picom
+ stalonetray). Real input is injected with xdotool (XTEST), so clicks go
through the X server exactly like a user's would.

Skipped automatically when DISPLAY or xdotool is missing.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not sys.platform.startswith("linux"),
    reason="needs an X11 display and xdotool (run tools/run_gui_tests.sh)")

ROOT = Path(__file__).resolve().parents[2]


def xdo(*args) -> str:
    return subprocess.run(["xdotool", *map(str, args)], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(["tigerpet-tests"])
    app.setQuitOnLastWindowClosed(False)
    return app


def pump(ms: int) -> None:
    from PySide6.QtTest import QTest
    QTest.qWait(ms)


def wait_for(pred, timeout_ms=5000, step=20) -> bool:
    end = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < end:
        pump(step)
        if pred():
            return True
    return pred()


@pytest.fixture
def make_app(qapp, tmp_path, monkeypatch):
    from tigerpet.app import TigerPetApp
    from tigerpet.config import Settings, SettingsStore
    from tigerpet.platforms import get_adapter

    monkeypatch.setenv("TIGERPET_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    apps = []

    def factory(force_no_tray=False, seed=1, **kw):
        store = SettingsStore()
        if not store.path.exists():
            store.save(Settings(**{"movement": False, "cursor_chasing": False, "last_x": 700.0, **kw}))
        app = TigerPetApp(qapp, store, get_adapter(qapp.platformName()), rng=random.Random(seed),
                          force_no_tray=force_no_tray)
        app.start()
        apps.append(app)
        wait_for(lambda: app.window.isVisible())
        pump(300)
        return app

    yield factory
    for app in apps:
        app.shutdown()
        app.window.deleteLater()
        app.ball_window.deleteLater()
    pump(100)


def body_point(app):
    """A global point on an opaque tiger pixel of the current frame."""
    from tigerpet.pet import CANVAS_TOP
    anim, idx, mirrored = app.pet.frame()
    img = app.bank.frame(anim, idx, mirrored)
    cx, cy = 16, 24  # middle of the body in sprite pixels
    for dy in range(0, 8):
        for dx in (0, 1, -1, 2, -2):
            if img.pixelColor(cx + dx, cy + dy).alpha():
                g = app.window.geometry()
                return (g.x() + int((cx + dx + 0.5) * app.unit),
                        g.y() + int((cy + dy + CANVAS_TOP + 0.5) * app.unit))
    raise AssertionError("no opaque pixel found")


def empty_point(app):
    """A global point inside the pet window that is fully transparent."""
    g = app.window.geometry()
    return g.x() + int(1.5 * app.unit), g.y() + int(1.5 * app.unit)


def xclick(x, y, repeat=1):
    xdo("mousemove", "--sync", x, y)
    pump(50)
    if repeat == 1:
        xdo("click", 1)
    else:
        xdo("click", "--repeat", repeat, "--delay", 80, 1)


# ----------------------------------------------------------------------------
def test_launch_window_flags_and_tray(make_app):
    from PySide6.QtCore import Qt
    app = make_app()
    flags = app.window.windowFlags()
    for f in (Qt.WindowType.FramelessWindowHint, Qt.WindowType.Tool,
              Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.WindowStaysOnTopHint):
        assert flags & f, f
    assert app.window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert app.tray is not None and app.tray.isVisible()
    # feet on the floor of the work area
    from PySide6.QtGui import QGuiApplication
    floor = QGuiApplication.primaryScreen().availableGeometry().bottom() + 1
    assert app.pet.body.y == floor
    g = app.window.geometry()
    assert g.y() + (16 + 30) * app.unit == pytest.approx(floor, abs=1)


def test_transparency_shows_desktop_through(make_app, qapp):
    from PySide6.QtGui import QColor, QGuiApplication, QPainter
    from PySide6.QtWidgets import QWidget

    class Red(QWidget):
        def paintEvent(self, _e):
            QPainter(self).fillRect(self.rect(), QColor(255, 0, 0))

    red = Red()
    red.setGeometry(500, 700, 500, 380)
    red.show()
    app = make_app(size=128)
    wait_for(lambda: app.window.isVisible())
    pump(500)
    shot = QGuiApplication.primaryScreen().grabWindow(0).toImage()
    ex, ey = empty_point(app)
    bx, by = body_point(app)
    empty = shot.pixelColor(ex, ey)
    body = shot.pixelColor(bx, by)
    red.close()
    assert (empty.red(), empty.green(), empty.blue()) == (255, 0, 0), "transparent pixels must show what is behind"
    assert body.red() > 200 and body.green() > 200 and body.blue() > 200, "tiger fur is white"


def test_clicks_on_transparent_pixels_pass_through(make_app, qapp):
    from PySide6.QtWidgets import QWidget

    class Catcher(QWidget):
        presses = 0

        def mousePressEvent(self, _e):
            Catcher.presses += 1

    catcher = Catcher()
    catcher.setGeometry(500, 700, 500, 380)
    catcher.show()
    app = make_app()
    pump(300)
    xclick(*empty_point(app))
    assert wait_for(lambda: Catcher.presses == 1, 2000), "click on empty pixel did not reach the window behind"
    assert app.pet.state != "happy"
    xclick(*body_point(app))
    assert wait_for(lambda: app.pet.state == "happy", 2000)
    assert Catcher.presses == 1, "click on the tiger leaked through"
    catcher.close()


def test_pet_does_not_steal_focus(make_app, qapp):
    from PySide6.QtWidgets import QLineEdit
    editor = QLineEdit()
    editor.setGeometry(100, 100, 300, 40)
    editor.show()
    pump(200)
    wid = int(editor.winId())
    xdo("windowactivate", "--sync", wid)
    pump(200)
    app = make_app()
    xclick(*body_point(app))
    pump(700)
    assert int(xdo("getactivewindow")) == wid
    editor.close()


def test_animation_frames_change(make_app):
    app = make_app()
    app.pet.enter("idle", app.now(), 30)
    seen = set()
    end = time.monotonic() + 2.5
    while time.monotonic() < end:
        pump(50)
        seen.add(app._last_key[:2])
    assert len(seen) >= 4, seen  # idle has 4 frames of 420 ms


def test_double_click_jumps(make_app):
    app = make_app()
    xclick(*body_point(app), repeat=2)
    assert wait_for(lambda: app.pet.state == "jump", 2000)
    assert wait_for(lambda: not app.pet.body.on_ground, 2000)
    assert wait_for(lambda: app.pet.state in ("land", "idle"), 4000)
    assert app.pet.body.on_ground


def test_repeated_clicks_annoy(make_app):
    app = make_app()
    x, y = body_point(app)
    xdo("mousemove", "--sync", x, y)
    for _ in range(6):
        xdo("click", 1)
        pump(450)
    assert wait_for(lambda: app.pet.state == "annoyed", 2000)


def test_drag_and_drop_with_gravity(make_app):
    from PySide6.QtGui import QGuiApplication
    app = make_app()
    x, y = body_point(app)
    xdo("mousemove", "--sync", x, y)
    pump(50)
    xdo("mousedown", 1)
    pump(50)
    for i in range(1, 16):
        xdo("mousemove", x + i * 20, y - i * 30)
        pump(25)
    assert wait_for(lambda: app.pet.state == "drag", 1000)
    held_y = app.pet.body.y
    xdo("mouseup", 1)
    floor = QGuiApplication.primaryScreen().availableGeometry().bottom() + 1
    assert held_y < floor - 200
    assert wait_for(lambda: app.pet.state == "fall", 1000)
    assert wait_for(lambda: app.pet.state in ("land", "idle") and app.pet.body.on_ground, 5000)
    assert app.pet.body.y == floor
    assert app.pet.body.x > x  # it was carried to the right


def test_hover_reaction(make_app):
    app = make_app()
    xdo("mousemove", "--sync", 50, 50)
    pump(200)
    app.pet.enter("idle", app.now(), 30)
    xdo("mousemove", "--sync", *body_point(app))
    assert wait_for(lambda: app.pet.state in ("alert", "look"), 1500)


def test_ball_play_and_cleanup(make_app):
    app = make_app(movement=True)
    app.play()
    assert wait_for(lambda: app.ball_window.isVisible(), 1000)
    assert wait_for(lambda: app.pet.ball_hits >= 1, 20000)
    assert wait_for(lambda: app.pet.ball is None, 40000)
    pump(100)
    assert not app.ball_window.isVisible()


def test_hide_suspends_and_summon_restores(make_app):
    app = make_app()
    app.hide_pet()
    pump(100)
    assert not app.window.isVisible() and not app.tick_timer.isActive()
    ticks = app.ticks
    pump(1500)
    assert app.ticks == ticks, "timers must stop while hidden"
    xdo("mousemove", "--sync", 300, 500)
    app.summon()
    assert wait_for(lambda: app.window.isVisible(), 1000)
    assert abs(app.pet.body.x - 300) < 3 * app.pet.body.half_width
    assert app.tick_timer.isActive()


def test_no_tray_fallback(make_app):
    app = make_app(force_no_tray=True)
    menu = app.build_menu()
    texts = [a.text() for a in menu.actions()]
    assert "Hide for 10 minutes" in texts
    app.hide_pet()
    assert app.unhide_timer.isActive()


def test_menu_has_required_entries(make_app):
    app = make_app()
    menu = app.build_menu()  # keep a reference: actions die with their menu
    texts = [a.text().replace("…", "") for a in menu.actions()]
    for item in ("Pet", "Play", "Rename", "Animal", "Size", "Activity", "Settings", "Hide", "Quit"):
        assert item in texts, item


def test_play_can_be_stopped_from_the_menu(make_app):
    app = make_app(movement=True)
    app.play()
    pump(400)
    assert app.pet.playing and app.ball_window.isVisible()
    menu = app.build_menu()
    stop = next(a for a in menu.actions() if a.text() == "Stop playing")
    stop.trigger()
    pump(800)
    assert not app.pet.playing and app.pet.state != "play"
    assert wait_for(lambda: not app.ball_window.isVisible(), 4000)
    menu = app.build_menu()
    assert "Play" in [a.text() for a in menu.actions()]


def test_switch_animal_live_and_after_restart(make_app):
    app = make_app()
    menu = app.build_menu()
    animal = next(a.menu() for a in menu.actions() if a.text() == "Animal")
    choices = {a.text(): a for a in animal.actions()}
    assert set(choices) == {"White Tiger", "Bunny", "Red Fox", "Grey Wolf", "Capybara"}
    assert choices["White Tiger"].isChecked()
    tiger_frame = app.window.grab().toImage()
    tiger_icon = app.icon.pixmap(32, 32).toImage()

    choices["Capybara"].trigger()
    pump(300)
    assert app.skin.id == "capybara" and app.settings.skin == "capybara"
    assert app.pet.skin is app.skin
    assert app.status()["skin"] == "capybara"
    assert app.window.grab().toImage() != tiger_frame
    assert app.icon.pixmap(32, 32).toImage() != tiger_icon
    assert app.tray is None or app.tray.icon().cacheKey() == app.icon.cacheKey()

    app.shutdown()
    app2 = make_app()
    assert app2.skin.id == "capybara"


def test_unknown_animal_in_settings_falls_back_to_tiger(make_app):
    app = make_app(skin="dragon")
    assert app.skin.id == "white_tiger"


def test_settings_dialog_roundtrip(make_app):
    from tigerpet.ui.settings_dialog import SettingsDialog
    app = make_app()
    from tigerpet.skin import available_skins
    dlg = SettingsDialog(app.settings, app.adapter, app.can_move, skins=available_skins())
    assert dlg.skin.currentData() == "white_tiger" and dlg.skin.count() == 5
    dlg.skin.setCurrentIndex(dlg.skin.findData("red_fox"))
    dlg.name.setText("  Snowball ")
    dlg.size.setCurrentIndex(3)
    dlg.activity.setCurrentIndex(2)
    new = dlg.result_settings()
    assert (new.name, new.size, new.activity, new.skin) == ("Snowball", 128, "energetic", "red_fox")
    app.apply_settings(new)
    pump(100)
    assert app.skin.id == "red_fox"
    assert app.window.width() == 128 and app.scale == 4
    assert app.window.toolTip() == "Snowball"


def test_restart_persistence(make_app, qapp):
    from dataclasses import replace
    app = make_app()
    app.apply_settings(replace(app.settings, name="Kuro", size=96, activity="lazy"))
    app.pet.place(1234.0)
    app.shutdown()
    app2 = make_app()
    assert (app2.settings.name, app2.settings.size, app2.settings.activity) == ("Kuro", 96, "lazy")
    assert app2.pet.body.x == pytest.approx(1234.0, abs=1)


def test_always_on_top_toggle(make_app):
    from dataclasses import replace
    from PySide6.QtCore import Qt
    app = make_app()
    app.apply_settings(replace(app.settings, always_on_top=False))
    pump(200)
    assert not app.window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert app.window.isVisible()
    app.apply_settings(replace(app.settings, always_on_top=True))
    pump(200)
    assert app.window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint


def test_fullscreen_app_hides_pet(make_app, qapp):
    from PySide6.QtWidgets import QWidget
    app = make_app()
    if not app.adapter.fullscreen_supported():
        pytest.skip("window manager does not publish _NET_ACTIVE_WINDOW")
    full = QWidget()
    full.showFullScreen()
    pump(300)
    xdo("windowactivate", "--sync", int(full.winId()))
    assert wait_for(lambda: not app.window.isVisible(), 5000)
    full.close()
    assert wait_for(lambda: app.window.isVisible(), 5000)


def test_launch_at_startup_writes_xdg_entry(make_app, tmp_path):
    from dataclasses import replace
    app = make_app()
    app.apply_settings(replace(app.settings, launch_at_startup=True))
    entry = tmp_path / "xdg" / "autostart" / "tigerpet.desktop"
    assert entry.exists()
    app.apply_settings(replace(app.settings, launch_at_startup=False))
    assert not entry.exists()


# ---------------------------------------------------------------- processes
def _run(args, env_extra=None, timeout=30):
    env = {**os.environ, **(env_extra or {})}
    return subprocess.run([sys.executable, "-m", "tigerpet", *args], capture_output=True, text=True,
                          timeout=timeout, env=env, cwd=ROOT)


def test_process_smoke_quit_and_saves(tmp_path):
    cfg = tmp_path / "cfg"
    proc = subprocess.Popen([sys.executable, "-m", "tigerpet", "--config-dir", str(cfg),
                             "--no-single-instance"], cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    time.sleep(3)
    assert proc.poll() is None, proc.stderr.read()
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(10) == 0
    data = json.loads((cfg / "settings.json").read_text())
    assert data["last_x"] is not None


def test_single_instance_summons_existing(tmp_path):
    env = {**os.environ, "TIGERPET_CONFIG_DIR": str(tmp_path / "cfg")}
    first = subprocess.Popen([sys.executable, "-m", "tigerpet"], cwd=ROOT, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(3)
        second = subprocess.run([sys.executable, "-m", "tigerpet"], cwd=ROOT, env=env,
                                capture_output=True, text=True, timeout=20)
        assert second.returncode == 0
        assert "already running" in second.stderr
        assert first.poll() is None
    finally:
        first.send_signal(signal.SIGTERM)
        first.wait(10)


def test_corrupt_settings_recovered_at_launch(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text("{{{ not json")
    out = _run(["--config-dir", str(cfg), "--no-single-instance", "--smoke-test", "2"])
    assert out.returncode == 0, out.stderr
    assert "reset" in out.stderr
    assert list(cfg.glob("settings.json.corrupt-*"))


@pytest.mark.parametrize("factor,size,scale", [("1.5", "64", 3), ("2", "32", 2), ("1.25", "96", 4)])
def test_hidpi_uses_whole_pixel_scale(tmp_path, factor, size, scale):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(json.dumps({"size": int(size)}))
    out = _run(["--config-dir", str(cfg), "--no-single-instance", "--smoke-test", "2"],
               {"QT_SCALE_FACTOR": factor})
    assert out.returncode == 0, out.stderr
    status = json.loads(out.stdout.strip().splitlines()[-1])
    assert status["scale"] == scale and status["dpr"] == float(factor)
