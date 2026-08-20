#!/usr/bin/env python3
"""Protinaji se v modelu trojuhelniky, ktere by se protinat nemely?

U chmelovych hlavek jsou supiny volne klapky polozene pres sebe. Na pohled
nepoznas, jestli se dve prolnuly - v DayZ se to projevi az blikanim hran. Tohle
otestuje kazdy par bez sdileneho vrcholu (sousedi se dotykaji legalne).

Testuji se jen facy oznacene v .json v poli "tags" jednickou; pole "pieces"
(rozsahy indexu bodu jednotlivych kusu) umozni rozlisit kolize uvnitr kusu od
kolizi mezi kusy.

    py tools/xsect.py model.json
"""
from __future__ import annotations

import json
import sys

import numpy as np


def tri_tri(p, q):
    """Protinaji se dva trojuhelniky v 3D? (Moller, bez sdilenych vrcholu.)"""
    for a, b in ((p, q), (q, p)):
        n = np.cross(a[1] - a[0], a[2] - a[0])
        ln = float(np.linalg.norm(n))
        if ln < 1e-18:
            return False
        s = ((b - a[0]) @ n) / ln
        if (s > 1e-9).all() or (s < -1e-9).all():
            return False              # cely na jedne strane roviny -> nekrizi

    def seg_hits(t, s0, s1):
        n = np.cross(t[1] - t[0], t[2] - t[0])
        den = float(np.dot(n, s1 - s0))
        if abs(den) < 1e-18:
            return False
        u = float(np.dot(n, t[0] - s0)) / den
        if u < 1e-9 or u > 1 - 1e-9:
            return False
        x = s0 + (s1 - s0) * u
        for k in range(3):
            e = t[(k + 1) % 3] - t[k]
            if float(np.dot(np.cross(e, x - t[k]), n)) < -1e-12:
                return False
        return True

    for t, o in ((p, q), (q, p)):
        for k in range(3):
            if seg_hits(t, o[k], o[(k + 1) % 3]):
                return True
    return False


def check(pts, faces, tags, pieces=None):
    """Vrati (uvnitr_kusu, mezi_kusy, otestovanych_paru)."""
    pts = np.asarray(pts, dtype=float)
    sel = [i for i, t in enumerate(tags) if t == 1]
    T = [pts[faces[i]["v"]] for i in sel]
    V = [set(faces[i]["v"]) for i in sel]
    lo = [t.min(0) for t in T]
    hi = [t.max(0) for t in T]
    if pieces:
        own = []
        for i in sel:
            v = faces[i]["v"][0]
            own.append(next((k for k, (a, b) in enumerate(pieces) if a <= v < b), -1))
    else:
        own = [0] * len(sel)
    bad_in = bad_out = pairs = 0
    for a in range(len(T)):
        for b in range(a + 1, len(T)):
            if V[a] & V[b]:
                continue              # sousedi pres vrchol se dotykaji legalne
            if (lo[a] > hi[b]).any() or (lo[b] > hi[a]).any():
                continue
            pairs += 1
            if tri_tri(T[a], T[b]):
                if own[a] == own[b]:
                    bad_in += 1
                else:
                    bad_out += 1
    return bad_in, bad_out, pairs


def main(path):
    d = json.load(open(path))
    tags = d.get("tags") or [1] * len(d["faces"])
    bi, bo, pairs = check(d["pts"], d["faces"], tags, d.get("pieces"))
    n = sum(1 for t in tags if t == 1)
    print(f"testuji {n} označených trojúhelníků z {len(d['faces'])}, "
          f"kandidátních párů {pairs}")
    print(f"protnutých: {bi + bo}  (uvnitř kusu {bi}, mezi kusy {bo})")
    return 1 if bi + bo else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
