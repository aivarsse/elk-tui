"""Command line entry point: parse options, wire the components together, run the UI."""
import argparse
import curses
import locale
import os
import sys

from .controller import Controller
from .device import Link, Proto
from .effects import ColorSource, EffectSource
from .engine import Engine
from .music import Music
from .nightlight import NightLight
from .output import Output
from .screen import ScreenSource
from .settings import Settings, config_path
from .keyboard import HidKeyboard, KeyboardOutput
from .strip import SerialStrip, StripOutput
from .ui.app import App


def main():
    music_names = {m.lower().replace(" ", "-"): i for i, m in enumerate(Music.MODES)}
    ap = argparse.ArgumentParser(description="Terminal UI for ELK-BLEDOM RGB controllers")
    ap.add_argument("-a", "--address", help="device MAC (Linux/Windows) or UUID (macOS); default: saved, else scan")
    ap.add_argument("-n", "--name", default="ELK-BLE", help="device name prefix to scan for (default: ELK-BLE)")
    ap.add_argument("--variant", choices=["00", "04"], help="second protocol byte; try 04 if commands are ignored")
    ap.add_argument("--demo", action="store_true", help="run the UI without Bluetooth")
    ap.add_argument("--music", choices=sorted(music_names), help="start in this music mode")
    ap.add_argument("--movie", action="store_true", help="start in movie (screen sync) mode")
    ap.add_argument("--ambient", action="store_true", help="start in ambient (fast screen sync) mode")
    ap.add_argument("--capture", choices=["auto", "mss", "grim", "portal"], default="auto",
                    help="screen capture method for movie mode (default: pick automatically)")
    ap.add_argument("--strip-port", metavar="PORT",
                    help="use the addressable USB strip on this serial port (or 'auto')")
    ap.add_argument("--keyboard", action="store_true", help="sync an AJAZZ AK820 keyboard's lighting (USB)")
    ap.add_argument("--config", default=config_path(), help="settings file (default: %(default)s)")
    ap.add_argument("--fresh", action="store_true", help="ignore saved settings this time (still saves)")
    ap.add_argument("--cava", default="cava", help="path to the cava binary")
    ap.add_argument("--cava-input", metavar="METHOD", help="cava input method: pipewire, pulse, alsa, fifo, ...")
    ap.add_argument("--cava-source", metavar="SOURCE", help="cava input source, e.g. a PulseAudio monitor")
    args = ap.parse_args()

    settings = Settings(args.config)
    msg = None if args.fresh else settings.load()
    if args.address:
        settings.address = args.address
    if args.variant:
        settings.variant = int(args.variant, 16)
    if args.music:
        settings.music_mode, settings.source = music_names[args.music], "music"
    if args.keyboard:
        settings.output_keyboard = True
    if args.strip_port:
        settings.strip_port, settings.output_strip = args.strip_port, True
    if args.movie or args.ambient:
        settings.screen_mode, settings.source = (0 if args.movie else 1), "screen"

    os.environ.setdefault("ESCDELAY", "25")
    locale.setlocale(locale.LC_ALL, "")

    link = Link(settings.address, args.name, args.demo)
    link.min_gap = settings.ble_gap / 1000
    proto = Proto(settings.variant)
    night = NightLight()
    if settings.night_light:
        night.start()
    output = Output(link, proto, settings, night)
    engine = Engine(settings, output, link, proto)
    music = Music(settings, dict(input_method=args.cava_input, source=args.cava_source, exe=args.cava),
                  kick=engine.kick)
    screen = ScreenSource(settings, kick=engine.kick, capture=args.capture)
    engine.add("color", ColorSource(settings))
    engine.add("effect", EffectSource(settings, output, link, proto))
    engine.add("music", music)
    engine.add("screen", screen)
    strip = SerialStrip(settings)
    strip_out = StripOutput(strip, settings, output)
    engine.strip = strip_out
    if settings.output_strip:
        strip.start()
    keyboard = HidKeyboard()
    kb_out = KeyboardOutput(keyboard, settings, output)
    engine.keyboard = kb_out
    if settings.output_keyboard:
        keyboard.start()
    link.set_enabled(settings.output_ble)
    ctl = Controller(settings, link, proto, output, engine, music, screen, night, strip, strip_out,
                     keyboard, kb_out)
    link.on_connect = ctl.on_connect
    engine.start()
    try:
        curses.wrapper(lambda scr: App(scr, ctl, msg).run())
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        night.stop()
        strip.stop(strip_out.count if settings.output_strip else 0)  # LEDs off on exit
        keyboard.stop()  # the keyboard's own lighting comes back by itself
        err = settings.save()
        link.close()
        if err:
            print(err, file=sys.stderr)


if __name__ == "__main__":
    main()
