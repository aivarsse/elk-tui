from helpers import FakeLink, flash_times, max_per_second

from elk_tui.color import luminance
from elk_tui.device import Proto
from elk_tui.output import Output


def make(settings):
    link = FakeLink()
    return link, Output(link, Proto(0), settings)


def test_white_balance_gains(settings):
    settings.gain_g, settings.gain_b = 50, 0
    link, out = make(settings)
    out.emit((200, 200, 200), 0.0)
    assert link.last("mode") == Proto(0).color(200, 100, 0)


def test_unchanged_colour_is_resent_only_every_2s(settings):
    link, out = make(settings)
    for i in range(100):
        out.emit((10, 20, 30), i * 0.04)
    assert 1 <= len(link.sent) <= 3


def strobe(settings, hz, seconds=5):
    link, out = make(settings)
    times, lums = [], []
    for i in range(int(seconds * 50)):
        t = i * 0.02
        out.emit((255, 255, 255) if (t * hz) % 1 < 0.5 else (0, 0, 0), t)
        times.append(t)
        lums.append(luminance(out.shown))
    return max_per_second(flash_times(times, lums)), out


def test_flash_limit_caps_strobe(settings):
    rate, out = strobe(settings, hz=10)
    assert rate <= 3 and out.limited_at > 0


def test_flash_limit_off_passes_strobe(settings):
    settings.flash_limit = False
    rate, _ = strobe(settings, hz=10)
    assert rate >= 9


def test_slow_fade_is_never_limited(settings):
    link, out = make(settings)
    for i in range(200):
        v = min(255, i * 3)
        out.emit((v, v, v), i * 0.02)
    assert out.shown == (255, 255, 255) and out.limited_at == 0.0


def test_power_off_sends_nothing(settings):
    settings.power = False
    link, out = make(settings)
    out.emit((1, 2, 3), 1.0)
    out.effect(0x87)
    assert link.sent == []


def test_calibration_defaults_change_nothing(settings):
    from elk_tui.output import Calibration
    cal = Calibration(settings, "kb_")
    assert all(cal((c, c, c)) == (c, c, c) for c in range(256))
    assert cal.frame([(1, 2, 3), (250, 0, 9)]) == [(1, 2, 3), (250, 0, 9)]


def test_calibration_dim_bends_only_low_levels(settings):
    from elk_tui.output import Calibration
    settings.kb_dim_r, settings.kb_dim_b = 50, 200
    cal = Calibration(settings, "kb_")
    r, g, b = cal((26, 26, 26))                       # the 10% patch
    assert abs(r - 13) <= 1 and g == 26 and abs(b - 52) <= 1
    assert cal((255, 255, 255)) == (255, 255, 255)    # full level unchanged
    lo, hi = cal((5, 5, 5)), cal((128, 128, 128))
    assert lo[0] < lo[1] < lo[2] and hi[0] < hi[1] < hi[2]


def test_calibration_gain_and_black_cutoff(settings):
    from elk_tui.output import Calibration
    settings.strip_gain_g, settings.strip_black = 50, 12
    cal = Calibration(settings, "strip_")
    assert cal((200, 200, 200)) == (200, 100, 200)
    assert cal((12, 10, 3)) == (0, 0, 0) and cal((13, 0, 0)) == (13, 0, 0)
    settings.strip_black = 0                           # settings are re-read every call
    assert cal((12, 10, 3)) == (12, 5, 3)


def test_each_device_has_its_own_calibration(settings):
    link, out = make(settings)
    settings.kb_gain_r = 0
    out.emit((200, 200, 200), 0.0)
    assert link.last("mode") == Proto(0).color(200, 200, 200)
