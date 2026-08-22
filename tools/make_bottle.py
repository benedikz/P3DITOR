#!/usr/bin/env python3
"""Sklenena lahev se korunkovym vickem -> editor .json (dal `mlod_edit.py bakenew`).

    py tools/make_bottle.py glassbottle.json
    py tools/uv_pack.py glassbottle.json glassbottle_uv.json --seam-tol=15
    py mlod_edit.py bakenew glassbottle_uv.json RPL_GlassBottle.p3d 0.36 --smooth=55 --solid

Silueta je z fotky (`Screenshot 2026-08-22 at 14.23.27.png`): korunkove vicko,
kratke hrdlo a **dlouhy primy konus** na telo - typicka sodovkova lahev, ne
pivni s vypoulenymi rameny. Fotka je ale 272x800 px, rozmazana a lahve se na ni
dotykaji, takze z ni jde vycist POMER, ne rozmery: automaticke mereni obrysu
prosakovalo do sousednich lahvi a do etikety. Absolutni rozmery proto drzi
puvodni `glassbottle.json` (63,3 x 241,2 mm), aby se meritko vuci jointu
nezmenilo, a korunkove vicko ma normovane rozmery (prumer 32,1 mm, 21 vroubku).

Delene na dve skorapky v jednom meshi: lahev (24 segmentu) a vicko (63 = 3 na
vroubek, aby vroubek nebyl trojuhelnikovy). Vicko presahuje pres hrdlo, jak
nasazene vicko presahuje.

Vroubky: r(uhel) = R - A*(1+cos(21*uhel))/2, tedy 21 svislych zlabku po plasti
vicka. Amplituda vyhasne u kopulky, protoze prave tam se plech ohyba dovnitr
a vroubky konci.

UV: generator vyrobi cylindricke mapovani (u = jedno obtoceni kolem osy), ale
**do hry se pouziva UV z `tools/uv_pack.py`**: dno, kopulka vicka i ustí jsou
vejire facet do jednoho bodu a v cylindricke mape z nich jsou tenke jehlicky,
do kterych nejde nic namalovat. LSCM z nich udela kotouce. Etiketa pritom
zustane v jednom kuse, protoze plast se strihne **nejkratsi cestou mezi okraji**,
tedy meridianem, a `--seam-tol=15` rekne "radeji o 15 % nizsi hustotu, ale
nedelit plast" - jinak by optimalizator koupil 3 % hustoty za ctyri svy skrz
etiketu:

    py tools/uv_pack.py glassbottle.json glassbottle_uv.json --seam-tol=15
    py mlod_edit.py bakenew glassbottle_uv.json RPL_GlassBottle.p3d 0.36 --smooth=55 --solid
"""
from __future__ import annotations

import json
import math
import sys

TEX_PATH = r"RevivalPlus\gear\drinks\data\glassbottle_co.paa"

NSEG = 24                # segmentu po obvodu lahve
NCAP = 63                # segmentu po obvodu vicka (3 na vroubek)
FLUTES = 21              # normovany pocet vroubku korunkoveho vicka
FLUTE_A = 0.00075        # m hloubka vroubku

# Obrys lahve: (polomer, vyska) v m, od dna po ustí. Vice bodu tam, kde se
# obrys lame - rameno je dlouhy primy konus, takze staci par bodu.
BOTTLE = [
    (0.0000, 0.0022),    # vrchol vtlaceneho dna (lahev stoji na venkovnim venci)
    (0.0120, 0.0014),
    (0.0200, 0.0006),
    (0.0250, 0.0001),
    (0.0285, 0.0000),    # dosedaci venec
    (0.0309, 0.0006),    # patni oblouk
    (0.0316, 0.0020),
    (0.03165, 0.0060),
    (0.03165, 0.1300),   # telo (etiketa) - z fotky 129 mm + zakryty zbytek
    (0.03150, 0.1345),
    (0.03110, 0.1370),   # zacatek ramena
    (0.02890, 0.1450),   # rameno: primy konus s malym vypuklym nabehem,
    (0.02510, 0.1600),   # z fotky 66 mm dlouhy
    (0.02120, 0.1750),
    (0.01760, 0.1900),
    (0.01500, 0.2000),
    (0.01390, 0.2030),   # spodek hrdla
    (0.01350, 0.2100),
    (0.01340, 0.2200),   # hrdlo (z fotky 25 mm)
    (0.01345, 0.2270),
    (0.01380, 0.2288),
    (0.01470, 0.2305),   # korunkovy venec - na nem drzi vicko
    (0.01470, 0.2335),
    (0.01360, 0.2350),
    (0.01330, 0.2352),   # ustí (zakryte vickem)
]

