#!/usr/bin/env bash
# Start a throw-away X11 desktop for GUI tests on Linux (CI or a container):
# Xvfb + openbox (EWMH window manager) + picom (compositor, for real
# transparency) + stalonetray (system tray). Usage:
#   source tools/virtual_desktop.sh [:99] [1920x1080x24]
#   ... run tests ...
#   stop_virtual_desktop
DISPLAY_NUM="${1:-:99}"
SCREEN="${2:-1920x1080x24}"
Xvfb "$DISPLAY_NUM" -screen 0 "$SCREEN" -nolisten tcp >/dev/null 2>&1 &
VD_PIDS="$!"
export DISPLAY="$DISPLAY_NUM"
for _ in $(seq 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
command -v openbox >/dev/null && { openbox >/dev/null 2>&1 & VD_PIDS="$VD_PIDS $!"; }
command -v picom >/dev/null && { picom --backend xrender >/dev/null 2>&1 & VD_PIDS="$VD_PIDS $!"; }
command -v stalonetray >/dev/null && { stalonetray --geometry 4x1-0+0 >/dev/null 2>&1 & VD_PIDS="$VD_PIDS $!"; }
sleep 1
stop_virtual_desktop() { kill $VD_PIDS 2>/dev/null; wait 2>/dev/null; }
echo "virtual desktop on $DISPLAY (pids: $VD_PIDS)"
