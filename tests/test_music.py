"""The Music source fed with synthetic frames through Music.process (no cava)."""
import statistics

import pytest
from helpers import kick_frames

from elk_tui.music import Music


def play(settings, bpm=128, seconds=12, kicks_on=lambda t: True):
    m = Music(settings, {})
    onsets, fires, outs = [], [], []
    for t, bars, _ in kick_frames(bpm, seconds, kicks_on=kicks_on):
        beats = m.beats
        if m.process(bars, t):
            fires.append(t)
        if m.beats != beats:
            onsets.append(t)
        outs.append((t, m.out, m.sections.state))
    return m, onsets, fires, outs


@pytest.mark.parametrize("latency_ms", [0, 60, 150])
def test_locked_beats_fire_early_by_the_latency(settings, latency_ms):
    settings.latency_ms, settings.dynamics = latency_ms, False
    m, onsets, fires, _ = play(settings)
    late = onsets[8:]   # after the tempo has locked
    offsets = [min(fires, key=lambda f: abs(f - o)) - o for o in late]
    assert abs(statistics.mean(offsets) + latency_ms / 1000) < 0.02
    assert statistics.pstdev(offsets) < 0.02


@pytest.mark.parametrize("mode", range(len(Music.MODES)))
def test_every_mode_outputs_valid_colours(settings, mode):
    settings.music_mode = mode
    _, _, _, outs = play(settings, seconds=4)
    assert all(len(rgb) == 3 and all(0 <= c <= 255 for c in rgb) for _, rgb, _ in outs)


def test_drop_gives_a_white_burst(settings):
    _, _, _, outs = play(settings, seconds=20, kicks_on=lambda t: not 8 <= t < 15)
    drop = [rgb for t, rgb, st in outs if st == "drop"]
    assert drop and drop[0] == (255, 255, 255)


def test_breakdown_keeps_some_light(settings):
    settings.music_mode = Music.MODES.index("Beat flash")
    _, _, _, outs = play(settings, seconds=16, kicks_on=lambda t: t < 8)
    assert all(max(rgb) > 10 for t, rgb, st in outs if st == "breakdown")


def test_dynamics_off_means_no_sections_effects(settings):
    settings.dynamics = False
    settings.music_mode = Music.MODES.index("Beat flash")
    _, _, _, outs = play(settings, seconds=16, kicks_on=lambda t: t < 8)
    assert min(max(rgb) for t, rgb, _ in outs if t > 13) < 10   # dark: nothing keeps it alive
