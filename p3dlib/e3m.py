"""E3M reader, writer, checker and P3D converter (specification: zara-engine/formats/e3m/README.md).

    m = e3m.read("pot.e3m")            m.meta (dict), m.lods (mlod.Lod list, P3D file space), m.draft
    m = e3m.from_lods(lods, name="pot", modelcfg=info)      a P3D and its model.cfg entry become E3M
    e3m.write("pot.e3m", m)            checks the model; one with errors is written with the DRAFT flag
    e3m.check(m)                       [{"level", "code", "where", "text"}]
    py -m p3dlib.e3m convert in out | check file | dump file | dress body.e3m garment.e3m ... out.e3m

E3M space is +X left, +Y up, +Z forward, right-handed, metres; P3D file space differs only in the sign of Z.
"""
import copy
import json
import os
import struct
import sys
import zlib
from collections import OrderedDict

import numpy as np

from . import cfg, mlod
from .mlod import Lod, Selection

MAGIC = b"E3M\x1a"
VERSION = (0, 1)
F_DRAFT = 1                       # file: the checker found errors, a game must refuse it
C_REQUIRED, C_GEOMETRY = 1, 2     # chunk: reader must know it / it is stale once the geometry changes
HEAD = struct.Struct("<4sHHIIQII")
ENTRY = struct.Struct("<4sHHIIQQQ")
STREAM = struct.Struct("<12sBBHII")
DTYPES = [np.dtype("<f4"), np.dtype("<u4"), np.dtype("<u2"), np.dtype("u1")]
FLIP = np.array([1, 1, -1], np.float32)
NFLIP = -FLIP                     # a P3D stores its normals pointing into the body, E3M out of it

ROLES = [(1e13, "collision"), (2e13, "buoyancy"), (4e13, "collision_physx"), (3e15, "walkable"), (4e15, "paths"),
         (6e15, "interaction"), (7e15, "ballistics"), (1000.0, "view_gunner"), (1100.0, "view_driver"),
         (1200.0, "view_cargo"), (2.1e16, "wreck")]
SETS = [(1e15, "memory"), (2e15, "ground"), (5e15, "hit"), (4e15, "paths")]
COLLISION = ("collision", "collision_physx", "interaction", "ballistics", "buoyancy")
SEEN = ("visual", "view_gunner", "view_driver", "view_cargo")
DERIVED = ("meshes", "bounds", "materials", "points", "sockets", "colliders", "physics")
USES = ("sit", "lie", "cover", "vault", "climb", "enter", "open", "eat", "drink", "light", "heat", "store", "break")
WRAPS = ("clamp", "loop", "mirror")


class E3M:
    def __init__(self, meta, lods, draft=False, extra=None):
        self.meta, self.lods, self.draft = meta, lods, draft
        self.extra = extra or []          # chunks this version does not know: (type, flags, bytes)
        self.geometry = None              # hash of the geometry the file was read with
        self.cloth = None                 # streams of the light net a game moves as cloth, see _check_cloth
        self.exact = False                # lods came back through the P3D block, bit for bit


# ---------------------------------------------------------------- streams

def pack_streams(streams):
    """name -> array (n) or (n, c) as one block: a table, then the arrays, each on 16 bytes"""
    o = -(-(4 + STREAM.size * len(streams)) // 16) * 16
    table, body = [struct.pack("<I", len(streams))], []
    for name, a in streams.items():
        a = np.ascontiguousarray(a)
        a = a.astype(a.dtype.newbyteorder("<"))
        data = a.tobytes()
        comps = a.shape[1] if a.ndim > 1 else 1
        table.append(STREAM.pack(name.encode("ascii"), DTYPES.index(a.dtype), comps, 0, a.shape[0], o))
        pad = -len(data) % 16
        body.append(data + b"\0" * pad)
        o += len(data) + pad
    head = b"".join(table)
    return head + b"\0" * (-len(head) % 16) + b"".join(body)


def unpack_streams(data):
    n, = struct.unpack_from("<I", data, 0)
    if 4 + n * STREAM.size > len(data):
        raise ValueError("stream table is cut off")
    out = OrderedDict()
    for i in range(n):
        name, ty, comps, _, count, off = STREAM.unpack_from(data, 4 + i * STREAM.size)
        if ty >= len(DTYPES) or not comps or off + count * comps * DTYPES[ty].itemsize > len(data):
            raise ValueError("stream %r is cut off" % name)
        a = np.frombuffer(data, DTYPES[ty], count * comps, off)
        out[name.rstrip(b"\0").decode("ascii")] = a.reshape(count, comps) if comps > 1 else a
    return out


# ---------------------------------------------------------------- names

def _role(res):
    for v, name in ROLES:
        if abs(res - v) <= v * 1e-3:
            return name
    _, cat = mlod.lod_kind(res)
    return "visual" if cat == "visual" else "shadow" if cat == "shadow" else "other"


def _set_of(L):
    """the point set of a LOD that only holds points, or None"""
    if L.nfaces:
        return None
    return next((n for v, n in SETS if abs(L.res - v) <= v * 1e-3), None)


def _res_of(mesh):
    res = (mesh.get("p3d") or {}).get("res")
    if res is not None:
        return float(res)
    if mesh["role"] in ("visual", "shadow"):
        return mesh.get("lod", 0) + (1.0 if mesh["role"] == "visual" else 10000.0)
    return next((v for v, n in ROLES if n == mesh["role"]), 2.1e16)


def _unique(name, used):
    out, i = name, 2
    while out.lower() in used:
        out, i = "%s_%d" % (name, i), i + 1
    used.add(out.lower())
    return out


def _floats(a):
    return [float(x) for x in np.asarray(a).ravel()]


# ---------------------------------------------------------------- rotation

def _quat(x, y, z):
    """quaternion x, y, z, w of a right-handed frame given by its axes"""
    m = np.array([x, y, z], float).T
    k = np.array([[m[0, 0] - m[1, 1] - m[2, 2], 0, 0, 0],
                  [m[0, 1] + m[1, 0], m[1, 1] - m[0, 0] - m[2, 2], 0, 0],
                  [m[0, 2] + m[2, 0], m[1, 2] + m[2, 1], m[2, 2] - m[0, 0] - m[1, 1], 0],
                  [m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], m.trace()]]) / 3
    q = np.linalg.eigh(k)[1][:, -1]
    q = q if q[3] >= 0 else -q
    return [round(float(v), 7) + 0.0 for v in q]


def _axes(q):
    x, y, z, w = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
                     [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
                     [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]])


def _socket_frame(p):
    """a P3D proxy frame in E3M space: mirroring in Z keeps it a rotation once its own Z flips as well"""
    f = {k: np.asarray(p["frame"][k], float) * FLIP for k in "oxyz"}
    return {"at": [round(v, 6) + 0.0 for v in _floats(f["o"])], "rot": _quat(f["x"], f["y"], -f["z"]),
            "scale": p["frame"]["scale"]}


def _socket_triangle(s):
    a = _axes(s.get("rot") or (0, 0, 0, 1)) * FLIP
    return mlod.proxy_triangle({"o": np.asarray(s["at"], float) * FLIP, "y": a[1], "z": -a[2],
                                "scale": s.get("scale") or 0.25})


# ---------------------------------------------------------------- mesh <-> LOD

def _uv_sets(L):
    """extra UV sets of a LOD: id -> (corners, 2)"""
    out = {}
    corners = int(L.face_nv.astype(int).sum())
    for n, p in L.taggs:
        if n == "#UVSet#" and isinstance(p, bytes) and len(p) == 4 + corners * 8:
            out[struct.unpack_from("<I", p)[0]] = np.frombuffer(p, "<f4", corners * 2, 4).reshape(-1, 2)
    return out


