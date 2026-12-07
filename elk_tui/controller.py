"""User actions.

Everything that changes what the lights do goes through Controller. The UI
calls these methods and only *reads* other components (link status, music
analysis, capture status) for display. Each action returns a short message
for the status line, or None.
"""
import time

from .color import PRESETS, base_rgb, rgb_hsv
from .effects import EFFECTS
from .output import Calibration
from .settings import Settings

# Settings key that stores the chosen mode of each source.
MODE_KEYS = {"effect": "effect", "music": "music_mode", "screen": "screen_mode"}

# Calibration: settings prefix of each device, and the test patches.
CAL_PREFIX = {"ble": "", "strip": "strip_", "kb": "kb_"}
PATCHES = [("Live", None), ("White", (255, 255, 255)), ("Grey 50%", (128, 128, 128)),
           ("Grey 10%", (26, 26, 26)), ("Grey 4%", (10, 10, 10)), ("Red", (255, 0, 0)),
           ("Green", (0, 255, 0)), ("Blue", (0, 0, 255)), ("Black", (0, 0, 0))]
# The patch to judge each calibration setting on (used when none is chosen).
AUTO_PATCH = {"gain": 1, "dim": 3, "black": 4}


class Controller:
    def __init__(self, settings, link, proto, output, engine, music, screen, night=None,
                 strip=None, strip_out=None, keyboard=None, kb_out=None):
        self.settings = settings
        self.link = link
        self.proto = proto
        self.output = output
        self.engine = engine
        self.music = music
        self.screen = screen
        self.night = night
        self.strip = strip            # SerialStrip (USB transport), optional
        self.strip_out = strip_out    # StripOutput, optional
        self.keyboard = keyboard      # HidKeyboard (USB transport), optional
        self.kb_out = kb_out          # KeyboardOutput, optional
        self.patch_index = 0          # calibration test patch (see PATCHES), not saved

    # ---- plain settings -------------------------------------------------
    def set(self, key, value):
        """Set a setting that needs no side effects, validated and clamped."""
        setattr(self.settings, key, Settings.clean(key, value))

    # ---- device -----------------------------------------------------------
    def on_connect(self, address):
        """Called by Link after (re)connecting: remember the device, restore its state."""
        self.settings.address = address
        self.engine.resync()

    def set_power(self, on):
        s = self.settings
        s.power = bool(on)
        self.link.send("power", self.proto.power(s.power))
        self.output.invalidate()
        if s.power:
            self.engine.refresh()  # re-send the current colour / effect
        return f"Power {'on' if s.power else 'off'}"

    def toggle_power(self):
        return self.set_power(not self.settings.power)

    def set_brightness(self, pct):
        self.set("brightness", pct)
        self.link.send("bri", self.proto.brightness(self.settings.brightness))

    def resend(self):
        s = self.settings
        self.link.send("power", self.proto.power(s.power))
        self.link.send("bri", self.proto.brightness(s.brightness))
        self.engine.refresh()
        return "Re-sent current state"

    def set_variant(self, variant):
        self.set("variant", variant)
        self.proto.variant = self.settings.variant
        self.engine.resync()
        return f"Protocol byte now 0x{self.settings.variant:02X}"

    def toggle_variant(self):
        return self.set_variant(0 if self.settings.variant else 4)

    def set_ble_gap(self, ms):
        """Shortest time between two Bluetooth writes. Lower reacts faster, if the
        controller keeps up (see README: Bluetooth latency)."""
        self.set("ble_gap", ms)
        self.link.min_gap = self.settings.ble_gap / 1000

    def reconnect(self):
        self.link.reconnect()
        return "Reconnecting..."

    def forget_device(self):
        self.settings.address = None
        self.link.address = None
        self.link.reconnect()
        return "Forgot the saved device; scanning by name"

    # ---- colour -----------------------------------------------------------
    def set_hsv(self, h=None, s=None, v=None):
        if h is not None:
            self.set("hue", float(h))
        if s is not None:
            self.set("sat", float(s))
        if v is not None:
            self.set("val", float(v))
        return self._color_changed()

    def set_rgb(self, rgb):
        h, s, v = rgb_hsv(rgb)
        if v == 0:
            return self.set_hsv(v=0)           # black: keep hue and saturation
        if s == 0:
            return self.set_hsv(s=0, v=v * 100)  # grey: keep hue
        return self.set_hsv(h * 360, s * 100, v * 100)

    def set_rgb_channel(self, channel, value):
        rgb = list(base_rgb(self.settings))
        rgb[channel] = int(value)
        return self.set_rgb(rgb)

    def apply_preset(self, key):
        name, rgb = PRESETS[key]
        self.set_rgb(rgb)
        return f"Preset: {name}"

    def set_hex(self, text):
        raw = text.strip().lstrip("#")
        if len(raw) == 3:
            raw = "".join(ch * 2 for ch in raw)
        try:
            if len(raw) != 6:
                raise ValueError
            rgb = [int(raw[i:i + 2], 16) for i in (0, 2, 4)]
        except ValueError:
            return f"Invalid hex colour: {text.strip()!r}"
        self.set_rgb(rgb)
        return f"Colour set to #{raw.upper()}"

    def toggle_view(self):
        self.settings.view = "rgb" if self.settings.view == "hsv" else "hsv"

    def _color_changed(self):
        msg = None
        if self.settings.source == "effect" and self.current_effect()[1] is not None:
            self.engine.set_source("color")  # a built-in effect would hide the colour
            msg = "Switched from built-in effect to colour"
        self.engine.kick()
        return msg

    # ---- sources: colour / effect / music / screen --------------------------
    def current_effect(self):
        return EFFECTS[self.settings.effect % len(EFFECTS)]

    def mode(self, source):
        """Index of the source's mode if it is the active source, else None."""
        if self.settings.source != source:
            return None
        return getattr(self.settings, MODE_KEYS[source])

    def select(self, source, mode=None):
        """Make `source` active in `mode` (an index into its list); mode=None turns it off."""
        if mode is None:
            if self.settings.source == source:
                self.engine.set_source("color")
            return None
        self.set(MODE_KEYS[source], mode)
        self.engine.set_source(source)
        return None

    def toggle(self, source):
        self.engine.set_source("color" if self.settings.source == source else source)
        return f"{source.capitalize()} {'on' if self.settings.source == source else 'off'}"

    def set_speed(self, pct):
        self.set("speed", pct)
        if self.settings.source == "effect" and self.current_effect()[1] is not None:
            self.link.send("spd", self.proto.speed(self.settings.speed))

    def pick_screen(self):
        self.screen.pick_again()
        if self.settings.source == "screen":
            self.engine.refresh()  # restarts capture, which shows the dialog
        return "The desktop will ask what to share: a screen or just the player window"

    # ---- outputs: Bluetooth controller / USB strip -------------------------
    def set_output_ble(self, on):
        self.set("output_ble", bool(on))
        self.link.set_enabled(self.settings.output_ble)
        return f"Bluetooth controller {'on' if self.settings.output_ble else 'off'}"

    def set_output_strip(self, on):
        was = self.settings.output_strip
        self.set("output_strip", bool(on))
        if self.strip is not None:
            if self.settings.output_strip:
                self.strip.start()
            elif was and self.strip_out is not None:
                self.strip.stop(self.strip_out.count)  # LEDs off
        if self.strip_out is not None:
            self.strip_out.invalidate()
        self.engine.kick()
        return f"USB strip {'on' if self.settings.output_strip else 'off'}"

    def set_strip(self, key, value):
        """Layout and sampling settings of the strip (LED counts, start, direction, ...)."""
        self.set(key, value)
        if self.strip_out is not None:
            self.strip_out.invalidate()
        self.engine.kick()

    def set_strip_port(self, port):
        self.set("strip_port", port)
        if self.strip is not None and self.settings.output_strip:
            self.strip.stop()
            self.strip.start()
        return f"Strip port: {port}"

    def test_layout(self):
        if self.strip_out is None or not self.settings.output_strip:
            return "Turn on the USB strip first"
        if self.strip_out.count == 0:
            return "Set the number of LEDs per side first"
        self.strip_out.test(8.0)
        self.engine.kick()
        return "Layout test: bottom red, right green, top blue, left white; first LED yellow"

    # ---- AK820 keyboard ---------------------------------------------------
    def set_output_keyboard(self, on):
        self.set("output_keyboard", bool(on))
        if self.keyboard is not None:
            (self.keyboard.start if self.settings.output_keyboard else self.keyboard.stop)()
        if self.kb_out is not None:
            self.kb_out.invalidate()
        self.engine.kick()
        if self.settings.output_keyboard:
            return "Keyboard lighting synced"
        return "Keyboard released: its own lighting returns in a moment"

    def set_kbd_mode(self, mode):
        self.set("kbd_mode", mode)
        self.engine.kick()
        return {"uniform": "Keyboard: one colour, like the controller",
                "edge": "Keyboard: continues the bottom edge of the picture",
                "screen": "Keyboard: a tiny copy of the picture"}[self.settings.kbd_mode]

    def test_keyboard(self):
        if self.kb_out is None or not self.settings.output_keyboard:
            return "Turn on the keyboard first"
        self.kb_out.test(6.0)
        self.engine.kick()
        return "Keyboard test: a rainbow from left to right"

    # ---- night light ------------------------------------------------------
    def set_night_light(self, on):
        """Follow KDE's night light: warm every colour to its current temperature."""
        self.set("night_light", bool(on))
        if self.night is not None:
            (self.night.start if self.settings.night_light else self.night.stop)()
        self.output.invalidate()
        self.engine.kick()
        return f"Night light {'followed' if self.settings.night_light else 'ignored'}"

    def set_night_strength(self, pct):
        self.set("night_strength", pct)
        self.engine.kick()

    # ---- calibration ------------------------------------------------------
    def set_patch(self, index):
        """Show test patch `index` (see PATCHES) on every output at once; 0 = live."""
        self.patch_index = index % len(PATCHES)
        name, rgb = PATCHES[self.patch_index]
        self.output.show_patch(rgb)
        for out in (self.strip_out, self.kb_out):
            if out is not None:
                out.invalidate()
        self.engine.kick()
        return "Live colours" if rgb is None else f"Test patch: {name} on every light (2 min)"

    def patch_choice(self):
        """Index of the patch showing now (0 once it has timed out)."""
        if self.output.patch(time.monotonic()) is None:
            return 0
        return self.patch_index

    def cal_key(self, name):
        """Settings key of calibration value `name` (e.g. 'dim_r') for the chosen device."""
        return CAL_PREFIX[self.settings.cal_device] + name

    def set_cal(self, name, value):
        """Change a calibration value of the chosen device and show a patch to judge it on."""
        self.set(self.cal_key(name), value)
        index = self.patch_choice() or AUTO_PATCH[name.split("_")[0]]
        self.set_patch(index)  # (re)starts the patch's timer

    def set_gain(self, channel, pct):
        """channel: 'r', 'g' or 'b' (of the chosen device)."""
        self.set_cal(f"gain_{channel}", pct)

    def reset_cal(self):
        dev = self.settings.cal_device
        for k in Calibration(self.settings, CAL_PREFIX[dev]).keys():
            self.set(k, Settings.DEFAULTS[k])
        self.set_patch(self.patch_choice())
        return f"Calibration of the {self.device_name(dev)} reset"

    @staticmethod
    def device_name(dev):
        return {"ble": "Bluetooth controller", "strip": "USB strip", "kb": "keyboard"}[dev]
