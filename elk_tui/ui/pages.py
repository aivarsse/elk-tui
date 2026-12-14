"""The UI's pages: which rows each shows and what status it prints.

Pages read state for display and change it only through the Controller.
They don't use curses: text styles are names ("dim", "alert", color names)
that the canvas turns into terminal attributes. To add a page, subclass
Page and append it to PAGES.
"""
from ..color import PRESETS, base_rgb
from ..controller import PATCHES
from ..effects import EFFECTS, SOFT_EFFECTS
from ..music import Music
from ..screen import ScreenSource
from ..settings import Settings
from .rows import Row, spark


def source_label(settings):
    s = settings
    if s.source == "effect":
        return f"Effect: {EFFECTS[s.effect % len(EFFECTS)][0]}"
    if s.source == "music":
        return f"Music: {Music.MODES[s.music_mode % len(Music.MODES)]}"
    if s.source == "screen":
        return f"Screen: {ScreenSource.MODES[s.screen_mode % len(ScreenSource.MODES)]}"
    return "Color"


class Page:
    title = ""

    def __init__(self, ctl):
        self.ctl = ctl
        self.s = ctl.settings

    def rows(self):
        return []

    def info(self, now):
        """Lines of (text, style) shown under the rows."""
        return []

    def setting(self, label, key, **kw):
        """Slider/toggle bound straight to a setting with no side effects."""
        kind = "toggle" if isinstance(Settings.DEFAULTS[key], bool) else "slider"
        return Row(label, kind, lambda: getattr(self.s, key), lambda v: self.ctl.set(key, v), **kw)

    def mode_row(self, label, source, names):
        """Choice row: Off, then the source's modes. Picking one activates the source."""
        def get():
            m = self.ctl.mode(source)
            return 0 if m is None else m + 1
        return Row(label, "choice", get, lambda i: self.ctl.select(source, None if i == 0 else i - 1),
                   options=["Off"] + list(names))


class ColorPage(Page):
    title = "Color"

    def rows(self):
        s, c = self.s, self.ctl
        rows = [Row("Power", "toggle", lambda: s.power, c.set_power)]
        if s.view == "hsv":
            rows += [
                Row("Hue", "slider", lambda: s.hue, lambda v: c.set_hsv(h=v),
                    lo=0, hi=359, step=5, big=30, unit="°", style="hue", wrap=True),
                Row("Saturation", "slider", lambda: s.sat, lambda v: c.set_hsv(s=v), unit="%", style="cyan"),
                Row("Level", "slider", lambda: s.val, lambda v: c.set_hsv(v=v), unit="%", style="yellow"),
            ]
        else:
            for i, (name, style) in enumerate((("Red", "red"), ("Green", "green"), ("Blue", "blue"))):
                rows.append(Row(name, "slider", lambda i=i: base_rgb(s)[i],
                                lambda v, i=i: c.set_rgb_channel(i, v), lo=0, hi=255, style=style))
        rows += [
            Row("Brightness", "slider", lambda: s.brightness, c.set_brightness, unit="%", style="yellow"),
            Row("View", "choice", lambda: 0 if s.view == "hsv" else 1,
                lambda i: c.set("view", ("hsv", "rgb")[i]), options=["HSV", "RGB"]),
        ]
        return rows

    def info(self, now):
        rgb = base_rgb(self.s)
        presets = "  ".join(f"{k}:{v[0]}" for k, v in PRESETS.items())
        return [("Color #{:02X}{:02X}{:02X}  rgb({}, {}, {})".format(*rgb, *rgb), None), (presets, "dim")]


class EffectsPage(Page):
    title = "Effects"

    def rows(self):
        return [
            self.mode_row("Effect", "effect", [n for n, _ in EFFECTS]),
            Row("Speed", "slider", lambda: self.s.speed, self.ctl.set_speed, unit="%", style="cyan"),
        ]

    def info(self, now):
        name, code = self.ctl.current_effect()
        if code is None:
            return [(SOFT_EFFECTS[name], None),
                    ("Software effect: runs here, so calibration, flash limit and night light apply.", "dim")]
        return [("Runs on the controller itself; Speed is sent to it.", None),
                ("Built-in: calibration, the flash limit and night light do NOT apply.", "dim")]


