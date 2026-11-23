import json

import pytest

from elk_tui.effects import EFFECTS
from elk_tui.settings import Settings


def test_round_trip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    s = Settings(str(path))
    s.hue, s.address, s.music_mode, s.flash_limit = 123.0, "AA:BB", 3, False
    assert s.save() is None and path.exists()
    s2 = Settings(str(path))
    s2.load()
    assert (s2.hue, s2.address, s2.music_mode, s2.flash_limit) == (123.0, "AA:BB", 3, False)


def test_bad_values_are_clamped_or_rejected(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "brightness": 500, "hue": "x", "source": "bogus", "variant": 3, "rate": -4, "sat": float("nan"),
        "power": 1, "speed": True, "unknown": 5, "effect": 999, "address": 42, "music_mode": -3}))
    s = Settings(str(path))
    assert s.load() is None
    assert (s.brightness, s.hue, s.source, s.variant, s.rate, s.sat, s.power, s.speed, s.effect,
            s.address, s.music_mode) == (100, 0.0, "color", 0, 5, 0.0, True, 50, len(EFFECTS) - 1, None, 0)


@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
def test_unreadable_file_gives_message_and_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_text(content)
    s = Settings(str(path))
    assert "unreadable" in s.load()
    assert s.hue == 0.0


def test_unwritable_path_reports_instead_of_crashing():
    s = Settings("/proc/nope/settings.json")
    s.hue = 5.0
    assert "Could not save" in s.save()


def test_save_is_debounced(tmp_path):
    s = Settings(str(tmp_path / "s.json"))
    s.hue = 1.0
    assert s.maybe_save(delay=60) is None and not (tmp_path / "s.json").exists()


def test_clean_keeps_types_at_range_bounds():
    assert isinstance(Settings.clean("sat", 100), float)      # clamp(100.0, 0, 100) returns the int bound
    assert isinstance(Settings.clean("brightness", 100.0), int)


def test_every_indexed_list_registers_its_length():
    for key in Settings.INDEXED:
        assert key in Settings.RANGES, f"{key}: its module must call Settings.limit()"


def test_text_settings_round_trip(tmp_path):
    path = tmp_path / "s.json"
    s = Settings(str(path))
    s.strip_port = "/dev/ttyUSB1"
    s.save()
    s2 = Settings(str(path))
    s2.load()
    assert s2.strip_port == "/dev/ttyUSB1"
    path.write_text('{"strip_port": 5, "strip_start": "middle"}')
    s3 = Settings(str(path))
    s3.load()
    assert (s3.strip_port, s3.strip_start) == ("auto", "bottom-left")
