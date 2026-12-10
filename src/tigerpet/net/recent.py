"""Playdates this computer joined before, listed first on the Join screen.

Only a name and where it was (address and port) are kept, never codes or keys: a playdate gets
a new code every time it starts, so the joiner still types the code their friend reads out.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from tigerpet.net.invite import _host_ok

KEEP = 5


class RecentPlaydates:
    def __init__(self, directory: Path):
        self.path = Path(directory) / "playdates.json"

    def load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        good = []
        for p in data[:KEEP]:
            if not isinstance(p, dict):
                return []
            name, host, port = p.get("name"), p.get("host"), p.get("port")
            ok = (isinstance(name, str) and 0 < len(name) <= 40 and isinstance(host, str) and _host_ok(host)
                  and isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535)
            if not ok:
                return []
            good.append({"name": name, "host": host, "port": port})
        return good

    def remember(self, name: str, host: str, port: int) -> None:
        entry = {"name": str(name)[:40] or "Playdate", "host": host, "port": int(port)}
        rest = [p for p in self.load() if (p["host"], p["port"]) != (host, int(port))]
        self._write([entry] + rest[:KEEP - 1])

    def clear(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass

    def _write(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f)
        os.replace(tmp, self.path)
