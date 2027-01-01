"""Takes the creases out of the skin of an animal: where it folds over itself or turns inside out in its own motions, the bones
let go of it more softly.

    b.w = ironed(b)
"""

import copy

import numpy as np

import animals_mesh as mesh
import animals_move as moves

# Poses looked at, times the weights are fitted, rounds of softening after that, and how far two sides have to bend over to
# count: the cosine between them.
POSES, FITS, ROUNDS, OVER = 72, 4, 30, -0.1


def _poses(b):
    """matrices of all bones in poses from all motions"""
    from make_animals import shaped
    kept = {}

    def get(n):
        if n not in kept:
            kept[n] = moves.ready(copy.deepcopy(b) if n == b.name else shaped(n)[0])
        return kept[n]
    made = moves.made_by(b.name, get)[1].made
    each = max(POSES // max(len(made), 1), 2)
    local = np.concatenate([m["local"][np.linspace(0, len(m["local"]) - 1, each + 2).astype(int)[1:-1]] for m in made.values()])
    # Ears turn on their own over any other motion.
    ears = [b.i(n) for n in b.names if n.startswith("ear")]
    other = local.copy()
    other[:, ears] = local[np.random.default_rng(7).permutation(len(local))][:, ears]
    return moves.worlds(b, np.concatenate([local, other[::2]]))[:, :, :3]


class Creases:
    """the skin of its finest level as places, and where it folds in which pose"""

    def __init__(self, b, poses):
        f = b.lods[0].astype(np.int64)
        f = f[b.part[f[:, 0]] == 0]
        self.one, self.near = mesh.neighbours(b.p, f, b.size)
        self.n = self.one.max() + 1
        self.p = np.zeros((self.n, 3))
        self.p[self.one] = b.p
        g = self.one[f]
        g = g[(g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 0] != g[:, 2])]
        self.g, (self.edges, self.sides) = g, mesh.sides(g)
        self.poses = poses
        n, _ = self.faces(self.p)
        self.rest = n
        self.flat = (n[self.sides[:, 0]] * n[self.sides[:, 1]]).sum(1)

    def faces(self, p):
        c = np.cross(p[self.g[:, 1]] - p[self.g[:, 0]], p[self.g[:, 2]] - p[self.g[:, 0]])
        a = np.linalg.norm(c, axis=1)
        return c / np.maximum(a, 1e-12)[:, None], a / 2

    def posed(self, w, m):
        """(where each place is in a pose, and how it is turned)"""
        k = (w @ m.reshape(len(m), 12)).reshape(-1, 3, 4)
        return np.einsum("pij,pj->pi", k[..., :3], self.p) + k[..., 3], k[..., :3]

    def count(self, w):
        """(how much of the skin is folded or inside out in all poses, and how much of that is at each place)"""
        at, all_ = np.zeros(self.n), 0.0
        for m in self.poses:
            p, k = self.posed(w, m)
            n, a = self.faces(p)
            d = (n[self.sides[:, 0]] * n[self.sides[:, 1]]).sum(1)
            much = np.where((d < OVER) & (self.flat > d + 0.5), (OVER - d) * np.minimum(a[self.sides[:, 0]], a[self.sides[:, 1]]), 0)
            # A side that looks away from where its bones turned it shows its back.
            turned = k[self.g].sum(1)
            turned = mesh.unit(np.einsum("pij,pj->pi", turned, self.rest))
            out = np.where((n * turned).sum(1) < 0, a, 0)
            all_ += much.sum() + out.sum()
            at += np.bincount(self.edges.ravel(), np.repeat(much, 2), self.n) + np.bincount(self.g.ravel(), np.repeat(out, 3), self.n)
        return all_, at


