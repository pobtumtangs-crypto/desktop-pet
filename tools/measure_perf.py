"""Measure TigerPet's CPU and memory use.

Method: start ``python -m tigerpet`` as a separate process, let it warm up,
then sample its CPU time (user + system, from psutil) over a fixed wall-clock
window. Average CPU % = CPU seconds / wall seconds * 100, i.e. a share of ONE
core. Memory is the resident set size (RSS) and unique set size (USS) at the
end of the window. Only the pet process is measured: the X server and the
compositor are not included.

Usage (needs a desktop session; on Linux CI use tools/virtual_desktop.sh):
    python tools/measure_perf.py [--seconds 120] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]

SCENARIOS = {
    # name: (settings, command sent after warm-up)
    "calm (movement off, balanced)": ({"movement": False, "cursor_chasing": False}, None),
    "default (balanced, walking)": ({}, None),
    "energetic": ({"activity": "energetic"}, None),
    "hidden (via --hide)": ({}, "hide"),
}


def measure(settings: dict, command: str | None, seconds: float, warmup: float) -> dict:
    with tempfile.TemporaryDirectory() as cfg:
        Path(cfg, "settings.json").write_text(json.dumps(settings))
        env = {**os.environ, "TIGERPET_CONFIG_DIR": cfg}
        proc = subprocess.Popen([sys.executable, "-m", "tigerpet"], env=env, cwd=ROOT,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            p = psutil.Process(proc.pid)
            time.sleep(warmup)
            if command:
                subprocess.run([sys.executable, "-m", "tigerpet", f"--{command}"], env=env, cwd=ROOT,
                               capture_output=True, timeout=20)
                time.sleep(1.0)
            t0 = time.monotonic()
            c0 = p.cpu_times()
            peak_rss = 0
            while time.monotonic() - t0 < seconds:
                time.sleep(1.0)
                peak_rss = max(peak_rss, p.memory_info().rss)
            c1 = p.cpu_times()
            wall = time.monotonic() - t0
            mem = p.memory_full_info()
            cpu = (c1.user - c0.user) + (c1.system - c0.system)
            return {
                "cpu_percent_avg": round(100 * cpu / wall, 3),
                "cpu_seconds": round(cpu, 3),
                "wall_seconds": round(wall, 1),
                "rss_mb": round(mem.rss / 2**20, 1),
                "uss_mb": round(getattr(mem, "uss", 0) / 2**20, 1),
                "peak_rss_mb": round(peak_rss / 2**20, 1),
                "threads": p.num_threads(),
            }
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--warmup", type=float, default=8)
    ap.add_argument("--json")
    args = ap.parse_args()
    results = {
        "machine": {"platform": platform.platform(), "python": platform.python_version(),
                    "cpus": psutil.cpu_count(), "display": os.environ.get("DISPLAY", "")},
        "method": "psutil CPU time delta / wall time (share of one core); RSS+USS at end",
        "scenarios": {},
    }
    for name, (settings, command) in SCENARIOS.items():
        r = measure(settings, command, args.seconds, args.warmup)
        results["scenarios"][name] = r
        print(f"{name:34s} cpu {r['cpu_percent_avg']:6.3f}%  rss {r['rss_mb']:6.1f} MB  "
              f"uss {r['uss_mb']:6.1f} MB  peak {r['peak_rss_mb']:6.1f} MB", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
