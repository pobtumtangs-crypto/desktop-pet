"""TigerPet application: wires the pet's brain to windows, menus and the tray.

Run with ``python -m tigerpet``. Useful options:

  --diagnostics        print platform capabilities and exit
  --smoke-test SECS    run for SECS seconds, print a status line, exit 0
  --report FILE        also write that JSON to FILE (windowed builds have no console)
  --config-dir PATH    keep settings somewhere else
  --no-single-instance allow a second copy (testing)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import socket
import sys
import time
from dataclasses import replace
from pathlib import Path

from tigerpet import APP_NAME, __version__
from tigerpet.config import ACTIVITY_LEVELS, SIZES, Settings, SettingsStore, clean_name
from tigerpet.pet import CALM_STATES, CANVAS_TOP, PetController
from tigerpet.physics import Rect, World
from tigerpet.skin import (DEFAULT_SKIN, SkinError, available_skins, load_manifest,
                           skin_dir_for)

NO_TRAY_HIDE_MS = 10 * 60 * 1000
FULLSCREEN_CHECK_MS = 2000


class TigerPetApp:
    """Owns every Qt object; all pet logic lives in PetController."""

    def __init__(self, qapp, store: SettingsStore, adapter, skin_dir=None, rng=None,
                 force_no_tray: bool = False):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QIcon, QPixmap

        from tigerpet.ui.pet_window import BallWindow, PetWindow
        from tigerpet.ui.sprites import SpriteBank

        self.qapp = qapp
        self.store = store
        self.adapter = adapter
        self.settings: Settings = store.load()
        if store.last_error:
            print(f"TigerPet: settings were unreadable and have been reset ({store.last_error})",
                  file=sys.stderr)
        self.skin = self._load_skin(skin_dir)
        self.bank = SpriteBank(self.skin)
        self.can_move = adapter.can_position_windows()
        self.pet = PetController(self.skin, self.settings, self._build_world(), rng=rng,
                                 can_move=self.can_move)
        self.icon = QIcon(QPixmap.fromImage(self.bank.tray_icon_image(64)))
        qapp.setWindowIcon(self.icon)

        use_mask = adapter.needs_input_mask()
        self.window = PetWindow(self.settings.always_on_top, use_mask, system_move=not self.can_move)
        self.window.setToolTip(self.settings.name)
        self.window.pointer.connect(self._on_pointer)
        self.window.hovered.connect(lambda: self._input(self.pet.on_hover))
        self.window.stroked.connect(lambda: self._input(self.pet.on_stroke))
        self.window.menu_requested.connect(self.show_menu)
        self.ball_window = BallWindow(self.settings.always_on_top, use_mask)
        self.ball_window.clicked.connect(self._on_ball_clicked)

        self.tick_timer = QTimer()
        self.tick_timer.setSingleShot(True)
        self.tick_timer.timeout.connect(self._tick)
        self.fullscreen_timer = QTimer()
        self.fullscreen_timer.setInterval(FULLSCREEN_CHECK_MS)
        self.fullscreen_timer.timeout.connect(self._check_fullscreen)
        self.unhide_timer = QTimer()
        self.unhide_timer.setSingleShot(True)
        self.unhide_timer.timeout.connect(self.show_pet)

        self.user_hidden = False
        self.fs_hidden = False
        self.away = False          # visiting a friend: our pet is shown on their stage, not here
        self.mp = None             # MultiplayerController, created only once online play is opted into
        self.scale = 1
        self.dpr = 1.0
        self.unit = 1.0
        self._last_key = None
        self._last_pos = None
        self._ball_key = None
        self._last_cursor = None
        self._last_input = self.now()
        self.ticks = 0
        self.tray = None
        self.tray_menu = None
        if not force_no_tray:
            self._make_tray()
        self._watch_screens()
        self._sync_autostart()

    # ----------------------------------------------------------------- skins
    def _load_skin(self, skin_dir=None):
        """The chosen animal; falls back to the white tiger if it cannot load."""
        if skin_dir is not None:  # tests and future custom skins
            return load_manifest(skin_dir)
        try:
            return load_manifest(skin_dir_for(self.settings.skin))
        except SkinError as exc:
            if self.settings.skin == DEFAULT_SKIN:
                raise
            print(f"TigerPet: the {self.settings.skin!r} skin could not be loaded ({exc}); "
                  "using the white tiger", file=sys.stderr)
            self.settings = replace(self.settings, skin=DEFAULT_SKIN)
            return load_manifest(skin_dir_for(DEFAULT_SKIN))

    def set_skin(self, skin_id: str) -> bool:
        """Switch animal while running. Returns False if the skin cannot load."""
        from PySide6.QtGui import QIcon, QPixmap

        from tigerpet.ui.sprites import SpriteBank
        try:
            skin = load_manifest(skin_dir_for(skin_id))
            bank = SpriteBank(skin)
        except (SkinError, ValueError) as exc:
            print(f"TigerPet: cannot switch to {skin_id!r}: {exc}", file=sys.stderr)
            return False
        self.skin, self.bank = skin, bank
        self.pet.set_skin(skin)
        self.icon = QIcon(QPixmap.fromImage(bank.tray_icon_image(64)))
        self.qapp.setWindowIcon(self.icon)
        if self.tray:
            self.tray.setIcon(self.icon)
        self._last_key = None
        self._ball_key = None
        return True

    # ------------------------------------------------------------------ time
    @staticmethod
    def now() -> float:
        return time.monotonic() * 1000.0

    # --------------------------------------------------------------- startup
    def start(self) -> None:
        self.pet.place(self.settings.last_x, self.settings.last_screen)
        self._update_scale()
        self.pet.start(self.now())
        self._render(force=True)
        self.window.show()
        self._apply_fullscreen_timer()
        self._schedule()
        if self.settings.mp_enabled:
            self.ensure_mp().autoconnect()

    # ------------------------------------------------------------ online play
    def ensure_mp(self):
        """Create the online-play controller on first use (nothing online is loaded before that)."""
        if self.mp is None:
            from tigerpet.mp import MultiplayerController
            self.mp = MultiplayerController(self)
        return self.mp

    def open_online(self) -> None:
        from tigerpet.ui.mp_window import show_online_window
        show_online_window(self)

    def set_away(self, away: bool) -> None:
        """Hide or show our pet's own window while it is visiting someone else's desktop."""
        if away == self.away:
            return
        self.away = away
        self._apply_visibility()

    # --------------------------------------------------------------- screens
    def _build_world(self) -> World:
        from PySide6.QtGui import QGuiApplication
        rects = []
        for s in QGuiApplication.screens():
            g = s.availableGeometry()
            rects.append(Rect(g.x(), g.y(), g.width(), g.height(), s.name()))
        return World(rects)

    def _watch_screens(self) -> None:
        """React to monitors being plugged in/out, moved, resized or rescaled."""
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._screens_changed)
        app.screenRemoved.connect(self._screens_changed)
        self._watched = set()
        self._watch_each_screen()

    def _watch_each_screen(self) -> None:
        from PySide6.QtGui import QGuiApplication
        for s in QGuiApplication.screens():
            if id(s) in self._watched:
                continue
            self._watched.add(id(s))
            s.availableGeometryChanged.connect(self._screens_changed)
            s.physicalDotsPerInchChanged.connect(self._screens_changed)
            s.logicalDotsPerInchChanged.connect(self._screens_changed)

    def _screens_changed(self, *_args) -> None:
        self._watch_each_screen()
        self.pet.set_world(self._build_world())
        self._update_scale()
        self._render(force=True)

    def _screen_under_pet(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication
        pt = QPoint(int(self.pet.body.x), int(self.pet.body.y - 2))
        return QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()

    def _update_scale(self) -> None:
        from tigerpet.ui.sprites import device_scale
        screen = self._screen_under_pet()
        dpr = screen.devicePixelRatio() if screen else 1.0
        scale = device_scale(self.settings.size, dpr)
        if (scale, dpr) != (self.scale, self.dpr):
            self.scale, self.dpr = scale, dpr
            self.unit = scale / dpr
            self.pet.set_size(self.settings.size, self.unit)
            self._last_key = None
            self._ball_key = None

    def window_size(self, w=32, h=48) -> tuple[int, int]:
        return math.ceil(w * self.unit), math.ceil(h * self.unit)

    # ------------------------------------------------------------------ tick
    def _tick(self) -> None:
        now = self.now()
        self.ticks += 1
        self._poll_cursor(now)
        self.pet.tick(now)
        self._render()
        self._schedule()

    def _schedule(self) -> None:
        if not self.window.isVisible() and (self.user_hidden or self.fs_hidden):
            return
        wait = self.pet.next_wakeup_ms(self.now())
        self.tick_timer.start(int(max(1, math.ceil(wait))))

    def _kick(self) -> None:
        """Something happened (input): draw now and recompute the timer."""
        self.pet.tick(self.now())
        self._render()
        self._schedule()

    def _input(self, handler) -> None:
        now = self.now()
        self._last_input = now
        handler(now)
        self._kick()

    def _poll_cursor(self, now: float) -> None:
        if not self.adapter.has_global_cursor():
            self.pet.on_cursor(now, None, None)
            return
        from PySide6.QtGui import QCursor
        p = QCursor.pos()
        pos = (float(p.x()), float(p.y()))
        if pos != self._last_cursor:
            self._last_cursor = pos
            self._last_input = now
        self.pet.on_cursor(now, pos, now - self._last_input)

    # ---------------------------------------------------------------- render
    def _render(self, force: bool = False) -> None:
        from tigerpet.ui.sprites import alpha_region, to_pixmap
        pet = self.pet
        now = self.now()
        if self._screen_under_pet() is not None and pet.body.on_ground:
            self._update_scale()
        anim, idx, mirrored = pet.frame()
        effects = pet.visible_effects(now)
        key = (anim, idx, mirrored, self.scale, self.dpr,
               tuple((e.kind, round(e.x), round(e.y)) for e in effects))
        if force or key != self._last_key:
            self._last_key = key
            img = self.bank.compose(anim, idx, mirrored, effects)
            mask = alpha_region(img, self.unit) if self.window.use_mask else None
            self.window.set_image(to_pixmap(img, self.scale, self.dpr), self.window_size(), mask)
        if self.can_move:
            x = round(pet.body.x - 16 * self.unit)
            y = round(pet.body.y - (CANVAS_TOP + self.skin.anchor[1]) * self.unit)
            if (x, y) != self._last_pos:
                self._last_pos = (x, y)
                self.window.move(x, y)
        pet.dirty = False
        self._render_ball()

    def _render_ball(self) -> None:
        from tigerpet.ui.sprites import alpha_region, to_pixmap
        ball = self.pet.ball
        if ball is None or not self.bank.ball:
            if self.ball_window.isVisible():
                self.ball_window.hide()
            self._ball_key = None
            return
        frames = self.bank.ball
        idx = int(ball.spin / max(1.0, 3 * self.unit)) % len(frames)
        if ball.vx < 0:
            idx = (len(frames) - idx) % len(frames)
        img = frames[idx]
        key = (idx, self.scale, self.dpr)
        if key != self._ball_key:
            self._ball_key = key
            mask = alpha_region(img, self.unit) if self.ball_window.use_mask else None
            self.ball_window.set_image(to_pixmap(img, self.scale, self.dpr),
                                       self.window_size(img.width(), img.height()), mask)
        half = img.width() * self.unit / 2
        self.ball_window.move(round(ball.x - half), round(ball.y - half))
        if not self.ball_window.isVisible() and self.window.isVisible():
            self.ball_window.show()

    # ----------------------------------------------------------------- input
    def _on_pointer(self, ev) -> None:
        now = self.now()
        self._last_input = now
        if ev.kind == "click":
            self.pet.on_click(now)
        elif ev.kind == "double_click":
            self.pet.on_double_click(now)
        elif ev.kind == "drag_start":
            self.pet.on_drag_start(now)
            self._drag_to(ev.x, ev.y)
        elif ev.kind == "drag_move":
            self._drag_to(ev.x, ev.y)
        elif ev.kind == "drop":
            self.pet.on_drop(now, ev.vx, ev.vy)
        self._kick()

    def _drag_to(self, gx: float, gy: float) -> None:
        # Held by the scruff: the cursor sits just above the head of the drag pose.
        self.pet.on_drag_move(gx, gy + 25 * self.unit)

    def _on_ball_clicked(self, gx: float, gy: float) -> None:
        self.pet.kick_ball_from(gx, gy)
        self._kick()

    # ------------------------------------------------------------------ menus
    def show_menu(self, pos) -> None:
        menu = self.build_menu()
        menu.exec(pos)

    def build_menu(self):
        from PySide6.QtGui import QAction, QActionGroup
        from PySide6.QtWidgets import QMenu

        menu = QMenu()
        title = menu.addAction(f"{self.settings.name}")
        title.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Pet", lambda: self._input(self.pet.pet))
        if self.pet.playing or self.pet.state == "play":
            play = menu.addAction("Stop playing", self.stop_play)
        else:
            play = menu.addAction("Play", self.play)
        if not self.can_move:
            play.setEnabled(False)
            play.setText("Play (not available in stationary mode)")
        if self.mp is not None:
            self.mp.add_playdate_menus(menu)
            menu.addSeparator()
        menu.addAction("Rename…", self.rename)
        animal_menu = menu.addMenu("Animal")
        group0 = QActionGroup(animal_menu)
        for skin_id, skin_name in available_skins():
            act = QAction(skin_name, animal_menu, checkable=True)
            act.setChecked(skin_id == self.settings.skin)
            act.triggered.connect(lambda _=False, i=skin_id: self.apply_settings(replace(self.settings, skin=i)))
            group0.addAction(act)
            animal_menu.addAction(act)
        size_menu = menu.addMenu("Size")
        group = QActionGroup(size_menu)
        for s in SIZES:
            act = QAction(f"{s} px", size_menu, checkable=True)
            act.setChecked(s == self.settings.size)
            act.triggered.connect(lambda _=False, s=s: self.apply_settings(replace(self.settings, size=s)))
            group.addAction(act)
            size_menu.addAction(act)
        act_menu = menu.addMenu("Activity")
        group2 = QActionGroup(act_menu)
        for level in ACTIVITY_LEVELS:
            act = QAction(level.capitalize(), act_menu, checkable=True)
            act.setChecked(level == self.settings.activity)
            act.triggered.connect(lambda _=False, lv=level: self.apply_settings(replace(self.settings, activity=lv)))
            group2.addAction(act)
            act_menu.addAction(act)
        menu.addAction("Settings…", self.open_settings)
        menu.addAction("Online…", self.open_online)
        menu.addSeparator()
        menu.addAction("Hide" if self.tray else "Hide for 10 minutes", self.hide_pet)
        menu.addAction("Quit", self.quit)
        menu._keep = (group0, group, group2)  # keep the action groups alive with the menu
        return menu

    def _make_tray(self) -> None:
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip(f"{APP_NAME} – {self.settings.name}")
        m = QMenu()
        self.tray_toggle = m.addAction("Hide", self.toggle_hidden)
        m.addAction("Summon", self.summon)
        m.addAction("Settings…", self.open_settings)
        m.addAction("Online…", self.open_online)
        m.addSeparator()
        m.addAction("Quit", self.quit)
        self.tray_menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_hidden()

    # ---------------------------------------------------------------- actions
    def play(self) -> None:
        if self.user_hidden:
            self.show_pet()
        self.pet.start_play(self.now())
        self._kick()

    def stop_play(self) -> None:
        self.pet.stop_play(self.now())
        self._kick()

    def rename(self) -> None:
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        text, ok = QInputDialog.getText(None, f"Rename your {self.skin.name.lower()}", "New name:",
                                        QLineEdit.EchoMode.Normal, self.settings.name)
        name = clean_name(text) if ok else None
        if name:
            self.apply_settings(replace(self.settings, name=name))

    def open_settings(self) -> None:
        from tigerpet.ui.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self.settings, self.adapter, self.can_move, skins=available_skins())
        dlg.setWindowIcon(self.icon)
        if dlg.exec():
            self.apply_settings(dlg.result_settings())

    def apply_settings(self, new: Settings) -> None:
        old = self.settings
        if new.launch_at_startup != old.launch_at_startup and self.adapter.autostart_supported():
            try:
                self.adapter.set_autostart(new.launch_at_startup)
            except Exception as exc:  # never crash the pet over a startup entry
                print(f"TigerPet: could not change launch at startup: {exc}", file=sys.stderr)
                new = replace(new, launch_at_startup=self.adapter.autostart_enabled())
        if new.skin != old.skin and not self.set_skin(new.skin):
            new = replace(new, skin=old.skin)
        self.settings = new
        self.pet.settings = new
        if self.mp is not None:
            self.mp.settings_changed(old, new)
        if new.skin != old.skin and self.pet.state in CALM_STATES and self.pet.body.on_ground:
            self.pet.enter("happy", self.now())  # say hello in the new fur
        if new.always_on_top != old.always_on_top:
            self.window.set_on_top(new.always_on_top)
            self.ball_window.set_on_top(new.always_on_top)
            self._last_pos = None
        if new.size != old.size:
            self.scale = 0  # force a rescale
            self._update_scale()
            self.pet.set_world(self.pet.world)
        if new.name != old.name:
            self.window.setToolTip(new.name)
            if self.tray:
                self.tray.setToolTip(f"{APP_NAME} – {new.name}")
            self.pet.enter("happy", self.now())
        if not new.movement and self.pet.state in ("walk", "run", "chase"):
            self.pet.enter("idle", self.now(), 3)
        self._apply_fullscreen_timer()
        self.save()
        self._render(force=True)
        self._schedule()

    def save(self) -> None:
        screen = self.pet.world.screen_at(self.pet.body.x, self.pet.body.y - 1)
        self.settings = replace(self.settings, last_x=round(self.pet.body.x, 1), last_screen=screen.name)
        self.pet.settings = self.settings
        try:
            self.store.save(self.settings)
        except OSError as exc:
            print(f"TigerPet: could not save settings: {exc}", file=sys.stderr)

    def _sync_autostart(self) -> None:
        """The OS entry is the truth; refresh it so it points at this copy."""
        if not self.adapter.autostart_supported():
            return
        try:
            enabled = self.adapter.autostart_enabled()
            if enabled:
                self.adapter.set_autostart(True)
        except Exception:
            return
        if enabled != self.settings.launch_at_startup:
            self.settings = replace(self.settings, launch_at_startup=enabled)
            self.pet.settings = self.settings

    # ------------------------------------------------------------- visibility
    def hide_pet(self) -> None:
        self.user_hidden = True
        self.save()
        self._apply_visibility()
        if not self.tray:
            self.unhide_timer.start(NO_TRAY_HIDE_MS)

    def show_pet(self) -> None:
        self.user_hidden = False
        self.unhide_timer.stop()
        self._apply_visibility()

    def toggle_hidden(self) -> None:
        self.show_pet() if self.user_hidden else self.hide_pet()

    def summon(self) -> None:
        """Bring the pet to the screen with the mouse cursor."""
        from PySide6.QtGui import QCursor, QGuiApplication
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        self.user_hidden = False
        self.fs_hidden = False
        self.pet.summon(self.now(), float(pos.x()), screen.name() if screen else None)
        self._apply_visibility()
        self._kick()

    def _apply_visibility(self) -> None:
        visible = not (self.user_hidden or self.fs_hidden)
        if self.tray:
            self.tray_toggle.setText("Show" if self.user_hidden else "Hide")
        if visible:
            if self.away:
                self.window.hide()  # the pet is on a friend's desktop; it keeps simulating unseen
                self.ball_window.hide()
            elif not self.window.isVisible():
                now = self.now()
                self.pet.last_tick = None
                self.pet.animator.frame_started = now  # resume animations smoothly
                self._render(force=True)
                self.window.show()
            self._schedule()
        else:
            self.tick_timer.stop()  # nothing runs while hidden
            self.window.hide()
            self.ball_window.hide()
            if self.pet.ball is not None:
                self.pet.ball = None
                if self.pet.state == "play":
                    self.pet.enter("idle", self.now(), 2)

    def _apply_fullscreen_timer(self) -> None:
        want = self.settings.hide_in_fullscreen and self.adapter.fullscreen_supported()
        if want and not self.fullscreen_timer.isActive():
            self.fullscreen_timer.start()
        elif not want:
            self.fullscreen_timer.stop()
            if self.fs_hidden:
                self.fs_hidden = False
                self._apply_visibility()

    def _check_fullscreen(self) -> None:
        if self.user_hidden:
            return
        active = bool(self.adapter.fullscreen_app_active())
        if active != self.fs_hidden:
            self.fs_hidden = active
            self._apply_visibility()

    # ------------------------------------------------------------------ quit
    def on_message(self, msg: str) -> None:
        """A second launch asked us to come back."""
        if msg == "summon":
            self.summon()
        elif msg == "hide":
            self.hide_pet()
        elif msg == "show":
            self.show_pet()

    def quit(self) -> None:
        self.shutdown()
        self.qapp.quit()

    def shutdown(self) -> None:
        if getattr(self, "_down", False):
            return
        self._down = True
        if self.mp is not None:
            self.mp.shutdown()
        self.tick_timer.stop()
        self.fullscreen_timer.stop()
        self.save()
        if self.tray:
            self.tray.hide()
        self.ball_window.hide()
        self.window.hide()

    def status(self) -> dict:
        return {
            "skin": self.skin.id, "state": self.pet.state, "animation": self.pet.animator.name,
            "x": round(self.pet.body.x, 1), "y": round(self.pet.body.y, 1),
            "visible": self.window.isVisible(), "tray": bool(self.tray),
            "scale": self.scale, "dpr": self.dpr, "ticks": self.ticks,
            "online": self.mp.status_info() if self.mp is not None else {"status": "off"},
        }


# ---------------------------------------------------------------------------
# Command line entry point
# ---------------------------------------------------------------------------


def _online_support() -> dict:
    """Whether this install can use online play (the libraries and modules it needs are present)."""
    out = {}
    for name in ("websockets.asyncio.client", "certifi", "tigerpet.mp", "tigerpet.ui.mp_window",
                 "tigerpet.ui.online_settings", "tigerpet.net.host", "tigerpet_server.app", "uvicorn"):
        try:
            __import__(name)
            out[name] = True
        except Exception as exc:                          # missing in a trimmed build: offline still works
            out[name] = f"{type(exc).__name__}: {exc}"
    return out


def _install_signal_handlers(qapp, app: TigerPetApp) -> None:
    """Quit cleanly on Ctrl+C / SIGTERM without a polling timer (POSIX)."""
    if not hasattr(signal, "set_wakeup_fd") or sys.platform.startswith("win"):
        signal.signal(signal.SIGINT, lambda *_: app.quit())
        return
    from PySide6.QtCore import QSocketNotifier
    rsock, wsock = socket.socketpair()
    rsock.setblocking(False)
    wsock.setblocking(False)
    signal.set_wakeup_fd(wsock.fileno())
    notifier = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read)

    def drain():
        try:
            rsock.recv(64)
        except OSError:
            pass
        app.quit()

    notifier.activated.connect(drain)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: None)  # Python-level no-op; the fd wakes Qt
    app._signal_keepalive = (rsock, wsock, notifier)


def parse_args(argv):
    p = argparse.ArgumentParser(prog="tigerpet", description="A tiny pixel-art tiger for your desktop.")
    p.add_argument("--version", action="version", version=f"TigerPet {__version__}")
    p.add_argument("--diagnostics", action="store_true", help="print platform capabilities and exit")
    p.add_argument("--smoke-test", type=float, metavar="SECONDS",
                   help="run for a few seconds, print a status line, then exit")
    p.add_argument("--config-dir", help="directory for settings.json")
    p.add_argument("--no-single-instance", action="store_true", help="allow several copies")
    p.add_argument("--no-tray", action="store_true", help="behave as if no system tray exists")
    p.add_argument("--host-smoke", action="store_true",
                   help="with --smoke-test: also start a party on this computer (packaging check)")
    p.add_argument("--report", metavar="FILE",
                   help="also write the --diagnostics/--smoke-test JSON to FILE "
                        "(the packaged Windows and macOS apps have no console to print to)")
    for cmd in ("summon", "hide", "show"):
        p.add_argument(f"--{cmd}", action="store_const", const=cmd, dest="command",
                       help=f"tell the running pet to {cmd} and exit")
    return p.parse_args(argv)


def _emit(text: str, report: str | None) -> None:
    """Print a result, and copy it to a file when asked (windowed builds have no stdout)."""
    print(text, flush=True)
    if report:
        Path(report).write_text(text + "\n", encoding="utf-8")


def main(argv=None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.config_dir:
        os.environ["TIGERPET_CONFIG_DIR"] = args.config_dir
    if sys.platform.startswith("linux"):
        from tigerpet.platforms.linux import choose_qt_platform
        changes, note = choose_qt_platform(dict(os.environ))
        os.environ.update(changes)
        if note:
            print(f"TigerPet: {note}", file=sys.stderr)

    from PySide6.QtWidgets import QApplication

    from tigerpet.platforms import get_adapter
    from tigerpet.single_instance import InstanceServer, notify_running_instance

    qapp = QApplication.instance() or QApplication(sys.argv[:1])
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(__version__)
    qapp.setQuitOnLastWindowClosed(False)  # dialogs closing must not end the pet
    adapter = get_adapter(qapp.platformName())

    if args.diagnostics:
        from PySide6.QtGui import QGuiApplication
        info = adapter.describe()
        info["screens"] = [{"name": s.name(), "geometry": s.geometry().getRect(),
                            "available": s.availableGeometry().getRect(), "dpr": s.devicePixelRatio()}
                           for s in QGuiApplication.screens()]
        from PySide6.QtWidgets import QSystemTrayIcon
        info["tray_available"] = QSystemTrayIcon.isSystemTrayAvailable()
        info["config"] = str(SettingsStore().path)
        info["online_play"] = _online_support()
        _emit(json.dumps(info, indent=2), args.report)
        return 0

    if args.command:
        ok = notify_running_instance(message=args.command.encode())
        print("sent" if ok else "TigerPet is not running", file=sys.stderr)
        return 0 if ok else 1

    server = None
    if not args.no_single_instance:
        if notify_running_instance():
            print("TigerPet is already running; summoned it.", file=sys.stderr)
            return 0
        server = InstanceServer()
        if not server.listen():
            print("TigerPet: could not create the single-instance lock; continuing anyway.",
                  file=sys.stderr)

    try:
        app = TigerPetApp(qapp, SettingsStore(), adapter, force_no_tray=args.no_tray)
    except SkinError as exc:
        print(f"TigerPet: the skin could not be loaded: {exc}", file=sys.stderr)
        return 2
    if server:
        server.message.connect(app.on_message)
    qapp.aboutToQuit.connect(app.shutdown)
    _install_signal_handlers(qapp, app)
    app.start()

    if args.smoke_test:
        from PySide6.QtCore import QTimer
        if args.host_smoke:
            why = app.ensure_mp().start_playdate()
            if why:
                print(f"TigerPet: cannot host a party: {why}", file=sys.stderr)

        def finish():
            _emit(json.dumps({"smoke_test": "ok", **app.status()}), args.report)
            app.quit()

        QTimer.singleShot(int(args.smoke_test * 1000), finish)
    code = qapp.exec()
    if server:
        server.close()
    return code
