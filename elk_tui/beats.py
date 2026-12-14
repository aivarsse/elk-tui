"""Beat analysis: bands, onsets, tempo, sections and when to show a beat.

Pure logic with an explicit clock (`now`, seconds) and no I/O, so every
piece can be tested by feeding it synthetic frames.
"""
import collections
import math
import statistics

from .color import clamp


def split_bands(bars):
    """cava bars (0..1, low to high frequency) -> raw (bass, mid, high).

    Bass is the loudest of the lowest 3/16 of the bars (kick drums), mid and
    high are averages, so a single loud bar doesn't dominate them."""
    n = len(bars)
    b_end = max(1, n * 3 // 16)
    m_end = max(b_end + 1, n * 9 // 16)
    return (max(bars[:b_end]),
            sum(bars[b_end:m_end]) / max(1, m_end - b_end),
            sum(bars[m_end:]) / max(1, n - m_end))


class BandGain:
    """Per-band automatic gain: divides by a slowly decaying peak (2 s half-life)."""

    def __init__(self):
        self.peaks = [0.1, 0.1, 0.1]

    def update(self, bands, dt):
        out = []
        for i, v in enumerate(bands):
            self.peaks[i] = max(v, self.peaks[i] * 0.5 ** (dt / 2.0), 0.08)
            out.append(clamp(v / self.peaks[i], 0.0, 1.0))
        return tuple(out)


class OnsetDetector:
    """Kick detection on the raw bass level.

    An onset is a jump above the lowest level of the last 120 ms, measured
    against the recent dynamic range (decaying high/low, 1.5 s half-life), so
    fast tempos whose bass never falls far between kicks still register.
    The level must fall back before the next onset can fire."""

    WINDOW = 0.12      # s: look-back for the "valley" before a kick
    REFRACTORY = 0.15  # s: minimum time between onsets
    MIN_RISE = 0.05    # absolute rise, so tiny wobbles in quiet parts don't count

    def __init__(self):
        self.reset()

    def reset(self):
        self.hist = collections.deque()
        self.hi = self.lo = None
        self.armed = True
        self.last = -1e9

    def update(self, now, dt, level, sensitivity):
        if self.hi is None:
            self.hi = self.lo = level
        k = 1 - 0.5 ** (dt / 1.5)
        self.hi = max(level, self.hi - (self.hi - level) * k)
        self.lo = min(level, self.lo + (level - self.lo) * k)
        span = max(self.hi - self.lo, 0.15)
        self.hist.append((now, level))
        while self.hist[0][0] < now - self.WINDOW:
            self.hist.popleft()
        rise = level - min(v for _, v in self.hist)
        onset = rise / span
        margin = 0.1 + 0.5 * (1 - sensitivity / 100)  # sensitivity 100 -> 0.10, 0 -> 0.60
        if onset < margin * 0.5:
            self.armed = True
        if self.armed and onset > margin and rise > self.MIN_RISE and now - self.last > self.REFRACTORY:
            self.armed = False
            self.last = now
            return True
        return False


class BeatTracker:
    MIN_P, MAX_P = 0.3, 1.0  # 60-200 BPM

    def __init__(self):
        self.reset()

    def reset(self):
        self.onsets = collections.deque(maxlen=17)
        self.period = None
        self.conf = 0.0
        self.anchor = None
        self.last_onset = -1e9

    def onset(self, t):
        if self.period and self.anchor is not None:
            k = round((t - self.anchor) / self.period)
            pred = self.anchor + k * self.period
            err = t - pred
            # Phase-locked loop: nudge the grid toward on-grid onsets, re-anchor on big misses.
            self.anchor = pred + 0.3 * err if abs(err) < 0.2 * self.period else t
        else:
            self.anchor = t
        self.onsets.append(t)
        self.last_onset = t

        ivs = []
        o = list(self.onsets)
        for a, b in zip(o, o[1:]):
            iv = b - a
            if iv > 2.5:
                continue  # a gap, not a tempo
            while iv < self.MIN_P:
                iv *= 2   # off-beat detection -> fold to the beat
            while iv > self.MAX_P:
                iv /= 2   # missed beats -> fold
            ivs.append(iv)
        if len(ivs) >= 4:
            med = statistics.median(ivs)
            inliers = [iv for iv in ivs if abs(iv - med) < 0.06 * med]
            self.conf = len(inliers) / len(ivs)
            if len(inliers) >= 3:
                self.period = sum(inliers) / len(inliers)

    def locked(self, now):
        # Keeps predicting ("flywheel") for up to 8 beats after the last onset.
        return (self.period is not None and self.conf >= 0.5 and len(self.onsets) >= 6
                and now - self.last_onset < 8 * self.period)

    def beat_at_or_before(self, t):
        return self.anchor + math.floor((t - self.anchor) / self.period) * self.period

    @property
    def bpm(self):
        return 60 / self.period if self.period else None


class Sections:
    """Normal / breakdown (kick stopped) / drop (a strong kick returns after a long breakdown).

    Onsets fire on a kick's rising edge, so a candidate is confirmed only if
    the bass reaches STRONG within CONFIRM seconds. Weak hits during a
    breakdown (snare rolls and risers before a drop) don't end it."""

    STRONG = 0.5       # bass level of a real kick
    CONFIRM = 0.25     # s to reach it after the onset
    DROP_AFTER = 4.0   # s without a strong kick before its return counts as a drop

    def __init__(self):
        self.reset()

    def reset(self):
        self.state = "normal"
        self.last_onset = None   # last strong onset
        self.drop_until = 0.0
        self.just_dropped = False
        self._pending = None     # onset during a breakdown, awaiting confirmation

    def update(self, now, onset, strength, period):
        self.just_dropped = False
        if self._pending is not None:
            if strength >= self.STRONG:
                if self._pending - self.last_onset >= self.DROP_AFTER:
                    self.state = "drop"
                    self.drop_until = now + max(8.0, 16 * (period or 0.5))
                    self.just_dropped = True
                else:
                    self.state = "normal"
                self.last_onset = self._pending
                self._pending = None
            elif now - self._pending > self.CONFIRM:
                self._pending = None  # weak hit: still a breakdown
        if onset:
            if self.state == "breakdown":
                if self._pending is None:
                    self._pending = now
            else:
                self.last_onset = now
        if self.state == "drop" and now > self.drop_until:
            self.state = "normal"
        quiet_after = max(2.5, 4 * (period or 0.5))
        if (self.state != "breakdown" and self.last_onset is not None
                and now - self.last_onset > quiet_after):
            self.state = "breakdown"


class BeatScheduler:
    """Decides when to *show* a beat.

    With a locked tempo, beats are shown `latency` seconds before the
    predicted beat, cancelling the delay of detection, Bluetooth and the
    controller. Without a lock, beats are shown as they are detected."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.fired_beat = -1e9  # the predicted beat time last shown
        self.last_fire = 0.0    # wall time of the last shown beat

    def update(self, now, detected, tracker, locked, latency):
        fire = False
        if locked:
            target = now + latency
            b = tracker.beat_at_or_before(target)
            if b > self.fired_beat + 0.5 * tracker.period and target - b < 0.1:
                fire = True
                self.fired_beat = b
        elif detected and now - self.last_fire > 0.5 * (tracker.period or 0.3):
            fire = True
            self.fired_beat = now
        if fire:
            self.last_fire = now
        return fire
