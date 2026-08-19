#!/usr/bin/env python3
"""Retriangulate flat regions from their outline - lossless, no new vertices.

`optimize_json.py` collapses one vertex at a time and gives up at every
T-junction, of which a CSG-built mesh is full; whole walls therefore stay at
hundreds of triangles. This tool works the other way round. It splits the mesh
into maximal flat patches - same plane, same material, same facing, and UV a
single affine function of position, so any triangulation paints the same texels -
reduces each patch to its boundary loops, and triangulates those from scratch.
A square wall ends up as two triangles no matter how finely CSG had diced it.

Nothing is approximated: output triangles reuse the original vertex positions and
their original UVs. Coordinates are quantized to nanometres so that winding,
collinearity and area are exact integers, and every patch must prove that its new
triangles tile the same area and reproduce the same boundary edges - otherwise
that patch is left exactly as it was. Vertices splitting a straight boundary are
dropped only when every patch touching them agrees they are redundant, so no
crack can open between two patches.

The nanometre tolerances are not a conservative default that could be relaxed for
a bigger win - they are load-bearing. Loosening PLANE_TOL claims faces that are
genuinely tilted away from the plane; projecting one of those can quantize to zero
area and it gets dropped as a sliver, which opens a real hole. Measured: at
PLANE_TOL 1.5e-6 the mesh went from 21919 to 14607 triangles and verify_json
found rays missing by 5 cm. Merging surfaces CSG left a micron apart is worth
doing, but it has to snap their vertices onto one plane first, so that the patch
really is flat before it is retriangulated.

`--simplify` raises COLL_TOL alone - how far a boundary may move when a redundant
vertex is dropped - and that is safe, because it only ever moves geometry, never
deletes it. Each drop stays within the tolerance of the chord it is absorbed into,
checked against every vertex already absorbed there so a long chain cannot creep,
and a vertex goes only when all patches touching it agree, so the mesh stays
closed. At 1e-6 the cassette player goes from 21469 to 19712 triangles with all
40000 rays still agreeing to 2.9e-6 m.

SLIVER_H is deliberately *not* tied to it. Raising that deletes the triangles
thinner than it - 3644 of them at a micron, which does take the mesh to 14803 -
but a ray then hit 5 cm past where it used to, square-on at 57 degrees, because
one of the deleted faces was a real 0.08 mm2 facet holding a cavity shut. Deleting
is not the same kind of operation as moving, and it does not have the same
guarantee.

Usage:
    py tools/planar_remesh.py in.json out.json [--simplify=1e-6]
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict

import numpy as np
from scipy.spatial import cKDTree

Q = 1e-9              # m; quantization making the 2D predicates exact integers
PLANE_TOL = 1.5e-9    # m; max vertex distance to the patch plane
SLIVER_H = 1e-9       # m; triangles thinner than this render nothing -> dropped
UV_TOL = 2e-6         # UV units; ~0.008 texel on a 4k atlas
COLL_TOL = 1e-9       # m; how far a boundary may move when a vertex is dropped
SEED_MIN_H = 1e-6     # m; only well-conditioned triangles may define a UV map
PLANE_R = 1e-5        # radius for deduplicating candidate planes (normalized)


# ---------------------------------------------------------------- geometry ----

def face_metrics(pts, faces):
    tri = np.array([f["v"] for f in faces])
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    unit = n / np.maximum(ln, 1e-300)[:, None]
    edge = np.stack([np.linalg.norm(b - a, axis=1),
                     np.linalg.norm(c - b, axis=1),
                     np.linalg.norm(a - c, axis=1)], axis=1).max(axis=1)
    return tri, unit, ln / 2, ln / np.maximum(edge, 1e-300)


def signed_volume(pts, faces):
    tri = np.array([f["v"] for f in faces])
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def total_area(pts, faces):
    tri = np.array([f["v"] for f in faces])
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)


def project_axes(n):
    """Drop the normal's dominant axis; the remaining pair keeps CCW winding."""
    k = int(np.argmax(np.abs(n)))
    i, j = (k + 1) % 3, (k + 2) % 3
    if n[k] < 0:
        i, j = j, i
    return i, j


# ------------------------------------------------------------------ planes ----

