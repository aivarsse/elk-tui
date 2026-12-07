import os
import time

import pytest
from helpers import FakeAK820, FakeLink, wait_for

from elk_tui.device import Proto
from elk_tui.keyboard import (AK820_KEYS, CMD_DIRECT, HidKeyboard, KeyboardOutput, checksum, echo_matches,
                              find_hidraw, frame_packets, packet)
from elk_tui.output import Output

SLOT = {name: slot for slot, name, _, _ in AK820_KEYS}


def test_layout_has_82_keys_left_to_right_top_to_bottom():
    assert len(AK820_KEYS) == 82 and len({k[0] for k in AK820_KEYS}) == 82
    pos = {name: (x, y) for _, name, x, y in AK820_KEYS}
    assert pos["Esc"][1] == 0 and pos["LCtrl"][1] == 1.0
    assert pos["Esc"][0] < pos["F6"][0] < pos["F12"][0] < pos["Delete"][0]
    assert all(0 <= x <= 1 and 0 <= y <= 1 for _, _, x, y in AK820_KEYS)


def test_packet_format():
    p = packet(CMD_DIRECT, 0x150, bytes(range(48)))
    assert len(p) == 64 and p[0] == 4 and p[3] == 0x12 and p[4] == 48 and p[5:7] == b"\x50\x01" and p[7] == 0
    assert p[8:56] == bytes(range(48)) and p[56:] == bytes(8)
    assert (p[1] | p[2] << 8) == checksum(p) == sum(p[3:])
    assert echo_matches(p, p) and not echo_matches(p[:3] + b"\x13" + p[4:], p)


def test_only_live_frames_can_be_sent():
    for cmd in (0x01, 0x02, 0x13, 0x08, 0xAA):   # config, stored settings, firmware
        with pytest.raises(ValueError):
            packet(cmd, 0, b"")


def test_frame_is_seven_chunks_with_keys_in_their_slots():
    colors = [(0, 0, 0)] * 82
    colors[[n for _, n, _, _ in AK820_KEYS].index("Esc")] = (1, 2, 3)
    colors[[n for _, n, _, _ in AK820_KEYS].index("Right")] = (4, 5, 6)
    pk = frame_packets(colors)
    assert [p[5] | p[6] << 8 for p in pk] == [0, 56, 112, 168, 224, 280, 336]
    assert [p[4] for p in pk] == [56] * 6 + [48]
    data = b"".join(p[8:8 + p[4]] for p in pk)
    assert data[0:3] == bytes((1, 2, 3)) and data[SLOT["Right"] * 3:SLOT["Right"] * 3 + 3] == bytes((4, 5, 6))


def make_hidraw(root, n, ids, desc):
    d = root / f"hidraw{n}" / "device"
    d.mkdir(parents=True)
    (d / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID=0003:{ids}\nHID_NAME=Evision AK820\n")
    (d / "report_descriptor").write_bytes(desc)


def test_find_hidraw_picks_the_lighting_collection(tmp_path):
    keyboard_desc = bytes.fromhex("05010906a101")              # Generic Desktop / Keyboard
    vendor_desc = bytes.fromhex("061cff0992a1018504")           # Usage Page 0xFF1C, Usage 0x92
    make_hidraw(tmp_path, 0, "0000320F:0000505B", keyboard_desc)
    make_hidraw(tmp_path, 1, "0000046D:0000C52B", vendor_desc)  # another vendor's device
    make_hidraw(tmp_path, 2, "0000320F:0000505B", vendor_desc)
    assert find_hidraw(str(tmp_path)) == "/dev/hidraw2"
    assert find_hidraw(str(tmp_path / "nothing")) is None


@pytest.fixture
def fake():
    f = FakeAK820()
    yield f
    f.close()


def colors(rgb):
    return [rgb] * 82


def test_frames_reach_the_keyboard_one_echo_at_a_time(fake):
    kb = HidKeyboard(open_device=fake.open)
    kb.start()
    try:
        assert wait_for(lambda: kb.status.startswith("connected"), 3), kb.status
        for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255)):
            kb.send(frame_packets(colors(c)))
            assert wait_for(lambda: fake.frames and fake.slot(fake.frames[-1][1], SLOT["Esc"]) == c, 2)
    finally:
        kb.stop()
    assert not fake.errors and fake.overlap == 0           # never a packet before the previous echo


