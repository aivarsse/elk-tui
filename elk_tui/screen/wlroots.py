"""wlroots Wayland (Sway, Hyprland) capture via grim."""
import subprocess

from .base import ScreenError


class GrimGrabber:
    """wlroots Wayland (Sway, Hyprland, ...) via `grim`, asking it to downscale."""
    name = "grim"
    count = 1

    def __init__(self, monitor):
        self.monitor = monitor

    def grid(self, gw):
        p = subprocess.run(["grim", "-s", "0.1", "-t", "ppm", "-"], capture_output=True, timeout=3)
        if p.returncode != 0:
            raise ScreenError("grim failed: " + p.stderr.decode(errors="replace").strip()[:120])
        w, h, raw = parse_ppm(p.stdout)
        gh = max(8, round(gw * h / w))
        rows = []
        for j in range(gh):
            base = int((j + 0.5) * h / gh) * w * 3
            rows.append([tuple(raw[base + int((i + 0.5) * w / gw) * 3:][:3]) for i in range(gw)])
        return w * 10, h * 10, rows

    def close(self):
        pass


def parse_ppm(data):
    if not data.startswith(b"P6"):
        raise ScreenError("unexpected image format from grim")
    idx, vals = 2, []
    while len(vals) < 3:
        while data[idx:idx + 1].isspace():
            idx += 1
        if data[idx:idx + 1] == b"#":
            idx = data.index(b"\n", idx) + 1
            continue
        start = idx
        while not data[idx:idx + 1].isspace():
            idx += 1
        vals.append(int(data[start:idx]))
    w, h, _ = vals
    return w, h, data[idx + 1:]
