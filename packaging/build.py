"""Build a native TigerPet package for the current OS with PyInstaller.

    python packaging/build.py            # build + archive
    python packaging/build.py --smoke    # also launch the build for 3 s

Outputs in dist/:
    Windows  TigerPet-<ver>-windows-<arch>.zip   (TigerPet.exe inside)
    macOS    TigerPet-<ver>-macos-<arch>.zip     (TigerPet.app inside, unsigned)
    Linux    TigerPet-<ver>-linux-<arch>.tar.gz  (portable folder)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
VERSION = "1.0.0"


def run(*cmd, **kw):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(list(map(str, cmd)), check=True, **kw)


def arch() -> str:
    m = platform.machine().lower()
    return {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(m, m)


def build() -> Path:
    run(sys.executable, ROOT / "tools" / "make_icons.py")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST,
        "--workpath", ROOT / "build", ROOT / "packaging" / "tigerpet.spec")
    if sys.platform.startswith("win"):
        target = DIST / f"TigerPet-{VERSION}-windows-{arch()}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(DIST / "TigerPet.exe", "TigerPet.exe")
            z.write(ROOT / "README.md", "README.md")
            z.write(ROOT / "LICENSE", "LICENSE.txt")
    elif sys.platform == "darwin":
        target = DIST / f"TigerPet-{VERSION}-macos-{arch()}.zip"
        # ditto keeps the bundle's symlinks and metadata intact
        run("ditto", "-c", "-k", "--keepParent", DIST / "TigerPet.app", target)
    else:
        target = DIST / f"TigerPet-{VERSION}-linux-{arch()}.tar.gz"
        with tarfile.open(target, "w:gz") as t:
            t.add(DIST / "TigerPet", arcname="TigerPet")
            t.add(ROOT / "README.md", arcname="TigerPet/README.md")
            t.add(ROOT / "LICENSE", arcname="TigerPet/LICENSE")
    print("built", target, f"({target.stat().st_size / 2**20:.1f} MB)")
    return target


def executable() -> Path:
    if sys.platform.startswith("win"):
        return DIST / "TigerPet.exe"
    if sys.platform == "darwin":
        return DIST / "TigerPet.app" / "Contents" / "MacOS" / "TigerPet"
    return DIST / "TigerPet" / "TigerPet"


def smoke() -> None:
    """Start the packaged app for a few seconds and check it reports OK."""
    with tempfile.TemporaryDirectory() as cfg:
        env = {**os.environ, "TIGERPET_CONFIG_DIR": cfg}
        report = Path(cfg) / "smoke.json"
        # The Windows/macOS builds are windowed (no console), so the result is
        # read from --report rather than from stdout.
        out = subprocess.run([str(executable()), "--smoke-test", "3", "--no-single-instance",
                              "--report", str(report)],
                             capture_output=True, text=True, timeout=120, env=env)
        print(out.stdout, out.stderr)
        if out.returncode != 0:
            raise SystemExit(f"smoke test failed with exit code {out.returncode}")
        if not report.exists():
            raise SystemExit("smoke test wrote no report")
        status = json.loads(report.read_text(encoding="utf-8"))
        assert status["smoke_test"] == "ok" and status["visible"], status
        print("smoke test OK:", status)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    if shutil.which("upx"):
        print("note: UPX is not used (it upsets antivirus scanners)")
    build()
    if args.smoke:
        smoke()
