# elk-tui

A terminal UI for **ELK-BLEDOM** Bluetooth LE RGB LED controllers.

| Page | What it does |
|---|---|
| **F1 Color** | HSV or RGB colour, brightness, presets `1`–`9`, hex colours with `#` |
| **F2 Effects** | Software effects (Breathing, Rainbow, Color fade, Candle, Strobe, Police, Lightning) and the controller's 22 built-in effects |
| **F3 Music** | Audio-reactive lighting through [cava](https://github.com/karlstav/cava): beat prediction with latency compensation, drop and breakdown detection |
| **F4 Movie** | Screen colour sync. *Movie* ignores letterbox bars, dims with dark scenes and stays smooth but reacts fast to cuts. *Ambient* follows the screen quickly (desktop, games). |
| **F5 Setup** | Flash limiter (default 3 flashes/s), KDE Night Light, update rate, protocol variant, device |
| **F6 Strip** | Outputs (Bluetooth controller, USB strip), the addressable strip's layout and a layout test |
| **F7 Keys** | AJAZZ AK820 keyboard lighting synced with the screen (uniform, bottom edge or mini screen) |
| **F8 Calibrate** | Make the lights match: the same test patch on every light, per-device gain, dim balance and black cutoff |

All settings, including the device address, are saved to
`~/.config/elk_tui/settings.json` (`%APPDATA%\elk_tui\settings.json` on Windows).

## Install

```bash
pipx install ".[all]"        # or: pip install ".[all]"
```

The extras are optional:

| Extra | For |
|---|---|
| `screen` (`mss`) | Movie mode on X11, Windows and macOS |
| `wayland` (`jeepney`) | Movie mode on KDE and GNOME Wayland |
| `all` | Both of the above |

Some features also need system programs:

| Feature | Install |
|---|---|
| Music mode | `cava` (apt / dnf / pacman / brew) |
| Movie mode on KDE / GNOME Wayland | GStreamer and its PipeWire plugin. Debian/Ubuntu: `gstreamer1.0-tools gstreamer1.0-pipewire`; Fedora: `gstreamer1 pipewire-gstreamer`; Arch: `gstreamer gst-plugin-pipewire` |
| Movie mode on Sway / Hyprland | `grim` |
| Windows | `windows-curses` is installed automatically. Music mode is Linux/macOS only. |

**Single-file alternative:** `python tools/build_pyz.py` builds `dist/elk_tui.pyz`.
Copy that file anywhere and run `python elk_tui.pyz`; the dependencies above
still need to be installed.

## Run

```bash
elk-tui                      # connects to the saved device, else scans for "ELK-BLE*"
elk-tui --music hue-on-beat  # start in a music mode
elk-tui --movie              # or --ambient
elk-tui --demo               # no Bluetooth: try the UI
elk-tui --help               # everything else (--address, --variant, --capture, --cava-input, ...)
```

The controller accepts only one connection at a time, so close the phone app
first.

**Keys**

| Key | Action |
|---|---|
| `Tab` / `F1`–`F8` | Switch page |
| `↑` `↓` | Select a row |
| `←` `→` | Adjust (`Shift` or `H`/`L` for big steps) |
| `Enter` | Run an action row, or re-send the current state |
| `Space` | Power on/off |
| `1`–`9` | Presets |
| `#` | Hex colour |
| `c` | Switch between HSV and RGB sliders |
| `e` / `m` / `f` | Effects / music / movie on or off |
| `v` | Protocol byte `0x00` / `0x04` |
| `r` | Reconnect |
| `q` | Quit |

**Tuning music sync:** on F3, raise *Latency* until the flashes land on the
kick drum. Locked beats are then fired that many milliseconds early. Pulse and
Spectrum follow the sound directly and are not affected.

**How movie mode picks a colour:** pixels are grouped by hue and the
strongest group wins, so the light is always a colour that is on screen (red
hair over a blue sky gives red or blue, never purple). Near-grey scenes stay
neutral instead of picking up a random tint. Scene cuts switch the colour on
the cut's first frame: about 10 ms from the screen changing to the colour
leaving elk-tui (X11; between full captures a cheap probe watches for cuts;
KDE / GNOME deliver each new frame as it is drawn). Within a scene,
another colour must be clearly stronger for a moment before the light follows
it. *Smoothing* (F4) sets how calm that is: at 50 % another colour must be
twice as strong for 0.8 s; lower values react sooner. It also smooths
flicker and film grain. On KDE / GNOME you can share just the video player's
window (F4 *Pick source*), so panels and the desktop don't colour the light.

## Ambilight-style strip (per-LED colours)

An **addressable** strip (WS2812B or WS2815) driven by an ESP32 on USB gives
every LED its own colour: in movie mode each LED shows the picture next to
it, like Ambilight. Other modes fill the whole strip with their colour.
Being wired, it has no radio to hijack or sniff.

1. **Flash the ESP32** with `firmware/elk_strip` (see its README for wiring
   and power; it needs its own 5 V supply).
2. **Install the extra:** `pipx install --force ".[all]"` (or `pip install pyserial`).
3. **On F6:** turn on *USB strip*. The port is found automatically, because the
   firmware greets with "Ada". Enter the LED count per side **as seen from the
   front**, plus where the strip starts and which way it runs. *Start offset*
   handles strips that begin mid-edge.
4. **Press Enter on *Test layout*:** bottom red, right green, top blue, left
   white, first LED yellow. If a side shows the wrong colour, fix *Starts at*,
   *Direction* or the counts.
5. **Tune it:** *Edge depth* sets how far into the picture each LED looks.
   *Bluetooth* can be turned off if you only use the strip.

Brightness, night light and the flash limit apply to the strip too; it has
its own calibration on F8.

## AJAZZ AK820 keyboard (USB 320f:505b)

elk-tui can drive the plain AK820's per-key lighting over its USB cable (not
Bluetooth or the 2.4 GHz dongle), so the keyboard matches the strip as the
picture changes. Other AK820 versions (Pro, Max) use different chips and are
not supported.

