"""Online play, glued to the desktop pet.

``MultiplayerController`` owns the network client, the client-side state, the stage that
shows other pets, and the windows for friends, rooms and activities. It is created with the app
but *does nothing* until the player opts in and connects: no timers run, no sockets open and
no module from the server stack is imported while offline.

Rules this module keeps:

* the only things sent are the pet's name, skin, position in room coordinates, facing,
  animation word and activity word, plus explicit player actions (emotes, invites, toy inputs);
* remote pets are drawn as local sprites; they cannot move, click or type on this computer;
* any network failure drops back to the normal offline pet without touching it.
"""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from tigerpet.animation import Animator
from tigerpet.net import urls
from tigerpet.net.account import Account, AccountStore, RegisterError, register
from tigerpet.net.invite import InviteError, parse_code
from tigerpet.net.client import FATAL, NetClient
from tigerpet.net.mapping import height_to_logical, height_to_screen, x_to_logical, x_to_screen
from tigerpet.net.model import MultiplayerState, Pose
from tigerpet.net.recent import RecentPlaydates
from tigerpet.pet import CANVAS_TOP, FALLBACK_ANIMATION
from tigerpet.skin import DEFAULT_SKIN, SkinError, load_manifest, skin_dir_for
from tigerpet.ui.stage import Item, StageWindow
from tigerpet.ui.world_art import WorldArt
from tigerpet_net.protocol import ANIMATIONS, ROOM_W

STAGE_SPRITE_ROWS = 96            # stage height in sprite pixels
SEND_EVERY = 0.1                  # own pet state: 10 Hz while in a room
FAST_FRAME_MS, SLOW_FRAME_MS = 33, 100
PORTAL_SECONDS = 1.2
QUIET_KINDS = ("pomodoro", "movie")
EMOTE_EFFECT = {"heart": "heart", "wave": "sparkle", "happy": "sparkle", "laugh": "sparkle",
                "confused": "question", "sleepy": "z_big", "angry": "anger", "celebrate": "sparkle"}
GIFT_ART = {"fish": "fish", "yarn": "yarn", "star": "star", "flower": "flower", "gift_box": "gift_box"}
# right-click "Play with": (request kind, menu text), most cosy first
PLAY_CHOICES = (("cuddle", "Cuddle"), ("nuzzle", "Nuzzle"), ("play_fight", "Play together"),
                ("run_together", "Run together"), ("sit_together", "Sit together"), ("snuggle_nap", "Nap together"),
                ("follow", "Follow"), ("dance", "Dance"), ("wave", "Wave"))
EVERYONE_CHOICES = (("group_dance", "Dance together"), ("group_sleep", "Nap together"), ("celebrate", "Celebrate"),
                    ("toy", "Play with the yarn"))
SAY_CHOICES = (("heart", "Heart"), ("wave", "Wave"), ("happy", "Happy"), ("laugh", "Laugh"),
               ("sleepy", "Sleepy"), ("celebrate", "Hooray"))
GIFT_CHOICES = (("fish", "Fish"), ("yarn", "Yarn"), ("star", "Star"), ("flower", "Flower"), ("gift_box", "Gift"))
HOST_LABEL = "http://127.0.0.1"   # the account this computer uses on its own playdates (any port)


class _Registered(QObject):
    done = Signal(object, str)           # (account dict or None, error text)
    started = Signal(object, str)        # (HostInfo or None, error text)


@dataclass
class Portal:
    kind: str                            # "in" or "out"
    x: float                             # logical room x
    t0: float
    uid: str = ""


@dataclass
class Ghost:
    pose: Pose
    skin: str
    name: str
    t0: float


@dataclass
class Remote:
    animator: Animator = field(default_factory=Animator)


