"""Coats of the animals for make_animals.py: every hair laid the way it grows, the marks of the kind, eyes, noses, horns and
hooves, painted in space and only then laid onto the pictures, so no seam shows. The hair and its colours come from photographs
(animals_photo.py); what those do not show well is painted here.

Writes color (sRGB), normal (green up) and orm (shade, roughness, metal).
"""
import numpy as np
from numba import njit, prange
from scipy.ndimage import distance_transform_edt, gaussian_filter
from scipy.spatial import cKDTree

import animals_photo as photo
from animals_mesh import V, unit

# ---------------------------------------------------------------- noise and light


@njit(cache=True)
def _hash(x, y, z, s):
    h = (x * 374761393 + y * 668265263 + z * 2147483647 + s * 1274126177) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = ((h ^ (h >> 16)) * 2246822519) & 0xFFFFFFFF
    return ((h ^ (h >> 13)) & 0xFFFFFF) / 16777215.0


@njit(cache=True)
def _noise(x, y, z, s):
    i, j, k = int(np.floor(x)), int(np.floor(y)), int(np.floor(z))
    u, v, w = x - i, y - j, z - k
    u, v, w = u * u * (3 - 2 * u), v * v * (3 - 2 * v), w * w * (3 - 2 * w)
    a = 0.0
    for c in range(8):
        di, dj, dk = c & 1, (c >> 1) & 1, c >> 2
        a += (u if di else 1 - u) * (v if dj else 1 - v) * (w if dk else 1 - w) * _hash(i + di, j + dj, k + dk, s)
    return a


@njit(parallel=True, cache=True)
def _cloud(p, size, seed, octaves):
    out = np.zeros(len(p), np.float32)
    for i in prange(len(p)):
        a, m, f = 0.0, 0.5, 1.0 / size
        for o in range(octaves):
            a += m * _noise(p[i, 0] * f, p[i, 1] * f, p[i, 2] * f, seed + o)
            m, f = m * 0.5, f * 2.03
        out[i] = a / (1 - 0.5**octaves)
    return out


def cloud(p, size, seed, octaves=4):
    """0 to 1, about 0.5"""
    return _cloud(p, float(size), seed, octaves)


@njit(parallel=True, cache=True)
def _strands(p, d, long, thick, seed, steps):
    out = np.zeros(len(p), np.float32)
    for i in prange(len(p)):
        a = w = 0.0
        for k in range(steps):
            t = (k + 0.5) / steps * 2 - 1
            m = 0.5 + 0.5 * np.cos(np.pi * t)
            e = t * long[i] * 0.5
            # Roots lie deeper than tips: a hair goes up through the coat.
            a += m * _noise((p[i, 0] + d[i, 0] * e) / thick, (p[i, 1] + d[i, 1] * e) / thick, (p[i, 2] + d[i, 2] * e) / thick, seed)
            w += m
        out[i] = a / w
    return out


def strands(p, d, long, thick, seed, steps=18):
    """hairs along d, 0 to 1 evenly"""
    s = _strands(p, d, np.broadcast_to(np.asarray(long, np.float32), len(p)).astype(np.float32), float(thick), seed, steps)
    return ranked(s)


