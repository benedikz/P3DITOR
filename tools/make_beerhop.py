#!/usr/bin/env python3
"""Parametricke chmelove hlavky -> editor .json (dal `mlod_edit.py bakenew`).

Atlas beerhop_co.png je fotograficky: samostatne listeny, cela hlavka, stonky
a dva prurezy stonkem. Vystrihavat listeny jako alpha karty nejde - PNG je RGB
bez alfa kanalu, takze by z kazde karty byl zeleny obdelnik.

Kazda hlavka je uzavrene vreteno ("telo") a na nem prekryvajici se supiny jako
sindele. Supina je jeden ctyruhelnik, prilepeny hornim uzsim okrajem k telu
a rozevreny dolu a ven, takze prekryva radu pod sebou; dostane CELY listen
z atlasu, stopkou nahoru a hrotem dolu. Ze ma listen v atlase obdelnikove
pozadi nevadi - pozadi je stejne zelene, takze rohy nejsou videt. Telo je
namapovane na ciste pozadi, ktere je tmavsi nez listeny, takze mezery mezi
supinami ctou jako stin.

Vystup jsou TRI hlavky lezici vedle sebe, kazda jinak velka, jinak otocena
a s rozhozenymi supinami - jedna dokonale soumerna sistice vypadala jako
soucastka. Zadne dve supiny se nesmi protinat; kontroluje to tools/xsect.py
(trojuhelnik-trojuhelnik na vsech parech bez sdileneho vrcholu), protoze na
pohled to poznat nejde a prolnute hrany se v DayZ projevi blikanim. Klicova je
na to konstanta OUT: kazda dalsi rada sedi o kousek dal od osy, jinak visici
supina prosekne tu pod sebou.

Prvni verze delala supiny primo z povrchu tela (trojuhelniky se zvednutym
stredem). Vypadalo to jako plastova siska: UV rozplacle pres trojuhelnik ukaze
jen jeho vyrez, ne cely list, a vysledek byl cikcak pas svetlych facet.

    py tools/make_beerhop.py out.json
    py mlod_edit.py bakenew out.json RPL_BeerHop.p3d 0.01
"""
from __future__ import annotations

import json
import math
import os
import random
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
BODY = (0.02, 0.05, 0.02, 0.05)          # ciste pozadi, tmavsi nez listeny

TEX_PATH = r"RevivalPlus\gear\food\data\beerhop_co.paa"

# --- tvar jedne hlavky ---------------------------------------------------
LEN = 0.032          # m, delka hlavky
RMAX = 0.0092        # m, max polomer
NBODY = 7            # segmentu tela po obvodu
BODY_INSET = 0.86    # telo je stazene, aby supiny cnely
NTIER = 7            # radu supin
NPETAL = 6           # supin v rade
TIER0, TIER1 = 0.22, 0.95
DROP = 0.80          # delka supiny vuci rozestupu rad
FLARE = 1.08         # rozevreni volneho okraje od tela - tohle je to,
                     # co brani supine proseknout tu pod sebou
OUT = 0.0020         # m, o kolik dal od osy sedi posledni rada proti prvni
WTOP, WBOT = 0.46, 0.58      # sirka supiny nahore/dole (nasobek rozestupu)
STEM_R = 0.0016
STEM_LEN = 0.009
STEM_SEG = 6

# rozhozeni, aby hlavka nebyla soumerna soucastka
J_ANG = 0.10         # rad, posun supiny po obvodu
J_RAD = 0.06         # relativne, polomer supiny
J_DROP = 0.12        # relativne, delka supiny
J_WID = 0.10         # relativne, sirka supiny

PROFILE = [(0.00, 0.00), (0.07, 0.34), (0.16, 0.58), (0.30, 0.78),
           (0.45, 0.92), (0.62, 1.00), (0.80, 0.92), (1.00, 0.42)]

# tri kousky: ((posun x, z), yaw, sklon od svisle, roll, velikost)
# lezi vedle sebe, skoro rovnobezne a mirne rozvejirene; osa jde po X, takze
# rozestup je po Z. ctvrte cislo je spin kolem vlastni osy (jen vzor supin).
PIECES = [
    ((-0.003, -0.025), math.radians(4), math.radians(86), 0.4, 1.00),
    ((0.002, 0.000), math.radians(-3), math.radians(94), 2.2, 0.90),
    ((-0.001, 0.024), math.radians(6), math.radians(88), 4.1, 0.84),
]


