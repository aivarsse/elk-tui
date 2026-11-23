import os
import time

import pytest
from helpers import FakeLink, FakeTransport, parse_adalight, wait_for

from elk_tui.device import Proto
from elk_tui.engine import Engine
from elk_tui.layout import FIRST_LED_COLOR, Layout
from elk_tui.output import Output
from elk_tui.screen import ScreenSource
from elk_tui.screen.zones import zone_colors
from elk_tui.strip import SerialStrip, StripOutput, adalight_frame


def setup_strip(settings, b=4, r=2, t=4, l=2):
    settings.output_strip = True
    settings.leds_bottom, settings.leds_right, settings.leds_top, settings.leds_left = b, r, t, l


def test_adalight_frame():
    f = adalight_frame([(1, 2, 3), (4, 5, 6)])
    assert f[:6] == bytes((0x41, 0x64, 0x61, 0, 1, 0 ^ 1 ^ 0x55)) and f[6:] == bytes(range(1, 7))
    assert parse_adalight(b"junk" + f + f[:5]) == [[(1, 2, 3), (4, 5, 6)]]
    big = adalight_frame([(0, 0, 0)] * 300)
    assert big[3:6] == bytes((1, 43, 1 ^ 43 ^ 0x55))


def test_zone_colors_follow_each_edge():
    from elk_tui.layout import zone_regions
    rows = [[(220, 30, 30) if i < 32 else (30, 30, 220) for i in range(64)] for _ in range(36)]
    lay = Layout(bottom=8, right=4, top=8, left=4)
    cols = zone_colors(rows, zone_regions(lay.positions(), 64, 36), 1.0)
    for (side, t), (r, g, b) in zip(lay.positions(), cols):
        if side == "left":
            assert r > 150 and b < 80
        if side == "right":
            assert b > 150 and r < 80
    bottom = [c for (s, _), c in zip(lay.positions(), cols) if s == "bottom"]
    assert bottom[0][0] > 150 and bottom[-1][2] > 150


# ---- StripOutput ----
@pytest.fixture
def out(settings):
    setup_strip(settings)
    t = FakeTransport()
    return t, StripOutput(t, settings, Output(FakeLink(), Proto(0), settings))


def test_fill_and_brightness(out, settings):
    t, so = out
    so.fill((200, 100, 50), 0.0)
    assert t.frames[-1] == [(200, 100, 50)] * 12
    settings.brightness = 50
    so.fill((200, 100, 50), 1.0)
    assert t.frames[-1][0] == (100, 50, 25)


def test_power_off_is_black(out, settings):
    t, so = out
    settings.power = False
    so.fill((255, 255, 255), 0.0)
    assert t.frames[-1] == [(0, 0, 0)] * 12


def test_layout_test_pattern(out, settings):
    t, so = out
    so.test(1.0)
    so.fill((0, 0, 0), time.monotonic())
    assert t.frames[-1] == Layout.from_settings(settings).test_pattern() and t.frames[-1][0] == FIRST_LED_COLOR


def test_white_balance_and_night_light(out, settings):
    t, so = out
    settings.strip_gain_b = 50
    settings.gain_g = 10          # the controller's own calibration does not apply to the strip
    so.fill((200, 200, 200), 0.0)
    assert t.frames[-1][0] == (200, 200, 100)

    class Night:
        kelvin = 3400
    so.output.night = Night()
    so.fill((255, 255, 255), 1.0)
    r, g, b = t.frames[-1][0]
    assert r == 255 and g < 255 and b < g


