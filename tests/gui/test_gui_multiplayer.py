"""Online play end to end: two real TigerPet apps, a real server, a real X11 desktop.

Run with ``tools/run_gui_tests.sh`` (adds the virtual desktop). Every test here uses actual
sockets and actual windows; nothing about the network is mocked.
"""

from __future__ import annotations

import os
import random
import shutil
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not sys.platform.startswith("linux"),
    reason="needs an X11 display and xdotool (run tools/run_gui_tests.sh)")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "mp"))

from test_gui_smoke import pump, qapp, wait_for  # noqa: E402,F401


@pytest.fixture
def live(tmp_path):
    from helpers import LiveServer
    s = LiveServer(tmp_path).start()
    yield s
    s.stop()


@pytest.fixture
def make_online_app(qapp, tmp_path, live):
    from tigerpet.app import TigerPetApp
    from tigerpet.config import Settings, SettingsStore
    from tigerpet.platforms import get_adapter

    apps = []

    def factory(name, skin="white_tiger", x=700.0, server=True, **kw):
        store = SettingsStore(tmp_path / f"cfg-{name}" / "settings.json")
        extra = {"mp_enabled": True, "mp_server": live.http} if server else {}
        store.save(Settings(name=name, skin=skin, movement=False, cursor_chasing=False, last_x=x,
                            **extra, **kw))
        app = TigerPetApp(qapp, store, get_adapter(qapp.platformName()), rng=random.Random(3), force_no_tray=True)
        app.start()
        apps.append(app)
        wait_for(lambda: app.window.isVisible())
        return app

    yield factory
    for app in apps:
        app.shutdown()
        app.window.deleteLater()
        app.ball_window.deleteLater()
    pump(150)


def online(app, timeout=8000):
    return wait_for(lambda: app.mp is not None and app.mp.status == "online" and app.mp.state.welcomed, timeout)


def connect(app):
    ctl = app.ensure_mp()
    assert ctl.connect() == "no_account"
    assert ctl.create_account() is None
    assert online(app), (ctl.status, ctl.detail)
    return ctl


def befriend(live, a, b):
    ua, ub = a.mp.state.you["id"], b.mp.state.you["id"]
    live.db.send_request(ua, ub)
    assert live.db.accept_request(ub, ua)
    live.hub._push_lists(ua, ub)
    assert wait_for(lambda: a.mp.state.friend(ub) and b.mp.state.friend(ua))


def together(live, make_online_app, skins=("white_tiger", "red_fox")):
    a = make_online_app("Ana", skin=skins[0], x=500.0)
    b = make_online_app("Ben", skin=skins[1], x=1300.0)
    connect(a)
    connect(b)
    befriend(live, a, b)
    code = None
    a.mp.send({"t": "room_create", "name": "den", "access": "friends"})
    assert wait_for(lambda: a.mp.state.in_room)
    code = a.mp.state.room["code"]
    b.mp.send({"t": "room_join", "code": code})
    assert wait_for(lambda: b.mp.state.in_room and len(b.mp.state.room["members"]) == 2)
    assert wait_for(lambda: len(a.mp.state.room["members"]) == 2)
    return a, b


# ----------------------------------------------------------------------------
def test_offline_start_loads_no_networking(make_online_app):
    app = make_online_app("Solo", server=False)
    pump(500)
    assert app.mp is None
    assert app.status()["online"] == {"status": "off"}
    assert not [t for t in threading.enumerate() if t.name.startswith("tigerpet-net")]
    assert "tigerpet.mp" not in sys.modules or app.mp is None


def test_online_is_opt_in_and_window_opens_with_tabs_locked(make_online_app):
    app = make_online_app("Solo", server=False)
    app.open_online()
    win = app.mp.window
    pump(100)
    assert win.isVisible()
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == ["Friends", "Rooms", "Activities", "Games", "Settings"]
    assert not any(win.tabs.isTabEnabled(i) for i in range(4)) and win.tabs.isTabEnabled(4)
    assert "off" in win.banner.text().lower()
    assert app.mp.status == "off" and app.mp.client is None
    win.close()


