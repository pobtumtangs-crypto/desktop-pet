import json
import shutil

import pytest
from PIL import Image

from tigerpet.skin import (DEFAULT_SKIN, REQUIRED_ANIMATIONS, REQUIRED_EFFECTS, SkinError,
                           available_skins, default_skin_dir, load_manifest, skin_dir_for,
                           skins_root)
from conftest import ROOT

ANIMALS = {"white_tiger", "bunny", "red_fox", "grey_wolf", "capybara"}


@pytest.fixture(scope="module", params=sorted(ANIMALS))
def skin(request):
    """Every bundled animal must pass the same checks as the tiger."""
    return load_manifest(skin_dir_for(request.param))

GROUNDED = {"idle", "blink", "look", "walk", "sit", "lie", "sleep", "wake", "annoyed",
            "stretch", "yawn", "scratch", "love", "confused", "alert", "think", "land", "play"}


def test_bundled_skin_has_everything(skin):
    for name in REQUIRED_ANIMATIONS:
        assert skin.has(name), name
    for name in REQUIRED_EFFECTS:
        assert name in skin.effects
    assert "ball" in skin.props
    assert skin.frame_size == (32, 32)
    assert skin.anchor == (16, 30)
    assert skin.facing == "left"


def test_frames_are_clean_32px_rgba(skin):
    palette = set()
    for anim in skin.animations.values():
        assert len(anim.frames) == len(anim.durations_ms)
        for path in anim.frames:
            im = Image.open(path)
            assert im.size == (32, 32) and im.mode == "RGBA", path
            for r, g, b, a in (im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()):
                assert a in (0, 255), f"soft alpha in {path}"
                if a:
                    palette.add((r, g, b))
    # each animal uses one small strict palette (the starter frames had ~3,500 colours);
    # the capybara's yuzu adds a leaf and two citrus shades
    assert len(palette) <= 16, palette


def test_feet_rest_on_the_anchor_line(skin):
    """Every grounded animation must start with its feet on row 29 (anchor y=30)."""
    for name in GROUNDED:
        im = Image.open(skin.animations[name].frames[0])
        rows = [y for y in range(32) if any(im.getpixel((x, y))[3] for x in range(32))]
        assert max(rows) == skin.anchor[1] - 1, name


def test_no_stray_pixels(skin):
    for anim in skin.animations.values():
        for path in anim.frames:
            im = Image.open(path)
            for y in range(32):
                for x in range(32):
                    if not im.getpixel((x, y))[3]:
                        continue
                    nbrs = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
                    assert any(0 <= a < 32 and 0 <= b < 32 and im.getpixel((a, b))[3]
                               for a, b in nbrs), f"isolated pixel {x},{y} in {path}"


def test_distinct_poses_for_previously_reused_states(skin):
    """Drag/fall/land/stretch/annoyed must not reuse the idle pose any more."""
    idle = Image.open(skin.animations["idle"].frames[0]).tobytes()
    for name in ("drag", "fall", "land", "stretch", "annoyed"):
        first = Image.open(skin.animations[name].frames[0]).tobytes()
        assert first != idle, name


def test_all_animals_are_bundled_and_listed():
    listed = available_skins()
    assert {i for i, _ in listed} == ANIMALS
    assert listed[0] == (DEFAULT_SKIN, "White Tiger")  # the default comes first
    names = dict(listed)
    assert names["capybara"] == "Capybara" and names["red_fox"] == "Red Fox"
    for skin_id in ANIMALS:
        m = load_manifest(skin_dir_for(skin_id))
        assert m.id == skin_id
        assert set(m.animations) == set(load_manifest(default_skin_dir()).animations)


def test_animals_look_different():
    idles = {i: Image.open(load_manifest(skin_dir_for(i)).animations["idle"].frames[0]).tobytes()
             for i in ANIMALS}
    assert len(set(idles.values())) == len(ANIMALS)


