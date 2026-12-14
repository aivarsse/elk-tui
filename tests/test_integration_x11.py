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


def test_solid_color(display, screen):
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


def test_keyboard_follows_the_screen(display, settings):
    """Left half red, right half blue: through real capture and the engine, the
    AK820 (fake keyboard) shows red on its left keys and blue on its right."""
    from helpers import FakeAK820, FakeLink
    from elk_tui.device import Proto
    from elk_tui.engine import Engine
    from elk_tui.keyboard import AK820_KEYS, HidKeyboard, KeyboardOutput
    from elk_tui.output import Output
    settings.source, settings.screen_mode, settings.output_ble = "screen", 0, False
    settings.output_keyboard, settings.kbd_mode = True, "edge"
    display("#000000", "0,0,960,1080,#dc1e1e", "960,0,960,1080,#1e1ec8")
    fake = FakeAK820()
    link, proto = FakeLink(), Proto(0)
    output = Output(link, proto, settings)
    engine = Engine(settings, output, link, proto)
    kb = HidKeyboard(open_device=fake.open)
    engine.keyboard = KeyboardOutput(kb, settings, output)
    engine.add("screen", ScreenSource(settings, kick=engine.kick))
    kb.start()
    engine.start()
    try:
        time.sleep(4)
    finally:
        engine.stop()
        kb.stop()
        fake.close()
    keys = {name: fake.slot(fake.frames[-1][1], slot) for slot, name, _, _ in AK820_KEYS}
    assert keys["Q"][0] > 150 and keys["Q"][2] < 80          # left: red
    assert keys["P"][2] > 150 and keys["P"][0] < 80          # right: blue
    assert not fake.errors and fake.overlap == 0
