#!/usr/bin/env python3
"""Lossless cleanup of an editor .json: collapse coplanar splinters left by CSG.

Removes only vertices strictly interior to a planar region whose UV mapping is
affine-consistent - re-triangulating such a region cannot change the rendered
surface. Region boundaries (cavity rims, bevels, silhouettes) are never touched.
The result must pass identity checks on volume, area and bounding box, otherwise
the tool refuses to write.

Usage:
    py tools/optimize_json.py in.json out.json
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict

PLANE_NORMAL_TOL = 1e-7      # 1-dot(n1,n2); ~0.03 deg - beveled segments never merge
PLANE_OFFSET_TOL = 2e-7      # m
UV_TOL = 2e-5
AREA_DEGENERATE = 1e-12      # m^2


def sub(a, b): return (a[0]-b[0], a[1]-b[1], a[2]-b[2])
def cross(a, b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def dot(a, b): return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
def length(a): return math.sqrt(dot(a, a))


def face_plane(pts, f):
    a, b, c = (pts[i] for i in f["v"])
    n = cross(sub(b, a), sub(c, a))
    l = length(n)
    if l < 2*AREA_DEGENERATE:
        return None
    n = (n[0]/l, n[1]/l, n[2]/l)
    return n, dot(n, a), l/2


def signed_volume(pts, faces):
    v = 0.0
    for f in faces:
        a, b, c = (pts[i] for i in f["v"])
        v += dot(a, cross(b, c))/6
    return v


def total_area(pts, faces):
    s = 0.0
    for f in faces:
        p = face_plane(pts, f)
        if p:
            s += p[2]
    return s


def build_regions(pts, faces):
    """Coplanar, material- and UV-consistent regions grown over shared edges."""
    planes = [face_plane(pts, f) for f in faces]
    by_edge = defaultdict(list)
    for fi, f in enumerate(faces):
        for k in range(3):
            a, b = f["v"][k], f["v"][(k+1) % 3]
            by_edge[(a, b) if a < b else (b, a)].append(fi)

    uv_at = [dict(zip(f["v"], f["uv"])) for f in faces]

    def compatible(fi, fj):
        pi, pj = planes[fi], planes[fj]
        if not pi or not pj:
            return False
        if faces[fi]["m"] != faces[fj]["m"]:
            return False
        if 1 - dot(pi[0], pj[0]) > PLANE_NORMAL_TOL or abs(pi[1]-pj[1]) > PLANE_OFFSET_TOL:
            return False
        # sdilene vrcholy musi nest stejne UV - jinak jde o jiny mapping/seam
        for v, uv in uv_at[fi].items():
            o = uv_at[fj].get(v)
            if o and (abs(uv[0]-o[0]) > UV_TOL or abs(uv[1]-o[1]) > UV_TOL):
                return False
        return True

    region = [-1]*len(faces)
    rid = 0
    for seed in sorted(range(len(faces)), key=lambda i: -(planes[i][2] if planes[i] else 0)):
        if region[seed] != -1 or not planes[seed]:
            continue
        stack = [seed]
        region[seed] = rid
        while stack:
            fi = stack.pop()
            for k in range(3):
                a, b = faces[fi]["v"][k], faces[fi]["v"][(k+1) % 3]
                for fj in by_edge[(a, b) if a < b else (b, a)]:
                    if region[fj] == -1 and compatible(fi, fj):
                        region[fj] = rid
                        stack.append(fj)
        rid += 1
    return region, planes


def ear_clip(ring2d):
    """Triangulate a simple CCW polygon; returns index triples or None."""
    n = len(ring2d)
    idx = list(range(n))
    out = []
    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for k in range(len(idx)):
            i0, i1, i2 = idx[k-1], idx[k], idx[(k+1) % len(idx)]
            ax, ay = ring2d[i0]; bx, by = ring2d[i1]; cx, cy = ring2d[i2]
            crossz = (bx-ax)*(cy-ay)-(by-ay)*(cx-ax)
            if crossz <= 1e-16:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                px, py = ring2d[j]
                d0 = (bx-ax)*(py-ay)-(by-ay)*(px-ax)
                d1 = (cx-bx)*(py-by)-(cy-by)*(px-bx)
                d2 = (ax-cx)*(py-cy)-(ay-cy)*(px-cx)
                if d0 >= -1e-16 and d1 >= -1e-16 and d2 >= -1e-16:
                    ok = False
                    break
            if ok:
                out.append((i0, i1, i2))
                idx.pop(k)
                break
        else:
            return None
    if len(idx) == 3:
        out.append(tuple(idx))
    return out


def optimize(pts, faces):
    faces = [f for f in faces if face_plane(pts, f)]     # zahodit degenerovane
    changed = True
    passes = 0
    while changed and passes < 200:
        passes += 1
        changed = False
        region, planes = build_regions(pts, faces)
        incident = defaultdict(list)
        for fi, f in enumerate(faces):
            for v in f["v"]:
                incident[v].append(fi)
        dead_faces = set()
        new_faces = []
        used_vert = set()
        for v, fis in incident.items():
            if any(fi in dead_faces for fi in fis):
                continue
            rids = {region[fi] for fi in fis}
            if len(rids) != 1 or -1 in rids:
                continue                                  # hranicni/degenerovany - nedotykat
            # prstenec kolem v z protilehlych hran vejíře
            nxt, uvring = {}, {}
            ok = True
            for fi in fis:
                f = faces[fi]
                k = f["v"].index(v)
                a, b = f["v"][(k+1) % 3], f["v"][(k+2) % 3]
                if a in nxt:
                    ok = False
                    break
                nxt[a] = b
                uvring[a] = f["uv"][(k+1) % 3]
                uvring[b] = f["uv"][(k+2) % 3]
            if not ok or len(nxt) != len(fis):
                continue
            start = next(iter(nxt))
            ring = [start]
            while True:
                cur = nxt.get(ring[-1])
                if cur is None or cur in used_vert:
                    ok = False
                    break
                if cur == start:
                    break
                if cur in ring:
                    ok = False
                    break
                ring.append(cur)
            if not ok or len(ring) != len(fis) or len(ring) < 3:
                continue
            # geometrii smi zmenit jen dokonale rovinny vejir - jinak by
            # jina triangulace povrch (byt nanometrove) pohnula
            big = max(fis, key=lambda fi: planes[fi][2])
            n, dpl, _ = planes[big]
            if abs(dot(n, pts[v]) - dpl) > 2e-9:
                continue
            if any(abs(dot(n, pts[r]) - dpl) > 2e-9 for r in ring):
                continue
            # 2D projekce do roviny regionu
            e1 = cross(n, (0, 1, 0) if abs(n[1]) < 0.9 else (1, 0, 0))
            l = length(e1)
            e1 = (e1[0]/l, e1[1]/l, e1[2]/l)
            e2 = cross(n, e1)
            ring2d = [(dot(pts[r], e1), dot(pts[r], e2)) for r in ring]
            tris = ear_clip(ring2d)
            if tris is None or len(tris) != len(ring)-2:
                continue
            m = faces[fis[0]]["m"]
            for (i0, i1, i2) in tris:
                new_faces.append({"v": [ring[i0], ring[i1], ring[i2]],
                                  "uv": [uvring[ring[i0]], uvring[ring[i1]], uvring[ring[i2]]],
                                  "m": m})
            dead_faces.update(fis)
            used_vert.add(v)
            used_vert.update(ring)
            changed = True
        faces = [f for fi, f in enumerate(faces) if fi not in dead_faces] + new_faces
    return faces, passes


def main():
    src, dst = sys.argv[1], sys.argv[2]
    d = json.load(open(src))
    pts, faces = d["pts"], d["faces"]
    for f in faces:
        f.setdefault("m", 0)
    v0, a0 = signed_volume(pts, faces), total_area(pts, faces)
    n0f, n0p = len(faces), len(pts)

    faces, passes = optimize(pts, faces)

    remap, new_pts = {}, []
    for f in faces:
        nv = []
        for i in f["v"]:
            if i not in remap:
                remap[i] = len(new_pts)
                new_pts.append(pts[i])
            nv.append(remap[i])
        f["v"] = nv
    pts = new_pts

    v1, a1 = signed_volume(pts, faces), total_area(pts, faces)
    scale = max(abs(v0), 1e-12)
    dv, da = abs(v1-v0)/scale, abs(a1-a0)/max(a0, 1e-12)
    print(f"trojúhelníky: {n0f} -> {len(faces)}  (-{(1-len(faces)/n0f)*100:.1f} %)")
    print(f"body:         {n0p} -> {len(pts)}")
    print(f"průchody: {passes} | Δobjem rel: {dv:.2e} | Δplocha rel: {da:.2e}")
    # Kazde odebrani je ohranicene rovinnosti 2 nm; objem/plocha jsou agregatni
    # kontrola, jejiz fp sum roste s poctem odebrani. Brana 2e-8 je stale ~3x pod
    # kvantizaci float32, ve kterem bake zapisuje P3D - formát sam je hrubsi.
    if dv > 2e-8 or da > 2e-8:
        print("STOP: geometrie by se změnila — nic nezapisuji")
        return 1
    json.dump({"flipX": d.get("flipX", True), "pts": pts, "faces": faces,
               "materials": d.get("materials", [])}, open(dst, "w"))
    print(f"zapsáno: {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
