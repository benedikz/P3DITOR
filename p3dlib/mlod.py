"""MLOD (P3DM v256) reader and writer.

Unlike mlod_edit.parse_lods this keeps everything: point flags, normals,
face normal indices, face flags, materials, and every TAGG (named selections
with weights, #Mass#, #Property#, #SharpEdges#, #UVSet#, #Lock#, #Hidden#,
#Selected#, #Animation# and anything unknown as raw bytes). A file read and
written back unchanged is byte-identical (checked on the LIAZ body, wheels
and doors).

Layout (little endian):
  "MLOD" u32 version(0x101) u32 nlods
  per LOD: "P3DM" u32 major(28) u32 minor(0x100) u32 npts u32 nnorm u32 nfaces u32 flags
           npts x (f32 x y z, u32 flags)
           nnorm x (f32 x y z)
           nfaces x (u32 nverts, 4 x (u32 pt, u32 norm, f32 u, f32 v), u32 flags,
                     asciiz texture, asciiz material)
           "TAGG" then (u8 active, asciiz name, u32 len, bytes) until "#EndOfFile#"
           f32 resolution

Selection weight byte: 0 = out, 1 = weight 1.0, b>1 = (256-b)/255.
"""
import struct
from collections import OrderedDict

import numpy as np

MAGIC = b"MLOD"
LOD_MAGIC = b"P3DM"

# resolution -> kind name (engine names as Object Builder shows them)
SPECIAL_LODS = [
    (1.0e13, "Geometry"),
    (2.0e13, "Geometry Buoyancy"),
    (4.0e13, "Geometry PhysX"),
    (1.0e15, "Memory"),
    (2.0e15, "LandContact"),
    (3.0e15, "Roadway"),
    (4.0e15, "Paths"),
    (5.0e15, "HitPoints"),
    (6.0e15, "View Geometry"),
    (7.0e15, "Fire Geometry"),
    (8.0e15, "View Cargo Geometry"),
    (9.0e15, "View Cargo Fire Geometry"),
    (1.0e16, "View Commander"),
    (1.1e16, "View Commander Geometry"),
    (1.2e16, "View Commander Fire Geometry"),
    (1.3e16, "View Pilot Geometry"),
    (1.4e16, "View Pilot Fire Geometry"),
    (1.5e16, "View Gunner Geometry"),
    (1.6e16, "View Gunner Fire Geometry"),
    (1.7e16, "Sub Parts"),
    (1.8e16, "ShadowVolume View Cargo"),
    (1.9e16, "ShadowVolume View Pilot"),
    (2.0e16, "ShadowVolume View Gunner"),
    (2.1e16, "Wreck"),
]


def lod_kind(res):
    """Human name + category for a resolution value."""
    r = float(res)
    for value, name in SPECIAL_LODS:
        if abs(r - value) <= value * 1e-3:
            cat = "memory" if name in ("Memory", "LandContact", "Roadway", "Paths", "HitPoints") else "geometry"
            if name.startswith("ShadowVolume"):
                cat = "shadow"
            if name == "Wreck":
                cat = "geometry"
            return name, cat
    if 10000.0 <= r < 20000.0:
        return "ShadowVolume %g" % (r - 10000.0), "shadow"
    if abs(r - 1000.0) < 0.5:
        return "View Gunner", "visual"
    if abs(r - 1100.0) < 0.5:
        return "View Pilot", "visual"
    if abs(r - 1200.0) < 0.5:
        return "View Cargo", "visual"
    return "Resolution %g" % r, "visual"


def weight_from_byte(b):
    if b == 0:
        return 0.0
    if b == 1:
        return 1.0
    return (256 - int(b)) / 255.0


def byte_from_weight(w):
    if w <= 0.0:
        return 0
    if w >= 0.999:
        return 1
    return int(min(255, max(2, round(256 - w * 255.0))))


