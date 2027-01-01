"""Shapes and bones of the animals for make_animals.py: one scale, one way of naming bones, one density, levels of detail,
weights for those that came without bones, and a straight standing rest for those that were caught in a stride.

+Z is ahead, +X left, +Y up, metres.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from p3dlib import glb  # noqa: E402

V = lambda *a: np.array(a, float)  # noqa: E731
LEGS = ("fore_l", "fore_r", "hind_l", "hind_r")
SIDES = {"l": 1.0, "r": -1.0}
SIMPLER = ROOT / "tools/simplify"


# ---------------------------------------------------------------- what each is

def _pair(*rows):
    """joints of both sides from those of the left"""
    return {"l": [V(*r) for r in rows], "r": [V(*r) * V(-1, 1, 1) for r in rows]}


# `size` turns the source into metres; `goal` triangles of the full shape. Joints are in the units of the source.
ANIMALS = {
    "zajic": dict(title="Zajíc", hair=0.014, relief=0.26, face=dict(eyes=[(0.034, 0.103, 0.301), (-0.034, 0.103, 0.301)], ball=True, gaze=(0.96, 0.05, 0.25), nose=(0, 0.047, 0.334), wide=0.008), size=0.9, goal=6000, rest="rabbit_rabbit_idle", texture=2048),
    "vlk": dict(title="Vlk", hair=0.034, relief=0.30, face=dict(eyes=[(0.047, 0.724, 0.772), (-0.047, 0.724, 0.772)], ball=True, gaze=(0.38, 0.05, 0.92), nose=(0, 0.622, 0.868), wide=0.020), size=0.70, goal=10000, texture=2048),
    "jelen": dict(title="Jelen", hair=0.024, relief=0.24, dull=0.76, face=dict(eyes=[(0.085, 1.437, 1.225), (-0.085, 1.437, 1.225)], ball=True, gaze=(0.86, 0.08, 0.5), nose=(0, 1.285, 1.452), wide=0.040), size=0.9, goal=7900, unwrap=True, texture=2048,
        muzzle=dict(jaw=V(0, 1.371, 0.896), chin=V(0, 1.205, 1.16), nose=V(0, 1.27, 1.192)), lips=dict(corner=0.667, height=[(0, -0.11), (0.667, -0.11), (1.01, -0.022)], line=-9)),
    "kocka": dict(
        title="Kočka mourovatá", hair=0.011, relief=0.22, dull=0.74, face=dict(eyes=[(0.0215, 0.2465, 0.283), (-0.0215, 0.2465, 0.283)], lids=(0.0105, 0.0058), nose=(0, 0.2165, 0.300), wide=0.0055), size=0.28, goal=9000, unwrap=True, texture=2048, yaw=-27.7, mouth=dict(joint=(0.222, 0.225), shut=-22),
        lips=dict(corner=0.25, height=[(0, -0.08), (0.3, -0.115), (0.45, -0.15), (0.6, -0.21), (0.68, -0.24), (0.8, -0.3)], near=0.03, wide=0.25, line=-22),
        body=dict(pelvis=V(0.06, 0.33, -0.42), spine1=V(0.16, 0.37, -0.20), spine2=V(0.29, 0.37, 0.05), chest=V(0.42, 0.33, 0.25), neck=V(0.49, 0.32, 0.48), head=V(0.53, 0.33, 0.68)),
        nose=V(0.535, 0.20, 0.93), jaw=V(0.53, 0.20, 0.74), chin=V(0.53, 0.11, 0.83),
        ears=dict(l=[V(0.65, 0.43, 0.77), V(0.70, 0.54, 0.80)], r=[V(0.41, 0.43, 0.77), V(0.36, 0.54, 0.80)]),
        tail=[V(-0.08, 0.24, -0.50), V(-0.23, 0.03, -0.60), V(-0.42, -0.07, -0.68), V(-0.58, -0.065, -0.79), V(-0.72, 0.0, -0.91)],
        fore=dict(l=[V(0.60, 0.12, 0.17), V(0.60, -0.06, 0.06), V(0.58, -0.40, 0.03), V(0.57, -0.50, 0.08), V(0.57, -0.52, 0.16)],
                  r=[V(0.42, 0.08, 0.38), V(0.44, -0.10, 0.30), V(0.50, -0.40, 0.55), V(0.53, -0.49, 0.62), V(0.54, -0.53, 0.68)]),
        hind=dict(l=[V(0.17, 0.22, -0.45), V(0.24, -0.08, -0.45), V(0.13, -0.20, -0.80), V(0.10, -0.49, -0.80), V(0.10, -0.52, -0.71)],
                  r=[V(-0.04, 0.20, -0.42), V(0.05, -0.08, -0.17), V(0.10, -0.33, -0.36), V(0.12, -0.50, -0.22), V(0.13, -0.53, -0.12)])),
    "kocka2": dict(
        title="Kočka zrzavá", hair=0.014, relief=0.22, dull=0.74, face=dict(eyes=[(0.0205, 0.2425, 0.262), (-0.0250, 0.2425, 0.262)], lids=(0.0095, 0.0042), nose=(0, 0.2190, 0.283), wide=0.0050), soft=0.14, size=0.27, goal=9000, unwrap=True, texture=2048, yaw=0.0,
        body=dict(pelvis=V(0.01, 0.30, -0.45), spine1=V(0.03, 0.33, -0.22), spine2=V(0.05, 0.31, 0.02), chest=V(0.07, 0.26, 0.25), neck=V(0.05, 0.28, 0.46), head=V(0.01, 0.33, 0.66)),
        nose=V(0.0, 0.24, 0.93), jaw=V(0.0, 0.24, 0.76), chin=V(0.0, 0.17, 0.87),
        lips=dict(corner=0.70, height=[(0, -0.3), (0.7, -0.28), (0.95, -0.2), (1.06, -0.05)], room=(0.14, 0.13), fangs=[(0.115, 0.95, -0.14, -0.33, 0.026), (0.085, 0.985, -0.27, -0.13, 0.021)],
                  way=[(0.28, -0.28, 0.70), (0.25, -0.235, 0.86), (0.13, -0.17, 1.04), (0.01, -0.05, 1.06), (-0.13, -0.17, 1.04), (-0.25, -0.235, 0.86), (-0.28, -0.28, 0.70)]),
        ears=dict(l=[V(0.10, 0.42, 0.76), V(0.16, 0.55, 0.79)], r=[V(-0.10, 0.42, 0.76), V(-0.16, 0.55, 0.79)]),
        tail=[V(0.0, 0.20, -0.58), V(-0.05, 0.0, -0.66), V(-0.12, -0.12, -0.76), V(-0.20, -0.13, -0.86), V(-0.29, 0.0, -0.93)],
        fore=dict(l=[V(0.20, 0.08, 0.42), V(0.22, -0.14, 0.36), V(0.25, -0.42, 0.62), V(0.25, -0.51, 0.68), V(0.25, -0.54, 0.74)],
                  r=[V(-0.06, 0.08, 0.30), V(-0.06, -0.10, 0.18), V(-0.04, -0.42, 0.17), V(-0.04, -0.51, 0.23), V(-0.04, -0.54, 0.30)]),
        hind=dict(l=[V(0.12, 0.18, -0.45), V(0.16, -0.12, -0.40), V(0.13, -0.28, -0.66), V(0.12, -0.50, -0.62), V(0.12, -0.54, -0.53)],
                  r=[V(-0.10, 0.18, -0.42), V(-0.15, -0.10, -0.17), V(-0.13, -0.30, -0.36), V(-0.14, -0.50, -0.21), V(-0.14, -0.54, -0.12)])),
    "kocka3": dict(
        title="Kočka černobílá", hair=0.011, relief=0.20, dull=0.66, face=dict(eyes=[(0.0235, 0.3055, 0.285), (-0.0235, 0.3055, 0.285)], lids=(0.0098, 0.0062), nose=(0, 0.2810, 0.3075), wide=0.0055), soft=0.14, size=0.9, goal=6500, unwrap=True, texture=2048, yaw=0.0,
        body=dict(pelvis=V(0, 0.285, -0.13), spine1=V(0, 0.29, -0.06), spine2=V(0, 0.285, 0.03), chest=V(0, 0.275, 0.11), neck=V(0, 0.285, 0.18), head=V(0, 0.335, 0.24)),
        nose=V(0, 0.31, 0.33), jaw=V(0, 0.31, 0.265), chin=V(0, 0.285, 0.31), lips=dict(corner=0.5, height=[(0, -0.17), (0.5, -0.17), (0.77, -0.2), (0.88, -0.17), (0.93, -0.105), (1.1, -0.1)]),
        ears=_pair((0.035, 0.375, 0.265), (0.055, 0.42, 0.28)),
        tail=[V(0, 0.29, -0.20), V(0, 0.265, -0.245), V(0, 0.20, -0.262), V(0, 0.13, -0.262), V(0, 0.055, -0.262)],
        fore=_pair((0.048, 0.225, 0.165), (0.05, 0.165, 0.125), (0.042, 0.035, 0.142), (0.043, 0.010, 0.165), (0.043, 0.005, 0.19)),
        hind=_pair((0.045, 0.24, -0.145), (0.05, 0.165, -0.105), (0.042, 0.088, -0.205), (0.042, 0.012, -0.160), (0.042, 0.005, -0.125))),
    "krava": dict(
        title="Kráva", hair=0.014, relief=0.16, dull=0.68, face=dict(eyes=[(0.115, 1.265, 1.42), (-0.140, 1.265, 1.42)], lids=(0.030, 0.019), nose=(-0.02, 1.06, 1.63), wide=0.085), soft=0.09, size=1.4, goal=12000, unwrap=True, texture=2048, yaw=0.0,
        body=dict(pelvis=V(0, 0.33, -0.62), spine1=V(0, 0.34, -0.38), spine2=V(0, 0.33, -0.08), chest=V(0, 0.30, 0.22), neck=V(0, 0.25, 0.45), neck2=V(0, 0.31, 0.60), head=V(-0.03, 0.36, 0.72)),
        nose=V(-0.17, 0.19, 0.92), jaw=V(-0.06, 0.27, 0.77), chin=V(-0.15, 0.17, 0.87),
        lips=dict(corner=0.66, height=[(0, -0.25), (0.66, -0.21), (0.9, -0.12), (1.17, 0.02)], room=(0.10, 0.09), teeth=1, mid=-0.03,
                  way=[(0.22, -0.175, 0.66), (0.20, -0.11, 0.82), (0.19, -0.09, 0.95), (0.0, 0.02, 1.17), (-0.25, -0.11, 1.0), (-0.26, -0.19, 0.83), (-0.28, -0.25, 0.66)]),
        ears=dict(l=[V(0.03, 0.41, 0.78), V(0.14, 0.42, 0.83)], r=[V(-0.11, 0.41, 0.69), V(-0.24, 0.42, 0.63)]),
        tail=[V(0, 0.42, -0.74), V(0, 0.33, -0.86), V(0, 0.12, -0.89), V(0, -0.05, -0.92), V(0, -0.18, -0.94)],
        udder=[V(0, -0.02, -0.55), V(0, -0.14, -0.56)],
        fore=_pair((0.12, 0.08, 0.32), (0.11, -0.05, 0.24), (0.095, -0.30, 0.265), (0.09, -0.455, 0.255), (0.09, -0.54, 0.31)),
        hind=_pair((0.11, 0.20, -0.66), (0.15, 0.0, -0.58), (0.12, -0.20, -0.77), (0.155, -0.455, -0.725), (0.17, -0.53, -0.67))),
}


# ---------------------------------------------------------------- small things

def rx(a):
    """turns the front down by so many degrees"""
    c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def ry(a):
    """turns the front to the left"""
    c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rz(a):
    c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def unit(v):
    v = np.asarray(v, float)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def frame(d, side=(1.0, 0, 0)):
    d = unit(d)
    x = np.asarray(side, float) - d * (d @ side)
    x = unit(x)
    return np.stack([d, x, np.cross(d, x)], 1)


def onto(a, b, side=(1.0, 0, 0)):
    """the turn that lays direction a along b and keeps what was aside aside"""
    return frame(b, side) @ frame(a, side).T


def normals(p, f):
    n = np.zeros_like(p)
    each = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    for k in range(3):
        np.add.at(n, f[:, k], each)
    return unit(n)


def weld(p):
    """(first point of each place, place of each point)"""
    key = np.round(p / (np.ptp(p, axis=0).max() * 2e-6)).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return first, inv.ravel()


def loose(f, n):
    """which piece each point belongs to"""
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]]])
    return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n)), directed=False)[1]


def simpler(p, f, goals, beside=None, weights=(), seams=False):
    """index lists with at most so many triangles each"""
    exe = SIMPLER / "target/release/simplify.exe"
    if not exe.exists():
        subprocess.run(["cargo", "build", "--release"], cwd=SIMPLER, check=True)
    beside = np.zeros((len(p), 0)) if beside is None else beside
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "in", Path(d) / "out"
        a.write_bytes(np.array([len(p), beside.shape[1], f.size, len(goals), int(seams)], "<u4").tobytes() + p.astype("<f4").tobytes() + beside.astype("<f4").tobytes()
                      + np.array(weights, "<f4").tobytes() + f.astype("<u4").tobytes() + np.array(goals, "<u4").tobytes())
        said = subprocess.run([str(exe), str(a), str(b)], check=True, capture_output=True, text=True).stdout
        raw, out = np.frombuffer(b.read_bytes(), "<u4"), []
    at = 0
    for _ in goals:
        n = int(raw[at])
        out.append(raw[at + 1:at + 1 + n].reshape(-1, 3).astype(int))
        at += n + 1
    return out, said.strip().replace("\n", "; ")


class Body:
    """A shape with bones: p, n, uv, kind of each point, w (points × bones), levels of triangles, names, up, at, ends."""

    def copy(self):
        b = Body()
        b.__dict__.update(self.__dict__)
        return b

    def i(self, name):
        return self.names.index(name)

    def has(self, name):
        return name in self.names

    def legs(self, leg):
        return [f"{leg}_{k}" for k in (1, 2, 3, 4)]

    def end(self, bone):
        """where a bone points to"""
        if bone in self.ends:
            return self.ends[bone]
        kids = [k for k in self.names if self.up[k] == bone]
        return self.at[kids[0]] if kids else self.at[bone] + V(0, 0, 0.02)


# ---------------------------------------------------------------- bones that came along

def _name(s):
    s = re.sub(r"_0?\d+$", "", s)
    s = re.sub(r"^rig", "", s)
    m = re.match(r"^(?:leg([bf])([lr])|([lr])([bf])leg)(.*)$", s)
    if m:
        front = (m.group(1) or m.group(4)) == "f"
        side, rest = m.group(2) or m.group(3), m.group(5)
        k = {"collarbone": "0", "ankle": "4", "digit11": "5"}.get(rest, rest)
        return f"{'fore' if front else 'hind'}_{side}_{k}"
    for a, b in ((r"^ear([lr])(\d)$", r"ear_\1_\2"), (r"^([lr])ear(\d)$", r"ear_\1_\2"), (r"^eyelid([lr])([ud])$", r"lid_\1_\2"), (r"^([lr])eyelid$", r"lid_\1_u"),
                 (r"^eye([lr])$", r"eye_\1"), (r"^mouth([lr])$", r"mouth_\1"), (r"^(neck|tail|jaw)1$", r"\1"), (r"^(neck|spine)fix(\d|[lr])$", r"\1_side_\2")):
        t = re.sub(a, b, s)
        if t != s:
            return re.sub(r"^(ear_[lr])_1$", r"\1", t)
    return s


def rigged(name, spec):
    """the shape, its bones and its clips as world motions about the rest"""
    path = str(ROOT / f"models/{name}/src/{name}.gltf")
    g = glb.Glb(path)
    order, names, rests = glb.skeleton(g)
    seen, _, _ = glb.pieces(g, order, [])
    b, s = Body(), spec["size"]
    ps = seen[0]
    a = np.cumsum([0] + [len(q.p) for q in ps])
    b.p, b.n = np.vstack([q.p for q in ps]) * s, unit(np.vstack([q.n for q in ps]))
    # Antlers hang on nothing in the source; they are the head's.
    head = [_name(names[i]) for i in order].index("head")
    b.uv, b.w = np.vstack([q.uv for q in ps]), np.vstack([q.w if q.w is not None else np.eye(len(order))[np.full(len(q.p), head)] for q in ps])
    b.part = np.concatenate([np.full(len(q.p), k) for k, q in enumerate(ps)])
    f = np.vstack([q.f + o for q, o in zip(ps, a)])
    old = [names[i] for i in order]
    new = {n: _name(n) for n in old}
    assert len(set(new.values())) == len(old), new
    b.names, b.up, b.at = [new[n] for n in old], {}, {}
    for i in order:
        u = glb._above(g, i, rests)
        b.up[new[names[i]]] = new[names[u]] if u is not None else None
        b.at[new[names[i]]] = rests[i][:3, 3] * s
    b.ends, b.moves = {}, {}
    for c in glb.clips(path):
        names_ = [new[n] for n in c["names"]]
        d = np.zeros((len(c["frames"]), len(names_), 4, 4))
        for k, n in enumerate(names_):
            m = np.zeros((len(d), 4, 4))
            m[:, :3], m[:, 3, 3] = c["frames"][:, k], 1
            m[:, :3, 3] *= s
            d[:, k] = d[:, names_.index(b.up[n])] @ m if b.up[n] else m
        b.moves[c["name"]] = dict(world=d, rate=c["rate"], travel=np.array(c["travel"]) * s, loops=c["loops"])
    if "root" not in b.names:
        first = b.names[0]
        b.names, b.w = ["root"] + b.names, np.hstack([np.zeros((len(b.p), 1)), b.w])
        b.up.update({"root": None, first: "root"})
        b.at["root"] = V(0, 0, 0)
        for m in b.moves.values():
            m["world"] = np.concatenate([np.tile(np.eye(4), (len(m["world"]), 1, 1, 1)), m["world"]], 1)
    if "rest" in spec:
        # Caught in a leap: its rest is how it stands at the start of that clip.
        b = rebound(b, b.moves[spec["rest"]]["world"][0])
    return b, f


def rebound(b, world):
    """the same with this posture as its rest"""
    out = b.copy()
    m = np.einsum("pb,bij->pij", b.w, world)
    out.p = np.einsum("pij,pj->pi", m[:, :3, :3], b.p) + m[:, :3, 3]
    out.n = unit(np.einsum("pij,pj->pi", m[:, :3, :3], b.n))
    out.at = {n: world[i, :3, :3] @ b.at[n] + world[i, :3, 3] for i, n in enumerate(b.names)}
    out.ends = {n: world[b.i(n), :3, :3] @ e + world[b.i(n), :3, 3] for n, e in b.ends.items()}
    back = np.linalg.inv(world)
    out.moves = {k: {**m_, "world": m_["world"] @ back} for k, m_ in b.moves.items()}
    return out


# ---------------------------------------------------------------- bones for those without

def _snap(p, g, d, r):
    """the middle of the limb near a guess"""
    for _ in range(4):
        q = p - g
        near = (np.abs(q @ d) < r * 0.25) & (np.linalg.norm(q, axis=1) < r)
        if near.sum() < 12:
            return g
        # Opposite points of a ring say where its middle is, however unevenly they lie.
        ring = p[near]
        e = frame(d)
        a = (ring - g) @ e[:, 1:]
        g = g + e[:, 1:] @ ((a.max(0) + a.min(0)) / 2)
    return g


def unrigged(name, spec, p):
    """bones by the measures above; p is the welded shape in the units of the source"""
    b = Body()
    b.names, b.up, b.at, b.ends, b.moves = ["root"], {"root": None}, {"root": V(0, 0, 0)}, {}, {}

    def add(n, up, at):
        b.names.append(n)
        b.up[n], b.at[n] = up, np.array(at, float)
    last = "root"
    for n, at in spec["body"].items():
        add(n, last, at)
        last = n
    add("jaw", "head", spec["jaw"])
    b.ends["jaw"], b.ends["head"] = spec["chin"], spec["nose"]
    for s in "lr":
        add(f"ear_{s}", "head", spec["ears"][s][0])
        b.ends[f"ear_{s}"] = spec["ears"][s][1]
    last = "pelvis"
    for k, at in enumerate(spec["tail"][:-1]):
        n = "tail" if k == 0 else f"tail{k + 1}"
        add(n, last, at)
        last = n
    b.ends[last] = spec["tail"][-1]
    if "udder" in spec:
        add("udder", "pelvis", spec["udder"][0])
        b.ends["udder"] = spec["udder"][1]
    b.ends["pelvis"] = b.at["spine1"]
    long = np.ptp(p, axis=0).max()
    for leg in LEGS:
        js, last = spec[leg[:4]][leg[-1]], "chest" if leg[0] == "f" else "pelvis"
        for k in range(4):
            j = js[k]
            if k in (1, 2, 3):
                j = _snap(p, j, unit(js[k + 1] - js[k - 1]), long * (0.06 if k == 1 else 0.045))
            add(f"{leg}_{k + 1}", last, j)
            last = f"{leg}_{k + 1}"
        b.ends[last] = js[4]
    return b


def heat_weights(b, p, f):
    """how much each bone holds each point: warmth of the bones spread over the skin (Baran and Popović 2007)"""
    n = len(p)
    bones = [k for k in b.names if k != "root"]
    d = np.zeros((n, len(bones)))
    for j, k in enumerate(bones):
        a, e = b.at[k], b.end(k)
        t = np.clip((p - a) @ (e - a) / ((e - a) @ (e - a)), 0, 1)
        d[:, j] = np.linalg.norm(p - a - t[:, None] * (e - a), axis=1)
    # Legs of one side do not hold the other.
    i, ii, v = [], [], []
    area = np.zeros(n)
    for k in range(3):
        a, c, o = f[:, k], f[:, (k + 1) % 3], f[:, (k + 2) % 3]
        u, w = p[a] - p[o], p[c] - p[o]
        x = np.linalg.norm(np.cross(u, w), axis=1)
        cot = np.clip((u * w).sum(1) / np.maximum(x, 1e-12), 0.02, 20) / 2
        i += [a, c, a, c]
        ii += [c, a, a, c]
        v += [-cot, -cot, cot, cot]
        np.add.at(area, a, x / 6)
    lap = coo_matrix((np.concatenate(v), (np.concatenate(i), np.concatenate(ii))), (n, n)).tocsc()
    near = d.min(1)
    hold = (d <= near[:, None] * 1.0001).astype(float)
    hold /= hold.sum(1, keepdims=True)
    h = area / np.maximum(near, 1e-4) ** 2
    w = np.maximum(splu((lap + diags(h)).tocsc()).solve(h[:, None] * hold), 0)
    out = np.zeros((n, len(b.names)))
    out[:, [b.i(k) for k in bones]] = w
    w = ears_alone(b, p, f, trunk_first(b, p, f, out))
    return most(w)


def soft(x):
    """from 0 to 1 without a corner"""
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def alone(b, w, n, k):
    """Has a bone hold each point by k and no more; what it lets go of stays with those who hold it too, or the head."""
    w[:, b.i(n)] = 0
    rest = w.sum(1)
    w[rest < 0.05, b.i("head")] += 1
    w *= ((1 - k) / w.sum(1))[:, None]
    w[:, b.i(n)] = k


def with_mouth(b, p, f, w, main, known=None):
    """The jaw has what hangs under the lips and no more; a cow that chews moves neither brow nor horns."""
    k, b.under = mouths.held(b.spec, p, f, main, known)
    for n in b.names:
        if n.startswith("tongue"):
            w[:, b.i(n)] = 0
    alone(b, w, "jaw", k)
    return w


def ears_alone(b, p, f, w):
    """An ear holds only what sticks out: from its tip down over the skin to its root. Head, horns and brow do not go along when it jerks."""
    w = w / np.maximum(w.sum(1, keepdims=True), 1e-9)
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    way = coo_matrix((np.linalg.norm(p[e[:, 0]] - p[e[:, 1]], axis=1), (e[:, 0], e[:, 1])), (len(p), len(p))).tocsr()
    way = way.maximum(way.T)
    for n in ("ear_l", "ear_r"):
        root, d = b.at[n], b.ends[n] - b.at[n]
        t = (p - root) @ d / (d @ d)
        off = np.linalg.norm(p - root - t[:, None] * d, axis=1) / np.linalg.norm(d)
        tip = np.flatnonzero((off < 0.6) & (t > 0.5) & (t < 1.6))
        tip = tip[np.argmax(t[tip])]
        long = np.linalg.norm(p[tip] - root)
        far = dijkstra(way, indices=tip, limit=long * 1.3) / long
        alone(b, w, n, soft((1.08 - far) / 0.42))
    return w


# How far from its bone a leg holds the skin wholly, and from where not at all; in heights of the hips.
HOLDS = {"fore": {"1": (0.13, 0.27), "2": (0.08, 0.17)}, "hind": {"1": (0.18, 0.33), "2": (0.10, 0.20)}}


def trunk_first(b, p, f, w, rounds=14):
    """The bones of the legs lie nearer to the belly than the spine does; the belly still goes with the spine."""
    tall = b.at["pelvis"][1] - p[:, 1].min()
    spine = [k for k in ("pelvis", "spine1", "spine2", "chest") if k in b.names]
    way = unit(b.end("chest") - b.at["pelvis"])
    s = (p - b.at["pelvis"]) @ way
    mid = np.array([((b.at[k] + b.end(k)) / 2 - b.at["pelvis"]) @ way for k in spine])
    share = np.stack([np.interp(s, mid, row) for row in np.eye(len(spine))], 1)
    w = w / np.maximum(w.sum(1, keepdims=True), 1e-9)
    free = np.zeros(len(p))
    for leg in LEGS:
        for k, (r0, r1) in HOLDS[leg[:4]].items():
            n = f"{leg}_{k}"
            a, e = b.at[n], b.end(n)
            t = np.clip((p - a) @ (e - a) / ((e - a) @ (e - a)), 0, 1)
            d = np.linalg.norm(p - a - t[:, None] * (e - a), axis=1) / tall
            x = np.clip((d - r0) / (r1 - r0), 0, 1)
            less = w[:, b.i(n)] * x * x * (3 - 2 * x)
            w[:, b.i(n)] -= less
            free += less
    w[:, [b.i(k) for k in spine]] += share * free[:, None]
    # Smooth over the skin where trunk and legs meet.
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    e = np.vstack([e, e[:, ::-1]])
    near = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(p), len(p))).tocsr()
    near = diags(1 / np.maximum(np.asarray(near.sum(1)).ravel(), 1)) @ near
    upper = [b.i(k) for k in spine] + [b.i(f"{g}_{k}") for g in LEGS for k in "12"]
    much = np.clip(w[:, upper].sum(1), 0, 1)[:, None] * np.clip(free * 6 + 0.35, 0, 1)[:, None]
    for _ in range(rounds):
        w = w + 0.5 * much * (near @ w - w)
    return w


def neighbours(p, f, size=1.0):
    """(which place each point is at, the middle of each place's neighbours as a matrix); points on both sides of a seam are one place"""
    _, one = np.unique(np.round(p / size * 1e5).astype(int), axis=0, return_inverse=True)
    one = one.ravel()
    g = one[f]
    e = np.vstack([g[:, [0, 1]], g[:, [1, 2]], g[:, [2, 0]]])
    e = np.vstack([e, e[:, ::-1]])
    n = one.max() + 1
    near = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n)).tocsr()
    near.data[:] = 1
    return one, diags(1 / np.maximum(np.asarray(near.sum(1)).ravel(), 1)) @ near


