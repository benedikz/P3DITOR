#!/usr/bin/env python3
"""Prove two editor .json meshes are the same object, independently of the tool
that produced the second one.

Two checks, neither of which trusts the optimizer's own bookkeeping:

  rays    tens of thousands of random rays fired from outside; the first hit must
          land at the same distance on both meshes. Catches any change in shape,
          however local, that an outside observer could reach.

  pixels  both meshes rendered textured with a z-buffer from several directions
          and compared per pixel. Catches UV changes and shading differences that
          a ray test cannot see - a retriangulated flat patch is only truly
          lossless if it paints identical texels.

Usage:
    py tools/verify_json.py a.json b.json [textura.png] [--out=diff.png] [--ray-tol=1e-6]
"""
from __future__ import annotations

import json
import sys

import numpy as np

RAYS = 40000
RAY_TOL = 1e-7        # m; first-hit distance must agree this closely - raise it
                      # to match planar_remesh's --tol when that was loosened
RES = 900             # px per rendered view
# A one-pixel dither along edges is inherent to comparing two triangulations;
# only differences that survive erosion - i.e. cover real area - count as a fault.


def load(path):
    d = json.load(open(path))
    pts = np.array(d["pts"], dtype=np.float64)
    tri = np.array([f["v"] for f in d["faces"]], dtype=np.int64)
    uv = np.array([f["uv"] for f in d["faces"]], dtype=np.float64)
    return pts, tri, uv


# ------------------------------------------------------------------- rays -----

def grid_of(mesh):
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from strip_hidden import Grid
    pts, tri, _ = mesh
    return Grid(pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]])


def check_rays(a, b, log):
    ga, gb = grid_of(a), grid_of(b)
    lo, hi = ga.lo, ga.hi
    centre, span = (lo + hi) / 2, float(np.linalg.norm(hi - lo))
    rng = np.random.default_rng(20260819)
    worst, bad, hits = 0.0, 0, 0
    for _ in range(RAYS):
        u = rng.normal(size=3)
        u /= np.linalg.norm(u)
        o = centre + u * span
        d = lo + rng.random(3) * (hi - lo) - o
        d /= np.linalg.norm(d)
        ta, tb = ga.hit_t(o, d), gb.hit_t(o, d)
        if ta is None and tb is None:
            continue
        if (ta is None) != (tb is None):
            bad += 1
            continue
        hits += 1
        worst = max(worst, abs(ta - tb))
        if abs(ta - tb) > RAY_TOL:
            bad += 1
    log(f"paprsky: {RAYS}, zasáhlo {hits}, "
        f"max Δ prvního zásahu {worst:.2e} m, rozporů {bad}")
    return bad == 0


# ------------------------------------------------------------------ pixels ----

VIEWS = [
    ("zpředu",  np.array([0.0, 0.0, 1.0])),
    ("zezadu",  np.array([0.0, 0.0, -1.0])),
    ("zprava",  np.array([1.0, 0.0, 0.0])),
    ("zleva",   np.array([-1.0, 0.0, 0.0])),
    ("zvrchu",  np.array([0.0, 1.0, 0.0])),
    ("zespodu", np.array([0.0, -1.0, 0.0])),
    ("kosmo",   np.array([0.6, 0.5, 0.62])),
    ("kosmo2",  np.array([-0.55, 0.4, -0.73])),
]


def basis(n):
    n = n / np.linalg.norm(n)
    a = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    r = np.cross(a, n)
    r /= np.linalg.norm(r)
    return r, np.cross(n, r), n