class Selection:
    """Named selection: per-point weight bytes and per-face membership."""

    def __init__(self, name, pt_bytes, face_bytes):
        self.name = name
        self.pt = np.asarray(pt_bytes, dtype=np.uint8)     # weight bytes
        self.face = np.asarray(face_bytes, dtype=np.uint8)  # 0/1

    @classmethod
    def empty(cls, name, npts, nfaces):
        return cls(name, np.zeros(npts, np.uint8), np.zeros(nfaces, np.uint8))

    def point_indices(self):
        return np.nonzero(self.pt)[0]

    def face_indices(self):
        return np.nonzero(self.face)[0]

    def weights(self):
        idx = self.point_indices()
        return idx, np.array([weight_from_byte(b) for b in self.pt[idx]])

    def is_proxy(self):
        return self.name.lower().startswith("proxy:")

    def to_json(self):
        idx = self.point_indices()
        out = {"p": idx.tolist(), "f": self.face_indices().tolist()}
        bytes_ = self.pt[idx]
        if len(idx) and not np.all(bytes_ == 1):
            out["pw"] = [round(weight_from_byte(b), 4) for b in bytes_]
        return out

    @classmethod
    def from_json(cls, name, j, npts, nfaces):
        s = cls.empty(name, npts, nfaces)
        p = np.asarray(j.get("p", []), dtype=np.int64)
        if len(p):
            if "pw" in j and len(j["pw"]) == len(p):
                s.pt[p] = [byte_from_weight(float(w)) for w in j["pw"]]
            else:
                s.pt[p] = 1
        f = np.asarray(j.get("f", []), dtype=np.int64)
        if len(f):
            s.face[f] = 1
        return s


