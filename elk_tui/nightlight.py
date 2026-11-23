"""Follow the desktop's night light (KDE Plasma).

KWin warms the picture after it is composited, so screen capture never sees
it and the LEDs would stay cold. NightLight reads the current colour
temperature from KWin over D-Bus (jeepney, imported lazily) and Output warms
every colour to match.

The D-Bus names changed between Plasma versions, so the known candidates are
tried in order and the temperature property is found by name.
"""
import math
import threading

from .color import clamp, to8

NEUTRAL_K = 6500  # what KWin uses when night light is off

# (bus name, object path, interface): Plasma 6 first, then Plasma 5.
CANDIDATES = [
    ("org.kde.KWin.NightLight", "/org/kde/KWin/NightLight", "org.kde.KWin.NightLight"),
    ("org.kde.KWin", "/org/kde/KWin/NightLight", "org.kde.KWin.NightLight"),
    ("org.kde.KWin", "/ColorCorrect", "org.kde.kwin.ColorCorrect"),
    ("org.kde.NightColor", "/ColorCorrect", "org.kde.kwin.ColorCorrect"),
]


def _blackbody(kelvin):
    """Approximate RGB (0..255) of a black body (Tanner Helland's fit)."""
    t = clamp(kelvin, 1000, 40000) / 100
    r = 255 if t <= 66 else 329.698727446 * (t - 60) ** -0.1332047592
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * (t - 60) ** -0.0755148492
    b = 255 if t >= 66 else 0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307
    return tuple(clamp(c, 0, 255) for c in (r, g, b))


_NEUTRAL = _blackbody(NEUTRAL_K)


def kelvin_factors(kelvin):
    """Per-channel multipliers that turn 6500 K white into `kelvin` white (1.0 at 6500 K)."""
    return tuple(clamp(c / n, 0.0, 1.0) for c, n in zip(_blackbody(kelvin), _NEUTRAL))


def tint(rgb, kelvin, strength=1.0):
    """Warm (or cool) a colour to `kelvin`; strength 0..1 blends from none to full."""
    return to8(c * (1 - strength * (1 - f)) for c, f in zip(rgb, kelvin_factors(kelvin)))


def pick_temperature(props):
    """KWin properties (name -> plain value) -> the applied temperature in K, or None.

    Returns NEUTRAL_K when night light is off, unavailable or inhibited."""
    low = {k.lower(): v for k, v in props.items()}
    key = "currenttemperature" if "currenttemperature" in low else \
        next((k for k in low if "current" in k and "temp" in k), None)
    if key is None:
        return None
    if low.get("available") is False or low.get("enabled") is False or low.get("inhibited") is True:
        return NEUTRAL_K
    if low.get("running") is False or low.get("active") is False:
        return NEUTRAL_K
    try:
        return int(low[key])
    except (TypeError, ValueError):
        return None


class NightLight:
    """Polls KWin every `interval` seconds while started. `kelvin` is None when unknown."""

    def __init__(self, interval=2.0):
        self.interval = interval
        self.kelvin = None
        self.status = "off"
        self.found = None  # (bus, path, interface) in use
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.status = "looking for KDE Night Light..."
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
        self.kelvin = None
        self.status = "off"

    def _run(self):
        try:
            from jeepney import DBusAddress, MessageType, Properties
            from jeepney.io.blocking import open_dbus_connection
        except ImportError:
            self.status = "needs jeepney: pip install jeepney"
            return
        conn = None
        while not self._stop.is_set():
            try:
                if conn is None:
                    conn = open_dbus_connection(bus="SESSION")
                order = [self.found] + [c for c in CANDIDATES if c != self.found] if self.found else CANDIDATES
                for bus, path, iface in order:
                    reply = conn.send_and_get_reply(
                        Properties(DBusAddress(path, bus_name=bus, interface=iface)).get_all(), timeout=2)
                    if reply.header.message_type == MessageType.error:
                        continue
                    kelvin = pick_temperature({k: v[1] for k, v in reply.body[0].items()})
                    if kelvin is not None:
                        self.found, self.kelvin = (bus, path, iface), kelvin
                        self.status = f"{kelvin} K" + (" (night light active)" if kelvin != NEUTRAL_K else "")
                        break
                else:
                    self.found, self.kelvin = None, None
                    self.status = "KDE Night Light not found (needs KDE Plasma)"
            except Exception as e:  # no session bus, KWin restarting, ...
                self.kelvin = None
                self.status = f"D-Bus error: {type(e).__name__}"
                try:
                    conn and conn.close()
                except Exception:
                    pass
                conn = None
            self._stop.wait(self.interval)
        if conn:
            conn.close()