class Smooth:
    """how the skin would lie if it bent softly: each pose smoothed, with the shape it has at rest laid on it again"""

    def __init__(self, c, rounds=5):
        self.c, self.rounds = c, rounds
        # A neighbour that says which way is ahead: the farthest one.
        near, self.ahead = c.near.tocsr(), np.arange(c.n)
        for i in range(c.n):
            j = near.indices[near.indptr[i]:near.indptr[i + 1]]
            if len(j):
                self.ahead[i] = j[np.argmax(((c.p[j] - c.p[i]) ** 2).sum(1))]
        soft = self.soft(c.p)
        self.off = np.einsum("pji,pj->pi", self.frames(soft), c.p - soft)

    def soft(self, p):
        for _ in range(self.rounds):
            p = 0.5 * p + 0.5 * (self.c.near @ p)
        return p

    def frames(self, p):
        g = self.c.g
        side = np.cross(p[g[:, 1]] - p[g[:, 0]], p[g[:, 2]] - p[g[:, 0]])
        n = mesh.unit(np.stack([np.bincount(g.ravel(), np.repeat(side[:, k], 3), self.c.n) for k in range(3)], 1))
        t = p[self.ahead] - p
        t = mesh.unit(t - n * (t * n).sum(1, keepdims=True))
        return np.stack([n, t, np.cross(n, t)], -1)

    def __call__(self, p):
        p = self.soft(p)
        return p + np.einsum("pij,pj->pi", self.frames(p), self.off)


def _nearest(x, may):
    """the closest shares that are not negative and make one, only of bones it may hang on"""
    x = np.where(may, x, -1e3)
    down = -np.sort(-x, 1)
    over = np.cumsum(down, 1) - 1
    of = np.arange(1, x.shape[1] + 1)
    k = (down - over / of > 0).sum(1)
    return np.maximum(x - (over[np.arange(len(x)), k - 1] / k)[:, None], 0)


def fitted(c, w, first, smooth, pull=0.002, bones=8, steps=300):
    """weights that bend the skin as softly as four bones can; `pull` keeps them near the `first` ones"""
    near = first
    for _ in range(4):
        near = np.maximum(near, 0.9 * (c.near @ near))
    of = np.argsort(-near, 1)[:, :bones]
    may = np.take_along_axis(near, of, 1) > 1e-4
    a, h = np.zeros((c.n, bones, bones)), np.zeros((c.n, bones))
    for m in c.poses:
        want = smooth(c.posed(w, m)[0])
        at = np.einsum("pbij,pj->pbi", m[of][..., :3], c.p) + m[of][..., 3]
        mid = at.mean(1, keepdims=True)
        at, want = at - mid, want - mid[:, 0]
        a += np.einsum("pbi,pci->pbc", at, at)
        h += np.einsum("pbi,pi->pb", at, want)
    size = np.maximum(np.trace(a, axis1=1, axis2=2), 1e-12)[:, None]
    start = np.take_along_axis(first, of, 1)
    start /= start.sum(1, keepdims=True)

    def solved(x, may):
        for _ in range(steps):
            x = _nearest(x - (np.einsum("pbc,pc->pb", a, x) - h + pull * size * (x - start)) / (size * (1 + pull)), may)
        return x
    x = solved(start, may)
    four = np.zeros_like(may)
    np.put_along_axis(four, np.argsort(-x, 1)[:, :4], True, 1)
    out = np.zeros_like(first)
    np.put_along_axis(out, of, solved(_nearest(x, four & may), four & may), 1)
    return mesh.most(out)


def ironed(b, say=print):
    """its weights with the creases out"""
    c = Creases(b, _poses(b))
    first = np.zeros((c.n, b.w.shape[1]))
    first[c.one] = b.w
    # The mouth is cut to fit as it is.
    free = first[:, [b.i(n) for n in b.names if n.startswith(("jaw", "eye", "nose", "tongue"))]].sum(1) < 0.02
    # Each part of the body takes what is best for it; an ear is too small to be heard among the rest.
    part = first.argmax(1)
    was, at = c.count(first)
    best, kept = np.bincount(part, at, first.shape[1]), first.copy()

    def better(w):
        much, at = c.count(w)
        here = np.bincount(part, at, len(best))
        on = (here < best)[part]
        kept[on], best[:] = w[on], np.minimum(best, here)
        return at
    smooth, w = Smooth(c), first
    for _ in range(FITS):
        w = np.where(free[:, None], fitted(c, w, first, smooth), first)
        better(w)
    w = kept.copy()
    _, at = c.count(w)
    for _ in range(ROUNDS):
        folds = at > 0
        k = np.where(folds, 0.5, np.where(c.near @ folds > 0, 0.25, 0.0)) * free
        w = mesh.most(w + k[:, None] * (c.near @ w - w))
        at = better(w)
    now, _ = c.count(kept)
    out = b.w.copy()
    skin = b.part == 0
    out[skin] = kept[c.one[skin]]
    say(f"{b.name} creases {was * 1e4 / len(c.poses):.1f} -> {now * 1e4 / len(c.poses):.1f} cm² a pose")
    return out
