"""Persistent settings: a validated JSON file shared by all components."""
import json
import math
import os
import time

from .color import clamp


def config_path():
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "elk_tui", "settings.json")

class Settings:
    DEFAULTS = dict(
        address=None, variant=0, power=True, brightness=100,
        hue=0.0, sat=0.0, val=100.0, view="hsv",
        source="color",
        effect=0, speed=50,
        music_mode=2, sensitivity=50, latency_ms=60, dynamics=True,
        screen_mode=0, smoothing=50, sat_boost=130, monitor=1,
        gain_r=100, gain_g=100, gain_b=100,
        flash_limit=True, max_flashes=3, rate=25, ble_gap=20,
        tab=0, portal_token=None,
        night_light=True, night_strength=100,
        output_ble=True, output_strip=False, strip_port="auto", strip_baud=921600,
        leds_bottom=0, leds_right=0, leds_top=0, leds_left=0,
        strip_start="bottom-left", strip_dir="ccw", strip_offset=0, zone_depth=15,
        output_keyboard=False, kbd_mode="edge",
        dark_glow=4, cal_device="ble",
        dim_r=100, dim_g=100, dim_b=100, black=0,
        strip_gain_r=100, strip_gain_g=100, strip_gain_b=100,
        strip_dim_r=100, strip_dim_g=100, strip_dim_b=100, strip_black=0,
        kb_gain_r=100, kb_gain_g=100, kb_gain_b=100,
        kb_dim_r=100, kb_dim_g=100, kb_dim_b=100, kb_black=0,
    )
    RANGES = dict(
        brightness=(0, 100), hue=(0, 360), sat=(0, 100), val=(0, 100),
        speed=(0, 100), sensitivity=(0, 100),
        latency_ms=(0, 300), smoothing=(0, 100), sat_boost=(50, 200),
        monitor=(0, 16), gain_r=(0, 100), gain_g=(0, 100), gain_b=(0, 100),
        max_flashes=(1, 10), rate=(5, 50), ble_gap=(8, 50), night_strength=(0, 100),
        strip_baud=(9600, 4000000), leds_bottom=(0, 300), leds_right=(0, 300), leds_top=(0, 300),
        leds_left=(0, 300), strip_offset=(0, 1200), zone_depth=(5, 50), dark_glow=(0, 10),
    )
    for _p in ("", "strip_", "kb_"):      # per-device calibration (output.Calibration)
        RANGES.update({_p + "gain_r": (0, 100), _p + "gain_g": (0, 100), _p + "gain_b": (0, 100),
                       _p + "dim_r": (20, 300), _p + "dim_g": (20, 300), _p + "dim_b": (20, 300),
                       _p + "black": (0, 40)})
    del _p
    # Keys that index a list owned by another module (effects, modes, pages).
    # That module calls Settings.limit() at import time, so each list's length
    # is defined in exactly one place.
    INDEXED = ("effect", "music_mode", "screen_mode", "tab")
    CHOICES = dict(variant=(0, 4), view=("hsv", "rgb"), source=("color", "effect", "music", "screen"),
                   strip_start=("bottom-left", "bottom-right", "top-right", "top-left"), strip_dir=("cw", "ccw"),
                   kbd_mode=("uniform", "edge", "screen"), cal_device=("ble", "strip", "kb"))

    @classmethod
    def limit(cls, key, count):
        """Declare that `key` indexes a list of `count` items."""
        cls.RANGES[key] = (0, count - 1)

    def __init__(self, path):
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "_data", dict(self.DEFAULTS))
        object.__setattr__(self, "_dirty", 0.0)

    def __getattr__(self, k):
        try:
            return self.__dict__["_data"][k]
        except KeyError:
            raise AttributeError(k) from None

    def __setattr__(self, k, v):
        if k not in self.DEFAULTS:
            object.__setattr__(self, k, v)
        elif self._data.get(k) != v:
            self._data[k] = v
            object.__setattr__(self, "_dirty", time.monotonic())

    @classmethod
    def clean(cls, k, v):
        """Return a valid value for key k, or raise ValueError."""
        d = cls.DEFAULTS[k]
        if k in cls.CHOICES:
            if v not in cls.CHOICES[k]:
                raise ValueError
            return v
        if d is None:
            if v is None or isinstance(v, str):
                return v
            raise ValueError
        if isinstance(d, bool):
            if isinstance(v, bool):
                return v
            raise ValueError
        if isinstance(d, str):
            if isinstance(v, str) and len(v) < 256:
                return v
            raise ValueError
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError
        if k in cls.RANGES:
            v = clamp(v, *cls.RANGES[k])
        return int(v) if isinstance(d, int) else float(v)  # cast after clamp: clamp may return the bound's type

    def load(self):
        if not self.path or not os.path.exists(self.path):
            return None
        try:
            with open(self.path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as e:
            return f"Ignoring unreadable settings file ({e})"
        for k, v in data.items():
            if k in self.DEFAULTS:
                try:
                    self._data[k] = self.clean(k, v)
                except ValueError:
                    pass
        object.__setattr__(self, "_dirty", 0.0)
        return None

    def save(self):
        if not self.path:
            return None
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(dict(self._data), f, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
            object.__setattr__(self, "_dirty", 0.0)
            return None
        except OSError as e:
            return f"Could not save settings: {e}"

    def maybe_save(self, delay=1.0):
        if self._dirty and time.monotonic() - self._dirty > delay:
            return self.save()
        return None
