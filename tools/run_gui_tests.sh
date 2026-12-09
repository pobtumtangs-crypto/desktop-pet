#!/usr/bin/env bash
# Run the graphical smoke tests on a disposable virtual X11 desktop.
set -u
cd "$(dirname "$0")/.."
source tools/virtual_desktop.sh "${GUI_DISPLAY:-:99}"
python -m pytest -q tests/gui "$@"
status=$?
stop_virtual_desktop
exit $status
