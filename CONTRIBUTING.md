# Contributing

## Architecture

```
 keyboard ─▶ ui/app.py ─▶ ui/pages.py ─▶ controller.py ─▶ settings.py (saved JSON)
             (curses)      (rows, info;    (every action        ▲ read by all
                            no curses)      that changes state)  │
                                                  │
                                                  ▼
             engine.py: thread ticks the active Source ─▶ output stages
                                                           output.py   ─▶ device.py Link (BLE, bleak)
             Sources:                                      keyboard.py ─▶ AK820 (hidraw)
               effects.py   ColorSource, EffectSource
               music.py     Music ◀── audio.py (cava process + reader thread)
                             └── beats.py (bands, onsets, tempo, sections, scheduling)
               screen/      ScreenSource ◀── capture thread
                             ├── capture.py  picks a backend for the desktop
                             ├── x11.py (mss) · wlroots.py (grim) · portal.py (KDE/GNOME)
                             ├── analyze.py  letterbox, scene cuts, color choice
                             └── zones.py    per-key colors
             nightlight.py (KWin over D-Bus) ─▶ color temperature for every output stage
```

Every output stage applies, in order: brightness, night light, flash limit,
its own calibration (`output.Calibration`), then skips unchanged frames.

### Rules

1. **Dependencies point downward only.** The UI calls the controller; nothing
   imports the UI. `color`, `settings`, `beats`, `screen/analyze` and `screen/zones`
   depend on nothing above them.
2. **State changes go through `Controller`.** Pages and the app only *read*
   other components (link status, music analysis, capture status).
3. **Only `ui/app.py` and `ui/canvas.py` import `curses`.** Pages use style
   names (`"dim"`, `"alert"`, `"cyan"`, ...), so they are testable without a
   terminal.
4. **Each optional dependency lives in one module, imported lazily:** `bleak`
   in `device.py`, `mss` in `screen/x11.py`, `jeepney` in `screen/portal.py`
   and `nightlight.py`. A missing package disables only its own feature.
5. **Each list is defined once.** A module that owns a list (effects, music
   modes, screen modes, pages) calls `Settings.limit(key, len(list))`, which
   gives the saved index its valid range.
6. **Pure logic takes an explicit clock** (`now`) and does no I/O: `beats.py`,
   `screen/analyze.py`, `screen/zones.py`, `Output`,
   `EffectSource.tick`, `Music.process`.

### Threads

The UI (main), the Engine, the BLE link (asyncio), plus cava's reader in
music mode, the screen capture in movie mode, and the keyboard transport
when enabled. They communicate through `Link.send()` (coalesces commands by
kind), the keyboard's newest-frame mailbox and
`Engine.kick()`. `Music.process` holds a lock against resets.

### Modules

| Module | Purpose |
|---|---|
| `color.py` | Color math, presets |
| `settings.py` | Validated, debounced JSON settings |
| `device.py` | ELK-BLEDOM packet protocol; BLE link with reconnects and resend on failure |
| `output.py` | Flash limiter, per-device calibration, test patches, the controller's output stage |
| `keyboard.py` | AK820: protocol, key layout, hidraw transport, output stage |
| `nightlight.py` | KDE Night Light temperature over D-Bus; color-temperature math |
| `engine.py` | `Source` interface; ticks the active source and feeds every output |
| `controller.py` | All user actions |
| `effects.py` | Static color, software and built-in effects |
| `audio.py` | cava subprocess with auto-restart |
| `beats.py` | Band split, gain, onset detector, tempo tracker, sections, beat scheduler |
| `music.py` | Per-mode color functions, drop/breakdown looks, `Music` source |
| `screen/` | Capture backends, frame analysis, per-key zones, `ScreenSource` |
| `ui/` | Rows, pages, canvas, app |
| `__main__.py` | Command-line options and wiring |

## Extending

- **Music mode:** write `def my_mode(v: Visual) -> (r, g, b)` in `music.py`
  and add it to `RENDERERS`. The UI, saved settings and `--music` pick it up.
  Add it to `MULTICOLOR` if its breakdown drift should change hue.
- **Software effect:** add a description to `SOFT_EFFECTS` and a branch in
  `EffectSource.tick` in `effects.py`.
- **Screen capture backend:** add a module in `screen/` with a class that has
  `name`, `count`, `monitor`, `grid(width) -> (w, h, rows)` and `close()`, and
  raises `ScreenError` with an actionable message. List it in
  `capture.capture_order` / `make_grabber`.
- **Setting:** add it to `Settings.DEFAULTS` (and `RANGES` if numeric). Show
  it with `Page.setting(label, key, ...)`, or a controller method if changing
  it has side effects.
- **Page:** subclass `Page` in `ui/pages.py` and append it to `PAGES`.

## Tests

```bash
pip install ".[test]"
pytest                    # unit + UI tests, no hardware or extra programs
pytest -m integration     # real cava, Xvfb capture, PipeWire + fake KDE portal, fake KWin
pytest -m ""              # everything
```

- **Unit tests** use synthetic audio frames for the beat logic and fakes for
  `bleak` and the AK820 (hidraw).
- **UI tests** drive the real app in a pseudo-terminal (needs `pyte`).
- **Integration tests** skip themselves when a program is missing. They need
  `cava`; `Xvfb`, `mss` and `python-xlib`; `dbus-daemon`, `pipewire`,
  `wireplumber`, GStreamer's `pipewiresrc` and `jeepney`.
