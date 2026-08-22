#!/usr/bin/env python3
"""Parametricke slepici vajicko -> editor .json (dal `mlod_edit.py bakenew`).

    py tools/make_egg.py egg.json [--poles=band]
    py mlod_edit.py bakenew egg.json RPL_Egg.p3d 0.058 --smooth=70 --solid
    py tools/uv_pack.py egg.json egg_uv.json --keep-uv    # jen sablona + kontroly

Rozmery jsou skutecne vejce velikosti M/L: 57 x 43.5 mm, 58 g. Nejsirsi misto
NENI v pulce - lezi na 43 % delky od tupeho konce, a prave tim vejce vypada
jako vejce a ne jako citron. Profil jsou proto dve rozdilne poloviny elipsoidu,
ktere se v nejsirsim miste potkaji s vodorovnou tecnou (dR/dz = 0 z obou stran),
takze prechod neni videt:

    R(t) = Rmax * (1 - u^2)^p,   u = (t - 0.43) / (0.43 nebo 0.57)

Exponent p je 0.48 na tupem konci (o kousek plnejsi nez elipsa) a 0.52 na
spicatem (o kousek stihlejsi) - cista elipsa (0.5) ma tupy konec prilis ostry.

Vejce lezi na boku, jak lezi na zemi: delka podel Z, y od 0 (dotyk podlozky)
do 43.5 mm. Zadna geometrie na skorapce navic - vsechny pihy a lesk patri
texture, skorapka je hladka plocha.

**Normaly**: bake MUSI byt s `--smooth`, jinak je vejce facetovane at ma
segmentu kolik chce (kazda faca by mela jednu normalu). `--solid` vynecha
interior shell - uzavrene teleso ho nepotrebuje a je to dvojnasobek trojuhelniku.

UV: generator vyrobi klasickou mapu sveta (u = uhel kolem osy, v = skutecna
delka po obrysu), ale **do hry se pouziva UV z `tools/uv_pack.py`**, protoze
mapa sveta ma u polu vadu, kterou nejde obejit: cepicka je vejir facet do
jednoho bodu a v mape sveta z nej je rada tenkych jehlicek u kraje listu. Do
tech se neda nic namalovat a hustota je tam rozhozena. LSCM z cepicky udela
kotouc s kolacovymi vyseky, takze:

    py tools/uv_pack.py egg.json egg_uv.json     # 4 plátky, 0.109 mm na texel
    py mlod_edit.py bakenew egg_uv.json RPL_Egg.p3d 0.058 --smooth=70 --solid

Mapa sveta navic hlasila vyssi prumernou hustotu, nez jaka realne byla - prave
ty jehlicky u polu zraly texely, ktere se pak pocitaly do prumeru.
"""
from __future__ import annotations

import json
import math
import sys

LEN = 0.057              # m delka
DIA = 0.0435             # m nejvetsi prumer
WIDE_AT = 0.43           # kde na delce je nejsirsi misto (od tupeho konce)
P_BLUNT = 0.48           # exponent tupe poloviny (0.5 = presna elipsa)
P_POINT = 0.52           # exponent spicate poloviny
NSEG = 28                # segmentu po obvodu
NRING = 22               # prstencu mezi poly (bez polu)
POLE_BAND = 0.12         # jak vysoky pruh listu se necha na kotouce cepicek
TEX_PATH = r"RevivalPlus\gear\food\data\egg_co.paa"


def radius(t):
    """Polomer v podilu delky t (0 = tupy konec, 1 = spicka)."""
    if t <= 0.0 or t >= 1.0:
        return 0.0
    if t < WIDE_AT:
        u, p = (t - WIDE_AT) / WIDE_AT, P_BLUNT
    else:
        u, p = (t - WIDE_AT) / (1.0 - WIDE_AT), P_POINT
    return (DIA / 2.0) * (1.0 - u * u) ** p


