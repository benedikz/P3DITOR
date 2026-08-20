#!/usr/bin/env python3
"""Parametricka chmelova hlavka -> editor .json (dal `mlod_edit.py bakenew`).

Atlas beerhop_co.png je fotograficky: samostatne listeny, cela hlavka, stonky
a dva prurezy stonkem. Vystrihavat listeny jako alpha karty nejde - PNG je RGB
bez alfa kanalu, takze by z kazde karty byl zeleny obdelnik.

Model je proto uzavrene vreteno ("telo") a na nem prekryvajici se supiny jako
sindele. Kazda supina je jeden ctyruhelnik, prilepeny hornim uzsim okrajem
k telu a rozevreny dolu a ven, takze prekryva radu pod sebou; dostane CELY
listen z atlasu, stopkou nahoru a hrotem dolu. Ze ma listen v atlase
obdelnikove pozadi nevadi - pozadi je stejne zelene jako on, takze rohy
ctyruhelniku nejsou videt. Telo je namapovane na ciste pozadi, ktere je tmavsi
nez listeny, takze mezery mezi supinami ctou jako stin.

Prvni verze delala misto sindelu supiny primo z povrchu tela (trojuhelniky se
zvednutym stredem). Vypadalo to jako plastova siska: UV rozplacle pres
trojuhelnik ukaze jen jeho vyrez, ne cely list, a vysledek byl cikcak pas
svetlych facet. Sindele jsou o par trojuhelniku drazsi a vypadaji o rad lip.

Telo je zavrene a normaly miri ven (kontrola: kladny objem). Supiny jsou
naschval otevrene klapky - bake pod ne prida interior shell, takze jsou videt
z obou stran, a telo pod nimi brani prohledu.

    py tools/make_beerhop.py out.json
    py mlod_edit.py bakenew out.json RPL_BeerHop.p3d 0.01
"""
from __future__ import annotations

import json
import math
import os
import sys

# --- atlas ---------------------------------------------------------------
# Albedo konci na v=0.6507, niz uz je normalova mapa a dve grayscale - UV
# nesmi spadnout pod tuhle hranici, jinak by se na model kreslila normalovka.
V_ALBEDO_MAX = 0.6507

# listeny namerene segmentaci izolovanych kusu v pravem hornim rohu atlasu
BRACTS = [
    (0.6619, 0.7440, 0.0040, 0.1228),
    (0.7273, 0.7847, 0.1276, 0.2241),
    (0.9282, 0.9833, 0.0343, 0.1308),
    (0.8254, 0.8812, 0.0909, 0.1555),
    (0.9115, 0.9553, 0.0949, 0.1539),
]
STEM = (0.20, 0.50, 0.558, 0.588)        # vodorovny prut, highlight bezi po delce
CAP = (0.112, 0.158, 0.556, 0.602)       # prurez stonkem
BODY = (0.02, 0.05, 0.02, 0.05)          # ciste pozadi, tmavsi nez listeny -
                                         # mezery mezi supinami tak ctou jako stin

TEX_PATH = r"RevivalPlus\gear\food\data\beerhop_co.paa"

# --- tvar ----------------------------------------------------------------
LEN = 0.034          # m, delka hlavky
RMAX = 0.0098        # m, max polomer (prumer ~20 mm)
NBODY = 7            # segmentu tela po obvodu
BODY_INSET = 0.88    # telo je stazene, aby supiny cnely
NTIER = 8            # radu supin
NPETAL = 6           # supin v rade
TIER0, TIER1 = 0.20, 0.96   # od kam kam supiny sedi (relativni vyska)
DROP = 1.6           # jak dlouha je supina vuci rozestupu rad (>1 = prekryv)
FLARE = 1.16         # o kolik se volny okraj supiny rozevre od tela
WTOP, WBOT = 0.55, 1.02      # sirka supiny nahore/dole (nasobek rozestupu)
STEM_R = 0.0018      # m, polomer stonku
STEM_LEN = 0.011     # m
STEM_SEG = 7