class MusicPage(Page):
    title = "Music"

    def rows(self):
        return [
            self.mode_row("Music", "music", Music.MODES),
            self.setting("Sensitivity", "sensitivity", unit="%", style="magenta"),
            self.setting("Latency", "latency_ms", lo=0, hi=300, step=10, big=50, unit="ms", style="cyan"),
            self.setting("Dynamics", "dynamics"),
        ]

    def info(self, now):
        m, s = self.ctl.music, self.s
        out = [(f"Audio  {spark(m.bars) or '(waiting for cava)'}", "magenta")]
        tr = m.tracker
        if tr.locked(now):
            tempo = f"Tempo  {tr.bpm:5.1f} BPM  locked: flashes fire {s.latency_ms} ms early"
        elif tr.bpm:
            tempo = f"Tempo  ~{tr.bpm:4.0f} BPM  (not locked: reacting to beats)"
        else:
            tempo = "Tempo  -"
        out.append((tempo, None))
        sec = {"drop": "DROP!", "breakdown": "breakdown", "normal": "normal"}[m.sections.state]
        beat = "  ● BEAT" if now - m.last_fire < 0.12 else ""
        out.append((f"Section {sec:<10} beats {m.beats}{beat}", "alert" if beat or sec == "DROP!" else None))
        out.append((f"cava: {m.status if s.source == 'music' else 'stopped'}", "dim"))
        return out


class MoviePage(Page):
    title = "Movie"

    def rows(self):
        s, screen = self.s, self.ctl.screen
        if screen.backend == "portal":
            pick = Row("Pick source", "action", action=self.ctl.pick_screen)
        else:
            mons = ["All screens"] + [f"Screen {i}" for i in range(1, max(1, screen.monitor_count) + 1)]
            pick = Row("Monitor", "choice", lambda: min(s.monitor, len(mons) - 1),
                       lambda i: self.ctl.set("monitor", i), options=mons)
        return [
            self.mode_row("Screen sync", "screen", ScreenSource.MODES),
            self.setting("Smoothing", "smoothing", unit="%", style="cyan"),
            self.setting("Saturation", "sat_boost", lo=50, hi=200, step=10, big=50, unit="%", style="magenta"),
            self.setting("Dark glow", "dark_glow", lo=0, hi=10, step=1, big=2, unit="%", style="yellow"),
            pick,
        ]

    def info(self, now):
        sc = self.ctl.screen
        if self.s.source != "screen":
            return [("Movie: ignores letterbox bars, dims with dark scenes, smooth but fast on cuts.", None),
                    ("Ambient: follows the screen quickly (desktop, games).", None),
                    ("Capture: X11/Windows/macOS via mss; KDE/GNOME Wayland via the screen-sharing", "dim"),
                    ("portal (asks once: share a screen, or just the player window); Sway/Hyprland via grim.", "dim")]
        t, b, l, r = sc.crop
        bars = "no letterbox"
        if any(sc.crop):
            bars = f"letterbox top {t} bottom {b} left {l} right {r} of {sc.grid_h} rows"
        return [(f"Capture: {sc.status}", None),
                (f"Scene brightness {sc.scene * 100:3.0f}%   {bars if sc.movie else ''}", None)]


class SetupPage(Page):
    title = "Setup"

    def rows(self):
        s, c = self.s, self.ctl
        return [
            self.setting("Flash limit", "flash_limit"),
            self.setting("Max flashes", "max_flashes", lo=1, hi=10, step=1, big=3, unit="/s", style="yellow"),
            self.setting("Update rate", "rate", lo=5, hi=50, step=5, big=15, unit="/s", style="cyan"),
            Row("Night light", "toggle", lambda: s.night_light, c.set_night_light),
            Row("Night strength", "slider", lambda: s.night_strength, c.set_night_strength, unit="%", style="yellow"),
            Row("Bluetooth", "toggle", lambda: s.output_ble, c.set_output_ble),
            Row("Write gap", "slider", lambda: s.ble_gap, c.set_ble_gap, lo=8, hi=50, step=1, big=5,
                unit="ms", style="cyan"),
            Row("Protocol", "choice", lambda: 0 if s.variant == 0 else 1,
                lambda i: c.set_variant((0, 4)[i]), options=["0x00", "0x04"]),
            Row("Reconnect", "action", action=c.reconnect),
            Row("Forget device", "action", action=c.forget_device),
        ]

    def info(self, now):
        s, c = self.s, self.ctl
        night = c.night.status if (c.night is not None and s.night_light) else "not followed"
        return [("Color calibration (white balance, dim tints, black) is on F7 Calibrate.", None),
                (f"Flashes in the last second: {c.output.flash_rate(now)}    Night light: {night}", None),
                (f"Saved device: {s.address or '-'}    Last TX: {c.link.last_tx or '-'}", "dim"),
                (f"Settings: {s.path or '(not saved)'}", "dim")]


