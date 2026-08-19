#!/usr/bin/env python3
"""Move engraved detail out of the mesh and into the normal map.

On the cassette player some 40 % of the triangles are lettering cut a millimetre
into flat panels: features a few millimetres across that together cover 1.2 % of
the surface. The colour atlas already draws that lettering, so the geometry is
mostly duplicating it. What only the geometry carries is the depth - and the
normal map is a flat 128,128,255, completely unused, so the depth has somewhere
to go at no polygon cost.

    py tools/engrave.py find    model.json
    py tools/engrave.py bake    model.json nohq_in.png nohq_out.png [--flip-green]
    py tools/engrave.py flatten model.json out.json

!! NEFUNKČNÍ - `flatten` neprojde verify_json a nesmí se použít na model. !!

Tři pokusy, tři selhání, každé zachycené verifikací. Klasifikace po vrcholech
nemá jak zaručit, že to, co placatí, je *uzavřený* výřez: bere i vrcholy, jejichž
sousedé zařazení nejsou, a tím trhá povrch. Naměřeno proti originálu:

  bez limitu velikosti   1166 rozporů paprsků, max Δ 14,3 cm, 17241 plošných px
  s limitem 6 mm          122 rozporů paprsků, max Δ  9,2 cm,  3590 plošných px

`find` a `bake` jsou k něčemu (bake čte jen hloubky, netrhá nic). Cesta, která by
byla korektní, je po dírách: smazat uzavřený výřez a jeho obrubu zatriangulovat -
ale to potřebuje spolehlivě sledovat smyčky nosných ploch, a to na téhle síti
padalo u většiny rovin.

Bake first: flattening destroys the geometry the bake reads from.

The one thing that cannot be checked here is the green channel: whether Arma reads
tangent-space Y up or down decides whether the engraving reads as cut in or raised
out, and it is a coin flip until someone looks at it in game. Hence --flip-green,
so correcting it is one rerun rather than a rewrite.

Both work off one classification, and it is per vertex rather than per feature.
Identifying recesses as connected islands does not survive this mesh - letters cut
into two panels 2 mm apart join into a single island through the step between
them, and that island is a recess of neither plane. Instead each vertex is asked
which load-bearing plane it sits closest behind, and vertices belonging to a
load-bearing plane themselves, or touching a face on a different one, are left
out. That keeps the step walls and every real opening while catching the
engraving, without ever having to trace a loop.

Flattening then just moves those vertices onto their plane. The recess floors
become coplanar with the panel and merge into it; the walls, being perpendicular,
collapse to zero area and planar_remesh drops them. Nothing is deleted here, so
the mesh cannot come apart - run planar_remesh afterwards to collect the saving.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict

import numpy as np

import planar_remesh as pr
from snap_planes import assign_planes

PARENT_MIN = 2e-4     # m^2; a plane holding at least this much area is shell
MAX_DEPTH = 3e-3      # m; deeper than this is a real cavity, not engraving
ON_TOL = 5e-6         # m; distance at which a vertex counts as on a plane
MARGIN = 1e-4         # m; how far outside a plane's extent still counts as over it
MAX_SPAN = 6e-3       # m; wider than this across and it is a panel, not lettering


def classify(pts, faces, log):
    """Per vertex: which shell plane it is engraved into, and how deep.

    Returns (target, depth) with target -1 where the vertex is not engraving.
    """
    _, unit, area, _ = pr.face_metrics(pts, faces)
    plane_of, planes = assign_planes(pts, faces, log)

    by_plane = defaultdict(list)
    for fi, k in enumerate(plane_of):
        if k >= 0:
            by_plane[k].append(fi)

    # A plane is load-bearing when it holds one large *connected* patch, not when
    # its faces merely add up: the floors of forty engraved letters share a plane
    # and sum to more than a panel, while each of them is tiny.
    by_edge = defaultdict(list)
    for fi, f in enumerate(faces):
        v = f["v"]
        for k in range(3):
            a, b = v[k], v[(k + 1) % 3]
            by_edge[(a, b) if a < b else (b, a)].append(fi)

    shell = []
    for k, fl in by_plane.items():
        mine = set(fl)
        seen, biggest = set(), 0.0
        for s in fl:
            if s in seen:
                continue
            stack, tot = [s], 0.0
            seen.add(s)
            while stack:
                fi = stack.pop()
                tot += area[fi]
                v = faces[fi]["v"]
                for t in range(3):
                    a, b = v[t], v[(t + 1) % 3]
                    for fj in by_edge[(a, b) if a < b else (b, a)]:
                        if fj in mine and fj not in seen:
                            seen.add(fj)
                            stack.append(fj)
            biggest = max(biggest, tot)
        if biggest >= PARENT_MIN:
            shell.append(k)
    log(f"nosných rovin (spojitý kus >= {PARENT_MIN*1e6:.0f} mm²): {len(shell)}")

    n_all = np.array([planes[k][0] for k in shell])
    d_all = np.array([planes[k][1] for k in shell])

    # Extent has to be measured across the plane only. Testing the full 3D box
    # rejects everything, because a vertex a millimetre behind a flat panel is
    # outside that panel's box along the normal by definition.
    within = np.zeros((len(pts), len(shell)), bool)
    for kk, k in enumerate(shell):
        i, j = pr.project_axes(planes[k][0])
        v = pts[np.unique(np.array([faces[f]["v"] for f in by_plane[k]]).ravel())]
        for ax in (i, j):
            lo, hi = v[:, ax].min() - MARGIN, v[:, ax].max() + MARGIN
            col = (pts[:, ax] >= lo) & (pts[:, ax] <= hi)
            within[:, kk] = col if ax == i else (within[:, kk] & col)

    # a vertex is "on" a shell plane if any of its faces lies on one
    on_shell = np.zeros(len(pts), bool)
    face_plane_shell = np.full(len(faces), -1)
    sset = set(shell)
    for fi, k in enumerate(plane_of):
        if k in sset:
            face_plane_shell[fi] = k
            for v in faces[fi]["v"]:
                on_shell[v] = True

    incident = defaultdict(list)
    for fi, f in enumerate(faces):
        for v in f["v"]:
            incident[v].append(fi)

    depth_all = d_all[None, :] - pts @ n_all.T          # (V, K), >0 = behind
    ok = within & (depth_all > ON_TOL) & (depth_all <= MAX_DEPTH)
    cand = np.where(ok, depth_all, np.inf)
    best = cand.argmin(axis=1)
    bestd = cand[np.arange(len(pts)), best]

    target = np.full(len(pts), -1)
    depth = np.zeros(len(pts))
    used = set()
    for v in range(len(pts)):
        if on_shell[v] or not np.isfinite(bestd[v]):
            continue
        k = shell[best[v]]
        # a vertex touching a face that belongs to a different shell plane is
        # part of a step, not of an engraving
        if any(face_plane_shell[fi] not in (-1, k) for fi in incident[v]):
            continue
        target[v] = k
        depth[v] = bestd[v]
        used.add(k)
    # Depth alone does not say "engraving". Every recessed panel on the model -
    # the cassette door, the battery cover - is also a millimetre or two behind a
    # bigger plane, and flattening one of those deletes a whole compartment: it
    # cost 1166 rays landing up to 14 cm late before this test existed. Lettering
    # is distinguished by being *small across*, so recesses are grouped and any
    # group wider than MAX_SPAN is put back.
    sel = set(np.nonzero(target >= 0)[0].tolist())
    adj = defaultdict(set)
    for f in faces:
        v = [t for t in f["v"] if t in sel]
        for a in v:
            adj[a].update(t for t in v if t != a)
    seen, dropped_big = set(), 0
    for s in list(sel):
        if s in seen:
            continue
        stack, comp = [s], []
        seen.add(s)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in adj[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        p = pts[comp]
        i, j = pr.project_axes(planes[target[comp[0]]][0])
        span = max(np.ptp(p[:, i]), np.ptp(p[:, j]))
        if span > MAX_SPAN:
            target[comp] = -1
            dropped_big += len(comp)
    log(f"vráceno {dropped_big} vrcholů ve prvcích širších než "
        f"{MAX_SPAN*1000:.0f} mm (zapuštěné panely, ne písmena)")
    log(f"vrcholů ke zplacatění: {int((target >= 0).sum())}/{len(pts)} "
        f"na {len(used)} plochách, max hloubka "
        f"{depth[target >= 0].max()*1000 if (target >= 0).any() else 0:.3f} mm")
    return target, depth, planes


def cmd_find(args, log):
    data = json.load(open(args[0]))
    faces = data["faces"]
    for f in faces:
        f.setdefault("m", 0)
    pts = np.array(data["pts"], dtype=np.float64)
    target, depth, _ = classify(pts, faces, log)
    hit = np.nonzero(target >= 0)[0]
    if not len(hit):
        return 0
    q = np.percentile(depth[hit] * 1000, [5, 25, 50, 75, 95])
    log(f"hloubky (mm), kvantily: {np.round(q, 3).tolist()}")
    dead = sum(1 for f in faces if all(target[v] >= 0 for v in f["v"]))
    touch = sum(1 for f in faces if any(target[v] >= 0 for v in f["v"]))
    log(f"facet celých ve výřezu: {dead}, dotčených: {touch} "
        f"z {len(faces)} ({touch/len(faces)*100:.1f} %)")
    return 0


def cmd_flatten(args, log):
    data = json.load(open(args[0]))
    faces = data["faces"]
    for f in faces:
        f.setdefault("m", 0)
    pts = np.array(data["pts"], dtype=np.float64)
    target, depth, planes = classify(pts, faces, log)

    new = pts.copy()
    for v in np.nonzero(target >= 0)[0]:
        n, d = planes[target[v]]
        new[v] = pts[v] + n * (d - np.dot(n, pts[v]))

    tri = np.array([f["v"] for f in faces])

    def norms(p):
        a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
        return np.cross(b - a, c - a)

    n0, n1 = norms(pts), norms(new)
    l0, l1 = np.linalg.norm(n0, axis=1), np.linalg.norm(n1, axis=1)
    gone = int(((l0 > 1e-18) & (l1 <= 1e-15)).sum())

    # A bevelled wall does not collapse: flattened, it fills the ring between the
    # rim and the floor, and half of those triangles come out wound the wrong way.
    # They are part of the panel surface now, so they have to face the way the
    # panel faces.
    turned = 0
    for fi, f in enumerate(faces):
        vs = f["v"]
        ks = {target[v] for v in vs}
        if len(ks) != 1 or -1 in ks:
            continue
        n = planes[ks.pop()][0]
        if l1[fi] > 1e-18 and np.dot(n1[fi], n) < 0:
            f["v"] = [vs[0], vs[2], vs[1]]
            f["uv"] = [f["uv"][0], f["uv"][2], f["uv"][1]]
            turned += 1
    log(f"stěn sražených na nulu: {gone} (remesh je zahodí), "
        f"otočených zkosených stěn: {turned}")
    n1 = norms(new)
    l1 = np.linalg.norm(n1, axis=1)
    left = int(((l0 > 1e-18) & (l1 > 1e-18)
                & (np.einsum("ij,ij->i", n0, n1) < 0)).sum())
    log(f"stále obrácených proti původní normále: {left} "
        f"(u zplacatělé stěny je to v pořádku)")
    log(f"plocha {pr.total_area(pts, faces):.6e} -> "
        f"{pr.total_area(new, faces):.6e} m²")

    data["pts"] = [list(p) for p in new]
    json.dump(data, open(args[1], "w"))
    log(f"zapsáno: {args[1]}  (teď pusť planar_remesh)")
    return 0


def cmd_bake(args, log):
    """Rasterize the engraving depth into UV space and turn it into a normal map."""
    data = json.load(open(args[0]))
    faces = data["faces"]
    for f in faces:
        f.setdefault("m", 0)
    pts = np.array(data["pts"], dtype=np.float64)
    target, depth, planes = classify(pts, faces, log)

    from PIL import Image
    src = Image.open(args[1]).convert("RGB")
    W, H = src.size
    a0 = np.array(src).astype(float)
    log(f"nohq {W}x{H}, rozptyl v kanálech "
        f"{a0.std(axis=(0,1)).round(2).tolist()} (0,0,0 = nevyužitá)")

    # height field in UV space; NaN where nothing was drawn
    hmap = np.full((H, W), np.nan)
    uv = np.array([f["uv"] for f in faces], dtype=np.float64)
    touched = 0
    for fi, f in enumerate(faces):
        vs = f["v"]
        if not any(target[v] >= 0 for v in vs):
            continue
        touched += 1
        dd = np.array([depth[v] if target[v] >= 0 else 0.0 for v in vs])
        u = uv[fi][:, 0] * W
        vpx = uv[fi][:, 1] * H
        x0 = max(int(np.floor(u.min())), 0)
        x1 = min(int(np.ceil(u.max())) + 1, W)
        y0 = max(int(np.floor(vpx.min())), 0)
        y1 = min(int(np.ceil(vpx.max())) + 1, H)
        if x1 <= x0 or y1 <= y0:
            continue
        px, py = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        ar = ((u[1] - u[0]) * (vpx[2] - vpx[0])
              - (vpx[1] - vpx[0]) * (u[2] - u[0]))
        if ar == 0:
            continue
        w1 = ((u[1] - u[0]) * (py - vpx[0]) - (vpx[1] - vpx[0]) * (px - u[0])) / ar
        w2 = ((u[2] - u[1]) * (py - vpx[1]) - (vpx[2] - vpx[1]) * (px - u[1])) / ar
        w0 = 1 - w1 - w2
        ins = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not ins.any():
            continue
        hh = w2 * dd[0] + w0 * dd[1] + w1 * dd[2]
        sub = hmap[y0:y1, x0:x1]
        cur = np.where(np.isnan(sub), -np.inf, sub)
        take = ins & (hh > cur)
        sub[take] = hh[take]
    log(f"facet zapsaných do výškové mapy: {touched}")

    h = np.nan_to_num(hmap, nan=0.0)
    if h.max() <= 0:
        log("není co zapékat")
        return 1

    # How many metres one texel spans, measured on the faces that were drawn -
    # without this the gradient is metres-per-texel and the slope is meaningless.
    spans = []
    for fi, f in enumerate(faces):
        if not any(target[v] >= 0 for v in f["v"]):
            continue
        p = pts[f["v"]]
        t = uv[fi] * np.array([W, H])
        for a, b in ((0, 1), (1, 2), (2, 0)):
            du = np.linalg.norm(t[b] - t[a])
            if du > 0.5:
                spans.append(np.linalg.norm(p[b] - p[a]) / du)
    px_m = float(np.median(spans)) if spans else 1.0
    log(f"jeden texel = {px_m*1e6:.1f} µm na modelu")

    # h is depth *into* the surface, so the surface height above the plane is -h
    # and the normal goes as (+dh/dx, +dh/dy, 1). Getting this backwards makes
    # every engraving read as embossed.
    gy, gx = np.gradient(h)
    nx, ny = gx / px_m, gy / px_m
    if "--flip-green" in sys.argv:
        ny = -ny
    nz = np.ones_like(h)
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    out = np.stack([nx / ln, ny / ln, nz / ln], axis=2)
    img = np.clip(((out * 0.5 + 0.5) * 255).round(), 0, 255).astype(np.uint8)
    base = np.array(src)
    # dilate: the outer half of every wall sits on texels where the height is
    # still zero, and without them the engraving gets a rim only on the inside
    from scipy import ndimage
    mask = ndimage.binary_dilation(h > 0, np.ones((3, 3), bool), iterations=2)
    base[mask] = img[mask]
    Image.fromarray(base).save(args[2])
    log(f"hloubka do {h.max()*1000:.3f} mm zapečena do {int(mask.sum())} texelů")
    log(f"zapsáno: {args[2]}")
    return 0


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    cmd, args = sys.argv[1], sys.argv[2:]

    def log(s):
        print(s, flush=True)

    if cmd == "find":
        return cmd_find(args, log)
    if cmd == "flatten":
        return cmd_flatten(args, log)
    if cmd == "bake":
        return cmd_bake(args, log)
    print(f"neznámý příkaz {cmd!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
