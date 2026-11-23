"""Frame analysis: letterbox detection, scene cuts and colour choice. Pure logic, no I/O.

Frames are grids of (r, g, b) tuples, about 64 pixels wide.
"""
import colorsys

DARK = 0.07 * 255      # rows/columns darker than this are letterbox bars
HUE_BINS = 24          # 15° each
NEUTRAL = -1           # "no dominant colour": greys, whites, near-grey scenes
MIN_SAT = 0.2          # pixels less saturated than this count as neutral
NEUTRAL_WEIGHT = 0.04  # a neutral pixel's weight relative to a fully saturated one
STICK = 2.0            # default: another colour must be this much stronger to take over


def find_crop(rows, prev_crop=(0, 0, 0, 0)):
    """Rows/columns of black bars on each side: (top, bottom, left, right)."""
    gh, gw = len(rows), len(rows[0])
    rowmax = [max(max(p) for p in r) for r in rows]
    if all(m < DARK for m in rowmax):
        return prev_crop  # all dark: keep the previous crop
    top = bottom = left = right = 0
    while rowmax[top] < DARK:
        top += 1
    while rowmax[gh - 1 - bottom] < DARK:
        bottom += 1
    colmax = [max(max(rows[j][i]) for j in range(top, gh - bottom)) for i in range(gw)]
    while colmax[left] < DARK:
        left += 1
    while colmax[gw - 1 - right] < DARK:
        right += 1
    # Never crop more than 40% from a side: that's dark content, not bars.
    return (min(top, int(gh * 0.4)), min(bottom, int(gh * 0.4)),
            min(left, int(gw * 0.4)), min(right, int(gw * 0.4)))


def frame_diff(rows, prev):
    """Mean absolute difference between two frames, 0..1. Scene cuts score high,
    characters moving within a scene score low."""
    if prev is None or len(prev) != len(rows) or len(prev[0]) != len(rows[0]):
        return 1.0
    total = 0
    for r1, r0 in zip(rows, prev):
        for (a, b, c), (x, y, z) in zip(r1, r0):
            total += abs(a - x) + abs(b - y) + abs(c - z)
    return total / (len(rows) * len(rows[0]) * 3 * 255)


class Groups:
    """Pixels of a frame grouped by hue, with their strengths."""
    __slots__ = ("weight", "sums", "strength", "nw", "ns", "avg")


_CLASS = {}          # exact (r, g, b) -> (group, weight, brightness); see _classify
_CLASS_MAX = 65536   # cleared when it grows past this (noisy video has many colours)
DARK_GROUP = -2


def _classify(p):
    """(group, weight, brightness) of one pixel: a hue bin 0..HUE_BINS-1,
    NEUTRAL for near-grey or DARK_GROUP for near-black. Cached, since frames
    (especially animation) repeat the same colours over and over."""
    r, g, b = p
    mx = max(r, g, b)
    v = mx / 255
    if mx < 25:
        c = (DARK_GROUP, 0.0, v)          # too dark to have a meaningful colour
    else:
        s = (mx - min(r, g, b)) / mx
        if s < MIN_SAT:
            c = (NEUTRAL, v * NEUTRAL_WEIGHT, v)
        else:
            c = (int(colorsys.rgb_to_hsv(r, g, b)[0] * HUE_BINS) % HUE_BINS, v * s, v)
    if len(_CLASS) >= _CLASS_MAX:
        _CLASS.clear()
    _CLASS[p] = c
    return c


def color_groups(rows, crop=(0, 0, 0, 0)):
    """Group the frame's pixels by hue (weight = brightness x saturation).
    Near-grey pixels go to a separate, weakly weighted neutral group."""
    top, bottom, left, right = crop
    gh, gw = len(rows), len(rows[0])
    weight = [0.0] * HUE_BINS
    sr, sg, sb = [0.0] * HUE_BINS, [0.0] * HUE_BINS, [0.0] * HUE_BINS
    nw = nr = ng = nb = 0.0
    vsum, n = 0.0, 0
    get = _CLASS.get
    for j in range(top, gh - bottom):
        for p in rows[j][left:gw - right]:
            k, w, v = get(p) or _classify(p)
            vsum += v
            n += 1
            if k >= 0:
                r, g, b = p
                weight[k] += w
                sr[k] += r * w
                sg[k] += g * w
                sb[k] += b * w
            elif k == NEUTRAL:
                r, g, b = p
                nw += w
                nr += r * w
                ng += g * w
                nb += b * w
    out = Groups()
    out.weight, out.nw, out.ns = weight, nw, [nr, ng, nb]
    out.sums = [[sr[k], sg[k], sb[k]] for k in range(HUE_BINS)]
    out.avg = vsum / n if n else 0.0
    # A group's strength includes half of each neighbour, so a colour that
    # straddles two bins isn't split in half.
    out.strength = [weight[k] + 0.5 * (weight[k - 1] + weight[(k + 1) % HUE_BINS]) for k in range(HUE_BINS)]
    return out


def pick_group(groups, prev=None, stick=STICK):
    """The strongest group, or `prev` unless another is `stick` times stronger.
    NEUTRAL when greys outweigh every colour."""
    st = groups.strength
    best = max(range(HUE_BINS), key=st.__getitem__)
    if prev is not None and prev != NEUTRAL and st[prev] * stick >= st[best]:
        best = prev
    neutral = groups.nw * (stick if prev == NEUTRAL else 1.0)
    return NEUTRAL if st[best] <= neutral or st[best] == 0 else best


def group_color(groups, choice):
    """Average colour of a group and its neighbours: always a colour that is
    on screen (red hair over a blue sky gives red or blue, never purple)."""
    if choice == NEUTRAL or groups.strength[choice] == 0:
        return tuple(c / groups.nw for c in groups.ns) if groups.nw else (0.0, 0.0, 0.0)
    W, R, G, B = 0.0, 0.0, 0.0, 0.0
    for k in (choice - 1, choice, (choice + 1) % HUE_BINS):
        W += groups.weight[k]
        R += groups.sums[k][0]
        G += groups.sums[k][1]
        B += groups.sums[k][2]
    return (R / W, G / W, B / W)


def probe_diff(a, b):
    """Mean absolute difference (0..1) between two probe samples."""
    if not a or not b or len(a) != len(b):
        return 1.0
    return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255)


def dominant_color(rows, crop=(0, 0, 0, 0), prev=None):
    """(rgb, average brightness 0..1, choice) for one frame; pass `choice` back as `prev`."""
    groups = color_groups(rows, crop)
    choice = pick_group(groups, prev)
    return group_color(groups, choice), groups.avg, choice


def analyze_frame(rows, letterbox, prev_crop=(0, 0, 0, 0)):
    """One-shot analysis (no history): (rgb, average brightness, crop)."""
    crop = find_crop(rows, prev_crop) if letterbox else (0, 0, 0, 0)
    rgb, avg, _ = dominant_color(rows, crop)
    return rgb, avg, crop


def analyze_frame_cropped(rows, crop):
    rgb, avg, _ = dominant_color(rows, crop)
    return rgb, avg, crop
