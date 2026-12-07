"""AJAZZ AK820 keyboard lighting (USB 320f:505b, EVision chip) over Linux hidraw.

Protocol facts from the MIT-licensed evision-rgb project (docs/PROTOCOL.md,
evision_rgb/protocol.py and layout.py), which documents them as verified on
the AK820:

  * The vendor HID collection (usage page 0xFF1C, usage 0x92) takes 64-byte
    reports: [0] report ID 4, [1..2] checksum (little endian) = sum of bytes
    3..63, [3] command, [4] data length, [5..6] offset (little endian),
    [7] status, [8..63] data (up to 56 bytes).
  * Command 0x12 is a *direct* frame: live colours that are NOT stored in the
    keyboard's flash. A frame is 128 slots x R,G,B = 384 bytes, sent as 7
    chunks; the offset field is the byte offset into those 384 bytes.
  * The keyboard echoes every packet; the next chunk must wait for the echo
    (match checksum, command and offset), or data is lost.
  * Live mode needs a frame at least every ~150 ms. When frames stop, the
    keyboard returns to its own stored lighting by itself.

Only command 0x12 is ever sent: nothing that changes stored settings.
"""
import glob
import os
import select
import threading
import time

from .color import luminance, to8
from .output import Calibration, FlashLimiter

VENDOR_ID, PRODUCT_ID = 0x320F, 0x505B
REPORT_ID = 0x04
PACKET = 64
CHUNK = 56
SLOTS = 128
CMD_DIRECT = 0x12
ALLOWED_COMMANDS = {CMD_DIRECT}   # never anything that writes stored settings
KEEPALIVE = 0.10                  # s: resend the last frame this often while live
ECHO_TIMEOUT = 0.05               # s per packet (the keyboard echoes in ~2 ms)
RETRIES = 2

# The AK820's 82 keys: (slot, name, row) with slot = matrix column * 8 + matrix
# row (evision-rgb layout.py) and row = visual row 0..5, top to bottom.
_KEYS = """
0 Esc 0|1 Grave 1|2 Tab 2|3 CapsLock 3|4 LShift 4|5 LCtrl 5|8 F1 0|9 1 1|10 Q 2|11 A 3|13 LWin 5|16 F2 0|17 2 1|
18 W 2|19 S 3|20 Z 4|21 LAlt 5|24 F3 0|25 3 1|26 E 2|27 D 3|28 X 4|32 F4 0|33 4 1|34 R 2|35 F 3|36 C 4|40 F5 0|
41 5 1|42 T 2|43 G 3|44 V 4|45 Space 5|48 F6 0|49 6 1|50 Y 2|51 H 3|52 B 4|56 F7 0|57 7 1|58 U 2|59 J 3|60 N 4|
64 F8 0|65 8 1|66 I 2|67 K 3|68 M 4|72 F9 0|73 9 1|74 O 2|75 L 3|76 Comma 4|77 RAlt 5|80 F10 0|81 0 1|82 P 2|
83 Semicolon 3|84 Period 4|85 Fn 5|88 F11 0|89 Minus 1|90 LBracket 2|91 Quote 3|92 Slash 4|93 RCtrl 5|96 F12 0|
97 Equal 1|98 RBracket 2|105 Backspace 1|106 Backslash 2|107 Enter 3|108 RShift 4|109 Left 5|114 Delete 0|
115 PageDown 3|116 Up 4|117 Down 5|121 Home 1|122 PageUp 2|123 End 4|125 Right 5
"""