def test_flash_limit_scales_the_whole_strip(out, settings):
    from helpers import flash_times, max_per_second
    from elk_tui.color import luminance
    t, so = out
    times, lums = [], []
    for i in range(100):  # 10 Hz full-strip strobe for 2 s
        now = i * 0.02
        so.fill((255, 255, 255) if (i // 5) % 2 else (0, 0, 0), now)
        times.append(now)
        lums.append(luminance(so.shown[0]))       # what the strip shows at each step
    assert so.limiter.limited_at > 0
    assert max_per_second(flash_times(times, lums)) <= settings.max_flashes


def test_wrong_pixel_count_is_ignored(out):
    t, so = out
    so.emit_pixels([(1, 1, 1)] * 3, 0.0)
    assert t.frames == []


# ---- Engine: per-LED pixels vs fill ----
class PixelSource:
    def __init__(self):
        self.active = False

    def activate(self, now):
        self.active = True

    def deactivate(self):
        self.active = False

    def tick(self, now):
        return (10, 20, 30)

    def tick_pixels(self, now, count):
        return [(i, i, i) for i in range(count)]


def test_engine_sends_pixels_or_fills(settings):
    setup_strip(settings)
    link, proto, t = FakeLink(), Proto(0), FakeTransport()
    output = Output(link, proto, settings)
    eng = Engine(settings, output, link, proto)
    eng.strip = StripOutput(t, settings, output)
    from elk_tui.effects import ColorSource
    eng.add("color", ColorSource(settings))
    eng.add("screen", PixelSource())
    eng.start()
    try:
        assert wait_for(lambda: t.frames and t.frames[-1] == [(255, 255, 255)] * 12)    # colour: filled
        eng.set_source("screen")
        assert wait_for(lambda: t.frames[-1] == [(i, i, i) for i in range(12)])          # per-LED
        settings.output_ble = False
        link.sent.clear()
        time.sleep(0.3)
        assert not [k for k, _ in link.sent if k == "mode"]                             # Bluetooth off
    finally:
        eng.stop()


def test_screen_source_gives_per_led_colours(settings):
    setup_strip(settings, 8, 4, 8, 4)
    src = ScreenSource(settings)
    rows = [[(220, 30, 30) if i < 32 else (30, 30, 220) for i in range(64)] for _ in range(36)]
    src.process_frame(rows, 0.0)
    px = src.tick_pixels(0.0, 24)
    assert len(px) == 24 and px[0][0] > 150 and px[7][2] > 150      # bottom: red at left, blue at right
    assert src.tick_pixels(0.0, 23) is None                          # layout mismatch: fill instead
    settings.output_strip = False
    src.process_frame(rows, 0.1)
    assert src.pixel_target is None


# ---- SerialStrip over a pseudo-terminal (a fake ESP32) ----
def read_all(fd, seconds=0.5):
    import select
    data, end = b"", time.monotonic() + seconds
    while time.monotonic() < end:
        if select.select([fd], [], [], 0.05)[0]:
            try:
                data += os.read(fd, 65536)
            except OSError:
                break
    return data


@pytest.fixture
def pty_device():
    pytest.importorskip("serial")
    opened = []

    def make():
        master, slave = os.openpty()
        opened.extend([master, slave])
        return master, os.ttyname(slave)
    yield make
    for fd in opened:
        try:
            os.close(fd)
        except OSError:
            pass


def test_frames_reach_the_device(settings, pty_device):
    master, path = pty_device()
    settings.strip_port = path
    strip = SerialStrip(settings)
    strip.start()
    try:
        assert wait_for(lambda: strip.status.startswith("connected"), 5), strip.status
        frame = adalight_frame([(1, 2, 3)] * 5)
        for _ in range(3):
            strip.send(frame)
            strip.send(frame[:])   # same content, new object: still sent
            time.sleep(0.05)
        frames = parse_adalight(read_all(master))
        assert frames and all(f == [(1, 2, 3)] * 5 for f in frames)
    finally:
        strip.stop(count=5)
    assert parse_adalight(read_all(master, 0.3))[-1] == [(0, 0, 0)] * 5   # LEDs off on exit


def test_auto_detect_picks_the_board_that_greets(settings, pty_device):
    import threading
    m1, p1 = pty_device()      # some other serial device: silent
    m2, p2 = pty_device()      # the ESP32: says "Ada" every 0.2 s while idle, like the firmware
    stop = threading.Event()

    def greet():
        while not stop.wait(0.2):
            try:
                os.write(m2, b"Ada\n")
            except OSError:
                return
    threading.Thread(target=greet, daemon=True).start()
    strip = SerialStrip(settings, ports=lambda: [p1, p2])
    strip.PROBE_TIME = 0.5
    strip.start()
    try:
        assert wait_for(lambda: strip.port == p2, 5), strip.status
    finally:
        stop.set()
        strip.stop()


def test_no_device_gives_a_clear_status(settings):
    pytest.importorskip("serial")
    strip = SerialStrip(settings, ports=lambda: [])
    strip.start()
    try:
        assert wait_for(lambda: "no ESP32" in strip.status, 3), strip.status
    finally:
        strip.stop()


def test_unplugged_device_is_noticed(settings, pty_device):
    master, path = pty_device()
    settings.strip_port = path
    strip = SerialStrip(settings)
    strip.start()
    try:
        assert wait_for(lambda: strip.status.startswith("connected"), 5)
        os.close(master)                          # "unplug"
        assert wait_for(lambda: strip.port is None and not strip.status.startswith("connected"), 5), strip.status
    finally:
        strip.stop()
