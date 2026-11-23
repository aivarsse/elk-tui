import pytest
from helpers import FakeLink

from elk_tui.device import Proto
from elk_tui.nightlight import NEUTRAL_K, kelvin_factors, pick_temperature, tint
from elk_tui.output import Output


def test_neutral_is_unchanged():
    assert all(abs(f - 1) < 1e-9 for f in kelvin_factors(NEUTRAL_K))
    assert tint((200, 100, 50), NEUTRAL_K) == (200, 100, 50)


def test_warm_temperatures_cut_blue_most():
    r, g, b = kelvin_factors(3500)
    assert r == 1.0 and 1 > g > b > 0


def test_lower_temperature_is_warmer():
    blues = [kelvin_factors(k)[2] for k in (6500, 5500, 4500, 3500, 2500, 1900)]
    assert blues == sorted(blues, reverse=True) and blues[-1] < blues[0]


@pytest.mark.parametrize("kelvin", [1000, 1900, 3000, 4500, 6500, 8000, 40000])
def test_factors_stay_in_range(kelvin):
    assert all(0 <= f <= 1 for f in kelvin_factors(kelvin))


def test_strength_blends():
    assert tint((255, 255, 255), 3000, 0.0) == (255, 255, 255)
    full, half = tint((255, 255, 255), 3000, 1.0), tint((255, 255, 255), 3000, 0.5)
    assert full[2] < half[2] < 255


@pytest.mark.parametrize("props, expected", [
    ({"available": True, "enabled": True, "running": True, "currentTemperature": 4200}, 4200),   # Plasma 6 style
    ({"Available": True, "Enabled": True, "CurrentTemperature": 3900}, 3900),                    # other capitalisation
    ({"enabled": True, "running": False, "currentTemperature": 4200}, NEUTRAL_K),               # not running now
    ({"enabled": False, "currentTemperature": 4200}, NEUTRAL_K),
    ({"enabled": True, "inhibited": True, "currentTemperature": 4200}, NEUTRAL_K),
    ({"available": False, "currentTemperature": 4200}, NEUTRAL_K),
    ({"enabled": True, "mode": 0}, None),                                                        # no temperature at all
])
def test_pick_temperature(props, expected):
    assert pick_temperature(props) == expected


class StubNight:
    kelvin = 3400


def test_output_warms_every_colour(settings):
    link = FakeLink()
    out = Output(link, Proto(0), settings, StubNight())
    out.emit((255, 255, 255), 0.0)
    r, g, b = out.shown
    assert r == 255 and g < 255 and b < g
    assert link.last("mode") == Proto(0).color(r, g, b)
    assert out.night_kelvin() == 3400


def test_output_ignores_night_light_when_off_or_neutral(settings):
    settings.night_light = False
    out = Output(FakeLink(), Proto(0), settings, StubNight())
    out.emit((255, 255, 255), 0.0)
    assert out.shown == (255, 255, 255) and out.night_kelvin() is None
    settings.night_light = True
    StubNight.kelvin = NEUTRAL_K
    try:
        assert Output(FakeLink(), Proto(0), settings, StubNight()).night_kelvin() is None
    finally:
        StubNight.kelvin = 3400


def test_controller_toggle(settings):
    from elk_tui.controller import Controller
    from elk_tui.engine import Engine

    class Night:
        started = stopped = 0
        kelvin = None

        def start(self):
            self.started += 1

        def stop(self):
            self.stopped += 1
    night, link = Night(), FakeLink()
    out = Output(link, Proto(0), settings, night)
    ctl = Controller(settings, link, Proto(0), out, Engine(settings, out, link, Proto(0)), None, None, night)
    assert ctl.set_night_light(False) == "Night light ignored" and night.stopped == 1
    assert ctl.set_night_light(True) == "Night light followed" and night.started == 1
    ctl.set_night_strength(250)
    assert settings.night_strength == 100
