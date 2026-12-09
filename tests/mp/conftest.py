import pytest

from helpers import LiveServer


@pytest.fixture
def server(tmp_path):
    s = LiveServer(tmp_path).start()
    yield s
    s.stop()


@pytest.fixture
def make_server(tmp_path):
    made = []

    def factory(**kw):
        s = LiveServer(tmp_path, **kw)
        made.append(s.start())
        return s
    yield factory
    for s in made:
        s.stop()
