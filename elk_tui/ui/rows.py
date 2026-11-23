"""Row model for the UI. No curses here, so pages and rows can be tested headless."""
from ..color import clamp

SPARK = " ▁▂▃▄▅▆▇█"


def spark(values):
    return "".join(SPARK[int(clamp(v, 0, 1) * (len(SPARK) - 1))] for v in values)


class Row:
    """One adjustable line on a page.

    kind:  "slider" (lo..hi), "choice" (index into options), "toggle", "action"
    style: colour name for the slider bar ("red", "cyan", ...) or "hue"
    set / action may return a message for the status line.
    """

    def __init__(self, label, kind, get=None, set=None, lo=0, hi=100, step=5, big=25,
                 unit="", style=None, options=None, wrap=False, action=None):
        self.label, self.kind, self.get, self.set = label, kind, get, set
        self.lo, self.hi, self.step, self.big = lo, hi, step, big
        self.unit, self.style, self.options, self.wrap, self.action = unit, style, options, wrap, action

    def adjust(self, direction, big=False):
        if self.kind == "toggle":
            return self.set(not self.get())
        if self.kind == "choice":
            return self.set((self.get() + direction) % len(self.options))
        if self.kind == "slider":
            v = self.get() + direction * (self.big if big else self.step)
            if self.wrap:
                v = (v - self.lo) % (self.hi - self.lo + 1) + self.lo
            else:
                v = clamp(v, self.lo, self.hi)
            return self.set(v)
        if self.kind == "action" and direction > 0:
            return self.action()
        return None
