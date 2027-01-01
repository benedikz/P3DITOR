"""Postures of the animals for make_animals.py: the body turns bone by bone and the legs find their way to the ground."""
import numpy as np

from animals_mesh import LEGS, SIDES, V, frame, onto, rebound, unit

SPINE = ("pelvis", "spine1", "spine2", "chest", "neck", "neck2", "neck3", "head")


class Pose:
    """Turns are those of the world about the rest; what is not set goes along with the bone above it."""

    def __init__(self, b):
        self.b, self.on = b, {"root": (np.eye(3), V(0, 0, 0))}

    def copy(self):
        p = Pose(self.b)
        p.on = dict(self.on)
        return p

    def get(self, bone):
        while bone not in self.on:
            bone = self.b.up[bone]
        return self.on[bone]

    def place(self, bone, p):
        r, t = self.get(bone)
        return r @ p + t

    def joint(self, bone):
        """where its joint is now, as the bone above carries it"""
        if bone in self.on:
            return self.place(bone, self.b.at[bone])
        return self.place(self.b.up[bone] or "root", self.b.at[bone])

    def set(self, bone, r, joint=None):
        joint = self.place(self.b.up[bone] or "root", self.b.at[bone]) if joint is None else joint
        self.on[bone] = (r, joint - r @ self.b.at[bone])
        return self

    def turn(self, bone, r):
        """on top of how the bone above it goes"""
        return self.set(bone, self.get(self.b.up[bone])[0] @ r)

    def add(self, bone, r):
        """on top of how it is itself"""
        now, _ = self.get(bone)
        return self.set(bone, r @ now, self.joint(bone))

    def leg(self, leg, ball, shank=None, paw=None, start=None, apart=0.0):
        """`ball`: where its lowest joint goes; `shank`: direction of the bone down to it; `paw`: how the paw is turned;
        `apart`: how far its knee points to the side instead of ahead, 1 as much as ahead."""
        b = self.b
        n = b.legs(leg)
        a = [b.at[k] for k in n]
        front = leg[0] == "f"
        s = self.joint(n[0]) if start is None else start
        shank = unit(a[3] - a[2] if shank is None else shank)
        l1, l2, l3 = (np.linalg.norm(a[k + 1] - a[k]) for k in range(3))
        ball = np.asarray(ball, float)
        for _ in range(8):
            ankle = ball - shank * l3
            way = ankle - s
            long = np.linalg.norm(way)
            if long <= (l1 + l2) * 0.998:
                break
            # Too far to reach: the lowest bone stands up towards the shoulder.
            shank = unit(shank * 0.8 + unit(ball - s) * 0.2)
        reach = np.clip(long, abs(l1 - l2) + 1e-4, (l1 + l2) * 0.998)
        way = way / max(long, 1e-9)
        ankle = s + way * reach
        out = V(SIDES[leg[-1]] * apart, 0, -1.0 if front else 1.0)
        out = unit(out - way * (out @ way))
        k = (l1 * l1 + reach * reach - l2 * l2) / (2 * l1 * reach)
        mid = s + way * l1 * k + out * l1 * np.sqrt(max(1 - k * k, 0))
        self.set(n[0], onto(a[1] - a[0], mid - s), s)
        self.set(n[1], onto(a[2] - a[1], ankle - mid), mid)
        self.set(n[2], onto(a[3] - a[2], shank), ankle)
        self.set(n[3], np.eye(3) if paw is None else paw, ankle + shank * l3)
        return self

    def world(self):
        out = np.tile(np.eye(4), (len(self.b.names), 1, 1))
        for i, n in enumerate(self.b.names):
            r, t = self.get(n)
            out[i, :3, :3], out[i, :3, 3] = r, t
        return out


def bent(b, world, p=None):
    """where the points are in a posture"""
    m = np.einsum("pb,bij->pij", b.w, world[:, :3])
    p = b.p if p is None else p
    return np.einsum("pij,pj->pi", m[:, :, :3], p) + m[:, :, 3]


def soles(b):
    """height of each paw's joint above the ground it stands on, by the points the paw holds"""
    out = {}
    for leg in LEGS:
        mine = np.zeros(len(b.p))
        for n in b.names:
            if n.startswith(leg) and n[-1] in "45":
                mine = mine + b.w[:, b.i(n)]
        q = b.p[mine > 0.6]
        out[leg] = b.at[f"{leg}_4"][1] - np.percentile(q[:, 1], 1.5)
    return out


