#!/usr/bin/env python3
"""Prepocita texturu vejce z puvodni "mapy sveta" na nove UV s kotouci polu.

    py tools/refit_egg_uv.py textures/egg_kraslice_01_co.png [dalsi.png ...]

Puvodni mapovani (`make_egg.py --poles=band`) bylo cele v pruhu v = 0..1 a
cepicky polu z nej vysly jako rada tenkych jehlicek u kraje listu. Nove
mapovani ma pas na v = 0..0.88 a dva KOTOUCE na hroty ve pruhu nad nim, takze
se do hrotu da malovat.

Prepocet:

  pas     nove(u, v) = stare(u, v / 0.88)   - jen svisle stlaceni, motiv kolem
          dokola (kraslice) tedy zustane, jen o 12 % nizsi
  kotouce radialni resample: bod kotouce v polomeru r a uhlu a se vezme ze
          stareho listu na u = a / 2pi a v odpovidajicim polomeru, tedy z toho
          samého pasu jehlicek, jen rozvinuteho do kruhu. Obsah hrotu se timhle
          zachova - jen prestane byt rozmazany.
  zbytek  vyhrazeneho pruhu se vypln prumernou barvou skorapky u prislusneho
          polu, aby pri mipmapovani neprosakla cerna

Original se odlozi do `textures/_pre_uvfix/`, prepisuje se na miste.
"""
from __future__ import annotations

import importlib.util
import math
import os
import shutil
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))


def load_make_egg():
    sp = importlib.util.spec_from_file_location("mk", os.path.join(HERE, "make_egg.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def geometry():
    """(pomer stlaceni pasu, v prvniho prstence, v posledniho, stredy, polomer)."""
    m = load_make_egg()
    ts = [0.5 - 0.5 * math.cos(math.pi * (k + 1) / (m.NRING + 1)) for k in range(m.NRING)]
    arc, prev = [0.0], (0.0, 0.0)
    for t in ts + [1.0]:
        cur = (t * m.LEN, m.radius(t))
        arc.append(arc[-1] + math.hypot(cur[0] - prev[0], cur[1] - prev[1]))
        prev = cur
    total = arc[-1]
    old = [a / total for a in arc]                # puvodni v (mapa sveta)
    body = 1.0 - m.POLE_BAND
    rad = min(m.POLE_BAND * 0.44, body * old[1])
    return body, old[1], old[-2], (0.25, 1.0 - m.POLE_BAND / 2.0), \
        (0.72, 1.0 - m.POLE_BAND / 2.0), rad


def refit(path, body, v_first, v_last, c_top, c_bot, rad):
    src = Image.open(path).convert("RGB")
    W, H = src.size
    a = np.asarray(src, np.float32)

    def sample(u, v):
        """Bilinearne ze stareho listu, u se obtaci."""
        x = (u % 1.0) * (W - 1)
        y = np.clip(v, 0.0, 1.0) * (H - 1)
        x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
        x1 = np.minimum(x0 + 1, W - 1)
        y1 = np.minimum(y0 + 1, H - 1)
        fx, fy = (x - x0)[..., None], (y - y0)[..., None]
        return (a[y0, x0] * (1 - fx) * (1 - fy) + a[y0, x1] * fx * (1 - fy)
                + a[y1, x0] * (1 - fx) * fy + a[y1, x1] * fx * fy)

    gx, gy = np.meshgrid((np.arange(W) + 0.5) / W, (np.arange(H) + 0.5) / H)
    out = np.zeros((H, W, 3), np.float32)

    # pas: svisle stlaceni
    band = gy <= body
    out[band] = sample(gx[band], gy[band] / body)

    # zbytek pruhu: prumerna barva skorapky u blizsiho polu
    top_col = a[:max(2, H // 100)].reshape(-1, 3).mean(axis=0)
    bot_col = a[-max(2, H // 100):].reshape(-1, 3).mean(axis=0)
    strip = ~band
    out[strip] = np.where((gx[strip] < 0.5)[:, None], top_col, bot_col)

    # kotouce: radialni resample z pasu jehlicek
    for (cx, cy), v_edge, is_top in ((c_top, v_first, True), (c_bot, v_last, False)):
        dx, dy = gx - cx, gy - cy
        r = np.hypot(dx, dy) / rad
        m = r <= 1.0
        if not m.any():
            continue
        ang = np.arctan2(dx[m], dy[m]) / (2 * math.pi)
        v = r[m] * v_edge if is_top else 1.0 - r[m] * (1.0 - v_edge)
        out[m] = sample(ang, v)

    bak = os.path.join(os.path.dirname(path), "_pre_uvfix")
    os.makedirs(bak, exist_ok=True)
    dst = os.path.join(bak, os.path.basename(path))
    if not os.path.exists(dst):
        shutil.copy2(path, dst)
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(path, optimize=True)
    return dst


def main():
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not files:
        print(__doc__)
        return 2
    g = geometry()
    print("pás 0..%.3f, kotouče r = %.4f na (%.2f, %.3f) a (%.2f, %.3f)"
          % (g[0], g[5], g[3][0], g[3][1], g[4][0], g[4][1]))
    for f in files:
        bak = refit(f, *g)
        print("  %-34s prepocitano, original v %s" % (os.path.basename(f), bak))
    return 0


if __name__ == "__main__":
    sys.exit(main())
