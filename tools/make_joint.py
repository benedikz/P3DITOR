#!/usr/bin/env python3
"""Parametricky joint -> editor .json (dal `mlod_edit.py bakenew`).

Rozmery jsou prevzate z joint3.json, aby to byl porad ten samy predmet:
delka 92 mm, polomer 3.84 mm u huby a 5.05 mm u tipu (kornout).

Proc znovu a ne zaplata: joint3.json je sochany, ne soustruzeny - prstence maji
rozhozene y (85.550, 85.560, 85.570, 85.580 v jednom kruhu), takze neni na co
novy tip navazat. Krome toho v souboru lezi 84 bodu, ktere zadna faca nepouziva,
a nafukuji bbox z 10 mm na 68 mm v X.

Co bylo spatne na tipu: byla to kulata cepicka pres poslednich 5 mm, ktera se
cte jako spicka tuzky. Skutecny zamotany tip se sbira dlouho (tady 14 mm), ma
zahyby, ktere se STOCUJI (proto TWIST) a prohlubuji ke hrotu, a konci nakrivo
utahnutym uzlem, ne bodem na ose.

Mapovani papiru: atlas ma pruh linkovaneho papiru a radialni vejir prehybu.
Pruh se obtoci PRESNE JEDNOU kolem obvodu, takze sev je videt jako hrana papiru
- a z toho vychazi meritko 271 mm na jednotku UV, tedy rozestup linek ~5.7 mm.
Podel delky se pouzije stejne meritko, aby papir nebyl roztazeny; presne to
delalo z puvodniho modelu svisle smouhy. Sev jde mirne sroubovite, jak to u
rucniho balení vyjde. Vejir se mapuje polarne: jeho stred lezi na hrotu, takze
prehyby na textuře miri presne tam, kam se skutecne sbihaji zahyby geometrie.

    py tools/make_joint.py out.json
    py mlod_edit.py bakenew out.json RPL_Joint.p3d 0.003
"""
from __future__ import annotations

import json
import math
import os
import sys

# --- atlas (overeno vyrezem z joint_co.png) ------------------------------
PAPER = (0.035, 0.965, 0.578, 0.695)     # dlouhy linkovany pruh
FAN_C = (0.755, 0.270)                   # stred radialniho vejire prehybu
FAN_R = 0.200                            # pouzitelny polomer vejire v UV
HERB = (0.326, 0.533, 0.791, 0.900)      # placka nadrcene travy
TEX_PATH = r"RevivalPlus\gear\smokes\data\joint_co.paa"

MM_PER_UV = 271.0        # z jednoho obtoceni pruhu kolem obvodu

# --- rozmery (z joint3.json) --------------------------------------------
LEN = 0.092              # m celkova delka
R_MOUTH = 0.00384        # m polomer u huby
R_TIP = 0.00505          # m polomer tam, kde zacina sbirani
TIP_AT = 0.878           # kde na delce zacina zamotany tip (0..1)
NSEG = 16                # segmentu po obvodu
NBAR = 9                 # prstencu na barelu
NPLEAT = 8               # zahybu na tipu
NTIP = 11                # prstencu na tipu
TWIST = 1.7              # rad, o kolik se zahyby stoci od zakladny k hrotu
PLEAT_MM = 0.42          # mm, ABSOLUTNI hloubka zahybu v zaskrceni
LEAN = 0.0032            # m, jak moc ocasek uhne z osy
FLAT = 0.78              # zplosteni ocasku (papir se utahne do placky)

# Profil zamotani: rameno, ostre zaskrceni, pak tenky ocasek. Hladky kuzel
# (jedina mocninna funkce) vypada jako orezana tuzka - proto tabulka.
TIP_PROFILE = [(0.00, 1.00), (0.12, 0.95), (0.24, 0.68), (0.36, 0.40),
               (0.48, 0.26), (0.62, 0.21), (0.78, 0.18), (1.00, 0.15)]
# kde jsou zahyby nejhlubsi (kolem zaskrceni) a jak vyhasnou po ocasku
PLEAT_SHAPE = [(0.00, 0.05), (0.15, 0.55), (0.30, 1.00), (0.45, 0.85),
               (0.60, 0.55), (0.80, 0.30), (1.00, 0.18)]
