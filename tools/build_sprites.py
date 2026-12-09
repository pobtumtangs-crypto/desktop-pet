"""Build the TigerPet skins (white tiger, bunny, red fox, grey wolf, capybara)
from hand-placed pixel parts.

Why a generator?
    The supplied starter frames (assets_source/tigerpet_reference_pack) were
    automatically downsampled from approved_reference.jpg. Every pose was
    stretched to fill the 32 px frame, so the tiger's scale changed from pose
    to pose, the colours were blurred into ~3,500 shades, and several states
    reused unrelated poses. This script redraws every frame on a strict
    palette from ONE master head and a small set of bodies, legs and tails,
    so proportions, outline weight and the foot line are identical in every
    frame. The master head was traced by hand from approved_reference.jpg.

    Other animals are a Species: their own head, ears, tail, markings and
    colours on the same shared bodies and poses.

Run:
    python tools/build_sprites.py            # every skin + contact sheets
    python tools/build_sprites.py bunny      # only the listed skin ids

Output:
    src/tigerpet/assets/skins/<id>/          frames, effects, props, skin.json
    docs/sprites/<id>.png                    contact sheet for review

Coordinates: every frame is 32x32. The ground is the boundary under row 29
(manifest anchor [16, 30]). Frames face LEFT; the app mirrors them for right.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SKINS = ROOT / "src" / "tigerpet" / "assets" / "skins"
SHEETS = ROOT / "docs" / "sprites"

SIZE = 32
GROUND = 29  # last opaque row of a standing pose

# Strict palette. One letter per colour keeps the ASCII art readable.
PALETTE = {
    "O": (40, 36, 44, 255),     # outline
    "W": (255, 255, 255, 255),  # fur
    "S": (226, 226, 234, 255),  # fur shade (underside, far legs)
    "G": (158, 158, 170, 255),  # stripe
    "g": (200, 200, 210, 255),  # light stripe
    "P": (246, 166, 180, 255),  # inner ear
    "C": (252, 186, 198, 255),  # cheek
    "E": (26, 24, 30, 255),     # eye
    "M": (88, 60, 70, 255),     # mouth line
    "R": (214, 84, 98, 255),    # open mouth
    "T": (255, 150, 166, 255),  # tongue
    # effect colours (never used on the tiger)
    "h": (236, 72, 96, 255),    # heart red
    "H": (255, 150, 170, 255),  # heart highlight
    "y": (255, 204, 64, 255),   # sparkle yellow
    "Y": (255, 240, 170, 255),  # sparkle light
    "b": (90, 120, 200, 255),   # z / note blue
    "B": (150, 175, 235, 255),  # light blue
    "w": (255, 255, 255, 255),  # bubble white
    "r": (210, 60, 64, 255),    # ball red
    "q": (150, 30, 40, 255),    # ball dark
    "k": (255, 130, 120, 255),  # ball light
    "d": (190, 190, 196, 200),  # dust (semi transparent)
    "D": (220, 220, 226, 160),  # dust light
    "a": (230, 60, 60, 255),    # anger red
    # extra body letters other species use (the tiger never does)
    "L": (255, 250, 242, 255),  # light fur: muzzle, chest, tail tip
    "K": (70, 50, 46, 255),     # dark fur: ear tips, socks
    "V": (110, 114, 128, 255),  # back marking (wolf saddle)
    "X": (255, 250, 242, 255),  # tail tip
    "N": (60, 44, 40, 255),     # nose
    "F": (110, 170, 80, 255),   # leaf green (the capybara's yuzu)
    # world art only (props shared by every animal)
    "u": (236, 188, 70, 255),   # gold
    "U": (168, 116, 44, 255),   # dark gold
    "n": (196, 148, 98, 255),   # wood
    "m": (136, 94, 60, 255),    # dark wood
    "j": (104, 184, 100, 255),  # leaf
    "J": (58, 128, 70, 255),    # dark leaf
    "p": (160, 112, 240, 255),  # portal violet
    "Q": (96, 62, 196, 255),    # portal deep violet
    "z": (206, 178, 255, 255),  # portal light
    "e": (240, 96, 140, 255),   # ribbon pink
    "i": (126, 204, 244, 255),  # fish light blue
    "I": (70, 142, 204, 255),   # fish dark blue
    "x": (60, 60, 70, 255),     # ball patch
    "A": (250, 250, 252, 255),  # bright white
    "c": (190, 220, 150, 255),  # pale green
}

# ---------------------------------------------------------------------------
# Small canvas helper
# ---------------------------------------------------------------------------


class Canvas:
    """A grid of palette letters. '.' means transparent."""

    def __init__(self, w: int = SIZE, h: int = SIZE):
        self.w, self.h = w, h
        self.px = [["."] * w for _ in range(h)]

    def put(self, x: int, y: int, c: str) -> None:
        if 0 <= x < self.w and 0 <= y < self.h and c != ".":
            self.px[y][x] = c

    def get(self, x: int, y: int) -> str:
        if 0 <= x < self.w and 0 <= y < self.h:
            return self.px[y][x]
        return "."

    def paste(self, art: list[str], x: int, y: int, flip: bool = False) -> None:
        for j, row in enumerate(art):
            if flip:
                row = row[::-1]
            for i, c in enumerate(row):
                self.put(x + i, y + j, c)

    def box(self, x0, y0, x1, y1, fill="W", outline="O", round_corners=True):
        """Filled rectangle with a 1 px outline (inclusive coordinates)."""
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                edge = x in (x0, x1) or y in (y0, y1)
                corner = x in (x0, x1) and y in (y0, y1)
                if corner and round_corners:
                    continue
                self.put(x, y, outline if edge else fill)
        if round_corners:  # close the rounded corners diagonally
            for cx, cy, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                self.put(cx + dx, cy + dy, outline if (x1 - x0 > 2 and y1 - y0 > 2) else fill)

    def shift(self, dx: int, dy: int) -> "Canvas":
        out = Canvas(self.w, self.h)
        for y in range(self.h):
            for x in range(self.w):
                out.put(x + dx, y + dy, self.px[y][x])
        return out

    def bbox(self):
        xs = [x for y in range(self.h) for x in range(self.w) if self.px[y][x] != "."]
        ys = [y for y in range(self.h) for x in range(self.w) if self.px[y][x] != "."]
        return min(xs), min(ys), max(xs), max(ys)

    def image(self) -> Image.Image:
        img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        for y in range(self.h):
            for x in range(self.w):
                c = self.px[y][x]
                if c != ".":
                    img.putpixel((x, y), SP.colour(c))
        return img


# ---------------------------------------------------------------------------
# Master head (17 x 13) traced from approved_reference.jpg
#   * square, oversized, ears with pink inner squares
#   * crown stripes, side stripes on the far cheek
#   * face sits one pixel left of centre (the slight 3/4 look of the reference)
# Feature positions: eyes x=4 and x=10 (rows 7-8), mouth (7, 10),
# cheeks row 9 at x=2..3 and x=11..12.
# ---------------------------------------------------------------------------

HEAD = [
    ".OOOO.......OOOO.",
    "OWWWWO.....OWWWWO",
    "OWPPWWOOOOOWWPPWO",
    "OWPPWWGWGWWWWPPWO",
    "OWWWWWWGWWWWWWWWO",
    "OGWWWWWWWWWWWWGGO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWGGO",
    "OGWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWGGO",
    ".OSWWWWWWWWWWWSO.",
    "..OOOOOOOOOOOOO..",
]
HEAD_W, HEAD_H = 17, 13

# Eye shapes: list of (dx, dy) offsets from each eye's home pixel (row 7).
EYES = {
    "open": [(0, 0), (0, 1)],
    "closed": [(-1, 1), (0, 1), (1, 1)],
    "happy": [(-1, 1), (0, 0), (1, 1)],          # ^ ^
    "wide": [(0, -1), (0, 0), (0, 1)],
    "left": [(-1, 0), (-1, 1)],
    "right": [(1, 0), (1, 1)],
    "up": [(0, -1), (0, 0)],
    "half": [(0, 1), (-1, 1)],                    # sleepy / content
    "down": [(0, 1), (0, 2)],
}


def head(eyes="open", mouth="small", neck=False, cheeks="normal", ears="up",
         brows=None, right_eye=None) -> Canvas:
    """Return the head canvas (17x13) with the requested expression."""
    c = Canvas(HEAD_W, HEAD_H)
    c.paste(SP.head, 0, 0)
    if ears in SP.ear_rows:  # e.g. annoyed: ears folded out to the sides
        rows = SP.ear_rows[ears]
        for y in range(4):
            for x in range(HEAD_W):
                c.px[y][x] = "."
        c.paste(rows, 0, 5 - len(rows))  # the last row lands on head row 4
    # parts drawn outside the 17 x 13 head box (a bunny's long ears)
    c.overlays = SP.ear_overlays.get(ears, SP.ear_overlays.get("up", []))
    # eyes
    for side, home_x in zip("lr", SP.eye_x):
        shape = eyes if (side == "l" or right_eye is None) else right_eye
        if shape == "squint":
            pts = [(-1, -1), (0, 0), (-1, 1)] if side == "l" else [(1, -1), (0, 0), (1, 1)]
        else:
            pts = SP.eyes.get(shape, EYES[shape])
        for dx, dy in pts:
            c.put(home_x + dx, SP.eye_row + dy, "E")
    b = SP.eye_row - 7  # brows follow the eyes
    if brows == "angry":
        c.put(3, 5 + b, "E"); c.put(4, 6 + b, "E"); c.put(5, 6 + b, "E")
        c.put(11, 5 + b, "E"); c.put(10, 6 + b, "E"); c.put(9, 6 + b, "E")
    elif brows == "worried":
        c.put(3, 6 + b, "E"); c.put(4, 5 + b, "E")
        c.put(11, 6 + b, "E"); c.put(10, 5 + b, "E")
    # cheeks
    if cheeks != "none":
        for x in (2, 3, 11, 12):
            c.put(x, 9, "C")
        if cheeks == "blush":
            for x in (1, 13):
                c.put(x, 9, "C")
            c.put(2, 10, "C"); c.put(12, 10, "C")
    # mouth
    if mouth == "small":
        c.put(7, 10, "M")
    elif mouth == "open":
        c.put(7, 10, "R"); c.put(6, 10, "M"); c.put(8, 10, "M")
    elif mouth == "smile":
        c.put(6, 10, "M"); c.put(8, 10, "M"); c.put(7, 11, "M")
    elif mouth == "yawn":
        c.paste(["MRM", "RRR", "MTM"], 6, 9)
    elif mouth == "frown":
        c.put(6, 11, "M"); c.put(7, 10, "M"); c.put(8, 11, "M")
    elif mouth == "o":
        c.paste(["M", "R"], 7, 10)
    elif mouth == "tongue":
        c.put(7, 10, "M"); c.put(7, 11, "T")
    if neck:  # open the chin so the head merges into a front-facing body
        for x in range(4, 13):
            c.put(x, 12, SP.neck_fill)
    return c


# ---------------------------------------------------------------------------
# Shape helpers: draw a filled shape into a mask, then outline its border.
# This keeps a uniform 1 px outline on sloped bodies and angled limbs.
# ---------------------------------------------------------------------------


def _stamp(c: Canvas, mask: Image.Image, fill: str, shade_rows: int = 1) -> None:
    m = mask.load()
    inside = lambda x, y: 0 <= x < c.w and 0 <= y < c.h and m[x, y]
    for y in range(c.h):
        for x in range(c.w):
            if not m[x, y]:
                continue
            border = not all(inside(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
            if border:
                c.put(x, y, "O")
            elif shade_rows and not all(inside(x, y + k) for k in range(1, shade_rows + 2)):
                c.put(x, y, "S" if fill == "W" else fill)  # soft underside
            else:
                c.put(x, y, fill)


def blob_poly(c: Canvas, pts, fill="W", shade=1) -> None:
    mask = Image.new("1", (c.w, c.h), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=1, outline=1)
    _stamp(c, mask, fill, shade)


def blob_ellipse(c: Canvas, box, fill="W", shade=1) -> None:
    mask = Image.new("1", (c.w, c.h), 0)
    ImageDraw.Draw(mask).ellipse(box, fill=1, outline=1)
    _stamp(c, mask, fill, shade)


def limb(c: Canvas, p0, p1, width=4, far=False) -> None:
    """A leg drawn as a thick line from hip p0 to paw p1 (paw gets shaded)."""
    mask = Image.new("1", (c.w, c.h), 0)
    d = ImageDraw.Draw(mask)
    d.line([p0, p1], fill=1, width=width)
    r = width / 2 - 0.5
    d.ellipse((p1[0] - r, p1[1] - r, p1[0] + r, p1[1] + r), fill=1)
    if SP.sock:  # dark socks on the lower leg
        legc = Canvas(c.w, c.h)
        _stamp(legc, mask, "S" if far else "W", 1)
        for y in range(c.h):
            for x in range(c.w):
                ch = legc.px[y][x]
                if ch in "WS" and (x - p1[0]) ** 2 + (y - p1[1]) ** 2 <= 9:
                    ch = SP.sock
                c.put(x, y, ch)
        return
    _stamp(c, mask, "S" if far else "W", 1)


def stripes(c: Canvas, xs, y, length=2) -> None:
    """Little tiger stripes: a 2 px bar with a lighter tail."""
    for sx in xs:
        c.put(sx, y, "G"); c.put(sx + 1, y, "G")
        for k in range(1, length):
            c.put(sx, y + k, "G" if k < length - 1 else "g")


def paws(art: list[str]) -> list[str]:
    """Front-paw art, in sock colour for animals with dark socks."""
    if not SP.sock:
        return art
    return [r.replace("W", SP.sock).replace("S", SP.sock) for r in art]


def paste_canvas(dst: Canvas, src: Canvas, x: int, y: int, flip=False) -> None:
    for j in range(src.h):
        for i in range(src.w):
            ch = src.px[j][src.w - 1 - i if flip else i]
            dst.put(x + i, y + j, ch)
    for dx, dy, art in getattr(src, "overlays", []):  # ears outside the head box
        dst.paste(art, x + dx, y + dy)


# ---------------------------------------------------------------------------
# Front-facing sitting pose (idle, blink, look, happy, ...)
# Head at (hx, hy); body hangs below it. Total 23 x 22.
# ---------------------------------------------------------------------------

SIT_BODY = [
    "..OWWWWWWWWWWWO..",
    "..OgWWWWWWWWWgO..",
    "..OGgWWWWWWWgGO..",
    "..OWWWWWWWWWWWO..",
    ".OWWWWWWWWWWWWWO.",
    ".OWWOWWWOWWWOWWO.",
    ".OWWOWWWOWWWOWWO.",
    ".OSSOSSSOSSSOSSO.",
    "..OOOOOOOOOOOOO..",
]

# Tail curling up behind the right haunch (the reference silhouette):
# a 3 px stem rising diagonally to a round, banded tip.
SIT_TAIL_UP = [
    ".....OOOO.",
    "....OWWWWO",
    "....OGGGGO",
    "....OWWWWO",
    "....OGGWO.",
    "...OWWWO..",
    "..OWWGO...",
    ".OWWGO....",
    "OWWWO.....",
    "SSSO......",
    "OOO.......",
]
SIT_TAIL_LEFT = [  # tip leaning left (sway)
    "....OOOO..",
    "...OWWWWO.",
    "...OGGGGO.",
    "...OWWWWO.",
    "....OGGWO.",
    "...OWWWO..",
    "..OWWGO...",
    ".OWWGO....",
    "OWWWO.....",
    "SSSO......",
    "OOO.......",
]
SIT_TAIL_RIGHT = [  # tip leaning right (sway)
    "......OOOO",
    ".....OWWWW",
    ".....OGGGG",
    ".....OWWWO",
    "....OGGWO.",
    "...OWWWO..",
    "..OWWGO...",
    ".OWWGO....",
    "OWWWO.....",
    "SSSO......",
    "OOO.......",
]
SIT_TAIL_HIGH = [  # excited: tail straight up
    "....OOOO..",
    "...OWWWWO.",
    "...OGGGGO.",
    "...OWWWWO.",
    "...OGGGO..",
    "...OWWWO..",
    "...OGGWO..",
    "..OWWWO...",
    ".OWWGO....",
    "OSSSO.....",
    "OOOO......",
]
SIT_TAIL_LASH = [  # annoyed: tail out sideways, bristled
    "..........",
    "..........",
    "..........",
    "..........",
    "......OOOO",
    ".....OGWGW",
    "...OOWGWGO",
    ".OOWWWWOO.",
    "OWWWOOO...",
    "SSSO......",
    "OOO.......",
]
# Tail wrapped around the front paws (settled sitting).
SIT_TAIL_WRAP = [
    "........OO.",
    ".......OWWO",
    ".......OGGO",
    "......OWWO.",
    "OOOOOOOGGO.",
    "WWGGWWWWO..",
    "OOOOOOOO...",
]
SIT_TAILS = {"up": SIT_TAIL_UP, "left": SIT_TAIL_LEFT, "right": SIT_TAIL_RIGHT,
             "high": SIT_TAIL_HIGH, "lash": SIT_TAIL_LASH}


def sit_frame(eyes="open", mouth="small", tail="up", dy=0, cheeks="normal",
              ears="up", brows=None, paw=None, right_eye=None, squash=0) -> Canvas:
    """Front-facing sitting tiger. dy lifts the whole tiger (hops)."""
    c = Canvas()
    hx, hy = 7, 8 - dy + squash  # head origin; feet land on GROUND when dy == 0
    bx, by = hx, hy + 13  # body origin (body art is 17 wide like the head)
    if tail == "wrap":
        pass
    else:
        c.paste(SP.sit_tails[tail], bx + 13, by - 2)
    body = SP.sit_body if squash == 0 else SP.sit_body[:4] + SP.sit_body[4 + squash:]
    if squash:
        body = SP.sit_body[:3 - squash] + SP.sit_body[3:]
        by += 0
    c.paste(body, bx, by)
    if tail == "wrap":
        c.paste(SP.sit_wrap, bx + 6, by + len(body) - 7 + 1)
        # the wrapped tail sits in front of the feet: redraw its front segment
    paste_canvas(c, head(eyes, mouth, neck=True, cheeks=cheeks, ears=ears, brows=brows,
                         right_eye=right_eye), hx, hy)
    if paw == "up":  # raise the left front paw to the mouth (grooming)
        c.paste([".OOO.", "OWWWO", "OWPWO", "OWWWO", ".OWO.", ".OWO."], hx + 4, hy + 9)
        for y in range(by + 5, by + 8):
            c.put(bx + 6, y, "W"); c.put(bx + 7, y, "W")
        c.put(bx + 6, by + 7, "S"); c.put(bx + 7, by + 7, "S")
        c.put(bx + 6, by + 8, "O"); c.put(bx + 7, by + 8, "O")
    elif paw == "swipe":  # paw stretched out to the left (batting the ball)
        c.paste(["OOOO.", "WWWWO", "SSWWO", "OOOO."], bx - 2, by + 3)
        c.put(bx + 2, by + 4, "W"); c.put(bx + 2, by + 5, "W")
    elif paw == "down":  # paw slapping the ground in front
        c.paste([".OOOO", "OWWWO", "OSSSO", ".OOOO"], bx - 2, by + 5)
    return c


# ---------------------------------------------------------------------------
# Side poses: head (facing the viewer) on the left, body to the right.
# ---------------------------------------------------------------------------


def leg(c: Canvas, x: int, top: int, bottom: int, far=False, slant=0):
    """A stubby leg (2 px fur + outline) from row `top` down to `bottom`.

    `bottom` is the outline row under the paw. `slant` moves the paw
    sideways relative to the hip (negative = forward/left) for gallops.
    """
    fill = "S" if far else "W"
    span = max(1, bottom - top)
    for y in range(top, bottom):
        off = round(slant * (y - top) / span)
        sock = SP.sock and y >= bottom - 3
        c.put(x + off, y, "O"); c.put(x + 3 + off, y, "O")
        c.put(x + 1 + off, y, SP.sock if sock else fill); c.put(x + 2 + off, y, SP.sock if sock else fill)
    off = slant
    paw = SP.sock or "S"
    c.put(x + 1 + off, bottom - 1, paw); c.put(x + 2 + off, bottom - 1, paw)
    for dx in range(4):
        c.put(x + dx + off, bottom, "O")


def body_side(c: Canvas, x0, y0, x1, y1, stripes=True):
    c.box(x0, y0, x1, y1, "W", "O")
    for x in range(x0 + 1, x1):
        c.put(x, y1 - 1, SP.belly)
    if stripes:
        SP.marks(c, "side", x0, y0, x1, y1)


def tiger_side_stripes(c: Canvas, x0, y0, x1, y1):
    for sx in (x1 - 9, x1 - 6, x1 - 3):
        if sx > x0 + 1:
            c.put(sx, y0 + 1, "G"); c.put(sx, y0 + 2, "G"); c.put(sx + 1, y0 + 1, "G")
            c.put(sx, y0 + 3, "g")
    c.put(x1 - 1, y0 + 4, "G"); c.put(x1 - 2, y0 + 5, "G")


SIDE_TAIL_UP = [
    ".....OOOO.",
    "....OWWWWO",
    "....OGGGGO",
    "....OWWWWO",
    "....OGGWO.",
    "...OWWWO..",
    "..OWWGO...",
    ".OWWGO....",
    "OWWWO.....",
]
SIDE_TAIL_UP2 = [  # tip swung back (walk sway)
    "......OOOO",
    ".....OWWWW",
    ".....OGGGG",
    ".....OWWWO",
    "....OGGWO.",
    "...OWWWO..",
    "..OWWGO...",
    ".OWWGO....",
    "OWWWO.....",
]
SIDE_TAIL_FLAT = [  # streaming behind while running
    "..OOOOOO",
    "OOWGGWGWO",
    "WWWGGWGWO",
    "OOOOOOOO.",
]
SIDE_TAIL_DOWN = [
    "OWWO..",
    "OGGWO.",
    ".OWWO.",
    ".OGGO.",
    "..OWO.",
    "..OO..",
]


def side_frame(legs, eyes="open", mouth="small", tail="up", body_dy=0, head_dy=0,
               head_dx=0, body_len=21, body_h=7, tail_dx=0, tail_dy=0) -> Canvas:
    """Generic side-view standing/walking/running frame.

    legs: list of (x, lift, far) for each leg; lift raises the foot.
    """
    c = Canvas()
    bx0, bx1 = 6, 6 + body_len
    by1 = GROUND - 3 + body_dy          # belly line (= head chin row)
    by0 = by1 - body_h                  # back line
    hx, hy = 2 + head_dx, by1 - 12 + head_dy
    # tail behind the body
    if tail == "up":
        c.paste(SP.side_tails["up"], bx1 - 3 + tail_dx, by0 - 8 + tail_dy)
    elif tail == "up2":
        c.paste(SP.side_tails["up2"], bx1 - 3 + tail_dx, by0 - 8 + tail_dy)
    elif tail == "flat":
        c.paste(SP.side_tails["flat"], bx1 - 1 + tail_dx, by0 + tail_dy)
    elif tail == "down":
        c.paste(SP.side_tails["down"], bx1 - 1 + tail_dx, by0 + 3 + tail_dy)
    for x, lift, far, *rest in legs:  # far legs behind the body
        if far:
            leg(c, x, by1 - 1, GROUND - lift, far=True, slant=rest[0] if rest else 0)
    body_side(c, bx0, by0, bx1, by1)
    for x, lift, far, *rest in legs:  # near legs in front of the body
        if not far:
            leg(c, x, by1 - 1, GROUND - lift, slant=rest[0] if rest else 0)
    paste_canvas(c, head(eyes, mouth), hx, hy)
    return c


def standing(eyes="open", mouth="small", tail="up", dy=0):
    return side_frame([(8, 0, True), (19, 0, True), (4, 0, False), (23, 0, False)],
                      eyes, mouth, tail, body_dy=dy)


# Walk: contact / passing / contact / passing with a 1 px body bob.
# Leg tuples are (hip x, foot lift, far side?, slant).
WALK = [
    dict(legs=[(8, 0, True, 1), (18, 0, True, -1), (4, 0, False, -1), (23, 0, False, 1)], body_dy=0, tail="up"),
    dict(legs=[(7, 1, True, 0), (19, 1, True, 0), (5, 0, False, 0), (22, 0, False, 0)], body_dy=-1, tail="up2"),
    dict(legs=[(5, 0, True, -1), (21, 0, True, 1), (7, 0, False, 1), (20, 0, False, -1)], body_dy=0, tail="up"),
    dict(legs=[(7, 0, True, 0), (19, 0, True, 0), (5, 1, False, 0), (22, 1, False, 0)], body_dy=-1, tail="up2"),
]

# Run: a bounding gallop - reach, gather, reach, gather.
RUN = [
    dict(legs=[(6, 1, True, -2), (21, 1, True, 2), (4, 0, False, -3), (23, 0, False, 3)], body_dy=0, tail="flat", head_dy=0),
    dict(legs=[(9, 1, True, 2), (17, 1, True, -2), (7, 2, False, 2), (19, 2, False, -2)], body_dy=-2, tail="flat", head_dy=0),
    dict(legs=[(6, 0, True, -3), (21, 0, True, 3), (4, 1, False, -2), (23, 1, False, 2)], body_dy=0, tail="flat", head_dy=1),
    dict(legs=[(9, 2, True, 2), (17, 2, True, -2), (7, 1, False, 2), (19, 1, False, -2)], body_dy=-2, tail="flat", head_dy=0),
]


def walk_frame(i):
    f = WALK[i]
    return side_frame(f["legs"], tail=f["tail"], body_dy=f["body_dy"])


# Hop (the bunny's walk): gather, push off, fly, touch down front-first.
HOP = [
    dict(legs=[(7, 0, True, 0), (20, 0, True, 0), (5, 0, False, 0), (22, 0, False, 0)], body_dy=1, tail="up"),
    dict(legs=[(8, 1, True, -1), (20, 0, True, 2), (6, 1, False, -1), (22, 0, False, 2)], body_dy=-2, tail="up2"),
    dict(legs=[(8, 2, True, -2), (19, 3, True, 1), (6, 2, False, -2), (21, 3, False, 1)], body_dy=-4, tail="up2"),
    dict(legs=[(7, 0, True, -1), (19, 2, True, 0), (5, 0, False, -1), (21, 2, False, 0)], body_dy=-1, tail="up"),
]


def hop_frame(i):
    f = HOP[i]
    return side_frame(f["legs"], tail=f["tail"], body_dy=f["body_dy"])


def run_frame(i):
    """Bounding gallop drawn with angled limbs.

    0: reach (legs stretched fore and aft), 1: gather (legs under the body),
    2: reach in flight (paws off the ground), 3: gather variant.
    """
    c = Canvas()
    reach = i in (0, 2)
    up = {0: 0, 1: 2, 2: 1, 3: 2}[i]  # body height above the base pose
    lift = 1 if i == 2 else 0
    by0, by1 = 19 - up, 25 - up
    c.paste(SP.side_tails["flat"], 26, by0 + (0 if reach else -1))
    if reach:
        limb(c, (10, by1 - 1), (5, GROUND - 1 - lift), far=True)
        limb(c, (22, by1 - 1), (27, GROUND - 1 - lift), far=True)
    else:
        limb(c, (11, by1 - 1), (14, GROUND - 1), far=True)
        limb(c, (21, by1 - 1), (17, GROUND - 1 - (1 if i == 3 else 0)), far=True)
    c.box(7, by0, 27, by1, "W", "O")
    for x in range(8, 27):
        c.put(x, by1 - 1, SP.belly)
    SP.marks(c, "stripes", (17, 20, 23), by0 + 1, 3)
    if reach:
        limb(c, (8, by1 - 1), (2, GROUND - 1 - lift))
        limb(c, (24, by1 - 1), (29, GROUND - 2 - lift))
    else:
        limb(c, (9, by1 - 1), (11, GROUND - 1 - (1 if i == 3 else 0)))
        limb(c, (23, by1 - 1), (19, GROUND - 1))
    paste_canvas(c, head("open", "open" if reach else "small"), 2, by1 - 12 + (1 if reach else 0))
    return c


# ---------------------------------------------------------------------------
# Loaf / lying / sleeping: body low and long, paws tucked, tail around.
# ---------------------------------------------------------------------------

LOAF_TAIL = [
    "...........OOO",
    "..........OWGWO",
    "OOOOOOOOOOOWGWO",
    "WWGGWWGGWWWWWO.",
    "OOOOOOOOOOOOO..",
]


def loaf_frame(eyes="closed", mouth="small", head_drop=0, breathe=0, cheeks="normal",
               head_dx=0) -> Canvas:
    c = Canvas()
    bx0, by0, bx1 = 9, 20 - breathe, 29
    c.box(bx0, by0, bx1, GROUND, "W", "O")
    for x in range(bx0 + 1, bx1):
        c.put(x, GROUND - 1, "S")
    SP.marks(c, "loaf", by0)
    c.paste(SP.loaf_tail, 26, GROUND - 4)
    # tucked front paws peeking out under the chin
    c.paste(paws(["OWWOWWO", "OSSOSSO", "OOOOOOO"]), 4 + head_dx, GROUND - 2)
    hy = GROUND - 2 - 12 + head_drop
    paste_canvas(c, head(eyes, mouth, cheeks=cheeks, ears="rest" if eyes == "closed" else "up"),
                 2 + head_dx, hy)
    return c


def lie_up_frame(eyes="open", mouth="small", tail_flick=0) -> Canvas:
    """Lying down with head up (sphinx)."""
    c = loaf_frame(eyes, mouth, head_drop=-2)
    if tail_flick:
        c.paste(SP.lie_flick, 25, GROUND - 6)
    return c


# ---------------------------------------------------------------------------
# Action poses
# ---------------------------------------------------------------------------


def crouch_frame(eyes="open", mouth="small", butt=0, wiggle=0) -> Canvas:
    """Low crouch with the rear raised: pounce wind-up and landing."""
    c = Canvas()
    tail = SP.side_tails["up"] if wiggle == 0 else SP.side_tails["up2"]
    c.paste(tail, 23 + wiggle, 9 - butt)
    blob_ellipse(c, (19, 20 - butt, 27, GROUND), "S")             # far haunch
    blob_poly(c, [(10, 21), (18, 19 - butt), (26, 16 - butt), (30, 18 - butt),
                  (30, 25), (27, GROUND), (10, GROUND)])            # body
    SP.marks(c, "stripes", (19, 22, 25), 18 - butt, 3)
    blob_ellipse(c, (23, 23 - butt, 29, GROUND))                    # near haunch (folded leg)
    c.paste(paws(["OOOOOOO", "WWWWWWO", "SSSSSSO", "OOOOOOO"]), 0, GROUND - 3)  # front paws
    paste_canvas(c, head(eyes, mouth), 2, GROUND - 14)
    return c


def leap_frame(eyes="wide", mouth="open", dy=0) -> Canvas:
    """Airborne, fully stretched: pounce / jump flight."""
    c = Canvas()
    y = 13 - dy
    c.paste(SP.side_tails["flat"], 25, y + 2)
    # hind legs stretched back
    c.paste(["OOOOO.", "SSSSWO", "OOOOOO"], 25, y + 7)
    c.box(9, y + 1, 27, y + 8, "W", "O")
    for x in range(10, 27):
        c.put(x, y + 7, SP.belly)
    SP.marks(c, "leap", y)
    c.paste(["OOOOO.", "OWWWWO", "OSSSSO", ".OOOO."], 23, y + 7)
    # front legs reaching forward
    c.paste(paws(["OOOO..", "OWWWWO", "OSSSSO", ".OOOOO"]), 1, y + 8)
    paste_canvas(c, head(eyes, mouth), 3, y - 3)
    return c


def jump_up_frame(dy=0) -> Canvas:
    """Rising: front-facing, legs tucked, arms up."""
    c = Canvas()
    hx, hy = 7, 6 - dy
    c.paste(SP.sit_tails["high"], hx + 13, hy + 11)
    c.paste(SP.sit_body[:5] + ["..OWWOWWOWWOWWO..", "...OOO.OOO.OOO..."], hx, hy + 13)
    paste_canvas(c, head("happy", "open", neck=True), hx, hy)
    return c


def fall_frame(i=0) -> Canvas:
    """Falling: front view, legs splayed out, surprised face."""
    c = Canvas()
    hx, hy = 7, 6
    c.paste(SP.sit_tails["high"] if i == 0 else SP.sit_tails["right"], hx + 13, hy + 10)
    # arms up and out
    arm_y = hy + 12 + (0 if i == 0 else 1)
    c.paste(["OOO..", "OWWO.", ".OWWO", "..OWO"], hx - 2, arm_y - 3)
    c.paste(["..OOO", ".OWWO", "OWWO.", "OWO.."], hx + 14, arm_y - 3)
    body = [
        "...OWWWWWWWWWO...",
        "...OgWWWWWWWgO...",
        "...OGgWWWWWgGO...",
        "...OWWWWWWWWWO...",
        "..OWWWWWWWWWWWO..",
        ".OWWWOOOOOOWWWO..",
        "OWWWO......OWWWO.",
        "OSSO........OSSO.",
        "OOO..........OOO.",
    ]
    c.paste(body, hx, hy + 13)
    paste_canvas(c, head("wide", "o", neck=True, brows="worried"), hx, hy)
    return c if i == 0 else c.shift(0, 0)


def dangle_frame(i=0) -> Canvas:
    """Held by the scruff: body hangs straight down, legs dangle."""
    c = Canvas()
    hx, hy = 7, 3
    sway = 0 if i == 0 else 1
    c.paste(SP.dangle_tail(sway), hx + 10 + sway, hy + 22)
    body = [
        "...OWWWWWWWWWO...",
        "....OgWWWWWgO....",
        "....OGWWWWWGO....",
        "....OWWWWWWWO....",
        "....OWWWWWWWO....",
        "....OWWWWWWWO....",
        "....OSSSSSSSO....",
        "....OOOOOOOOO....",
    ]
    c.paste(body, hx, hy + 13)
    # front paws hanging at the sides of the chest
    c.paste(["OWO", "OWO", "OSO", "OOO"], hx + 2 - sway, hy + 14)
    c.paste(["OWO", "OWO", "OSO", "OOO"], hx + 12 + sway, hy + 14)
    # hind legs dangling
    c.paste(["OWWO", "OWWO", "OSSO", "OOOO"], hx + 4 + sway, hy + 20)
    c.paste(["OWWO", "OWWO", "OSSO", "OOOO"], hx + 9 + sway, hy + 20)
    eyes, mouth = (("wide", "o") if i == 0 else ("half", "small"))
    paste_canvas(c, head(eyes, mouth, neck=True, brows="worried" if i == 0 else None, ears="dangle"),
                 hx, hy)
    return c


def land_frame(i=0) -> Canvas:
    """Landing squash: front view, wide stance, flattened."""
    c = Canvas()
    if i == 0:
        hx, hy = 7, 11
        c.paste(SP.sit_tails["right"][3:], hx + 13, hy + 11)
        body = [
            "..OWWWWWWWWWWWO..",
            ".OWgWWWWWWWWWgWO.",
            "OWWGgWWWWWWWgGWWO",
            "OWWOWWOWWOWWOWWWO",
            "OSSOSSOSSOSSOSSSO",
            ".OOOOOOOOOOOOOOO.",
        ]
        c.paste(body, hx, hy + 13)
        paste_canvas(c, head("closed", "frown", neck=True), hx, hy)
        return c
    return sit_frame("half", "small", tail="up")


def stretch_frame(i=0) -> Canvas:
    """Play-bow stretch (front low, rear high) and a hind-leg stretch."""
    if i == 2:
        c = Canvas()
        c.paste(SP.side_tails["up"], 24, 10)
        limb(c, (9, 25), (8, GROUND - 1), far=True)
        limb(c, (21, 24), (30, GROUND - 2), far=True)          # hind leg pushed back
        c.box(6, 18, 27, 26, "W", "O")
        for x in range(7, 27):
            c.put(x, 25, "S")
        SP.marks(c, "stripes", (17, 20, 23), 19, 3)
        limb(c, (6, 25), (5, GROUND - 1))
        limb(c, (24, 25), (24, GROUND - 1))
        paste_canvas(c, head("closed", "smile"), 2, 14)
        return c
    deep = 1 if i == 1 else 0
    c = Canvas()
    c.paste(SP.side_tails["up"], 22, 4 - deep)
    limb(c, (21, 18), (21, GROUND - 1), far=True)
    blob_poly(c, [(9, 22), (17, 17 - deep), (23, 12 - deep), (28, 12 - deep), (29, 16),
                  (28, 22), (18, 27), (9, GROUND)])
    SP.marks(c, "stripes", (19, 22, 25), 14 - deep, 3)
    limb(c, (25, 19), (26, GROUND - 1))
    c.paste(paws(["OOOOOOOOO", "WWWWWWWWO", "SSSSSSSSO", "OOOOOOOOO"]), 0, GROUND - 3)
    paste_canvas(c, head("closed" if i == 1 else "half", "yawn" if i == 1 else "small"),
                 2, GROUND - 13 + deep)
    return c


def nom_frame(i=0) -> Canvas:
    """Eating / sniffing: head lowered towards the ground, chewing."""
    c = crouch_frame("closed" if i else "down", "smile" if i == 1 else "small", butt=0)
    return c


# ---------------------------------------------------------------------------
# Effects and props (kept separate from the tiger)
# ---------------------------------------------------------------------------

EFFECTS = {
    "heart": [
        ".hh.hh.",
        "hHhhhhh",
        "hhhhhhh",
        ".hhhhh.",
        "..hhh..",
        "...h...",
    ],
    "heart_small": [
        "h.h",
        "hhh",
        ".h.",
    ],
    "z_small": [
        "bbb",
        "..b",
        ".b.",
        "b..",
        "bbb",
    ],
    "z_big": [
        "bbbbb",
        "...bB",
        "..bB.",
        ".bB..",
        "bB...",
        "bbbbb",
    ],
    "exclaim": [
        "aa",
        "aa",
        "aa",
        "aa",
        "..",
        "aa",
    ],
    "question": [
        ".bbb.",
        "b...b",
        "...b.",
        "..b..",
        ".....",
        "..b..",
    ],
    "dots": [
        ".OOOOOOOOO.",
        "OwwwwwwwwwO",
        "OwOwwOwwOwO",
        "OwwwwwwwwwO",
        ".OOOOOOOOO.",
        "..Ow.......".replace("w", "O"),
    ],
    "anger": [
        ".a.a.",
        "aa.aa",
        ".....",
        "aa.aa",
        ".a.a.",
    ],
    "sparkle": [
        "..y..",
        "..y..",
        "yyYyy",
        "..y..",
        "..y..",
    ],
    "note": [
        "...bbb",
        "...b.b",
        "...b..",
        ".bbb..",
        "bbbb..",
        ".bb...",
    ],
    "dust": [
        ".DdD..DdD.",
        "DddddDdddD",
        ".DDD..DDD.",
    ],
}

BALL = [  # red yarn ball, 4 rotation frames (thread lines move)
    [
        "..OOOOO..",
        ".OrrkkrO.",
        "OrqrrkkrO",
        "OrrqrrkrO",
        "OqrrqrrrO",
        "OrqrrqrrO",
        "OrrqrrqrO",
        ".OrrqrrO.",
        "..OOOOO..",
    ],
    [
        "..OOOOO..",
        ".OrkkrrO.",
        "OrrrkkrqO",
        "OrrrrrqrO",
        "OrrrrqrrO",
        "OrrrqrrrO",
        "OrrqrrrrO",
        ".OqrrrrO.",
        "..OOOOO..",
    ],
    [
        "..OOOOO..",
        ".OkkrrrO.",
        "OkkrqrrrO",
        "OkrrrqrrO",
        "OrrrrrqrO",
        "OqrrrrrqO",
        "OrqrrrrrO",
        ".OrqrrrO.",
        "..OOOOO..",
    ],
    [
        "..OOOOO..",
        ".OrkkrrO.",
        "OqrrkkrrO",
        "OrqrrrkrO",
        "OrrqrrrrO",
        "OrrrqrrrO",
        "OrrrrqrrO",
        ".OrrrrqO.",
        "..OOOOO..",
    ],
]


def art_canvas(art: list[str]) -> Canvas:
    c = Canvas(max(len(r) for r in art), len(art))
    c.paste(art, 0, 0)
    return c


# ---------------------------------------------------------------------------
# Species: what differs between animals. Every pose above draws through the
# current species (SP), so all animals share the same proportions, outline,
# foot line and animation timing; only heads, tails, markings and colours
# change.
# ---------------------------------------------------------------------------


class Species:
    def __init__(self, id, name, head, *, colours=None, ear_rows=None, ear_overlays=None,
                 sit_body=None, sit_tails=None, sit_wrap=None, side_tails=None,
                 loaf_tail=None, lie_flick=None, dangle_tail=None, marks=None,
                 neck_fill="W", belly="S", sock=None, walk="walk", eyes=None, eye_row=7,
                 eye_x=(4, 10)):
        self.id, self.name, self.head = id, name, head
        self.colours = colours or {}
        self.ear_rows = ear_rows or {}
        self.ear_overlays = ear_overlays or {}
        self.sit_body = sit_body
        self.sit_tails = sit_tails
        self.sit_wrap = sit_wrap
        self.side_tails = side_tails
        self.loaf_tail = loaf_tail
        self.lie_flick = lie_flick
        self.dangle_tail = dangle_tail
        self._marks = marks
        self.neck_fill, self.belly, self.sock, self.walk = neck_fill, belly, sock, walk
        self.eyes = eyes or {}
        self.eye_row, self.eye_x = eye_row, eye_x

    def colour(self, letter: str):
        return self.colours.get(letter, PALETTE[letter])

    def marks(self, c: Canvas, kind: str, *args) -> None:
        """Back markings: kind is stripes / side / loaf / leap (see callers)."""
        if self._marks:
            self._marks(c, kind, *args)


def tiger_marks(c: Canvas, kind: str, *args) -> None:
    if kind == "stripes":
        stripes(c, *args)
    elif kind == "side":
        tiger_side_stripes(c, *args)
    elif kind == "loaf":
        (by0,) = args
        for sx in (18, 21, 24, 27):
            c.put(sx, by0 + 1, "G"); c.put(sx, by0 + 2, "G"); c.put(sx - 1, by0 + 1, "G")
    elif kind == "leap":
        (y,) = args
        for sx in (18, 21, 24):
            c.put(sx, y + 2, "G"); c.put(sx, y + 3, "G"); c.put(sx + 1, y + 2, "G")


def tiger_dangle_tail(sway: int) -> list[str]:
    return [
        ".OWWO",
        ".OGGO",
        ".OWWO",
        ".OGGO",
        "..OWWO" if sway else ".OWWO",
        "..OOO" if sway else ".OOO",
    ]


TIGER = Species(
    "white_tiger", "White Tiger", HEAD,
    ear_rows={"flat": ["OOOO.........OOOO",
                       "OPPWOOOOOOOOOWPPO",
                       "OWWWWWGWGWWWWWWWO",
                       "OWWWWWWGWWWWWWWWO"]},
    sit_body=SIT_BODY, sit_tails=SIT_TAILS, sit_wrap=SIT_TAIL_WRAP,
    side_tails={"up": SIDE_TAIL_UP, "up2": SIDE_TAIL_UP2, "flat": SIDE_TAIL_FLAT,
                "down": SIDE_TAIL_DOWN},
    loaf_tail=[".OOOO.", "OWGGWO", "OWGGWO", "OSSSSO", ".OOOO."],
    lie_flick=["..OOO", ".OWGWO", "..OGO"],
    dangle_tail=tiger_dangle_tail,
    marks=tiger_marks,
)
SP = TIGER  # the species being drawn; main() switches it


def outlined(rows: list[str]) -> list[str]:
    """Turn a filled shape into art with a 1 px outline around it.

    Every non-'.' pixel on the shape's edge becomes outline 'O'; the rest
    keep their fill letter. Tails are drawn this way so their outlines are
    always closed and one pixel wide, however the shape curves.
    """
    h, w = len(rows), max(len(r) for r in rows)
    grid = [r.ljust(w, ".") for r in rows]
    inside = lambda x, y: 0 <= x < w and 0 <= y < h and grid[y][x] != "."
    out = []
    for y in range(h):
        line = ""
        for x in range(w):
            ch = grid[y][x]
            if ch == ".":
                line += "."
            elif all(inside(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                line += ch
            else:
                line += "O"
        out.append(line)
    return out


def body_with(base: list[str], cells: dict) -> list[str]:
    """Copy of body art with some pixels recoloured: {(x, y): letter}."""
    rows = [list(r) for r in base]
    for (x, y), ch in cells.items():
        if rows[y][x] not in ".O":
            rows[y][x] = ch
    return ["".join(r) for r in rows]


def plain(art: list[str]) -> list[str]:
    """Remove tiger stripes (G/g) from art, for animals without them."""
    return [r.replace("G", "W").replace("g", "W") for r in art]


def chest(base: list[str], letter="L", socks=None) -> list[str]:
    """Sitting body with a light chest and, optionally, dark front socks."""
    cells = {}
    for y in range(0, 5):
        for x in range(6, 11):
            cells[(x, y)] = letter
    for x in range(5, 10):
        cells[(x, 4)] = letter
    if socks:
        for y in (6, 7, 8):
            for x in (5, 6, 7, 9, 10, 11):
                cells[(x, y)] = socks
        for x in (2, 3, 13, 14):
            cells[(x, 8)] = socks
    return body_with(plain(base), cells)


def saddle_marks(c: Canvas, kind: str, *args) -> None:
    """A darker saddle along the back (wolf)."""
    if kind == "stripes":
        xs, y, _length = args
        x0, x1 = min(xs) - 2, max(xs) + 2
        rows = (y, y + 1)
    elif kind == "side":
        x0, y0, x1, _y1 = args
        x0, x1, rows = x1 - 12, x1 - 1, (y0 + 1, y0 + 2)
    elif kind == "loaf":
        (by0,) = args
        x0, x1, rows = 16, 27, (by0 + 1, by0 + 2)
    else:  # leap
        (y,) = args
        x0, x1, rows = 16, 26, (y + 2, y + 3)
    for yy in rows:
        for xx in range(x0, x1 + 1):
            if c.get(xx, yy) in ("W", "S"):
                c.put(xx, yy, "V")
    # soften the saddle's lower edge into the fur
    for xx in range(x0, x1 + 1, 2):
        if c.get(xx, rows[-1] + 1) == "W":
            c.put(xx, rows[-1] + 1, "V")


# ------------------------------------------------------------------ fox
FOX_HEAD = [
    ".OO...........OO.",
    "OKKO.........OKKO",
    "OKPPOOOOOOOOOPPKO",
    "OWPPPWWWWWWWPPPWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OLLWWWWWWWWWWWLLO",
    "OLLLLLWNWLLLLLLLO",
    "OLLLLLLLLLLLLLLLO",
    ".OLLLLLLLLLLLLLO.",
    "..OOOOOOOOOOOOO..",
]
# Bushy tail with a white tip (X); fill-only shapes, outlined automatically.
BRUSH_UP = outlined([
    "......XXX...",
    ".....XXXXX..",
    "....XXXXXX..",
    "....WWXXXW..",
    "...WWWWWWW..",
    "...WWWWWWW..",
    "..WWWWWWW...",
    ".WWWWWWW....",
    "WWWWWWW.....",
    "SSSSSS......",
    "SSSS........",
])
BRUSH_LEFT = outlined([
    ".....XXX....",
    "....XXXXX...",
    "...XXXXXX...",
    "...WWXXXW...",
    "...WWWWWWW..",
    "...WWWWWWW..",
    "..WWWWWWW...",
    ".WWWWWWW....",
    "WWWWWWW.....",
    "SSSSSS......",
    "SSSS........",
])
BRUSH_RIGHT = outlined([
    ".......XXX..",
    "......XXXXX.",
    ".....XXXXXX.",
    "....WWWXXXW.",
    "...WWWWWWWW.",
    "...WWWWWWW..",
    "..WWWWWWW...",
    ".WWWWWWW....",
    "WWWWWWW.....",
    "SSSSSS......",
    "SSSS........",
])
BRUSH_HIGH = outlined([
    "....XXX.....",
    "...XXXXX....",
    "...XXXXX....",
    "...WXXXW....",
    "...WWWWW....",
    "...WWWWW....",
    "..WWWWWW....",
    "..WWWWW.....",
    ".WWWWWW.....",
    "SSSSSS......",
    "SSSS........",
])
BRUSH_LASH = outlined([
    "............",
    "............",
    "............",
    "............",
    ".......XXX..",
    "....WWWXXXXX",
    "..WWWWWWXXXX",
    ".WWWWWWWWXX.",
    "WWWWWWWW....",
    "SSSSSS......",
    "SSSS........",
])
BRUSH_WRAP = outlined([
    "..........",
    ".......WW.",
    "......WWW.",
    "XXXWWWWWW.",
    "XXXXWWWW..",
    ".XXXSSS...",
    "..........",
])
BRUSH_SIDE_UP = outlined([
    ".....XXX..",
    "....XXXXX.",
    "....XXXXX.",
    "...WWXXXW.",
    "...WWWWWW.",
    "..WWWWWW..",
    ".WWWWWW...",
    "WWWWWW....",
    "WWWWW.....",
])
BRUSH_SIDE_UP2 = outlined([
    "......XXX.",
    ".....XXXXX",
    ".....XXXXX",
    "....WWXXXW",
    "...WWWWWWW",
    "..WWWWWWW.",
    ".WWWWWW...",
    "WWWWWW....",
    "WWWWW.....",
])
BRUSH_SIDE_FLAT = outlined([
    "...WWWW...",
    "WWWWWWWWXX",
    "WWWWWWWXXX",
    "WWWWWWWXXX",
    ".SSSSSSXX.",
])
BRUSH_SIDE_DOWN = outlined([
    "WWWW..",
    "WWWWW.",
    ".WWWWW",
    ".WWWWW",
    "..XXXX",
    "..XXX.",
])
BRUSH_LOAF = outlined([
    "..WWW.",
    ".WWWWW",
    "WWWWWW",
    "WWWXXX",
    "SSXXX.",
])
BRUSH_FLICK = outlined([
    "...XXX",
    "..WWXX",
    ".WWW..",
])


def brush_dangle(sway: int) -> list[str]:
    pad = "." * sway
    return outlined([pad + r for r in ["WWWW", "WWWWW", "WWWWW", "WWWWW", ".XXXX", ".XXX"]])


BRUSH = dict(
    sit_tails={"up": BRUSH_UP, "left": BRUSH_LEFT, "right": BRUSH_RIGHT, "high": BRUSH_HIGH,
               "lash": BRUSH_LASH},
    sit_wrap=BRUSH_WRAP,
    side_tails={"up": BRUSH_SIDE_UP, "up2": BRUSH_SIDE_UP2, "flat": BRUSH_SIDE_FLAT,
                "down": BRUSH_SIDE_DOWN},
    loaf_tail=BRUSH_LOAF, lie_flick=BRUSH_FLICK, dangle_tail=brush_dangle,
)

FOX = Species(
    "red_fox", "Red Fox", FOX_HEAD,
    colours={"W": (238, 136, 62, 255), "S": (210, 110, 48, 255), "G": (238, 136, 62, 255),
             "g": (238, 136, 62, 255), "L": (255, 248, 238, 255), "X": (255, 248, 238, 255),
             "K": (74, 52, 48, 255)},
    ear_rows={"flat": ["OOOO.........OOOO",
                       "OKPPOOOOOOOOOPPKO",
                       "OWWWWWWWWWWWWWWWO",
                       "OWWWWWWWWWWWWWWWO"]},
    sit_body=chest(SIT_BODY, "L", socks="K"), neck_fill="L", belly="L", sock="K", **BRUSH,
)

# ----------------------------------------------------------------- wolf
WOLF_HEAD = [
    ".O.............O.",
    "OVO...........OVO",
    "OVPO.........OPVO",
    "OVPPOOOOOOOOOPPVO",
    "OWPPPVVVVVWWPPPWO",
    "OWWWLWVVVWLWWWWWO",
    "OWWWWWWVWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OLLWWWWWWWWWWWLLO",
    "OLLLLLLNLLLLLLLLO",
    "OLLLLLLLLLLLLLLLO",
    ".OLLLLLLLLLLLLLO.",
    "..OOOOOOOOOOOOO..",
]
WOLF = Species(
    "grey_wolf", "Grey Wolf", WOLF_HEAD,
    colours={"W": (168, 174, 188, 255), "S": (140, 146, 162, 255), "G": (168, 174, 188, 255),
             "g": (168, 174, 188, 255), "L": (238, 238, 242, 255), "V": (104, 108, 124, 255),
             "X": (104, 108, 124, 255)},
    ear_rows={"flat": ["OOOO.........OOOO",
                       "OVPPOOOOOOOOOPPVO",
                       "OWWWWVVVVVWWWWWWO"]},
    ear_overlays={"up": [(-1, 9, ["OL"]), (-1, 10, [".O"]), (16, 9, ["LO"]), (16, 10, ["O."])]},
    sit_body=chest(SIT_BODY, "L"), neck_fill="L", belly="L", marks=saddle_marks, **BRUSH,
)

# ---------------------------------------------------------------- bunny
BUNNY_HEAD = [
    ".OWPWO...OWPWO...",
    ".OWPWO...OWPWO...",
    ".OWPWOOOOOWPWOOO.",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWLLPLLWWWWWWO",
    "OWWWWLLLLLWWWWWWO",
    ".OSWWWWWWWWWWWSO.",
    "..OOOOOOOOOOOOO..",
]
BUNNY_EARS_UP = [
    "..OOO.....OOO....",
    ".OWWWO...OWWWO...",
    ".OWPWO...OWPWO...",
    ".OWPWO...OWPWO...",
    ".OWPWO...OWPWO...",
    ".OWPWO...OWPWO...",
]
BUNNY_EARS_DROOP_L = ["OOO.", "OWWO", "OPWO", "OPWO", "OPWO", "OPWO", ".OWO", "..O."]
BUNNY_EARS_DROOP_R = [r[::-1] for r in BUNNY_EARS_DROOP_L]
# asleep: both ears laid back along the body
BUNNY_EARS_BACK = outlined([
    "WWWWWWWW..",
    "WPPPPPPWW.",
    "WWWWWWWWWW",
    ".WPPPPPPWW",
    ".WWWWWWWW.",
])
BUNNY_DROOP = [(-3, 2, BUNNY_EARS_DROOP_L), (16, 2, BUNNY_EARS_DROOP_R)]
PUFF = outlined(["LLL", "LLLL", "LLLL", "LLL"])


def puff_at(dx: int, dy: int, w: int = 12, h: int = 11) -> list[str]:
    """A cotton tail placed inside a tail-sized box."""
    rows = ["." * w for _ in range(h)]
    out = [list(r) for r in rows]
    for j, r in enumerate(PUFF):
        for i, ch in enumerate(r):
            if ch != "." and 0 <= dy + j < h and 0 <= dx + i < w:
                out[dy + j][dx + i] = ch
    return ["".join(r) for r in out]


BUNNY = Species(
    "bunny", "Bunny", BUNNY_HEAD,
    colours={"W": (238, 220, 194, 255), "S": (214, 194, 166, 255), "G": (238, 220, 194, 255),
             "g": (238, 220, 194, 255), "L": (255, 252, 246, 255)},
    ear_rows={"flat": ["", ".OOOOOOOOOOOOOOO.", "OWWWWWWWWWWWWWWWO", "OWWWWWWWWWWWWWWWO"],
              "dangle": ["", ".OOOOOOOOOOOOOOO.", "OWWWWWWWWWWWWWWWO", "OWWWWWWWWWWWWWWWO"],
              "rest": ["", ".OOOOOOOOOOOOOOO.", "OWWWWWWWWWWWWWWWO", "OWWWWWWWWWWWWWWWO"]},
    ear_overlays={"up": [(0, -6, BUNNY_EARS_UP)], "flat": BUNNY_DROOP, "dangle": BUNNY_DROOP,
                  "rest": [(12, 0, BUNNY_EARS_BACK)]},
    sit_body=chest(SIT_BODY, "L"),
    sit_tails={"up": puff_at(2, 6), "left": puff_at(2, 7), "right": puff_at(3, 6),
               "high": puff_at(2, 5), "lash": puff_at(3, 6)},
    sit_wrap=[],
    side_tails={"up": puff_at(2, 7, 8, 12), "up2": puff_at(2, 6, 8, 12),
                "flat": puff_at(0, 0, 6, 5), "down": puff_at(0, -2, 6, 6)},
    loaf_tail=puff_at(2, 0, 6, 5), lie_flick=puff_at(1, 2, 6, 6),
    dangle_tail=lambda sway: puff_at(sway, 0, 6, 5),
    belly="L", walk="hop",
)

# ------------------------------------------------------------- capybara
CAPY_HEAD = [
    ".................",
    "..OO.........OO..",
    ".OGGOOOOOOOOOGGO.",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWWWWWWWWWWWWWO",
    "OWWWGGGGGGGWWWWWO",
    "OWWGGNGGGNGGWWWWO",
    "OWWWWWWWWWWWWWWWO",
    ".OSWWWWWWWWWWWSO.",
    "..OOOOOOOOOOOOO..",
]
# the yuzu a relaxed capybara balances on its head
YUZU = [".OFO..", "OyyYO.", "OyyyyO", ".OOOO."]
NUB = outlined(["WWW", "SSS"])


def nub_at(dx: int, dy: int, w: int = 12, h: int = 11) -> list[str]:
    out = [["."] * w for _ in range(h)]
    for j, r in enumerate(NUB):
        for i, ch in enumerate(r):
            if ch != "." and 0 <= dy + j < h and 0 <= dx + i < w:
                out[dy + j][dx + i] = ch
    return ["".join(r) for r in out]


CAPYBARA = Species(
    "capybara", "Capybara", CAPY_HEAD,
    colours={"W": (182, 132, 88, 255), "S": (156, 110, 72, 255), "G": (146, 100, 64, 255),
             "g": (182, 132, 88, 255), "N": (56, 40, 34, 255)},
    ear_rows={"flat": ["OO.............OO", "OGGOOOOOOOOOOOGGO", "OWWWWWWWWWWWWWWWO"]},
    ear_overlays={"up": [(5, -2, YUZU)], "flat": [(5, -2, YUZU)], "dangle": [(5, -2, YUZU)]},
    eye_row=6, eye_x=(3, 11),
    # the famous unbothered capybara look: half-lidded eyes
    eyes={"open": [(-1, 1), (0, 1)], "wide": [(0, 0), (0, 1)], "left": [(-2, 1), (-1, 1)],
          "right": [(0, 1), (1, 1)], "up": [(-1, 0), (0, 0)]},
    sit_body=plain(SIT_BODY),
    sit_tails={"up": nub_at(1, 7), "left": nub_at(1, 8), "right": nub_at(2, 7),
               "high": nub_at(1, 6), "lash": nub_at(2, 7)},
    sit_wrap=[],
    side_tails={"up": nub_at(2, 8, 6, 12), "up2": nub_at(2, 7, 6, 12),
                "flat": nub_at(0, 1, 4, 4), "down": nub_at(0, 0, 4, 4)},
    loaf_tail=nub_at(1, 1, 6, 5), lie_flick=nub_at(1, 3, 6, 6),
    dangle_tail=lambda sway: nub_at(sway, 0, 6, 4),
)

SPECIES = [TIGER, BUNNY, FOX, WOLF, CAPYBARA]



# ---------------------------------------------------------------------------
# Online-play poses: built from the same species-aware pieces as everything
# above, so every animal waves, cuddles and dances in its own proportions.
# ---------------------------------------------------------------------------

GIFT_HAT = [  # a small gift box carried on the head (bow, ribbon, box)
    ".y...y.",
    "..yyy..",
    "OOOyOOO",
    "OeeyeeO",
    "OeeyeeO",
    "OOOOOOO",
]


def shrink(c: Canvas, k: float) -> Canvas:
    """Scale a pose about its feet (nearest neighbour) - the portal entry/exit squeeze."""
    out = Canvas(c.w, c.h)
    for y in range(c.h):
        for x in range(c.w):
            sx = round(16 + (x - 16) / k)
            sy = round(GROUND + (y - GROUND) / k)
            out.put(x, y, c.get(sx, sy))
    return out


def sparkle(c: Canvas, spots) -> Canvas:
    for x, y in spots:
        c.put(x, y, "Y")
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if c.get(x + dx, y + dy) == ".":
                c.put(x + dx, y + dy, "y")
    return c


def wave_frame(i: int) -> Canvas:
    """Sitting with one front paw raised high beside the head, swaying left and right."""
    c = sit_frame("happy", "open" if i % 2 == 0 else "smile", tail="right" if i % 2 == 0 else "left")
    paw = (4, 13) if i % 2 == 0 else (2, 15)       # the paw swings out and back
    limb(c, (10, 24), paw, width=4)
    return c


def carry_frame(i: int) -> Canvas:
    f = WALK[i]
    c = side_frame(f["legs"], tail=f["tail"], body_dy=f["body_dy"])
    top = c.bbox()[1]
    c.paste(GIFT_HAT, 8, top - len(GIFT_HAT) + 2)
    return c


def headbump_frame(i: int) -> Canvas:
    legs = [(8, 0, True), (19, 0, True), (4, 0, False), (23, 0, False)]
    if i == 0:
        return side_frame(legs, "open", "small", head_dx=1)
    if i == 1:
        return side_frame(legs, "squint", "small", head_dx=2, head_dy=0)
    if i == 2:
        return side_frame(legs, "happy", "open", head_dx=-2, head_dy=1)
    return side_frame(legs, "happy", "smile", head_dx=-1, head_dy=0)


def kick_frame(i: int) -> Canvas:
    legs = [(8, 0, True), (19, 0, True), (4, 0, False)]
    if i == 0:
        return side_frame(legs + [(23, 0, False)], "open", "small")
    c = side_frame(legs, "wide" if i < 3 else "happy", "small" if i == 1 else "open" if i == 2 else "smile")
    if i == 1:       # wind up: the near hind leg swings back
        limb(c, (23, 25), (29, 26))
    elif i == 2:     # strike: the leg swings forward and up
        limb(c, (21, 25), (12, 23))
    else:            # follow through
        limb(c, (22, 25), (17, 28))
    return c


# ---------------------------------------------------------------------------
# Animation table
# ---------------------------------------------------------------------------


def build_animations():
    """Return {name: (frames, durations_ms, loop, emote_anchor)}.

    emote_anchor = (x, y) in frame pixels where emotes (hearts, Z, !) spawn:
    just above-right of the head.
    """
    sit_anchor = (21, 7)
    side_anchor = (17, 12)
    A = {}
    A["idle"] = ([sit_frame(tail="up"), sit_frame(tail="right"), sit_frame(tail="up"),
                  sit_frame(tail="left")], [420, 420, 420, 420], True, sit_anchor)
    A["blink"] = ([sit_frame("half"), sit_frame("closed"), sit_frame("half")],
                  [60, 110, 60], False, sit_anchor)
    A["look"] = ([sit_frame("left"), sit_frame("left"), sit_frame("open"), sit_frame("right"),
                  sit_frame("right"), sit_frame("up"), sit_frame("open")],
                 [400, 500, 200, 400, 500, 500, 250], False, sit_anchor)
    if SP.walk == "hop":
        A["walk"] = ([hop_frame(i) for i in range(4)], [150, 110, 130, 150], True, side_anchor)
    else:
        A["walk"] = ([walk_frame(i) for i in range(4)], [170] * 4, True, side_anchor)
    A["run"] = ([run_frame(i) for i in range(4)], [90] * 4, True, side_anchor)
    A["sit"] = ([sit_frame("half", "smile", tail="up"), sit_frame("half", "smile", tail="right")],
                [900, 900], True, sit_anchor)
    A["lie"] = ([lie_up_frame("open"), lie_up_frame("half"), lie_up_frame("half", tail_flick=1),
                 lie_up_frame("open")], [1200, 900, 400, 900], True, (14, 13))
    A["sleep"] = ([loaf_frame("closed", breathe=0), loaf_frame("closed", breathe=0),
                   loaf_frame("closed", breathe=1), loaf_frame("closed", breathe=1)],
                  [700, 700, 700, 700], True, (14, 15))
    A["wake"] = ([loaf_frame("half"), lie_up_frame("open"), sit_frame("wide", "small", tail="up")],
                 [450, 450, 400], False, sit_anchor)
    A["happy"] = ([sit_frame("happy", "open", tail="high"), sit_frame("happy", "open", tail="high", dy=2),
                   sit_frame("happy", "open", tail="high", dy=1), sit_frame("happy", "smile", tail="high")],
                  [160, 160, 160, 400], False, sit_anchor)
    A["pounce"] = ([crouch_frame("open", butt=1), crouch_frame("open", butt=2, wiggle=1),
                    leap_frame("wide", "open", dy=3), leap_frame("wide", "open", dy=1),
                    crouch_frame("happy", "smile", butt=0)],
                   [260, 260, 160, 160, 300], False, side_anchor)
    A["play"] = ([sit_frame("down", "small", tail="up"), sit_frame("down", "open", tail="right", paw="swipe"),
                  sit_frame("happy", "open", tail="high", paw="down"), sit_frame("open", "small", tail="up")],
                 [250, 200, 250, 250], False, sit_anchor)
    A["eat"] = ([nom_frame(0), nom_frame(1), nom_frame(0)], [300, 300, 300], False, (14, 14))
    A["scratch"] = ([sit_frame("closed", "tongue", tail="up", paw="up"), sit_frame("closed", "small", tail="right", paw="up"),
                     sit_frame("closed", "tongue", tail="up", paw="up"), sit_frame("half", "smile", tail="up")],
                    [300, 300, 300, 300], False, sit_anchor)
    A["yawn"] = ([sit_frame("closed", "o", tail="up"), sit_frame("closed", "yawn", tail="up", dy=0),
                  sit_frame("closed", "yawn", tail="right"), sit_frame("half", "small", tail="up")],
                 [250, 700, 300, 300], False, sit_anchor)
    A["love"] = ([sit_frame("happy", "smile", tail="high", cheeks="blush"),
                  sit_frame("happy", "smile", tail="right", cheeks="blush", dy=1)],
                 [400, 400], False, sit_anchor)
    A["confused"] = ([sit_frame("open", "frown", tail="left", right_eye="half"),
                      sit_frame("left", "frown", tail="up", right_eye="half")], [500, 500], False, sit_anchor)
    A["alert"] = ([sit_frame("wide", "o", tail="high"), sit_frame("wide", "small", tail="high")],
                  [400, 400], False, sit_anchor)
    A["think"] = ([sit_frame("up", "small", tail="left"), sit_frame("up", "small", tail="up")],
                  [600, 600], False, sit_anchor)
    A["jump"] = ([land_frame(0), jump_up_frame(dy=0), leap_frame("happy", "open", dy=0)],
                 [120, 150, 200], False, sit_anchor)
    A["fall"] = ([fall_frame(0), fall_frame(1)], [140, 140], True, (21, 5))
    A["land"] = ([land_frame(0), land_frame(1)], [180, 250], False, sit_anchor)
    A["drag"] = ([dangle_frame(0), dangle_frame(1)], [300, 300], True, (21, 2))
    A["annoyed"] = ([sit_frame("squint", "frown", tail="lash", ears="flat", brows="angry"),
                     sit_frame("half", "frown", tail="lash", ears="flat", brows="angry"),
                     sit_frame("squint", "frown", tail="up", ears="flat", brows="angry")],
                    [300, 300, 400], False, sit_anchor)
    A["stretch"] = ([stretch_frame(0), stretch_frame(1), stretch_frame(1), stretch_frame(2)],
                    [400, 700, 300, 500], False, side_anchor)
    # ---- online play ----------------------------------------------------------
    A["wave"] = ([wave_frame(0), wave_frame(1), wave_frame(0), wave_frame(1), wave_frame(0),
                  sit_frame("happy", "smile", tail="up")], [170, 170, 170, 170, 170, 260], False, sit_anchor)
    A["cuddle"] = ([loaf_frame("happy", "smile", cheeks="blush", breathe=0), loaf_frame("closed", "smile", cheeks="blush", head_drop=1, breathe=1, head_dx=1),
                    loaf_frame("happy", "smile", cheeks="blush", breathe=1), loaf_frame("closed", "smile", cheeks="blush", head_drop=1, head_dx=1)],
                   [600, 600, 600, 600], True, (14, 15))
    A["headbump"] = ([headbump_frame(i) for i in range(4)], [220, 140, 180, 300], False, side_anchor)
    A["groom"] = ([sit_frame("closed", "tongue", tail="up", paw="up"), sit_frame("closed", "small", tail="right", paw="up"),
                   sit_frame("half", "tongue", tail="up", paw="up"), sit_frame("closed", "small", tail="left", paw="up")],
                  [260, 260, 260, 260], True, sit_anchor)
    A["dance"] = ([sit_frame("happy", "open", tail=t, dy=d) for t, d in
                   (("left", 0), ("high", 2), ("right", 0), ("high", 1), ("left", 2), ("right", 1))],
                  [140] * 6, True, sit_anchor)
    A["playfight"] = ([crouch_frame("wide", "open", butt=1), crouch_frame("happy", "open", butt=2, wiggle=1),
                       leap_frame("happy", "open", dy=2), crouch_frame("wide", "open", butt=1, wiggle=1)],
                      [180, 150, 150, 180], True, side_anchor)
    A["kick"] = ([kick_frame(i) for i in range(4)], [160, 130, 130, 220], False, side_anchor)
    A["pull"] = ([crouch_frame("squint", "open", butt=2), crouch_frame("squint", "small", butt=1, wiggle=1)],
                 [200, 200], True, side_anchor)
    A["carry"] = ([carry_frame(i) for i in range(4)], [170] * 4, True, side_anchor)
    A["portal_in"] = ([sparkle(shrink(sit_frame("wide", "o", tail="up"), k), sp) for k, sp in
                       ((0.3, [(12, 12)]), (0.55, [(20, 10)]), (0.8, [(10, 16)]), (1.0, []))],
                      [100, 100, 100, 160], False, sit_anchor)
    A["portal_out"] = ([sparkle(shrink(sit_frame("happy", "open", tail="high"), k), sp) for k, sp in
                        ((1.0, []), (0.8, [(10, 16)]), (0.55, [(20, 10)]), (0.3, [(12, 12)]))],
                       [160, 100, 100, 100], False, sit_anchor)
    A["celebrate"] = ([sit_frame("happy", "open", tail="high"), jump_up_frame(dy=0), jump_up_frame(dy=3),
                       jump_up_frame(dy=0), sit_frame("happy", "open", tail="high", dy=1),
                       sit_frame("happy", "smile", tail="high")], [160, 130, 150, 130, 150, 400], False, sit_anchor)
    return A


# Which animation states are fully hand-built here vs derived variations.
NOTES = {
    "eat": "Head-down nibble pose; the bowl from the starter art is now a separate prop (unused by default).",
    "scratch": "Redrawn as paw grooming; the scratching post from the starter art was removed (props stay separate).",
    "play": "Paw batting pose; the yarn ball is a separate prop window (props/ball_*.png).",
}


def validate(name: str, c: Canvas, anchor_check=True):
    """Basic sanity rules every tiger frame must follow."""
    x0, y0, x1, y1 = c.bbox()
    assert x0 >= 0 and x1 <= 31 and y0 >= 0, (name, c.bbox())
    return x0, y0, x1, y1


def clean_stray(c: Canvas) -> int:
    """Remove isolated single pixels (no 4-neighbours). Returns count."""
    removed = 0
    for y in range(c.h):
        for x in range(c.w):
            if c.px[y][x] == ".":
                continue
            if all(c.get(x + dx, y + dy) == "." for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                c.px[y][x] = "."
                removed += 1
    return removed


def build_species(sp: Species) -> int:
    """Draw one animal into SKINS/<id>. Returns the stray pixels removed."""
    global SP
    SP = sp
    out = SKINS / sp.id
    anims = build_animations()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    manifest = {
        "schema": 2,
        "id": sp.id,
        "name": sp.name,
        "author": "Ben" + (" (redrawn from approved_reference.jpg)" if sp is TIGER
                           else " (drawn in the style of approved_reference.jpg)"),
        "frame_size": [SIZE, SIZE],
        "anchor": [16, GROUND + 1],
        "facing": "left",
        "animations": {},
        "effects": {},
        "props": {},
    }
    stray_total = 0
    for name, (frames, durs, loop, emote) in anims.items():
        (out / name).mkdir()
        paths = []
        for i, fr in enumerate(frames):
            stray_total += clean_stray(fr)
            validate(f"{sp.id}/{name}/{i}", fr)
            p = f"{name}/{i:02d}.png"
            fr.image().save(out / p)
            paths.append(p)
        entry = {"frames": paths, "durations_ms": durs, "loop": loop, "emote_anchor": list(emote)}
        if name in NOTES:
            entry["note"] = NOTES[name]
        manifest["animations"][name] = entry
    (out / "effects").mkdir()
    for name, art in EFFECTS.items():
        p = f"effects/{name}.png"
        art_canvas(art).image().save(out / p)
        manifest["effects"][name] = p
    (out / "props").mkdir()
    ball_paths = []
    for i, art in enumerate(BALL):
        p = f"props/ball_{i:02d}.png"
        art_canvas(art).image().save(out / p)
        ball_paths.append(p)
    manifest["props"]["ball"] = {"frames": ball_paths, "durations_ms": [120] * len(ball_paths)}
    (out / "skin.json").write_text(json.dumps(manifest, indent=2) + "\n")
    make_sheet(manifest, out, SHEETS / f"{sp.id}.png")
    n = sum(len(a["frames"]) for a in manifest["animations"].values())
    print(f"{sp.id}: {n} frames in {len(manifest['animations'])} animations, "
          f"{len(EFFECTS)} effects, {len(BALL)} ball frames; stray pixels removed: {stray_total}")
    return stray_total




# ---------------------------------------------------------------------------
# World art: props shared by every animal (online play). One transparent PNG
# each, so any of them can be swapped without touching a skin.
# ---------------------------------------------------------------------------

WORLD_DIR = ROOT / "src" / "tigerpet" / "assets" / "world"

WORLD_ART = {
    "ball": [  # football
        "..OOOOO..",
        ".OAAAAAO.",
        "OAAxxxAAO",
        "OAxxxxxAO",
        "OAAxxxAAO",
        "OAAAxAASO",
        "OAAAAASSO",
        ".OSSSSSO.",
        "..OOOOO..",
    ],
    "gift_box": [
        "..yy.yy..",
        ".y..y..y.",
        "..yyyyy..",
        "OOOOyOOOO",
        "OeeeyeeeO",
        "OyyyyyyyO",
        "OeeeyeeeO",
        "OeeeyeeeO",
        "OOOOOOOOO",
    ],
    "star": [
        "...y...",
        "..yYy..",
        "yyyYyyy",
        ".yYYYy.",
        "..yyy..",
        ".yy.yy.",
        ".y...y.",
    ],
    "note": [
        "..bbb",
        "..bB.",
        "..b..",
        "..b..",
        ".bb..",
        "bBb..",
        "bb...",
    ],
    "fish": [
        "....OOOO....",
        "..OOiiiiO.O.",
        ".OiiEiiiiOIO",
        "OiiiiiiiiIIO",
        ".OiiiiiiiOIO",
        "..OOSiiOO.O.",
        "....OOOO....",
    ],
    "flower": [
        "..eee..",
        ".eeyee.",
        "..eee..",
        "...J...",
        ".J.J...",
        "..JJ...",
        "...J...",
        "...J...",
    ],
    "chest": [
        "..OOOOOOOOOO..",
        ".OnnnnnnnnnnO.",
        "OnnnnnnnnnnnnO",
        "OuunnnnnnnnuuO",
        "OOOOOOOyyOOOOO",
        "OnnuunnyynuunO",
        "OnnuunnUUnuunO",
        "OmmuummmmmuumO",
        "OmmuummmmmuumO",
        "OOOOOOOOOOOOOO",
    ],
    "bush": [
        "....OOOOO.....",
        "..OOJjjjJOO...",
        ".OJjjjjjjjJOO.",
        "OJjjjjjJjjjjJO",
        "OjjjJjjjjjJjjO",
        "OjjjjjjjjjjjjO",
        "OJjjjJjjjjJjjO",
        "OjjjjjjjjjjjJO",
        "OJJjjjjjJjjJJO",
        ".OJJJJJJJJJJO.",
        "..OOOOOOOOOO..",
    ],
    "box": [
        "OOOOOOOOOOOO",
        "OnnnnnnnnnnO",
        "OnmmmnnmmmnO",
        "OOOOOOOOOOOO",
        "OnnnnnnnnnnO",
        "OnnnnuuuunnO",
        "OnnnnnnnnnnO",
        "OnnnnnnnnnnO",
        "OnnnnnnnnnnO",
        "OnnnnnnnnnnO",
        "OmmmmmmmmmmO",
        "OOOOOOOOOOOO",
    ],
    "barrel": [
        "..OOOOOOO..",
        ".OnnnnnnnO.",
        "OnnnnnnnnnO",
        "OUUUUUUUUUO",
        "OnnmnnnmnnO",
        "OnnmnnnmnnO",
        "OnnmnnnmnnO",
        "OUUUUUUUUUO",
        "OnnmnnnmnnO",
        "OnnmnnnmnnO",
        "OnnnnnnnnnO",
        "OUUUUUUUUUO",
        ".OmmmmmmmO.",
        "..OOOOOOO..",
    ],
    "hurdle": [
        "OOOOOOOOOO",
        "OWrWrWrWrO",
        "OOOOOOOOOO",
        "OW......WO",
        "OS......SO",
        "OW......WO",
        "OS......SO",
        "OW......WO",
        "OOO....OOO",
    ],
    "marker": [
        "OOOOO.",
        "OaaaaO",
        "OaaaaO",
        "OOOOO.",
        "O.....",
        "O.....",
        "O.....",
        "O.....",
        "O.....",
        "OO....",
    ],
    "rope": [  # a repeating tile
        "OOOOOOOO",
        "unununun",
        "nmnmnmnm",
        "OOOOOOOO",
    ],
}


def world_goal() -> Canvas:
    c = Canvas(12, 24)
    for y in range(24):
        for x in range(12):
            if y == 0 and x < 12:
                c.put(x, y, "O" if x in (0, 11) else "A")
            elif x in (0, 1) or x == 11 and False:
                c.put(x, y, "O" if x == 0 else "A")
    for y in range(1, 23):                         # net: a diamond lattice
        for x in range(2, 12):
            if (x + y) % 3 == 0:
                c.put(x, y, "g")
    for x in range(0, 12):
        c.put(x, 23, "O")
    c.put(0, 0, "O")
    return c


def world_flag() -> Canvas:
    c = Canvas(10, 15)
    for y in range(15):
        c.put(0, y, "O")
    for y in range(6):
        for x in range(1, 9):
            c.put(x, y, "A" if (x + y) % 2 == 0 else "x")
    for x in range(1, 9):
        c.put(x, 6, "O")
    for x in range(1, 3):
        c.put(x, 14, "O")
    return c


def world_portal(frame: int, frames: int = 6) -> Canvas:
    """A swirling violet ring; the ring dashes rotate from frame to frame."""
    import math
    c = Canvas(20, 28)
    cx, cy, rx, ry = 9.5, 13.5, 8.5, 12.5
    for y in range(c.h):
        for x in range(c.w):
            d = math.hypot((x - cx) / rx, (y - cy) / ry)
            ang = math.atan2((y - cy) / ry, (x - cx) / rx)
            if d <= 0.62:
                spiral = (ang + d * 5 - frame * 2 * math.pi / frames) % (2 * math.pi)
                c.put(x, y, "z" if spiral < 0.9 else "p" if spiral < 3.0 else "Q")
            elif d <= 0.86:
                c.put(x, y, "Q" if int(d * 10) % 2 else "p")
            elif d <= 1.0:
                dash = (ang * 4 / math.pi - frame * 8 / frames) % 2
                c.put(x, y, "A" if dash < 0.7 else "z")
    return c


def build_world() -> None:
    global SP
    SP = TIGER
    if WORLD_DIR.exists():
        shutil.rmtree(WORLD_DIR)
    WORLD_DIR.mkdir(parents=True)
    items: dict[str, list[Canvas]] = {}
    for name, art in WORLD_ART.items():
        items[name] = [art_canvas(art)]
    items["yarn"] = [art_canvas(BALL[0])]
    items["heart"] = [art_canvas(EFFECTS["heart"])]
    items["goal"] = [world_goal()]
    items["flag"] = [world_flag()]
    items["portal"] = [world_portal(i) for i in range(6)]
    for name, frames in items.items():
        for i, c in enumerate(frames):
            c.image().save(WORLD_DIR / (f"{name}_{i}.png" if len(frames) > 1 else f"{name}.png"))
    # preview sheet
    scale = 6
    cell = 36 * scale // 2
    sheet = Image.new("RGBA", (9 * (30 * scale // 2 + 12), 3 * (30 * scale // 2 + 10)), (150, 172, 196, 255))
    x = y = 6
    for name, frames in items.items():
        for c in frames[:1] if name != "portal" else frames[:2]:
            im = c.image().resize((c.w * scale // 2, c.h * scale // 2), Image.NEAREST)
            if x + im.width > sheet.width - 6:
                x, y = 6, y + 30 * scale // 2 + 8
            sheet.alpha_composite(im, (x, y))
            x += im.width + 10
    sheet.crop((0, 0, sheet.width, min(sheet.height, y + 30 * scale // 2 + 10))).save(SHEETS / "world.png")
    print(f"world art: {sum(len(f) for f in items.values())} images in {len(items)} props -> {WORLD_DIR}")


def main(only=None) -> int:
    for sp in SPECIES:
        if only is None or sp.id in only:
            build_species(sp)
    if only is None or "world" in only:
        build_world()
    return 0


def make_sheet(manifest, out: Path, sheet_path: Path, scale=5):
    anims = manifest["animations"]
    maxf = max(len(a["frames"]) for a in anims.values())
    cell = SIZE * scale + 6
    label = 70
    sheet = Image.new("RGBA", (label + maxf * cell, len(anims) * cell + cell), (70, 96, 130, 255))
    d = ImageDraw.Draw(sheet)
    for r, (name, a) in enumerate(anims.items()):
        d.text((4, r * cell + 8), name, fill=(255, 255, 255, 255))
        for c, f in enumerate(a["frames"]):
            im = Image.open(out / f).resize((SIZE * scale, SIZE * scale), Image.NEAREST)
            bg = Image.new("RGBA", im.size, (150, 172, 196, 255))
            bg.alpha_composite(im)
            x, y = label + c * cell, r * cell
            sheet.paste(bg, (x, y))
            gy = y + (GROUND + 1) * scale
            d.line([(x, gy), (x + SIZE * scale - 1, gy)], fill=(255, 80, 80, 255))
    # effects row
    y = len(anims) * cell
    d.text((4, y + 8), "effects", fill=(255, 255, 255, 255))
    x = label
    for p in list(manifest["effects"].values()) + manifest["props"]["ball"]["frames"]:
        im = Image.open(out / p)
        im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
        sheet.alpha_composite(im, (x, y + 4))
        x += im.width + 8
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or None))