# Obrys vicka: (polomer, vyska). Plast je fasetovany vroubky, kopulka uz ne.
CAP_R = 0.016050         # m polomer plaste (prumer 32,1 mm)
CAP = [
    (0.01500, 0.2332),   # spodni hrana plaste, zamacknuta pod venec
    (CAP_R, 0.2345),
    (CAP_R, 0.2378),
    (CAP_R, 0.2392),     # konec vroubku, zacatek ohybu do kopulky
    (0.01530, 0.2402),
    (0.01330, 0.2408),
    (0.01000, 0.2413),
    (0.00520, 0.2416),
    (0.00000, 0.2417),   # temeno
]
CAP_FLUTE_FROM = 0.2340  # vroubek jde po plasti a u kopulky vyhasne, protoze
CAP_FLUTE_TO = 0.2392    # prave tam se plech ohyba dovnitr

class Shell:
    """Soustruzena skorapka: prstence bodu + facy mezi nimi, vcetne UV.

    disc = (cx, cy, r) pro vejir facet, ktery se sbiha do bodu (dno, kopulka
    vicka, ustí). Bez toho z nej v cylindrickem mapovani vyjde rada tenkych
    jehlicek u kraje listu, do kterych nejde nic namalovat; kotouc ma poly jako
    kolacove vyseky, tedy plochu. Pruh na kotouce je vyhrazeny v horni casti
    listu, aby se **nesahlo na pas s etiketou** (v = 0..0.78).
    """

    def __init__(self, mesh, nseg, v0, v1, disc=None):
        self.m, self.n, self.v0, self.v1 = mesh, nseg, v0, v1
        self.disc = disc
        self.rings = []
        self.arc = [0.0]

    def add(self, prof, flute=None):
        prev = None
        for (r, y) in prof:
            if prev is not None:
                self.arc.append(self.arc[-1] + math.hypot(r - prev[0], y - prev[1]))
            prev = (r, y)
        total = self.arc[-1] or 1.0
        for k, (r, y) in enumerate(prof):
            v = self.v0 + (self.v1 - self.v0) * (self.arc[k] / total)
            if r < 1e-9:                       # bod na ose = pol
                self.rings.append(("pole", self.m.v(0.0, y, 0.0), v))
                continue
            ids = []
            for si in range(self.n):
                ang = 2.0 * math.pi * si / self.n
                rr = r if flute is None else flute(r, y, ang)
                ids.append(self.m.v(rr * math.sin(ang), y, rr * math.cos(ang)))
            self.rings.append(("ring", ids, v))
        self._stitch()

    def _stitch(self):
        for a, b in zip(self.rings, self.rings[1:]):
            (ka, ia, va), (kb, ib, vb) = a, b
            if ka == "pole" or kb == "pole":
                pole, ring, vp, vr = (ia, ib, va, vb) if ka == "pole" else (ib, ia, vb, va)
                for si in range(self.n):
                    u0, u1 = si / self.n, (si + 1) / self.n
                    p, q = ring[si], ring[(si + 1) % self.n]
                    if self.disc:                  # vejir jako kotouc
                        cx, cy, rr = self.disc
                        cen = [cx, cy]
                        e0 = [cx + rr * math.sin(2 * math.pi * u0),
                              cy + rr * math.cos(2 * math.pi * u0)]
                        e1 = [cx + rr * math.sin(2 * math.pi * u1),
                              cy + rr * math.cos(2 * math.pi * u1)]
                    else:
                        cen = [(u0 + u1) / 2, vp]
                        e0, e1 = [u0, vr], [u1, vr]
                    if ka == "pole":
                        self.m.tri(pole, q, p, cen, e1, e0)
                    else:
                        self.m.tri(pole, p, q, cen, e0, e1)
                continue
            for si in range(self.n):
                u0, u1 = si / self.n, (si + 1) / self.n
                a0, a1 = ia[si], ia[(si + 1) % self.n]
                b0, b1 = ib[si], ib[(si + 1) % self.n]
                self.m.tri(a0, a1, b1, [u0, va], [u1, va], [u1, vb])
                self.m.tri(a0, b1, b0, [u0, va], [u1, vb], [u0, vb])


