"""SQLite storage: accounts, friendships, blocks, mutes.

Only what the features need is stored: an opaque account id, a hash of the
account key, a friend code, a display name, the chosen animal and pet name,
and the social graph. No e-mail, no real name, no IP address, no message text.
Rooms, invitations and messages live in memory only.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from tigerpet_net.friendship import POINTS_PER_ACTIVITY, POINTS_PER_MINUTE, level_for
from tigerpet_net.protocol import CODE_ALPHABET, MAX_FRIENDS, MAX_PENDING_REQUESTS, clean_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    friend_code TEXT NOT NULL UNIQUE,
    secret_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    pet TEXT NOT NULL,
    skin TEXT NOT NULL DEFAULT 'white_tiger',
    invites TEXT NOT NULL DEFAULT 'friends',
    visits TEXT NOT NULL DEFAULT 'ask',
    social INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    from_id TEXT NOT NULL, to_id TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (from_id, to_id)
);
CREATE TABLE IF NOT EXISTS friends (
    a TEXT NOT NULL, b TEXT NOT NULL, created REAL NOT NULL, points REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (a, b), CHECK (a < b)
);
CREATE TABLE IF NOT EXISTS blocks (
    blocker TEXT NOT NULL, blocked TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (blocker, blocked)
);
CREATE TABLE IF NOT EXISTS mutes (
    muter TEXT NOT NULL, muted TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (muter, muted)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
SCHEMA_VERSION = "1"


def hash_secret(secret: str, salt: str = "") -> str:
    """The account key is 256 random bits, so a plain salted SHA-256 is enough."""
    return hashlib.sha256((salt + secret).encode()).hexdigest()


def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


class Database:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            if self.path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('schema', ?)", (SCHEMA_VERSION,))

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    # ---------------------------------------------------------- helpers
    def _one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def _run(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    # ----------------------------------------------------------- accounts
    def create_user(self, name: str, pet: str | None = None, skin: str = "white_tiger") -> tuple[dict, str]:
        """New account. Returns (public row, secret); the secret is never stored."""
        secret = secrets.token_urlsafe(32)
        uid = secrets.token_hex(16)
        name = clean_name(name, "Friend")
        pet = clean_name(pet, "Tiger")
        now = time.time()
        for _ in range(50):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
            code = f"{code[:4]}-{code[4:]}"
            try:
                self._run("INSERT INTO users (id, friend_code, secret_hash, name, pet, skin, created, last_seen)"
                          " VALUES (?,?,?,?,?,?,?,?)",
                          (uid, code, hash_secret(secret, uid), name, pet, skin, now, now))
                break
            except sqlite3.IntegrityError:
                continue
        else:  # pragma: no cover - 29^8 codes
            raise RuntimeError("could not allocate a friend code")
        return self.user(uid), secret

    def verify(self, uid: str, secret: str) -> bool:
        row = self._one("SELECT secret_hash FROM users WHERE id=?", (uid,))
        expected = row["secret_hash"] if row else hash_secret("x", "y")  # constant-ish work
        ok = hmac.compare_digest(expected, hash_secret(secret, uid))
        return bool(row) and ok

    def user(self, uid: str) -> dict | None:
        row = self._one("SELECT id, friend_code, name, pet, skin, invites, visits, social FROM users WHERE id=?",
                        (uid,))
        return dict(row) if row else None

    def user_by_code(self, code: str) -> dict | None:
        row = self._one("SELECT id, friend_code, name, pet, skin FROM users WHERE friend_code=?", (code,))
        return dict(row) if row else None

    def update_profile(self, uid: str, **fields) -> None:
        allowed = {"name", "pet", "skin", "invites", "visits", "social"}
        pairs = {k: (int(v) if isinstance(v, bool) else v) for k, v in fields.items() if k in allowed}
        if not pairs:
            return
        sets = ", ".join(f"{k}=?" for k in pairs)
        self._run(f"UPDATE users SET {sets} WHERE id=?", (*pairs.values(), uid))

    def touch(self, uid: str) -> None:
        self._run("UPDATE users SET last_seen=? WHERE id=?", (time.time(), uid))

    def delete_user(self, uid: str) -> None:
        """Remove the account and everything that mentions it."""
        with self.lock:
            for sql in ("DELETE FROM requests WHERE from_id=? OR to_id=?",
                        "DELETE FROM friends WHERE a=? OR b=?",
                        "DELETE FROM blocks WHERE blocker=? OR blocked=?",
                        "DELETE FROM mutes WHERE muter=? OR muted=?"):
                self.conn.execute(sql, (uid, uid))
            self.conn.execute("DELETE FROM users WHERE id=?", (uid,))

    def user_count(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM users")["n"]

    # -------------------------------------------------------------- blocks
    def block(self, blocker: str, blocked: str) -> None:
        """Blocking also ends any friendship and pending request either way."""
        with self.lock:
            self.conn.execute("INSERT OR IGNORE INTO blocks VALUES (?,?,?)", (blocker, blocked, time.time()))
            a, b = _pair(blocker, blocked)
            self.conn.execute("DELETE FROM friends WHERE a=? AND b=?", (a, b))
            self.conn.execute("DELETE FROM requests WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)",
                              (blocker, blocked, blocked, blocker))

    def unblock(self, blocker: str, blocked: str) -> None:
        self._run("DELETE FROM blocks WHERE blocker=? AND blocked=?", (blocker, blocked))

    def has_block(self, a: str, b: str) -> bool:
        """True if either side blocks the other."""
        return self._one("SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)",
                         (a, b, b, a)) is not None

    def blocked_by(self, uid: str) -> list[str]:
        return [r["blocked"] for r in self._all("SELECT blocked FROM blocks WHERE blocker=?", (uid,))]

    # -------------------------------------------------------------- mutes
    def mute(self, muter: str, muted: str) -> None:
        self._run("INSERT OR IGNORE INTO mutes VALUES (?,?,?)", (muter, muted, time.time()))

    def unmute(self, muter: str, muted: str) -> None:
        self._run("DELETE FROM mutes WHERE muter=? AND muted=?", (muter, muted))

    def is_muted(self, listener: str, speaker: str) -> bool:
        return self._one("SELECT 1 FROM mutes WHERE muter=? AND muted=?", (listener, speaker)) is not None

    def muted_by(self, uid: str) -> list[str]:
        return [r["muted"] for r in self._all("SELECT muted FROM mutes WHERE muter=?", (uid,))]

    # ------------------------------------------------------------- friends
    def are_friends(self, a: str, b: str) -> bool:
        a, b = _pair(a, b)
        return self._one("SELECT 1 FROM friends WHERE a=? AND b=?", (a, b)) is not None

    def friends_of(self, uid: str) -> list[dict]:
        rows = self._all(
            "SELECT u.id, u.friend_code, u.name, u.pet, u.skin, f.points FROM friends f "
            "JOIN users u ON u.id = CASE WHEN f.a=? THEN f.b ELSE f.a END "
            "WHERE f.a=? OR f.b=? ORDER BY u.name COLLATE NOCASE", (uid, uid, uid))
        return [dict(r, level=level_for(r["points"])) for r in rows]

    def friend_ids(self, uid: str) -> list[str]:
        return [r["id"] for r in self.friends_of(uid)]

    def friend_count(self, uid: str) -> int:
        return self._one("SELECT COUNT(*) AS n FROM friends WHERE a=? OR b=?", (uid, uid))["n"]

    def pending_from(self, uid: str) -> int:
        return self._one("SELECT COUNT(*) AS n FROM requests WHERE from_id=?", (uid,))["n"]

    def incoming_requests(self, uid: str) -> list[dict]:
        rows = self._all("SELECT u.id, u.name, u.pet, u.skin, u.friend_code FROM requests r "
                         "JOIN users u ON u.id=r.from_id WHERE r.to_id=? ORDER BY r.created", (uid,))
        return [dict(r) for r in rows]

    def outgoing_requests(self, uid: str) -> list[dict]:
        rows = self._all("SELECT u.id, u.name, u.pet, u.skin, u.friend_code FROM requests r "
                         "JOIN users u ON u.id=r.to_id WHERE r.from_id=? ORDER BY r.created", (uid,))
        return [dict(r) for r in rows]

    def send_request(self, sender: str, target: str) -> str:
        """Returns 'sent', 'accepted' (they had asked us first), 'friends', 'self',
        'blocked' (reported as 'sent' by the caller so blocks stay private), 'limit'."""
        if sender == target:
            return "self"
        if self.are_friends(sender, target):
            return "friends"
        if self.has_block(sender, target):
            return "blocked"
        if self.friend_count(sender) >= MAX_FRIENDS or self.friend_count(target) >= MAX_FRIENDS:
            return "limit"
        if self._one("SELECT 1 FROM requests WHERE from_id=? AND to_id=?", (target, sender)):
            self.accept_request(sender, target)
            return "accepted"
        if self.pending_from(sender) >= MAX_PENDING_REQUESTS:
            return "limit"
        self._run("INSERT OR IGNORE INTO requests VALUES (?,?,?)", (sender, target, time.time()))
        return "sent"

    def accept_request(self, accepter: str, requester: str) -> bool:
        with self.lock:
            row = self.conn.execute("SELECT 1 FROM requests WHERE from_id=? AND to_id=?",
                                    (requester, accepter)).fetchone()
            if not row or self.has_block(accepter, requester):
                return False
            a, b = _pair(accepter, requester)
            self.conn.execute("INSERT OR IGNORE INTO friends (a, b, created) VALUES (?,?,?)", (a, b, time.time()))
            self.conn.execute("DELETE FROM requests WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)",
                              (requester, accepter, accepter, requester))
            return True

    def decline_request(self, decliner: str, requester: str) -> bool:
        cur = self._run("DELETE FROM requests WHERE from_id=? AND to_id=?", (requester, decliner))
        return cur.rowcount > 0

    def cancel_request(self, sender: str, target: str) -> None:
        self._run("DELETE FROM requests WHERE from_id=? AND to_id=?", (sender, target))

    def remove_friend(self, a: str, b: str) -> bool:
        a, b = _pair(a, b)
        return self._run("DELETE FROM friends WHERE a=? AND b=?", (a, b)).rowcount > 0

    # ---------------------------------------------------------- friendship
    def friendship_points(self, a: str, b: str) -> float | None:
        a, b = _pair(a, b)
        row = self._one("SELECT points FROM friends WHERE a=? AND b=?", (a, b))
        return row["points"] if row else None

    def add_points(self, a: str, b: str, minutes: float = 0.0, activities: int = 0) -> None:
        gained = minutes * POINTS_PER_MINUTE + activities * POINTS_PER_ACTIVITY
        if gained <= 0:
            return
        a, b = _pair(a, b)
        self._run("UPDATE friends SET points = points + ? WHERE a=? AND b=?", (gained, a, b))

    # ------------------------------------------------------------- backup
    def backup(self, dest: str | Path) -> None:
        """Consistent copy of the live database (safe while the server runs)."""
        out = sqlite3.connect(str(dest))
        try:
            with self.lock:
                self.conn.backup(out)
        finally:
            out.close()
