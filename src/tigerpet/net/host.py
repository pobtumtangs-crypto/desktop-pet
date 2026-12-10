"""Hosting a playdate on this computer.

``LocalHost.start`` runs the regular TigerPet server inside the app, on a
background thread, listening on every network interface at port 8765 (or the
next free one up to 8775), with its database in the settings folder. Each
playdate gets a fresh random registration key: the host signs up with it, and
friends sign up by proving they know the room code instead (see the server's
/v1/register). While hosting, a small responder answers "anyone hosting?"
queries on the local network with the playdate's name and port only.

Nothing here is imported until someone presses Start, so the offline pet
stays as light as before.
"""

from __future__ import annotations

import secrets
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

PORTS = range(8765, 8776)


class HostError(RuntimeError):
    pass


@dataclass(frozen=True)
class HostInfo:
    port: int
    key: str


def available() -> tuple[bool, str]:
    """Can this copy of TigerPet host? (False, reason) when the server parts are missing."""
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except Exception:                                   # ImportError, or a broken install
        return False, "Hosting needs TigerPet's server parts (Python 3.11 or newer when run from source)."
    return True, ""


def lan_address() -> str:
    """This computer's address on the local network, for invite links (127.0.0.1 if there is none).

    Connecting a UDP socket sends nothing; it only asks the system which interface it would use.
    """
    for probe in ("10.255.255.255", "192.168.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 9))
                ip = s.getsockname()[0]
            if ip and not ip.startswith("0."):
                return ip
        except OSError:
            continue
    return "127.0.0.1"


def _port_free(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if not sys.platform.startswith("win"):
            # uvicorn binds with SO_REUSEADDR, so a port whose last playdate just ended (connections
            # still in TIME_WAIT) is free for it; on Windows that option would mean sharing a live port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class LocalHost:
    def __init__(self, config_dir: Path, discover: bool = True):
        self.config_dir = Path(config_dir)
        self.discover = discover
        self.info: HostInfo | None = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._responder = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and bool(getattr(self._server, "started", False))

    def start(self, name: str) -> HostInfo:
        """Start serving. Blocking for up to ~10 s: call it from a worker thread."""
        if self._thread is not None and self._thread.is_alive():
            raise HostError("already hosting a playdate")
        ok, why = available()
        if not ok:
            raise HostError(why)
        import uvicorn

        from tigerpet_server.app import create_app
        from tigerpet_server.config import ServerConfig

        port = next((p for p in PORTS if _port_free(p)), None)
        if port is None:
            raise HostError("ports 8765 to 8775 are all busy on this computer")
        key = secrets.token_urlsafe(18)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        cfg = ServerConfig(db_path=str(self.config_dir / "playdate.db"), host="0.0.0.0", port=port,
                           registration_key=key, max_users=200, max_connections=64)
        app = create_app(cfg)
        server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning",
                                               ws_max_size=8192, lifespan="on", access_log=False))
        server.install_signal_handlers = lambda: None   # the app owns Ctrl+C, not uvicorn
        thread = threading.Thread(target=server.run, name="tigerpet-playdate", daemon=True)
        self._server, self._thread = server, thread
        thread.start()
        deadline = time.monotonic() + 10.0
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            self.stop()
            raise HostError("the playdate could not start on this computer")
        if self.discover:
            from tigerpet.net.discovery import Responder
            try:
                self._responder = Responder(f"{name}'s playdate", port).start()
            except OSError:
                self._responder = None                  # joining by invite link still works
        self.info = HostInfo(port, key)
        return self.info

    def stop(self) -> None:
        if self._responder is not None:
            self._responder.stop()
            self._responder = None
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._server = self._thread = None
        self.info = None
