"""Native Wayland stationary mode, in a headless Weston compositor."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not shutil.which("weston") or not sys.platform.startswith("linux"),
                                reason="needs weston")


def test_native_wayland_runs_stationary(tmp_path):
    runtime = tmp_path / "rt"
    runtime.mkdir(mode=0o700)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "QT_QPA_PLATFORM")}
    env.update(XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY="wayland-tigerpet",
               TIGERPET_CONFIG_DIR=str(tmp_path / "cfg"))
    weston = subprocess.Popen(["weston", "--backend=headless", "--socket=wayland-tigerpet",
                               "--width=1280", "--height=720"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if (runtime / "wayland-tigerpet").exists():
                break
            time.sleep(0.1)
        diag = subprocess.run([sys.executable, "-m", "tigerpet", "--diagnostics"], env=env,
                              capture_output=True, text=True, timeout=30, cwd=ROOT)
        info = json.loads(diag.stdout)
        assert info["qt_platform"] == "wayland"
        assert info["positioning"] is False and info["global_cursor"] is False
        out = subprocess.run([sys.executable, "-m", "tigerpet", "--smoke-test", "3",
                              "--no-single-instance"], env=env, capture_output=True, text=True,
                             timeout=30, cwd=ROOT)
        assert out.returncode == 0, out.stderr
        status = json.loads(out.stdout.strip().splitlines()[-1])
        assert status["visible"] and status["ticks"] > 3
        assert "stationary" in out.stderr
    finally:
        weston.terminate()
        weston.wait(5)
