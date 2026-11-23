"""Engine: ticks the active source and pushes its colour through Output."""
import threading
import time
from typing import Optional, Protocol, Tuple

from .color import clamp


class Source(Protocol):
    """What the Engine drives. One source is active at a time.

    activate(now)   called when the source becomes active, and again on
                    refresh/resync; must be safe to call repeatedly
    deactivate()    stop background work (processes, threads)
    tick(now)       the colour to show now, or None to leave the lights alone
                    (e.g. a built-in effect runs on the controller)
    """

    def activate(self, now: float) -> None: ...

    def deactivate(self) -> None: ...

    def tick(self, now: float) -> Optional[Tuple[int, int, int]]: ...


class Engine:
    MIN_GAP = 0.005  # s between ticks; Link.MIN_GAP spaces the Bluetooth writes

    def __init__(self, settings, output, link, proto):
        self.s, self.output, self.link, self.proto = settings, output, link, proto
        self.sources = {}
        self.strip = None      # StripOutput, optional
        self.keyboard = None   # KeyboardOutput, optional
        self.error = ""
        self._kick = threading.Event()
        self._stop = False
        self._active = None
        self._active_name = None
        self._gen = 0
        self._applied = -1
        self._resync = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def add(self, name: str, source: Source):
        self.sources[name] = source

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True
        self.kick()
        self._thread.join(timeout=3)
        if self._active:
            self._active.deactivate()

    def kick(self):
        self._kick.set()

    def refresh(self):
        """Re-apply the active source (e.g. a different effect was chosen)."""
        self._gen += 1
        self.kick()

    def set_source(self, name):
        self.s.source = name
        self.refresh()

    def resync(self):
        """After (re)connecting: push power, brightness and the current output."""
        self._resync = True
        self.kick()

    @property
    def active_name(self):
        return self._active_name

    def _run(self):
        last = 0.0
        while not self._stop:
            self._kick.wait(1.0 / clamp(self.s.rate, 5, 50))
            self._kick.clear()
            if self._stop:
                break
            now = time.monotonic()
            if now - last < self.MIN_GAP:  # Link spaces the actual writes itself
                time.sleep(self.MIN_GAP - (now - last))
                now = time.monotonic()
            last = now
            try:
                self._step(now)
                self.error = ""
            except Exception as e:
                self.error = f"engine error: {type(e).__name__}: {e}"

    def _step(self, now):
        name = self.s.source if self.s.source in self.sources else "color"
        resync, self._resync = self._resync, False
        if resync:
            self.link.send("power", self.proto.power(self.s.power))
            self.link.send("bri", self.proto.brightness(self.s.brightness))
            if self.strip is not None:
                self.strip.invalidate()
            if self.keyboard is not None:
                self.keyboard.invalidate()
        if name != self._active_name or self._gen != self._applied or resync:
            if self._active and name != self._active_name:
                self._active.deactivate()
            self._active_name, self._active, self._applied = name, self.sources[name], self._gen
            self.output.invalidate()
            self._active.activate(now)
        rgb = self._active.tick(now)
        if rgb is not None and self.s.output_ble:
            self.output.emit(rgb, now)
        strip = self.strip
        if strip is not None and self.s.output_strip:
            pixels = None
            if hasattr(self._active, "tick_pixels"):
                pixels = self._active.tick_pixels(now, strip.count)  # per-LED (movie mode)
            if pixels is not None:
                strip.emit_pixels(pixels, now)
            elif rgb is not None or strip.testing(now):
                strip.fill(rgb or (0, 0, 0), now)                 # one colour for the whole strip
        kb = self.keyboard
        if kb is not None and self.s.output_keyboard:
            keys = None
            if hasattr(self._active, "tick_keys"):
                keys = self._active.tick_keys(now, kb.count)     # per key (movie mode, edge/screen)
            if keys is not None:
                kb.emit_keys(keys, now)
            elif rgb is not None or kb.testing(now):
                kb.fill(rgb or (0, 0, 0), now)
