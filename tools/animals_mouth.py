"""The mouths of the animals. One modelled shut is cut open along the fold of its lips and gets a palate, a floor with a tongue and
teeth; whatever hangs under the lips goes with the jaw, and nothing above them does. Measures are in the length of the muzzle from
the joint of the jaw: x to its left, y up, z ahead."""
import numpy as np
from scipy.sparse import coo_matrix, diags, identity
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import splu
from scipy.spatial import Delaunay, cKDTree

import animals_mesh as mesh
from animals_mesh import V, soft, unit

# Columns of what a point of the mouth is.
INSIDE, TONGUE, TEETH, DEEP = range(4)


class Muzzle:
    """where the jaw of an animal turns and which way it looks"""

    def __init__(self, spec):
        m = spec.get("muzzle", spec)
        self.joint, self.chin, self.nose = m["jaw"], m["chin"], m["nose"]
        ahead = unit((self.chin + self.nose) / 2 - self.joint)
        up = unit((self.nose - self.chin) - ahead * ((self.nose - self.chin) @ ahead))
        self.axes = np.stack([np.cross(up, ahead), up, ahead], 1)
        self.long = np.linalg.norm((self.chin + self.nose) / 2 - self.joint)

    def to(self, p):
        return (p - self.joint) @ self.axes / self.long

    def back(self, q):
        return self.joint + q @ self.axes.T * self.long


def _edges(f):
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    return np.vstack([e, e[:, ::-1]])


def lips(q, n, f, way):
    """the points of the fold between the lips from one corner over the front to the other"""
    e = _edges(f)
    d = q[e[:, 1]] - q[e[:, 0]]
    far = np.linalg.norm(d, axis=1)
    # How far the neighbours stand above the skin there: the more, the deeper the fold.
    rise = np.bincount(e[:, 0], (d * n[e[:, 0]]).sum(1) / np.maximum(far, 1e-9), len(q)) / np.maximum(np.bincount(e[:, 0], minlength=len(q)), 1)
    cost = far * (0.15 + np.exp(-7 * (rise[e[:, 0]] + rise[e[:, 1]])))
    net = coo_matrix((cost, (e[:, 0], e[:, 1])), (len(q), len(q))).tocsr()
    used = np.unique(f)
    t = cKDTree(q[used])
    stops = []
    for at in way:
        far, i = t.query(at, k=8)
        stops.append(used[i[np.argmin(far * np.exp(-1.5 * rise[used[i]]))]])
    path = [stops[0]]
    for a, b in zip(stops, stops[1:]):
        _, up = dijkstra(net, indices=a, return_predecessors=True)
        leg = [b]
        while leg[-1] != a:
            leg.append(up[leg[-1]])
        path += leg[::-1][1:]
    # A point passed twice would leave a spur.
    out = []
    for i in path:
        if i in out:
            out = out[:out.index(i)]
        out.append(i)
    return np.array(out)


def split(p, n, f, path):
    """the same skin with the lips apart: new points under those of the path, and which they are"""
    f, more, on = f.copy(), [], {(a, b) for a, b in zip(path, path[1:])} | {(b, a) for a, b in zip(path, path[1:])}
    side = {}
    for t in np.flatnonzero(np.isin(f, path).sum(1) >= 2):
        for a, b in ((f[t, 0], f[t, 1]), (f[t, 1], f[t, 2]), (f[t, 2], f[t, 0])):
            if (a, b) in on:
                side[t] = bool(np.flatnonzero(path == a)[0] < np.flatnonzero(path == b)[0])
    low = {}
    for k, v in enumerate(path[1:-1]):
        mine = np.flatnonzero((f == v).any(1))
        # The fan of triangles about the point falls into two by the path.
        rest = [set(f[t]) - {v} for t in mine]
        c = connected_components(np.array([[len([x for x in a & b if (v, x) not in on]) > 0 for b in rest] for a in rest]), directed=False)[1]
        for g in np.unique(c):
            says = {side[t] for t in mine[c == g] if t in side}
            assert len(says) == 1, "the lips cross themselves"
            if says == {True}:
                if v not in low:
                    low[v] = len(p) + len(more)
                    more.append(v)
                mine_ = mine[c == g]
                f[mine_] = np.where(f[mine_] == v, low[v], f[mine_])
    lower = np.array([low.get(v, v) for v in path])
    return np.vstack([p, p[more]]), np.vstack([n, n[more]]), f, lower


