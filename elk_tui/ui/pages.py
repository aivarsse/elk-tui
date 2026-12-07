"""The UI's pages: which rows each shows and what status it prints.

Pages read state for display and change it only through the Controller.
They don't use curses: text styles are names ("dim", "alert", colour names)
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
    return "Colour"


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

    # helpers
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
        return [("Colour #{:02X}{:02X}{:02X}  rgb({}, {}, {})".format(*rgb, *rgb), None), (presets, "dim")]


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
        bars = f"letterbox top {t} bottom {b} left {l} right {r} of {sc.grid_h} rows" if any(sc.crop) else "no letterbox"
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
        return [("Colour calibration (white balance, dim tints, black) is on F8 Calibrate.", None),
                (f"Flashes in the last second: {c.output.flash_rate(now)}    Night light: {night}", None),
                (f"Saved device: {s.address or '-'}    Last TX: {c.link.last_tx or '-'}", "dim"),
                (f"Settings: {s.path or '(not saved)'}", "dim")]


class StripPage(Page):
    """Outputs and the addressable strip's layout (as seen from the front)."""
    title = "Strip"
    STARTS = ("bottom-left", "bottom-right", "top-right", "top-left")

    def rows(self):
        s, c = self.s, self.ctl
        ports = ["auto"] + list(c.strip.available if c.strip is not None else [])
        if s.strip_port not in ports:
            ports.append(s.strip_port)
        count = lambda label, key: Row(label, "slider", lambda: getattr(s, key),
                                       lambda v: c.set_strip(key, v), lo=0, hi=150, step=1, big=10, style="cyan")
        return [
            Row("Bluetooth", "toggle", lambda: s.output_ble, c.set_output_ble),
            Row("USB strip", "toggle", lambda: s.output_strip, c.set_output_strip),
            Row("Port", "choice", lambda: ports.index(s.strip_port), lambda i: c.set_strip_port(ports[i]), options=ports),
            count("Bottom LEDs", "leds_bottom"),
            count("Right LEDs", "leds_right"),
            count("Top LEDs", "leds_top"),
            count("Left LEDs", "leds_left"),
            Row("Starts at", "choice", lambda: self.STARTS.index(s.strip_start),
                lambda i: c.set_strip("strip_start", self.STARTS[i]), options=list(self.STARTS)),
            Row("Direction", "choice", lambda: 0 if s.strip_dir == "cw" else 1,
                lambda i: c.set_strip("strip_dir", ("cw", "ccw")[i]), options=["clockwise", "counter-clockwise"]),
            Row("Start offset", "slider", lambda: s.strip_offset, lambda v: c.set_strip("strip_offset", v),
                lo=0, hi=300, step=1, big=10, style="cyan"),
            Row("Edge depth", "slider", lambda: s.zone_depth, lambda v: c.set_strip("zone_depth", v),
                lo=5, hi=50, step=1, big=5, unit="%", style="magenta"),
            Row("Test layout", "action", action=c.test_layout),
        ]

    def info(self, now):
        s, c = self.s, self.ctl
        total = s.leds_bottom + s.leds_right + s.leds_top + s.leds_left
        status = c.strip.status if (c.strip is not None and s.output_strip) else "off"
        return [(f"Strip: {status}    {total} LEDs", None),
                ("As seen from the front. Test layout: bottom red, right green, top blue, left white,", "dim"),
                ("first LED yellow. Movie mode colours each LED; other modes fill the strip.", "dim")]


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
            Row("Test", "action", action=c.test_keyboard),
        ]

    def info(self, now):
        s, c = self.s, self.ctl
        status = c.keyboard.status if (c.keyboard is not None and s.output_keyboard) else "off"
        return [(f"Keyboard: {status}", None),
                ("Uniform: exactly the controller's colour. Bottom edge: each key shows the picture", "dim"),
                ("above it, continuing the strip. Mini screen: the keyboard as a tiny copy of the picture.", "dim"),
                ("Other modes fill the keyboard with their colour. Only live colours are sent (never", "dim"),
                ("stored); when sync stops, the keyboard's own lighting comes back by itself.", "dim")]


class CalibratePage(Page):
    """Make the lights match: the same test patch on all of them, per-device corrections."""
    title = "Calibrate"
    DEVICES = ("ble", "strip", "kb")

    def rows(self):
        s, c = self.s, self.ctl
        cal = lambda label, name, style, lo, hi, step=1, big=5, unit="%": Row(
            label, "slider", lambda: getattr(s, c.cal_key(name)), lambda v: c.set_cal(name, v),
            lo=lo, hi=hi, step=step, big=big, unit=unit, style=style)
        return [
            Row("Device", "choice", lambda: self.DEVICES.index(s.cal_device),
                lambda i: c.set("cal_device", self.DEVICES[i]), options=["Controller", "USB strip", "Keyboard"]),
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
        return [("Pick the light to correct as Device; the others are the reference. Same brightness on both.", None),
                ("1 White: lower the strongest gain until white matches.  2 Grey 10%: move the dim", "dim"),
                ("sliders until the dim grey matches (lower the channel that tints it).  3 Grey 4%: check", "dim"),
                ("the dark-scene glow; raise Black cutoff if one light can't go that dim cleanly.", "dim"),
                ("Patches skip night light. Night light off while calibrating is easiest.", "dim")]


PAGES = [ColorPage, EffectsPage, MusicPage, MoviePage, SetupPage, StripPage, KeysPage, CalibratePage]
Settings.limit("tab", len(PAGES))
