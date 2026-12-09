"""Write docs/preview.png: one row of key poses per animal, at 4x, for the README."""

import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKINS = ROOT / "src" / "tigerpet" / "assets" / "skins"
ANIMALS = ["white_tiger", "bunny", "red_fox", "grey_wolf", "capybara"]
POSES = [("idle", 0), ("walk", 1), ("run", 1), ("happy", 1), ("love", 1), ("pounce", 2),
         ("lie", 0), ("sleep", 0), ("annoyed", 0), ("stretch", 1)]
SCALE, GAP = 4, 4


def row(skin_dir: Path) -> list[Image.Image]:
    anims = json.loads((skin_dir / "skin.json").read_text())["animations"]
    return [Image.open(skin_dir / anims[name]["frames"][i]).convert("RGBA") for name, i in POSES]


def main():
    rows = [row(SKINS / a) for a in ANIMALS]
    w = sum(f.width + GAP for f in rows[0]) - GAP
    out = Image.new("RGBA", (w, len(rows) * (32 + GAP) - GAP), (0, 0, 0, 0))
    for r, frames in enumerate(rows):
        x = 0
        for f in frames:
            out.alpha_composite(f, (x, r * (32 + GAP)))
            x += f.width + GAP
    out = out.resize((out.width * SCALE, out.height * SCALE), Image.Resampling.NEAREST)
    target = ROOT / "docs" / "preview.png"
    out.save(target)
    print("wrote", target, out.size)


if __name__ == "__main__":
    main()
