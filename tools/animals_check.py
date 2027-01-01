"""Looks through every motion of an animal for what eyes would mind: limbs in the ground or in the body, skin pulled or pinched,
joints bent farther than they go, jumps between frames, feet that slide.

    py -3 tools/animals_check.py [names]
"""
import sys

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from animals_mesh import LEGS, unit
from animals_move import BODY, worlds

# Degrees a joint goes from how the animal stands, at most.
BENDS = {"spine": 22, "chest": 22, "neck": 46, "head": 62, "jaw": 42, "ear": 100, "tail": 150, "pelvis": 62}
# A hare folds more than the others.
FOLDS = {"zajic": 2.9}


class Look:
    def __init__(self, b):
        self.b = b
        u = np.unique(b.lods[1])
        u = u[np.isin(b.part[u], [0] + [i for i, k in b.kinds.items() if k not in ("whisker", "tooth", "claw")])]
        self.u, self.w = u, b.w[u]
        group = np.zeros(len(u), int)
        most = np.array([self._kind(n) for n in b.names])
        group = most[self.w.argmax(1)]
        sure = self.w.max(1) > 0.6
        self.group, self.sure = group, sure
        self.size = b.at["pelvis"][1] if b.name != "zajic" else 0.2
        f = b.lods[1]
        e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        e = e[(b.part[e[:, 0]] == 0)]
        where = np.full(len(b.p), -1)
        where[u] = np.arange(len(u))
        e = where[e]
        self.e = np.unique(np.sort(e[(e >= 0).all(1)], 1), axis=0)
        self.long = np.linalg.norm(b.p[u][self.e[:, 0]] - b.p[u][self.e[:, 1]], axis=1)
        self.e, self.long = self.e[self.long > self.size * 0.01], self.long[self.long > self.size * 0.01]
        self.rest = self.inside(np.tile(np.eye(4), (1, len(b.names), 1, 1)))[0]

    def _kind(self, n):
        """0 trunk, 1 neck, 2 head, 3.. lower legs, 7 tail, -1 what always lies close to its neighbour"""
        if n.startswith(("pelvis", "spine", "chest", "udder", "root")):
            return 0
        if n.startswith("neck"):
            return 1
        if n.startswith("tail"):
            return 7 if n not in ("tail",) else -1
        for k, leg in enumerate(LEGS):
            if n.startswith(leg):
                return 3 + k if n[-1] in "345" else -1
        return -1 if n.startswith("ear") else 2

    def skin(self, world):
        m = np.einsum("pb,fbij->fpij", self.w, world[:, :, :3])
        p, n = self.b.p[self.u], self.b.n[self.u]
        return np.einsum("fpij,pj->fpi", m[..., :3], p) + m[..., 3], unit(np.einsum("fpij,pj->fpi", m[..., :3], n))

    def inside(self, world):
        """how deep what may not meet has met, by pairs, in heights of its hips; (deepest by kind of pair, frame by frame)"""
        ps, ns = self.skin(world)
        out = []
        for p, n in zip(ps, ns):
            row = {}
            for what, a, c in (("head in trunk", (2,), (0,)), ("head in legs", (2,), (3, 4, 5, 6)), ("legs in trunk", (3, 4, 5, 6), (0,)), ("tail in legs", (7,), (5, 6)), ("tail in trunk", (7,), (0,)), ("left in right", (3, 5), (4, 6))):
                i, j = np.flatnonzero(np.isin(self.group, a) & self.sure), np.flatnonzero(np.isin(self.group, c) & self.sure)
                if not len(i) or not len(j):
                    continue
                t = cKDTree(p[j])
                far, at = t.query(p[i], k=3, distance_upper_bound=self.size * 0.35)
                ok = np.isfinite(far).all(1)
                at = np.minimum(at, len(j) - 1)
                d = ((p[i][:, None] - p[j][at]) * n[j][at]).sum(2)
                # Behind all three nearest, and facing them.
                deep = np.where(ok & (d < 0).all(1), -d.max(1), 0)
                row[what] = float(np.sort(deep)[-3:].mean() / self.size)
            out.append(row)
        return out