def render(mesh, tex, eye, lo, hi):
    """Flat-shaded, texture-mapped z-buffer render; the same maths as the game's
    rasterizer as far as anything a retriangulation could disturb is concerned."""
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

    zbuf = np.full((RES, RES), -np.inf)
    img = np.zeros((RES, RES, 3), dtype=np.uint8)
    th, tw = (tex.shape[0], tex.shape[1]) if tex is not None else (1, 1)

    for t in range(len(tri)):
        i0, i1, i2 = tri[t]
        xs = np.array([X[i0], X[i1], X[i2]])
        ys = np.array([Y[i0], Y[i1], Y[i2]])
        zs = np.array([Z[i0], Z[i1], Z[i2]])
        # back faces are drawn too: the visual LOD is a two-sided shell
        area = (xs[1]-xs[0]) * (ys[2]-ys[0]) - (ys[1]-ys[0]) * (xs[2]-xs[0])
        if area == 0:
            continue
        if area < 0:
            xs, ys, zs = xs[::-1], ys[::-1], zs[::-1]
            uvt = uv[t][::-1]
            area = -area
        else:
            uvt = uv[t]
        x0, x1 = int(np.floor(xs.min())), int(np.ceil(xs.max())) + 1
        y0, y1 = int(np.floor(ys.min())), int(np.ceil(ys.max())) + 1
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, RES), min(y1, RES)
        if x1 <= x0 or y1 <= y0:
            continue
        px, py = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w0 = ((xs[1]-xs[0]) * (py-ys[0]) - (ys[1]-ys[0]) * (px-xs[0])) / area
        w1 = ((xs[2]-xs[1]) * (py-ys[1]) - (ys[2]-ys[1]) * (px-xs[1])) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not inside.any():
            continue
        z = w1 * zs[0] + w2 * zs[1] + w0 * zs[2]
        sub = zbuf[y0:y1, x0:x1]
        win = inside & (z > sub)
        if not win.any():
            continue
        sub[win] = z[win]
        if tex is not None:
            uu = w1 * uvt[0][0] + w2 * uvt[1][0] + w0 * uvt[2][0]
            vv = w1 * uvt[0][1] + w2 * uvt[1][1] + w0 * uvt[2][1]
            tx = np.clip((uu * tw).astype(np.int32), 0, tw - 1)
            ty = np.clip((vv * th).astype(np.int32), 0, th - 1)
            col = tex[ty, tx]
        else:
            col = np.full(w0.shape + (3,), 200, dtype=np.uint8)
        img[y0:y1, x0:x1][win] = col[win]
    return img


def check_pixels(a, b, tex, log, out):
    """Differing pixels are counted, but the verdict is on their shape.

    Two triangulations of the same surface round edge pixels differently, so a
    one-pixel dither along every silhouette and slot edge is expected and means
    nothing. A genuine difference - a face that moved, a warped UV, a polygon
    that went missing - always paints a patch several pixels across. So the test
    erodes the difference mask: a hairline vanishes, a real region survives.
    """
    from scipy import ndimage
    lo = np.minimum(a[0].min(0), b[0].min(0))
    hi = np.maximum(a[0].max(0), b[0].max(0))
    worst, total, solid = 0, 0, 0
    panels = []
    for name, eye in VIEWS:
        ia = render(a, tex, eye, lo, hi)
        ib = render(b, tex, eye, lo, hi)
        d = np.abs(ia.astype(np.int16) - ib.astype(np.int16)).max(axis=2)
        core = ndimage.binary_erosion(d > 0, np.ones((3, 3), bool))
        n, mx, s = int((d > 0).sum()), int(d.max()), int(core.sum())
        total += n
        solid += s
        worst = max(worst, mx)
        log(f"  {name:<8} rozdílných pixelů {n:>7} / {RES*RES}, "
            f"z toho plošných {s:>5}, max odchylka kanálu {mx}")
        panels.append((ia, ib, d))
    if out:
        from PIL import Image
        rows = []
        for ia, ib, d in panels:
            hl = np.stack([np.minimum(255, d * 8), np.zeros_like(d),
                           np.zeros_like(d)], axis=2).astype(np.uint8)
            rows.append(np.concatenate([ia, ib, np.maximum(ia // 3, hl)], axis=1))
        Image.fromarray(np.concatenate(rows, axis=0)).save(out)
        log(f"  srovnání zapsáno: {out}")
    log(f"pixely: {total} rozdílných celkem, z toho plošných {solid} "
        f"(musí být 0), největší odchylka kanálu {worst}")
    return solid == 0


def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    out = None
    global RAY_TOL
    for x in sys.argv[1:]:
        if x.startswith("--out"):
            out = x.split("=", 1)[1] if "=" in x else "diff.png"
        if x.startswith("--ray-tol="):
            RAY_TOL = float(x.split("=", 1)[1])
    if len(args) < 2:
        print(__doc__)
        return 2
    a, b = load(args[0]), load(args[1])
    tex = None
    if len(args) > 2:
        from PIL import Image
        tex = np.array(Image.open(args[2]).convert("RGB"))

    def log(s):
        print(s, flush=True)

    log(f"A: {len(a[1])} trojúhelníků, {len(a[0])} bodů")
    log(f"B: {len(b[1])} trojúhelníků, {len(b[0])} bodů")
    ok_r = check_rays(a, b, log)
    ok_p = check_pixels(a, b, tex, log, out)
    log("VERDIKT: " + ("shoda — vizuálně identické" if ok_r and ok_p
                       else "ROZDÍL — nesouhlasí"))
    return 0 if (ok_r and ok_p) else 1


if __name__ == "__main__":
    sys.exit(main())
