"""Curses UI: page layout and keyboard handling. All actions go to the Controller."""
import curses
import time

from ..color import PRESETS, clamp
from .canvas import Canvas
from .pages import PAGES, source_label

HELP = ("Tab/F1-F8 page  ↑↓ select  ←→ adjust (Shift/H/L: big)  Enter apply  Space power",
        "1-9 presets  # hex  c RGB/HSV  e effects  m music  f movie  r reconnect  q quit")

# Single-key shortcuts -> Controller method (and arguments).
SHORTCUTS = {
    " ": ("toggle_power",), "p": ("toggle_power",),
    "c": ("toggle_view",), "v": ("toggle_variant",), "r": ("reconnect",),
    "e": ("toggle", "effect"), "m": ("toggle", "music"), "f": ("toggle", "screen"),
}


class App:
    def __init__(self, scr, ctl, msg=None):
        self.scr = scr
        self.ctl = ctl
        self.s = ctl.settings
        self.cv = Canvas(scr)
        self.pages = [P(ctl) for P in PAGES]
        self.sel = [0] * len(self.pages)
        self.msg = msg or "Tab switches pages. Settings are saved automatically."

    @property
    def page(self):
        return self.pages[self.s.tab % len(self.pages)]

    def say(self, result):
        if isinstance(result, str):
            self.msg = result

    # ---- drawing ----
    def draw(self):
        cv, ctl, s = self.cv, self.ctl, self.s
        self.scr.erase()
        h, w = cv.size()
        bar_w = clamp(w - 36, 10, 40)
        now = time.monotonic()

        x = 1
        for i, page in enumerate(self.pages):
            label = f" F{i + 1} {page.title} "
            cv.put(0, x, label, curses.A_REVERSE | curses.A_BOLD if i == s.tab else "dim")
            x += len(label) + 1
        cv.put(1, 2, ctl.link.status, "cyan")

        cv.put(2, 2, f"Source: {source_label(s)}" + ("" if s.power else "  (power off)"), "bold")
        shown = ctl.output.shown if s.output_ble else None
        strip_out = getattr(ctl, "strip_out", None)
        if shown is None and s.output_strip and strip_out is not None and strip_out.shown:
            px = strip_out.shown
            shown = tuple(sum(c[i] for c in px) // len(px) for i in range(3))   # the strip's average
        kb_out = getattr(ctl, "kb_out", None)
        if shown is None and s.output_keyboard and kb_out is not None and kb_out.shown:
            px = kb_out.shown
            shown = tuple(sum(c[i] for c in px) // len(px) for i in range(3))   # the keyboard's average
        if s.power and shown is not None:
            cv.swatch(2, 40, shown)
            cv.put(2, 47, "#{:02X}{:02X}{:02X}".format(*shown), "dim")
        elif s.power and s.output_ble and s.source == "effect":
            cv.put(2, 40, "built-in effect", "dim")
        kelvin = ctl.output.night_kelvin()
        if kelvin:
            cv.put(2, 56, f"night {kelvin} K", "yellow")
        if now - ctl.output.limited_at < 0.5:
            cv.put(2, 70, "flash limited", "alert")

        rows = self.page.rows()
        sel = self.sel[s.tab] = clamp(self.sel[s.tab], 0, len(rows) - 1)
        y0 = 4
        for i, row in enumerate(rows):
            y, x = y0 + i, 18
            cv.put(y, 1, "▶" if i == sel else " ", "bold")
            cv.put(y, 3, f"{row.label:<13}", "reverse" if i == sel else None)
            if row.kind == "toggle":
                on = row.get()
                cv.put(y, x, " ON " if on else " OFF", curses.color_pair(2 if on else 1) | curses.A_BOLD)
            elif row.kind == "choice":
                cv.put(y, x, f"◀ {row.options[row.get()]} ▶", "bold")
            elif row.kind == "action":
                cv.put(y, x, "[ Enter ]", "dim")
            else:
                if row.style == "hue":
                    cv.hue_bar(y, x, row.get(), bar_w)
                else:
                    cv.bar(y, x, (row.get() - row.lo) / (row.hi - row.lo), bar_w, row.style)
                cv.put(y, x + bar_w + 2, f"{round(row.get()):>4}{row.unit}")

        y = y0 + len(rows) + 1
        for text, style in self.page.info(now):
            cv.put(y, 3, text, style)
            y += 1

        cv.put(h - 3, 2, HELP[0])
        cv.put(h - 2, 2, HELP[1])
        cv.put(h - 1, 2, ctl.engine.error or self.msg, "yellow")
        self.scr.refresh()

    # ---- input ----
    def handle(self, k):
        """Handle one key. Returns False to quit."""
        ctl, s = self.ctl, self.s
        ch = chr(k) if 0 <= k < 256 else ""
        rows = self.page.rows()
        row = rows[clamp(self.sel[s.tab], 0, len(rows) - 1)]
        fkeys = {getattr(curses, f"KEY_F{i + 1}"): i for i in range(len(self.pages))}

        if ch in ("q", "Q"):
            return False
        if ch == "\t":
            s.tab = (s.tab + 1) % len(self.pages)
        elif k == curses.KEY_BTAB:
            s.tab = (s.tab - 1) % len(self.pages)
        elif k in fkeys:
            s.tab = fkeys[k]
        elif k == curses.KEY_UP or ch == "k":
            self.sel[s.tab] = (self.sel[s.tab] - 1) % len(rows)
        elif k == curses.KEY_DOWN or ch == "j":
            self.sel[s.tab] = (self.sel[s.tab] + 1) % len(rows)
        elif k == curses.KEY_LEFT or ch == "h":
            self.say(row.adjust(-1))
        elif k == curses.KEY_RIGHT or ch == "l":
            self.say(row.adjust(1))
        elif k in (curses.KEY_SLEFT, curses.KEY_PPAGE) or ch == "H":
            self.say(row.adjust(-1, big=True))
        elif k in (curses.KEY_SRIGHT, curses.KEY_NPAGE) or ch == "L":
            self.say(row.adjust(1, big=True))
        elif k in (10, 13, curses.KEY_ENTER):
            self.say(row.action() if row.kind == "action" else ctl.resend())
        elif ch in PRESETS:
            self.say(ctl.apply_preset(ch))
        elif ch == "#":
            self.say(ctl.set_hex(self.cv.prompt("Hex colour (RRGGBB or RGB, Enter to apply): #", 7)))
        elif ch in SHORTCUTS:
            name, *args = SHORTCUTS[ch]
            self.say(getattr(ctl, name)(*args))
        return True

    def run(self):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        self.scr.keypad(True)
        while True:
            self.scr.timeout(40 if self.s.source != "color" else 150)  # faster redraw while animating
            self.draw()
            self.say(self.s.maybe_save())
            k = self.scr.getch()
            if k == -1 or k == curses.KEY_RESIZE:
                continue
            if not self.handle(k):
                break
