#!/usr/bin/env python3
"""Rozbali a naskladej UV modelu na ctverec + sablonu pro generovani textury.

Model si prinese vlastni UV do nejakeho hotoveho atlasu. Kdyz ale chces texturu
vygenerovat (treba AI), potrebujes opacne: cistou, husto rovnomernou a naskladanou
UV mapu na ctvercovem listu, kam se da malovat. To dela tohle.

Postup:

  1 ostrovy   Facy se slepi do ostrovu pres sdilene hrany, dokud se jejich
              normaly nerozejdou o vic nez --angle. Zakriveny povrch (bok valce)
              tak zustane JEDEN ostrov - rozbaleni nize si s krivosti poradi.
  2 rez       Ostrov musi byt topologicky disk, jinak ho nejde rozlozit do roviny.
              Prstenec (bok valce ma dva okraje) se rozstrihne po ceste mezi
              okraji. Rez se hleda jako cut graph: kostra dualniho grafu, zbytek
              hran je sev, a slepe vetve seva se orizou.
  3 rozbaleni LSCM (least squares conformal maps) - hleda mapovani, ktere co
              nejmin krivi uhly. Bok valce se rozvine do obdelniku, ne do
              slozene harmoniky, jak to delala planarni projekce.
              Ostrov, ktery po rozbaleni lezi sam na sobe, se rozdeli a zkusi
              znovu (--no-split vypne). --planar vynuti starou planarni projekci.
  4 hustota   VSECHNY ostrovy dostanou jedno spolecne meritko metr -> texel, aby
              textura mela po celem modelu stejnou hustotu. Meritko se najde
              binarnim hledanim jako nejvetsi, pri kterem se to jeste vejde.
  5 skladani  Sklada se podle SKUTECNEHO TVARU ostrova, ne podle jeho
              obdelnikove obalky - maly ostrov tak zaleze do diry ve velkem
              (kotouc doprostred prstence). Kolize se pocitaji korelaci pres
              FFT, ostrov smi lezet i na boku. --bbox-pack vrati stary skyline
              packer, ktery skladal obalky.
  6 gutter    Kolem kazdeho ostrova zustane --pad texelu prazdno ("non-readable
              zone"). Bez toho pri zmensovani mipmap prosakne barva ze sousedniho
              ostrova pres sev.

Kontroluje se, ne odhaduje: zadne UV mimo <0,1>, zadny texel nepatri dvema
ostrovum, ZADNY OSTROV NELEZI SAM NA SOBE, zadny prevraceny trojuhelnik,
a mezi ostrovy je opravdu aspon --pad texelu (merene erozi masky).

    py tools/uv_pack.py model.json out.json [--size=1024] [--pad=8] [--angle=40]
                                            [--planar] [--no-split] [--no-key]
                                            [--keep-uv] [--seam-tol=5]

--keep-uv UV NEPREPISUJE: vezme UV, ktere model uz ma (napr. autorske mapovani
z generatoru - u vejce je klasicka mapa sveta lepsi nez cokoliv, co vymysli
automat), rozdeli je na ostrovy podle svu a udela z nich stejnou sablonu
a stejne kontroly. Hodi se i jako revize rucniho mapovani.

Vystup:
    out.json           model s prepsanymi UV
    out_uv_layout.png  ostrovy barevne + drateny model + cisla, sablona k malovani
    out_uv_mask.png    bile ostrovy na cerne, pouzitelne jako maska
    out_uv_key.png     tri pohledy na model obarvene stejne jako ostrovy -
                       podle nej se pozna, ktery ostrov je ktera cast veci
    out_uv_brief.md    popis kazdeho ostrova (kam kouka, rozmer, plocha) -
                       tohle hodis AI spolu s layoutem

POZOR: prepsanim UV prestane platit puvodni atlas. Novy model patri k nove
texture, ne k te stare.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict, deque

import numpy as np

pts_g = None          # souradnice modelu pro hledani sevu (nastavi main)


# ----------------------------------------------------------------- ostrovy ----

def face_normals(pts, tri):
    n = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-30)[:, None], ln / 2


def edge_map(tri, faces_idx):
    """hrana -> facy ostrova, ktere ji sdili."""
    by_edge = defaultdict(list)
    for fi in faces_idx:
        for k in range(3):
            a, b = int(tri[fi, k]), int(tri[fi, (k + 1) % 3])
            by_edge[(a, b) if a < b else (b, a)].append(fi)
    return by_edge


def build_charts(pts, tri, nrm, max_angle):
    """Spojite skupiny facet, kde se normaly sousedu nerozejdou o vic nez uhel."""
    by_edge = edge_map(tri, range(len(tri)))
    parent = list(range(len(tri)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    cos_lim = math.cos(math.radians(max_angle))
    for fl in by_edge.values():
        for i in range(len(fl)):
            for j in range(i + 1, len(fl)):
                a, b = fl[i], fl[j]
                if float(np.dot(nrm[a], nrm[b])) < cos_lim:
                    continue
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[ra] = rb
    groups = defaultdict(list)
    for fi in range(len(tri)):
        groups[find(fi)].append(fi)
    return list(groups.values())


# --------------------------------------------------------------------- rez ----

def boundary_loops(by_edge, boundary):
    """Okrajove hrany rozdelene na uzavrene cykly (vrcholy)."""
    adj = defaultdict(list)
    for (a, b) in boundary:
        adj[a].append(b)
        adj[b].append(a)
    seen, out = set(), []
    for v in adj:
        if v in seen:
            continue
        comp, q = set(), deque([v])
        seen.add(v)
        while q:
            x = q.popleft()
            comp.add(x)
            for y in adj[x]:
                if y not in seen:
                    seen.add(y)
                    q.append(y)
        out.append(comp)
    return out


def shortest_link(pts, by_edge, loop_a, loop_b):
    """Nejkratsi cesta po hranach z jednoho okraje na druhy -> mnozina hran."""
    import heapq
    adj = defaultdict(list)
    for (a, b) in by_edge:
        w = float(np.linalg.norm(pts[a] - pts[b]))
        adj[a].append((b, w))
        adj[b].append((a, w))
    dist = {v: 0.0 for v in loop_a}
    prev = {}
    q = [(0.0, v) for v in loop_a]
    heapq.heapify(q)
    end = None
    while q:
        d, v = heapq.heappop(q)
        if d > dist.get(v, 1e30) + 1e-15:
            continue
        if v in loop_b:
            end = v
            break
        for (w, l) in adj[v]:
            nd = d + l
            if nd < dist.get(w, 1e30) - 1e-15:
                dist[w] = nd
                prev[w] = v
                heapq.heappush(q, (nd, w))
    if end is None:
        return None
    out, v = set(), end
    while v in prev:
        u = prev[v]
        out.add((u, v) if u < v else (v, u))
        v = u
    return out


def cut_set(tri, faces_idx):
    """Hrany, po kterych se ostrov rozstrihne, aby z nej byl topologicky disk.

    Kostra dualniho grafu (BFS po facach) urcuje, ktere hrany se NEstrihaji;
    vsechno ostatni je sev. Sev pak obsahuje slepe vetve dovnitr plochy - ty se
    orizou, protoze by zbytecne roztrhavaly texturu. Zustanou okraje a u
    prstence jedna cesta, ktera ho rozvine do pasu.
    """
    by_edge = edge_map(tri, faces_idx)
    boundary = {e for e, fl in by_edge.items() if len(fl) == 1}

    adj = defaultdict(list)                       # face -> [(face, hrana)]
    for e, fl in by_edge.items():
        if len(fl) == 2:
            adj[fl[0]].append((fl[1], e))
            adj[fl[1]].append((fl[0], e))

    tree_edges, seen = set(), set()
    for seed in faces_idx:                        # ostrov je souvisly, ale i
        if seed in seen:                          # nesouvisly vstup projde
            continue
        seen.add(seed)
        q = deque([seed])
        while q:
            f = q.popleft()
            for g, e in adj[f]:
                if g not in seen:
                    seen.add(g)
                    tree_edges.add(e)
                    q.append(g)

    cut = {e for e in by_edge if e not in tree_edges}

    # Prstenec (bok valce, plast lahve, pas mezi dvema okraji) se da rozstrihnout
    # kdekoliv - a kostra dualniho grafu ho strihne, kde ji to vyjde, tedy
    # klikatou cestou. Na soustruzene veci ma sev byt meridian, jinak se etiketa
    # pres nej neda navazat. Kdyz ma ostrov presne dva okrajove cykly, nahradi
    # se rez NEJKRATSI cestou mezi nimi (Dijkstra po hranach, delka v metrech).
    loops = boundary_loops(by_edge, boundary)
    if len(loops) == 2:
        path = shortest_link(pts_g, by_edge, loops[0], loops[1])
        if path:
            return set(boundary) | path, by_edge

    if not boundary:
        # Uzavrena plocha (cele vajicko, lahev) nema okraj, o ktery by se rez
        # zachytil - a prorezavani listu by u kostry vrcholu sezralo cely rez
        # a zbyla by zavrena plocha, kterou LSCM slozi sam do sebe. Kostra
        # vrcholu je pritom presne to, co z kulove plochy udela disk.
        return cut, by_edge

    deg = defaultdict(int)
    for a, b in cut:
        deg[a] += 1
        deg[b] += 1
    bverts = {v for e in boundary for v in e}
    changed = True
    while changed:                                # oriznout slepe vetve seva
        changed = False
        for e in sorted(cut):                     # sorted, ne poradi v mnozine:
            if e not in cut or e in boundary:     # jinak vyjde jiny rez nez v JS
                continue                          # portu, a hlavne: hrana uz
                                                  # smazana v tomhle pruchodu by
                                                  # jinak ubrala stupen podruhe
            for v in e:
                if deg[v] == 1 and v not in bverts:
                    cut.discard(e)
                    deg[e[0]] -= 1
                    deg[e[1]] -= 1
                    changed = True
                    break
    return cut, by_edge


def wedge_ids(tri, faces_idx, cut, by_edge):
    """(face, roh) -> index UV vrcholu. Pres neprestrizene hrany se rohy slepi."""
    slot = {}
    for fi in faces_idx:
        for k in range(3):
            slot[(fi, k)] = len(slot)
    parent = list(range(len(slot)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    corner = {(fi, int(tri[fi, k])): k for fi in faces_idx for k in range(3)}
    for e, fl in by_edge.items():
        if e in cut or len(fl) != 2:
            continue
        f1, f2 = fl
        for v in e:
            a, b = find(slot[(f1, corner[(f1, v)])]), find(slot[(f2, corner[(f2, v)])])
            if a != b:
                parent[a] = b

    remap, out = {}, {}
    for key, s in slot.items():
        r = find(s)
        if r not in remap:
            remap[r] = len(remap)
        out[key] = remap[r]
    return out, len(remap)


# ---------------------------------------------------------------- rozbaleni ---

def lscm(pts, tri, faces_idx, wid, nverts):
    """Least squares conformal maps: mapovani, ktere co nejmin krivi uhly.

    Na kazdy trojuhelnik jedna komplexni Cauchy-Riemannova podminka
    (sum_j W_j * u_j = 0, kde W jsou hrany v lokalni rovine trojuhelniku),
    rozepsana na dve realne rovnice a vazena 1/sqrt(2*plocha). Dva vrcholy se
    pribiji, zbytek dopocitaji nejmensi ctverce - bez pribiti by resenim bylo
    trivialni "vsechno v jednom bode".
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import lsqr

    rows, cols, vals, r = [], [], [], 0
    for fi in faces_idx:
        p = pts[tri[fi]]
        e1 = p[1] - p[0]
        L = float(np.linalg.norm(e1))
        n = np.cross(p[1] - p[0], p[2] - p[0])
        ln = float(np.linalg.norm(n))
        if L < 1e-12 or ln < 1e-16:
            continue
        e1 = e1 / L
        e2 = np.cross(n / ln, e1)
        loc = np.array([[0.0, 0.0], [L, 0.0],
                        [float((p[2] - p[0]) @ e1), float((p[2] - p[0]) @ e2)]])
        W = np.array([loc[2] - loc[1], loc[0] - loc[2], loc[1] - loc[0]])
        w = 1.0 / math.sqrt(ln)
        for k in range(3):
            j = wid[(fi, k)]
            rows += [r, r, r + 1, r + 1]
            cols += [j, j + nverts, j, j + nverts]
            vals += [W[k, 0] * w, -W[k, 1] * w, W[k, 1] * w, W[k, 0] * w]
        r += 2
    if r < 4:
        return None

    vpos = np.zeros((nverts, 3))
    for fi in faces_idx:
        for k in range(3):
            vpos[wid[(fi, k)]] = pts[tri[fi, k]]
    c = vpos.mean(axis=0)
    i0 = int(np.argmax(((vpos - c) ** 2).sum(axis=1)))       # dva nejvzdalenejsi
    i1 = int(np.argmax(((vpos - vpos[i0]) ** 2).sum(axis=1)))
    if i0 == i1:
        return None
    dist = float(np.linalg.norm(vpos[i1] - vpos[i0]))
    pin = {i0: (0.0, 0.0), i1: (dist, 0.0)}
    free = [i for i in range(nverts) if i not in pin]
    if not free:
        return None

    A = coo_matrix((vals, (rows, cols)), shape=(r, 2 * nverts)).tocsc()
    b = np.zeros(r)
    for v, (pu, pv) in pin.items():
        b -= A[:, v].toarray().ravel() * pu + A[:, v + nverts].toarray().ravel() * pv
    Af = A[:, free + [v + nverts for v in free]]
    sol = lsqr(Af, b, atol=1e-10, btol=1e-10, iter_lim=4000)[0]

    uv = np.zeros((nverts, 2))
    for k, v in enumerate(free):
        uv[v] = (sol[k], sol[len(free) + k])
    for v, p in pin.items():
        uv[v] = p
    return uv if np.isfinite(uv).all() else None


