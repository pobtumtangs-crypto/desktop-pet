"""Playdates end to end: one app hosts on this computer, another joins with the code.

Real apps, a real in-app server on port 8765+, real sockets and windows on an X11 desktop.
Run with ``tools/run_gui_tests.sh``.
"""

from __future__ import annotations

import os
import random
import shutil
import sys
import urllib.request
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not sys.platform.startswith("linux"),
    reason="needs an X11 display and xdotool (run tools/run_gui_tests.sh)")

from test_gui_smoke import pump, qapp, wait_for  # noqa: E402,F401


@pytest.fixture
def make_app(qapp, tmp_path):
    from tigerpet.app import TigerPetApp
    from tigerpet.config import Settings, SettingsStore
    from tigerpet.platforms import get_adapter

    apps = []

    def factory(name, skin="white_tiger", x=700.0, **kw):
        store = SettingsStore(tmp_path / f"cfg-{name}" / "settings.json")
        store.save(Settings(name=name, skin=skin, movement=False, cursor_chasing=False, last_x=x, **kw))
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


def playdate(make_app):
    mia = make_app("Mia", skin="bunny", x=600.0)
    ben = make_app("Ben", skin="red_fox", x=900.0)
    host = mia.ensure_mp()
    assert host.start_playdate() is None
    assert wait_for(lambda: host.state.in_room and host.playdate.get("code"), 15000), (host.status, host.detail)
    code, port = host.playdate["code"], host.playdate["port"]
    assert host.status == "online" and len(code) == 6
    guest = ben.ensure_mp()
    assert guest.join_playdate("127.0.0.1", port, code.lower()) is None
    assert wait_for(lambda: guest.state.in_room and len(guest.state.room["members"]) == 2, 15000), \
        (guest.status, guest.detail)
    assert wait_for(lambda: len(host.state.room["members"]) == 2)
    return mia, ben


def uid(app):
    return app.mp.state.you["id"]


def action(menu, *path):
    """Find a menu action by its text path, e.g. ("Play with", "Mia", "Cuddle")."""
    for text in path[:-1]:
        sub = next((a.menu() for a in menu.actions() if a.text() == text and a.menu()), None)
        assert sub is not None, (text, [a.text() for a in menu.actions()])
        menu = sub
    found = next((a for a in menu.actions() if a.text() == path[-1]), None)
    assert found is not None, (path[-1], [a.text() for a in menu.actions()])
    return found


def test_host_and_join_with_only_the_code(make_app):
    mia, ben = playdate(make_app)
    assert [m[1] for m in ben.mp.members()] == ["Mia"]
    assert [m[1] for m in mia.mp.members()] == ["Ben"]
    assert ben.mp.playdate["role"] == "guest" and mia.mp.playdate["role"] == "host"


def test_no_play_with_menu_until_a_friend_is_here(make_app):
    solo = make_app("Solo")
    menu = solo.build_menu()
    texts = [a.text() for a in menu.actions()]
    assert "Play with" not in texts and "Say" not in texts and "Give" not in texts


def test_asking_for_a_cuddle_from_the_right_click_menu(make_app):
    mia, ben = playdate(make_app)
    menu = ben.build_menu()
    action(menu, "Play with", "Mia", "Cuddle").trigger()
    assert wait_for(lambda: ben.pet.animator.name == "cuddle" and mia.pet.animator.name == "cuddle", 8000), \
        (ben.pet.animator.name, mia.pet.animator.name)
    menu = ben.build_menu()
    assert action(menu, "Say", "Heart") and action(menu, "Give", "Mia", "Fish")


def test_a_refusal_shows_a_question_mark(make_app):
    mia, ben = playdate(make_app)
    mia.apply_settings(replace(mia.settings, mp_social=False))
    pump(400)
    ben.mp.play_with(uid(mia), "dance")
    assert wait_for(lambda: any(e.kind == "question" for e in ben.pet.effects), 4000)
    assert ben.pet.animator.name != "dance"


def test_friends_pets_take_clicks_but_empty_stage_stays_click_through(make_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    mia, ben = playdate(make_app)
    stage = ben.mp.stage
    assert wait_for(lambda: stage is not None and stage.isVisible() and stage.pet_rect(uid(mia)) is not None, 6000)
    rect = stage.pet_rect(uid(mia))
    inside = rect.center()
    assert stage.accepts_click(inside) and stage.pet_at(inside) == uid(mia)
    far = QPoint(5, 5) if rect.left() > 40 else QPoint(stage.width() - 5, 5)
    assert not stage.accepts_click(far) and stage.pet_at(far) is None
    menu = ben.mp.friend_menu(uid(mia))
    assert action(menu, "Cuddle") and action(menu, "Run together") and action(menu, "Nap together")
    QTest.mouseClick(stage, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, inside)
    assert wait_for(lambda: ben.mp.state.emotes.get(uid(mia), ("",))[0] == "heart", 2000)


def test_the_host_ending_the_playdate_tells_the_guest(make_app):
    mia, ben = playdate(make_app)
    port = mia.mp.playdate["port"]
    ended = []
    ben.mp.listen(lambda name, payload: name == "ended" and ended.append(payload))
    mia.mp.end_playdate()
    assert wait_for(lambda: ended and ben.mp.status == "off", 8000), (ben.mp.status, ended)
    assert ended[0] == "Mia" and any("Mia ended the playdate" in t for _, t in ben.mp.toasts)
    assert not ben.pet.puppet and mia.mp.hosting is None
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2)


def test_host_smoke_flag_hosts_a_playdate_and_reports_it(tmp_path):
    """The packaging check runs the frozen app with --host-smoke; the same flag from source."""
    import json
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    cfg = tmp_path / "cfg"
    out = subprocess.run([sys.executable, "-m", "tigerpet", "--config-dir", str(cfg), "--no-single-instance",
                          "--smoke-test", "8", "--host-smoke"], cwd=root, capture_output=True, text=True,
                         timeout=60, env={**os.environ, "PYTHONPATH": str(root / "src")})
    assert out.returncode == 0, out.stderr
    status = json.loads(out.stdout.strip().splitlines()[-1])
    online = status["online"]
    assert online["status"] == "online" and online["in_room"] and online["hosting"], online
    assert online["playdate"]["role"] == "host" and len(online["playdate"]["code"]) == 6
