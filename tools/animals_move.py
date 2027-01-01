"""Motions of the animals for make_animals.py.

The deer came with its own; those of its walk, trot, gallop, of lying down and getting up are borrowed for the others: the body
turns as its does and every foot goes its way, drawn to the length of the legs of whoever borrows. The wolf and the hare keep
their own walk. Everything else is posed here: postures of a few numbers, with breath, looks, ears and tails laid over them, so
that nothing ever stands quite still.

Writes <to>/anims/<name>_<what>.e3a and the graph <to>/anims/<name>.json.
"""
import json
import struct
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline, PchipInterpolator
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.spatial.transform import Rotation

from animals_mesh import LEGS, SIDES, V, rx, ry, rz, unit
from animals_pose import Pose, bent, soles

FPS = 30.0
BODY = ("pelvis", "spine1", "spine2", "chest", "neck", "neck2", "neck3", "head")
TAU = 2 * np.pi

# ---------------------------------------------------------------- clips as the engine reads them


def _quats(r):
    q = Rotation.from_matrix(r).as_quat()
    for i in range(1, len(q)):
        if q[i] @ q[i - 1] < 0:
            q[i] = -q[i]
    return q


def _pack(q):
    q = q / np.linalg.norm(q)
    i = int(np.abs(q).argmax())
    q = -q if q[i] < 0 else q
    rest = np.round((np.delete(q, i) * np.sqrt(2) * 0.5 + 0.5) * 32767).astype(int).clip(0, 32767)
    return [int(rest[0]) | (i & 1) << 15, int(rest[1]) | (i >> 1) << 15, int(rest[2])]


def locals_(b, world):
    """each bone's motion against the bone above it, about the rest"""
    out = world.copy()
    for i, n in enumerate(b.names):
        if b.up[n]:
            out[:, i] = np.linalg.inv(world[:, b.i(b.up[n])]) @ world[:, i]
    return out[:, :, :3]


def worlds(b, local):
    out = np.zeros(local.shape[:2] + (4, 4))
    out[:, :, :3], out[:, :, 3, 3] = local, 1
    for i, n in enumerate(b.names):
        if b.up[n]:
            out[:, i] = out[:, b.i(b.up[n])] @ out[:, i]
    return out


def write_clip(path, name, b, local, rate, loops, travel=(0, 0, 0), marks=()):
    r, d = local[..., :3], local[..., 3]
    n, tracks, columns = len(local), [], []
    for i, bone in enumerate(b.names):
        at = b.at[bone]
        q = _quats(r[:, i])
        shift = np.einsum("fij,j->fi", r[:, i], at) + d[:, i] - at
        turns = np.abs(q @ q[0]).min() < 1 - 1e-7
        lo, span = shift.min(0), np.ptp(shift, axis=0)
        if not turns and span.max() <= 1e-5 and abs(q[0, 3]) > 1 - 1e-7 and np.linalg.norm(shift[0]) < 1e-5:
            continue
        t = {"bone": bone, "turn": True if turns else [round(float(x), 7) for x in q[0]]}
        if turns:
            columns.append(np.array([_pack(x) for x in q]))
        if span.max() > 1e-5:
            t["from"], t["span"] = lo.round(7).tolist(), span.round(7).tolist()
            columns.append(np.round((shift - lo) / np.maximum(span, 1e-9) * 65535).astype(int).clip(0, 65535))
        else:
            t["shift"] = shift[0].round(7).tolist()
        tracks.append(t)
    text = json.dumps({"clip": name, "rate": rate, "frames": n, "loops": loops, "travel": [round(float(x), 5) for x in travel],
                       "marks": [{"at": round(float(a), 4), "name": m} for a, m in marks], "tracks": tracks}, separators=(",", ":")).encode()
    data = np.concatenate(columns, 1).astype("<u2").tobytes() if columns else b""
    path.write_bytes(b"E3A1" + struct.pack("<I", len(text)) + text + data)


# ---------------------------------------------------------------- borrowing

def reach(b, leg):
    """length of a leg as it stands"""
    return b.at[f"{leg}_1"][1] - b.at[f"{leg}_4"][1]


def heights(b, world, points):
    """how high some of its points are"""
    m = np.einsum("pb,bj->pj", b.w[points], world[:, 1])
    return (m[:, :3] * b.p[points]).sum(1) + m[:, 3]


def under(b, world):
    """height of the lowest of its trunk"""
    return heights(b, world, b.trunk).min()


def again(q):
    """every joint back in its place after one above has moved"""
    out = Pose(q.b)
    for n in q.b.names:
        if n in q.on and n != "root":
            out.set(n, q.on[n][0], q.joint(n) if n == "pelvis" else None)
    return out


def borrow(b, src, clip, stride=1.0, lift=1.0, body=1.0, sway=1.0, more=None, ground=False, take=("jaw", "tail", "ear", "lid", "tongue")):
    """A clip of another animal as postures of this one."""
    w = src.moves[clip]["world"]
    out = []
    k_body = b.at["pelvis"][1] / src.at["pelvis"][1]
    for t in range(len(w)):
        q = Pose(b)
        m = lambda n: w[t, src.i(n)]  # noqa: E731, B023

        def turned(n, much):
            r = Rotation.from_matrix(m(n)[:3, :3])
            return Rotation.from_rotvec(r.as_rotvec() * much).as_matrix()
        p = m("pelvis")
        off = (p[:3, :3] @ src.at["pelvis"] + p[:3, 3] - src.at["pelvis"]) * k_body * V(sway, body, 1)
        q.set("pelvis", turned("pelvis", body), b.at["pelvis"] + off)
        chain = [n for n in BODY[1:] if b.has(n)]
        for n in chain:
            # A shorter neck does in two what the other does in three.
            of = n if src.has(n) else None
            if n == "neck2" and not b.has("neck3") and src.has("neck3"):
                of = "neck3"
            if of:
                q.set(n, turned(of, body if n in BODY[:4] else 1.0))
        for n in b.names:
            if n in src.names and n not in BODY and n != "root" and not n.startswith(("fore", "hind")) and n.startswith(take):
                up = src.up[n]
                q.turn(n, np.linalg.inv(m(up)[:3, :3]) @ m(n)[:3, :3] @ b.holds.get(n, np.eye(3)))
        for s in "lr":
            n = f"fore_{s}_0"
            if b.has(n) and src.has(n):
                up = src.up[n]
                q.turn(n, np.linalg.inv(m(up)[:3, :3]) @ m(n)[:3, :3])
        for n in b.holds:
            if n not in q.on:
                q.turn(n, b.holds[n])
        if more:
            more(q, t / (len(w) - 1))
        if ground:
            low = -under(b, q.world())
            if low > 0:
                q.set("pelvis", q.get("pelvis")[0], q.joint("pelvis") + V(0, low, 0))
                q = again(q)
        for leg in LEGS:
            k = reach(b, leg) / reach(src, leg)
            n = f"{leg}_4"
            go = (m(n)[:3, :3] @ src.at[n] + m(n)[:3, 3] - src.at[n]) * k * V(sway, lift, stride)
            sh = f"{leg}_3"
            shank = m(sh)[:3, :3] @ unit(b.at[n] - b.at[sh])
            q.leg(leg, b.at[n] + go, shank, m(n)[:3, :3])
        out.append(q.world())
    return np.array(out)


def native(b, clip):
    return b.moves[clip]["world"].copy()


def _between(a, c, k):
    """from motion a to motion c, bone by bone; (bones, 3, 4) each, k 0 to 1"""
    ra, rc = Rotation.from_matrix(a[..., :3].reshape(-1, 3, 3)), Rotation.from_matrix(c[..., :3].reshape(-1, 3, 3))
    r = ra * Rotation.from_rotvec((ra.inv() * rc).as_rotvec() * k)
    out = np.zeros_like(a)
    out[..., :3] = r.as_matrix().reshape(a.shape[:-2] + (3, 3))
    return out


def blend(b, a, c, k):
    """the same with joints kept where the two have them"""
    out = _between(a, c, k)
    at = np.array([b.at[n] for n in b.names])
    ja, jc = np.einsum("bij,bj->bi", a[..., :3], at) + a[..., 3], np.einsum("bij,bj->bi", c[..., :3], at) + c[..., 3]
    j = ja * (1 - k) + jc * k
    out[..., 3] = j - np.einsum("bij,bj->bi", out[..., :3], at)
    return out


def closed(b, local, over=0.3):
    """Ends as it began: what is missing is let in over the last part."""
    n = len(local)
    first, last = local[0], local[-1]
    k0 = int(n * (1 - over))
    out = local.copy()
    for i in range(k0, n):
        k = (i - k0) / max(n - 1 - k0, 1)
        k = k * k * (3 - 2 * k)
        # Takes the difference between the end and the beginning with it.
        for j in range(local.shape[1]):
            a, c = np.eye(4), np.eye(4)
            a[:3], c[:3] = last[j], first[j]
            d = c @ np.linalg.inv(a)
            r = Rotation.from_rotvec(Rotation.from_matrix(d[:3, :3]).as_rotvec() * k).as_matrix()
            now = np.eye(4)
            now[:3] = local[i, j]
            at = b.at[b.names[j]]
            jl, jf, jn = last[j, :, :3] @ at + last[j, :, 3], first[j, :, :3] @ at + first[j, :, 3], now[:3, :3] @ at + now[:3, 3]
            rr = r @ now[:3, :3]
            out[i, j, :, :3] = rr
            out[i, j, :, 3] = jn + (jf - jl) * k - rr @ at
    out[-1] = first
    return out


def finer(b, world, times=2, at_=None):
    """a loop with more frames, smoothly through those it has, or with frames from where at_ says"""
    local = locals_(b, world)
    n = len(local) - 1
    at = np.array([b.at[k] for k in b.names])
    t, fine = np.arange(n + 1), np.arange(n * times + 1) / times if at_ is None else at_
    out = np.zeros((len(fine),) + local.shape[1:])
    for i in range(local.shape[1]):
        q = _quats(local[:, i, :, :3])
        q[-1] = q[0] if q[-1] @ q[0] > 0 else -q[0]
        r = (CubicSpline(t, q, bc_type="periodic") if q[-1] @ q[0] > 0 else CubicSpline(t, q))(fine)
        r = Rotation.from_quat(r).as_matrix()
        j = np.einsum("fij,j->fi", local[:, i, :, :3], at[i]) + local[:, i, :, 3]
        j[-1] = j[0]
        j = CubicSpline(t, j, bc_type="periodic")(fine)
        out[:, i, :, :3], out[:, i, :, 3] = r, j - np.einsum("fij,j->fi", r, at[i])
    return worlds(b, out)


def quicker(b, world, seconds, speed, frames=24, even=0.5):
    """The same bounds at a speed: the feet stand only as long as they need for their way over the ground, the rest is flight."""
    w = finer(b, worlds(b, closed(b, locals_(b, world))), 6)
    n = len(w) - 1
    need = np.zeros(n)
    for leg in LEGS:
        i, at = b.i(f"{leg}_4"), b.at[f"{leg}_4"]
        p = (np.einsum("fij,j->fi", w[:, i, :3, :3], at) + w[:, i, :3, 3])
        low = p[:n, 1] < p[:, 1].min() + 0.15 * np.ptp(p[:, 1])
        back = np.maximum(-np.diff(p[:, 2]), 0)
        need = np.maximum(need, np.where(low, back / speed, 0))
    stands = need > 0
    flies = max(seconds - need.sum(), seconds * 0.3) / max((~stands).sum(), 1)
    # A part of it goes evenly: bounds of very unlike lengths would look torn.
    dt = np.where(stands, np.maximum(need, 1e-6), flies) * (1 - even) + seconds / n * even
    dt = gaussian_filter1d(dt, 3.0, mode="wrap")
    t = np.concatenate([[0], np.cumsum(dt)])
    at_ = np.interp(np.linspace(0, t[-1], frames + 1), t, np.arange(n + 1))
    return finer(b, w, at_=at_)


def pace(b, world, rate):
    """metres a second its feet run back while they stand"""
    speeds = []
    for leg in LEGS:
        i, at = b.i(f"{leg}_4"), b.at[f"{leg}_4"]
        p = np.einsum("fij,j->fi", world[:, i, :3, :3], at) + world[:, i, :3, 3]
        low = p[:, 1] < p[:, 1].min() + 0.12 * np.ptp(p[:, 1]) + 1e-4
        v = -np.gradient(p[:, 2]) * rate
        v = v[low & (v > 0)]
        if len(v) > 1:
            speeds.append(np.median(v))
    return float(np.median(speeds)) if speeds else 0.0


