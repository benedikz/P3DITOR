#!/usr/bin/env python3
"""Tests for planar_remesh: the triangulator on its own, then the whole tool.

    py tools/test_planar_remesh.py
"""
from __future__ import annotations

import math
import sys
from collections import Counter

import numpy as np

import planar_remesh as pr

FAILED = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'}  {name}{'  ' + detail if detail else ''}")
    if not cond:
        FAILED.append(name)


# ------------------------------------------------------------ triangulator ----

def tile(outer, holes, name, expect=None):
    """Triangulate a polygon with holes and prove the result tiles it exactly."""
    xy = {("o", i): p for i, p in enumerate(outer)}
    o_ids = [("o", i) for i in range(len(outer))]
    h_ids = []
    for hi, h in enumerate(holes):
        for i, p in enumerate(h):
            xy[("h", hi, i)] = p
        h_ids.append([("h", hi, i) for i in range(len(h))])

    ring = pr.Ring(o_ids, xy)
    count = len(o_ids)
    for h in sorted(h_ids, key=lambda h: min(xy[v][0] for v in h)):
        if pr.merge_hole(ring, 0, h, xy) is None:
            check(name, False, "díru nešlo přemostit")
            return
        count += len(h) + 2
    tris = pr.ear_clip(ring, 0, count)
    if tris is None:
        check(name, False, "ear clipping se zasekl")
        return

    want = pr.ring_area2(o_ids, xy) + sum(pr.ring_area2(h, xy) for h in h_ids)
    got = sum(pr.ar2(xy[a], xy[b], xy[c]) for a, b, c in tris)
    neg = sum(1 for a, b, c in tris if pr.ar2(xy[a], xy[b], xy[c]) < 0)
    edges = Counter()
    for a, b, c in tris:
        edges[(a, b)] += 1
        edges[(b, c)] += 1
        edges[(c, a)] += 1
    bd = Counter()
    for loop in [o_ids] + h_ids:
        for a, b in zip(loop, loop[1:] + loop[:1]):
            bd[(a, b)] += 1
    ok = (got == want and neg == 0 and pr.cancel(edges) == pr.cancel(bd)
          and (expect is None or len(tris) == expect))
    check(name, ok, f"{len(tris)} tri, plocha {got}=={want}, obrácených {neg}"
                    + (f", čekáno {expect}" if expect else ""))


def test_triangulator():
    print("triangulátor:")
    tile([(0, 0), (10, 0), (10, 10), (0, 10)], [], "čtverec", expect=2)
    tile([(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)], [], "L", expect=4)
    tile([(0, 0), (10, 0), (10, 10), (0, 10)],
         [[(3, 3), (3, 7), (7, 7), (7, 3)]], "čtverec s dírou")
    tile([(0, 0), (30, 0), (30, 10), (0, 10)],
         [[(3, 3), (3, 7), (7, 7), (7, 3)], [(13, 3), (13, 7), (17, 7), (17, 3)],
          [(23, 3), (23, 7), (27, 7), (27, 3)]], "tři díry")
    grille = [[(10 + i * 18, 10 + j * 18), (10 + i * 18, 18 + j * 18),
               (18 + i * 18, 18 + j * 18), (18 + i * 18, 10 + j * 18)]
              for i in range(5) for j in range(5)]
    tile([(0, 0), (100, 0), (100, 100), (0, 100)], grille, "mřížka 25 děr")
    # a wall CSG diced along both axes must still come out as two triangles
    sub = ([(x, 0) for x in range(0, 101, 10)]
           + [(100, y) for y in range(10, 101, 10)]
           + [(x, 100) for x in range(90, -1, -10)]
           + [(0, y) for y in range(90, 0, -10)])
    tile(sub, [], "rozsekaný obvod", expect=len(sub) - 2)
    tile(sub, [[(40, 40), (40, 60), (60, 60), (60, 40)]], "rozsekaný s dírou")
    rng = np.random.default_rng(3)
    for k in range(8):
        n = int(rng.integers(5, 40))
        r = rng.integers(300, 1000, size=n)
        pts = [(int(r[i] * math.cos(2 * math.pi * i / n)),
                int(r[i] * math.sin(2 * math.pi * i / n))) for i in range(n)]
        tile(pts, [], f"náhodná hvězdice {k}", expect=n - 2)


# --------------------------------------------------------------- end to end ----

def diced_box(cuts):
    """A unit box whose every face is cut into a cuts x cuts grid of quads."""
    pts, faces = [], []
    index = {}

    def vid(p):
        key = tuple(round(c, 9) for c in p)
        if key not in index:
            index[key] = len(pts)
            pts.append(list(key))
        return index[key]

    for axis in range(3):
        for side in (0.0, 1.0):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for i in range(cuts):
                for j in range(cuts):
                    corners = []
                    for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
                        p = [0.0, 0.0, 0.0]
                        p[axis] = side
                        p[u] = (i + du) / cuts
                        p[v] = (j + dv) / cuts
                        corners.append(p)
                    if side == 0.0:
                        corners.reverse()
                    a, b, c, d = (vid(p) for p in corners)
                    uv = [[p[u], p[v]] for p in corners]
                    faces.append({"v": [a, b, c], "uv": [uv[0], uv[1], uv[2]], "m": 0})
                    faces.append({"v": [a, c, d], "uv": [uv[0], uv[2], uv[3]], "m": 0})
    return pts, faces


def test_end_to_end():
    print("celý nástroj:")
    for cuts in (4, 8):
        pts, faces = diced_box(cuts)
        n0 = len(faces)
        base, out, budget = pr.remesh(pts, [dict(f) for f in faces], lambda s: None)
        used = {i for f in out for i in f["v"]}
        check(f"kostka {cuts}x{cuts} na plochu -> 12 trojúhelníků",
              len(out) == 12, f"{n0} -> {len(out)} tri, {len(used)} bodů")
        check(f"kostka {cuts}x{cuts} zbydou jen 4 rohy na stěnu",
              len(used) == 8, f"{len(used)} bodů")
        p = np.array(pts)
        v0, v1 = pr.signed_volume(p, base), pr.signed_volume(p, out)
        a0, a1 = pr.total_area(p, base), pr.total_area(p, out)
        check(f"kostka {cuts}x{cuts} objem a plocha beze změny",
              abs(v1 - v0) < 1e-15 and abs(a1 - a0) < 1e-15,
              f"Δobjem {abs(v1-v0):.1e}, Δplocha {abs(a1-a0):.1e}")

    # a UV seam running across a flat face must survive: the two halves carry
    # unrelated mappings, so merging them would smear the texture
    pts, faces = diced_box(2)
    for f in faces:
        if all(pts[i][2] == 1.0 for i in f["v"]):
            if all(pts[i][0] <= 0.5 for i in f["v"]):
                f["uv"] = [[0.9 - u, 0.9 - v] for u, v in f["uv"]]
    _, out, _ = pr.remesh(pts, [dict(f) for f in faces], lambda s: None)
    front = [f for f in out if len(set(f["v"])) == 3
             and all(abs(pts[i][2] - 1.0) < 1e-12 for i in f["v"])]
    check("UV šev v rovině se nesloučí", len(front) >= 4,
          f"{len(front)} trojúhelníků na přední stěně (>=4)")


if __name__ == "__main__":
    test_triangulator()
    test_end_to_end()
    print(f"\n{'VŠE PROŠLO' if not FAILED else 'SELHALO: ' + ', '.join(FAILED)}")
    sys.exit(1 if FAILED else 0)
