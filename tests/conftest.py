import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tigerpet.config import Settings  # noqa: E402
from tigerpet.physics import Rect, World  # noqa: E402
from tigerpet.skin import default_skin_dir, load_manifest  # noqa: E402


@pytest.fixture(scope="session")
def skin():
    return load_manifest(default_skin_dir())


@pytest.fixture
def world():
    return World([Rect(0, 0, 1920, 1040, "main")])


@pytest.fixture
def two_screens():
    # a 1080p main screen and a smaller one to the right, bottom-aligned differently
    return World([Rect(0, 0, 1920, 1040, "main"), Rect(1920, 200, 1280, 760, "side")])


@pytest.fixture
def make_pet(skin, world):
    from tigerpet.pet import PetController

    def factory(seed=1, w=None, **settings_kw):
        s = Settings(**settings_kw)
        pet = PetController(skin, s, w or world, rng=random.Random(seed))
        pet.place(900)
        pet.start(0.0)
        return pet

    return factory


def run(pet, start, end, step=None):
    """Simulate the app timer: tick at the controller's own requested pace."""
    t = start
    while t < end:
        pet.tick(t)
        t += step if step else pet.next_wakeup_ms(t)
    return t


# Fixtures for the multiplayer tests (tests/mp is on the pytest pythonpath). They live in a module with its own
# name because two files called conftest.py would collide there.
try:
    from mp_fixtures import make_server, server  # noqa: E402,F401
    SERVER_STACK = True
except ImportError:                       # the server stack (Python 3.11+) is not installed
    SERVER_STACK = False

# Tests that need the server stack are skipped, not failed, where it is missing (CI's Python 3.10 job).
collect_ignore_glob = [] if SERVER_STACK else [
    "mp/test_server_*.py", "mp/test_client_net.py", "gui/test_gui_multiplayer.py", "gui/test_gui_playdate.py",
    "gui/test_gui_online_window.py"]
