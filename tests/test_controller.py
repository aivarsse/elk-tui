import time

import pytest
from helpers import FakeLink

from elk_tui.controller import Controller
from elk_tui.device import Proto
from elk_tui.effects import EFFECTS, SOFT_EFFECTS
from elk_tui.engine import Engine
from elk_tui.output import Output


class StubScreen:
    picked = 0

    def pick_again(self):
        self.picked += 1


@pytest.fixture
def ctl(settings):
    link, proto = FakeLink(), Proto(0)
    output = Output(link, proto, settings)
    engine = Engine(settings, output, link, proto)   # not started: actions only change state
    return Controller(settings, link, proto, output, engine, music=None, screen=StubScreen())


def test_power_off_sends_off_and_gates_output(ctl):
    assert ctl.set_power(False) == "Power off"
    assert ctl.link.last("power") == Proto(0).power(False)
    ctl.link.sent.clear()
    ctl.output.emit((255, 0, 0), time.monotonic())
    assert ctl.link.sent == []


def test_colour_change_leaves_a_builtin_effect(ctl, settings):
    ctl.select("effect", len(SOFT_EFFECTS))         # a built-in effect
    assert settings.source == "effect"
    assert ctl.apply_preset("1") == "Preset: red"
    assert settings.source == "color" and (settings.hue, settings.sat) == (0.0, 100.0)


def test_colour_change_keeps_a_software_effect(ctl, settings):
    ctl.select("effect", 0)                         # Breathing uses your colour
    ctl.apply_preset("3")
    assert settings.source == "effect"


def test_select_and_toggle_sources(ctl, settings):
    ctl.select("music", 1)
    assert (settings.source, settings.music_mode, ctl.mode("music")) == ("music", 1, 1)
    ctl.select("music", None)
    assert settings.source == "color" and ctl.mode("music") is None
    assert ctl.toggle("screen") == "Screen on" and ctl.toggle("screen") == "Screen off"


@pytest.mark.parametrize("text, rgb", [("ff8000", (255, 128, 0)), ("#f80", (255, 136, 0)), ("000000", (0, 0, 0))])
def test_hex_colours(ctl, settings, text, rgb):
    from elk_tui.color import base_rgb
    assert ctl.set_hex(text).startswith("Colour set")
    assert base_rgb(settings) == rgb


@pytest.mark.parametrize("text", ["", "12345", "zzzzzz", "#ff00"])
def test_bad_hex_is_reported(ctl, text):
    assert ctl.set_hex(text).startswith("Invalid")


def test_gain_shows_white_patch(ctl, settings):
    ctl.set_gain("r", 80)
    assert settings.gain_r == 80 and ctl.patch_choice() == 1            # White
    ctl.output.emit((0, 0, 255), time.monotonic())
    assert ctl.link.last("mode") == Proto(0).color(204, 255, 255)   # white, calibrated


def test_calibration_targets_the_chosen_device(ctl, settings):
    ctl.set("cal_device", "kb")
    ctl.set_cal("dim_r", 60)
    assert settings.kb_dim_r == 60 and settings.dim_r == 100
    assert ctl.patch_choice() == 3                                    # Grey 10% to judge "dim" on
    ctl.set_cal("black", 12)                                          # keeps the chosen patch
    assert settings.kb_black == 12 and ctl.patch_choice() == 3
    assert ctl.reset_cal().endswith("reset")
    assert settings.kb_dim_r == 100 and settings.kb_black == 0


def test_patch_skips_night_light_and_times_out(ctl, settings):
    class Night:
        kelvin = 3000
    ctl.output.night = Night()
    ctl.set_patch(1)
    now = time.monotonic()
    ctl.output.emit((0, 0, 0), now)
    assert ctl.link.last("mode") == Proto(0).color(255, 255, 255)   # not warmed
    assert ctl.output.patch(now + ctl.output.PATCH_SECONDS + 1) is None
    assert ctl.set_patch(0) == "Live colours" and ctl.patch_choice() == 0


def test_variant_and_speed(ctl, settings):
    assert ctl.toggle_variant() == "Protocol byte now 0x04" and ctl.proto.variant == 4
    ctl.select("effect", len(SOFT_EFFECTS))
    ctl.set_speed(30)
    assert ctl.link.last("spd") == Proto(4).speed(30)


def test_set_validates(ctl, settings):
    ctl.set("rate", 999)
    assert settings.rate == 50
    with pytest.raises(ValueError):
        ctl.set("view", "bogus")


def test_device_and_screen_actions(ctl, settings):
    ctl.on_connect("AA:BB")
    assert settings.address == "AA:BB"
    assert "Forgot" in ctl.forget_device() and settings.address is None and ctl.link.reconnects == 1
    ctl.pick_screen()
    assert ctl.screen.picked == 1


def test_current_effect_wraps(ctl, settings):
    settings.effect = len(EFFECTS) + 2
    assert ctl.current_effect() == EFFECTS[2]


def test_ble_gap_reaches_the_link(ctl, settings):
    ctl.set_ble_gap(12)
    assert settings.ble_gap == 12 and ctl.link.min_gap == 0.012
    ctl.set_ble_gap(1)
    assert settings.ble_gap == 8                                     # clamped
