"""WebSocket client on a background thread, with automatic reconnection.

The Qt thread only ever calls ``start``, ``stop``, ``send`` and ``poll``; none of
them block. Everything inbound lands in a queue that the UI timer drains. If the
connection fails the pet carries on offline and the client keeps retrying with
exponential backoff, unless the server said retrying would be pointless
(wrong key, wrong version, signed in elsewhere, account deleted).
"""

from __future__ import annotations

import asyncio
import json
import queue
import random
import threading
import time

from tigerpet_net.protocol import PROTOCOL_VERSION

# close codes sent by the server
CLOSE_AUTH_FAILED, CLOSE_REPLACED, CLOSE_VERSION, CLOSE_TOO_MANY, CLOSE_DELETED = 4003, 4004, 4005, 4008, 4010
FATAL = {CLOSE_AUTH_FAILED: "auth_failed", CLOSE_REPLACED: "replaced", CLOSE_VERSION: "version",
         CLOSE_DELETED: "deleted"}

OFFLINE, CONNECTING, ONLINE, RECONNECTING = "offline", "connecting", "online", "reconnecting"


class NetClient:
    def __init__(self, client_name: str = "tigerpet"):
        self.client_name = client_name
        self.status = OFFLINE
        self.reason = ""                 # why we are offline, if known
        self._had_session = False        # signed in at least once: later attempts are 'reconnecting'
        self.latency_ms: float | None = None
        self.last_rx = 0.0
        self.attempts = 0
        self.bytes_in = self.bytes_out = 0
        self.msgs_in = self.msgs_out = 0
        self._inbox: queue.SimpleQueue = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._out: asyncio.Queue | None = None
        self._stop: asyncio.Event | None = None
        self._lock = threading.Lock()
        self.max_backoff = 30.0
        self.min_backoff = 1.0
        self.ping_interval = 5.0

    # ------------------------------------------------------------ UI thread
    def start(self, ws_url: str, user: str, secret: str, ssl_context=None) -> None:
        self.stop()
        self.status, self.reason, self.attempts, self._had_session = CONNECTING, "", 0, False
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ws_url, user, secret, ssl_context, ready),
                                        name="tigerpet-net", daemon=True)
        self._thread.start()
        ready.wait(2.0)

    def stop(self, timeout: float = 3.0) -> None:
        thread, loop, stop = self._thread, self._loop, self._stop
        if thread is None:
            return
        if loop is not None and stop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass
        thread.join(timeout)
        self._thread = None
        self.status = OFFLINE
        self.latency_ms = None

    def pending_out(self) -> bool:
        """Messages still waiting to be written to the socket."""
        out = self._out
        return out is not None and not out.empty()

    def send(self, message: dict) -> bool:
        """Queue a message. Returns False (dropping it) unless we are online."""
        loop, out = self._loop, self._out
        if self.status != ONLINE or loop is None or out is None:
            return False
        data = json.dumps(message, separators=(",", ":"))
        try:
            loop.call_soon_threadsafe(out.put_nowait, data)
        except RuntimeError:
            return False
        self.msgs_out += 1
        self.bytes_out += len(data)
        return True

    def poll(self, limit: int = 300) -> list[dict]:
        out = []
        while len(out) < limit:
            try:
                out.append(self._inbox.get_nowait())
            except queue.Empty:
                break
        return out

    @property
    def online(self) -> bool:
        return self.status == ONLINE

    # --------------------------------------------------------- network thread
    def _set(self, status: str, reason: str = "") -> None:
        self.status = status
        if reason or status == ONLINE:
            self.reason = reason
        self._inbox.put({"t": "_status", "status": status, "reason": self.reason})

    def _run(self, url, user, secret, ssl_context, ready) -> None:
        try:
            asyncio.run(self._main(url, user, secret, ssl_context, ready))
        except Exception as exc:  # never let the thread die noisily
            self._set(OFFLINE, f"network error: {exc}")
        finally:
            self._loop = None

    async def _main(self, url, user, secret, ssl_context, ready) -> None:
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        self._loop = asyncio.get_running_loop()
        self._out = asyncio.Queue(maxsize=1000)
        self._stop = asyncio.Event()
        ready.set()
        backoff = self.min_backoff
        while not self._stop.is_set():
            self.attempts += 1
            self._set(CONNECTING if self.attempts == 1 and not self._had_session else RECONNECTING)
            code = None
            try:
                kwargs = {"max_size": 65536, "ping_interval": 20, "ping_timeout": 20, "open_timeout": 10,
                          "close_timeout": 2, "user_agent_header": None}
                if url.startswith("wss://"):
                    kwargs["ssl"] = ssl_context if ssl_context is not None else _default_ssl()
                async with connect(url, **kwargs) as ws:
                    await ws.send(json.dumps({"t": "auth", "user": user, "secret": secret,
                                              "v": PROTOCOL_VERSION, "client": self.client_name}))
                    first = json.loads(await asyncio.wait_for(ws.recv(), 10))
                    if first.get("t") != "welcome":
                        code = {"auth_failed": CLOSE_AUTH_FAILED, "version_mismatch": CLOSE_VERSION}.get(
                            first.get("code"), 0)
                        self.reason = first.get("code", "refused")
                        raise ConnectionError(self.reason)
                    backoff = self.min_backoff
                    self.attempts = 0
                    self._had_session = True
                    self.last_rx = time.monotonic()
                    self._inbox.put(first)
                    self._set(ONLINE)
                    await self._session(ws)
            except ConnectionClosed as exc:
                code = exc.rcvd.code if exc.rcvd else None
                self.reason = self.reason or "connection lost"
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.reason = self.reason or _friendly(exc)
            self.latency_ms = None
            if self._stop.is_set():
                break
            if code in FATAL:
                self._set(OFFLINE, FATAL[code])
                return
            if code == CLOSE_TOO_MANY:
                backoff = max(backoff, 60.0)
            self._set(RECONNECTING, self.reason)
            delay = min(backoff, self.max_backoff if code != CLOSE_TOO_MANY else 60.0)
            delay *= 0.75 + 0.5 * random.random()                # jitter, so clients do not stampede
            if code == 4006:                                      # session expired: sign in again at once
                delay = 0.2
            try:
                await asyncio.wait_for(self._stop.wait(), delay)
            except asyncio.TimeoutError:
                pass
            backoff = min(backoff * 2, self.max_backoff)
        self._set(OFFLINE, "")

    async def _session(self, ws) -> None:
        async def reader():
            async for raw in ws:
                self.last_rx = time.monotonic()
                self.msgs_in += 1
                self.bytes_in += len(raw)
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                kind = msg.get("t")
                if kind == "ping":                                 # heartbeat
                    await ws.send(json.dumps({"t": "pong", "c": msg.get("c", 0)}))
                    continue
                if kind == "pong" and "c" in msg:
                    self.latency_ms = max(0.0, time.time() * 1000.0 - msg["c"])
                    continue
                self._inbox.put(msg)

        async def writer():
            while True:
                await ws.send(await self._out.get())

        async def pinger():
            while True:
                await asyncio.sleep(self.ping_interval)
                await ws.send(json.dumps({"t": "ping", "c": round(time.time() * 1000.0, 1)}))

        async def stopper():
            await self._stop.wait()

        tasks = [asyncio.create_task(c) for c in (reader(), writer(), pinger(), stopper())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()                                          # surface ConnectionClosed
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            while not self._out.empty():                            # stale messages must not replay later
                self._out.get_nowait()


def _default_ssl():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _friendly(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    if isinstance(exc, ConnectionRefusedError):
        return "the server is not reachable"
    if isinstance(exc, asyncio.TimeoutError):
        return "the server did not answer"
    return text[:120]