def sides(g):
    """(edges two triangles of places share, and which two)"""
    e = np.sort(np.vstack([g[:, [0, 1]], g[:, [1, 2]], g[:, [2, 0]]]), 1)
    of = np.tile(np.arange(len(g)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, of = e[order], of[order]
    same = np.flatnonzero((e[1:] == e[:-1]).all(1))
    return e[same], np.stack([of[same], of[same + 1]], 1)


def unfolded(b, over=-0.3, rounds=40):
    """Opens the pockets in which its skin lies folded over itself already at rest, as behind an ear; bent, they would show their
    inside. Says what it did."""
    p, n, w, f, skin = b.p, b.n, b.w, b.lods[0].astype(np.int64), b.part == 0
    size = np.ptp(p[f.ravel()], axis=0).max()
    one, near = neighbours(p, f, size)
    at, still = np.zeros((one.max() + 1, 3)), np.ones(one.max() + 1, bool)
    at[one] = p
    still[one[skin]] = False
    # Hooves are sharp, and so is the mouth.
    firm = ("jaw", "eye", "lid", "nose", "tongue")
    hard = np.unique(one[w[:, [b.i(k) for k in b.names if k.startswith(firm)]].sum(1) > 0.5])
    still |= cKDTree(at[hard]).query(at)[0] < 0.03 * size
    low = p[f.ravel(), 1].min()
    still |= at[:, 1] < low + 0.04 * (b.at["pelvis"][1] - low)
    was, g = at.copy(), one[f]
    g = g[(g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 0] != g[:, 2])]
    e, two = sides(g)
    for _ in range(rounds):
        up = unit(np.cross(at[g[:, 1]] - at[g[:, 0]], at[g[:, 2]] - at[g[:, 0]]))
        sharp = np.zeros(len(at))
        sharp[e[(up[two[:, 0]] * up[two[:, 1]]).sum(1) < over].ravel()] = 1
        k = np.maximum(sharp, 0.4 * (near @ sharp > 0)) * ~still
        if not k.any():
            break
        at += 0.5 * k[:, None] * (near @ at - at)
    fresh = np.zeros_like(at)
    each = np.cross(at[g[:, 1]] - at[g[:, 0]], at[g[:, 2]] - at[g[:, 0]])
    for k in range(3):
        np.add.at(fresh, g[:, k], each)
    moved = np.linalg.norm(at - was, axis=1)[one] / size
    k = np.clip(moved / 0.002, 0, 1)[:, None]
    b.p, b.n = at[one], unit(n * (1 - k) + unit(fresh)[one] * k)
    return "%d points unfolded by up to %.1f %% of its length" % ((moved > 0.0002).sum(), 100 * moved.max())


def righted(b, least=0.35):
    """Has the normals of its corners look out of the faces they belong to. One that looks along its face or into it is lit the other
    way round than all about it: a bright splinter in the shade, a dark one in the sun. Says how many it turned."""
    f = b.lods[0].astype(np.int64)
    c = np.cross(b.p[f[:, 1]] - b.p[f[:, 0]], b.p[f[:, 2]] - b.p[f[:, 0]])
    up, place = unit(c), weld(b.p)[1]
    a = [unit(b.p[f[:, (k + 1) % 3]] - b.p[f[:, k]]) for k in range(3)]
    wide = np.stack([np.arccos(np.clip(-(a[k] * a[k - 1]).sum(1), -1, 1)) for k in range(3)], 1)
    off = (b.n[f] * up[:, None]).sum(2) < least
    off &= np.linalg.norm(c, axis=1)[:, None] > 1e-12
    of = lambda what: (lambda o: np.split(o, np.cumsum(np.bincount(what, minlength=len(b.p)))[:-1]))(np.argsort(what, kind="stable"))
    own, there = of(f.ravel()), of(place[f].ravel())
    more, turned = [], np.unique(f[off])

    def best(ups, n):
        # The one that looks out of all of them as far as it can.
        for _ in range(60):
            d = ups @ n
            k = d.argmin()
            if d[k] >= least:
                break
            n = unit((n + 0.15 * ups[k])[None])[0]
        return n

    for v in turned:
        corners = own[v]
        ups, much = up[corners // 3], wide.ravel()[corners]
        mean = unit((ups * much[:, None]).sum(0)[None])[0]
        about = there[place[v]]
        near = about[up[about // 3] @ mean > 0]
        n = best(ups, unit((up[near // 3] * wide.ravel()[near][:, None]).sum(0)[None])[0] if len(near) else mean)
        bad = ups @ n < 0.1
        if bad.any() and not bad.all():
            # A fold as sharp as that has one for either side.
            more.append((v, corners[bad], best(ups[bad], unit((ups[bad] * much[bad][:, None]).sum(0)[None])[0])))
            n = best(ups[~bad], unit((ups[~bad] * much[~bad][:, None]).sum(0)[None])[0])
        b.n[v] = n
    if more:
        new, flat = len(b.p), f.ravel()
        for i, (_, corners, _) in enumerate(more):
            flat[corners] = new + i
        v = np.array([m[0] for m in more])
        for k, x in list(vars(b).items()):
            if isinstance(x, np.ndarray) and len(x) == new:
                setattr(b, k, np.concatenate([x, x[v]]))
        b.n[new:] = [m[2] for m in more]
        b.lods[0] = flat.reshape(-1, 3).astype(b.lods[0].dtype)
    return f"{len(turned)} normals righted, {len(more)} split"


def softened(b, at, wide, rounds=8):
    """Rounds off an edge of its back: skin within `wide` of a place lies as its neighbours do, less towards the rim."""
    p, f, skin = b.p, b.lods[0].astype(np.int64), b.part == 0
    one, near = neighbours(p, f, np.ptp(p[f.ravel()], axis=0).max())
    q = np.zeros((one.max() + 1, 3))
    q[one] = p
    k = np.zeros(len(q))
    k[one[skin]] = np.clip(1.3 * (1 - np.linalg.norm(p[skin] - at, axis=1) / wide), 0, 1)
    k, g = (k * k * (3 - 2 * k))[:, None], one[f]
    for _ in range(rounds):
        q += 0.5 * k * (near @ q - q)
    fresh = np.zeros_like(q)
    each = np.cross(q[g[:, 1]] - q[g[:, 0]], q[g[:, 2]] - q[g[:, 0]])
    for i in range(3):
        np.add.at(fresh, g[:, i], each)
    moved = np.linalg.norm(q[one] - p, axis=1).max()
    b.p, b.n = q[one], unit(b.n * (1 - k[one]) + unit(fresh)[one] * k[one])
    return f"rounded off by up to {1000 * moved:.0f} mm"


def healed(b, f, near=0.004):
    """Closes the slits in the skin: points of its open edges that all but touch become one place held alike."""
    first, place = weld(b.p)
    g = place[f[b.part[f[:, 0]] == 0]]
    e = np.sort(np.vstack([g[:, [0, 1]], g[:, [1, 2]], g[:, [2, 0]]]), 1)
    e, times = np.unique(e, axis=0, return_counts=True)
    rim = np.unique(e[times == 1])
    pairs = cKDTree(b.p[first[rim]]).query_pairs(near, output_type="ndarray")
    one = connected_components(coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), (len(rim), len(rim))), directed=False)[1]
    for c in np.flatnonzero(np.bincount(one) > 1):
        mine = np.isin(place, rim[one == c]) & (b.part == 0)
        b.p[mine], b.w[mine] = b.p[mine].mean(0), b.w[mine].mean(0)


def filled(p, n, f, at, long, head):
    """Skin and fur lie softly where the shoulder and the thigh meet the trunk and the neck the jaw; a notch there as sharp as if cut throws a thin dark line. It is filled as far as a cloth
    laid over it would: only ever outwards. Not below the elbows, and not on the face. (points, normals)"""
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import cg
    used, g = np.unique(f, return_inverse=True)
    g, x = g.reshape(-1, 3), p[used]
    many = len(used)
    i, j, v, room = [], [], [], np.zeros(many)
    for k in range(3):
        a, b_, c = g[:, k], g[:, (k + 1) % 3], g[:, (k + 2) % 3]
        u, w = x[b_] - x[a], x[c] - x[a]
        area = np.linalg.norm(np.cross(u, w), axis=1)
        flat = np.clip((u * w).sum(1) / np.maximum(area, 1e-15), 0.02, 20) / 2
        i += [b_, c]
        j += [c, b_]
        v += [flat, flat]
        np.add.at(room, a, area / 6)
    ties = coo_matrix((np.concatenate(v), (np.concatenate(i), np.concatenate(j))), (many, many)).tocsr()
    ties = diags(np.asarray(ties.sum(1)).ravel()) - ties

    def eased(y, far):
        m = diags(room) + ties * far ** 2
        less = diags(1 / m.diagonal())
        return np.stack([cg(m, room * c, c, rtol=1e-6, maxiter=800, M=less)[0] for c in np.atleast_2d(y.T)]).T
    low = (at["fore_l_2"][1] + at["fore_r_2"][1]) / 2
    where = np.clip((x[:, 1] - low) / (0.05 * long) + 0.5, 0, 1) * np.clip((np.linalg.norm(x - at["head"], axis=1) / long - head) / 0.05, 0, 1)
    for ear in ("ear_l", "ear_r"):
        where *= np.clip((np.linalg.norm(x - at[ear], axis=1) / long - 0.05) / 0.04, 0, 1)
    where, y = where * where * (3 - 2 * where), x
    for _ in range(3):
        flat = eased(y, 0.040 * long)
        up = normals(flat, g)
        lift = np.minimum(np.maximum(((flat - y) * up).sum(1), 0), 0.03 * long) * where
        y = y + up * np.maximum(eased(lift[:, None], 0.008 * long), 0)
    new, bent = p.copy(), n.copy()
    new[used] = y
    much = np.clip(np.linalg.norm(y - x, axis=1) / (0.002 * long), 0, 1)[:, None]
    bent[used] = unit(n[used] + (normals(y, g) - normals(x, g)) * much)
    return new, bent


def stag_eased(b, f):
    """Its withers and flanks. The tufts modelled on its back stand up like teeth when it lifts its head, so the back is made even; the skin there follows the neck and the thighs little by little."""
    one, near = neighbours(b.p, f)
    n = one.max() + 1
    at, v = np.zeros((n, 3)), np.zeros((n, b.w.shape[1]))
    at[one], v[one] = b.p, b.w
    skin = np.zeros(n, bool)
    skin[one[b.part == 0]] = True

    def hill(x, a, z, soft):
        return np.clip(np.minimum(x - a, z - x) / soft + 0.5, 0, 1)
    x, y, z = np.abs(at[:, 0]), at[:, 1], at[:, 2]
    # The top of the neck climbs towards the head.
    top = 1.20 + 0.30 * np.clip((z - 0.35) / 0.45, 0, 1)
    back = skin * hill(x, -1, 0.085, 0.05) * hill(z, -0.80, 0.66, 0.10) * np.clip((y - top + 0.06) / 0.06, 0, 1)
    for k in range(40):
        # Out and in by turns, so that it grows no thinner.
        at += (0.5 if k % 2 == 0 else -0.52) * back[:, None] * (near @ at - at)
    withers = skin * hill(z, -0.05, 0.74, 0.18) * np.clip((y - 1.02 - 0.18 * np.clip((z - 0.4) / 0.4, 0, 1)) / 0.12, 0, 1)
    flank = skin * hill(z, -0.62, -0.02, 0.14) * hill(y, 0.70, 1.20, 0.10)
    for where, rounds in ((withers, 26), (flank, 12)):
        for _ in range(rounds):
            v += 0.5 * where[:, None] * (near @ v - v)
    b.p, b.w = at[one], most(v[one])
    fresh = np.zeros((n, 3))
    g = one[f]
    each = np.cross(at[g[:, 1]] - at[g[:, 0]], at[g[:, 2]] - at[g[:, 0]])
    for k in range(3):
        np.add.at(fresh, g[:, k], each)
    k = back[one][:, None]
    b.n = unit(b.n * (1 - k) + unit(fresh)[one] * k)


def legs_alone(b, f, lo=0.37, hi=0.48):
    """Below a cat's belly there are only legs: nothing of the trunk bends them, or they tear when it sits down."""
    tall = b.at["pelvis"][1] - b.p[:, 1].min()
    k = np.clip(((b.p[:, 1] - b.p[:, 1].min()) / tall - lo) / (hi - lo), 0, 1)
    trunk, legs = ([b.i(n) for n in b.names if n.startswith(t)] for t in (("pelvis", "spine", "chest"), ("fore_", "hind_")))
    tail = b.w[:, [b.i(n) for n in b.names if n.startswith("tail")]].sum(1) > 0.1
    k = np.where(tail, 1, k * k * (3 - 2 * k))
    w = b.w.copy()
    less = w[:, trunk] * (1 - k[:, None])
    w[:, trunk] -= less
    # What no leg holds goes with the bones next to it.
    lost = np.flatnonzero((w[:, legs].sum(1) < 0.1) & (k < 1))
    far = []
    for i in legs:
        a, e = b.at[b.names[i]], b.end(b.names[i])
        t = np.clip((b.p[lost] - a) @ (e - a) / max((e - a) @ (e - a), 1e-9), 0, 1)
        far.append(np.linalg.norm(b.p[lost] - a - t[:, None] * (e - a), axis=1) / tall)
    far = np.array(far).T
    w[np.ix_(lost, legs)] += 0.2 * np.exp(-((far - far.min(1, keepdims=True)) / 0.05) ** 2)
    w[:, legs] *= 1 + (less.sum(1) / np.maximum(w[:, legs].sum(1), 1e-9))[:, None]
    # Elbows and knees bend softly.
    one, near = neighbours(b.p, f, tall)
    n = one.max() + 1
    v, high = np.zeros((n, w.shape[1])), np.zeros(n)
    v[one], high[one] = w, (b.p[:, 1] - b.p[:, 1].min()) / tall
    much = (np.clip((high - 0.28) / 0.08, 0, 1) * np.clip((0.72 - high) / 0.08, 0, 1) * (v[:, legs].sum(1) > 0.05) * np.asarray(near.sum(1)).ravel())[:, None]
    for _ in range(10):
        v = v + 0.5 * much * (near @ v - v)
    b.w = most(v[one])


def most(w, count=4):
    """the engine bends a point by four bones at most"""
    cut = np.sort(w, 1)[:, -count][:, None]
    w = np.where((w >= cut) & (w > 0.01), w, 0)
    return w / np.maximum(w.sum(1, keepdims=True), 1e-9)


def whiskers(p, n, f, nose):
    """six on each side, thin as a hair of a brush, bent down by their weight"""
    dice = np.random.default_rng(7)
    for s in (1, -1):
        for k in range(6):
            at = nose + V(s * (0.0125 + 0.002 * (k % 3)), -0.0125 - 0.0035 * (k // 2), -0.008 - 0.003 * (k % 3))
            way = unit(V(s, 0.16 - 0.11 * (k // 2) + dice.uniform(-0.05, 0.05), -0.25 - 0.2 * (k % 2)))
            long, rings = 0.050 * dice.uniform(0.8, 1.15), []
            for t in np.linspace(0, 1, 6):
                c = at + way * long * t + V(0, -0.012, -0.004) * t * t
                e = frame(way)[:, 1:] * 0.00032 * (1 - 0.85 * t)
                rings.append([c + e @ V(np.cos(a), np.sin(a)) for a in (0, 2.0944, 4.1888)])
            q = np.array(rings).reshape(-1, 3)
            mid = np.repeat(np.array(rings).mean(1), 3, 0)
            t = [[i * 3 + j, i * 3 + (j + 1) % 3, i * 3 + 3 + j] for i in range(5) for j in range(3)] + [[i * 3 + (j + 1) % 3, i * 3 + 3 + (j + 1) % 3, i * 3 + 3 + j] for i in range(5) for j in range(3)]
            t = np.array(t)
            m = unit(q - mid)
            if np.cross(q[t[0, 1]] - q[t[0, 0]], q[t[0, 2]] - q[t[0, 0]]) @ m[t[0, 0]] < 0:
                t = t[:, ::-1]
            f = np.vstack([f, t + len(p)])
            p, n = np.vstack([p, q]), np.vstack([n, m])
    return p, n, f


def jawed(b):
    """A mouth modelled open: the jaw turns where the skull holds it."""
    b.at["jaw"] = V(0, *b.spec["mouth"]["joint"])


def unwrap(p, n, f, size):
    import xatlas
    a = xatlas.Atlas()
    a.add_mesh(p.astype(np.float32), f.astype(np.uint32), n.astype(np.float32))
    c, q = xatlas.ChartOptions(), xatlas.PackOptions()
    c.max_cost, c.max_iterations, c.normal_deviation_weight, c.normal_seam_weight = 9.0, 4, 1.0, 0.5
    q.resolution, q.padding, q.bilinear, q.bruteForce = size, 10, True, False
    a.generate(c, q)
    back, tri, uv = a[0]
    return back.astype(int), tri.astype(int), uv.astype(float), a.chart_count


# ---------------------------------------------------------------- what the loose pieces are

def pieces(p, f):
    """0 for the largest, then by size"""
    first, inv = weld(p)
    c = loose(inv[f], len(first))[inv]
    many = np.bincount(c[f[:, 0]], minlength=c.max() + 1)
    rank = np.empty(len(many), int)
    rank[np.argsort(-many, kind="stable")] = np.arange(len(many))
    return rank[c]


def inner(b, f):
    """An eye made of two balls keeps the outer one only; what goes away gets -1."""
    head, balls = b.at["head"], []
    for i in np.unique(b.part[f[:, 0]]):
        q = b.p[b.part == i]
        size = np.ptp(q, axis=0)
        if i and size.max() < 1.6 * size.min() and b.w[b.part == i][:, [k for k, n in enumerate(b.names) if n.startswith(("eye", "lid"))]].sum() > 0.5 * len(q):
            balls.append((i, (q.max(0) + q.min(0)) / 2, size.max()))
    for i, at, size in balls:
        if any(np.linalg.norm(at - a) < size * 0.3 and (size, i) < (s, j) for j, a, s in balls):
            b.part[b.part == i] = -1


def kinds(b):
    """what each loose piece is, by where it sits and what holds it"""
    out, ears = {}, b.at["ear_l"] - b.at["ear_r"]
    for i in np.unique(b.part[b.lods[0][:, 0]]):
        if i == 0:
            continue
        mine = b.part == i
        q, by = b.p[mine], b.names[int(b.w[mine].sum(0).argmax())]
        size, mid = np.sort(np.ptp(q, axis=0)), (q.max(0) + q.min(0)) / 2
        eye = np.linalg.norm(mid - V(*b.spec["face"]["eyes"][0]) * V(np.sign(mid[0]) or 1, 1, 1))
        if size[2] > 0.3:
            out[i] = "horn"
        elif eye < size[2] * 0.6 and size[0] > size[2] * 0.3 and size[2] > 0.018:
            out[i] = "eye0" if mid[0] > 0 else "eye1"
        elif by.startswith(("fore_", "hind_")):
            out[i] = "claw"
        elif b.name in ("kocka", "kocka2") or b.name == "kocka3" and mine.sum() < 40 and size[2] > 0.03 or size[1] < size[2] * 0.35 or mine.sum() < 14:
            out[i] = "whisker"
        elif size[2] > 0.026:
            out[i] = "mouth"
        else:
            out[i] = "tooth"
    return out


def girth(b, f):
    """half the thickness there, by the nearest skin that looks the other way"""
    u = np.unique(f)
    t, out = cKDTree(b.p[u]), np.full(len(b.p), 1.0)
    far, at = t.query(b.p[u], k=min(40, len(u)), distance_upper_bound=0.05)
    at = np.minimum(at, len(u) - 1)
    against = np.einsum("pj,pkj->pk", b.n[u], b.n[u][at]) < -0.4
    out[u] = np.where(against & np.isfinite(far), far, 9.0).min(1) / 2
    return np.minimum(out, 1.0)


# ---------------------------------------------------------------- the whole

def levels(b, f, goals):
    """simpler shapes on the same points, pictures and light kept in mind"""
    out, said = simpler(b.p, f, goals, np.hstack([b.n, b.uv]), (0.3, 0.3, 0.3, 0.6, 0.6), True)
    return out, said


def recoloured(b, size=1024):
    """A simpler level joins points from different patches of the picture, and whatever lies between them in it is smeared over the triangle.
    Such a triangle gets points of its own, which show what the skin has under it, as large a piece as its patch holds."""
    fine = b.lods[0].astype(np.int64)
    patch = loose(fine, len(b.p))
    # Both halves of a body may share one patch of the picture.
    whose = np.full((2, size, size), -1)
    k = np.arange(0, 1.0001, 1 / 14)
    for u, v in ((u, v) for u in k for v in k if u + v <= 1.0001):
        at = b.uv[fine[:, 0]] * (1 - u - v) + b.uv[fine[:, 1]] * u + b.uv[fine[:, 2]] * v
        x, y = np.clip((at * size).astype(int), 0, size - 1).T
        whose[0, y, x] = patch[fine[:, 0]]
        whose[1, y[::-1], x[::-1]] = patch[fine[::-1, 0]]
    a, e1, e2 = b.p[fine[:, 0]], b.p[fine[:, 1]] - b.p[fine[:, 0]], b.p[fine[:, 2]] - b.p[fine[:, 0]]
    up = unit(np.cross(e1, e2))
    tree = cKDTree(b.p[fine].mean(1))
    count, more = len(b.p), {k: [] for k in ("from", "uv")}
    for level, f in enumerate(b.lods[1:], 1):
        f = f.astype(np.int64).copy()
        edge = lambda q: np.stack([np.linalg.norm(q[f[:, i]] - q[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1)  # noqa: E731
        rate = edge(b.uv[:, :2]) / np.maximum(edge(b.p), 1e-6)
        for t in np.flatnonzero((patch[f] != patch[f[:, :1]]).any(1) | (rate.max(1) > 6 * np.median(rate)) & (edge(b.uv).max(1) > 0.01)):
            q = b.p[f[t]]
            mid, n = q.mean(0), unit(np.cross(q[1] - q[0], q[2] - q[0])[None])[0]
            near = tree.query(mid, 24)[1]
            near = near[up[near] @ n > 0.2] if (up[near] @ n > 0.2).any() else near
            # The nearest triangle of the skin that looks the same way, and how the picture runs over it.
            s = np.array([np.linalg.lstsq(np.stack([e1[i], e2[i]], 1), mid - a[i], rcond=None)[0] for i in near])
            s = np.maximum(s, 0) / np.maximum(np.maximum(s, 0).sum(1, keepdims=True), 1)
            i = near[np.linalg.norm(a[near] + s[:, :1] * e1[near] + s[:, 1:] * e2[near] - mid, axis=1).argmin()]
            runs = np.linalg.pinv(np.stack([e1[i], e2[i]], 1))
            c0, c1, c2 = b.uv[fine[i]]
            share = np.clip(runs @ (mid - a[i]), 0, 1)
            share = share / max(share.sum(), 1)
            centre = c0 + share[0] * (c1 - c0) + share[1] * (c2 - c0)
            off = ((q - mid) @ runs.T) @ np.stack([c1 - c0, c2 - c0])
            for big in (1, 0.8, 0.6, 0.45, 0.3, 0.2, 0.1, 0.03, 0):
                line = np.concatenate([off[j] + (off[(j + 1) % 3] - off[j]) * np.linspace(0, 1, 9)[:, None] for j in range(3)])
                x, y = np.clip(((centre + np.vstack([line, line * 0.5]) * big) * size).astype(int), 0, size - 1).T
                if (whose[:, y, x] == patch[fine[i, 0]]).any(0).all():
                    break
            more["from"] += list(f[t])
            more["uv"] += list(centre + off * big)
            f[t] = count + np.arange(3)
            count += 3
        b.lods[level] = f
    if more["from"]:
        old = len(b.p)
        for k, v in list(vars(b).items()):
            if isinstance(v, np.ndarray) and v.ndim and len(v) == old:
                setattr(b, k, np.concatenate([v, np.array(more["uv"], v.dtype) if k == "uv" else v[more["from"]]]))
    return len(more["from"]) // 3


def shape(name, say=print):
    """(body as it came, what to take fine detail from: points, their normals, places and triangles, which points are its skin; triangles of the levels)"""
    spec = ANIMALS[name]
    goals = [spec["goal"], int(spec["goal"] * 0.45), int(spec["goal"] * 0.17), int(spec["goal"] * 0.06)]
    if "body" not in spec:
        b, f = rigged(name, spec)
        b.part = pieces(b.p, f)
        b.w = most(b.w)
        inner(b, f)
        f = f[b.part[f[:, 0]] >= 0]
        if name == "jelen":
            healed(b, f)
            stag_eased(b, f)
        if "lips" in spec:
            b.spec, main = spec, b.part == 0
            b.w = most(with_mouth(b, b.p, f, b.w, main))
            b.mouth = mouths.facing(spec, b.p, b.n, f, b.under, main)
        fine = (b.p, b.n, b.p, f, b.part == 0)
        if spec.get("unwrap"):
            back, f, uv, charts = unwrap(b.p, b.n, f, spec["texture"])
            b.p, b.n, b.w, b.part, b.uv = b.p[back], b.n[back], b.w[back], b.part[back], uv
            b.mouth = b.mouth[back]
            say(name, "charts", charts)
        elif len(f) > spec["goal"]:
            (f,), said = levels(b, f, [spec["goal"]])
            say(name, "thinned:", said)
        b.p0, b.n0 = b.p, b.n
    else:
        g = glb.Glb(str(ROOT / f"models/{name}/src/{name}.gltf"))
        ps = glb.pieces(g, [], [])[0][0]
        a = np.cumsum([0] + [len(q.p) for q in ps])
        p, n = np.vstack([q.p for q in ps]), unit(np.vstack([q.n for q in ps]))
        f = np.vstack([q.f + o for q, o in zip(ps, a)])
        whole = p, n
        first, inv = weld(p)
        nn = np.zeros((len(first), 3))
        np.add.at(nn, inv, n)
        p, n, f = p[first], unit(nn), inv[f]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
        drawn = 0
        if name == "kocka3":
            # Its own are a few stray cards; these are drawn anew.
            c = loose(f, len(p))
            f = f[np.bincount(c[f[:, 0]], minlength=c.max() + 1)[c[f[:, 0]]] > 8]
            drawn = len(f)
            p, n, f = whiskers(p, n, f, spec["nose"])
            drawn = len(f) - drawn
        piece = loose(f, len(p))
        many = np.bincount(piece[f[:, 0]], minlength=piece.max() + 1)
        main = piece == many.argmax()
        b = unrigged(name, spec, p[main])
        b.spec = spec
        skin_ = f[main[f[:, 0]]]
        if "soft" in spec:
            was, bare = p, n
            p, n = filled(p, n, skin_, b.at, np.linalg.norm(b.at["pelvis"] - b.at["head"]), spec["soft"])
            whole = whole[0] + (p - was)[inv], unit(whole[1] + (n - bare)[inv])
        # For the light in folds: fine enough to have them, rough enough to reckon.
        fine = (*whole, p, simpler(p, skin_, [min(len(skin_), 60000)])[0][0], main[inv])
        # The skin thins by itself; whatever is loose keeps enough to be seen.
        skin_, other, hairs = f[main[f[:, 0]]], f[~main[f[:, 0]]], f[len(f) - drawn:]
        room = max(spec["goal"] - min(len(other), 1400), 1000)
        if len(other) > 1400:
            # Hairs as thin as whiskers would only get shorter by it.
            other = np.vstack([simpler(p, other[:len(other) - drawn], [1400 - drawn])[0][0], hairs])
        if len(skin_) > room:
            # A face is looked at, so its light weighs more there.
            at = np.array([b.at["head"], (spec["nose"] + b.at["head"]) / 2, spec["nose"]])
            near = np.linalg.norm(p[:, None] - at, axis=2).min(1) / np.linalg.norm(spec["nose"] - b.at["head"])
            more = 1 + 5 * np.clip(1.25 - near, 0, 0.6) / 0.6
            skin_, said = simpler(p, skin_, [room], n * more[:, None], (0.25,) * 3)
            skin_ = skin_[0]
            say(name, "thinned:", said)
        mouth, known = np.zeros((len(p), 4)), None
        if "way" in spec.get("lips", {}):
            many = len(p)
            p, n, skin_, mouth, known = mouths.opened(spec, p, n, skin_)
            main, piece = np.append(main, np.ones(len(p) - many, bool)), np.append(piece, np.zeros(len(p) - many, piece.dtype))
        f = np.vstack([skin_, other])
        # Weights live on the skin; loose pieces take those of the nearest skin.
        used = np.unique(skin_)
        where = np.full(len(p), -1)
        where[used] = np.arange(len(used))
        w = heat_weights(b, p[used], where[skin_])
        keep = np.unique(f)
        full = np.zeros((len(p), len(b.names)))
        full[used] = w
        rest = np.setdiff1d(keep, used)
        if len(rest):
            full[rest] = w[cKDTree(p[used]).query(p[rest])[1]]
        if "lips" in spec:
            full = most(with_mouth(b, p, f, full, main, known))
            if "way" not in spec["lips"]:
                mouth = mouths.facing(spec, p, n, f, b.under, main)
        b.mouth = mouth
        part = np.where(main, 0, 1 + piece)
        back, f, uv, charts = unwrap(p, n, f, spec["texture"])
        say(name, "charts", charts)
        b.p, b.n, b.w, b.part, b.uv, b.mouth = p[back], n[back], full[back], part[back], uv, mouth[back]
        b.p0, b.n0 = b.p, b.n
        s, r = spec["size"], ry(spec["yaw"])
        b.p, b.n = b.p @ r.T * s, b.n @ r.T
        b.at = {k: r @ v * s for k, v in b.at.items()}
        b.ends = {k: r @ v * s for k, v in b.ends.items()}
    b.name, b.spec = name, spec
    if name.startswith("kocka"):
        legs_alone(b, f)
    b.lods = [f]
    return b, fine, goals


import animals_mouth as mouths  # noqa: E402 - it needs the small things above
