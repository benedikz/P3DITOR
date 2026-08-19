#!/usr/bin/env python3
"""Does the baked normal map still shade like the geometry it replaced?

verify_json cannot answer this: it compares albedo, and a flattened engraving has
exactly the albedo it had before - the whole point of baking is that the shape
now lives in the normal map. So this renders both meshes *lit*, the original with
its geometric normals and the flattened one with its normals perturbed by the
nohq, and compares the shading.

The comparison is deliberately loose. A normal map cannot reproduce a real recess
at grazing angles - no parallax, no self-occlusion - so the two will never match
pixel for pixel. What it checks is that the engraving still reads: that the
lettering shows up with roughly the contrast it had, rather than vanishing into
flat panel or blowing out.

Usage:
    py tools/verify_nohq.py geometry.json flat.json nohq.png [--out=cmp.png]
"""
from __future__ import annotations

import json
import sys

import numpy as np

RES = 700
LIGHT = np.array([0.35, 0.55, 0.75])


def load(path):
    d = json.load(open(path))
    return (np.array(d["pts"], dtype=np.float64),
            np.array([f["v"] for f in d["faces"]], dtype=np.int64),
            np.array([f["uv"] for f in d["faces"]], dtype=np.float64))


def basis(n):
    n = n / np.linalg.norm(n)
    a = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    r = np.cross(a, n)
    r /= np.linalg.norm(r)
    return r, np.cross(n, r), n