def lined(q, path, size, spec):
    """what goes inside: points and triangles of the palate and of the floor, each ending at the lips, with one line in common at the back"""
    rim = q[path]
    flat = rim[:, [0, 2]]
    a, b = flat[-1], flat[0]
    many = max(int(np.linalg.norm(b - a) / size), 2)
    line = np.array([a + (b - a) * (k / many) for k in range(1, many)])
    shape = np.vstack([flat, line])
    lo, hi = shape.min(0), shape.max(0)
    grid = np.array([[x + (r % 2) * size / 2, z] for r, z in enumerate(np.arange(lo[1], hi[1], size * 0.87)) for x in np.arange(lo[0], hi[0], size)])

    def inside(at):
        x, z, x1, z1 = shape[:, 0], shape[:, 1], np.roll(shape[:, 0], -1), np.roll(shape[:, 1], -1)
        over = (z[None] > at[:, 1:]) != (z1[None] > at[:, 1:])
        with np.errstate(divide="ignore", invalid="ignore"):
            cut = x + (at[:, 1:] - z) / (z1 - z) * (x1 - x)
        return (over & (at[:, :1] < cut)).sum(1) % 2 == 1

    def off(at, line_):
        s, e = line_[:-1], line_[1:]
        t = np.clip(((at[:, None] - s) * (e - s)).sum(2) / np.maximum(((e - s) ** 2).sum(1), 1e-12), 0, 1)
        return np.linalg.norm(at[:, None] - s - t[..., None] * (e - s), axis=2).min(1)
    grid = grid[inside(grid)]
    grid = grid[(off(grid, flat) > size * 0.5) & (off(grid, np.vstack([a, b])) > size * 0.5)]
    at = np.vstack([shape, grid])
    t = Delaunay(at).simplices
    t = t[inside(at[t].mean(1))]
    u, v = at[t[:, 1]] - at[t[:, 0]], at[t[:, 2]] - at[t[:, 0]]
    flip = u[:, 0] * v[:, 1] < u[:, 1] * v[:, 0]
    t[flip] = t[flip][:, ::-1]
    d = off(at, flat)
    front, corner = flat[:, 1].max(), flat[[0, -1], 1].mean()
    deep = front - corner
    far = np.linalg.norm(at[:, None] - flat, axis=2)
    near = 1 / (far + 1e-4) ** 2
    y = (near * rim[:, 1]).sum(1) / near.sum(1)
    y[:len(rim)] = rim[:, 1]
    opens = soft((at[:, 1] - corner) / (0.35 * deep))
    opens[len(flat):len(shape)] = 0
    r = np.minimum(d / d.max(), 1)
    tongue = soft((r - 0.36) / 0.24) * soft((front - 0.20 * deep - at[:, 1]) / (0.12 * deep))
    high, low = spec["room"]
    palate = y + high * soft(r / 0.40) * opens
    floor = y - low * (soft(r / 0.28) - 0.80 * tongue) * opens
    back = np.clip((front - at[:, 1]) / deep, 0, 1)
    teeth = soft(r / 0.07) * soft((0.34 - r) / 0.08) * soft((at[:, 1] - front + 0.34 * deep) / (0.1 * deep)) * spec.get("teeth", 0)
    skin = np.zeros((len(at), 4))
    skin[len(flat):, INSIDE], skin[:, DEEP] = 1, back
    floor_, palate_ = skin.copy(), skin.copy()
    floor_[len(flat):, TONGUE], floor_[len(flat):, TEETH] = tongue[len(flat):], teeth[len(flat):]
    q_ = lambda h: np.stack([at[:, 0], h, at[:, 1]], 1)  # noqa: E731
    return dict(points=(q_(palate), q_(floor)), skin=(palate_, floor_), t=t, rim=len(flat), shared=np.arange(len(flat), len(shape)))


