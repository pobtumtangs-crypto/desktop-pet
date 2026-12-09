# Changelog

## 1.1.0

- **Online play (optional, off by default).** Friend codes and requests, private rooms of up to eight,
  desktop visits through a pixel-art portal, six minigames (tag, race, football, hide-and-seek, tug of
  war, treasure hunt) with manual and automatic play, shared Pomodoro / movie / group activities,
  emotes, short messages, gifts and friendship levels. Only a pet's name, skin, position, animation and
  activity are sent; never screenshots, files or input. See docs/MULTIPLAYER.md.
- **Self-hostable server** (`tigerpet-server`): FastAPI + SQLite, Docker image, Compose file with automatic
  HTTPS, backup and restore commands. See docs/DEPLOYMENT.md.
- Twelve new animations per animal and a separate set of world props.
- One-line installers for Windows, macOS and Linux (docs/INSTALL.md).
- The desktop app now depends on `websockets` and `certifi`; they are only used after you turn online play on.

## 1.0.0

- First release: the white tiger plus bunny, red fox, grey wolf and capybara, fully offline.