def candidate_planes(pts, tri, unit, area, height, scale, mask=None):
    """One plane per distinct (normal, offset) among well-conditioned faces.

    The clustering radius is far looser than PLANE_TOL, so a cluster can hold two
    surfaces a micron apart and this returns only the larger one's plane. The
    faces of the other then match nothing, which is why build_patches calls this
    again on whatever was left over.
    """
    seed = np.nonzero((height > SEED_MIN_H) if mask is None
                      else (height > SEED_MIN_H) & mask)[0]
    if len(seed) == 0:
        return []
    off = np.einsum("ij,ij->i", unit[seed], pts[tri[seed, 0]])
    tree = cKDTree(np.c_[unit[seed], off / scale])
    parent = list(range(len(seed)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in tree.query_pairs(PLANE_R):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    groups = defaultdict(list)
    for i in range(len(seed)):
        groups[find(i)].append(i)
    planes = []
    for members in groups.values():
        best = max(members, key=lambda i: area[seed[i]])
        planes.append((unit[seed[best]], off[best], area[seed[members]].sum()))
    planes.sort(key=lambda p: -p[2])
    return planes


class Patch:
    """A flat piece of surface that may be retriangulated freely."""
    __slots__ = ("mat", "faces", "xy", "uv", "loops", "loops0", "absorbed")


def split_by_uv(sel, fv, fuv, loc, P, ar2, h2):
    """Split faces of one plane into pieces sharing a single affine UV map.

    A plane usually carries several texture patches meeting along UV seams: a
    vertex on such a seam has two different UVs. Grouping by the map instead of
    by adjacency keeps those patches apart while still merging across the
    T-junctions that break edge-based region growing.
    """
    L = np.array([[loc[int(v)] for v in fv[f]] for f in sel])       # (S,3)
    UV = fuv[sel]                                                   # (S,3,2)
    X = np.c_[P * Q, np.ones(len(P))]                               # metres
    left = np.ones(len(sel), dtype=bool)
    out = []
    for s in np.argsort(-np.abs(ar2[sel])):
        if not left[s] or h2[sel[s]] * Q < SEED_MIN_H:
            continue
        try:
            sol = np.linalg.solve(X[L[s]], UV[s])                   # (3,2)
        except np.linalg.LinAlgError:
            continue
        pred = X @ sol
        err = np.abs(UV - pred[L]).max(axis=2).max(axis=1)
        take = left & (err <= UV_TOL)
        if take.sum() < 2:
            continue
        left &= ~take
        out.append(sel[take])
    return out


def build_patches(pts, faces, tri, unit, area, height, scale, log):
    """Carve the mesh into flat patches; unassignable faces are left alone."""
    mats = np.array([f.get("m", 0) for f in faces])
    fuv = np.array([f["uv"] for f in faces], dtype=np.float64)
    taken = np.zeros(len(faces), dtype=bool)
    dropped = np.zeros(len(faces), dtype=bool)
    patches = []
    skipped = Counter()
    nplanes = 0

    # Repeat until nothing new is claimed: one round only sees the largest plane
    # of each cluster, so surfaces a micron behind it are invisible to it and
    # need a round of their own.
    for _ in range(8):
        planes = candidate_planes(pts, tri, unit, area, height, scale,
                                  mask=~taken & ~dropped)
        if not planes:
            break
        nplanes += len(planes)
        before = int(taken.sum())
        claim(pts, faces, tri, unit, mats, fuv, planes, taken, dropped,
              patches, skipped)
        if int(taken.sum()) == before:
            break
    log(f"kandidátních rovin: {nplanes}")

    log(f"rovinných záplat: {len(patches)}, pokryto "
        f"{int(taken.sum())}/{len(faces)} trojúhelníků, "
        f"{int(dropped.sum())} nulových zahozeno")
    for k, v in skipped.items():
        log(f"    přeskočeno {v} trojúhelníků: {k}")
    return patches, taken, dropped


def claim(pts, faces, tri, unit, mats, fuv, planes, taken, dropped,
          patches, skipped):
    for n, d, _ in planes:
        on = np.abs(pts @ n - d) <= PLANE_TOL
        cand = np.nonzero(~taken & ~dropped
                          & on[tri[:, 0]] & on[tri[:, 1]] & on[tri[:, 2]])[0]
        if len(cand) < 2:
            continue
        i, j = project_axes(n)
        vids = np.unique(tri[cand])
        P = np.rint(np.c_[pts[vids, i], pts[vids, j]] / Q).astype(np.int64)
        if len(np.unique(P, axis=0)) != len(vids):
            skipped["2D kolize vrcholů"] += len(cand)
            continue
        loc = {int(v): k for k, v in enumerate(vids)}
        xy = {int(v): (int(P[k, 0]), int(P[k, 1])) for k, v in enumerate(vids)}

        L = np.array([[loc[int(v)] for v in f] for f in tri[cand]])
        A, B, C = P[L[:, 0]], P[L[:, 1]], P[L[:, 2]]
        s = ((B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1])
             - (B[:, 1] - A[:, 1]) * (C[:, 0] - A[:, 0]))
        elen = np.maximum.reduce([np.abs(B - A).max(1), np.abs(C - B).max(1),
                                  np.abs(A - C).max(1)])
        ar2 = np.zeros(len(faces), dtype=np.int64)
        h2 = np.zeros(len(faces), dtype=np.float64)
        ar2[cand] = s
        h2[cand] = np.abs(s) / np.maximum(elen, 1)

        dropped[cand[s == 0]] = True             # zero area at 1 nm - invisible
        front = cand[s > 0]                      # s < 0 faces the other way
        for m in np.unique(mats[front]):
            sel = front[mats[front] == m]
            if len(sel) < 2:
                continue
            for group in split_by_uv(sel, tri, fuv, loc, P, ar2, h2):
                p = Patch()
                p.mat = int(m)
                p.faces = group.tolist()
                p.xy = xy
                p.uv = {}
                for fi in group:
                    for v, t in zip(faces[fi]["v"], faces[fi]["uv"]):
                        p.uv.setdefault(v, (t[0], t[1]))
                patches.append(p)
                taken[group] = True


# ---------------------------------------------------------------- boundary ----

def cancel(edges):
    """Net directed edges: one shared by two faces of the patch disappears."""
    out = Counter()
    for (u, v), c in edges.items():
        net = c - edges.get((v, u), 0)
        if net > 0:
            out[(u, v)] = net
    return out


def patch_boundary(faces, p):
    """Outline of the patch as net directed edges, with T-junctions resolved."""
    edges = Counter()
    for fi in p.faces:
        v = faces[fi]["v"]
        edges[(v[0], v[1])] += 1
        edges[(v[1], v[2])] += 1
        edges[(v[2], v[0])] += 1
    bd = cancel(edges)

    for _ in range(12):
        ids = sorted({v for e in bd for v in e})
        if not ids:
            break
        P = np.array([p.xy[v] for v in ids], dtype=np.int64)
        split = Counter()
        changed = False
        for (u, v), c in bd.items():
            ux, uy = p.xy[u]
            vx, vy = p.xy[v]
            dx, dy = vx - ux, vy - uy
            cr = dx * (P[:, 1] - uy) - dy * (P[:, 0] - ux)
            dt = dx * (P[:, 0] - ux) + dy * (P[:, 1] - uy)
            hit = np.nonzero((cr == 0) & (dt > 0) & (dt < dx * dx + dy * dy))[0]
            if len(hit) == 0:
                split[(u, v)] += c
                continue
            chain = [u] + [ids[k] for k in sorted(hit, key=lambda k: dt[k])] + [v]
            for a, b in zip(chain, chain[1:]):
                split[(a, b)] += c
            changed = True
        bd = cancel(split)
        if not changed:
            break
    return bd


def trace_loops(bd, xy):
    """Chain net boundary edges into closed loops (interior stays on the left)."""
    if any(c > 1 for c in bd.values()):
        return None, "zdvojená hrana (přeložená geometrie)"
    nxt = defaultdict(list)
    deg = Counter()
    for u, v in bd:
        nxt[u].append(v)
        deg[u] += 1
        deg[v] -= 1
    if any(deg.values()):
        return None, "obrys není uzavřený"
    loops = []
    while bd:
        u, v = next(iter(bd))
        loop = [u]
        prev, cur = u, v
        while True:
            del bd[(prev, cur)]
            nxt[prev].remove(cur)
            if cur == u:
                break
            loop.append(cur)
            cands = nxt[cur]
            if not cands:
                return None, "obrys se přerušil"
            if len(cands) == 1:
                nx = cands[0]
            else:
                # tightest clockwise turn away from where we came from
                bx, by = xy[cur]
                ax, ay = xy[prev]
                base = math.atan2(ay - by, ax - bx)
                ang = sorted(((base - math.atan2(xy[w][1] - by, xy[w][0] - bx))
                              % (2 * math.pi) or 2 * math.pi, w) for w in cands)
                if len(ang) > 1 and abs(ang[0][0] - ang[1][0]) < 1e-12:
                    return None, "nejednoznačné rozvětvení obrysu"
                nx = ang[0][1]
            prev, cur = cur, nx
        if len(loop) < 3:
            return None, "zdegenerovaná smyčka"
        loops.append(loop)
    return loops, None


def ring_area2(loop, xy):
    """Twice the signed area, exact."""
    s = 0
    for a, b in zip(loop, loop[1:] + loop[:1]):
        s += xy[a][0] * xy[b][1] - xy[b][0] * xy[a][1]
    return s


# -------------------------------------------------------------- simplify ------

def drop_redundant(patches, incident):
    """Delete loop vertices that every patch touching them sees as straight.

    A vertex splitting a straight boundary is load-bearing only while some face
    needs it. When all its faces belong to patches being retriangulated and each
    of those patches passes through it in a straight line, it can go everywhere
    at once - no crack can open, because both sides lose the very same point.

    "Straight" means within COLL_TOL of the chord, and the check is against every
    vertex already absorbed into that chord, not just the immediate neighbours,
    so a long chain cannot drift away one nanometre at a time. Returns the count
    and the area budget these moves are allowed to spend.
    """
    owner = {}
    for p in patches:
        for fi in p.faces:
            owner[fi] = p
        p.absorbed = {}

    removed, budget = 0, 0.0
    for _ in range(60):
        where = defaultdict(list)
        for p in patches:
            for loop in p.loops:
                for v in loop:
                    where[v].append((p, loop))
        gone = 0
        for v, spots in where.items():
            fis = incident[v]
            if any(fi not in owner for fi in fis):
                continue                    # an untouched face still needs it
            if {id(p) for p, _ in spots} != {id(owner[fi]) for fi in fis}:
                continue                    # on a loop of a patch not owning it
            if len(spots) != len({id(loop) for _, loop in spots}):
                continue                    # twice in one loop - pinch point
            plan = []
            for p, loop in spots:
                if len(loop) <= 3:
                    break
                k = loop.index(v)
                a, b = loop[k - 1], loop[(k + 1) % len(loop)]
                if a == b:
                    break
                ax, ay = p.xy[a]
                bx, by = p.xy[b]
                dx, dy = bx - ax, by - ay
                base = math.hypot(dx, dy)
                chain = p.absorbed.get(a, []) + [v] + p.absorbed.get(v, [])
                if base == 0 or any(
                        abs(dx * (p.xy[w][1] - ay) - dy * (p.xy[w][0] - ax))
                        > COLL_TOL / Q * base for w in chain):
                    break                   # a real corner, or drifting away
                plan.append((p, loop, k, a, chain, base))
            else:
                for p, loop, k, a, chain, base in plan:
                    loop.pop(k)
                    p.absorbed[a] = chain
                    p.absorbed.pop(v, None)
                    budget += base * Q * COLL_TOL
                gone += 1
        removed += gone
        if not gone:
            break
    return removed, budget


# ------------------------------------------------------------------ earcut ----
# Port of mapbox/earcut's hole bridging and ear clipping to exact integer
# coordinates, with CCW outer rings. filterPoints and cureLocalIntersections are
# deliberately left out: both delete boundary vertices, which is what would tear
# a seam open against the neighbouring patch.

def ar2(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def in_tri(a, b, c, p):
    return ar2(p, c, a) >= 0 and ar2(p, a, b) >= 0 and ar2(p, b, c) >= 0


class Ring:
    """Doubly linked polygon ring over vertex ids, as earcut's node list."""

    def __init__(self, ids, xy):
        self.id = list(ids)
        self.xy = [xy[v] for v in ids]
        n = len(ids)
        self.nxt = [(k + 1) % n for k in range(n)]
        self.prv = [(k - 1) % n for k in range(n)]

    def push(self, vid, pos):
        """Append an unlinked node; the caller wires nxt/prv."""
        self.id.append(vid)
        self.xy.append(pos)
        self.nxt.append(0)
        self.prv.append(0)
        return len(self.id) - 1

    def convex(self, k):
        return ar2(self.xy[self.prv[k]], self.xy[k], self.xy[self.nxt[k]]) > 0

    def locally_inside(self, k, t):
        """Does the segment from node k towards point t leave into the interior?"""
        pk = self.xy[k]
        pv, nv = self.xy[self.prv[k]], self.xy[self.nxt[k]]
        if ar2(pv, pk, nv) > 0:
            return ar2(pk, t, nv) <= 0 and ar2(pk, pv, t) <= 0
        return ar2(pk, t, pv) > 0 or ar2(pk, nv, t) > 0


def merge_hole(ring, start, hole_ids, xy):
    """Bridge a hole into the ring; returns False when no bridge is visible."""
    h = min(range(len(hole_ids)), key=lambda k: (xy[hole_ids[k]][0],
                                                xy[hole_ids[k]][1]))
    hx, hy = xy[hole_ids[h]]
    qx, m = -math.inf, None
    k = start
    while True:
        a, b = ring.xy[k], ring.xy[ring.nxt[k]]
        if a[1] >= hy >= b[1] and a[1] != b[1]:
            x = a[0] + (hy - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x <= hx and x > qx:
                qx = x
                m = k if a[0] < b[0] else ring.nxt[k]
                if x == hx:
                    break
        k = ring.nxt[k]
        if k == start:
            break
    if m is None:
        return None
    if qx != hx:
        # the ray hit an edge, not a vertex: among ring vertices inside the
        # triangle (hole point, hit point, bridge candidate) take the one at the
        # smallest angle to the ray, so the bridge cannot cross the outline
        mx, my = ring.xy[m]
        tan_min = math.inf
        stop, k = m, m
        while True:
            px, py = ring.xy[k]
            if hx >= px >= mx and hx != px:
                lo = (hx, hy) if hy < my else (qx, hy)
                hi = (qx, hy) if hy < my else (hx, hy)
                if in_tri(lo, (mx, my), hi, (px, py)):
                    t = abs(hy - py) / (hx - px)
                    if ((t < tan_min or (t == tan_min and px > ring.xy[m][0]))
                            and ring.locally_inside(k, (hx, hy))):
                        m, mx, my, tan_min = k, px, py, t
            k = ring.nxt[k]
            if k == stop:
                break
    # splice in as ...m, hole(h..h), m'... - the bridge duplicates both endpoints
    rot = hole_ids[h:] + hole_ids[:h]
    tail = ring.nxt[m]
    chain = [ring.push(v, xy[v]) for v in rot]
    chain.append(ring.push(rot[0], xy[rot[0]]))
    chain.append(ring.push(ring.id[m], ring.xy[m]))
    for a, b in zip([m] + chain, chain + [tail]):
        ring.nxt[a] = b
        ring.prv[b] = a
    return m


def ear_clip(ring, start, count):
    """O(n^2) ear clipping; refuses rather than guess when no ear is left."""
    out = []
    ear = start
    stalls = 0
    while count > 3:
        a, b, c = ring.prv[ear], ear, ring.nxt[ear]
        pa, pb, pc = ring.xy[a], ring.xy[b], ring.xy[c]
        if ar2(pa, pb, pc) > 0:
            x0, x1 = min(pa[0], pb[0], pc[0]), max(pa[0], pb[0], pc[0])
            y0, y1 = min(pa[1], pb[1], pc[1]), max(pa[1], pb[1], pc[1])
            good = True
            k = ring.nxt[c]
            while k != a:
                q = ring.xy[k]
                if (x0 <= q[0] <= x1 and y0 <= q[1] <= y1
                        and in_tri(pa, pb, pc, q) and not ring.convex(k)):
                    good = False
                    break
                k = ring.nxt[k]
            if good:
                out.append((ring.id[a], ring.id[b], ring.id[c]))
                ring.nxt[a] = c
                ring.prv[c] = a
                count -= 1
                ear = ring.nxt[c]
                stalls = 0
                continue
        ear = c
        stalls += 1
        if stalls > count:
            return None
    out.append((ring.id[ring.prv[ear]], ring.id[ear], ring.id[ring.nxt[ear]]))
    return out


def point_in_ring(p, loop, xy):
    inside = False
    n = len(loop)
    for k in range(n):
        a, b = xy[loop[k]], xy[loop[(k + 1) % n]]
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                inside = not inside
    return inside


def triangulate(p):
    """Patch loops -> triangles, or a reason why the patch is left alone."""
    outers, holes = [], []
    for loop in p.loops:
        if len(loop) < 3:
            return None, "smyčka pod 3 vrcholy"
        (outers if ring_area2(loop, p.xy) > 0 else holes).append(loop)
    if not outers:
        return None, "žádný vnější obrys"

    if len(outers) == 1:
        jobs = [(outers[0], holes)]
    else:
        assign = defaultdict(list)
        for hole in holes:
            best = None
            for o in outers:
                if point_in_ring(p.xy[hole[0]], o, p.xy) and (
                        best is None
                        or abs(ring_area2(o, p.xy)) < abs(ring_area2(best, p.xy))):
                    best = o
            if best is None:
                return None, "díra bez rodičovského obrysu"
            assign[id(best)].append(hole)
        jobs = [(o, assign[id(o)]) for o in outers]

    tris = []
    for outer, hs in jobs:
        ring = Ring(outer, p.xy)
        count = len(outer)
        for hole in sorted(hs, key=lambda h: min(p.xy[v][0] for v in h)):
            if merge_hole(ring, 0, hole, p.xy) is None:
                return None, "nepodařilo se přemostit díru"
            count += len(hole) + 2
        t = ear_clip(ring, 0, count)
        if t is None:
            return None, "ear clipping se zasekl"
        tris += t
    return tris, None


# -------------------------------------------------------------- validation ----

def patch_ok(p, tris, bd_ref):
    """Exact integer proof that the new triangles tile the very same area."""
    want = sum(ring_area2(loop, p.xy) for loop in p.loops)
    got = 0
    edges = Counter()
    for a, b, c in tris:
        s = ar2(p.xy[a], p.xy[b], p.xy[c])
        if s < 0:
            return "obrácený výstupní trojúhelník"
        got += s
        edges[(a, b)] += 1
        edges[(b, c)] += 1
        edges[(c, a)] += 1
    if got != want:
        return f"plocha se neshoduje ({got} != {want})"
    if cancel(edges) != bd_ref:
        return "obrys se neshoduje"
    return None


# ------------------------------------------------------------------- main -----

def attempt(faces, p):
    """Loops plus a trial triangulation, or the reason this patch is unusable."""
    bd = patch_boundary(faces, p)
    if not bd:
        return "prázdný obrys"
    loops, why = trace_loops(Counter(bd), p.xy)
    if loops is None:
        return why
    p.loops = loops
    covered = sum(ar2(*(p.xy[v] for v in faces[fi]["v"])) for fi in p.faces)
    if covered != sum(ring_area2(loop, p.xy) for loop in p.loops):
        return "obrys nesouhlasí s plochou trojúhelníků"
    tris, why = triangulate(p)
    if tris is None:
        return why
    return check(p, tris)


def check(p, tris):
    """Compare against the cancelled outline: a loop may contain a zero-width
    spur - two antiparallel edges describing a slit - which encloses nothing and
    which a fresh triangulation has no reason to reproduce."""
    bd_ref = Counter()
    for loop in p.loops:
        for a, b in zip(loop, loop[1:] + loop[:1]):
            bd_ref[(a, b)] += 1
    return patch_ok(p, tris, cancel(bd_ref))


def bisect(faces, p):
    """Cut a patch in two along its longer axis, keeping whole triangles."""
    key = {}
    for fi in p.faces:
        c = [p.xy[v] for v in faces[fi]["v"]]
        key[fi] = (c[0][0] + c[1][0] + c[2][0], c[0][1] + c[1][1] + c[2][1])
    xs = [key[fi][0] for fi in p.faces]
    ys = [key[fi][1] for fi in p.faces]
    ax = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1
    order = sorted(p.faces, key=lambda fi: (key[fi][ax], key[fi][1 - ax], fi))
    half = len(order) // 2
    out = []
    for part in (order[:half], order[half:]):
        q = Patch()
        q.mat, q.xy, q.uv, q.faces = p.mat, p.xy, p.uv, part
        out.append(q)
    return out


def prepare(faces, p, out, reasons, depth=0):
    """Split a patch until every piece triangulates and validates cleanly.

    Ear clipping stalls on outlines that touch themselves, which is the ordinary
    shape of a CSG patch - islands meeting at single vertices. Rather than port
    earcut's diagonal-splitting fallbacks (they delete boundary vertices, which
    is exactly what tears a seam open against the neighbour), just cut the face
    list in half and try again: it always terminates and keeps every vertex.
    Only pairs are given up on, so at most two triangles are ever left behind.
    """
    why = attempt(faces, p)
    if why is None:
        out.append(p)
        return
    if len(p.faces) < 4 or depth > 40:
        reasons[why.split(" (")[0]] += len(p.faces)
        return
    for q in bisect(faces, p):
        prepare(faces, q, out, reasons, depth + 1)


def remesh(pts_l, faces, log):
    pts = np.array(pts_l, dtype=np.float64)
    tri, unit, area, height = face_metrics(pts, faces)
    keep = height >= SLIVER_H
    log(f"zahozeno {int((~keep).sum())} nanometrových třísek "
        f"(plocha {area[~keep].sum():.2e} m²)")
    faces = [f for i, f in enumerate(faces) if keep[i]]
    tri, unit, area, height = face_metrics(pts, faces)
    scale = float(np.linalg.norm(pts.max(0) - pts.min(0)))

    patches, taken, dropped = build_patches(
        pts, faces, tri, unit, area, height, scale, log)

    incident = defaultdict(list)
    for fi, f in enumerate(faces):
        for v in f["v"]:
            incident[v].append(fi)

    reasons = Counter()
    live = []
    for p in patches:
        prepare(faces, p, live, reasons)
    log(f"po dělení: {len(live)} zpracovatelných záplat "
        f"({sum(len(p.faces) for p in live)} trojúhelníků)")
    for p in live:
        p.loops0 = [list(loop) for loop in p.loops]

    # Dropping a shared vertex is only sound if every patch on it succeeds
    # afterwards; a patch that then fails is frozen and the drop is redone
    # without it, so nobody ends up keeping a point its neighbour has lost.
    # Only a round where nothing failed is committed - and the last round drops
    # no vertices at all, so there is always such a round to fall back on.
    frozen, result, budget = set(), {}, 0.0
    ROUNDS = 8
    for k in range(ROUNDS):
        pool = [p for p in live if id(p) not in frozen]
        for p in pool:
            p.loops = [list(loop) for loop in p.loops0]
        if k < ROUNDS - 1:
            dropped_v, budget = drop_redundant(pool, incident)
        else:
            dropped_v, budget = 0, 0.0
            log("mazání vrcholů se neusadilo — poslední průchod bez něj")
        result, bad = {}, []
        for p in pool:
            tris, why = triangulate(p)
            if tris is None:
                bad.append((p, why))
                continue
            why = check(p, tris)
            if why:
                bad.append((p, why))
                continue
            tris = [t for t in tris if ar2(p.xy[t[0]], p.xy[t[1]], p.xy[t[2]]) > 0]
            if len(tris) > len(p.faces) + 2:
                bad.append((p, "retriangulace by přidala trojúhelníky"))
                continue
            result[id(p)] = tris
        if not bad:
            log(f"zbytečné vrcholy na rovných hranách: -{dropped_v}")
            break
        log(f"zamrzlo {len(bad)} záplat, mazání vrcholů opakuji")
        for p, why in bad:
            frozen.add(id(p))
            reasons[why.split(" (")[0]] += len(p.faces)

    new_faces, done = [], set()
    for p in live:
        tris = result.get(id(p))
        if tris is None:
            continue
        for a, b, c in tris:
            new_faces.append({"v": [a, b, c],
                              "uv": [list(p.uv[a]), list(p.uv[b]), list(p.uv[c])],
                              "m": p.mat})
        done.update(p.faces)

    if reasons:
        log("nedotčeno kvůli (v trojúhelnících):")
        for k, v in reasons.most_common():
            log(f"    {v:>6}  {k}")

    out = [f for i, f in enumerate(faces) if i not in done and not dropped[i]]
    out += new_faces
    _, _, sa, sh = face_metrics(pts, out)
    thin = sh < SLIVER_H
    if thin.any():
        log(f"z výstupu zahozeno {int(thin.sum())} nanometrových třísek "
            f"(plocha {sa[thin].sum():.2e} m²)")
        out = [f for i, f in enumerate(out) if not thin[i]]
    return faces, out, budget


def main():
    global COLL_TOL
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for a in sys.argv[1:]:
        if a.startswith("--simplify="):
            COLL_TOL = float(a.split("=", 1)[1])
    if len(args) < 2:
        print(__doc__)
        return 2
    src, dst = args[0], args[1]
    data = json.load(open(src))
    pts_l, faces = data["pts"], data["faces"]
    for f in faces:
        f.setdefault("m", 0)

    def log(s):
        print(s, flush=True)

    log(f"vstup: {len(faces)} trojúhelníků, {len(pts_l)} bodů")
    pts = np.array(pts_l, dtype=np.float64)

    # Each pass coarsens the mesh, which lets the next one keep patches whole
    # that had to be bisected before - so it is run until it stops paying off.
    budget, faces_in, out_faces = 0.0, None, faces
    for k in range(1, 13):
        log(f"--- průchod {k} ---")
        base, out_faces, spent = remesh(pts_l, out_faces, log)
        if faces_in is None:
            faces_in = base
        budget += spent
        log(f"průchod {k}: {len(base)} -> {len(out_faces)} trojúhelníků")
        if len(out_faces) > 0.99 * len(base):
            break

    v0, a0 = signed_volume(pts, faces_in), total_area(pts, faces_in)
    log(f"trojúhelníky: {len(faces_in)} -> {len(out_faces)}  "
        f"(-{(1 - len(out_faces) / len(faces_in)) * 100:.1f} %)")

    remap, new_pts = {}, []
    for f in out_faces:
        nv = []
        for i in f["v"]:
            if i not in remap:
                remap[i] = len(new_pts)
                new_pts.append(pts_l[i])
            nv.append(remap[i])
        f["v"] = nv
    log(f"body:         {len(pts_l)} -> {len(new_pts)}  "
        f"(-{(1 - len(new_pts) / len(pts_l)) * 100:.1f} %)")

    # Every move this run made is bounded: a dropped vertex sits within COLL_TOL
    # of the chord that replaced it. That caps how much area could have shifted
    # (the budget) and, times the model radius, how much volume - so these gates
    # are derived from the guarantee rather than being a hand-picked epsilon.
    npts = np.array(new_pts, dtype=np.float64)
    v1, a1 = signed_volume(npts, out_faces), total_area(npts, out_faces)
    radius = float(np.abs(pts).max())
    da_max = 2 * budget + 1e-9 * a0
    dv_max = budget * radius + 1e-9 * abs(v0)
    dv, da = abs(v1 - v0), abs(a1 - a0)
    dbb = max(np.abs(pts.min(0) - npts.min(0)).max(),
              np.abs(pts.max(0) - npts.max(0)).max())
    log(f"Δplocha {da:.2e} / {da_max:.2e} m² | "
        f"Δobjem {dv:.2e} / {dv_max:.2e} m³ | Δbbox {dbb:.2e} m")
    if da > da_max or dv > dv_max or dbb > 2 * COLL_TOL:
        log("STOP: geometrie se posunula víc, než mazání vrcholů dovoluje "
            "— nic nezapisuji")
        return 1

    json.dump({"flipX": data.get("flipX", True), "pts": new_pts,
               "faces": out_faces, "materials": data.get("materials", [])},
              open(dst, "w"))
    log(f"zapsáno: {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
