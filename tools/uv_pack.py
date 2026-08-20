#!/usr/bin/env python3
"""Rozbali a naskladej UV modelu na ctverec + vodici obrazek pro generovani textury.

Model si prinese vlastni UV do nejakeho hotoveho atlasu. Kdyz ale chces texturu
vygenerovat (treba AI), potrebujes opacne: cistou, husto rovnomernou a naskladanou
UV mapu na ctvercovem listu, kam se da malovat. To dela tohle.

Postup:

  1 ostrovy   Facy se slepi do ostrovu pres sdilene hrany, dokud se jejich
              normaly nerozejdou o vic nez --angle. Rovna supina tak zustane
              jeden ostrov, zakriveny valec se rozpadne na par pasu.
  2 rozbaleni Kazdy ostrov se promitne do roviny sve prumerne normaly a otoci
              podle hlavni osy (PCA), aby jeho obalka byla co nejmensi.
  3 hustota   VSECHNY ostrovy dostanou jedno spolecne meritko metr -> texel, aby
              textura mela po celem modelu stejnou hustotu. Meritko se najde
              binarnim hledanim jako nejvetsi, pri kterem se to jeste vejde.
  4 skladani  Skyline packer, kazdy ostrov smi lezet i na boku (90 stupnu).
  5 gutter    Kolem kazdeho ostrova zustane --pad texelu prazdno ("non-readable
              zone"). Bez toho pri zmensovani mipmap prosakne barva ze sousedniho
              ostrova pres sev.

Kontroluje se, ne odhaduje: zadne UV mimo <0,1>, zadny texel nepatri dvema
ostrovum, a mezi ostrovy je opravdu aspon --pad texelu (merene erozi masky).

    py tools/uv_pack.py model.json out.json [--size=1024] [--pad=8] [--angle=40]

Vystup:
    out.json           model s prepsanymi UV
    out_uv_layout.png  ostrovy + drateny model + cisla, pro cloveka i pro AI
    out_uv_mask.png    bile ostrovy na cerne, pouzitelne jako maska

POZOR: prepsanim UV prestane platit puvodni atlas. Novy model patri k nove
texture, ne k te stare.
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np


# ----------------------------------------------------------------- ostrovy ----

def face_normals(pts, tri):
    n = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-30)[:, None], ln / 2


def build_charts(pts, tri, nrm, max_angle):
    """Spojite skupiny facet, kde se normaly sousedu nerozejdou o vic nez uhel."""
    from collections import defaultdict
    by_edge = defaultdict(list)
    for fi in range(len(tri)):
        for k in range(3):
            a, b = int(tri[fi, k]), int(tri[fi, (k + 1) % 3])
            by_edge[(a, b) if a < b else (b, a)].append(fi)
    parent = list(range(len(tri)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    cos_lim = math.cos(math.radians(max_angle))
    for fl in by_edge.values():
        for i in range(len(fl)):
            for j in range(i + 1, len(fl)):
                a, b = fl[i], fl[j]
                if float(np.dot(nrm[a], nrm[b])) < cos_lim:
                    continue
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[ra] = rb
    groups = defaultdict(list)
    for fi in range(len(tri)):
        groups[find(fi)].append(fi)
    return list(groups.values())


def flatten(pts, tri, nrm, area, faces_idx):
    """Ostrov -> 2D souradnice na vrchol, orientovane podle hlavni osy."""
    w = area[faces_idx]
    n = (nrm[faces_idx] * w[:, None]).sum(axis=0)
    ln = np.linalg.norm(n)
    n = n / ln if ln > 1e-20 else np.array([0.0, 0.0, 1.0])
    helper = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(helper, n)
    e1 /= max(np.linalg.norm(e1), 1e-30)
    e2 = np.cross(n, e1)
    vids = sorted({int(v) for fi in faces_idx for v in tri[fi]})
    P = np.array([[float(pts[v] @ e1), float(pts[v] @ e2)] for v in vids])
    P -= P.mean(axis=0)
    # PCA: nejdelsi osa vodorovne, obalka je pak nejmensi
    if len(P) > 2:
        u, s, vt = np.linalg.svd(P - P.mean(axis=0), full_matrices=False)
        P = P @ vt.T
    P -= P.min(axis=0)
    return {v: P[k] for k, v in enumerate(vids)}, P.max(axis=0)


# ----------------------------------------------------------------- skladani ---

def skyline(sizes, W, H):
    """Skyline bottom-left, kazdy kus smi lezet i na boku. -> [(x,y,rot)] | None."""
    order = sorted(range(len(sizes)), key=lambda i: -max(sizes[i]))
    shelf = [(0, 0, W)]                       # (x, y, sirka) vodorovne segmenty
    out = [None] * len(sizes)
    for i in order:
        best = None
        for rot in (0, 1):
            w, h = sizes[i] if not rot else sizes[i][::-1]
            if w > W or h > H:
                continue
            for si in range(len(shelf)):
                x = shelf[si][0]
                if x + w > W:
                    continue
                y = 0.0
                acc = 0.0
                sj = si
                while sj < len(shelf) and acc < w - 1e-12:
                    y = max(y, shelf[sj][1])
                    acc += shelf[sj][2]
                    sj += 1
                if acc < w - 1e-12 or y + h > H:
                    continue
                cand = (y, x, rot, w, h, si)
                if best is None or (cand[0], cand[1]) < (best[0], best[1]):
                    best = cand
        if best is None:
            return None
        y, x, rot, w, h, _ = best
        out[i] = (x, y, rot)
        # prepsat skyline: nad obsazenym pasem je nova uroven
        ns, cx = [], 0.0
        for (sx, sy, sw) in shelf:
            if sx + sw <= x + 1e-12 or sx >= x + w - 1e-12:
                ns.append((sx, sy, sw))
                continue
            if sx < x:
                ns.append((sx, sy, x - sx))
            ov0, ov1 = max(sx, x), min(sx + sw, x + w)
            ns.append((ov0, y + h, ov1 - ov0))
            if sx + sw > x + w:
                ns.append((x + w, sy, sx + sw - (x + w)))
        ns.sort()
        merged = []
        for seg in ns:
            if merged and abs(merged[-1][1] - seg[1]) < 1e-12 \
               and abs(merged[-1][0] + merged[-1][2] - seg[0]) < 1e-12:
                merged[-1] = (merged[-1][0], merged[-1][1], merged[-1][2] + seg[2])
            else:
                merged.append(seg)
        shelf = merged
    return out


def pack(charts, size, pad):
    """Najdi nejvetsi spolecne meritko, pri kterem se vsechny ostrovy vejdou.

    Sklada se do listu zmenseneho o pad na kazde strane, aby gutter byl i na
    hranici UV - jinak by pri mipmapovani prosakla barva pres okraj listu.
    """
    ext = np.array([c["ext"] for c in charts], dtype=float)
    size = size - 2 * pad
    lo, hi = 1e-9, 1e6
    best = None
    for _ in range(60):
        s = math.sqrt(lo * hi)
        sizes = [(e[0] * s + 2 * pad, e[1] * s + 2 * pad) for e in ext]
        pl = skyline(sizes, size, size)
        if pl is None:
            hi = s
        else:
            lo = s
            best = (s, pl, sizes)
        if hi / lo < 1.0005:
            break
    return best


# ------------------------------------------------------------------ vystup ----

def rasterize(charts, size, scale, place, pad):
    """Maska ostrovu (indexy+1) pro kontrolu prekryvu a odstupu."""
    lab = np.zeros((size, size), np.int32)
    for ci, c in enumerate(charts):
        x, y, rot = place[ci]
        for fi, corners in c["tris"]:
            p = np.array([c["uv2"][v] for v in corners]) * scale
            if rot:
                p = p[:, ::-1]
            p += np.array([x + pad, y + pad])
            x0 = max(int(np.floor(p[:, 0].min())), 0)
            x1 = min(int(np.ceil(p[:, 0].max())) + 1, size)
            y0 = max(int(np.floor(p[:, 1].min())), 0)
            y1 = min(int(np.ceil(p[:, 1].max())) + 1, size)
            if x1 <= x0 or y1 <= y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
            d = np.stack([gx, gy], axis=2) - p[0]
            e1, e2 = p[1] - p[0], p[2] - p[0]
            den = e1[0] * e2[1] - e1[1] * e2[0]
            if abs(den) < 1e-12:
                continue
            a = (d[..., 0] * e2[1] - d[..., 1] * e2[0]) / den
            b = (e1[0] * d[..., 1] - e1[1] * d[..., 0]) / den
            m = (a >= -1e-9) & (b >= -1e-9) & (a + b <= 1 + 1e-9)
            sub = lab[y0:y1, x0:x1]
            sub[m] = ci + 1
    return lab


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opt = {"size": 1024, "pad": 8, "angle": 40.0}
    for a in sys.argv[1:]:
        if a.startswith("--"):
            k, _, v = a[2:].partition("=")
            if k in opt:
                opt[k] = float(v) if k == "angle" else int(v)
    if len(args) < 2:
        print(__doc__)
        return 2
    size, pad = int(opt["size"]), int(opt["pad"])

    d = json.load(open(args[0]))
    pts = np.array(d["pts"], dtype=float)
    faces = d["faces"]
    tri = np.array([f["v"] for f in faces])
    nrm, area = face_normals(pts, tri)
    groups = build_charts(pts, tri, nrm, opt["angle"])
    print(f"facet {len(faces)}, ostrovů {len(groups)} (mez úhlu {opt['angle']:.0f}°)")

    charts = []
    for g in groups:
        uv2, ext = flatten(pts, tri, nrm, area, g)
        charts.append({"faces": g, "uv2": uv2, "ext": ext,
                       "tris": [(fi, [int(v) for v in tri[fi]]) for fi in g],
                       "area3d": float(area[g].sum())})

    got = pack(charts, size, pad)
    if not got:
        print("STOP: nevejde se ani při nejmenším měřítku — zvyš --size")
        return 1
    scale, place, sizes = got
    place = [(x + pad, y + pad, r) for (x, y, r) in place]   # okraj listu
    inner = size - 2 * pad
    used = sum(s[0] * s[1] for s in sizes)
    a3 = sum(c["area3d"] for c in charts)
    print(f"měřítko {scale:.1f} texelů/m  ({1000.0/scale:.3f} mm na texel)")
    print(f"obsazeno obálkami {used/(inner*inner)*100:.1f} % plochy k dispozici "
          f"({inner}x{inner} z {size}x{size}), gutter {pad} texelů i u hranice")
    print(f"povrch modelu {a3*1e4:.2f} cm², průměrně "
          f"{a3*scale*scale/(size*size)*100:.1f} % listu je skutečná plocha")

    # prepsat UV
    for ci, c in enumerate(charts):
        x, y, rot = place[ci]
        for fi, corners in c["tris"]:
            out = []
            for v in corners:
                p = c["uv2"][v] * scale
                p = np.array([p[1], p[0]]) if rot else p
                out.append([float((p[0] + x + pad) / size),
                            float((p[1] + y + pad) / size)])
            faces[fi]["uv"] = out

    bad = [t for f in faces for t in f["uv"] if not (0.0 <= t[0] <= 1.0 and 0.0 <= t[1] <= 1.0)]
    print(f"UV mimo <0,1>: {len(bad)}")

    lab = rasterize(charts, size, scale, place, pad)
    # prekryv: kazdy texel smi patrit nejvys jednomu ostrovu -> hlidame pres
    # samostatne masky, protoze v lab by prepis nebyl videt
    over = 0
    acc = np.zeros((size, size), np.int32)
    for ci in range(len(charts)):
        one = rasterize([charts[ci]], size, scale, [place[ci]], pad) > 0
        over += int((acc & one).sum())
        acc |= one.astype(np.int32)
    print(f"texelů nárokovaných dvěma ostrovy: {over}")

    from scipy import ndimage
    dist = ndimage.distance_transform_edt(lab == 0)
    touch = 0
    for ci in range(len(charts)):
        one = (lab == ci + 1)
        if not one.any():
            continue
        ring = ndimage.binary_dilation(one, np.ones((3, 3), bool), iterations=pad)
        other = (lab > 0) & (lab != ci + 1)
        touch += int((ring & other).sum())
    print(f"porušení gutteru ({pad} texelů): {touch}")

    json.dump({"flipX": d.get("flipX", True), "pts": d["pts"], "faces": faces,
               "materials": d.get("materials", [])},
              open(args[1], "w"), separators=(",", ":"))
    print(f"zapsáno: {args[1]}")

    from PIL import Image, ImageDraw
    stem = args[1].rsplit(".", 1)[0]
    mask = Image.fromarray(((lab > 0) * 255).astype(np.uint8)).convert("L")
    mask.save(stem + "_uv_mask.png")
    lay = Image.new("RGB", (size, size), (10, 10, 12))
    dr = ImageDraw.Draw(lay)
    fill = np.zeros((size, size, 3), np.uint8)
    fill[lab > 0] = (150, 150, 155)
    lay = Image.fromarray(np.maximum(np.array(lay), fill))
    dr = ImageDraw.Draw(lay)
    for ci, c in enumerate(charts):
        x, y, rot = place[ci]
        for fi, corners in c["tris"]:
            p = np.array([c["uv2"][v] for v in corners]) * scale
            if rot:
                p = p[:, ::-1]
            p += np.array([x + pad, y + pad])
            dr.polygon([tuple(q) for q in p], outline=(70, 70, 76))
        cx = x + pad + sizes[ci][0] / 2 - pad
        cy = y + pad + sizes[ci][1] / 2 - pad
        dr.text((cx, cy), str(ci), fill=(255, 220, 60))
    lay.save(stem + "_uv_layout.png")
    print(f"zapsáno: {stem}_uv_mask.png, {stem}_uv_layout.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