# profil od spodni spicky (s=0) po nasazeni stonku (s=1)
PROFILE = [(0.00, 0.00), (0.07, 0.34), (0.16, 0.58), (0.30, 0.78),
           (0.45, 0.92), (0.62, 1.00), (0.80, 0.92), (1.00, 0.42)]


def lerp_uv(rect, a, b):
    """(a,b) v <0,1>^2 -> UV uvnitr obdelniku atlasu."""
    u0, u1, v0, v1 = rect
    return [u0 + (u1 - u0) * a, v0 + (v1 - v0) * b]


class Mesh:
    def __init__(self):
        self.pts = []
        self.faces = []

    def v(self, x, y, z):
        self.pts.append([x, y, z])
        return len(self.pts) - 1

    def tri(self, a, b, c, uva, uvb, uvc):
        self.faces.append({"v": [a, b, c], "uv": [uva, uvb, uvc], "m": 0})


def prof_r(s):
    """Polomer profilu v relativni vysce s."""
    for k in range(len(PROFILE) - 1):
        s0, f0 = PROFILE[k]
        s1, f1 = PROFILE[k + 1]
        if s0 <= s <= s1:
            t = (s - s0) / (s1 - s0)
            return (f0 + (f1 - f0) * t) * RMAX
    return PROFILE[-1][1] * RMAX