def falls(b, world, rate):
    """when each foot comes down"""
    out = []
    n = len(world) - 1
    for leg in LEGS:
        i, at = b.i(f"{leg}_4"), b.at[f"{leg}_4"]
        y = (np.einsum("fij,j->fi", world[:, i, :3, :3], at) + world[:, i, :3, 3])[:n, 1]
        low = y < y.min() + 0.15 * np.ptp(y)
        for k in range(n):
            if low[k] and not low[k - 1]:
                out.append((k / rate, "step"))
    return sorted(out)


# ---------------------------------------------------------------- postures of a few numbers

SHORT = {"fore_l": "fl", "fore_r": "fr", "hind_l": "hl", "hind_r": "hr"}


def held(v, most):
    """near `most` it gives ever less, and never goes past it"""
    a = abs(v)
    return v if a < most * 0.7 else np.sign(v) * most * (0.7 + 0.3 * np.tanh((a / most - 0.7) / 0.3))


def lying(b, leg, a):
    """how far back the lowest bone of a leg turns to point `a` degrees ahead of straight down"""
    d = b.at[f"{leg}_l_4"] - b.at[f"{leg}_l_3"]
    return np.degrees(np.arctan2(d[2], -d[1])) - a


def build(b, d):
    """A posture from its numbers. Lengths are in heights of its hips, turns in degrees, + bends the front down.

    Body: x y z pitch roll yaw; spine1 spine2 chest neck head, each also with y (to its left) and r (roll); level: how far
    the head keeps to the horizon; jaw lid; ear (back) earo (apart) earl earr eart (turned out); tail taily and tailc tailyc
    for every next bone. Legs: f h and fl fr hl hr with .x (apart) .y .z .s (lowest bone back) .p (toes down) .w (turned to
    its left) .k (knee to the side) .a (1: the lowest bone leans as the whole leg does) and .b: 1 goes along with the body above it instead of staying on the ground.
    """
    def g(k):
        return float(d.get(k, 0.0))

    def own(n):
        return b.holds.get(n, np.eye(3))
    q, h = Pose(b), b.tall
    q.set("pelvis", ry(g("yaw")) @ rx(g("pitch")) @ rz(g("roll")), b.at["pelvis"] + V(g("x"), g("y"), g("z")) * h)
    for n in ("spine1", "spine2", "chest"):
        if b.has(n):
            q.turn(n, ry(held(g(n + "y"), 15)) @ rx(held(g(n), 16)) @ rz(held(g(n + "r"), 14)))
    necks = [n for n in ("neck", "neck2", "neck3") if b.has(n)]
    for n in necks:
        q.turn(n, ry(held(g("necky") / len(necks), 30)) @ rx(held(g("neck") / len(necks), 34 if len(necks) > 1 else 44)) @ rz(held(g("neckr") / len(necks), 14)))
    r = q.get(necks[-1])[0]
    ahead = r @ V(0, 0, 1)
    flat = ry(np.degrees(np.arctan2(ahead[0], ahead[2])))
    k = np.clip(g("level"), 0, 1)
    r = (Rotation.from_matrix(r) * Rotation.from_rotvec((Rotation.from_matrix(r).inv() * Rotation.from_matrix(flat)).as_rotvec() * k)).as_matrix()
    q.set("head", r @ ry(held(g("heady"), 45)) @ rx(held(g("head"), 40)) @ rz(held(g("headr"), 28)))
    if b.has("nose"):
        q.turn("nose", rx(g("nose")) @ own("nose"))
    if b.has("jaw"):
        q.turn("jaw", ry(g("jawy")) @ rx(g("jaw")) @ own("jaw"))
    for s, o in SIDES.items():
        if b.has(f"ear_{s}"):
            q.turn(f"ear_{s}", ry(o * g("eart")) @ rz(-o * g("earo")) @ rx(-g("ear") - g(f"ear{s}")) @ own(f"ear_{s}"))
        for m, way in (("u", 1), ("d", -0.5)):
            if b.has(f"lid_{s}_{m}"):
                q.turn(f"lid_{s}_{m}", rx(g("lid") * way) @ own(f"lid_{s}_{m}"))
    for k, n in enumerate([n for n in b.names if n.startswith("tail")]):
        q.turn(n, ry(g("taily" if k == 0 else "tailyc")) @ rx(g("tail" if k == 0 else "tailc")) @ own(n))
    for n in b.holds:
        if n not in q.on:
            q.turn(n, own(n))
    for leg in LEGS:
        s, two = SIDES[leg[-1]], (leg[0], SHORT[leg])
        def l(k):  # noqa: E743
            return g(f"{two[0]}.{k}") + g(f"{two[1]}.{k}")  # noqa: B023
        n = b.legs(leg)
        above = "chest" if leg[0] == "f" else "pelvis"
        off = V(s * l("x"), l("y"), l("z")) * h
        ball = b.at[n[3]] + off
        turn = ry(l("w") * s)
        k = np.clip(l("b"), 0, 1)
        if k > 0:
            cr, _ = q.get(above)
            a = cr @ V(0, 0, 1)
            yaw = np.degrees(np.arctan2(a[0], a[2]))
            j = q.joint(above)
            own = ry(yaw) @ (ball - b.at[above]) + j
            own[1] = ball[1]
            ball = ball * (1 - k) + own * k
            turn = ry(yaw * k) @ turn
        shoulder = f"{leg}_0"
        start = None
        # The shoulder blade goes along with the leg, where there is a bone for it and where there is none.
        swing = (ball[2] - b.at[n[3]][2] - (q.joint(above)[2] - b.at[above][2])) / h
        if b.has(shoulder):
            q.turn(shoulder, rx(-np.clip(swing * 22, -14, 14)))
        elif leg[0] == "f":
            start = q.joint(n[0]) + V(0, 0, np.clip(swing * 0.10, -0.06, 0.06) * h)
        lean = 0.0
        if l("a"):
            up = (q.joint(n[0]) if start is None else start) - ball
            was = b.at[n[0]] - b.at[n[3]]
            lean = l("a") * np.degrees(np.arctan2(up[2], up[1]) - np.arctan2(was[2], was[1]))
        q.leg(leg, ball, turn @ rx(l("s") + lean) @ unit(b.at[n[3]] - b.at[n[2]]), turn @ rx(l("p")), start, l("k"))
    return q


def add(*ds):
    out = {}
    for d in ds:
        for k, v in d.items():
            out[k] = out.get(k, 0.0) + v
    return out


def part(a, c, k):
    return {n: a.get(n, 0.0) * (1 - k) + c.get(n, 0.0) * k for n in set(a) | set(c)}


class Keys:
    """Postures at times, and smoothly through them; a loop goes on over its end."""

    def __init__(self, rows, loops=False):
        t = np.array([r[0] for r in rows], float)
        names = sorted({k for _, d in rows for k in d})
        v = np.array([[d.get(k, 0.0) for k in names] for _, d in rows])
        self.names, self.end = names, t[-1]
        if loops:
            v[-1] = v[0]
            self.f = CubicSpline(t, v, bc_type="periodic")
        else:
            self.f = PchipInterpolator(t, v)

    def __call__(self, t):
        return dict(zip(self.names, self.f(min(max(t, 0), self.end))))


def smooth(k):
    k = np.clip(k, 0, 1)
    return k * k * k * (k * (k * 6 - 15) + 10)


# ---------------------------------------------------------------- life over a posture

def drift(seed, long, harmonics=4):
    """slow wandering about 0, at most about 1, that ends where it began"""
    dice = np.random.default_rng(seed)
    a, f = dice.normal(size=harmonics) / np.arange(1, harmonics + 1) ** 0.8, dice.uniform(0, TAU, harmonics)
    top = np.abs(a).sum() * 0.75
    return lambda t: float(sum(a[k] * np.sin(TAU * (k + 1) * t / long + f[k]) for k in range(harmonics)) / top)


def glances(seed, long, yaw, pitch=6.0, every=2.2, turn=0.45):
    """(yaw, pitch) of where it looks: it turns quickly, and then it looks; ends where it began"""
    dice = np.random.default_rng(seed)
    at, t = [(0.0, 0.0, 0.0)], 0.0
    while True:
        t += every * dice.uniform(0.55, 1.5)
        if t > long - every * 0.9:
            break
        at.append((t, yaw * dice.uniform(-1, 1), pitch * dice.uniform(-1, 0.6)))
    at.append((max(long - every * 0.55, at[-1][0] + 0.3), 0.0, 0.0))

    def f(t):
        y = p = 0.0
        for (_, y0, p0), (b0, y1, p1) in zip(at[:-1], at[1:]):
            # Larger turns take longer.
            k = smooth((t - b0) / (turn * (0.7 + 0.8 * abs(y1 - y0) / max(yaw, 1))))
            y, p = y + (y1 - y0) * k, p + (p1 - p0) * k
        return y, p
    return f


def flicks(seed, long, count, size, quick=0.07, stays=0.25):
    """short jerks that come and go"""
    dice = np.random.default_rng(seed)
    at = np.sort(dice.uniform(0.3, max(long - 0.9, 0.4), count))
    much, hold = size * dice.uniform(0.5, 1.0, count) * dice.choice([-1, 1], count, p=[0.3, 0.7]), stays * dice.uniform(0.2, 2.2, count)
    return lambda t: float(sum(m * (smooth((t - a) / quick) - smooth((t - a - h) / (quick * 2.2))) for a, m, h in zip(at, much, hold)))


def alive(b, long, seed, looks=18.0, ears=14.0, breath=None, tail=5.0, sway=1.0, pitch=6.0, every=2.2):
    """What moves on it when it does nothing: breath, weight going from leg to leg, looks, ears, tail, blinking."""
    beats = max(round(long * (breath or b.breath)), 1)
    look, el, er = glances(seed, long, looks, pitch, every), flicks(seed + 1, long, max(int(long / 2.6), 1), ears), flicks(seed + 2, long, max(int(long / 3.1), 1), ears)
    sx, sz, t1, t2, t3, hn = (drift(seed + k, long, 3 if k < 5 else 5) for k in range(3, 9))
    blink = flicks(seed + 9, long, max(int(long / 3.5), 1), 1.0, 0.05, 0.03)
    eo = glances(seed + 10, long, ears * 0.9, 0, 2.9, 0.25)

    def f(t):
        y, p = look(t)
        b0 = np.sin(TAU * beats * t / long)
        b1 = np.sin(TAU * beats * t / long - 0.9)
        return {"y": 0.0035 * b0 + 0.002 * sway * sz(t), "x": 0.008 * sway * sx(t), "roll": 0.7 * sway * sx(t), "spine2": -0.55 * b0, "chest": 0.65 * b0, "neck": 0.8 * b1 + 1.6 * hn(t) + p * 0.35, "head": -0.5 * b1 + p * 0.65,
                "necky": y * 0.55, "heady": y * 0.45, "headr": -y * 0.10 + 1.2 * hn(t), "earl": el(t), "earr": er(t), "eart": eo(t)[0] * 0.5,
                "taily": tail * t1(t), "tailyc": tail * 0.8 * t2(t), "tail": tail * 0.35 * t3(t), "lid": 30 * abs(blink(t))}
    return f



# ---------------------------------------------------------------- finding numbers

def bisect(f, lo, hi, n=14):
    """where f, that falls from lo to hi, is 0"""
    for _ in range(n):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if f(m) > 0 else (lo, m)
    return (lo + hi) / 2


def until(b, d, key, points, at, lo, hi, steps=24):
    """the same with one number turned from lo towards hi until the lowest of those points is so high"""
    f = lambda v: heights(b, build(b, {**d, key: v}).world(), points).min() - at  # noqa: E731
    vs = np.linspace(lo, hi, steps)
    hs = []
    for i, v in enumerate(vs):
        hs.append(f(v))
        if hs[-1] <= 0:
            return {**d, key: bisect(f, vs[i - 1], v, 9) if i else v}
    return {**d, key: float(vs[int(np.argmin(hs))])}


def snout(b, d, drop=0.0, lo=0.0, hi=150.0):
    """its neck bent until its mouth is at the ground"""
    return until(b, d, "neck", b.face, drop, lo, hi)


def tail_down(b, d, drop=0.01):
    """its tail let down from straight behind until it lies on the ground"""
    lean = build(b, d).get("pelvis")[0]
    lean = np.degrees(np.arctan2(lean[2, 1], lean[1, 1]))
    return until(b, d, "tail", b.brush, drop, 75 - lean, -60 - lean)


