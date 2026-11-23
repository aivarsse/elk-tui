"""Static colour and effects (software effects run here, built-in ones on the controller)."""
import math
import random

from .color import PRESETS, base_rgb, clamp, hsv_rgb, lerp, mix, scale
from .device import BUILTIN_EFFECTS
from .settings import Settings


SOFT_EFFECTS = {
    "Breathing": "Your colour fades in and out.",
    "Rainbow": "Smooth trip around the colour wheel.",
    "Color fade": "Crossfades through the preset colours.",
    "Candle": "Warm, flickering flame.",
    "Strobe": "Your colour flashing. Capped by the flash limit.",
    "Police": "Red/blue double flashes. Capped by the flash limit.",
    "Lightning": "Dim night sky with random lightning strikes.",
}

EFFECTS = [(n, None) for n in SOFT_EFFECTS] + [(f"Built-in: {n}", c) for c, n in BUILTIN_EFFECTS]

class ColorSource:
    def __init__(self, settings):
        self.s = settings

    def activate(self, now):
        pass

    def deactivate(self):
        pass

    def tick(self, now):
        return base_rgb(self.s)

class EffectSource:
    PALETTE = [rgb for _, rgb in PRESETS.values() if rgb != (255, 255, 255)]

    def __init__(self, settings, output, link, proto):
        self.s, self.output, self.link, self.proto = settings, output, link, proto
        self.t0 = 0.0
        self._last = 0.0

    def current(self):
        return EFFECTS[self.s.effect % len(EFFECTS)]

    def activate(self, now):
        self.t0 = self._last = now
        self._flame, self._flame_target, self._flame_next = 0.8, 0.8, now
        self._strike, self._next_strike = [], now + 1.0
        name, code = self.current()
        if code is not None:
            self.output.effect(code)
            self.link.send("spd", self.proto.speed(self.s.speed))

    def deactivate(self):
        pass

    def tick(self, now):
        name, code = self.current()
        if code is not None:
            return None  # the controller runs it
        s = self.s
        t, sp = now - self.t0, s.speed / 100
        dt = clamp(now - self._last, 0.0, 0.2)
        self._last = now
        base = base_rgb(s)
        cap = s.max_flashes if s.flash_limit else 1e9

        if name == "Breathing":
            x = (1 - math.cos(2 * math.pi * t / lerp(8.0, 1.0, sp))) / 2
            return scale(base, 0.03 + 0.97 * x * x)
        if name == "Rainbow":
            return hsv_rgb(t / lerp(60.0, 2.0, sp), 1, 1)
        if name == "Color fade":
            pos = t / lerp(10.0, 0.6, sp)
            i, f = int(pos), pos % 1.0
            f = f * f * (3 - 2 * f)  # smoothstep
            n = len(self.PALETTE)
            return mix(self.PALETTE[i % n], self.PALETTE[(i + 1) % n], f)
        if name == "Candle":
            if now >= self._flame_next:
                dip = random.random() < 0.06
                self._flame_target = random.uniform(0.3, 0.5) if dip else random.uniform(0.6, 1.0)
                self._flame_next = now + random.uniform(0.04, lerp(0.35, 0.1, sp))
            self._flame += (self._flame_target - self._flame) * (1 - math.exp(-dt / 0.07))
            return hsv_rgb(lerp(0.035, 0.1, self._flame), 0.95, self._flame)
        if name == "Strobe":
            hz = min(lerp(1.0, 12.0, sp), cap, s.rate / 2)
            return base if (t * hz) % 1.0 < 0.3 else (0, 0, 0)
        if name == "Police":
            cycle = max(lerp(1.6, 0.5, sp), 4 / cap)  # 4 flashes per cycle
            p = (t % cycle) / cycle
            if p < 0.1 or 0.15 <= p < 0.25:
                return (255, 0, 0)
            if 0.5 <= p < 0.6 or 0.65 <= p < 0.75:
                return (0, 40, 255)
            return (0, 0, 0)
        if name == "Lightning":
            sky = (6, 8, 30)
            if now >= self._next_strike:
                at = now
                self._strike = []
                for _ in range(random.randint(1, 3)):
                    self._strike.append((at, at + random.uniform(0.05, 0.12), random.uniform(0.6, 1.0)))
                    at += random.uniform(0.08, 0.25)
                self._next_strike = now + random.uniform(lerp(10, 1.5, sp), lerp(20, 4, sp))
            for a, b, k in self._strike:
                if a <= now < b:
                    return mix(sky, (210, 220, 255), k)
            return sky
        return base


Settings.limit("effect", len(EFFECTS))
