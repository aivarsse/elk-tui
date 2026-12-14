import math
import threading
import time

import pytest

from elk_tui.color import rgb_hsv
from elk_tui.screen import ScreenError, ScreenSource
from elk_tui.screen.analyze import color_groups, find_crop, group_color, pick_group
from elk_tui.screen.capture import capture_order, make_grabber
from elk_tui.screen.wlroots import parse_ppm


def grid(fn, w=64, h=36):
    return [[fn(i, j) for i in range(w)] for j in range(h)]


def analyze_frame(rows, letterbox, prev_crop=(0, 0, 0, 0)):
    """One frame, no history: (rgb, average brightness, crop)."""
    crop = find_crop(rows, prev_crop) if letterbox else (0, 0, 0, 0)
    groups = color_groups(rows, crop)
    return group_color(groups, pick_group(groups)), groups.avg, crop


LETTERBOX = grid(lambda i, j: (0, 0, 0) if j < 5 or j >= 31 else (230, 120, 20))


def test_letterbox_is_detected_and_excluded():
    rgb, avg, crop = analyze_frame(LETTERBOX, True)
    assert crop == (5, 5, 0, 0)
    assert 0.05 < rgb_hsv(rgb)[0] < 0.11 and avg > 0.85


def test_ambient_mode_does_not_crop():
    _, avg, crop = analyze_frame(LETTERBOX, False)
    assert crop == (0, 0, 0, 0) and avg < 0.85


def test_pillarbox():
    frame = grid(lambda i, j: (0, 0, 0) if i < 8 or i >= 56 else (40, 200, 60))
    assert analyze_frame(frame, True)[2] == (0, 0, 8, 8)


def test_saturated_area_wins_over_gray():
    frame = grid(lambda i, j: (20, 60, 255) if i < 13 and j < 8 else (128, 128, 128))
    h, s, _ = rgb_hsv(analyze_frame(frame, True)[0])
    assert 0.6 < h < 0.67 and s > 0.4


def test_black_frame_keeps_previous_crop():
    assert analyze_frame(grid(lambda i, j: (0, 0, 0)), True, (5, 5, 0, 0))[2] == (5, 5, 0, 0)


def test_crop_is_at_most_40_percent():
    frame = grid(lambda i, j: (255, 255, 255) if j == 35 else (0, 0, 0))
    assert analyze_frame(frame, True)[2][0] <= 14


def test_movie_dims_dark_scenes(settings):
    src = ScreenSource(settings)
    assert max(src._color((40, 30, 60), 0.05)) < 50
    assert max(src._color((200, 150, 255), 0.6)) > 240


def solid(c):
    return grid(lambda i, j: c)


def feed(src, frames, t0=0.0, fps=30):
    """Run frames through capture analysis + smoothing; [(t, rgb)] as sent to the LEDs."""
    out = []
    for n, rows in enumerate(frames):
        t = t0 + n / fps
        src.process_frame(rows, t)
        out.append((t, src.tick(t)))
    return out


def hue_deg(rgb):
    return rgb_hsv(rgb)[0] * 360


