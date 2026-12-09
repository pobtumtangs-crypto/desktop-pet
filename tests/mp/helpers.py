"""Test helpers: a real uvicorn server on a random port plus scripted websocket clients."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
import websockets

from tigerpet_server.app import create_app
from tigerpet_server.config import ServerConfig
from tigerpet_server.db import Database
from tigerpet_net.protocol import PROTOCOL_VERSION


class LiveServer:
    def __init__(self, tmp_path: Path | None = None, port: int = 0, **cfg_kw):
        cfg = ServerConfig(db_path=str((tmp_path or Path(".")) / "t.db") if tmp_path else ":memory:", **cfg_kw)
        self.requested_port = port
        self.cfg = cfg
        self.db = Database(cfg.db_path)
        self.app = create_app(cfg, self.db)
        self.hub = self.app.state.hub
        conf = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="warning", ws_max_size=8192,
                              lifespan="on", ws_ping_interval=None)
        self.server = uvicorn.Server(conf)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> "LiveServer":
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        assert self.server.started, "server did not start"
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.port = port
        self.http = f"http://127.0.0.1:{port}"
        self.ws = f"ws://127.0.0.1:{port}/v1/ws"
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def register(self, name="Tester", pet=None, skin="white_tiger", key=None) -> dict:
        body = {"name": name, "pet": pet or name, "skin": skin}
        if key:
            body["key"] = key
        req = urllib.request.Request(self.http + "/v1/register", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())


class TestClient:
    """A scripted client. Use inside one asyncio.run() per test."""

    __test__ = False

    def __init__(self, server: LiveServer, account: dict):
        self.server, self.account = server, account
        self.id = account["user"]
        self.code = account["friend_code"]
        self.ws = None
        self.inbox: list[dict] = []
        self.welcome: dict | None = None
        self.closed: websockets.exceptions.ConnectionClosed | None = None
        self._reader: asyncio.Task | None = None
        self.auto_pong = True

    async def connect(self, secret: str | None = None, v: int = PROTOCOL_VERSION) -> dict:
        self.ws = await websockets.connect(self.server.ws, max_size=65536)
        await self.ws.send(json.dumps({"t": "auth", "user": self.id, "secret": secret or self.account["secret"],
                                       "v": v, "client": "test"}))
        self._reader = asyncio.create_task(self._read())
        self.welcome = await self.expect("welcome")
        return self.welcome

    async def connect_raw(self):
        self.ws = await websockets.connect(self.server.ws, max_size=65536)
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if msg.get("t") == "ping" and self.auto_pong:
                    await self.ws.send(json.dumps({"t": "pong", "c": msg.get("c", 0)}))
                self.inbox.append(msg)
        except websockets.exceptions.ConnectionClosed as exc:
            self.closed = exc

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def raw(self, data):
        await self.ws.send(data)

    async def expect(self, kind: str, timeout=3.0, where=None) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for i, m in enumerate(self.inbox):
                if m.get("t") == kind and (where is None or where(m)):
                    return self.inbox.pop(i)
            if self.closed is not None:
                raise AssertionError(f"connection closed ({self.closed.rcvd.code}) while waiting for {kind!r}")
            await asyncio.sleep(0.01)
        raise AssertionError(f"timed out waiting for {kind!r}; inbox={[m.get('t') for m in self.inbox][-10:]}")

    async def request(self, timeout=3.0, **msg) -> dict:
        """Send with a request id; return the matching ok or error message."""
        rid = str(len(self.inbox) + int(time.monotonic() * 1000) % 100000)
        await self.send(rid=rid, **msg)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for i, m in enumerate(self.inbox):
                if m.get("rid") == rid:
                    return self.inbox.pop(i)
            await asyncio.sleep(0.01)
        raise AssertionError(f"no reply to {msg}")

    async def none(self, kind: str, wait=0.3, where=None):
        await asyncio.sleep(wait)
        assert not [m for m in self.inbox if m.get("t") == kind and (where is None or where(m))], \
            f"unexpected {kind}"

    async def wait_closed(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        while self.closed is None and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert self.closed is not None, "connection stayed open"
        return self.closed

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
        if self._reader:
            await asyncio.sleep(0)


async def befriend(a: TestClient, b: TestClient):
    r = await a.request(t="friend_request", code=b.code)
    assert r["t"] == "ok", r
    await b.expect("friends", where=lambda m: m["incoming"])
    r = await b.request(t="friend_accept", user=a.id)
    assert r["t"] == "ok", r
    await a.expect("friends", where=lambda m: m["friends"])
    await b.expect("friends", where=lambda m: m["friends"])
