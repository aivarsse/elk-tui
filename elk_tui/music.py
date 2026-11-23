"""Music source: cava bars -> beat analysis -> colour.

The colour of each mode is a small function of a `Visual` snapshot; to add a
mode, write one and add it to RENDERERS. Drops and breakdowns (Dynamics) are
applied on top of whichever mode is active.
"""
import math
import random
import threading
import time
from dataclasses import dataclass

from .audio import Cava
from .beats import BandGain, BeatScheduler, BeatTracker, OnsetDetector, Sections, split_bands
from .color import base_rgb, clamp, hsv_rgb, mix, scale, to8
from .settings import Settings

FLOOR = 0.03           # lights never go fully dark
GOLDEN = 0.6180339887  # hue step per beat: consecutive colours stay far apart


def level(x):
    """0..1 -> LED level: a floor plus gamma 2, since LED brightness looks non-linear."""
    return FLOOR + (1 - FLOOR) * x * x


@dataclass
class Visual:
    """What a mode's colour function gets each frame (levels are 0..1)."""
    base: tuple   # the user's colour
    bass: float
    mid: float
    high: float
    env: float    # bass envelope: instant attack, ~120 ms release
    flash: float  # 1.0 on each shown beat, decaying over ~100 ms
    hue: float    # 0..1, advances by GOLDEN on each shown beat


def pulse(v):
    return scale(v.base, level(v.env))


def beat_flash(v):
    return scale(v.base, level(v.flash))


def hue_on_beat(v):
    return hsv_rgb(v.hue, 1.0, level(v.env))


def spectrum(v):
    return to8((255 * level(v.bass), 255 * level(v.mid), 255 * level(v.high)))


RENDERERS = {"Pulse": pulse, "Beat flash": beat_flash, "Hue on beat": hue_on_beat, "Spectrum": spectrum}
MULTICOLOUR = {"Hue on beat", "Spectrum"}  # modes whose breakdown drift changes hue


def drop_look(v, white):
    """Every beat a new colour at full level, plus a white burst as the drop hits."""
    rgb = hsv_rgb(v.hue, 1.0, level(max(v.flash, 0.5 * v.env)))
    return mix(rgb, (255, 255, 255), white) if white > 0.01 else rgb


def breakdown_look(v, mode, drift, now):
    """A slowly drifting colour that breathes, so the room stays alive without a kick."""
    breath = (1 - math.cos(2 * math.pi * now / 6.0)) / 2
    amb = 0.06 + 0.22 * breath + 0.25 * v.mid
    if mode in MULTICOLOUR:
        return hsv_rgb(v.hue + drift, 0.85, amb)
    return scale(v.base, amb)


class Music:
    MODES = list(RENDERERS)

    def __init__(self, settings, cava_kwargs, kick=lambda: None):
        self.s = settings
        self.kick = kick
        self.cava = Cava(self.on_frame, **cava_kwargs)
        self.gain = BandGain()
        self.onsets = OnsetDetector()
        self.tracker = BeatTracker()
        self.sections = Sections()
        self.scheduler = BeatScheduler()
        self.bars = []
        self.out = None
        self.beats = 0          # detected onsets
        self.fired = 0          # shown beats (predicted or detected)
        self._active = False
        self._lock = threading.Lock()  # on_frame (cava thread) vs reset (engine thread)
        self._reset()

    @property
    def status(self):
        return self.cava.status

    @property
    def last_fire(self):
        return self.scheduler.last_fire

    def _reset(self):
        with self._lock:
            self.gain = BandGain()
            self.onsets.reset()
            self.tracker.reset()
            self.sections.reset()
            self.scheduler.reset()
            self._env = 0.0
            self._flash = 0.0
            self._white = 0.0
            self._hue = random.random()
            self._drift = 0.0
            self._t = time.monotonic()
            self.out = None

    # ---- Source interface ----
    def activate(self, now):
        if not self._active or not self.cava.proc:
            self._reset()
            self._active = True
            self.cava.start()

    def deactivate(self):
        self._active = False
        self.cava.stop()
        self.bars = []
        self.out = None

    def tick(self, now):
        return self.out

    # ---- analysis ----
    def on_frame(self, bars):
        """Called by cava's reader thread for every frame."""
        if not self._active:
            return
        with self._lock:
            fire = self.process(bars, time.monotonic())
        if fire:
            self.kick()  # send right away instead of waiting for the next engine tick

    def process(self, bars, now):
        """Analyse one frame of bars (0..1) at time `now` and update `out`.
        Returns True when a beat is shown. Usable without cava (tests, replays)."""
        s = self.s
        dt = clamp(now - self._t, 0.001, 0.1)
        self._t = now
        self.bars = bars

        raw = split_bands(bars)
        bass, mid, high = self.gain.update(raw, dt)
        self._env = max(bass, self._env * 0.5 ** (dt / 0.12))

        detected = self.onsets.update(now, dt, raw[0], s.sensitivity)
        if detected:
            self.beats += 1
            self.tracker.onset(now)
        locked = self.tracker.locked(now)
        self.sections.update(now, detected, raw[0], self.tracker.period if locked else None)
        if self.sections.state == "breakdown":
            locked = False  # the kick has stopped: don't keep predicting beats

        fire = self.scheduler.update(now, detected, self.tracker, locked, s.latency_ms / 1000)
        if fire:
            self.fired += 1
            self._flash = 1.0
            self._hue = (self._hue + GOLDEN) % 1.0
        self._flash *= 0.5 ** (dt / 0.1)

        dynamics = s.dynamics and self.sections.state != "normal"
        if s.dynamics and self.sections.just_dropped:
            self._white = self._flash = 1.0
            fire = True

        mode = self.MODES[s.music_mode % len(self.MODES)]
        v = Visual(base_rgb(s), bass, mid, high, self._env, self._flash, self._hue)
        rgb = RENDERERS[mode](v)
        if dynamics and self.sections.state == "drop":
            rgb = drop_look(v, self._white)
        elif dynamics and self.sections.state == "breakdown":
            self._drift += dt / 25.0
            rgb = tuple(max(a, b) for a, b in zip(rgb, breakdown_look(v, mode, self._drift, now)))
        self._white *= 0.5 ** (dt / 0.15)
        self.out = rgb
        return fire


Settings.limit("music_mode", len(Music.MODES))