class Lod:
    def __init__(self, res=1.0):
        self.res = float(res)
        self.major = 28
        self.minor = 0x100
        self.flags = 0
        self.points = np.zeros((0, 3), np.float32)
        self.pt_flags = np.zeros(0, np.uint32)
        self.normals = np.zeros((0, 3), np.float32)
        self.face_nv = np.zeros(0, np.uint8)
        self.face_pt = np.zeros((0, 4), np.int32)
        self.face_nrm = np.zeros((0, 4), np.int32)
        self.face_uv = np.zeros((0, 4, 2), np.float32)
        self.face_flags = np.zeros(0, np.uint32)
        self.face_tex = np.zeros(0, np.int32)     # index into self.textures
        self.face_mat = np.zeros(0, np.int32)     # index into self.materials
        self.textures = []
        self.materials = []
        # TAGGs in file order; each entry (name, payload) where payload is
        # a Selection, or a parsed object for the known #...# tags, or bytes
        self.taggs = []

    # ------------------------------------------------------------ props
    @property
    def npts(self):
        return len(self.points)

    @property
    def nfaces(self):
        return len(self.face_nv)

    def selections(self):
        return OrderedDict((t[0], t[1]) for t in self.taggs if isinstance(t[1], Selection))

    def properties(self):
        return [t[1] for t in self.taggs if t[0] == "#Property#"]

    def get_property(self, key, default=None):
        for k, v in self.properties():
            if k.lower() == key.lower():
                return v
        return default

    def set_property(self, key, value):
        for i, (n, payload) in enumerate(self.taggs):
            if n == "#Property#" and payload[0].lower() == key.lower():
                self.taggs[i] = (n, (payload[0], str(value)))
                return
        # keep properties after the selections, before #EndOfFile#
        self.taggs.append(("#Property#", (key, str(value))))

    def mass(self):
        for n, p in self.taggs:
            if n == "#Mass#":
                return p
        return None

    def kind(self):
        return lod_kind(self.res)

    def proxies(self):
        """Proxy frames from 'proxy:<path>.NNN' selections (file space)."""
        out = []
        for name, sel in self.selections().items():
            if not sel.is_proxy():
                continue
            idx = sel.point_indices()
            if len(idx) != 3:
                continue
            body = name[6:]
            path, _, num = body.rpartition(".")
            try:
                index = int(num)
            except ValueError:
                path, index = body, 1
            frame = proxy_frame(self.points[idx].astype(float))
            out.append({"sel": name, "path": path, "index": index,
                        "tri": idx.tolist(), "faces": sel.face_indices().tolist(),
                        "frame": frame})
        return out

    # ------------------------------------------------------------ json
    def to_json(self, with_faces=True):
        name, cat = self.kind()
        j = {
            "res": self.res, "kind": name, "cat": cat,
            "major": self.major, "minor": self.minor, "flags": int(self.flags),
            "pts": np.round(self.points.astype(np.float64), 6).ravel().tolist(),
            "ptFlags": self.pt_flags.astype(np.int64).tolist() if np.any(self.pt_flags) else [],
            "normals": np.round(self.normals.astype(np.float64), 5).ravel().tolist(),
            "textures": list(self.textures), "materials": list(self.materials),
            "sels": OrderedDict(), "props": [], "mass": None, "sharp": None,
            "otherTaggs": [], "proxies": self.proxies(),
        }
        if with_faces:
            j["faceNV"] = self.face_nv.astype(np.int64).tolist()
            j["faceV"] = self.face_pt.astype(np.int64).ravel().tolist()
            j["faceN"] = self.face_nrm.astype(np.int64).ravel().tolist()
            j["faceUV"] = np.round(self.face_uv.astype(np.float64), 6).ravel().tolist()
            j["faceFlags"] = self.face_flags.astype(np.int64).tolist()
            j["faceTex"] = self.face_tex.astype(np.int64).tolist()
            j["faceMat"] = self.face_mat.astype(np.int64).tolist()
        for n, p in self.taggs:
            if isinstance(p, Selection):
                j["sels"][n] = p.to_json()
            elif n == "#Property#":
                j["props"].append([p[0], p[1]])
            elif n == "#Mass#":
                j["mass"] = np.round(p.astype(np.float64), 4).tolist()
            elif n == "#SharpEdges#":
                j["sharp"] = p.astype(np.int64).tolist()
            else:
                j["otherTaggs"].append({"name": n, "len": len(p) if isinstance(p, (bytes, bytearray)) else -1})
        return j

    @classmethod
    def from_json(cls, j, keep_raw_from=None):
        """Rebuild a LOD from the editor's JSON. keep_raw_from: the LOD the
        JSON was derived from, whose unknown raw TAGGs survive when the point
        and face counts did not change."""
        L = cls(j["res"])
        L.major = int(j.get("major", 28))
        L.minor = int(j.get("minor", 0x100))
        L.flags = int(j.get("flags", 0))
        L.points = np.asarray(j["pts"], np.float32).reshape(-1, 3)
        n = len(L.points)
        pf = j.get("ptFlags") or []
        L.pt_flags = np.asarray(pf, np.uint32) if len(pf) == n else np.zeros(n, np.uint32)
        L.normals = np.asarray(j.get("normals", []), np.float32).reshape(-1, 3)
        L.face_nv = np.asarray(j.get("faceNV", []), np.uint8)
        nf = len(L.face_nv)
        L.face_pt = np.asarray(j.get("faceV", []), np.int32).reshape(nf, 4)
        L.face_nrm = np.asarray(j.get("faceN", []), np.int32).reshape(nf, 4)
        L.face_uv = np.asarray(j.get("faceUV", []), np.float32).reshape(nf, 4, 2)
        L.face_flags = np.asarray(j.get("faceFlags", [0] * nf), np.uint32)
        L.face_tex = np.asarray(j.get("faceTex", [0] * nf), np.int32)
        L.face_mat = np.asarray(j.get("faceMat", [0] * nf), np.int32)
        L.textures = list(j.get("textures", [""]))
        L.materials = list(j.get("materials", [""]))
        if not L.textures:
            L.textures = [""]
        if not L.materials:
            L.materials = [""]
        if len(L.normals) == 0 and nf:
            L.normals = np.zeros((1, 3), np.float32)
            L.normals[0] = (0, 1, 0)
            L.face_nrm[:] = 0
        # JSON carries 6 decimals; anything within rounding of the original
        # file takes the original float32 bits, so an untouched model saves
        # byte-identical and touched points keep only their real change.
        base = keep_raw_from
        if base is not None and base.npts == n:
            close = np.all(np.abs(L.points.astype(np.float64) - base.points.astype(np.float64)) < 2e-6, axis=1)
            L.points[close] = base.points[close]
            if not len(pf):
                L.pt_flags = base.pt_flags.copy()
        if base is not None and len(base.normals) == len(L.normals):
            close = np.all(np.abs(L.normals.astype(np.float64) - base.normals.astype(np.float64)) < 2e-5, axis=1)
            L.normals[close] = base.normals[close]
        if base is not None and base.nfaces == nf and nf:
            close = np.all(np.abs(L.face_uv.astype(np.float64) - base.face_uv.astype(np.float64)) < 2e-6, axis=(1, 2))
            L.face_uv[close] = base.face_uv[close]
        for name, s in j.get("sels", {}).items():
            L.taggs.append((name, Selection.from_json(name, s, n, nf)))
        if j.get("mass") is not None and len(j["mass"]) == n:
            mass = np.asarray(j["mass"], np.float32)
            bm = base.mass() if base is not None else None
            if bm is not None and len(bm) == n:
                close = np.abs(mass.astype(np.float64) - bm.astype(np.float64)) < 2e-4
                mass[close] = bm[close]
            L.taggs.append(("#Mass#", mass))
        if j.get("sharp"):
            L.taggs.append(("#SharpEdges#", np.asarray(j["sharp"], np.uint32).reshape(-1, 2)))
        if keep_raw_from is not None and keep_raw_from.npts == n and keep_raw_from.nfaces == nf:
            for tn, tp in keep_raw_from.taggs:
                if isinstance(tp, (bytes, bytearray)):
                    L.taggs.append((tn, tp))
        for k, v in j.get("props", []):
            L.taggs.append(("#Property#", (str(k), str(v))))
        if keep_raw_from is not None:
            # the file's own order of TAGGs; whatever is new goes last
            place, seen = {}, {}
            for i, (tn, _) in enumerate(keep_raw_from.taggs):
                place[tn, seen.setdefault(tn, 0)] = i
                seen[tn] += 1
            seen, keyed = {}, []
            for t in L.taggs:
                n_th = seen[t[0]] = seen.get(t[0], -1) + 1
                keyed.append((place.get((t[0], n_th), len(place)), t))
            L.taggs = [t for _, t in sorted(keyed, key=lambda x: x[0])]
        return L


