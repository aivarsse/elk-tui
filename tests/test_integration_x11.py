"""Screen capture from a virtual X display (Xvfb + mss)."""
import os
import subprocess
import sys
import time

import pytest
from helpers import FAKES, require_tools, wait_for

from elk_tui.color import rgb_hsv
from elk_tui.screen import ScreenSource

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def display():
    require_tools("Xvfb")
    pytest.importorskip("mss")
    pytest.importorskip("Xlib")
    xvfb = subprocess.Popen(["Xvfb", ":93", "-noreset", "-screen", "0", "1920x1080x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    old = {k: os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY")}
    os.environ["DISPLAY"] = ":93"
    os.environ.pop("WAYLAND_DISPLAY", None)

    def paint(*spec):
        subprocess.run([sys.executable, os.path.join(FAKES, "xpaint.py"), *spec], check=True)
        time.sleep(0.8)
    yield paint
    xvfb.kill()
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture
def screen(settings):
    settings.smoothing = 0
    src = ScreenSource(settings)
    yield src
    src.deactivate()


def test_solid_colour(display, screen):
    display("#0a40ff")
    screen.activate(time.monotonic())
    assert wait_for(lambda: screen.fps >= 10, 4), screen.status
    rgb = screen.tick(time.monotonic())
    assert screen.backend == "mss" and 220 < rgb_hsv(rgb)[0] * 360 < 235


def test_letterboxed_movie(display, screen):
    display("#000000", "0,140,1920,800,#ff7a00")
    screen.activate(time.monotonic())
    assert wait_for(lambda: screen.crop[0] >= 3 and screen.crop[1] >= 3, 4), screen.crop
    assert 20 < rgb_hsv(screen.tick(time.monotonic()))[0] * 360 < 35


def test_monitor_switch_and_cpu(display, screen, settings):
    display("#20a040")
    screen.activate(time.monotonic())
    assert wait_for(lambda: screen.fps > 0, 4)
    settings.monitor = 0
    time.sleep(1.5)
    assert "fps" in screen.status
    cpu = time.process_time()
    time.sleep(4)
    assert (time.process_time() - cpu) / 4 < 0.5   # capturing 1080p must stay cheap


def test_strip_gets_per_led_colours_from_the_screen(display, settings):
    """Left half red, right half blue: through real capture, the engine and the
    USB transport (a pseudo-terminal standing in for the ESP32)."""
    pytest.importorskip("serial")
    import select
    from helpers import FakeLink, parse_adalight
    from elk_tui.device import Proto
    from elk_tui.engine import Engine
    from elk_tui.layout import Layout
    from elk_tui.output import Output
    from elk_tui.strip import SerialStrip, StripOutput
    master, slave = os.openpty()
    settings.source, settings.screen_mode, settings.output_strip, settings.output_ble = "screen", 0, True, False
    settings.leds_bottom, settings.leds_right, settings.leds_top, settings.leds_left = 16, 9, 16, 9
    settings.strip_port = os.ttyname(slave)
    display("#000000", "0,0,960,1080,#dc1e1e", "960,0,960,1080,#1e1ec8")
    link, proto = FakeLink(), Proto(0)
    output = Output(link, proto, settings)
    engine = Engine(settings, output, link, proto)
    transport = SerialStrip(settings)
    engine.strip = StripOutput(transport, settings, output)
    engine.add("screen", ScreenSource(settings, kick=engine.kick))
    transport.start()
    engine.start()
    data = b""
    try:
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if select.select([master], [], [], 0.05)[0]:
                data += os.read(master, 65536)
    finally:
        engine.stop()
        transport.stop()
        os.close(master)
        os.close(slave)
    frames = parse_adalight(data)
    assert len(frames) >= 2, f"only {len(frames)} frames"   # a still picture is re-sent about once a second
    last = frames[-1]
    for (side, t), (r, g, b) in zip(Layout.from_settings(settings).positions(), last):
        if side == "left":
            assert r > 150 and b < 80, (side, t, (r, g, b))
        if side == "right":
            assert b > 150 and r < 80, (side, t, (r, g, b))


def test_probe_matches_the_grid(display):
    """probe() must read exactly the pixels probe_ref() takes from a grid, or
    a still picture would look like a cut."""
    from elk_tui.screen.analyze import probe_diff
    from elk_tui.screen.x11 import MssGrabber
    display("#000000", "0,0,700,1080,#c83232", "700,300,900,500,#32c850", "1600,0,320,1080,#3232c8")
    g = MssGrabber(1)
    try:
        _, _, rows = g.grid(64)
        assert probe_diff(g.probe_ref(rows), g.probe(64)) == 0
        display("#ffffff")
        assert probe_diff(g.probe_ref(rows), g.probe(64)) > 0.5
    finally:
        g.close()


def test_keyboard_and_strip_follow_the_screen_together(display, settings):
    """Left half red, right half blue: the strip (fake ESP32 on a pty) and the
    AK820 (fake keyboard) get matching colours on each side."""
    pytest.importorskip("serial")
    import select
    from helpers import FakeAK820, FakeLink, parse_adalight
    from elk_tui.device import Proto
    from elk_tui.engine import Engine
    from elk_tui.keyboard import AK820_KEYS, HidKeyboard, KeyboardOutput
    from elk_tui.layout import Layout
    from elk_tui.output import Output
    from elk_tui.strip import SerialStrip, StripOutput
    master, slave = os.openpty()
    settings.source, settings.screen_mode, settings.output_ble = "screen", 0, False
    settings.output_strip, settings.output_keyboard, settings.kbd_mode = True, True, "edge"
    settings.leds_bottom, settings.leds_right, settings.leds_top, settings.leds_left = 16, 9, 16, 9
    settings.strip_port = os.ttyname(slave)
    display("#000000", "0,0,960,1080,#dc1e1e", "960,0,960,1080,#1e1ec8")
    fake = FakeAK820()
    link, proto = FakeLink(), Proto(0)
    output = Output(link, proto, settings)
    engine = Engine(settings, output, link, proto)
    transport, kb = SerialStrip(settings), HidKeyboard(open_device=fake.open)
    engine.strip = StripOutput(transport, settings, output)
    engine.keyboard = KeyboardOutput(kb, settings, output)
    engine.add("screen", ScreenSource(settings, kick=engine.kick))
    transport.start()
    kb.start()
    engine.start()
    data = b""
    try:
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if select.select([master], [], [], 0.05)[0]:
                data += os.read(master, 65536)
    finally:
        engine.stop()
        transport.stop()
        kb.stop()
        fake.close()
        os.close(master)
        os.close(slave)
    strip = dict(zip(Layout.from_settings(settings).positions(), parse_adalight(data)[-1]))
    keys = {name: fake.slot(fake.frames[-1][1], slot) for slot, name, _, _ in AK820_KEYS}
    left_led = next(c for (side, t), c in strip.items() if side == "bottom" and t < 0.2)
    right_led = next(c for (side, t), c in strip.items() if side == "bottom" and t > 0.8)
    assert left_led[0] > 150 and keys["Q"][0] > 150          # left: red on both
    assert right_led[2] > 150 and keys["P"][2] > 150         # right: blue on both
    assert not fake.errors and fake.overlap == 0