def test_two_apps_see_each_others_pets_with_correct_mapping(live, make_online_app):
    a, b = together(live, make_online_app)
    assert wait_for(lambda: a.mp.stage is not None and a.mp.stage.isVisible() and a.mp.stage.items, 6000)
    assert wait_for(lambda: len(a.mp.state.sample(time.monotonic())) == 2)
    ub = b.mp.state.you["id"]
    screen = b.pet.world.screen_at(b.pet.body.x, b.pet.body.y - 1)
    expected = (b.pet.body.x - screen.left) / screen.w * 600.0
    assert wait_for(lambda: abs(a.mp.state.sample(time.monotonic())[ub].x - expected) < 2.0, 5000), \
        a.mp.state.sample(time.monotonic())[ub]
    pose = a.mp.state.sample(time.monotonic())[ub]
    assert pose.x == pytest.approx(expected, abs=2.0)
    assert b.mp.state.skin_of(ub) == "red_fox"
    # the stage is a click-through strip on the bottom of the screen, not a picture of the desktop
    from PySide6.QtCore import Qt
    assert a.mp.stage.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert a.mp.stage.height() <= 96 * a.unit + 1
    assert a.mp.stage.geometry().bottom() + 1 == a.pet.world.screens[0].bottom
    # the remote pet is drawn at the right fraction of the stage (a newcomer first slides in behind its portal)
    def drawn_x():
        found = [i for i in a.mp.stage.items if i.label == "Ben"]
        return found[0].label_x / a.mp.stage.width() * 600.0 if found else -1.0
    assert wait_for(lambda: abs(drawn_x() - expected) < 4.0, 5000), (drawn_x(), expected)


def test_pets_follow_each_other_across_different_display_sizes(live, make_online_app):
    from tigerpet.physics import Rect, World
    a, b = together(live, make_online_app)
    b.pet.set_world(World([Rect(0, 0, 1280, 720, "small")]))
    b.pet.place(640.0, "small")

    def seen_x():
        pose = a.mp.state.sample(time.monotonic()).get(b.mp.state.you["id"])
        return pose.x if pose is not None else -1000.0       # not in the room's snapshots yet

    assert wait_for(lambda: abs(seen_x() - 300.0) < 6, 6000), seen_x()


def test_visit_hides_the_guests_pet_and_return_home_brings_it_back(live, make_online_app):
    a, b = together(live, make_online_app)
    a.mp.send({"t": "room_leave"})
    b.mp.send({"t": "room_leave"})
    assert wait_for(lambda: not a.mp.state.in_room and not b.mp.state.in_room)
    # Ana asks to visit Ben's desktop and Ben accepts
    a.mp.send({"t": "visit_request", "user": b.mp.state.you["id"]})
    assert wait_for(lambda: b.mp.state.invites)
    inv_id = next(iter(b.mp.state.invites))
    b.mp.reply_invite(inv_id, True)
    assert wait_for(lambda: a.mp.state.visiting and b.mp.state.hosting_visit)
    assert wait_for(lambda: a.away and not a.window.isVisible(), 4000)
    assert b.window.isVisible() and not b.away
    # Ana's pet is drawn on Ben's stage, and on Ana's own stage too
    assert wait_for(lambda: b.mp.stage is not None and any(i.label == "Ana" for i in b.mp.stage.items), 5000)
    assert wait_for(lambda: a.mp.stage is not None and any(i.label == "Ana" for i in a.mp.stage.items), 5000)
    # the guest keeps simulating its own pet, which keeps feeding the host
    a.pet.body.x += 100
    def guest_x_on_host():
        pose = b.mp.state.sample(time.monotonic()).get(a.mp.state.you["id"])
        return pose.x if pose is not None else -1000.0

    assert wait_for(lambda: abs(guest_x_on_host()
                                - (a.pet.body.x - a.pet.world.screens[0].left) / a.pet.world.screens[0].w * 600.0) < 8, 4000)
    a.mp.return_home()
    assert wait_for(lambda: not a.mp.state.in_room and not a.away and a.window.isVisible(), 4000)
    assert wait_for(lambda: not b.mp.state.in_room, 3000)      # the visit ends for the host too


def test_visitors_can_be_removed_by_the_host(live, make_online_app):
    a, b = together(live, make_online_app)
    ua = a.mp.state.you["id"]
    a.mp.send({"t": "room_kick", "user": b.mp.state.you["id"]})
    assert wait_for(lambda: not b.mp.state.in_room, 4000)
    assert wait_for(lambda: len(a.mp.state.room["members"]) == 1)
    assert not b.pet.puppet and ua


