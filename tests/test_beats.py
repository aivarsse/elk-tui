"""Beat analysis with synthetic kick drums: fast, deterministic, no cava."""
import pytest
from helpers import kick_frames

from elk_tui.beats import BandGain, BeatTracker, OnsetDetector, Sections, split_bands


def detect(bpm, seconds=10, kicks_on=lambda t: True, sensitivity=50, **kw):
    det, tracker, onsets, kicks = OnsetDetector(), BeatTracker(), [], []
    for t, bars, started in kick_frames(bpm, seconds, kicks_on=kicks_on, **kw):
        if started:
            kicks.append(t)
        if det.update(t, 1 / 60, split_bands(bars)[0], sensitivity):
            onsets.append(t)
            tracker.onset(t)
    return onsets, kicks, tracker


@pytest.mark.parametrize("bpm", [90, 128, 174])
def test_every_kick_is_detected_once(bpm):
    onsets, kicks, _ = detect(bpm)
    assert len(onsets) == len(kicks)
    assert all(0 <= o - k < 0.05 for o, k in zip(onsets, kicks))   # within 3 frames


@pytest.mark.parametrize("bpm", [90, 128, 174])
def test_tempo_locks(bpm):
    onsets, _, tracker = detect(bpm)
    assert tracker.locked(onsets[-1]) and abs(tracker.bpm - bpm) < 1


def test_steady_bass_has_no_onsets():
    det = OnsetDetector()
    hits = sum(det.update(i / 60, 1 / 60, 0.6 + 0.01 * ((i * 7) % 3), 50) for i in range(600))
    assert hits == 0


def test_band_split_and_gain():
    bars = [0.9, 0.5, 0.2] + [0.4] * 6 + [0.1] * 7
    bass, mid, high = split_bands(bars)
    assert (bass, round(mid, 2), round(high, 2)) == (0.9, 0.4, 0.1)
    norm = BandGain().update((bass, mid, high), 1 / 60)
    assert all(0 <= v <= 1 for v in norm) and norm[0] == 1.0


def test_flywheel_stops_after_8_beats_without_kicks():
    _, _, tracker = detect(120, seconds=6)
    last = tracker.last_onset
    assert tracker.locked(last + 7 * 0.5) and not tracker.locked(last + 9 * 0.5)


def section_states(seconds, kicks_on, **kw):
    sections, states = Sections(), []
    onsets = set(detect(128, seconds=seconds, kicks_on=kicks_on, **kw)[0])
    for t, bars, _ in kick_frames(128, seconds, kicks_on=kicks_on, **kw):
        sections.update(t, t in onsets, split_bands(bars)[0], 60 / 128)
        states.append((t, sections.state))
    return states


def first(states, state, after):
    return next((t for t, s in states if s == state and t > after), None)


def test_breakdown_and_drop():
    states = section_states(25, kicks_on=lambda t: not 10 <= t < 17)
    assert 12 < first(states, "breakdown", 5) < 13.5
    assert 17.3 <= first(states, "drop", 15) < 17.5     # first kick after 17 s is at 17.34 s


def test_snare_roll_before_the_drop_does_not_cancel_it():
    states = section_states(25, kicks_on=lambda t: not 10 <= t < 17, snare_roll=lambda t: 15 <= t < 17)
    assert all(s == "breakdown" for t, s in states if 13 < t < 17.3)
    assert 17.3 <= first(states, "drop", 15) < 17.5


def test_short_pause_is_not_a_drop():
    states = section_states(16, kicks_on=lambda t: not 8 <= t < 11)   # 3 s gap: breakdown, then normal
    assert first(states, "breakdown", 5) and first(states, "drop", 5) is None
    assert states[-1][1] == "normal"


def test_no_drop_on_a_steady_track():
    sections = Sections()
    onsets, _, _ = detect(128, seconds=20)
    on = set(onsets)
    for t, bars, _ in kick_frames(128, 20):
        sections.update(t, t in on, split_bands(bars)[0], 60 / 128)
        assert sections.state == "normal"
