"""Measure TigerPet's multiplayer server and client under load, with real sockets.

Server scenarios start ``python -m tigerpet_server`` as a separate process and connect scripted
bots over real WebSocket connections on this machine. For each scenario it reports

* end-to-end latency: a bot sends a pose, another bot in the same room sees it in a snapshot
  (this includes the server's 20 Hz tick and 10 Hz snapshot quantisation, so ~50-100 ms of it is
  by design, not network);
* the snapshot rate each client really receives;
* bandwidth per client, and server CPU and memory (psutil, share of one core).

``--delay-ms`` / ``--jitter-ms`` add a one-way artificial delay in every bot (a simulation of a slow
link, not a real WAN: loopback is otherwise ~0 ms).

The client scenario runs the real desktop app in this process, joins a room full of bots and
reports the app's own CPU and memory offline, online and in a group activity.

    python tools/measure_multiplayer.py [--seconds 20] [--json docs/mp_perf_results.json] [--skip-client]

The client scenarios need a desktop session (on Linux CI: tools/virtual_desktop.sh).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tigerpet_net.protocol import PROTOCOL_VERSION, dumps  # noqa: E402


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_server(tmp: str, port: int):
    env = {**os.environ, "TIGERPET_DB": str(Path(tmp) / "perf.db"), "TIGERPET_HOST": "127.0.0.1",
           "TIGERPET_PORT": str(port), "PYTHONPATH": str(ROOT / "src"),
           "TIGERPET_REGISTER_PER_HOUR": "100000", "TIGERPET_MAX_USERS": "100000"}
    proc = subprocess.Popen([sys.executable, "-m", "tigerpet_server"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/healthz", timeout=1).read()
            return proc, base
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise SystemExit("server did not start")


def register(base: str, name: str) -> dict:
    body = json.dumps({"name": name, "pet": name, "skin": "white_tiger"}).encode()
    req = urllib.request.Request(base + "/v1/register", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


class Bot:
    """A scripted player: signs in, joins a room, walks around at 10 Hz and records what it sees."""

    def __init__(self, base: str, name: str, delay: float = 0.0, jitter: float = 0.0):
        self.name = name
        self.acct = register(base, name)
        self.url = base.replace("http", "ws", 1) + "/v1/ws"
        self.delay, self.jitter = delay, jitter
        self.ws = None
        self.uid = self.acct["user"]
        self.sent: dict[float, float] = {}          # x -> send time
        self.latencies: list[float] = []
        self.watch: "Bot | None" = None             # the bot whose poses we time
        self.snap_times: list[float] = []
        self.bytes_in = self.bytes_out = 0
        self.room: dict | None = None
        self.game: dict = {}
        self.me_x = 300.0

    async def lag(self) -> None:
        if self.delay or self.jitter:
            await asyncio.sleep(max(0.0, self.delay + random.uniform(-self.jitter, self.jitter)) / 1000.0)

    async def connect(self) -> None:
        import websockets
        self.ws = await websockets.connect(self.url, max_size=65536, ping_interval=None)
        await self.send({"t": "auth", "user": self.uid, "secret": self.acct["secret"], "v": PROTOCOL_VERSION, "client": "perf"})
        asyncio.create_task(self._reader())
        for _ in range(100):
            if getattr(self, "welcomed", False):
                return
            await asyncio.sleep(0.05)
        raise SystemExit(f"{self.name} never got a welcome")

    async def send(self, msg: dict) -> None:
        await self.lag()
        data = dumps(msg)
        self.bytes_out += len(data)
        await self.ws.send(data)

    async def _reader(self) -> None:
        try:
            async for raw in self.ws:
                now = time.perf_counter()
                self.bytes_in += len(raw)
                msg = json.loads(raw)
                await self.lag()
                now = time.perf_counter()
                t = msg.get("t")
                if t == "welcome":
                    self.welcomed = True
                elif t == "ping":
                    await self.send({"t": "pong", "c": msg.get("c", 0)})
                elif t == "room":
                    self.room = msg["room"]
                elif t == "snap":
                    self.snap_times.append(now)
                    if "g" in msg:
                        self.game = msg["g"]
                    for p in msg["p"]:
                        if self.watch is not None and p[0] == self.watch.uid:
                            sent = self.watch.sent.pop(p[1], None)
                            if sent is not None:
                                self.latencies.append((now - sent) * 1000.0)
        except Exception:
            pass

    async def walk(self, seconds: float, label: bool = False) -> None:
        """Send poses at 10 Hz; unique x values let a watcher time them."""
        end = time.perf_counter() + seconds
        n = 0
        while time.perf_counter() < end:
            x = round(100.0 + (n * 0.5) % 300.0, 1)
            if label:
                self.sent[x] = time.perf_counter()
            self.me_x = x
            await self.send({"t": "pet", "x": x, "y": 0.0, "d": 1, "a": "walk", "act": "walk"})
            n += 1
            await asyncio.sleep(0.1)


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


async def server_scenario(base: str, pid: int, rooms: int, per_room: int, seconds: float, game: str | None,
                          delay: float, jitter: float) -> dict:
    proc = psutil.Process(pid)
    bots: list[list[Bot]] = []
    for r in range(rooms):
        group = [Bot(base, f"b{r}-{i}", delay, jitter) for i in range(per_room)]
        for b in group:
            await b.connect()
        await group[0].send({"t": "room_create", "name": f"r{r}", "access": "code"})
        for _ in range(100):
            if group[0].room:
                break
            await asyncio.sleep(0.05)
        code = group[0].room["code"]
        for b in group[1:]:
            await b.send({"t": "room_join", "code": code})
        bots.append(group)
    await asyncio.sleep(1.0)
    everyone = [b for g in bots for b in g]
    assert all(b.room and len(b.room["members"]) == per_room for b in everyone), "rooms did not fill"
    for g in bots:                                     # the second bot times the first bot's poses
        g[1].watch = g[0]
        for b in g:
            b.snap_times.clear()
            b.bytes_in = b.bytes_out = 0
    t0, c0 = time.perf_counter(), proc.cpu_times()
    tasks = [asyncio.create_task(b.walk(seconds, label=(b is g[0]))) for g in bots for b in g]
    if game:
        await asyncio.sleep(1.0)
        for g in bots:
            await g[0].send({"t": "activity", "op": "start", "kind": game})
    await asyncio.gather(*tasks)
    wall = time.perf_counter() - t0
    c1 = proc.cpu_times()
    rss = proc.memory_info().rss / 1e6
    lat = [v for g in bots for v in g[1].latencies]
    rates = []
    for b in everyone:
        if len(b.snap_times) > 2:
            rates.append((len(b.snap_times) - 1) / (b.snap_times[-1] - b.snap_times[0]))
    result = {
        "rooms": rooms, "players_per_room": per_room, "connections": rooms * per_room,
        "game": game or "none", "simulated_one_way_delay_ms": delay, "simulated_jitter_ms": jitter,
        "seconds": round(wall, 1),
        "latency_ms": {"samples": len(lat), "p50": round(pct(lat, .5), 1), "p95": round(pct(lat, .95), 1),
                       "p99": round(pct(lat, .99), 1), "max": round(max(lat, default=float("nan")), 1)},
        "snapshots_per_second_per_client": round(statistics.mean(rates), 2) if rates else None,
        "down_kb_per_s_per_client": round(statistics.mean(b.bytes_in for b in everyone) / wall / 1024, 2),
        "up_kb_per_s_per_client": round(statistics.mean(b.bytes_out for b in everyone) / wall / 1024, 2),
        "server_cpu_percent_of_one_core": round(((c1.user + c1.system) - (c0.user + c0.system)) / wall * 100, 1),
        "server_rss_mb": round(rss, 1),
    }
    for b in everyone:
        try:
            await b.ws.close()
        except Exception:
            pass
    return result


# --------------------------------------------------------------------------- client
def client_scenarios(base: str, seconds: float, bots_n: int = 7) -> dict:
    """The real desktop app joins a room of bots; its own CPU and memory are measured."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from tigerpet.app import TigerPetApp
    from tigerpet.config import Settings, SettingsStore
    from tigerpet.net.account import Account, AccountStore
    from tigerpet.platforms import get_adapter

    qapp = QApplication.instance() or QApplication(["perf"])
    qapp.setQuitOnLastWindowClosed(False)
    tmp = tempfile.mkdtemp()
    os.environ["TIGERPET_CONFIG_DIR"] = tmp
    me = psutil.Process()

    def sample(label: str, secs: float) -> dict:
        QTest.qWait(1500)
        c0, t0 = me.cpu_times(), time.perf_counter()
        peak = 0
        while time.perf_counter() - t0 < secs:
            QTest.qWait(500)
            peak = max(peak, me.memory_info().rss)
        c1, wall = me.cpu_times(), time.perf_counter() - t0
        return {"scenario": label, "seconds": round(wall, 1),
                "cpu_percent_of_one_core": round(((c1.user + c1.system) - (c0.user + c0.system)) / wall * 100, 2),
                "rss_mb": round(me.memory_info().rss / 1e6, 1), "peak_rss_mb": round(peak / 1e6, 1),
                "threads": me.num_threads()}

    store = SettingsStore(Path(tmp) / "settings.json")
    store.save(Settings(name="Perf", movement=True, mp_enabled=False))
    app = TigerPetApp(qapp, store, get_adapter(qapp.platformName()), rng=random.Random(5), force_no_tray=True)
    app.start()
    out = [sample("offline (online play off)", seconds)]

    acct = register(base, "Perf")
    AccountStore(Path(tmp)).save(Account(server=base, user=acct["user"], secret=acct["secret"], name="Perf"))
    app.apply_settings(__import__("dataclasses").replace(app.settings, mp_enabled=True, mp_server=base))
    ctl = app.ensure_mp()
    assert ctl.connect() is None
    for _ in range(100):
        QTest.qWait(100)
        if ctl.status == "online" and ctl.state.welcomed:
            break
    out.append(sample("online, not in a room", seconds))

    # a room of bots, run by a helper process so their work does not count against the app
    helper = subprocess.Popen([sys.executable, __file__, "--bots", base, str(bots_n), str(seconds * 4 + 30)],
                              stdout=subprocess.PIPE, text=True, cwd=ROOT)
    code = helper.stdout.readline().strip()
    ctl.send({"t": "room_join", "code": code})
    for _ in range(100):
        QTest.qWait(100)
        if ctl.state.in_room and len(ctl.state.room["members"]) >= bots_n + 1:
            break
    members = len((ctl.state.room or {}).get("members", []))
    if members < bots_n + 1:
        raise SystemExit(f"expected {bots_n + 1} pets in the room, found {members}")
    out.append(sample(f"in a room with {bots_n} other pets", seconds))
    ctl.send({"t": "activity", "op": "start", "kind": "group_dance"})
    out.append(sample("group dance (8 pets)", seconds))
    info = ctl.status_info()
    for _ in range(3):
        ctl.send({"t": "activity", "op": "cancel"})
    ctl.disconnect()
    helper.terminate()
    app.shutdown()
    return {"results": out, "final_status": info}