def proxy_frame(tri):
    """Frame of a proxy triangle (3 x xyz, file space). Object Builder's
    triangle has the origin at the right angle, the long leg (2 units) is
    'up' (Y) and the short leg (1 unit) is 'forward' (Z); X = Y x Z. Legs are
    told apart by length, the origin by the right angle."""
    P = np.asarray(tri, float)
    best, bi = None, 0
    for i in range(3):
        a = P[(i + 1) % 3] - P[i]
        b = P[(i + 2) % 3] - P[i]
        la, lb = np.linalg.norm(a), np.linalg.norm(b)
        if la < 1e-9 or lb < 1e-9:
            continue
        c = abs(float(a @ b) / (la * lb))
        if best is None or c < best:
            best, bi = c, i
    o = P[bi]
    a = P[(bi + 1) % 3] - o
    b = P[(bi + 2) % 3] - o
    if np.linalg.norm(a) >= np.linalg.norm(b):
        up, fwd = a, b
    else:
        up, fwd = b, a
    lu, lf = np.linalg.norm(up), np.linalg.norm(fwd)
    y = up / lu if lu > 1e-9 else np.array([0.0, 1.0, 0.0])
    z = fwd / lf if lf > 1e-9 else np.array([0.0, 0.0, 1.0])
    # re-orthogonalise z against y (hand-edited triangles drift)
    z = z - y * float(z @ y)
    nz = np.linalg.norm(z)
    z = z / nz if nz > 1e-9 else np.cross(y, [1.0, 0.0, 0.0])
    x = np.cross(y, z)
    return {"o": np.round(o, 6).tolist(), "x": np.round(x, 6).tolist(),
            "y": np.round(y, 6).tolist(), "z": np.round(z, 6).tolist(),
            "scale": round(float(lf), 6)}


def proxy_triangle(frame, scale=0.25):
    """Inverse of proxy_frame: three file-space points for a frame dict."""
    o = np.asarray(frame["o"], float)
    y = np.asarray(frame["y"], float)
    z = np.asarray(frame["z"], float)
    s = float(frame.get("scale") or scale)
    return np.array([o, o + y * 2.0 * s, o + z * s])


# ---------------------------------------------------------------- reading

def _asciiz(d, o):
    e = d.index(b"\0", o)
    return d[o:e].decode("latin1"), e + 1


def read(path):
    with open(path, "rb") as f:
        return parse(f.read())


