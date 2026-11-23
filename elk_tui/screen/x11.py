"""X11 / Windows / macOS capture via mss (imported lazily)."""
import sys


class MssGrabber:
    """X11 / Windows / macOS via mss. Off macOS it grabs one 1-pixel row per
    grid line instead of the whole screen, which is far cheaper at 4K."""
    name = "mss"

    def __init__(self, monitor):
        import mss
        self.sct = (getattr(mss, "MSS", None) or mss.mss)()  # mss >= 10 renamed it
        mons = self.sct.monitors  # [all screens, 1, 2, ...]
        self.count = len(mons) - 1
        self.monitor = monitor
        idx = monitor if 0 <= monitor < len(mons) else 1
        self.mon = mons[min(idx, len(mons) - 1)]
        self.strips = sys.platform != "darwin"

    def grid(self, gw):
        m = self.mon
        w, h = m["width"], m["height"]
        gh = max(8, round(gw * h / w))
        xs = [int((i + 0.5) * w / gw) * 4 for i in range(gw)]
        rows = []
        if self.strips:
            for j in range(gh):
                y = m["top"] + int((j + 0.5) * h / gh)
                raw = self.sct.grab({"left": m["left"], "top": y, "width": w, "height": 1}).raw
                rows.append([(raw[o + 2], raw[o + 1], raw[o]) for o in xs])
        else:
            shot = self.sct.grab(m)
            raw, stride = shot.raw, shot.width * 4
            xs = [int((i + 0.5) * shot.width / gw) * 4 for i in range(gw)]
            for j in range(gh):
                base = int((j + 0.5) * shot.height / gh) * stride
                rows.append([(raw[base + o + 2], raw[base + o + 1], raw[base + o]) for o in xs])
        return w, h, rows

    PROBE_ROWS = (0.3, 0.5, 0.7)  # of the grid's rows
    PROBE_STEP = 3                # every 3rd grid column

    def _probe_cells(self, gw, gh):
        return [int(gh * f) for f in self.PROBE_ROWS], list(range(1, gw, self.PROBE_STEP))

    def probe_ref(self, rows):
        """The probe's pixels, taken from a grid that was just captured: the
        reference for probe(), with no gap in which a cut could slip by."""
        js, iss = self._probe_cells(len(rows[0]), len(rows))
        return [c for j in js for i in iss for c in rows[j][i]]

    def probe(self, gw=64):
        """A few dozen pixels on three of the grid's rows: cheap enough (~0.2 ms)
        to check for scene cuts between full captures. None where strips aren't used."""
        if not self.strips:
            return None
        m = self.mon
        w, h = m["width"], m["height"]
        gh = max(8, round(gw * h / w))
        js, iss = self._probe_cells(gw, gh)
        out = []
        for j in js:
            y = m["top"] + int((j + 0.5) * h / gh)  # the same pixels grid() samples
            raw = self.sct.grab({"left": m["left"], "top": y, "width": w, "height": 1}).raw
            for i in iss:
                o = int((i + 0.5) * w / gw) * 4
                out += (raw[o + 2], raw[o + 1], raw[o])
        return out

    def close(self):
        try:
            self.sct.close()
        except Exception:
            pass
