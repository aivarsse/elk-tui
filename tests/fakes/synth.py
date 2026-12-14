# Real-time patterned audio into a FIFO for cava: "8k,7p,6k" = 8 s kicks, 7 s pad only, 6 s kicks.
import math
import random
import struct
import sys
import time
path, bpm, pattern = sys.argv[1], float(sys.argv[2]), sys.argv[3]
segs = [(float(p[:-1]), p[-1]) for p in pattern.split(",")]
sr, chunk, beat = 44100, 441, 60 / bpm


def kind_at(t):
    acc = 0
    for d, k in segs:
        acc += d
        if t < acc:
            return k
    return None


with open(path, "wb", buffering=0) as f:
    t0 = time.monotonic()
    n = 0
    while True:
        k = kind_at(n / sr)
        if k is None:
            break
        buf = bytearray()
        for i in range(n, n + chunk):
            t = i / sr
            tb = t % beat
            th = t % (beat / 2)
            hat = (random.random() * 2 - 1) * math.exp(-th * 60) * 0.12
            pad = 0.18 * (math.sin(2*math.pi*220*t) + math.sin(2*math.pi*277*t) + math.sin(2*math.pi*330*t)) / 3
            x = hat + pad
            if k == "k":
                x += 0.8 * math.sin(2*math.pi*(50 + 80*math.exp(-tb*30))*tb) * math.exp(-tb*8)
            s = int(max(-1, min(1, x)) * 30000)
            buf += struct.pack("<hh", s, s)
        f.write(buf)
        n += chunk
        ahead = n / sr - (time.monotonic() - t0)
        if ahead > 0:
            time.sleep(ahead)