def build(pole_discs=True):
    """pole_discs: cepicky jako KOTOUCE ve vyhrazenem pruhu listu.

    Vejir facet do jednoho bodu se v mape sveta rozlozi na radu tenkych
    jehlicek u kraje listu - do tech se neda nic namalovat a hustota je tam
    rozhozena. Kotouc misto toho ma poly jako kolacove vyseky, tedy plochu,
    na kterou jde malovat. Pruh na kotouce se ubere z vysky listu, takze pas
    kolem dokola (kraslice) se o POLE_BAND svisle stlaci - `pole_discs=False`
    vrati puvodni mapu sveta pro textury malovane proti ni.
    """
    # prstence: t rozmistene tak, aby byly husteji tam, kde se profil rychle
    # meni (u polu) - jinak jsou poly hranate a bok zbytecne podrobny
    ts = [0.5 - 0.5 * math.cos(math.pi * (k + 1) / (NRING + 1)) for k in range(NRING)]

    # v = skutecna delka po obrysu, znormovana na <0,1>
    arc, prev = [0.0], (0.0, 0.0)
    for t in ts + [1.0]:
        cur = (t * LEN, radius(t))
        arc.append(arc[-1] + math.hypot(cur[0] - prev[0], cur[1] - prev[1]))
        prev = cur
    total = arc[-1]
    body = (1.0 - POLE_BAND) if pole_discs else 1.0
    vs = [body * a / total for a in arc]          # 0 = tupy pol, body = spicka

    pts = []
    top = len(pts); pts.append([0.0, DIA / 2.0, -LEN / 2.0])          # tupy pol
    for ri, t in enumerate(ts):
        r = radius(t)
        for si in range(NSEG):
            ang = 2.0 * math.pi * si / NSEG
            pts.append([r * math.sin(ang), DIA / 2.0 + r * math.cos(ang),
                        t * LEN - LEN / 2.0])
    bot = len(pts); pts.append([0.0, DIA / 2.0, LEN / 2.0])           # spicka

    def vid(ri, si):
        return 1 + ri * NSEG + (si % NSEG)

    faces = []

    def disc_uv(cx, cy, rad, ang):
        return [cx + rad * math.sin(ang), cy + rad * math.cos(ang)]

    # kotouce cepicek: stred v pruhu, polomer podle skutecne delky po povrchu,
    # aby hustota sedela na zbytek listu
    rad = min(POLE_BAND * 0.44, (vs[1] - vs[0]) if pole_discs else 0.02)
    c_top = (0.25, 1.0 - POLE_BAND / 2.0)
    c_bot = (0.72, 1.0 - POLE_BAND / 2.0)

    for si in range(NSEG):                            # cepicka u tupeho polu
        u0, u1 = si / NSEG, (si + 1) / NSEG
        a0, a1 = 2 * math.pi * u0, 2 * math.pi * u1
        if pole_discs:
            uv = [list(c_top), disc_uv(*c_top, rad, a1), disc_uv(*c_top, rad, a0)]
        else:
            uv = [[(u0 + u1) / 2, vs[0]], [u1, vs[1]], [u0, vs[1]]]
        faces.append({"v": [top, vid(0, si + 1), vid(0, si)], "uv": uv, "m": 0})
    for ri in range(NRING - 1):                       # bok
        for si in range(NSEG):
            u0, u1 = si / NSEG, (si + 1) / NSEG
            v0, v1 = vs[ri + 1], vs[ri + 2]
            a, b = vid(ri, si), vid(ri, si + 1)
            c, dd = vid(ri + 1, si + 1), vid(ri + 1, si)
            faces.append({"v": [a, b, c], "uv": [[u0, v0], [u1, v0], [u1, v1]], "m": 0})
            faces.append({"v": [a, c, dd], "uv": [[u0, v0], [u1, v1], [u0, v1]], "m": 0})
    for si in range(NSEG):                            # cepicka u spicky
        u0, u1 = si / NSEG, (si + 1) / NSEG
        a0, a1 = 2 * math.pi * u0, 2 * math.pi * u1
        if pole_discs:
            uv = [list(c_bot), disc_uv(*c_bot, rad, a0), disc_uv(*c_bot, rad, a1)]
        else:
            uv = [[(u0 + u1) / 2, vs[-1]], [u0, vs[-2]], [u1, vs[-2]]]
        faces.append({"v": [bot, vid(NRING - 1, si), vid(NRING - 1, si + 1)],
                      "uv": uv, "m": 0})

    return {"flipX": True,
            "pts": [[round(-p[0], 6), round(p[1], 6), round(p[2], 6)] for p in pts],
            "faces": faces,
            "materials": [{"name": "zbytek", "path": TEX_PATH}]}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    m = build("--poles=band" not in sys.argv)
    json.dump(m, open(sys.argv[1], "w"), separators=(",", ":"))
    ys = [p[1] for p in m["pts"]]
    zs = [p[2] for p in m["pts"]]
    xs = [p[0] for p in m["pts"]]
    print("vejce: %d bodu, %d tri, bbox %.1f x %.1f x %.1f mm -> %s"
          % (len(m["pts"]), len(m["faces"]),
             (max(xs) - min(xs)) * 1000, (max(ys) - min(ys)) * 1000,
             (max(zs) - min(zs)) * 1000, sys.argv[1]))
    print("     nejsirsi misto v %.0f %% delky od tupeho konce, spodek na y = %.3f mm"
          % (WIDE_AT * 100, min(ys) * 1000))
    return 0


if __name__ == "__main__":
    sys.exit(main())