def ranked(s):
    """0 to 1 evenly"""
    some = np.sort(s[:: max(len(s) // 60000, 1)])
    return np.interp(s, some, np.linspace(0, 1, len(some))).astype(np.float32)


@njit(cache=True)
def _depth(q, f, n):
    z = np.full((n, n), 1e9, np.float32)
    for t in range(len(f)):
        a, b, c = q[f[t, 0]], q[f[t, 1]], q[f[t, 2]]
        d = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(d) < 1e-9:
            continue
        for y in range(max(int(min(a[1], b[1], c[1])), 0), min(int(max(a[1], b[1], c[1])) + 1, n - 1) + 1):
            for x in range(max(int(min(a[0], b[0], c[0])), 0), min(int(max(a[0], b[0], c[0])) + 1, n - 1) + 1):
                u = ((b[0] - x) * (c[1] - y) - (b[1] - y) * (c[0] - x)) / d
                v = ((c[0] - x) * (a[1] - y) - (c[1] - y) * (a[0] - x)) / d
                if u < -1e-6 or v < -1e-6 or u + v > 1 + 1e-6:
                    continue
                e = u * a[2] + v * b[2] + (1 - u - v) * c[2]
                if e < z[y, x]:
                    z[y, x] = e
    return z


def shade(p, n, f, ways=160, grid=420):
    """how much of the sky each point sees, 0 to 1"""
    k = np.arange(ways) + 0.5
    y, a = 1 - 2 * k / ways, np.pi * (1 + 5**0.5) * k
    r = np.sqrt(1 - y * y)
    seen, all_ = np.zeros(len(p)), np.zeros(len(p))
    size = np.ptp(p, axis=0).max()
    for d in np.stack([r * np.cos(a), y, r * np.sin(a)], 1):
        u = unit(np.cross(d, V(0, 1, 0) if abs(d[1]) < 0.9 else V(1, 0, 0)))
        q = np.stack([p @ u, p @ np.cross(d, u), -(p @ d)], 1)
        lo, hi = q.min(0), q.max(0)
        s = (grid - 8) / max(hi[0] - lo[0], hi[1] - lo[1])
        g = np.stack([(q[:, 0] - lo[0]) * s + 4, (q[:, 1] - lo[1]) * s + 4, q[:, 2]], 1).astype(np.float32)
        z = _depth(g, f.astype(np.int64), grid)
        c = np.maximum(n @ d, 0)
        # Measured a little off the skin, so it does not shade itself.
        at = (p + n * size * 0.006)
        h = np.stack([(at @ u - lo[0]) * s + 4, (at @ np.cross(d, u) - lo[1]) * s + 4, -(at @ d)], 1)
        x_, y_ = np.clip(h[:, 0].round().astype(int), 0, grid - 1), np.clip(h[:, 1].round().astype(int), 0, grid - 1)
        seen += c * (h[:, 2] <= z[y_, x_] + size * 0.004)
        all_ += c
    return seen / np.maximum(all_, 1e-9)


# ---------------------------------------------------------------- where each dot of the picture is

@njit(cache=True)
def _dots(uv, f, n):
    tri, bar = np.full((n, n), -1, np.int32), np.zeros((n, n, 2), np.float32)
    for t in range(len(f)):
        a, b, c = uv[f[t, 0]], uv[f[t, 1]], uv[f[t, 2]]
        d = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(d) < 1e-12:
            continue
        for y in range(max(int(min(a[1], b[1], c[1]) - 1), 0), min(int(max(a[1], b[1], c[1])) + 1, n - 1) + 1):
            for x in range(max(int(min(a[0], b[0], c[0]) - 1), 0), min(int(max(a[0], b[0], c[0])) + 1, n - 1) + 1):
                u = ((b[0] - x) * (c[1] - y) - (b[1] - y) * (c[0] - x)) / d
                v = ((c[0] - x) * (a[1] - y) - (c[1] - y) * (a[0] - x)) / d
                if u >= -1e-4 and v >= -1e-4 and u + v <= 1.0001:
                    tri[y, x], bar[y, x, 0], bar[y, x, 1] = t, u, v
    return tri, bar


class Dots:
    """Every dot of the pictures that lies on the animal."""

    def __init__(self, b, size):
        f = b.lods[0]
        tri, bar = _dots(b.uv * size - 0.5, f.astype(np.int64), size)
        self.size, self.on = size, tri >= 0
        self.f = f[tri[self.on]]
        u = bar[self.on]
        self.k = np.column_stack([u, 1 - u.sum(1)]).astype(np.float32)
        self.p, self.n = self.of(b.p), unit(self.of(b.n)).astype(np.float32)
        self.p0, self.n0 = self.of(b.p0), unit(self.of(b.n0)).astype(np.float32)
        self.part = b.part[self.f[:, 0]]
        # The picture's axes on the skin, as it was before it was straightened.
        a, c = b.p0[f[:, 1]] - b.p0[f[:, 0]], b.p0[f[:, 2]] - b.p0[f[:, 0]]
        x, y = b.uv[f[:, 1]] - b.uv[f[:, 0]], b.uv[f[:, 2]] - b.uv[f[:, 0]]
        d = x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0]
        d = np.where(np.abs(d) < 1e-14, 1e-14, d)[:, None]
        tu, tv = (a * y[:, 1:] - c * x[:, 1:]) / d, (c * x[:, :1] - a * y[:, :1]) / d
        now = np.cross(b.p[f[:, 1]] - b.p[f[:, 0]], b.p[f[:, 2]] - b.p[f[:, 0]])
        self.dot = np.sqrt(np.linalg.norm(now, axis=1).sum() / np.abs(d).sum()) / size
        su, sv = np.zeros_like(b.p0), np.zeros_like(b.p0)
        for k in range(3):
            np.add.at(su, f[:, k], unit(tu))
            np.add.at(sv, f[:, k], unit(tv))
        t = self.of(su)
        self.t = unit(t - self.n0 * (t * self.n0).sum(1, keepdims=True)).astype(np.float32)
        v = -self.of(sv)
        self.up = unit(v - self.n0 * (v * self.n0).sum(1, keepdims=True)).astype(np.float32)

    def of(self, v):
        v = np.asarray(v, np.float32)
        return sum(v[self.f[:, i]] * (self.k[:, i, None] if v.ndim > 1 else self.k[:, i]) for i in range(3))

    def image(self, v):
        """a picture of it, run over the gaps"""
        out = np.zeros((self.size, self.size) + v.shape[1:], np.float32)
        out[self.on] = v
        if not hasattr(self, "near"):
            self.near = distance_transform_edt(~self.on, return_distances=False, return_indices=True)
        return out[tuple(self.near)]

    def slope(self, h):
        """how a height runs to the right and up, in steps of a dot"""
        i = self.image(h)
        x, y = np.zeros_like(i), np.zeros_like(i)
        x[:, 1:-1], y[1:-1] = (i[:, 2:] - i[:, :-2]) / 2, (i[:-2] - i[2:]) / 2
        return x[self.on], y[self.on]


# ---------------------------------------------------------------- the marks of each

def srgb(c):
    return np.array([int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)], np.float32)


def soft(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Paint:
    """colour of each dot, laid over step by step"""

    def __init__(self, n, c):
        self.c = np.array(np.broadcast_to(srgb(c) if isinstance(c, str) else c, (n, 3)), np.float32)

    def over(self, c, much):
        c = srgb(c) if isinstance(c, str) else c
        m = np.clip(much, 0, 1).astype(np.float32)[:, None]
        self.c += (c - self.c) * m
        return self


# Where the painted colours stay, for the photographs do not show it.
PAINTED = {
    "zajic": lambda tail, ears, hollow, trunk, n, soft, **_: np.clip(tail + ears * (1 - hollow) + trunk * soft(-0.45, -0.85, n[:, 1]), 0, 1),
    "kocka": lambda hollow, **_: hollow * 0.8,
    "krava": lambda tail, at_tail, ears, head, nape, soft, **_: np.maximum(np.maximum(tail * soft(0.5, 0.8, at_tail), np.maximum(head * 0.9, soft(0.35, 0.75, ears))), nape),
    "jelen": lambda tail, rump, hollow, **_: np.clip(tail * 0.9 + rump * 0.8 + hollow * 0.7, 0, 1),
}


def coat(b, d, shape, say=print):
    """(color, normal, orm) pictures 0 to 1"""
    name, spec, face = b.name, b.spec, b.spec["face"]
    p, n, cat = d.p, d.n, b.name.startswith("kocka")
    w = {k: d.of(b.w[:, b.i(k)]) for k in b.names if b.w[:, b.i(k)].max() > 0.02}
    of = lambda *s: np.clip(sum((v for k, v in w.items() if k.startswith(s)), np.zeros(len(p), np.float32)), 0, 1)  # noqa: E731
    tail, legs, ears = of("tail"), of("fore_", "hind_"), of("ear_")
    low = of(*[f"{g}_{k}" for g in ("fore_l", "fore_r", "hind_l", "hind_r") for k in "345"])
    paws = of(*[f"{g}_{k}" for g in ("fore_l", "fore_r", "hind_l", "hind_r") for k in "45"])
    head = of("head", "jaw", "nose", "mouth", "lid", "eye", "tongue") + ears
    trunk = np.clip(1 - tail - legs - head, 0, 1)
    jaw = of("jaw")

    # ---- which way the hair lies: from the nose back, down the legs, out along ears and tail
    way = np.zeros((len(b.p), 3))
    for k in b.names:
        if k == "root":
            continue
        e = unit(b.end(k) - b.at[k])
        if k.startswith(("pelvis", "spine", "chest", "neck")):
            e = -e * V(0.3, 0.6, 1) + V(0, -0.35, 0)
        elif k.startswith(("head", "nose", "lid", "eye", "mouth")):
            e = unit(-unit(b.ends.get("head", b.at["head"] + V(0, -0.3, 1)) - b.at["head"]) + V(0, 0.25, 0))
        elif k.startswith(("jaw", "tongue")):
            e = V(0, -0.2, -1)
        elif k.startswith("udder"):
            e = V(0, -1, 0)
        elif k.startswith(("fore_", "hind_")):
            e = e * 0.8 + V(0, -0.4, -0.15)
        way += b.w[:, b.i(k), None] * unit(e)
    lay = d.of(way)
    lay += (cloud(p, 0.10 * b.size, 11)[:, None] - 0.5) * np.cross(n, lay) * 1.1 + (cloud(p, 0.03 * b.size, 12)[:, None] - 0.5) * np.cross(n, lay) * 0.7
    lay = unit(lay - n * (lay * n).sum(1, keepdims=True) * 0.85).astype(np.float32)

    # ---- hairs: single ones, locks of them, and tufts
    hair = spec["hair"] * (1 - 0.55 * np.maximum(head, low))
    thick = max(d.dot * 1.5, spec["hair"] * 0.018)
    real = b.name in photo.VIEWS
    if real:
        plain, fine, sees, known = photo.coloured(b, d, lambda k: w.get(k, np.zeros(len(p), np.float32)))
        laid = photo.fur(name, d, lay)
        well = sees > 0.9
        # Where the photograph sees nothing, real hair of the same strength.
        fine = fine * sees[:, None] + laid * np.sqrt(1 - sees**2)[:, None] * np.clip(1.48 * np.median(np.abs(fine[well].mean(1))) if well.sum() > 1000 else 0.10, 0.05, 0.16) * 0.75 * photo.STRONG.get(name, 1)
        grey = fine.mean(1)
        i = d.image(grey)
        one, lock, tuft = (ranked(gaussian_filter(i, s)[d.on] if s else grey) for s in (0, 2.5, 7))
        fur = 0.65 * one + 0.25 * lock + 0.10 * tuft
    else:
        one, two = strands(p, lay, hair, thick, 21, 22), strands(p, lay, hair * 0.8, thick * 0.9, 22, 20)
        lock, tuft = strands(p, lay, hair * 1.5, thick * 4.2, 23, 16), strands(p, lay, hair * 2.2, thick * 12, 24, 12)
        fur = 0.42 * one + 0.18 * two + 0.25 * lock + 0.15 * tuft

    # ---- how high up the body: 0 belly, 1 back
    t = trunk > 0.6
    z, y = p[t, 2], p[t, 1]
    edge = np.linspace(z.min(), z.max(), 26)
    lo, hi = (np.array([np.percentile(y[(z >= a) & (z <= c)], q) if ((z >= a) & (z <= c)).sum() > 20 else np.nan for a, c in zip(edge[:-1], edge[1:])]) for q in (2, 98))
    mid = (edge[1:] + edge[:-1]) / 2
    ok = np.isfinite(lo)
    lo, hi = (gaussian_filter(np.interp(mid, mid[ok], v[ok]), 1.2) for v in (lo, hi))
    up = np.clip((p[:, 1] - np.interp(p[:, 2], mid, lo)) / (np.interp(p[:, 2], mid, hi) - np.interp(p[:, 2], mid, lo)), 0, 1)
    # Of the trunk as a whole, legs left out: where those begin its lower edge runs straight on.
    wild = cloud(p, 0.16 * b.size, 31)
    grain = cloud(p, 0.02 * b.size, 32) - 0.5
    up_ = up + (wild - 0.5) * 0.25 + grain * 0.12 + (fur - 0.5) * 0.10
    nose = V(*face["nose"])
    to_nose = np.linalg.norm(p - nose, axis=1) / face["wide"]
    along = np.clip((p - b.at["head"]) @ unit(nose - b.at["head"]) / np.linalg.norm(nose - b.at["head"]), 0, 1.1)
    # Along the tail and the ears, 0 at the root.
    at_tail = np.zeros(len(p))
    rod = [b.at[k] for k in b.names if k.startswith("tail")] + [b.end([k for k in b.names if k.startswith("tail")][-1])]
    sums = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(rod, axis=0), axis=1))])
    best = np.full(len(p), 9.0)
    for k in range(len(rod) - 1):
        e = rod[k + 1] - rod[k]
        s = np.clip((p - rod[k]) @ e / (e @ e), 0, 1.5 if k == len(rod) - 2 else 1)
        far = np.linalg.norm(p - rod[k] - s[:, None] * e, axis=1)
        at_tail = np.where(far < best, (sums[k] + s * np.linalg.norm(e)) / sums[-1], at_tail)
        best = np.minimum(best, far)
    at_ear, hollow = np.zeros(len(p)), np.zeros(len(p))
    for s in "lr":
        last = max(k for k in b.names if k.startswith(f"ear_{s}"))
        mine = d.of(b.w[:, [b.i(k) for k in b.names if k.startswith(f"ear_{s}")]].sum(1))
        q = b.p[b.w[:, [b.i(k) for k in b.names if k.startswith(f"ear_{s}")]].sum(1) > 0.5]
        a = b.at[f"ear_{s}"]
        e = unit((b.end(last) if last in b.ends else q[np.linalg.norm(q - a, axis=1).argmax()]) - a)
        r = np.percentile((q - a) @ e, 99)
        at_ear = np.where(mine > 0.2, np.clip((p - a) @ e / r, 0, 1), at_ear)
        # The hollow looks ahead and outwards.
        opens = unit(V(0.45 if s == "l" else -0.45, 0.05, 1.0) if name not in ("zajic",) else V(0.9 if s == "l" else -0.9, 0, 0.45))
        hollow = np.maximum(hollow, soft(0.55, 0.9, mine) * soft(0.15, 0.6, n @ opens) * soft(0.10, 0.25, at_ear))

    c, rough = Paint(len(p), "#808080"), np.full(len(p), spec.get("dull", 0.80), np.float32)
    dark, light = soft(0.62, 0.98, one) , soft(0.45, 0.05, one)
    bare = np.zeros(len(p), np.float32)     # where there is no hair
    bump = np.zeros(len(p), np.float32)     # heights of what has none

    def agouti(base, tip, band, a=0.55, e=0.4):
        """hairs of three colours, as the wild ones have"""
        q = Paint(len(p), base)
        q.over(tip, dark * a).over(band, light * e)
        return q.c

    rump, nape = np.zeros(len(p), np.float32), np.zeros(len(p), np.float32)
    if name == "zajic":
        c = Paint(len(p), agouti("#77583a", "#1d1610", "#b99366", 0.75, 0.6))
        c.over(agouti("#a67c4f", "#3b2c1d", "#c9a477", 0.45, 0.5), soft(0.62, 0.30, up_) * trunk + legs * 0.85)
        c.over(agouti("#9c6e44", "#5b3f27", "#bd9161", 0.3, 0.4), of("neck", "chest") * soft(0.75, 0.45, up_) * 0.8)
        c.over(agouti("#8a7257", "#2a2119", "#b7a080", 0.5, 0.5), head * 0.7)
        c.over("#e9e0d0", soft(-0.35, -0.75, n[:, 1] + grain * 0.3) * soft(0.50, 0.32, up_) * np.clip(trunk + of("hind_l_1", "hind_r_1") * 0.5, 0, 1))
        c.over("#e6dccb", soft(0.3, 0.7, jaw) * soft(0.2, -0.4, n[:, 1]) * 0.9)
        c.over("#a98d6f", ears * 0.65).over("#c79c88", hollow * 0.75 * soft(0.95, 0.6, at_ear))
        c.over("#120e0b", ears * soft(0.80, 0.90, at_ear + grain * 0.06) * (1 - hollow * 0.5))
        c.over("#f0eade", tail).over("#17120e", tail * soft(0.05, 0.5, n @ unit(V(0, 0.8, 0.5)) + grain * 0.3))
        c.over("#c9b08d", paws * 0.4)
    elif name == "vlk":
        c = Paint(len(p), agouti("#8d8070", "#2a2521", "#c3b59c", 0.6, 0.55))
        c.over(agouti("#5f574d", "#141210", "#a59884", 0.85, 0.5), soft(0.60, 0.88, up_) * (trunk + of("fore_l_0", "fore_r_0") * 0.6) * 0.9)
        c.over(agouti("#c2b299", "#7a6d5b", "#ddd1bc", 0.3, 0.4), soft(0.40, 0.12, up_) * trunk)
        c.over(agouti("#a8936f", "#5d4d3a", "#cbb997", 0.35, 0.4), legs * 0.75).over("#cdbfa6", low * 0.55)
        c.over("#4b4138", of("fore_") * soft(0.35, 0.75, n[:, 2]) * low * 0.45)
        c.over(agouti("#85705a", "#2e2721", "#b6a58b", 0.55, 0.5), head * 0.8)
        side = soft(0.25, 0.75, np.abs(n[:, 0])) * soft(0.35, 0.75, along)
        c.over("#d9cebb", head * np.maximum(side * 0.75, soft(0.0, -0.6, n[:, 1])) * (1 - ears)).over("#ddd3c1", of("neck", "jaw") * soft(0.05, -0.5, n[:, 1]) * 0.9)
        c.over("#4f4439", head * soft(0.35, 0.8, n[:, 1]) * soft(0.45, 0.7, along) * 0.45)
        c.over("#7b5f45", ears * (1 - hollow) * 0.75).over("#1f1a16", ears * (1 - hollow) * soft(0.78, 0.98, at_ear) * 0.7).over("#c5b397", hollow * 0.7)
        c.over(agouti("#746859", "#1b1816", "#b3a58e", 0.7, 0.5), tail * soft(-0.3, 0.5, n[:, 1])).over("#b6a68b", tail * soft(0.0, -0.6, n[:, 1]) * 0.7)
        c.over("#1b1714", tail * soft(0.66, 1.02, at_tail + grain * 0.25 + (fur - 0.5) * 0.25) * 0.9).over("#1d1916", tail * np.exp(-((at_tail - 0.28) / 0.05) ** 2) * soft(0.2, 0.8, n[:, 1]) * 0.7)
    elif name == "jelen":
        c = Paint(len(p), agouti("#80583a", "#3d2a1b", "#ab825a", 0.45, 0.4))
        c.over(agouti("#5f432d", "#271b12", "#8a6a4a", 0.5, 0.35), soft(0.85, 1.0, up_) * trunk * 0.7)
        c.over(agouti("#54402e", "#1f1610", "#8b6f53", 0.6, 0.5), np.clip(of("neck") + of("chest") * soft(0.55, 0.25, up_) * 0.6, 0, 1) * 0.85)
        c.over("#9b876c", soft(0.24, 0.05, up_) * trunk * 0.8)
        rump = soft(-0.25, -0.75, n[:, 2]) * soft(b.at["pelvis"][2] - 0.12, b.at["pelvis"][2] - 0.25, p[:, 2]) * soft(0.50, 0.72, p[:, 1] / b.at["pelvis"][1])
        c.over(agouti("#d0b084", "#a07a50", "#e5cfa9", 0.3, 0.4), rump * 0.95).over("#a3764b", tail * 0.8)
        c.over(agouti("#64503d", "#33271c", "#8e765b", 0.4, 0.35), low * 0.85).over("#3c2f24", of("fore_") * low * soft(0.3, 0.8, n[:, 2]) * 0.5)
        c.over(agouti("#775b42", "#33261b", "#a08463", 0.4, 0.4), head * 0.8).over("#4a392b", head * soft(0.55, 0.85, along) * soft(0.0, 0.6, n[:, 1]) * 0.6)
        c.over("#d8cbb4", np.maximum(jaw * soft(0.1, -0.4, n[:, 1]), 0) * 0.85).over("#d3c4aa", hollow * 0.8).over("#5b4633", ears * (1 - hollow) * 0.5)
    elif name in ("kocka", "kocka2"):
        red = name == "kocka2"
        base, mark = (agouti("#cf9a60", "#a86a35", "#ecc896", 0.35, 0.45), agouti("#a65c26", "#7c3f17", "#c8824a", 0.4, 0.35)) if red else (agouti("#8f785b", "#2b221a", "#bda684", 0.45, 0.5), agouti("#2d241c", "#0f0c09", "#5b4a39", 0.5, 0.35))
        c = Paint(len(p), base)
        # Stripes down the sides, rings on legs and tail, three lines on the back, an M on the brow.
        bend = (cloud(p, 0.045, 41) - 0.5) * 0.030 + (cloud(p, 0.014, 42) - 0.5) * 0.008
        every = 0.0205
        s = np.sin(2 * np.pi * (p[:, 2] + (1 - up) * 0.020 * np.sign(p[:, 2] + 0.02) + bend * 1.15) / every)
        cut = 0.30 + 1.5 * (cloud(p * V(1, 0.55, 1), 0.016, 43) - 0.40)
        line = soft(cut - 0.35, cut + 0.50, s + (fur - 0.5) * 0.55)
        body = np.clip(trunk + of("hind_l_1", "hind_r_1", "fore_l_1", "fore_r_1"), 0, 1)
        stripes = line * body * (0.55 + 0.45 * soft(0.3, 0.8, up)) * soft(-0.85, -0.3, n[:, 1])
        stripes = np.maximum(stripes, soft(0.0085, 0.0045, np.abs(p[:, 0] + bend * 0.15)) * trunk * soft(0.80, 0.92, up) * soft(0.3, 0.6, n[:, 1]))
        ring = soft(0.0, 0.8, np.sin(2 * np.pi * (p[:, 1] + bend * 0.9 + 0.25 * np.abs(p[:, 0])) / 0.0185) + (fur - 0.5) * 0.6 - 1.2 * (cloud(p, 0.014, 44) - 0.45))
        stripes = np.maximum(stripes, ring * np.clip(legs - of("hind_l_1", "hind_r_1", "fore_l_1", "fore_r_1") * 0.9, 0, 1) * soft(0.018, 0.035, p[:, 1]) * 0.75)
        stripes = np.maximum(stripes, tail * np.maximum(soft(0.0, 0.45, np.sin(2 * np.pi * at_tail * 6.5) + (fur - 0.5) * 0.3) * (0.55 + 0.45 * soft(-0.2, 0.4, n[:, 1] - n[:, 2] * 0.5)), soft(0.86, 0.95, at_tail)))
        eye = V(*face["eyes"][0])
        x, h = np.abs(p[:, 0]), p[:, 1] - eye[1]
        brow = head * (1 - ears) * soft(0.006, 0.012, h) * soft(0.25, 0.5, along)
        m = np.maximum(soft(0.0028, 0.0012, np.abs(x - 0.0045 - h * 0.10 + bend * 0.1)), soft(0.0030, 0.0012, np.abs(x - 0.0125 - h * 0.28 + bend * 0.15)))
        stripes = np.maximum(stripes, brow * m)
        cheek = head * (1 - ears) * soft(0.016, 0.024, x) * soft(0.9, 0.6, along)
        stripes = np.maximum(stripes, cheek * np.maximum(soft(0.0024, 0.001, np.abs(h + 0.002 + (x - 0.022) * 0.35)), soft(0.0024, 0.001, np.abs(h + 0.013 + (x - 0.022) * 0.45))))
        c.over(mark, stripes * (0.80 if not red else 0.78))
        pale = "#f2e6d3" if red else "#c9b69a"
        c.over(pale, soft(-0.35, -0.85, n[:, 1] + grain * 0.3) * body * 0.85)
        c.over("#f6efe2" if red else "#ddd0bb", head * np.maximum(jaw * soft(0.6, 0.2, n[:, 1]), soft(3.6, 2.4, to_nose) * soft(0.25, -0.15, n[:, 1])) * 0.92)
        c.over("#f4ecdd", paws * (0.85 if red else 0.10)).over("#f4ecdd", of("chest", "neck") * soft(0.35, 0.8, n[:, 2]) * soft(0.6, 0.35, up) * (0.9 if red else 0.25))
        c.over("#3a2e24" if not red else "#a8642f", ears * (1 - hollow) * 0.55).over("#d6a18c", hollow * 0.55)
    elif name == "kocka3":
        c = Paint(len(p), agouti("#1b1714", "#0c0a09", "#3a302a", 0.5, 0.35))
        c.over("#3b2a1f", soft(0.55, 0.85, wild) * trunk * 0.25)
        rag = (cloud(p, 0.030, 51) - 0.5) * 0.9 + grain * 0.35 + (fur - 0.5) * 0.25
        body = np.clip(trunk + of("hind_l_1", "hind_r_1", "fore_l_1", "fore_r_1"), 0, 1)
        white = np.maximum(soft(-0.30, -0.55, n[:, 1] + rag * 0.35) * body, of("chest", "neck", "fore_l_1", "fore_r_1") * soft(0.35, 0.60, n[:, 2] + rag * 0.4) * soft(0.30, 0.26, p[:, 1] + rag * 0.02))
        white = np.maximum(white, soft(0.040, 0.030, p[:, 1] + rag * 0.018) * low).astype(np.float32)
        x, h = np.abs(p[:, 0] + 0.0012), p[:, 1] - face["eyes"][0][1]
        white = np.maximum(white, head * (1 - ears) * np.maximum(np.maximum(jaw, soft(0.0, 0.25, -(h + 0.012) / 0.02)) * soft(0.030, 0.022, x + rag * 0.006), soft(0.0055 + 0.004, 0.0055, x + np.maximum(h, 0) * 0.22 + rag * 0.005) * soft(0.3, 0.5, along)))
        white = np.maximum(white, of("neck") * soft(0.1, -0.35, n[:, 1] + rag * 0.3))
        c.over(agouti("#efe9df", "#cfc4b4", "#fbf8f2", 0.25, 0.3), white).over("#c79a88", hollow * 0.5)
        c.over("#efe9df", tail * soft(0.90, 0.95, at_tail + grain * 0.06))
    elif name == "krava":
        red = agouti("#713b24", "#4c2415", "#8d5233", 0.35, 0.35)
        c = Paint(len(p), agouti("#e9e0d2", "#c4b6a2", "#f7f2e9", 0.25, 0.3))
        q = p * (0.8, 1, 1)
        blot = cloud(q + V(0.37, 0, 0.11), 0.78, 63, 3) + (cloud(p, 0.09, 64) - 0.5) * 0.16 + (fur - 0.5) * 0.05
        keep = (trunk + of("fore_l_1", "fore_r_1", "hind_l_1", "hind_r_1")) * soft(0.02, 0.30, up)
        patch = soft(0.475, 0.495, blot + 0.05 * (up - 0.5)) * keep
        # A white head with red cheeks and ears, as the Czech red pied cattle has.
        cheeks = head * soft(0.42, 0.36, along + (cloud(p, 0.06, 65) - 0.5) * 0.3) * soft(0.055, 0.085, np.abs(p[:, 0] + 0.02))
        c.over(red, np.maximum(patch, np.maximum(cheeks, ears * (1 - hollow) * 0.95))).over("#d9a793", hollow * 0.45)
        c.over("#e2d7c6", tail * soft(0.55, 0.75, at_tail))
        # Under the halter of the photographed one.
        nape = soft(0.25, 0.5, of("neck2") + head) * soft(1.335, 1.275, p[:, 2] + grain * 0.03) * soft(0.35, 0.50, up)
        c.over(red, nape)
        mud = soft(0.50, 0.80, cloud(p, 0.13, 66) + 0.35 * soft(0.55, 0.0, p[:, 1]) + 0.25 * soft(-0.3, -0.9, n[:, 2]) * soft(0.2, 0.8, of("hind_", "pelvis")) - 0.05)
        c.over("#6f5b43", mud * 0.55 * (1 - head))
        udder = soft(0.30, 0.65, of("udder"))
        c.over("#dba691", udder * 0.9)
        bare = np.maximum(bare, udder * 0.75)
        bump += udder * (cloud(p, 0.012, 67) - 0.5) * 0.5
        rough = rough * (1 - udder) + 0.55 * udder

    # ---- light among the hairs: deeper ones are darker
    if real:
        painted = 1 - known
        if name in PAINTED:
            painted = np.maximum(painted, PAINTED[name](tail=tail, ears=ears, head=head, nape=nape, hollow=hollow, at_ear=at_ear, at_tail=at_tail, trunk=trunk, rump=rump, n=n, soft=soft))
        if name == "kocka3":
            # A brow hair in the photograph would lie on it like a scratch.
            fine = np.minimum(fine, 0.40)
            # Black hair glints, white hair hides its shade.
            white = soft(0.10, 0.50, c.c.mean(1))[:, None]
            fine = fine * (1.1 - 0.7 * white)
            c.c *= 0.72 + 0.28 * white
        c.c = (np.maximum(plain, 0.01) * (1 - painted)[:, None] + np.maximum(c.c, 0.01) * painted[:, None]) * np.exp(fine)
    else:
        c.c *= (0.66 + 0.52 * fur + 0.10 * (tuft - 0.5))[:, None]
    c.c *= 1 if real else (1 + 0.10 * (cloud(p, 0.30 * b.size, 71) - 0.5) + 0.06 * (cloud(p, 0.06 * b.size, 72) - 0.5))[:, None]
    # Each lock its own tone.
    c.c *= 1 if real else 1 + (lock[:, None] - 0.5) * np.array([0.05, 0.0, -0.06], np.float32)

    def skin(c_, much, r, h=0.0):
        nonlocal bare, rough, bump
        much = np.clip(much, 0, 1).astype(np.float32)
        c.over(c_, much)
        bare = np.maximum(bare, much)
        rough = rough * (1 - much) + r * much
        bump = bump * (1 - much) + h * much

    # ---- nose: leather of small cells
    cells = cloud(p, face["wide"] * 0.22, 81, 2)
    ahead = soft(-0.1, 0.35, n[:, 2])
    if name == "krava":
        speck = soft(0.62, 0.72, cloud(p, 0.018, 82, 3))
        m = head * soft(1.35, 1.02, to_nose + (cloud(p, 0.04, 83) - 0.5) * 0.35) * soft(-0.75, -0.3, n[:, 2])
        skin(Paint(len(p), "#c9a08e").over("#a37c6d", speck * 0.45).over("#b48773", soft(0.4, 0.2, cells)).c, m, 0.38, (cells - 0.5) * 1.3)
    elif name != "zajic":
        tone = {"vlk": "#16130f", "jelen": "#1c1814", "kocka": "#9b5b4b", "kocka2": "#cf8e7c", "kocka3": "#b27c70"}[name]
        if name == "jelen":
            # Pale round the muzzle, dark between the nostrils and down to the lip.
            edge_ = (cloud(p, 0.010, 97) - 0.5) * 0.3
            c.over("#b7a58c", head * soft(2.1, 1.5, to_nose + edge_) * 0.55)
            to_nose = np.minimum(np.hypot((p - nose)[:, 0] * 0.85, np.hypot((p - nose)[:, 1] * 1.25, (p - nose)[:, 2])) / face["wide"], 0.55 + np.abs(p[:, 0]) / (face["wide"] * 0.55) + np.maximum(p[:, 1] - nose[1], 0) * 50 + np.maximum(nose[1] - 0.045 - p[:, 1], 0) * 90) + edge_ * 0.6
        m = head * (soft(1.18, 0.92, to_nose) if name == "vlk" else soft(1.05, 0.70, to_nose)) * ahead * (soft(-0.75, -0.35, n[:, 1]) if cat else 1)
        q = Paint(len(p), tone).over("#000000", soft(0.45, 0.2, cells) * 0.30).c
        # The photographs of cats show it well.
        skin(q + (c.c - q) * 0.7 if cat and real else q, m, 0.36, (cells - 0.5) * 1.2)
    else:
        skin("#8a6355", head * soft(0.9, 0.6, to_nose) * ahead * 0.7, 0.5, (cells - 0.5) * 0.6)

    # ---- hooves, claws, horns, antlers, teeth
    ground = p[:, 1]
    if name in ("jelen", "krava"):
        top = 0.062 if name == "jelen" else 0.088
        # Higher in front than at the heel.
        m = paws * soft(top + 0.006, top - 0.006, ground + 0.02 * n[:, 2] * -1 + grain * 0.004)
        rings = np.sin(ground * 2 * np.pi / 0.006 + cloud(p, 0.02, 84) * 5)
        skin(Paint(len(p), "#1f1a16" if name == "jelen" else "#5d4b3b").over("#8b7861", soft(0.55, 0.85, cloud(p * V(1, 0.15, 1), 0.006, 85)) * (0.15 if name == "jelen" else 0.45)).c, m, 0.45, rings * 0.25)
    if name == "jelen":
        horn = np.isin(d.part, [i for i, k in b.kinds.items() if k == "horn"]).astype(np.float32)
        root = b.at["head"] + V(0, 0.12, 0.05)
        far = np.linalg.norm(p - root, axis=1)
        groove = strands(p, unit(np.cross(n, np.cross(unit(p - root), n))).astype(np.float32), 0.10, 0.004, 86, 16)
        tip = soft(0.016, 0.007, d.of(b.girth))
        skin(Paint(len(p), "#6b5138").over("#3a2a1c", soft(0.55, 0.9, groove) * 0.7).over("#a38a68", soft(0.35, 0.05, groove) * 0.4).over("#d9cbae", tip * 0.85).over("#2f2217", soft(0.22, 0.08, far) * 0.5).c, horn, 0.55 - 0.15 * tip, (groove - 0.5) * 2.2)
    if name == "krava":
        m = np.zeros(len(p), np.float32)
        t = np.zeros(len(p), np.float32)
        for root, way_, end in (((-0.145, 1.429, 1.32), (-0.222, 1.468, 1.375), (-0.237, 1.543, 1.42)), ((0.11, 1.42, 1.325), (0.20, 1.462, 1.385), (0.209, 1.525, 1.43))):
            for k, (a, e) in enumerate(((root, way_), (way_, end))):
                a, e = V(*a), V(*e) - V(*a)
                s = np.clip((p - a) @ e / (e @ e), 0, 1.2)
                near = soft(0.050, 0.040, np.linalg.norm(p - a - s[:, None] * e, axis=1)) * soft(-0.02, 0.03, (p - V(*root)) @ unit(V(*end) * V(1, 0, 0)))
                t = np.where(near > m, (k + s) / 2, t)
                m = np.maximum(m, near)
        m *= np.maximum(head, ears) * np.maximum(1 - ears, soft(1.435, 1.455, p[:, 1]))
        skin(Paint(len(p), "#b9aa8a").over("#cfc3a8", soft(0.3, 0.7, cloud(p, 0.02, 87)) * 0.5).over("#2f2721", soft(0.55, 0.95, t)).c, m, 0.40, (np.sin(t * 60) * 0.15))
    for i in np.unique(d.part):
        mine = d.part == i
        kind = b.kinds.get(int(i))
        if kind == "tooth":
            skin(Paint(len(p), "#d8cdb0").over("#a08a5e", soft(0.3, 0.9, cloud(p, 0.004, 88)) * 0.4).c, mine * 1.0, 0.28)
        elif kind == "claw":
            skin("#4b4036" if name == "vlk" else "#c9b8a4", mine * 1.0, 0.35)
        elif kind == "whisker":
            skin("#e9e4da", mine * 1.0, 0.45)
        elif kind == "mouth":
            skin(Paint(len(p), "#a65a55").over("#6d2f30", soft(0.4, 0.8, cloud(p, 0.01, 89))).c, mine * 1.0, 0.35, (cells - 0.5) * 0.4)
    if cat:
        # Some whiskers hang on the skin: what is thin and is no ear.
        far, at = cKDTree(p).query(p, k=40, distance_upper_bound=0.0014, workers=-1)
        back = np.where(np.isfinite(far), (n[np.minimum(at, len(p) - 1)] * n[:, None]).sum(2), 1).min(1)
        thin = gaussian_filter(d.image((back < -0.6).astype(np.float32)), 1.0)[d.on] * soft(0.4, 0.1, ears) * soft(0.5, 0.9, head) * (np.abs(p[:, 0]) > 0.012)
        skin("#e4ddd0", soft(0.35, 0.65, thin), 0.45)
    if "tongue" in " ".join(b.names):
        skin(Paint(len(p), "#b8635f").over("#8c3f40", soft(0.5, 0.8, cloud(p, 0.008, 90))).c, of("tongue") * 1.3 * soft(0.55, 0.35, d.of(b.ao)) ** (name == "jelen"), 0.34, (cloud(p, 0.0016, 91, 2) - 0.5) * 0.9)
    # Inside of the mouth: dark lips, wet flesh that goes dark towards the throat, a tongue and teeth.
    within = np.zeros(len(p), np.float32)
    if getattr(b, "mouth", np.zeros(1)).any():
        inside, tongue, teeth, throat = d.of(b.mouth).T
        within = soft(0.10, 0.55, inside)
        flesh, rim, lick = {"krava": ("#b98479", "#8d6a5e", "#b88a82"), "jelen": ("#9c655e", "#2b201b", "#a97a74")}.get(name, ("#b9696a", "#5a3532", "#cf8583"))
        q = Paint(len(p), flesh).over("#8c4a48", soft(0.45, 0.8, cloud(p, b.size * 0.008, 89)) * 0.35).over(lick, tongue).over(rim, soft(0.8, 0.3, inside)).over("#e3d9c0", soft(0.10, 0.45, teeth)).c
        skin(q * (1 - 0.55 * throat)[:, None], within, 0.30 + 0.12 * tongue, (cells - 0.5) * (0.25 + 0.6 * tongue))

    # ---- eyes
    shine = np.zeros(len(p), np.float32)
    for k, e in enumerate(face["eyes"]):
        e, s = V(*e), 1.0 if k == 0 else -1.0
        if face.get("ball"):
            mine = np.array([b.kinds.get(int(i)) == f"eye{k}" for i in range(int(b.part.max()) + 1)])[d.part]
            if not mine.any():
                continue
            q = b.p[np.array([b.kinds.get(int(i)) == f"eye{k}" for i in range(int(b.part.max()) + 1)])[b.part]]
            mid_ = (q.max(0) + q.min(0)) / 2
            g = unit(V(*face["gaze"]) * V(s, 1, 1))
            right = unit(np.cross(V(0, 1, 0), g))
            v = unit(p - mid_)
            a, h = np.degrees(np.arctan2(v @ right, v @ g)), np.degrees(np.arcsin(np.clip(v @ np.cross(g, right), -1, 1)))
            iris, hole = {"zajic": (60, (25, 25)), "vlk": (36, (11, 11)), "jelen": (56, (30, 17))}[name]
            r = np.hypot(a, h) / iris
            inner = np.hypot(a / hole[0], h / hole[1])
            on = mine.astype(np.float32)
            rim = np.zeros(len(p))
        else:
            g = unit(V(s * (1.0 if name == "krava" else 0.42), 0.05, 0.35 if name == "krava" else 1.0))
            right = unit(np.cross(V(0, 1, 0), g))
            lid = face["lids"]
            a, h = (p - e) @ right, (p - e) @ np.cross(g, right)
            edge_ = np.hypot(a / lid[0], h / lid[1])
            close = soft(2.2, 1.7, np.linalg.norm(p - e, axis=1) / lid[0]) * soft(-0.1, 0.3, n @ g)
            on, rim = close * soft(1.02, 0.95, edge_), close * soft(1.45, 1.05, edge_)
            own = [i for i, k_ in b.kinds.items() if k_ == f"eye{k}"]
            if own:
                own = np.isin(d.part, own)
                on, rim = own.astype(np.float32), rim * ~own
            big = lid[0] * (0.98 if cat else 0.80)
            r = np.hypot(a, h) / big
            inner = np.hypot(a / (big * (0.26 if cat else 0.62)), h / (big * (0.66 if cat else 0.34)))
        ray = cloud(np.column_stack([np.arctan2(h, a) * 6, r * 1.2, np.full(len(p), k * 7.0)]), 0.5, 92, 3)
        tone, deep = {"zajic": ("#9a6a2c", "#4c2e10"), "vlk": ("#c1903a", "#6a4413"), "jelen": ("#3d2817", "#1a100a"), "kocka": ("#98a552", "#55602a"), "kocka2": ("#cf9636", "#7e4f16"), "kocka3": ("#bdb04a", "#6f6a25"), "krava": ("#3a2618", "#1c110a")}[name]
        q = Paint(len(p), "#4a3a30" if name not in ("vlk",) else "#8d7c6b")
        q.over(tone, soft(1.02, 0.94, r)).over(deep, soft(1.02, 0.94, r) * np.clip(soft(0.55, 1.0, r) * 0.75 + (ray - 0.5) * 0.9, 0, 1))
        q.over("#0b0806", soft(0.9, 0.97, r) * soft(1.1, 1.02, r) * 0.9).over("#050404", soft(1.08, 0.95, inner))
        c.over("#14100d" if name != "kocka2" else "#7a4b38", rim * 0.85)
        bare = np.maximum(bare, np.maximum(rim * 0.8, on))
        c.over(q.c, on)
        rough = rough * (1 - on) + 0.07 * on
        bump = bump * (1 - on)
        shine = np.maximum(shine, on)
        if face.get("ball"):
            # Lids are dark at their edge and pale round it.
            far = np.linalg.norm(p - mid_, axis=1) / (np.ptp(q_ := b.p[np.array([b.kinds.get(int(i)) == f"eye{k}" for i in range(int(b.part.max()) + 1)])[b.part]], axis=0).max() / 2)
            c.over("#15100d", soft(1.30, 1.10, far) * (1 - on) * (d.part == 0) * 0.9)
            if name == "zajic":
                c.over("#cdb792", soft(1.9, 1.55, far) * soft(1.25, 1.45, far) * (1 - on) * (d.part == 0) * 0.7)

    # ---- bumps: what the fine shape had, and the hair on top
    hx, hy = d.slope(fur * (1 - bare) + 0.0)
    k = (0.26 if real else 0.5) * spec.get("relief", 0.24) / max(np.std(np.hypot(hx, hy)[bare < 0.1]), 1e-6)
    gx, gy = d.slope(bump)
    q = 0.55 * (bare > 0.3)
    x = -(hx * k) * (1 - bare) - gx * q
    y = -(hy * k) * (1 - bare) - gy * q
    far, at = cKDTree(shape[0]).query(d.p0, k=4, workers=-1)
    # Hairs that stand on the skin are no dents in it.
    skin_, of_skin = np.flatnonzero(shape[4]), d.part == 0
    if len(skin_) > 1000:
        far[of_skin], near = cKDTree(shape[0][skin_]).query(d.p0[of_skin], k=4, workers=-1)
        at[of_skin] = skin_[near]
    m = shape[1][at]
    fits = np.maximum((m * d.n0[:, None]).sum(2), 0) ** 2 / (far + 1e-5)
    m = (m * fits[..., None]).sum(1)
    m = unit(np.where(fits.sum(1)[:, None] > 0, m, d.n0))
    z = np.maximum((m * d.n0).sum(1), 0.35)
    nx, ny = np.clip((m * d.t).sum(1) / z, -1.2, 1.2) * (1 - shine) * (1 - within), np.clip((m * d.up).sum(1) / z, -1.2, 1.2) * (1 - shine) * (1 - within)
    x, y = np.clip(x + nx, -1.6, 1.6), np.clip(y + ny, -1.6, 1.6)
    z = 1 / np.sqrt(1 + x * x + y * y)
    normal = np.stack([x * z, y * z, z], 1) * 0.5 + 0.5

    # ---- shade
    far, at = cKDTree(b.fine_ao[0]).query(d.p0, k=5, workers=-1)
    near = 1 / (far + 1e-4 * np.ptp(d.p0, axis=0).max())
    ao = (b.fine_ao[1][at] * near).sum(1) / near.sum(1)
    ao = np.clip(ao * 1.08, 0.12, 1)
    if within.any():
        # Reckoned with the mouth shut, it would be pitch dark.
        ao = ao * (1 - within) + (0.72 - 0.45 * throat) * within
    ao = np.clip(ao * (0.80 + 0.25 * np.where(bare > 0.5, 1, fur)), 0, 1)
    c.c *= (0.80 + 0.20 * ao)[:, None]
    rough = np.clip(rough + (0.5 - lock) * 0.10 * (1 - bare), 0.05, 1)
    orm = np.stack([ao, rough, np.zeros(len(p))], 1)
    say(name, "dot %.2f mm, hair %.2f mm thick, %.0f %% of the picture used" % (d.dot * 1e3, thick * 1e3, d.on.mean() * 100))
    return d.image(np.clip(c.c, 0, 1)), d.image(normal.astype(np.float32)), d.image(orm.astype(np.float32))
