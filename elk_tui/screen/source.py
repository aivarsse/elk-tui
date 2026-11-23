"""Screen source: Movie / Ambient colour from a capture backend."""
import math
import os
import threading
import time

from ..color import clamp, hsv_rgb, lerp, rgb_hsv, to8
from ..layout import Layout, key_regions, zone_regions
from ..settings import Settings
from .analyze import NEUTRAL, color_groups, find_crop, frame_diff, group_color, pick_group, probe_diff
from .base import ScreenError
from .capture import make_grabber
from .zones import ZoneSet


class ScreenSource:
    MODES = ["Movie", "Ambient"]
    GRID_W = 64
    CAPTURE_FPS = 20  # regular full captures for polled backends (mss, grim)
    PROBE_INTERVAL = 0.008  # between them, a cheap probe looks for scene cuts this often
    PROBE_CUT = 0.10        # probe change (0..1) that triggers a full capture right away
    PROBE_MIN_GAP = 0.010   # s: at most this often for probe-triggered captures
    MAX_FPS = 60      # cap for event-driven backends (portal): one analysis per new frame
    CUT = 0.15       # mean pixel change (0..1) between frames that counts as a scene cut
    NOISE = 0.04     # colour differences below this (0..1) are flicker: fully smoothed

    def __init__(self, settings, kick=lambda: None, capture="auto"):
        self.s = settings
        self.kick = kick
        self.capture = capture
        self.status = "stopped"
        self.backend = ""
        self.size = (0, 0)
        self.grid_h = 0
        self.monitor_count = 1
        self.fps = 0.0
        self.crop = (0, 0, 0, 0)
        self.scene = 0.0
        self.target = None
        self.current = None
        self._cut = False       # a scene cut happened since the last tick: snap
        self._choice = None     # dominant colour group being followed
        self._losing_since = None  # when the followed colour stopped being the pick
        self._prev_rows = None
        self._crop_cand, self._crop_n = None, 0
        self._t = 0.0
        self.probe_hits = 0      # captures triggered early by the scene-cut probe
        # Per-zone colours for the addressable strip and the keyboard:
        self.zones = {"strip": ZoneSet(), "keys": ZoneSet()}
        self._stop = threading.Event()
        self._thread = None

    @property
    def movie(self):
        return self.MODES[self.s.screen_mode % len(self.MODES)] == "Movie"

    def activate(self, now):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.target = self.current = None
        self._choice = self._prev_rows = None
        self.zones = {"strip": ZoneSet(), "keys": ZoneSet()}
        self.status = "starting capture..."
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_status(self, msg):
        self.status = msg

    def deactivate(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._thread = None
        self.target = self.current = None
        self.status = "stopped"

    def tick(self, now):
        tgt = self.target
        if tgt is None:
            return None
        dt = clamp(now - self._t, 0.0, 0.5)
        self._t = now
        if self.current is None or self._cut:
            self.current = list(tgt)  # first frame or scene cut: follow the picture at once
            self._cut = False
        else:
            # Within a scene: flicker and grain (tiny differences) get the full
            # smoothing; real changes ease in quickly, so the light stays calm
            # when the colour pick changes but the picture didn't cut.
            k = (self.s.smoothing / 100) ** 1.5
            d = max(abs(a - b) for a, b in zip(tgt, self.current)) / 255
            tau = lerp(0.03, 1.5, k) if d < self.NOISE else lerp(0.03, 0.4, k)
            if not self.movie:
                tau *= 0.3
            a = 1 - math.exp(-dt / tau) if tau > 0 else 1.0
            self.current = [c + (t - c) * a for c, t in zip(self.current, tgt)]
        return to8(self.current)

    def calmness(self):
        """(stick, persist) from the Smoothing setting: how much stronger another
        colour must be, and for how long, before the light switches to it within
        a scene. Smoothing 50 %: twice as strong for 0.8 s. Scene cuts switch at once."""
        k = self.s.smoothing / 100
        if self.movie:
            return lerp(1.2, 2.8, k), lerp(0.1, 1.5, k)
        return lerp(1.1, 2.0, k), lerp(0.05, 0.75, k)

    def process_frame(self, rows, now):
        """Analyse one captured frame (at time `now`) and update the target colour."""
        if self.movie:
            # Letterbox changes must hold for 4 frames, so dark scenes don't flicker it.
            crop = find_crop(rows, self.crop)
            if crop == self._crop_cand:
                self._crop_n += 1
            else:
                self._crop_cand, self._crop_n = crop, 1
            if self._crop_n >= 4:
                self.crop = crop
        else:
            self.crop = (0, 0, 0, 0)
        cut = frame_diff(rows, self._prev_rows) > self.CUT
        self._prev_rows = rows
        groups = color_groups(rows, self.crop)
        stick, persist = self.calmness()
        pick = pick_group(groups, None if cut else self._choice, stick)
        if cut or self._choice is None:
            self._choice, self._losing_since = pick, None  # new scene: pick its colour afresh
        elif self._choice != NEUTRAL and groups.strength[self._choice] == 0:
            self._choice, self._losing_since = pick, None  # the colour left the screen
        elif pick == self._choice:
            self._losing_since = None
        elif self._losing_since is None:
            self._losing_since = now  # outweighed: switch only if it stays that way
        elif now - self._losing_since >= persist:
            self._choice, self._losing_since = pick, None
        avg = groups.avg
        self.scene = avg
        self.target = self._color(group_color(groups, self._choice), avg)
        if cut:
            self._cut = True
        self._process_zones(rows, cut)
        return avg

    @property
    def pixel_target(self):
        return self.zones["strip"].target

    def _process_zones(self, rows, cut):
        s = self.s
        gw, gh = len(rows[0]), len(rows)
        crop = self.crop if self.movie else (0, 0, 0, 0)
        boost = s.sat_boost / 100
        floor = s.dark_glow / 100
        layout = Layout.from_settings(s) if s.output_strip else None
        if layout is not None and layout.count:
            self.zones["strip"].update(rows, ("strip", gw, gh, crop, layout, s.zone_depth),
                                       lambda: zone_regions(layout.positions(), gw, gh, crop, s.zone_depth / 100),
                                       boost, cut, floor)
        else:
            self.zones["strip"].target = None
        if s.output_keyboard and s.kbd_mode != "uniform":
            from ..keyboard import AK820_KEYS
            self.zones["keys"].update(rows, ("keys", gw, gh, crop, s.kbd_mode, s.zone_depth),
                                      lambda: key_regions(AK820_KEYS, gw, gh, crop, s.kbd_mode, s.zone_depth / 100),
                                      boost, cut, floor)
        else:
            self.zones["keys"].target = None

    def _zone_taus(self):
        k = (self.s.smoothing / 100) ** 1.5
        t_noise, t_scene = lerp(0.03, 1.5, k), lerp(0.03, 0.4, k)
        return (t_noise * 0.3, t_scene * 0.3) if not self.movie else (t_noise, t_scene)

    def tick_pixels(self, now, count):
        """Per-LED colours for the strip, smoothed like tick(); None if not available."""
        return self.zones["strip"].tick(now, count, *self._zone_taus(), self.NOISE)

    def tick_keys(self, now, count):
        """Per-key colours for the keyboard (edge / screen modes); None in uniform mode."""
        return self.zones["keys"].tick(now, count, *self._zone_taus(), self.NOISE)

    def _color(self, rgb, avg):
        h, s, v = rgb_hsv(rgb)
        s = min(1.0, s * self.s.sat_boost / 100)
        floor = self.s.dark_glow / 100                    # same floor as the strip's/keyboard's zones
        if self.movie:
            level = clamp(avg * 1.8, floor, 1.0)          # dark scene -> dim room
        else:
            level = clamp(max(v, avg * 1.5), floor, 1.0)  # follow the screen directly
        return hsv_rgb(h, s, level)

    def _run(self):
        try:
            grabber = make_grabber(self.s, self._stop, self.set_status, self.capture)
        except ScreenError as e:
            self.status = str(e)
            return
        self.backend = grabber.name
        self.monitor_count = grabber.count
        black_since = None
        frames, t_fps = 0, time.monotonic()
        try:
            while not self._stop.is_set():
                t0 = time.monotonic()
                if not getattr(grabber, "picks_own_monitor", False) and grabber.monitor != self.s.monitor:
                    grabber.close()
                    grabber = make_grabber(self.s, self._stop, self.set_status, self.capture)
                try:
                    w, h, rows = grabber.grid(self.GRID_W)
                except ScreenError as e:  # stream gone (e.g. sharing stopped from the desktop)
                    self.status = str(e)
                    break
                except Exception as e:
                    self.status = f"capture error: {type(e).__name__}: {e}"[:150]
                    self._stop.wait(1.0)
                    continue
                self.size, self.grid_h = (w, h), len(rows)
                avg = self.process_frame(rows, t0)
                self.kick()

                frames += 1
                if t0 - t_fps >= 1.0:
                    self.fps = frames / (t0 - t_fps)
                    frames, t_fps = 0, t0
                if avg < 0.002:
                    black_since = black_since or t0
                else:
                    black_since = None
                # mss under XWayland returns black frames instead of failing. Other
                # backends see the real picture, where black is just a dark scene.
                if black_since and t0 - black_since > 5 and self.backend == "mss" and os.environ.get("WAYLAND_DISPLAY"):
                    self.status = "captured frames are black: try --capture portal (KDE/GNOME) or grim (wlroots)"
                else:
                    mode = getattr(grabber, "pipeline", None)
                    self.status = f"{self.backend} {w}x{h}, {self.fps:.0f} fps" + (f", {mode}" if mode else "")
                if hasattr(grabber, "wait_frame"):
                    self._stop.wait(max(0.0, 1 / self.MAX_FPS - (time.monotonic() - t0)))
                    grabber.wait_frame(0.25)  # returns as soon as the next frame arrives
                else:
                    self._wait_or_cut(grabber, t0, rows)
        finally:
            grabber.close()

    def _wait_or_cut(self, grabber, t0, rows):
        """Wait for the next regular capture. Meanwhile probe a few thin strips of
        the screen, so a scene cut is captured within ~PROBE_INTERVAL instead of
        waiting up to a whole capture interval."""
        deadline = t0 + 1 / self.CAPTURE_FPS
        earliest = t0 + self.PROBE_MIN_GAP
        probe = getattr(grabber, "probe", None)
        try:
            ref = grabber.probe_ref(rows) if probe and probe(len(rows[0])) is not None else None
        except Exception:
            ref = None
        if ref is None:
            self._stop.wait(max(0.0, deadline - time.monotonic()))
            return
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= deadline:
                return
            self._stop.wait(min(self.PROBE_INTERVAL, deadline - now))
            if time.monotonic() < earliest:
                continue
            try:
                cur = probe(len(rows[0]))
            except Exception:
                return  # let the main loop's capture report the problem
            if probe_diff(ref, cur) > self.PROBE_CUT:
                self.probe_hits += 1
                return

    def pick_again(self):
        """Forget the remembered portal choice and show the share dialog again."""
        self.s.portal_token = None
        if self._thread:
            self.deactivate()


Settings.limit("screen_mode", len(ScreenSource.MODES))
