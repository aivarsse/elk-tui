"""Addressable LED strip on an ESP32 over USB serial (Adalight protocol).

Wired instead of wireless: nothing to hijack or sniff, and fast enough for
hundreds of LEDs at 60 frames per second. Needs pyserial (imported lazily).
The matching firmware is in firmware/elk_strip.

SerialStrip   the USB transport: finds the ESP32, reconnects, sends the latest frame
StripOutput   the last stage for the strip: power, brightness, night light,
              flash limit, white balance, layout test
"""
import threading
import time

from .color import luminance, to8
from .layout import Layout
from .output import Calibration, FlashLimiter

KNOWN_USB_IDS = {0x10C4, 0x1A86, 0x0403, 0x303A}  # CP210x, CH340, FTDI, Espressif (native USB)


def adalight_frame(colors):
    """'Ada' header, LED count - 1 (high, low), checksum, then R G B per LED."""
    n = len(colors) - 1
    hi, lo = (n >> 8) & 0xFF, n & 0xFF
    return bytes((0x41, 0x64, 0x61, hi, lo, hi ^ lo ^ 0x55)) + bytes(c for rgb in colors for c in rgb)


def candidate_ports():
    """Serial ports that look like an ESP32 board, most likely first."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    ports = list(list_ports.comports())
    known = [p.device for p in ports if p.vid in KNOWN_USB_IDS]
    named = [p.device for p in ports if p.device not in known and ("ttyUSB" in p.device or "ttyACM" in p.device)]
    return known + named


class SerialStrip:
    """Sends Adalight frames to the strip's ESP32. Only the newest frame is
    kept, so a slow link drops frames instead of falling behind."""

    PROBE_TIME = 1.5  # s to wait for the firmware's "Ada" greeting when picking a port

    def __init__(self, settings, ports=candidate_ports):
        self.s = settings
        self.ports = ports          # callable returning candidate device paths
        self.status = "off"
        self.port = None
        self.fps = 0.0
        self.available = []         # candidate ports, refreshed while running
        self._frame = None
        self._black_on_exit = None
        self._new = threading.Condition()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.status = "starting..."
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, count=0):
        """Stop sending; turn the LEDs off first if `count` is given."""
        if count:
            self._black_on_exit = adalight_frame([(0, 0, 0)] * count)
        self._stop.set()
        with self._new:
            self._new.notify_all()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        self.status = "off"
        self.port = None

    def send(self, frame):
        with self._new:
            self._frame = frame
            self._new.notify_all()

    # ---- internals ----
    def _open(self, serial):
        self.available = self.ports()
        wanted = self.s.strip_port
        if wanted and wanted != "auto":
            return serial.Serial(wanted, self.s.strip_baud, timeout=0, write_timeout=1)
        if not self.available:
            raise OSError("no ESP32 found on USB (plug it in, or pick the port on F6)")
        for dev in self.available:  # prefer the board that greets us with "Ada"
            try:
                ser = serial.Serial(dev, self.s.strip_baud, timeout=0, write_timeout=1)
            except Exception:
                continue
            end, seen = time.monotonic() + self.PROBE_TIME, b""
            while time.monotonic() < end and not self._stop.is_set():
                seen += ser.read(64)
                if b"Ada" in seen:
                    return ser
                time.sleep(0.05)
            if len(self.available) == 1:
                return ser  # the only candidate: use it even without a greeting
            ser.close()
        raise OSError("no ESP32 running the elk-tui strip firmware answered")

    def _run(self):
        try:
            import serial
        except ImportError:
            self.status = "the USB strip needs pyserial: pip install pyserial"
            return
        while not self._stop.is_set():
            ser = None
            try:
                self.status = "looking for the strip..."
                ser = self._open(serial)
                self.port = ser.port
                self.status = f"connected: {ser.port}"
                frames, t_fps, last = 0, time.monotonic(), None
                while not self._stop.is_set():
                    with self._new:
                        self._new.wait_for(lambda: self._frame is not last or self._stop.is_set(), 1.0)
                        frame = self._frame
                    if self._stop.is_set():
                        break
                    if frame is None or frame is last:
                        ser.read(256)  # drain greetings; also notices an unplugged board
                        continue
                    ser.write(frame)
                    last = frame
                    frames += 1
                    now = time.monotonic()
                    if now - t_fps >= 1.0:
                        self.fps, frames, t_fps = frames / (now - t_fps), 0, now
                        self.status = f"connected: {ser.port}, {self.fps:.0f} fps"
            except Exception as e:
                self.port = None
                self.status = f"{e}"[:150] or type(e).__name__
                self._stop.wait(2.0)
            finally:
                if ser is not None:
                    try:
                        if self._stop.is_set() and self._black_on_exit:
                            ser.write(self._black_on_exit)
                            ser.flush()
                        ser.close()
                    except Exception:
                        pass


class StripOutput:
    """Last stage for the strip; mirrors Output for the single-colour controller."""

    def __init__(self, transport, settings, output):
        self.t = transport
        self.s = settings
        self.output = output          # the main Output: night light and test patches
        self.cal = Calibration(settings, "strip_")
        self.limiter = FlashLimiter(settings)
        self.shown = None             # last frame shown (before calibration)
        self._test_until = 0.0
        self._sent = None
        self._sent_at = 0.0
        self._was_on = None

    @property
    def layout(self):
        return Layout.from_settings(self.s)

    @property
    def count(self):
        return self.layout.count

    def test(self, seconds=8.0):
        """Show the layout pattern: each side its own colour, first LED yellow."""
        self._test_until = time.monotonic() + seconds
        self._sent = None

    def testing(self, now):
        return now < self._test_until

    def invalidate(self):
        self._sent = None

    def fill(self, rgb, now):
        n = self.count
        if n:
            self.emit_pixels([rgb] * n, now)

    def emit_pixels(self, pixels, now):
        s, n = self.s, self.count
        if not s.output_strip or n == 0 or len(pixels) != n:
            return
        if now < self._test_until:
            frame = self.layout.test_pattern()
        elif not s.power:
            frame = [(0, 0, 0)] * n
        else:
            k = s.brightness / 100      # the strip has no brightness command: done here
            patch = self.output.patch(now)
            if patch is not None:       # calibration test colour: no night light, no limiter
                frame = [to8((patch[0] * k, patch[1] * k, patch[2] * k))] * n
            else:
                warm = self.output.warm
                frame = [warm(to8((r * k, g * k, b * k))) for r, g, b in pixels]
                mean = [sum(c[i] for c in frame) / n for i in range(3)]
                f = self.limiter.factor(luminance(mean), now)
                if f != 1.0:
                    frame = [to8((r * f, g * f, b * f)) for r, g, b in frame]
        self.shown = frame
        out = self.cal.frame(frame)
        if out == self._sent and now - self._sent_at < 1.0:
            return
        self._sent, self._sent_at = out, now
        self.t.send(adalight_frame(out))
