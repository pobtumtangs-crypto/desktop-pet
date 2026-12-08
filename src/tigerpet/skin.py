"""Skin manifests: which PNG frames make up each animation.

A skin is a folder with ``skin.json`` plus PNG files. This module only reads
and validates the manifest (no Qt), so it is easy to test. Images are loaded
by ``tigerpet.ui.sprites``.

Two manifest shapes are accepted, so new skins can be dropped in later:

* schema 2 (this project): per-frame ``durations_ms`` lists, ``emote_anchor``,
  ``facing``, ``effects`` and ``props``;
* schema 1 (the starter pack): a single ``duration_ms`` per animation.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

# States the behaviour engine needs. A skin missing one of these is rejected.
REQUIRED_ANIMATIONS = (
    "idle", "blink", "look", "walk", "run", "sit", "lie", "sleep", "wake",
    "happy", "pounce", "play", "jump", "fall", "land", "drag", "annoyed", "stretch",
)
# Optional idle variations used when present.
OPTIONAL_ANIMATIONS = ("yawn", "scratch", "love", "confused", "alert", "think", "eat")
REQUIRED_EFFECTS = ("heart", "z_small", "z_big")

MIN_FRAME_MS = 20
MAX_FRAME_MS = 10_000


class SkinError(ValueError):
    """The manifest is missing, malformed or points to missing files."""


@dataclass(frozen=True)
class AnimationDef:
    name: str
    frames: tuple[Path, ...]
    durations_ms: tuple[int, ...]
    loop: bool
    emote_anchor: tuple[int, int] | None = None

    @property
    def total_ms(self) -> int:
        return sum(self.durations_ms)


@dataclass
class SkinManifest:
    id: str
    name: str
    root: Path
    frame_size: tuple[int, int]
    anchor: tuple[int, int]
    facing: str
    animations: dict[str, AnimationDef]
    effects: dict[str, Path] = field(default_factory=dict)
    props: dict[str, AnimationDef] = field(default_factory=dict)

    def has(self, name: str) -> bool:
        return name in self.animations

    def emote_anchor(self, name: str) -> tuple[int, int]:
        anim = self.animations[name]
        if anim.emote_anchor:
            return anim.emote_anchor
        return (self.frame_size[0] * 2 // 3, self.frame_size[1] // 4)


def _int_pair(value, what: str) -> tuple[int, int]:
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)):
        raise SkinError(f"{what} must be a list of two integers")
    return int(value[0]), int(value[1])


def _resolve(root: Path, rel, what: str) -> Path:
    if not isinstance(rel, str) or not rel:
        raise SkinError(f"{what}: frame path must be a non-empty string")
    path = (root / rel).resolve()
    if root.resolve() not in path.parents:
        raise SkinError(f"{what}: path escapes the skin folder: {rel}")
    if not path.is_file():
        raise SkinError(f"{what}: missing file {rel}")
    return path


def _parse_animation(root: Path, name: str, data, require_files=True) -> AnimationDef:
    if not isinstance(data, dict):
        raise SkinError(f"animation {name!r} must be an object")
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        raise SkinError(f"animation {name!r} needs a non-empty 'frames' list")
    paths = tuple(_resolve(root, f, f"animation {name!r}") if require_files else root / f for f in frames)
    if "durations_ms" in data:
        durs = data["durations_ms"]
        if not isinstance(durs, list) or len(durs) != len(frames):
            raise SkinError(f"animation {name!r}: durations_ms must match the number of frames")
    elif "duration_ms" in data:  # schema 1
        durs = [data["duration_ms"]] * len(frames)
    else:
        durs = [200] * len(frames)
    clean = []
    for d in durs:
        if not isinstance(d, (int, float)) or isinstance(d, bool):
            raise SkinError(f"animation {name!r}: durations must be numbers")
        clean.append(int(min(MAX_FRAME_MS, max(MIN_FRAME_MS, d))))
    loop = data.get("loop", True)
    if not isinstance(loop, bool):
        raise SkinError(f"animation {name!r}: loop must be true or false")
    anchor = data.get("emote_anchor")
    anchor = _int_pair(anchor, f"animation {name!r} emote_anchor") if anchor is not None else None
    return AnimationDef(name, paths, tuple(clean), loop, anchor)


def load_manifest(skin_dir: Path, require=REQUIRED_ANIMATIONS) -> SkinManifest:
    skin_dir = Path(skin_dir)
    path = skin_dir / "skin.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SkinError(f"no skin.json in {skin_dir}") from exc
    except (OSError, ValueError) as exc:
        raise SkinError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SkinError("skin.json must contain an object")
    frame_size = _int_pair(data.get("frame_size", [32, 32]), "frame_size")
    if not (8 <= frame_size[0] <= 256 and 8 <= frame_size[1] <= 256):
        raise SkinError("frame_size out of range")
    anchor = _int_pair(data.get("anchor", [frame_size[0] // 2, frame_size[1]]), "anchor")
    facing = data.get("facing", "left")
    if facing not in ("left", "right"):
        raise SkinError("facing must be 'left' or 'right'")
    anims_raw = data.get("animations")
    if not isinstance(anims_raw, dict) or not anims_raw:
        raise SkinError("skin.json needs an 'animations' object")
    animations = {name: _parse_animation(skin_dir, name, a) for name, a in anims_raw.items()}
    missing = [n for n in require if n not in animations]
    if missing:
        raise SkinError(f"skin is missing required animations: {', '.join(missing)}")
    effects = {}
    for name, rel in (data.get("effects") or {}).items():
        effects[name] = _resolve(skin_dir, rel, f"effect {name!r}")
    props = {}
    for name, p in (data.get("props") or {}).items():
        props[name] = _parse_animation(skin_dir, name, p)
    return SkinManifest(
        id=str(data.get("id", skin_dir.name)),
        name=str(data.get("name", skin_dir.name)),
        root=skin_dir,
        frame_size=frame_size,
        anchor=anchor,
        facing=facing,
        animations=animations,
        effects=effects,
        props=props,
    )


def assets_root() -> Path:
    """Folder holding bundled assets (works from source and PyInstaller)."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "tigerpet" / "assets"
    return Path(__file__).resolve().parent / "assets"


def default_skin_dir() -> Path:
    return assets_root() / "skins" / "white_tiger"
