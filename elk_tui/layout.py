"""Where each LED of an addressable strip sits around the screen.

Positions are described as seen from the front of the monitor. Around the
perimeter the sides run counter-clockwise: bottom (left to right), right
(bottom to top), top (right to left), left (top to bottom). The strip's
first LED is next to `start` (a corner), runs clockwise or counter-clockwise,
and `offset` moves the start further along (e.g. a strip that begins in the
middle of the bottom edge). Pure logic, no I/O.
"""
from dataclasses import dataclass
from typing import List, Tuple

SIDES = ("bottom", "right", "top", "left")       # counter-clockwise order
CORNERS = ("bottom-left", "bottom-right", "top-right", "top-left")  # where each side starts (ccw)
SIDE_COLOR = {"bottom": (255, 0, 0), "right": (0, 255, 0), "top": (0, 0, 255), "left": (255, 255, 255)}
FIRST_LED_COLOR = (255, 200, 0)


@dataclass(frozen=True)
class Layout:
    bottom: int = 0
    right: int = 0
    top: int = 0
    left: int = 0
    start: str = "bottom-left"
    direction: str = "ccw"   # "cw" or "ccw", as seen from the front
    offset: int = 0

    @classmethod
    def from_settings(cls, s):
        return cls(s.leds_bottom, s.leds_right, s.leds_top, s.leds_left, s.strip_start, s.strip_dir, s.strip_offset)

    @property
    def count(self):
        return self.bottom + self.right + self.top + self.left

    def positions(self) -> List[Tuple[str, float]]:
        """(side, t) for every LED in strip order; t runs 0..1 along the side
        in counter-clockwise direction."""
        ccw = []
        for side in SIDES:
            n = getattr(self, side)
            ccw += [(side, (i + 0.5) / n) for i in range(n)]
        total = len(ccw)
        if total == 0:
            return []
        counts = [getattr(self, side) for side in SIDES]
        s = sum(counts[:CORNERS.index(self.start)]) if self.start in CORNERS else 0
        if self.direction == "cw":
            order = [ccw[(s - 1 - k) % total] for k in range(total)]
        else:
            order = [ccw[(s + k) % total] for k in range(total)]
        o = self.offset % total
        return order[o:] + order[:o]

    def test_pattern(self):
        """A frame that shows the layout: each side in its own colour, the strip's
        first LED (and so where data enters) in yellow."""
        frame = [SIDE_COLOR[side] for side, _ in self.positions()]
        if frame:
            frame[0] = FIRST_LED_COLOR
        return frame


def zone_regions(positions, gw, gh, crop=(0, 0, 0, 0), depth=0.15):
    """For each LED, the block of the capture grid it represents:
    (x0, x1, y0, y1), half-open, within the picture area (inside letterbox
    bars). `depth` is how far into the picture each zone reaches (fraction
    of the picture's height for top/bottom LEDs, width for side LEDs)."""
    top, bottom, left, right = crop
    X0, X1, Y0, Y1 = left, gw - right, top, gh - bottom
    W, H = max(1, X1 - X0), max(1, Y1 - Y0)
    per_side = {}
    for side, _ in positions:
        per_side[side] = per_side.get(side, 0) + 1
    regions = []
    for side, t in positions:
        n = per_side[side]
        if side in ("bottom", "top"):
            span = max(1.0, W / n * 1.5)                     # a bit wider than the LED pitch: smoother
            cx = X0 + (t if side == "bottom" else 1 - t) * W
            x0, x1 = int(cx - span / 2), int(cx + span / 2 + 0.999)
            d = max(1, round(H * depth))
            y0, y1 = (Y1 - d, Y1) if side == "bottom" else (Y0, Y0 + d)
        else:
            span = max(1.0, H / n * 1.5)
            cy = Y0 + ((1 - t) if side == "right" else t) * H
            y0, y1 = int(cy - span / 2), int(cy + span / 2 + 0.999)
            d = max(1, round(W * depth))
            x0, x1 = (X1 - d, X1) if side == "right" else (X0, X0 + d)
        regions.append((max(X0, x0), min(X1, max(x1, x0 + 1)), max(Y0, y0), min(Y1, max(y1, y0 + 1))))
    return regions


def key_regions(keys, gw, gh, crop=(0, 0, 0, 0), mode="edge", depth=0.15):
    """Capture-grid regions for keyboard keys (x, y in 0..1 on the keyboard).

    mode "edge":   each key shows the bottom edge of the picture above it, so the
                   keyboard continues the strip's bottom LEDs (a left-right gradient)
    mode "screen": the keyboard is a tiny copy of the picture (top row = top)."""
    top, bottom, left, right = crop
    X0, X1, Y0, Y1 = left, gw - right, top, gh - bottom
    W, H = max(1, X1 - X0), max(1, Y1 - Y0)
    regions = []
    for _, _, x, y in keys:
        span = max(1.0, W / 16 * 1.5)
        cx = X0 + x * W
        x0, x1 = int(cx - span / 2), int(cx + span / 2 + 0.999)
        if mode == "screen":
            h = max(1.0, H / 6 * 1.2)
            cy = Y0 + (y * 5 + 0.5) / 6 * H
            y0, y1 = int(cy - h / 2), int(cy + h / 2 + 0.999)
        else:
            d = max(1, round(H * depth))
            y0, y1 = Y1 - d, Y1
        x0, y0 = max(X0, x0), max(Y0, y0)
        regions.append((x0, min(X1, max(x1, x0 + 1)), y0, min(Y1, max(y1, y0 + 1))))
    return regions