def check(b, made, say=print, look=None):
    """a line for each thing that is wrong; {clip: {what: number}}"""
    L = look or Look(b)
    found = {}
    for name, m in made.items():
        if name in ("twitch", "swish", "none"):
            continue
        world = worlds(b, m["local"])
        step = max(len(world) // 40, 1)
        some = world[::step]
        p, _ = L.skin(some)
        bad = {}
        low = -p[:, :, 1].min(1) / L.size
        if name != "leap" and low.max() > 0.045:
            k = int(low.argmax())
            bad["%s in the ground" % b.names[L.w[p[k, :, 1].argmin()].argmax()]] = (low.max(), k * step)
        rows = L.inside(some)
        for what in rows[0]:
            v = np.array([r[what] for r in rows]) - L.rest.get(what, 0)
            if v.max() > 0.05:
                bad[what] = (v.max(), int(v.argmax()) * step)
        r = np.linalg.norm(p[:, L.e[:, 0]] - p[:, L.e[:, 1]], axis=2) / L.long
        pulled = (r > 1.9).mean(1) + (r < 0.35).mean(1)
        if pulled.max() > 0.02:
            bad["skin pulled"] = (pulled.max(), int(pulled.argmax()) * step)
        q = Rotation.from_matrix(m["local"][:, :, :, :3].reshape(-1, 3, 3)).magnitude().reshape(len(world), -1)
        hold = np.array([Rotation.from_matrix(b.holds.get(n, np.eye(3))).magnitude() for n in b.names])
        for i, n in enumerate(b.names):
            most = next((v for k, v in BENDS.items() if n.startswith(k)), None)
            most = most and most * (FOLDS.get(b.name, 1) if n.startswith(("spine", "pelvis")) else 1)
            if most and np.degrees(q[:, i].max()) > most + np.degrees(hold[i]):
                bad["bent " + n] = (np.degrees(q[:, i].max()), int(q[:, i].argmax()))
        # Jumps: how far one frame is from the middle of its neighbours.
        calm = [i for i, n in enumerate(b.names) if not n.startswith(("ear", "lid", "eye", "tongue", "jaw", "nose", "mouth"))]
        x = m["local"][:, calm, :, :3]
        j = np.linalg.norm(x[2:] - 2 * x[1:-1] + x[:-2], axis=(2, 3)).max(1)
        quick = name in ("walk", "trot", "run", "lope", "hop", "bite", "hit", "shake", "leap")
        if j.max() > (1.3 if quick else 0.45):
            k = int(j.argmax()) + 1
            bad["jerk of " + b.names[calm[int(np.linalg.norm(x[k + 1] - 2 * x[k] + x[k - 1], axis=(1, 2)).argmax())]]] = (j.max(), k)
        if "speed" in m and not m.get("flies"):
            for leg in LEGS:
                i, at = b.i(f"{leg}_4"), b.at[f"{leg}_4"]
                x = np.einsum("fij,j->fi", world[:, i, :3, :3], at) + world[:, i, :3, 3]
                v = np.gradient(x[:, 2]) * m["rate"] + m["speed"]
                down = x[:, 1] < x[:, 1].min() + 0.02 * L.size
                if down.sum() > 2 and np.abs(np.median(v[down])) > 0.22 * m["speed"]:
                    bad["slides " + leg] = (float(np.median(v[down])), 0)
        if bad:
            found[name] = bad
            say("  %s %s: %s" % (b.name, name, ", ".join("%s %.2f at %d" % (k, v[0], v[1]) for k, v in bad.items())))
    if not found:
        say("  %s: nothing wrong in %d motions" % (b.name, len(made)))
    return found


if __name__ == "__main__":
    import animals_move
    import make_animals
    kept = {}

    def get(n):
        kept.setdefault(n, None)
        kept[n] = kept[n] or animals_move.ready(make_animals.shaped(n)[0])
        return kept[n]
    for name in sys.argv[1:] or make_animals.ANIMALS:
        body, maker = animals_move.made_by(name, get)
        check(body, maker.made)