def _encode_mesh(L, materials, bones):
    """one LOD as streams + its meta + what a P3D holds beyond them (for the P3D block)"""
    nf, npts, nv = L.nfaces, L.npts, L.face_nv.astype(int)
    if nf and nv.max() > 4:
        raise ValueError("faces must have 3 or 4 corners")
    stub = nv < 3
    proxies = {p["sel"] for p in L.proxies()}
    in_proxy = np.zeros(npts, bool)
    for name, s in L.taggs:
        if name in proxies and isinstance(s, Selection):
            stub[s.face_indices()] = True
            in_proxy[s.point_indices()] = True
    corner = np.arange(4)[None] < nv[:, None]
    used = np.zeros(npts, bool)
    used[L.face_pt[corner & ~stub[:, None]]] = True
    keep_pt = np.nonzero(used | ~in_proxy)[0]
    new_pt = np.full(npts, -1)
    new_pt[keep_pt] = np.arange(len(keep_pt))
    order = np.nonzero(~stub)[0]
    order = order[np.lexsort((L.face_mat[order], L.face_tex[order]))]
    fnv = nv[order]
    mask = np.arange(4)[None] < fnv[:, None]
    # a vertex is a point with its normal and UVs; points no face uses follow as loose vertices
    pt = new_pt[L.face_pt[order][mask]]
    nrm = L.normals[L.face_nrm[order][mask]] * NFLIP if len(order) else np.zeros((0, 3), np.float32)
    cols = [pt.astype(np.uint32)[:, None], nrm.astype(np.float32).view(np.uint32),
            L.face_uv[order][mask].astype(np.float32).view(np.uint32)]
    uv1 = _uv_sets(L).get(1)
    if uv1 is not None:
        start = np.concatenate([[0], np.cumsum(nv)])[:-1]
        at = (start[order][:, None] + np.arange(4)[None])[mask]
        cols.append(uv1[at].view(np.uint32))
    key = np.ascontiguousarray(np.hstack(cols))
    if len(key):
        void = key.view(np.dtype((np.void, key.shape[1] * 4))).ravel()
        _, first, inv = np.unique(void, return_index=True, return_inverse=True)
        rank = np.argsort(np.argsort(first))
        inv, first = rank[inv.ravel()], np.sort(first)
    else:
        first = inv = np.zeros(0, int)
    vert = key[first]
    loose = np.setdiff1d(np.arange(len(keep_pt)), pt)
    weld = np.concatenate([vert[:, 0], loose]).astype(np.uint32)
    pad = np.zeros((len(loose), 3), np.float32)
    idx4 = np.zeros((len(order), 4), np.uint32)
    idx4[mask] = inv
    tri = np.stack([idx4[:, [0, 1, 2]], idx4[:, [0, 2, 3]]], 1).reshape(-1, 3)
    tri = tri[np.stack([np.ones(len(order), bool), fnv == 4], 1).ravel()]
    st = OrderedDict()
    st["POSITION"] = L.points[keep_pt][weld] * FLIP
    st["NORMAL"] = np.vstack([vert[:, 1:4].copy().view(np.float32), pad])
    st["UV0"] = np.vstack([vert[:, 4:6].copy().view(np.float32), pad[:, :2]])
    if uv1 is not None:
        st["UV1"] = np.vstack([vert[:, 6:8].copy().view(np.float32), pad[:, :2]])
    st["WELD"] = weld
    st["INDEX"] = tri.ravel().astype(np.uint32)
    st["FACE"] = fnv.astype(np.uint8)
    # draws: runs of one material
    first_ix = np.concatenate([[0], np.cumsum((fnv - 2) * 3)])
    pair = np.stack([L.face_tex[order], L.face_mat[order]], 1)
    cut = np.nonzero(np.any(pair[1:] != pair[:-1], axis=1))[0] + 1 if len(pair) else []
    draws = []
    for a, b in zip([0, *cut], [*cut, len(order)]):
        if b > a:
            m = (L.textures[pair[a, 0]], L.materials[pair[a, 1]])
            draws.append({"material": materials.setdefault(m, len(materials)), "first": int(first_ix[a]),
                          "count": int(first_ix[b] - first_ix[a])})
    # parts
    names, rng, pp, pw, pf = [], [], [], [], []
    np_, nf_ = 0, 0
    taggs = []
    raw = OrderedDict()
    face_new = np.full(nf, -1)
    face_new[order] = np.arange(len(order))
    for ti, (name, p) in enumerate(L.taggs):
        if not isinstance(p, Selection):
            if name == "#Property#":
                taggs.append([name, "prop", p[0], p[1]])
            else:
                taggs.append([name, "raw"])
                raw["t%d" % ti] = np.frombuffer(p if isinstance(p, bytes) else np.ascontiguousarray(p).tobytes(), np.uint8)
            continue
        spt, sfc = p.point_indices(), p.face_indices()
        if name in proxies:
            taggs.append([name, "proxy"])
        else:
            a, f = spt[new_pt[spt] >= 0], sfc[face_new[sfc] >= 0]
            b = p.pt[a].astype(int)
            pp.append(new_pt[a])
            pw.append(np.where(b == 1, 255, 256 - b))
            pf.append(np.sort(face_new[f]))
            rng.append([np_, len(a), nf_, len(f)])
            np_, nf_ = np_ + len(a), nf_ + len(f)
            names.append(name)
            taggs.append([name, "part"])
            spt, sfc = spt[new_pt[spt] < 0], sfc[face_new[sfc] < 0]
            if (p.face > 1).any():
                raise ValueError("selection %s has face values above 1" % name)
        if len(spt):
            raw["p%d" % ti], raw["w%d" % ti] = spt.astype(np.uint32), p.pt[spt]
        if len(sfc):
            raw["f%d" % ti] = sfc.astype(np.uint32)
    cat = lambda a, t: (np.concatenate(a) if a else np.zeros(0)).astype(t)  # noqa: E731
    st["PART"] = np.asarray(rng, np.uint32).reshape(-1, 4)
    st["PARTPOINT"], st["PARTWEIGHT"], st["PARTFACE"] = cat(pp, np.uint32), cat(pw, np.uint8), cat(pf, np.uint32)
    sway = getattr(L, "sway", None)
    if sway is not None and len(sway) == npts:
        # how each point goes with the wind, see SWAY in the format
        st["SWAY"] = np.asarray(sway, np.uint8)[keep_pt][weld]
    skin = _skin(names, st, bones, len(keep_pt))
    if skin:
        st["JOINTS"], st["WEIGHTS"] = skin[0][weld], skin[1][weld]
    # what only a P3D keeps
    raw["order"] = order.astype(np.uint32)
    gone_f, gone_p = np.nonzero(stub)[0], np.setdiff1d(np.arange(npts), keep_pt)
    if len(gone_f):
        raw["sf"], raw["snv"] = gone_f.astype(np.uint32), L.face_nv[gone_f]
        raw["spt"], raw["suv"] = L.face_pt[gone_f].astype(np.uint32), L.face_uv[gone_f].reshape(-1, 8)
    if len(gone_p):
        raw["sp"], raw["spos"] = gone_p.astype(np.uint32), L.points[gone_p]
    raw["nrm"] = L.face_nrm.astype(np.uint32)
    seen = np.zeros(len(L.normals), bool)
    seen[L.face_nrm[order][mask]] = True
    if not seen.all():
        raw["nid"], raw["nval"] = np.nonzero(~seen)[0].astype(np.uint32), L.normals[~seen]
    if L.pt_flags.any():
        raw["pfl"] = L.pt_flags.astype(np.uint32)
    if L.face_flags.any():
        raw["ffl"] = L.face_flags.astype(np.uint32)
    spare = (nv == 3) & ~stub
    if (L.face_pt[spare, 3]).any() or L.face_uv[spare, 3].view(np.uint32).any():
        raw["c4p"], raw["c4u"] = L.face_pt[:, 3].astype(np.uint32), L.face_uv[:, 3]
    p3d = {"res": L.res, "major": L.major, "minor": L.minor, "flags": int(L.flags), "points": npts, "faces": nf,
           "normals": len(L.normals), "taggs": taggs,
           "stub": [[L.textures[L.face_tex[f]], L.materials[L.face_mat[f]]] for f in gone_f]}
    meta = OrderedDict(vertices=len(weld), triangles=len(tri), points=len(keep_pt), draws=draws, parts=names)
    return st, meta, p3d, raw


def _skin(names, st, bones, npts):
    """four bones and weights per point, from the parts named like bones"""
    low = {b["name"].lower(): i for i, b in enumerate(bones)}
    hit = [(i, low[n.lower()]) for i, n in enumerate(names) if n.lower() in low]
    if not hit:
        return None
    w = np.zeros((npts, len(hit)), np.float32)
    for k, (i, _) in enumerate(hit):
        a, n = st["PART"][i, :2]
        w[st["PARTPOINT"][a:a + n], k] = st["PARTWEIGHT"][a:a + n] / 255
    ids = np.array([b for _, b in hit])
    top = np.argsort(-w, axis=1, kind="stable")[:, :4]
    ww = np.take_along_axis(w, top, 1)
    ww /= np.maximum(ww.sum(1, keepdims=True), 1)
    jj = np.where(ww > 0, ids[top], 0)
    pad = 4 - top.shape[1]
    if pad:
        jj, ww = np.pad(jj, ((0, 0), (0, pad))), np.pad(ww, ((0, 0), (0, pad)))
    return jj.astype(np.uint16), np.round(ww * 255).astype(np.uint8)


def _polygons(st):
    """vertex indices (faces, 4) and corner mask from the triangle list"""
    fnv = st["FACE"].astype(int)
    tri = st["INDEX"].reshape(-1, 3)
    if (len(fnv) and (fnv.min() < 3 or fnv.max() > 4)) or (fnv - 2).sum() != len(tri):
        raise ValueError("FACE does not match INDEX")
    t0 = np.concatenate([[0], np.cumsum(fnv - 2)])[:-1].astype(int)
    v = np.zeros((len(fnv), 4), int)
    v[:, :3] = tri[t0]
    q = fnv == 4
    v[q, 3] = tri[t0[q] + 1, 2]
    if len(tri) and tri.max() >= len(st["POSITION"]):
        raise ValueError("INDEX points outside the vertices")
    return v, np.arange(4)[None] < fnv[:, None]


