"""Only one TigerPet per user: a second launch just summons the first pet."""

from __future__ import annotations

import getpass
import hashlib

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def server_name() -> str:
    """One pet per user and settings file.

    Two copies sharing a settings file would overwrite each other's changes,
    so they are prevented; a copy started with its own --config-dir is a
    separate pet and may run alongside.
    """
    from tigerpet.config import settings_path

    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    key = f"{user}\0{settings_path().resolve()}"
    digest = hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:10]
    return f"tigerpet-{digest}"


def notify_running_instance(name: str | None = None, message: bytes = b"summon",
                            timeout_ms: int = 500) -> bool:
    """Send a message to an already running pet. True if one answered."""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(message)
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


class InstanceServer(QObject):
    """Listens for later launches; emits `message` with their request."""

    message = Signal(str)

    def __init__(self, name: str | None = None):
        super().__init__()
        self.name = name or server_name()
        self.server = QLocalServer(self)
        # Only this user may connect (the name is per user as well).
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._on_connection)

    def listen(self) -> bool:
        if self.server.listen(self.name):
            return True
        # A crashed previous run can leave a stale socket file on Unix.
        QLocalServer.removeServer(self.name)
        return self.server.listen(self.name)

    def _on_connection(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        data = bytes(sock.readAll()).decode("utf-8", "replace").strip()
        if data:
            self.message.emit(data[:32])

    def close(self) -> None:
        self.server.close()