def test_skin_dir_for_refuses_unknown_or_unsafe_ids(tmp_path):
    assert skin_dir_for("bunny") == skins_root() / "bunny"
    for bad in ("../white_tiger", "nope", "", None, "Bunny", "a/b"):
        assert skin_dir_for(bad) == default_skin_dir(), bad


def test_available_skins_skips_broken_folders(tmp_path):
    shutil.copytree(skin_dir_for("bunny"), tmp_path / "bunny")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "skin.json").write_text("{not json")
    (tmp_path / "Bad Name").mkdir()
    assert [i for i, _ in available_skins(tmp_path)] == ["bunny"]


def test_starter_pack_still_loads_with_schema_1():
    """Future/legacy skins in the old single-duration format are accepted."""
    pack = ROOT / "assets_source" / "tigerpet_reference_pack"
    m = load_manifest(pack)
    assert m.animations["walk"].durations_ms == (180, 180, 180, 180)
    assert m.effects == {}


def _copy_skin(tmp_path):
    dst = tmp_path / "skin"
    shutil.copytree(default_skin_dir(), dst)
    return dst


def _edit(dst, fn):
    data = json.loads((dst / "skin.json").read_text())
    fn(data)
    (dst / "skin.json").write_text(json.dumps(data))


def test_rejects_missing_animation(tmp_path):
    dst = _copy_skin(tmp_path)
    _edit(dst, lambda d: d["animations"].pop("drag"))
    with pytest.raises(SkinError, match="drag"):
        load_manifest(dst)


def test_rejects_mismatched_durations(tmp_path):
    dst = _copy_skin(tmp_path)
    _edit(dst, lambda d: d["animations"]["idle"].update(durations_ms=[100]))
    with pytest.raises(SkinError, match="durations"):
        load_manifest(dst)


def test_rejects_missing_file_and_path_escape(tmp_path):
    dst = _copy_skin(tmp_path)
    _edit(dst, lambda d: d["animations"]["idle"]["frames"].__setitem__(0, "nope.png"))
    with pytest.raises(SkinError, match="missing"):
        load_manifest(dst)
    _edit(dst, lambda d: d["animations"]["idle"]["frames"].__setitem__(0, "../../etc/passwd"))
    with pytest.raises(SkinError, match="escapes"):
        load_manifest(dst)


def test_rejects_garbage(tmp_path):
    (tmp_path / "skin.json").write_text("{not json")
    with pytest.raises(SkinError):
        load_manifest(tmp_path)
    with pytest.raises(SkinError):
        load_manifest(tmp_path / "missing")


def test_durations_are_clamped(tmp_path):
    dst = _copy_skin(tmp_path)
    _edit(dst, lambda d: d["animations"]["blink"].update(durations_ms=[1, 5, 999999]))
    m = load_manifest(dst)
    assert m.animations["blink"].durations_ms == (20, 20, 10000)


def test_generator_is_reproducible(tmp_path, monkeypatch):
    """Re-running tools/build_sprites.py produces byte-identical frames."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_sprites", ROOT / "tools" / "build_sprites.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "SKINS", tmp_path / "skins")
    monkeypatch.setattr(mod, "SHEETS", tmp_path / "sheets")
    assert mod.main() == 0
    built = sorted((tmp_path / "skins").rglob("*"))
    assert {p.name for p in (tmp_path / "skins").iterdir()} == ANIMALS
    bundled = skins_root()
    for f in built:
        if f.is_dir():
            continue
        rel = f.relative_to(tmp_path / "skins")
        assert (bundled / rel).exists(), f"{rel} is not committed"
        assert f.read_bytes() == (bundled / rel).read_bytes() or \
            Image.open(f).tobytes() == Image.open(bundled / rel).tobytes(), rel
    # and nothing stale is left in the bundled folders
    for f in bundled.rglob("*"):
        if f.is_file():
            assert (tmp_path / "skins" / f.relative_to(bundled)).exists(), f"stale {f}"