def fang(root, tip, thick):
    """a tooth of five sides, bent a little back"""
    way = unit(tip - root)
    e = mesh.frame(way)[:, 1:]
    rings = []
    for t in (0.0, 0.5):
        c = root + (tip - root) * t + V(0, 0, 0.10 * np.linalg.norm(tip - root) * np.sin(t * np.pi))
        rings.append([c + e @ V(np.cos(a), np.sin(a)) * thick * (1 - 0.35 * t) for a in np.arange(5) * 2 * np.pi / 5])
    q = np.vstack([*rings, [tip]])
    t = np.array([[k, (k + 1) % 5, 5 + k] for k in range(5)] + [[(k + 1) % 5, 5 + (k + 1) % 5, 5 + k] for k in range(5)] + [[5 + k, 5 + (k + 1) % 5, 10] for k in range(5)])
    mid = np.vstack([np.tile(r, (5, 1)) for r in (np.mean(rings[0], 0), np.mean(rings[1], 0))] + [[root]])
    m = unit(q - mid)
    if np.cross(q[t[0, 1]] - q[t[0, 0]], q[t[0, 2]] - q[t[0, 0]]) @ m[t[0, 0]] < 0:
        t = t[:, ::-1]
    return q, m, t


def opened(spec, p, n, f):
    """A mouth cut into a shut muzzle. Gives points, normals, triangles, what each point of the mouth is and whether it is known to be above the lips (1) or under them (-1)."""
    s, m = spec["lips"], Muzzle(spec)
    used = np.unique(f)
    where = np.full(len(p), -1)
    where[used] = np.arange(len(used))
    q = m.to(p)
    path = lips(q[used], (n @ m.axes)[used], where[f], [V(*a) for a in s["way"]])
    path = used[path]
    # The line of a mouth runs smoother than the edges it is cut along.
    for _ in range(3):
        q[path[1:-1]] += 0.35 * ((q[path[:-2]] + q[path[2:]]) / 2 - q[path[1:-1]])
    p = p.copy()
    p[path] = m.back(q[path])
    p, n, f, lower = split(p, n, f, path)
    q = m.to(p)
    if q[f[np.isin(f, lower[1:-1]).any(1)]].mean((0, 1))[1] > q[f[np.isin(f, path[1:-1]).any(1)]].mean((0, 1))[1]:
        path, lower = lower, path
    # A hair apart, so that nobody takes the two lips for one skin.
    p[lower[1:-1]] -= m.axes[:, 1] * 0.003 * m.long
    inner = lined(q, path, s.get("size", 0.055), s)
    (palate, floor), (pa, fl), t, rim, shared = inner["points"], inner["skin"], inner["t"], inner["rim"], inner["shared"]
    # Nothing of the inside looks out through the skin.
    near = np.unique(f[np.isin(f, np.concatenate([path, lower])).any(1)])
    near = np.union1d(near, np.unique(f[np.isin(f, near).any(1)]))
    near = np.union1d(near, np.unique(f[np.isin(f, near).any(1)]))
    nq, tree = n[near] @ m.axes, cKDTree(q[near])
    for each in (palate, floor):
        inner_ = np.arange(shared.max() + 1, len(each))
        for _ in range(6):
            _, i = tree.query(each[inner_])
            out = ((each[inner_] - q[near][i]) * nq[i]).sum(1) + 0.03
            each[inner_] -= nq[i] * (np.maximum(out, 0) * 0.6)[:, None]
    skin, side = np.zeros((len(p), 4)), np.zeros(len(p))
    side[path[1:-1]], side[lower[1:-1]] = 1, -1
    points, normals_, tris, skins, sides = [p], [n], [f], [skin], [side]
    first = len(p)
    # The back line belongs to both.
    points.append(m.back(palate[rim:]))
    skins.append(pa[rim:])
    sides.append(np.where(np.arange(rim, len(palate)) <= shared.max(), 0, 1))
    up = np.concatenate([path, first + np.arange(len(palate) - rim)])
    first += len(palate) - rim
    low = np.concatenate([lower, first + np.arange(len(floor) - rim)])
    low[shared] = up[shared]
    points.append(m.back(floor[rim:]))
    skins.append(fl[rim:])
    sides.append(np.where(np.arange(rim, len(floor)) <= shared.max(), 0, -1))
    # Seen from inside the mouth: the palate from below, the floor from above. A triangle drawn to the left in x and z looks down.
    tris += [up[t], low[t[:, ::-1]]]
    every = np.vstack(points)
    for each, away in ((up, -1.0), (low, 1.0)):
        g = (up[t] if away < 0 else low[t[:, ::-1]])
        look = np.cross(every[g[:, 1]] - every[g[:, 0]], every[g[:, 2]] - every[g[:, 0]]).sum(0) @ m.axes[:, 1]
        assert look * away > 0, "the mouth is inside out"
    nn = mesh.normals(every, np.vstack(tris[1:]))
    normals_.append(nn[len(p):])
    at = len(every)
    for x, z, y0, y1, thick in s.get("fangs", ()):
        for side in (1, -1):
            a, b, c = fang(V(side * x + s.get("mid", 0), y0, z), V(side * x * 0.96 + s.get("mid", 0), y1, z - 0.02), thick)
            points.append(m.back(a))
            normals_.append(b @ m.axes.T)
            tris.append(c + at)
            skins.append(np.tile([1.0, 0, 1, 0.2], (len(a), 1)))
            sides.append(np.full(len(a), 1 if y1 < y0 else -1))
            at += len(a)
    return np.vstack(points), unit(np.vstack(normals_)), np.vstack(tris), np.vstack(skins), np.concatenate(sides)


