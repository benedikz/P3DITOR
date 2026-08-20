#!/usr/bin/env python3
"""Odvod vika drticky ze SPODNIHO dilu - dva json: nasazene a na zemi.

Spodni dil je nemenny. Viko je jeho zrcadlova kopie:

  1. jednotne zmenseni (LID_SCALE) - je "o trochu uzsi" A "na vysku nizsi"
     naraz, a protoze je zmenseni jednotne, neni nic zdeformovane
  2. pootoceni kolem svisle osy o pul mediánu rozestupu zubu, ktery se MERI
     z geometrie (zuby jsou vtisknute rucne, uhly nejsou pravidelne) - zuby
     vika tak padnou mezi zuby tela
  3. nasazena verze: zrcadleno pres vodorovnou rovinu (kelimek dnem vzhuru)
     a posazeno nad telo tak, aby MERENA svisla vule mezi povrchy byla presne
     CLEARANCE - zadny odhad, vule se pocita per-bunka nad prunikem pudorysu
  4. verze na zemi: tataz sit bez zrcadleni (otvorem vzhuru), dnem na y=0

    py tools/derive_grinder_lid.py body.json lid_attached.json lid_ground.json
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np

LID_SCALE = 0.95         # jednotne zmenseni vika vuci telu
CLEARANCE = 0.00015      # m, minimalni svisla vule nasazeneho vika nad telem
CELL = 0.001             # m, rastr pudorysu pro mereni vule


def load(path):
    d = json.load(open(path))
    return d, np.array(d["pts"], float)


def face_arrays(d):
    tri = np.array([f["v"] for f in d["faces"]])
    return tri


def surface_field(P, tri, agg):
    """Per-bunka pudorysu extrem y povrchu (vzorkovanim trojuhelniku)."""
    a, b, c = P[tri[:, 0]], P[tri[:, 1]], P[tri[:, 2]]
    samples = []
    for (u, v) in [(0, 0), (1, 0), (0, 1), (1/3, 1/3), (.5, 0), (0, .5), (.5, .5),
                   (.25, .25), (.25, .5), (.5, .25)]:
        w = 1 - u - v
        if w < -1e-9:
            continue
        samples.append(a * w + b * u + c * v)
    S = np.concatenate(samples, axis=0)
    key = (np.floor(S[:, 0] / CELL).astype(int), np.floor(S[:, 2] / CELL).astype(int))
    field = {}
    better = max if agg == "max" else min
    for (kx, kz, yy) in zip(key[0], key[1], S[:, 1]):
        k = (int(kx), int(kz))
        if k not in field:
            field[k] = yy
        else:
            field[k] = better(field[k], yy)
    return field


def tooth_gap_rotation(P):
    """Uhel pootoceni = pulka medianu rozestupu spicek zubu."""
    r = np.hypot(P[:, 0], P[:, 2])
    y = P[:, 1]
    tips = P[(y > y.max() - 0.006) & (r < r.max() * 0.8)]
    if len(tips) < 3:
        return math.radians(20.0), 0
    ang = np.sort(np.arctan2(tips[:, 2], tips[:, 0]))
    # sluc spicky tehoz zubu (do 6 stupnu)
    groups = [ang[0]]
    for a in ang[1:]:
        if a - groups[-1] > math.radians(6):
            groups.append(a)
    g = np.array(groups)
    gaps = np.diff(np.concatenate([g, [g[0] + 2 * math.pi]]))
    return float(np.median(gaps)) / 2, len(g)


def transform(P, scale, rot, mirror):
    ca, sa = math.cos(rot), math.sin(rot)
    x = P[:, 0] * ca - P[:, 2] * sa
    z = P[:, 0] * sa + P[:, 2] * ca
    y = P[:, 1].copy()
    out = np.stack([x, y, z], axis=1) * scale
    if mirror:
        out[:, 1] = -out[:, 1]
    return out


def emit(d, P, path):
    faces = []
    for f in d["faces"]:
        faces.append({"v": f["v"], "uv": f["uv"], "m": f.get("m", 0)})
    json.dump({"flipX": d.get("flipX", True), "pts": [list(map(float, p)) for p in P],
               "faces": faces, "materials": d.get("materials", [])},
              open(path, "w"), separators=(",", ":"))


def flip_winding(d):
    out = {"flipX": d.get("flipX", True), "materials": d.get("materials", []),
           "faces": [{"v": f["v"][::-1], "uv": f["uv"][::-1], "m": f.get("m", 0)}
                     for f in d["faces"]]}
    return out


def main():
    body_p, att_p, gnd_p = sys.argv[1], sys.argv[2], sys.argv[3]
    d, P = load(body_p)
    tri = face_arrays(d)

    rot, nteeth = tooth_gap_rotation(P)
    print(f"zubů nalezeno {nteeth}, pootočení víka {math.degrees(rot):.1f}°")

    # --- na zemi: zmenseno, pootoceno, otvorem vzhuru, dnem na 0 -----------
    G = transform(P, LID_SCALE, rot, mirror=False)
    G[:, 1] -= G[:, 1].min()
    emit(d, G, gnd_p)
    print(f"na zemi: y 0..{G[:,1].max()*1000:.2f} mm, "
          f"Ø {(G[:,0].max()-G[:,0].min())*1000:.1f} mm")

    # --- nasazene: zrcadlo pres vodorovnou rovinu + zmerena vule -----------
    A = G.copy()
    A[:, 1] = -A[:, 1]                      # kelimek dnem vzhuru, otvor dolu
    da = flip_winding(d)                    # zrcadleni obraci orientaci
    tri_a = face_arrays(da)

    body_top = surface_field(P, tri, "max")
    lid_bot = surface_field(A, tri_a, "min")
    common = set(body_top) & set(lid_bot)
    if not common:
        print("STOP: pudorysy se neprotinaji")
        return 1
    shift = max(body_top[k] - lid_bot[k] for k in common) + CLEARANCE
    A[:, 1] += shift
    # kontrola po posunu
    lid_bot2 = {k: v + shift for k, v in lid_bot.items()}
    clr = min(lid_bot2[k] - body_top[k] for k in common)
    emit(da, A, att_p)
    print(f"nasazené: y {A[:,1].min()*1000:.2f}..{A[:,1].max()*1000:.2f} mm, "
          f"změřená vůle {clr*1000:.3f} mm ({len(common)} buněk půdorysu)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
