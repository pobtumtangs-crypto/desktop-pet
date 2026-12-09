"""The online-play art: every bundled animal has every animation the protocol can name,
and the shared world props exist as separate, clean, transparent PNGs."""

from pathlib import Path

import pytest
from PIL import Image

from tigerpet.pet import FALLBACK_ANIMATION
from tigerpet.skin import available_skins, load_manifest, skin_dir_for
from tigerpet_net.protocol import ANIMATIONS

WORLD = Path(__file__).resolve().parents[1] / "src" / "tigerpet" / "assets" / "world"
ONLINE_ONLY = ("wave", "cuddle", "headbump", "groom", "dance", "playfight", "nuzzle",
               "portal_in", "portal_out", "celebrate")
PROPS = ("fish", "gift_box", "portal_0", "heart", "star", "note", "yarn", "flower")
GAME_ONLY = ("ball", "rope", "chest", "bush", "box", "barrel", "hurdle", "goal", "flag", "marker")


@pytest.mark.parametrize("skin_id", [s for s, _ in available_skins()])
def test_every_bundled_animal_has_every_protocol_animation(skin_id):
    skin = load_manifest(skin_dir_for(skin_id))
    assert set(ANIMATIONS) <= set(skin.animations), set(ANIMATIONS) - set(skin.animations)
    for name in ONLINE_ONLY:
        anim = skin.animations[name]
        assert len(anim.frames) >= 2 and len(anim.durations_ms) == len(anim.frames)
        for path in anim.frames:
            img = Image.open(path)
            assert img.size == (32, 32) and img.mode == "RGBA"
            alpha = img.getchannel("A")
            assert alpha.getbbox() is not None, path                    # not blank
            assert set(alpha.tobytes()) <= {0, 255}, path               # hard pixel edges, no blur


def test_fallback_animations_are_real_animations():
    assert set(FALLBACK_ANIMATION) == set(ONLINE_ONLY)
    classic = set(ANIMATIONS) - set(ONLINE_ONLY)
    assert set(FALLBACK_ANIMATION.values()) <= classic


@pytest.mark.parametrize("name", PROPS)
def test_world_props_are_separate_transparent_pngs(name):
    path = WORLD / f"{name}.png"
    assert path.is_file(), path
    img = Image.open(path)
    assert img.mode == "RGBA" and 4 <= img.width <= 40 and 4 <= img.height <= 40
    assert img.getchannel("A").getbbox() is not None
    assert img.getpixel((0, 0))[3] in (0, 255)


def test_portal_has_six_frames_that_differ():
    frames = [Image.open(WORLD / f"portal_{i}.png").tobytes() for i in range(6)]
    assert len(set(frames)) == 6


def test_outline_colour_is_shared_between_animals_and_world_props():
    outline = (40, 36, 44, 255)
    tiger = Image.open(sorted(skin_dir_for("white_tiger").glob("idle/*.png"))[0]).convert("RGBA")
    gift = Image.open(WORLD / "gift_box.png").convert("RGBA")
    colours = lambda im: {c for _, c in im.getcolors(maxcolors=1000)}  # noqa: E731
    assert outline in colours(tiger) and outline in colours(gift)


def test_minigame_art_is_gone():
    for name in GAME_ONLY:
        assert not (WORLD / f"{name}.png").exists(), name
    for skin_id, _ in available_skins():
        anims = load_manifest(skin_dir_for(skin_id)).animations
        for name in ("kick", "pull", "carry"):
            assert name not in anims, (skin_id, name)


@pytest.mark.parametrize("skin_id", [s for s, _ in available_skins()])
def test_nuzzle_is_four_different_frames_standing_on_the_shared_foot_line(skin_id):
    skin = load_manifest(skin_dir_for(skin_id))
    anim = skin.animations["nuzzle"]
    assert len(anim.frames) == 4 and anim.loop
    images = [Image.open(p).convert("RGBA") for p in anim.frames]
    assert len({im.tobytes() for im in images}) == 4                    # the head really moves
    for im in images:
        rows = [y for y in range(32) if any(im.getpixel((x, y))[3] for x in range(32))]
        assert max(rows) == skin.anchor[1] - 1                         # feet stay on the floor