def _decode_mesh(st, mesh, meta, p3d=None, raw=None):
    """streams -> LOD; with the P3D block (p3d, raw) bit for bit as the P3D was"""
    v, mask = _polygons(st)
    n, weld, npts = len(v), st["WELD"].astype(int), int(mesh["points"])
    if len(weld) != len(st["POSITION"]) or (len(weld) and weld.max() >= npts):
        raise ValueError("WELD does not match the vertices")
    pos = np.zeros((npts, 3), np.float32)
    pos[weld] = st["POSITION"] * FLIP
    mats = [(m.get("texture", ""), m.get("source", "")) for m in meta["materials"]]
    fm = np.zeros(n, int)
    start = np.concatenate([[0], np.cumsum(st["FACE"].astype(int) - 2)]) * 3
    for d in mesh["draws"]:
        fm[np.searchsorted(start, d["first"]):np.searchsorted(start, d["first"] + d["count"])] = d["material"]
    raw = raw if raw is not None else {}
    L = Lod(p3d["res"] if p3d else _res_of(mesh))
    nf = p3d["faces"] if p3d else n
    order = raw["order"].astype(int) if p3d else np.arange(n)
    pid = np.arange(npts)
    if p3d:
        pid = np.setdiff1d(np.arange(p3d["points"]), raw.get("sp", np.zeros(0, int)))
        L.major, L.minor, L.flags = p3d["major"], p3d["minor"], p3d["flags"]
        npts = p3d["points"]
    L.points = np.zeros((npts, 3), np.float32)
    L.points[pid] = pos
    L.pt_flags = raw["pfl"].copy() if "pfl" in raw else np.zeros(npts, np.uint32)
    L.face_nv = np.zeros(nf, np.uint8)
    L.face_pt, L.face_nrm = np.zeros((nf, 4), np.int32), np.zeros((nf, 4), np.int32)
    L.face_uv = np.zeros((nf, 4, 2), np.float32)
    L.face_flags = raw["ffl"].copy() if "ffl" in raw else np.zeros(nf, np.uint32)
    if "SWAY" in st:
        L.sway = np.zeros((npts, 4), np.uint8)
        L.sway[pid[weld]] = st["SWAY"]
    L.face_nv[order] = st["FACE"]
    L.face_pt[order] = np.where(mask, pid[weld[v]] if npts else 0, 0)
    L.face_uv[order] = np.where(mask[:, :, None], st["UV0"][v], 0) if n else L.face_uv[order]
    pairs = [("", "")] * nf
    for i, f in enumerate(order):
        pairs[f] = mats[fm[i]]
    if p3d:
        if "sp" in raw:
            L.points[raw["sp"]] = raw["spos"]
        if "sf" in raw:
            sf = raw["sf"]
            L.face_nv[sf], L.face_pt[sf], L.face_uv[sf] = raw["snv"], raw["spt"], raw["suv"].reshape(-1, 4, 2)
            for f, m in zip(sf, p3d["stub"]):
                pairs[f] = tuple(m)
        if "c4p" in raw:
            L.face_pt[:, 3], L.face_uv[:, 3] = raw["c4p"], raw["c4u"]
        L.face_nrm = raw["nrm"].astype(np.int32).reshape(-1, 4)
        L.normals = np.zeros((p3d["normals"], 3), np.float32)
        L.normals[L.face_nrm[order][mask]] = st["NORMAL"][v[mask]] * NFLIP
        if "nid" in raw:
            L.normals[raw["nid"]] = raw["nval"]
    else:
        L.face_nrm = np.where(mask, v, 0).astype(np.int32)
        L.normals = st["NORMAL"] * NFLIP
    tex, mat = OrderedDict(), OrderedDict()
    L.face_tex = np.array([tex.setdefault(t, len(tex)) for t, _ in pairs], np.int32)
    L.face_mat = np.array([mat.setdefault(m, len(mat)) for _, m in pairs], np.int32)
    L.textures, L.materials = list(tex) or [""], list(mat) or [""]
    # parts back to selections
    parts = []
    if len(st["PART"]) != len(mesh["parts"]):
        raise ValueError("PART does not match the part names")
    for name, (a, na, b, nb) in zip(mesh["parts"], st["PART"].astype(int)):
        s = Selection.empty(name, npts, nf)
        w = st["PARTWEIGHT"][a:a + na].astype(int)
        s.pt[pid[st["PARTPOINT"][a:a + na]]] = np.where(w == 255, 1, 256 - w).astype(np.uint8)
        s.face[order[st["PARTFACE"][b:b + nb]]] = 1
        parts.append((name, s))
    if p3d:
        left = iter(parts)
        for i, t in enumerate(p3d["taggs"]):
            if t[1] == "prop":
                L.taggs.append((t[0], (t[2], t[3])))
                continue
            if t[1] == "raw":
                L.taggs.append((t[0], mlod._parse_tagg(t[0], raw["t%d" % i].tobytes(), npts, nf)))
                continue
            s = next(left)[1] if t[1] == "part" else Selection.empty(t[0], npts, nf)
            if "p%d" % i in raw:
                s.pt[raw["p%d" % i]] = raw["w%d" % i]
            if "f%d" % i in raw:
                s.face[raw["f%d" % i]] = 1
            L.taggs.append((t[0], s))
        return L
    L.taggs += parts
    if "UV1" in st:
        L.taggs.append(("#UVSet#", struct.pack("<I", 1) + st["UV1"][v[mask]].tobytes()))
    _add_mass(L, mesh, meta)
    for s in meta["sockets"]:
        if mesh["name"] in s.get("meshes", []):
            _add_socket(L, s)
    for k, val in (mesh.get("props") or {}).items():
        L.taggs.append(("#Property#", (k, str(val))))
    return L


def _add_mass(L, mesh, meta):
    """spread every collider's mass over its points"""
    sel, mass = L.selections(), np.zeros(L.npts, np.float32)
    for c in meta["colliders"]:
        if c["mesh"] == mesh["name"] and c.get("mass") and c["name"] in sel:
            ix = sel[c["name"]].point_indices()
            mass[ix] += c["mass"] / max(len(ix), 1)
    if mass.any():
        L.taggs.append(("#Mass#", mass))


def _add_socket(L, s):
    """a socket as the triangle a P3D keeps for it"""
    n, f = L.npts, L.nfaces
    L.points = np.vstack([L.points, _socket_triangle(s).astype(np.float32)])
    L.pt_flags = np.append(L.pt_flags, np.zeros(3, np.uint32))
    L.normals = np.vstack([L.normals, [[0, 1, 0]]]).astype(np.float32)
    L.face_nv = np.append(L.face_nv, np.uint8(3))
    L.face_pt = np.vstack([L.face_pt, [[n, n + 1, n + 2, 0]]]).astype(np.int32)
    L.face_nrm = np.vstack([L.face_nrm, [[len(L.normals) - 1] * 4]]).astype(np.int32)
    L.face_uv = np.concatenate([L.face_uv, np.zeros((1, 4, 2), np.float32)])
    L.face_flags = np.append(L.face_flags, np.uint32(0))
    for names, faces in ((L.textures, "face_tex"), (L.materials, "face_mat")):
        if "" not in names:
            names.append("")
        setattr(L, faces, np.append(getattr(L, faces), np.int32(names.index(""))))
    for i, (name, p) in enumerate(L.taggs):
        if isinstance(p, Selection):
            on = 1 if s.get("bone") and name.lower() == s["bone"].lower() else 0
            p.pt, p.face = np.append(p.pt, np.full(3, on, np.uint8)), np.append(p.face, np.uint8(on))
        elif name == "#Mass#":
            L.taggs[i] = (name, np.append(p, np.zeros(3, np.float32)))
        elif name == "#UVSet#":
            L.taggs[i] = (name, p + b"\0" * 24)
    q = Selection.empty("proxy:%s.%03d" % (s["model"], s.get("index", 1)), n + 3, f + 1)
    q.pt[n:], q.face[f:] = 1, 1
    L.taggs.append((q.name, q))


# ---------------------------------------------------------------- motions <-> model.cfg

FIXED = {"x": ("+x", 1, -1), "y": ("+y", -1, 1), "z": ("+z", -1, 1)}     # axis, sign of a turn, sign of a slide


def _num(v, default):
    r = cfg.eval_num(v, None) if v is not None else None
    return default if r is None else float(r)


def _round(v):
    return round(float(v), 9) + 0.0


def _line_length(points, axis):
    """length of a motion's axis line from the named points (memory set), 1 when unknown"""
    at = lambda n: next((p["at"] for p in points if p["name"].lower() == str(n).lower()), [])  # noqa: E731
    if "line" in axis:
        p = at(axis["line"])
    elif "from" in axis:
        p = at(axis["from"])[:1] + at(axis["to"])[:1]
    else:
        return 1.0
    d = np.linalg.norm(np.subtract(p[1], p[0])) if len(p) > 1 else 0
    return float(d) if d > 1e-9 else 1.0


def motions_from_cfg(info, points):
    """model.cfg bones and animations -> E3M bones and motions; [names] of what could not be carried over"""
    bones = [OrderedDict(name=b, **({"parent": p} if p else {})) for b, p in info.get("bones") or []]
    out, lost = [], []
    for a in info.get("animations") or []:
        if not a.get("selection"):
            continue                        # a template other animations inherit from
        ty = str(a.get("type", "rotation")).lower()
        m = OrderedDict(name=a["name"], source=str(a.get("source", "")), bone=str(a.get("selection", "")))
        lo, hi = _num(a.get("minValue"), _num(a.get("minPhase"), 0)), _num(a.get("maxValue"), _num(a.get("maxPhase"), 1))
        m["range"] = [lo, hi]
        wrap = str(a.get("sourceAddress", "clamp")).lower()
        if wrap != "clamp":
            m["wrap"] = wrap
        if ty == "hide":
            m["type"], m["hideAt"] = "hide", _num(a.get("hideValue"), 0.5)
            if _num(a.get("unHideValue"), -1) >= 0:
                m["showAt"] = _num(a.get("unHideValue"), -1)
            out.append(m)
            continue
        base = ty.rstrip("xyz") if ty[-1:] in "xyz" and ty not in ("direct",) else ty
        if base not in ("rotation", "translation"):
            lost.append("%s (%s)" % (a["name"], ty))
            continue
        fixed = FIXED.get(ty[-1]) if base != ty else None
        if a.get("begin") and a.get("end"):
            line = {"from": a["begin"], "to": a["end"]}
        else:
            line = {"line": a["axis"]} if a.get("axis") else {}
        if fixed:
            axis = {"dir": fixed[0]}
            if line:
                axis["at"] = line.get("line") or line["from"]
        else:
            axis = line
        turn = base == "rotation"
        k = -1 if turn else _line_length(points, axis)
        if fixed:
            k = fixed[1] if turn else fixed[2]
        vals = [_num(a.get(("angle%d" if turn else "offset%d") % i), 0) * k for i in (0, 1)]
        m["type"], m["axis"] = "rotate" if turn else "slide", axis
        m["degrees" if turn else "metres"] = [_round(np.degrees(v) if turn else v) for v in vals]
        if _num(a.get("memory"), 1) == 0:
            m["axisIn"] = "mesh"
        out.append(m)
    return bones, out, lost


def motions_to_cfg(meta):
    """what model_cfg_info() returns for a model.cfg, made from E3M bones and motions"""
    anims = []
    for m in meta.get("motions") or []:
        a = OrderedDict(name=m["name"], source=m.get("source", ""), selection=m.get("bone", ""))
        a["minValue"], a["maxValue"] = m.get("range", [0, 1])
        a["sourceAddress"] = m.get("wrap", "clamp")
        if "start" in m:
            a["start"] = m["start"]
        if m["type"] == "hide":
            a["type"], a["hideValue"] = "hide", m.get("hideAt", 0.5)
            if "showAt" in m:
                a["unHideValue"] = m["showAt"]
            anims.append(a)
            continue
        axis, turn = m.get("axis") or {}, m["type"] == "rotate"
        a["memory"] = 0 if m.get("axisIn") == "mesh" else 1
        a["type"] = "rotation" if turn else "translation"
        k = -1 if turn else 1 / _line_length(meta["points"], axis)
        if "dir" in axis:
            sign = -1 if axis["dir"][0] == "-" else 1
            f = FIXED[axis["dir"][-1]]
            a["type"] += axis["dir"][-1].upper()
            k = sign * (f[1] if turn else f[2])
            if axis.get("at"):
                a["axis"] = axis["at"]
        elif "from" in axis:
            a["begin"], a["end"] = axis["from"], axis["to"]
        else:
            a["axis"] = axis.get("line", "")
        for i, v in enumerate(m["degrees" if turn else "metres"]):
            a[("angle%d" if turn else "offset%d") % i] = (np.radians(v) if turn else v) * k
        anims.append(a)
    bones = [[b["name"], b.get("parent", "")] for b in meta.get("bones") or []]
    if not bones and not anims:
        return None
    return OrderedDict([("class", meta["asset"]["name"]), ("skeletonName", meta["asset"]["name"]), ("sections", []),
                        ("bones", bones), ("animations", [{k: float(v) if isinstance(v, np.floating) else v
                                                           for k, v in a.items()} for a in anims])])


