"""Per-key colors for the keyboard: each key shows a region of the picture.
Pure logic, no I/O."""
import math

from ..color import clamp, hsv_rgb, rgb_hsv

DARK_V = 0.1     # below this brightness a region's hue is mostly noise: fade it to gray
_W = {}          # exact (r, g, b) -> (weight, brightness), cached like analyze._CLASS
_W_MAX = 65536


def key_regions(keys, gw, gh, crop=(0, 0, 0, 0), mode="edge", depth=0.15):
    """Capture-grid regions (x0, x1, y0, y1), half-open, for keys at (x, y) in
    0..1 on the keyboard, inside letterbox bars.

    mode "edge":   each key shows the bottom edge of the picture above it
                   (a left-right gradient); `depth` is the fraction of the height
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


def _weigh(p):
    r, g, b = p
    mx = max(r, g, b)
    v = mx / 255
    s = (mx - min(r, g, b)) / mx if mx else 0.0
    if len(_W) >= _W_MAX:
        _W.clear()
    c = _W[p] = (0.05 + v * (0.25 + s), v)  # saturated pixels count a bit more
    return c


def zone_colors(rows, regions, sat_boost=1.3, floor=0.0):
    """One color per region (x0, x1, y0, y1) of the capture grid.

    A region is small, so a weighted average is fine here (no risk of mixing
    far-apart colors of the whole screen). Brightness follows the region, so
    dark edges stay dark, but never below `floor` (the same dark-scene glow as
    the single color). Near-black regions lose their color: their hue is
    compression noise, and each kind of LED renders such dim tints differently."""
    out = []
    get = _W.get
    for x0, x1, y0, y1 in regions:
        W = R = G = B = vs = 0.0
        n = 0
        for j in range(y0, y1):
            for p in rows[j][x0:x1]:
                w, v = get(p) or _weigh(p)
                r, g, b = p
                W += w
                R += r * w
                G += g * w
                B += b * w
                vs += v
                n += 1
        if n == 0:
            out.append((0, 0, 0))
            continue
        h, s, _ = rgb_hsv((R / W, G / W, B / W))
        v = vs / n
        s = min(1.0, s * sat_boost) * clamp(v / DARK_V * 2 - 1, 0.0, 1.0)   # gray below DARK_V / 2
        out.append(hsv_rgb(h, s, clamp(v * 1.4, floor, 1.0)))
    return out


class ZoneSet:
    """Colors for the keyboard's keys: targets from each frame, smoothed per key
    like the single color."""

    def __init__(self):
        self.key = None        # what the regions were computed for
        self.regions = None
        self.target = None
        self.current = None
        self.cut = False
        self.t = 0.0

    def update(self, rows, key, make_regions, sat_boost, cut, floor=0.0):
        if key != self.key:
            self.key, self.regions = key, make_regions()
        self.target = zone_colors(rows, self.regions, sat_boost, floor)
        if cut:
            self.cut = True

    def tick(self, now, count, t_noise, t_scene, noise):
        """Smoothed colors, or None if there is no matching target. Scene cuts
        snap; differences below `noise` use t_noise, real changes t_scene."""
        tgt = self.target
        if tgt is None or len(tgt) != count:
            return None
        dt = clamp(now - self.t, 0.0, 0.5)
        self.t = now
        if self.current is None or len(self.current) != count or self.cut:
            self.current = [list(c) for c in tgt]
            self.cut = False
        else:
            a_noise = 1 - math.exp(-dt / t_noise) if t_noise > 0 else 1.0
            a_scene = 1 - math.exp(-dt / t_scene) if t_scene > 0 else 1.0
            for cur, t in zip(self.current, tgt):
                d = max(abs(cur[0] - t[0]), abs(cur[1] - t[1]), abs(cur[2] - t[2])) / 255
                a = a_noise if d < noise else a_scene
                cur[0] += (t[0] - cur[0]) * a
                cur[1] += (t[1] - cur[1]) * a
                cur[2] += (t[2] - cur[2]) * a
        return [tuple(int(clamp(round(x), 0, 255)) for x in c) for c in self.current]
