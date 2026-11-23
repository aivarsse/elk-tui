# elk_strip firmware

Turns an ESP32 into a USB-connected driver for an addressable LED strip
(WS2812B, WS2815 or other RGB strips with the same protocol). elk-tui sends
it one colour per LED using the Adalight protocol. The firmware never starts
Wi-Fi or Bluetooth, so the strip can only be controlled through the cable.

**Not supported:** RGBW strips (SK6812 RGBW). FastLED drives RGB strips only.

## Build and upload
Install [PlatformIO](https://platformio.org/) (`pipx install platformio`),
plug the board in, then from this folder:

```bash
pio run -e esp32dev -t upload     # classic ESP32 boards (CP2102 / CH340 USB chip)
pio run -e esp32-c3 -t upload     # ESP32-C3 with native USB (e.g. "SuperMini")
pio run -e esp32-s3 -t upload     # ESP32-S3 with native USB
```

Settings live in `platformio.ini`:

| Setting | Default | Meaning |
|---|---|---|
| `LED_PIN` | 16 (esp32dev), 4 (C3/S3) | Data pin to the strip |
| `MAX_LEDS` | 300 | Upper limit; the actual count comes from elk-tui |
| `MAX_MILLIAMPS` | 4000 | FastLED dims everything to stay under this: set it to your power supply's rating minus a margin |
| `LED_VOLTS` | 5 | Strip voltage, for the power limit |
| `COLOR_ORDER` | GRB | If red and green are swapped, try `RGB` |
| `IDLE_OFF_MS` | 5000 | LEDs turn off this long after the last frame (PC asleep, app closed) |

## Wiring
```
5 V power supply +  ──────────────┬──────────────▶ strip +5V   (and at the far end, for runs over ~1 m)
5 V power supply −  ──────┬───────┼──────────────▶ strip GND
                          │      [1000 µF]
ESP32 GND ────────────────┘
ESP32 LED_PIN ──[330 Ω]── (level shifter, see below) ──▶ strip DIN (the end with the arrow pointing away)
ESP32 USB ─────────────────────────────────────────▶ PC
```

- **Power the strip from its own 5 V supply,** never from the ESP32 or the PC's USB.
  Budget about 60 mA per LED at full white; `MAX_MILLIAMPS` keeps the actual draw lower.
- **Don't use a 12 V adapter on a 5 V strip:** it destroys the strip.
- **Connect the grounds** of the supply and the ESP32.
- **Data level:** the ESP32 outputs 3.3 V, and WS2812B LEDs at 5 V expect about 3.5 V.
  It often works anyway with a short data wire. For a reliable setup, put a
  74AHCT125 (or a single-gate SN74AHCT1G125) between the pin and the strip.

## Testing without the toolchain
The protocol parser (`src/adalight.h`) is plain C++ and is unit-tested on the
PC with g++ by elk-tui's test suite (`tests/test_firmware_parser.py`), which
also syntax-checks `main.cpp` against small stand-ins for the Arduino and
FastLED headers. The ESP32 build itself needs PlatformIO.
