#!/usr/bin/env python3
r"""Model trezoru DZP_Safe pro DAYZEROPlus.

Vysoky kancelarsky trezor, pomer vysky k sirce 6:4, s dvirky na pantu, ktera
se daji otevrit (selekce "doors", osa "ax_doors" v memory LODu).

Pravidla, ktera tenhle generator drzi:

  * Zadne dve casti se neprotinaji. Co na necem stoji, stoji na tom plochou a
    nema zadni podstavu; co na sebe navazuje, sdili vrcholy. Proto ma venec
    kola osmiuhelnikovy profil: jeho vnitrni stena je valec, takze na ni
    paprsky dosednou presne, misto aby se do kulateho torusu zarezaly.
  * UV se nedela projekci podle osy, ale rozvinutim kazde facy do jeji vlastni
    roviny. Delky se tim zachovavaji, takze hustota texelu je vsude stejna,
    at faca lezi jakkoli (zkosene hrany, valcove plaste, paprsky).

    py tools/make_safe.py <out.json>
"""
from __future__ import annotations

import json
import math
import sys

TEX_SHEET = r"DAYZEROPlus\gear\stashes\data\safe_co.paa"
TEX_PRINT = r"DAYZEROPlus\gear\stashes\data\safe_dial_co.paa"
TEX_STEEL = r"DAYZEROPlus\gear\stashes\data\safe_steel_co.paa"

TILE = 0.26              # m na jedno obtoceni UV plechu
WELD = 35.0              # stupne: pres ostrejsi hranu se UV uz nesesiva
NSEG = 24                # segmentu na obvod valcu

W = 0.48                 # sirka
H = 0.72                 # vyska, 6:4 k sirce
D = 0.46                 # hloubka
CHAMF = 0.020            # zkoseni svislych hran
BASE_H = 0.032           # sokl: spodni lem
BASE_IN = 0.013          # o kolik je sokl uzsi

FRAME = 0.046            # ram kolem dvirek
RECESS = 0.018           # hloubka zapusteni dvirek
GAP = 0.004              # vule mezi dvirky a ramem
DOOR_T = 0.014           # tloustka dvirek

DIAL_R = 0.052           # ciselnik: vnejsi prstenec
DIAL_OUT = 0.010
FACE_R = 0.043           # kotouc s cisly
FACE_OUT = 0.013
HUB_R = 0.015            # knoflik uprostred
HUB_OUT = 0.016
KEY_R = 0.014            # klicova vlozka
KEY_OUT = 0.008

WHEEL_R = 0.082          # stredni polomer vence
WHEEL_T = 0.013          # polomer profilu vence
SPOKE_W = 0.017          # sirka paprsku
SPOKE_T = 0.011          # tloustka paprsku
STEM_R = 0.021           # cep kola
STEM_OUT = 0.026
NAVE_R = 0.030           # naboj kola
NAVE_OUT = 0.014

HINGE_R = 0.016          # pant
HINGE_H = 0.062
ARM_T = 0.009

WALL = 0.062             # tloustka pancire: kolik zbyva za vnitrnim prostorem
SHELF_T = 0.012          # police uvnitr

PLATE_W = 0.084          # stitek nad dvirky
PLATE_H = 0.024
PLATE_OUT = 0.004


class Mesh:
    """Body a trojuhelniky. UV se dopocita az nakonec, z geometrie."""

    def __init__(self):
        self.pts = []
        self.faces = []
        self.marks = {}
        self._at = {}

    def v(self, x, y, z):
        key = (round(x, 6), round(y, 6), round(z, 6))
        if key in self._at:
            return self._at[key]
        self._at[key] = len(self.pts)
        self.pts.append([key[0], key[1], key[2]])
        return self._at[key]

    def tri(self, a, b, c, mat=0):
        if a == b or b == c or a == c:
            return
        self.faces.append({"v": [a, b, c], "m": mat})

    def quad(self, a, b, c, d, mat=0):
        self.tri(a, b, c, mat)
        self.tri(a, c, d, mat)

    def mark(self, name):
        self.marks.setdefault(name, []).append([len(self.faces), None])

    def unmark(self, name):
        self.marks[name][-1][1] = len(self.faces)

    def faces_of(self, name):
        out = []
        for lo, hi in self.marks.get(name, []):
            out += list(range(lo, len(self.faces) if hi is None else hi))
        return out