# ---------------------------------------------------------------- lods -> E3M

def from_lods(lods, name="model", meta=None, modelcfg=None, extra=None, vehicle=None):
    """E3M from P3D LODs. `meta`: the authored fields to keep (states, sockets' rules, tags); `modelcfg`: model_cfg_info();
    `vehicle`: the config class, whose AnimationSources say where a source rests"""
    m = E3M(copy.deepcopy(meta) if meta else OrderedDict(), lods, extra=extra)
    m.lost = []
    _derive(m, name)
    if modelcfg:
        m.meta["bones"], m.meta["motions"], m.lost = motions_from_cfg(modelcfg, m.meta["points"])
        rest = {k.lower(): _num(v.get("initPhase"), 0) for k, v in ((vehicle or {}).get("AnimationSources") or {}).items()
                if isinstance(v, dict)}
        for x in m.meta["motions"]:
            if rest.get(x["source"].lower()):
                x["start"] = rest[x["source"].lower()]
        _derive(m, name)
    return m


def _derive(m, name):
    """fill in everything that follows from the LODs, keep what a person wrote"""
    old = m.meta
    meta = OrderedDict(e3m="%d.%d" % VERSION)
    meta["asset"] = old.get("asset") or OrderedDict(name=name)
    meta["space"] = OrderedDict(left="+X", up="+Y", forward="+Z", hand="right", unit="m")
    for k in DERIVED:
        meta[k] = []
    for k in ("bones", "motions", "states", "uses"):
        meta[k] = old.get(k) or []
    meta["parts"] = old.get("parts") or OrderedDict()
    for k, v in old.items():
        meta.setdefault(k, v)
    bones = {b["name"].lower(): b["name"] for b in meta["bones"]}
    materials = OrderedDict()
    m.streams, m.p3d, m.praw = [], [], []
    used, counts, sockets = set(), {}, OrderedDict()
    keep_mesh = {x["name"]: x for x in old.get("meshes") or []}
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for L in m.lods:
        ps = _set_of(L)
        if ps:
            _points(L, ps, bones, meta["points"])
            taggs, raw = _raw_points(L)
            m.p3d.append(dict(set=ps, res=L.res, major=L.major, minor=L.minor, flags=int(L.flags), taggs=taggs))
            m.praw.append(raw)
            continue
        role = _role(L.res)
        i = counts.get(role, 0)
        counts[role] = i + 1
        mname = _unique("%s%d" % (role, i) if role in ("visual", "shadow", "other") else role, used)
        st, mm, p3d, raw = _encode_mesh(L, materials, meta["bones"])
        mesh = OrderedDict(name=mname, role=role)
        if role in ("visual", "shadow"):
            mesh["lod"] = i
        mesh.update(mm)
        mesh["props"] = OrderedDict(L.properties())
        mesh["p3d"] = {"res": L.res}
        for k, v in keep_mesh.get(mname, {}).items():
            mesh.setdefault(k, v)
        mesh.pop("chunk", None)
        meta["meshes"].append(mesh)
        m.streams.append(st)
        p3d["mesh"] = len(m.streams) - 1
        m.p3d.append(p3d)
        m.praw.append(raw)
        for p in L.proxies():
            _socket(L, p, mname, bones, sockets)
        _colliders(L, mname, role, meta["colliders"])
        if role in SEEN and len(st["POSITION"]):
            lo, hi = np.minimum(lo, st["POSITION"].min(0)), np.maximum(hi, st["POSITION"].max(0))
    if np.isfinite(lo).all():
        meta["bounds"] = OrderedDict(min=_floats(np.round(lo, 5)), max=_floats(np.round(hi, 5)))
    else:
        meta["bounds"] = None
    _merge(meta, old, sockets, materials)
    _heat_places(m, meta)
    m.meta = meta


def _heat_places(m, meta):
    """where each heat source is and how large, from its part or point; what else it says is written by a person"""
    heat = meta.get("heat")
    if not isinstance(heat, dict):
        return
    points = {p["name"].lower(): p["at"] for p in meta["points"]}
    for s in heat.get("sources") or []:
        if s.get("part"):
            found = next((f for f in (_part_place(x, st, s["part"]) for x, st in zip(meta["meshes"], m.streams)) if f), None)
            if found:
                s["at"], s["area"] = found
        elif s.get("point") and s["point"].lower() in points:
            s["at"] = _floats(np.round(np.mean(points[s["point"].lower()], 0), 5))


def _part_place(mesh, st, name):
    """middle and square metres of a part's faces"""
    i = next((i for i, p in enumerate(mesh["parts"]) if (p["name"] if isinstance(p, dict) else p).lower() == name.lower()), None)
    if i is None or not len(st["PART"].reshape(-1, 4)[i:i + 1]):
        return None
    first, count = st["PART"].reshape(-1, 4)[i][2:4]
    faces = st["PARTFACE"][first:first + count]
    if not len(faces):
        return None
    per = st["FACE"].astype(int) - 2
    start = np.concatenate([[0], np.cumsum(per)[:-1]])
    tris = np.concatenate([np.arange(start[f], start[f] + per[f]) for f in faces])
    P = st["POSITION"].reshape(-1, 3).astype(float)[st["INDEX"].reshape(-1, 3)[tris]]
    area = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / 2
    if area.sum() <= 0:
        return None
    at = (P.mean(1) * area[:, None]).sum(0) / area.sum()
    return _floats(np.round(at, 5)), _round(np.round(float(area.sum()), 6))


def _points(L, ps, bones, out):
    sels = [(n, s) for n, s in L.taggs if isinstance(s, Selection)]
    for n, s in sels:
        ix = s.point_indices()
        if not len(ix) or (n.lower() in bones and len(ix) > 2):
            continue
        e = OrderedDict(name=n, set=ps, at=[_floats(L.points[i] * FLIP) for i in ix])
        bone = next((bones[b.lower()] for b, t in sels if b != n and b.lower() in bones and t.pt[ix].all()), None)
        if bone:
            e["bone"] = bone
        out.append(e)


def _raw_points(L):
    raw, taggs = OrderedDict(pos=L.points, pfl=L.pt_flags.astype(np.uint32), nval=L.normals), []
    for i, (n, p) in enumerate(L.taggs):
        if isinstance(p, Selection):
            ix = p.point_indices()
            taggs.append([n, "part"])
            raw["p%d" % i], raw["w%d" % i] = ix.astype(np.uint32), p.pt[ix]
        elif n == "#Property#":
            taggs.append([n, "prop", p[0], p[1]])
        else:
            taggs.append([n, "raw"])
            raw["t%d" % i] = np.frombuffer(p if isinstance(p, bytes) else np.ascontiguousarray(p).tobytes(), np.uint8)
    return taggs, raw


def _socket(L, p, mesh, bones, out):
    key = (p["path"].lower(), p["index"])
    s = out.get(key)
    if s is None:
        s = out[key] = OrderedDict(name="", model=p["path"], index=p["index"], **_socket_frame(p))
        s["meshes"] = []
        o = p["tri"][0]
        b = next((bones[n.lower()] for n, q in L.selections().items() if n.lower() in bones and q.pt[o]), None)
        if b:
            s["bone"] = b
    s["meshes"].append(mesh)


def _colliders(L, mesh, role, out):
    if role not in COLLISION:
        return
    mass = L.mass()
    for n, s in L.selections().items():
        if not n.lower().startswith("component"):
            continue
        ix = s.point_indices()
        c = OrderedDict(name=n, mesh=mesh)
        if mass is not None and len(ix):
            c["mass"] = _round(np.round(mass[ix].sum(dtype=float), 4))
        out.append(c)


def _merge(meta, old, sockets, materials):
    """carry the hand-written fields of sockets, colliders, points and materials over to the fresh lists"""
    was = {(s["model"].lower(), s.get("index", 1)): s for s in old.get("sockets") or []}
    names = {s["name"].lower() for k, s in was.items() if k in sockets and s.get("name")}
    for k, s in sockets.items():
        o = was.get(k, {})
        s["name"] = o.get("name") or _unique("%s_%d" % (s["model"].replace("/", "\\").split("\\")[-1], s["index"]), names)
        for f, v in o.items():
            if f not in ("bone", "meshes"):
                s.setdefault(f, v)
        meta["sockets"].append(s)
    # A socket without a model was written by hand: no triangle stands for it, so it stays as it is.
    there = {x["name"] for x in meta["meshes"]}
    for k, s in was.items():
        if not k[0] and k not in sockets:
            s["meshes"] = [x for x in s.get("meshes", []) if x in there]
            meta["sockets"].append(s)
    for key, ident in (("colliders", ("mesh", "name")), ("points", ("set", "name"))):
        was = {tuple(x.get(i) for i in ident): x for x in old.get(key) or []}
        for x in meta[key]:
            for f, v in was.get(tuple(x[i] for i in ident), {}).items():
                if f not in ("bone", "mass"):
                    x.setdefault(f, v)
    was = {(x.get("texture", ""), x.get("source", "")): x for x in old.get("materials") or []}
    used = set()
    for tex, mat in materials:
        o = was.get((tex, mat), {})
        stem = (mat or tex or "none").replace("/", "\\").split("\\")[-1].rsplit(".", 1)[0]
        x = OrderedDict(name=_unique(o.get("name") or stem, used), texture=tex, source=mat)
        x["alpha"] = "cutout" if tex.lower().rsplit(".", 1)[0].endswith("_ca") else "opaque"
        x.update((f, v) for f, v in o.items() if f != "name")
        meta["materials"].append(x)
    solid = [c for c in meta["colliders"] if c["mesh"] == "collision" and c.get("mass")]
    phys = old.get("physics") if isinstance(old.get("physics"), dict) else {}
    phys = OrderedDict(phys)
    phys["mass"] = _round(np.round(sum(c["mass"] for c in solid), 4))
    meta["physics"] = phys


# ---------------------------------------------------------------- clothes

REACH = 0.024                     # metres of cloth that must lie around a point on all sides before the point counts as covered
SIDES = 7                         # of eight sides so many must be covered; at the edge of a garment three are open
ROOM = 0.045                      # cloth farther off the skin than this hides nothing
SWINGS = 0.7                      # the strip along a free edge that hides nothing, in shares of how far the cloth may go
SLANT = 0.7                       # by so much of its height loose cloth must reach farther, as one sees under its edge


