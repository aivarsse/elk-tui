"""Paint the X screen with persistent windows: xpaint.py '#bg' ['x,y,w,h,#rgb' ...]"""
import sys

from Xlib import X, display

d = display.Display()
d.set_close_down_mode(X.RetainPermanent)
scr = d.screen()
root = scr.root
cmap = scr.default_colormap


def pix(h):
    return cmap.alloc_color(*(int(h[i:i + 2], 16) * 257 for i in (1, 3, 5))).pixel


W, H = scr.width_in_pixels, scr.height_in_pixels
for spec in [f"0,0,{W},{H},{sys.argv[1]}"] + sys.argv[2:]:
    x, y, w, h, col = spec.split(",")
    win = root.create_window(int(x), int(y), int(w), int(h), 0, scr.root_depth,
                             background_pixel=pix(col), override_redirect=True)
    win.map()
d.sync()
