"""glTF 2.0 (.glb, .gltf) into E3M: what Blender and most sources of models write.

How names in the scene are read (Blender's objects):
  door            a part of that name, for states, motions and scripts
  door_lod1       the same part, simpler; without any the engine makes its own
  col_wall        a convex collision (also UCX_..., COL_...); without any a hull goes round every loose piece
  an empty        a point of that name
An armature makes bones; clips() gives its motions. Materials keep their pictures.
"""
import base64
import json
import os
import re
import struct
from collections import OrderedDict
from io import BytesIO
from urllib.parse import unquote

import numpy as np

from . import e3m, mlod

KINDS = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
CAN = {"KHR_texture_transform", "KHR_materials_emissive_strength", "KHR_materials_specular", "KHR_materials_ior",
       "KHR_materials_clearcoat", "KHR_materials_sheen", "KHR_materials_transmission", "KHR_materials_volume",
       "KHR_lights_punctual", "KHR_mesh_quantization"}
COLLISION = re.compile(r"^(col|ucx|ubx|collision)[_.\-]", re.I)
LOD = re.compile(r"[_.\-]?lod[_\-]?(\d)$", re.I)
CORNERS = 48        # of one hull; the engine takes 255 at most
PIECES = 32         # hulls made by themselves


class GlbError(ValueError):
    pass


def turned(q):
    """matrices of quaternions x y z w"""
    x, y, z, w = np.moveaxis(np.asarray(q, float) / np.linalg.norm(q, axis=-1, keepdims=True), -1, 0)
    m = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    return np.moveaxis(m, (0, 1), (-2, -1))


def plain(name, or_="part"):
    """a name the engine takes"""
    s = "".join(c if c.isascii() and c.isalnum() else "_" for c in name.lower())
    return re.sub("_+", "_", s).strip("_") or or_


class Glb:
    """A file as it is: arrays, pictures and where its nodes lie."""

    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        self.dir, inner = os.path.dirname(os.path.abspath(path)), b""
        if d[:4] == b"glTF":
            at, self.j = 12, None
            while at + 8 <= len(d):
                n, kind = struct.unpack_from("<II", d, at)
                if kind == 0x4E4F534A:
                    self.j = json.loads(d[at + 8:at + 8 + n])
                elif kind == 0x004E4942:
                    inner = d[at + 8:at + 8 + n]
                at += 8 + n
        else:
            try:
                self.j = json.loads(d)
            except ValueError:
                self.j = None
        if not isinstance(self.j, dict) or "asset" not in self.j:
            raise GlbError("toto není .glb ani .gltf")
        odd = set(self.j.get("extensionsRequired", [])) - CAN
        if odd:
            raise GlbError("soubor používá %s; vyexportuj ho bez komprese" % ", ".join(sorted(odd)))
        self.buffers = [self.read(b["uri"]) if "uri" in b else inner for b in self.j.get("buffers", [])]
        self.nodes = self.j.get("nodes", [])
        self.up = {c: i for i, n in enumerate(self.nodes) for c in n.get("children", [])}
        self.moved = {}

    def read(self, uri):
        if uri.startswith("data:"):
            return base64.b64decode(uri.split(",", 1)[1])
        path = os.path.abspath(os.path.join(self.dir, unquote(uri)))
        if not path.startswith(self.dir + os.sep):
            raise GlbError("soubor odkazuje mimo svou složku: " + uri)
        with open(path, "rb") as f:
            return f.read()

    def view(self, i):
        v = self.j["bufferViews"][i]
        o = v.get("byteOffset", 0)
        return self.buffers[v["buffer"]][o:o + v["byteLength"]], v.get("byteStride")

    def _numbers(self, view, offset, kind, count, w):
        t = np.dtype(KINDS[kind])
        data, stride = self.view(view)
        stride = stride or t.itemsize * w
        if count and offset + stride * (count - 1) + t.itemsize * w > len(data):
            raise GlbError("soubor je useknutý")
        raw = np.frombuffer(data, np.uint8, offset=offset)
        return np.lib.stride_tricks.as_strided(raw, (count, t.itemsize * w), (stride, 1)).copy().view(t).reshape(count, w)

    def array(self, i):
        a = self.j["accessors"][i]
        t, w, n = np.dtype(KINDS[a["componentType"]]), WIDE[a["type"]], a["count"]
        out = self._numbers(a["bufferView"], a.get("byteOffset", 0), a["componentType"], n, w) if "bufferView" in a else np.zeros((n, w), t)
        if "sparse" in a:
            s = a["sparse"]
            at = self._numbers(s["indices"]["bufferView"], s["indices"].get("byteOffset", 0), s["indices"]["componentType"], s["count"], 1)
            out[at[:, 0]] = self._numbers(s["values"]["bufferView"], s["values"].get("byteOffset", 0), a["componentType"], s["count"], w)
        return np.maximum(out / float(np.iinfo(t).max), -1.0) if a.get("normalized") else out

    def own(self, i, moved=None):
        """a node against the one above it; `moved` replaces its parts"""
        n, m = self.nodes[i], np.eye(4)
        moved = moved or {}
        if "matrix" in n and not moved:
            return np.array(n["matrix"], float).reshape(4, 4).T
        m[:3, :3] = turned(moved.get("rotation", n.get("rotation", (0, 0, 0, 1)))) * np.array(moved.get("scale", n.get("scale", (1, 1, 1))), float)
        m[:3, 3] = moved.get("translation", n.get("translation", (0, 0, 0)))
        return m

    def place(self, i):
        if i not in self.moved:
            self.moved[i] = self.place(self.up[i]) @ self.own(i) if i in self.up else self.own(i)
        return self.moved[i]

    def picture(self, texture):
        from PIL import Image
        t = self.j["textures"][texture["index"]]
        im = self.j["images"][t["source"]]
        return Image.open(BytesIO(self.view(im["bufferView"])[0] if "bufferView" in im else self.read(im["uri"])))

    def shown(self):
        """nodes of the scene; a file may keep others it does not show"""
        scenes = self.j.get("scenes")
        todo = list(scenes[self.j.get("scene", 0)].get("nodes", [])) if scenes else [i for i in range(len(self.nodes)) if i not in self.up]
        out = []
        while todo:
            i = todo.pop(0)
            out.append(i)
            todo += self.nodes[i].get("children", [])
        return out

    def name(self, i):
        n = self.nodes[i]
        return n.get("name") or (self.j["meshes"][n["mesh"]].get("name") if "mesh" in n else None) or "node_%d" % i


