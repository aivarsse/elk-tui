"""Final stage for every colour: night light, flash limiter, calibration, de-duplication."""
import collections
import math
import threading
import time

from .color import luminance, scale, to8
from .nightlight import NEUTRAL_K, tint


class FlashLimiter:
    """Holds back luminance jumps beyond `max_flashes` per second (WCAG-style cap).

    Works on a luminance value (0..1) and returns the factor to scale the
    light by, so it serves a single colour and a whole strip alike."""
    FLASH_DELTA = 0.2   # luminance jump (0..1) within 250 ms that counts as a flash

    def __init__(self, settings):
        self.s = settings
        self.limited_at = 0.0    # last time something was held back
        self._lum = collections.deque()
        self._flashes = collections.deque()
        self._armed = True
        self._peak = 0.0

    def rate(self, now):
        return sum(1 for t in self._flashes if t > now - 1.0)

    def factor(self, L, now):
        while self._lum and self._lum[0][0] < now - 0.25:
            self._lum.popleft()
        while self._flashes and self._flashes[0] < now - 1.0:
            self._flashes.popleft()
        lo = min((l for _, l in self._lum), default=L)
        if not self._armed and L < self._peak - self.FLASH_DELTA:
            self._armed = True
        k = 1.0
        if self._armed and L - lo >= self.FLASH_DELTA:
            if not self.s.flash_limit or len(self._flashes) < self.s.max_flashes:
                self._flashes.append(now)
                self._armed = False
                self._peak = L
            else:
                target = lo + self.FLASH_DELTA * 0.9
                k = target / L
                L = target
                self.limited_at = now
        if not self._armed:
            self._peak = max(self._peak, L)
        self._lum.append((now, L))
        return k


DIM_REF = 0.1   # the level (10%) at which a channel's "dim" setting is judged


class Calibration:
    """Per-device colour correction, so different lights show the same colour.

    LEDs differ in two ways: at full level (one channel is stronger: fixed by
    the channel's *gain*, judged on white) and at low levels (a channel that
    is weak at full power can dominate when dim, e.g. a reddish glow: fixed by
    the channel's *dim* setting, judged on 10% grey). "dim" is how bright the
    channel is at 10% level, in % of linear; it is applied as a per-channel
    gamma, so full level is unchanged. Inputs at or below *black* go fully
    off. Settings keys are prefix + gain_r/g/b, dim_r/g/b, black."""
    KEYS = ("gain_r", "gain_g", "gain_b", "dim_r", "dim_g", "dim_b", "black")

    def __init__(self, settings, prefix=""):
        self.s, self.prefix = settings, prefix
        self._params = None
        self._lut = None
        self._black = 0

    def keys(self):
        return [self.prefix + k for k in self.KEYS]

    def _tables(self):
        p = tuple(getattr(self.s, k) for k in self.keys())
        if p != self._params:
            self._params, self._black = p, p[6]
            self._lut = [self._table(gain, dim) for gain, dim in zip(p[0:3], p[3:6])]
        return self._lut

    @staticmethod
    def _table(gain, dim):
        gamma = 1.0 + math.log(max(dim, 1) / 100) / math.log(DIM_REF)
        return [int(min(255, round(255 * (c / 255) ** gamma * gain / 100))) for c in range(256)]

    def __call__(self, rgb):
        lr, lg, lb = self._tables()
        r, g, b = to8(rgb)
        if max(r, g, b) <= self._black:
            return (0, 0, 0)
        return (lr[r], lg[g], lb[b])

    def frame(self, colors):
        """Calibrate a list of 8-bit colours (one lookup of the settings per frame)."""
        lr, lg, lb = self._tables()
        cut = self._black
        return [(0, 0, 0) if max(r, g, b) <= cut else (lr[r], lg[g], lb[b]) for r, g, b in colors]


class Output:
    FLASH_DELTA = FlashLimiter.FLASH_DELTA
    PATCH_SECONDS = 120.0

    def __init__(self, link, proto, settings, night=None):
        self.link = link
        self.night = night       # NightLight (or anything with .kelvin), optional
        self.proto = proto
        self.s = settings
        self.shown = None        # what the strip shows (before calibration); None = built-in effect
        self.limiter = FlashLimiter(settings)
        self._sent = None
        self._sent_at = 0.0
        self.cal = Calibration(settings, "")   # the Bluetooth controller's calibration
        self._patch = (None, 0.0)              # (test colour, until): shown on every output
        self._lock = threading.Lock()

    @property
    def limited_at(self):
        return self.limiter.limited_at

    def calibrate(self, rgb):
        return self.cal(rgb)

    def night_kelvin(self):
        """The night light temperature being applied, or None."""
        k = self.night.kelvin if (self.night is not None and self.s.night_light) else None
        return k if k and k != NEUTRAL_K else None

    def warm(self, rgb):
        k = self.night_kelvin()
        return tint(rgb, k, self.s.night_strength / 100) if k else rgb

    def show_patch(self, rgb, seconds=PATCH_SECONDS):
        """Show a calibration test colour on every output (None: back to live).
        Patches skip the night light and the flash limiter, so what is compared
        is the lights themselves; each output still applies its own calibration."""
        self._patch = (rgb, time.monotonic() + seconds) if rgb is not None else (None, 0.0)
        self.invalidate()

    def patch(self, now):
        """The calibration test colour while it is showing, else None."""
        rgb, until = self._patch
        return rgb if rgb is not None and now < until else None

    def invalidate(self):
        self._sent = None

    def flash_rate(self, now):
        return self.limiter.rate(now)

    def emit(self, rgb, now):
        with self._lock:
            if not self.s.power:
                return
            patch = self.patch(now)
            rgb = to8(patch) if patch is not None else self._limit(self.warm(to8(rgb)), now)
            self.shown = rgb
            cal = self.calibrate(rgb)
            if (self._sent is not None and now - self._sent_at < 2.0
                    and sum(abs(a - b) for a, b in zip(cal, self._sent)) < 3):
                return
            self._sent, self._sent_at = cal, now
            self.link.send("mode", self.proto.color(*cal))

    def effect(self, code):
        with self._lock:
            self.shown = None
            self._sent = None
            if self.s.power:
                self.link.send("mode", self.proto.effect(code))

    def _limit(self, rgb, now):
        k = self.limiter.factor(luminance(rgb), now)
        return rgb if k == 1.0 else scale(rgb, k)
