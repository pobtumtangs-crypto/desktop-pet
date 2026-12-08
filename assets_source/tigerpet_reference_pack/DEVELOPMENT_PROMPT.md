# TigerPet V1 — Claude Sonnet High
Implement, test and package a complete standalone desktop pet in Python 3 and PySide6. Work in a new isolated project; do not modify BunBun OS or its services. No AI, network, accounts, subscriptions or extra skins. Keep code beginner-readable.

## Art direction and assets
The included approved_reference.jpg is the visual authority: chunky white tiger, square oversized head, tiny black eyes, grey stripes, pink ears and cheeks, short legs, curled tail. Use the included 32×32 transparent PNGs and skin.json, not the older pack. The 63 frames across 25 states are reference-derived starter assets, not hand-authored final animation. Some states reuse poses; inspect all frames, clean stray pixels, normalize scale and foot anchors, improve walk/run cycles and draw distinct drag/fall/land/stretch/annoyed poses where needed. Preserve the approved style. Render nearest-neighbour at integer scales. Keep hearts, Zs, toys and other effects separate from the tiger. Load animations from the manifest, support mirroring and future skins without implementing a skin selector.

## Core implementation
- Transparent frameless non-focus-stealing pet window, optional always-on-top, no unnecessary taskbar entry; avoid blocking clicks outside the visible pet where supported.
- Timer-driven finite state machine: idle, blink, look, walk, run, sit, lie, sleep, wake, happy, pounce, play, jump, fall, land, drag, annoyed, stretch. Extra eat/scratch/yawn/love/confused/alert/think assets may be used for occasional idle variation, not mandatory systems.
- Weighted random actions, cooldowns, natural transitions, independent animation and movement timing; stay within available screen bounds and handle display changes.
- Hover notices cursor; click shows happiness/heart; double-click jumps; repeated clicks cause brief annoyance; drag picks up pet; release triggers gravity and landing. Distinguish click from drag and double-click. Cursor chasing optional and infrequent.
- Right-click menu: Pet, Play, Rename, Size, Activity, Settings, Hide, Quit. Play spawns a separate ball with simple physics, approaches/pounces, then cleans up. No mandatory feeding or progression.
- Settings: name, 32/64/96/128 px size, lazy/balanced/energetic, movement, cursor chasing, always-on-top, sleep when inactive, fullscreen hiding where supported, launch at startup. Persist JSON in platform config directory; recover corrupt settings.
- Tray show/hide/summon/settings/quit with fallback if tray unavailable; prevent duplicate instances where practical. Suspend unnecessary timers when hidden.

## Cross-platform
Share core code and isolate platform adapters. Target Windows 10/11, macOS Intel/Apple Silicon, Linux KDE/GNOME X11/Wayland. Test window flags, DPI, multi-monitor bounds, focus, startup and fullscreen detection. Wayland may prohibit arbitrary window positioning or global cursor tracking: use supported compositor integration where practical or a clearly documented stationary fallback. Do not weaken OS security. Report supported/degraded/untested features honestly.

## Quality and delivery
Implement in stages, run tests after each stage, fix defects and launch locally. Unit tests for manifest, animation timing, state transitions, movement/gravity, bounds, settings, platform fallbacks. Graphical smoke tests for launch, transparency, animations, clicking, dragging, ball, hide/summon, restart persistence and quit. Measure CPU and RAM; aim for <1% average idle CPU and <100 MB idle RAM, report actual method/results rather than claiming targets met. No busy loops or background AI. Package native builds with PyInstaller and GitHub Actions for Windows executable, macOS app bundle, Linux portable build; document signing/notarization and untested platforms. Do not claim cross-platform verification from one machine.

Deliver source, README, dependency lock or pinned requirements, tests, build scripts, CI, asset attribution/provenance and compatibility matrix. Report exact launch command, tests actually run, measured performance, limitations and remaining work. Ask before privileged or destructive actions. Do not stop at a plan or leave critical placeholder UI. Prioritize a working cute pet over extra features. Begin by inspecting the environment and assets, then implement.