def build():
    m = Mesh()

    # --- telo: uzavrene vreteno, o par procent stazene dovnitr, aby supiny
    # cnely nad nim. Krome siluety je skoro cele zakryte, takze staci hrube -
    # jeho jediny ukol je, aby mezerami mezi supinami nebylo videt skrz.
    rings = []
    for k, (s, f) in enumerate(PROFILE):
        r = f * RMAX * BODY_INSET
        if r < 1e-6:
            rings.append(None)
            continue
        rings.append([m.v(r * math.cos(2 * math.pi * i / NBODY), s * LEN,
                          r * math.sin(2 * math.pi * i / NBODY))
                      for i in range(NBODY)])
    tip = m.v(0.0, 0.0, 0.0)
    bg = lerp_uv(BODY, 0.5, 0.5)
    for t in range(len(PROFILE) - 1):
        hi = rings[t + 1]
        if rings[t] is None:
            for i in range(NBODY):
                m.tri(tip, hi[(i + 1) % NBODY], hi[i], bg, bg, bg)
            continue
        lo = rings[t]
        for i in range(NBODY):
            j = (i + 1) % NBODY
            m.tri(lo[i], hi[i], lo[j], bg, bg, bg)
            m.tri(lo[j], hi[i], hi[j], bg, bg, bg)
    topc = m.v(0.0, LEN, 0.0)
    for i in range(NBODY):
        m.tri(rings[-1][(i + 1) % NBODY], rings[-1][i], topc, bg, bg, bg)

    # --- supiny: sindele. Kazda je jeden ctyruhelnik, prilepeny hornim (uzsim)
    # okrajem k telu a rozevreny dolu a ven, takze prekryva tu pod sebou. Dostane
    # CELY listen z atlasu - stopka nahoru, hrot dolu - takze se cte jako list,
    # ne jako trojuhelnikovy vyrez. Ze ma listen v atlase obdelnikove pozadi
    # nevadi: pozadi je stejne zelene jako on.
    for t in range(NTIER):
        s = TIER0 + (TIER1 - TIER0) * t / (NTIER - 1.0)
        ph = 0.5 * t
        y_top = s * LEN
        # spodni okraj nesmi propadnout pod spicku, jinak z hlavky trci trn
        y_bot = max(y_top - DROP * LEN / NTIER, 0.0015)
        r_top = prof_r(s)
        r_bot = prof_r(max(y_bot / LEN, 0.0)) * FLARE
        for i in range(NPETAL):
            a = 2 * math.pi * (i + ph) / NPETAL
            hw_t = math.pi / NPETAL * WTOP
            hw_b = math.pi / NPETAL * WBOT
            def p(ang, rr, yy):
                return m.v(rr * math.cos(ang), yy, rr * math.sin(ang))
            a0 = p(a - hw_t, r_top, y_top)
            a1 = p(a + hw_t, r_top, y_top)
            b1 = p(a + hw_b, r_bot, y_bot)
            b0 = p(a - hw_b, r_bot, y_bot)
            rect = BRACTS[(t * 3 + i * 2) % len(BRACTS)]
            # jemny posun vyrezu, aby dve stejne supiny nevypadaly stejne
            o = 0.06 * (((t * 7 + i * 5) % 5) / 4.0 - 0.5)
            uv_a0 = lerp_uv(rect, 0.10 + o, 0.06)
            uv_a1 = lerp_uv(rect, 0.90 + o, 0.06)
            uv_b1 = lerp_uv(rect, 0.98 + o, 0.96)
            uv_b0 = lerp_uv(rect, 0.02 + o, 0.96)
            m.tri(a0, b1, b0, uv_a0, uv_b1, uv_b0)
            m.tri(a0, a1, b1, uv_a0, uv_a1, uv_b1)

    # stonek: kratky valec z vrcholu hlavky nahoru + cepicka
    top_y = LEN
    ring_a, ring_b = [], []
    for i in range(STEM_SEG):
        a = 2 * math.pi * i / STEM_SEG
        x, z = STEM_R * math.cos(a), STEM_R * math.sin(a)
        ring_a.append(m.v(x, top_y - 0.001, z))
        ring_b.append(m.v(x * 0.85, top_y + STEM_LEN, z * 0.85))
    for i in range(STEM_SEG):
        j = (i + 1) % STEM_SEG
        ua = STEM[0] + (STEM[1] - STEM[0]) * (i / STEM_SEG)
        ub = STEM[0] + (STEM[1] - STEM[0]) * ((i + 1) / STEM_SEG)
        v0, v1 = STEM[2], STEM[3]
        m.tri(ring_a[i], ring_a[j], ring_b[i], [ua, v0], [ub, v0], [ua, v1])
        m.tri(ring_a[j], ring_b[j], ring_b[i], [ub, v0], [ub, v1], [ua, v1])
    capc = m.v(0.0, top_y + STEM_LEN, 0.0)
    for i in range(STEM_SEG):
        j = (i + 1) % STEM_SEG
        aa = 2 * math.pi * i / STEM_SEG
        ab = 2 * math.pi * j / STEM_SEG
        m.tri(ring_b[i], ring_b[j], capc,
              lerp_uv(CAP, 0.5 + 0.45 * math.cos(aa), 0.5 + 0.45 * math.sin(aa)),
              lerp_uv(CAP, 0.5 + 0.45 * math.cos(ab), 0.5 + 0.45 * math.sin(ab)),
              lerp_uv(CAP, 0.5, 0.5))
    return m


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "beerhop.json"
    m = build()
    bad = [f for f in m.faces for t in f["uv"] if t[1] > V_ALBEDO_MAX]
    if bad:
        print(f"STOP: {len(bad)} UV spadlo pod albedo ({V_ALBEDO_MAX}) — "
              f"kreslila by se normálovka")
        return 1
    ys = [p[1] for p in m.pts]
    xs = [p[0] for p in m.pts]
    zs = [p[2] for p in m.pts]
    json.dump({"flipX": True, "pts": m.pts, "faces": m.faces,
               "materials": [{"name": "zbytek", "path": TEX_PATH}]},
              open(out, "w"), separators=(",", ":"))
    print(f"{os.path.basename(out)}: {len(m.pts)} bodů, {len(m.faces)} trojúhelníků, "
          f"bbox {(max(xs)-min(xs))*1000:.1f} x {(max(ys)-min(ys))*1000:.1f} x "
          f"{(max(zs)-min(zs))*1000:.1f} mm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
