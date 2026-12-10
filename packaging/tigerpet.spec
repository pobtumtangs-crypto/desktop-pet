# PyInstaller spec for TigerPet.
#   Windows: dist/TigerPet.exe       (one file, no console window)
#   macOS:   dist/TigerPet.app       (menu-bar style app: no Dock icon)
#   Linux:   dist/TigerPet/          (portable folder with the TigerPet binary)
# Build with:  python packaging/build.py
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
ICONS = ROOT / "packaging" / "icons"
VERSION = "1.2.1"

# Only the Qt modules TigerPet uses are bundled.
EXCLUDES = [
    "tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia", "PySide6.Qt3DCore", "PySide6.QtPdf",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtSql", "PySide6.QtOpenGL",
    "PySide6.QtSvg", "PySide6.QtDBus", "PySide6.QtTest", "PIL", "numpy",
    # optional speed-ups and extras of the server stack that a playdate host never uses
    "watchfiles", "httptools", "uvloop", "dotenv", "yaml", "email_validator", "fastapi_cli",
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(SRC)],
    datas=[(str(SRC / "tigerpet" / "assets"), "tigerpet/assets"), (str(ROOT / "LICENSE"), ".")]
    + collect_data_files("certifi"),
    # websockets and uvicorn load their submodules lazily, so list them. The server stack is bundled
    # so "Start a playdate" can run it inside the app; nothing imports it until then.
    hiddenimports=["tigerpet.platforms.windows", "tigerpet.platforms.macos", "tigerpet.platforms.linux",
                   "tigerpet.mp", "tigerpet.ui.mp_window", "tigerpet.ui.online_settings",
                   "tigerpet.net.host", "tigerpet.net.discovery", "tigerpet.net.invite", "tigerpet.net.recent"]
    + collect_submodules("websockets") + collect_submodules("tigerpet_server")
    + collect_submodules("uvicorn") + collect_submodules("fastapi", filter=lambda m: m != "fastapi.cli"),
    excludes=EXCLUDES,
    noarchive=False,
)

# Qt plugins TigerPet never loads. Dropping them keeps the bundle small; the
# GTK3 theme plugin alone pulls in GTK, cairo and friends on Linux.
UNUSED_PLUGIN_DIRS = ("platformthemes", "networkinformation", "tls", "egldeviceintegrations",
                      "generic", "platforminputcontexts", "iconengines", "imageformats",
                      "xcbglintegrations", "wayland-graphics-integration-client")
UNUSED_PLATFORMS = ("qeglfs", "qlinuxfb", "qminimalegl", "qvkkhrdisplay", "qvnc", "qdirect2d")


def keep(dest: str) -> bool:
    parts = Path(dest).parts
    if "plugins" not in parts:
        return True
    sub = parts[parts.index("plugins") + 1] if parts.index("plugins") + 1 < len(parts) else ""
    if sub in UNUSED_PLUGIN_DIRS:
        return False
    name = Path(dest).name
    return not (sub == "platforms" and any(u in name for u in UNUSED_PLATFORMS))


a.binaries = [b for b in a.binaries if keep(b[0])]
a.datas = [d for d in a.datas if keep(d[0])]
STRIP = sys.platform.startswith("linux")

if sys.platform.startswith("linux"):
    # The analysis above already collected the system libraries of the plugins
    # we just dropped (GTK, cairo, pango, OpenSSL, ...). Keep a top-level
    # library only if a binary we still ship actually links to it.
    from PyInstaller.depend import bindepend

    def top_level(dest: str) -> bool:
        return "/" not in dest.replace("\\", "/") and not dest.startswith("libpython")

    needed = set()
    for dest, src, _kind in a.binaries:
        if not top_level(dest):
            needed |= {name for name, _path in bindepend.get_imports(src)}
    needed |= {name for name, _p in bindepend.get_imports(
        next(src for dest, src, _k in a.binaries if dest.startswith("libpython")))}
    dropped = sorted(d for d, _s, _k in a.binaries if top_level(d) and d not in needed)
    print("TigerPet: not bundling unused system libraries:", ", ".join(dropped))
    a.binaries = [b for b in a.binaries if not (top_level(b[0]) and b[0] not in needed)]

pyz = PYZ(a.pure)

if sys.platform.startswith("win"):
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="TigerPet", console=False,
              icon=str(ICONS / "tigerpet.ico"), upx=False)
elif sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TigerPet", console=False, upx=False,
              strip=STRIP)
    coll = COLLECT(exe, a.binaries, a.datas, name="TigerPet", upx=False, strip=STRIP)
    app = BUNDLE(
        coll, name="TigerPet.app", icon=str(ICONS / "tigerpet.icns"),
        bundle_identifier="io.github.tigerpet.desktoppet", version=VERSION,
        info_plist={
            "LSUIElement": True,                 # no Dock icon: lives in the menu bar
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": VERSION,
            "LSMinimumSystemVersion": "11.0",
            "NSHumanReadableCopyright": "Copyright (c) 2026 Ben. MIT licence.",
        },
    )
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TigerPet", console=False, upx=False,
              strip=STRIP)
    coll = COLLECT(exe, a.binaries, a.datas, name="TigerPet", upx=False, strip=STRIP)
