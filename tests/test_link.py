"""Link against a scriptable fake bleak (slow writes, failures, drops)."""
import importlib.util
import os
import sys
import threading
import time

import pytest
from helpers import FAKES, wait_for

from elk_tui.device import Link, Proto


@pytest.fixture
def fake():
    spec = importlib.util.spec_from_file_location("bleak", os.path.join(FAKES, "fake_bleak.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    saved = sys.modules.get("bleak")
    sys.modules["bleak"] = mod
    mod.Cfg.reset()
    yield mod.Cfg
    if saved is None:
        sys.modules.pop("bleak", None)
    else:
        sys.modules["bleak"] = saved


@pytest.fixture
def link(fake):
    links = []

    def make(**kw):
        links.append(Link(**kw))
        return links[-1]
    yield make
    for lk in links:
        lk.close()


P = Proto(0)


def connected(lk, timeout=5):
    return wait_for(lambda: lk.status.startswith("connected"), timeout)


def test_flood_is_coalesced_and_final_value_lands(fake, link):
    fake.write_delay = 0.03
    lk = link()
    assert connected(lk)
    sent_at, lock, last = {}, threading.Lock(), [None]
    counter = [0]

    def flood():
        for _ in range(3000):
            with lock:
                counter[0] += 1
                n = counter[0]
                p = P.color(n >> 16 & 255, n >> 8 & 255, n & 255)
                sent_at[p], last[0] = time.monotonic(), p
                lk.send("mode", p)
            time.sleep(0.0003)
    threads = [threading.Thread(target=flood) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert wait_for(lambda: fake.writes and fake.writes[-1][1] == last[0])
    latency = max(w - sent_at[p] for w, p in fake.writes if p in sent_at)
    assert latency < 0.15 and len(fake.writes) < 100


def test_failed_write_loses_nothing(fake, link):
    lk = link()
    assert connected(lk)
    fake.write_fail_next = 1
    lk.send("power", P.power(True))
    lk.send("mode", P.color(1, 2, 3))
    lk.send("bri", P.brightness(42))
    assert wait_for(lambda: {P.power(True), P.color(1, 2, 3), P.brightness(42)} <= {p for _, p in fake.writes}, 8)


def test_reconnects_after_drops(fake, link):
    fake.drop_after, fake.write_delay = 5, 0.01
    lk = link()
    assert connected(lk)
    for i in range(200):
        lk.send("mode", P.color(i % 256, 0, 0))
        time.sleep(0.005)
    lk.send("mode", P.color(9, 9, 9))
    assert wait_for(lambda: fake.writes[-1][1] == P.color(9, 9, 9), 10) and fake.connects > 1


def test_retries_scan_and_connect_failures(fake, link):
    fake.scan_fail = fake.connect_fail = 2
    lk = link()
    lk.send("mode", P.color(7, 7, 7))
    assert connected(lk, 25) and wait_for(lambda: fake.writes and fake.writes[-1][1] == P.color(7, 7, 7))


def test_wrong_saved_address_falls_back_to_name_scan(fake, link):
    fake.known_address = "BE:00:00:00:00:01"
    seen = []
    lk = link(address="11:22:33:44:55:66")
    lk.on_connect = seen.append
    assert connected(lk) and seen == ["BE:00:00:00:00:01"]


def test_quit_during_scan_is_immediate(fake):
    fake.scan_delay = 10
    lk = Link()
    time.sleep(0.3)
    t = time.monotonic()
    lk.close()
    assert time.monotonic() - t < 0.5 and not lk._thread.is_alive()


def test_quit_while_connected_releases_the_device(fake):
    lk = Link()
    assert connected(lk)
    lk.close()
    assert fake.disconnects == 1


def test_demo_mode_needs_no_bluetooth():
    lk = Link(demo=True)
    try:
        lk.send("mode", P.color(1, 2, 3))
        assert wait_for(lambda: lk.last_tx == P.color(1, 2, 3).hex(" "))
    finally:
        lk.close()


def test_writes_are_spaced_but_never_delayed_after_idle(fake, link):
    lk = link()
    assert connected(lk)
    lk.send("power", P.power(True))
    lk.send("bri", P.brightness(50))
    lk.send("mode", P.color(1, 1, 1))
    assert wait_for(lambda: len(fake.writes) >= 3)
    times = [t for t, _ in fake.writes[-3:]]
    assert all(b - a >= lk.MIN_GAP * 0.9 for a, b in zip(times, times[1:]))   # a batch is spaced out
    time.sleep(0.1)                                                           # idle
    t = time.monotonic()
    lk.send("mode", P.color(2, 2, 2))
    assert wait_for(lambda: fake.writes[-1][1] == P.color(2, 2, 2))
    assert fake.writes[-1][0] - t < 0.01                                      # no pause after idle


def test_write_after_the_gap_sends_the_newest_color(fake, link):
    """A color that arrives while the link waits out the write gap replaces the
    one that was waiting: the stale color is never sent, the new one isn't late."""
    lk = link()
    lk.min_gap = 0.08
    assert connected(lk)
    lk.send("mode", P.color(1, 1, 1))
    assert wait_for(lambda: fake.writes and fake.writes[-1][1] == P.color(1, 1, 1), step=0.001)
    t0 = fake.writes[-1][0]
    time.sleep(0.01)
    lk.send("mode", P.color(2, 2, 2))      # waits for the gap...
    time.sleep(0.02)
    lk.send("mode", P.color(3, 3, 3))      # ...and is replaced by this one meanwhile
    assert wait_for(lambda: fake.writes[-1][1] == P.color(3, 3, 3), 1)
    assert P.color(2, 2, 2) not in [p for _, p in fake.writes]
    assert fake.writes[-1][0] - t0 < 0.08 + 0.03                              # right after the gap


def test_write_gap_follows_the_setting(fake, link):
    lk = link()
    assert connected(lk)
    lk.min_gap = 0.05
    for i, kind in enumerate(("power", "bri", "spd", "mode")):   # different kinds: nothing coalesces
        lk.send(kind, P.brightness(i))
    assert wait_for(lambda: len(fake.writes) >= 4 and fake.writes[-1][1] == P.brightness(3), 2)
    times = [t for t, _ in fake.writes[-4:]]
    assert all(b - a >= 0.05 * 0.9 for a, b in zip(times, times[1:]))
