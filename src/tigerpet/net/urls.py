"""Turn whatever the user typed into HTTP and WebSocket URLs, and refuse insecure remote servers."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit


class UrlError(ValueError):
    pass


CGNAT = ipaddress.ip_network("100.64.0.0/10")     # Tailscale and other private overlays


def _is_private_host(host: str) -> bool:
    """This computer, a home/office network, or a private overlay like Tailscale."""
    if host in ("localhost",) or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host.rstrip(".")      # a bare computer name ("mia-laptop") only resolves locally
    return ip.is_loopback or ip.is_private or (ip.version == 4 and ip in CGNAT)


def normalise(url: str, allow_insecure: bool = False) -> tuple[str, str, bool]:
    """Return (http base URL, websocket URL, is_secure).

    Plain ws/http is accepted only for this computer or a private network, unless
    ``allow_insecure`` is set; everything on the internet must use wss/https.
    """
    raw = (url or "").strip()
    if not raw:
        raise UrlError("no server address set")
    if "://" not in raw:
        raw = "wss://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("ws", "wss", "http", "https") or not parts.hostname or re.search(r"\s", raw):
        raise UrlError("the server address must look like https://example.com or http://localhost:8765")
    secure = scheme in ("wss", "https")
    if not secure and not allow_insecure and not _is_private_host(parts.hostname):
        raise UrlError("servers on the internet must use https:// (or wss://)")
    host = parts.netloc
    path = parts.path.rstrip("/")
    for suffix in ("/v1/ws", "/v1"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    base = f"{'https' if secure else 'http'}://{host}{path}"
    ws = f"{'wss' if secure else 'ws'}://{host}{path}/v1/ws"
    return base, ws, secure
