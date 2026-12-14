"""Color math shared by every part of the app. No I/O, no dependencies."""
import colorsys


PRESETS = {
    "1": ("red", (255, 0, 0)),
    "2": ("green", (0, 255, 0)),
    "3": ("blue", (0, 0, 255)),
    "4": ("white", (255, 255, 255)),
    "5": ("yellow", (255, 180, 0)),
    "6": ("cyan", (0, 255, 255)),
    "7": ("magenta", (255, 0, 255)),
    "8": ("orange", (255, 60, 0)),
    "9": ("purple", (120, 0, 255)),
}


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def lerp(a, b, t):
    return a + (b - a) * t


def to8(rgb):
    return tuple(int(clamp(round(c), 0, 255)) for c in rgb)


def hsv_rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, clamp(s, 0, 1), clamp(v, 0, 1))
    return to8((r * 255, g * 255, b * 255))


def rgb_hsv(rgb):
    return colorsys.rgb_to_hsv(*(c / 255 for c in rgb))


def scale(rgb, k):
    return to8(c * k for c in rgb)


def mix(a, b, t):
    return to8(lerp(x, y, t) for x, y in zip(a, b))


def luminance(rgb):
    r, g, b = rgb
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def base_rgb(s):
    return hsv_rgb(s.hue / 360, s.sat / 100, s.val / 100)