def planar_uv(pts, tri, faces_idx, wid, nverts, nrm, area):
    """Zaloha: promitnout do roviny prumerne normaly (presne jen na rovine)."""
    w = area[faces_idx]
    n = (nrm[faces_idx] * w[:, None]).sum(axis=0)
    ln = np.linalg.norm(n)
    n = n / ln if ln > 1e-20 else np.array([0.0, 0.0, 1.0])
    helper = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(helper, n)
    e1 /= max(np.linalg.norm(e1), 1e-30)
    e2 = np.cross(n, e1)
    uv = np.zeros((nverts, 2))
    for fi in faces_idx:
        for k in range(3):
            p = pts[tri[fi, k]]
            uv[wid[(fi, k)]] = (float(p @ e1), float(p @ e2))
    return uv


def uv_areas(uv, tri, faces_idx, wid):
    out = np.empty(len(faces_idx))
    for i, fi in enumerate(faces_idx):
        a, b, c = (uv[wid[(fi, k)]] for k in range(3))
        out[i] = 0.5 * ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    return out


def finish_chart(uv, tri, faces_idx, wid, area):
    """Zrcadlo podle orientace, meritko na skutecnou plochu, PCA do lezata."""
    ua = uv_areas(uv, tri, faces_idx, wid)
    if ua.sum() < 0:                              # LSCM muze vyjit zrcadlove
        uv = uv * np.array([-1.0, 1.0])
        ua = -ua
    flips = int((ua < 0).sum())
    tot = float(np.abs(ua).sum())
    if tot > 1e-20:
        uv = uv * math.sqrt(float(area[faces_idx].sum()) / tot)
    used = sorted({wid[(fi, k)] for fi in faces_idx for k in range(3)})
    if len(used) > 2:
        uv = uv @ min_area_rotation(uv[used]).T
    uv = uv - uv[used].min(axis=0)
    return uv, np.maximum(uv[used].max(axis=0), 1e-9), flips


