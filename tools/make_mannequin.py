"""A smooth shop-window mannequin, modelled from nothing after a two-view reference picture.

    python3.14 tools/make_mannequin.py [out.e3m]

The body is an implicit surface: lofts of measured cross-sections, blended, then meshed into quads and pulled onto the exact
surface. Space here is E3M: +X its left, +Y up, +Z ahead, metres. It is a plain display figure without intimate detail.
"""
import os
import sys

import numpy as np
from scipy.interpolate import CubicSpline, PchipInterpolator
from scipy.ndimage import gaussian_filter1d, map_coordinates, spline_filter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "models", "mannequin.e3m")
A = np.array


def unit(v):
    v = A(v, float)
    return v / np.linalg.norm(v)


def smin(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0) / np.maximum(k, 1e-9)
    return np.minimum(a, b) - h * h * k * .25


def step(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Loft:
    """Sections along an axis. rows: s, cu, cv, a (half width along u), front, back (depths along v), roundness"""

    def __init__(self, rows, o=(0, 0, 0), u=(1, 0, 0), v=(0, 0, 1), w=(0, 1, 0)):
        r = A(rows, float)
        # both ends run out round: the squares of the half widths go to nothing, as an ellipsoid's do
        ends = []
        for e, way_ in ((r[0], -1), (r[-1], 1)):
            e = e.copy()
            e[0] += way_ * .6 * e[3:6].min()
            e[3:6] = .0012
            ends.append(e)
        r = np.vstack([ends[0], r, ends[1]])
        self.s0, self.s1 = r[0, 0], r[-1, 0]
        r[:, 3:6] **= 2
        # evened out along the axis, so no measured row shows as a band
        fine = np.linspace(self.s0, self.s1, 400)
        wide = .45 * np.median(np.diff(r[1:-1, 0])) / (fine[1] - fine[0])
        rows = np.pad(PchipInterpolator(r[:, 0], r[:, 1:])(fine), ((60, 60), (0, 0)), mode="reflect", reflect_type="odd")
        self.k = CubicSpline(fine, gaussian_filter1d(rows, wide, axis=0)[60:-60])
        self.o, self.m = A(o, float), np.stack([unit(u), unit(v), unit(w)], 1)

    def t(self, s):
        r = np.array(self.k(s))
        r[..., 2:5] = np.sqrt(np.maximum(r[..., 2:5], 1e-7))
        return r

    def __call__(self, p):
        q = (p - self.o) @ self.m
        s = np.clip(q[:, 2], self.s0, self.s1)
        cu, cv, a, f, b, n = self.t(s).T
        x, z = q[:, 0] - cu, q[:, 1] - cv
        d = np.where(z > 0, f, b)
        r = np.hypot(x, z) + 1e-9
        k = ((np.abs(x) / a) ** n + (np.abs(z) / d) ** n) ** (1 / n) + 1e-9
        # the distance along the ray, shortened where the section is slanted to it
        g = np.hypot((np.abs(x) / a) ** (n - 1) / a, (np.abs(z) / d) ** (n - 1) / d) * k ** (1 - n)
        e = np.where(k > .3, (k - 1) / np.maximum(g, 1 / np.maximum(a, d) * .5), (k - 1) * np.minimum(a, d))
        e = np.where(np.abs(e) < np.abs(r - r / k) + 1e-9, e, r - r / k)
        h = np.abs(q[:, 2] - s)
        return np.where(h > 0, np.hypot(np.maximum(e, 0), h), e)


def ball(p, c, r, m=None):
    q = p - A(c, float)
    if m is not None:
        q = q @ m
    q = q / A(r, float)
    k = np.linalg.norm(q, axis=1) + 1e-9
    g = np.linalg.norm(q / A(r, float), axis=1) + 1e-9
    return k * (k - 1) / g


def only(on, f, p):
    """f where a part can matter, elsewhere just far away"""
    out = np.full(len(p), .25)
    if on.any():
        out[on] = f(p[on])
    return out


def topped(loft, p, top, k=.012):
    """a loft that thins out above a height: its real end is never reached, so it leaves no edge"""
    y = p[:, 1]
    held = top - k * np.logaddexp(0, (top - y) / k)
    q = p.copy()
    q[:, 1] = held
    return loft(q) + (y - held) * 1.3


def bone(p, a, b, ra, rb):
    a, b = A(a, float), A(b, float)
    d = b - a
    t = np.clip((p - a) @ d / (d @ d), 0, 1)
    return np.linalg.norm(p - a - t[:, None] * d, axis=1) - ra - (rb - ra) * t


def tube(p, pts, radii, soft=.0045, n=34):
    """one skin over a bent line: corners and thickness run into each other, no balls at the joints"""
    pts, radii = A(pts, float), A(radii, float)          # radii: (share of the length, radius)
    t = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    u = np.linspace(0, t[-1], 240)
    line = np.stack([np.interp(u, t, pts[:, i]) for i in range(3)], 1)
    line = gaussian_filter1d(np.pad(line, ((60, 60), (0, 0)), mode="reflect", reflect_type="odd"), soft / u[1], axis=0)[60:-60]
    thick = PchipInterpolator(radii[:, 0] * t[-1], radii[:, 1])(u)
    at = np.linspace(0, 239, n).round().astype(int)
    line, thick = line[at], thick[at]
    out = None
    for a, b, ra, rb in zip(line[:-1], line[1:], thick[:-1], thick[1:]):
        e = b - a
        k = np.clip((p - a) @ e / (e @ e), 0, 1)
        d = np.linalg.norm(p - a - k[:, None] * e, axis=1) - ra - (rb - ra) * k
        out = d if out is None else np.minimum(out, d)
    return out


def way(p, pts, axes=(0, 1, 2)):
    """distance to a polyline, in the given axes only"""
    ax = list(axes)
    q, pts = p[:, ax], A(pts, float)[:, ax]
    out = np.full(len(p), 9.)
    for a, b in zip(pts, pts[1:]):
        d = b - a
        t = np.clip((q - a) @ d / (d @ d), 0, 1)
        out = np.minimum(out, np.linalg.norm(q - a - t[:, None] * d, axis=1))
    return out


def bump(d, s):
    return np.exp(-(d / s) ** 2)


# ---------------------------------------------------------------- measured sections
# height, middle x, middle z, half width, front, back, roundness
TORSO = [
    (.68, 0, -.002, .1700, .088, .086, 2.2), (.74, 0, -.002, .1775, .094, .089, 2.2), (.80, 0, -.001, .1835, .098, .090, 2.2), (.855, 0, 0, .1840, .1005, .087, 2.2),
    (.90, 0, .001, .1760, .1010, .081, 2.2), (.94, 0, .002, .1610, .099, .073, 2.2),
    (.98, -.001, .005, .1430, .094, .067, 2.2), (1.02, -.003, .009, .1255, .087, .066, 2.2), (1.06, -.005, .011, .1125, .081, .069, 2.2),
    (1.09, -.006, .009, .1095, .081, .073, 2.2), (1.13, -.005, .002, .1130, .085, .079, 2.25), (1.18, -.003, -.007, .1200, .092, .086, 2.3),
    (1.23, 0, -.015, .1240, .093, .091, 2.3), (1.28, .001, -.021, .1310, .085, .090, 2.3), (1.32, .002, -.026, .1480, .070, .082, 2.2),
    (1.35, .002, -.030, .1340, .058, .070, 2.1), (1.375, .002, -.032, .1080, .046, .058, 2), (1.395, .002, -.032, .0750, .034, .044, 2), (1.412, .002, -.032, .035, .018, .024, 2)]
NECK = [(1.330, .002, -.034, .030, .024, .026, 2), (1.365, .002, -.034, .0480, .038, .042, 2), (1.40, .001, -.030, .0480, .042, .047, 2), (1.43, 0, -.023, .0465, .043, .048, 2),
        (1.46, 0, -.015, .0455, .043, .048, 2), (1.49, 0, -.007, .0450, .042, .049, 2), (1.52, 0, .000, .0460, .040, .051, 2), (1.55, 0, .003, .0430, .034, .050, 2), (1.58, 0, .003, .028, .024, .032, 2)]
LEG = [  # x here is of the left leg from the middle of both
    (.030, .1245, -.054, .016, .018, .016, 2), (.050, .1245, -.055, .0255, .029, .027, 2), (.075, .1245, -.056, .0290, .034, .034, 2.1), (.100, .1245, -.056, .0285, .033, .036, 2.1), (.13, .1245, -.056, .0290, .034, .036, 2.1), (.17, .1250, -.052, .0345, .036, .043, 2.1),
    (.21, .1250, -.051, .0425, .039, .051, 2.1), (.26, .1245, -.051, .0510, .043, .060, 2.1), (.30, .1235, -.050, .0565, .046, .065, 2.1),
    (.34, .1220, -.047, .0598, .048, .066, 2.1), (.38, .1190, -.041, .0590, .050, .062, 2.1), (.42, .1150, -.034, .0550, .053, .056, 2.1),
    (.455, .1110, -.030, .0530, .057, .052, 2.15), (.49, .1070, -.023, .0540, .060, .053, 2.15), (.53, .1045, -.016, .0600, .063, .060, 2.1),
    (.58, .1035, -.009, .0695, .070, .070, 2.1), (.63, .1020, -.004, .0775, .078, .078, 2.1), (.68, .0990, -.001, .0845, .084, .084, 2.1),
    (.73, .0955, .001, .0890, .088, .086, 2.1), (.78, .0940, .002, .0895, .091, .086, 2.1), (.84, .0935, .002, .0900, .094, .085, 2.1), (.92, .0925, .002, .0880, .096, .080, 2.1), (.96, .092, .002, .04, .04, .04, 2)]
MIDDLE = PchipInterpolator([.1, .35, .47, .61, .75], [.020, .0195, .014, .005, 0])       # the stance: weight on the right leg
AHEAD = PchipInterpolator([.1, .35, .61, .75], [.013, .005, .002, 0])                    # the left foot a little in front
ARMS = {
    1: [(0.805, 0.2380, 0.016, .0095, .0150), (0.825, 0.2345, 0.007, .0142, .0215), (0.850, 0.2305, -0.002, 0.0183, 0.0255), (0.885, 0.2250, -0.010, 0.0215, 0.0255), (0.917, 0.2200, -0.018, 0.0245, 0.0275), (0.950, 0.2150, -0.026, 0.0290, 0.0310),
        (0.986, 0.2090, -0.034, 0.0330, 0.0345), (1.020, 0.2020, -0.040, 0.0350, 0.0370), (1.055, 0.1945, -0.044, 0.0345, 0.0370), (1.090, 0.1868, -0.049, 0.0335, 0.0355),
        (1.130, 0.1806, -0.052, 0.0345, 0.0375), (1.160, 0.1778, -0.054, 0.0360, 0.0395), (1.200, 0.1738, -0.051, 0.0375, 0.0420), (1.250, 0.1685, -0.047, 0.0395, 0.0450),
        (1.290, 0.1610, -0.043, 0.0410, 0.0460), (1.320, 0.1525, -0.039, 0.0370, 0.0410), (1.345, 0.1450, -0.036, 0.0240, 0.0260)],
    -1: [(.805, -.2385, .018, .0095, .0150), (.825, -.2380, .012, .0142, .0215), (.850, -.2375, .005, .0183, .0255), (.885, -.2370, -.009, .0215, .0255), (.917, -.2310, -.020, .0245, .0275), (.950, -.2255, -.028, .0290, .031),
         (.986, -.2190, -.035, .0330, .0345), (1.02, -.2140, -.043, .0350, .037), (1.055, -.2070, -.049, .0345, .037), (1.09, -.2000, -.051, .0335, .0355),
         (1.13, -.1940, -.052, .0345, .0375), (1.16, -.1890, -.051, .0360, .0395), (1.20, -.1830, -.049, .0375, .042), (1.25, -.1745, -.046, .0395, .045),
         (1.29, -.1640, -.042, .0410, .046), (1.32, -.1550, -.038, .0370, .041), (1.345, -.146, -.035, .024, .026)]}
# heel to ball: along, middle across, height of the middle, half width, up, down
FOOT = [(-.046, 0, .029, .0150, .017, .017, 2), (-.041, 0, .030, .0235, .028, .026, 2.1), (-.026, 0, .032, .0310, .044, .032, 2.4),
        (0, .001, .034, .0325, .050, .034, 2.4), (.03, .002, .033, .0335, .043, .033, 2.4), (.06, .002, .029, .0365, .032, .029, 2.4),
        (.09, .001, .024, .0410, .022, .024, 2.5), (.118, 0, .019, .0440, .015, .019, 2.6), (.140, -.002, .015, .0420, .011, .015, 2.6), (.152, -.003, .013, .0350, .007, .012, 2.4)]
SPLAY = {1: 17, -1: 14}
TOES = [(-.0265, .138, -.0235, .186, .0125, .0115), (-.0060, .142, -.0045, .186, .0092, .0085), (.0100, .140, .0100, .179, .0086, .0080),
        (.0240, .134, .0225, .168, .0082, .0076), (.0360, .124, .0335, .154, .0082, .0078)]
FINGERS = [  # across, along, lengths, radii
    (.0243, .0895, (.041, .024, .020), .0074), (.0080, .0935, (.045, .028, .021), .0076), (-.0086, .0895, (.042, .026, .021), .0073), (-.0240, .0800, (.033, .019, .018), .0065)]
CURL = {1: [(16, 24, 14), (24, 32, 18), (30, 36, 20), (34, 38, 20)], -1: [(6, 10, 6), (50, 80, 42), (55, 82, 42), (58, 82, 42)]}
HANDS = {  # wrist, the way down, the way of the thumb
    1: ((.2305, .855, -.001), (.13, -1, .36), (-.34, 0, .94)), -1: ((-.2425, .855, .005), (-.015, -1, .16), (.84, 0, .54))}
THUMB = {1: ((.80, .52, .30), (.95, .10, .28), (.98, -.05, .18)), -1: ((.70, -.02, .72), (.54, -.17, .82), (.48, -.66, .58))}   # along, across, to the palm

LEGS = {}
for _s in (1, -1):
    LEGS[_s] = Loft([(y, float(MIDDLE(np.clip(y, .1, .75))) + _s * x, z + _s * float(AHEAD(np.clip(y, .1, .75))), a, f, b, n) for y, x, z, a, f, b, n in LEG])
TRUNK, THROAT = Loft(TORSO), Loft(NECK)


# one drop on each side: a straight slope from the collar bone, the fullness low, a round underside
CHEST = Loft([(1.385, .068, -.050, .020, .012, .012, 2), (1.362, .070, -.026, .026, .022, .02, 2), (1.340, .072, -.006, .033, .023, .02, 2.1), (1.315, .073, 0, .042, .038, .02, 2.2), (1.285, .071, 0, .047, .060, .03, 2.3), (1.255, .0728, 0, .0528, .081, .03, 2.4), (1.228, .0746, 0, .0561, .099, .03, 2.4),
              (1.208, .0763, 0, .0568, .104, .03, 2.4), (1.188, .0770, 0, .0530, .099, .03, 2.3), (1.172, .0765, 0, .0445, .086, .03, 2.1), (1.160, .073, 0, .028, .066, .02, 2)][::-1])


def arm(s):
    b = unit(HANDS[s][2])
    across = unit(np.cross((0, 1, 0), b)) if False else A([b[2], 0, -b[0]])
    rows = []
    for y, x, z, thin, wide in ARMS[s]:
        c = A([x, 0, z])
        rows.append((y, c @ b, c @ across, wide, thin, thin, 2.05))
    return Loft(rows, u=b, v=across)


ARM = {s: arm(s) for s in (1, -1)}


def digits(s):
    """wrist, the way down, the way of the thumb, out of the palm; joints and ends of the fingers and of the thumb"""
    o, d, b = (A(x, float) for x in HANDS[s])
    d = unit(d)
    b = unit(b - (b @ d) * d)
    n = np.cross(d, b) * s
    fingers = []
    for (x, y, long, r), bend in zip(FINGERS, CURL[s]):
        at, turn, side = o + b * x + d * y + n * (2.2 * x * x), 0, b * x * (6.6 if s == 1 else 2.4)
        pts = [at - d * .014 + n * .0020, at]
        for k, (l, c) in enumerate(zip(long, bend)):
            turn += np.radians(c)
            pts.append(pts[-1] + unit(d * np.cos(turn) + n * np.sin(turn) + side) * (l - (r * .8 if k == 2 else 0)))
        fingers.append(pts)
    thumb = [o + d * .020 + b * .019 + n * .008]
    for (along, over, inward), l in zip(THUMB[s], (.044, .033, .022)):
        thumb.append(thumb[-1] + unit(d * along + b * over + n * inward) * l)
    return o, d, b, n, fingers, thumb


def hand(p, s):
    o, d, b = (A(x, float) for x in HANDS[s])
    d = unit(d)
    b = unit(b - (b @ d) * d)
    # to the palm: the left palm looks at the thigh, the right one back
    n = np.cross(d, b) * s
    # the back of the hand is arched across: its edges lie nearer the palm
    arch = 2.2
    q = p - n * (arch * np.clip((p - o) @ b, -.05, .05) ** 2 * step((p - o) @ d, .0, .05))[:, None]
    f = Loft([(-.03, 0, 0, .012, .009, .009, 2), (-.015, 0, 0, .0235, .0175, .0175, 2.1), (.005, 0, 0, .0265, .0175, .0170, 2.2), (.03, .001, .001, .0300, .0142, .0128, 2.3),
              (.06, .001, .002, .0325, .0118, .0104, 2.4), (.080, .000, .0022, .0322, .0100, .0084, 2.4), (.091, .000, .0032, .0290, .0076, .0064, 2.3), (.101, .000, .0050, .0240, .0040, .0036, 2.1)], o, b, n, d)(q)
    f = smin(f, ball(p, o + d * .038 + b * .0185 + n * .008, (.0155, .030, .013), np.stack([b, d, n], 1)), .016)
    f = smin(f, ball(p, o + d * .043 - b * .0190 + n * .007, (.0115, .032, .010), np.stack([b, d, n], 1)), .014)
    back = step(-(p - o) @ n, -.002, .006)
    heads, ways = [], []
    for (x, y, long, r), bend in zip(FINGERS, CURL[s]):
        side = b * x * (6.6 if s == 1 else 2.4)
        c = np.radians(bend[0])
        heads.append(o + b * x + d * y + n * (arch * x * x))
        ways.append(unit(d * np.cos(c) + n * np.sin(c) + side))
    # heads of the long bones: low domes in an arc under one skin, shallow dips between them
    for (x, y, long, r), at, w in zip(FINGERS, heads, ways):
        f = smin(f, ball(p, at - b * x * .09 - d * .004 + n * .0014, (r * .80, r * 2.0, r * 1.02), np.stack([b, d, n], 1)), .010)
    for u, v in zip(heads[:-1], heads[1:]):
        f = f + back * .0016 * bump(np.linalg.norm(p - (u + v) / 2 + n * .006 - d * .005, axis=1), .0100)
    # the cords that fan out to them from the wrist
    for (x, y, long, r), at in zip(FINGERS, heads):
        a, e = o + d * .012 + b * x * .28, at - d * .010
        k = np.clip((p - a) @ (e - a) / ((e - a) @ (e - a)), 0, 1)
        off = p - a - k[:, None] * (e - a)
        f = f - back * .0007 * bump(off @ b, .0042) * step(k, .10, .55) * step(-k, -1, -.90)
    # the fingers leave the hand beyond the heads, with webs of skin between their roots
    close = np.min([np.linalg.norm(p - at, axis=1) for at in heads], axis=0)
    root = step(-close, -.030, -.012)
    tips = None
    joints = digits(s)
    for (x, y, long, r), pts in zip(FINGERS, joints[4]):
        q = np.cumsum([0] + [np.linalg.norm(v - w) for v, w in zip(pts[1:], pts)])
        q = q / q[-1]
        mix = lambda i, w: q[i] + (q[i + 1] - q[i]) * w  # noqa: E731
        # root, knuckle, waist, middle joint, waist, last joint, pad, end
        g = tube(p, pts, [(0, r * .80), (q[1], r * 1.0), (mix(1, .55), r * .97), (q[2], r * .985), (mix(2, .5), r * .90), (q[3], r * .875), (mix(3, .5), r * .85), (1, r * .70)])
        tips = g if tips is None else smin(tips, g, .0008 + .0030 * root)
    for k in range(3):
        u, v = (heads[i] + ways[i] * .0090 + n * .0050 for i in (k, k + 1))
        tips = smin(tips, bone(p, u, v, .0044, .0044), .0008 + .0045 * root)
    f = smin(f, tips, .002 + .0060 * root)
    g = tube(p, joints[5], [(0, .0130), (.44, .0104), (.60, .0093), (.77, .0094), (.89, .0090), (1, .0068)], .006)
    # one skin at its root, free beyond
    return smin(f, g, .0008 + .0132 * step(-np.linalg.norm(p - joints[5][0], axis=1), -.056, -.034))


def foot(p, s):
    c = LEGS[s].t(.095)
    t = np.radians(SPLAY[s]) * s
    ahead, out = A([np.sin(t), 0, np.cos(t)]), A([np.cos(t), 0, -np.sin(t)]) * s
    o = A([c[0], 0, c[1]]) - ahead * .004
    f = Loft(FOOT, o, out, (0, 1, 0), ahead)(p)
    g = None
    for x0, z0, x1, z1, r0, r1 in TOES:
        a, b = o + out * x0 + ahead * z0 + A([0, r0 + .003, 0]), o + out * x1 + ahead * (z1 - r1) + A([0, r1, 0])
        h = bone(p, a, b, r0, r1)
        g = h if g is None else smin(g, h, .003)
    f = smin(f, g, .010)
    q = p - o
    x, z = q @ out, q @ ahead
    # the arch on the inner side, the ankle bones
    f = f + .008 * bump(np.sqrt(((z - .045) / 1.6) ** 2 + (p[:, 1] / .9) ** 2 + ((x + .034) / 1) ** 2), .024)
    for a, y, zz in ((-.031, .088, .004), (.030, .076, -.004)):
        f = f - .0045 * bump(np.linalg.norm(q - out * a - ahead * zz - A([0, y, 0]), axis=1), .013)
    return f


# ---------------------------------------------------------------- head
HEAD_AT, HEAD_TURN, HEAD_NOD = A([.001, 1.466, .012]), -3, 0
_y, _x = np.radians(HEAD_TURN), np.radians(HEAD_NOD)
HEAD_M = A([[np.cos(_y), 0, np.sin(_y)], [0, 1, 0], [-np.sin(_y), 0, np.cos(_y)]]) @ A([[1, 0, 0], [0, np.cos(_x), -np.sin(_x)], [0, np.sin(_x), np.cos(_x)]])


# The head without nose, eyes, lips and ears: skin points in millimetres, by height above the chin: (across, forward), ...
SKIN = {
    -1: [(0, 50)], 0: [(0, 62)], 1: [(14, 59)], 3: [(12, 43)], 5: [(24, 49), (0, 36)], 8: [(22, 33), (0, 24)], 12: [(33, 35)], 15: [(30, 19)], 20: [(41, 21)], 24: [(36, 5)], 30: [(47.5, 7)],
    14: [(0, 78), (9, 77), (18, 71.5), (26, 61), (33, 47)],
    28: [(0, 75.0), (10, 74.5), (20, 70.5), (30, 62.5), (41, 47.5), (48.5, 28), (51.5, 11)],
    43: [(0, 78.5), (12, 77), (22, 72), (33, 64.5), (45, 51), (53, 33), (56, 14), (55, -4)],
    55: [(0, 80), (10, 78), (20, 74), (32, 68), (46.5, 56), (56, 37), (60, 16), (59.5, -5)],
    66: [(0, 79), (12, 76.5), (20, 73.5), (32, 69), (46, 59), (57.5, 40), (62.5, 18), (62.5, -5)],
    80: [(0, 77), (12, 74), (22, 70.5), (34, 67.5), (46, 60.5), (57, 45), (63.5, 24), (65.5, 0)],
    88: [(12, 73.5), (25, 68), (36, 66.8), (48, 60), (59, 44), (65, 24), (67, 0)],
    95: [(0, 75.5), (10, 71.5), (20, 66.5), (31, 64.5), (42, 61), (52, 53), (61, 36), (66.5, 14), (68, -6)],
    104: [(0, 74.5), (10, 70), (17, 64), (24, 61), (31, 61), (40, 58), (48, 54.5), (55, 46), (62, 30), (67, 10), (69, -8)],
    113: [(0, 77), (10, 73.5), (20, 68.5), (31, 67), (42, 63), (50, 56), (57, 45), (63, 29), (68, 8), (70, -10)],
    122: [(0, 79.5), (12, 79), (24, 77), (36, 72.5), (46, 65), (54, 53), (60.5, 37), (67, 14), (71, -10)],
    135: [(0, 80), (20, 78), (36, 71.5), (48, 60), (57, 44), (65.5, 19), (71.5, -10)],
    150: [(0, 78.5), (20, 76), (36, 69), (50, 54), (61, 31), (69.5, 0), (71.5, -20)],
    168: [(0, 71.5), (20, 69), (38, 59), (52, 40), (62, 15), (67, -13), (65, -40), (50, -70), (26, -89), (0, -95)],
    190: [(0, 54), (22, 50), (40, 35), (52, 11), (56.5, -17), (50, -46), (33, -67), (0, -82)],
    208: [(0, 32), (20, 26), (33, 8), (38, -16), (31, -42), (0, -62)], 218: [(0, 11), (14, 4), (20, -15), (14, -34), (0, -42)], 223: [(0, -17)],
    140: [(72, -30), (66, -55), (47, -80), (24, -96), (0, -101)], 112: [(69, -35), (61, -58), (42, -79), (20, -92), (0, -96)],
    85: [(60, -30), (52, -50), (36, -68), (18, -78), (0, -82)], 60: [(50, -28), (40, -46), (20, -60), (0, -64)],
    36: [(40, -24), (24, -42), (0, -48)], 18: [(24, -14), (0, -24)]}


def _skin():
    """distance of the skin from the middle of the head by direction, as one smooth function through the points"""
    v = A([(x * s, y - 100, z) for y, row in SKIN.items() for x, z in row for s in ((1, -1) if x else (1,))], float) / 1000
    r = np.linalg.norm(v, axis=1)
    d = v / r[:, None]
    K = np.maximum(2 - 2 * d @ d.T, 0) ** 1.5 + .0060 * np.eye(len(d))
    P = np.c_[np.ones(len(d)), d]
    M = np.block([[K, P], [P.T, np.zeros((4, 4))]])
    w = np.linalg.solve(M, np.r_[r, np.zeros(4)])
    return d, w


SKIN_D, SKIN_W = _skin()


def _table(nu=361, nv=181):
    """the same by longitude and latitude, for speed; three extra columns on each side close the circle"""
    a, b = np.meshgrid(np.linspace(-np.pi, np.pi, nu), np.linspace(-np.pi / 2, np.pi / 2, nv), indexing="ij")
    d = np.stack([np.cos(b) * np.sin(a), np.sin(b), np.cos(b) * np.cos(a)], -1).reshape(-1, 3)
    k = np.maximum(2 - 2 * d @ SKIN_D.T, 0)
    r = ((k * np.sqrt(k)) @ SKIN_W[:-4] + SKIN_W[-4] + d @ SKIN_W[-3:]).reshape(nu, nv)
    r = np.vstack([r[-13:-1], r, r[1:13]])
    return spline_filter(r, 3), (nu - 1) / (2 * np.pi), (nv - 1) / np.pi


SKIN_T, SKIN_U, SKIN_V = _table()


def skin(q):
    x, y, z = (q - (0, .100, 0)).T
    r = np.sqrt(x * x + y * y + z * z) + 1e-9
    at = np.stack([(np.arctan2(x, z) + np.pi) * SKIN_U + 12, (np.arcsin(y / r) + np.pi / 2) * SKIN_V])
    return (r - map_coordinates(SKIN_T, at, order=3, prefilter=False, mode="nearest")) * .93


def curve(pts, n=22):
    pts = A(pts, float)
    t = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    return CubicSpline(t, pts)(np.linspace(0, t[-1], n))


_t, _o = np.radians(12), -.42
EAR = A([[np.cos(_o), 0, np.sin(_o)], [0, 1, 0], [-np.sin(_o), 0, np.cos(_o)]]) @ A([[1, 0, 0], [0, np.cos(_t), np.sin(_t)], [0, -np.sin(_t), np.cos(_t)]])
EAR_AT = A([.0722, .0960, -.0120])
HELIX = curve([(.0005, .001, .0060), (.0010, .0100, .0125), (.0015, .0205, .0115), (.0020, .0280, .0030), (.0025, .0255, -.0080), (.0025, .0150, -.0145), (.0020, .0010, -.0150), (.0010, -.0110, -.0105), (0, -.0190, -.0050)])
FOLD = curve([(.0015, .0160, -.0010), (.0025, .0080, -.0070), (.0025, -.0020, -.0085), (.0015, -.0110, -.0040), (.0010, -.0130, .0020)], 14)


def auricle(m):
    """a thin shell with a rolled rim, an inner fold, the bowl, the flap before it and the lobe"""
    w = (m - EAR_AT) @ EAR
    f = ball(w, (0, .0030, -.0010), (.0046, .0262, .0142))
    f = smin(f, ball(w, (0, -.0210, .0025), (.0046, .0095, .0078)), .006)
    f = smin(f, ball(w, (-.0055, .0, .0060), (.0060, .0170, .0080)), .005)     # the root, into the skull
    f = -smin(-f, ball(w, (.0070, -.0020, .0020), (.0064, .0100, .0068)), .002)
    f = smin(f, way(w, HELIX) - .0031, .0024)
    f = smin(f, way(w, FOLD) - .0030, .0026)
    return smin(f, ball(w, (.0010, -.0030, .0115), (.0032, .0052, .0030)), .003)


mm = lambda *v: A(v, float) / 1000  # noqa: E731
NOSE = Loft([(y / 1000, 0, .070, a / 1000, f / 1000, .010, n) for y, a, f, n in
             ((72, 9.5, 23.5, 1.8), (76, 9.8, 23.0, 1.75), (81, 9.6, 20.6, 1.7), (88, 9.0, 16.6, 1.7), (95, 8.2, 12.6, 1.75), (102, 7.4, 8.6, 1.8), (108, 7.2, 5.8, 1.9), (114, 7.5, 5.0, 2))])
EYE = mm(31.2, 104.5, 56.6)
LID_UP = CubicSpline([-15.2, -11, -6, -1.5, 5, 11, 15.8], [-1.7, 1.9, 4.2, 5.0, 4.8, 3.2, 1.2])       # edges of the lids, from the inner corner out
LID_LOW = CubicSpline([-15.2, -11, -6, 1, 7, 12, 15.8], [-1.7, -3.1, -4.4, -5.2, -4.7, -2.3, 1.2])
CREASE = curve([mm(*v) for v in ((-15, 1.5, 0), (-11, 6.2, 0), (-5, 9.0, 0), (1, 9.8, 0), (8, 8.6, 0), (14, 5.6, 0), (19, 1.8, 0))])[:, :2]
UPPER = [mm(*v) for v in ((-5, 48.0, 78.6), (0, 47.1, 79.2), (5, 48.0, 78.6), (11, 47.2, 75.8), (17.5, 45.0, 71.6), (23.5, 42.7, 67.0))]
LOWER = [mm(*v) for v in ((-6, 37.6, 76.6), (0, 37.3, 77.1), (6, 37.6, 76.6), (12, 38.8, 74.1), (18, 40.7, 70.4), (23.5, 42.3, 66.6))]


def eye(f, m):
    """a ball behind two lids: the lids are a second, larger ball opened between their edges"""
    w = m - EYE
    u, v, z = w.T
    R = np.linalg.norm(w, axis=1)
    f = smin(f, ball(w, (.0002, .0004, .0002), (.0146, .0137, .0135)), .0045)
    closed = f
    x = np.clip(u * 1000, -15.2, 15.8)
    gap = np.maximum(v - LID_UP(x) / 1000, LID_LOW(x) / 1000 - v) * .85
    gap = np.maximum(gap, np.maximum(-.0152 - u, u - .0158))
    # the fold of the upper lid, the hollow below the lower one
    front = step(z, .000, .004)
    f = f + front * .0013 * bump(way(np.c_[u, v, 0 * u], np.c_[CREASE, 0 * CREASE[:, 0]], (0, 1)), .0015)
    f = f + front * .0004 * bump(way(w, [mm(-15, -6, 0), mm(-9, -11.5, 0), mm(0, -14.5, 0), mm(9, -13.5, 0)], (0, 1)), .0032)
    f = np.where(z > 0, -smin(-f, gap, .0014), f)
    # the eye is one smooth surface just under the closed lids, so it can never stand out of the corners
    ey = closed + .0004 + .0011 * step(-np.abs(u), -.0150, -.0070)
    return np.where(z > -.004, np.minimum(f, ey), f)


def nose(f, q, m):
    n = smin(NOSE(q), ball(q, mm(0, 73.2, 86.6), mm(7.0, 6.9, 8.8)), .009)                     # bridge and tip
    n = smin(n, ball(m, mm(3.6, 72.6, 87.2), mm(4.7, 5.0, 6.2)), .005)
    n = smin(n, ball(m, mm(9.7, 70.0, 79.2), mm(4.5, 5.5, 8.4), WING), .0060)
    n = smin(n, bone(q, mm(0, 67.6, 90.0), mm(0, 63.8, 80.0), .0034, .0044), .005)               # between the nostrils
    n = n + .0006 * bump(way(m, [mm(10.5, 77.0, 83), mm(13.2, 76.6, 80), mm(16.4, 73.0, 77)]), .0030)     # the groove above the wing
    f = smin(f, n, .0070)
    f = f + .0008 * bump(way(m, [mm(15.5, 76, 77), mm(17.6, 70, 75.5), mm(16.8, 64.5, 76)]), .0017)
    hole = bone(m, mm(6.0, 63.6, 84.8), mm(5.4, 67.4, 83.0), .0027, .0016)
    hole = np.minimum(hole, bone(m, mm(7.6, 63.6, 82.6), mm(6.4, 67.0, 82.4), .0022, .0014))
    return -smin(-f, hole, .0014)


def mouth(f, q, m):
    x, y, z = q.T
    fr = step(z, .045, .060)
    # the groove under the nose and its two edges
    band = step(y, .0510, .0540) * step(-y, -.0640, -.0605)
    f = f + band * fr * (.0010 * bump(x, .0030) - .0006 * bump(m[:, 0] - .0052, .0020))
    share = lambda r: list(zip((0, .16, .32, .55, .80, 1), r))  # noqa: E731
    up = tube(m, UPPER, share((.0050, .0047, .0051, .0045, .0031, .0010)), .0018, 40)
    low = tube(m, LOWER, share((.0056, .0057, .0056, .0048, .0032, .0010)), .0018, 40)
    lips = smin(up, low, .0012)
    f = smin(f, lips, .0030)
    # the line between them, a small dent at its end, the fold from the nose
    line = way(m, curve([mm(0, 42.7, 0), mm(6, 43.2, 0), mm(13, 42.9, 0), mm(19, 42.5, 0), mm(24.5, 42.2, 0)], 14), (0, 1))
    f = f + fr * (.0013 * bump(line, .0018) * step(-m[:, 0], -.0250, -.0215))
    f = f + fr * .0009 * bump(np.hypot(m[:, 0] - .0255, y - .0420), .0036)
    return f + fr * .0006 * bump(way(m, [mm(19, 66, 0), mm(25, 58, 0), mm(30.5, 48, 0)], (0, 1)), .0045)


WING = A([[np.cos(.30), 0, np.sin(-.30)], [0, 1, 0], [np.sin(.30), 0, np.cos(.30)]])          # the wings run in towards the tip


def head(p):
    """one skin for skull, cheeks, jaw and the floor of the mouth; eyes, nose, lips and ears are set into it"""
    q = (p - HEAD_AT) @ HEAD_M
    m = np.stack([np.sqrt(q[:, 0] ** 2 + .0006 ** 2), q[:, 1], q[:, 2]], 1)
    f = skin(q)
    x, y, z = m.T
    ahead = step(z, .015, .035)
    brow = way(m, curve([mm(13, 120.5, 0), mm(21, 121.8, 0), mm(31, 123.6, 0), mm(40, 122.8, 0), mm(48, 118.0, 0)], 14), (0, 1))
    f = f - ahead * .0010 * bump(brow, .0038) * step(x, .009, .020)
    f = f - ahead * .0012 * bump(way(m, [mm(34, 84, 66), mm(46, 87, 58), mm(57, 91, 40)]), .0085)
    front = (np.abs(f) < .030) & (z > .030)
    for part, on in ((lambda g, a, b: eye(g, b), (y > .084) & (y < .124) & (x < .056)), (nose, (y > .052) & (y < .122) & (x < .030)), (mouth, (y > .024) & (y < .074) & (x < .040))):
        on = on & front
        if on.any():
            f[on] = part(f[on], q[on], m[on])
    return smin(f, only((m[:, 0] > .045) & (np.abs(q[:, 1] - .097) < .06), auricle, m), .005)


def knee(g, q):
    """q: outward, height, forward from the middle of the leg"""
    u, y, w = q.T
    fr, bk = step(w, 0, .025), step(-w, 0, .025)
    n = np.stack([np.abs(u), y, w], 1)
    # the ends of the thigh bone make the width, the inner one larger and lower
    g = smin(g, ball(q, (-.0325, .482, .000), (.0195, .0560, .0270)), .026)
    g = smin(g, ball(q, (.0315, .486, .000), (.0185, .0520, .0260)), .026)
    # hollows beside the kneecap and its band, a flat above it
    g = g + fr * (.0034 * bump(np.hypot(np.abs(u) - .0285, (y - .468) / 1.7), .013) + .0018 * bump(np.hypot(u / 1.6, y - .517), .012))
    g = smin(g, ball(q, (0, .485, .0400), (.0225, .0265, .0235)), .012)
    # the band down to the shin and the knob it ends in
    g = smin(g, bone(q, (0, .462, .0480), (0, .405, .0360), .0100, .0090), .018)
    g = smin(g, ball(q, (0, .412, .0360), (.0150, .0320, .0150)), .022)
    # behind: a hollow between two cords
    g = g + bk * .0040 * bump(np.hypot(u, (y - .474) / 2.4), .020)
    return g - bk * .0022 * bump(np.hypot(np.abs(u) - .031, (y - .500) / 4), .012)


ELBOW = {s: [PchipInterpolator([r[0] for r in ARMS[s]], [r[i] for r in ARMS[s]]) for i in (1, 2)] for s in ARMS}


def elbow(g, p, s):
    """three bony points nearly in one line, as on a straight arm: the tip behind, a knob on either side"""
    y = p[:, 1]
    q = np.stack([(p[:, 0] - ELBOW[s][0](y)) * s, y - 1.045, p[:, 2] - ELBOW[s][1](y)], 1)
    u, v, w = q.T
    fr, bk = step(w, 0, .02), step(-w, 0, .02)
    at = lambda a, b, c, r: bump(np.linalg.norm(q - (a, b, c), axis=1), r)  # noqa: E731
    g = g + bk * .0022 * at(0, .050, -.034, .020)                                       # the flat tendon above the tip
    g = smin(g, ball(q, (-.0215, .014, -.005), (.0135, .0420, .0180)), .026)            # inner knob, the larger
    g = smin(g, ball(q, (.0205, .008, -.004), (.0130, .0420, .0180)), .026)             # outer knob
    g = g + .0020 * at(.0180, .002, -.030, .0125) + .0020 * at(-.0175, .004, -.030, .0125)     # hollows either side of the tip
    g = smin(g, ball(q, (0, .006, -.0215), (.0145, .0330, .0170)), .018)                # the tip
    g = smin(g, bone(q, (.0, -.012, -.0235), (-.004, -.095, -.0060), .0110, .0080), .018)      # the ulna below it
    g = g - .0032 * at(.024, -.045, .012, .030)                                         # the muscle on the thumb side
    return g + fr * .0014 * bump(v + .002 + 6 * u * u, .010) * bump(u, .026)                       # the bend in front


# ---------------------------------------------------------------- all of it

def body(p):
    x, y, z = p.T
    ax = np.sqrt(x * x + .020 ** 2) - .004
    m = np.stack([ax, y, z], 1)
    front, back = step(z, -.01, .03), step(-z, .0, .035)
    legs, c0 = None, {s: LEGS[s].t(.095) for s in (1, -1)}
    for s in (1, -1):
        g = only(y < 1.03, LEGS[s], p)
        c = LEGS[s].t(np.clip(y, .095, .83)).T
        u, w = (x - c[0]) * s, z - c[1]
        fr, bk = step(w, 0, .025), step(-w, 0, .025)
        near = (y > .36) & (y < .60)
        if near.any():
            g[near] = knee(g[near], np.stack([u, y, w], 1)[near])
        g = g - fr * (.0050 * bump(np.hypot((u + .027) / .9, (y - .528) / 1.8), .018) + .0030 * bump(np.hypot((u - .028) / .9, (y - .560) / 2.2), .018))
        g = g - bk * (.0045 * bump(np.hypot(u + .022, (y - .335) / 2.6), .021) + .0035 * bump(np.hypot(u - .022, (y - .350) / 2.6), .019))
        g = g + bk * .0010 * bump(np.hypot(u, (y - .30) / 3), .012)
        # the tendon above the heel
        g = g + .0045 * bump(np.hypot(np.hypot(np.abs(u) - .024, w + .026), (y - .125) / 2.2), .014)
        t = np.radians(SPLAY[s]) * s
        o, on = A([c0[s][0], 0, c0[s][1]]), A([np.sin(t), 0, np.cos(t)])
        k = only(y < .20, lambda q: foot(q, s), p)
        # instep and heel cord run up into the shin
        k = smin(k, bone(p, o + (0, .082, 0) + on * .010, o + (0, .036, 0) + on * .068, .0240, .0205), .030)
        k = smin(k, bone(p, o + (0, .120, 0) - on * .018, o + (0, .040, 0) - on * .027, .0100, .0210), .026)
        g = smin(g, k, .030)
        legs = g if legs is None else smin(legs, g, .002 + .030 * step(y, .705, .79))
    t = step(y, .705, .885)
    f = legs * (1 - t) + only(y > .62, lambda q: topped(TRUNK, q, 1.392), p) * t
    f = smin(f, ball(m, (.077, .848, -.049), (.076, .096, .067)), .050)
    # in front, where the legs part, a soft plain rounding instead of a funnel
    f = smin(f, ball(m, (0, .812, .034), (.040, .056, .047)), .040)
    # seat and chest as plain rounded volumes
    f = smin(f, only((y > 1.08) & (y < 1.46), lambda q: topped(CHEST, q, 1.350), m), .012 + .030 * np.maximum(step(-ax, -.122, -.062), step(y, 1.225, 1.310)))      # on the outside it keeps a rim of its own
    f = f + front * .0022 * step(y, 1.165, 1.21) * step(-y, -1.33, -1.26) * bump(x, .013)
    f = smin(f, ball(m, (.120, 1.296, -.008), (.034, .044, .034)), .026 + .030 * step(y, 1.255, 1.310))
    f = smin(f, only(y > 1.20, THROAT, p), .045)
    f = smin(f, bone(m, (.030, 1.398, -.036), (.150, 1.360, -.036), .024, .024), .040)
    # the cleft opens below the sacrum and deepens downwards; a soft fold closes the seat above the thigh
    down = step(-y, -.945, -.850)
    f = f + back * down * (.0080 * bump(x, .026) + .0120 * bump(x, .0125)) * step(y, .725, .775)
    f = f + back * .0030 * bump(way(m, [(.020, .776, 0), (.055, .766, 0), (.090, .768, 0), (.120, .780, 0)], (0, 1)), .021) * step(ax, .016, .070) * step(-ax, -.140, -.070)
    # reliefs: collar bones, breastbone, middle of the belly, ribs, hip bones; spine, shoulder blades
    f = f - front * .0022 * step(ax, .008, .03) * step(-ax, -.125, -.070) * bump(way(m, [(.010, 1.372, 0), (.050, 1.377, 0), (.095, 1.387, 0), (.140, 1.383, 0)], (0, 1)), .0125)
    f = f + front * .0022 * bump(way(m, [(.060, 1.400, 0), (.100, 1.408, 0)], (0, 1)), .014)
    f = f + front * .0030 * bump(np.hypot(x, y - 1.392), .013)
    f = f + front * .0016 * step(y, .94, 1.04) * step(-y, -1.17, -1.08) * bump(x + .003, .020)
    f = f - front * .0022 * bump(way(m, [(.130, .955, 0), (.112, .925, 0)], (0, 1)), .024)
    f = f + back * .0058 * step(y, .93, 1.0) * step(-y, -1.37, -1.27) * bump(x + .004 * step(y, 1, 1.05) * step(-y, -1.2, -1.12), .019)
    f = f - back * .0040 * bump(way(m, [(.034, 1.13, 0), (.033, .985, 0)], (0, 1)), .021)
    f = f - back * .0032 * bump(way(m, [(.062, 1.215, 0), (.088, 1.180, 0)], (0, 1)), .032)
    f = f - back * .0028 * bump(way(m, [(.060, 1.300, 0), (.120, 1.330, 0)], (0, 1)), .026)
    # the navel: a small upright oval, steep and a little overhung above, running out softly below
    v = y - 1.018
    dent = np.hypot((x + .003) / .0056, np.where(v > 0, v / .0070, v / .0135))
    f = f + front * (.0056 * np.exp(-dent ** 2.0) + .0012 * bump(np.hypot((x + .003) / .016, v / .024), 1) - .0010 * bump(np.hypot((x + .003) / .0075, (v - .0105) / .0042), 1))
    for s in (1, -1):
        g = only((x * s > .02) & (y > .70), lambda q: topped(ARM[s], q, 1.318, .014), p)
        g = smin(g, ball(p, (s * .1635, 1.308, -.034), (.0480, .0600, .0500)), .04)
        near = (x * s > .12) & (y > .93) & (y < 1.16)
        if near.any():
            g[near] = elbow(g[near], p[near], s)
        k = only((x * s > .12) & (y < .95) & (y > .55), lambda q: hand(q, s), p)
        # forearm and hand fade out inside each other, so neither end shows
        g = smin(g + .011 * step(-y, -.850, -.796), k + .014 * step(y, .840, .888), .010)
        # the armpit: filled almost level between the folds of chest and back
        pit = 1.251 - .002 * np.clip(np.abs(z + .045) / .045, 0, 1.4) ** 2
        f = np.where((x * s > .08) & (y > 1.05), -smin(-f, g - .0060 + .060 * np.clip(y - pit, -.004, .3) / .02, .018), f)
        f = smin(f, g, .0015 + .038 * step(y, pit - .014, pit + .052))
    # the cords of the neck, from behind the ear to the breastbone
    f = f - front * 0 - .0022 * bump(way(m, [(.013, 1.392, .026), (.030, 1.43, .024), (.046, 1.475, .002)]), .012)
    skull = only(y > 1.36, head, p)
    f = smin(f, skull, .012 + .016 * step(-z, .0, .04))
    return np.maximum(f, -y) if False else np.where(y < .004, np.maximum(f, .0 - y), f)


# ---------------------------------------------------------------- mesh

def field(p):
    """body() on several cores"""
    if len(p) < 20000:
        return body(p)
    from concurrent.futures import ThreadPoolExecutor
    n = max(1, min((os.cpu_count() or 2) - 2, 8))
    # small pieces stay in the cache
    with ThreadPoolExecutor(n) as pool:
        return np.concatenate(list(pool.map(body, np.array_split(p, max(n, len(p) // 12000)))))


def spaced(marks):
    """a line of samples from (position, step) marks"""
    pos, st = zip(*marks)
    out = [pos[0]]
    while out[-1] < pos[-1]:
        out.append(out[-1] + float(np.interp(out[-1], pos, st)))
    return A(out)


def mesh(fine=1.0):
    k = fine
    xs = spaced([(0, .0030 * k), (.014, .0030 * k), (.024, .0056 * k), (.056, .0056 * k), (.064, .0026 * k), (.094, .0026 * k), (.102, .0056 * k), (.17, .0056 * k), (.195, .0027 * k), (.30, .0027 * k)])
    xs = np.concatenate([-xs[:0:-1], xs])
    ys = spaced([(-.012, .0040 * k), (.05, .0040 * k), (.10, .0062 * k), (.64, .0066 * k), (.67, .0030 * k), (.80, .0030 * k), (.88, .0062 * k), (1.38, .0062 * k), (1.46, .0044 * k), (1.52, .0028 * k), (1.60, .0028 * k), (1.72, .0050 * k)])
    zs = spaced([(-.17, .0056 * k), (-.07, .0040 * k), (-.04, .0030 * k), (.08, .0030 * k), (.10, .0042 * k), (.22, .0046 * k)])
    n = (len(xs), len(ys), len(zs))
    # only near the surface: a coarse look first
    c = 4
    X = np.stack(np.meshgrid(xs[::c], ys[::c], zs[::c], indexing="ij"), -1)
    near = field(X.reshape(-1, 3)).reshape(X.shape[:3])
    up = np.repeat(np.repeat(np.repeat(near, c, 0), c, 1), c, 2)[:n[0], :n[1], :n[2]]
    F = np.pad(up, [(0, n[i] - up.shape[i]) for i in range(3)], mode="edge").astype(np.float64)
    at = np.argwhere(np.abs(F) < .055)
    P = np.stack([xs[at[:, 0]], ys[at[:, 1]], zs[at[:, 2]]], 1)
    F[tuple(at.T)] = field(P)
    S = F < 0
    # one point in every cell the surface passes, at the middle of its crossings
    cells = np.zeros([k - 1 for k in n], int)
    corner = [(i, j, l) for i in (0, 1) for j in (0, 1) for l in (0, 1)]
    cut = lambda a, o: a[o[0]:a.shape[0] - 1 + o[0], o[1]:a.shape[1] - 1 + o[1], o[2]:a.shape[2] - 1 + o[2]]  # noqa: E731
    for o in corner:
        cells += cut(S, o)
    ids = np.argwhere((cells > 0) & (cells < 8))
    index = np.full(cells.shape, -1)
    index[tuple(ids.T)] = np.arange(len(ids))
    axes = (xs, ys, zs)
    total, many = np.zeros((len(ids), 3)), np.zeros(len(ids))
    where = lambda o: np.stack([axes[i][ids[:, i] + o[i]] for i in range(3)], 1)  # noqa: E731
    for a in corner:
        for ax in range(3):
            if a[ax]:
                continue
            b = tuple(1 if i == ax else a[i] for i in range(3))
            fa, fb = F[tuple((ids + a).T)], F[tuple((ids + b).T)]
            hit = (fa < 0) != (fb < 0)
            t = np.where(hit, fa / np.where(hit, fa - fb, 1), 0)[:, None]
            total += np.where(hit[:, None], where(a) * (1 - t) + where(b) * t, 0)
            many += hit
    V = total / many[:, None]
    quads = []
    for ax in range(3):
        o = [slice(None)] * 3
        o[ax] = slice(0, -1)
        q = [slice(None)] * 3
        q[ax] = slice(1, None)
        s0, s1 = S[tuple(o)], S[tuple(q)]
        e = np.argwhere(s0 != s1)
        u, v = (ax + 1) % 3, (ax + 2) % 3
        e = e[(e[:, u] > 0) & (e[:, v] > 0) & (e[:, u] < n[u] - 1) & (e[:, v] < n[v] - 1)]
        inside = s0[tuple(e.T)]
        du, dv = np.eye(3, dtype=int)[u], np.eye(3, dtype=int)[v]
        r = np.stack([index[tuple((e - du - dv).T)], index[tuple((e - dv).T)], index[tuple(e.T)], index[tuple((e - du).T)]], 1)
        r[~inside] = r[~inside][:, ::-1]
        quads.append(r)
    Q = np.vstack(quads)
    V = relax(V, Q)
    mid = V[Q].mean(1)
    small = (np.abs(mid[:, 0]) > .19) & (mid[:, 1] < .815) | (mid[:, 1] > 1.455) & ((mid[:, 2] > .035) | (np.abs(mid[:, 0]) > .064) & (mid[:, 1] < 1.62)) | (mid[:, 1] < .05) & (mid[:, 2] > .055)
    navel = lambda c, r: (np.hypot(c[:, 0] + .003, (c[:, 1] - 1.018) * .75) < r) & (c[:, 2] > .05)  # noqa: E731
    small |= navel(mid, .024)
    n = len(V)
    V, Q = refine(V, Q, small)
    V = relax(V, Q, 4, .4, n)
    mid = V[Q].mean(1)
    x, y, z = np.abs(mid[:, 0]), mid[:, 1], mid[:, 2]
    ears = (x > .0675) & (y > 1.525) & (y < 1.605)
    face = (x < .058) & (y > 1.488) & (y < 1.592) & (z > .058)
    n = len(V)
    V, Q = refine(V, Q, ears | face | navel(mid, .017))                                        # ears and face once more
    V = relax(V, Q, 3, .3, n)
    mid = V[Q].mean(1)
    x, y, z = np.abs(mid[:, 0]), mid[:, 1], mid[:, 2]
    eyes = (x > .011) & (x < .052) & (y > 1.560) & (y < 1.584) & (z > .064)
    lips = (x < .031) & (y > 1.496) & (y < 1.522) & (z > .064)
    wings = (x < .021) & (y > 1.524) & (y < 1.548) & (z > .064)
    n = len(V)
    V, Q = refine(V, Q, eyes | lips | wings)                                # and the fine parts a third time
    V = relax(V, Q, 3, .25, n)
    V = calm(V, Q)
    return V, Q, normals(V, Q)


def refine(V, Q, on):
    """the chosen quads in four; around them a quad and triangles close the seam (a triangle repeats its last corner)"""
    e = np.stack([Q, np.roll(Q, -1, 1)], -1)
    key = np.sort(e, -1).reshape(-1, 2)
    u, at = np.unique(key, axis=0, return_inverse=True)
    at = at.reshape(-1, 4)
    split = np.zeros(len(u), bool)
    split[at[on].ravel()] = True
    mid = np.full(len(u), -1)
    mid[split] = len(V) + np.arange(split.sum())
    c0 = len(V) + split.sum()
    M, C = mid[at], c0 + np.arange(on.sum())
    P = [V, V[u[split]].mean(1), V[Q[on]].mean(1)]
    out = [Q[~on & ~split[at].any(1)]]
    for k in range(4):
        out.append(np.stack([Q[on][:, k], M[on][:, k], C, M[on][:, (k + 3) % 4]], 1))
    extra, more, c1 = [], [], c0 + on.sum()
    for i in np.where(~on & split[at].any(1))[0]:
        ring = []
        for k in range(4):
            ring.append(Q[i, k])
            if M[i, k] >= 0:
                ring.append(M[i, k])
        c = c1 + len(more)
        more.append(V[Q[i]].mean(0))
        extra += [(a, b, c, c) for a, b in zip(ring, ring[1:] + ring[:1])]
    return np.vstack(P + [np.array(more).reshape(-1, 3)]), np.vstack(out + [np.array(extra, int).reshape(-1, 4)])



def slope(p, h=.0006):
    d = np.vstack([np.eye(3), -np.eye(3)]) * h
    v = field((p[None] + d[:, None]).reshape(-1, 3)).reshape(6, -1)
    return (v[:3] - v[3:]).T / (2 * h)


TETRA = A([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], float)


def slope4(p, h=.0004):
    """slope and value from four samples"""
    v = field((p[None] + TETRA[:, None] * h).reshape(-1, 3)).reshape(4, -1)
    return (v.T @ TETRA) / (4 * h), v.mean(0)


def relax(V, Q, rounds=6, share=.55, new=0):
    """evens the quads out along the surface and puts every point exactly on it; with new, only points from there on and their neighbours"""
    from scipy.sparse import coo_matrix, diags
    e = np.vstack([Q[:, [k, (k + 1) % 4]] for k in range(4)])
    e = e[e[:, 0] != e[:, 1]]
    e = np.vstack([e, e[:, ::-1]])
    m = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(V), len(V))).tocsr()
    m.data[:] = 1
    m = diags(1 / np.maximum(np.asarray(m.sum(1)).ravel(), 1)) @ m
    on = np.zeros(len(V), bool)
    on[new:] = True
    on[e[on[e[:, 0]], 1]] = True
    on = np.where(on)[0]
    m, V = m[on], V.copy()

    def settle():
        g, f = slope4(V[on])
        l = np.maximum(np.linalg.norm(g, axis=1), .3)[:, None]
        d = g * f[:, None] / l ** 2
        V[on] -= d * np.minimum(1, .004 / np.maximum(np.linalg.norm(d, axis=1), 1e-9))[:, None]
        return g, l

    g, l = settle()
    for i in range(rounds):      # slide along the surface only
        d = (m @ V) - V[on]
        V[on] += (d - g * ((d * g).sum(1) / l[:, 0] ** 2)[:, None]) * share
        g, l = settle()
    settle()
    V[:, 1] = np.maximum(V[:, 1], 0)
    return V


def calm(V, Q, rounds=40):
    """the skin in the vault of the armpits, narrower than the grid can follow, is evened out by itself"""
    from scipy.sparse import coo_matrix, diags
    e = np.vstack([Q[:, [k, (k + 1) % 4]] for k in range(4)])
    e = e[e[:, 0] != e[:, 1]]
    e = np.vstack([e, e[:, ::-1]])
    m = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(V), len(V))).tocsr()
    m.data[:] = 1
    m = diags(1 / np.maximum(np.asarray(m.sum(1)).ravel(), 1)) @ m
    x, y, z = np.abs(V[:, 0]), V[:, 1], V[:, 2]
    on = np.exp(-(((x - .137) / .020) ** 4 + ((y - 1.248) / .036) ** 4 + ((z + .045) / .058) ** 4))
    on = np.where(on > .01, on, 0)[:, None]
    for i in range(rounds):
        V = V + on * .55 * (m @ V - V)
        V = V - on * .50 * (m @ V - V)      # and the volume given back
    for i in range(6):
        V = V + on * .5 * (m @ V - V)
    # the side of the chest under it is filled outwards only, level between the breast and the back; the armpit keeps its height
    side = np.sign(V[:, 0])
    n = normals(V, Q)[:, 0] * side
    on = (step(np.abs(V[:, 0]), .085, .105) * step(-np.abs(V[:, 0]), -.165, -.150) * step(V[:, 1], 1.120, 1.165) * step(-V[:, 1], -1.268, -1.220)
          * step(V[:, 2], -.118, -.095) * step(-V[:, 2], -.042, -.008) * step(n, .15, .5))
    for _ in range(12):
        on = m @ on
    i = np.where(on > .01)[0]
    part, was = m[i], V[:, 0].copy()
    for _ in range(260):
        more = np.maximum((part @ V[:, 0] - V[i, 0]) * side[i], 0) * on[i]
        V[i, 0] += side[i] * np.minimum(more, np.maximum(.009 * on[i] - (V[i, 0] - was[i]) * side[i], 0))
    # and what is left of its rim is evened out with the vault
    x, y, z = np.abs(V[:, 0]), V[:, 1], V[:, 2]
    on = np.exp(-(((x - .138) / .030) ** 4 + ((y - 1.228) / .048) ** 4 + ((z + .036) / .070) ** 4))
    on = np.where(on > .01, on, 0)[:, None]
    for _ in range(45):
        V = V + on * .55 * (m @ V - V)
    # above the breast it runs over into the shoulder without a crease
    on = np.exp(-(((x - .108) / .036) ** 4 + ((y - 1.262) / .040) ** 4 + ((z - .050) / .050) ** 4))
    on = np.where(on > .01, on, 0)[:, None]
    for _ in range(70):
        V = V + on * .55 * (m @ V - V)
    print("side of the chest filled by", round(float(np.abs(V[:, 0] - was).max() * 1000), 1), "mm at most")
    return V


def normals(V, Q):
    n = np.zeros_like(V)
    c = np.cross(V[Q[:, 2]] - V[Q[:, 0]], V[Q[:, 3]] - V[Q[:, 1]])
    for k in range(4):
        np.add.at(n, Q[:, k], c * (1 if k < 3 else (Q[:, 3] != Q[:, 2])[:, None]))
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def save(path, V, Q, N):
    import mannequin_bones
    from p3dlib import e3m, mlod
    L = mlod.Lod(1)
    L.points = (V * (1, 1, -1)).astype(np.float32)
    L.pt_flags = np.zeros(len(V), np.uint32)
    L.normals = (N * (-1, -1, 1)).astype(np.float32)
    n = len(Q)
    three = Q[:, 2] == Q[:, 3]
    L.face_nv, L.face_pt = np.where(three, 3, 4).astype(np.uint8), np.where(three[:, None] & (np.arange(4) == 3), 0, Q).astype(np.int32)
    L.face_nrm = L.face_pt.copy()
    L.face_uv = np.stack([V[Q][..., 0] + .5, 1 - V[Q][..., 1] / 1.75], -1).astype(np.float32)
    L.face_flags = np.zeros(n, np.uint32)
    L.face_tex, L.face_mat = np.zeros(n, np.int32), np.zeros(n, np.int32)
    L.textures, L.materials = ["#(argb,8,8,3)color(0.62,0.61,0.59,1,CO)"], [""]
    lods = [L]
    bones, motions = mannequin_bones.dress(lods, mlod, sys.modules[__name__], V, Q)
    m = e3m.from_lods(lods, "mannequin", meta={"asset": {"name": "mannequin", "title": "Figurína", "generator": "P3DITOR tools/make_mannequin.py"},
                                              "bones": bones, "motions": motions})
    m.meta["materials"][0].update(name="mannequin", tint=[.62, .61, .59], roughness=.6, metallic=0.0)
    return e3m.write(path, m)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    V, Q, N = mesh(float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
    print("points", len(V), "quads", len(Q), "low", V.min(0).round(3), "high", V.max(0).round(3))
    print(save(out, V, Q, N))
