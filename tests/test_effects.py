import pytest
from helpers import FakeLink, flash_times, max_per_second

from elk_tui.color import luminance
from elk_tui.device import Proto
from elk_tui.effects import EFFECTS, SOFT_EFFECTS, EffectSource
from elk_tui.output import Output


def run_effect(settings, name, seconds=10):
    link = FakeLink()
    out = Output(link, Proto(0), settings)
    fx = EffectSource(settings, out, link, Proto(0))
    settings.effect = [n for n, _ in EFFECTS].index(name)
    fx.activate(100.0)
    times, lums = [], []
    for i in range(int(seconds * 25)):
        t = 100.0 + i * 0.04
        rgb = fx.tick(t)
        assert len(rgb) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in rgb), (name, rgb)
        out.emit(rgb, t)
        times.append(t)
        lums.append(luminance(out.shown))
    return max_per_second(flash_times(times, lums))


@pytest.mark.parametrize("name", list(SOFT_EFFECTS))
def test_software_effects_make_valid_colours(settings, name):
    settings.speed, settings.hue, settings.sat = 100, 200.0, 100.0
    run_effect(settings, name)


@pytest.mark.parametrize("name", ["Strobe", "Police", "Lightning"])
def test_flashing_effects_respect_the_flash_limit(settings, name):
    settings.speed = 100
    assert run_effect(settings, name) <= settings.max_flashes


def test_strobe_still_flashes_when_capped(settings):
    settings.speed = 100
    assert run_effect(settings, "Strobe") >= 1


def test_strobe_is_faster_without_the_limit(settings):
    settings.speed, settings.flash_limit = 100, False
    assert run_effect(settings, "Strobe") >= 6


def test_builtin_effect_runs_on_the_controller(settings):
    link = FakeLink()
    out = Output(link, Proto(0), settings)
    fx = EffectSource(settings, out, link, Proto(0))
    settings.effect, settings.speed = len(SOFT_EFFECTS) + 1, 70   # "Built-in: Jump: 7 colors"
    fx.activate(0.0)
    assert link.last("mode") == Proto(0).effect(0x88)
    assert link.last("spd") == Proto(0).speed(70)
    assert fx.tick(1.0) is None and out.shown is None