def min_area_rotation(P, step=2.0):
    """Otoceni, pri kterem ma ostrov nejmensi obdelnikovou obalku.

    PCA (nejdelsi osa vodorovne) tady nestaci: sikmy pas ma hlavni osu podel
    sebe, ale porad lezi v obalce natocene o par stupnu vic, nez by musel.
    Hleda se hrubym prochazenim 0-180 stupnu a pak dojemnenim kolem minima.
    """
    def bbox_area(a):
        c, s = math.cos(a), math.sin(a)
        R = np.array([[c, -s], [s, c]])
        Q = P @ R.T
        e = Q.max(axis=0) - Q.min(axis=0)
        return float(e[0] * e[1]), R

    best = min((bbox_area(math.radians(d)) for d in np.arange(0, 180, step)),
               key=lambda x: x[0])
    a0 = math.atan2(best[1][1, 0], best[1][0, 0])
    best = min((bbox_area(a0 + math.radians(d))
                for d in np.arange(-step, step + 1e-9, step / 8)),
               key=lambda x: x[0])
    return best[1]


def self_overlap(uv, tri, faces_idx, wid, ext, res=200):
    """Podil plochy ostrova, kterou si narokuji dva jeho vlastni trojuhelniky."""
    s = res / max(float(ext.max()), 1e-12)
    cnt = np.zeros((int(ext[1] * s) + 2, int(ext[0] * s) + 2), np.int16)
    for fi in faces_idx:
        p = np.array([uv[wid[(fi, k)]] for k in range(3)]) * s
        x0, y0 = np.floor(p.min(axis=0)).astype(int)
        x1, y1 = np.ceil(p.max(axis=0)).astype(int) + 1
        x0, y0 = max(int(x0), 0), max(int(y0), 0)
        x1, y1 = min(int(x1), cnt.shape[1]), min(int(y1), cnt.shape[0])
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + .5, np.arange(y0, y1) + .5)
        d = np.stack([gx, gy], 2) - p[0]
        e1, e2 = p[1] - p[0], p[2] - p[0]
        den = e1[0] * e2[1] - e1[1] * e2[0]
        if abs(den) < 1e-12:
            continue
        a = (d[..., 0] * e2[1] - d[..., 1] * e2[0]) / den
        bb = (e1[0] * d[..., 1] - e1[1] * d[..., 0]) / den
        cnt[y0:y1, x0:x1] += ((a >= 0) & (bb >= 0) & (a + bb <= 1)).astype(np.int16)
    tot = int((cnt > 0).sum())
    return (int((cnt > 1).sum()) / tot) if tot else 0.0


def quad_units(pts, tri, nrm, faces_idx):
    """Slep trojuhelniky do ctvercu site: pary, ktere spolu sdili uhlopricku.

    Bez toho rez rozdeli ctverec po uhlopricce a hranice kusu vyjde zubata -
    a zuby jsou stabilni, vyhlazovani je neodstrani, protoze kazdy zub ma dva
    ze tri sousedu na sve strane. Paruje se hltave od nejdelsi sdilene hrany
    (u ctverce site je nejdelsi prave uhlopricka).
    """
    cand = []
    for e, fl in edge_map(tri, faces_idx).items():
        if len(fl) != 2 or float(np.dot(nrm[fl[0]], nrm[fl[1]])) < 0.94:
            continue
        cand.append((float(np.linalg.norm(pts[e[0]] - pts[e[1]])), fl[0], fl[1]))
    cand.sort(key=lambda x: (-x[0], x[1], x[2]))
    used, units = set(), []
    for _, a, b in cand:
        if a in used or b in used:
            continue
        used.add(a)
        used.add(b)
        units.append([a, b])
    return units + [[f] for f in faces_idx if f not in used]