# ---------------------------------------------------------------- pieces

class Piece:
    """Triangles of one object and one material, in the engine's space."""

    def __init__(self, name, material, p, n, uv, f, w=None):
        self.name, self.material, self.p, self.n, self.uv, self.f, self.w = name, material, p, n, uv, f, w


def _normals(p, f):
    n = np.zeros_like(p)
    each = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    for k in range(3):
        np.add.at(n, f[:, k], each)
    return n


def _triangles(g, prim, count):
    f = g.array(prim["indices"])[:, 0].astype(int) if "indices" in prim else np.arange(count)
    mode = prim.get("mode", 4)
    if mode == 4:
        return f[:len(f) // 3 * 3].reshape(-1, 3)
    if mode == 5:
        t = np.stack([f[:-2], f[1:-1], f[2:]], 1)
        t[1::2] = t[1::2][:, [1, 0, 2]]
        return t
    if mode == 6:
        return np.stack([np.full(len(f) - 2, f[0]), f[1:-1], f[2:]], 1)
    return np.zeros((0, 3), int)


def skeleton(g):
    """(nodes that are bones, parents first; their engine names; where each rests as a matrix)"""
    shown = g.shown()
    rests = {}
    for s in g.j.get("skins", []):
        inv = g.array(s["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float) if "inverseBindMatrices" in s else None
        for k, i in enumerate(s["joints"]):
            rests.setdefault(i, np.linalg.inv(inv[k]) if inv is not None else g.place(i))
    order = [i for i in shown if i in rests]
    names, used = {}, set()
    for i in order:
        n = base = plain(g.name(i).split(":")[-1], "bone")
        k = 2
        while n in used:
            n, k = "%s_%d" % (base, k), k + 1
        used.add(n)
        names[i] = n
    return order, names, rests


def _above(g, i, among):
    i = g.up.get(i)
    while i is not None and i not in among:
        i = g.up.get(i)
    return i


def pieces(g, order, notes):
    """(what is seen by its LOD, collisions, points)"""
    seen, solid, points = {}, [], []
    index = {i: k for k, i in enumerate(order)}
    materials = g.j.get("materials", [])
    used = {}
    for i in g.shown():
        n = g.nodes[i]
        if i in index:
            continue
        name, m = g.name(i), g.place(i)
        if "mesh" not in n:
            if not n.get("children") and "camera" not in n and not n.get("extensions"):
                points.append((plain(name, "point"), m[:3, 3]))
            continue
        lod = 0
        col = bool(COLLISION.match(name))
        if not col and LOD.search(name):
            lod, name = int(LOD.search(name).group(1)), LOD.sub("", name)
        part = plain(name)
        if not col:
            # Two objects of one name in one LOD stay two parts.
            k, base = 2, part
            while used.get((lod, part), i) != i:
                part, k = "%s_%d" % (base, k), k + 1
            used[lod, part] = i
        skin = g.j["skins"][n["skin"]] if "skin" in n else None
        for prim in g.j["meshes"][n["mesh"]]["primitives"]:
            a = prim["attributes"]
            if "KHR_draco_mesh_compression" in prim.get("extensions", {}):
                raise GlbError("soubor je komprimovaný (Draco); vyexportuj ho bez komprese")
            p = g.array(a["POSITION"]).astype(float)
            f = _triangles(g, prim, len(p))
            if not len(f):
                continue
            nrm = g.array(a["NORMAL"]).astype(float) if "NORMAL" in a else _normals(p, f)
            uv = g.array(a["TEXCOORD_0"]).astype(float) if "TEXCOORD_0" in a else np.zeros((len(p), 2))
            w = None
            if skin and "JOINTS_0" in a and not col:
                js, ws = g.array(a["JOINTS_0"]).astype(int), g.array(a["WEIGHTS_0"]).astype(float)
                if "JOINTS_1" in a:
                    notes.append("%s: některé body drží víc než 4 kosti, nejslabší se vynechaly" % part)
                ws = ws / np.maximum(ws.sum(1, keepdims=True), 1e-9)
                bone = np.array([index[j] for j in skin["joints"]])
                w = np.zeros((len(p), len(order)))
                for k in range(4):
                    np.add.at(w, (np.arange(len(p)), bone[js[:, k]]), ws[:, k])
                # A mesh with bones lies where its bones rest, wherever its object is.
                mm = np.eye(4)
            else:
                mm = m
                hold = _above(g, i, index)
                if hold is not None and not col:
                    w = np.zeros((len(p), len(order)))
                    w[:, index[hold]] = 1
            r = mm[:3, :3]
            p = p @ r.T + mm[:3, 3]
            nrm = nrm @ np.linalg.inv(r)
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
            if np.linalg.det(r) < 0:
                f = f[:, ::-1]
            # Triangles of no size say nothing and spoil normals.
            size = np.linalg.norm(np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]]), axis=1)
            f = f[size > 1e-12]
            mat = prim.get("material")
            if col:
                solid.append((part, p[np.unique(f)] if len(f) else p))
                continue
            info = (materials[mat].get("pbrMetallicRoughness", {}).get("baseColorTexture", {}) if mat is not None else {})
            t = info.get("extensions", {}).get("KHR_texture_transform")
            if t:
                c, s = np.cos(t.get("rotation", 0)), np.sin(t.get("rotation", 0))
                uv = (uv * t.get("scale", (1, 1))) @ np.array([[c, s], [-s, c]]).T + t.get("offset", (0, 0))
            seen.setdefault(lod, []).append(Piece(part, mat, p, nrm, uv, f, w))
    return seen, solid, points