def test_keep_alive_repeats_the_last_frame(fake):
    kb = HidKeyboard(open_device=fake.open)
    kb.start()
    try:
        kb.send(frame_packets(colors((9, 9, 9))))
        time.sleep(0.8)
    finally:
        kb.stop()
    times = [t for t, _ in fake.frames]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert len(times) >= 5 and max(gaps) < 0.15            # live mode never times out


def test_lost_echo_is_retried():
    f = FakeAK820(drop_echo_of=112)
    kb = HidKeyboard(open_device=f.open)
    kb.start()
    try:
        kb.send(frame_packets(colors((7, 7, 7))))
        assert wait_for(lambda: f.frames, 2) and kb.retries >= 1
    finally:
        kb.stop()
        f.close()


def test_refused_frame_and_unplug_are_reported():
    f = FakeAK820(status=0xFF)
    kb = HidKeyboard(open_device=f.open)
    kb.start()
    try:
        kb.send(frame_packets(colors((1, 1, 1))))
        assert wait_for(lambda: "refused" in kb.status, 3), kb.status
    finally:
        kb.stop()
        f.close()
    f = FakeAK820()
    kb = HidKeyboard(open_device=f.open)
    kb.start()
    try:
        kb.send(frame_packets(colors((1, 1, 1))))
        assert wait_for(lambda: f.frames, 2)
        f.close()                                          # "unplug"
        assert wait_for(lambda: not kb.status.startswith("connected"), 3), kb.status
    finally:
        kb.stop()