def main_axis(D, mode=0):
    """Osa, podel ktere se ostrov pulí.

    mode 0: svetova osa s nejvetsim rozpetim. Deterministicke - porovnaji se
            tri cisla - takze Python i JS port dojdou ke stejnemu rezu.
    mode 1: hlavni osa z kovariance (mocninna iterace). Casto rozdeli lip
            (cepicka vejce: 9163 vs 8334 texelu/m), ale polokoule ani plny
            prstenec jednoznacnou hlavni osu NEMAJI - dve vlastni cisla jsou
            stejna a vysledek pak zavisi na zaokrouhleni, takze se na takovem
            tvaru muze Python a JS rozejit.

    Vybira se hledanim v main(): zkusi se obe a vezme se lepsi.
    """
    if mode == 0:
        ext = D.max(axis=0) - D.min(axis=0)
        ax = np.zeros(3)
        ax[int(np.argmax(ext))] = 1.0
        return ax
    cov = D.T @ D
    ax = np.ones(3)
    for _ in range(60):
        y = cov @ ax
        ln = float(np.linalg.norm(y))
        if ln < 1e-30:
            break
        ax = y / ln
    return ax


def split_faces(pts, tri, faces_idx, nrm, axis=0):
    """Rozpul ostrov podle hlavni osy, po celych ctvercich site a souvislych kusech."""
    units = quad_units(pts, tri, nrm, faces_idx)
    cen = np.array([pts[tri[u]].reshape(-1, 3).mean(axis=0) for u in units])
    t = (cen - cen.mean(axis=0)) @ main_axis(cen - cen.mean(axis=0), axis)
    side = {i: (0 if t[i] <= 0 else 1) for i in range(len(units))}

    owner = {f: i for i, u in enumerate(units) for f in u}
    nb = defaultdict(set)
    for fl in edge_map(tri, faces_idx).values():
        if len(fl) == 2 and owner[fl[0]] != owner[fl[1]]:
            nb[owner[fl[0]]].add(owner[fl[1]])
            nb[owner[fl[1]]].add(owner[fl[0]])
    for _ in range(4):                        # vyhladit hranici mezi kusy
        flip = [i for i in range(len(units))
                if nb[i] and sum(side[j] != side[i] for j in nb[i]) > len(nb[i]) / 2]
        if not flip:
            break
        for i in flip:
            side[i] ^= 1
    if len({side[i] for i in range(len(units))}) < 2:      # vyhlazeno do nuly
        side = {i: (0 if t[i] <= 0 else 1) for i in range(len(units))}

    out = []
    for h in ([f for i, u in enumerate(units) if side[i] == 0 for f in u],
              [f for i, u in enumerate(units) if side[i] == 1 for f in u]):
        if not h:
            continue
        adj = defaultdict(list)
        for fl in edge_map(tri, h).values():
            for i in range(len(fl)):
                for j in range(i + 1, len(fl)):
                    adj[fl[i]].append(fl[j])
                    adj[fl[j]].append(fl[i])
        seen = set()
        for f in h:
            if f in seen:
                continue
            comp, q = [], deque([f])
            seen.add(f)
            while q:
                x = q.popleft()
                comp.append(x)
                for y in adj[x]:
                    if y not in seen:
                        seen.add(y)
                        q.append(y)
            out.append(comp)
    return out


def flatten_chart(pts, tri, nrm, area, faces_idx, planar=False, split=True,
                  max_aspect=4.0, force=0, axis=0, depth=0):
    """Ostrov -> [dict]. Rozdeli se a zkusi znovu, kdyz lezi sam na sobe nebo
    kdyz je moc dlouhy a uzky.

    Dlouhy pas je horsi, nez to vypada: rozvinuty bok valce je 173 x 20 mm, na
    listu zabere celou sirku a zbyde pod nim prazdno, takze meritko cele textury
    urcuje jeden ostrov. Rozpuleny bok se sklada mnohem lip.
    """
    cut, by_edge = cut_set(tri, faces_idx)
    wid, nv = wedge_ids(tri, faces_idx, cut, by_edge)
    uv = None if planar else lscm(pts, tri, faces_idx, wid, nv)
    if uv is None:
        uv = planar_uv(pts, tri, faces_idx, wid, nv, nrm, area)
    uv, ext, flips = finish_chart(uv, tri, faces_idx, wid, area)
    ov = self_overlap(uv, tri, faces_idx, wid, ext)
    aspect = float(ext.max() / max(ext.min(), 1e-12))
    # force = kolik urovni se deli BEZ ohledu na prahy. Kruhovy ostrov (cepicka
    # vejce) ma pomer stran 1 a nelezi sam na sobe, takze ho nic nerozdeli - jen
    # dva kotouce se do ctverce nevejdou lip nez na ~54 % a hleda se, jestli
    # ctyri mensi kusy nedaji vic.
    if (ov > 0.01 or aspect > max_aspect or depth < force) \
            and split and depth < 4 and len(faces_idx) > 4:
        parts = split_faces(pts, tri, faces_idx, nrm, axis)
        if len(parts) > 1:
            out = []
            for p in parts:
                out += flatten_chart(pts, tri, nrm, area, p, planar, split,
                                     max_aspect, force, axis, depth + 1)
            return out
    return [{"faces": faces_idx, "wid": wid, "uv": uv, "ext": ext,
             "flips": flips, "overlap": ov,
             "area3d": float(area[faces_idx].sum())}]


# ----------------------------------------------------------------- skladani ---

def skyline(sizes, W, H):
    """Skyline bottom-left, kazdy kus smi lezet i na boku. -> [(x,y,rot)] | None."""
    order = sorted(range(len(sizes)), key=lambda i: -max(sizes[i]))
    shelf = [(0, 0, W)]                       # (x, y, sirka) vodorovne segmenty
    out = [None] * len(sizes)
    for i in order:
        best = None
        for rot in (0, 1):
            w, h = sizes[i] if not rot else sizes[i][::-1]
            if w > W or h > H:
                continue
            for si in range(len(shelf)):
                x = shelf[si][0]
                if x + w > W:
                    continue
                y = 0.0
                acc = 0.0
                sj = si
                while sj < len(shelf) and acc < w - 1e-12:
                    y = max(y, shelf[sj][1])
                    acc += shelf[sj][2]
                    sj += 1
                if acc < w - 1e-12 or y + h > H:
                    continue
                cand = (y, x, rot, w, h, si)
                if best is None or (cand[0], cand[1]) < (best[0], best[1]):
                    best = cand
        if best is None:
            return None
        y, x, rot, w, h, _ = best
        out[i] = (x, y, rot)
        ns = []                               # nad obsazenym pasem nova uroven
        for (sx, sy, sw) in shelf:
            if sx + sw <= x + 1e-12 or sx >= x + w - 1e-12:
                ns.append((sx, sy, sw))
                continue
            if sx < x:
                ns.append((sx, sy, x - sx))
            ov0, ov1 = max(sx, x), min(sx + sw, x + w)
            ns.append((ov0, y + h, ov1 - ov0))
            if sx + sw > x + w:
                ns.append((x + w, sy, sx + sw - (x + w)))
        ns.sort()
        merged = []
        for seg in ns:
            if merged and abs(merged[-1][1] - seg[1]) < 1e-12 \
               and abs(merged[-1][0] + merged[-1][2] - seg[0]) < 1e-12:
                merged[-1] = (merged[-1][0], merged[-1][1], merged[-1][2] + seg[2])
            else:
                merged.append(seg)
        shelf = merged
    return out