class MultiplayerController:
    def __init__(self, app):
        self.app = app
        self.state = MultiplayerState()
        self.client: NetClient | None = None
        self.store = AccountStore(app.store.path.parent)
        self.recent = RecentPlaydates(app.store.path.parent)
        self.status = "off"              # off | connecting | online | reconnecting | error
        self.detail = ""
        self.stage: StageWindow | None = None
        self.window = None
        self.art: WorldArt | None = None
        self.listeners: list = []        # callables(event_name, payload) for the windows
        self.toasts: deque = deque(maxlen=30)
        self.remotes: dict[str, Remote] = {}
        self.ghosts: dict[str, Ghost] = {}
        self.portals: list[Portal] = []
        self.skins: dict[str, tuple] = {}          # skin id -> (manifest, bank)
        self.rng = random.Random()
        self._memory: dict = {}
        self._last_send = 0.0
        self._known_members: set[str] = set()
        self._photo_done = False
        self.frames = 0
        self.last_photo: Path | None = None
        self.hosting = None              # LocalHost while this computer hosts a playdate
        self.playdate: dict = {}         # role, name, host, port, code, label while in a playdate
        self._after_welcome = None       # ("create",) or ("join", code) once the client is signed in
        self._reg = None                 # (account label, websocket URL) of the sign-up in flight
        self._worker = _Registered()
        self._worker.done.connect(self._registered)
        self._worker.started.connect(self._host_started)
        self.timer = QTimer()
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.pump)
        self.frame_timer = QTimer()
        self.frame_timer.setInterval(SLOW_FRAME_MS)
        self.frame_timer.timeout.connect(self.frame)

    # ------------------------------------------------------------ properties
    @property
    def settings(self):
        return self.app.settings

    @property
    def enabled(self) -> bool:
        return self.settings.mp_enabled

    @property
    def connected(self) -> bool:
        return self.client is not None and self.client.online

    @property
    def account(self) -> Account | None:
        return self.store.load()

    @staticmethod
    def now() -> float:
        return time.monotonic()

    def listen(self, fn) -> None:
        self.listeners.append(fn)

    def _emit(self, name: str, payload=None) -> None:
        for fn in list(self.listeners):
            try:
                fn(name, payload)
            except Exception as exc:                      # a broken window must never break the pet
                print(f"TigerPet: multiplayer listener failed: {exc!r}")

    def toast(self, text: str) -> None:
        self.toasts.append((self.now(), text))
        self._emit("toast", text)
        tray = getattr(self.app, "tray", None)
        if tray is not None and self.window is not None and not self.window.isActiveWindow():
            try:
                tray.showMessage("TigerPet", text, tray.icon(), 4000)
            except Exception:
                pass

    # ------------------------------------------------------------- connecting
    def server_urls(self) -> tuple[str, str, bool]:
        s = self.settings
        return urls.normalise(s.mp_server, s.mp_allow_insecure)

    def connect(self) -> str | None:
        """Start connecting with the saved account. Returns an error text, or None when started.

        Returns ``"no_account"`` when there is no account for this server yet; the window then
        asks for a name and calls ``create_account``.
        """
        try:
            http, ws, _secure = self.server_urls()
        except urls.UrlError as exc:
            self._set_status("error", str(exc))
            return str(exc)
        acct = self.store.load()
        if acct is None or acct.server != http:
            return "no_account"
        self._start_client(acct, ws)
        return None

    def autoconnect(self) -> None:
        """At startup, reconnect quietly if the player opted in and has an account."""
        if self.enabled and self.settings.mp_server and self.store.load() is not None:
            self.connect()

    def create_account(self, key: str | None = None) -> str | None:
        """Register on the configured server in the background; connects when it succeeds."""
        try:
            http, ws, _s = self.server_urls()
        except urls.UrlError as exc:
            self._set_status("error", str(exc))
            return str(exc)
        self._sign_up(http, http, ws, key=key)
        return None

    def _sign_up(self, label: str, http: str, ws: str, key: str | None = None, code: str | None = None) -> None:
        s = self.settings
        self._reg = (label, ws)
        self._set_status("connecting", "saying hello…")

        def work():
            try:
                data = register(http, s.name, s.name, s.skin, key, code=code)
                self._worker.done.emit(data, "")
            except RegisterError as exc:
                self._worker.done.emit(None, str(exc))
            except Exception as exc:                      # never let a worker thread die silently
                self._worker.done.emit(None, f"unexpected error: {exc}")

        threading.Thread(target=work, name="tigerpet-register", daemon=True).start()

    def _registered(self, data, error: str) -> None:
        if self._reg is None:
            return                                        # cancelled (left or ended meanwhile)
        label, ws = self._reg
        self._reg = None
        if data is None:
            self._set_status("error", error)
            self._emit("register_failed", error)
            if self.playdate.get("role") == "host":
                self._stop_hosting()
            self.playdate = {}
            return
        acct = Account(server=label, user=data["user"], secret=data["secret"],
                       friend_code=data.get("friend_code", ""), name=self.settings.name)
        self.store.save(acct)
        self._start_client(acct, ws)

    # ------------------------------------------------------------- playdates
    def start_playdate(self) -> str | None:
        """Host a playdate on this computer. Returns a reason it cannot, or None once it is starting."""
        from tigerpet.net.host import HostError, LocalHost, available
        if self.hosting is not None:
            return None
        ok, why = available()
        if not ok:
            return why
        self.disconnect()
        self._set_status("connecting", "starting your party…")
        self.hosting = LocalHost(self.app.store.path.parent)
        hosting, name = self.hosting, self.settings.name

        def work():
            try:
                info = hosting.start(name)
                self._worker.started.emit(info, "")
            except HostError as exc:
                self._worker.started.emit(None, str(exc))
            except Exception as exc:
                self._worker.started.emit(None, f"unexpected error: {exc}")

        threading.Thread(target=work, name="tigerpet-host", daemon=True).start()
        return None

    def _host_started(self, info, error: str) -> None:
        if info is None or self.hosting is None:
            self.hosting = None
            if error:
                self._set_status("error", error)
                self._emit("register_failed", error)
            return
        http = f"http://127.0.0.1:{info.port}"
        ws = f"ws://127.0.0.1:{info.port}/v1/ws"
        self.playdate = {"role": "host", "name": f"{self.settings.name}'s party", "host": "127.0.0.1",
                         "port": info.port, "code": "", "label": HOST_LABEL}
        self._after_welcome = ("create",)
        acct = self.store.load(HOST_LABEL)
        if acct is None:
            self._sign_up(HOST_LABEL, http, ws, key=info.key)
        else:
            self._start_client(acct, ws)

    def join_playdate(self, host: str, port: int, code: str) -> str | None:
        """Join a friend's playdate. Returns a reason it cannot, or None once it is joining."""
        try:
            code = parse_code(code)
            port = int(port)
            if not 1 <= port <= 65535:
                raise ValueError
            shown = f"[{host}]" if ":" in host else host
            http, ws, _secure = urls.normalise(f"http://{shown}:{port}")
        except InviteError as exc:
            return str(exc)
        except (ValueError, urls.UrlError):
            return "parties only work with computers on the same Wi-Fi (or the same Tailscale network)"
        if self.hosting is not None:
            self.end_playdate()
        self.disconnect()
        self.playdate = {"role": "guest", "name": "", "host": host, "port": port, "code": code, "label": http}
        self._after_welcome = ("join", code)
        acct = self.store.load(http)
        if acct is None:
            self._sign_up(http, http, ws, code=code)
        else:
            self._start_client(acct, ws)
        return None

    def end_playdate(self) -> None:
        """The host ends the playdate for everyone (the window asks first)."""
        if self.connected and self.state.in_room and self.state.is_host:
            self.send({"t": "room_close"})
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline and self.client is not None and self.client.pending_out():
                time.sleep(0.02)
            time.sleep(0.15)                              # let the socket flush the goodbye
        self.playdate = {}
        self.disconnect("party ended")
        self._stop_hosting()

    def leave(self) -> None:
        """A guest leaves the playdate; the others carry on."""
        if self.connected and self.state.in_room:
            self.send({"t": "room_leave"})
            deadline = time.monotonic() + 0.5
            while time.monotonic() < deadline and self.client is not None and self.client.pending_out():
                time.sleep(0.02)
            time.sleep(0.1)
        self.playdate = {}
        self.disconnect("left the party")

    def _sign_up_again(self) -> None:
        """The playdate's server does not know our saved account (its data was reset): sign up afresh."""
        pd = self.playdate
        pd["retried"] = True
        self._stop_client()
        self.store.delete(pd["label"])
        shown = f"[{pd['host']}]" if ":" in pd["host"] else pd["host"]
        http, ws = f"http://{shown}:{pd['port']}", f"ws://{shown}:{pd['port']}/v1/ws"
        self._after_welcome = ("create",) if pd["role"] == "host" else ("join", pd["code"])
        if pd["role"] == "host" and self.hosting is not None and self.hosting.info is not None:
            self._sign_up(pd["label"], http, ws, key=self.hosting.info.key)
        else:
            self._sign_up(pd["label"], http, ws, code=pd["code"])

    def _stop_hosting(self) -> None:
        hosting, self.hosting = self.hosting, None
        if hosting is not None:
            hosting.stop()

    def members(self) -> list[tuple[str, str, str, str]]:
        """The other pets here: (uid, owner name, pet name, skin)."""
        me = self.state.you.get("id")
        return [(m["id"], m["name"], m.get("pet", m["name"]), m.get("skin", DEFAULT_SKIN))
                for m in (self.state.room or {}).get("members", []) if m["id"] != me]

    def play_with(self, uid: str, kind: str) -> None:
        """Ask my pet to do something with another pet now (right-click "Play with")."""
        if not self.send({"t": "play_with", "user": uid, "kind": kind}):
            self._puzzled()

    def play_everyone(self, kind: str) -> None:
        self.send({"t": "activity", "op": "start", "kind": kind})

    def say(self, emote: str) -> None:
        self.send({"t": "emote", "name": emote})
        me = self.state.you.get("id")
        if me:
            self.state.emotes[me] = (emote, self.now() + 3.0)

    def give(self, uid: str, item: str) -> None:
        self.send({"t": "gift", "to": uid, "item": item})

    def pet_friend(self, uid: str) -> None:
        """A left-click on a friend's pet: a little heart over it (and they see mine)."""
        self.state.emotes[uid] = ("heart", self.now() + 2.0)
        self.send({"t": "emote", "name": "heart"})
        self.frame()

    # ----------------------------------------------------------- right-click
    def add_playdate_menus(self, menu) -> None:
        """"Play with", "Say" and "Give" on my pet's menu, only while friends' pets are here."""
        others = self.members() if self.state.in_room else []
        if not others:
            return
        play = menu.addMenu("Play with")
        for uid, name, _pet, _skin in others:
            self.fill_play_menu(play.addMenu(name), uid)
        if self.state.is_host:
            everyone = play.addMenu("Everyone")
            for kind, text in EVERYONE_CHOICES:
                everyone.addAction(text, lambda k=kind: self.play_everyone(k))
        say = menu.addMenu("Say")
        for emote, text in SAY_CHOICES:
            say.addAction(text, lambda e=emote: self.say(e))
        give = menu.addMenu("Give")
        for uid, name, _pet, _skin in others:
            self.fill_give_menu(give.addMenu(name), uid)

    def fill_play_menu(self, menu, uid: str) -> None:
        for kind, text in PLAY_CHOICES:
            menu.addAction(text, lambda k=kind, u=uid: self.play_with(u, k))

    def fill_give_menu(self, menu, uid: str) -> None:
        for item, text in GIFT_CHOICES:
            menu.addAction(text, lambda i=item, u=uid: self.give(u, i))

    def friend_menu(self, uid: str):
        """The menu for a right-click on a friend's pet: things my pet can do with it."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        title = menu.addAction(f"{self.state.name_of(uid)}'s {self.state.pet_name_of(uid)}")
        title.setEnabled(False)
        menu.addSeparator()
        self.fill_play_menu(menu, uid)
        menu.addSeparator()
        self.fill_give_menu(menu.addMenu("Give"), uid)
        return menu

    def _stage_click(self, uid: str, button: str, global_pos) -> None:
        if uid == self.state.you.get("id") or not self.state.in_room:
            return
        if button == "right":
            self.friend_menu(uid).exec(global_pos)
        else:
            self.pet_friend(uid)

    def _puzzled(self) -> None:
        self.app.pet.spawn_emote("question", self.app.now(), life=1600, speed=6.0)
        self.app._kick()

    def _start_client(self, acct: Account, ws: str) -> None:
        self._stop_client()
        self.state = MultiplayerState()
        self.client = NetClient("tigerpet")
        self.client.start(ws, acct.user, acct.secret)
        self._set_status("connecting", "")
        self.timer.start()

    def _stop_client(self) -> None:
        if self.client is not None:
            self.client.stop()
            self.client = None

    def disconnect(self, reason: str = "") -> None:
        """Back to offline single-player. The local pet is untouched apart from being handed back."""
        self.timer.stop()
        self.frame_timer.stop()
        self._stop_client()
        self.state.reset_session()
        self._leave_room_visuals()
        self.portals.clear()                      # no animation is left running without a frame timer
        self.ghosts.clear()
        self._hide_stage()
        self._set_status("off", reason)

    def shutdown(self) -> None:
        if self.hosting is not None:
            self.end_playdate()
        self.disconnect()
        for w in (self.stage, self.window):
            if w is not None:
                w.close()

    def delete_account(self) -> None:
        """Remove the account from the server (it also deletes friendships) and from this computer."""
        if self.connected:
            self.client.send({"t": "delete_account", "confirm": "DELETE"})
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and self.status != "off":
                for m in self.client.poll():
                    if m.get("t") == "account_deleted":
                        deadline = 0
                time.sleep(0.02)
        self.store.delete()
        self.disconnect("account deleted")

    def delete_online_data(self) -> None:
        """Everything online this computer keeps: accounts, remembered playdates, the hosted playdate's data."""
        if self.hosting is not None:
            self.end_playdate()
        self.playdate = {}                            # a guest stops here too; no re-sign-up afterwards
        self._after_welcome = None
        self.delete_account()
        try:
            self.store.path.unlink()
        except OSError:
            pass
        self.recent.clear()
        base = self.app.store.path.parent / "playdate.db"
        for suffix in ("", "-wal", "-shm"):
            try:
                base.with_name(base.name + suffix).unlink()
            except OSError:
                pass
        self.disconnect("online data deleted")

    def _set_status(self, status: str, detail: str = "") -> None:
        if (status, detail) != (self.status, self.detail):
            self.status, self.detail = status, detail
            self._emit("status", (status, detail))

    def status_text(self) -> str:
        c = self.client
        if self.status == "online":
            ms = f" · {c.latency_ms:.0f} ms" if c is not None and c.latency_ms is not None else ""
            return f"Online{ms}"
        if self.status == "connecting":
            return "Connecting…" if not self.detail else self.detail
        if self.status == "reconnecting":
            return f"Reconnecting… ({self.detail})" if self.detail else "Reconnecting…"
        if self.status == "error":
            return f"Offline: {self.detail}"
        return "Offline" + (f" ({self.detail})" if self.detail else "")

    # ------------------------------------------------------------------ pump
    def send(self, message: dict) -> bool:
        return self.client is not None and self.client.send(message)

    def pump(self) -> None:
        client = self.client
        if client is None:
            return
        now = self.now()
        for msg in client.poll():
            for event, payload in self.state.apply(msg, now):
                self._on_event(event, payload)
        self.state.expire(now)
        self._sync_status()
        if self.state.in_room and not self.frame_timer.isActive():
            self.frame_timer.start()
        if not self.state.in_room and not self.portals and not self.ghosts and self.frame_timer.isActive():
            self.frame_timer.stop()
            self._hide_stage()

    def _sync_status(self) -> None:
        c = self.client
        if c is None:
            return
        mapping = {"online": "online", "connecting": "connecting", "reconnecting": "reconnecting"}
        status = mapping.get(c.status)
        if status is None and c.reason == "auth_failed" and self.playdate and not self.playdate.get("retried"):
            self._sign_up_again()
            return
        if status is None:
            if c.reason in FATAL.values() or c.reason:
                self._set_status("error", c.reason)
            return
        detail = c.reason if status != "online" else ""
        if status == "online":
            self._set_status("online", "")
        else:
            self._set_status(status, detail)
        if status == "reconnecting":
            self.state.snaps.clear()
            if self.app.pet.puppet:
                self.app.pet.release_puppet(self.app.now())

    # ---------------------------------------------------------------- events
    def _on_event(self, event: str, payload) -> None:
        s = self.settings
        if event == "welcome":
            me = self.state.you
            self.send({"t": "profile", "name": s.name, "pet": s.name, "skin": s.skin})
            self.send({"t": "settings", "invites": s.mp_invites, "visits": s.mp_visits, "social": s.mp_social})
            acct = self.store.load()
            if acct is not None and (acct.friend_code != me.get("code") or acct.name != s.name):
                acct.friend_code, acct.name = me.get("code", ""), s.name
                self.store.save(acct)
            self._known_members = {m["id"] for m in (self.state.room or {}).get("members", [])}
            after, self._after_welcome = self._after_welcome, None
            if after and not self.state.in_room:
                if after[0] == "create":
                    self.send({"t": "room_create", "name": f"{s.name}'s party"[:24], "access": "code"})
                else:
                    self.send({"t": "room_join", "code": after[1]})
        elif event == "room":
            self._room_changed(payload)
            room = payload["room"]
            if self.playdate and room.get("kind") == "room":
                self.playdate.update(code=room["code"], name=room.get("name", ""))
                if self.playdate.get("role") == "guest":
                    self.playdate["host_name"] = self.state.name_of(room["host"])
                    if not self.playdate.get("remembered"):
                        self.playdate["remembered"] = True
                        self.recent.remember(room.get("name") or "Party", self.playdate["host"],
                                             self.playdate["port"])
        elif event == "play_with":
            if not payload.get("ok"):
                self._puzzled()
        elif event == "left_room":
            reason = payload.get("reason", "")
            if self.playdate.get("role") == "guest" and reason in ("closed", "host_left"):
                who = self.playdate.get("host_name") or "The host"
                self.toast(f"{who} ended the party")
                self._leave_room_visuals()
                self.playdate = {}
                self.disconnect(f"{who} ended the party")
                self._emit("ended", who)
                return
            if reason in ("kicked", "closed", "host_left", "blocked"):
                self.toast({"kicked": "You were removed from the room", "closed": "The room was closed",
                            "host_left": "The host left", "blocked": "You can no longer be in that room"}[reason])
            self._leave_room_visuals()
        elif event == "invite":
            self.toast(self._invite_text(payload))
        elif event == "invite_result":
            if not payload.get("accepted", payload.get("accept", True)) and payload.get("reason"):
                self.toast(f"Invitation not accepted: {payload['reason'].replace('_', ' ')}")
        elif event == "activity_start":
            self._activity_started(payload)
        elif event == "activity_end":
            self._activity_ended(payload)
        elif event == "gift":
            self.toast(f"{self.state.name_of(payload['from'])} gave {self.state.name_of(payload['to'])} a "
                       f"{payload['item'].replace('_', ' ')}")
        elif event == "message":
            self.toast(f"{payload['name']}: {payload['text']}")
        elif event == "replaced":
            self.disconnect("signed in on another computer")
        elif event == "session_expired":
            self._set_status("connecting", "session expired, signing in again")
        elif event == "server_shutdown":
            self._set_status("reconnecting", "the server is restarting")
        elif event == "account_deleted":
            self.store.delete()
            self.disconnect("account deleted")
        elif event == "error":
            code = payload.get("code", "")
            if code == "no_such_room" and self.playdate.get("role") == "guest" and not self.state.in_room:
                self.playdate = {}
                self.disconnect("that party has ended or the code is wrong")
                self._emit("register_failed", "that party has ended or the code is wrong")
                return
            if code not in ("rate_limited",):
                self.toast(f"Server: {code.replace('_', ' ')}")
        self._emit(event, payload)

    def _invite_text(self, inv: dict) -> str:
        who = inv["from"]["name"]
        return {"room": f"{who} invited you to {inv.get('room', 'a room')}",
                "visit_invite": f"{who} would like your pet to visit them",
                "visit_request": f"{who}'s pet would like to visit your desktop"}.get(inv["kind"], f"{who} sent an invite")

    def reply_invite(self, invite_id: str, accept: bool) -> None:
        self.send({"t": "invite_reply", "id": invite_id, "accept": accept})
        self.state.invites.pop(invite_id, None)
        self._emit("invites", None)

    # ----------------------------------------------------------- room visuals
    def _room_changed(self, payload: dict) -> None:
        room = payload["room"]
        me = self.state.you.get("id")
        ids = {m["id"] for m in room["members"]}
        now = self.now()
        if payload.get("resumed") or payload.get("before") is None or payload["before"]["id"] != room["id"]:
            self._known_members = set(ids)
            self.remotes.clear()
            self.ghosts.clear()
            self._photo_done = False
            if me in ids and self.state.visiting:
                self._begin_visit()
        else:
            for uid in ids - self._known_members:
                self.portals.append(Portal("in", -1.0, now, uid))        # x is filled from the first pose
            for uid in self._known_members - ids:
                last = self._last_pose(uid)
                if last is not None:
                    self.ghosts[uid] = Ghost(last, self.state.skin_of(uid) if uid in ids else self._ghost_skin(uid),
                                             self.state.name_of(uid), now)
                    self.portals.append(Portal("out", last.x, now, uid))
                self.remotes.pop(uid, None)
            self._known_members = set(ids)
        if not self.frame_timer.isActive():
            self.frame_timer.start()
        self.frame()

    def _ghost_skin(self, uid: str) -> str:
        return self._memory.get(("skin", uid), DEFAULT_SKIN)

    def _last_pose(self, uid: str) -> Pose | None:
        for snap in reversed(self.state.snaps):
            if uid in snap.pets:
                return snap.pets[uid]
        return None

    def _begin_visit(self) -> None:
        """We are a guest: our pet steps into a portal and appears on the host's stage."""
        pet = self.app.pet
        screen = pet.world.screen_at(pet.body.x, pet.body.y - 1)
        self.portals.append(Portal("out", x_to_logical(pet.body.x, screen.left, screen.w), self.now(), "me"))
        QTimer.singleShot(int(PORTAL_SECONDS * 400), self._away_if_visiting)

    def _away_if_visiting(self) -> None:
        if self.state.visiting:
            self.app.set_away(True)

    def _leave_room_visuals(self) -> None:
        app = self.app
        was_away = app.away
        self.remotes.clear()
        self.ghosts.clear()
        self._memory.clear()
        self._known_members.clear()
        if app.pet.puppet:
            app.pet.release_puppet(app.now())
        app.pet.quiet = False
        if was_away:
            app.set_away(False)
            pet = app.pet
            screen = pet.world.screen_at(pet.body.x, pet.body.y - 1)
            self.portals.append(Portal("in", x_to_logical(pet.body.x, screen.left, screen.w), self.now(), "me"))
            self.frame()
        elif not self.portals:
            self._hide_stage()
        if not getattr(app, "_down", False):
            app._kick()

    def _hide_stage(self) -> None:
        if self.stage is not None and self.stage.isVisible():
            self.stage.hide()

    # ---------------------------------------------------------------- skins
    def _skin(self, skin_id: str):
        if skin_id == self.app.skin.id:
            return self.app.skin, self.app.bank
        hit = self.skins.get(skin_id)
        if hit is None:
            from tigerpet.ui.sprites import SpriteBank
            try:
                manifest = load_manifest(skin_dir_for(skin_id))
            except (SkinError, ValueError, OSError):
                manifest = load_manifest(skin_dir_for(DEFAULT_SKIN))
            hit = self.skins[skin_id] = (manifest, SpriteBank(manifest))
        return hit


    def _screen(self):
        pet = self.app.pet
        return pet.world.screen_at(pet.body.x, pet.body.y - 1)

    def own_pose(self) -> dict:
        pet = self.app.pet
        screen = self._screen()
        unit = max(self.app.unit, 0.01)
        a = pet.animator.name or "idle"
        return {"t": "pet", "x": round(x_to_logical(pet.body.x, screen.left, screen.w), 1),
                "y": round(height_to_logical(screen.bottom - pet.body.y, unit), 1),
                "d": 1 if pet.facing > 0 else -1, "a": a if a in ANIMATIONS else "idle",
                "act": (pet.state or "")[:16] if pet.state != "puppet" else ""}

    def _locked(self) -> bool:
        me = self.state.you.get("id")
        if not self.state.snaps:
            return False
        pose = self.state.snaps[-1].pets.get(me)
        return bool(pose and pose.locked)

    # ----------------------------------------------------------------- frame
    def frame(self) -> None:
        """One multiplayer frame: send our state, show the others, obey the server's script."""
        app = self.app
        now = self.now()
        self.frames += 1
        in_room = self.state.in_room
        me = self.state.you.get("id")
        poses = self.state.sample(now) if in_room else {}
        if in_room:
            self._remember_skins()
            self._quiet(app)
            self._drive_own_pet(app, now, me, poses)
            if now - self._last_send >= SEND_EVERY and not self._locked():
                self._last_send = now
                self.send(self.own_pose())
            self._photo_check()
        self._render_stage(app, now, me, poses)
        fast = any(u != me for u in poses) or bool(self.portals) or self._locked()
        want = FAST_FRAME_MS if fast else SLOW_FRAME_MS
        if self.frame_timer.interval() != want:
            self.frame_timer.setInterval(want)

    def _remember_skins(self) -> None:
        for m in (self.state.room or {}).get("members", []):
            self._memory[("skin", m["id"])] = m["skin"]

    def _quiet(self, app) -> None:
        kind = (self.state.activity or {}).get("kind")
        quiet = kind in QUIET_KINDS
        if quiet != app.pet.quiet:
            app.pet.quiet = quiet

    def _drive_own_pet(self, app, now: float, me: str, poses: dict) -> None:
        pet = app.pet
        if self._locked() and me in poses:
            pose = poses[me]
            screen = self._screen()
            x = x_to_screen(pose.x, screen.left, screen.w)
            pet.set_puppet(x, height_to_screen(pose.y, max(app.unit, 0.01)), pose.d,
                           pose.a, app.now())
            app._kick()
        elif pet.puppet:
            pet.release_puppet(app.now())
            app._kick()

    # ------------------------------------------------------------ stage draw
    def _ensure_stage(self):
        if self.stage is None:
            use_mask = self.app.window.use_mask
            # macOS and Windows: no mask, so the band ignores the mouse except over a friend's pet
            self.stage = StageWindow(framed=not self.app.can_move, on_top=self.settings.always_on_top,
                                     use_mask=use_mask, follow_cursor=not use_mask)
            self.stage.pet_clicked.connect(self._stage_click)
            self.art = WorldArt()
        return self.stage

    def _render_stage(self, app, now: float, me: str, poses: dict) -> None:
        self.portals = [p for p in self.portals if now - p.t0 < PORTAL_SECONDS]
        self.ghosts = {u: g for u, g in self.ghosts.items() if now - g.t0 < PORTAL_SECONDS}
        show_self = bool(self.state.visiting or (self.stage is not None and self.stage.framed)
                         or (not app.can_move and self.state.in_room))
        items_possible = self.state.in_room or self.portals or self.ghosts
        if not items_possible:
            self._hide_stage()
            return
        stage = self._ensure_stage()
        unit, scale, dpr = app.unit, app.scale, app.dpr
        screen = self._screen()
        height = min(STAGE_SPRITE_ROWS * unit, screen.h)
        stage.fit_to(screen.left, screen.bottom, screen.w, height, scale, dpr, unit)
        W, H = (stage.width(), stage.height()) if stage.framed else (screen.w, height)
        items: list[Item] = []
        art = self.art
        t = now

        def x_px(lx: float) -> float:
            return x_to_screen(lx, 0.0, W)

        def floor_px(h_sprite: float) -> float:
            return H - height_to_screen(h_sprite, unit)

        # --- props first so pets walk in front of them
        for prop in self._props(art, t):
            if prop[0] == "tile":                       # a rope: repeat the tile between two points
                _, tile, lx0, lx1, h = prop
                step = tile.width() * unit
                x = x_px(max(lx0, 0.0))
                while x < x_px(min(lx1, ROOM_W)):
                    items.append(Item(tile, x, floor_px(h) - tile.height() * unit))
                    x += step
                continue
            img, lx, h = prop
            items.append(Item(img, x_px(lx) - img.width() * unit / 2, floor_px(h) - img.height() * unit))
        # --- pets
        arrivals = {p.uid: p for p in self.portals if p.kind == "in"}
        for uid, pose in poses.items():
            if uid == me and not show_self:
                continue
            if not pose.connected and uid != me:
                alpha = 0.45
            else:
                alpha = 1.0
            scale_k = 1.0
            arrive = arrivals.get(uid)
            if arrive is not None:
                if arrive.x < 0:
                    arrive.x = pose.x
                k = (t - arrive.t0) / PORTAL_SECONDS
                alpha = 0.0 if k < 0.4 else min(1.0, (k - 0.4) / 0.3)
                scale_k = 0.3 + 0.7 * min(1.0, max(0.0, (k - 0.4) / 0.4))
            items.extend(self._pet_items(uid, pose, x_px, floor_px, unit, alpha, scale_k, now))
        for uid, g in self.ghosts.items():
            k = (t - g.t0) / PORTAL_SECONDS
            if k < 0.6:
                items.extend(self._pet_items(uid, g.pose, x_px, floor_px, unit, 1.0 - k / 0.6,
                                             1.0 - 0.7 * k / 0.6, now, skin=g.skin, ghost=True))
        for p in self.portals:
            x = p.x if p.x >= 0 else 300.0
            k = (t - p.t0) / PORTAL_SECONDS
            frames = art.frames("portal")
            img = frames[min(len(frames) - 1, int(k * len(frames)))]
            fade = 1.0 - abs(k * 2 - 1) ** 3
            items.append(Item(img, x_px(x) - img.width() * unit / 2, floor_px(0) - img.height() * unit * 1.0,
                              alpha=max(0.0, fade)))
        for g in self.state.gifts:
            img = art.get(GIFT_ART.get(g["item"], "gift_box"))
            target = poses.get(g["to"])
            if target is not None:
                bob = abs((t - g["t0"]) * 3 % 2 - 1) * 3
                items.append(Item(img, x_px(target.x) - img.width() * unit / 2,
                                  floor_px(target.y + 30 + bob) - img.height() * unit))
        stage.set_items(items)
        if not stage.isVisible():
            stage.show()

    def _pet_items(self, uid: str, pose: Pose, x_px, floor_px, unit: float, alpha: float, scale_k: float,
                   now: float, skin: str | None = None, ghost: bool = False) -> list[Item]:
        skin_id = skin or self.state.skin_of(uid)
        manifest, bank = self._skin(skin_id)
        remote = self.remotes.setdefault(uid, Remote())
        name = pose.a if manifest.has(pose.a) else FALLBACK_ANIMATION.get(pose.a, "idle")
        if not manifest.has(name):
            name = "idle"
        ms = now * 1000.0
        if not ghost:
            remote.animator.play(manifest.animations[name], ms)
            remote.animator.update(ms)
            idx = remote.animator.index
            anim_name = remote.animator.name or name
        else:
            idx, anim_name = 0, name
        mirrored = (pose.d > 0) == (manifest.facing == "left")
        img = bank.compose(anim_name, idx, mirrored, [])
        left = x_px(pose.x) - 16 * unit
        top = floor_px(pose.y) - (CANVAS_TOP + manifest.anchor[1]) * unit
        label = "" if ghost else self.state.pet_name_of(uid)
        out = [Item(img, left, top, alpha, label, left + 16 * unit, top + (CANVAS_TOP + 2) * unit,
                    sprite_scale=scale_k, uid="" if ghost or uid == self.state.you.get("id") else uid)]
        emote = self.state.emotes.get(uid)
        if emote and not ghost:
            effect = bank.effects.get(EMOTE_EFFECT.get(emote[0], "heart"))
            if effect is not None:
                bob = abs((now * 2) % 2 - 1) * 2 * unit
                out.append(Item(effect, left + 12 * unit, top - 4 * unit - bob, alpha))
        return out

    def _props(self, art: WorldArt, t: float):
        """World props for the running activity: (image, logical x, height in sprite px)."""
        g = self.state.game or {}
        act = self.state.activity or {}
        kind = act.get("kind") or g.get("k")
        info = act.get("info", {})
        out = []
        if not kind:
            return out
        if kind == "toy" and "ball" in g:
            bx, by = g["ball"]
            out.append((art.get("yarn"), bx, by))
        if kind == "group_dance":
            members = [m for m in (self.state.room or {}).get("members", [])]
            for i, m in enumerate(members[:4]):
                pose = self._last_pose(m["id"])
                if pose is not None:
                    note = art.get("note")
                    out.append((note, pose.x + 8, 38 + ((t * 20 + i * 9) % 18)))
        elif kind == "celebrate":
            for i in range(5):
                out.append((art.get("star"), 120 + i * 90 + (t * 30 + i * 11) % 14, 20 + (t * 25 + i * 7) % 50))
        return out

    # ---------------------------------------------------------- activities
    def _activity_started(self, payload: dict) -> None:
        kind = payload["kind"]
        self._photo_done = False
        self.toast(f"{payload.get('info', {}).get('title', kind.replace('_', ' ').title())} started")

    def _activity_ended(self, payload: dict) -> None:
        self.app.pet.quiet = False
        if payload.get("result", {}).get("cancelled"):
            self.toast("The activity was cancelled")

    def _photo_check(self) -> None:
        g = self.state.game or {}
        if g.get("k") != "photo" or not g.get("shot") or self._photo_done:
            return
        self._photo_done = True
        path = self.save_group_photo(g.get("spots", {}))
        if path is not None:
            self.toast(f"Group photo saved: {path.name}")
            self._emit("photo", path)

    def save_group_photo(self, spots: dict) -> Path | None:
        """Compose a photo from the pets' sprites (never from the screen) and save it as a PNG."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

        from tigerpet.config import config_dir
        from tigerpet.ui.sprites import flip_h
        uids = sorted(spots, key=lambda u: spots[u])
        if not uids:
            return None
        cell = 40
        w, h = max(len(uids), 2) * cell + 16, 84
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor("#ffe9d6"))
        grad.setColorAt(1, QColor("#f6b6c8"))
        p.fillRect(0, 0, w, h, grad)
        p.fillRect(0, h - 14, w, 14, QColor("#9ed19b"))
        offset = (w - len(uids) * cell) // 2
        for i, uid in enumerate(uids):
            manifest, bank = self._skin(self.state.skin_of(uid))
            frame = bank.frame("sit" if manifest.has("sit") else "idle", 0, False)
            if manifest.facing == "left" and i < len(uids) / 2:
                frame = flip_h(frame)                     # the pets on the left look towards the middle
            elif manifest.facing != "left" and i >= len(uids) / 2:
                frame = flip_h(frame)
            p.drawImage(offset + i * cell + (cell - frame.width()) // 2, h - 14 - 4 - manifest.anchor[1] - 2, frame)
        p.end()
        out_dir = config_dir() / "photos"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / time.strftime("tigerpet-%Y%m%d-%H%M%S.png")
        big = img.scaled(w * 4, h * 4, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
        if not big.save(str(path)):
            return None
        self.last_photo = path
        return path

    # -------------------------------------------------------------- actions
    def settings_changed(self, old, new) -> None:
        """Called by the app after settings change; keeps the server's copy of our profile in step."""
        if not self.connected:
            return
        if (old.name, old.skin) != (new.name, new.skin):
            self.send({"t": "profile", "name": new.name, "pet": new.name, "skin": new.skin})
        if (old.mp_invites, old.mp_visits, old.mp_social) != (new.mp_invites, new.mp_visits, new.mp_social):
            self.send({"t": "settings", "invites": new.mp_invites, "visits": new.mp_visits, "social": new.mp_social})

    def return_home(self) -> None:
        """End a visit (as the guest) or send visitors home (as the host)."""
        if self.state.in_room and self.state.room["kind"] == "visit":
            self.send({"t": "room_close"} if self.state.is_host else {"t": "room_leave"})

    def status_info(self) -> dict:
        c = self.client
        return {"status": self.status, "in_room": self.state.in_room, "members": len((self.state.room or {}).get("members", [])),
                "latency_ms": None if c is None or c.latency_ms is None else round(c.latency_ms, 1),
                "bytes_in": getattr(c, "bytes_in", 0), "bytes_out": getattr(c, "bytes_out", 0),
                "hosting": self.hosting is not None and self.hosting.running,
                "playdate": {k: self.playdate[k] for k in ("role", "code", "port") if k in self.playdate}}
