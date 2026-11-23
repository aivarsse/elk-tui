"""Shared test utilities."""
import math
import os
import shutil
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakes")


def wait_for(cond, timeout=5.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def require_tools(*tools):
    missing = [t for t in tools if not shutil.which(t)]
    if missing:
        pytest.skip("needs " + ", ".join(missing))


class FakeLink:
    """Records what would be sent to the controller."""

    def __init__(self):
        self.sent = []  # (kind, payload)
        self.address = None
        self.status = "fake"
        self.last_tx = ""
        self.reconnects = 0

    def send(self, kind, payload):
        self.sent.append((kind, payload))

    def reconnect(self):
        self.reconnects += 1

    def set_enabled(self, on):
        self.enabled = bool(on)

    def last(self, kind):
        return next((p for k, p in reversed(self.sent) if k == kind), None)


def flash_times(times, lums, delta=0.2):
    """Independent flash counter: luminance rises of >= delta within 250 ms."""
    out, armed, peak = [], True, 0.0
    for i, (t, lum) in enumerate(zip(times, lums)):
        lo = min(l for tt, l in zip(times[:i + 1], lums[:i + 1]) if tt >= t - 0.25)
        if not armed and lum < peak - delta:
            armed = True
        if armed and lum - lo >= delta:
            out.append(t)
            armed, peak = False, lum
        if not armed:
            peak = max(peak, lum)
    return out


def max_per_second(ts):
    return max((sum(1 for u in ts if t <= u < t + 1.0) for t in ts), default=0)


def kick_frames(bpm, seconds, fps=60, kicks_on=lambda t: True, snare_roll=lambda t: False):
    """Synthetic cava frames: 16 bars whose bass rises and decays like a kick
    drum every beat (shaped like cava's smoothed output), hi-hats on the
    off-beats and a steady pad in the mids. While snare_roll(t), weak bass
    hits come 8 times a second (a build-up). Yields (t, bars, kick_started)."""
    period = 60 / bpm
    lvl = 0.25
    prev_tb = period
    for i in range(int(seconds * fps)):
        t = i / fps
        on = kicks_on(t)
        tb = t % period
        started = on and tb < prev_tb  # first frame of a new beat
        prev_tb = tb
        if on and tb < 0.05:
            lvl += (0.95 - lvl) * 0.6                               # ~3-frame attack
        else:
            lvl = max(0.25 if on else 0.05, lvl * math.exp(-1 / fps / 0.18))
        if snare_roll(t) and t % 0.125 < 1 / fps:
            lvl = max(lvl, 0.3)                                     # weak hit
        hats = 0.35 if (t % (period / 2)) < 0.03 else 0.1
        yield t, [lvl, lvl * 0.9, lvl * 0.7] + [0.3] * 6 + [hats] * 7, started


def run_app(*args):
    """argv for running the app from the source tree."""
    return [sys.executable, "-m", "elk_tui", *args]


def parse_adalight(data):
    """Complete Adalight frames in a byte stream -> list of [(r, g, b), ...]."""
    frames, i = [], 0
    while True:
        i = data.find(b"Ada", i)
        if i < 0 or i + 6 > len(data):
            return frames
        hi, lo, chk = data[i + 3], data[i + 4], data[i + 5]
        n = (hi << 8 | lo) + 1
        end = i + 6 + n * 3
        if chk != hi ^ lo ^ 0x55 or end > len(data):
            i += 1
            continue
        body = data[i + 6:end]
        frames.append([tuple(body[k:k + 3]) for k in range(0, len(body), 3)])
        i = end


class FakeTransport:
    def __init__(self):
        self.frames = []

    def send(self, frame):
        self.frames.append(parse_adalight(frame)[0])


class FakeAK820:
    """A fake AK820 lighting interface on one end of a SOCK_SEQPACKET pair (which,
    like /dev/hidraw, keeps each 64-byte report separate). Checks every packet,
    echoes it like the real keyboard and collects complete direct frames."""

    def __init__(self, echo_delay=0.002, drop_echo_of=None, status=0):
        import socket
        import threading
        self.host, self.dev = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.echo_delay, self.drop_echo_of, self.status = echo_delay, drop_echo_of, status
        self.frames, self.packets, self.errors = [], [], []
        self.overlap = 0          # packets that arrived before the previous one was echoed
        self._buf = bytearray(384)
        self._stop = False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def open(self):
        import os as _os
        return _os.dup(self.host.fileno()), "fake-ak820"   # elk-tui owns (and closes) its own descriptor

    def close(self):
        self._stop = True
        try:
            self.dev.close()
        except OSError:
            pass

    def _run(self):
        import select as _select
        import time as _time
        dropped = False
        while not self._stop:
            try:
                if not _select.select([self.dev], [], [], 0.05)[0]:
                    continue
                pkt = self.dev.recv(64)
            except OSError:
                return
            if not pkt:
                return
            now = _time.monotonic()
            self.packets.append((now, pkt))
            if len(pkt) != 64 or pkt[0] != 4 or pkt[3] != 0x12:
                self.errors.append(f"bad packet {pkt[:8].hex()}")
                continue
            if (pkt[1] | pkt[2] << 8) != sum(pkt[3:64]) & 0xFFFF:
                self.errors.append("bad checksum")
                continue
            length, offset = pkt[4], pkt[5] | pkt[6] << 8
            if offset % 56 or length != min(56, 384 - offset) or offset + length > 384:
                self.errors.append(f"bad chunk {offset}/{length}")
            self._buf[offset:offset + length] = pkt[8:8 + length]
            _time.sleep(self.echo_delay)
            if _select.select([self.dev], [], [], 0)[0]:
                self.overlap += 1
            if self.drop_echo_of == offset and not dropped:
                dropped = True
                continue
            reply = bytearray(pkt)
            reply[7] = self.status
            try:
                self.dev.send(bytes(reply))
            except OSError:
                return
            if offset == 336:
                self.frames.append((now, bytes(self._buf)))

    def slot(self, frame, slot):
        return tuple(frame[slot * 3:slot * 3 + 3])
