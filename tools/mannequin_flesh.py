"""How the flesh round a shoulder gives way: a block of soft cells between the bones, bent into a few poses,
and the shares of the bones that come nearest to it. Used by mannequin_bones.py."""
import numpy as np

A = np.array
CELL = .0075
SHARE = dict(side=.33, front=.24)       # of every lift of the arm the shoulder blade carries a third, round a point near its inner end
TILT = .25      # and when the arm goes forward, it tips along with it by this much


def follow(k, way):
    """(axis, share): how the shoulder blade goes along with the arm lifted to the side or forward; and the share left to the arm"""
    v = A([0, 0, k * SHARE[way]]) + (A([-TILT, 0, 0]) if way == "front" else 0)
    n = np.linalg.norm(v)
    return v / n, n, 1 - (TILT if way == "front" else SHARE[way])


def turn(axis, deg):
    x, y, z = A(axis, float) / np.linalg.norm(axis)
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    k = A([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + s * k + (1 - c) * k @ k


def poses(k, at_arm, at_collar):
    """[(name, collar, arm)], each a turn and a shift from the rest; chest and neck stand still"""
    out = []
    for axis, way, list_ in ((A([0, 0, k]), "side", (30, 60, 90, 115, 140)), (A([-1, 0, 0]), "front", (30, 60, 90, 115))):
        with_, share, rest = follow(k, way)
        for deg in list_:
            C = turn(with_, deg * share)
            c = at_collar - C @ at_collar
            R = C @ turn(axis, deg * rest)
            j = C @ at_arm + c
            out.append((axis[2] != 0, deg, (C, c), (R, j - R @ at_arm)))
    return out


def block(M, k, at_arm, at_collar):
    """cells inside the skin, which of them are bone, and who is joined to whom"""
    xs, ys, zs = (np.arange(a, b, CELL) for a, b in ((.030, .270), (1.070, 1.470), (-.140, .125)))
    G = np.stack(np.meshgrid(xs, ys, zs, indexing="ij"), -1)
    shape = G.shape[:3]
    P = G.reshape(-1, 3) * (k, 1, 1)
    F = M.field(P)
    inside = F < .001
    idx = np.full(len(P), -1)
    idx[inside] = np.arange(inside.sum())
    I = np.arange(len(P)).reshape(shape)
    pairs = []
    for d in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, -1, 0), (1, 0, 1), (1, 0, -1), (0, 1, 1), (0, 1, -1)):
        cut = lambda s, n: slice(max(0, -s), n - max(0, s))  # noqa: E731
        a = I[tuple(cut(s, n) for s, n in zip(d, shape))].ravel()
        b = I[tuple(cut(-s, n) for s, n in zip(d, shape))].ravel()
        on = inside[a] & inside[b]
        a, b = a[on], b[on]
        free = np.max([M.field(P[a] * (1 - t) + P[b] * t) for t in (.35, .65)], axis=0) < .0005     # no air between them
        pairs.append(np.c_[idx[a[free]], idx[b[free]]])
    P, F = P[inside], F[inside]
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    E = np.vstack(pairs)
    _, part = connected_components(coo_matrix((np.ones(len(E)), E.T), (len(P),) * 2))
    keep = part == np.bincount(part).argmax()
    new = np.cumsum(keep) - 1
    E = new[E[keep[E[:, 0]]]]
    P, F = P[keep], F[keep]
    bone = np.zeros(len(P), int)            # 0 soft, 1 stands still, 2 collar bone and shoulder blade, 3 arm
    x, y, z = P[:, 0] * k, P[:, 1], P[:, 2]
    arm = M.bone(P, at_arm, A([M.ELBOW[k][0](1.045), 1.045, M.ELBOW[k][1](1.045)]), 0., 0.)
    tip = at_arm + (0, .030, 0)
    bone[(F < -.024) & (x < .105) & (y < 1.34)] = 1
    bone[(x < .040) | (y < 1.085) & (x < .15)] = 1
    bone[M.bone(P, at_collar + (k * .01, .004, .008), tip, 0., 0.) < .010] = 2
    bone[M.bone(P, at_arm + (-k * .045, -.010, -.035), tip + (0, 0, -.012), 0., 0.) < .010] = 2    # the spine of the shoulder blade
    bone[(arm < .012) | (np.linalg.norm(P - at_arm, axis=1) < .021)] = 3
    bone[(y < 1.095) & (arm < .06) & (x > .14)] = 3
    return P, E, bone