def parse(d):
    if d[:4] != MAGIC:
        head = d[:4]
        raise ValueError("not MLOD (header %r)%s" % (head, " - binarised ODOL" if head == b"ODOL" else ""))
    version, nlods = struct.unpack_from("<II", d, 4)
    o = 12
    lods = []
    for _ in range(nlods):
        if d[o:o + 4] != LOD_MAGIC:
            raise ValueError("LOD header missing at %d" % o)
        major, minor, npts, nnorm, nf, flags = struct.unpack_from("<6I", d, o + 4)
        o += 28
        L = Lod()
        L.major, L.minor, L.flags = major, minor, flags
        raw = np.frombuffer(d, dtype=np.uint8, count=npts * 16, offset=o).reshape(npts, 16)
        L.points = raw[:, :12].copy().view(np.float32).reshape(npts, 3)
        L.pt_flags = raw[:, 12:16].copy().view(np.uint32).reshape(npts)
        o += npts * 16
        L.normals = np.frombuffer(d, dtype=np.float32, count=nnorm * 3, offset=o).reshape(nnorm, 3).copy()
        o += nnorm * 12
        nv = np.zeros(nf, np.uint8)
        fpt = np.zeros((nf, 4), np.int32)
        fnr = np.zeros((nf, 4), np.int32)
        fuv = np.zeros((nf, 4, 2), np.float32)
        ffl = np.zeros(nf, np.uint32)
        ftx = np.zeros(nf, np.int32)
        fmt = np.zeros(nf, np.int32)
        tex_idx, mat_idx = {}, {}
        textures, materials = [], []
        up = struct.Struct("<I" + "IIff" * 4 + "I").unpack_from
        for fi in range(nf):
            rec = up(d, o)
            o += 72
            nv[fi] = rec[0]
            for k in range(4):
                fpt[fi, k] = rec[1 + 4 * k]
                fnr[fi, k] = rec[2 + 4 * k]
                fuv[fi, k, 0] = rec[3 + 4 * k]
                fuv[fi, k, 1] = rec[4 + 4 * k]
            ffl[fi] = rec[17]
            e = d.index(b"\0", o)
            tex = d[o:e]
            o = e + 1
            e = d.index(b"\0", o)
            mat = d[o:e]
            o = e + 1
            ti = tex_idx.get(tex)
            if ti is None:
                ti = tex_idx[tex] = len(textures)
                textures.append(tex.decode("latin1"))
            mi = mat_idx.get(mat)
            if mi is None:
                mi = mat_idx[mat] = len(materials)
                materials.append(mat.decode("latin1"))
            ftx[fi] = ti
            fmt[fi] = mi
        L.face_nv, L.face_pt, L.face_nrm, L.face_uv = nv, fpt, fnr, fuv
        L.face_flags, L.face_tex, L.face_mat = ffl, ftx, fmt
        L.textures = textures or [""]
        L.materials = materials or [""]
        if d[o:o + 4] != b"TAGG":
            raise ValueError("TAGG missing at %d" % o)
        o += 4
        while True:
            o += 1                                  # active byte
            name, o = _asciiz(d, o)
            ln, = struct.unpack_from("<I", d, o)
            o += 4
            payload = d[o:o + ln]
            o += ln
            if name == "#EndOfFile#":
                break
            L.taggs.append((name, _parse_tagg(name, payload, npts, nf)))
        L.res, = struct.unpack_from("<f", d, o)
        o += 4
        lods.append(L)
    return lods


def _parse_tagg(name, payload, npts, nf):
    if not name.startswith("#"):
        if len(payload) == npts + nf:
            arr = np.frombuffer(payload, dtype=np.uint8)
            return Selection(name, arr[:npts].copy(), arr[npts:].copy())
        return payload
    if name == "#Property#" and len(payload) == 128:
        k = payload[:64].split(b"\0", 1)[0].decode("latin1")
        v = payload[64:].split(b"\0", 1)[0].decode("latin1")
        return (k, v)
    if name == "#Mass#" and len(payload) == npts * 4:
        return np.frombuffer(payload, dtype=np.float32).copy()
    if name == "#SharpEdges#" and len(payload) % 8 == 0:
        return np.frombuffer(payload, dtype=np.uint32).reshape(-1, 2).copy()
    return payload


# ---------------------------------------------------------------- writing

def _tagg(name, data):
    return b"\x01" + name.encode("latin1") + b"\0" + struct.pack("<I", len(data)) + data


