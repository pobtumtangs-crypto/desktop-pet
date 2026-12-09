#!/usr/bin/env sh
# Install TigerPet for the current user (Linux and macOS). No root needed.
#
#   curl -fsSL https://raw.githubusercontent.com/OWNER/REPO/main/install/install.sh | sh
#   sh install.sh --uninstall
#
# Environment overrides: TIGERPET_REPO=owner/repo  TIGERPET_URL=<direct url or file:// of the package>
#                        TIGERPET_PREFIX=<install dir>  TIGERPET_NO_START=1
set -eu

REPO="${TIGERPET_REPO:-pobtumtangs-crypto/desktop-pet}"
OS="$(uname -s)"
ARCH="$(uname -m)"

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

case "$OS" in
  Linux)
    PREFIX="${TIGERPET_PREFIX:-$HOME/.local/share/TigerPet}"
    BIN="$HOME/.local/bin"
    APPS="$HOME/.local/share/applications"
    ;;
  Darwin)
    PREFIX="${TIGERPET_PREFIX:-$HOME/Applications}"
    ;;
  *) die "unsupported system '$OS'. On Windows use install.ps1; otherwise see docs/INSTALL.md (run from source)." ;;
esac

if [ "${1:-}" = "--uninstall" ]; then
  if [ "$OS" = "Linux" ]; then
    rm -rf "$PREFIX" "$BIN/tigerpet" "$APPS/tigerpet.desktop"
  else
    rm -rf "$PREFIX/TigerPet.app"
  fi
  say "TigerPet removed. Your settings (and any online account key) are left in place; see docs/INSTALL.md to delete them."
  exit 0
fi

case "$ARCH" in
  x86_64|amd64) A=x64 ;;
  arm64|aarch64) A=arm64 ;;
  *) A="$ARCH" ;;
esac
if [ "$OS" = "Linux" ]; then
  [ "$A" = x64 ] || die "no prebuilt Linux package for '$ARCH' (only x64). Run from source: see docs/INSTALL.md."
  ASSET="TigerPet-linux-x64.tar.gz"
else
  case "$A" in arm64|x64) ;; *) die "no prebuilt macOS package for '$ARCH'." ;; esac
  ASSET="TigerPet-macos-$A.zip"
fi
URL="${TIGERPET_URL:-https://github.com/$REPO/releases/latest/download/$ASSET}"

command -v curl >/dev/null 2>&1 || die "curl is required"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT INT TERM
say "Downloading $URL"
curl -fL --progress-bar -o "$TMP/pkg" "$URL" || die "download failed. Is there a published release for $REPO? (A private repository or a draft release cannot be downloaded without signing in.)"

mkdir -p "$PREFIX"
if [ "$OS" = "Linux" ]; then
  mkdir -p "$TMP/x" "$BIN" "$APPS"
  tar -xzf "$TMP/pkg" -C "$TMP/x"
  [ -x "$TMP/x/TigerPet/TigerPet" ] || die "the package does not look like a TigerPet build"
  rm -rf "$PREFIX.new"; mv "$TMP/x/TigerPet" "$PREFIX.new"
  rm -rf "$PREFIX"; mv "$PREFIX.new" "$PREFIX"
  ln -sf "$PREFIX/TigerPet" "$BIN/tigerpet"
  ICON="$PREFIX/tigerpet.png"
  cat > "$APPS/tigerpet.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=TigerPet
Comment=A tiny pet that lives on your desktop
Exec=$PREFIX/TigerPet
Icon=$ICON
Terminal=false
Categories=Game;Amusement;
DESK
  say "Installed to $PREFIX"
  say "Start it from your applications menu, or run: $BIN/tigerpet"
  case ":$PATH:" in *":$BIN:"*) ;; *) say "(add $BIN to your PATH to run 'tigerpet' from a terminal)" ;; esac
  say "If the pet has a black box around it, your desktop has no compositing; see COMPATIBILITY.md."
else
  command -v unzip >/dev/null 2>&1 || command -v ditto >/dev/null 2>&1 || die "unzip or ditto is required"
  rm -rf "$PREFIX/TigerPet.app"
  ditto -x -k "$TMP/pkg" "$PREFIX"
  [ -d "$PREFIX/TigerPet.app" ] || die "the package does not contain TigerPet.app"
  say "Installed to $PREFIX/TigerPet.app"
  say "Open it from Finder. The app is unsigned (docs/SIGNING.md): if macOS refuses, right-click it and choose Open."
  [ -n "${TIGERPET_NO_START:-}" ] || open "$PREFIX/TigerPet.app" 2>/dev/null || true
fi