def held(spec, p, f, main, known=None):
    """How much the jaw holds each point: ahead of the corners of the mouth all that is under the lips and nothing above them, behind them less and less over the cheeks. Also says what is under the lips."""
    m, s = Muzzle(spec), spec["lips"]
    q, corner = m.to(p), s["corner"]
    one, near = mesh.neighbours(p, f, m.long)
    many = one.max() + 1
    at, skin = np.zeros((many, 3)), np.zeros(many, bool)
    at[one], skin[one[np.unique(f[main[f[:, 0]]])]] = q, True
    e = _edges(one[f])
    net = coo_matrix((np.linalg.norm(at[e[:, 0]] - at[e[:, 1]], axis=1) + 1e-9, (e[:, 0], e[:, 1])), (many, many)).tocsr()
    net = net.maximum(net.T)
    # Along a cut the sides are known. Else what is well below the line of the lips is the jaw's and what is well above it is not.
    # Of the rest the nearer over the skin decides.
    line, front = np.interp(at[:, 2], *np.array(s["height"]).T), (at[:, 2] > corner + 0.02) & (np.abs(at[:, 0] - s.get("mid", 0)) < s.get("wide", 0.45))
    near_ = s.get("near", 0.07)
    low, high = skin & front & (at[:, 1] < line - near_), skin & front & (at[:, 1] > line + near_)
    if known is not None:
        low, high = np.zeros(many, bool), np.zeros(many, bool)
        low[one[known < 0]], high[one[known > 0]] = True, True
    far = [dijkstra(net, indices=np.flatnonzero(side), min_only=True) for side in (low, high)]
    under = far[0] < far[1]
    # As far as the jaw reaches over the cheeks and the throat.
    turn = lambda a: np.degrees(np.arctan2(a[..., 1], a[..., 2]))  # noqa: E731
    line = turn(m.to(m.chin)) + 0.45 * (turn(m.to(m.nose)) - turn(m.to(m.chin))) if "line" not in s else s["line"]
    k = soft((line + 9 - turn(at)) / 18) * soft(at[:, 2] / 0.45) * soft((1.6 - np.hypot(at[:, 1], at[:, 2])) / 0.4) * soft((1.3 - np.abs(at[:, 0])) / 0.4)
    ahead = (at[:, 2] > corner + 0.05) & (np.hypot(at[:, 1], at[:, 2]) < 1.5) & (np.abs(at[:, 0]) < 1.3)
    k = np.where(ahead, under, k).astype(float)
    free = skin & ~ahead & (at[:, 2] > corner - 0.30) & (np.abs(at[:, 1]) < 1)
    i = np.flatnonzero(free)
    a = (identity(len(i)) - near[i][:, i]).tocsc()
    rest = near[i] @ np.where(free, 0, k)
    k[i] = splu((a + diags(np.full(len(i), 1e-6))).tocsc()).solve(rest)
    # Loose pieces, such as teeth, hang whole on what they are nearest to by height.
    c = mesh.loose(one[f], many)
    for g in np.unique(c[~skin]):
        mine = (c == g) & ~skin
        if known is not None and (known[np.isin(one, np.flatnonzero(mine))] != 0).any():
            k[mine] = under[mine]
            continue
        if mine.sum() < 3 or at[mine][:, 2].mean() < 0.1 or np.abs(at[mine][:, 0]).max() > 0.45:
            continue
        mid = (at[mine].max(0) + at[mine].min(0)) / 2
        if mine.sum() > 100:
            # Gums, teeth and tongue in one: both its halves meet only far behind.
            y, ahead_ = at[:, 1], mine & (at[:, 2] > corner * 0.6)
            lo, hi = np.percentile(y[ahead_], (8, 92))
            far = [dijkstra(net, indices=np.flatnonzero(side), min_only=True) for side in (ahead_ & (y < lo), ahead_ & (y > hi))]
            k[mine] = ((far[0] < far[1]) * soft(at[:, 2] / 0.25))[mine]
            continue
        if mid[1] < 0.35:
            k[mine] = mid[1] < np.interp(mid[2], *np.array(s["height"]).T)
    return np.clip(k, 0, 1)[one], under[one] & (q[:, 2] > corner - 0.3)


