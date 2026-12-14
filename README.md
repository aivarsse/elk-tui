# elk-tui

A terminal UI for **ELK-BLEDOM** Bluetooth RGB LED controllers, with
optional sync of an **AJAZZ AK820** keyboard's lighting.

The effect was originally intended to emulate Philips' Ambilight technology by placing an LED strip around the back of a monitor, then having the script watch the screen live and adjust the background color according to what is being shown on the monitor. The keyboard's LEDs sync to the strip and the script allows you to calibrate the colors between the two.

The Bluetooth latency achieved is pretty decent, but I plan on exploring WiFi/USB options in the future, as well as different LED strips - a true Ambilight effect with multiple color zones is achievable.

| Page | What it does |
|---|---|
| **F1 Color** | HSV or RGB color, brightness, presets `1`–`9`, hex colors with `#` |
| **F2 Effects** | Software effects and the controller's 22 built-in effects |
| **F3 Music** | Lighting synced to audio through [cava](https://github.com/karlstav/cava): beat prediction, drop and breakdown detection |
| **F4 Movie** | Screen color sync. *Movie* ignores letterbox bars and dims with dark scenes; *Ambient* follows the screen quickly |
| **F5 Setup** | Flash limiter, KDE Night Light, update rate, Bluetooth on/off and write gap, protocol, device |
| **F6 Keys** | AK820 keyboard lighting |
| **F7 Calibrate** | Make the controller and the keyboard show the same colors |

Settings are saved to `~/.config/elk_tui/settings.json`.

## Install

```bash
pipx install ".[all]"
```

| Feature | Needs |
|---|---|
| Movie mode on KDE / GNOME Wayland, KDE Night Light | `jeepney`, plus GStreamer with its PipeWire plugin (Arch: `gstreamer gst-plugin-pipewire`) |
| Movie mode on X11 | `mss` |
| Movie mode on Sway / Hyprland | `grim` |
| Music mode | `cava` |

## Run

```bash
elk-tui                      # connects to the saved device, else scans for "ELK-BLE*"
elk-tui --music hue-on-beat  # start in a music mode
elk-tui --movie              # or --ambient
elk-tui --keyboard           # also sync the AK820
elk-tui --demo               # no Bluetooth: try the UI
elk-tui --help               # all options
```

The controller accepts one connection at a time, so close the phone app
first. The keys are listed at the bottom of every page.

## Tips

- **Music:** on F3, raise *Latency* until the flashes land on the kick drum.
  *Pulse* and *Spectrum* follow the sound directly and ignore it.
- **Movie:** the light shows the strongest color on screen, never a mix of
  two. *Smoothing* (F4) sets how long another color must dominate before the
  light follows; scene cuts switch at once. *Dark glow* is the level kept in
  dark scenes (0 turns the lights off). On Wayland, share just the video
  player's window (F4 *Pick source*) so panels don't tint the light.
- **Night Light:** with *Night light* on (F5), colors warm along with
  Plasma's Night Light; *Night strength* sets how far. Built-in effects
  can't be warmed.

## Bluetooth latency

By default Linux talks to the controller only every 30–50 ms. To ask for
7.5–11.25 ms, add this to `/etc/bluetooth/main.conf` (or to its existing
`[LE]` section) and run `sudo systemctl restart bluetooth`:

```ini
[LE]
MinConnectionInterval=6
MaxConnectionInterval=9
```

This applies to every Bluetooth LE device, and the controller may ask for a
different interval: `sudo btmon` shows the agreed `Connection interval`.
Then try lowering *Write gap* (F5, default 20 ms); raise it again if the
controller starts missing colors.

## AJAZZ AK820 keyboard

The plain AK820 (USB `320f:505b`, by cable) is supported; the Pro and Max
use different chips.

1. Allow access without root (once), then replug the keyboard:
   ```bash
   sudo cp tools/70-elk-tui-ak820.rules /etc/udev/rules.d/
   sudo udevadm control --reload && sudo udevadm trigger
   ```
2. On F6, turn on *AK820 sync*. *Test* shows a rainbow.
3. Choose how the keyboard follows movie mode: *Uniform* (the controller's
   color), *Bottom edge* (each key shows the bottom of the picture above it)
   or *Mini screen* (a tiny copy of the picture). Other modes fill the
   keyboard with their color.

Only live colors are sent, never stored; when sync stops, the keyboard's
own lighting returns. The protocol comes from the MIT-licensed
[evision-rgb](https://github.com/HaritMT25/evision-rgb) project.

## Calibration (F7)

Each light has its own correction per color channel: **Gain** balances full
brightness, **Dim** balances low brightness (100 % = unchanged), and below
**Black cutoff** (0–255) the light turns off. The *Test patch* shows on
every light at once for 2 minutes and ignores Night Light. Calibrate at
your usual brightness, with the keyboard in *Uniform* mode.

1. Set *Device* to the light to correct (usually *Keyboard*).
2. *White*: lower the strongest gain until both whites match.
3. *Gray 10%*: lower the *dim* of the channel that tints the gray (e.g. a
   reddish keyboard: *Red dim*).
4. *Gray 4%* (the dark-scene glow): if a light can't show it cleanly, raise
   its *Black cutoff*. *Black* checks that both turn off.
5. *Red*, *Green*, *Blue*: check the result.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for the architecture and tests.