def lod_bytes(L):
    out = [LOD_MAGIC, struct.pack("<6I", L.major, L.minor, L.npts, len(L.normals), L.nfaces, L.flags)]
    raw = np.zeros((L.npts, 16), np.uint8)
    raw[:, :12] = np.ascontiguousarray(L.points, dtype=np.float32).view(np.uint8).reshape(L.npts, 12)
    raw[:, 12:] = np.ascontiguousarray(L.pt_flags, dtype=np.uint32).view(np.uint8).reshape(L.npts, 4)
    out.append(raw.tobytes())
    out.append(np.ascontiguousarray(L.normals, dtype=np.float32).tobytes())
    pk = struct.Struct("<I" + "IIff" * 4 + "I").pack
    tex_b = [t.encode("latin1") + b"\0" for t in L.textures]
    mat_b = [m.encode("latin1") + b"\0" for m in L.materials]
    fpt, fnr, fuv = L.face_pt, L.face_nrm, L.face_uv
    for fi in range(L.nfaces):
        rec = [int(L.face_nv[fi])]
        for k in range(4):
            rec += [int(fpt[fi, k]), int(fnr[fi, k]), float(fuv[fi, k, 0]), float(fuv[fi, k, 1])]
        rec.append(int(L.face_flags[fi]))
        out.append(pk(*rec))
        out.append(tex_b[L.face_tex[fi]])
        out.append(mat_b[L.face_mat[fi]])
    out.append(b"TAGG")
    for name, p in L.taggs:
        if isinstance(p, Selection):
            out.append(_tagg(name, p.pt.tobytes() + p.face.tobytes()))
        elif name == "#Property#" and isinstance(p, tuple):
            out.append(_tagg(name, p[0].encode("latin1").ljust(64, b"\0")[:64]
                             + p[1].encode("latin1").ljust(64, b"\0")[:64]))
        elif name == "#Mass#" and isinstance(p, np.ndarray):
            out.append(_tagg(name, np.ascontiguousarray(p, dtype=np.float32).tobytes()))
        elif name == "#SharpEdges#" and isinstance(p, np.ndarray):
            out.append(_tagg(name, np.ascontiguousarray(p, dtype=np.uint32).tobytes()))
        else:
            out.append(_tagg(name, bytes(p)))
    out.append(_tagg("#EndOfFile#", b""))
    out.append(struct.pack("<f", L.res))
    return b"".join(out)


def to_bytes(lods, version=0x101):
    return MAGIC + struct.pack("<II", version, len(lods)) + b"".join(lod_bytes(L) for L in lods)


def write(path, lods, version=0x101):
    data = to_bytes(lods, version)
    with open(path, "wb") as f:
        f.write(data)
    return len(data)


# ---------------------------------------------------------------- helpers

def recompute_normals(L, faces=None, smooth_deg=60.0):
    """Give the given faces (default all) fresh per-corner normals: the
    face normal averaged with neighbouring faces that lie within
    smooth_deg. New normals are appended to the table."""
    P = L.points.astype(np.float64)
    nf = L.nfaces
    fi_all = np.arange(nf) if faces is None else np.asarray(sorted(set(int(f) for f in faces)))
    if not len(fi_all):
        return
    tri_n = np.zeros((nf, 3))
    for fi in range(nf):
        v = L.face_pt[fi, :int(L.face_nv[fi])]
        if len(v) < 3:
            continue
        n = np.cross(P[v[1]] - P[v[0]], P[v[2]] - P[v[0]])
        l = np.linalg.norm(n)
        tri_n[fi] = n / l if l > 1e-12 else (0, 1, 0)
    # point -> faces
    adj = {}
    for fi in range(nf):
        for k in range(int(L.face_nv[fi])):
            adj.setdefault(int(L.face_pt[fi, k]), []).append(fi)
    lim = np.cos(np.radians(smooth_deg))
    new_normals = list(L.normals.astype(np.float64))
    cache = {}
    for fi in fi_all:
        for k in range(int(L.face_nv[fi])):
            pi = int(L.face_pt[fi, k])
            acc = np.zeros(3)
            for nb in adj.get(pi, [fi]):
                if tri_n[nb] @ tri_n[fi] >= lim:
                    acc += tri_n[nb]
            l = np.linalg.norm(acc)
            n = acc / l if l > 1e-12 else tri_n[fi]
            key = (round(n[0], 5), round(n[1], 5), round(n[2], 5))
            ni = cache.get(key)
            if ni is None:
                ni = cache[key] = len(new_normals)
                new_normals.append(np.array(key))
            L.face_nrm[fi, k] = ni
    L.normals = np.asarray(new_normals, np.float32).reshape(-1, 3)


def model_summary(lods):
    """Small dict for lists and detection: kinds, counts, proxies, memory names."""
    out = []
    for L in lods:
        name, cat = L.kind()
        out.append({"res": L.res, "kind": name, "cat": cat, "npts": L.npts, "nfaces": L.nfaces,
                    "nsel": sum(1 for _ in L.selections()), "nproxy": len(L.proxies()),
                    "props": L.properties()})
    return out