def _surface(st):
    """points with a normal every few millimetres of a mesh"""
    p, n, t = st["POSITION"].astype(float), st["NORMAL"].astype(float), st["INDEX"].reshape(-1, 3).astype(int)
    out_p, out_n = [p[t].mean(1)], [n[t].mean(1)]
    tri_p, tri_n = p[t], n[t]
    for _ in range(6):            # large triangles in four until none is longer than a quarter of the reach
        long = np.linalg.norm(tri_p - np.roll(tri_p, 1, 1), axis=2).max(1) > REACH / 4
        if not long.any():
            break
        a, b = tri_p[long], tri_n[long]
        ma, mb = (a + np.roll(a, -1, 1)) / 2, (b + np.roll(b, -1, 1)) / 2
        four = lambda c, m: np.concatenate([np.stack([c[:, 0], m[:, 0], m[:, 2]], 1), np.stack([m[:, 0], c[:, 1], m[:, 1]], 1),  # noqa: E731
                                            np.stack([m[:, 2], m[:, 1], c[:, 2]], 1), m])
        tri_p, tri_n = four(a, ma), four(b, mb)
        out_p.append(tri_p.mean(1))
        out_n.append(tri_n.mean(1))
    p, n = np.concatenate(out_p), np.concatenate(out_n)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    _, i = np.unique(np.column_stack([np.floor(p / (REACH / 6)), np.round(n)]).astype(int), axis=0, return_index=True)
    return p[i], n[i]


def covered(body, garments):
    """which faces of a mesh (its streams) nobody can see under the clothes (their streams): around each corner cloth lies
    outside on all sides. So a strip of skin stays under every edge, and a hand beside the trousers is not hidden by them"""
    from scipy.spatial import cKDTree
    weld = body["WELD"].astype(int)
    pts, first = np.unique(weld, return_index=True)
    P = body["POSITION"][first].astype(float)
    N = np.zeros((weld.max() + 1, 3))
    np.add.at(N, weld, body["NORMAL"].astype(float))
    N = N[pts] / np.maximum(np.linalg.norm(N[pts], axis=1, keepdims=True), 1e-9)
    parts = [_surface(g) for g in garments]
    C, CN = np.concatenate([a for a, _ in parts]), np.concatenate([b for _, b in parts])
    near = cKDTree(C)
    hid = np.zeros(len(P), bool)
    far = float(np.hypot(REACH + SLANT * ROOM, ROOM))
    d, first = near.query(P, distance_upper_bound=ROOM)
    may = np.nonzero(d < ROOM)[0]
    # an edge looks up and a lining in: once more the way the cloth above them looks
    for look in (N, CN[np.minimum(first, len(C) - 1)]):
        axis = np.eye(3)[np.abs(look).argmin(1)]
        U = np.cross(look, axis)
        U /= np.maximum(np.linalg.norm(U, axis=1, keepdims=True), 1e-9)
        W = np.cross(look, U)
        left = may[~hid[may]]
        for a in range(0, len(left), 4000):
            i = left[a:a + 4000]
            hits = near.query_ball_point(P[i], far, workers=4)
            k = np.repeat(np.arange(len(i)), [len(h) for h in hits])
            j = np.concatenate([np.asarray(h, int) for h in hits]) if len(k) else np.zeros(0, int)
            d = C[j] - P[i][k]
            up, u, w = (d * look[i][k]).sum(1), (d * U[i][k]).sum(1), (d * W[i][k]).sum(1)
            flat = np.hypot(u, w)
            same = (CN[j] * look[i][k]).sum(1) > 0.2
            out = flat - SLANT * np.maximum(up, 0)
            ok = same & (up > -REACH / 2) & (up < ROOM) & (out < REACH) & (out > REACH / 2)
            side = np.floor((np.arctan2(w, u) / (2 * np.pi) + 1) * 8).astype(int) % 8
            sides = np.zeros((len(i), 8), bool)
            sides[k[ok], side[ok]] = True
            above = np.zeros(len(i), bool)            # and something right above it, not only around
            above[k[same & (up > (-0.002 if look is N else 0.0005)) & (flat < REACH / 2)]] = True
            if look is not N:                         # what lies outside the cloth, such as a hand, does not count
                outside = np.zeros(len(i), bool)
                outside[k[same & (up < 0) & (flat < REACH / 4)]] = True
                above &= ~outside
            hid[i] = (sides.sum(1) >= SIDES) & above
    whole = np.zeros(weld.max() + 1, bool)
    whole[pts] = hid
    v, mask = _polygons(body)
    # what is left in a hollow, such as the fork of the legs, shut in by hidden skin and with cloth near everywhere, goes too
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    close = np.zeros(len(whole), bool)
    close[pts[may]] = True
    c = weld[np.where(mask, v, v[:, :1])]
    a, b = c.ravel(), np.roll(c, 1, 1).ravel()
    e = ~whole[a] & ~whole[b]
    n, isle = connected_components(coo_matrix((np.ones(e.sum()), (a[e], b[e])), (len(whole),) * 2), False)
    rim = np.zeros(n, bool)       # only what borders on hidden skin is shut in; a palm lying on the cloth is not
    rim[isle[a[~whole[a] & whole[b]]]] = True
    rim[isle[b[~whole[b] & whole[a]]]] = True
    apart = rim & (np.bincount(isle, ~close, n) == 0)
    whole |= apart[isle] & close
    return (whole[weld[v]] | ~mask).all(1)


UNDER = 0.0030                    # what is worn over something stays this far off it
SPREAD = 0.024                    # and gives way as far around


def over(points, normals, garments):
    """how far points of clothes have to move so that they lie over other clothes (their streams), and how far each then is from
    them. So a shirt is cut on the figure alone and only gives way to trousers while they are worn"""
    from scipy.spatial import cKDTree
    P, N = np.asarray(points, float), np.asarray(normals, float)
    move, room = np.zeros_like(P), np.full(len(P), np.inf)
    parts = [_surface(g) for g in garments]
    if not parts or not len(P):
        return move, room
    C, CN = np.concatenate([a for a, _ in parts]), np.concatenate([b for _, b in parts])
    tree = cKDTree(C)
    look = np.nonzero(tree.query(P, distance_upper_bound=ROOM, workers=4)[0] < ROOM)[0]
    if not len(look):
        return move, room

    def around(p, n):
        """pairs of a point and a place on the clothes below: how high the point is over it, how much it counts, how alike they look"""
        for a in range(0, len(p), 4000):
            hits = tree.query_ball_point(p[a:a + 4000], ROOM, workers=4)
            k = a + np.repeat(np.arange(len(hits)), [len(h) for h in hits])
            if len(k):
                j = np.concatenate([np.asarray(h, int) for h in hits if len(h)])
                d = p[k] - C[j]
                up = (d * n[k]).sum(1)
                flat = np.linalg.norm(d - up[:, None] * n[k], axis=1)
                yield k, up, np.clip(1 - (flat / SPREAD) ** 2, 0, None) ** 2 * (np.abs(up) < SPREAD), (CN[j] * n[k]).sum(1), flat

    p, n = P[look], N[look]
    alike, seen = np.zeros(len(look)), np.zeros(len(look))
    for k, _, near, same, _ in around(p, n):
        alike += np.bincount(k, near * same * np.abs(same), len(look))
        seen += np.bincount(k, near, len(look))
    outer = np.nonzero(alike > 0.3 * seen)[0]         # the turned-in side of a hem looks the other way, its edge down
    if not len(outer):
        return move, room
    q, own = p[outer], n[outer]
    # folds would send neighbours against each other: all go the way their surroundings look
    d, j = cKDTree(q).query(q, min(48, len(q)), workers=4)
    w = np.clip(1 - (d / SPREAD) ** 2, 0, None) * ((own[j] * own[:, None]).sum(2) > 0)
    way = (own[j] * w[..., None]).sum(1)
    way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
    gone, top = np.zeros(len(q)), np.full(len(q), np.inf)
    for _ in range(3):
        need, top = np.zeros(len(q)), np.full(len(q), np.inf)
        for k, up, near, same, flat in around(q + way * gone[:, None], way):
            ok = (same > 0) & (near > 0)
            np.maximum.at(need, k[ok], (UNDER - up[ok]) * near[ok])
            ok &= flat < SPREAD / 4
            np.minimum.at(top, k[ok], up[ok])
        gone += need
    # and goes with the cloth it is sewn to
    d, j = cKDTree(q).query(p, workers=4)
    d[outer], j[outer] = 0, np.arange(len(outer))
    move[look] = way[j] * (gone[j] * np.clip(1 - (d / SPREAD) ** 2, 0, None) ** 2)[:, None]
    room[look] = np.maximum(top[j] - UNDER, 0)
    return move, room


def held(st, cloth):
    """a garment (its streams) without the strip along its free edges that swings: what flies up in a run hides nothing for good"""
    if not cloth:
        return st
    from scipy.spatial import cKDTree
    far = (np.asarray(cloth["LOOSE"], float)[cloth["ON"].astype(int)] * cloth["SHARE"]).sum(1)
    t = st["INDEX"].reshape(-1, 3).astype(int)
    e = np.sort(st["WELD"].astype(int)[np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])], axis=1)
    e, n = np.unique(e, axis=0, return_counts=True)
    rim = np.isin(st["WELD"], e[n == 1])
    if not rim.any():
        return st
    P = st["POSITION"].astype(float)
    swings = cKDTree(P[rim]).query(P)[0] < far * SWINGS
    return {**st, "INDEX": t[~swings[t].any(1)].ravel()}