async def bot_helper(base: str, n: int, seconds: float) -> None:
    group = [Bot(base, f"h{i}") for i in range(n)]
    for b in group:
        await b.connect()
    await group[0].send({"t": "room_create", "name": "perf", "access": "code"})
    for _ in range(100):
        if group[0].room:
            break
        await asyncio.sleep(0.05)
    code = group[0].room["code"]
    for b in group[1:]:
        await b.send({"t": "room_join", "code": code})
    for _ in range(100):
        if all(b.room for b in group[1:]):
            break
        await asyncio.sleep(0.05)
    print(code, flush=True)
    await asyncio.gather(*[b.walk(seconds) for b in group])


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--bots":
        asyncio.run(bot_helper(sys.argv[2], int(sys.argv[3]), float(sys.argv[4])))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--json")
    ap.add_argument("--skip-client", action="store_true")
    ap.add_argument("--max-rooms", type=int, default=25)
    ap.add_argument("--only-client", action="store_true",
                    help="re-run just the desktop-client scenarios and keep the server results in --json")
    args = ap.parse_args()
    results: dict = {"machine": {"platform": platform.platform(), "python": platform.python_version(),
                                 "cpus": os.cpu_count(), "display": os.environ.get("DISPLAY"),
                                 "note": "server, bots and client share one machine; latency excludes any real network"},
                     "server": [], "client": None}
    port = free_port()
    with tempfile.TemporaryDirectory() as tmp:
        server, base = start_server(tmp, port)
        try:
            plan = [(1, 8, None, 0, 0), (1, 8, "group_dance", 0, 0), (1, 8, None, 40, 20),
                    (10, 8, None, 0, 0), (10, 8, "group_dance", 0, 0), (args.max_rooms, 8, None, 0, 0)]
            if args.only_client and args.json and Path(args.json).exists():
                results = json.loads(Path(args.json).read_text())
                plan = []
            for rooms, per, game, delay, jitter in plan:
                r = asyncio.run(server_scenario(base, server.pid, rooms, per, args.seconds, game, delay, jitter))
                results["server"].append(r)
                print(json.dumps(r), flush=True)
            if not args.skip_client:
                results["client"] = client_scenarios(base, args.seconds)
                print(json.dumps(results["client"]), flush=True)
        finally:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
