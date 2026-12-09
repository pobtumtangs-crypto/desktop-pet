import json
import sys
from pathlib import Path

import pytest

from tigerpet import config
from tigerpet.config import Settings, SettingsStore, clean_name, settings_from_dict


def test_missing_file_gives_defaults(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert store.load() == Settings()
    assert store.last_error is None


def test_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "sub" / "settings.json")
    s = Settings(name="Snow", size=128, activity="lazy", movement=False, cursor_chasing=False,
                 always_on_top=False, launch_at_startup=True, last_x=812.5, last_screen="HDMI-1")
    store.save(s)
    assert store.load() == s
    assert not list((tmp_path / "sub").glob(".settings-*"))  # no temp files left behind


def test_corrupt_file_is_quarantined(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"name": "Half a file', encoding="utf-8")
    store = SettingsStore(path)
    assert store.load() == Settings()
    assert store.last_error
    assert not path.exists()
    backups = list(tmp_path.glob("settings.json.corrupt-*"))
    assert len(backups) == 1 and "Half a file" in backups[0].read_text()


def test_non_object_json_is_corrupt(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]")
    assert SettingsStore(path).load() == Settings()


def test_binary_garbage_is_corrupt(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xff\xfe\x00garbage")
    assert SettingsStore(path).load() == Settings()


def test_bad_values_fall_back_individually():
    s = settings_from_dict({
        "name": "  Mochi\n the\tTiger  ", "size": 100, "activity": "hyper", "movement": "yes",
        "inactivity_minutes": 0, "always_on_top": False, "last_x": "left", "unknown": 1,
        "cursor_chasing": 1,
    })
    assert s.name == "Mochi the Tiger"
    assert s.size == 64 and s.activity == "balanced"
    assert s.movement is True            # string is not a bool -> default
    assert s.cursor_chasing is True      # int is not a bool -> default
    assert s.inactivity_minutes == 5
    assert s.always_on_top is False      # valid values are kept
    assert s.last_x is None


@pytest.mark.parametrize("raw,expected", [
    ("Tora", "Tora"), ("", None), ("   ", None), (None, None), (42, None),
    ("x" * 100, "x" * 24), ("a\x00b", "ab"), ("虎ちゃん", "虎ちゃん"),
])
def test_clean_name(raw, expected):
    assert clean_name(raw) == expected


def test_config_dirs_per_platform(monkeypatch, tmp_path):
    monkeypatch.delenv("TIGERPET_CONFIG_DIR", raising=False)
    monkeypatch.setattr(config.Path, "home", lambda: Path("/home/u"))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", "C:/Users/u/AppData/Roaming")
    assert config.config_dir() == Path("C:/Users/u/AppData/Roaming/TigerPet")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert config.config_dir() == Path("/home/u/Library/Application Support/TigerPet")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/xdg")
    assert config.config_dir() == Path("/xdg/tigerpet")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert config.config_dir() == Path("/home/u/.config/tigerpet")
    monkeypatch.setenv("TIGERPET_CONFIG_DIR", str(tmp_path))
    assert config.config_dir() == tmp_path


def test_saved_file_is_plain_json(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(name="Tora"))
    data = json.loads((tmp_path / "settings.json").read_text())
    assert data["name"] == "Tora" and data["size"] == 64


def test_instance_lock_is_per_settings_file(tmp_path, monkeypatch):
    from tigerpet.single_instance import server_name
    monkeypatch.setenv("TIGERPET_CONFIG_DIR", str(tmp_path / "a"))
    a1, a2 = server_name(), server_name()
    monkeypatch.setenv("TIGERPET_CONFIG_DIR", str(tmp_path / "b"))
    assert a1 == a2 and server_name() != a1 and len(a1) < 40


def test_skin_setting_is_validated():
    assert Settings().skin == "white_tiger"
    assert settings_from_dict({"skin": "capybara"}).skin == "capybara"
    for bad in ("../../etc", "Bunny", "", 7, None, "a" * 41, "red fox"):
        assert settings_from_dict({"skin": bad}).skin == "white_tiger", bad
