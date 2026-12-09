"""Make app icons (PNG / ICO / ICNS) from the tiger's face sprite."""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKIN = ROOT / "src" / "tigerpet" / "assets" / "skins" / "white_tiger"
OUT = ROOT / "packaging" / "icons"


def face() -> Image.Image:
    frame = Image.open(SKIN / "idle" / "00.png").convert("RGBA")
    crop = frame.crop((6, 7, 25, 22))  # ears to chin
    side = max(crop.size) + 2
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    return square


def scaled(img: Image.Image, size: int) -> Image.Image:
    k = max(1, size // img.width)
    big = img.resize((img.width * k, img.height * k), Image.NEAREST)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(big, ((size - big.width) // 2, (size - big.height) // 2))
    return canvas


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    f = face()
    sizes = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
    imgs = {s: scaled(f, s) for s in sizes}
    imgs[256].save(OUT / "tigerpet.png")
    imgs[256].save(OUT / "tigerpet.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    imgs[1024].save(OUT / "tigerpet.icns")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
