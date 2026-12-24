"""The bones of the mannequin: joints from the sizes the body is made of, weights of the skin, and sliders to try them.

Names and order are those of the engine's person (zara-engine/tools/person.md), so the same motions fit.
+X is its left, +Y up, +Z ahead, metres.
"""
import numpy as np

import mannequin_flesh

A = np.array
FINGERS = ("index", "middle", "ring", "little")
SIDES = (("l", 1), ("r", -1))


def unit(v):
    return A(v, float) / np.linalg.norm(v)


def skeleton(M):
    """[(name, parent, joint)], {bone: the pieces of line its skin lies around}, {side: the axes of the hand}"""
    at = {"hips": (0, .930, -.010), "spine": (-.002, 1.015, -.022), "chest": (-.003, 1.135, -.030), "neck": (.002, 1.402, -.036), "head": (.001, 1.512, .002)}
    up = {"hips": None, "spine": "hips", "chest": "spine", "neck": "chest", "head": "neck"}
    lines, palm = {}, {}

    def put(name, parent, p):
        at[name], up[name] = A(p, float), parent

    for s, k in SIDES:
        put(f"collar_{s}", "chest", (k * .066, 1.385, -.040))
        put(f"arm_{s}", f"collar_{s}", (k * .1590, 1.343, -.036))
        put(f"forearm_{s}", f"arm_{s}", (M.ELBOW[k][0](1.045), 1.045, M.ELBOW[k][1](1.045)))
        o, d, b, n, fingers, thumb = M.digits(k)
        palm[s] = d, b, n
        put(f"hand_{s}", f"forearm_{s}", o)
        for i in range(3):
            put(f"thumb{i + 1}_{s}", f"thumb{i}_{s}" if i else f"hand_{s}", thumb[i])
            lines[f"thumb{i + 1}_{s}"] = [(thumb[i], thumb[i + 1])]
        lines[f"hand_{s}"] = [(o, thumb[0])]
        for f, pts in zip(FINGERS, fingers):
            for i in range(3):
                put(f"{f}{i + 1}_{s}", f"{f}{i}_{s}" if i else f"hand_{s}", pts[i + 1])
                lines[f"{f}{i + 1}_{s}"] = [(pts[i + 1], pts[i + 2])]
            lines[f"hand_{s}"].append((o, pts[1]))
        leg = lambda y: A([M.LEGS[k].t(y)[0], y, M.LEGS[k].t(y)[1]])  # noqa: E731
        put(f"thigh_{s}", "hips", (k * .0850, .892, -.004))
        put(f"shin_{s}", f"thigh_{s}", leg(.480))
        t = np.radians(M.SPLAY[k]) * k
        ahead = A([np.sin(t), 0, np.cos(t)])
        ankle = leg(.082)
        put(f"foot_{s}", f"shin_{s}", ankle)
        ball = ankle * (1, 0, 1) + ahead * .134 + A([0, .016, 0])
        put(f"toes_{s}", f"foot_{s}", ball)
        lines[f"foot_{s}"] = [(ankle, ball), (ankle, ankle * (1, 0, 1) - ahead * .035 + A([0, .025, 0]))]
        lines[f"toes_{s}"] = [(ball, ball + ahead * .045)]
    at = {b: A(v, float) for b, v in at.items()}
    for s, _ in SIDES:
        for a, b in (("collar", "arm"), ("arm", "forearm"), ("forearm", "hand"), ("thigh", "shin"), ("shin", "foot")):
            lines[f"{a}_{s}"] = [(at[f"{a}_{s}"], at[f"{b}_{s}"])]
    lines["hips"] = [(at["hips"], at["spine"]), (at["hips"], at["thigh_l"]), (at["hips"], at["thigh_r"])]
    lines["spine"], lines["chest"], lines["neck"] = [(at["spine"], at["chest"])], [(at["chest"], at["neck"])], [(at["neck"], at["head"])]
    lines["head"] = [(at["head"], at["head"] + (0, .10, 0)), (at["head"], at["head"] + (0, -.022, .068))]
    order = []

    def walk(b):
        order.append((b, up[b], at[b]))
        for c in at:
            if up[c] == b:
                walk(c)
    walk("hips")
    return order, lines, palm


