"""Write docs/preview.png: a row of key poses at 4x for the README."""

import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKIN = ROOT / "src" / "tigerpet" / "assets" / "skins" / "white_tiger"
POSES = [("idle", 0), ("walk", 1), ("run", 1), ("happy", 1), ("love", 1), ("pounce", 2),
         ("lie", 0), ("sleep", 0), ("annoyed", 0), ("stretch", 1)]
SCALE, GAP = 4, 4


def main():
    anims = json.loads((SKIN / "skin.json").read_text())["animations"]
    frames = [Image.open(SKIN / anims[name]["frames"][i]).convert("RGBA") for name, i in POSES]
    w = sum(f.width + GAP for f in frames) - GAP
    out = Image.new("RGBA", (w, 32), (0, 0, 0, 0))
    x = 0
    for f in frames:
        out.alpha_composite(f, (x, 0))
        x += f.width + GAP
    out = out.resize((out.width * SCALE, out.height * SCALE), Image.Resampling.NEAREST)
    target = ROOT / "docs" / "preview.png"
    out.save(target)
    print("wrote", target, out.size)


if __name__ == "__main__":
    main()