class Mesh:
    def __init__(self):
        self.pts, self.faces = [], []

    def v(self, x, y, z):
        self.pts.append([x, y, z])
        return len(self.pts) - 1

    def tri(self, a, b, c, ta, tb, tc):
        if a == b or b == c or a == c:
            return
        self.faces.append({"v": [a, b, c], "uv": [list(ta), list(tb), list(tc)], "m": 0})


def cap_flute(r, y, ang):
    if y < CAP_FLUTE_FROM:
        f = 1.0
    elif y > CAP_FLUTE_TO:
        f = 0.0
    else:
        f = 1.0 - (y - CAP_FLUTE_FROM) / (CAP_FLUTE_TO - CAP_FLUTE_FROM)
    return r - FLUTE_A * f * (1.0 + math.cos(FLUTES * ang)) / 2.0


# Kotouce vejiru: vyhrazeny pruh v = 0.855..1.0. Pas s etiketou (0..0.78)
# zustava presne jak byl, aby proti nemu malovana textura dal sedela, a pruh se
# vzal z pasu vicka (0.80..0.85). Kotouce jsou zamerne mensi, nez by odpovidalo
# jejich plose: dno, kopulka a ustí jsou nejmene videt, a nechat pas etikety
# nedotceny je cennejsi. Rozestupy drzi gutter 8 px pri listu 1024.
DISC_BASE = (0.085, 0.928, 0.060)    # vtlacene dno
DISC_DOME = (0.215, 0.928, 0.048)    # kopulka vicka
DISC_MOUTH = (0.315, 0.928, 0.028)   # ustí (pod vickem, ale at neni jehlicka)


def build():
    m = Mesh()
    Shell(m, NSEG, 0.0, 0.78, disc=DISC_BASE).add(BOTTLE)
    Shell(m, NCAP, 0.80, 0.85, disc=DISC_DOME).add(CAP, flute=cap_flute)
    # ustí uzavrit plochym kotoucem - pod vickem ho nikdo neuvidi, ale bez nej
    # neni telo uzavrene a bake by u --solid nemel co merit
    top = BOTTLE[-1]
    ctr = m.v(0.0, top[1], 0.0)
    ring = [m.v(top[0] * math.sin(2 * math.pi * s / NSEG), top[1],
                top[0] * math.cos(2 * math.pi * s / NSEG)) for s in range(NSEG)]
    cx, cy, rr = DISC_MOUTH
    for si in range(NSEG):
        a0, a1 = 2 * math.pi * si / NSEG, 2 * math.pi * (si + 1) / NSEG
        m.tri(ctr, ring[si], ring[(si + 1) % NSEG], [cx, cy],
              [cx + rr * math.sin(a0), cy + rr * math.cos(a0)],
              [cx + rr * math.sin(a1), cy + rr * math.cos(a1)])
    return {"flipX": True,
            "pts": [[round(-p[0], 6), round(p[1], 6), round(p[2], 6)] for p in m.pts],
            "faces": m.faces,
            "materials": [{"name": "zbytek", "path": TEX_PATH}]}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    mesh = build()
    json.dump(mesh, open(sys.argv[1], "w"), separators=(",", ":"))
    xs = [p[0] for p in mesh["pts"]]
    ys = [p[1] for p in mesh["pts"]]
    zs = [p[2] for p in mesh["pts"]]
    print("lahev: %d bodu, %d tri, bbox %.1f x %.1f x %.1f mm -> %s"
          % (len(mesh["pts"]), len(mesh["faces"]), (max(xs) - min(xs)) * 1000,
             (max(ys) - min(ys)) * 1000, (max(zs) - min(zs)) * 1000, sys.argv[1]))
    print("     telo prumer %.1f mm, vicko %.1f mm s %d vroubky, dno na y = %.1f mm"
          % (2 * 0.03165 * 1000, 2 * CAP_R * 1000, FLUTES, min(ys) * 1000))
    return 0


if __name__ == "__main__":
    sys.exit(main())
