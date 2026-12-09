"""Multi-monitor bounds and mixed DPI, using Qt's offscreen platform (no X needed)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytest.importorskip("PySide6")


def test_multi_monitor_bounds(tmp_path):
    """Two monitors with different sizes and pixel ratios (Qt offscreen platform).

    Xvfb cannot emulate RandR monitors, so this uses Qt's offscreen platform
    configured with two screens. The pet is dropped onto the second screen
    and must land on *its* floor, stay inside it and switch to its scale.
    """
    conf = tmp_path / "screens.json"
    conf.write_text(json.dumps({"screens": [
        {"name": "LEFT", "x": 0, "y": 0, "width": 1280, "height": 720, "logicalDpi": 96,
         "logicalBaseDpi": 96, "dpr": 1},
        {"name": "RIGHT", "x": 1280, "y": 100, "width": 1024, "height": 600, "logicalDpi": 96,
         "logicalBaseDpi": 96, "dpr": 2},
    ]}))
    probe = ROOT / "tests" / "gui" / "multi_screen_probe.py"
    # Qt splits platform arguments on ":", so a Windows path like D:\\... cannot be
    # passed; give the file name relative to the working directory instead.
    out = subprocess.run([sys.executable, "-X", "faulthandler", str(probe)], capture_output=True,
                         text=True, timeout=60, cwd=tmp_path,
                         env={**os.environ, "QT_QPA_PLATFORM": f"offscreen:configfile={conf.name}",
                              "QT_FORCE_STDERR_LOGGING": "1", "PYTHONUNBUFFERED": "1",
                              "TIGERPET_CONFIG_DIR": str(tmp_path / "cfg")})
    assert out.returncode == 0, out.stderr + out.stdout
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["screens"] == 2
    assert result["landed_screen"] == 1
    assert result["floor_ok"] and result["inside"]
    assert result["scale_before"] == 2 and result["scale_after"] == 4  # 64 px at dpr 1 vs dpr 2
