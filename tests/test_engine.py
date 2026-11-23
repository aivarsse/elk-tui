import time

from helpers import FakeLink, wait_for

from elk_tui.device import Proto
from elk_tui.engine import Engine
from elk_tui.output import Output


class StubSource:
    def __init__(self, colour):
        self.colour, self.active, self.activations = colour, False, 0

    def activate(self, now):
        self.active = True
        self.activations += 1

    def deactivate(self):
        self.active = False

    def tick(self, now):
        return self.colour


def test_switching_sources(settings):
    link, proto = FakeLink(), Proto(0)
    engine = Engine(settings, Output(link, proto, settings), link, proto)
    a, b = StubSource((255, 0, 0)), StubSource((0, 0, 255))
    engine.add("color", a)
    engine.add("music", b)
    engine.start()
    try:
        assert wait_for(lambda: link.last("mode") == proto.color(255, 0, 0))
        for _ in range(50):
            engine.set_source("music")
            engine.set_source("color")
        engine.set_source("music")
        assert wait_for(lambda: link.last("mode") == proto.color(0, 0, 255))
        assert b.active and not a.active
        n = b.activations
        engine.refresh()
        assert wait_for(lambda: b.activations == n + 1)    # refresh re-applies the source
        engine.resync()
        assert wait_for(lambda: link.last("bri") is not None and link.last("power") is not None)
        settings.source = "unknown"
        assert wait_for(lambda: a.active)                  # falls back to colour
    finally:
        engine.stop()
    assert not engine.error and not a.active