# ---------------------------------------------------------------- collisions

def _loose(p, f):
    """triangles that hang together, corners at one place counted as one"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    _, same = np.unique(np.round(p, 4), axis=0, return_inverse=True)
    t = same.reshape(-1)[f]
    n = int(t.max()) + 1
    e = coo_matrix((np.ones(len(t) * 2), (np.r_[t[:, 0], t[:, 1]], np.r_[t[:, 1], t[:, 2]])), (n, n))
    _, of = connected_components(e, directed=False)
    return of[t[:, 0]]


def _corners(p):
    """the few points that hold a hull round them, never quite flat"""
    from scipy.spatial import ConvexHull, QhullError
    p = np.unique(np.round(p, 5), axis=0)
    mid = p.mean(0)
    _, _, axes = np.linalg.svd(p - mid, full_matrices=False) if len(p) > 2 else (0, 0, np.eye(3))
    axes = np.vstack([axes, np.eye(3)])[:3] if len(axes) < 3 else axes
    for a in axes:
        if np.ptp((p - mid) @ a) < 0.004:
            p = np.vstack([p - a * 0.002, p + a * 0.002])
    if len(p) > CORNERS:
        k = np.arange(CORNERS - 6) + 0.5
        down, round_ = np.arccos(1 - 2 * k / (CORNERS - 6)), np.pi * (1 + 5 ** 0.5) * k
        ways = np.vstack([np.eye(3), -np.eye(3), np.stack([np.cos(round_) * np.sin(down), np.cos(down), np.sin(round_) * np.sin(down)], 1)])
        size = np.maximum(np.ptp(p, axis=0), 1e-6)
        p = p[np.unique(np.argmax((p / size) @ ways.T, axis=0))]
    try:
        return p[ConvexHull(p).vertices]
    except QhullError:
        lo, hi = p.min(0) - 0.002, p.max(0) + 0.002
        return np.array([[(lo, hi)[(i >> a) & 1][a] for a in range(3)] for i in range(8)])


def _volume(p):
    from scipy.spatial import ConvexHull
    return ConvexHull(p).volume


def own_solids(seen, notes):
    """hulls round the loose pieces of what is seen"""
    found = []
    for q in seen:
        if not len(q.f):
            continue
        of = _loose(q.p, q.f)
        for k in np.unique(of):
            t = q.f[of == k]
            a, b, c = (q.p[t[:, i]] for i in range(3))
            found.append((q.name, q.p[np.unique(t)], abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6))
    if len(found) > PIECES:
        # Too many: each object gets one, and if that is still many, the smallest are left out.
        names = OrderedDict()
        for n, p, v in found:
            names.setdefault(n, []).append((p, v))
        found = [(n, np.vstack([p for p, _ in x]), sum(v for _, v in x)) for n, x in names.items()]
        found.sort(key=lambda x: -np.prod(np.ptp(x[1], axis=0) + 0.01))
        if len(found) > PIECES:
            notes.append("%d drobných částí je bez kolize" % (len(found) - PIECES))
            found = found[:PIECES]
    out = []
    for n, p, v in found:
        h = _corners(p)
        full = _volume(h)
        if full > 0.05 and v < full * 0.35:
            notes.append("%s: kolize ho celý vyplní, i když je dutý nebo členitý; přidej mu vlastní tvary col_…" % n)
        out.append((n, h))
    return out


def _geometry(solids, kg):
    from scipy.spatial import ConvexHull
    hulls = [_corners(p) for _, p in solids]
    size = np.array([_volume(h) for h in hulls])
    x = mlod.Lod(1e13)
    faces, first, spans = [], 0, []
    for p in hulls:
        h, start = ConvexHull(p), len(faces)
        for t, q in zip(h.simplices, h.equations):
            a, b, c = p[t]
            # A P3D is seen in a mirror: from outside they run the other way round.
            faces.append([*((t if np.dot(np.cross(b - a, c - a), q[:3]) > 0 else t[::-1]) + first), 0])
        spans.append((first, first + len(p), start, len(faces)))
        first += len(p)
    n = len(faces)
    x.points = (np.vstack(hulls) * (1, 1, -1)).astype(np.float32)
    x.pt_flags = np.zeros(first, np.uint32)
    x.face_nv, x.face_pt = np.full(n, 3, np.uint8), np.array(faces, np.int32)
    x.normals, x.face_nrm = np.array([[0, 1, 0]], np.float32), np.zeros((n, 4), np.int32)
    x.face_uv, x.face_flags = np.zeros((n, 4, 2), np.float32), np.zeros(n, np.uint32)
    x.face_tex, x.face_mat = np.zeros(n, np.int32), np.zeros(n, np.int32)
    x.textures, x.materials = [""], [""]
    mass = np.zeros(first, np.float32)
    for k, (a, b, c, d) in enumerate(spans):
        s = mlod.Selection.empty("Component%02d" % (k + 1), first, n)
        s.pt[a:b], s.face[c:d] = 1, 1
        x.taggs.append((s.name, s))
        mass[a:b] = (kg or 0) * size[k] / size.sum() / (b - a)
    if kg:
        x.taggs.append(("#Mass#", mass))
    return x


# ---------------------------------------------------------------- the model

def _visual(res, parts, names, bones):
    x = mlod.Lod(res)
    first = np.cumsum([0] + [len(q.p) for q in parts])
    kinds = list(OrderedDict.fromkeys(names[q.material] for q in parts))
    turn = np.array([1, 1, -1.0])
    f = np.vstack([q.f + a for q, a in zip(parts, first)])
    uv = np.vstack([q.uv for q in parts])
    # The mirror along Z does to faces what a P3D wants; its normals point inwards.
    x.points = (np.vstack([q.p for q in parts]) * turn).astype(np.float32)
    x.normals = (-np.vstack([q.n for q in parts]) * turn).astype(np.float32)
    x.pt_flags, x.face_nv = np.zeros(len(x.points), np.uint32), np.full(len(f), 3, np.uint8)
    x.face_pt = np.pad(f, ((0, 0), (0, 1))).astype(np.int32)
    x.face_nrm = x.face_pt.copy()
    x.face_uv = np.pad(uv[f], ((0, 0), (0, 1), (0, 0))).astype(np.float32)
    x.face_flags, x.face_tex = np.zeros(len(f), np.uint32), np.zeros(len(f), np.int32)
    x.face_mat = np.concatenate([np.full(len(q.f), kinds.index(names[q.material])) for q in parts]).astype(np.int32)
    x.textures, x.materials = [""], kinds
    at = np.cumsum([0] + [len(q.f) for q in parts])
    for name in OrderedDict.fromkeys(q.name for q in parts):
        if name in bones:
            continue
        s = mlod.Selection.empty(name, len(x.points), len(f))
        for k, q in enumerate(parts):
            if q.name == name:
                s.pt[first[k]:first[k + 1]], s.face[at[k]:at[k + 1]] = 1, 1
        x.taggs.append((name, s))
    if bones and any(q.w is not None for q in parts):
        w = np.vstack([q.w if q.w is not None else np.zeros((len(q.p), len(bones))) for q in parts])
        for i, b in enumerate(bones):
            s = mlod.Selection.empty(b, len(x.points), len(f))
            s.pt[:] = [mlod.byte_from_weight(float(k)) if k > 0.004 else 0 for k in w[:, i]]
            if s.pt.any():
                s.face[:] = (w[:, i] > 0.004)[f].all(1)
                x.taggs.append((b, s))
    return x


def _looks(g, names, stem, textures, most, notes):
    """what each used material looks like; its pictures are written into `textures`, None writes none"""
    from PIL import Image
    out, done = {}, {}
    for i, name in names.items():
        m = g.j["materials"][i] if i is not None else {}
        pbr, maps = m.get("pbrMetallicRoughness", {}), OrderedDict()

        def put(kind, key, make):
            if textures is None:
                return
            if key not in done:
                im = make()
                im.thumbnail((most, most), Image.LANCZOS)
                file = "%s_%s_%s.png" % (stem, name, kind)
                os.makedirs(textures, exist_ok=True)
                im.save(os.path.join(textures, file), optimize=True)
                done[key] = "textures/" + file
            maps[kind] = done[key]

        source = lambda t: g.j["textures"][t["index"]]["source"]  # noqa: E731
        see = m.get("alphaMode", "OPAQUE")
        color, normal, rough, shade = pbr.get("baseColorTexture"), m.get("normalTexture"), pbr.get("metallicRoughnessTexture"), m.get("occlusionTexture")
        if color:
            put("color", ("c", source(color), see), lambda: g.picture(color).convert("RGB" if see == "OPAQUE" else "RGBA"))
        if normal:
            put("normal", ("n", source(normal)), lambda: g.picture(normal).convert("RGB"))
        if rough or shade:
            def orm():
                base = g.picture(rough or shade).convert("RGB")
                a = np.array(base) if rough else np.full((*base.size[::-1], 3), 255, np.uint8)
                a[..., 0] = np.array(g.picture(shade).convert("RGB").resize(base.size))[..., 0] if shade else 255
                return Image.fromarray(a)
            put("orm", ("o", source(rough) if rough else None, source(shade) if shade else None), orm)
        look = {"name": name, "tint": [round(float(v), 4) for v in pbr.get("baseColorFactor", (1, 1, 1, 1))[:3]],
                "roughness": pbr.get("roughnessFactor", 1.0) if i is not None else 0.8, "metallic": pbr.get("metallicFactor", 1.0) if i is not None else 0.0,
                "alpha": {"MASK": "cutout", "BLEND": "blend"}.get(see, "opaque")}
        if maps:
            look["maps"] = maps
        if m.get("emissiveTexture") or any(m.get("emissiveFactor", (0, 0, 0))):
            notes.append("%s: vlastní záření se nepřevádí, dej ho záznamu věci (glow nebo lampa)" % name)
        out[name] = look
    return out


def load(path, name=None, textures=None, mass=None, most=2048):
    """(E3M, notes) of a .glb or .gltf"""
    g, notes = Glb(path), []
    name = plain(name or os.path.splitext(os.path.basename(path))[0], "model")
    order, bone_names, rests = skeleton(g)
    seen, solid, points = pieces(g, order, notes)
    if 0 not in seen:
        raise GlbError("v souboru není žádný viditelný model")
    used, names = set(), {}
    for i in OrderedDict.fromkeys(q.material for k in sorted(seen) for q in seen[k]):
        n = base = plain(g.j["materials"][i].get("name", "material_%d" % i), "material") if i is not None else "plain"
        k = 2
        while n in used:
            n, k = "%s_%d" % (base, k), k + 1
        used.add(n)
        names[i] = n
    bones = [bone_names[i] for i in order]
    lods, last = [], []
    for k in sorted(seen):
        # What has no simpler shape of its own stays as it was.
        own = {q.name for q in seen[k]}
        last = seen[k] + [q for q in last if q.name not in own]
        lods.append(_visual(len(lods) + 1.0, last, names, bones))
    made = solid or own_solids(seen[0], notes)
    if made:
        lods.append(_geometry(made, mass))
    if points:
        x = mlod.Lod(1e15)
        x.points = np.array([p for _, p in points]).astype(np.float32) * np.float32([1, 1, -1])
        x.pt_flags = np.zeros(len(points), np.uint32)
        for n in OrderedDict.fromkeys(n for n, _ in points):
            s = mlod.Selection.empty(n, len(points), 0)
            s.pt[[i for i, (m, _) in enumerate(points) if m == n]] = 1
            x.taggs.append((n, s))
        lods.append(x)
    meta = OrderedDict()
    if order:
        meta["bones"] = [dict({"name": bone_names[i], "at": [round(float(v), 6) for v in rests[i][:3, 3]]},
                              **({"parent": bone_names[u]} if (u := _above(g, i, rests)) is not None else {})) for i in order]
    m = e3m.from_lods(lods, name, meta=meta)
    looks = _looks(g, names, name, textures, most, notes)
    for x in m.meta["materials"]:
        x.update(looks.get(x["source"], {}))
        if not x.get("maps"):
            x.pop("maps", None)
    size = np.ptp(np.vstack([q.p for q in seen[0]]), axis=0)
    if size.max() > 150 or size.max() < 0.01:
        notes.append("model měří %.3g m; před exportem použij v Blenderu Apply Scale" % size.max())
    m.facts = {"size": size, "triangles": [int(sum(len(q.f) for q in seen[k])) for k in sorted(seen)], "hulls": len(made), "own": bool(solid),
               "materials": len(names), "bones": len(order), "points": len(points)}
    return m, notes


# ---------------------------------------------------------------- motions

def _sampled(times, values, how, t, turns):
    k = np.clip(np.searchsorted(times, t, "right") - 1, 0, max(len(times) - 2, 0))
    if len(times) == 1:
        return np.repeat(values[:1], len(t), 0) if how != "CUBICSPLINE" else np.repeat(values[1:2], len(t), 0)
    gap = times[k + 1] - times[k]
    u = np.clip((t - times[k]) / np.maximum(gap, 1e-9), 0, 1)[:, None]
    if how == "STEP":
        return values[np.where(t >= times[-1], len(times) - 1, k)]
    if how == "CUBICSPLINE":
        v = values.reshape(len(times), 3, -1)
        a, b, g = v[k, 1], v[k + 1, 1], gap[:, None]
        out = (2 * u ** 3 - 3 * u ** 2 + 1) * a + (u ** 3 - 2 * u ** 2 + u) * g * v[k, 2] + (3 * u ** 2 - 2 * u ** 3) * b + (u ** 3 - u ** 2) * g * v[k + 1, 0]
    else:
        a, b = values[k], values[k + 1]
        if turns:
            b = np.where((a * b).sum(1, keepdims=True) < 0, -b, b)
            c = np.clip((a * b).sum(1, keepdims=True), -1, 1)
            angle = np.arccos(c)
            s = np.maximum(np.sin(angle), 1e-9)
            near = angle < 1e-3
            a, b = a * np.where(near, 1 - u, np.sin((1 - u) * angle) / s), b * np.where(near, u, np.sin(u * angle) / s)
            out = a + b
        else:
            out = a + (b - a) * u
    return out / np.linalg.norm(out, axis=1, keepdims=True) if turns else out


def clips(path, rate=30):
    """[{name, frames (n, bones, 3, 4) against the parent about the rest, names, joints, rate, loops, travel}]"""
    g = Glb(path)
    order, names, rests = skeleton(g)
    if not order:
        return []
    back = {i: np.linalg.inv(rests[i]) for i in order}
    out = []
    for k, a in enumerate(g.j.get("animations", [])):
        ways, long = {}, 0.0
        for c in a["channels"]:
            what, node = c["target"].get("path"), c["target"].get("node")
            if node is None or what not in ("rotation", "translation", "scale"):
                continue
            s = a["samplers"][c["sampler"]]
            times, values = g.array(s["input"])[:, 0].astype(float), g.array(s["output"]).astype(float)
            ways.setdefault(node, {})[what] = (times, values, s.get("interpolation", "LINEAR"))
            long = max(long, times[-1])
        if not ways or long <= 0:
            continue
        n = max(int(round(long * rate)), 1) + 1
        t = np.linspace(0, long, n)
        made = {i: {w: _sampled(*v, t, w == "rotation") for w, v in x.items()} for i, x in ways.items()}
        frames = np.zeros((n, len(order), 3, 4))
        for j in range(n):
            at = {}

            def place(i):
                if i not in at:
                    own = g.own(i, {w: v[j] for w, v in made[i].items()}) if i in made else g.own(i)
                    at[i] = place(g.up[i]) @ own if i in g.up else own
                return at[i]
            moved = {}
            for b, i in enumerate(order):
                d = place(i) @ back[i]
                # Bones of the engine turn and move; a size that changes is left out.
                u, _, v = np.linalg.svd(d[:3, :3])
                r = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ v))]) @ v
                spot = d[:3, :3] @ rests[i][:3, 3] + d[:3, 3]
                d = np.eye(4)
                d[:3, :3], d[:3, 3] = r, spot - r @ rests[i][:3, 3]
                moved[i] = d
                up = _above(g, i, rests)
                frames[j, b] = (np.linalg.inv(moved[up]) @ d if up is not None else d)[:3]
        # What walks away with its root is travel, and the clip itself stays at its place.
        joints = np.array([rests[i][:3, 3] for i in order])
        root = np.einsum("fij,j->fi", frames[:, 0, :, :3], joints[0]) + frames[:, 0, :, 3]
        travel = (root[-1] - root[0]) * (1, 0, 1)
        if np.linalg.norm(travel) > 0.05:
            for b, i in enumerate(order):
                if _above(g, i, rests) is None:
                    frames[:, b, :, 3] -= np.linspace(0, 1, n)[:, None] * travel
        else:
            travel = np.zeros(3)
        loops = bool(np.abs(frames[0] - frames[-1]).max() < 0.02)
        out.append({"name": plain(a.get("name", "clip_%d" % k), "clip"), "frames": frames, "names": [names[i] for i in order], "joints": joints,
                    "rate": (n - 1) / long, "loops": loops, "travel": travel})
    return out