def pack(charts, size, pad):
    """Najdi nejvetsi spolecne meritko, pri kterem se vsechny ostrovy vejdou.

    Sklada se do listu zmenseneho o pad na kazde strane, aby gutter byl i na
    hranici UV - jinak by pri mipmapovani prosakla barva pres okraj listu.
    """
    ext = np.array([c["ext"] for c in charts], dtype=float)
    size = size - 2 * pad
    lo, hi = 1e-9, 1e6
    best = None
    for _ in range(60):
        s = math.sqrt(lo * hi)
        sizes = [(e[0] * s + 2 * pad, e[1] * s + 2 * pad) for e in ext]
        pl = skyline(sizes, size, size)
        if pl is None:
            hi = s
        else:
            lo = s
            best = (s, pl, sizes)
        if hi / lo < 1.0005:
            break
    return best


def corner_px(c, origin, scale, fi, k):
    """UV rohu v texelech listu. origin uz obsahuje vsechny okraje."""
    p = c["uv"][c["wid"][(fi, k)]] * scale
    if origin[2]:
        p = p[::-1]
    return p + np.array([origin[0], origin[1]])


def fill_tris(grid, polys):
    """Vypln trojuhelniky (souradnice v bunkach mrizky) do bool pole."""
    H, W = grid.shape
    for p in polys:
        x0 = max(int(np.floor(p[:, 0].min())), 0)
        x1 = min(int(np.ceil(p[:, 0].max())) + 1, W)
        y0 = max(int(np.floor(p[:, 1].min())), 0)
        y1 = min(int(np.ceil(p[:, 1].max())) + 1, H)
        if x1 <= x0 or y1 <= y0:
            continue
        e1, e2 = p[1] - p[0], p[2] - p[0]
        den = e1[0] * e2[1] - e1[1] * e2[0]
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        d = np.stack([gx, gy], axis=2) - p[0]
        a = (d[..., 0] * e2[1] - d[..., 1] * e2[0]) / den
        b = (e1[0] * d[..., 1] - e1[1] * d[..., 0]) / den
        grid[y0:y1, x0:x1] |= (a >= -1e-9) & (b >= -1e-9) & (a + b <= 1 + 1e-9)
    return grid


def chart_mask(c, s, cell, pad_cells, rot):
    """Maska ostrova v mrizce packeru, nafouknuta o gutter."""
    from scipy import ndimage
    g = s / cell
    ext = c["ext"][::-1] if rot else c["ext"]
    w = int(math.ceil(ext[0] * g)) + 2 * pad_cells
    h = int(math.ceil(ext[1] * g)) + 2 * pad_cells
    grid = np.zeros((h, w), bool)
    off = np.array([pad_cells, pad_cells], float)
    polys = []
    for fi in c["faces"]:
        q = np.array([c["uv"][c["wid"][(fi, k)]] * g for k in range(3)])
        if rot:
            q = q[:, ::-1]
        polys.append(q + off)
    fill_tris(grid, polys)
    return ndimage.binary_dilation(grid, np.ones((3, 3), bool), iterations=pad_cells)


def raster_pack(charts, size, pad, res=None):
    """Sklada podle tvaru: hleda nejvetsi meritko, pri kterem se nic neprekryva.

    Volne pozice se hledaji korelaci obsazenosti listu s maskou ostrova pres
    FFT - hodnota korelace je pocet uz obsazenych bunek pod maskou, takze nula
    znamena "sem se vejde". Bere se nejnizsi, pak nejlevejsi (bottom-left).
    Gutter je uz nafouknuty v masce, takze se nemusi resit zvlast.
    """
    from scipy.signal import fftconvolve
    n = len(charts)
    res = res or (256 if n <= 80 else 160)
    cell = size / res
    pad_cells = int(math.ceil(pad / cell)) + 1

    def attempt(sc):
        masks = []
        for c in charts:
            mm = []
            for rot in (0, 1):
                m = chart_mask(c, sc, cell, pad_cells, rot)
                mm.append(None if max(m.shape) > res else m.astype(np.float32))
            if mm[0] is None and mm[1] is None:
                return None
            masks.append(mm)
        occ = np.zeros((res, res), np.float32)
        out = [None] * n
        order = sorted(range(n), key=lambda i: -max(
            (m.sum() if m is not None else 0) for m in masks[i]))
        for i in order:
            best = None
            for rot in (0, 1):
                m = masks[i][rot]
                if m is None:
                    continue
                h, w = m.shape
                free = fftconvolve(occ, m[::-1, ::-1], mode="valid") < 0.5
                ys, xs = np.nonzero(free)
                if not len(ys):
                    continue
                k = int(np.lexsort((xs, ys))[0])
                if best is None or (ys[k], xs[k]) < (best[0], best[1]):
                    best = (int(ys[k]), int(xs[k]), rot, m)
            if best is None:
                return None
            y, x, rot, m = best
            occ[y:y + m.shape[0], x:x + m.shape[1]] += m
            out[i] = ((x + pad_cells) * cell, (y + pad_cells) * cell, rot)
        return out

    lo, hi, best = 1e-9, 1e6, None
    for _ in range(22):
        sc = math.sqrt(lo * hi)
        got = attempt(sc)
        if got is None:
            hi = sc
        else:
            lo, best = sc, (sc, got)
        if hi / lo < 1.002:
            break
    return best


# ------------------------------------------------------------------ vystup ----

