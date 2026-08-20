#!/usr/bin/env python3
"""Drticka RAWR ve dvou dilech -> dva editor .json (dal `mlod_edit.py bakenew`).

Dva samostatne modely ve SPOLECNE souradne soustave:

    spodni dil   y  0 .. 36 mm   telo s mlecí komorou
    horni dil    y 33 .. 53 mm   viko, uz v zavrene pozici

Viko neni modelovane u pocatku, ale presne tam, kde sedi na tele - vcetne
lemu, ktery telo o 3 mm prekryva. Diky tomu staci v DayZ pripnout horni dil
jako attachment a drticka je zavrena, bez posunu v konfigu.

Aby to fungovalo, musi mit p3d autocenter=0 i na VISUAL LODu, ne jen na
geometry - jinak se model, ktery nesedi na pocatku, nechá pri zpracovani
prostred a viko skonci jinde. mlod_edit to od commitu f056408 pise na oba.

    py tools/make_grinder.py bottom.json top.json
    py mlod_edit.py bakenew bottom.json RPL_GrinderBody.p3d 0.09
    py mlod_edit.py bakenew top.json    RPL_GrinderLid.p3d  0.05
"""
from __future__ import annotations

import json
import math
import os
import sys

# --- atlas -----------------------------------------------------------------
# Bloky nalezene automaticky (obsah proti cernemu pozadi), polomery kotoucu
# stazene na 0.97, aby se nevzorkovalo pozadi u okraje.
TEX_PATH = r"RevivalPlus\gear\smokes\data\grinder_rawr_co.paa"

LID_TOP = ((0.2193, 0.2102), 0.1903)     # kotouc s logem RAWR (stred, polomer)
CHAMBER = ((0.6065, 0.1803), 0.1655)     # komora se zuby a dirami - do ni se kouka
FLOOR = ((0.6252, 0.5188), 0.1558)       # kotouc s dirami, radialni brouseni
DISH = ((0.6109, 0.8338), 0.1424)        # hladka miska - spodek tela
MESH = ((0.2584, 0.7847), 0.1663)        # sitko (zatim nepouzite)
KNURL_W = (0.062, 0.452, 0.419, 0.576)   # siroky pas, ryhovani vede po delce
KNURL_S = (0.782, 0.964, 0.857, 0.964)   # kratky pas (zatim nepouzity)
KNURL_S_DISC = ((0.873, 0.910), 0.050)   # kus hladkeho kovu na spodni plosku
METAL = (0.100, 0.420, 0.478, 0.516)     # hladky kov ze stredu pasu - vnitrni steny

# Pas se obtoci PRESNE JEDNOU. Pri obvodu 173 mm a pomeru pasu 2.4:1 by
# izotropni meritko chtelo 72 mm vysokou sten - drticka ma 19 mm, takze by se
# pas musel kolem obvodu ctyrikrat zopakovat a bylo to na modelu videt jako
# opakujici se vzor. Jedno obtoceni znamena, ze je ryhovani svisle stlacene,
# ale nic se neopakuje; tecky knurlingu jsou tak drobne, ze stlaceni nevadi,
# zato prstence vyjdou presne na horni a spodni hranu steny.

# --- rozmery ---------------------------------------------------------------
R = 0.0275               # m, polomer tela (prumer 55 mm)
BODY_H = 0.019           # m, vyska spodniho dilu
LID_H = 0.014            # m, vyska vika vcetne lemu
LID_LAP = 0.0025         # m, o kolik lem vika prekryva telo
LID_GAP = 0.00018        # m, vule mezi lemem a telem, at nekoliduji plochy
WALL = 0.002             # m, tloustka stěny - z ni vznikne horni ploska
FLOOR_AT = 0.004         # m, vyska dna mleci komory nad spodkem tela
CEIL_AT = 0.0035         # m, jak hluboko je strop vika pod jeho vrchem
NSEG = 32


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


def disc_uv(region, ang, frac):
    (cu, cv), rad = region
    return [cu + rad * frac * math.cos(ang), cv + rad * frac * math.sin(ang)]


def band_uv(region, seg, t, rep=1):
    """Pas dokola: seg jde po obvodu (rep-krat se zopakuje), t=0 dole .. 1 nahore."""
    u0, u1, v0, v1 = region
    f = (seg / NSEG * rep) % 1.0
    if seg == NSEG and abs(f) < 1e-9:
        f = 1.0
    return [u0 + (u1 - u0) * f, v1 + (v0 - v1) * t]


def ring(m, y, r):
    return [m.v(r * math.cos(2 * math.pi * i / NSEG), y,
                r * math.sin(2 * math.pi * i / NSEG)) for i in range(NSEG)]


def wall(m, lo, hi, region, y_lo, y_hi, out=True, rep=1):
    """Plast mezi dvema prstenci. out=True -> normaly ven."""
    for i in range(NSEG):
        j = (i + 1) % NSEG
        a, b = band_uv(region, i, 0.0, rep), band_uv(region, i + 1, 0.0, rep)
        c, d = band_uv(region, i, 1.0, rep), band_uv(region, i + 1, 1.0, rep)
        if out:
            m.tri(lo[i], hi[i], lo[j], a, c, b)
            m.tri(lo[j], hi[i], hi[j], b, c, d)
        else:
            m.tri(lo[i], lo[j], hi[i], a, b, c)
            m.tri(lo[j], hi[j], hi[i], b, d, c)


