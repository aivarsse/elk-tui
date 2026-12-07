# elk-tui

A terminal UI for **ELK-BLEDOM** Bluetooth RGB LED controllers, with
optional sync of an **AJAZZ AK820** keyboard's lighting. 

The effect was originally intended to emulate Philips' Ambilight technology by placing an LED strip around the back of a monitor, then having the script watch the screen live and adjust the background color according to what is being shown on the monitor. The keyboard's LEDs sync to the strip and the script allows you to calibrate the colors between the two.

The Bluetooth latency achieved is pretty decent, but I plan on exploring WiFi/USB options in the future, as well as different LED strips - a true Ambilight effect with multiple color zones is achievable. 

| Page | What it does |
|---|---|
| **F1 Color** | HSV or RGB colour, brightness, presets `1`–`9`, hex colours with `#` |
| **F2 Effects** | Software effects (Breathing, Rainbow, Color fade, Candle, Strobe, Police, Lightning) and the controller's 22 built-in effects |
| **F3 Music** | Lighting synced to audio through [cava](https://github.com/karlstav/cava): beat prediction, drop and breakdown detection |
| **F4 Movie** | Screen colour sync. *Movie* ignores letterbox bars and dims with dark scenes; *Ambient* follows the screen quickly (desktop, games) |
| **F5 Setup** | Flash limiter, KDE Night Light, update rate, Bluetooth write gap, protocol variant, device |
| **F7 Keys** | AK820 keyboard lighting |
| **F8 Calibrate** | Make the controller and the keyboard show the same colours |

Settings, including the device address, are saved to
`~/.config/elk_tui/settings.json` (`%APPDATA%\elk_tui\settings.json` on Windows).

## Install

```bash
pipx install ".[all]"        # or: pip install ".[all]"
```

| Feature | Needs |
|---|---|
| Movie mode on X11, Windows, macOS | `mss` (extra `screen`) |
| Movie mode on KDE / GNOME Wayland, KDE Night Light | `jeepney` (extra `wayland`), plus GStreamer with its PipeWire plugin (Arch: `gstreamer gst-plugin-pipewire`; Debian/Ubuntu: `gstreamer1.0-tools gstreamer1.0-pipewire`; Fedora: `gstreamer1 pipewire-gstreamer`) |
| Movie mode on Sway / Hyprland | `grim` |
| Music mode (Linux, macOS) | `cava` |

`python tools/build_pyz.py` builds a single-file `dist/elk_tui.pyz` as an
alternative; the dependencies above still apply.

## Run

```bash
elk-tui                      # connects to the saved device, else scans for "ELK-BLE*"
elk-tui --music hue-on-beat  # start in a music mode
elk-tui --movie              # or --ambient
elk-tui --keyboard           # also sync the AK820
elk-tui --demo               # no Bluetooth: try the UI
elk-tui --help               # all options
```

The controller accepts one connection at a time, so close the phone app first.

| Key | Action |
|---|---|
| `Tab` / `F1`–`F8` | Switch page |
| `↑` `↓` | Select a row |
| `←` `→` | Adjust (`Shift` or `H`/`L` for big steps) |
| `Enter` | Run an action row, or re-send the current state |
| `Space` | Power on/off |
| `1`–`9` / `#` | Preset / hex colour |
| `c` | HSV or RGB sliders |
| `e` / `m` / `f` | Effects / music / movie on or off |
| `v` | Protocol byte `0x00` / `0x04` |
| `r` / `q` | Reconnect / quit |

## Music mode

On F3, raise *Latency* until the flashes land on the kick drum: locked beats
are then sent that many milliseconds early. *Pulse* and *Spectrum* follow
the sound directly and ignore it.

## Movie mode

The light shows the strongest colour group on screen, so it is always a
colour that is actually there (red hair over a blue sky gives red or blue,
never purple). Grey scenes stay neutral. Scene cuts change the colour
immediately; within a scene, *Smoothing* (F4) sets how long another colour
must dominate before the light follows. *Dark glow* (F4, default 4 %) is
the neutral level the lights keep in dark scenes; 0 turns them off.

On KDE / GNOME Wayland the desktop asks once what to share. Sharing just the
video player's window (F4 *Pick source*) keeps panels and the desktop from
colouring the light.

## Bluetooth latency

Most of the delay left is the Bluetooth connection: by default Linux talks
to the controller only every 30–50 ms. To ask for 7.5–11.25 ms instead, add
this to `/etc/bluetooth/main.conf` (values are in units of 1.25 ms; if an
`[LE]` section already exists, add the two lines there):

```ini
[LE]
MinConnectionInterval=6
MaxConnectionInterval=9
```

```bash
sudo systemctl restart bluetooth
```

This applies to every Bluetooth LE device the PC connects to. The controller
can ask for a different interval; to see what was agreed, run `sudo btmon`
while elk-tui connects and look for `Connection interval`.

With a shorter interval, also try lowering *Write gap* (F5, default 20 ms),
the shortest time between two commands. If the controller starts missing
colours, raise it again.

## KDE Night Light

When *Night light* (F5) is on, colours are warmed to the temperature Plasma's
Night Light is currently using; *Night strength* sets how far. Built-in
controller effects can't be warmed.

## AJAZZ AK820 keyboard

The plain AK820 (USB `320f:505b`, connected by cable) can mirror the lights
per key. The Pro and Max versions use different chips and are not supported.

1. Allow access without root (once), then replug the keyboard:
   ```bash
   sudo cp tools/70-elk-tui-ak820.rules /etc/udev/rules.d/
   sudo udevadm control --reload && sudo udevadm trigger
   ```
2. On F7, turn on *AK820 sync*. *Test* shows a rainbow from left to right.
3. Choose how the keyboard follows movie mode:
   - *Uniform*: exactly the controller's colour.
   - *Bottom edge*: each key shows the bottom of the picture above it.
   - *Mini screen*: the keyboard is a tiny copy of the picture.

   Other modes fill the keyboard with their colour.

Only live colours are sent; nothing is written to the keyboard's memory.
When sync stops, the keyboard's own lighting returns by itself. Typing is
unaffected. The protocol comes from the MIT-licensed
[evision-rgb](https://github.com/HaritMT25/evision-rgb) project.

## Calibration (F8)

LEDs show the same values differently, especially when dim. Each light has
its own correction per colour channel:

- **Gain**: balance at full brightness, judged on *White*.
- **Dim**: balance at low brightness (100 % = unchanged); full brightness
  stays the same. Judged on *Grey 10%*.
- **Black cutoff**: below this level (0–255) the light turns off.

The *Test patch* shows on every light at once for 2 minutes and ignores
Night Light. Use the brightness you normally watch at, and the keyboard's
*Uniform* mode.

1. Set *Device* to the light you'll correct (usually *Keyboard*).
2. *White*: lower the strongest gain until both whites match.
3. *Grey 10%*: lower the *dim* of the channel that tints the grey (e.g. a
   reddish keyboard: *Red dim*).
4. *Grey 4%* (the dark-scene glow): if a light can't show it cleanly, raise
   its *Black cutoff*. *Black* checks that both turn off.
5. *Red*, *Green*, *Blue*: check the result.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for the architecture and tests.
