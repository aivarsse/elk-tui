"""Choosing a capture backend for the current desktop."""
import os
import shutil
import threading

from .base import ScreenError
from .portal import PortalGrabber
from .wlroots import GrimGrabber
from .x11 import MssGrabber


def capture_order(prefer="auto"):
    if prefer != "auto":
        return [prefer]
    if not os.environ.get("WAYLAND_DISPLAY"):
        return ["mss"]
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if "KDE" in desktop or "GNOME" in desktop:
        return ["portal"]          # these compositors don't offer wlroots screencopy
    return ["grim", "portal"]      # wlroots (Sway, Hyprland, ...): grim needs no dialog


def make_grabber(settings, stop=None, set_status=lambda m: None, prefer="auto"):
    stop = stop or threading.Event()
    errors = []
    for name in capture_order(prefer):
        try:
            if name == "grim":
                if not shutil.which("grim"):
                    errors.append("grim is not installed")
                    continue
                return GrimGrabber(settings.monitor)
            if name == "portal":
                return PortalGrabber(settings, stop, set_status)
            try:
                import mss  # noqa: F401
            except ImportError:
                raise ScreenError("screen sync needs mss: pip install mss")
            try:
                return MssGrabber(settings.monitor)
            except Exception as e:
                raise ScreenError(f"cannot capture screen: {e}")
        except ScreenError as e:
            if str(e) == "stopped" or "cancelled" in str(e):
                raise  # the user said no / we're quitting: don't try anything else
            errors.append(str(e))
    raise ScreenError("; ".join(errors) or "no capture method available")
