"""Real cava fed by a synthetic drum track through a FIFO (real time, ~1 minute)."""
import os
import statistics
import subprocess
import sys
import time

import pytest
from helpers import FAKES, require_tools, wait_for

from elk_tui.music import Music

pytestmark = pytest.mark.integration


@pytest.fixture
def music(tmp_path, settings):
    require_tools("cava")
    fifo = str(tmp_path / "audio.fifo")
    os.mkfifo(fifo)
    procs = []

    def start(pattern, bpm=128, **kw):
        for k, v in kw.items():
            setattr(settings, k, v)
        procs.append(subprocess.Popen([sys.executable, os.path.join(FAKES, "synth.py"), fifo, str(bpm), pattern],
                                      stderr=subprocess.DEVNULL))
        m = Music(settings, dict(input_method="fifo", source=fifo))
        log = {"onsets": [], "fires": [], "states": []}
        orig = m.process

        def process(bars, now):
            beats = m.beats
            fire = orig(bars, now)
            if m.beats != beats:
                log["onsets"].append(now)
            if fire:
                log["fires"].append(now)
            log["states"].append((now, m.sections.state))
            return fire
        m.process = process
        m.activate(time.monotonic())
        procs.append(m)
        return m, log, time.monotonic()
    yield start
    for p in procs:
        (p.deactivate if isinstance(p, Music) else p.kill)()


def test_tempo_lock_and_latency(music):
    m, log, t0 = music("14k", latency_ms=60, dynamics=False)
    time.sleep(10)
    # Real-time audio through cava jitters on a busy machine; the exact tempo maths
    # is checked precisely in test_beats.py with synthetic frames.
    assert m.tracker.locked(time.monotonic()) and abs(m.tracker.bpm - 128) < 3
    late = [o for o in log["onsets"] if o - t0 > 5]
    offsets = [min(log["fires"], key=lambda f: abs(f - o)) - o for o in late]
    assert abs(statistics.mean(offsets) + 0.060) < 0.025 and statistics.pstdev(offsets) < 0.025


def test_breakdown_and_drop(music):
    m, log, t0 = music("9k,7p,8k", dynamics=True)
    time.sleep(21)

    def first(state, after):
        return next((t - t0 for t, st in log["states"] if st == state and t - t0 > after), None)
    assert 10.5 < first("breakdown", 5) < 13.5
    assert 16 < first("drop", 12) < 18.5


def test_killed_cava_restarts(music):
    m, _, _ = music("20k")
    assert wait_for(lambda: m.status == "listening", 5)
    subprocess.run(["pkill", "-9", "-x", "cava"])
    assert wait_for(lambda: "restarting" in m.status, 3)
    assert wait_for(lambda: m.status == "listening", 6)
