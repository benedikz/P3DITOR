"""Blue jeans cut to the figure in models/mannequin.e3m: a thin layer of its own on the same skeleton, the figure stays as it is.

    python3 tools/make_jeans.py [out.e3m] [cell in mm]        3 mm is the detailed one, about 9 mm the one for a game

The cloth is a grid sewn like the real thing: two legs with an outer and an inner seam, joined along the rise. So all seams lie
on edges and the texture is drawn flat, in millimetres of cloth. E3M space: +X left, +Y up, +Z forward, metres.
"""
import os
import sys

import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from scipy.sparse import coo_matrix, diags
from scipy.spatial import ConvexHull, cKDTree

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from p3dlib import e3m, mlod  # noqa: E402

BODY = HERE + "/models/mannequin.e3m"
OUT = HERE + "/models/jeans.e3m"
FORK, LOW, HEM = .850, .610, .090      # where the legs part, where they are plain tubes, where they end
BAND = .037                            # the waistband
POCKET = .898                          # height of the upper edge of the back pockets
SIZE = 2048
A = np.array


def step(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def waist(z):
    """the top of the band: low in front, higher behind"""
    return .966 + .022 * step(-z, -.095, .080)


# ---------------------------------------------------------------- the figure
class Body:
    def __init__(self, path=BODY):
        self.model = m = e3m.read(path)
        L = m.lods[0]
        self.V = L.points.astype(float) * (1, 1, -1)
        self.F = np.where((np.arange(4) < L.face_nv[:, None]), L.face_pt, L.face_pt[:, 2:3])
        self.names = [b["name"] for b in m.meta["bones"]]
        taggs = {n: s for n, s in L.taggs if isinstance(s, mlod.Selection)}
        self.W = np.zeros((len(self.V), len(self.names)))
        for i, n in enumerate(self.names):
            p = taggs[n].pt.astype(int)
            self.W[:, i] = np.where(p == 0, 0, np.where(p == 1, 255, 256 - p)) / 255
        arm = self.W[:, [n.split("_")[0].rstrip("123") in ("arm", "forearm", "hand", "thumb", "index", "middle", "ring", "little", "collar") for n in self.names]].sum(1) > .3
        c = self.V[self.F].mean(1)
        self.on = ~arm[self.F].any(1) & (c[:, 1] < 1.06)
        f = self.F[self.on]
        n = np.zeros_like(self.V)
        x = np.cross(self.V[f[:, 2]] - self.V[f[:, 0]], self.V[f[:, 3]] - self.V[f[:, 1]])
        for i in range(4):
            np.add.at(n, f[:, i], x)
        self.skin = np.unique(f)
        self.N = unit(n)[self.skin]
        self.P = self.V[self.skin]
        self.tree = cKDTree(self.P)
        self.half = [np.nonzero(self.P[:, 0] * k > .0005)[0] for k in (1, -1)]
        self.halves = [cKDTree(self.P[i]) for i in self.half]
        self.tri = np.vstack([f[:, :3], f[f[:, 2] != f[:, 3]][:, [0, 2, 3]]])

    def cut(self, y):
        """x, z of the skin at a height"""
        t = self.V[self.tri]
        t = t[(t[..., 1].min(1) < y) & (t[..., 1].max(1) > y)]
        a, b = t, np.roll(t, -1, 1)
        s = (a[..., 1] - y) * (b[..., 1] - y) < 0
        a, b = a[s], b[s]
        return (a + (b - a) * ((y - a[:, 1]) / (b[:, 1] - a[:, 1]))[:, None])[:, [0, 2]]

    def above(self, p, leg=None):
        """height of points over the skin and the way out of it; `leg`: 0 or 1 where only that half of the figure counts"""
        if leg is not None:
            h, n = self.above(p)
            for s in (0, 1):
                on = leg == s
                h[on], n[on] = self._over(p[on], self.halves[s], self.half[s])
            return h, n
        return self._over(p, self.tree, None)

    def _over(self, p, tree, which):
        d, i = tree.query(p, 6, workers=4)
        i = i if which is None else which[i]
        w = 1 / (d + .001) ** 2
        w /= w.sum(1, keepdims=True)
        n = unit((self.N[i] * w[..., None]).sum(1))
        return (((p[:, None] - self.P[i]) * self.N[i]).sum(2) * w).sum(1), n


def ring(points, way, middle):
    """where rays from the middle leave the hull of a section"""
    h = points[ConvexHull(points).vertices] - middle
    a, b = h, np.roll(h, -1, 0)
    d = np.stack([np.cos(way), np.sin(way)], -1)
    e = b - a
    det = d[:, None, 0] * -e[None, :, 1] + d[:, None, 1] * e[None, :, 0]
    det = np.where(np.abs(det) < 1e-12, 1e-12, det)
    t = (a[None, :, 0] * -e[None, :, 1] + a[None, :, 1] * e[None, :, 0]) / det
    s = (d[:, None, 0] * a[None, :, 1] - d[:, None, 1] * a[None, :, 0]) / det
    t = np.where((s >= -1e-6) & (s <= 1 + 1e-6) & (t > 0), t, -1).max(1)
    return middle + d * t[:, None]


def even(curve, n):
    """n + 1 points at even steps along a curve"""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    return np.stack([np.interp(np.linspace(0, s[-1], n + 1), s, c) for c in curve.T], -1)


# ---------------------------------------------------------------- the cut of the cloth
class Cloth:
    """Columns run from the inner seam over the front to the outer seam and over the back again; rows from the waist to the hem.
    Above the fork the columns of the inside of the leg are not there."""

    def __init__(self, body, cell):
        self.body, self.cell = body, cell
        n = lambda metres: max(int(round(metres / cell)), 2)  # noqa: E731
        self.f, self.b, self.i, self.j = n(.222), n(.250), n(.066), n(.092)       # front, back, inside to the front, inside to the back
        self.cols = self.i + self.f + self.b + self.j
        self.top, self.mid, self.low = n(.125), n(.205), n(LOW - HEM)
        self.rows = self.top + self.mid + self.low
        self.out = self.i + self.f                     # the column of the outer seam
        self.lay()

    def pelvis(self, k, y):
        """front middle, outer seam, back middle at a height"""
        p = self.body.cut(y)
        p = p[np.abs(p[:, 0]) < .20]
        p = np.vstack([p, p * (-1, 1)])
        mid = A([0, (p[:, 1].min() + p[:, 1].max()) / 2])
        half = [ring(p, np.linspace(a, b, 200), mid) for a, b in ((np.pi / 2, -.10), (-.10, -np.pi / 2))]
        return np.vstack([even(half[0], self.f), even(half[1], self.b)[1:]]) * (k, 1)

    def leg(self, k, y):
        p = self.body.cut(y)
        p = p[p[:, 0] * k > 0] * (k, 1)
        mid = (p.min(0) + p.max(0)) / 2
        r = [ring(p, np.linspace(a, b, 200), mid) for a, b in ((np.pi, -.10), (-.10, -np.pi))]
        return np.vstack([even(r[0], self.i + self.f), even(r[1], self.b + self.j)[1:]])[:-1] * (k, 1)

    def lay(self):
        """first a rough drape: sections of the figure joined up"""
        T, M, B = self.top, self.mid, self.low
        P = np.full((2, self.rows + 1, self.cols, 3), np.nan)
        self.inner = np.r_[np.arange(self.i), np.arange(self.i + self.f + self.b + 1, self.cols)]
        self.outer = np.arange(self.i, self.i + self.f + self.b + 1)
        for s, k in enumerate((1, -1)):
            ys = np.linspace(.990, FORK, 24)
            R = np.stack([self.pelvis(k, y) for y in ys])
            for c in range(R.shape[1]):
                y0 = waist(np.interp(.975, ys[::-1], R[::-1, c, 1]))
                y = np.linspace(y0, FORK, T + 1)
                P[s, :T + 1, self.i + c] = np.stack([np.interp(y, ys[::-1], R[::-1, c, 0]), y, np.interp(y, ys[::-1], R[::-1, c, 1])], -1)
            # the rise under the body, from the front fork to the back one
            zf, zb = P[s, T, self.outer[0], 2], P[s, T, self.outer[-1], 2]
            a = np.linspace(0, np.pi, 200)
            u = np.stack([np.zeros(200), FORK - .104 * np.sin(a) ** .8, (zf + zb) / 2 + (zf - zb) / 2 * np.cos(a)], -1)
            m = self.i + self.j
            u = even(u, m)
            P[s, T, self.i - np.arange(1, self.i)] = u[1:self.i]
            P[s, T, 0] = u[self.i]
            P[s, T, self.cols - np.arange(1, self.j)] = u[self.i + 1:m]
            for r in range(B + 1):
                y = LOW + (HEM - LOW) * r / B
                q = self.leg(k, y)
                P[s, T + M + r] = np.stack([q[:, 0], np.full(len(q), y), q[:, 1]], -1)
            t = (np.arange(M + 1) / M)[:, None, None]
            P[s, T:T + M + 1] = P[s, T] * (1 - t) + P[s, T + M] * t
        # one number for each point; along the rise both halves share theirs
        ids = np.full(P.shape[:3], -1)
        ids[0][~np.isnan(P[0, ..., 0])] = np.arange((~np.isnan(P[0, ..., 0])).sum())
        first = ids.max() + 1
        rise = np.zeros(P.shape[1:3], bool)
        rise[:T + 1, [self.outer[0], self.outer[-1]]] = True
        rise[T, self.inner] = True
        own = ~np.isnan(P[1, ..., 0]) & ~rise
        ids[1][own] = first + np.arange(own.sum())
        ids[1][rise] = ids[0][rise]
        V = np.zeros((ids.max() + 1, 3))
        for s in (1, 0):
            V[ids[s][ids[s] >= 0]] = P[s][ids[s] >= 0]
        V[ids[0][rise], 0] = 0
        self.ids, self.V, self.rise = ids, V, rise
        # quads: side, row, column
        r, c = np.meshgrid(np.arange(self.rows), np.arange(self.cols), indexing="ij")
        ok = (r >= T) | ((c >= self.i) & (c < self.outer[-1]))
        r, c = r[ok], c[ok]
        d = (c + 1) % self.cols
        self.cells = np.vstack([np.stack([np.full(len(r), s), r, c], 1) for s in (0, 1)])
        # from outside the front of the left leg runs from the middle to the right hand
        q = [np.stack([ids[s][r, c], ids[s][r + 1, c], ids[s][r + 1, d], ids[s][r, d]], 1) for s in (0, 1)]
        self.Q = np.vstack([q[0], q[1][:, ::-1]])
        e = np.vstack([self.Q[:, [i, (i + 1) % 4]] for i in range(4)])
        e = np.unique(np.sort(e, 1), axis=0)
        n = len(V)
        m = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr()
        self.near = diags(1 / np.asarray(m.sum(1)).ravel()) @ m
        self.side, self.row, self.col = (np.zeros(n, int) for _ in range(3))
        for s in (1, 0):
            g = np.argwhere(ids[s] >= 0)
            i = ids[s][g[:, 0], g[:, 1]]
            self.side[i], self.row[i], self.col[i] = s, g[:, 0], g[:, 1]

    def ends(self, row):
        return np.unique(self.ids[:, row][self.ids[:, row] >= 0])

    def drape(self, rounds=None):
        """drawn tight over the figure: it bridges the hollows and rests on all that stands out"""
        V, near = self.V, self.near
        rounds = rounds or int(140 * (.004 / self.cell) ** .7) + 60
        up, down = self.ends(0), self.ends(self.rows)
        leg = self.row > self.top
        k = np.where(self.side == 0, 1, -1)
        half = np.where(leg, self.side, -1)                        # between the thighs each leg minds its own skin
        t = self.top
        under = np.r_[self.ids[0, t, self.outer[0]], self.ids[0, t, :self.i][::-1], self.ids[0, t, self.outer[-1] + 1:][::-1], self.ids[0, t, self.outer[-1]]]
        for r in range(rounds):
            y0, y1 = waist(V[up, 2]), HEM
            W = V + .6 * (near @ V - V)
            # the rise under the body is drawn along itself only; the legs hanging from it would pull it down onto them
            W[under[1:-1]] = V[under[1:-1]] + .3 * (V[under[:-2]] + V[under[2:]] - 2 * V[under[1:-1]])
            # an edge keeps to its cut and is evened out along itself
            for row, i in ((0, up), (self.rows, down)):
                for s in (0, 1):
                    line = self.ids[s, row]
                    line = line[line >= 0]
                    p = V[line]
                    even_ = (np.roll(p, 1, 0) + np.roll(p, -1, 0)) / 2
                    if row == 0:
                        even_[[0, -1]] = p[[0, -1]]
                    W[line] = p + .5 * (even_ - p)
            W[up, 1], W[down, 1] = y0, y1
            if r % 3 == 2 or r > rounds - 4:
                h, n = self.body.above(W, half)
                W += n * np.maximum(self.ease(W) - h, 0)[:, None]
                W[up, 1], W[down, 1] = waist(W[up, 2]), y1
            W[self.ids[0][self.rise], 0] = 0
            W[leg, 0] = k[leg] * np.maximum(W[leg, 0] * k[leg], .0008)
            V = W
        self.V = V

    @staticmethod
    def ease(p):
        """room over the skin"""
        y = p[:, 1]
        return .0022 + .0012 * step(-y, -.62, -.40) + .0028 * step(-y, -.22, -.10)

    def normals(self, V=None):
        V = self.V if V is None else V
        n = np.zeros_like(V)
        q = self.Q
        x = np.cross(V[q[:, 2]] - V[q[:, 0]], V[q[:, 3]] - V[q[:, 1]])
        for i in range(4):
            np.add.at(n, q[:, i], x)
        return unit(n)

    def measure(self):
        """the flat pattern: metres along every row from the outer seam (front less than nothing) and down the seam"""
        P = np.where(self.ids[..., None] >= 0, self.V[self.ids], np.nan)
        P = np.concatenate([P, P[:, :, :1]], 2)                    # the inner seam comes twice
        d = np.linalg.norm(np.diff(P, axis=2), axis=-1)
        self.open = np.isnan(d)
        u = np.concatenate([np.zeros(d[..., :1].shape), np.cumsum(np.nan_to_num(d), 2)], 2)
        u = u - u[..., self.out][..., None]
        # deep under the body the rows sag along the rise; on the pattern the inside keeps the width it has on the leg
        for s in (0, 1):
            for r in range(self.top, self.rows + 1):
                for end, i, most in ((slice(0, self.i), self.i, .070), (slice(self.outer[-1] + 1, None), self.outer[-1], .092)):
                    w = u[s, r, end] - u[s, r, i]
                    u[s, r, end] = u[s, r, i] + w * min(1, most / np.abs(w).max())
        self.u = u
        down = np.linalg.norm(np.diff(P[:, :, self.out], axis=1), axis=-1).mean(0)
        self.v = np.r_[0, np.cumsum(down)]
        self.y = np.where(np.isnan(P[..., 1]), P[:, :1, self.out:self.out + 1, 1], P[..., 1])
        a, b = self.i, self.outer[-1]
        self.cf, self.cb = self.u[:, :, a], self.u[:, :, b]        # middle of front and back; below the fork just a line on the leg
        self.fi, self.bi = self.u[:, :, 0], self.u[:, :, -1]       # the inner seam
        self.x = np.where(np.isnan(P[..., 0]), 0, P[..., 0])
        r = int(self.top * .8)
        back = np.abs(self.x[0, r, self.out:b + 1])[::-1]          # from the middle of the back round the hip: x, metres
        self.round = np.maximum.accumulate(back) + np.arange(len(back)) * 1e-9, (self.cb[0, r] - self.u[0, r, self.out:b + 1])[::-1]


# ---------------------------------------------------------------- what is sewn on it
class Sewn:
    """distances to all that is sewn, for points of the flat pattern (metres)"""

    def __init__(self, cloth, s, u, v, y, side):
        """`y`: how high the point lies on the figure, `side`: how far from its middle"""
        self.s, self.u, self.v = s, u, v
        r = np.arange(cloth.rows + 1)
        at = lambda a: np.interp(v, cloth.v, a[s])  # noqa: E731
        row = np.interp(v, cloth.v, r)
        self.t = v - BAND                                          # below the band
        self.cf, self.cb = u - at(cloth.cf), at(cloth.cb) - u      # from the middle of the front, of the back
        self.fi, self.bi = u - at(cloth.fi), at(cloth.bi) - u
        self.pelvis = row <= cloth.top
        under = v - cloth.v[cloth.top]                             # below the fork the rise is the upper end of the inside of the leg
        line = lambda d: np.where(self.pelvis, d, np.where(d < 0, under, np.hypot(d, under)))  # noqa: E731
        self.rise_f, self.rise_b = line(self.cf), line(self.cb)
        self.hem = cloth.v[-1] - v
        front = u < 0
        self.front = front
        # the opening of the front pocket: a quarter of a rounded curve from the band to the outer seam
        a, b = .098, .078
        x, t = np.maximum(-u, 0), np.maximum(self.t, 0)
        g = ((x / a) ** 2.6 + (t / b) ** 2.6) ** (1 / 2.6)
        self.pocket = np.where(front, (g - 1) * (a * b) / np.sqrt((b * x) ** 2 + (a * t) ** 2 + 1e-9) * np.hypot(x, t) / np.maximum(g, .02), .1)
        self.pocket_along = np.arctan2(t / b, x / a) * .088
        # the yoke behind, a little deeper in the middle
        self.yoke = np.where(front, .1, self.t - (.031 + .007 * step(-self.cb, -.20, 0)))
        # the patch pocket: five corners, measured off the picture as it is seen from behind, by height on the figure.
        # Across it counts from the middle of the back, round the hip
        cx, cy = np.where(row <= int(cloth.top * .8), self.cb, np.interp(np.abs(side), *cloth.round)) - .106, POCKET - y
        cx, cy = cx + cy * .05, cy + cx * .06
        w = .0585 - .050 * np.clip(cy, 0, .115)
        point = .107 + .017 * (1 - np.abs(cx) / .053)
        self.patch = np.where(front, .1, np.maximum(np.maximum(np.abs(cx) - w, -cy), (cy - point) * .94))
        self.patch_side = np.abs(cx) - w > np.maximum(-cy, (cy - point) * .94)
        self.patch_along = np.where(self.patch_side, cy, cx)
        self.patch_xy = cx, cy
        # the stitching of the fly, on the left half
        bend = np.maximum(self.t - .060, 0)
        reach = .033 * np.sqrt(np.clip(1 - (bend / .040) ** 2, 0, 1))
        self.fly = self.cf - reach if s == 0 else np.full(np.shape(u), .1)
        self.fly_on = (self.t > 0) & (self.t < .0985) if s == 0 else np.zeros(np.shape(u), bool)

    def height(self, soft):
        """metres the sewn layers stand out; `soft`: how wide their edges run out"""
        edge = lambda d: 1 - step(d, -soft, soft)  # noqa: E731
        h = .0016 * edge(self.t)                                                            # band
        h = h + .0008 * edge(self.yoke) * (1 - edge(self.t)) * edge(-self.u)                 # the yoke lies over the seat
        h = h - .0011 * np.exp(-(np.where(self.front, self.rise_f * 1.4, self.rise_b) / (soft * 1.3)) ** 2) * (1 - edge(self.t))   # the middle seam pulls in
        h = h - .0007 * np.exp(-(self.u / (soft * 1.2)) ** 2) * (1 - edge(self.t))          # and so do the outer ones
        h = h + .0013 * edge(self.patch)                                                    # back pockets
        h = h - .0010 * edge(self.pocket) * (1 - edge(self.t)) * edge(self.u + .001)        # the bag of the front pocket lies deeper
        h = h + .0008 * edge(self.hem - .0155)                      # hem
        if self.s == 0:
            h = h + .0006 * edge(self.fly) * self.fly_on * edge(-self.cf)
        return h


STROKES = None


def strokes():
    """folds: (which leg, across, height, half length, slope, sag, how wide, how high). Across: 0 outer seam, -1 and 1 the inner one"""
    rng = np.random.default_rng(11)
    out = []

    def some(n, across, y, long, slope, sag, wide, high, legs=(0, 1)):
        for s in legs:
            for i in range(n):
                t = (i + .5) / n
                pick = lambda a: a[0] + (a[1] - a[0]) * rng.random()  # noqa: E731
                out.append((s, pick(across), y[0] + (y[1] - y[0]) * (t + rng.normal() * .22 / n), pick(long), pick(slope), pick(sag), pick(wide), pick(high)))
    # above and at the knee the cloth has slid down: the folds start at both seams and run out over the kneecap
    some(6, (-1.02, -.86), (.492, .590), (.24, .42), (-.020, .010), (-.05, .05), (.0050, .0085), (.0028, .0052))
    some(6, (-.16, .03), (.488, .590), (.22, .40), (-.010, .025), (-.05, .05), (.0050, .0085), (.0028, .0052))
    some(3, (-.62, -.38), (.515, .600), (.26, .42), (-.012, .012), (-.03, .03), (.0060, .0095), (.0010, .0020))
    some(3, (-.95, -.75), (.405, .455), (.20, .34), (-.02, .03), (0, .08), (.0060, .0100), (.0014, .0026))
    some(3, (-.20, .0), (.400, .450), (.20, .32), (-.03, .02), (0, .08), (.0060, .0100), (.0014, .0026))
    # behind the knee right across
    some(5, (.35, .65), (.455, .575), (.48, .70), (-.012, .012), (-.02, .03), (.0050, .0080), (.0026, .0046))
    some(4, (.30, .70), (.590, .690), (.35, .60), (-.02, .02), (-.02, .03), (.0060, .0110), (.0010, .0022))
    # under the seat
    some(5, (.42, .70), (.700, .775), (.36, .60), (-.030, .000), (.00, .05), (.0050, .0090), (.0018, .0038))
    # from the fork outwards over the thigh
    some(3, (-.70, -.58), (.770, .850), (.14, .22), (.050, .140), (-.05, .02), (.0055, .0090), (.0009, .0018))
    some(3, (-.60, -.30), (.690, .780), (.20, .34), (-.02, .03), (-.03, .03), (.0070, .0120), (.0006, .0013))
    # gathered above the shoe
    some(5, (-.75, -.25), (.112, .205), (.55, .90), (-.018, .018), (-.02, .04), (.0050, .0080), (.0032, .0056))
    some(5, (.25, .75), (.110, .200), (.50, .90), (-.018, .018), (-.02, .04), (.0050, .0080), (.0032, .0056))
    some(3, (-1, 1), (.225, .300), (.25, .45), (-.02, .02), (-.03, .03), (.0070, .0110), (.0008, .0018))
    return out


def folds(s, q, y):
    """metres the folds stand out at `q` across (-1..1 round the leg) and height y"""
    global STROKES
    if STROKES is None:
        STROKES = strokes()
    h = np.zeros(np.shape(q))
    for leg, q0, y0, long, slope, sag, wide, high in STROKES:
        if leg != s:
            continue
        d = (q - q0 + 1) % 2 - 1
        on = np.abs(d) < long * 1.25
        if not on.any():
            continue
        e = d[on]
        t = (y[on] - y0 - slope * e - sag * e * e - .0035 * np.sin(e * 9 + q0 * 40)) / wide
        # soft above, falling off quickly below
        ridge = np.where(t > 0, np.exp(-(t / 1.35) ** 2), np.exp(-(t / .80) ** 2))
        fade = np.clip(1 - (e / (long * 1.2)) ** 2, 0, 1) ** 1.5
        # folds that meet do not pile up
        old = h[on]
        new = high * ridge * fade
        h[on] = np.maximum(old, new) + .30 * np.minimum(old, new)
    return h


def noise(shape, size, seed):
    n = gaussian_filter(np.random.default_rng(seed).normal(size=shape), size, mode="wrap")
    return n / n.std()


# ---------------------------------------------------------------- the texture, drawn on the flat pattern
class Sheet:
    def __init__(self, cloth):
        self.cloth = c = cloth
        wide = max(np.nanmax(c.bi - c.fi), .5)
        self.scale = (2 * wide + .03) / (SIZE - 8)                  # metres in a pixel
        self.zero = [.008 + -c.fi[0].min(), .022 + wide + c.bi[1].max()]
        self.top = .008

    def uv(self, s, u, v):
        """0-1; the right leg is laid the other way round, so that nothing is mirrored"""
        x = self.zero[s] + (u if s == 0 else -u)
        return np.stack([x / self.scale / SIZE, (v + self.top) / self.scale / SIZE], -1)

    def patch(self, i):
        """a small plain square for metal (0), the inside of the cloth (1) or loops (2)"""
        x, y = 40 + i * 180, SIZE - 170
        return A([x, y, x + 130, y + 130]) / SIZE

    def paint(self, disp):
        """colour, normal and occlusion-roughness-metal maps; `disp`: folds on the grid"""
        c, n = self.cloth, SIZE
        yy, xx = np.mgrid[0:n, 0:n] + .5
        X, Vv = xx * self.scale, yy * self.scale - self.top
        half = (self.zero[0] + np.nanmax(c.bi[0]) + .007)
        H, Hf, Y, X3, Gx, Gy = (np.zeros((n, n)) for _ in range(6))
        light, thread, dark, open_ = (np.zeros((n, n)) for _ in range(4))
        for s in (0, 1):
            m = (X < half) if s == 0 else (X >= half)
            u = (X[m] - self.zero[s]) * (1 if s == 0 else -1)
            v = np.clip(Vv[m], 0, c.v[-1])
            row = np.interp(v, c.v, np.arange(c.rows + 1))
            # the column, by how far across the panel it is
            r0 = np.minimum(row.astype(int), c.rows - 1)
            f = row - r0
            col = np.zeros(len(u))
            line = np.nonzero(m)[0]
            starts = np.searchsorted(line, np.arange(n + 1))
            for a, b in zip(starts[:-1], starts[1:]):
                i, t = r0[a], f[a]
                on = slice(c.i, c.outer[-1] + 1) if row[a] <= c.top else slice(None)
                col[a:b] = np.interp(u[a:b], (c.u[s][i] * (1 - t) + c.u[s][i + 1] * t)[on], np.arange(c.cols + 1)[on])
            q = np.where(col < c.out, (col - c.out) / c.out, (col - c.out) / (c.cols - c.out))
            g = lambda a: map_coordinates(a, [row, col], order=1, mode="nearest")  # noqa: E731
            hf = g(disp[s])
            y = g(c.y[s])
            x3 = g(c.x[s])
            w = Sewn(c, s, u, v, y, x3)
            Y[m], X3[m] = y, x3
            # the yarn runs with the columns, in the band across
            Gx[m], Gy[m] = np.where(v < BAND, v * 1.9 + .3, (col - c.out) * .0024 * c.cell / .003 + s * .5), np.where(v < BAND, u, v)
            Hf[m] = hf
            h = w.height(.0006)

            def seam(d, on=True, deep=.0009, wide=.0011):
                """a line where two pieces meet"""
                k = np.exp(-(d / wide) ** 2) * on
                dark[m] = np.maximum(dark[m], k * .75)
                return -deep * k

            def stitch(d, along, on=True):
                """a thread in and out of the cloth"""
                k = (along / .0036) % 1
                run = np.clip(np.minimum(k, .74 - k) / .10, 0, 1)
                body = np.clip(1.15 - np.abs(d) / .00062, 0, 1) * on
                thread[m] = np.maximum(thread[m], body * run)
                dark[m] = np.maximum(dark[m], .45 * np.exp(-(d / .0016) ** 2) * on)
                return .00045 * body * run - .00040 * np.exp(-(d / .0016) ** 2) * on

            below, pel = w.t > 0, w.pelvis
            h += seam(w.t) + stitch(w.t + .0025, u) + stitch(w.v - .0035, u)
            h += seam(w.rise_f, below & (u < 0))
            for d in (.0025, .0085):
                h += stitch(w.rise_b - d, v, below & (u > 0) & (v < c.v[c.top] - .008))
            h += seam(w.rise_b, below & (u > 0))
            if s == 0:
                along = np.where(w.t < .060, w.t, .060 + np.arctan2(w.t - .060, np.maximum(w.cf, 0) * 1.2) * .036)
                h += stitch(w.fly, along, w.fly_on & (w.cf > 0)) + stitch(w.fly + .006, along, w.fly_on & (w.cf > 0) & (w.t < .092))
            h += seam(u, below & ((w.pocket > 0) | (u > 0)), .0010, .0013) + stitch(u - .0028, v, below)
            # the inner seam lies at both edges of the sheet
            low = ~pel & below
            h += seam(w.fi, low & (u < 0)) + seam(w.bi, low & (u > 0))
            h += stitch(w.bi - .0025, v, low & (u > 0)) + stitch(w.bi - .0085, v, low & (u > 0))
            for d in (.0025, .0085):
                h += stitch(w.pocket - d, w.pocket_along, below & (u < -.002)) + stitch(w.yoke - d, u, below & (u > 0) & (w.cb > 0) & (w.patch > .001))
                h += stitch(w.patch + d - .0005, w.patch_along, below & (u > 0) & pel | below & (w.patch < 0))
            h += seam(w.pocket + .0004, below & (u < 0), .0008) + seam(w.yoke, below & (u > 0) & (w.cb > 0) & (w.patch > 0), .0008)
            h += seam(w.patch - .0006, below & (u > 0), .0007)
            h += stitch(w.patch_xy[1] - .017, w.patch_xy[0], (w.patch < -.003) & (u > 0))
            h += stitch(w.hem - .0125, u) + seam(w.hem - .0155, True, .0004)
            H[m] = h
            # worn: thigh, knee, seat and all edges
            wear = .95 * np.exp(-((q + .50) / .27) ** 2) * np.exp(-((y - .660) / .150) ** 2)
            wear += .55 * np.exp(-((q + .52) / .28) ** 2) * np.exp(-((y - .455) / .060) ** 2)
            wear += .60 * np.exp(-((q - .50) / .30) ** 2) * np.exp(-((y - .860) / .080) ** 2)
            wear += .30 * np.exp(-((q - .52) / .30) ** 2) * np.exp(-((y - .330) / .110) ** 2)
            # whiskers across the lap
            for i, (a, b) in enumerate(((.845, .10), (.822, .12), (.800, .10), (.868, .08))):
                line = (y - a - b * (q + .82)) / .0060
                wear += .30 * np.exp(-line ** 2) * np.exp(-((q + .66) / .20) ** 2)
            light[m] = wear - .55 * step(np.abs(q), .84, 1) * (y < .84) - .35 * np.exp(-(u / .030) ** 2) * below
            open_[m] = 1 * (((w.pocket < 0) & below & (u < 0)))
        # cloth: fine slanted ribs, uneven yarn, a mottled dye
        ribs = np.sin((xx * .62 + yy * 1.05) * 2.05)
        yarn = lambda a: map_coordinates(a, [Gy / self.scale % (n - 1), Gx / self.scale % (n - 1)], order=1)  # noqa: E731
        warp, weft = yarn(noise((n, n), (9, .60), 3)), yarn(noise((n, n), (.60, 5), 4))
        warp, weft = warp / warp.std(), weft / weft.std()
        blot = noise((n, n), 26, 5) * .55 + noise((n, n), 7, 6) * .45
        fine = noise((n, n), .7, 8)
        ridge = Hf - gaussian_filter(Hf, 9)
        edges = gaussian_filter(np.clip(H, -.001, .002), 1.2)
        edges = edges - gaussian_filter(edges, 7)
        tone = .36 + .22 * light + .040 * blot + 55 * np.clip(ridge, -.002, .002) + 210 * np.clip(edges, -.0006, .0006)
        tone = tone + .040 * warp + .022 * weft + .012 * ribs + .016 * fine
        tone = np.clip(tone, 0, 1)
        ramp = A([[.095, .165, .290], [.200, .330, .510], [.330, .490, .680], [.500, .645, .790], [.700, .790, .875]])
        co = np.stack([np.interp(tone, [0, .25, .50, .75, 1], ramp[:, i]) for i in range(3)], -1)
        co *= (1 - .42 * dark)[..., None] * (1 - .10 * open_)[..., None]
        sew = A([.600, .690, .780]) * (1 + .05 * fine)[..., None]
        co = co * (1 - .82 * thread[..., None]) + sew * .82 * thread[..., None]
        full = H + .00005 * ribs + .000045 * warp + .00003 * weft
        rough = np.clip(.86 - .06 * light - .10 * thread, .6, 1)
        metal, ao = np.zeros((n, n)), np.clip(1 - .35 * dark - 60 * np.clip(-ridge, 0, .003), .4, 1)
        for i in range(3):
            x0, y0, x1, y1 = (self.patch(i) * n).astype(int)
            box = np.s_[y0 - 12:y1 + 12, x0 - 12:x1 + 12]
            full[box] = 0
            if i == 0:
                co[box], rough[box], metal[box], ao[box] = A([.64, .63, .60]) * (1 + .03 * fine[box])[..., None], .34, 1, 1
            else:
                co[box] = (A([.30, .39, .50]) if i == 1 else A([.185, .300, .470])) * (1 + .07 * warp[box] + .05 * ribs[box])[..., None]
                full[box] = .00005 * ribs[box]
                rough[box], ao[box], metal[box] = .9, .6 if i == 1 else 1, 0
                if i == 2:
                    a, b = (xx[box] - x0) / (x1 - x0), (yy[box] - y0) / (y1 - y0)
                    sew_ = np.zeros_like(a)
                    for at in (.27, .73):
                        sew_ += np.clip(1.3 - np.abs(a - at) / .035, 0, 1) * np.clip(np.minimum((b * 14) % 1, .74 - (b * 14) % 1) / .1, 0, 1)
                    pale = .16 * np.exp(-((np.abs(a - .5) - .40) / .06) ** 2) + .12 * np.exp(-((np.abs(b - .5) - .46) / .04) ** 2)
                    co[box] = np.clip(co[box] * 1.12 + pale[..., None], 0, 1) * (1 - .8 * sew_[..., None]) + A([.600, .690, .780]) * .8 * sew_[..., None]
        # what the shape itself already shows is left out of the normal map
        for s in (0, 1):
            m = (X < half) if s == 0 else (X >= half)
            u = (X[m] - self.zero[s]) * (1 if s == 0 else -1)
            full[m] -= Sewn(c, s, u, np.clip(Vv[m], 0, c.v[-1]), Y[m], X3[m]).height(soft(c.cell)) * (Vv[m] < c.v[-1] + .004)
        gy, gx = np.gradient(full, self.scale)
        no = unit(np.stack([-gx, gy, np.ones_like(gx)], -1))       # green up
        byte = lambda a: (np.clip(a, 0, 1) * 255 + .5).astype(np.uint8)  # noqa: E731
        return byte(co), byte(no * .5 + .5), byte(np.stack([ao, rough, metal], -1))


def soft(cell):
    return max(.0028, cell * .9)


# ---------------------------------------------------------------- put together
class Mesh:
    def __init__(self):
        self.V, self.F, self.UV, self.N, self.n = [], [], [], [], 0

    def add(self, V, F, uv, N=None):
        """`uv`: for every corner"""
        if N is None:
            N = np.zeros_like(V)
            x = np.cross(V[F[:, 2]] - V[F[:, 0]], V[F[:, 3]] - V[F[:, 1]])
            for i in range(4):
                np.add.at(N, F[:, i], x)
            N = unit(N)
        self.V.append(V), self.N.append(N), self.F.append(F + self.n), self.UV.append(uv)
        self.n += len(V)

    def done(self):
        return np.vstack(self.V), np.vstack(self.F), np.vstack(self.UV), np.vstack(self.N)


def tile(rect, a, b):
    """corner UVs of a small grid laid on a square of the sheet"""
    return np.stack([rect[0] + (rect[2] - rect[0]) * a, rect[1] + (rect[3] - rect[1]) * b], -1)


def grid(n, m):
    i = np.arange(n * m).reshape(n, m)
    return np.stack([i[:-1, :-1], i[1:, :-1], i[1:, 1:], i[:-1, 1:]], -1).reshape(-1, 4)


def build(cell=.003):
    body = Body()
    c = Cloth(body, cell)
    c.drape()
    c.measure()
    sheet = Sheet(c)
    # folds and sewn layers push the cloth out along its normal
    N = c.normals()
    q = np.zeros((2, c.rows + 1, c.cols + 1))
    for s in (0, 1):
        u, a, b = c.u[s], c.fi[s][:, None], c.bi[s][:, None]
        # above the fork: as on the leg below it, by columns
        col = np.arange(c.cols + 1)
        q[s] = np.where(col < c.out, (col - c.out) / c.out, (col - c.out) / (c.cols - c.out))
    disp = np.zeros_like(q)
    sewn = np.zeros_like(q)
    for s in (0, 1):
        disp[s] = folds(s, q[s], c.y[s]) * step(c.v[:, None], BAND + .012, BAND + .060) * step(c.v[-1] - c.v[:, None], .004, .020)
        v = np.broadcast_to(c.v[:, None], c.u[s].shape)
        w = Sewn(c, s, c.u[s], v, c.y[s], c.x[s])
        flat = 1 - .75 * (1 - step(w.patch, -.004, .012))
        disp[s] *= flat
        sewn[s] = w.height(soft(cell))
    total = np.zeros(len(c.V))
    many = np.zeros(len(c.V))
    for s in (0, 1):
        i = c.ids[s]
        ok = i >= 0
        np.add.at(total, i[ok], (disp + sewn)[s, :, :-1][ok])
        np.add.at(many, i[ok], 1)
    V = c.V + N * (total / many)[:, None]
    leg = c.row > c.top
    k = np.where(c.side == 0, 1, -1)
    V[leg, 0] = k[leg] * np.maximum(V[leg, 0] * k[leg], .0008)
    V[c.ids[0][c.rise], 0] = 0
    N = c.normals(V)
    out = Mesh()
    s, r, col = c.cells.T
    corner = lambda dr, dc: np.where((s == 0)[:, None], sheet.uv(0, c.u[s, r + dr, col + dc], c.v[r + dr]), sheet.uv(1, c.u[s, r + dr, col + dc], c.v[r + dr]))  # noqa: E731
    uv = np.stack([corner(0, 0), corner(1, 0), corner(1, 1), corner(0, 1)], 1)
    uv[s == 1] = uv[s == 1][:, ::-1]
    out.add(V, c.Q, uv, N)
    main = len(V)

    def turned(line, closed, up, row):
        """the edge folded in, so that the cloth has a thickness"""
        p, n = V[line], N[line]
        n = unit(n * (1, 0, 1))
        rows = [p, p + (0, .0007 * up, 0) - n * .0007, p - n * .0016]
        # inside it follows the cloth it is sewn to
        for deep in (.007, .015):
            q = row(max(int(round(deep / cell)), 1))
            rows.append(V[q] - N[q] * .0017)
        g = np.stack(rows)
        if closed:
            g = np.concatenate([g, g[:, :1]], 1)
        F = grid(*g.shape[:2])
        F = F[:, ::-1] if up > 0 else F
        i, j = np.unravel_index(F, g.shape[:2])
        rect = sheet.patch(1)
        out.add(g.reshape(-1, 3), F, tile(rect, j / g.shape[1], i / g.shape[0]))
        return g

    a, b = c.ids[0][0], c.ids[1][0]
    left, right = a[a >= 0], b[b >= 0]
    around = np.r_[left, right[::-1][1:-1]]                    # front middle, left, back middle, right
    def below(d):
        a, b = c.ids[0][d], c.ids[1][d]
        return np.r_[a[a >= 0], b[b >= 0][::-1][1:-1]]

    turned(around, True, 1, below)
    for s_ in (0, 1):
        line = c.ids[s_][-1]
        turned(line if s_ == 0 else line[::-1], True, -1, lambda d, s_=s_: c.ids[s_][-1 - d][::1 if s_ == 0 else -1])

    # loops, button, rivets: placed on the flat pattern, lifted off the finished cloth
    PG = [np.concatenate([V[c.ids[s_]], V[c.ids[s_]][:, :1]], 1) for s_ in (0, 1)]
    NG = [np.concatenate([N[c.ids[s_]], N[c.ids[s_]][:, :1]], 1) for s_ in (0, 1)]

    def on(s_, u, v):
        if np.ndim(u) == 0 and np.ndim(v) == 0:
            p, n = on(s_, [u], [v])
            return p[0], n[0]
        u, v = np.broadcast_arrays(np.asarray(u, float), np.asarray(v, float))
        row = np.interp(v, c.v, np.arange(c.rows + 1))
        r0 = np.clip(np.round(row).astype(int), 0, c.rows)
        a, b = c.i, c.outer[-1] + 1
        col = np.array([np.interp(x, c.u[s_][i, a:b], np.arange(a, b)) for x, i in zip(u.ravel(), r0.ravel())]).reshape(u.shape)
        pick = lambda g: np.stack([map_coordinates(g[s_][..., i], [row, col], order=1) for i in range(3)], -1)  # noqa: E731
        return pick(PG), unit(pick(NG))

    def loop(where):
        """a strip over the band, sewn down above and below; `where` gives side and u for an offset across"""
        m = 15 if cell < .006 else 7
        t = np.linspace(0, 1, m)
        v = -.0005 + .0500 * t
        lift = .0006 + .0026 * np.clip(np.sin(np.pi * np.clip((t - .06) / .88, 0, 1)), 0, 1) ** .45
        across = A([-.0056, -.0056, -.0046, 0, .0046, .0056, .0056])
        high = A([-.0010, .55, 1, 1.06, 1, .55, -.0010])
        g = np.zeros((m, len(across), 3))
        for i, (x, h) in enumerate(zip(across, high)):
            s_, u = where(x, np.maximum(v, 0))
            p, n = on(s_, u, np.maximum(v, 0))
            p = p + A([0, 1, 0]) * np.maximum(-v, 0)[:, None]
            g[:, i] = p + n * (lift * h if h > 0 else np.full(m, h))[:, None] if h > 0 else p + n * h
        # the ends closed
        F = grid(m, len(across))
        i, j = np.unravel_index(F, g.shape[:2])
        P = g.reshape(-1, 3)
        mid = (m // 2) * (len(across) - 1) + len(across) // 2            # a face on its top
        x = np.cross(P[F[mid, 2]] - P[F[mid, 0]], P[F[mid, 3]] - P[F[mid, 1]])
        s_, u = where(0., v)
        if x @ on(s_, u, np.maximum(v, 0))[1][m // 2] < 0:                # away from the cloth it is sewn on
            F, i, j = F[:, ::-1], i[:, ::-1], j[:, ::-1]
        out.add(P, F, tile(sheet.patch(2), ((across + .0056) / .0112)[j], i / (m - 1)))

    def stud(s_, u, v, r, high, rim=.0):
        """a round metal head"""
        m = 20 if cell < .006 else 8
        p, n = on(s_, u, v)
        t = unit(np.cross(A([0, 1., 0]), n))
        b = np.cross(n, t)
        w = np.linspace(0, 2 * np.pi, m, endpoint=False)
        prof = [(1.0, -.0006), (1.0, high * .55), (.90, high * .92), (.78, high * (.95 if rim else 1.0)), (.70, high * (1 - rim)), (.35, high * (1.03 - rim)), (.02, high * (1.05 - rim))]
        g = np.stack([p + n * h + (t * np.cos(w)[:, None] + b * np.sin(w)[:, None]) * r * k_ for k_, h in prof])
        g = np.concatenate([g, g[:, :1]], 1)
        F = grid(*g.shape[:2])
        x = np.cross(g.reshape(-1, 3)[F[3 * m, 2]] - g.reshape(-1, 3)[F[3 * m, 0]], g.reshape(-1, 3)[F[3 * m, 3]] - g.reshape(-1, 3)[F[3 * m, 1]])
        F = F if x @ n > 0 else F[:, ::-1]
        i, j = np.unravel_index(F, g.shape[:2])
        out.add(g.reshape(-1, 3), F, tile(sheet.patch(0), j / m, i / len(prof)))

    top = 2
    cf = c.cf[:, top]
    for s_ in (0, 1):
        loop(lambda x, v, s_=s_: (s_, np.interp(v, c.v, c.cf[s_]) + .062 + x))
        loop(lambda x, v, s_=s_: (s_, np.interp(v, c.v, c.cb[s_]) - .118 + x))
    loop(lambda x, v: (0, np.interp(v, c.v, c.cb[0]) - x) if x >= 0 else (1, np.interp(v, c.v, c.cb[1]) + x))
    # in the middle both halves share the line
    stud(0, cf[0] + .0005, .0185, .0085, .0042, .28)
    for s_ in (0, 1):
        stud(s_, -.0905, BAND + .0065, .0042, .0020)
        stud(s_, -.0070, BAND + .0705, .0042, .0020)
        # at both upper corners of the back pocket
        u, v = np.meshgrid(np.linspace(.02, c.cb[s_, c.top], 300), np.linspace(BAND + .02, BAND + .10, 200))
        row = np.interp(v, c.v, np.arange(c.rows + 1))
        col = np.empty_like(u)
        for i in range(len(v)):
            k_ = min(int(round(row[i, 0])), c.rows)
            col[i] = np.interp(u[i], c.u[s_][k_, c.i:c.outer[-1] + 1], np.arange(c.i, c.outer[-1] + 1))
        x, y = Sewn(c, s_, u, v, *(map_coordinates(a[s_], [row, col], order=1) for a in (c.y, c.x))).patch_xy
        for side in (-1, 1):
            i = np.argmin((x - side * .0520) ** 2 + (y - .0055) ** 2)
            stud(s_, u.flat[i], v.flat[i], .0036, .0017)
    V, F, UV, N = out.done()
    # every point moves with the skin under it
    d, i = body.tree.query(V, 8, workers=4)
    for s_ in (0, 1):
        on = np.nonzero((c.row > c.top) & (c.side == s_))[0]
        d[on], j = body.halves[s_].query(V[on], 8, workers=4)
        i[on] = body.half[s_][j]
    w = 1 / (d + .002) ** 2
    W = (body.W[body.skin][i] * (w / w.sum(1, keepdims=True))[..., None]).sum(1)
    X = W[:main]
    for _ in range(int(8 * (.003 / cell)) + 2):
        X = .5 * X + .5 * (c.near @ X)
    # over the seat and the fork cloth gives way more evenly than skin does, which jumps there from one leg to the other
    y = V[:main, 1]
    wide = (step(y, .670, .730) * step(-y, -.935, -.880))[:, None] * .5
    for _ in range(int(150 * (.003 / cell) ** 2) + 4):
        X = X + wide * (c.near @ X - X)
    W[:main] = X
    j = cKDTree(V[:main]).query(V[main:])[1]
    W[main:] = X[j]
    return body, c, sheet, disp, (V, F, UV, N, W, main)


def whole(W):
    """four bones to a point, 255ths that add up exactly"""
    W = W * W / (W + .02)
    W = np.maximum(W - np.maximum(.002, np.sort(W, axis=1)[:, -5:-4]), 0)
    raw = W / W.sum(1, keepdims=True) * 255
    o = np.floor(raw)
    rest = (255 - o.sum(1)).round().astype(int)
    rank = np.argsort(np.argsort(-(raw - o), axis=1), axis=1)
    return (o + (rank < rest[:, None])).astype(int)


def lod(V, F, UV, N, W, names, texture):
    L = mlod.Lod(1)
    L.points = (V * (1, 1, -1)).astype(np.float32)
    L.pt_flags = np.zeros(len(V), np.uint32)
    L.normals = (N * (-1, -1, 1)).astype(np.float32)
    n = len(F)
    L.face_nv = np.full(n, 4, np.uint8)
    L.face_pt = L.face_nrm = F.astype(np.int32)
    L.face_uv = UV.astype(np.float32)
    L.face_flags = np.zeros(n, np.uint32)
    L.face_tex, L.face_mat = np.zeros(n, np.int32), np.zeros(n, np.int32)
    L.textures, L.materials = [texture], [""]
    main = W[F].sum(1).argmax(1)
    for i, b in enumerate(names):
        if not W[:, i].any():
            continue
        s = mlod.Selection.empty(b, len(V), n)
        s.pt[:] = A([mlod.byte_from_weight(k / 255) if k else 0 for k in range(256)], np.uint8)[W[:, i]]
        s.face[main == i] = 1
        L.taggs.append((b, s))
    return L


def save(path, body, c, sheet, disp, parts, maps=True):
    from PIL import Image
    V, F, UV, N, W, _ = parts
    here, stem = os.path.dirname(os.path.abspath(path)), "jeans"
    names = {k: f"textures/{stem}_{k}.png" for k in ("color", "normal", "orm")}
    if maps:
        os.makedirs(here + "/textures", exist_ok=True)
        for (k, f), im in zip(names.items(), sheet.paint(disp)):
            Image.fromarray(im).save(os.path.join(here, f))
    W = whole(W)
    L = lod(V, F, UV, N, W, body.names, names["color"])
    used = {n for n, on in zip(body.names, W.any(0)) if on}
    meta = body.model.meta
    lods = [L] + [x for x in body.model.lods if abs(x.res - 1e15) < 1e10]
    m = e3m.from_lods(lods, "jeans", meta={
        "asset": {"name": "jeans", "title": "Džíny", "generator": "P3DITOR tools/make_jeans.py"},
        "bones": meta["bones"], "motions": [x for x in meta["motions"] if x["bone"] in used], "wear": {"slot": "legs"}})
    m.meta["materials"][0].update(name="denim", maps=names, roughness=.85, metallic=0.0)
    return e3m.write(path, m)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    parts = build(float(sys.argv[2]) / 1000 if len(sys.argv) > 2 else .003)
    V, F = parts[-1][:2]
    print("points", len(V), "triangles", 2 * len(F), "low", V.min(0).round(3), "high", V.max(0).round(3))
    print(save(out, *parts))
