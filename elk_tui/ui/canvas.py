"""Curses drawing: text, bars, color swatches. Turns style names into attributes."""
import curses

from ..color import clamp, hsv_rgb

CUBE = [0, 95, 135, 175, 215, 255]  # xterm-256 color cube levels
PAIRS = {"red": 1, "green": 2, "blue": 3, "yellow": 4, "cyan": 5, "magenta": 8}
SWATCH_PAIR = 6
HUE_PAIRS = 20  # first of the pairs used by the hue bar


def xterm_index(rgb):
    def q(v):
        return min(range(6), key=lambda i: abs(CUBE[i] - v))
    r, g, b = rgb
    return 16 + 36 * q(r) + 6 * q(g) + q(b)


class Canvas:
    def __init__(self, scr):
        self.scr = scr
        curses.start_color()
        try:
            curses.use_default_colors()
            self.bg = -1
        except curses.error:
            self.bg = curses.COLOR_BLACK
        for name, pair in PAIRS.items():
            curses.init_pair(pair, getattr(curses, f"COLOR_{name.upper()}"), self.bg)
        self.c256 = curses.COLORS >= 256 and curses.COLOR_PAIRS >= 128

    def size(self):
        return self.scr.getmaxyx()

    def attr(self, style):
        """Style name (or a raw curses attribute) -> curses attribute."""
        if style is None:
            return 0
        if isinstance(style, int):
            return style
        if style == "dim":
            return curses.A_DIM
        if style == "bold":
            return curses.A_BOLD
        if style == "reverse":
            return curses.A_REVERSE
        if style == "alert":
            return curses.color_pair(PAIRS["yellow"]) | curses.A_BOLD
        return curses.color_pair(PAIRS.get(style, 0))

    def put(self, y, x, text, style=None):
        h, w = self.scr.getmaxyx()
        if y < 0 or y >= h or x >= w - 1:
            return
        try:
            self.scr.addstr(y, x, text[: w - 1 - x], self.attr(style))
        except curses.error:
            pass

    def bar(self, y, x, frac, width, style=None):
        filled = round(clamp(frac, 0, 1) * width)
        self.put(y, x, "█" * filled, style)
        self.put(y, x + filled, "░" * (width - filled), "dim")

    def hue_bar(self, y, x, hue, width):
        pos = round(hue / 360 * (width - 1))
        for i in range(width):
            if i == pos:
                self.put(y, x + i, "█", "bold")
            elif self.c256:
                curses.init_pair(HUE_PAIRS + i, xterm_index(hsv_rgb(i / width, 1, 1)), self.bg)
                self.put(y, x + i, "━", curses.color_pair(HUE_PAIRS + i))
            else:
                self.put(y, x + i, "━")

    def swatch(self, y, x, rgb, width=6):
        if self.c256:
            col = xterm_index(rgb)
        else:
            r, g, b = rgb
            col = (r > 127) | (g > 127) << 1 | (b > 127) << 2
        curses.init_pair(SWATCH_PAIR, curses.COLOR_BLACK, col)
        self.put(y, x, " " * width, curses.color_pair(SWATCH_PAIR))

    def prompt(self, label, maxlen):
        """Read a line of text on the bottom row."""
        h, w = self.scr.getmaxyx()
        self.put(h - 1, 0, " " * (w - 1))
        self.put(h - 1, 2, label, "bold")
        self.scr.timeout(-1)
        curses.echo()
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        try:
            return self.scr.getstr(h - 1, 2 + len(label), maxlen).decode(errors="ignore")
        except curses.error:
            return ""
        finally:
            curses.noecho()
            try:
                curses.curs_set(0)
            except curses.error:
                pass