class KeysPage(Page):
    """AJAZZ AK820 keyboard lighting."""
    title = "Keys"
    MODES = ("uniform", "edge", "screen")

    def rows(self):
        s, c = self.s, self.ctl
        return [
            Row("AK820 sync", "toggle", lambda: s.output_keyboard, c.set_output_keyboard),
            Row("Movie mode", "choice", lambda: self.MODES.index(s.kbd_mode),
                lambda i: c.set_kbd_mode(self.MODES[i]), options=["Uniform", "Bottom edge", "Mini screen"]),
            self.setting("Edge depth", "zone_depth", lo=5, hi=50, step=1, big=5, unit="%", style="magenta"),
            Row("Test", "action", action=c.test_keyboard),
        ]

    def info(self, now):
        s, c = self.s, self.ctl
        status = c.keyboard.status if (c.keyboard is not None and s.output_keyboard) else "off"
        return [(f"Keyboard: {status}", None),
                ("Uniform: exactly the controller's color. Bottom edge: each key shows the bottom of the", "dim"),
                ("picture above it (Edge depth: how far up). Mini screen: a tiny copy of the picture.", "dim"),
                ("Other modes fill the keyboard with their color. Only live colors are sent (never", "dim"),
                ("stored); when sync stops, the keyboard's own lighting comes back by itself.", "dim")]


class CalibratePage(Page):
    """Make the lights match: the same test patch on all of them, per-device corrections."""
    title = "Calibrate"
    DEVICES = ("ble", "kb")

    def cal(self, label, name, style, lo, hi, big=5, unit="%"):
        """Slider for calibration value `name` of the chosen device."""
        c = self.ctl
        return Row(label, "slider", lambda: getattr(self.s, c.cal_key(name)), lambda v: c.set_cal(name, v),
                   lo=lo, hi=hi, step=1, big=big, unit=unit, style=style)

    def rows(self):
        s, c, cal = self.s, self.ctl, self.cal
        return [
            Row("Device", "choice", lambda: self.DEVICES.index(s.cal_device),
                lambda i: c.set("cal_device", self.DEVICES[i]), options=["Controller", "Keyboard"]),
            Row("Test patch", "choice", c.patch_choice, c.set_patch, options=[n for n, _ in PATCHES]),
            cal("Red gain", "gain_r", "red", 0, 100),
            cal("Green gain", "gain_g", "green", 0, 100),
            cal("Blue gain", "gain_b", "blue", 0, 100),
            cal("Red dim", "dim_r", "red", 20, 300),
            cal("Green dim", "dim_g", "green", 20, 300),
            cal("Blue dim", "dim_b", "blue", 20, 300),
            cal("Black cutoff", "black", "white", 0, 40, big=4, unit=""),
            Row("Reset device", "action", action=c.reset_cal),
        ]

    def info(self, now):
        return [("Pick the light to correct as Device; the other is the reference. Same brightness on both.", None),
                ("1 White: lower the strongest gain until white matches.  2 Gray 10%: move the dim", "dim"),
                ("sliders until the dim gray matches (lower the channel that tints it).  3 Gray 4%: check", "dim"),
                ("the dark-scene glow; raise Black cutoff if one light can't go that dim cleanly.", "dim"),
                ("Patches skip night light. Night light off while calibrating is easiest.", "dim")]


PAGES = [ColorPage, EffectsPage, MusicPage, MoviePage, SetupPage, KeysPage, CalibratePage]
Settings.limit("tab", len(PAGES))
