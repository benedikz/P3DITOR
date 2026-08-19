#!/usr/bin/env python3
"""Pull surfaces that CSG left a hair out of plane onto one plane, so that
planar_remesh can then merge them.

A boolean cut lands its cutting plane a fraction of a micron away from the wall
it was meant to be flush with, and the two never merge: they really are different
planes, so the remesher is right to keep them apart. There were 142 such pairs on
the cassette player.

The fix has to move geometry, not redefine it. Loosening the remesher's tolerance
instead - claiming a tilted face as part of a plane while leaving its vertices
where they were - opens holes, because a face projected onto a plane it is not on
can collapse to zero area and be dropped as a sliver. So here each vertex is
moved onto every plane it should lie on at once: one plane means projecting onto
it, two means onto their intersection line, three onto their common point. A
vertex whose planes disagree, or which would have to travel further than the
tolerance, is left alone - and then the surfaces it belongs to simply do not
merge, which is the safe outcome.

Usage:
    py tools/snap_planes.py in.json out.json [--snap=1e-6]

Follow with planar_remesh.py, then verify against the original with
verify_json.py --ray-tol set to a few times --snap.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict

import numpy as np
from scipy.spatial import cKDTree

import planar_remesh as pr

SNAP = 1e-6           # m; how far a vertex may be moved
RESIDUAL = 1e-12      # m; how exactly the solve must satisfy the planes


def assign_planes(pts, faces, log):
    """One plane per face, at the remesher's own strict tolerance.

    Same repeated-rounds trick as build_patches: a cluster of near-coplanar
    surfaces yields only its largest plane, so the rest need further rounds.
    """
    tri, unit, area, height = pr.face_metrics(pts, faces)
    scale = float(np.linalg.norm(pts.max(0) - pts.min(0)))
    plane_of = np.full(len(faces), -1)
    planes = []
    for _ in range(10):
        got = pr.candidate_planes(pts, tri, unit, area, height, scale,
                                  mask=plane_of < 0)
        if not got:
            break
        before = int((plane_of >= 0).sum())
        for n, d, _ in got:
            on = np.abs(pts @ n - d) <= pr.PLANE_TOL
            m = ((plane_of < 0) & on[tri[:, 0]] & on[tri[:, 1]] & on[tri[:, 2]]
                 & (np.abs(np.einsum("ij,j->i", unit, n)) > 0.9))
            if not m.any():
                continue
            plane_of[m] = len(planes)
            planes.append((n, d))
        if int((plane_of >= 0).sum()) == before:
            break
    log(f"rovin: {len(planes)}, facet bez roviny: {int((plane_of < 0).sum())}")
    return plane_of, planes


def merge_planes(planes, scale, snap, log):
    """Cluster planes that are the same surface to within snap.

    Orientation is ignored: a two-sided shell has the same geometric plane facing
    both ways, and a vertex lies on it either way.
    """
    key = []
    for n, d in planes:
        flip = -1.0 if (n[0], n[1], n[2]) < (0.0, 0.0, 0.0) else 1.0
        key.append([n[0] * flip, n[1] * flip, n[2] * flip, d * flip / snap])
    key = np.array(key)
    key[:, :3] *= scale / snap          # same units as the offset column
    parent = list(range(len(planes)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in cKDTree(key).query_pairs(1.0):
        a, b = find(i), find(j)
        if a != b:
            parent[a] = b

    groups = defaultdict(list)
    for i in range(len(planes)):
        groups[find(i)].append(i)
    rep = [None] * len(planes)
    merged = 0
    for members in groups.values():
        if len(members) > 1:
            merged += len(members) - 1
        n0 = planes[members[0]][0]
        acc_n = np.zeros(3)
        acc_d = 0.0
        for i in members:
            n, d = planes[i]
            s = 1.0 if np.dot(n, n0) >= 0 else -1.0
            acc_n += s * n
            acc_d += s * d
        acc_n /= np.linalg.norm(acc_n)
        acc_d /= len(members)
        for i in members:
            n, d = planes[i]
            s = 1.0 if np.dot(n, acc_n) >= 0 else -1.0
            rep[i] = (s * acc_n, s * acc_d)
    log(f"sloučeno {merged} rovin do jiných (zbývá {len(groups)})")
    return rep, merged


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    snap = SNAP
    for a in sys.argv[1:]:
        if a.startswith("--snap="):
            snap = float(a.split("=", 1)[1])
    if len(args) < 2:
        print(__doc__)
        return 2

    def log(s):
        print(s, flush=True)

    data = json.load(open(args[0]))
    faces = data["faces"]
    for f in faces:
        f.setdefault("m", 0)
    pts = np.array(data["pts"], dtype=np.float64)
    log(f"vstup: {len(faces)} trojúhelníků, {len(pts)} bodů, snap {snap:.1e} m")

    plane_of, planes = assign_planes(pts, faces, log)
    scale = float(np.linalg.norm(pts.max(0) - pts.min(0)))
    rep, merged = merge_planes(planes, scale, snap, log)
    if not merged:
        log("nic ke slučování — nechávám beze změny")
        json.dump(data, open(args[1], "w"))
        return 0

    # which planes must each vertex end up on
    want = defaultdict(set)
    for fi, k in enumerate(plane_of):
        if k < 0:
            continue
        n, d = rep[k]
        s = 1.0 if (n[0], n[1], n[2]) >= (0.0, 0.0, 0.0) else -1.0
        keyed = (round(n[0] * s, 9), round(n[1] * s, 9), round(n[2] * s, 9),
                 round(d * s, 9))
        for v in faces[fi]["v"]:
            want[v].add(keyed)

    moved, skipped, worst = 0, 0, 0.0
    new = pts.copy()
    for v, ps in want.items():
        A = np.array([[p[0], p[1], p[2]] for p in ps])
        b = np.array([p[3] for p in ps])
        err = b - A @ pts[v]
        if np.abs(err).max() < 1e-15:
            continue                              # already exactly on them
        delta, *_ = np.linalg.lstsq(A, err, rcond=None)
        step = float(np.linalg.norm(delta))
        if step > snap or np.abs(A @ (pts[v] + delta) - b).max() > RESIDUAL:
            skipped += 1                          # planes disagree, or too far
            continue
        new[v] = pts[v] + delta
        moved += 1
        worst = max(worst, step)
    log(f"posunuto {moved} bodů (max {worst:.2e} m), "
        f"{skipped} vynecháno jako neslučitelné")

    # Turning a face inside out is only acceptable for the slivers wedged between
    # the two surfaces being merged: those are thinner than the snap and are
    # meant to collapse. Anything thicker flipping means real geometry moved
    # through itself, and then this is not a merge but damage.
    tri = np.array([f["v"] for f in faces])

    def normals(p):
        a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
        return np.cross(b - a, c - a)

    n0, n1 = normals(pts), normals(new)
    l0, l1 = np.linalg.norm(n0, axis=1), np.linalg.norm(n1, axis=1)
    edge = np.maximum.reduce([
        np.linalg.norm(pts[tri[:, 1]] - pts[tri[:, 0]], axis=1),
        np.linalg.norm(pts[tri[:, 2]] - pts[tri[:, 1]], axis=1),
        np.linalg.norm(pts[tri[:, 0]] - pts[tri[:, 2]], axis=1)])
    thick = l0 / np.maximum(edge, 1e-300)          # 2*area/longest edge
    flip = (l0 > 1e-18) & (l1 > 1e-18) & (np.einsum("ij,ij->i", n0, n1) < 0)
    bad = flip & (thick > snap)
    log(f"převrácených facet: {int(flip.sum())} (z toho silnějších než snap: "
        f"{int(bad.sum())}), sražených na nulu: "
        f"{int(((l0 > 1e-18) & (l1 <= 1e-18)).sum())}")
    log(f"  převrácené mají celkem {l0[flip].sum()/2:.2e} m² a nejvýš "
        f"{thick[flip].max() if flip.any() else 0:.2e} m tloušťky")
    if bad.any():
        log("STOP: snap by protáhl skutečnou geometrii sebou samou — nezapisuji")
        return 1

    data["pts"] = [list(p) for p in new]
    json.dump(data, open(args[1], "w"))
    log(f"zapsáno: {args[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