def tucked(b, q, back=0.02):
    """Hind legs folded: the hock under the hip, or beside it as far as the leg cannot fold more, the foot flat ahead of it."""
    n = b.legs("hind_l")
    l1, l2, low = (np.linalg.norm(b.at[n[k + 1]] - b.at[n[k]]) for k in range(3))
    hip, ball = q.joint(n[0]), b.at[n[3]]
    down = hip[1] - ball[1]
    near = abs(l2 - l1) + 0.42 * l1
    side = min(np.sqrt(max(near * near - down * down, 0)), 0.24 * b.tall)
    # Both sides alike, also when it leans.
    hip_x = (q.joint("hind_l_1")[0] - q.joint("hind_r_1")[0]) / 2
    return {"h.z": (hip[2] - back * b.tall + low - ball[2]) / b.tall, "h.x": (hip_x + max(side, 0.05 * b.tall) - ball[0]) / b.tall}


def seated(b, d, high=0.95, back=0.02, lean=0.05, most=62):
    """its rump on the ground and its front as high as its legs hold it, those right under it"""
    d = dict(d)
    shoulder = b.at["fore_l_1"]
    want = shoulder[1] * high
    rump = np.concatenate([b.trunk, b.root])
    rump = rump[b.p[rump][:, 2] < b.at["pelvis"][2] + 0.1 * b.tall]
    for _ in range(14):
        q = build(b, d)
        d["y"] = d.get("y", 0) - (heights(b, q.world(), rump).min() + 0.01 * b.tall) / b.tall * 0.9
        now = q.joint("fore_l_1")
        d["pitch"] = d.get("pitch", 0) + np.degrees((now[1] - want) / (shoulder[2] - b.at["pelvis"][2])) * 0.6
        d["pitch"] = max(d["pitch"], -most)
        # Its front feet stay where they stood.
        d["z"] = d.get("z", 0) + (shoulder[2] - lean * b.tall - now[2]) / b.tall * 0.8
        d.update(tucked(b, q, back))
    return d


def laid_down(b, d, sunk=0.012, tilt=True, back=0.02, tuck=True, most=6):
    """the same let down until its chest and its hips lie on the ground, its hind legs folded under it"""
    d = dict(d)
    points = np.concatenate([b.trunk, b.thigh])
    rest = b.p[points][:, 2]
    mid = (b.at["pelvis"][2] + b.at["chest"][2]) / 2
    for _ in range(12):
        q = build(b, d)
        h = heights(b, q.world(), points) + sunk * b.tall
        front, rear = h[rest > mid].min(), h[rest <= mid].min()
        long = b.at["chest"][2] - b.at["pelvis"][2]
        if tilt:
            d["y"] = d.get("y", 0) - min(front, rear) / b.tall * 0.9
            d["pitch"] = np.clip(d.get("pitch", 0) + np.degrees((front - rear) / (long * 1.6)) * 0.6, -most, most)
        else:
            d["y"] = d.get("y", 0) - min(front, rear) / b.tall
        if tuck:
            d.update(tucked(b, q, back))
    return d


def elbows(b, d, high=0.10):
    """its forelegs put so far ahead that the elbows come down beside the chest"""
    for z in np.arange(0.15, 0.9, 0.02):
        q = build(b, {**d, "f.z": z})
        if max(q.joint(b.legs(leg)[1])[1] for leg in ("fore_l", "fore_r")) < high * b.tall:
            break
    return {**d, "f.z": float(z)}


def above(b, d, sunk=0.02):
    """a posture lifted where its trunk or its tail would be in the ground"""
    q = build(b, d)
    low = heights(b, q.world(), np.concatenate([b.trunk, b.thigh])).min() + sunk * b.tall
    if low < 0:
        d = {**d, "y": d.get("y", 0) - low / b.tall}
        q = build(b, d)
    for _ in range(12):
        low = heights(b, q.world(), b.brush).min() + 0.01 * b.tall
        if low >= 0:
            break
        d = {**d, "tail": d.get("tail", 0) + 7}
        q = build(b, d)
    return d


def over(b, local, turns):
    """Turns of single bones on top of a frame: {bone: turn as the bone above it sees it}"""
    out = local.copy()
    for n, r in turns.items():
        if not b.has(n):
            continue
        i = b.i(n)
        j = out[i, :, :3] @ b.at[n] + out[i, :, 3]
        out[i, :, :3] = r @ out[i, :, :3]
        out[i, :, 3] = j - out[i, :, :3] @ b.at[n]
    return out


def small(b, d):
    """the numbers of `alive` as turns to lay over a motion that came along"""
    g = lambda k: d.get(k, 0.0)  # noqa: E731
    necks = [n for n in ("neck", "neck2", "neck3") if b.has(n)]
    out = {n: ry(g("necky") / len(necks)) @ rx(g("neck") / len(necks)) for n in necks}
    out["head"] = ry(g("heady")) @ rx(g("head")) @ rz(g("headr"))
    out["spine2"], out["chest"] = rx(g("spine2")), rx(g("chest"))
    out["jaw"] = ry(g("jawy")) @ rx(g("jaw"))
    for s, o in SIDES.items():
        out[f"ear_{s}"] = ry(o * g("eart")) @ rx(-g("ear") - g(f"ear{s}"))
        out[f"lid_{s}_u"] = rx(g("lid"))
    for k, n in enumerate([n for n in b.names if n.startswith("tail")]):
        out[n] = ry(g("taily" if k == 0 else "tailyc")) @ rx(g("tail" if k == 0 else "tailc"))
    return out


def dry(b, world, rate, loops):
    """The same with nothing in the ground that would not sink there: feet are lifted onto it, each by as much as it is under it, and
    the neck turned up where the head or the throat is."""
    world, tall = np.array(world, float), b.tall
    under_ = {n: [b.i(k) for k in b.names if n in chain(b, k)] for n in b.names}

    def even(need):
        # Lifted a little before and after it is needed, so that nothing jerks.
        wide, soft = max(int(round(0.10 * rate)), 1) * 2 + 1, 0.05 * rate
        ends = need[:-1] if loops else need
        out = np.maximum(ends, gaussian_filter1d(maximum_filter1d(ends, wide, mode="wrap" if loops else "nearest"), soft, mode="wrap" if loops else "nearest"))
        return np.append(out, out[0]) if loops else out

    def turned(k, bone, r):
        j = world[k, b.i(bone), :3, :3] @ b.at[bone] + world[k, b.i(bone), :3, 3]
        for i in under_[bone]:
            world[k, i, :3, :3], world[k, i, :3, 3] = r @ world[k, i, :3, :3], r @ (world[k, i, :3, 3] - j) + j

    def joint(k, bone):
        return world[k, b.i(bone), :3, :3] @ b.at[bone] + world[k, b.i(bone), :3, 3]

    necks = [n for n in ("neck", "neck2", "neck3", "head", "jaw") if b.has(n)]
    face = np.flatnonzero((b.w[:, [b.i(n) for n in necks[1:]]].sum(1) > 0.7) & (b.part == 0))
    need = even(np.array([max(0.0, -heights(b, w, face).min() - 0.006 * tall) for w in world]))
    if need.max() > 0.01 * tall:
        for k in np.flatnonzero(need > 1e-4):
            for _ in range(4):
                low = heights(b, world[k], face)
                lacks = need[k] if _ == 0 else -low.min() - 0.006 * tall
                if lacks < 1e-4:
                    break
                at = b.p[face[low.argmin()]]
                m = world[k, b.i("head")]
                far = np.linalg.norm((m[:3, :3] @ at + m[:3, 3] - joint(k, "neck"))[[0, 2]])
                side = world[k, b.i("neck"), :3, :3] @ V(1, 0, 0)
                turned(k, "neck", about(side, -np.arcsin(np.clip(lacks / max(far, 0.1 * tall), 0, 0.5))))
    for leg in ("fore_l", "fore_r", "hind_l", "hind_r"):
        own = [n for n in b.names if n.startswith(leg + "_")]
        foot = np.flatnonzero(b.w[:, [b.i(n) for n in own[3:]]].sum(1) > 0.6)
        need = even(np.array([max(0.0, -heights(b, w, foot).min() - 0.003 * tall) for w in world]))
        for k in np.flatnonzero(need > 2e-4):
            p, q, r = joint(k, own[0]), joint(k, own[1]), joint(k, own[-1])
            to, back = r + V(0, need[k], 0), world[k, [b.i(n) for n in under_names(b, own[-1])], :3, :3].copy()
            thigh, shin, was = np.linalg.norm(q - p), np.linalg.norm(r - q), np.linalg.norm(r - p)
            far = np.clip(np.linalg.norm(to - p), abs(thigh - shin) * 1.001, (thigh + shin) * 0.9995)
            angle = lambda z: np.arccos(np.clip((thigh ** 2 + shin ** 2 - z ** 2) / (2 * thigh * shin), -1, 1))  # noqa: E731
            turned(k, own[1], about(np.cross(q - p, r - q), angle(was) - angle(far)))
            a, c = joint(k, own[-1]) - p, to - p
            turned(k, own[0], about(np.cross(a, c), np.arccos(np.clip(a @ c / (np.linalg.norm(a) * np.linalg.norm(c)), -1, 1))))
            # The foot stays as it was turned.
            r = joint(k, own[-1])
            for n, m in zip(under_names(b, own[-1]), back):
                turn = m @ world[k, b.i(n), :3, :3].T
                world[k, b.i(n), :3, :3], world[k, b.i(n), :3, 3] = m, turn @ (world[k, b.i(n), :3, 3] - r) + r
    return world


def chain(b, bone):
    """a bone and all it hangs on"""
    out = []
    while bone:
        out.append(bone)
        bone = b.up[bone]
    return out


def under_names(b, bone):
    return [n for n in b.names if bone in chain(b, n)]


def about(axis, angle):
    """a turn about an axis"""
    long = np.linalg.norm(axis)
    return np.eye(3) if long < 1e-12 else Rotation.from_rotvec(axis / long * angle).as_matrix()


class Maker:
    """Collects the clips of one animal."""

    def __init__(self, b, to):
        self.b, self.to, self.made = b, Path(to) / "anims", {}
        # What is only laid over something else stands on nothing.
        self.laid = ("voice", "call", "bark", "cry", "twitch", "swish", "bend_l", "bend_r", "none")
        self.to.mkdir(parents=True, exist_ok=True)

    def put(self, what, world, rate=FPS, loops=True, travel=0.0, marks=()):
        """world: (frames, bones, 4, 4); of a loop the last frame is the first again"""
        b = self.b
        local = locals_(b, np.asarray(world))
        if loops:
            local = closed(b, local)
        if what not in self.laid:
            local = locals_(b, dry(b, worlds(b, local), rate, loops))
        write_clip(self.to / f"{b.name}_{what}.e3a", f"{b.name}_{what}", b, local, rate, loops, (0, 0, travel), marks)
        self.made[what] = dict(local=local, rate=rate, loops=loops, travel=travel, marks=list(marks), long=(len(local) - 1) / rate)
        return self.made[what]

    def pose(self, what, long, f, loops=True, travel=0.0, marks=(), rate=FPS, low=False):
        """`low`: it goes to the ground or is on it, and nothing may go into it"""
        n = max(int(round(long * rate)), 4)
        rows = [f(long * i / n) for i in range(n + 1)]
        if low:
            safe = [above(self.b, d) for d in rows]
            # What had to be lifted is lifted for its neighbours too, so that nothing jumps.
            for k in ("y", "tail"):
                more = np.array([a.get(k, 0) - d.get(k, 0) for a, d in zip(safe, rows)])
                if more.any():
                    more = np.maximum(more, gaussian_filter1d(maximum_filter1d(more, 7), 2.5))
                    rows = [{**d, k: d.get(k, 0) + x} for d, x in zip(rows, more)]
        return self.put(what, [build(self.b, d).world() for d in rows], n / long, loops, travel, marks)

    def gait(self, what, world, seconds, speed=None):
        """a stride that loops; its speed is what its feet say, unless it mostly flies"""
        world = np.asarray(world)
        if len(world) < 22:
            world = finer(self.b, worlds(self.b, closed(self.b, locals_(self.b, world))), 2)
        rate = (len(world) - 1) / seconds
        flies, speed = speed is not None, speed or pace(self.b, world, rate)
        self.put(what, world, rate, True, speed * seconds, falls(self.b, world, rate))
        self.made[what].update(speed=speed, flies=flies)
        return speed

    def native(self, what, clip, loops=True, a=0, e=None, rate=FPS, life=None, travel=0.0, marks=(), still=False):
        """a clip that came along, with something laid over it; `still` takes its body from the first frame only"""
        b = self.b
        w = b.moves[clip]["world"][a:e] if isinstance(clip, str) else clip
        if still:
            w = np.repeat(w[:1], still, 0)
        local = locals_(b, w)
        if life:
            local = np.array([over(b, x, small(b, life(i / rate))) for i, x in enumerate(local)])
        return self.put(what, worlds(b, local), rate, loops, travel, marks)

    def extra(self, what, long, f, loops=False, rate=FPS):
        """only what is laid over something else: f(t) -> {bone: turn}"""
        n = max(int(round(long * rate)), 4)
        none = np.tile(np.eye(4)[:3], (len(self.b.names), 1, 1))
        return self.put(what, worlds(self.b, np.array([over(self.b, none, f(long * i / n)) for i in range(n + 1)])), n / long, loops)