FAR = (.018, .034, 1.225, 1.310)       # how far the shares spread, below and over the shoulder, and between which heights that changes
REACH = (-.014, .026, 1.280, 1.345)      # from how far off the trunk the arm takes the skin along, and between which heights that rule ends
LIFT = (.050, .115, 1.310, 1.370)      # inwards of the first x the ribs hold the skin, outwards of the second the collar bone; from which height on


def weights(M, V, Q, order, lines):
    """(points, bones), at most four each. Every point starts with its nearest bone; then the shares spread along the
    skin like heat, further where the limb is thick. Nothing jumps through the air, so the hand does not pull the thigh."""
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import splu
    names = [b for b, _, _ in order]
    D = np.empty((len(V), len(names)))
    for i, b in enumerate(names):
        D[:, i] = np.min([M.bone(V, p, q, 0., 0.) for p, q in lines[b]], axis=0)
        if b.startswith("collar"):
            D[:, i] += .030 * np.clip((1.365 - V[:, 1]) / .030, 0, 1)      # it lies just under the skin, the ribs deep
    near = D.copy()
    for s, k in SIDES:
        arm = np.minimum(M.ARM[k](V), M.hand(V, k)) < np.minimum(np.minimum(M.TRUNK(V), M.LEGS[k](V)), M.THROAT(V)) - .002
        arm &= (V[:, 0] * k > .12) & (V[:, 1] < 1.36)
        mine = A([b.endswith("_" + s) and b.split("_")[0].rstrip("123") in ("arm", "forearm", "hand", "thumb") + FINGERS for b in names])
        near[np.ix_(arm, ~mine)] = 9
        near[np.ix_(~arm, mine)] = 9
    first = near.argmin(1)
    d = np.clip(D[np.arange(len(V)), first], .004, .050)

    T = np.vstack([Q[:, :3], Q[Q[:, 2] != Q[:, 3]][:, [0, 2, 3]]])
    n, L, area = len(V), 0, np.zeros(len(V))
    for i in range(3):
        a, b, c = T[:, i], T[:, (i + 1) % 3], T[:, (i + 2) % 3]
        u, v = V[b] - V[a], V[c] - V[a]
        x = np.linalg.norm(np.cross(u, v), axis=1)
        cot = np.clip((u * v).sum(1) / np.maximum(x, 1e-14), .02, 20) / 2
        L = L + coo_matrix((np.r_[cot, cot], (np.r_[b, c], np.r_[c, b])), (n, n)).tocsr()
        area += np.bincount(a, x / 6, n)
    H = area * 1.6 / d ** 2
    solve = splu((diags(np.asarray(L.sum(1)).ravel() + H) - L).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0, options={"SymmetricMode": True})
    W = np.maximum(solve.solve(H[:, None] * (first[:, None] == np.arange(len(names)))), 0)
    W /= W.sum(1, keepdims=True)
    at = {b: p for b, _, p in order}
    # the shoulders by how the flesh between the bones gives way, spread a little along the skin
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        both = list(pool.map(lambda sk: mannequin_flesh.shares(M, V, sk[1], at[f"arm_{sk[0]}"], at[f"collar_{sk[0]}"]), SIDES))
    for (s, k), (near, collar, arm, _) in zip(SIDES, both):
        a, c = names.index(f"arm_{s}"), names.index(f"collar_{s}")
        x, y = V[near, 0] * k, V[near, 1]
        on = np.zeros(n)
        on[near] = M.step(x, .042, .062) * M.step(y, 1.115, 1.165) * M.step(-y, -1.452, -1.425)
        new = np.zeros((n, 2))
        new[near] = np.c_[collar, arm]
        new = W[:, [c, a]] * (1 - on[:, None]) + new * on[:, None]
        # the muscle from neck to shoulder is lifted with the collar bone and the shoulder blade, not left lying on the ribs
        lift = M.step(V[:, 1], *LIFT[2:]) * np.clip((V[:, 0] * k - LIFT[0]) / (LIFT[1] - LIFT[0]), 0, 1) * on
        new[:, 0] = np.maximum(new[:, 0], (1 - new[:, 1]) * lift)
        # below the shoulder the arm stretches its own skin, not that of the breast and the ribs
        across = M.TRUNK(V) - M.ARM[k](V)               # less than nothing on the trunk, more on the arm
        low = 1 - M.step(V[:, 1], *REACH[2:])
        new *= (1 - low * (1 - M.step(across, *REACH[:2])))[:, None]
        # the breast hangs on the chest alone
        new *= (1 - M.step(V[:, 2], -.015, .010) * (1 - M.step(V[:, 1], 1.270, 1.345)) * (1 - M.step(V[:, 0] * k, .122, .150)))[:, None]
        # a little everywhere; far over the top, where a wide roll of skin has to slip under the point of the shoulder
        spread = lambda far: splu((diags(area) + far ** 2 * (diags(np.asarray(L.sum(1)).ravel()) - L)).tocsc(), permc_spec="MMD_AT_PLUS_A",  # noqa: E731
                                  diag_pivot_thresh=0, options={"SymmetricMode": True}).solve(area[:, None] * new)
        with ThreadPoolExecutor(2) as pool:
            little, wide = pool.map(spread, FAR[:2])
        top = M.step(V[:, 1], *FAR[2:])[:, None]
        new = np.clip(little * (1 - top) + wide * top, 0, 1) * (on > 0)[:, None] + W[:, [c, a]] * (on <= 0)[:, None]
        still = 1 - W[:, c] - W[:, a]
        left = np.maximum(1 - new.sum(1), 0)
        chest = names.index("chest")
        rest = np.where(still > .02, left / np.maximum(still, .02), 0)
        lost = np.where(still > .02, 0, left)
        W *= rest[:, None]
        W[:, chest] += lost
        W[:, c], W[:, a] = new[:, 0], new[:, 1]
    W /= W.sum(1, keepdims=True)
    # small shares fade out to nothing, a cut would leave a ledge; so does the fifth bone
    W /= W.sum(1, keepdims=True)
    W = W * W / (W + .025)
    W = np.maximum(W - np.maximum(.002, np.sort(W, axis=1)[:, -5:-4]), 0)
    W /= W.sum(1, keepdims=True)
    # whole 255ths that add up to one exactly
    raw = W * 255
    out = np.floor(raw)
    rest = (255 - out.sum(1)).round().astype(int)
    rank = np.argsort(np.argsort(-(raw - out), axis=1), axis=1)
    return (out + (rank < rest[:, None])).astype(int)