def rasterize(charts, origins, size, scale, only=None):
    """Maska ostrovu (index+1). only = kreslit jen jeden ostrov."""
    lab = np.zeros((size, size), np.int32)
    for ci, c in enumerate(charts):
        if only is not None and ci != only:
            continue
        for fi in c["faces"]:
            p = np.array([corner_px(c, origins[ci], scale, fi, k) for k in range(3)])
            x0 = max(int(np.floor(p[:, 0].min())), 0)
            x1 = min(int(np.ceil(p[:, 0].max())) + 1, size)
            y0 = max(int(np.floor(p[:, 1].min())), 0)
            y1 = min(int(np.ceil(p[:, 1].max())) + 1, size)
            if x1 <= x0 or y1 <= y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
            d = np.stack([gx, gy], axis=2) - p[0]
            e1, e2 = p[1] - p[0], p[2] - p[0]
            den = e1[0] * e2[1] - e1[1] * e2[0]
            if abs(den) < 1e-12:
                continue
            a = (d[..., 0] * e2[1] - d[..., 1] * e2[0]) / den
            b = (e1[0] * d[..., 1] - e1[1] * d[..., 0]) / den
            m = (a >= -1e-9) & (b >= -1e-9) & (a + b <= 1 + 1e-9)
            sub = lab[y0:y1, x0:x1]
            sub[m] = ci + 1
    return lab


def palette(n):
    """Rozlisitelne barvy - zlaty uhel po odstinu, strida se sytost a jas."""
    out = []
    for i in range(n):
        h = (i * 0.61803398875) % 1.0
        s = 0.42 + 0.26 * (i % 3) / 2.0
        v = 0.74 + 0.20 * ((i + 1) % 2)
        k = int(h * 6)
        f = h * 6 - k
        p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
        rgb = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][k % 6]
        out.append(tuple(int(255 * x) for x in rgb))
    return out