# Where the joints of a standing cat are, from the side: (ahead, up).
CAT = dict(fore=[(0.165, 0.225), (0.125, 0.165), (0.142, 0.035), (0.165, 0.010), (0.192, 0.004)], hind=[(-0.145, 0.24), (-0.105, 0.165), (-0.205, 0.088), (-0.160, 0.012), (-0.125, 0.005)])
TAIL = ((-0.45, -0.89), (-0.25, -0.97), (-0.42, -0.90), (-0.75, -0.66))


def straight(b):
    """A posture caught in a stride turned into a plain stand, and that taken for the rest."""
    cat = b.name.startswith("kocka")
    q = Pose(b)
    last = V(0, *b.at["pelvis"][1:])
    for n in [k for k in SPINE if b.has(k)]:
        d = b.end(n) - b.at[n]
        to = V(0, d[1], np.hypot(d[0], d[2]))
        r = onto(d, to)
        if n == "head":
            # Where the face looks say the nose and the ears, not the bone.
            ears = b.at["ear_l"] - b.at["ear_r"]
            d = b.ends["head"] - (b.at["ear_l"] + b.at["ear_r"]) / 2
            r = frame(V(0, d[1], np.hypot(d[0], d[2]))) @ frame(d, ears).T
        q.set(n, r, last if n == "pelvis" else None)
    k = 0
    for n in [k_ for k_ in b.names if k_.startswith("tail")]:
        d = b.end(n) - b.at[n]
        to = V(0, TAIL[k][1], TAIL[k][0]) if cat else V(0, d[1], -np.hypot(d[0], d[2]) if d[2] < 0 else d[2])
        q.set(n, onto(d, to), V(0, *q.place("pelvis", b.at[n])[1:]) if k == 0 else None)
        k += 1
    shapes = {}
    for f in ("fore", "hind"):
        if cat:
            j = np.array([V(0, y, z) for z, y in CAT[f]])
        else:
            j = np.array([(b.at[f"{f}_l_{k}"] * V(0, 1, 1) + b.at[f"{f}_r_{k}"] * V(0, 1, 1)) / 2 for k in (1, 2, 3, 4)] + [(b.ends[f"{f}_l_4"] + b.ends[f"{f}_r_4"]) / 2 * V(0, 1, 1)])
        shapes[f] = unit(np.diff(j, axis=0))
    tops = {}
    for f in ("fore", "hind"):
        l, r = q.joint(f"{f}_l_1"), q.joint(f"{f}_r_1")
        m = (l + r * V(-1, 1, 1)) / 2
        tops[f + "_l"], tops[f + "_r"] = m, m * V(-1, 1, 1)
    # Each leg laid out as it would hang, then all brought to one ground.
    low = {}
    for leg in LEGS:
        n, d, at = b.legs(leg), shapes[leg[:4]], tops[leg]
        lean = V(SIDES[leg[-1]] * (b.at[f"{leg[:4]}_l_4"][0] - b.at[f"{leg[:4]}_r_4"][0]) * 0.5, 0, 0)
        for i, k in enumerate(n):
            e = b.ends[k] if i == 3 else b.at[n[i + 1]]
            q.set(k, onto(e - b.at[k], d[i]), at)
            at = at + d[i] * np.linalg.norm(e - b.at[k])
        low[leg] = (q.joint(n[3]), lean, q.get(n[3])[0])
    now = b.copy()
    now.p = bent(b, q.world())
    now.at = {k: q.joint(k) for k in b.names}
    under = soles(now)
    floor = np.mean([low[g][0][1] - under[g] for g in LEGS])
    for leg in LEGS:
        ball, lean, paw = low[leg]
        d = shapes[leg[:4]][2]
        x = tops[leg][0] * (0.86 if cat else 0.9)
        q.leg(leg, V(x, floor + under[leg], ball[2]), d, paw, tops[leg])
    w = q.world()
    w[:, 1, 3] -= floor
    return rebound(b, w)


def planted(b):
    """Its feet on the ground and its middle over the origin."""
    under = soles(b)
    floor = np.mean([b.at[f"{g}_4"][1] - under[g] for g in LEGS])
    mid = (b.at["pelvis"][2] + b.at["chest"][2]) / 2
    w = np.tile(np.eye(4), (len(b.names), 1, 1))
    w[:, 1, 3], w[:, 2, 3] = -floor, -mid
    out = rebound(b, w)
    out.at["root"] = V(0, 0, 0)
    # Clips start from the moved rest, and go as they went.
    return out


def rested(b):
    """the shape at its rest"""
    if "body" in b.spec:
        b = straight(b)
    return planted(b)