X, Y, Z = A([1., 0, 0]), A([0, 1., 0]), A([0, 0, 1.])


def sliders(order, palm, lines):
    """[(slider, bone, axis, least, most)], degrees by the right hand rule, zero is the pose it stands in"""
    out = [("spine_bend", "spine", X, -20, 40), ("spine_bend", "chest", X, -12, 25), ("spine_side", "spine", Z, -18, 18), ("spine_side", "chest", Z, -12, 12),
           ("spine_twist", "spine", Y, -15, 15), ("spine_twist", "chest", Y, -25, 25),
           ("neck_bend", "neck", X, -20, 20), ("neck_bend", "head", X, -25, 25), ("neck_side", "neck", Z, -18, 18), ("neck_side", "head", Z, -12, 12),
           ("neck_twist", "neck", Y, -30, 30), ("neck_twist", "head", Y, -40, 40),
           ("neck_twist", "chest", Y, -9, 9), ("neck_twist", "spine", Y, -5, 5)]      # a far look over the shoulder takes the trunk along a little
    for s, k in SIDES:
        d, b, n = palm[s]
        out += [(f"collar_{s}", f"collar_{s}", Z * k, -8, 25), (f"shoulder_side_{s}", f"arm_{s}", Z * k, -6, 150), (f"shoulder_front_{s}", f"arm_{s}", -X, -45, 150),
                (f"elbow_{s}", f"forearm_{s}", -X, 0, 135), (f"wrist_{s}", f"hand_{s}", np.cross(d, n), -60, 65),
                (f"hip_side_{s}", f"thigh_{s}", Z * k, -12, 45), (f"hip_front_{s}", f"thigh_{s}", -X, -20, 110), (f"knee_{s}", f"shin_{s}", X, 0, 135),
                (f"ankle_{s}", f"foot_{s}", X, -20, 45), (f"toes_{s}", f"toes_{s}", -X, -25, 50)]
        # a hand that holds already closes less and opens more
        for f in FINGERS:
            for i, most in enumerate((75, 90, 60) if k > 0 else (55, 70, 40) if f == "index" else (20, 12, 10)):
                p, q = lines[f"{f}{i + 1}_{s}"][0]
                out.append((f"fingers_{s}", f"{f}{i + 1}_{s}", np.cross(q - p, n), -15 if k > 0 else (-8, -6, -3)[i] if f == "index" else (-45, -72, -38)[i], most))
        for i, most in enumerate((20, 35, 50) if k > 0 else (5, 8, 10)):
            p, q = lines[f"thumb{i + 1}_{s}"][0]
            out.append((f"thumb_{s}", f"thumb{i + 1}_{s}", np.cross(q - p, -b + n * .8), -12 if k > 0 else (-14, -12, -10)[i], most))
    return out


