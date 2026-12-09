# Asset provenance

Everything TigerPet shows on screen is listed here, with where it came from.

## What ships with the app

| Asset | Location | Origin |
| --- | --- | --- |
| 83 tiger frames (25 animations), 32 x 32 RGBA PNG | `src/tigerpet/assets/skins/white_tiger/<animation>/` | Drawn for this project as pixel data in [`tools/build_sprites.py`](tools/build_sprites.py) |
| 11 effect sprites (hearts, Zs, `!`, `?`, `...`, anger mark, sparkle, note, dust) | `.../white_tiger/effects/` | Same generator |
| 4 yarn-ball frames | `.../white_tiger/props/` | Same generator |
| `skin.json` manifest (schema 2) | `.../white_tiger/skin.json` | Same generator |
| App icons (`.png`, `.ico`, `.icns`) | `packaging/icons/` | Cropped from the first idle frame by [`tools/make_icons.py`](tools/make_icons.py) |
| Tray icon | made at runtime | Cropped from the first idle frame (`SpriteBank.tray_icon_image`) |
| `docs/preview.png`, `docs/sprite_sheet.png` | `docs/` | Rendered from the shipped frames by `tools/make_preview.py` and `tools/build_sprites.py` |

No fonts, sounds, photos or third-party art are bundled. All UI text uses the
system's own font through Qt.

To regenerate every frame, the manifest and the contact sheet:

```bash
python tools/build_sprites.py
```

The output is deterministic; `tests/test_skin.py::test_generator_is_reproducible`
checks that the committed PNGs match it.

## How the art was made

The project owner supplied a design pack (`tigerpet_new_design_pack.zip`),
kept unchanged in [`assets_source/tigerpet_reference_pack/`](assets_source/tigerpet_reference_pack/):

- `approved_reference.jpg`: the official visual reference. Chunky white tiger,
  square oversized head, tiny black eyes, grey stripes, pink ears and cheeks,
  short legs, curled tail.
- 63 starter frames across 25 states plus a schema-1 `skin.json`. The pack
  itself calls them "reference-derived starter sprites … not a verified
  production animation set".

The starter frames had stray pixels, uneven scale and foot lines, reused poses
for several states, and props baked into the tiger. Instead of patching each
PNG, the character was redrawn as data:

1. A master head (17 x 13 px) was drawn by hand, matching the reference's
   proportions and features. The reference's own pixel grid is irregular, so it
   could not be traced automatically.
2. Bodies, legs, tails and stripes are built from a few shape helpers. Every
   pose (sitting, side-on walking and galloping, lying, crouching, leaping,
   falling, dangling, landing, stretching, grooming) shares the same head,
   palette and scale.
3. Every frame stands on the same ground row (y = 29, anchor `[16, 30]`). The
   art faces left and is mirrored in code. Only 11 opaque colours are used,
   and alpha is either 0 or 255.
4. Effects and the ball are separate sprites, never part of a tiger frame.

The automated checks in `tests/test_skin.py` cover palette size, binary alpha,
the shared foot line, absence of stray pixels, and that each animation has
distinct frames where it should.

## Rights

The design pack does not say who made `approved_reference.jpg` or under what
licence. The frames in this repository are new pixel art drawn to match that
reference's character design, so the rights to the design belong to whoever
owns the reference. **Confirm the reference's origin and rights before
distributing TigerPet publicly**, and choose a licence for the project (none is
set yet; see the README).