# ------------------------------------------------------------------ primitivy

def ring(m, cx, cy, z, r, seg=NSEG, turn_by=0.0):
    """Kruh bodu v rovine XY ve vysce z, proti smeru hodinovych rucicek."""
    out = []
    for i in range(seg):
        a = turn_by + 2 * math.pi * i / seg
        out.append(m.v(cx + r * math.cos(a), cy + r * math.sin(a), z))
    return out


def tube(m, lo, hi, mat=0):
    """Plast mezi dvema stejne velkymi kruhy."""
    n = len(lo)
    for i in range(n):
        j = (i + 1) % n
        m.quad(lo[i], lo[j], hi[j], hi[i], mat)


def cap(m, idx, cx, cy, z, front, mat=0):
    """Vicko kruhu: vejir ze stredu."""
    c = m.v(cx, cy, z)
    n = len(idx)
    for i in range(n):
        j = (i + 1) % n
        if front:
            m.tri(c, idx[i], idx[j], mat)
        else:
            m.tri(c, idx[j], idx[i], mat)


def annulus(m, inner, outer, front, mat=0):
    """Mezikruzi mezi dvema kruhy o stejnem poctu bodu."""
    n = len(inner)
    for i in range(n):
        j = (i + 1) % n
        if front:
            m.quad(inner[i], outer[i], outer[j], inner[j], mat)
        else:
            m.quad(inner[i], inner[j], outer[j], outer[i], mat)


def stand(m, cx, cy, z0, z1, r, seg=NSEG, mat=0):
    """Valec, ktery na necem stoji: plast a predni vicko, zadni ne."""
    lo = ring(m, cx, cy, z0, r, seg)
    hi = ring(m, cx, cy, z1, r, seg)
    tube(m, lo, hi, mat)
    cap(m, hi, cx, cy, z1, True, mat)
    return lo, hi


def plan(w, d, chamf):
    """Pudorys se zkosenymi rohy. Prvni hrana (index 0) je celo."""
    x, z = w / 2.0, d / 2.0
    c = chamf
    return [(-x + c, z), (x - c, z), (x, z - c), (x, -z + c),
            (x - c, -z), (-x + c, -z), (-x, -z + c), (-x, z - c)]


def wall(m, shape, y0, y1, skip=(), mat=0):
    """Svisly plast podle pudorysu; hrany v skip se vynechaji."""
    n = len(shape)
    for i in range(n):
        if i in skip:
            continue
        j = (i + 1) % n
        a = m.v(shape[i][0], y0, shape[i][1])
        b = m.v(shape[j][0], y0, shape[j][1])
        c = m.v(shape[j][0], y1, shape[j][1])
        d = m.v(shape[i][0], y1, shape[i][1])
        m.quad(a, b, c, d, mat)


def deck(m, shape, y, up, mat=0):
    """Vodorovne viko nebo dno podle pudorysu."""
    cx = sum(p[0] for p in shape) / len(shape)
    cz = sum(p[1] for p in shape) / len(shape)
    c = m.v(cx, y, cz)
    n = len(shape)
    for i in range(n):
        j = (i + 1) % n
        a = m.v(shape[i][0], y, shape[i][1])
        b = m.v(shape[j][0], y, shape[j][1])
        if up:
            m.tri(c, a, b, mat)
        else:
            m.tri(c, b, a, mat)