def dress(body, garments):
    """one model of a figure and what it wears, with the covered skin left out; the models themselves stay as they are"""
    for g in garments:
        if not g.meta.get("wear"):
            raise ValueError("%s is no garment, its description has no wear" % g.meta["asset"]["name"])
    _derive(body, body.meta["asset"]["name"])
    vis = lambda m: next(i for i, L in enumerate(m.lods) if _role(L.res) == "visual" and not _set_of(L))  # noqa: E731
    at = vis(body)
    streams = lambda m, i: m.streams[sum(1 for L in m.lods[:i] if not _set_of(L))]  # noqa: E731
    for g in garments:
        _derive(g, g.meta["asset"]["name"])
    height = lambda g: g.meta["wear"].get("layer", 0)  # noqa: E731
    garments = sorted(garments, key=height)
    for i, g in enumerate(garments):
        under = [streams(x, vis(x)) for x in garments[:i] if height(x) < height(g)]
        if under:
            L = g.lods[vis(g)] = copy.deepcopy(g.lods[vis(g)])
            st = streams(g, vis(g))
            weld = st["WELD"].astype(int)
            rest, n = np.zeros((L.npts, 3)), np.zeros((L.npts, 3))
            rest[weld] = st["POSITION"]
            np.add.at(n, weld, st["NORMAL"].astype(float))
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            L.points = (L.points + over(rest, n, under)[0] * FLIP).astype(np.float32)
            _derive(g, g.meta["asset"]["name"])
    pieces, hidden = [], 0
    for m in [body, *garments]:
        cloth = [held(streams(g, vis(g)), g.cloth) for g in garments if g.meta["wear"].get("hides", True) and (m is body or height(g) > height(m))]
        L = m.lods[vis(m)]
        gone = np.zeros(L.nfaces, bool)
        if cloth:
            # the streams order their faces by material, the LOD has its own
            gone[m.praw[vis(m)]["order"].astype(int)] = covered(streams(m, vis(m)), cloth)
        pieces.append((L, ~gone))
        hidden += int(gone.sum())
    L = body.lods[at]
    out = Lod(L.res)
    used = []
    for M, k in pieces:
        u = np.zeros(M.npts, bool)
        u[M.face_pt[k][np.arange(4) < M.face_nv[k][:, None]]] = True
        used.append(u)
    base = np.concatenate([[0], np.cumsum([u.sum() for u in used])])
    nbase = np.concatenate([[0], np.cumsum([len(M.normals) for M, _ in pieces])])
    fbase = np.concatenate([[0], np.cumsum([k.sum() for _, k in pieces])])
    pick = lambda f: np.concatenate([f(M, k, u) for (M, k), u in zip(pieces, used)])  # noqa: E731
    out.points, out.pt_flags = pick(lambda M, k, u: M.points[u]), pick(lambda M, k, u: M.pt_flags[u])
    out.normals = pick(lambda M, k, u: M.normals)
    out.face_nv, out.face_uv, out.face_flags = pick(lambda M, k, u: M.face_nv[k]), pick(lambda M, k, u: M.face_uv[k]), pick(lambda M, k, u: M.face_flags[k])
    pt, nr, tx, mt, sel = [], [], [], [], OrderedDict()
    out.textures, out.materials = [], []
    for i, ((M, k), u) in enumerate(zip(pieces, used)):
        new = np.where(u, np.cumsum(u) - 1 + base[i], 0)
        corner = np.arange(4) < M.face_nv[k][:, None]
        pt.append(np.where(corner, new[M.face_pt[k]], 0))
        nr.append(np.where(corner, M.face_nrm[k] + nbase[i], 0))
        tx.append(M.face_tex[k] + len(out.textures))
        mt.append(M.face_mat[k] + len(out.materials))
        out.textures += list(M.textures)
        out.materials += list(M.materials)
        for name, s in M.taggs:
            if isinstance(s, Selection):
                if name not in sel:
                    sel[name] = Selection.empty(name, base[-1], fbase[-1])
                sel[name].pt[base[i]:base[i + 1]] = s.pt[u]
                sel[name].face[fbase[i]:fbase[i + 1]] = s.face[k]
    out.face_pt, out.face_nrm = np.concatenate(pt).astype(np.int32), np.concatenate(nr).astype(np.int32)
    out.face_tex, out.face_mat = np.concatenate(tx).astype(np.int32), np.concatenate(mt).astype(np.int32)
    out.taggs = list(sel.items())
    meta = OrderedDict((k, copy.deepcopy(body.meta[k])) for k in ("asset", "bones", "motions", "states", "uses", "parts") if k in body.meta)
    names = [m.meta["asset"]["name"] for m in [body, *garments]]
    meta["asset"] = OrderedDict(name="_".join(names), generator="p3dlib.e3m dress", of=names)
    meta["materials"] = [copy.deepcopy(x) for m in [body, *garments] for x in m.meta["materials"]]
    m = from_lods([out] + [copy.deepcopy(x) for x in body.lods if _set_of(x)], meta["asset"]["name"], meta=meta)
    m.hidden = hidden
    return m


# ---------------------------------------------------------------- file