def _parse_keys():
    keys = []
    for item in _KEYS.replace("\n", "").split("|"):
        slot, name, row = item.split()
        slot, row = int(slot), int(row)
        x = (slot // 8 + 0.5) / 16     # matrix columns run left to right
        keys.append((slot, name, x, row / 5))
    return keys


AK820_KEYS = _parse_keys()   # (slot, name, x 0..1, y 0..1)


def checksum(buf):
    return sum(buf[3:PACKET]) & 0xFFFF


def packet(cmd, offset, data):
    if cmd not in ALLOWED_COMMANDS:
        raise ValueError(f"command {cmd:#04x} is not allowed")
    if len(data) > CHUNK:
        raise ValueError("chunk too long")
    buf = bytearray(PACKET)
    buf[0] = REPORT_ID
    buf[3] = cmd
    buf[4] = len(data)
    buf[5], buf[6] = offset & 0xFF, (offset >> 8) & 0xFF
    buf[8:8 + len(data)] = data
    c = checksum(buf)
    buf[1], buf[2] = c & 0xFF, c >> 8
    return bytes(buf)


def frame_packets(colors):
    """Key colours (one per AK820_KEYS entry) -> the 7 direct-frame packets."""
    rgb = bytearray(SLOTS * 3)
    for (slot, _, _, _), c in zip(AK820_KEYS, colors):
        rgb[slot * 3:slot * 3 + 3] = bytes(to8(c))
    return [packet(CMD_DIRECT, i, bytes(rgb[i:i + CHUNK])) for i in range(0, len(rgb), CHUNK)]


def echo_matches(reply, pkt):
    return (len(reply) >= 8 and reply[0] == REPORT_ID and reply[1:4] == pkt[1:4]
            and reply[5:7] == pkt[5:7])


def find_hidraw(sysfs="/sys/class/hidraw"):
    """The /dev/hidrawN node of the AK820's lighting collection, or None."""
    for node in sorted(glob.glob(os.path.join(sysfs, "hidraw*"))):
        try:
            uevent = open(os.path.join(node, "device", "uevent")).read().upper()
            desc = open(os.path.join(node, "device", "report_descriptor"), "rb").read()
        except OSError:
            continue
        if f"{VENDOR_ID:08X}:{PRODUCT_ID:08X}" not in uevent:
            continue
        # Usage Page (Vendor 0xFF1C) followed by Usage 0x92: the lighting collection.
        if b"\x06\x1c\xff" in desc and b"\x09\x92" in desc:
            return "/dev/" + os.path.basename(node)
    return None


class HidKeyboard:
    """Streams direct frames to the keyboard: newest frame wins, each packet
    waits for its echo, the last frame is repeated to keep live mode on."""

    def __init__(self, open_device=None):
        self.open_device = open_device or self._open_hidraw
        self.status = "off"
        self.path = None
        self.fps = 0.0
        self.retries = 0
        self._frame = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.status = "starting..."
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        """Stop sending: the keyboard goes back to its own lighting by itself."""
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        self.status = "off"
        self.path = None

    def send(self, packets):
        with self._cond:
            self._frame = packets
            self._cond.notify_all()

    def _open_hidraw(self):
        path = find_hidraw()
        if path is None:
            raise OSError("AK820 not found (is it plugged in by USB cable?)")
        try:
            return os.open(path, os.O_RDWR | os.O_NONBLOCK), path
        except PermissionError:
            raise OSError(f"no permission for {path}: install the udev rule (see README)") from None

    def _transact(self, fd, pkt):
        for _ in range(RETRIES + 1):
            while select.select([fd], [], [], 0)[0]:  # drop stale echoes
                if not os.read(fd, PACKET):
                    raise OSError("keyboard disconnected")  # readable but empty: the device is gone
            os.write(fd, pkt)
            deadline = time.monotonic() + ECHO_TIMEOUT
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([fd], [], [], left)[0]:
                    break
                reply = os.read(fd, PACKET)
                if not reply:
                    raise OSError("keyboard disconnected")
                if echo_matches(reply, pkt):
                    if reply[7] != 0:
                        raise OSError(f"keyboard refused the frame (status {reply[7]:#04x})")
                    return
            self.retries += 1
        raise OSError("keyboard did not answer")

    def _run(self):
        while not self._stop.is_set():
            fd = None
            try:
                self.status = "looking for the AK820..."
                fd, self.path = self.open_device()
                self.status = f"connected: {self.path}"
                last, sent_at = None, 0.0
                frames, t_fps = 0, time.monotonic()
                while not self._stop.is_set():
                    with self._cond:
                        self._cond.wait_for(lambda: self._frame is not last or self._stop.is_set(), KEEPALIVE)
                        frame = self._frame
                    if self._stop.is_set():
                        break
                    if frame is None:
                        continue
                    now = time.monotonic()
                    keepalive = frame is last
                    if keepalive and now - sent_at < KEEPALIVE:
                        continue
                    for pkt in frame:
                        if keepalive and self._frame is not last:
                            break  # a new frame is waiting: send it now, not after this repeat
                        self._transact(fd, pkt)
                    else:
                        last, sent_at = frame, now
                        frames += 1
                    if now - t_fps >= 1.0:
                        self.fps, frames, t_fps = frames / (now - t_fps), 0, now
                        self.status = f"connected: {self.path}, {self.fps:.0f} fps"
            except Exception as e:
                self.path = None
                self.status = str(e)[:150] or type(e).__name__
                self._stop.wait(2.0)
            finally:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass


class KeyboardOutput:
    """Last stage for the keyboard: power, brightness, night light, flash limit, calibration."""

    def __init__(self, transport, settings, output):
        self.t = transport
        self.s = settings
        self.output = output
        self.cal = Calibration(settings, "kb_")
        self.limiter = FlashLimiter(settings)
        self.shown = None              # last frame shown (before calibration)
        self._test_until = 0.0
        self._sent = None

    count = len(AK820_KEYS)

    def test(self, seconds=6.0):
        """A rainbow from left to right: shows the keyboard is reached and oriented."""
        self._test_until = time.monotonic() + seconds
        self._sent = None

    def testing(self, now):
        return now < self._test_until

    def invalidate(self):
        self._sent = None

    def fill(self, rgb, now):
        self.emit_keys([rgb] * self.count, now)

    def emit_keys(self, colors, now):
        s = self.s
        if not s.output_keyboard or len(colors) != self.count:
            return
        if now < self._test_until:
            from .color import hsv_rgb
            frame = [hsv_rgb(x, 1.0, 1.0) for _, _, x, _ in AK820_KEYS]
        elif not s.power:
            frame = [(0, 0, 0)] * self.count
        else:
            k = s.brightness / 100
            patch = self.output.patch(now)
            if patch is not None:       # calibration test colour: no night light, no limiter
                frame = [to8((patch[0] * k, patch[1] * k, patch[2] * k))] * self.count
            else:
                warm = self.output.warm
                frame = [warm(to8((r * k, g * k, b * k))) for r, g, b in colors]
                mean = [sum(c[i] for c in frame) / self.count for i in range(3)]
                f = self.limiter.factor(luminance(mean), now)
                if f != 1.0:
                    frame = [to8((r * f, g * f, b * f)) for r, g, b in frame]
        self.shown = frame
        out = self.cal.frame(frame)
        if out == self._sent:
            return  # unchanged: the transport repeats the last frame as keep-alive
        self._sent = out
        self.t.send(frame_packets(out))