def slab(m, x0, x1, y0, y1, z0, z1, mat=0, skip=()):
    """Kvadr; v skip jsou jmena sten, ktere se nekresli."""
    p = {}
    for sx, x in (("0", x0), ("1", x1)):
        for sy, y in (("0", y0), ("1", y1)):
            for sz, z in (("0", z0), ("1", z1)):
                p[sx + sy + sz] = m.v(x, y, z)
    sides = {
        "front": ("001", "101", "111", "011"),
        "back": ("100", "000", "010", "110"),
        "left": ("000", "001", "011", "010"),
        "right": ("101", "100", "110", "111"),
        "top": ("011", "111", "110", "010"),
        "bottom": ("000", "100", "101", "001"),
    }
    for name, keys in sides.items():
        if name in skip:
            continue
        m.quad(*[p[k] for k in keys], mat=mat)


# -------------------------------------------------------------------- korpus

def hole():
    """Otvor pro dvirka v cele: x0, x1, y0, y1."""
    x = W / 2.0 - CHAMF - FRAME
    return -x, x, BASE_H + FRAME, H - FRAME


def body(m):
    """Telo trezoru: sokl, plast, viko a celo s otvorem pro dvirka."""
    m.mark("body")
    top = plan(W, D, CHAMF)
    foot = plan(W - 2 * BASE_IN, D - 2 * BASE_IN, CHAMF)

    deck(m, foot, 0.0, False)
    wall(m, foot, 0.0, BASE_H)
    n = len(top)
    for i in range(n):                      # prechod ze soklu na plne telo
        j = (i + 1) % n
        a = m.v(foot[i][0], BASE_H, foot[i][1])
        b = m.v(foot[j][0], BASE_H, foot[j][1])
        c = m.v(top[j][0], BASE_H, top[j][1])
        d = m.v(top[i][0], BASE_H, top[i][1])
        m.quad(a, b, c, d)
    wall(m, top, BASE_H, H, skip=(0,))
    deck(m, top, H, True)

    face(m, top)
    m.unmark("body")


def face(m, top):
    """Celo: ram kolem otvoru, steny otvoru a jeho dno."""
    z = D / 2.0
    zi = z - RECESS
    x0, x1, y0, y1 = hole()
    lx, rx = top[0][0], top[1][0]

    m.quad(m.v(lx, BASE_H, z), m.v(rx, BASE_H, z), m.v(rx, y0, z), m.v(lx, y0, z))
    m.quad(m.v(lx, y1, z), m.v(rx, y1, z), m.v(rx, H, z), m.v(lx, H, z))
    m.quad(m.v(lx, y0, z), m.v(x0, y0, z), m.v(x0, y1, z), m.v(lx, y1, z))
    m.quad(m.v(x1, y0, z), m.v(rx, y0, z), m.v(rx, y1, z), m.v(x1, y1, z))

    m.quad(m.v(x0, y0, z), m.v(x1, y0, z), m.v(x1, y0, zi), m.v(x0, y0, zi))
    m.quad(m.v(x1, y1, z), m.v(x0, y1, z), m.v(x0, y1, zi), m.v(x1, y1, zi))
    m.quad(m.v(x0, y1, z), m.v(x0, y0, z), m.v(x0, y0, zi), m.v(x0, y1, zi))
    m.quad(m.v(x1, y0, z), m.v(x1, y1, z), m.v(x1, y1, zi), m.v(x1, y0, zi))
    cavity(m, x0, x1, y0, y1, zi)

    plate(m, z, y1)


def cavity(m, x0, x1, y0, y1, zi):
    """Vnitrni prostor: steny navazuji primo na steny otvoru, normaly dovnitr."""
    zb = -D / 2.0 + WALL
    m.quad(m.v(x0, y0, zi), m.v(x0, y0, zb), m.v(x0, y1, zb), m.v(x0, y1, zi))
    m.quad(m.v(x1, y1, zi), m.v(x1, y1, zb), m.v(x1, y0, zb), m.v(x1, y0, zi))
    m.quad(m.v(x0, y0, zi), m.v(x1, y0, zi), m.v(x1, y0, zb), m.v(x0, y0, zb))
    m.quad(m.v(x0, y1, zb), m.v(x1, y1, zb), m.v(x1, y1, zi), m.v(x0, y1, zi))
    m.quad(m.v(x0, y0, zb), m.v(x1, y0, zb), m.v(x1, y1, zb), m.v(x0, y1, zb))
    shelf(m, x0, x1, y0, y1, zi, zb)