1. **Allow access without root** (once):
   ```bash
   sudo cp tools/70-elk-tui-ak820.rules /etc/udev/rules.d/
   sudo udevadm control --reload && sudo udevadm trigger
   ```
   then unplug and replug the keyboard.
2. **On F7:** turn on *AK820 sync* and press Enter on *Test* (a rainbow from left
   to right). In movie mode:
   - *Uniform* gives the whole keyboard exactly the controller's colour.
   - *Bottom edge* makes each key show the bottom of the picture above it,
     continuing the strip's bottom LEDs as a gradient.
   - *Mini screen* turns the keyboard into a tiny copy of the picture.

   Other modes fill the keyboard with their colour.

Only the keyboard's *live* colour command is sent: nothing is written to its
flash, and the code refuses any other command. When sync stops or elk-tui
quits, the keyboard's own lighting returns by itself a moment later. Typing
is unaffected: elk-tui uses the keyboard's separate lighting interface.

## Making the lights match (F8 Calibrate)

Different LEDs show the same numbers differently. They differ in two places,
so there are two kinds of correction per channel, like a TV's service menu:

* **Full level** (*gain*): one colour channel is stronger, so white looks
  tinted. Judged on the *White* patch.
* **Low level** (*dim*): a channel can be weak at full power but dominate
  when dim, so a dark scene's glow looks red on one light and blue on
  another. *dim* is how bright the channel is at 10% level, in % (100 =
  unchanged); it bends only the low end, full level stays the same. Judged
  on *Grey 10%*.
* *Black cutoff* turns a light fully off below that level (0–255), for LEDs
  that can't show very dim colours cleanly.

Each light (controller, USB strip, keyboard) has its own set. Steps:

