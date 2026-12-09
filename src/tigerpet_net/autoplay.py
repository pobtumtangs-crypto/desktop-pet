"""Optional automatic play: what a pet does in each minigame when its owner lets it.

Pure functions over the game state a client already receives. They return the
same high-level inputs a person would send (move, jump, kick, pull, hide, seek,
collect), so automatic play cannot do anything a player could not.
"""

from __future__ import annotations

from tigerpet_net.protocol import ROOM_W


def decide(kind: str, me: str, state: dict, summary: dict, pets: dict[str, tuple[float, float]],
           memory: dict, rng) -> list[dict]:
    """Inputs to send now. ``pets`` maps uid -> (x, y); ``memory`` persists between calls of one game."""
    if state.get("ph") not in (None, "play"):
        return []
    mine = pets.get(me)
    if mine is None:
        return []
    fn = _POLICIES.get(kind)
    return fn(me, state, summary, pets, memory, rng, mine[0], mine[1]) if fn else []


def _tag(me, state, summary, pets, memory, rng, x, y):
    chaser = state.get("c")
    others = {u: p for u, p in pets.items() if u != me}
    if not others:
        return []
    if chaser == me:
        immune = set(state.get("imm", []))
        prey = [u for u in others if u not in immune] or list(others)
        target = min(prey, key=lambda u: abs(others[u][0] - x))
        return [{"k": "move", "x": others[target][0]}]
    cx = pets.get(chaser, (None, 0))[0]
    if cx is None:
        return []
    gap = x - cx
    if abs(gap) < 34 and y < 1:
        return [{"k": "jump"}]                           # hop over the chaser
    away = 1 if gap >= 0 else -1
    dest = x + away * 160
    if dest > ROOM_W - 40 or dest < 40:
        dest = ROOM_W / 2 + rng.uniform(-80, 80)         # cornered: run back through the middle
    return [{"k": "move", "x": dest}]


def _race(me, state, summary, pets, memory, rng, x, y):
    for h in summary.get("hurdles", []):
        if x < h <= x + 20 and y < 1:
            return [{"k": "jump"}]
    return []


def _football(me, state, summary, pets, memory, rng, x, y):
    bx, by = state.get("ball", [ROOM_W / 2, 0])
    team = state.get("tm", {}).get(me, 0)
    direction = 1 if team == 0 else -1
    if abs(bx - x) < 15 and by < 25:
        return [{"k": "kick"}]
    return [{"k": "move", "x": bx - direction * 12}]


def _hide_seek(me, state, summary, pets, memory, rng, x, y):
    spots = summary.get("spots", [])
    if not spots:
        return []
    if state.get("seeker") == me:
        if state.get("stage") == "seek" and state.get("look") is None:
            checked = set(state.get("chk", []))
            todo = [i for i in range(len(spots)) if i not in checked]
            if todo:
                return [{"k": "seek", "n": min(todo, key=lambda i: abs(spots[i] - x))}]
        return []
    if state.get("stage") == "hide" and "spot" not in memory:
        memory["spot"] = rng.randrange(len(spots))
        return [{"k": "hide", "n": memory["spot"]}]
    return []


def _tug(me, state, summary, pets, memory, rng, x, y):
    return [{"k": "pull"}]


def _treasure(me, state, summary, pets, memory, rng, x, y):
    warm = state.get("warm", {}).get(me)
    if warm is None:
        return []
    if warm <= 10:
        return [{"k": "collect"}]
    last = memory.get("warm")
    direction = memory.get("dir") or (1 if rng.random() < 0.5 else -1)
    if last is not None and warm > last:
        direction = -direction                          # getting colder: turn around
    memory["warm"], memory["dir"] = warm, direction
    dest = x + direction * 30
    if dest < 40 or dest > ROOM_W - 40:
        memory["dir"] = direction = -direction
        dest = x + direction * 30
    return [{"k": "move", "x": dest}]


_POLICIES = {"tag": _tag, "race": _race, "football": _football, "hide_seek": _hide_seek,
             "tug": _tug, "treasure": _treasure}