def shelf(m, x0, x1, y0, y1, zi, zb):
    """Jedna police v polovine vysky, zapustena do bocnich sten."""
    y = (y0 + y1) / 2.0
    slab(m, x0, x1, y - SHELF_T / 2, y + SHELF_T / 2, zb, zi,
         skip=("left", "right"))


def plate(m, z, y1):
    """Stitek na ramu nad dvirky."""
    y = (y1 + H) / 2.0
    m.mark("plate")
    slab(m, -PLATE_W / 2, PLATE_W / 2, y - PLATE_H / 2, y + PLATE_H / 2,
         z, z + PLATE_OUT, mat=1, skip=("back",))
    m.unmark("plate")


# -------------------------------------------------------------------- dvirka

def door_box():
    """Obrys dvirek: x0, x1, y0, y1, z zadni, z celni."""
    x0, x1, y0, y1 = hole()
    zi = D / 2.0 - RECESS
    return x0 + GAP, x1 - GAP, y0 + GAP, y1 - GAP, zi + GAP, zi + GAP + DOOR_T


def doors(m):
    """Deska dvirek a vse, co na ni sedi."""
    x0, x1, y0, y1, z0, z1 = door_box()
    cy = (y0 + y1) / 2.0
    m.mark("doors")
    slab(m, x0, x1, y0, y1, z0, z1)

    dial_x = x0 + 0.090
    wheel_x = x1 - 0.100
    dial(m, dial_x, cy + 0.090, z1)
    keyhole(m, dial_x, cy - 0.060, z1)
    wheel(m, wheel_x, cy, z1)
    hinge_arms(m, x0, cy, z0, z1)
    m.unmark("doors")


def dial(m, cx, cy, zf):
    """Ciselnik: prstenec, kotouc s cisly, knoflik a ukazatel nad nim."""
    m.mark("steel")
    stand(m, cx, cy, zf, zf + DIAL_OUT, DIAL_R)
    z1 = zf + DIAL_OUT
    lo = ring(m, cx, cy, z1, FACE_R)
    hi = ring(m, cx, cy, z1 + FACE_OUT, FACE_R)
    tube(m, lo, hi)
    m.mark("print")
    cap(m, hi, cx, cy, z1 + FACE_OUT, True, mat=1)
    m.unmark("print")
    z2 = z1 + FACE_OUT
    stand(m, cx, cy, z2, z2 + HUB_OUT, HUB_R)
    wedge(m, cx, cy + DIAL_R + 0.014, zf, zf + 0.008)
    m.unmark("steel")


def wedge(m, cx, y, z0, z1):
    """Trojuhelnikovy ukazatel mirici dolu.

    Hrot lezi v XY a vytahuje se po Z, ale jeho body jdou po smeru hodinovych
    rucicek pri pohledu z +Z, takze vinuti musi jit opacne nez u ostatnich
    hranolu, jinak je ukazatel ve hre neviditelny.
    """
    half, drop = 0.010, 0.016
    top = [m.v(cx - half, y, z1), m.v(cx + half, y, z1), m.v(cx, y - drop, z1)]
    bot = [m.v(cx - half, y, z0), m.v(cx + half, y, z0), m.v(cx, y - drop, z0)]
    m.tri(top[0], top[2], top[1])
    for i in range(3):
        j = (i + 1) % 3
        m.quad(bot[i], top[i], top[j], bot[j])


def keyhole(m, cx, cy, zf):
    """Klicova vlozka: valec s drazkou."""
    m.mark("steel")
    stand(m, cx, cy, zf, zf + KEY_OUT, KEY_R, seg=16)
    z = zf + KEY_OUT
    slab(m, cx - 0.0025, cx + 0.0025, cy - 0.008, cy + 0.008, z, z + 0.0015,
         skip=("back",))
    m.unmark("steel")


