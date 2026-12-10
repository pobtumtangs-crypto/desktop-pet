"""User settings: defaults, validation and JSON persistence.

Settings live in one small JSON file in the platform's config directory:

* Windows: ``%APPDATA%\\TigerPet\\settings.json``
* macOS:   ``~/Library/Application Support/TigerPet/settings.json``
* Linux:   ``$XDG_CONFIG_HOME/tigerpet/settings.json`` (default ``~/.config``)

``TIGERPET_CONFIG_DIR`` overrides the directory (used by the tests).

A damaged file never stops the pet from starting: the broken file is kept
next to the new one as ``settings.json.corrupt-<time>`` and defaults are
used. Individual bad values fall back to their defaults.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from tigerpet.skin import DEFAULT_SKIN, SKIN_ID

SIZES = (32, 64, 96, 128)
ACTIVITY_LEVELS = ("lazy", "balanced", "energetic")
NAME_MAX = 24
MP_INVITES = ("friends", "nobody")
MP_VISITS = ("ask", "nobody")


@dataclass
class Settings:
    name: str = "Tora"
    skin: str = DEFAULT_SKIN  # which animal: a folder name under assets/skins
    size: int = 64
    activity: str = "balanced"
    movement: bool = True
    cursor_chasing: bool = True
    always_on_top: bool = True
    sleep_when_inactive: bool = True
    inactivity_minutes: int = 5
    hide_in_fullscreen: bool = True
    launch_at_startup: bool = False
    # Online play is opt-in: nothing touches the network until mp_enabled is turned on.
    mp_enabled: bool = False
    mp_server: str = ""                # https://host[:port] of a TigerPet server
    mp_allow_insecure: bool = False    # permit plain http/ws to a non-private host (never recommended)
    mp_social: bool = True             # let pets start friendly scenes with each other
    mp_invites: str = "friends"        # who may invite us: friends | nobody
    mp_visits: str = "ask"             # desktop visit requests: ask | nobody
    mp_firewall_noted: bool = False    # the "press Allow" hint before first hosting was shown
    # Last position (feet x and screen name) so the pet comes back where it was.
    last_x: float | None = None
    last_screen: str | None = None


def clean_name(value) -> str | None:
    """Return a usable pet name or None if the value is not acceptable."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())  # collapse whitespace / newlines
    value = "".join(ch for ch in value if ch.isprintable())
    if not value:
        return None
    return value[:NAME_MAX]


def _validate(key: str, value, default):
    """Return value if it is valid for `key`, otherwise the default."""
    if key == "name":
        name = clean_name(value)
        return name if name is not None else default
    if key == "skin":
        return value if isinstance(value, str) and SKIN_ID.fullmatch(value) else default
    if key == "size":
        return value if isinstance(value, int) and not isinstance(value, bool) and value in SIZES else default
    if key == "activity":
        return value if value in ACTIVITY_LEVELS else default
    if key == "inactivity_minutes":
        ok = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 120
        return value if ok else default
    if key == "mp_server":
        return value.strip() if isinstance(value, str) and len(value) <= 300 else default
    if key == "mp_invites":
        return value if value in MP_INVITES else default
    if key == "mp_visits":
        return value if value in MP_VISITS else default
    if key == "last_x":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e6
        return float(value) if ok else None
    if key == "last_screen":
        return value if isinstance(value, str) and len(value) < 256 else None
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    return default


def settings_from_dict(data: dict) -> Settings:
    defaults = Settings()
    values = {}
    for f in fields(Settings):
        default = getattr(defaults, f.name)
        values[f.name] = _validate(f.name, data.get(f.name, default), default) if f.name in data else default
    return Settings(**values)


def config_dir() -> Path:
    override = os.environ.get("TIGERPET_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "TigerPet"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TigerPet"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "tigerpet"


def settings_path() -> Path:
    return config_dir() / "settings.json"


class SettingsStore:
    """Loads and saves Settings at a given path."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else settings_path()
        self.last_error: str | None = None

    def load(self) -> Settings:
        self.last_error = None
        if not self.path.exists():
            return Settings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("settings file does not contain a JSON object")
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self._quarantine()
            return Settings()
        return settings_from_dict(data)

    def _quarantine(self) -> None:
        """Keep a copy of a broken file so the user can inspect it."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            self.path.replace(self.path.with_name(f"{self.path.name}.corrupt-{stamp}"))
        except OSError:
            pass

    def save(self, settings: Settings) -> None:
        """Write atomically: a crash mid-write never leaves half a file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(settings), indent=2, ensure_ascii=False) + "\n"
        fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