def _json_bytes(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _stamp(meta, crcs):
    """ties the P3D block to the geometry it belongs to; editing states or tags does not break it"""
    geo = {"m": [[x["name"], x["role"], x["draws"], x["parts"], x["points"], x.get("props")] for x in meta["meshes"]],
           "p": [[p["name"], p["set"], p["at"]] for p in meta["points"]],
           "s": [[s["model"], s.get("index"), s["at"], s.get("rot"), s.get("scale"), s.get("meshes")]
                 for s in meta["sockets"]],
           "t": [[x.get("texture"), x.get("source")] for x in meta["materials"]],
           "c": [[c["mesh"], c["name"], c.get("mass")] for c in meta["colliders"]], "crc": crcs}
    return zlib.crc32(json.dumps(geo, sort_keys=True).encode())


def to_bytes(m, p3d_block=True, report=None):
    """the whole file; `report` is filled with check()'s findings"""
    _derive(m, m.meta.get("asset", {}).get("name", "model"))
    found = check(m)
    if report is not None:
        report.extend(found)
    meta = copy.deepcopy(m.meta)
    blocks = [pack_streams(st) for st in m.streams]
    for i, mesh in enumerate(meta["meshes"]):
        mesh["chunk"] = i + 1
    stamp = _stamp(meta, [zlib.crc32(b) for b in blocks])
    chunks = [(b"META", C_REQUIRED, 0, _json_bytes(meta))] + [(b"MESH", C_REQUIRED, 0, b) for b in blocks]
    if m.cloth is not None and m.geometry in (None, stamp):
        chunks.append((b"CLTH", C_GEOMETRY, 0, pack_streams(m.cloth)))
    if p3d_block and m.lods:
        st = OrderedDict(json=np.frombuffer(_json_bytes({"stamp": stamp, "lods": m.p3d}), np.uint8))
        for i, raw in enumerate(m.praw):
            for k, a in raw.items():
                st["%d.%s" % (i, k)] = a
        chunks.append((b"P3DC", C_GEOMETRY, 1, pack_streams(st)))
    for ty, fl, data in m.extra:
        if not fl & C_GEOMETRY or m.geometry == stamp:
            chunks.append((ty, fl, 1, data))
    o = HEAD.size + ENTRY.size * len(chunks)
    table, body = [], []
    for ty, fl, codec, data in chunks:
        raw = zlib.compress(data, 6) if codec else data
        pad = -o % 16
        o += pad
        table.append(ENTRY.pack(ty, fl, codec, zlib.crc32(raw), 0, o, len(raw), len(data)))
        body += [b"\0" * pad, raw]
        o += len(raw)
    table = b"".join(table)
    draft = any(f["level"] == "error" for f in found)
    m.draft = draft
    head = HEAD.pack(MAGIC, *VERSION, F_DRAFT if draft else 0, len(chunks), o, zlib.crc32(table), 0)
    return head + table + b"".join(body)


def write(path, m, p3d_block=True):
    """returns (bytes written, findings); the file appears whole or not at all"""
    report = []
    data = to_bytes(m, p3d_block, report)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return len(data), report


def chunks(data):
    """[(type, flags, bytes)] of a file and its draft flag, every checksum verified"""
    if data[:4] != MAGIC or len(data) < HEAD.size:
        raise ValueError("not an E3M file (header %r)" % data[:4])
    _, major, minor, flags, n, size, crc, _ = HEAD.unpack_from(data)
    if major != VERSION[0] or (major == 0 and minor != VERSION[1]):
        raise ValueError("E3M %d.%d is not supported, this reader knows %d.%d" % (major, minor, *VERSION))
    end = HEAD.size + n * ENTRY.size
    if size != len(data) or end > size:
        raise ValueError("the file is cut off")
    if zlib.crc32(data[HEAD.size:end]) != crc:
        raise ValueError("the chunk table is damaged")
    out = []
    for i in range(n):
        ty, fl, codec, c, _, o, stored, length = ENTRY.unpack_from(data, HEAD.size + i * ENTRY.size)
        raw = data[o:o + stored]
        if len(raw) != stored or zlib.crc32(raw) != c:
            raise ValueError("chunk %s is damaged" % ty.decode("latin1"))
        if codec > 1:
            raise ValueError("chunk %s uses unknown compression %d" % (ty.decode("latin1"), codec))
        if codec:
            z = zlib.decompressobj()
            raw = z.decompress(raw, length + 1)
        if len(raw) != length:
            raise ValueError("chunk %s has a wrong length" % ty.decode("latin1"))
        out.append((ty, fl, raw))
    return out, bool(flags & F_DRAFT)


def parse(data):
    found, draft = chunks(data)
    if not found or found[0][0] != b"META":
        raise ValueError("META must be the first chunk")
    meta = json.loads(found[0][2].decode("utf-8"), object_pairs_hook=OrderedDict)
    known, extra, p3dc, cloth = {b"META", b"MESH", b"P3DC", b"CLTH"}, [], None, None
    for ty, fl, raw in found:
        if ty not in known:
            if fl & C_REQUIRED:
                raise ValueError("the file needs the unknown chunk %s" % ty.decode("latin1"))
            extra.append((ty, fl, raw))
        elif ty == b"P3DC":
            p3dc = raw
        elif ty == b"CLTH":
            cloth = unpack_streams(raw)
    blocks = []
    for mesh in meta["meshes"]:
        c = mesh["chunk"]
        if not 0 < c < len(found) or found[c][0] != b"MESH":
            raise ValueError("mesh %s has no data" % mesh["name"])
        blocks.append(found[c][2])
    streams = [unpack_streams(b) for b in blocks]
    m = E3M(meta, [], draft, extra)
    m.cloth = cloth
    m.geometry = _stamp(meta, [zlib.crc32(b) for b in blocks])
    if p3dc is not None:
        st = unpack_streams(p3dc)
        j = json.loads(st.pop("json").tobytes().decode("utf-8"))
        if j["stamp"] == m.geometry:
            raws = [{} for _ in j["lods"]]
            for k, a in st.items():
                i, name = k.split(".", 1)
                raws[int(i)][name] = a
            m.lods = [_exact(p, r, streams, meta) for p, r in zip(j["lods"], raws)]
            m.exact = True
            return m
    m.lods = [_decode_mesh(st, mesh, meta) for st, mesh in zip(streams, meta["meshes"])] + _point_lods(meta)
    return m


def _exact(p, raw, streams, meta):
    if "set" not in p:
        return _decode_mesh(streams[p["mesh"]], meta["meshes"][p["mesh"]], meta, p, raw)
    L = Lod(p["res"])
    L.major, L.minor, L.flags = p["major"], p["minor"], p["flags"]
    L.points, L.pt_flags, L.normals = raw["pos"].copy(), raw["pfl"].copy(), raw["nval"].copy()
    L.textures, L.materials = [""], [""]
    for i, t in enumerate(p["taggs"]):
        if t[1] == "prop":
            v = (t[2], t[3])
        elif t[1] == "raw":
            v = mlod._parse_tagg(t[0], raw["t%d" % i].tobytes(), L.npts, 0)
        else:
            v = Selection.empty(t[0], L.npts, 0)
            v.pt[raw["p%d" % i]] = raw["w%d" % i]
        L.taggs.append((t[0], v))
    return L


def _point_lods(meta):
    out = []
    for res, ps in SETS:
        pts = [p for p in meta["points"] if p["set"] == ps]
        if not pts:
            continue
        L = Lod(res)
        L.points = np.array([a for p in pts for a in p["at"]], np.float32).reshape(-1, 3) * FLIP
        L.pt_flags = np.zeros(L.npts, np.uint32)
        L.textures, L.materials = [""], [""]
        o = 0
        sels = OrderedDict()
        for p in pts:
            for name in [p["name"]] + ([p["bone"]] if p.get("bone") else []):
                s = sels.setdefault(name, Selection.empty(name, L.npts, 0))
                s.pt[o:o + len(p["at"])] = 1
            o += len(p["at"])
        L.taggs = list(sels.items())
        out.append(L)
    return out


def read(path):
    with open(path, "rb") as f:
        return parse(f.read())


# ---------------------------------------------------------------- checker

def check(m):
    """everything a game should not have to find out; 'error' makes the file a draft"""
    meta, out = m.meta, []

    def say(level, code, where, text):
        out.append({"level": level, "code": code, "where": where, "text": text})

    meshes = [L for L in m.lods if not _set_of(L)]
    parts, seen = {}, {}
    last = {}
    for L, x, st in zip(meshes, meta["meshes"], m.streams):
        w = x["name"]
        low = [n.lower() for n in x["parts"]]
        for n in {n for n in low if low.count(n) > 1}:
            say("error", "part-twice", w, "část „%s“ je v síti dvakrát" % n)
        for n in x["parts"]:
            parts.setdefault(n.lower(), n)
            if x["role"] in SEEN:
                seen.setdefault(n.lower(), n)
        _check_mesh(L, x, st, say)
        if x["role"] in COLLISION:
            _check_solids(L, x, say)
        if x["role"] == "visual":
            if last and x["triangles"] > last["triangles"]:
                say("warning", "lod-order", w, "má víc trojúhelníků než bližší %s" % last["name"])
            last = x
    bones = _check_bones(meta, parts, say)
    _check_names(meta, say)
    _check_motions(meta, bones, say)
    states = _check_states(m, meshes, seen, say)
    points = {p["name"].lower() for p in meta["points"]}
    places = {s["name"].lower() for s in meta["sockets"]}
    for s in meta["sockets"]:
        for r in s.get("requires") or []:
            if r.lower() not in states and r.lower() not in parts and (r.lower() not in places or r.lower() == s["name"].lower()):
                say("error", "socket-requires", s["name"], "vyžaduje „%s“, takový stav, část ani jiný slot není" % r)
        if s.get("capacity") is not None and not (isinstance(s["capacity"], int) and s["capacity"] > 0):
            say("error", "socket-capacity", s["name"], "kapacita musí být celé kladné číslo")
    for n in meta["parts"]:
        if n.lower() not in parts:
            say("error", "part-missing", n, "význam je zapsaný u části, která v modelu není")
    for i, u in enumerate(meta["uses"]):
        w = "%s #%d" % (u.get("type"), i + 1)
        if u.get("type") not in USES:
            say("warning", "use-type", w, "neznámý druh použití")
        for k, known in (("part", parts), ("point", points)):
            if u.get(k) and u[k].lower() not in known:
                say("error", "use-target", w, "odkazuje na „%s“, které v modelu není" % u[k])
    _check_heat(meta, parts, points, say)
    if meta.get("wear") is not None:
        w = meta["wear"]
        if not (isinstance(w, dict) and isinstance(w.get("slot"), str) and w["slot"]):
            say("error", "wear-slot", "wear", "oblečení nemá místo na těle (slot)")
        if not any("JOINTS" in st for st in m.streams):
            say("error", "wear-bones", "wear", "oblečení nevisí na kostře")
    _check_cloth(m, say)
    if any(x["role"] == "collision" for x in meta["meshes"]) and not meta["physics"].get("mass"):
        say("warning", "no-mass", "collision", "model nemá hmotnost, ve hře by neměl fyziku")
    return out


CLOTH = {"AT": 3, "JOINTS": 4, "WEIGHTS": 4, "LOOSE": 1, "ROOM": 1, "TRI": 3, "THREAD": 2, "LONG": 1, "KIND": 1, "ON": 3, "SHARE": 3}


def _check_cloth(m, say):
    c = m.cloth
    if m.meta.get("cloth") is None and c is None:
        return
    if c is None or m.meta.get("cloth") is None:
        return say("error", "cloth-data", "cloth", "látka nemá síť pro simulaci, nebo ji nic nepopisuje")
    if any(k not in c or (c[k].shape[1] if c[k].ndim > 1 else 1) != n for k, n in CLOTH.items()):
        return say("error", "cloth-data", "cloth", "síti látky chybí proud")
    n, seen = len(c["AT"]), next((len(st["POSITION"]) for x, st in zip(m.meta["meshes"], m.streams) if x["role"] == "visual"), 0)
    if any(len(c[k]) != n for k in ("JOINTS", "WEIGHTS", "LOOSE", "ROOM")) or len(c["THREAD"]) != len(c["LONG"]) or len(c["LONG"]) != len(c["KIND"]):
        say("error", "cloth-data", "cloth", "proudy sítě látky mají různou délku")
    if len(c["ON"]) != seen or len(c["SHARE"]) != seen:
        say("error", "cloth-stale", "cloth", "síť látky patří k jiné podobě modelu")
    if any(len(c[k]) and c[k].max() >= n for k in ("TRI", "THREAD", "ON")):
        say("error", "cloth-data", "cloth", "síť látky ukazuje na bod, který nemá")
    if not all(np.isfinite(c[k]).all() for k in ("AT", "LOOSE", "ROOM", "LONG", "SHARE")) or (c["LONG"] <= 0).any() or (c["LOOSE"] < 0).any() or (c["ROOM"] < 0).any():
        say("error", "cloth-number", "cloth", "neplatná čísla v síti látky")
    if (c["WEIGHTS"].astype(int).sum(1) != 255).any():
        say("error", "cloth-weights", "cloth", "váhy bodu sítě nedávají 255")
    if not (c["LOOSE"] == 0).any():
        say("warning", "cloth-loose", "cloth", "látku nic nedrží na těle")


def _check_mesh(L, x, st, say):
    w = x["name"]
    if not (np.isfinite(st["POSITION"]).all() and np.isfinite(st["UV0"]).all() and np.isfinite(st["NORMAL"]).all()):
        say("error", "not-a-number", w, "síť obsahuje neplatná čísla")
        return
    if not len(st["INDEX"]):
        if x["role"] == "visual":
            say("warning", "empty", w, "síť nemá žádnou plochu")
        return
    t = st["INDEX"].reshape(-1, 3)
    P = st["POSITION"].astype(float)
    c = np.cross(P[t[:, 1]] - P[t[:, 0]], P[t[:, 2]] - P[t[:, 0]])
    area = np.linalg.norm(c, axis=1)
    flat = int((area < 1e-12).sum())
    if flat:
        say("warning", "flat-face", w, "%d trojúhelníků nemá plochu" % flat)
    if x["role"] in SEEN:
        s = (c * st["NORMAL"][t[:, 0]]).sum(1)[area > 1e-12]
        bad = float((s < 0).mean()) if len(s) else 0
        if bad > 0.5:
            say("warning", "normals", w, "%.0f %% ploch má normálu dovnitř tělesa" % (100 * bad))


def _check_solids(L, x, say):
    P = L.points.astype(float)
    covered = np.zeros(L.nfaces, bool)
    for n, s in L.selections().items():
        if s.is_proxy():
            covered[s.face_indices()] = True
            continue
        if not n.lower().startswith("component"):
            continue
        w, f = "%s/%s" % (x["name"], n), s.face_indices()
        covered[f] = True
        if len(f) < 4:
            say("warning", "solid-open", w, "není uzavřené těleso")
            continue
        edges = {}
        for i in f:
            q = L.face_pt[i, :L.face_nv[i]].tolist()
            for a, b in zip(q, q[1:] + q[:1]):
                edges[a, b] = edges.get((a, b), 0) + 1
        if any(k != 1 or edges.get((b, a)) != 1 for (a, b), k in edges.items()):
            say("warning", "solid-open", w, "není uzavřené těleso")
            continue
        v, p = L.face_pt[f], P[s.point_indices()]
        c = np.cross(P[v[:, 1]] - P[v[:, 0]], P[v[:, 2]] - P[v[:, 0]])
        ln = np.linalg.norm(c, axis=1)
        ok = ln > 1e-12
        d = (c[ok] / ln[ok, None]) @ p.T - (c[ok] / ln[ok, None] * P[v[ok, 0]]).sum(1)[:, None]
        tol = max(0.002, 0.004 * float(np.ptp(p, axis=0).max()))
        if d.min() < -tol:
            if d.max() > tol:
                say("warning", "solid-concave", w, "není konvexní (o %.1f cm)" % (100 * min(-d.min(), d.max())))
            else:
                say("warning", "solid-inside-out", w, "má plochy obrácené dovnitř")
    if x["role"] != "buoyancy" and not covered.all():
        say("warning", "solid-loose", x["name"], "%d ploch nepatří žádnému kolidéru" % (~covered).sum())


def _check_bones(meta, parts, say):
    bones = {}
    for b in meta["bones"]:
        if b["name"].lower() in bones:
            say("error", "bone-twice", b["name"], "kost je v kostře dvakrát")
        if b.get("parent") and b["parent"].lower() not in bones:
            say("error", "bone-parent", b["name"], "rodič „%s“ v kostře není nebo je až za ní" % b["parent"])
        bones[b["name"].lower()] = b
    return bones


def _check_heat(meta, parts, points, say):
    heat = meta.get("heat")
    if not heat:
        return
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v)
    looks = {g["name"]: set(g.get("looks") or {}) for g in meta["states"]}
    for i, s in enumerate(heat.get("sources") or []):
        w = "teplo %s" % (s.get("name") or i + 1)
        if not (num(s.get("power")) and s["power"] > 0):
            say("error", "heat-power", w, "nemá výkon ve wattech")
        for k, known in (("part", parts), ("point", points)):
            if s.get(k) and s[k].lower() not in known:
                say("error", "heat-target", w, "vychází z „%s“, které v modelu není" % s[k])
        if not s.get("at"):
            say("error", "heat-target", w, "nemá místo: chybí část s plochou nebo bod")
        for k in ("radiant", "inside"):
            if k in s and not (num(s[k]) and 0 <= s[k] <= 1):
                say("error", "heat-share", w, "%s musí být podíl 0 až 1" % k)
        if num(s.get("radiant", .3)) and num(s.get("inside", 0)) and s.get("radiant", .3) + s.get("inside", 0) > 1:
            say("error", "heat-share", w, "sálání a ohřev modelu dají dohromady víc než celý výkon")
        for g, on in (s.get("when") or {}).items():
            if g not in looks or not set(on) <= looks[g]:
                say("error", "heat-when", w, "hoří ve stavu „%s“, který v modelu není" % g)
    for i, l in enumerate(heat.get("layers") or []):
        w = "vrstva %s" % (l.get("name") or i + 1)
        if not (num(l.get("thickness")) and l["thickness"] > 0):
            say("error", "heat-layer", w, "nemá tloušťku v metrech")
        for k in ("density", "capacity", "conducts"):
            if k in l and not (num(l[k]) and l[k] > 0):
                say("error", "heat-layer", w, "%s musí být kladné číslo" % k)
        for k in ("absorbs", "passes"):
            if k in l and not (num(l[k]) and 0 <= l[k] <= 1):
                say("error", "heat-layer", w, "%s musí být podíl 0 až 1" % k)


