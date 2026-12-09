"""Soak test: run the pet for a long time while poking it with real X input.

Linux/X11 only (uses xdotool). Reports crashes and RSS over time.
    python tools/soak_test.py --minutes 15
"""

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]


def xdo(*a):
    subprocess.run(["xdotool", *map(str, a)], capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    cfg = tempfile.mkdtemp()
    Path(cfg, "settings.json").write_text(json.dumps({"activity": "energetic"}))
    env = {**os.environ, "TIGERPET_CONFIG_DIR": cfg}
    log_file = open(Path(cfg, "pet.log"), "w+")  # a file, so a chatty pet can never block
    proc = subprocess.Popen([sys.executable, "-m", "tigerpet"], env=env, cwd=ROOT,
                            stdout=log_file, stderr=subprocess.STDOUT, text=True)
    p = psutil.Process(proc.pid)
    time.sleep(4)
    samples, actions = [], 0
    end = time.monotonic() + args.minutes * 60
    next_sample = time.monotonic()
    while time.monotonic() < end and proc.poll() is None:
        if time.monotonic() >= next_sample:
            samples.append(round(p.memory_info().rss / 2**20, 1))
            next_sample += 30
        out = subprocess.run(["xdotool", "search", "--name", "^TigerPet$"], capture_output=True, text=True)
        wids = out.stdout.split()
        if wids:
            geo = subprocess.run(["xdotool", "getwindowgeometry", "--shell", wids[0]],
                                 capture_output=True, text=True).stdout
            g = dict(line.split("=") for line in geo.split() if "=" in line)
            x = int(g.get("X", 0)) + int(g.get("WIDTH", 64)) // 2
            y = int(g.get("Y", 0)) + int(g.get("HEIGHT", 96)) * 3 // 4
            kind = rng.choice(["click", "click", "double", "drag", "hover", "play", "wait", "wait"])
            if kind == "click":
                xdo("mousemove", x, y, "click", 1)
            elif kind == "double":
                xdo("mousemove", x, y, "click", "--repeat", 2, "--delay", 80, 1)
            elif kind == "drag":
                xdo("mousemove", x, y, "mousedown", 1)
                for i in range(8):
                    xdo("mousemove", x + rng.randint(-300, 300), y - rng.randint(0, 600))
                    time.sleep(0.03)
                xdo("mouseup", 1)
            elif kind == "hover":
                xdo("mousemove", x - 40, y, "mousemove", x + 40, y, "mousemove", x - 40, y)
            elif kind == "play":
                subprocess.run([sys.executable, "-m", "tigerpet", "--summon"], env=env, cwd=ROOT,
                               capture_output=True)
            actions += 1
        time.sleep(rng.uniform(0.5, 3.0))
    alive = proc.poll() is None
    if alive:
        proc.terminate()
        code = proc.wait(10)
    else:
        code = proc.returncode
    log_file.seek(0)
    log = log_file.read()
    print(json.dumps({"alive_at_end": alive, "exit_code": code, "actions": actions,
                      "rss_mb_every_30s": samples, "log_tail": log[-2000:]}, indent=1))
    return 0 if alive and code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