def facing(spec, p, n, f, under, main):
    """Which points line a mouth modelled open: the floor looks at the palate and the palate at the floor."""
    m = Muzzle(spec)
    q, corner = m.to(p), spec["lips"]["corner"]
    n = n @ m.axes
    out = np.zeros((len(p), 4))
    line = np.interp(q[:, 2], *np.array(spec["lips"]["height"]).T)
    here = main & (q[:, 2] > 0) & (q[:, 1] < line + 0.28) & (np.abs(q[:, 0]) < 0.6) & (np.abs(q[:, 1]) < 0.6)
    low, high = np.flatnonzero(here & under), np.flatnonzero(here & ~under)
    front = q[low][:, 2].max()
    for a, b in ((low, high), (high, low)):
        d = q[b][None] - q[a][:, None]
        far = np.linalg.norm(d, axis=2)
        d /= np.maximum(far, 1e-9)[..., None]
        sees = (far < 0.9) & (np.einsum("pkj,pj->pk", d, n[a]) > 0.45) & (np.einsum("pkj,kj->pk", d, n[b]) < -0.45)
        out[a, INSIDE] = soft(sees.sum(1) / 2)
    out[:, DEEP] = np.clip((front - q[:, 2]) / (front - corner), 0, 1) * (out[:, INSIDE] > 0)
    on = out[:, INSIDE] * under
    out[:, TONGUE] = on * soft((0.16 - np.abs(q[:, 0] - spec["lips"].get("mid", 0))) / 0.06) * soft((front - 0.10 - q[:, 2]) / 0.06)
    # Of a loose piece with gums, teeth and tongue the sharp ends are the teeth.
    first, one = mesh.weld(p)
    c = mesh.loose(one[f], len(first))[one]
    e = _edges(one[f])
    d = q[first[e[:, 1]]] - q[first[e[:, 0]]]
    rise = np.bincount(e[:, 0], (d * n[first[e[:, 0]]]).sum(1) / np.maximum(np.linalg.norm(d, axis=1), 1e-9), len(first)) / np.maximum(np.bincount(e[:, 0], minlength=len(first)), 1)
    sharp = soft((-rise[one] - 0.25) / 0.25) * (np.abs(q[:, 0]) > 0.05)
    for g in np.unique(c[np.unique(f)]):
        mine = (c == g) & ~main
        if mine.sum() > 100 and np.abs(q[mine]).max() < 1.1 and q[mine][:, 2].mean() > 0.1:
            out[mine, INSIDE], out[mine, DEEP] = 1, np.clip((front - q[mine][:, 2]) / (front - corner), 0, 1)
            out[mine, TEETH] = sharp[mine]
    if "mouth" in spec:
        # Modelled open, with its fangs in one with the gums.
        out[here & under & (q[:, 1] > line - 0.28) & (np.abs(q[:, 0]) < 0.17) & (q[:, 2] < 0.62), INSIDE] = 1
        out[:, TEETH] = np.maximum(out[:, TEETH], sharp * here * (q[:, 2] > 0.6) * (np.abs(n[:, 2]) < 0.9) * (np.abs(q[:, 0]) < 0.26))
        out[:, INSIDE] = np.maximum(out[:, INSIDE], out[:, TEETH])
    return out
