#!/usr/bin/env python3
"""Strip geometry a ray from outside can never hit.

A face stays when at least one ray from one of its sample points escapes the
mesh; a face whose every sampled ray is blocked is interior and gets removed.
This is deliberately lossy INSIDE the model - the outside is then verified by
firing tens of thousands of random external rays against the original and the
stripped mesh: every first hit must land at the same distance, otherwise the
tool refuses to write.

Usage:
    py tools/strip_hidden.py in.json out.json
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np

EPS_OFFSET = 1e-5        # m; start rays just off the surface
GRID = 48                # voxel grid resolution along the longest axis
VALIDATION_RAYS = 40000
VALIDATION_TOL = 1e-6    # m; first-hit distance must match


def build_dirs(levels):
    """Hemisphere directions in local frame (z = normal)."""
    dirs = [(0.0, 0.0, 1.0)]
    for elev_deg, count in levels:
        z = math.sin(math.radians(elev_deg))
        r = math.cos(math.radians(elev_deg))
        for i in range(count):
            a = 2*math.pi*(i + (elev_deg % 1.0))/count
            dirs.append((r*math.cos(a), r*math.sin(a), z))
    return np.array(dirs)

DIRS_QUICK = build_dirs([(50, 6)])
DIRS_FULL = build_dirs([(65, 6), (40, 10), (18, 14)])


class Grid:
    def __init__(self, v0, v1, v2):
        self.v0, self.e1, self.e2 = v0, v1 - v0, v2 - v0
        lo = np.minimum(np.minimum(v0, v1), v2)
        hi = np.maximum(np.maximum(v0, v1), v2)
        self.lo = lo.min(axis=0) - 1e-6
        self.hi = hi.max(axis=0) + 1e-6
        span = self.hi - self.lo
        self.res = np.maximum(1, (GRID*span/span.max()).astype(int))
        self.cell = span/self.res
        self.cells = {}
        clo = np.clip(((lo - self.lo)/self.cell).astype(int), 0, self.res-1)
        chi = np.clip(((hi - self.lo)/self.cell).astype(int), 0, self.res-1)
        for t in range(len(v0)):
            for x in range(clo[t, 0], chi[t, 0]+1):
                for y in range(clo[t, 1], chi[t, 1]+1):
                    for z in range(clo[t, 2], chi[t, 2]+1):
                        self.cells.setdefault((x, y, z), []).append(t)
        self.cells = {k: np.array(v) for k, v in self.cells.items()}

    def hit_t(self, o, d, skip=-1):
        """Distance to the first intersection along d, or None when the ray escapes."""
        lo, hi, cell, res = self.lo, self.hi, self.cell, self.res
        # vstup do mrizky
        t0 = 0.0
        for k in range(3):
            if d[k] != 0:
                ta, tb = (lo[k]-o[k])/d[k], (hi[k]-o[k])/d[k]
                if ta > tb:
                    ta, tb = tb, ta
                t0 = max(t0, ta) if (o[k] < lo[k] or o[k] > hi[k]) else t0
            elif o[k] < lo[k] or o[k] > hi[k]:
                return None
        p = o + d*(t0 + 1e-9)
        if np.any(p < lo) or np.any(p > hi):
            if t0 == 0.0:
                pass
            else:
                return None
        ijk = np.clip(((p - lo)/cell).astype(int), 0, res-1)
        step = np.where(d > 0, 1, -1)
        inv = np.where(d != 0, 1.0/np.where(d == 0, 1, d), np.inf)
        nxt = ((ijk + (step > 0)) * cell + lo - o) * inv
        nxt = np.where(np.isfinite(nxt), nxt, np.inf)
        delta = np.abs(cell * inv)
        seen = set()
        for _ in range(int(res.sum())*3):
            key = (ijk[0], ijk[1], ijk[2])
            t_exit = float(nxt.min())
            if key in self.cells and key not in seen:
                seen.add(key)
                ids = self.cells[key]
                t = self._moller(o, d, ids, skip)
                if t is not None and t <= t_exit + 1e-9:
                    return t
            ax = int(np.argmin(nxt))
            ijk[ax] += step[ax]
            if ijk[ax] < 0 or ijk[ax] >= res[ax]:
                return None
            nxt[ax] += delta[ax]
        return None

    def _moller(self, o, d, ids, skip):
        v0, e1, e2 = self.v0[ids], self.e1[ids], self.e2[ids]
        p = np.cross(d, e2)
        det = np.einsum('ij,ij->i', e1, p)
        ok = np.abs(det) > 1e-14
        inv = np.where(ok, 1.0/np.where(ok, det, 1), 0)
        tv = o - v0
        u = np.einsum('ij,ij->i', tv, p)*inv
        q = np.cross(tv, e1)
        v = np.einsum('j,ij->i', d, q)*inv
        t = np.einsum('ij,ij->i', e2, q)*inv
        mask = ok & (u >= -1e-9) & (v >= -1e-9) & (u+v <= 1+1e-9) & (t > 1e-7)
        if skip >= 0:
            mask &= (ids != skip)
        if not mask.any():
            return None
        return float(t[mask].min())


def frame(n):
    a = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(n, a)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(n, e1)


def face_visible(grid, tri_id, corners, n, dirs):
    e1, e2 = frame(n)
    world = dirs[:, 0:1]*e1 + dirs[:, 1:2]*e2 + dirs[:, 2:3]*n
    c = corners.mean(axis=0)
    samples = [c] + [0.5*(corners[i]+corners[(i+1) % 3]) for i in range(3)]
    for p in samples:
        o = p + n*EPS_OFFSET
        for d in world:
            if grid.hit_t(o, d, skip=tri_id) is None:
                return True
    return False


def main():
    src, dst = sys.argv[1], sys.argv[2]
    data = json.load(open(src))
    pts = np.array(data["pts"], dtype=np.float64)
    faces = data["faces"]
    for f in faces:
        f.setdefault("m", 0)
    tri = np.array([f["v"] for f in faces])
    v0, v1, v2 = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    ns = np.cross(v1-v0, v2-v0)
    lens = np.linalg.norm(ns, axis=1)
    grid = Grid(v0, v1, v2)
    print(f"trojúhelníků: {len(faces)}, mřížka {tuple(grid.res)}", flush=True)

    visible = np.zeros(len(faces), dtype=bool)
    corners = np.stack([v0, v1, v2], axis=1)
    for phase, dirs in (("rychlá", DIRS_QUICK), ("plná", DIRS_FULL)):
        todo = np.nonzero(~visible & (lens > 1e-12))[0]
        for i, t in enumerate(todo):
            n = ns[t]/lens[t]
            if face_visible(grid, int(t), corners[t], n, dirs):
                visible[t] = True
            elif face_visible(grid, int(t), corners[t], -n, dirs):
                visible[t] = True     # videt jen zezadu - v DayZ shellu se kresli i tak
            if i % 5000 == 4999:
                print(f"  {phase}: {i+1}/{len(todo)}, viditelných zatím {int(visible.sum())}", flush=True)
        print(f"fáze {phase}: viditelných {int(visible.sum())}/{len(faces)}", flush=True)

    kept = [f for i, f in enumerate(faces) if visible[i]]
    print(f"odstraněno {len(faces)-len(kept)} skrytých trojúhelníků", flush=True)

    # validace: nahodne externi paprsky musi videt presne totez
    ktri = np.array([f["v"] for f in kept])
    kgrid = Grid(pts[ktri[:, 0]], pts[ktri[:, 1]], pts[ktri[:, 2]])
    rng = np.random.default_rng(7)
    center, span = (grid.lo+grid.hi)/2, float(np.linalg.norm(grid.hi-grid.lo))
    worst = 0.0
    bad = 0
    for _ in range(VALIDATION_RAYS):
        u = rng.normal(size=3)
        u /= np.linalg.norm(u)
        o = center + u*span
        target = grid.lo + rng.random(3)*(grid.hi-grid.lo)
        d = target - o
        d /= np.linalg.norm(d)
        t0 = grid.hit_t(o, d)
        t1 = kgrid.hit_t(o, d)
        if t0 is None and t1 is None:
            continue
        if (t0 is None) != (t1 is None):
            bad += 1
            continue
        diff = abs(t0-t1)
        worst = max(worst, diff)
        if diff > VALIDATION_TOL:
            bad += 1
    print(f"validace: {VALIDATION_RAYS} paprsků, max Δ prvního zásahu {worst:.2e} m, rozporů {bad}", flush=True)
    if bad:
        print("STOP: zvenku by byl vidět rozdíl — nic nezapisuji")
        return 1

    remap, new_pts = {}, []
    for f in kept:
        nv = []
        for i in f["v"]:
            if i not in remap:
                remap[i] = len(new_pts)
                new_pts.append(data["pts"][i])
            nv.append(remap[i])
        f["v"] = nv
    json.dump({"flipX": data.get("flipX", True), "pts": new_pts, "faces": kept,
               "materials": data.get("materials", [])}, open(dst, "w"))
    print(f"zapsáno: {dst}  ({len(faces)} -> {len(kept)} trojúhelníků, "
          f"-{(1-len(kept)/len(faces))*100:.1f} %)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