1. Turn Night light off (or note that patches ignore it anyway), set the
   same brightness you watch with.
2. Pick the light you will correct as *Device*; treat the other as the
   reference. Every patch shows on all lights at once and runs for 2 minutes.
3. *White*: lower the strongest gain until both whites match.
4. *Grey 10%*: lower the *dim* of the channel that tints the dim grey (a
   reddish keyboard: *Red dim* down), or raise a missing one.
5. *Grey 4%* is the dark-scene glow: check it, and raise *Black cutoff* if
   one light can't show it cleanly. *Black* checks that both go fully off.
6. *Red*, *Green*, *Blue* check the result.

Dark scenes: in movie mode every light gets the same neutral glow
(*Dark glow* on F4, 4% by default, 0 = off). Near-black parts of the picture
no longer get a colour made up from video noise.

The protocol comes from the MIT-licensed
[evision-rgb](https://github.com/HaritMT25/evision-rgb) project, which
documents it as verified on the AK820.

**Movie mode on KDE / GNOME Wayland:** the screen share is received by a
separate `gst-launch-1.0` process, which shrinks each frame before elk-tui
sees it. It asks for only two frame buffers and doesn't copy them: about
76 MB and 1 % CPU at 4K, versus about 550 MB and 16 % with GStreamer's
defaults. If the desktop won't deliver frames that way, it falls back to
heavier settings; F4 shows which one is in use (`lean`, `copying` or
`default buffers`).

**KDE Night Light:** on by default (F5 *Night light*). While Plasma's Night
Light is warming the screen, every colour sent to the LEDs is warmed to the
same temperature: static colour, software effects, music and movie mode.
Screen capture never sees Night Light, which is why this is done separately.
*Night strength* sets how far the LEDs follow (LEDs and monitors don't look
identical at the same temperature). It needs `jeepney`, the same package as
Wayland screen capture. Built-in controller effects can't be warmed.
The status line on F5 shows the temperature being applied. To see what KWin
reports on your system:

```bash
busctl --user introspect org.kde.KWin.NightLight /org/kde/KWin/NightLight   # Plasma 6
busctl --user introspect org.kde.KWin /ColorCorrect                         # Plasma 5
```

## Architecture

```
 keyboard ─▶ ui/app.py ─▶ ui/pages.py ─▶ controller.py ─▶ settings.py (saved JSON)
             (curses)      (rows, info;    (every action        ▲ read by all
                            no curses)      that changes state)  │
                                                  │
                                                  ▼
             engine.py: thread ticks the active Source ─▶ output.py ─▶ device.py Link
                                                         (night light ◀── nightlight.py (KWin, D-Bus)
                                                          calibration,   (BLE thread,
             Sources:                                     flash limit,    bleak)
               effects.py   ColorSource, EffectSource     de-dup)
               music.py     Music ◀── audio.py (cava process + reader thread)
                             └── beats.py (bands, onsets, tempo, sections, scheduling)
               screen/      ScreenSource ◀── capture thread
                             ├── capture.py  picks a backend for the desktop
                             ├── x11.py (mss) · wlroots.py (grim) · portal.py (KDE/GNOME)
                             └── analyze.py  letterbox + colour from a pixel grid
```

**Rules that keep it maintainable**

1. **Dependencies point downward only.** The UI calls the controller; nothing
   imports the UI. `color`, `settings`, `beats` and `screen/analyze` depend on
   nothing above them.
2. **State changes go through `Controller`.** Pages and the app only *read*
   other components (link status, music analysis, capture status) for display.
3. **Only `ui/app.py` and `ui/canvas.py` import `curses`.** Pages use style
   names (`"dim"`, `"alert"`, `"cyan"`, ...), so they are testable without a
   terminal.
4. **Each optional dependency lives in one module:** `bleak` in `device.py`,
   `mss` in `screen/x11.py`, `jeepney` in `screen/portal.py` and `nightlight.py`. They are imported
   lazily, so a missing package only disables its own feature.
5. **Each list is defined once.** A module that owns a list (effects, music
   modes, screen modes, pages) calls `Settings.limit(key, len(list))`, which
   gives the saved index its valid range.
6. **Pure logic takes an explicit clock** (`now`) and does no I/O. Examples:
   `beats.py`, `screen/analyze.py`, `Output`, `EffectSource.tick`,
   `Music.process`.

**Threads:** the UI (main), the Engine, the BLE link (asyncio), plus cava's
reader when music is on, or the screen capture when movie mode is on. They
talk through `Link.send()`, which coalesces commands by kind, and
`Engine.kick()`. `Music.process` holds a lock against resets.

| Module | Lines | Purpose |
|---|---:|---|
| `color.py` | 44 | Colour maths, presets |
| `settings.py` | 123 | Validated, debounced JSON settings |
| `device.py` | 214 | Packet protocol; BLE link with reconnects and resend-on-failure |
| `output.py` | 160 | Night light, flash limiter, per-device calibration, test patches, skipping unchanged colours |
| `layout.py` | 92 | Where each strip LED sits around the screen; which screen area it shows |
| `keyboard.py` | 273 | AK820 lighting: protocol, key layout, hidraw transport, output stage |
| `strip.py` | 216 | USB serial transport (Adalight) and the strip's output stage |
| `nightlight.py` | 131 | Reads KDE Night Light's temperature over D-Bus; colour-temperature maths |
| `engine.py` | 106 | `Source` interface; ticks the active source |
| `controller.py` | 171 | All user actions |
| `effects.py` | 114 | Static colour, software and built-in effects |
| `audio.py` | 139 | cava subprocess with auto-restart |
| `beats.py` | 214 | Band split, gain, onset detector, tempo tracker, sections, beat scheduler |
| `music.py` | 189 | Per-mode colour functions, drop/breakdown looks, `Music` source |
| `screen/` | 494 | Capture backends, frame analysis, `ScreenSource` |
| `ui/` | 485 | Rows, pages, canvas, app |
| `__main__.py` | 79 | Command-line options and wiring |

## Extending

- **Music mode:** write `def my_mode(v: Visual) -> (r, g, b)` in `music.py`
  and add it to `RENDERERS`. The UI, saved settings and `--music` pick it up
  automatically. Add it to `MULTICOLOUR` if its breakdown drift should change
  hue.
- **Software effect:** add a description to `SOFT_EFFECTS` and a branch in
  `EffectSource.tick` in `effects.py`.
- **Screen capture backend:** add a module in `screen/` with a class that has
  `name`, `count`, `monitor`, `grid(width) -> (w, h, rows)` and `close()`,
  and raises `ScreenError` with an actionable message. Then list it in
  `capture.capture_order` / `make_grabber`.
- **Setting:** add it to `Settings.DEFAULTS` (and `RANGES` if numeric). Show
  it with `Page.setting(label, key, ...)`, or a controller method if changing
  it needs side effects.
- **Page:** subclass `Page` in `ui/pages.py` and append it to `PAGES`.

## Tests

```bash
pip install ".[test]"
pytest                    # unit + UI tests: ~45 s, no hardware or extra programs
pytest -m integration     # real cava, Xvfb screen capture, PipeWire + fake KDE portal
pytest -m ""              # everything
```

- **Unit tests** use synthetic kick-drum frames for the beat logic and a fake
  `bleak` for the Bluetooth link (slow writes, failures, dropped connections).
- **UI tests** drive the real app in a pseudo-terminal (needs `pyte`).
- **Integration tests** skip themselves when a program is missing. They need:
  - `cava`
  - `Xvfb`, `mss` and `python-xlib`
  - `dbus-daemon`, `pipewire`, `wireplumber`, GStreamer's `pipewiresrc` and `jeepney`
  - `dbus-daemon` and `jeepney` (night light, with a fake KWin)