def lerp_uv(rect, a, b):
    u0, u1, v0, v1 = rect
    return [u0 + (u1 - u0) * a, v0 + (v1 - v0) * b]


def prof_r(s):
    s = min(max(s, 0.0), 1.0)
    for k in range(len(PROFILE) - 1):
        s0, f0 = PROFILE[k]
        s1, f1 = PROFILE[k + 1]
        if s0 <= s <= s1:
            t = (s - s0) / (s1 - s0)
            return (f0 + (f1 - f0) * t) * RMAX
    return PROFILE[-1][1] * RMAX


def rot(yaw, lay, spin):
    """Ry(yaw) . Rz(lay) . Ry(spin); rotace zachovava vinuti.

    spin je otoceni hlavky kolem JEJI VLASTNI osy, takze jen promicha vzor
    supin a nemeni, kam hlavka miri. Poprve jsem tam mel Rx, coz hlavku
    skutecne preklopilo - dva ze tri kusu pak lezely podel jine osy, nez jsem
    myslel, a rozestup po Z je nerozdeloval.
    """
    cy, sy = math.cos(yaw), math.sin(yaw)
    cl, sl = math.cos(lay), math.sin(lay)
    cs, ss = math.cos(spin), math.sin(spin)
    ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rz = [[cl, -sl, 0], [sl, cl, 0], [0, 0, 1]]
    rs = [[cs, 0, ss], [0, 1, 0], [-ss, 0, cs]]

    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
                for i in range(3)]
    return mul(mul(ry, rz), rs)


class Mesh:
    def __init__(self):
        self.pts = []
        self.faces = []
        self.tags = []          # 1 = supina (jen ty se testuji na prolnuti)

    def v(self, p):
        self.pts.append([p[0], p[1], p[2]])
        return len(self.pts) - 1

    def tri(self, a, b, c, uva, uvb, uvc, tag=0):
        self.faces.append({"v": [a, b, c], "uv": [uva, uvb, uvc], "m": 0})
        self.tags.append(tag)


