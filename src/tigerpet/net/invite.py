"""Playdate invite links: ``tigerpet://<host>:<port>/<CODE>``.

A link carries only where the playdate is and its 6-letter room code. The code is
what lets a friend in, so a link is as private as the code; it holds no keys.
"""

from __future__ import annotations

import ipaddress
import re

from tigerpet_net.protocol import CODE_ALPHABET

SCHEME = "tigerpet://"
CODE_LEN = 6
_HOSTNAME = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9-]{1,63})*\.?")
_LINK = re.compile(r"tigerpet://(\[[0-9A-Fa-f:.]+\]|[^/:\s\[\]]+):(\d{1,5})/([A-Za-z0-9]{6})/?", re.IGNORECASE)


class InviteError(ValueError):
    pass


def parse_code(text: str) -> str:
    """A room code as typed: spaces and dashes are ignored, letters may be lower case."""
    code = re.sub(r"[\s-]", "", str(text or "")).upper()
    if len(code) != CODE_LEN or any(ch not in CODE_ALPHABET for ch in code):
        raise InviteError("a playdate code is 6 letters and numbers, like K7MPQ2")
    return code


def _host_ok(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(_HOSTNAME.fullmatch(host))


def make_link(host: str, port: int, code: str) -> str:
    shown = f"[{host}]" if ":" in host else host
    return f"{SCHEME}{shown}:{int(port)}/{parse_code(code)}"


def parse_link(text: str) -> tuple[str, int, str]:
    """Return (host, port, code) from an invite link, or raise InviteError."""
    raw = str(text or "").strip()
    m = _LINK.fullmatch(raw)
    if not m:
        raise InviteError("that does not look like a TigerPet invite link")
    host, port, code = m.group(1), int(m.group(2)), m.group(3)
    if host.startswith("["):
        host = host[1:-1]
    if not _host_ok(host) or not 1 <= port <= 65535:
        raise InviteError("that invite link points nowhere sensible")
    return host, port, parse_code(code)