def ready(b):
    """what the makers of motions ask about"""
    # The hare rests folded up.
    b.tall = 0.20 if b.name == "zajic" else b.at["pelvis"][1]
    b.holds = {}
    body = [b.i(n) for n in BODY[:4] if b.has(n)]
    t = np.flatnonzero((b.w[:, body].sum(1) > 0.7) & (b.part == 0))
    b.trunk = t[:: max(len(t) // 700, 1)]
    t = np.flatnonzero((b.w[:, [b.i("hind_l_1"), b.i("hind_r_1")]].sum(1) > 0.6) & (b.part == 0))
    b.thigh = t[:: max(len(t) // 200, 1)]
    # Where the tail is set on goes with the rump; the rest may be laid down.
    tail = [b.i(n) for n in b.names if n.startswith("tail")]
    t = np.flatnonzero((b.w[:, body + tail[:1]].sum(1) > 0.9) & (b.w[:, tail[0]] > 0.1) & (b.p[:, 2] > b.at["tail"][2] - 0.10 * b.tall) & (b.part == 0))
    b.root = t[:: max(len(t) // 150, 1)]
    t = np.flatnonzero((b.w[:, tail[1:]].sum(1) > 0.9) & (b.part == 0))
    b.brush = t[:: max(len(t) // 200, 1)]
    face = [b.i(n) for n in b.names if n.startswith(("head", "jaw", "nose", "mouth", "tongue"))]
    t = np.flatnonzero((b.w[:, face].sum(1) > 0.8) & (b.part == 0))
    b.face = t[:: max(len(t) // 500, 1)]
    if "mouth" in b.spec:
        b.holds["jaw"] = rx(b.spec["mouth"]["shut"])
    b.breath = {"zajic": 0.9, "vlk": 0.38, "jelen": 0.34, "krava": 0.36}.get(b.name, 0.5)
    return b


# ---------------------------------------------------------------- the wolf

STAGGER = {"fl.z": 0.03, "fr.z": -0.03, "hl.z": -0.10, "hr.z": 0.08}


def wolf(m, deer):
    b = m.b
    # It came with its mouth open and its tail out; its howl begins with both at rest.
    calm = locals_(b, b.moves["wolf_wolf_howl"]["world"][:1])[0]
    b.holds = {n: calm[b.i(n), :, :3] for n in b.names if n.startswith(("jaw", "tail", "ear", "lid", "mouth", "nose", "tongue", "eye"))}
    stand = add(STAGGER, {"neck": 4, "head": 2})
    life = alive(b, 10, 11, 26, 16, tail=5)
    m.pose("stand", 10, lambda t: add(stand, life(t)))
    a = alive(b, 5, 21, 9, 12, tail=2, sway=0.4, pitch=3, every=1.9, breath=0.6)
    m.pose("alert", 5, lambda t: add(STAGGER, {"neck": -30, "head": 23, "ear": -8, "tail": 14, "y": 0.006, "z": 0.02}, a(t)))

    # It holds the food down, tears and looks up.
    down = snout(b, {"f.z": 0.16, "fl.z": 0.07, "f.x": 0.05, "f.s": 10, "hl.z": -0.12, "hr.z": 0.04, "y": -0.07, "z": -0.05, "pitch": 9, "spine1": 2, "chest": 5, "head": 12, "ear": 8, "tail": -4}, 0.02)
    up = {**down, "neck": 8, "head": 10, "ear": -6, "jaw": 4}
    e = alive(b, 9, 31, 7, 14, tail=4, sway=0.6)

    pulls = (1.1, 1.5, 3.2, 3.55, 3.9, 5.2)

    def eats(t):
        k = smooth((t - 6.1) / 0.5) * (1 - smooth((t - 7.9) / 0.6))
        pull = sum(np.exp(-((t - c) / 0.16) ** 2) for c in pulls)
        chew = 0.5 - 0.5 * np.cos(TAU * 2.6 * t)
        return add(part(down, up, k), {"z": -0.035 * pull, "neck": -9 * pull, "head": 8 * pull, "headr": 9 * pull * np.sin(t * 9), "jaw": chew * (9 if k < 0.5 else 6) * (1 - min(pull, 1))}, e(t))
    m.pose("eat", 9, eats, marks=bites([c - 0.08 for c in pulls], [k / 1.3 for k in range(1, 12)], "gnaw", "gnaw"))

    flat = {"h.s": lying(b, "hind", 86), "f.s": lying(b, "fore", 88)}
    lies = laid_down(b, {"h.x": 0.10, "h.k": 0.25, "h.y": 0.01, "f.z": 0.48, "f.x": 0.02, "neck": 2, "level": 0.6, "taily": 12, "tailyc": 10, "tailc": 16, **flat})
    lies = tail_down(b, elbows(b, lies))
    life = alive(b, 11, 41, 30, 16, tail=3, sway=0.0)
    m.pose("lie", 11, lambda t: add(lies, life(t)))
    # Asleep it lies over one hip, its head down beside its paws and its tail round it.
    curl = laid_down(b, {"spine1y": 9, "spine2y": 11, "chesty": 11, "necky": 42, "heady": 12, "f.b": 1, "h.x": 0.10, "h.k": 0.25, "h.y": 0.01, "f.z": 0.44, "lid": 46, "level": 0.3, "ear": 10, "taily": -34, "tailyc": -24, "tailc": 14, **flat})
    curl = tail_down(b, snout(b, elbows(b, curl), 0.01, lo=0, hi=90))
    br = alive(b, 10, 51, 0, 9, breath=0.22, tail=0, sway=0)
    m.pose("sleep", 10, lambda t: add(curl, {k: v * 1.4 for k, v in br(t).items() if k != "lid"}))

    # Hips first, elbows after; up the other way.
    sits = tail_down(b, seated(b, {"spine1": 5, "spine2": 7, "chest": 9, "neck": 8, "level": 0.7, "h.x": 0.06, "h.k": 0.25, "h.s": flat["h.s"], "tailc": 18}))
    half = part(sits, lies, 0.55)
    m.pose("down", 2.3, Keys([(0, stand), (0.3, {**stand, "neck": 20, "y": -0.05, "hl.z": 0.02, "hr.z": 0.10}), (1.05, sits), (1.35, sits), (1.9, half), (2.3, lies)]), False, low=True, marks=[(0.3, "step"), (0.9, "rustle"), (1.9, "rustle")])
    m.pose("up", 1.7, Keys([(0, lies), (0.35, add(lies, {"neck": -14, "y": 0.03})), (0.85, {**part(lies, stand, 0.55), "f.z": 0.16, "f.s": -12, "h.s": -36, "pitch": -7, "neck": -6}), (1.25, {**stand, "y": -0.04, "f.z": 0.08, "neck": 10}), (1.7, stand)]), False, low=True, marks=[(0.3, "rustle"), (0.85, "step"), (1.25, "step")])

    m.gait("walk", native(b, "wolf_wolf_walkfast_f"), 0.96)
    m.gait("trot", borrow(b, deer, "trot", 0.70, 0.66, 0.85, more=wags(26, 4)), 0.50)

    m.gait("run", borrow(b, deer, "sprint", 1.22, 0.85, 0.9, more=folds(1.0, 62)), 0.36)
    # Its head stays up as long as the longest howl (`after` in tools/make_fauna.py of the engine is when it has come up).
    w = native(b, "wolf_wolf_howl")
    t = np.concatenate([np.arange(0, 42), np.linspace(42, 138, 126, endpoint=False), np.arange(138, len(w))])
    i = np.minimum(t.astype(int), len(w) - 2)
    m.native("howl", np.array([np.vstack([blend(b, w[a, :, :3], w[a + 1, :, :3], k).transpose(1, 0, 2), w[:1, :, 3]]).transpose(1, 0, 2) for a, k in zip(i, t - i)]), False, life=alive(b, 7.04, 61, 0, 5, tail=0))
    m.gait("sneak", borrow(b, deer, "sneak", more=creeps(0.10, 16)), 1.9)

    snap = {"z": 0.16, "y": -0.05, "pitch": 2, "neck": 26, "head": -26, "ear": 26, "f.z": 0.14, "fl.z": 0.1, "hl.z": -0.16, "hr.z": -0.02}
    m.pose("bite", 0.55, Keys([(0, stand), (0.10, {**stand, "z": -0.05, "y": -0.05, "jaw": 20, "neck": 8, "head": -16, "ear": 20}), (0.20, {**snap, "jaw": 30}), (0.27, snap), (0.37, add(snap, {"headr": 16, "z": -0.05})), (0.55, stand)]), False, marks=[(0.25, "snap")])
    shakes(m, stand, 1.7)
    leaps(m, stand)
    flinch(m, stand)
    rounds(m, deer, 1.15, 0.9)
    bends(m, 1.3)
    calls(m, 20, call=dict(neck=8, head=3, ear=24, shakes=0.5), cry=dict(neck=10, head=5, ear=30))
    ears(m)


def again_from(q, n):
    """what hangs on a bone follows it"""
    b = q.b
    for k in b.names[b.i(n) + 1:]:
        if k in q.on and not k.startswith(("fore", "hind")):
            q.set(k, q.on[k][0])


def wags(up, size, beats=2):
    """the tail lifted so much, and a wave along it"""
    def f(q, u):
        tails = [n for n in q.b.names if n.startswith("tail")]
        turn = rx(up)
        for k, n in enumerate(tails):
            turn = turn @ rx(size * np.sin(TAU * beats * u - 0.8 * k))
            q.set(n, turn @ q.get(n)[0])
    return f


def folds(much, tail=None, at=0.62, ears=16):
    """A gallop of one that hunts: its back folds when the hind legs come under it and stretches after."""
    def f(q, u):
        b, k = q.b, np.cos(TAU * (u - at))
        for n, a in (("pelvis", -9), ("spine1", -3), ("spine2", 4), ("chest", 9), ("neck", 4), ("neck2", 2), ("neck3", 1), ("head", 0)):
            if b.has(n):
                q.set(n, rx(a * k * much) @ q.get(n)[0], q.joint("pelvis") if n == "pelvis" else None)
        again_from(q, "head")
        for s in "lr":
            if b.has(f"ear_{s}"):
                q.set(f"ear_{s}", rx(-ears) @ q.get(f"ear_{s}")[0])
        if tail is not None:
            for n in [n for n in b.names if n.startswith("tail")]:
                q.on.pop(n, None)
                q.turn(n, b.holds.get(n, np.eye(3)))
            wags(tail, 5, 1)(q, u)
    return f


def creeps(low, neck):
    """a low body and a low head: for going near someone"""
    def f(q, u):
        b = q.b
        q.set("pelvis", q.get("pelvis")[0], q.joint("pelvis") - V(0, low * b.tall, 0))
        again_from(q, "pelvis")
        bows(q, neck)
    return f


def bows(q, neck, head=None):
    """its neck so much lower, its head still looking ahead"""
    necks = [n for n in ("neck", "neck2", "neck3") if q.b.has(n)]
    for k, n in enumerate(necks):
        q.set(n, rx(neck * (k + 1) / len(necks)) @ q.get(n)[0])
    r = q.on["head"][0] if "head" in q.on else q.get("head")[0]
    q.set("head", rx(0 if head is None else head) @ r)
    again_from(q, "head")


# ---------------------------------------------------------------- what all do

def bites(tears, chews, tear="tear", chew="chew", apart=0.3):
    """marks of what is torn off, and of the jaws that close on it where nothing is torn just then"""
    return sorted([(max(t, 0.01), tear) for t in tears] + [(t, chew) for t in chews if all(abs(t - u) > apart for u in tears)])


def shakes(m, stand, long, much=1.0):
    """as if out of water: from the head to the tail"""
    def f(t):
        k = smooth(t / 0.25) * (1 - smooth((t - long + 0.45) / 0.4))
        w = lambda lag: np.sin(TAU * 5.2 * t - lag) * k * much  # noqa: E731
        return add(stand, {"headr": 26 * w(0), "neckr": 14 * w(0.5), "chestr": 9 * w(1.1), "roll": 7 * w(2.0), "earl": 30 * w(0.4), "earr": -30 * w(0.4), "taily": 26 * w(2.8), "tailyc": 14 * w(3.3),
                           "y": -0.03 * k, "f.x": 0.03 * k, "h.x": 0.03 * k, "neck": 14 * k, "lid": 40 * k})
    # The flaps of the recording go on for three of these.
    m.pose("shake", long, f, False, rate=60, marks=[(t, "shake") for t in np.arange(0.14, long - 0.7, 3 / 5.2)] or [(0.14, "shake")])


def flinch(m, stand):
    """something hit it"""
    hurt = {"y": -0.10, "roll": 7, "chestr": 5, "chesty": 12, "necky": 24, "heady": 18, "neck": 12, "ear": 34, "jaw": 10, "fl.z": 0.05, "hr.z": 0.10}
    m.pose("hit", 0.6, Keys([(0, stand), (0.11, add(stand, hurt)), (0.24, add(stand, {k: v * 0.55 for k, v in hurt.items()})), (0.6, stand)]), False)


def ears(m):
    """laid over anything: an ear jerks"""
    def f(side, size):
        return lambda t: {f"ear_{side}": rx(-size * np.sin(np.pi * np.clip(t / 0.42, 0, 1)) * np.sin(TAU * t / 0.21 + 0.6))}
    m.extra("twitch", 0.42, f("l", 24))


def calls(m, opens, **poses):
    """Laid over anything while it lifts its voice: `voice` is the mouth as wide open as it gets, by so many degrees, and goes along with what is heard of it. The other poses are how
    it holds its neck and head for it: numbers as in `build`, `shakes` is a quiver."""
    b = m.b
    necks = [n for n in ("neck", "neck2", "neck3") if b.has(n)]
    m.extra("voice", 1.0, lambda t: {"jaw": rx(opens), **({"nose": rx(-opens * 0.12)} if b.has("nose") else {})}, True)
    for what, to in poses.items():
        def f(t, to=to):
            # It is not held stiffly.
            sway, q = np.sin(TAU * t / 2.4), to.get("shakes", 0) * np.sin(TAU * 10 * t)
            turns = {n: rx((to.get("neck", 0) + 0.8 * sway) / len(necks)) for n in necks}
            turns["head"] = rx(to.get("head", 0) + 1.2 * np.sin(TAU * t / 1.2 + 1) + q)
            for s in "lr":
                if b.has(f"ear_{s}"):
                    turns[f"ear_{s}"] = rx(-to.get("ear", 0) + q)
            return turns
        m.extra(what, 2.4, f, True)


def turning(m, stand, round_, long, lift=0.07):
    """Turns on the spot step by step: a foot that stands stays where it is while the body comes round over it, `round_` degrees in a stride."""
    b = m.b
    # A hind foot, the front one of its side, and the same on the other.
    first = {"hind_l": 0.0, "fore_l": 0.25, "hind_r": 0.5, "fore_r": 0.75}
    stands = 0.74
    for name, way in (("turn_l", 1), ("turn_r", -1)):
        def f(t, way=way):
            u = t / long
            out = {"necky": way * 16, "heady": way * 6, "chesty": way * 4, "spine2y": way * 3, "spine1y": way * 2}
            for leg, off in first.items():
                k, s = SHORT[leg], SIDES[leg[-1]]
                own = lambda c: stand.get(f"{k[0]}.{c}", 0.0) + stand.get(f"{k}.{c}", 0.0)  # noqa: B023, E731
                at = b.at[b.legs(leg)[3]] + V(s * own("x"), 0, own("z")) * b.tall
                v = (u - off) % 1.0
                if v < stands:
                    a, up = round_ * stands * (0.5 - v / stands), 0.0
                else:
                    w = (v - stands) / (1 - stands)
                    a, up = round_ * stands * (smooth(w) - 0.5), np.sin(np.pi * w) ** 1.3
                go = ry(way * a) @ V(at[0], 0, at[2]) - V(at[0], 0, at[2])
                out.update({f"{k}.x": s * go[0] / b.tall, f"{k}.z": go[2] / b.tall, f"{k}.w": s * way * a, f"{k}.y": lift * up, f"{k}.s": 22 * up, f"{k}.p": 30 * up})
                # The weight goes to the other side before a foot is lifted.
                out["x"] = out.get("x", 0.0) - s * 0.012 * np.cos(TAU * (v - stands - 0.13))
            return add(stand, out, {"y": -0.012})
        m.pose(name, long, f, marks=[((off + stands + (1 - stands)) % 1.0 * long, "step") for off in sorted(first.values())])
        m.made[name]["turns"] = np.radians(round_) / long


def rounds(m, deer, long, much=1.0, stride=1.0):
    """Turns on the spot as the stag does: its head goes first, the body comes round after it step by step. Each clip is a quarter of a turn in `long` seconds and goes on without an end:
    the turn itself is taken out of it, the game turns the body. `stride`: how far it puts its feet beside what a deer does."""
    b = m.b
    for name, clip, a, e, way in (("turn_l", "trans_turnl", 7, 40, 1), ("turn_r", "trans_turnr", 10, 44, -1)):
        w = deer.moves[clip]["world"][a:e + 1].copy()
        for i, k in enumerate(np.linspace(0, 1, len(w))):
            w[i, :, :3] = ry(-90 * way * k) @ w[i, :, :3]
        deer.moves[name] = {**deer.moves[clip], "world": w}
        w = native(b, name) if b is deer else borrow(b, deer, name, stride, 0.9, much, stride)
        rate = (len(w) - 1) / long
        marks = []
        for leg in LEGS:
            n = b.legs(leg)[3]
            high = (np.einsum("fij,j->fi", w[:, b.i(n), :3, :3], b.at[n]) + w[:, b.i(n), :3, 3])[:, 1] - b.at[n][1]
            marks += [(i / rate, "step") for i in range(1, len(high)) if high[i] < 0.025 * b.tall <= high[i - 1]]
        m.put(name, w, rate, True, marks=sorted(marks))
        m.made[name]["turns"] = np.radians(90) / long


def bends(m, much=1.0):
    """laid over its gaits: its back and neck go into a bend"""
    parts = {"spine1": 4, "spine2": 5, "chest": 5, "neck": 7, "neck2": 6, "neck3": 5, "head": 4}
    for name, way in (("bend_l", 1), ("bend_r", -1)):
        m.extra(name, 0.5, lambda t, way=way: {"pelvis": rz(way * 3 * much), **{n: ry(way * k * much) for n, k in parts.items() if m.b.has(n)}}, True)


def leaps(m, stand, much=1.0, long=0.8):
    """over something: off the hind legs, all four drawn up, down on the front ones; the game carries the body"""
    up = {"pitch": -24 * much, "spine1": 2, "spine2": 4, "chest": 5, "neck": 10, "level": 0.7, "ear": 14, "tail": 26}
    rows = [(0.0, {"pitch": -5, "y": -0.10, "h.z": 0.02, "f.z": 0.04, "neck": 4, "level": 0.5}),
            (0.14, {**up, "f.z": 0.30, "f.y": 0.46, "f.s": 52, "f.p": 60, "h.z": -0.42, "h.y": -0.02, "h.s": 24, "h.p": 30}),
            (0.30, {**up, "pitch": -13 * much, "f.z": 0.30, "f.y": 0.44, "f.s": 62, "f.p": 76, "h.z": -0.44, "h.y": 0.20, "h.s": 42, "h.p": 52}),
            (0.48, {"pitch": 3, "spine1": -2, "spine2": 5, "chest": 7, "neck": 4, "level": 0.7, "ear": 14, "tail": 20, "f.z": 0.32, "f.y": 0.28, "f.s": 24, "f.p": 34, "h.z": 0.04, "h.y": 0.34, "h.s": 30, "h.p": 52}),
            (0.64, {"pitch": 17 * much, "spine2": 2, "chest": 2, "neck": -8, "level": 0.8, "tail": 16, "f.z": 0.20, "f.y": -0.04, "f.s": -6, "f.p": 2, "h.z": 0.20, "h.y": 0.34, "h.s": 20, "h.p": 44}),
            (0.80, {"pitch": 7, "y": -0.09, "neck": -2, "level": 0.5, "f.z": -0.10, "f.s": 14, "h.z": 0.20, "h.y": 0.03, "h.s": -4})]
    m.pose("leap", long, Keys([(t * long / 0.8, r) for t, r in rows]), False)



# ---------------------------------------------------------------- the deer

def recentred(b, world):
    """a clip that wanders off kept in its place"""
    i = b.i("pelvis")
    p = np.einsum("fij,j->fi", world[:, i, :3, :3], b.at["pelvis"]) + world[:, i, :3, 3]
    off = p - p[:1]
    off[:, 1] = 0
    out = world.copy()
    out[:, 1:, :3, 3] -= off[:, None]
    return out


def stag(m, _=None):
    b = m.b
    stand = add(STAGGER, {"neck": -6, "head": 4})
    life = alive(b, 10.66, 11, 34, 26, tail=7, pitch=9, every=2.6)
    w = b.moves["stand_breathing_01"]["world"]
    m.native("stand", np.concatenate([w[:-1], w]), life=life)
    chew = alive(b, 6, 31, 8, 24, tail=6, pitch=3, every=2.4)
    shut = [(0.75 + k) / 1.5 - 0.05 for k in range(9)]
    m.native("eat", "stand_eating_01", a=46, e=46 + 181, marks=bites(shut[::3], shut), life=lambda t: {**chew(t), "jaw": 3 + 3 * np.sin(TAU * 1.5 * t), "jawy": 2.5 * np.cos(TAU * 1.5 * t)})
    a = alive(b, 5, 21, 12, 20, tail=3, sway=0.3, pitch=2, every=1.7, breath=0.6)
    m.pose("alert", 5, lambda t: add(STAGGER, {"neck": -30, "head": 22, "level": 0.5, "ear": -12, "tail": 10, "y": 0.012, "z": 0.015}, a(t)))
    life = alive(b, 10.66, 41, 26, 26, tail=4, sway=0, pitch=7)
    w = worlds(b, closed(b, locals_(b, recentred(b, b.moves["take_001"]["world"]))))
    m.native("lie", np.concatenate([w[:-1], w]), marks=[((0.75 + k) / 1.03 - 0.12, "cud") for k in range(10)], life=lambda t: {**life(t), "jaw": 2.4 + 2.4 * np.sin(TAU * 1.03 * t), "jawy": 4 * np.cos(TAU * 1.03 * t)})
    br = alive(b, 5.33, 51, 0, 10, tail=0, sway=0)
    m.native("sleep", recentred(b, b.moves["lying_idle_02"]["world"]), life=lambda t: {**br(t), "lid": 30})
    m.native("down", "trans_stand_to_lying", False, marks=[(0.3, "step"), (1.2, "rustle"), (2.2, "rustle")])
    m.native("up", "trans_lying_to_stand", False, marks=[(0.3, "rustle"), (1.6, "step"), (2.3, "step")])
    m.gait("walk", native(b, "walkslow"), 1.33)
    m.gait("pace", native(b, "walk"), 0.98)
    # It goes at 7 m/s as it came: a quieter one beside it.
    m.gait("trot", borrow(b, b, "trot", 0.64, 0.8, 0.8), 0.62)
    m.gait("run", native(b, "run"), 0.42)
    m.gait("sprint", native(b, "sprint"), 0.36)
    m.native("hit", "hit_stand_l01", False, e=40, rate=45)
    # Off in fright: it throws itself forward from where it stands.
    m.native("start", "trans_stand_to_run", False, marks=[(0.05, "step")])
    # On its way from something it does not trust: stiff and high on its legs, its head up.
    m.gait("sneak", borrow(b, b, "walkslow", 0.86, 1.5, 0.7, more=lambda q, u: bows(q, -24 + 2 * np.cos(TAU * 2 * u), 8)), 1.5)
    shakes(m, stand, 1.5, 0.8)
    leaps(m, stand, 0.9, 0.9)
    rounds(m, b, 1.45)
    bends(m)
    stamps(m, {**STAGGER, "neck": -30, "head": 22, "level": 0.5, "ear": -12, "tail": 10, "y": 0.012, "z": 0.015})
    licks_flank(m, stand)
    # A roaring stag stretches its neck ahead and lays the antlers back.
    calls(m, 21, call=dict(neck=15, head=-30, ear=22), bark=dict(neck=-5, head=-5), cry=dict(neck=-10, head=-18, ear=24))
    ears(m)


def stamps(m, alert):
    """It is not sure of something and stamps at it, twice, its head high; that makes others show themselves."""
    up = {"fl.y": 0.20, "fl.z": 0.07, "fl.s": 52, "fl.p": 46, "x": -0.014, "z": -0.012, "neck": -3}
    down = {"fl.z": 0.03, "y": -0.010, "neck": 4, "head": -3, "chest": 1}
    rows = [(0.0, {}), (0.34, up), (0.50, {**up, "fl.y": 0.22}), (0.60, down), (0.78, {"fl.z": 0.03}), (1.05, up), (1.17, {**up, "fl.y": 0.21}), (1.27, down), (1.5, {"fl.z": 0.02}), (1.9, {})]
    m.pose("stamp", 1.9, Keys([(t, add(alert, r)) for t, r in rows]), False, marks=[(0.59, "stamp"), (1.26, "stamp")])


def licks_flank(m, stand):
    """Its neck bent round, it licks and nibbles its side, and comes back."""
    b = m.b
    there = {"necky": 84, "heady": 34, "chesty": 11, "spine2y": 7, "spine1y": 4, "neck": 20, "head": 12, "headr": 10, "x": 0.01, "fl.z": 0.02, "ear": 16, "lid": 14}

    def f(t):
        k = smooth(t / 0.95) * (1 - smooth((t - 3.9) / 1.0))
        u = smooth((t - 0.8) / 0.3) * (1 - smooth((t - 3.8) / 0.3))
        lick = np.sin(TAU * 1.9 * t)
        return add(stand, {n: v * k for n, v in there.items()}, {"neck": 5 * lick * u, "head": -7 * lick * u, "jaw": (5 - 5 * np.cos(TAU * 1.9 * t)) * u, "necky": 5 * np.sin(TAU * 0.35 * t) * u})
    m.pose("groom", 5.0, f, False, marks=[(t, "chew") for t in np.arange(1.1, 3.8, 1 / 1.9)])
    assert b.has("neck3")


# ---------------------------------------------------------------- the cow

def kneeling(b, q, ahead=0.10):
    """forelegs folded under the chest: the knee on the ground, the foot back beside it"""
    n = b.legs("fore_l")
    low = np.linalg.norm(b.at[n[3]] - b.at[n[2]])
    return (q.joint(n[0])[2] + ahead * b.tall - low - b.at[n[3]][2]) / b.tall


def cow(m, deer):
    b = m.b
    stand = add(STAGGER, {"neck": 10, "head": 4, "level": 0.0})
    life = alive(b, 12, 11, 20, 30, tail=5, pitch=5, every=3.0)
    swish = lambda t, at, k=1.0: (lambda e: {"taily": 46 * k * e * np.sin(TAU * 0.9 * (t - at)), "tailyc": 22 * k * e * np.sin(TAU * 0.9 * (t - at) - 1.1), "tail": 10 * e})(np.exp(-((t - at - 0.9) / 0.75) ** 2))  # noqa: E731
    cud = lambda t, r=1.0, k=1.0: {"jaw": k * (3.2 - 3.2 * np.cos(TAU * r * t)), "jawy": k * 6 * np.sin(TAU * r * t)}  # noqa: E731
    m.pose("stand", 12, lambda t: add(stand, life(t), swish(t, 2.1), swish(t, 7.8, -1.0)))
    a = alive(b, 6, 21, 12, 22, tail=2, sway=0.4, pitch=2, every=2.2, breath=0.5)
    m.pose("alert", 6, lambda t: add(STAGGER, {"neck": -20, "head": 20, "ear": -10, "y": 0.005}, a(t)))

    graze = snout(b, {"fl.z": 0.27, "fr.z": -0.17, "f.a": 1.0, "hl.z": -0.08, "hr.z": 0.06, "y": -0.03, "pitch": 5, "spine1": 1, "spine2": 3, "chest": 9, "head": -34, "level": 0.0}, 0.05)
    e = alive(b, 8, 31, 6, 26, tail=5, sway=0.8, pitch=2, every=2.0)

    def grazes(t):
        # Its near foot stands ahead on the left.
        side = 13 * np.sin(TAU * t / 8) - 5
        tear = np.sin(TAU * 1.0 * t)
        return add(graze, {"necky": side, "heady": side * 0.4, "neck": 1.6 * tear, "head": -5 * max(tear, 0), "headr": 4 * np.sin(TAU * t / 8 + 1)}, cud(t, 1.0, 0.8), swish(t, 1.6), swish(t, 5.4, -1), e(t))
    # Its jaws close on the grass at every full second, and it jerks its head up; now and then it only chews.
    m.pose("eat", 8, grazes, marks=bites([0.02, 1.02, 2.02, 4.02, 5.02, 7.02], [3, 6]))

    flat = {"h.s": lying(b, "hind", 84), "f.s": lying(b, "fore", -84), "f.p": 84, "f.y": -0.012, "h.y": -0.035}
    on = {"h.x": 0.16, "h.k": 0.3, "f.x": 0.02, "neck": 8, "head": 4, "level": 0.35, "roll": 5, **flat}
    lies = on
    for _ in range(5):
        lies = laid_down(b, lies, back=-0.02)
        lies = {**lies, "f.z": kneeling(b, build(b, lies))}
    life = alive(b, 12, 41, 22, 30, tail=4, sway=0, pitch=4, every=3.0)
    m.pose("lie", 12, lambda t: add(lies, life(t), cud(t, 1.0) if t < 10.4 else cud(t, 1.0, 1 - smooth((t - 10.4) / 0.2) + smooth((t - 11.8) / 0.2))), marks=[(k - 0.15, "cud") for k in range(1, 11)])
    turned = snout(b, {**lies, "necky": 58, "heady": 30, "chesty": 9, "head": 18, "level": 0.2, "lid": 40, "ear": 14}, 0.05, lo=8)
    br = alive(b, 10, 51, 0, 16, breath=0.2, tail=0, sway=0)
    m.pose("sleep", 10, lambda t: add(turned, br(t)))

    # Down on its knees first, then the hips; up with the hips first.
    knees = {"pitch": 17, "y": -0.16, "z": 0.03, "neck": 12, "level": 0.5, **{k: v for k, v in lies.items() if k.startswith("f.")}, "hl.z": -0.02, "hr.z": 0.16}
    knees["f.z"] = kneeling(b, build(b, knees))
    near = add(part(knees, lies, 0.5), {"pitch": 7})
    m.pose("down", 4.2, Keys([(0, stand), (0.8, {**stand, "neck": 34, "y": -0.03, "fl.z": -0.02}), (1.7, knees), (2.3, add(knees, {"z": 0.02, "h.z": 0.05})), (3.2, near), (3.9, add(lies, {"y": 0.01})), (4.2, lies)]), False, low=True, marks=[(0.7, "step"), (1.5, "rustle"), (2.3, "step"), (3.3, "rustle")])
    m.pose("up", 3.4, Keys([(0, lies), (0.5, add(lies, {"neck": 10, "z": 0.03})), (1.3, add(knees, {"z": 0.05, "neck": 10})), (1.9, knees), (2.3, {**part(knees, stand, 0.5), "fl.z": 0.20, "f.s": 20, "f.p": 20}), (2.8, {**stand, "y": -0.03, "neck": 14}), (3.4, stand)]), False, low=True, marks=[(0.4, "rustle"), (1.8, "step"), (2.4, "step"), (2.8, "step")])

    def tail(up, side, beats):
        def f(q, u):
            for k, n in enumerate(n for n in b.names if n.startswith("tail")):
                q.turn(n, (rx(up) if k == 0 else np.eye(3)) @ rz(side * np.sin(TAU * beats * u - 0.7 * k)))
        return f
    bare = ("jaw", "ear", "lid", "tongue")
    nod = lambda low, t: lambda q, u: (bows(q, low + 3 * np.cos(TAU * 2 * u)), t(q, u))[0]  # noqa: E731
    m.gait("walk", borrow(b, deer, "walkslow", 1.18, 0.8, 0.8, more=nod(8, tail(3, 5, 1)), take=bare), 1.40)
    m.gait("trot", borrow(b, deer, "trot", 0.62, 0.8, 0.8, more=nod(2, tail(18, 5, 2)), take=bare), 0.78)
    m.gait("run", borrow(b, deer, "run", 0.72, 0.8, 0.85, more=nod(3, tail(58, 7, 1)), take=bare), 0.56)
    flinch(m, stand)
    shakes(m, stand, 1.3, 0.55)
    leaps(m, stand, 0.55, 0.9)
    rounds(m, deer, 2.3, 0.8, 0.7)
    bends(m, 0.7)
    ears(m)
    calls(m, 17, call=dict(neck=-9, head=-15, ear=14), cry=dict(neck=-14, head=-18, ear=26))
    sweep(m)


def sweep(m):
    """laid over anything: the tail goes at the flies"""
    tails = [n for n in m.b.names if n.startswith("tail")]

    def f(t):
        e = np.sin(np.pi * np.clip(t / 1.8, 0, 1)) ** 2
        return {n: rx(6 * e if k == 0 else 0) @ rz((44 if k == 0 else 20) * e * np.sin(TAU * 1.1 * t - 0.9 * k)) for k, n in enumerate(tails)}
    m.extra("swish", 1.8, f)


# ---------------------------------------------------------------- the hare

def hare(m, _=None):
    b = m.b
    sniff = lambda t, r=5.0: {"nose": 9 * np.sin(TAU * r * t)}  # noqa: E731
    life = alive(b, 9.0, 11, 22, 22, tail=3, sway=0, pitch=6, every=2.4)
    m.native("stand", "rabbit_rabbit_idle", e=271, life=life)
    m.gait("walk", native(b, "rabbit_rabbit_walkslow_f"), 0.72)

    e = alive(b, 6, 31, 9, 16, tail=2, sway=0, pitch=2, every=1.9)
    graze = snout(b, {"f.z": 0.06, "spine2": 2, "chest": 6, "head": 10, "ear": 12}, 0.01, hi=90)
    m.pose("eat", 6, lambda t: add(graze, {"neck": 1.5 * np.sin(TAU * t / 3), "necky": 12 * np.sin(TAU * t / 6), "jaw": 3.5 - 3.5 * np.cos(TAU * 4 * t), "jawy": 2 * np.sin(TAU * 4 * t)}, sniff(t), e(t)), marks=[(k / 2, "chew") for k in range(1, 12) if k % 4])

    # Up on its hind legs to see over the grass.
    tall = {"y": 0.10, "z": -0.12, "pitch": -44, "spine1": -3, "spine2": -3, "chest": -2, "neck": 12, "level": 0.9, "ear": -14, "f.b": 0, "f.y": 1.02, "f.z": -0.34, "f.s": 62, "f.p": 58, "h.z": 0.0}
    a = alive(b, 6, 21, 26, 18, tail=0, sway=0, pitch=3, every=1.5, breath=1.4)
    m.pose("alert", 6, lambda t: add(tall, sniff(t, 6), a(t)))
    m.pose("rise", 0.5, Keys([(0, {}), (0.12, {"y": -0.06, "pitch": 3, "ear": -8}), (0.38, add(tall, {"y": 0.05, "pitch": -4})), (0.5, tall)]), False)

    # Flat on the ground, its ears along its back: nobody sees it.
    flat = {"y": -0.09, "pitch": 1, "chest": 2, "neck": 2, "level": 0.7, "head": 4, "ear": 62, "f.z": 0.16, "lid": -4}
    fr = alive(b, 4, 61, 0, 3, tail=0, sway=0, breath=2.5)
    m.pose("freeze", 4, lambda t: add(flat, {k: v * 0.8 for k, v in fr(t).items()}))
    rest = {"y": -0.05, "chest": 1, "neck": -2, "level": 0.5, "ear": 30, "f.z": 0.08}
    li = alive(b, 10, 41, 18, 20, tail=0, sway=0, pitch=5, every=3)
    m.pose("lie", 10, lambda t: add(rest, sniff(t, 2.5), li(t)))
    br = alive(b, 8, 51, 0, 8, tail=0, sway=0, breath=0.6)
    m.pose("sleep", 8, lambda t: add(rest, {"neck": 14, "ear": 16, "lid": 40}, {k: v for k, v in br(t).items() if k != "lid"}))

    def washes(t):
        k = smooth(t / 0.45) * (1 - smooth((t - 3.0) / 0.45))
        w = np.sin(TAU * 2.6 * t)
        up = {"pitch": -24, "y": 0.02, "z": -0.05, "neck": 34, "head": 14, "ear": 8, "f.z": 0.02, "f.y": 0.74, "f.s": 64, "f.p": 30, "f.x": -0.06}
        return add(part({}, up, k), {"fl.y": 0.13 * w * k, "fr.y": -0.13 * w * k, "head": 4 * w * k, "headr": 6 * np.sin(TAU * 1.3 * t) * k, "lid": 26 * k})
    m.pose("groom", 3.5, washes, False)

    # Its own slow bound, longer and mostly in the air.
    own = "rabbit_rabbit_walkslow_f"
    lay = lambda a: lambda q, u: [q.set(f"ear_{s}", rx(-a - 5 * np.sin(TAU * u)) @ q.get(f"ear_{s}")[0]) for s in "lr"]  # noqa: E731
    m.gait("lope", quicker(b, borrow(b, b, own, 1.15, 1.0, 1.0, more=lay(8)), 0.42, 3.0), 0.42, 3.0)
    m.gait("run", quicker(b, borrow(b, b, own, 1.45, 1.1, 1.15, more=lay(58)), 0.27, 9.5), 0.27, 9.5)
    flinch(m, {})
    shakes(m, {}, 1.0, 0.8)
    # One of those bounds, higher: from the push of the hind legs until the front ones are down.
    bound = worlds(b, m.made["run"]["local"])
    hop = bound[[int(round(u % 1 * (len(bound) - 1))) for u in np.linspace(0.42, 1.08, 17)]]
    hop[:, 1:, 1, 3] += (0.12 * b.tall * np.sin(np.pi * np.linspace(0, 1, 17)))[:, None]
    m.native("leap", hop, False)
    turning(m, {}, 50, 0.5, 0.16)
    calls(m, 15, cry=dict(neck=-6, head=-10, ear=30))
    ears(m)


# ---------------------------------------------------------------- the cats

def cat(m, g):
    b = m.b
    deer, dog = g("jelen"), g("vlk")
    k0 = {"kocka": 0, "kocka2": 100, "kocka3": 200}[b.name]
    stand = {"fl.z": 0.04, "fr.z": -0.05, "hl.z": -0.12, "hr.z": 0.08, "neck": -14, "head": 8, "tail": 26, "tailc": 8}
    life = alive(b, 10, 11 + k0, 34, 22, tail=14, every=1.9)
    m.pose("stand", 10, lambda t: add(stand, life(t)))
    a = alive(b, 5, 21 + k0, 10, 14, tail=4, sway=0.2, pitch=2, every=1.6, breath=0.8)
    m.pose("alert", 5, lambda t: add(stand, {"neck": -14, "head": 10, "ear": -6, "tail": -8, "y": 0.02}, a(t)))

    hind, fore = {"h.s": lying(b, "hind", 86), "h.k": 0.25, "h.y": 0.035}, {"f.s": lying(b, "fore", 86)}
    wrap = {"taily": -46, "tailyc": -30, "tailc": 10}
    sits = tail_down(b, seated(b, {"spine1": 7, "spine2": 8, "chest": 9, "neck": -6, "level": 0.75, "h.x": 0.07, **hind, **wrap}, high=1.0, back=0.0, most=58))
    life = alive(b, 11, 41 + k0, 36, 24, tail=0, sway=0, every=2.1)
    m.pose("sit", 11, lambda t: add(sits, life(t), {"tailyc": 9 * np.sin(TAU * 3 * t / 11)}), low=True)
    m.pose("sitdown", 0.9, Keys([(0, stand), (0.25, {**stand, "pitch": -8, "y": -0.12, "hr.z": 0.16, "hl.z": 0.05}), (0.75, add(sits, {"y": 0.01})), (0.9, sits)]), False, low=True)
    m.pose("situp", 0.7, Keys([(0, sits), (0.15, add(sits, {"z": 0.06, "pitch": 5})), (0.5, {**stand, "y": -0.05}), (0.7, stand)]), False, low=True)

    def licks(t):
        k = smooth(t / 0.5) * (1 - smooth((t - 5.0) / 0.5))
        w = np.sin(TAU * 1.9 * t)
        rub = smooth((t - 2.6) / 0.3) * (1 - smooth((t - 4.3) / 0.3))
        up = {"fr.y": 0.74, "fr.z": 0.16, "fr.x": -0.08, "fr.s": 66, "fr.p": 24, "roll": 3, "neck": 34, "head": 16, "necky": -10, "headr": -8, "lid": 22}
        over_ear = {"fr.y": 0.16, "fr.z": 0.10, "neck": 10, "headr": -14, "heady": 8, "lid": 20}
        return add(sits, part({}, up, k), {n: v * rub for n, v in over_ear.items()}, {"head": 7 * w * k * (1 - rub), "jaw": max(w, 0) * 7 * k * (1 - rub), "fr.y": 0.10 * w * k * rub, "fr.z": 0.05 * w * k * rub})
    m.pose("groom", 5.5, licks, False, low=True)

    crouch = {"y": -0.34, "pitch": 7, "spine1": 2, "spine2": 2, "chest": 5, "f.z": 0.12, "f.s": -18, "h.z": 0.10, "h.s": hind["h.s"] * 0.6, "h.x": 0.03, "head": 14, "ear": 8, "tail": 4, "tailc": 16}
    eats = snout(b, crouch, 0.02, hi=80)
    e = alive(b, 7, 31 + k0, 3, 20, tail=8, sway=0.3, pitch=1)
    m.pose("eat", 7, marks=[(k * 2 / 3 - 0.04, "gnaw") for k in range(1, 11)], low=True, f=lambda t: add(eats, {"jaw": 6 - 6 * np.cos(TAU * 3 * t), "head": 3 * np.sin(TAU * 1.5 * t), "headr": 8 * np.sin(TAU * 2 * t / 7), "necky": 4 * np.sin(TAU * t / 7)}, e(t)))

    loaf = tail_down(b, elbows(b, laid_down(b, {"h.x": 0.07, "f.z": 0.42, "f.x": -0.01, "neck": -4, "level": 0.7, **hind, **fore, **wrap}, back=-0.02)))
    life = alive(b, 12, 51 + k0, 24, 20, tail=2, sway=0, every=2.8)
    m.pose("lie", 12, lambda t: add(loaf, {"lid": 14}, life(t)), low=True)
    m.pose("down", 1.3, Keys([(0, stand), (0.35, {**part(stand, loaf, 0.45), "pitch": -6}), (1.0, add(loaf, {"y": 0.02})), (1.3, loaf)]), False, low=True)
    m.pose("up", 1.0, Keys([(0, loaf), (0.5, {**part(loaf, stand, 0.55), "pitch": -5}), (1.0, stand)]), False, low=True)
    curl = laid_down(b, {"spine1y": 12, "spine2y": 12, "chesty": 12, "necky": 46, "heady": 24, "f.b": 1, "h.x": 0.06, "f.z": 0.42, "level": 0.3, "lid": 50, "ear": 6, "taily": -52, "tailyc": -38, "tailc": 10, **hind, **fore}, most=4)
    curl = elbows(b, curl)
    curl = tail_down(b, snout(b, curl, 0.015, lo=-10, hi=80))
    br = alive(b, 10, 61 + k0, 0, 7, breath=0.3, tail=0, sway=0)
    m.pose("sleep", 10, lambda t: add(curl, {k: v * 1.5 for k, v in br(t).items() if k != "lid"}), low=True)

    bow = {"y": -0.12, "pitch": 27, "z": -0.10, "spine1": -5, "spine2": -7, "chest": -7, "neck": -26, "level": 0.4, "f.z": 0.62, "f.s": fore["f.s"] * 0.95, "hl.z": -0.04, "hr.z": -0.02, "tail": 62, "tailc": 10, "ear": 14, "jaw": 24, "lid": 42}
    m.pose("stretch", 3.0, Keys([(0, stand), (0.9, bow), (1.9, add(bow, {"f.z": 0.05, "y": -0.01, "jaw": 6})), (2.3, {**part(bow, stand, 0.5), "jaw": 0, "lid": 10}), (3.0, stand)]), False)

    free = ("jaw", "ear", "lid", "tongue")
    held_up = lambda first, later, size, beats: lambda q, u: [q.turn(n, rx(first if k == 0 else later) @ ry(size * np.sin(TAU * beats * u - 0.8 * k))) for k, n in enumerate(n for n in b.names if n.startswith("tail"))]  # noqa: E731
    both = lambda *fs: lambda q, u: [f(q, u) for f in fs]  # noqa: E731
    up = lambda a: lambda q, u: bows(q, a)  # noqa: E731
    # A cat sets its hind feet where its front ones were, one before the other.
    m.gait("walk", borrow(b, dog, "wolf_wolf_walkfast_f", 0.95, 0.9, 0.9, 0.7, more=both(up(-10), held_up(40, 6, 6, 1)), take=free), 0.80)
    m.gait("trot", borrow(b, deer, "trot", 0.72, 0.9, 0.9, more=both(up(-4), held_up(30, 4, 5, 2)), take=free), 0.42)
    m.gait("run", quicker(b, borrow(b, deer, "sprint", 1.25, 0.9, 1.0, more=both(folds(1.5, None, ears=14), held_up(46, -3, 8, 1)), take=free), 0.30, 7.5, even=0.7), 0.30, 7.5)
    m.gait("sneak", borrow(b, deer, "sneak", 0.9, 0.8, 0.8, more=both(creeps(0.26, 12), held_up(8, 10, 9, 1)), take=free), 1.35)

    # Small in the grass, or large and loud before someone it cannot leave.
    low = tail_down(b, laid_down(b, {"h.x": 0.04, "f.z": 0.16, "neck": 6, "level": 0.7, "ear": 34, **hind, "f.s": fore["f.s"] * 0.8, "tailc": 8}, back=-0.02, sunk=-0.05))
    fr = alive(b, 4, 71 + k0, 0, 6, tail=6, sway=0, breath=1.2)
    m.pose("freeze", 4, lambda t: add(low, fr(t)), low=True)
    arch = {"y": 0.05, "pitch": -15, "spine1": 11, "spine2": 11, "chest": 9, "neck": 2, "level": 0.4, "head": 6, "ear": 52, "jaw": 20, "tail": 104, "tailc": 6, "f.z": -0.08, "h.z": 0.10, "roll": 3}
    th = alive(b, 3, 81 + k0, 0, 4, tail=10, sway=0.3, breath=1.33)
    m.pose("threat", 3, lambda t: add(arch, {"jaw": 4 * np.sin(TAU * 2 * t / 3)}, th(t)))
    swing = {**arch, "fr.y": 0.62, "fr.z": 0.32, "fr.s": 30, "fr.p": -20, "pitch": -19, "z": -0.02, "jaw": 24}
    m.pose("bite", 0.5, Keys([(0, arch), (0.13, swing), (0.22, {**arch, "z": 0.10, "fr.y": 0.34, "fr.z": 0.62, "fr.s": -24, "fr.p": 10, "fr.x": -0.10}), (0.30, {**arch, "z": 0.08, "fr.y": 0.08, "fr.z": 0.44, "fr.x": -0.16}), (0.5, arch)]), False, marks=[(0.21, "snap")])
    shakes(m, stand, 1.0, 0.8)
    leaps(m, stand, 1.15, 0.7)
    flinch(m, stand)
    turning(m, stand, 50, 0.62, 0.12)
    calls(m, 18, call=dict(neck=-3, head=-8), cry=dict(neck=4, head=-5, ear=40))
    ears(m)


SPECIES = {"vlk": lambda m, g: wolf(m, g("jelen")), "jelen": lambda m, g: stag(m), "krava": lambda m, g: cow(m, g("jelen")), "zajic": lambda m, g: hare(m), "kocka": cat, "kocka2": cat, "kocka3": cat}


# ---------------------------------------------------------------- the graph

# What the game sets: `mood` says what it is at, `speed` how fast it goes, `fear` that it flees, the rest are fidgets.
MOODS = {"stand": 0, "go": 1, "eat": 2, "alert": 3, "lie": 4, "sleep": 5, "sit": 6, "freeze": 7, "sneak": 8, "threat": 9}


def graph(m):
    """which clip goes over into which, and how long that takes"""
    made, name = m.made, m.b.name
    has = made.__contains__
    states = {k: {"clip": k} for k in ("stand", "eat", "alert", "lie", "sleep", "sit", "freeze", "threat", "down", "up", "sitdown", "situp", "rise", "bite", "hit", "shake", "groom", "stretch", "howl", "start", "stamp") if has(k)}
    gaits = sorted((round(made[k]["speed"], 3), k) for k in ("walk", "pace", "trot", "lope", "run", "sprint") if has(k))
    # As quick as the feet need it: setting off and stopping they slide no more than on the way.
    states["go"] = {"by": "speed", "mix": [list(g) for g in gaits], "strides": True, "paces": [0.45, 1.7]}
    for k in ("turn_l", "turn_r"):
        states[k] = {"clip": k, "pace": "turns", "goes": round(made[k]["turns"], 3), "paces": [0.5, 2.2]}
    if has("sneak"):
        states["sneak"] = {"clip": "sneak", "pace": "speed", "goes": round(made["sneak"]["speed"], 3)}
    states["leap"] = {"clip": "leap", "follows": "climb"}
    if has("up"):
        states["spring"] = {"clip": "up", "pace": 2.6}
    go = []

    # What is heavy changes slowly; what is done in fright or by a blow is as quick for all.
    heavy = float(np.clip(np.sqrt(m.b.tall / 0.75), 0.65, 1.35))

    def way(a, to, when, time):
        go.append({"from": a, "to": to, "when": when, "time": round(time * heavy, 3) if time >= 0.2 else time})
    quick = [k for k in states if k not in ("leap",)]
    for a in quick:
        way(a, "leap", "climbing == 9", 0.09)
    way("leap", "go", "climbing == 0 && speed > 0.1", 0.10)
    way("leap", "stand", "climbing == 0 && speed < 0.1", 0.20)
    for a in quick:
        if has("bite") and a not in ("bite", "down", "up", "spring"):
            way(a, "bite", "bites > 0.5", 0.06)
        if has("hit") and a in ("stand", "eat", "alert", "go", "sit", "freeze", "threat", "turn_l", "turn_r"):
            way(a, "hit", "hurts > 0.5", 0.05)
    if has("bite"):
        way("bite", "go", "done && speed > 0.1", 0.12)
        way("bite", "threat" if has("threat") else "stand", "done", 0.18)
    if has("hit"):
        way("hit", "go", "done && speed > 0.1", 0.12)
        way("hit", "stand", "done", 0.2)
    down = [k for k in ("lie", "sleep") if has(k)]
    low = "mood == 4 || mood == 5"
    # Down and up again, each in its own way; who is frightened springs up.
    if has("down"):
        for a in down + ["down"]:
            way(a, "spring", "fear > 0.5", 0.12)
        for a in down:
            way(a, "up", "mood < 4", 0.35)
            way(a, "up", "mood > 5", 0.35)
        way("down", "up", "done && mood < 4", 0.35)
        way("up", "go", "done && speed > 0.1", 0.2)
        way("spring", "go", "done && speed > 0.1", 0.12)
        for a in ("up", "spring"):
            way(a, "stand", "done", 0.25)
        way("down", "lie", "done", 0.5)
    else:
        for a in down:
            way(a, "go", "speed > 0.12", 0.2)
            way(a, "stand", "mood < 4", 0.5)
            way(a, "stand", "mood > 5", 0.5)
    way("lie", "sleep", "mood == 5", 1.6)
    way("sleep", "lie", "mood == 4", 1.6)
    if has("sit"):
        way("sit", "go", "speed > 0.12 && fear > 0.5", 0.12)
        way("sit", "situp", "speed > 0.12", 0.12)
        way("sit", "groom", "grooms > 0.5", 0.15)
        way("groom", "sit", "done", 0.25)
        way("groom", "go", "fear > 0.5", 0.15)
        way("groom", "alert", "mood == 3", 0.35)
        for k in (4, 5):
            way("sit", "lie", f"mood == {k}", 0.9)
        for k in (0, 2, 3, 7, 8, 9):
            way("sit", "situp", f"mood == {k}", 0.15)
        way("sitdown", "go", "fear > 0.5", 0.12)
        way("sitdown", "sit", "done", 0.3)
        way("situp", "go", "done && speed > 0.1", 0.12)
        way("situp", "stand", "done", 0.2)
    if has("rise"):
        way("rise", "go", "speed > 0.12", 0.12)
        way("rise", "alert", "done", 0.1)
    rest = [k for k in ("stand", "eat", "alert", "freeze", "threat", "shake", "stretch", "howl", "stamp") if has(k)] + ([] if has("sit") else [k for k in ("groom",) if has(k)])
    calm = {"eat": 1.0, "alert": 0.5, "freeze": 0.2, "threat": 0.25, "stand": 0.7}
    # Round on the spot step by step, and then on with what it was at.
    turns = ("turn_l", "turn_r")
    # Its feet step over by themselves (paws.rs of the engine), so it may begin at once; only a head that is down takes longer to come up.
    for a in [k for k in rest if k not in ("shake", "stretch", "howl", "groom", "stamp")] + ["go"] + (["sneak"] if has("sneak") else []):
        way(a, "turn_l", "turn > 0.12 && speed < 0.1", 0.45 if a == "eat" else 0.22)
        way(a, "turn_r", "turn < -0.12 && speed < 0.1", 0.45 if a == "eat" else 0.22)
    if has("start"):
        for a in [*rest, *turns]:
            way(a, "start", "speed > 0.12 && fear > 0.5", 0.08)
        way("start", "go", "done", 0.14)
    way("turn_l", "turn_r", "turn < -0.12", 0.35)
    way("turn_r", "turn_l", "turn > 0.12", 0.35)
    for a in [*rest, *turns]:
        if has("sneak"):
            way(a, "sneak", "mood == 8 && speed > 0.03", 0.35)
        way(a, "go", "speed > 0.12", 0.35)
    if has("sneak"):
        way("sneak", "go", "speed > 0.03 && mood != 8", 0.25)
        way("sneak", "stand", "speed < 0.03", 0.35)
        if has("start"):
            way("go", "sneak", "mood == 8 && speed < 1.6", 0.5)
    for a in [*rest, "go", *turns]:
        still = " && speed < 0.1" if a == "go" else " && turns < 0.06" if a in turns else ""
        for to, mood in MOODS.items():
            if to in ("stand", "go", "sneak") or to == a or not has(to) or (a, to) == ("stamp", "alert"):
                continue
            by = {"lie": "down", "sleep": "down", "sit": "sitdown", "alert": "rise"}.get(to)
            to, time = (by, 0.4 if by != "rise" else 0.15) if by and has(by) else (to, calm.get(to, 0.6))
            if to != a:
                way(a, to, f"mood == {mood}" + still, time)
        if a in ("shake", "stretch", "howl", "groom", "stamp"):
            way(a, "alert" if a == "stamp" else "stand", "done", 0.25)
        elif a in turns:
            way(a, "stand", "mood < 2 && turns < 0.06", 0.45)
            # Whatever it was told meanwhile: who has come round stands.
            way(a, "stand", "turns < 0.02", 0.45)
        elif a != "stand":
            way(a, "stand", "mood < 2 && speed < 0.1", 1.0 if a == "eat" else calm["stand"])
    for k, value in (("shake", "shakes"), ("stretch", "stretches"), ("howl", "howls"), ("groom", "grooms")):
        if has(k) and not (k == "groom" and has("sit")):
            way("stand", k, f"{value} > 0.5", 0.18)
    if has("stamp"):
        way("alert", "stamp", "stamps > 0.5", 0.12)
    layers = [{"start": "stand", "states": states, "go": go}]
    for k, value in (("bend_l", "bends_l"), ("bend_r", "bends_r"), ("voice", "voice"), ("call", "calls"), ("bark", "barks"), ("cry", "cries")):
        if has(k):
            layers.append({"adds": True, "weight": value, "start": k, "states": {k: {"clip": k}}, "go": []})
    for k, value in (("twitch", "twitches"), ("swish", "swishes")):
        if has(k):
            layers.append({"adds": True, "start": "still", "states": {"still": {"clip": "none"}, k: {"clip": k}},
                           "go": [{"from": "still", "to": k, "when": f"{value} > 0.5", "time": 0.02}, {"from": k, "to": "still", "when": "done", "time": 0.02}]})
    values = ("mood", "speed", "turn", "turns", "fear", "bites", "hurts", "climb", "climbing", "shakes", "stretches", "howls", "grooms", "twitches", "swishes", "stamps", "bends_l", "bends_r", "voice", "calls", "barks", "cries")
    necks = [n for n in ("neck", "neck2", "neck3", "head") if m.b.has(n)]
    # The head comes round first, a large one slower. Feeding and asleep it looks at nobody.
    # In the order in which it puts them down when it walks.
    legs = [[n for n in m.b.names if n.startswith(f"{w}_")] for w in ("fore_l", "hind_r", "fore_r", "hind_l")]
    return {"clips": {c: f"{name}_{c}.e3a" for c in made}, "values": {v: 0 for v in values}, "layers": layers,
            "paws": [[leg[0], leg[1], leg[-1]] for leg in legs],
            "looks": {"bones": necks, "most": 62, "pace": round(float(np.clip(150 / m.b.tall, 90, 360))), "in": [k for k in ("stand", "alert", "go", "turn_l", "turn_r", "lie", "sit", "threat") if k in states]}}


def limbs(b):
    """What falls when it dies, and what can be hit."""
    def thick(n, to=None):
        a, e = b.at[n], b.at[to] if isinstance(to, str) else b.end(n)
        mine = (b.w[:, b.i(n)] > 0.5) & (b.part == 0)
        if mine.sum() < 6:
            return 0.05 * b.tall
        p = b.p[mine]
        t = np.clip((p - a) @ (e - a) / max((e - a) @ (e - a), 1e-9), 0, 1)
        return float(np.median(np.linalg.norm(p - a - t[:, None] * (e - a), axis=1)))
    v = lambda x: [round(float(q), 4) for q in x]  # noqa: E731
    small = lambda n, k=1.0, to=None: round(thick(n, to) * k, 4)  # noqa: E731
    half = (b.at["chest"] - b.at["pelvis"]) / 2
    trunk = float(np.percentile(np.abs(b.p[b.trunk][:, 0]), 80))
    skull = (b.w[:, b.i("head")] > 0.6) & (b.part == 0)
    skull = float(np.percentile(np.abs(b.p[skull][:, 0]), 70))
    out = [{"bone": "pelvis", "radius": round(trunk * 0.85, 4), "share": 0.27, "to": v(half)},
           {"bone": "chest", "on": "pelvis", "radius": round(trunk * 0.85, 4), "share": 0.33, "times": 2, "cone": 18, "twist": 14, "from": v(-half * 0.3), "to": v(half * 0.35)},
           {"bone": "neck", "on": "chest", "radius": round(max(thick("neck", "head") * 0.8, trunk * 0.5), 4), "share": 0.09, "times": 2.5, "cone": 45, "twist": 30, "to": "head"},
           {"bone": "head", "on": "neck", "radius": round(skull, 4), "share": 0.05, "times": 8, "cone": 40, "twist": 30, "to": v((b.end("head") - b.at["head"]) * 0.7)}]
    for leg in LEGS:
        on, n = "chest" if leg[0] == "f" else "pelvis", b.legs(leg)
        out += [{"bone": n[0], "on": on, "radius": small(n[0], 0.7, n[1]), "share": 0.035, "times": 0.5, "cone": 50, "twist": 12, "to": n[1]},
                {"bone": n[1], "on": n[0], "radius": small(n[1], 0.9, n[2]), "share": 0.02, "times": 0.4, "bends": [-70, 70], "axis": [1, 0, 0], "to": n[2]},
                {"bone": n[2], "on": n[1], "radius": small(n[2], 0.9, n[3]), "share": 0.01, "times": 0.3, "bends": [-60, 60], "axis": [1, 0, 0], "to": v(b.at[n[3]] - b.at[n[2]])}]
    return out


def made_by(name, get, to=None):
    import tempfile
    b = get(name)
    m = Maker(b, to or tempfile.mkdtemp())
    SPECIES[name](m, get)
    m.extra("none", 0.5, lambda t: {}, True)
    return b, m


def move(b, to):
    """all its motions, the graph that joins them, and what the game asks about its body"""
    from make_animals import shaped
    kept = {}

    def get(n):
        if n not in kept:
            kept[n] = ready(b if n == b.name else shaped(n)[0])
        return kept[n]
    b, m = made_by(b.name, get, to)
    out = Path(to) / "anims"
    (out / f"{b.name}.json").write_text(json.dumps(graph(m), indent=1) + "\n", encoding="utf-8", newline="\n")
    feet = {"stride": round(m.made["walk"]["speed"] * m.made["walk"]["long"], 3), "at": [[round(float(b.at[f"{g}_4"][0]), 3), round(float(b.at[f"{g}_4"][2]), 3)] for g in LEGS]}
    # Nose and rump; what the tail does keeps nobody away.
    own = b.p[b.w[:, [i for i, n in enumerate(b.names) if n.startswith("tail")]].sum(1) < 0.3][:, 2]
    body = {"height": round(float(b.p[b.part == 0][:, 1].max()), 3), "long": round(b.size, 3), "reaches": [round(float(own.max()), 3), round(float(-own.min()), 3)], "feet": feet, "limbs": limbs(b),
            "speeds": {k: round(v["speed"], 3) for k, v in m.made.items() if "speed" in v}, "long_of": {k: round(v["long"], 3) for k, v in m.made.items()}}
    (out / "body.json").write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(b.name, len(m.made), "motions", sum(f.stat().st_size for f in out.iterdir()) // 1024, "kB")
    return m