SEAM_SKEW = 0.35         # o kolik se sev sroubovite stoci po delce (v otackach)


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


PAPER_U0 = 0.115         # cervena linka lezi u leveho kraje pruhu - zacneme az za ni


def paper_uv(s_mm, arc_mm):
    """Papir: po delce s_mm, po obvodu arc_mm -> UV v pruhu, izotropne."""
    u0, u1, v0, v1 = PAPER
    u0 = max(u0, PAPER_U0)
    u = u0 + (s_mm / MM_PER_UV)
    v = v0 + (arc_mm / MM_PER_UV)
    # obvod se vejde presne do vysky pruhu; delka se nikdy nedostane za jeho konec
    return [min(u, u1), v0 + (v - v0) % (v1 - v0)]


def fan_uv(ang, frac):
    """Vejir polarne: frac=0 na hrotu, 1 na zakladne sbirani."""
    r = FAN_R * frac
    return [FAN_C[0] + r * math.cos(ang), FAN_C[1] + r * math.sin(ang)]


def curve(tbl, t):
    for k in range(len(tbl) - 1):
        t0, v0 = tbl[k]
        t1, v1 = tbl[k + 1]
        if t0 <= t <= t1:
            f = (t - t0) / (t1 - t0)
            f = f * f * (3 - 2 * f)          # smoothstep, at profil nema hrany
            return v0 + (v1 - v0) * f
    return tbl[-1][1]