def cap(m, rng, y, region, up=True):
    """Vejir do stredu - podstava nebo dno."""
    c = m.v(0.0, y, 0.0)
    for i in range(NSEG):
        j = (i + 1) % NSEG
        a = 2 * math.pi * i / NSEG
        b = 2 * math.pi * (i + 1) / NSEG
        ua, ub = disc_uv(region, a, 1.0), disc_uv(region, b, 1.0)
        uc = disc_uv(region, 0.0, 0.0)
        if up:
            m.tri(rng[i], c, rng[j], ua, uc, ub)
        else:
            m.tri(rng[i], rng[j], c, ua, ub, uc)


def annulus(m, outer, inner, region_o, region_i, up=True):
    """Ploska mezi dvema prstenci ve stejne vysce (horni hrana steny)."""
    for i in range(NSEG):
        j = (i + 1) % NSEG
        a = 2 * math.pi * i / NSEG
        b = 2 * math.pi * (i + 1) / NSEG
        oa, ob = disc_uv(region_o, a, 1.0), disc_uv(region_o, b, 1.0)
        ia, ib = disc_uv(region_i, a, 0.90), disc_uv(region_i, b, 0.90)
        if up:
            m.tri(outer[i], inner[i], outer[j], oa, ia, ob)
            m.tri(outer[j], inner[i], inner[j], ob, ia, ib)
        else:
            m.tri(outer[i], outer[j], inner[i], oa, ob, ia)
            m.tri(outer[j], inner[j], inner[i], ob, ib, ia)


def build_body():
    m = Mesh()
    ri = R - WALL
    r0 = ring(m, 0.0, R)
    r2 = ring(m, BODY_H, R)
    wall(m, r0, r2, KNURL_W, 0.0, BODY_H)            # jeden pas, jedno obtoceni
    cap(m, r0, 0.0, DISH, up=False)                  # spodek zvenku
    # horni ploska steny
    top_in = ring(m, BODY_H, ri)
    annulus(m, r2, top_in, DISH, CHAMBER, up=True)
    # vnitrek: stena komory dolu ke dnu a dno se zuby a dirami
    flo_in = ring(m, FLOOR_AT, ri)
    wall(m, flo_in, top_in, METAL, FLOOR_AT, BODY_H, out=False)
    cap(m, flo_in, FLOOR_AT, CHAMBER, up=True)       # zuby + diry, do nich se kouka
    return m


def build_lid():
    m = Mesh()
    y0 = BODY_H - LID_LAP                            # lem zacina pod hranou tela
    y1 = BODY_H + LID_H - LID_LAP
    rl = R + LID_GAP + 0.0006                        # viko je o vlas siroci
    a0 = ring(m, y0, rl)
    a2 = ring(m, y1, rl)
    wall(m, a0, a2, KNURL_W, y0, y1)                 # jeden pas na cele vysce
    cap(m, a2, y1, LID_TOP, up=True)                 # logo RAWR
    # spodni ploska lemu a vnitrek vika: stena nahoru ke stropu se zuby
    ri = rl - WALL
    bot_in = ring(m, y0, ri)
    annulus(m, a0, bot_in, KNURL_S_DISC, CHAMBER, up=False)
    ceil_in = ring(m, y1 - CEIL_AT, ri)
    wall(m, bot_in, ceil_in, METAL, y0, y1 - CEIL_AT, out=False)
    cap(m, ceil_in, y1 - CEIL_AT, CHAMBER, up=False)  # zuby vika shora dolu
    return m


def dump(m, path, name):
    xs = [p[0] for p in m.pts]
    ys = [p[1] for p in m.pts]
    zs = [p[2] for p in m.pts]
    bad = [t for f in m.faces for t in f["uv"]
           if not (0.0 <= t[0] <= 1.0 and 0.0 <= t[1] <= 1.0)]
    if bad:
        print(f"STOP {name}: {len(bad)} UV mimo <0,1>")
        return 1
    json.dump({"flipX": True, "pts": m.pts, "faces": m.faces,
               "materials": [{"name": "zbytek", "path": TEX_PATH}]},
              open(path, "w"), separators=(",", ":"))
    print(f"{os.path.basename(path)}: {len(m.pts)} bodů, {len(m.faces)} trojúhelníků, "
          f"y {min(ys)*1000:.1f}..{max(ys)*1000:.1f} mm, "
          f"Ø {(max(xs)-min(xs))*1000:.1f} mm")
    return 0


def main():
    b = sys.argv[1] if len(sys.argv) > 1 else "grinder_body.json"
    t = sys.argv[2] if len(sys.argv) > 2 else "grinder_lid.json"
    rc = dump(build_body(), b, "spodní") or dump(build_lid(), t, "horní")
    print(f"spodní 0..{BODY_H*1000:.0f} mm, horní "
          f"{(BODY_H-LID_LAP)*1000:.0f}..{(BODY_H+LID_H-LID_LAP)*1000:.0f} mm "
          f"— lem překrývá tělo o {LID_LAP*1000:.0f} mm")
    return rc


if __name__ == "__main__":
    sys.exit(main())