def dress(m_lods, mlod, M, V, Q):
    """puts the weights into the visible LOD and the axes into a memory LOD; the bones and motions for META"""
    L = m_lods[0]
    order, lines, palm = skeleton(M)
    W = weights(M, V, Q, order, lines)
    main = W[Q].sum(1).argmax(1)
    for i, (b, _, _) in enumerate(order):
        s = mlod.Selection.empty(b, len(V), len(Q))
        s.pt[:] = A([mlod.byte_from_weight(k / 255) if k else 0 for k in range(256)], np.uint8)[W[:, i]]
        s.face[main == i] = 1
        L.taggs.append((b, s))
    at = {b: p for b, _, p in order}
    pts, motions, lines_of = [], [], []
    for name, b, axis, lo, hi in sliders(order, palm, lines):
        i = len(lines_of)
        a = f"axis_{name}_{b}"
        lines_of.append((a, len(pts)))
        pts += [at[b], at[b] + unit(axis) * .05]
        # fingers of one slider go by share, single joints by degrees
        shared = name.startswith(("fingers", "thumb", "spine", "neck"))
        r = [-1, 1] if shared else [lo, hi]
        if shared and lo != -hi:        # two halves, so that zero stays the pose it stands in
            motions.append(dict(name=f"{name}_{b}_open", source=name, bone=b, range=[-1, 0], start=0, type="rotate", axis={"line": a}, degrees=[lo, 0]))
            motions.append(dict(name=f"{name}_{b}", source=name, bone=b, range=[0, 1], start=0, type="rotate", axis={"line": a}, degrees=[0, hi]))
        else:
            motions.append(dict(name=f"{name}_{b}" if shared else name, source=name, bone=b, range=r, start=0, type="rotate", axis={"line": a}, degrees=[lo, hi]))
    # the collar bone and the shoulder blade carry a part of every lift of the arm
    for s, k in SIDES:
        for way in mannequin_flesh.SHARE:
            axis, share, rest = mannequin_flesh.follow(k, way)
            m = next(m for m in motions if m["name"] == f"shoulder_{way}_{s}")
            lo, hi = m["range"]
            m["degrees"] = [lo * rest, hi * rest]
            a = f"axis_collar_{s}_{way}"
            lines_of.append((a, len(pts)))
            pts += [at[f"collar_{s}"], at[f"collar_{s}"] + axis * .05]
            motions.append(dict(name=f"collar_{s}_follows_{way}", source=m["source"], bone=f"collar_{s}", range=[lo, hi], start=0, type="rotate",
                                axis={"line": a}, degrees=[lo * share, hi * share]))
    K = mlod.Lod(1e15)
    K.points = (A(pts) * (1, 1, -1)).astype(np.float32)
    K.pt_flags = np.zeros(len(pts), np.uint32)
    for a, i in lines_of:
        s = mlod.Selection.empty(a, len(pts), 0)
        s.pt[i:i + 2] = 1
        K.taggs.append((a, s))
    m_lods.append(K)
    bones = [dict(name=b, at=[round(float(x), 6) for x in p], **({"parent": u} if u else {})) for b, u, p in order]
    return bones, motions