def wheel(m, cx, cy, zf):
    """Kolo: cep, naboj, tri paprsky a venec s osmiuhelnikovym profilem."""
    m.mark("steel")
    stand(m, cx, cy, zf, zf + STEM_OUT, STEM_R, seg=16)
    z = zf + STEM_OUT
    small = ring(m, cx, cy, z, STEM_R, 16)
    big = ring(m, cx, cy, z, NAVE_R, 16)
    annulus(m, small, big, True)
    nave_hi = ring(m, cx, cy, z + NAVE_OUT, NAVE_R, 16)
    tube(m, big, nave_hi)
    cap(m, nave_hi, cx, cy, z + NAVE_OUT, True)

    zc = z + NAVE_OUT / 2.0
    rim(m, cx, cy, zc)
    for k in range(3):
        spoke(m, cx, cy, zc, math.pi / 2 + 2 * math.pi * k / 3)
    m.unmark("steel")


def rim(m, cx, cy, zc):
    """Venec: profil je osmiuhelnik, takze vnitrni stena je valec."""
    cols = []
    for i in range(8):
        a = 2 * math.pi * (i + 0.5) / 8
        cols.append(ring(m, cx, cy, zc + WHEEL_T * math.sin(a),
                         WHEEL_R + WHEEL_T * math.cos(a), NSEG))
    for i in range(len(cols)):
        tube(m, cols[i], cols[(i + 1) % len(cols)])


def rim_inner_r():
    """Polomer valcove vnitrni steny vence."""
    return WHEEL_R - WHEEL_T * math.cos(math.pi / 8)


def spoke(m, cx, cy, zc, ang):
    """Paprsek: hranol mezi plastem naboje a vnitrni stenou vence."""
    ca, sa = math.cos(ang), math.sin(ang)
    px, py = -sa, ca
    hw, ht = SPOKE_W / 2.0, SPOKE_T / 2.0
    corner = {}
    for ri, r in ((0, NAVE_R), (1, rim_inner_r())):
        for zi, dz in ((0, -ht), (1, ht)):
            for si, s in ((0, -hw), (1, hw)):
                corner[(ri, zi, si)] = m.v(cx + ca * r + px * s,
                                           cy + sa * r + py * s, zc + dz)
    c = corner
    m.quad(c[(0, 0, 0)], c[(0, 0, 1)], c[(1, 0, 1)], c[(1, 0, 0)])
    m.quad(c[(0, 1, 1)], c[(0, 1, 0)], c[(1, 1, 0)], c[(1, 1, 1)])
    m.quad(c[(0, 0, 1)], c[(0, 1, 1)], c[(1, 1, 1)], c[(1, 0, 1)])
    m.quad(c[(0, 1, 0)], c[(0, 0, 0)], c[(1, 0, 0)], c[(1, 1, 0)])


def hinge_axis():
    """Osa pantu: lezi mimo obrys dvirek, aby pri otevirani nic neklipalo."""
    x0, _x1, _y0, _y1 = hole()
    _a, _b, y0, y1, z0, z1 = door_box()
    return x0 + GAP - HINGE_R - 0.006, (z0 + z1) / 2.0, (y0 + y1) / 2.0


def hinge_arms(m, x0, cy, z0, z1):
    """Ramena pantu: z boku dvirek ven k ose."""
    m.mark("steel")
    ax, az, _cy = hinge_axis()
    for dy in (-1, 1):
        y = cy + dy * HINGE_H * 1.4
        slab(m, ax, x0, y - ARM_T, y + ARM_T, az - ARM_T, az + ARM_T,
             skip=("right",))
    m.unmark("steel")


def hinges(m):
    """Cepy pantu: patri telu, dvirka se kolem nich otaceji."""
    ax, az, cy = hinge_axis()
    m.mark("body")
    m.mark("steel")
    for dy in (-1, 1):
        y = cy + dy * HINGE_H * 1.4
        pin(m, ax, az, y - HINGE_H / 2, y + HINGE_H / 2)
    m.unmark("steel")
    m.unmark("body")