def build_cone(m, place, seed):
    _, yaw, lay, roll, sc = place
    R = rot(yaw, lay, roll)
    rnd = random.Random(seed)
    L, RM = LEN * sc, RMAX * sc

    def put(x, y, z):
        return m.v((R[0][0]*x + R[0][1]*y + R[0][2]*z,
                    R[1][0]*x + R[1][1]*y + R[1][2]*z,
                    R[2][0]*x + R[2][1]*y + R[2][2]*z))

    rings = []
    for (s, f) in PROFILE:
        r = f * RM * BODY_INSET
        if r < 1e-6:
            rings.append(None)
            continue
        rings.append([put(r * math.cos(2*math.pi*i/NBODY), s * L,
                          r * math.sin(2*math.pi*i/NBODY)) for i in range(NBODY)])
    tip = put(0.0, 0.0, 0.0)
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
    topc = put(0.0, L, 0.0)
    for i in range(NBODY):
        m.tri(rings[-1][(i + 1) % NBODY], rings[-1][i], topc, bg, bg, bg)

    for t in range(NTIER):
        s = TIER0 + (TIER1 - TIER0) * t / (NTIER - 1.0)
        out = OUT * sc * t / (NTIER - 1.0)
        for i in range(NPETAL):
            jr = 1.0 + J_RAD * (rnd.random() * 2 - 1)
            jd = 1.0 + J_DROP * (rnd.random() * 2 - 1)
            jw = 1.0 + J_WID * (rnd.random() * 2 - 1)
            a = 2*math.pi*(i + 0.5*t)/NPETAL + J_ANG * (rnd.random() * 2 - 1)
            y_top = s * L
            y_bot = max(y_top - DROP * jd * L / NTIER, 0.002 * sc)
            r_top = prof_r(s) * sc * jr + out
            r_bot = prof_r(y_bot / L) * sc * FLARE * jr + out
            hw_t = math.pi / NPETAL * WTOP * jw
            hw_b = math.pi / NPETAL * WBOT * jw
            a0 = put(r_top*math.cos(a-hw_t), y_top, r_top*math.sin(a-hw_t))
            a1 = put(r_top*math.cos(a+hw_t), y_top, r_top*math.sin(a+hw_t))
            b1 = put(r_bot*math.cos(a+hw_b), y_bot, r_bot*math.sin(a+hw_b))
            b0 = put(r_bot*math.cos(a-hw_b), y_bot, r_bot*math.sin(a-hw_b))
            rect = BRACTS[rnd.randrange(len(BRACTS))]
            o = 0.05 * (rnd.random() * 2 - 1)
            m.tri(a0, b1, b0, lerp_uv(rect, 0.10+o, 0.06),
                  lerp_uv(rect, 0.98+o, 0.96), lerp_uv(rect, 0.02+o, 0.96), 1)
            m.tri(a0, a1, b1, lerp_uv(rect, 0.10+o, 0.06),
                  lerp_uv(rect, 0.90+o, 0.06), lerp_uv(rect, 0.98+o, 0.96), 1)

    ra, rb = [], []
    for i in range(STEM_SEG):
        a = 2*math.pi*i/STEM_SEG
        x, z = STEM_R*sc*math.cos(a), STEM_R*sc*math.sin(a)
        ra.append(put(x, L - 0.001*sc, z))
        rb.append(put(x*0.8, L + STEM_LEN*sc, z*0.8))
    for i in range(STEM_SEG):
        j = (i + 1) % STEM_SEG
        ua = STEM[0] + (STEM[1]-STEM[0])*(i/STEM_SEG)
        ub = STEM[0] + (STEM[1]-STEM[0])*((i+1)/STEM_SEG)
        m.tri(ra[i], ra[j], rb[i], [ua, STEM[2]], [ub, STEM[2]], [ua, STEM[3]])
        m.tri(ra[j], rb[j], rb[i], [ub, STEM[2]], [ub, STEM[3]], [ua, STEM[3]])
    cc = put(0.0, L + STEM_LEN*sc, 0.0)
    for i in range(STEM_SEG):
        j = (i + 1) % STEM_SEG
        aa, ab = 2*math.pi*i/STEM_SEG, 2*math.pi*j/STEM_SEG
        m.tri(rb[i], rb[j], cc,
              lerp_uv(CAP, 0.5+0.45*math.cos(aa), 0.5+0.45*math.sin(aa)),
              lerp_uv(CAP, 0.5+0.45*math.cos(ab), 0.5+0.45*math.sin(ab)),
              lerp_uv(CAP, 0.5, 0.5))


def build():
    m = Mesh()
    spans = []
    for k, place in enumerate(PIECES):
        i0 = len(m.pts)
        build_cone(m, place, 1234 + 77 * k)
        spans.append((i0, len(m.pts), place[0]))
    # kazdy kousek posadit na zem (min y = 0) a odsadit na sve misto
    m.spans = [[a, b] for (a, b, _) in spans]
    for (i0, i1, (dx, dz)) in spans:
        ymin = min(m.pts[i][1] for i in range(i0, i1))
        for i in range(i0, i1):
            m.pts[i][0] += dx
            m.pts[i][1] -= ymin
            m.pts[i][2] += dz
    return m


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "beerhop.json"
    m = build()
    bad = [1 for f in m.faces for t in f["uv"] if t[1] > V_ALBEDO_MAX]
    if bad:
        print(f"STOP: {len(bad)} UV pod albedo hranici {V_ALBEDO_MAX}")
        return 1
    xs = [p[0] for p in m.pts]
    ys = [p[1] for p in m.pts]
    zs = [p[2] for p in m.pts]
    json.dump({"flipX": True, "pts": m.pts, "faces": m.faces, "tags": m.tags,
               "pieces": m.spans,
               "materials": [{"name": "zbytek", "path": TEX_PATH}]},
              open(out, "w"), separators=(",", ":"))
    print(f"{os.path.basename(out)}: {len(m.pts)} bodů, {len(m.faces)} trojúhelníků "
          f"({sum(m.tags)} šupinových), {len(PIECES)} kusy, bbox "
          f"{(max(xs)-min(xs))*1000:.1f} x {(max(ys)-min(ys))*1000:.1f} x "
          f"{(max(zs)-min(zs))*1000:.1f} mm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