def _font(px):
    from PIL import ImageFont
    for p in ("/System/Library/Fonts/Helvetica.ttc",
              "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(p, px)
        except Exception:
            pass
    return None


def draw_layout(charts, origins, size, scale, cols, path):
    from PIL import Image, ImageDraw
    lay = Image.new("RGB", (size, size), (14, 14, 16))
    dr = ImageDraw.Draw(lay)
    for ci, c in enumerate(charts):
        for fi in c["faces"]:
            dr.polygon([tuple(corner_px(c, origins[ci], scale, fi, k))
                        for k in range(3)], fill=cols[ci])
    for ci, c in enumerate(charts):                  # dratenka az nad vyplne
        dark = tuple(int(x * 0.55) for x in cols[ci])
        for fi in c["faces"]:
            dr.polygon([tuple(corner_px(c, origins[ci], scale, fi, k))
                        for k in range(3)], outline=dark)
    base = max(13, size // 44)
    for ci, c in enumerate(charts):
        pp = np.array([corner_px(c, origins[ci], scale, fi, k)
                       for fi in c["faces"] for k in range(3)])
        span = float(min(pp.max(axis=0) - pp.min(axis=0)))
        if span < 10:                    # drobne ostrovy jsou jen v briefu,
            continue                     # cislo by prekrylo sousedy
        dr.text(tuple(pp.mean(axis=0)), str(ci), fill=(0, 0, 0), anchor="mm",
                font=_font(int(max(9, min(base, span * 0.7)))),
                stroke_width=2, stroke_fill=(255, 255, 255))
    lay.save(path)


def render_key(pts, tri, charts, cols, flipx, path, px=420):
    """Tri pohledy na model, facy obarvene podle ostrova, ke kteremu patri."""
    from PIL import Image, ImageDraw
    color = {}
    for ci, c in enumerate(charts):
        for fi in c["faces"]:
            color[fi] = cols[ci]
    sx = -1.0 if flipx else 1.0
    views = [("zepředu", lambda p: (sx * p[0], -p[1]), lambda p: p[2]),
             ("zboku", lambda p: (p[2], -p[1]), lambda p: -sx * p[0]),
             ("3/4 shora", lambda p: (0.71 * (sx * p[0] + p[2]),
                                      -p[1] + 0.34 * (sx * p[0] - p[2])),
              lambda p: 0.6 * (sx * p[0] - p[2]) + 0.5 * p[1])]
    img = Image.new("RGB", (px * 3, px + 26), (18, 18, 20))
    dr = ImageDraw.Draw(img)
    big, small = _font(15), _font(13)
    light = np.array([0.4, 0.75, 0.5])
    light /= np.linalg.norm(light)
    fn = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
    fl = np.linalg.norm(fn, axis=1)
    shade = 0.55 + 0.45 * np.abs(fn @ light / np.maximum(fl, 1e-20))
    for vi, (name, proj, depth) in enumerate(views):
        P = np.array([proj(p) for p in pts])
        lo, hi = P.min(axis=0), P.max(axis=0)
        s = (px - 46) / max(float((hi - lo).max()), 1e-9)
        off = np.array([vi * px + px / 2, 26 + px / 2]) - (lo + hi) / 2 * s
        dep = np.array([depth(p) for p in pts])[tri].mean(axis=1)
        for fi in np.argsort(-dep):
            q = P[tri[fi]] * s + off
            dr.polygon([tuple(v) for v in q],
                       fill=tuple(int(min(255, x * shade[fi])) for x in
                                  color.get(int(fi), (128, 128, 128))))
        # cislo ostrova jen tam, kde je ostrov v tomhle pohledu opravdu videt:
        # pres jeho privracene facy, vazene jejich promitnutou plochou
        for ci, c in enumerate(charts):
            wsum, acc = 0.0, np.zeros(2)
            for fi in c["faces"]:
                q = P[tri[fi]] * s
                a = 0.5 * ((q[1, 0] - q[0, 0]) * (q[2, 1] - q[0, 1])
                           - (q[1, 1] - q[0, 1]) * (q[2, 0] - q[0, 0]))
                if a >= 0:                       # odvracene facy nezapocitat
                    continue
                wsum += -a
                acc += -a * (q.mean(axis=0) + off)
            if wsum < 0.0005 * px * px:          # skoro nevidet -> necislovat
                continue
            dr.text(tuple(acc / wsum), str(ci), fill=(0, 0, 0), anchor="mm",
                    font=small, stroke_width=2, stroke_fill=(255, 255, 255))
        dr.text((vi * px + 10, 5), name, fill=(200, 200, 205), font=big)
    img.save(path)


def brief(charts, cols, size, scale, pad, origins, pts, tri, path, model, mats,
          dens=None):
    """Popis ostrovu pro cloveka i pro AI."""
    dens = dens if dens else scale
    L = [f"# UV šablona — {model}", "",
         f"List {size}x{size} px, hustota {dens:.0f} texelů/m "
         f"({1000.0 / dens:.3f} mm na texel), gutter {pad} px.",
         f"Ostrovů {len(charts)}, facet {sum(len(c['faces']) for c in charts)}, "
         f"povrch {sum(c['area3d'] for c in charts) * 1e4:.1f} cm².", ""]
    if mats:
        L += ["Materiály modelu: " + ", ".join(str(m.get("name", "?")) for m in mats), ""]
    L += ["Čísla a barvy odpovídají `*_uv_layout.png` a `*_uv_key.png` — v key "
          "jsou tři pohledy na model obarvené stejně, takže je vidět, která "
          "část věci je který ostrov.", "",
          "| # | barva | kam kouká | na listu | plocha | facet |",
          "|---|---|---|---|---|---|"]
    dirs = [("nahoru", (0, 1, 0)), ("dolů", (0, -1, 0)),
            ("dopředu", (0, 0, 1)), ("dozadu", (0, 0, -1)),
            ("doprava", (1, 0, 0)), ("doleva", (-1, 0, 0))]
    for ci, c in enumerate(charts):
        n, a = np.zeros(3), 0.0
        for fi in c["faces"]:
            p = pts[tri[fi]]
            cr = np.cross(p[1] - p[0], p[2] - p[0])
            n += cr
            a += float(np.linalg.norm(cr))
        ln = float(np.linalg.norm(n))
        # rovny ostrov ma |soucet normal| = soucet ploch; cim zakrivenejsi, tim
        # se ty dve cisla vic rozejdou. Bez tohohle by u panelu trubky vysel
        # smer ze souctu normal pres cely oblouk, tedy nesmysl.
        flat = ln / a if a > 1e-20 else 0.0
        if ln <= 1e-20:
            face = "?"
        elif flat < 0.97:
            nm = max(dirs, key=lambda d: float((n / ln) @ np.array(d[1])))[0]
            face = f"zakřivený, obepíná ({'spíš ' + nm})" if flat > 0.4 else "zakřivený, obepíná"
        else:
            nm, d = max(dirs, key=lambda d: float((n / ln) @ np.array(d[1])))
            face = nm if float((n / ln) @ np.array(d)) > 0.75 else "šikmo"
        w, h = c["ext"] * scale
        if origins[ci][2]:
            w, h = h, w
        ar = c["area3d"] * 1e4
        L.append(f"| {ci} | rgb{cols[ci]} | {face} | {w:.0f}x{h:.0f} px | "
                 + (f"{ar:.2f} cm²" if ar >= 0.05 else f"{ar * 100:.1f} mm²")
                 + f" | {len(c['faces'])} |")
    L += ["", "Malovat se má **jen dovnitř barevných ostrovů**; černé okolí se "
              "na model nikdy nedostane, ale musí zůstat prázdné (gutter). Přes "
              "hranici ostrova nemá smysl kreslit spojitý motiv — tam je na "
              "modelu šev."]
    open(path, "w").write("\n".join(L) + "\n")


def charts_from_uv(faces, tri, size):
    """Ostrovy z UV, ktere model uz ma. Facy patri k sobe, kdyz sdili hranu se
    stejnymi UV na obou koncich - jinak je mezi nimi sev."""
    by = defaultdict(list)
    for fi, f in enumerate(faces):
        for k in range(3):
            a, b = k, (k + 1) % 3
            key = tuple(sorted([(round(f["uv"][a][0], 6), round(f["uv"][a][1], 6)),
                                (round(f["uv"][b][0], 6), round(f["uv"][b][1], 6))]))
            by[key].append(fi)
    parent = list(range(len(faces)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for fl in by.values():
        for i in range(1, len(fl)):
            ra, rb = find(fl[0]), find(fl[i])
            if ra != rb:
                parent[ra] = rb
    groups = defaultdict(list)
    for fi in range(len(faces)):
        groups[find(fi)].append(fi)

    out = []
    for g in sorted(groups.values(), key=lambda g: -len(g)):
        wid, uv, seen = {}, [], {}
        for fi in g:
            for k in range(3):
                key = (round(faces[fi]["uv"][k][0], 6), round(faces[fi]["uv"][k][1], 6))
                if key not in seen:
                    seen[key] = len(uv)
                    uv.append(np.array(key, dtype=float))
                wid[(fi, k)] = seen[key]
        P = np.array(uv)
        out.append({"faces": g, "wid": wid, "uv": np.array(uv),
                    "ext": np.maximum(P.max(axis=0) - P.min(axis=0), 1e-9),
                    "flips": 0, "overlap": 0.0,
                    "area3d": float(sum(0.5 * np.linalg.norm(np.cross(
                        pts_g[tri[fi, 1]] - pts_g[tri[fi, 0]],
                        pts_g[tri[fi, 2]] - pts_g[tri[fi, 0]])) for fi in g))})
    for c in out:                       # prekryv sam na sobe se meri i tady
        c["overlap"] = self_overlap(c["uv"], tri, c["faces"], c["wid"], c["ext"])
    return out


# -------------------------------------------------------------------- main ----

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--") and "=" not in a}
    opt = {"size": 1024, "pad": 8, "angle": 40.0, "max-aspect": 4.0,
           "seam-tol": 5.0}
    for a in sys.argv[1:]:
        if a.startswith("--") and "=" in a:
            k, _, v = a[2:].partition("=")
            if k in opt:
                opt[k] = int(v) if k in ("size", "pad") else float(v)
    if len(args) < 2:
        print(__doc__)
        return 2
    size, pad = int(opt["size"]), int(opt["pad"])
    planar, split = "--planar" in flags, "--no-split" not in flags

    d = json.load(open(args[0]))
    pts = np.array(d["pts"], dtype=float)
    faces = d["faces"]
    tri = np.array([f["v"] for f in faces])
    nrm, area = face_normals(pts, tri)
    global pts_g
    pts_g = pts

    if "--keep-uv" in flags:
        charts = charts_from_uv(faces, tri, size)
        scale, origins = float(size), [(0.0, 0.0, 0) for _ in charts]
        print(f"facet {len(faces)}, ostrovů {len(charts)}   [UV modelu, nepřepisuje se]")
        return report(d, faces, tri, pts, charts, origins, scale, size, pad,
                      args, flags, keep=True)
    groups = build_charts(pts, tri, nrm, opt["angle"])
    print(f"facet {len(faces)}, skupin {len(groups)} (mez úhlu {opt['angle']:.0f}°)")

    def build(max_aspect, force=0, axis=0):
        cs = []
        for g in groups:
            cs += flatten_chart(pts, tri, nrm, area, g, planar, split, max_aspect,
                                force, axis)
        if "--bbox-pack" in flags:
            got = pack(cs, size, pad)
            if got:
                sc, place, _ = got
                got = (sc, [(x + 2 * pad, y + 2 * pad, r) for (x, y, r) in place])
        else:
            got = raster_pack(cs, size, pad)
        return (cs, got)

    # Dlouhy uzky ostrov urcuje meritko cele textury a pod nim zustane prazdno,
    # rozdeleny se sklada lip - ale kazdy rez je dalsi sev v texture. Zkusi se
    # nekolik mezi a vezme se ta nejmensi, ktera je na 95 % nejlepsi hustoty:
    # par procent hustoty nestoji za hrst svu.
    if "--max-aspect" in [a[2:].partition("=")[0] and "--" + a[2:].partition("=")[0]
                          for a in sys.argv[1:] if a.startswith("--")]:
        tries = [(opt["max-aspect"], 0, 0)]
    else:
        tries = [(1e9, 0, 0), (4.0, 0, 0), (2.5, 0, 0), (1.6, 0, 0),
                 (1e9, 1, 0), (1e9, 2, 0), (1e9, 1, 1), (1e9, 2, 1)]
    runs = []
    for ma, force, axis in tries:
        cs, got = build(ma, force, axis)
        if not got:
            continue
        runs.append((ma, cs, got))
        if len(tries) > 1:
            what = (f"poměr stran ≤ {ma:.1f}" if ma < 1e8
                    else (f"dělit {force}x natvrdo"
                          + (" (hlavní osa)" if axis else "") if force
                          else "bez dělení"))
            print(f"  {what:<22} ostrovů {len(cs):3d}   {got[0]:.0f} texelů/m")
    if not runs:
        print("STOP: nevejde se ani při nejmenším měřítku — zvyš --size")
        return 1
    # Ze vsech variant se bere ta s NEJMENSIM poctem ostrovu, ktera je jeste
    # v toleranci od nejlepsi hustoty. Kolik hustoty stoji za usetreny sev je
    # vec predmetu: na lahvi jde etiketa kolem dokola a kazdy dalsi sev ji
    # prestrihne, na vejci jsou to pihy a sev nikdo nepozna. --seam-tol=15
    # tedy "radeji o 15 % nizsi hustotu, ale mensi svu".
    tol = 1.0 - float(opt["seam-tol"]) / 100.0
    top = max(r[2][0] for r in runs)
    ma, charts, got = min((r for r in runs if r[2][0] >= tol * top),
                          key=lambda r: len(r[1]))
    extra = len(charts) - len(groups)
    print(f"ostrovů {len(charts)}"
          + (f", z toho {extra} navíc dělením (překryv nebo dlouhý pás)" if extra else "")
          + ("   [planární projekce]" if planar else "   [LSCM]")
          + (f", mez poměru stran {ma:.1f}" if ma < 1e8 else ", bez dělení"))
    scale, origins = got
    a3 = sum(c["area3d"] for c in charts)
    print(f"měřítko {scale:.1f} texelů/m  ({1000.0 / scale:.3f} mm na texel)"
          + ("   [skládání obálek]" if "--bbox-pack" in flags else "   [skládání tvarů]"))
    print(f"povrch modelu {a3 * 1e4:.2f} cm², z listu {size}x{size} je "
          f"{a3 * scale * scale / (size * size) * 100:.1f} % skutečná plocha modelu")

    return report(d, faces, tri, pts, charts, origins, scale, size, pad,
                  args, flags)


def report(d, faces, tri, pts, charts, origins, scale, size, pad, args, flags,
           keep=False, dens=None):
    """Prepsat UV (pokud se nema zachovat), zkontrolovat a vysypat sablonu."""
    if not keep:
        for ci, c in enumerate(charts):                       # prepsat UV
            for fi in c["faces"]:
                faces[fi]["uv"] = [[float(q / size) for q in
                                    corner_px(c, origins[ci], scale, fi, k)]
                                   for k in range(3)]

    bad = [t for f in faces for t in f["uv"]
           if not (0.0 <= t[0] <= 1.0 and 0.0 <= t[1] <= 1.0)]
    print(f"UV mimo <0,1>: {len(bad)}")
    print(f"převrácených trojúhelníků: {sum(c['flips'] for c in charts)}")
    worst = max(charts, key=lambda c: c["overlap"])
    print(f"ostrov ležící sám na sobě: nejhorší {worst['overlap'] * 100:.2f} % "
          f"jeho plochy, nad 0.1 % je "
          f"{sum(1 for c in charts if c['overlap'] > 0.001)} z {len(charts)}")

    lab = rasterize(charts, origins, size, scale)
    if dens is None:
        dens = scale
        if keep:                       # scale je tady jen prevod UV->texel;
            a3 = sum(c["area3d"] for c in charts)          # hustota se musi
            if a3 > 0:                                     # spocitat z plochy
                dens = math.sqrt(int((lab > 0).sum()) / a3)
            print(f"hustota průměrně {dens:.0f} texelů/m "
                  f"({1000.0 / dens:.3f} mm na texel)")
    print(f"vyplněno {int((lab > 0).sum()) / (size * size) * 100:.1f} % listu "
          f"(zbytek je gutter a prázdno mezi ostrovy)")
    over, acc = 0, np.zeros((size, size), np.int32)
    for ci in range(len(charts)):
        one = rasterize(charts, origins, size, scale, only=ci) > 0
        over += int((acc & one).sum())
        acc |= one.astype(np.int32)
    print(f"texelů nárokovaných dvěma ostrovy: {over}")

    from scipy import ndimage
    touch = 0
    for ci in range(len(charts)):
        one = (lab == ci + 1)
        if not one.any():
            continue
        ring = ndimage.binary_dilation(one, np.ones((3, 3), bool), iterations=pad)
        touch += int((ring & (lab > 0) & (lab != ci + 1)).sum())
    print(f"porušení gutteru ({pad} texelů): {touch}")

    json.dump({"flipX": d.get("flipX", True), "pts": d["pts"], "faces": faces,
               "materials": d.get("materials", [])},
              open(args[1], "w"), separators=(",", ":"))
    print(f"zapsáno: {args[1]}")

    from PIL import Image
    stem = args[1].rsplit(".", 1)[0]
    cols = palette(len(charts))
    Image.fromarray(((lab > 0) * 255).astype(np.uint8)).convert("L") \
        .save(stem + "_uv_mask.png")
    draw_layout(charts, origins, size, scale, cols, stem + "_uv_layout.png")
    out = ["_uv_mask.png", "_uv_layout.png"]
    if "--no-key" not in flags:
        render_key(pts, tri, charts, cols, bool(d.get("flipX", True)),
                   stem + "_uv_key.png")
        brief(charts, cols, size, scale, pad, origins, pts, tri,
              stem + "_uv_brief.md", args[0].rsplit("/", 1)[-1], d.get("materials"),
              dens)
        out += ["_uv_key.png", "_uv_brief.md"]
    print("zapsáno: " + ", ".join(stem.rsplit("/", 1)[-1] + o for o in out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
