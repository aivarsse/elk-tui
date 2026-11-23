"""Drive the real curses app in a pseudo-terminal (needs pyte to read the screen)."""
import fcntl
import json
import os
import pty
import random
import select
import signal
import struct
import termios
import time

import pytest
from helpers import ROOT, run_app

pyte = pytest.importorskip("pyte")
pytestmark = pytest.mark.ui

KEY = {"up": b"\x1bOA", "down": b"\x1bOB", "right": b"\x1bOC", "left": b"\x1bOD",
       "F1": b"\x1bOP", "F2": b"\x1bOQ", "F3": b"\x1bOR", "F4": b"\x1bOS", "F5": b"\x1b[15~", "F6": b"\x1b[17~", "F7": b"\x1b[18~", "F8": b"\x1b[19~",
       "tab": b"\t", "btab": b"\x1b[Z", "enter": b"\r"}


class Term:
    def __init__(self, *args, rows=26, cols=96):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update(TERM="xterm-256color", LANG="C.UTF-8", PYTHONPATH=ROOT)
            argv = run_app(*args)
            os.execvp(argv[0], argv)
        self.raw = bytearray()
        self.resize(rows, cols)

    def resize(self, rows, cols):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        os.kill(self.pid, signal.SIGWINCH)
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if select.select([self.fd], [], [], 0.01)[0]:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                self.raw.extend(data)
                self.stream.feed(data)

    def keys(self, *names, wait=0.25):
        for n in names:
            os.write(self.fd, KEY.get(n, n.encode() if isinstance(n, str) else n))
            self.pump(wait)

    @property
    def text(self):
        return "\n".join(self.screen.display)

    def alive(self):
        return os.waitpid(self.pid, os.WNOHANG) == (0, 0)

    def quit(self):
        os.write(self.fd, b"q")
        self.pump(2.5)
        return os.waitpid(self.pid, 0)[1]


@pytest.fixture
def config(tmp_path):
    return str(tmp_path / "settings.json")


def test_every_page_renders(config):
    t = Term("--demo", "--config", config)
    t.pump(1.5)
    for key, expect in (("F1", "Saturation"), ("F2", "Speed"), ("F3", "Latency"),
                        ("F4", "Dark glow"), ("F5", "Flash limit"), ("F6", "Bottom LEDs"), ("F7", "AK820 sync"),
                        ("F8", "Red dim")):
        t.keys(key)
        assert expect in t.text, t.text
    assert t.quit() == 0 and b"Traceback" not in t.raw


def test_settings_survive_a_restart(config):
    t = Term("--demo", "--config", config)
    t.pump(1.5)
    t.keys("8", "F8", "down", "down", "left")   # orange preset; Calibrate page; red gain 100 -> 99
    assert "Preset" in t.text or "99%" in t.text
    assert t.quit() == 0
    saved = json.load(open(config))
    assert saved["gain_r"] == 99 and saved["tab"] == 7 and round(saved["hue"]) == 14
    t = Term("--demo", "--config", config)
    t.pump(1.5)
    assert "Red gain" in t.text and "99%" in t.text
    assert t.quit() == 0


def test_hex_prompt_and_source_toggles(config):
    t = Term("--demo", "--config", config)
    t.pump(1.5)
    t.keys("#", wait=0.3)
    t.keys(b"00ff00\r")
    assert "Colour set to #00FF00" in t.text
    t.keys("e")
    assert "Effect:" in t.text
    t.keys("e")
    assert "Source: Colour" in t.text
    assert t.quit() == 0


def test_random_input_never_crashes(config):
    random.seed(7)
    t = Term("--demo", "--config", config)
    t.pump(1.5)
    keys = list(KEY.values()) + [b"\x1b[1;2C", b"\x1b[1;2D", b"\x1b[5~", b"\x1b[6~", b" ", b"c", b"v",
                                 b"r", b"h", b"j", b"k", b"l", b"H", b"L", b"\x1b", b"\x7f", "é😀".encode()] \
        + [str(i).encode() for i in range(10)]
    sizes = [(1, 1), (3, 8), (8, 30), (24, 80), (60, 200)]
    for i in range(1500):
        if i % 60 == 0:
            t.resize(*random.choice(sizes))
        elif i % 97 == 0:
            os.write(t.fd, b"#" + bytes(random.choice(b"0123456789abcdefxyz ") for _ in range(5)) + b"\r")
        else:
            os.write(t.fd, random.choice(keys))
        t.pump(0.004)
        assert t.alive()
    t.resize(26, 96)
    assert t.quit() == 0 and b"Traceback" not in t.raw
