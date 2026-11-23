"""Per-LED colours for an addressable strip: each LED shows the picture next
to it. Pure logic, no I/O."""
from ..color import clamp, hsv_rgb, rgb_hsv

_W = {}          # exact (r, g, b) -> (weight, brightness), cached like analyze._CLASS
_W_MAX = 65536


def _weigh(p):
    r, g, b = p
    mx = max(r, g, b)
    v = mx / 255
    s = (mx - min(r, g, b)) / mx if mx else 0.0
    if len(_W) >= _W_MAX:
        _W.clear()
    c = _W[p] = (0.05 + v * (0.25 + s), v)  # saturated pixels count a bit more
    return c


DARK_V = 0.1     # below this brightness a region's hue is mostly noise: fade it to grey
                # (the single colour ignores pixels this dark too: analyze._classify)


def zone_colors(rows, regions, sat_boost=1.3, floor=0.0):
    """One colour per region (x0, x1, y0, y1) of the capture grid.

    A region is small, so a weighted average is fine here (no risk of mixing
    far-apart colours of the whole screen). Brightness follows the region, so
    dark edges stay dark, but never below `floor` (the same dark-scene glow as
    the single colour). Near-black regions lose their colour: their hue is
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
        s = min(1.0, s * sat_boost) * clamp(v / DARK_V * 2 - 1, 0.0, 1.0)   # grey below DARK_V / 2
        out.append(hsv_rgb(h, s, clamp(v * 1.4, floor, 1.0)))
    return out


class ZoneSet:
    """Colours for one set of screen regions (the strip's LEDs or the keyboard's
    keys): targets from each frame, smoothed per zone like the single colour."""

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
        """Smoothed colours, or None if this set has no matching target. Scene cuts
        snap; differences below `noise` use t_noise, real changes t_scene."""
        import math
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