def build():
    m = Mesh()
    circ_mm = 2 * math.pi * R_TIP * 1000.0        # obvod, na ktery se pas obtoci

    def ring(y, r, ang0=0.0, amp_mm=0.0, lean=0.0, flat=1.0):
        out = []
        for i in range(NSEG):
            a = 2 * math.pi * i / NSEG + ang0
            rr = r + amp_mm * 0.001 * math.cos(NPLEAT * a)
            rr = max(rr, 0.00015)
            out.append(m.v(rr * math.cos(a) + lean, y, rr * math.sin(a) * flat))
        return out

    # --- barel -----------------------------------------------------------
    bar = []
    for k in range(NBAR + 1):
        t = k / NBAR
        y = t * TIP_AT * LEN
        r = R_MOUTH + (R_TIP - R_MOUTH) * t
        bar.append((ring(y, r), y, r))

    def wrap(seg_i, y_mm, turn):
        """UV bodu na plasti: delka podel osy, obvod dokola, sev sroubovite."""
        arc = (seg_i / NSEG + turn) * circ_mm
        return paper_uv(y_mm, arc)

    for k in range(NBAR):
        lo, ylo, _ = bar[k]
        hi, yhi, _ = bar[k + 1]
        tlo = SEAM_SKEW * (ylo / LEN)
        thi = SEAM_SKEW * (yhi / LEN)
        for i in range(NSEG):
            j = (i + 1) % NSEG
            a = wrap(i, ylo * 1000, tlo)
            b = wrap(i + 1, ylo * 1000, tlo)
            c = wrap(i, yhi * 1000, thi)
            d = wrap(i + 1, yhi * 1000, thi)
            m.tri(lo[i], hi[i], lo[j], a, c, b)
            m.tri(lo[j], hi[i], hi[j], b, c, d)

    # --- zamotany tip ----------------------------------------------------
    y0 = TIP_AT * LEN
    tip_len = LEN - y0
    rings, meta = [bar[-1][0]], [(0.0, 0.0)]
    for k in range(1, NTIP + 1):
        t = k / NTIP
        r = R_TIP * curve(TIP_PROFILE, t)
        amp = PLEAT_MM * curve(PLEAT_SHAPE, t)
        ang = TWIST * t * t                    # stoci se hlavne az v ocasku
        lean = LEAN * t * t
        flat = 1.0 - (1.0 - FLAT) * t
        rings.append(ring(y0 + tip_len * t, r, ang, amp, lean, flat))
        meta.append((ang, t))

    for k in range(NTIP):
        lo, hi = rings[k], rings[k + 1]
        (a0, t0), (a1, t1) = meta[k], meta[k + 1]
        for i in range(NSEG):
            j = (i + 1) % NSEG
            th_lo = 2 * math.pi * i / NSEG + a0
            th_lo2 = 2 * math.pi * (i + 1) / NSEG + a0
            th_hi = 2 * math.pi * i / NSEG + a1
            th_hi2 = 2 * math.pi * (i + 1) / NSEG + a1
            A = fan_uv(th_lo, 1.0 - t0)
            B = fan_uv(th_lo2, 1.0 - t0)
            C = fan_uv(th_hi, 1.0 - t1)
            D = fan_uv(th_hi2, 1.0 - t1)
            m.tri(lo[i], hi[i], lo[j], A, C, B)
            m.tri(lo[j], hi[i], hi[j], B, C, D)

    # uzel na konci: male vejirek do jednoho bodu mimo osu, at to neni spicka
    top = rings[-1]
    kx = LEAN + 0.0005
    knot = m.v(kx, LEN + 0.0007, 0.0004)
    for i in range(NSEG):
        j = (i + 1) % NSEG
        th = 2 * math.pi * i / NSEG + TWIST
        th2 = 2 * math.pi * (i + 1) / NSEG + TWIST
        m.tri(top[i], knot, top[j], fan_uv(th, 0.06), fan_uv(0, 0.0), fan_uv(th2, 0.06))

    # --- huba: nadrcena trava zapustena dovnitr --------------------------
    mouth = bar[0][0]
    inner = []
    for i in range(NSEG):
        a = 2 * math.pi * i / NSEG
        r = R_MOUTH * 0.72
        inner.append(m.v(r * math.cos(a), 0.0009, r * math.sin(a)))
    hu0, hu1, hv0, hv1 = HERB
    hc = ((hu0 + hu1) / 2, (hv0 + hv1) / 2)
    hr = (min(hu1 - hu0, hv1 - hv0) / 2) * 0.92

    def herb(a, f):
        return [hc[0] + hr * f * math.cos(a), hc[1] + hr * f * math.sin(a)]

    for i in range(NSEG):
        j = (i + 1) % NSEG
        a, b = 2 * math.pi * i / NSEG, 2 * math.pi * (i + 1) / NSEG
        # papirova hrana huby
        m.tri(mouth[i], inner[i], mouth[j],
              paper_uv(0, i / NSEG * circ_mm), herb(a, 1.0),
              paper_uv(0, (i + 1) / NSEG * circ_mm))
        m.tri(mouth[j], inner[i], inner[j],
              paper_uv(0, (i + 1) / NSEG * circ_mm), herb(a, 1.0), herb(b, 1.0))
    ctr = m.v(0.0, 0.0011, 0.0)
    for i in range(NSEG):
        j = (i + 1) % NSEG
        a, b = 2 * math.pi * i / NSEG, 2 * math.pi * (i + 1) / NSEG
        m.tri(inner[i], ctr, inner[j], herb(a, 1.0), herb(0, 0.0), herb(b, 1.0))
    return m


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "joint.json"
    m = build()
    xs = [p[0] for p in m.pts]
    ys = [p[1] for p in m.pts]
    zs = [p[2] for p in m.pts]
    bad = [t for f in m.faces for t in f["uv"]
           if not (0.0 <= t[0] <= 1.0 and 0.0 <= t[1] <= 1.0)]
    if bad:
        print(f"STOP: {len(bad)} UV mimo <0,1>")
        return 1
    json.dump({"flipX": True, "pts": m.pts, "faces": m.faces,
               "materials": [{"name": "zbytek", "path": TEX_PATH}]},
              open(out, "w"), separators=(",", ":"))
    print(f"{os.path.basename(out)}: {len(m.pts)} bodů, {len(m.faces)} trojúhelníků, "
          f"bbox {(max(xs)-min(xs))*1000:.1f} x {(max(ys)-min(ys))*1000:.1f} x "
          f"{(max(zs)-min(zs))*1000:.1f} mm")
    print(f"papír: {MM_PER_UV:.0f} mm na UV, obvod {2*math.pi*R_TIP*1000:.1f} mm "
          f"= jedno obtočení pruhu")
    return 0


if __name__ == "__main__":
    sys.exit(main())
