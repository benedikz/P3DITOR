# -*- coding: utf-8 -*-
"""Zoomovane vyrezy atlasu s jemnou mrizkou (0.01) pro presne mereni UV."""
from PIL import Image, ImageDraw
import sys

tex = Image.open("cassette_player_co.png").convert("RGB")
Wt, Ht = tex.size

CROPS = {
    "A_keys":    (0.00, 0.34, 0.08, 0.26),
    "B_knobs":   (0.30, 0.72, 0.04, 0.26),
    "C_vu_bar":  (0.28, 0.72, 0.22, 0.44),
    "D_door":    (0.00, 0.33, 0.20, 0.48),
    "E_label":   (0.00, 0.32, 0.44, 0.66),
    "F_right":   (0.68, 1.00, 0.00, 0.66),
}

Z = 3  # zoom
for name, (u0, u1, v0, v1) in CROPS.items():
    x0, x1 = int(u0*Wt), int(u1*Wt)
    y0, y1 = int(v0*Ht), int(v1*Ht)
    c = tex.crop((x0, y0, x1, y1)).resize(((x1-x0)*Z, (y1-y0)*Z), Image.NEAREST)
    dr = ImageDraw.Draw(c)
    W, H = c.size
    u = round(u0, 2)
    while u <= u1 + 1e-9:
        px = (u-u0)/(u1-u0)*W
        major = abs(round(u/0.05)*0.05 - u) < 1e-6
        col = (255, 230, 40) if major else (0, 190, 190)
        dr.line([(px, 0), (px, H)], fill=col, width=2 if major else 1)
        if major:
            dr.text((px+3, 2), "%.2f" % u, fill=(255, 60, 60))
        u = round(u + 0.01, 4)
    v = round(v0, 2)
    while v <= v1 + 1e-9:
        py = (v-v0)/(v1-v0)*H
        major = abs(round(v/0.05)*0.05 - v) < 1e-6
        col = (255, 230, 40) if major else (0, 190, 190)
        dr.line([(0, py), (W, py)], fill=col, width=2 if major else 1)
        if major:
            dr.text((3, py+2), "%.2f" % v, fill=(255, 60, 60))
        v = round(v + 0.01, 4)
    c.save("crop_%s.png" % name)
    print("crop_%s.png %dx%d" % (name, W, H))