def hue_dist(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


RED, BLUE = (210, 50, 60), (60, 90, 210)


def test_scene_cut_snaps(settings):
    src = ScreenSource(settings)
    feed(src, [solid((200, 40, 20))] * 10)
    _, rgb = feed(src, [solid((20, 60, 200))], t0=1.0)[0]
    assert list(rgb) == list(src.target)                     # follows the cut on its first frame


def test_change_within_a_scene_eases(settings):
    src = ScreenSource(settings)
    feed(src, [solid((100, 100, 160))] * 10)
    _, rgb = feed(src, [solid((100, 125, 185))], t0=1.0)[0]   # no cut: same scene, a bit brighter
    assert list(rgb) != list(src.target)


def test_flicker_stays_smoothed(settings):
    src = ScreenSource(settings)
    out = feed(src, [solid((120, 100, 160) if n % 2 else (126, 106, 166)) for n in range(150)])
    reds = [rgb[0] for _, rgb in out[50:]]
    assert max(reds) - min(reds) <= 1


def test_two_colors_never_blend_into_a_third(settings):
    """Red and blue sharing the screen: the light is red or blue, never purple,
    and doesn't flip while the boundary drifts."""
    src = ScreenSource(settings)
    frames = []
    for n in range(300):
        edge = int(64 * (0.5 + 0.15 * math.sin(2 * math.pi * 0.2 * n / 30)))
        frames.append(grid(lambda i, j, e=edge: RED if i < e else BLUE))
    hues = [hue_deg(rgb) for _, rgb in feed(src, frames)[30:]]
    assert all(min(hue_dist(h, hue_deg(RED)), hue_dist(h, hue_deg(BLUE))) < 25 for h in hues)
    assert sum(1 for a, b in zip(hues, hues[1:]) if hue_dist(a, b) > 45) == 0


def test_dominant_color_is_on_screen():
    rows = grid(lambda i, j: RED if i < 32 else BLUE)
    rgb = analyze_frame(rows, False)[0]
    assert min(hue_dist(hue_deg(rgb), hue_deg(RED)), hue_dist(hue_deg(rgb), hue_deg(BLUE))) < 15


def test_a_new_dominant_color_takes_over(settings):
    """A red character walks in and fills most of a blue frame: the light follows."""
    src = ScreenSource(settings)
    frames = []
    for n in range(240):
        t = n / 30
        edge = int(64 * (0.05 if t < 3 else min(0.7, 0.05 + 0.65 * (t - 3))))
        frames.append(grid(lambda i, j, e=edge: RED if i < e else (90, 165, 230)))
    out = feed(src, frames)
    switched = next(t for t, rgb in out if t > 3 and hue_dist(hue_deg(rgb), hue_deg(RED)) < 20)
    assert switched - 3 < 2.5


def test_stale_color_is_dropped_when_others_take_turns(settings):
    """Red shrinks to a speck while yellow and cyan take turns being biggest:
    the light must not stay stuck on red."""
    src = ScreenSource(settings)
    frames = []
    for n in range(150):
        big = (240, 220, 40) if (n // 9) % 2 else (40, 210, 220)
        frames.append(grid(lambda i, j, b=big: RED if (n < 30 or (i < 2 and j < 2)) and i < 40
                           else b if i >= 20 else (50, 45, 60)))
    out = feed(src, frames)
    assert hue_dist(hue_deg(out[-1][1]), hue_deg(RED)) > 30


def test_near_gray_scene_gets_no_random_tint(settings):
    import random
    rnd = random.Random(2)
    src = ScreenSource(settings)
    frames = [grid(lambda i, j: tuple(max(0, min(255, c + rnd.randint(-8, 8))) for c in (70, 66, 74)))
              for _ in range(90)]
    sats = [rgb_hsv(rgb)[1] for _, rgb in feed(src, frames)[30:]]
    assert max(sats) < 0.3


def test_calmness_follows_smoothing(settings):
    src = ScreenSource(settings)
    settings.smoothing = 50
    assert src.calmness() == pytest.approx((2.0, 0.8))
    settings.smoothing = 0
    stick, persist = src.calmness()
    assert stick < 1.5 and persist < 0.2


def test_portal_wait_frame_wakes_on_new_frames():
    from elk_tui.screen.portal import PortalGrabber
    g = object.__new__(PortalGrabber)                         # no D-Bus: only the frame signal
    g._cond, g._seq, g._seen, g._ended = threading.Condition(), 0, 0, None

    def frame():
        with g._cond:
            g._seq += 1
            g._cond.notify_all()
    t = time.monotonic()
    assert g.wait_frame(0.05) is False and time.monotonic() - t >= 0.05
    threading.Timer(0.02, frame).start()
    t = time.monotonic()
    assert g.wait_frame(1.0) is True and time.monotonic() - t < 0.2
    frame()                                                   # arrives while nobody is waiting
    assert g.wait_frame(0.0) is True                          # not lost
    assert g.wait_frame(0.0) is False                         # and handed out only once


def test_ppm_parser():
    assert parse_ppm(b"P6\n# c\n2 1\n255\n" + bytes(range(1, 7))) == (2, 1, bytes(range(1, 7)))


@pytest.mark.parametrize("env, order", [
    ({}, ["mss"]),
    ({"WAYLAND_DISPLAY": "w", "XDG_CURRENT_DESKTOP": "KDE"}, ["portal"]),
    ({"WAYLAND_DISPLAY": "w", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, ["portal"]),
    ({"WAYLAND_DISPLAY": "w", "XDG_CURRENT_DESKTOP": "sway"}, ["grim", "portal"]),
])
def test_capture_order(monkeypatch, env, order):
    for k in ("WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert capture_order() == order
    assert capture_order("mss") == ["mss"]


def test_kde_without_gstreamer_says_what_to_install(monkeypatch, settings):
    monkeypatch.setenv("WAYLAND_DISPLAY", "w")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(ScreenError, match="GStreamer|jeepney"):
        make_grabber(settings)


def test_no_display_gives_a_clear_error(monkeypatch, settings):
    pytest.importorskip("mss")
    for k in ("WAYLAND_DISPLAY", "DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ScreenError, match="cannot capture"):
        make_grabber(settings, prefer="mss")


def test_color_cache_gives_the_same_results():
    import colorsys
    import random
    from elk_tui.screen import analyze
    rnd = random.Random(3)
    rows = [[tuple(rnd.randrange(256) for _ in range(3)) for _ in range(64)] for _ in range(36)]
    analyze._CLASS.clear()
    cold = analyze.color_groups(rows)
    warm = analyze.color_groups(rows)
    assert cold.strength == warm.strength and cold.avg == warm.avg
    for p in [rows[0][0], (200, 30, 40), (10, 10, 10), (120, 118, 122)]:
        k, w, v = analyze._classify(p)
        mx = max(p)
        if mx >= 25 and (mx - min(p)) / mx >= analyze.MIN_SAT:
            assert k == int(colorsys.rgb_to_hsv(*p)[0] * analyze.HUE_BINS) % analyze.HUE_BINS
    analyze._CLASS_MAX, saved = 10, analyze._CLASS_MAX
    analyze._CLASS.clear()
    try:
        analyze.color_groups(rows)
        assert len(analyze._CLASS) <= 10            # bounded on noisy video
    finally:
        analyze._CLASS_MAX = saved


def test_probe_diff():
    from elk_tui.screen.analyze import probe_diff
    assert probe_diff([0, 0, 0], [0, 0, 0]) == 0
    assert probe_diff([0, 0, 0], [255, 255, 255]) == 1.0
    assert probe_diff([], [1]) == 1.0


class ProbeGrabber:
    """Stand-in for MssGrabber: the probe sees a cut after `cut_after` calls."""

    def __init__(self, cut_after):
        self.calls, self.cut_after = 0, cut_after

    def probe(self, gw=64):
        self.calls += 1
        return [255] * 9 if self.calls > self.cut_after else [0] * 9

    def probe_ref(self, rows):
        return [0] * 9


def test_probe_triggers_an_early_capture(settings):
    src = ScreenSource(settings)
    rows = solid((0, 0, 0))
    t0 = time.monotonic()
    src._wait_or_cut(ProbeGrabber(cut_after=2), t0, rows)
    took = time.monotonic() - t0
    assert took < 0.6 / src.CAPTURE_FPS and src.probe_hits == 1   # well before the regular capture


def test_no_cut_waits_for_the_regular_capture(settings):
    src = ScreenSource(settings)
    t0 = time.monotonic()
    src._wait_or_cut(ProbeGrabber(cut_after=10 ** 6), t0, solid((0, 0, 0)))
    assert time.monotonic() - t0 >= 0.9 / src.CAPTURE_FPS and src.probe_hits == 0


def test_dark_scene_glow_is_the_same_for_every_light(settings):
    """A black screen: the controller's color and every key zone get the same
    neutral glow, not a hue made up from compression noise."""
    from elk_tui.screen.zones import zone_colors
    src = ScreenSource(settings)
    noisy_black = grid(lambda i, j: (3 + i % 3, 2, 6 + j % 4))   # bluish noise near black
    single = src._color((0, 0, 0), 0.0)
    zones = zone_colors(noisy_black, [(0, 16, 0, 9), (16, 64, 20, 36)], 1.3, settings.dark_glow / 100)
    assert single == (10, 10, 10)
    for r, g, b in zones:
        assert max(r, g, b) - min(r, g, b) <= 1 and 9 <= r <= 11
    settings.dark_glow = 0
    assert src._color((0, 0, 0), 0.0) == (0, 0, 0)
    r, g, b = zone_colors(noisy_black, [(0, 16, 0, 9)], 1.3, 0.0)[0]
    assert r == g == b and r <= 12                                    # dark gray, no tint


def test_dim_but_real_colors_keep_their_hue(settings):
    from elk_tui.screen.zones import zone_colors
    navy = grid(lambda i, j: (10, 20, 70))
    r, g, b = zone_colors(navy, [(0, 64, 0, 36)], 1.3, 0.04)[0]
    assert b > 2 * r and b > g