def _check_names(meta, say):
    for key in ("sockets", "materials", "motions", "states"):
        low = [x.get("name", "").lower() for x in meta[key]]
        for n in sorted({n for n in low if low.count(n) > 1}):
            say("error", "name-twice", key, "jméno „%s“ je použité vícekrát" % n)
    sockets = {s["name"].lower() for s in meta["sockets"]}
    for c in meta["colliders"]:
        if c["name"].lower() in sockets:
            say("error", "name-clash", c["name"], "kolidér se jmenuje stejně jako slot")


def _check_motions(meta, bones, say):
    pts = {}
    for p in meta["points"]:
        pts.setdefault(p["name"].lower(), len(p["at"]))
    for m in meta["motions"]:
        w = m["name"]
        if m.get("bone", "").lower() not in bones:
            say("error", "motion-bone", w, "hýbe kostí „%s“, která v kostře není" % m.get("bone", ""))
        if m.get("type") not in ("rotate", "slide", "hide"):
            say("error", "motion-type", w, "neznámý druh pohybu")
        if "start" in m and not min(m["range"]) <= m["start"] <= max(m["range"]) and m.get("wrap", "clamp") == "clamp":
            say("warning", "motion-start", w, "klidová poloha leží mimo rozsah")
        if m.get("wrap", "clamp") not in WRAPS:
            say("error", "motion-wrap", w, "neznámé chování za koncem rozsahu")
        a = m.get("axis") or {}
        if m.get("axisIn") == "mesh" or m.get("type") == "hide":
            continue
        for k, need in (("line", 2), ("from", 1), ("to", 1), ("at", 1)):
            if isinstance(a.get(k), str) and pts.get(a[k].lower(), 0) < need:
                say("error", "motion-axis", w, "osa „%s“ nemá %s" % (a[k], "dva body" if need == 2 else "bod"))
        if m.get("type") in ("rotate", "slide") and not a:
            say("error", "motion-axis", w, "nemá osu")


def _check_states(m, meshes, seen, say):
    """groups of looks; an exhaustive group must account for every visible face"""
    out = set()
    for g in m.meta["states"]:
        w, shown, always = g["name"], set(), [n.lower() for n in g.get("always") or []]
        looks = g.get("looks") or {}
        if not looks:
            say("error", "state-empty", w, "skupina nemá žádný stav")
        if g.get("default") not in looks and looks:
            say("error", "state-default", w, "výchozí stav „%s“ ve skupině není" % g.get("default"))
        for n, ps in looks.items():
            out.add(("%s:%s" % (w, n)).lower())
            shown.update(p.lower() for p in ps)
        for p in sorted(shown.union(always)):
            if p not in seen:
                say("error", "state-part", w, "ukazuje část „%s“, která není v žádné viditelné síti" % p)
        if not g.get("exhaustive"):
            continue
        for L, x in zip(meshes, m.meta["meshes"]):
            if x["role"] not in SEEN:
                continue
            on = np.zeros(L.nfaces, bool)
            for n, s in L.selections().items():
                if s.is_proxy() or n.lower() in shown or n.lower() in always:
                    on[s.face_indices()] = True
            left = int((~on).sum())
            if left:
                say("error", "state-leftover", "%s/%s" % (w, x["name"]),
                    "%d ploch nepatří žádnému stavu, byly by vidět pořád" % left)
    return out


# ---------------------------------------------------------------- command line

def load_any(path):
    """(E3M) from a .p3d with its model.cfg, from an .e3m or from a .glb"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] == MAGIC:
        return parse(data)
    if path.lower().endswith((".glb", ".gltf")):
        from . import glb
        m, m.lost = glb.load(path)
        return m
    stem = os.path.splitext(os.path.basename(path))[0]
    mc = cfg.find_up(os.path.dirname(os.path.abspath(path)), "model.cfg")
    info = cfg.model_cfg_info(cfg.parse_file(mc), stem) if mc else None
    cc = cfg.find_up(os.path.dirname(os.path.abspath(path)), "config.cpp") if info else None
    veh = cfg.find_vehicle_class(cfg.parse_file(cc), stem) if cc else None
    return from_lods(mlod.parse(data), stem, modelcfg=info, vehicle=veh and veh[1])


def export_maps(path, roots=("P:/", "C:/repos/")):
    """PNG maps for the engine beside an .e3m; Bohemia's textures (dz\\...) stay out. -> names of materials left without"""
    from PIL import Image
    from . import paa
    m, here, left = read(path), os.path.dirname(os.path.abspath(path)), []

    def find(tex):
        tex = (tex or "").replace("\\", "/").strip("/")
        if not tex or tex.startswith("#") or tex.lower().startswith("dz/"):
            return None
        return next((r + tex for r in roots if os.path.isfile(r + tex)), None)

    def image(tex, mode):
        return Image.open(paa.paa_to_png(tex)).convert(mode)

    for x in m.meta["materials"]:
        color, rv = find(x["texture"]), find(x["source"])
        if not color:
            if x["texture"]:
                left.append(x["name"])
            continue
        stem = os.path.basename(color).rsplit(".", 1)[0].rsplit("_", 1)[0]
        kinds = {s["kind"]: find(s["texture"]) for s in cfg.parse_rvmat(rv)["stages"]} if rv else {}
        os.makedirs(here + "/textures", exist_ok=True)
        maps = x["maps"] = OrderedDict()

        def put(kind, im):
            maps[kind] = "textures/%s_%s.png" % (stem, kind)
            im.save(os.path.join(here, maps[kind]), optimize=True)

        put("color", image(color, "RGB" if x["alpha"] == "opaque" else "RGBA"))
        if kinds.get("nohq"):
            r, g, b = image(kinds["nohq"], "RGB").split()
            put("normal", Image.merge("RGB", (r, g.point(lambda v: 255 - v), b)))
        if kinds.get("smdi"):
            _, _, gloss = image(kinds["smdi"], "RGB").split()
            shade = image(kinds["as"], "RGB").split()[1] if kinds.get("as") else Image.new("L", gloss.size, 255)
            put("orm", Image.merge("RGB", (shade.resize(gloss.size), gloss.point(lambda v: 255 - v * 3 // 4),
                                           Image.new("L", gloss.size, 0))))
    write(path, m)
    return left


def print_report(found, limit=40):
    for f in found[:limit]:
        print("%-7s %-16s %s: %s" % (f["level"], f["code"], f["where"], f["text"]))
    if len(found) > limit:
        print("... a dalších %d" % (len(found) - limit))
    n = sum(f["level"] == "error" for f in found)
    print("chyb %d, upozornění %d%s" % (n, len(found) - n, " -> koncept (DRAFT)" if n else ""))
    return n


def main(argv):
    if len(argv) > 3 and argv[0] == "dress":
        m = dress(read(argv[1]), [read(p) for p in argv[2:-1]])
        n, found = write(argv[-1], m)
        print(argv[-1], n, "bajtů, skrytých ploch:", m.hidden)
        return 1 if print_report(found) else 0
    if len(argv) < 2 or argv[0] not in ("convert", "check", "dump", "maps") or (argv[0] == "convert" and len(argv) < 3):
        print(__doc__)
        return 2
    if argv[0] == "maps":
        for x in export_maps(argv[1]):
            print("bez textur, patří Bohemii nebo chybí:", x)
        return 0
    if argv[0] == "convert" and argv[1].lower().endswith((".glb", ".gltf")):
        from . import glb
        m, notes = glb.load(argv[1], textures=os.path.join(os.path.dirname(os.path.abspath(argv[2])), "textures"))
        for x in notes:
            print("pozor:", x)
    else:
        m = load_any(argv[1])
    if argv[0] == "dump":
        print(json.dumps(m.meta, ensure_ascii=False, indent=1))
        return 0
    if argv[0] == "check":
        to_bytes(m, report=(found := []))
        return 1 if print_report(found) else 0
    if argv[2].lower().endswith(".e3m"):
        n, found = write(argv[2], m)
        for x in getattr(m, "lost", []):
            print("nepřevedený pohyb z model.cfg:", x)
        print(argv[2], n, "bajtů")
        return 1 if print_report(found) else 0
    print(argv[2], mlod.write(argv[2], m.lods), "bajtů")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
