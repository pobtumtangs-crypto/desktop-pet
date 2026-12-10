"""Finding playdates on this Wi-Fi.

A joiner sends a tiny UDP query (``TIGERPET?1``) to the local broadcast address
while the Join screen is open; each host answers with its playdate's name, port
and protocol version, nothing more: no keys, no codes, no list of who is there.
The room code is still needed to get in. Anything else that arrives is ignored.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from dataclasses import dataclass

from tigerpet_net.protocol import PROTOCOL_VERSION

PORT = 48765
QUERY = b"TIGERPET?1"
MAX_ANSWER = 256
MAX_NAME = 32


@dataclass(frozen=True)
class Found:
    name: str
    host: str
    port: int


def answer(name: str, port: int) -> bytes:
    data = json.dumps({"tp": PROTOCOL_VERSION, "name": str(name)[:MAX_NAME], "port": int(port)}).encode()
    return data[:MAX_ANSWER] if len(data) <= MAX_ANSWER else json.dumps(
        {"tp": PROTOCOL_VERSION, "name": "Playdate", "port": int(port)}).encode()


def _parse(data: bytes) -> tuple[str, int] | None:
    if len(data) > MAX_ANSWER:
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(msg, dict) or msg.get("tp") != PROTOCOL_VERSION:
        return None
    name, port = msg.get("name"), msg.get("port")
    if not isinstance(name, str) or not name.strip() or isinstance(port, bool) or not isinstance(port, int):
        return None
    if not 1 <= port <= 65535:
        return None
    return name.strip()[:MAX_NAME], port


class Responder:
    """Answers playdate queries while this computer is hosting."""

    def __init__(self, name: str, port: int, listen_port: int = PORT, bind: str = "0.0.0.0"):
        self.reply = answer(name, port)
        self.listen_port, self.bind = listen_port, bind
        self.sock: socket.socket | None = None
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> "Responder":
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        s.bind((self.bind, self.listen_port))
        s.settimeout(0.3)
        self.sock = s
        self.thread = threading.Thread(target=self._run, name="tigerpet-discovery", daemon=True)
        self.thread.start()
        return self

    def _run(self) -> None:
        last: dict[str, float] = {}
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(64)
            except socket.timeout:
                continue
            except OSError:                                  # Windows: oversized or bounced datagram
                if self._stop.is_set():
                    break
                continue
            if data != QUERY:
                continue
            now = time.monotonic()
            if now - last.get(addr[0], 0.0) < 0.2:           # one answer per asker per moment
                continue
            last[addr[0]] = now
            if len(last) > 256:
                last.clear()
            try:
                self.sock.sendto(self.reply, addr)
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        if self.thread is not None:
            self.thread.join(timeout=2)


def scan(timeout: float = 1.5, port: int = PORT, targets: list[str] | None = None) -> list[Found]:
    """Ask the local network who is hosting. Blocking: call it from a worker thread."""
    found: dict[tuple[str, int], Found] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets or ["255.255.255.255", "127.0.0.1"]:
            try:
                s.sendto(QUERY, (target, port))
            except OSError:
                pass                                         # no network, or broadcasts not allowed
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, addr = s.recvfrom(MAX_ANSWER + 1)
            except socket.timeout:
                break
            except OSError:                                  # Windows: an earlier query bounced
                continue
            parsed = _parse(data)
            if parsed:
                found.setdefault((addr[0], parsed[1]), Found(parsed[0], addr[0], parsed[1]))
    finally:
        s.close()
    return sorted(found.values(), key=lambda f: (f.name.lower(), f.host))
