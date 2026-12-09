"""Server settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class ServerConfig:
    db_path: str = "data/tigerpet.db"
    host: str = "127.0.0.1"           # loopback by default; set 0.0.0.0 only behind TLS
    port: int = 8765
    production: bool = False
    allow_registration: bool = True
    registration_key: str = ""        # if set, /v1/register needs it (private servers)
    max_users: int = 10_000
    trust_proxy: bool = False         # read X-Forwarded-For (only behind your own proxy)
    allowed_origins: tuple[str, ...] = ()   # browsers only; desktop clients send no Origin
    register_per_hour: int = 10       # per IP
    auth_failures_per_10min: int = 12 # per IP
    max_connections: int = 2000
    tick_hz: float = 20.0
    snapshot_hz: float = 10.0
    reconnect_grace: float = 30.0     # seconds a dropped player keeps their room seat
    heartbeat: float = 10.0           # seconds between server pings
    heartbeat_timeout: float = 30.0   # silence longer than this drops the connection
    session_seconds: float = 12 * 3600.0  # connections must re-authenticate after this
    invite_ttl: float = 120.0
    auth_timeout: float = 10.0        # first message must be "auth" within this time
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env=None) -> "ServerConfig":
        env = os.environ if env is None else env
        c = cls()
        c.db_path = env.get("TIGERPET_DB", c.db_path)
        c.host = env.get("TIGERPET_HOST", c.host)
        c.port = int(env.get("TIGERPET_PORT", c.port))
        c.production = _bool(env.get("TIGERPET_PRODUCTION"), c.production)
        c.allow_registration = _bool(env.get("TIGERPET_ALLOW_REGISTRATION"), c.allow_registration)
        c.registration_key = env.get("TIGERPET_REGISTRATION_KEY", "")
        c.max_users = int(env.get("TIGERPET_MAX_USERS", c.max_users))
        c.trust_proxy = _bool(env.get("TIGERPET_TRUST_PROXY"), c.trust_proxy)
        origins = env.get("TIGERPET_ALLOWED_ORIGINS", "")
        c.allowed_origins = tuple(o.strip() for o in origins.split(",") if o.strip())
        c.register_per_hour = int(env.get("TIGERPET_REGISTER_PER_HOUR", c.register_per_hour))
        c.max_connections = int(env.get("TIGERPET_MAX_CONNECTIONS", c.max_connections))
        return c