def test_missing_keyboard_and_permissions_messages(monkeypatch):
    import elk_tui.keyboard as K
    monkeypatch.setattr(K, "find_hidraw", lambda: None)
    with pytest.raises(OSError, match="not found"):
        HidKeyboard()._open_hidraw()
    monkeypatch.setattr(K, "find_hidraw", lambda: "/dev/hidraw99")
    monkeypatch.setattr(K.os, "open", lambda *a: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(OSError, match="udev rule"):
        HidKeyboard()._open_hidraw()


# ---- KeyboardOutput ----
class FakeTransport:
    def __init__(self):
        self.frames = []

    def send(self, packets):
        data = b"".join(p[8:8 + p[4]] for p in packets)
        self.frames.append({name: tuple(data[s * 3:s * 3 + 3]) for s, name, _, _ in AK820_KEYS})


@pytest.fixture
def kout(settings):
    settings.output_keyboard = True
    t = FakeTransport()
    return t, KeyboardOutput(t, settings, Output(FakeLink(), Proto(0), settings))


def test_fill_brightness_power(kout, settings):
    t, ko = kout
    ko.fill((200, 100, 50), 0.0)
    assert t.frames[-1]["Esc"] == (200, 100, 50) and t.frames[-1]["Right"] == (200, 100, 50)
    settings.brightness = 50
    ko.fill((200, 100, 50), 1.0)
    assert t.frames[-1]["Space"] == (100, 50, 25)
    settings.power = False
    ko.fill((200, 100, 50), 2.0)
    assert t.frames[-1]["Space"] == (0, 0, 0)


def test_unchanged_frames_are_not_resent(kout):
    t, ko = kout
    for i in range(5):
        ko.fill((5, 5, 5), i * 0.04)
    assert len(t.frames) == 1      # the transport's keep-alive repeats it instead


def test_rainbow_test_pattern(kout):
    t, ko = kout
    ko.test(1.0)
    ko.fill((0, 0, 0), time.monotonic())
    f = t.frames[-1]
    assert f["Esc"] != f["Right"] and max(f["Esc"]) == 255


def test_night_light_and_flash_limit(kout, settings):
    t, ko = kout

    class Night:
        kelvin = 3400
    ko.output.night = Night()
    ko.fill((255, 255, 255), 0.0)
    r, g, b = t.frames[-1]["Esc"]
    assert r == 255 and b < g < 255
    ko.output.night = None
    for i in range(100):
        ko.fill((255, 255, 255) if (i // 5) % 2 else (0, 0, 0), 1 + i * 0.02)
    assert ko.limiter.limited_at > 0


# ---- per-key colours from the screen ----
def frame(fn):
    return [[fn(i, j) for i in range(64)] for j in range(36)]


@pytest.mark.parametrize("mode", ["edge", "screen"])
def test_keys_follow_the_picture(settings, mode):
    from elk_tui.screen import ScreenSource
    settings.output_keyboard, settings.kbd_mode = True, mode
    src = ScreenSource(settings)
    if mode == "edge":   # left half red, right half blue
        src.process_frame(frame(lambda i, j: (220, 30, 30) if i < 32 else (30, 30, 220)), 0.0)
    else:                # top half red, bottom half blue
        src.process_frame(frame(lambda i, j: (220, 30, 30) if j < 18 else (30, 30, 220)), 0.0)
    keys = dict(zip([n for _, n, _, _ in AK820_KEYS], src.tick_keys(0.0, 82)))
    if mode == "edge":
        assert keys["Q"][0] > 150 and keys["P"][2] > 150 and keys["Right"][2] > 150
    else:
        assert keys["F6"][0] > 150 and keys["Space"][2] > 150


def test_uniform_mode_uses_the_single_colour(settings):
    from elk_tui.screen import ScreenSource
    settings.output_keyboard, settings.kbd_mode = True, "uniform"
    src = ScreenSource(settings)
    src.process_frame(frame(lambda i, j: (220, 30, 30)), 0.0)
    assert src.tick_keys(0.0, 82) is None            # the engine fills the keyboard with tick()


def test_engine_drives_the_keyboard(settings):
    from elk_tui.effects import ColorSource
    from elk_tui.engine import Engine
    settings.output_keyboard, settings.hue, settings.sat = True, 120.0, 100.0
    link, proto, t = FakeLink(), Proto(0), FakeTransport()
    output = Output(link, proto, settings)
    eng = Engine(settings, output, link, proto)
    eng.keyboard = KeyboardOutput(t, settings, output)
    eng.add("color", ColorSource(settings))
    eng.start()
    try:
        assert wait_for(lambda: t.frames and t.frames[-1]["Esc"] == (0, 255, 0))
    finally:
        eng.stop()


def test_keyboard_calibration_and_shared_test_patch(kout, settings):
    t, ko = kout
    settings.kb_gain_g, settings.kb_black = 50, 10
    ko.fill((200, 200, 200), 0.0)
    assert t.frames[-1]["Esc"] == (200, 100, 200)
    ko.fill((10, 8, 6), 1.0)                          # at or below the cutoff: off
    assert t.frames[-1]["Esc"] == (0, 0, 0)

    class Night:
        kelvin = 3000
    ko.output.night = Night()
    ko.output.show_patch((255, 255, 255))
    ko.fill((0, 0, 255), time.monotonic())            # live colour is ignored while a patch shows
    assert t.frames[-1]["Space"] == (255, 128, 255)   # not warmed; still calibrated
    assert ko.shown[0] == (255, 255, 255)


def test_new_frame_interrupts_a_keep_alive_repeat():
    f = FakeAK820(echo_delay=0.02)                         # slow keyboard: a frame takes ~140 ms
    kb = HidKeyboard(open_device=f.open)
    kb.start()
    try:
        kb.send(frame_packets(colors((1, 1, 1))))
        assert wait_for(lambda: len(f.packets) > 7, 3, step=0.001)   # the keep-alive repeat has begun
        t = time.monotonic()
        kb.send(frame_packets(colors((200, 0, 0))))
        assert wait_for(lambda: f.slot(f.frames[-1][1], SLOT["Esc"]) == (200, 0, 0), 2)
        took = f.frames[-1][0] - t
        # Finishing the repeat first: ~0.26 s. Interrupting it: one chunk + one frame, ~0.16 s.
        assert took < 0.21, took
    finally:
        kb.stop()
        f.close()
    assert not f.errors and f.overlap == 0