def bend(P, E, bone, moves):
    """as rigid as possible: every cell keeps its shape as well as its neighbours let it"""
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import splu
    n = len(P)
    a, b = np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]]
    S = coo_matrix((np.ones(len(a)), (a, b)), (n, n)).tocsr()
    L = (diags(np.asarray(S.sum(1)).ravel()) - S).tocsr()
    free = np.where(bone == 0)[0]
    held = np.where(bone > 0)[0]
    solve = splu(L[free][:, free].tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0, options={"SymmetricMode": True})
    side = L[free][:, held]
    rest = P[a] - P[b]
    order = np.argsort(a, kind="stable")
    start = np.r_[0, np.cumsum(np.bincount(a, minlength=n))][:-1]
    out, X, last = [], P.copy(), None
    for kind, deg, C, R in moves:
        if kind != last:
            X, last = P.copy(), kind
        for i, (r, t) in ((2, C), (3, R)):
            on = bone == i
            X[on] = P[on] @ r.T + t
        for _ in range(28):
            d = X[a] - X[b]
            H = np.add.reduceat((rest[:, :, None] * d[:, None, :])[order], start, axis=0)
            U, _, Vt = np.linalg.svd(H)
            sign = np.sign(np.linalg.det(np.einsum("nij,njk->nik", U, Vt)))
            U[:, :, 2] *= sign[:, None]
            Rn = np.einsum("nji,nkj->nik", Vt, U)
            e = np.einsum("nij,nj->ni", (Rn[a] + Rn[b]) / 2, rest)
            rhs = np.add.reduceat(e[order], start, axis=0)
            X[free] = solve.solve(rhs[free] - side @ X[held])
        out.append(X.copy())
    return out


def shares(M, V, k, at_arm, at_collar):
    """(near, collar, arm): for the points of the skin near this shoulder the shares that follow the flesh best"""
    from scipy.spatial import cKDTree
    P, E, bone = block(M, k, at_arm, at_collar)
    moves = poses(k, at_arm, at_collar)
    X = bend(P, E, bone, moves)
    x, y = V[:, 0] * k, V[:, 1]
    near = np.where((x > .042) & (x < .26) & (y > 1.10) & (y < 1.455))[0]
    v = V[near]
    # the skin moves with the cells round it, but only with those on its own side of the armpit
    d, j = cKDTree(P).query(v, 24)
    mid = np.max([M.field((v[:, None] * (1 - t) + P[j] * t).reshape(-1, 3)).reshape(j.shape) for t in (.4, .7)], axis=0)
    w = np.exp(-(d / .0085) ** 2) * (mid < .0006) + 1e-12
    w /= w.sum(1, keepdims=True)
    c0 = (w[..., None] * P[j]).sum(1)
    rows, goal = [], []
    for (_, _, (C, c), (R, r)), Xp in zip(moves, X):
        # the cells' own turn and shift, carried on to the skin
        c1 = (w[..., None] * Xp[j]).sum(1)
        p, q = P[j] - c0[:, None], Xp[j] - c1[:, None]
        B = np.einsum("nk,nki,nkj->nij", w, p, p) + np.eye(3) * 2e-7
        J = np.einsum("nk,nki,nkj->nij", w, q, p)
        U, _, Vt = np.linalg.svd(J @ np.linalg.inv(B))
        U[:, :, 2] *= np.sign(np.linalg.det(U @ Vt))[:, None]
        target = c1 + np.einsum("nij,nj->ni", U @ Vt, v - c0)
        rows.append(np.stack([v @ C.T + c - v, v @ R.T + r - v], 2))
        goal.append(target - v)
    D, g = np.concatenate(rows, 1), np.concatenate(goal, 1)
    AA = np.einsum("nki,nkj->nij", D, D) + np.eye(2) * 2e-5
    Ab = np.einsum("nki,nk->ni", D, g)
    # least squares on the triangle collar >= 0, arm >= 0, collar + arm <= 1
    cost = lambda s: np.einsum("ni,nij,nj->n", s, AA, s) - 2 * (s * Ab).sum(1)  # noqa: E731
    s0 = np.linalg.solve(AA, Ab[..., None])[..., 0]
    ok = (s0 >= 0).all(1) & (s0.sum(1) <= 1)
    cand = [np.c_[np.clip(Ab[:, 0] / AA[:, 0, 0], 0, 1), 0 * s0[:, 0]], np.c_[0 * s0[:, 0], np.clip(Ab[:, 1] / AA[:, 1, 1], 0, 1)]]
    u = A([1., -1.])
    t = np.clip(((Ab - AA[:, :, 1]) @ u) / np.einsum("i,nij,j->n", u, AA, u), 0, 1)
    cand.append(np.c_[t, 1 - t])
    best = np.argmin([cost(c) for c in cand], axis=0)
    s = np.where(ok[:, None], s0, np.stack(cand)[best, np.arange(len(v))])
    err = np.linalg.norm((np.einsum("nki,ni->nk", D, s) - g).reshape(len(v), len(moves), 3), axis=2)
    print(f"shoulder {'l' if k > 0 else 'r'}: {len(P)} cells, skin off the flesh by {err.mean() * 1000:.1f} mm on average, {np.quantile(err, .99) * 1000:.0f} mm at most of 99 %")
    return near, s[:, 0], s[:, 1], (P, E, bone, X, moves)