def pin(m, ax, az, y0, y1):
    """Svisly cep pantu.

    Kruh lezi v XZ a vytahuje se po Y, kdezto stand()/tube() maji kruh v XY a
    vytahuji po Z. Prohozeni dvou os obraci orientaci, takze vinuti tady musi
    jit opacne nez u ostatnich valcu, jinak je cep ve hre neviditelny.
    """
    lo, hi = [], []
    for y, out in ((y0, lo), (y1, hi)):
        for i in range(16):
            a = 2 * math.pi * i / 16
            out.append(m.v(ax + HINGE_R * math.cos(a), y, az + HINGE_R * math.sin(a)))
    n = len(lo)
    for i in range(n):
        j = (i + 1) % n
        m.quad(lo[i], hi[i], hi[j], lo[j])
    c0 = m.v(ax, y0, az)
    c1 = m.v(ax, y1, az)
    for i in range(n):
        j = (i + 1) % n
        m.tri(c0, lo[i], lo[j])
        m.tri(c1, hi[j], hi[i])


# ------------------------------------------------------------------------ UV

def sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]]


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def length(a):
    return math.sqrt(dot(a, a))


def unwrap_uv(m):
    """Rozvinuti site do roviny: delky zustavaji, hustota texelu je vsude stejna.

    Kazda faca se nejdriv rozvine sama do sebe (izometricky), pak se po sousedech
    prochazi do sirky a kazda dalsi se posune a otoci tak, aby jeji spolecna hrana
    padla presne na uz hotovou. Posun a otoceni delky nemeni, takze hustota drzi
    a vzor pritom pres hrany navazuje; rez vznikne jen tam, kam prochazeni nedosahne
    (zakrivene plochy se do roviny jinak nerozvinou).
    """
    local, normals = [], []
    for f in m.faces:
        a, b, c = (m.pts[i] for i in f["v"])
        ab, ac = sub(b, a), sub(c, a)
        n = cross(ab, ac)
        ln, lab = length(n), length(ab)
        if ln == 0 or lab == 0:
            local.append([complex(0, 0)] * 3)
            normals.append([0.0, 1.0, 0.0])
            continue
        e1 = [v / lab for v in ab]
        n = [v / ln for v in n]
        e2 = cross(n, e1)
        local.append([complex(0, 0), complex(lab / TILE, 0),
                      complex(dot(ac, e1) / TILE, dot(ac, e2) / TILE)])
        normals.append(n)

    by_edge = {}
    for fi, f in enumerate(m.faces):
        v = f["v"]
        for k in range(3):
            key = tuple(sorted((v[k], v[(k + 1) % 3])))
            by_edge.setdefault(key, []).append(fi)

    weld = math.cos(math.radians(WELD))
    placed = [None] * len(m.faces)
    for seed in range(len(m.faces)):
        if placed[seed] is not None:
            continue
        placed[seed] = world_uv(m, seed, normals[seed])
        queue = [seed]
        while queue:
            fi = queue.pop(0)
            v = m.faces[fi]["v"]
            for k in range(3):
                p, q = v[k], v[(k + 1) % 3]
                for fj in by_edge[tuple(sorted((p, q)))]:
                    if placed[fj] is not None:
                        continue
                    w = m.faces[fj]["v"]
                    if p not in w or q not in w:
                        continue
                    if dot(normals[fi], normals[fj]) < weld:
                        continue
                    z1, z2 = local[fj][w.index(p)], local[fj][w.index(q)]
                    w1, w2 = placed[fi][v.index(p)], placed[fi][v.index(q)]
                    if z2 == z1:
                        continue
                    rot = (w2 - w1) / (z2 - z1)
                    off = w1 - rot * z1
                    placed[fj] = [rot * z + off for z in local[fj]]
                    queue.append(fj)

    for f, uv in zip(m.faces, placed):
        f["uv"] = [[z.real, z.imag] for z in uv]


