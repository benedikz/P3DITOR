"""A plain T-shirt for the figure in models/mannequin.e3m, cut on the figure with its arms held out, let fall by its own
weight, then brought to the resting pose. It knows of no trousers: over whatever is worn under it `e3m.over` moves it out.

    python3 tools/make_shirt.py [out.e3m]

Front, back, two sleeves and a collar, all grids sewn along their edges. Every fourth thread of them is the light net that a game
moves as cloth (block CLTH of the format). E3M space: +X left, +Y up, +Z forward, metres.
"""
import os
import sys

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, HERE + "/tools"]
import make_jeans as J  # noqa: E402
from make_jeans import A, even, ring, step, unit  # noqa: E402
from p3dlib import e3m  # noqa: E402

OUT = HERE + "/models/shirt.e3m"
NET = 4                                # every so many threads one of the net
WIDE, DOWN, UP, SHOULDER, SLEEVE, COLLAR = 80, 60, 32, 16, 28, 4      # threads: across half the trunk, hem to pit, pit to shoulder ...
HEM, LONG = .880, .165                 # height of the hem, length of a sleeve
RAISED = 42                            # degrees the arms are held out while it is cut
OFF = .0028                            # off the skin
WEIGHT = .16                           # kg/m2


def turn(axis, degrees):
    x, y, z = axis
    a = np.radians(degrees)
    K = A([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


class Figure:
    """the figure with its arms out"""

    def __init__(self):
        self.body = b = J.Body()
        self.names = b.names
        at = {x["name"]: A(x["at"]) for x in b.model.meta["bones"]}
        parent = {x["name"]: x.get("parent") for x in b.model.meta["bones"]}
        self.R, self.T = np.tile(np.eye(3), (len(b.names), 1, 1)), np.zeros((len(b.names), 3))
        for i, n in enumerate(b.names):
            up = n
            while up and not up.startswith("arm_"):
                up = parent[up]
            if up:
                R = turn((0, 0, 1), RAISED * (1 if up.endswith("_l") else -1))
                self.R[i], self.T[i] = R, at[up] - R @ at[up]
        self.joint = {n: self.R[b.names.index(n)] @ at[n] + self.T[b.names.index(n)] for n in at}
        self.V = self.pose(b.V, b.W)
        q = b.F
        n = np.zeros_like(self.V)
        x = np.cross(self.V[q[:, 2]] - self.V[q[:, 0]], self.V[q[:, 3]] - self.V[q[:, 1]])
        for i in range(4):
            np.add.at(n, q[:, i], x)
        self.N = unit(n)
        self.arm = b.W[:, [n.split("_")[0].rstrip("123") in ("arm", "forearm", "hand", "thumb", "index", "middle", "ring", "little") for n in b.names]].sum(1)
        self.upper = (self.V[:, 1] > .78) & (self.V[:, 1] < 1.50)
        self.P, self.PN = self.V[self.upper], self.N[self.upper]
        self.tree = cKDTree(self.P)

    def matrices(self, W):
        return np.einsum("ij,jkl->ikl", W, self.R), W @ self.T

    def pose(self, V, W):
        R, T = self.matrices(W)
        return np.einsum("ikl,il->ik", R, V) + T

    def back(self, V, W):
        R, T = self.matrices(W)
        return np.linalg.solve(R, (V - T)[..., None])[..., 0]

    def above(self, p):
        d, i = self.tree.query(p, 5, workers=4)
        w = 1 / (d + .001) ** 2
        w /= w.sum(1, keepdims=True)
        n = unit((self.PN[i] * w[..., None]).sum(1))
        return (((p[:, None] - self.P[i]) * self.PN[i]).sum(2) * w).sum(1), n

    def section(self, at, normal, keep, half=.0035):
        d = (self.V - at) @ normal
        return self.V[(np.abs(d) < half) & keep]


class Shirt:
    """grids of point numbers: front, back, left and right sleeve, collar. Seen from outside columns run to the right"""

    def __init__(self, fig):
        self.fig = fig
        top = DOWN + UP
        n = 0
        front = np.arange((top + 1) * (WIDE + 1)).reshape(top + 1, WIDE + 1)
        n = front.size
        back = np.full_like(front, -1)
        same = np.zeros(back.shape, bool)
        same[:DOWN + 1, [0, WIDE]] = True                                            # side seams
        same[top, :SHOULDER + 1] = same[top, WIDE - SHOULDER:] = True                 # shoulders
        back[same] = front[:, ::-1][same]
        back[~same] = n + np.arange((~same).sum())
        n += (~same).sum()
        self.front, self.back = front, back

        def tube(loop, rows):
            nonlocal n
            g = np.zeros((rows + 1, len(loop) + 1), int)
            g[0, :-1] = loop
            g[1:, :-1] = n + np.arange(rows * len(loop)).reshape(rows, -1)
            n += rows * len(loop)
            g[:, -1] = g[:, 0]
            return g
        up = np.arange(DOWN, top + 1)
        self.left = tube(np.r_[front[up, WIDE], back[up[::-1][1:-1], 0]], SLEEVE)      # from the pit over the front to the shoulder and down behind
        self.right = tube(np.r_[back[up, WIDE], front[up[::-1][1:-1], 0]], SLEEVE)     # over the back first, to go the same way round
        self.collar = tube(np.r_[front[top, SHOULDER:WIDE - SHOULDER], back[top, SHOULDER:WIDE - SHOULDER]], COLLAR)
        self.pieces = [self.front, self.back, self.left, self.right, self.collar]
        self.n = n
        self.lay()
        q, self.cell = [], []
        for k, g in enumerate(self.pieces):
            f = np.stack([g[:-1, :-1], g[:-1, 1:], g[1:, 1:], g[1:, :-1]], -1)
            r, c = np.meshgrid(np.arange(f.shape[0]), np.arange(f.shape[1]), indexing="ij")
            p = self.V[f.reshape(-1, 4)]
            m = np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1])
            h, out = fig.above(p.mean(1))
            flip = (m * out).sum() < 0
            f = f.reshape(-1, 4)
            corners = np.stack([np.stack([r + a, c + b], -1).reshape(-1, 2) for a, b in ((0, 0), (0, 1), (1, 1), (1, 0))], 1)
            q.append(f[:, ::-1] if flip else f)
            self.cell.append((k, corners[:, ::-1] if flip else corners))
        self.Q = np.vstack(q)
        self.near = around(self.Q, n)

    def lay(self):
        fig = self.fig
        V = np.zeros((self.n, 3))
        inner = fig.arm < .5
        top = DOWN + UP
        s = (fig.N[:, 1] < -.5) & (np.abs(fig.V[:, 2] + .035) < .025) & (fig.V[:, 0] > .11) & (fig.V[:, 0] < .24) & (fig.V[:, 1] > 1.12) & (fig.V[:, 1] < 1.37)
        self.pit = pit = fig.V[s][fig.V[s][:, 1].argmax()] - (0, .030, 0)
        tip = fig.V[(np.abs(fig.V[:, 0] - .158) < .004) & (fig.V[:, 1] > 1.2)]
        tip = tip[tip[:, 1].argmax()]
        print("pit", pit.round(3), "shoulder", tip.round(3))
        # the trunk: as wide as chest and hips, only a little drawn in between
        ys = np.linspace(HEM, pit[1], DOWN + 1)
        P = fig.V[inner]
        rows = []
        for y in ys:
            p = P[np.abs(P[:, 1] - y) < .004][:, [0, 2]]
            p = np.vstack([p, p * (-1, 1)])
            mid = A([0, (p[:, 1].min() + p[:, 1].max()) / 2])
            f = even(ring(p, np.linspace(np.pi, 0, 300), mid), WIDE)
            b = even(ring(p, np.linspace(0, -np.pi, 300), mid), WIDE)
            rows.append((f, b))
        for g, k in ((self.front, 0), (self.back, 1)):
            t = np.stack([r[k] for r in rows])                                       # row, column, xz
            wide = np.maximum.accumulate(np.abs(t[..., 0]), 0)[::1]
            t[..., 0] = np.sign(t[..., 0]) * (.45 * np.abs(t[..., 0]) + .55 * np.minimum(wide, np.maximum.accumulate(np.abs(t[::-1, :, 0]), 0)[::-1]))
            V[g[:DOWN + 1]] = np.stack([t[..., 0], np.broadcast_to(ys[:, None], t.shape[:2]), t[..., 1]], -1)
        # the armhole: a slanting cut from the shoulder to the pit
        down = unit(pit - tip)
        down = unit(down * (1, 1, 0))
        cut = A([down[1], -down[0], 0])
        s = fig.V[(np.abs((fig.V - tip) @ cut) < .004) & (fig.V[:, 0] > .08) & (fig.V[:, 1] > pit[1] - .01) & (fig.V[:, 1] < 1.45)]
        a = (s - tip) @ down
        pts = np.stack([a, s[:, 2]], -1)
        mid = A([(pts[:, 0].min() + pts[:, 0].max()) / 2, (pts[:, 1].min() + pts[:, 1].max()) / 2])
        hole = [even(ring(pts, np.linspace(0, e, 200), mid), UP) for e in (np.pi, -np.pi)]        # pit over the front, over the back, to the shoulder
        for g, h, cols in ((self.front, hole[0], (WIDE, 0)), (self.back, hole[1], (0, WIDE))):
            p = tip * (1, 1, 0) + h[:, :1] * down + np.stack([0 * h[:, 0], 0 * h[:, 0], h[:, 1]], -1)
            # its lowest point lies on the side of the trunk, not deep in the pit: there the cloth would fold over itself
            p = p + (V[g[DOWN, cols[0]]] - p[0]) * np.clip(1 - np.linspace(0, 1, UP + 1) / .55, 0, 1)[:, None] ** 1.5
            for c, sign in zip(cols, (1, -1)):
                V[g[DOWN:, c]] = p * (sign, 1, 1)
        # shoulders and neckline
        neck = A([.080, 1.402, -.045])
        a = np.linspace(0, np.pi, 200)
        for g, deep, y in ((self.front, .034, 1.358), (self.back, -.088, 1.398)):
            line = np.stack([-neck[0] * np.cos(a), neck[1] + (y - neck[1]) * np.sin(a) ** 1.1, neck[2] + (deep - neck[2]) * np.sin(a) ** .8], -1)
            line = even(line, WIDE - 2 * SHOULDER)
            line = line if g is self.front else line * (-1, 1, 1)
            V[g[top, SHOULDER:WIDE - SHOULDER + 1]] = line
            for cols in (np.arange(SHOULDER + 1), WIDE - np.arange(SHOULDER + 1)):
                p, q = V[g[top, cols[0]]], V[g[top, cols[-1]]]
                V[g[top, cols]] = p + (q - p) * np.linspace(0, 1, SHOULDER + 1)[:, None]
            # in between a patch spanned by its four edges
            u, v = np.linspace(0, 1, WIDE + 1)[None, :, None], np.linspace(0, 1, UP + 1)[:, None, None]
            E = V[g[DOWN:]]
            V[g[DOWN:]] = ((1 - v) * E[:1] + v * E[-1:] + (1 - u) * E[:, :1] + u * E[:, -1:]
                           - (1 - u) * (1 - v) * E[0, 0] - u * (1 - v) * E[0, -1] - (1 - u) * v * E[-1, 0] - u * v * E[-1, -1])
        # sleeves
        self.axis = {}
        for g, side in ((self.left, "l"), (self.right, "r")):
            j, e = fig.joint["arm_" + side], fig.joint["forearm_" + side]
            d = unit(e - j)
            self.axis[side] = (j, d)
            end = j + d * LONG
            s = fig.section(end, d, (fig.arm > .5) & (fig.V[:, 0] * j[0] > 0))
            mid = s.mean(0)
            first = V[g[0, :-1]]
            r = first - j
            r = unit(r - (r @ d)[:, None] * d)
            wide = np.linalg.norm(s - mid, axis=1).max() + .016
            for k in range(1, SLEEVE + 1):
                t = k / SLEEVE
                V[g[k, :-1]] = first * (1 - t) + (mid + r * wide) * t
        # the collar follows the neck inwards
        first = V[self.collar[0, :-1]]
        for k in range(1, COLLAR + 1):
            t = k / COLLAR
            V[self.collar[k, :-1]] = first * (1 - .10 * t, 1, 1 - .10 * t) + (0, .014 * t, -.0045 * t)
        self.V = V

    def fit(self, rounds=110):
        """drawn over the figure like a skin with some room: what the pieces are cut to"""
        V, fig = self.V, self.fig
        top = DOWN + UP
        hem = np.unique(np.r_[self.front[0], self.back[0]])
        neck = np.unique(self.collar)
        ends = [(self.left[-1, :-1], "l"), (self.right[-1, :-1], "r")]
        hold = np.unique(np.r_[self.front[top], self.back[top], self.left[0], self.right[0]])
        room = np.full(self.n, .007)
        for g in (self.left, self.right):
            room[g] = .007 + .007 * np.linspace(0, 1, SLEEVE + 1)[:, None]
        room[np.unique(np.r_[self.front[:DOWN].ravel(), self.back[:DOWN].ravel()])] = .009
        room[self.collar] = .0035
        # over the chest it is drawn on for longer, until it bridges what lies between
        chest = np.zeros(self.n)
        chest[self.front] = step(np.arange(top + 1), DOWN * .50, DOWN * .72)[:, None]
        for r in range(rounds * 4):
            W = V + .6 * (self.near @ V - V) * (1 if r < rounds else chest[:, None])
            W[hold] = V[hold] + .12 * (W[hold] - V[hold]) * (r < rounds * .7)
            W[hem, 1] = HEM
            W[neck] = V[neck]
            for line, side in ends:
                j, d = self.axis[side]
                p = V[line]
                p = p + .5 * ((np.roll(p, 1, 0) + np.roll(p, -1, 0)) / 2 - p)
                W[line] = p + np.outer(LONG - (p - j) @ d, d)
            if r % 3 == 2 or r > rounds - 4:
                h, n = fig.above(W)
                W += n * np.maximum(room - h, 0)[:, None]
            V = W
            if r > rounds and r % 40 == 0 or r == rounds * 4 - 1:
                V = self.spread(V)
                h, n = fig.above(V)
                V = V + n * np.maximum(room - h, 0)[:, None]
        self.V = V

    def spread(self, V):
        """threads at even steps again: over the round of the shoulder they slide together"""
        V = V.copy()
        for g in (self.front, self.back):
            for c in (np.arange(SHOULDER + 1), np.arange(WIDE - SHOULDER, WIDE + 1)):
                V[g[-1, c]] = even(V[g[-1, c]], SHOULDER)
            P = V[g]
            Q = P.copy()
            for k in range(1, WIDE):
                Q[DOWN:, k] = even(P[DOWN:, k], UP)
            for r in range(DOWN // 2, DOWN + UP):
                Q[r] = P[r] + step(r, DOWN * .5, DOWN * .8) * (even(Q[r], WIDE) - P[r])
            V[g] = Q
        return V

    def threads(self, step_=1):
        """pairs and their kind: 0 along, 1 slanting, 2 two apart, against bending"""
        out = []
        for g in self.pieces:
            g = g[::step_, ::step_]
            closed = (g[:, 0] == g[:, -1]).all()
            out += [(g[:, :-1], g[:, 1:], 0), (g[:-1], g[1:], 0), (g[:-1, :-1], g[1:, 1:], 1), (g[1:, :-1], g[:-1, 1:], 1), (g[:-2], g[2:], 2), (g[:, :-2], g[:, 2:], 2)]
            if closed:
                out.append((g[:, -2], g[:, 1], 2))
        # over the seams too
        f, b = self.front[::step_, ::step_], self.back[::step_, ::step_]
        d = DOWN // step_
        out += [(f[:d + 1, -2], b[:d + 1, 1], 2), (f[:d + 1, 1], b[:d + 1, -2], 2)]
        for k in (np.arange(SHOULDER // step_ + 1), np.arange((WIDE - SHOULDER) // step_, WIDE // step_ + 1)):
            out.append((f[-2, k], b[-2, ::-1][k], 2))
        a = np.concatenate([np.stack([x.ravel(), y.ravel(), np.full(x.size, k)], -1) for x, y, k in out])
        a = a[a[:, 0] != a[:, 1]]
        a[:, :2] = np.sort(a[:, :2], 1)
        _, i = np.unique(a[:, 0] * self.n + a[:, 1], return_index=True)
        return a[i]

    def fall(self, seconds=1.6):
        """let go: its own weight makes the folds. First only the coarse threads, then all"""
        rest = self.V.copy()
        # cut wider than the figure, so there is something to fold
        for st, time in ((2, seconds), (1, .30)):
            on = np.unique(np.concatenate([g[::st, ::st].ravel() for g in self.pieces]))
            t = self.threads(st)
            L = np.linalg.norm(rest[t[:, 0]] - rest[t[:, 1]], axis=1)
            trunk = np.zeros(self.n)
            trunk[self.front[:DOWN]] = trunk[self.back[:DOWN]] = step(-np.arange(DOWN), -DOWN, -DOWN * .6)[:, None]
            d = np.abs(rest[t[:, 0]] - rest[t[:, 1]])
            flat = 1 - d[:, 1] / np.maximum(np.linalg.norm(d, axis=1), 1e-9)
            L *= 1 + (.064 * trunk[t[:, 0]] + .003) * flat
            V = self.drop(self.V, on, t, L, time)
            if st == 2:
                move = np.zeros_like(V)
                move[on] = (V - self.V)[on]
                self.V = self.V + self.between(move)
                V = self.V
            self.V = V

    def between(self, x):
        """values at every other thread, filled in for the rest"""
        out = np.zeros_like(x)
        for g in self.pieces:
            a = x[g[::2, ::2]]
            b = np.zeros((g.shape[0], a.shape[1], 3))
            b[::2] = a
            b[1::2] = (a[:-1] + a[1:]) / 2
            c = np.zeros((*g.shape, 3))
            c[:, ::2] = b
            c[:, 1::2] = (b[:, :-1] + b[:, 1:]) / 2
            out[g] = c
        return out

    def drop(self, V, on, t, L, time, h=1 / 240, passes=26):
        fig = self.fig
        V = V.copy()
        a, b = t[:, 0], t[:, 1]
        stiff = A([1, .35, .035])[t[:, 2]]
        many = np.maximum(np.bincount(a, stiff > .1, self.n) + np.bincount(b, stiff > .1, self.n), 1)
        v = np.zeros_like(V)
        rng = np.random.default_rng(4)
        V[on] += rng.normal(size=(len(on), 3)) * .0004
        for k in range(int(time / h)):
            old = V.copy()
            v = (v + A([0, -1.1, 0]) * h) * .985                                     # so little that no thread stretches; the folds are the same
            V[on] += v[on] * h
            for p in range(passes):
                d = V[b] - V[a]
                l = np.linalg.norm(d, axis=1)
                f = (d * ((l - L) / np.maximum(l, 1e-9) * .5 * stiff)[:, None])
                m = np.stack([np.bincount(a, f[:, i], self.n) - np.bincount(b, f[:, i], self.n) for i in range(3)], -1)
                V += m * (1.9 / many)[:, None]
            up, n = fig.above(V[on])
            push = np.maximum(OFF - up, 0)
            q = V[on] + n * push[:, None]
            # cotton does not slide
            slid = q - old[on]
            slid -= (slid * n).sum(1, keepdims=True) * n
            q -= slid * np.where(push > 0, .55, 0)[:, None]
            V[on] = q
            v = np.clip((V - old) / h, -1.5, 1.5)
        return V

    def normals(self, V):
        n = np.zeros_like(V)
        q = self.Q
        x = np.cross(V[q[:, 2]] - V[q[:, 0]], V[q[:, 3]] - V[q[:, 1]])
        for i in range(4):
            np.add.at(n, q[:, i], x)
        return unit(n)

    def weights(self):
        """every point moves with the skin under it, evened out"""
        fig = self.fig
        on = np.nonzero(fig.upper)[0]
        part = np.zeros(self.n, int)
        arm = fig.arm[on] > .5
        d, i = cKDTree(fig.V[on]).query(self.V, 8, workers=4)
        body = np.unique(np.r_[self.front.ravel(), self.back.ravel()])
        part[body] = 1
        trunk = on[~arm]
        d2, i2 = cKDTree(fig.V[trunk]).query(self.V[body], 8, workers=4)
        i = on[i]
        low = self.V[body, 1] < self.pit[1] - .02                                    # the trunk never moves with a hand beside it
        d[body[low]], i[body[low]] = d2[low], trunk[i2[low]]
        w = 1 / (d + .004) ** 2
        W = (fig.body.W[i] * (w / w.sum(1, keepdims=True))[..., None]).sum(1)
        # a sleeve goes with the arm soon after its seam, all the way round: the skin of the pit would hold its lower side back
        for g, side in ((self.left, "l"), (self.right, "r")):
            arm = np.zeros(len(self.fig.names))
            arm[self.fig.names.index("arm_" + side)] = 1
            chest = np.zeros(len(self.fig.names))
            chest[self.fig.names.index("chest")] = 1
            pit = (.5 + .5 * np.cos(np.linspace(0, 2 * np.pi, g.shape[1])))[:, None] ** 2             # only at its lower side, elsewhere the skin is right
            ring_ = W[g[0]] * (1 - .65 * pit) + .65 * pit * (.30 * arm + .70 * chest)
            t = step(np.arange(SLEEVE + 1), 0, SLEEVE * .50)[:, None, None]
            W[g] = W[g] * (1 - pit) + pit * (ring_ * (1 - t) + (.15 * W[g] + .85 * arm) * t)
        for _ in range(24):
            W = .5 * W + .5 * (self.near @ W)
        return W


def around(Q, n):
    e = np.vstack([Q[:, [i, (i + 1) % 4]] for i in range(4)])
    e = np.unique(np.sort(e, 1), axis=0)
    m = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr()
    return diags(1 / np.asarray(m.sum(1)).ravel()) @ m


# ---------------------------------------------------------------- the flat pieces and their picture
SIZE = 2048


def lie(flat, p, rounds=700):
    """a piece laid flat without stretching: every thread as long as on the figure"""
    n = p[..., 0].size
    i = np.arange(n).reshape(p.shape[:2])
    a = np.concatenate([x.ravel() for x in (i[:, :-1], i[:-1], i[:-1, :-1], i[1:, :-1])])
    b = np.concatenate([x.ravel() for x in (i[:, 1:], i[1:], i[1:, 1:], i[:-1, 1:])])
    P, X = p.reshape(-1, 3), flat.reshape(-1, 2).copy()
    L = np.linalg.norm(P[a] - P[b], axis=1)
    many = np.bincount(a, minlength=n) + np.bincount(b, minlength=n)
    for _ in range(rounds):
        d = X[b] - X[a]
        l = np.linalg.norm(d, axis=1)
        f = d * ((l - L) / np.maximum(l, 1e-9))[:, None]
        X += np.stack([np.bincount(a, f[:, k], n) - np.bincount(b, f[:, k], n) for k in (0, 1)], -1) * (.9 / many)[:, None]
    X = X.reshape(flat.shape)
    c = X[:, WIDE // 2]                                   # its middle upright
    t = c[0] - c[-1]
    k = np.arctan2(t[0], t[1])
    X = X @ A([[np.cos(k), np.sin(k)], [-np.sin(k), np.cos(k)]])
    return X[..., 0], X[..., 1]


class Flat:
    """where every corner of every piece lies on the sheet, in metres, and how far it is from what is sewn"""

    def __init__(self, s, cut):
        self.s, self.at = s, []
        long = lambda p, ax: np.concatenate([np.zeros_like(np.take(p[..., 0], [0], ax)), np.cumsum(np.linalg.norm(np.diff(p, axis=ax), axis=-1), ax)], ax)  # noqa: E731
        gap = .012
        x = y = 0
        self.info = []
        for k, g in enumerate(s.pieces):
            p = cut[g]
            u, v = long(p, 1), long(p, 0)
            info = dict(u=u, v=v, wide=u[:, -1:] - u, high=v[-1:] - v)
            u = u - u.mean(1, keepdims=True)
            if k in (0, 1, 4):                               # rows of these run upwards, a picture downwards
                v = v.max() - v
            if k < 2:
                u, v = lie(np.stack([u, v], -1), p)
            if k == 4:
                v = np.broadcast_to(np.linspace(v.max(), 0, len(g))[:, None], v.shape)
            u, v = u - u.min(), v - v.min()
            if k == 2:
                x, y = 0, self.low + gap
            if k == 4:
                x, y = 0, self.low + gap
            self.at.append(np.stack([u + x + .008, v + y + .008], -1))
            x += u.max() + gap
            self.low = max(getattr(self, "low", 0), y + v.max())
            self.info.append(info)
        self.plain = A([.62, self.low - .025 + .008, .72, self.low + .008])            # a bit of plain cloth for all insides
        self.scale = max(max(a[..., 0].max() for a in self.at) + .01, self.low + .03) / SIZE

    def uv(self, k, r, c):
        return self.at[k][r, c] / self.scale / SIZE

    def paint(self):
        from scipy.interpolate import LinearNDInterpolator
        from scipy.ndimage import map_coordinates
        n = SIZE
        H, sew, dark, rib = (np.zeros((n, n)) for _ in range(4))
        fine = J.noise((n, n), .8, 1)
        crumple = J.noise((n, n), (14, 6), 2) * .00006 + J.noise((n, n), (5, 11), 3) * .00004
        for k, (at, i) in enumerate(zip(self.at, self.info)):
            px = at / self.scale
            lo, hi = np.floor(px.min((0, 1))).astype(int) - 8, np.ceil(px.max((0, 1))).astype(int) + 8
            lo = np.maximum(lo, 0)
            yy, xx = np.mgrid[lo[1]:min(hi[1], n), lo[0]:min(hi[0], n)]
            r, c = np.meshgrid(np.arange(at.shape[0]), np.arange(at.shape[1]), indexing="ij")
            rc = LinearNDInterpolator(px.reshape(-1, 2), np.stack([r.ravel(), c.ravel()], -1).astype(float))(xx + .5, yy + .5)
            m = ~np.isnan(rc[..., 0])
            ij = rc[m].T
            g = lambda a: map_coordinates(a, ij, order=1, mode="nearest")  # noqa: E731
            u, v, wide, high = g(i["u"]), g(i["v"]), g(i["wide"]), g(i["high"])
            h, th, dk = np.zeros_like(u), np.zeros_like(u), np.zeros_like(u)

            def seam(d, on=1.):
                e = np.exp(-(d / .0011) ** 2) * on
                h[:] -= .0007 * e
                dk[:] = np.maximum(dk, .55 * e)

            def stitch(d, along, on=1.):
                t = (along / .0030) % 1
                b = np.clip(1.2 - np.abs(d) / .0005, 0, 1) * np.clip(np.minimum(t, .8 - t) / .1, 0, 1) * on
                e = np.exp(-(d / .0014) ** 2) * on
                h[:] += .00035 * b - .00030 * e
                th[:] = np.maximum(th, b)
                dk[:] = np.maximum(dk, .22 * e)
            row, col = ij
            if k < 2:
                stitch(v - .020, u), stitch(v - .0255, u)
                h += .0003 * (1 - step(v, .0262, .0272))
                up = row > DOWN
                seam(np.minimum(u, wide))
                stitch(np.minimum(u, wide) - .0030, v, up * 1.)
                neck = (col >= SHOULDER) & (col <= WIDE - SHOULDER)
                seam(high)
                stitch(high - .0032, u)
                h += 0 * neck
            elif k < 4:
                seam(v), seam(np.minimum(u, wide), .8 * (v > 0))
                stitch(high - .020, u), stitch(high - .0255, u)
                h += .0003 * (1 - step(high, .0262, .0272))
            else:
                h += .00022 * np.sin(u * 2 * np.pi / .0021)
                seam(v)
                rib[yy[m], xx[m]] = 1
            H[yy[m], xx[m]], sew[yy[m], xx[m]], dark[yy[m], xx[m]] = h, th, dk
        yy, xx = np.mgrid[0:n, 0:n]
        knit = np.sin(xx * 2 * np.pi / 3.1) * (1 - rib)
        full = H + crumple * (1 - rib) + .000018 * knit + .000012 * fine
        gy, gx = np.gradient(full, self.scale)
        no = unit(np.stack([-gx, gy, np.ones_like(gx)], -1))
        tone = .80 + .010 * J.noise((n, n), 30, 5) + .012 * knit + .014 * fine + .05 * sew - .22 * dark
        co = np.clip(tone, 0, 1)[..., None] * A([1.0, .992, .972])
        byte = lambda a: (np.clip(a, 0, 1) * 255 + .5).astype(np.uint8)  # noqa: E731
        return byte(co), byte(no * .5 + .5), byte(np.stack([1 - .4 * dark, np.full((n, n), .88), np.zeros((n, n))], -1))


# ---------------------------------------------------------------- put together
def clear(s, V, W):
    """in the resting pose: off the skin again, sleeves off the arm and the trunk off the trunk"""
    b = s.fig.body
    N = unit(np.einsum("ikl,il->ik", np.linalg.inv(s.fig.matrices(b.W)[0]), s.fig.N))
    trunk, arm = s.fig.upper & (s.fig.arm < .4), s.fig.upper & (s.fig.arm > .25) & (b.V[:, 1] > 1.05)
    sets = [(b.V[trunk], N[trunk]), (b.V[arm], N[arm])]
    trees = [cKDTree(p) for p, _ in sets]
    of = np.zeros(s.n, int)
    of[np.unique(np.r_[s.left[2:].ravel(), s.right[2:].ravel()])] = 1
    for _ in range(10):
        push = np.zeros_like(V)
        for k in (0, 1):
            i = np.nonzero(of == k)[0]
            d, j = trees[k].query(V[i], 5, workers=4)
            w = 1 / (d + .001) ** 2
            w /= w.sum(1, keepdims=True)
            P, M = sets[k]
            n = unit((M[j] * w[..., None]).sum(1))
            h = (((V[i][:, None] - P[j]) * M[j]).sum(2) * w).sum(1)
            push[i] = n * (np.maximum(OFF - h, 0) * (h > -.05))[:, None]
        V = V + push + .25 * (s.near @ push)
    height = np.zeros(s.n)
    for k in (0, 1):
        i = np.nonzero(of == k)[0]
        d, j = trees[k].query(V[i], workers=4)
        height[i] = ((V[i] - sets[k][0][j]) * sets[k][1][j]).sum(1)
    return V, height


def build(quick=False):
    fig = Figure()
    s = Shirt(fig)
    s.fit()
    cut = s.V.copy()
    s.fall(*(.5,) if quick else ())
    # evened out, most of all along the seams of the shoulders
    seam = np.zeros(s.n)
    seam[np.unique(np.r_[s.left[0], s.right[0], s.front[-1, :SHOULDER + 1], s.front[-1, -SHOULDER - 1:]])] = 1
    for _ in range(6):
        seam = np.maximum(seam, .85 * (s.near @ seam))
    for k in range(14):
        s.V = s.V + (.4 * (s.near @ s.V - s.V)) * (1 if k < 3 else np.clip(seam * 2, 0, 1)[:, None])
    s.out = s.V.copy()
    W = J.whole(s.weights()) / 255
    s.W = W
    V, height = clear(s, fig.back(s.V, W), W)
    # with the arms down the cloth of the pits is squeezed: evened out, so that it does not fold through itself
    pits = np.minimum(np.linalg.norm(V - V[s.left[0, 0]], axis=1), np.linalg.norm(V - V[s.right[0, 0]], axis=1))
    hems = np.ones(s.n)
    for g in (s.left, s.right):                                              # their hems stay round
        hems[g] = np.clip((g.shape[0] - 1 - np.arange(g.shape[0])) / 9, 0, 1)[:, None]
    soft = (.7 * step(-pits, -.080, -.040) * hems)[:, None]
    for _ in range(6):
        for _ in range(150):
            V = V + soft * (s.near @ V - V)
        V, height = clear(s, V, W)
    N = s.normals(V)
    flat = Flat(s, cut)
    out = J.Mesh()
    uv = np.concatenate([flat.uv(k, c[..., 0], c[..., 1]) for k, c in s.cell])
    out.add(V, s.Q, uv, N)
    of = [np.arange(s.n)]

    def turned(rows):
        """an edge folded in, so that the cloth has a thickness; `rows`: the edge and the rows next to it"""
        e, a, b = rows
        away = unit(V[e] - V[a])
        g = np.stack([V[e], V[e] + away * .0007 - N[e] * .0007, V[e] - N[e] * .0014, V[a] - N[a] * .0014, V[b] - N[b] * .0014])
        F = J.grid(*g.shape[:2])
        p = g.reshape(-1, 3)
        x = np.cross(p[F[:, 2]] - p[F[:, 0]], p[F[:, 3]] - p[F[:, 1]])
        last = slice(3 * (g.shape[1] - 1), None)
        if (x[last] * N[b][:-1]).sum() > 0:
            F = F[:, ::-1]
        i, j = np.unravel_index(F, g.shape[:2])
        out.add(p, F, J.tile(flat.plain / flat.scale / SIZE, j / g.shape[1], i / g.shape[0]))
        of.append(np.concatenate([e, e, e, a, b]))
    hem = [np.r_[s.front[r], s.back[r][1:]] for r in range(3)]
    turned(hem)
    for g in (s.left, s.right, s.collar):
        turned([g[-1], g[-2], g[-3]])
    s.height = height
    return s, flat, out.done(), np.concatenate(of)


def net(s, V, W, of):
    """the light net: every fourth thread, and where every point of the shirt lies on it"""
    small = [g[::NET, ::NET] for g in s.pieces]
    ids = np.unique(np.concatenate([g.ravel() for g in small]))
    new = np.full(s.n, -1)
    new[ids] = np.arange(len(ids))
    tri, on, share = [], np.zeros((s.n, 3), np.uint32), np.zeros((s.n, 3), np.float32)
    for (k, _), g in zip(s.cell, s.pieces):
        q = small[k]
        R, C = q.shape[0] - 1, q.shape[1] - 1
        r, c = np.meshgrid(np.arange(g.shape[0]), np.arange(g.shape[1]), indexing="ij")
        a, b = np.minimum(r // NET, R - 1), np.minimum(c // NET, C - 1)
        x, y = r / NET - a, c / NET - b
        lower = x >= y
        on[g] = np.where(lower[..., None], np.stack([new[q[a, b]], new[q[a + 1, b]], new[q[a + 1, b + 1]]], -1), np.stack([new[q[a, b]], new[q[a + 1, b + 1]], new[q[a, b + 1]]], -1))
        share[g] = np.where(lower[..., None], np.stack([1 - x, x - y, y], -1), np.stack([1 - y, x, y - x], -1))
        t = np.concatenate([np.stack([q[:-1, :-1], q[1:, :-1], q[1:, 1:]], -1).reshape(-1, 3), np.stack([q[:-1, :-1], q[1:, 1:], q[:-1, 1:]], -1).reshape(-1, 3)])
        x = np.cross(V[t[:, 1]] - V[t[:, 0]], V[t[:, 2]] - V[t[:, 0]])
        tri.append(new[t if (x * s.normals(V[:s.n])[t[:, 0]]).sum() > 0 else t[:, ::-1]])
    tri = np.concatenate(tri)
    t = s.threads(NET)
    # as long as they are with the arms out, where nothing is squeezed
    L = np.linalg.norm(s.out[t[:, 0]] - s.out[t[:, 1]], axis=1)
    # how far it may swing: held by collar and shoulders, free towards the edges
    loose = np.zeros(s.n)
    y = np.linspace(0, 1, DOWN + UP + 1)[:, None]
    loose[s.front] = loose[s.back] = .034 * step(-y, -.80, -.10) + .006 * step(-y, -.92, -.75)
    for g in (s.left, s.right):
        x = np.linspace(0, 1, SLEEVE + 1)[:, None]
        loose[g] = np.maximum(loose[g[:1]] * (1 - x), .022 * step(x, .15, 1))
    loose[s.collar] = 0
    w = (W[ids] * 255).round().astype(int)
    four = np.argsort(-w, axis=1, kind="stable")[:, :4]
    return {
        "AT": V[ids].astype(np.float32), "JOINTS": four.astype(np.uint16), "WEIGHTS": np.take_along_axis(w, four, 1).astype(np.uint8),
        "LOOSE": loose[ids].astype(np.float32), "ROOM": np.clip(s.height[ids] - .002, 0, .06).astype(np.float32), "TRI": tri.astype(np.uint32),
        "THREAD": new[t[:, :2]].astype(np.uint32), "LONG": L.astype(np.float32), "KIND": t[:, 2].astype(np.uint8),
        "ON": on[of], "SHARE": share[of]}


def save(path, s, flat, parts, of):
    from PIL import Image
    V, F, UV, N = parts
    here = os.path.dirname(os.path.abspath(path))
    names = {k: f"textures/shirt_{k}.png" for k in ("color", "normal", "orm")}
    os.makedirs(here + "/textures", exist_ok=True)
    for f, im in zip(names.values(), flat.paint()):
        Image.fromarray(im).save(os.path.join(here, f))
    W = (s.W[of] * 255).round().astype(int)
    body = s.fig.body
    L = J.lod(V, F, UV, N, W, body.names, names["color"])
    used = {n for n, on in zip(body.names, W.any(0)) if on}
    meta = body.model.meta
    m = e3m.from_lods([L] + [x for x in body.model.lods if abs(x.res - 1e15) < 1e10], "shirt", meta={
        "asset": {"name": "shirt", "title": "Tričko", "generator": "P3DITOR tools/make_shirt.py"},
        "bones": meta["bones"], "motions": [x for x in meta["motions"] if x["bone"] in used], "wear": {"slot": "chest", "layer": 1},
        "cloth": {"weight": WEIGHT, "gives": 1e-6, "bends": 2e-3, "damping": 2.5}})
    m.meta["materials"][0].update(name="cotton", maps=names, roughness=.88, metallic=0.0)
    m.cloth = net(s, V, s.W, of[m.streams[0]["WELD"].astype(int)])
    return e3m.write(path, m)


if __name__ == "__main__":
    s, flat, parts, of = build()
    print("points", len(parts[0]), "triangles", 2 * len(parts[1]), "off the skin mm", np.percentile(s.height * 1000, [0, 1, 5, 50, 95, 100]).round(1))
    print(save(sys.argv[1] if len(sys.argv) > 1 else OUT, s, flat, parts, of))
