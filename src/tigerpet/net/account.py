"""The multiplayer accounts kept on this computer (separate from settings.json).

One account per server (each playdate host is its own server): the account id
and the secret key that server gave us. The file is readable only by the
current user where the OS supports it. Deleting an account from Settings
removes it from that server and from here.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Account:
    server: str
    user: str
    secret: str
    friend_code: str = ""
    name: str = ""


class AccountStore:
    """``{"accounts": {server: account}, "last": server}``; an older single-account file still loads."""

    def __init__(self, directory: Path):
        self.path = Path(directory) / "multiplayer_account.json"

    def _read(self) -> tuple[dict[str, Account], str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, ""
        if not isinstance(data, dict):
            return {}, ""
        raw = data.get("accounts") if "accounts" in data else {str(data.get("server", "")): data}
        accounts = {}
        for server, item in (raw.items() if isinstance(raw, dict) else ()):
            try:
                accounts[server] = Account(**{k: str(item[k]) for k in ("server", "user", "secret")},
                                           friend_code=str(item.get("friend_code", "")),
                                           name=str(item.get("name", "")))
            except (KeyError, TypeError, AttributeError):
                continue
        last = str(data.get("last", "")) if "accounts" in data else next(iter(accounts), "")
        return accounts, last

    def load(self, server: str | None = None) -> Account | None:
        """The account for ``server``, or the one used last."""
        accounts, last = self._read()
        return accounts.get(last if server is None else server)

    def save(self, account: Account) -> None:
        accounts, _ = self._read()
        accounts[account.server] = account
        self._write(accounts, account.server)

    def delete(self, server: str | None = None) -> None:
        accounts, last = self._read()
        accounts.pop(last if server is None else server, None)
        if not accounts:
            try:
                self.path.unlink()
            except OSError:
                pass
            return
        self._write(accounts, last if last in accounts else next(iter(accounts)))

    def _write(self, accounts: dict[str, Account], last: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"accounts": {k: asdict(v) for k, v in accounts.items()}, "last": last}, f)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass


class RegisterError(Exception):
    pass


def register(http_base: str, name: str, pet: str, skin: str, key: str | None = None, timeout: float = 8.0,
             code: str | None = None) -> dict:
    """Create an account on the server. Blocking: call it from a worker thread.

    A private server wants its invitation ``key``; a playdate host also accepts its room ``code``.
    """
    body = {"name": name, "pet": pet, "skin": skin}
    if key:
        body["key"] = key
    if code:
        body["code"] = code
    req = urllib.request.Request(http_base + "/v1/register", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "TigerPet"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail", "")
        except (ValueError, OSError):
            detail = ""
        raise RegisterError(detail or f"the server answered {exc.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RegisterError(f"could not reach the server ({getattr(exc, 'reason', exc)})") from None


def _ssl_context():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()