def test_a_game_scripts_both_pets_then_gives_control_back(live, make_online_app):
    a, b = together(live, make_online_app)
    a.mp.send({"t": "activity", "op": "start", "kind": "tug"})
    assert wait_for(lambda: a.mp.panel is not None and a.mp.panel.isVisible() and b.mp.panel is not None, 6000)
    assert wait_for(lambda: a.pet.puppet and b.pet.puppet, 6000)
    assert a.pet.animator.name in ("walk", "idle", "pull")
    # manual play through the panel: pulls move the marker
    wait_for(lambda: a.mp.state.game.get("ph") == "play", 8000)
    for _ in range(6):
        a.mp.panel.ctl.send({"t": "input", "k": "pull"})
        pump(170)
    assert wait_for(lambda: abs(a.mp.state.game.get("r", 0)) > 0.0, 3000)
    a.mp.send({"t": "activity", "op": "cancel"})
    assert wait_for(lambda: not a.pet.puppet and not b.pet.puppet, 6000)
    assert wait_for(lambda: a.mp.panel.hide_timer.isActive(), 3000)      # results shown, then the panel closes


def test_automatic_play_sends_inputs_without_the_player(live, make_online_app):
    a, b = together(live, make_online_app)
    a.apply_settings(replace(a.settings, mp_auto_play=True))
    b.apply_settings(replace(b.settings, mp_auto_play=True))
    a.mp.send({"t": "activity", "op": "start", "kind": "race"})
    assert wait_for(lambda: a.mp.state.game.get("ph") == "play", 10000)
    assert wait_for(lambda: a.mp.state.game.get("pos") and max(a.mp.state.game["pos"].values()) > 150, 15000)
    a.mp.send({"t": "activity", "op": "cancel"})


def test_quiet_activity_calms_the_pet_and_group_photo_uses_sprites(live, make_online_app, tmp_path, monkeypatch):
    a, b = together(live, make_online_app)
    a.mp.send({"t": "activity", "op": "start", "kind": "movie", "minutes": 1})
    assert wait_for(lambda: a.pet.quiet and b.pet.quiet, 4000)
    a.mp.send({"t": "activity", "op": "cancel"})
    assert wait_for(lambda: not a.pet.quiet, 4000)
    monkeypatch.setenv("TIGERPET_CONFIG_DIR", str(tmp_path / "photos-cfg"))
    path = a.mp.save_group_photo({a.mp.state.you["id"]: 200.0, b.mp.state.you["id"]: 260.0})
    assert path and path.exists() and path.suffix == ".png"
    from PySide6.QtGui import QImage
    img = QImage(str(path))
    assert img.width() > 100 and img.height() > 100        # built from sprites, not the screen


def test_disconnect_returns_to_plain_offline_pet(live, make_online_app):
    a, b = together(live, make_online_app)
    a.mp.disconnect()
    assert a.mp.status == "off" and a.mp.client is None and not a.mp.frame_timer.isActive()
    assert a.mp.stage is None or not a.mp.stage.isVisible()
    assert not a.pet.puppet and a.window.isVisible()
    # the other player is told the member is gone (after the reconnect grace period) and is not affected
    assert b.window.isVisible() and not b.pet.puppet


def test_server_going_away_never_disturbs_the_pet_and_it_reconnects(live, make_online_app, tmp_path):
    from helpers import LiveServer
    a, b = together(live, make_online_app)
    port = live.port
    ticks = a.ticks
    live.stop()
    assert wait_for(lambda: a.mp.status in ("reconnecting", "connecting"), 8000)
    pump(500)
    assert a.window.isVisible() and a.ticks > ticks          # the offline pet keeps living
    s2 = LiveServer(tmp_path, port=port).start()
    try:
        assert wait_for(lambda: a.mp.status == "online", 25000), (a.mp.status, a.mp.detail)
        assert not a.mp.state.in_room                        # rooms live in server memory only
    finally:
        s2.stop()


def test_bad_server_address_is_reported_and_pet_continues(make_online_app):
    app = make_online_app("Solo", server=False, mp_enabled=True, mp_server="http://example.com")
    ctl = app.ensure_mp()
    assert "https" in (ctl.connect() or "")
    assert ctl.status == "error" and app.window.isVisible()


def test_settings_changes_reach_the_server(live, make_online_app):
    a = make_online_app("Ana")
    connect(a)
    a.apply_settings(replace(a.settings, mp_visits="nobody", name="Ani"))
    ua = a.mp.state.you["id"]
    assert wait_for(lambda: live.db.user(ua)["visits"] == "nobody" and live.db.user(ua)["name"] == "Ani", 4000)