def shade(mesh, eye, lo, hi, nrm=None):
    """Lit render. With nrm, the face normal is perturbed per pixel by the map."""
    pts, tri, uv = mesh
    r, up, n = basis(eye)
    P = np.c_[pts @ r, pts @ up, pts @ n]
    c = (lo + hi) / 2
    cc = np.array([c @ r, c @ up, c @ n])
    half = float(np.linalg.norm(hi - lo)) / 2 * 1.05
    sc = (RES - 2) / (2 * half)
    X = (P[:, 0] - cc[0]) * sc + RES / 2
    Y = RES / 2 - (P[:, 1] - cc[1]) * sc
    Z = P[:, 2] - cc[2]
    L = LIGHT / np.linalg.norm(LIGHT)

    a3, b3, c3 = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    fn = np.cross(b3 - a3, c3 - a3)
    fl = np.linalg.norm(fn, axis=1)
    zbuf = np.full((RES, RES), -np.inf)
    img = np.zeros((RES, RES), np.float32)
    th, tw = (nrm.shape[0], nrm.shape[1]) if nrm is not None else (1, 1)

    for t in range(len(tri)):
        if fl[t] <= 0:
            continue
        i0, i1, i2 = tri[t]
        xs = np.array([X[i0], X[i1], X[i2]])
        ys = np.array([Y[i0], Y[i1], Y[i2]])
        zs = np.array([Z[i0], Z[i1], Z[i2]])
        order = (0, 1, 2)
        ar = (xs[1]-xs[0])*(ys[2]-ys[0]) - (ys[1]-ys[0])*(xs[2]-xs[0])
        if ar == 0:
            continue
        face = fn[t] / fl[t]
        if ar < 0:
            xs, ys, zs = xs[::-1], ys[::-1], zs[::-1]
            order = (2, 1, 0)
            ar = -ar
            face = -face
        x0, x1 = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max()))+1, RES)
        y0, y1 = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max()))+1, RES)
        if x1 <= x0 or y1 <= y0:
            continue
        px, py = np.meshgrid(np.arange(x0, x1)+0.5, np.arange(y0, y1)+0.5)
        w0 = ((xs[1]-xs[0])*(py-ys[0]) - (ys[1]-ys[0])*(px-xs[0]))/ar
        w1 = ((xs[2]-xs[1])*(py-ys[1]) - (ys[2]-ys[1])*(px-xs[1]))/ar
        w2 = 1 - w0 - w1
        ins = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not ins.any():
            continue
        z = w1*zs[0] + w2*zs[1] + w0*zs[2]
        sub = zbuf[y0:y1, x0:x1]
        win = ins & (z > sub)
        if not win.any():
            continue
        sub[win] = z[win]
        if nrm is None:
            lit = np.full(w0.shape, max(0.0, float(np.dot(face, L))))
        else:
            t0, t1, t2 = (uv[t][order[0]], uv[t][order[1]], uv[t][order[2]])
            uu = w1*t0[0] + w2*t1[0] + w0*t2[0]
            vv = w1*t0[1] + w2*t1[1] + w0*t2[1]
            tx = np.clip((uu*tw).astype(np.int32), 0, tw-1)
            ty = np.clip((vv*th).astype(np.int32), 0, th-1)
            tn = nrm[ty, tx]                       # tangent space, unit
            # tangent frame from the face's own UV gradient
            e1, e2 = b3[t]-a3[t], c3[t]-a3[t]
            du1 = uv[t][1] - uv[t][0]
            du2 = uv[t][2] - uv[t][0]
            det = du1[0]*du2[1] - du1[1]*du2[0]
            if abs(det) < 1e-20:
                lit = np.full(w0.shape, max(0.0, float(np.dot(face, L))))
            else:
                T = (e1*du2[1] - e2*du1[1])/det
                B = (e2*du1[0] - e1*du2[0])/det
                T /= max(np.linalg.norm(T), 1e-30)
                B /= max(np.linalg.norm(B), 1e-30)
                world = (tn[..., 0:1]*T + tn[..., 1:2]*B + tn[..., 2:3]*face)
                world /= np.maximum(np.linalg.norm(world, axis=2, keepdims=True), 1e-30)
                lit = np.clip(world @ L, 0, None)
        img[y0:y1, x0:x1][win] = lit[win]
    return img


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = None
    for a in sys.argv[1:]:
        if a.startswith("--out"):
            out = a.split("=", 1)[1] if "=" in a else "cmp.png"
    if len(args) < 3:
        print(__doc__)
        return 2
    from PIL import Image
    geo, flat = load(args[0]), load(args[1])
    nrm = np.array(Image.open(args[2]).convert("RGB")).astype(np.float32)
    nrm = nrm/127.5 - 1.0
    nrm /= np.maximum(np.linalg.norm(nrm, axis=2, keepdims=True), 1e-9)

    lo = np.minimum(geo[0].min(0), flat[0].min(0))
    hi = np.maximum(geo[0].max(0), flat[0].max(0))
    for a in sys.argv[1:]:
        if a.startswith("--box="):
            x, y, z, r = (float(t) for t in a.split("=", 1)[1].split(","))
            lo = np.array([x - r, y - r, z - r])
            hi = np.array([x + r, y + r, z + r])
    views = [("zpředu", np.array([0.05, 0.1, 1.0])),
             ("zezadu", np.array([-0.05, 0.1, -1.0])),
             ("kosmo", np.array([0.6, 0.45, 0.66]))]
    panels = []
    print(f"{'pohled':<8} {'kontrast geom.':>15} {'kontrast nohq':>14} "
          f"{'korelace':>9}")
    for name, eye in views:
        a = shade(geo, eye, lo, hi)
        b = shade(flat, eye, lo, hi, nrm)
        m = (a > 0) | (b > 0)
        sa, sb = a[m].std(), b[m].std()
        cc = np.corrcoef(a[m], b[m])[0, 1] if m.sum() > 10 else float("nan")
        print(f"{name:<8} {sa:>15.4f} {sb:>14.4f} {cc:>9.3f}")
        panels.append(np.concatenate([a, b, np.abs(a-b)], axis=1))
    if out:
        sheet = np.concatenate(panels, axis=0)
        Image.fromarray((np.clip(sheet, 0, 1)*255).astype(np.uint8)).save(out)
        print(f"zapsáno: {out}  (geometrie | nohq | rozdíl)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
