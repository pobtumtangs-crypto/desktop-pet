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
VERSION = "1.2.2"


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
            t.add(ROOT / "packaging" / "icons" / "tigerpet.png", arcname="TigerPet/tigerpet.png")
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
        diag = Path(cfg) / "diagnostics.json"
        subprocess.run([str(executable()), "--diagnostics", "--report", str(diag)], check=True,
                       capture_output=True, text=True, timeout=120, env=env)
        online = json.loads(diag.read_text(encoding="utf-8"))["online_play"]
        assert all(v is True for v in online.values()), f"online play is not packaged correctly: {online}"
        print("online-play modules packaged:", sorted(online))


def online_smoke() -> None:
    """Run the packaged app against a real local server and check it signs in.

    The server runs from this Python environment (it needs the server requirements); the app is
    the frozen build. This proves the package can open a WebSocket, authenticate and receive the
    welcome message - not just that its modules import.
    """
    import socket
    import time
    import urllib.request

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "TIGERPET_DB": str(Path(tmp) / "server.db"), "TIGERPET_HOST": "127.0.0.1",
               "TIGERPET_PORT": str(port), "PYTHONPATH": str(ROOT / "src")}
        server = subprocess.Popen([sys.executable, "-m", "tigerpet_server"], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(100):
                try:
                    urllib.request.urlopen(base + "/healthz", timeout=1).read()
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise SystemExit("the local test server did not start")
            body = json.dumps({"name": "Smoke", "pet": "Smoke", "skin": "white_tiger"}).encode()
            req = urllib.request.Request(base + "/v1/register", data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
            acct = json.loads(urllib.request.urlopen(req, timeout=5).read())
            cfg = Path(tmp) / "cfg"
            cfg.mkdir()
            (cfg / "settings.json").write_text(json.dumps({"mp_enabled": True, "mp_server": base,
                                                            "movement": False}))
            (cfg / "multiplayer_account.json").write_text(json.dumps(
                {"server": base, "user": acct["user"], "secret": acct["secret"], "friend_code": "", "name": "Smoke"}))
            report = Path(tmp) / "online.json"
            out = subprocess.run([str(executable()), "--smoke-test", "6", "--no-single-instance",
                                  "--report", str(report)], capture_output=True, text=True, timeout=120,
                                 env={**os.environ, "TIGERPET_CONFIG_DIR": str(cfg)})
            print(out.stdout, out.stderr)
            status = json.loads(report.read_text(encoding="utf-8"))
            assert status["online"]["status"] == "online", status
            print("online smoke test OK:", status["online"])
        finally:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
    host_smoke()


def host_smoke() -> None:
    """Start a playdate inside the packaged app (its bundled server) and check it signs in to it."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        cfg.mkdir()
        (cfg / "settings.json").write_text(json.dumps({"movement": False, "name": "Smoke"}))
        report = Path(tmp) / "host.json"
        out = subprocess.run([str(executable()), "--smoke-test", "10", "--host-smoke", "--no-single-instance",
                              "--report", str(report)], capture_output=True, text=True, timeout=120,
                             env={**os.environ, "TIGERPET_CONFIG_DIR": str(cfg)})
        print(out.stdout, out.stderr)
        status = json.loads(report.read_text(encoding="utf-8"))["online"]
        assert status["status"] == "online" and status["in_room"] and status["hosting"], status
        assert len(status["playdate"].get("code", "")) == 6, status
        print("host smoke test OK:", status)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--online-smoke", action="store_true",
                    help="also sign the packaged app in to a real local server (needs requirements-server.txt)")
    args = ap.parse_args()
    if shutil.which("upx"):
        print("note: UPX is not used (it upsets antivirus scanners)")
    build()
    if args.smoke:
        smoke()
    if args.online_smoke:
        online_smoke()