def world_uv(m, fi, n):
    """Zacatek ostrova: baze podle normaly, aby vzor na stenach stal rovne."""
    up = (0.0, 1.0, 0.0) if abs(n[1]) < 0.9 else (0.0, 0.0, 1.0)
    e1 = cross(up, n)
    e1 = [v / length(e1) for v in e1]
    e2 = cross(n, e1)
    return [complex(dot(m.pts[i], e1) / TILE, dot(m.pts[i], e2) / TILE)
            for i in m.faces[fi]["v"]]


def region_uv(m, name, box):
    """Tisk: facy jednoho jmena se roztahnou na dany obdelnik tiskove textury."""
    idx = m.faces_of(name)
    if not idx:
        return
    pts = [m.pts[i] for k in idx for i in m.faces[k]["v"]]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    u0, v0, u1, v1 = box
    for k in idx:
        f = m.faces[k]
        uv = []
        for i in f["v"]:
            p = m.pts[i]
            s = (p[0] - x0) / (x1 - x0) if x1 > x0 else 0.5
            t = (p[1] - y0) / (y1 - y0) if y1 > y0 else 0.5
            # Editor i hra ukazuji model prevraceny v X oproti souboru (disp je
            # (-fx, fy, fz), viz 00_core.js), takze tisk musi jit do UV zrcadlene,
            # jinak je napis i cisla pozpatku.
            uv.append([u1 - s * (u1 - u0), v1 - t * (v1 - v0)])
        f["uv"] = uv


# ---------------------------------------------------------------------- build

def build():
    m = Mesh()
    body(m)
    hinges(m)
    doors(m)
    unwrap_uv(m)
    region_uv(m, "print", (0.02, 0.02, 0.74, 0.74))
    region_uv(m, "plate", (0.03, 0.80, 0.63, 0.98))
    for k in m.faces_of("steel"):
        if m.faces[k]["m"] == 0:
            m.faces[k]["m"] = 2
    # Zrcadleni v X. Soubor se nacita s flipX, takze se tim obe zrcadleni rusi
    # a v p3d skonci model se stejnou konvenci jako nase lednice: celo na +Z,
    # pant na zapornem X a osa zdola nahoru. Znamenko uhlu v model.cfg pak plati
    # stejne jako u ni (-1.7453).
    m.pts = [[-p[0], p[1], p[2]] for p in m.pts]
    return m


def axis_points():
    """Osa pantu v souradnicich JSONu, zdola nahoru."""
    ax, az, _cy = hinge_axis()
    _x0, _x1, y0, y1, _z0, _z1 = door_box()
    # zdola nahoru a na cele, stejne jako axis_top u nasi lednice
    return [[-ax, y0 - 0.02, az], [-ax, y1 + 0.02, az]]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "safe.json"
    m = build()
    mesh = {
        "flipX": True,
        "pts": [[round(v, 6) for v in p] for p in m.pts],
        "faces": [{"v": f["v"], "uv": [[round(u, 5), round(v, 5)] for u, v in f["uv"]],
                   "m": f["m"]} for f in m.faces],
        "materials": [{"name": "zbytek", "path": TEX_SHEET},
                      {"name": "tisk", "path": TEX_PRINT},
                      {"name": "ocel", "path": TEX_STEEL}],
        "selections": {"doors": m.faces_of("doors")},
        "memory": {"ax_doors": axis_points()},
    }
    json.dump(mesh, open(out, "w", encoding="utf-8"), separators=(",", ":"))
    xs = [p[0] for p in m.pts]
    ys = [p[1] for p in m.pts]
    zs = [p[2] for p in m.pts]
    print("%s: %d bodu, %d trojuhelniku, dvirka %d facet"
          % (out, len(m.pts), len(m.faces), len(mesh["selections"]["doors"])))
    print("  x %.1f..%.1f cm, y %.1f..%.1f cm, z %.1f..%.1f cm"
          % (min(xs) * 100, max(xs) * 100, min(ys) * 100, max(ys) * 100,
             min(zs) * 100, max(zs) * 100))
    return 0


if __name__ == "__main__":
    sys.exit(main())
