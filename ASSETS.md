# Asset provenance

Everything TigerPet shows on screen is listed here, with where it came from.

## What ships with the app

| Asset | Location | Origin |
| --- | --- | --- |
| Five skins: `white_tiger`, `bunny`, `red_fox`, `grey_wolf`, `capybara`; each 83 frames (25 animations), 32 x 32 RGBA PNG | `src/tigerpet/assets/skins/<animal>/<animation>/` | Drawn for this project as pixel data in [`tools/build_sprites.py`](tools/build_sprites.py) |
| 11 effect sprites per skin (hearts, Zs, `!`, `?`, `...`, anger mark, sparkle, note, dust) | `.../<animal>/effects/` | Same generator |
| 4 yarn-ball frames per skin | `.../<animal>/props/` | Same generator |
| `skin.json` manifest (schema 2) per skin | `.../<animal>/skin.json` | Same generator |
| App icons (`.png`, `.ico`, `.icns`) | `packaging/icons/` | Cropped from the white tiger's first idle frame by [`tools/make_icons.py`](tools/make_icons.py) |
| Tray icon | made at runtime | Cropped from the chosen animal's first idle frame (`SpriteBank.tray_icon_image`) |
| `docs/preview.png`, `docs/sprites/<animal>.png` | `docs/` | Rendered from the shipped frames by `tools/make_preview.py` and `tools/build_sprites.py` |

No fonts, sounds, photos or third-party art are bundled. All UI text uses the
system's own font through Qt.

To regenerate every frame, the manifests and the contact sheets:

```bash
python tools/build_sprites.py             # all animals
python tools/build_sprites.py capybara    # just one
```

The output is deterministic; `tests/test_skin.py::test_generator_is_reproducible`
checks that the committed PNGs match it.

## How the art was made

Ben, the project owner, supplied a design pack (`tigerpet_new_design_pack.zip`),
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

### The other animals

At Ben's request, the bunny, red fox, grey wolf and capybara were drawn for
this project in the style of `approved_reference.jpg`: the same chunky square
head, tiny black eyes, pink cheeks, dark outline, short legs and 32 px scale.
They are not based on any other artwork. The generator describes each one as a
`Species`: its own head (17 x 13 px), ears (with extra ear art above the head
for the bunny's long ears), tail, markings and colours. The bodies, legs and
poses are shared, so every animal has all 25 animations on the same foot line.
Per-animal touches:

- **Bunny**: tall pink-lined ears that lie back while it sleeps and droop
  when it is annoyed or dangling, a cotton tail, and a hopping walk.
- **Red Fox**: cream muzzle, chest and tail tip, dark "socks" on its legs,
  and a big brush tail.
- **Grey Wolf**: tall pointed ears, a pale forehead blaze and brows, cheek
  ruff, a darker saddle on its back, and a brush tail.
- **Capybara**: tiny ears, a broad nose pad, sleepy half-lidded eyes, a stub
  tail, and a yuzu balanced on its head.

Each skin uses one small palette (10 to 14 opaque colours; the capybara's yuzu
adds the extra shades).

The automated checks in `tests/test_skin.py` run against every animal and
cover palette size, binary alpha, the shared foot line, absence of stray
pixels, and that each animation has distinct frames where it should.

### Playdate animations and world art

For playdates (see docs/MULTIPLAYER.md) every animal also has ten more animations: `wave`,
`cuddle`, `headbump`, `groom`, `dance`, `playfight`, `nuzzle`, `celebrate`, `portal_in` and
`portal_out`, 35 in all. `nuzzle` is the greeting: head lowered and pushed forward, eyes closed
and cheeks blushing, rubbing up and down over four frames, so two pets facing each other rub
heads like real animals do. They reuse the same head, palette, feet line and species details as
the base set and are generated by the same script, `tools/build_sprites.py`. Where a client does
not know an animation (an older version), it plays the nearest base one (`FALLBACK_ANIMATION` in
`src/tigerpet/pet.py`).

Props that are not part of any animal live separately in `src/tigerpet/assets/world/`, drawn by
the same script: yarn, fish, flower, star, gift box, heart, note and a six-frame pixel-art
portal. They are transparent PNGs and are drawn by each player's own TigerPet; nothing is
streamed. `docs/sprites/world.png` is a contact sheet. `tests/test_online_art.py` checks every
frame (palette, alpha, foot line, no stray pixels, distinct frames). The minigame animations
(`kick`, `pull`, `carry`) and props (ball, rope, goal, hurdle, flag, marker, chest, barrel, box,
bush) were removed in 1.2.0 together with the minigames.

## Rights

Ben owns the TigerPet character design, including `approved_reference.jpg`
and the original design pack, and all the art in this repository, including
the bunny, red fox, grey wolf and capybara skins. Like the code,
it is released under the MIT licence in [LICENSE](LICENSE), copyright (c) 2026
Ben.
