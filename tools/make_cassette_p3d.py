# -*- coding: utf-8 -*-
r"""Generator MLOD kazetaku RPL_CassettePlayer (VESNA-207). v4 - UNIFIED EXTRUDE.

v4 (2026-08-18, dle feedbacku):
  - JEDNOTNY OBJEKT: predni/zadni plocha = souvisla mrizkova sit; detaily jsou
    skutecne extrude/intrude bunky se spojovacimi stenami (watertight),
    zadne prekryvajici se koplanarni desky -> zapusteni jsou realne dury
  - UV konstanty z AUTOMATICKE DETEKCE (analyze_atlas.py, overlay overeno):
    klavesy/knoby/knofliky/budiky/pocitadlo/naboje/LED presne na pixel
  - sloupec DIN konektoru (0.664-0.712 x 0.175-0.352) patri PREDNIMU panelu
    (v3 ho chybne natahovala na bok -> rozmazany bok)
  - boky = plain tmavy plast (0.836-0.900), zadny stretch viditelnych prvku
  - vrch = 4 zrcadlene pasy zebrovani (misto 1 natazeneho -> ostre)
  - klavesy: zapusteny slot + 6 vytazenych klaves; knoby dvoustupnove
  - rukojet sweep, nozky, zasuvka/pojistka vzadu (integrovane do zadni site)
"""
import io, math, struct, os, sys

TAU = math.pi * 2
ONE = bytes([1])
TEX = r"RevivalPlus\gear\cassette\data\cassette_player_co.paa"
MAT = r"RevivalPlus\gear\cassette\data\cassette_player.rvmat"

W, H, D = 0.30, 0.225, 0.075
hx, hy, hz = W/2, H/2, D/2
CH = 0.006

# ---- hlavni regiony ----
FRONT  = (0.005, 0.712, 0.020, 0.645)
BACK   = (0.005, 0.750, 0.655, 0.855)
TOPR   = (0.030, 0.680, 0.002, 0.018)
BOT    = (0.010, 0.660, 0.875, 0.995)
LSIDE  = (0.836, 0.868, 0.170, 0.600)
RSIDE  = (0.868, 0.900, 0.170, 0.600)
HANDLE = (0.732, 0.786, 0.190, 0.620)
KCAP1  = (0.745, 0.093, 0.026)
KCAP2  = (0.805, 0.090, 0.026)
KSIDE  = (0.720, 0.770, 0.115, 0.127)
FOOT   = (0.895, 0.642, 0.008)
SOCKET = (0.842, 0.888, 0.603, 0.634)
FUSE   = (0.845, 0.890, 0.545, 0.585)

# ---- DETEKOVANE prvky predniho panelu (analyze_atlas.py) ----
KEYS = [(0.0371, 0.0684), (0.0771, 0.1084), (0.1152, 0.1465),
        (0.1523, 0.1836), (0.1904, 0.2217), (0.2285, 0.2598)]
KEY_V = (0.1309, 0.1787)
KEYSLOT = (0.0146, 0.2988, 0.1240, 0.2139)
KNOBS = [(0.3755, 0.0998, KCAP1), (0.4770, 0.0999, KCAP2),
         (0.5683, 0.1029, KCAP1), (0.6593, 0.0971, KCAP2)]
KNOB_R_UV = 0.022
BUTTONS = [(0.4103, 0.1750), (0.4521, 0.1751), (0.4939, 0.1751), (0.5353, 0.1750)]
BUTTON_R_UV = 0.0071
VU_BLOCK = (0.3145, 0.6504, 0.2402, 0.3525)
VU_METERS = [(0.3369, 0.4150, 0.2715, 0.3086), (0.5498, 0.6270, 0.2715, 0.3076)]
DOOR = (0.0360, 0.2670, 0.2580, 0.4620)
DOOR_WIN = (0.0755, 0.2245, 0.2670, 0.4120)
HUBS = [(0.1101, 0.3822), (0.1950, 0.3823)]
HUB_R_UV = 0.0146
COUNTER = (0.0469, 0.0869, 0.4629, 0.4785)
SBROS = (0.1016, 0.1152, 0.4668, 0.4863)
PAMYAT = (0.1299, 0.1406, 0.4678, 0.4863)
LABEL = (0.0332, 0.2725, 0.4902, 0.5898)
LED = (0.0514, 0.6042)
PLATE1 = (0.3520, 0.4680, 0.3640, 0.4020)   # PODSVETKA
PLATE2 = (0.5270, 0.6120, 0.3640, 0.4020)   # MIKROFON
SCREW = (0.3430, 0.3830)
BAND_R = (0.005, 0.712, 0.020, 0.1514)      # cerny pas nahore (plna sirka)
BAND_L = (0.005, 0.3100, 0.1514, 0.2246)    # levy vybezek pasu
CONNSTRIP = (0.6640, 0.7120, 0.1750, 0.3520)  # sloupec DIN konektoru
GRILLE = (0.3125, 0.6985, 0.4092, 0.6375)

FSC = 2*hx/(FRONT[1]-FRONT[0])   # m na 1.0 UV (predni panel)


def norm(v):
    l = math.sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]) or 1.0
    return (v[0]/l, v[1]/l, v[2]/l)


class Mesh:
    def __init__(self):
        self.pts = []; self.np = []; self.faces = []
        self._pcache = {}
    def P(self, x, y, z):
        key = (round(x, 6), round(y, 6), round(z, 6))
        if key in self._pcache:
            return self._pcache[key]
        self.pts.append((x, y, z))
        self._pcache[key] = len(self.pts)-1
        return self._pcache[key]
    def Nrm(self, v):
        self.np.append(norm(v)); return len(self.np)-1
    def F(self, idx, nidx, uv):
        self.faces.append((list(idx), list(nidx), list(uv)))


def f_uv(x, y):
    u0, u1, v0, v1 = FRONT
    return (u1 - (x+hx)/(2*hx)*(u1-u0), v1 - (y+hy)/(2*hy)*(v1-v0))

def f_xy(u, v):
    u0, u1, v0, v1 = FRONT
    return ((u1-u)/(u1-u0)*2*hx - hx, (v1-v)/(v1-v0)*2*hy - hy)

def b_uv(x, y):
    u0, u1, v0, v1 = BACK
    return (u0 + (x+hx)/(2*hx)*(u1-u0), v1 - (y+hy)/(2*hy)*(v1-v0))


# =====================================================================
#  GRID EXTRUDER - jednotna sit plochy s vytazenymi/zapustenymi bunkami
# =====================================================================
def extrude_grid(m, x0, x1, y0, y1, z_plane, sign, uv_base, details):
    """Souvisla sit na obdelniku [x0,x1]x[y0,y1].
    z_plane = zakladni vyska; sign=+1 (normala +Z) / -1 (normala -Z, zadek).
    uv_base(x,y) -> UV zakladu. details = [(mx0,mx1,my0,my1, z_abs, uvfn|None)]
    - pozdejsi polozka vyhrava; z_abs je ABSOLUTNI z bunky; uvfn None = uv_base."""
    xs = {x0, x1}; ys = {y0, y1}
    dets = []
    for (dx0, dx1, dy0, dy1, dz, uvfn) in details:
        cx0, cx1 = max(dx0, x0), min(dx1, x1)
        cy0, cy1 = max(dy0, y0), min(dy1, y1)
        if cx1 - cx0 < 1e-5 or cy1 - cy0 < 1e-5:
            continue
        xs.add(cx0); xs.add(cx1); ys.add(cy0); ys.add(cy1)
        dets.append((cx0, cx1, cy0, cy1, dz, uvfn))
    xs = sorted(xs); ys = sorted(ys)
    NX, NY = len(xs)-1, len(ys)-1
    zc = [[z_plane]*NX for _ in range(NY)]
    uvf = [[uv_base]*NX for _ in range(NY)]
    for (cx0, cx1, cy0, cy1, dz, uvfn) in dets:
        for iy in range(NY):
            my = (ys[iy]+ys[iy+1])/2
            if not (cy0 - 1e-9 < my < cy1 + 1e-9):
                continue
            for ix in range(NX):
                mx = (xs[ix]+xs[ix+1])/2
                if cx0 - 1e-9 < mx < cx1 + 1e-9:
                    zc[iy][ix] = dz
                    uvf[iy][ix] = uvfn if uvfn else uv_base
    NF = m.Nrm((0, 0, sign))
    # bunky (radkove slouceni stejne vysky+uvfn)
    for iy in range(NY):
        ix = 0
        while ix < NX:
            jx = ix
            while jx+1 < NX and zc[iy][jx+1] == zc[iy][ix] and uvf[iy][jx+1] is uvf[iy][ix]:
                jx += 1
            xa, xb, ya, yb2 = xs[ix], xs[jx+1], ys[iy], ys[iy+1]
            z = zc[iy][ix]; fn = uvf[iy][ix]
            p = [m.P(xa, ya, z), m.P(xb, ya, z), m.P(xb, yb2, z), m.P(xa, yb2, z)]
            uv = [fn(xa, ya), fn(xb, ya), fn(xb, yb2), fn(xa, yb2)]
            m.F(p, [NF]*4, uv)
            ix = jx+1
    # steny: svisle hrany (mezi ix a ix+1)
    eps = 0.0015
    for iy in range(NY):
        for ix in range(NX-1):
            za, zb = zc[iy][ix], zc[iy][ix+1]
            if abs(za-zb) < 1e-6:
                continue
            x = xs[ix+1]; ya, yb2 = ys[iy], ys[iy+1]
            hi = max(za, zb); lo = min(za, zb)
            # UV z hrany VYSSI bunky
            fn = uvf[iy][ix] if za > zb else uvf[iy][ix+1]
            ex = x - eps if za > zb else x + eps
            u0v = fn(ex, ya); u1v = fn(ex, yb2)
            nd = 1.0 if za > zb else -1.0     # normala smerem k nizsi bunce
            ni = m.Nrm((nd, 0, 0)) if sign > 0 else m.Nrm((-nd, 0, 0))
            p = [m.P(x, ya, lo), m.P(x, yb2, lo), m.P(x, yb2, hi), m.P(x, ya, hi)]
            m.F(p, [ni]*4, [u0v, u1v, u1v, u0v])
    # steny: vodorovne hrany (mezi iy a iy+1)
    for iy in range(NY-1):
        for ix in range(NX):
            za, zb = zc[iy][ix], zc[iy+1][ix]
            if abs(za-zb) < 1e-6:
                continue
            y = ys[iy+1]; xa, xb = xs[ix], xs[ix+1]
            hi = max(za, zb); lo = min(za, zb)
            fn = uvf[iy][ix] if za > zb else uvf[iy+1][ix]
            ey = y - eps if za > zb else y + eps
            u0v = fn(xa, ey); u1v = fn(xb, ey)
            nd = 1.0 if za > zb else -1.0
            ni = m.Nrm((0, nd, 0)) if sign > 0 else m.Nrm((0, nd, 0))
            p = [m.P(xa, y, lo), m.P(xb, y, lo), m.P(xb, y, hi), m.P(xa, y, hi)]
            m.F(p, [ni]*4, [u0v, u1v, u1v, u0v])


def cyl_front(m, cu, cv, r_model, z_base, depth, cap_uv, side_uv, seg=12):
    cx, cy = f_xy(cu, cv)
    ang = [TAU*i/seg for i in range(seg)]
    base = [m.P(cx + r_model*math.cos(a), cy + r_model*math.sin(a), z_base) for a in ang]
    top  = [m.P(cx + r_model*math.cos(a), cy + r_model*math.sin(a), z_base+depth) for a in ang]
    sN   = [m.Nrm((math.cos(a), math.sin(a), 0)) for a in ang]
    ku, kv, kr = cap_uv
    su0, su1, sv0, sv1 = side_uv
    NF = m.Nrm((0, 0, 1))
    ctr = m.P(cx, cy, z_base+depth)
    for i in range(seg):
        j = (i+1) % seg
        t0, t1 = i/float(seg), (i+1)/float(seg)
        m.F([base[i], base[j], top[j], top[i]], [sN[i], sN[j], sN[j], sN[i]],
            [(su0+t0*(su1-su0), sv1), (su0+t1*(su1-su0), sv1),
             (su0+t1*(su1-su0), sv0), (su0+t0*(su1-su0), sv0)])
        m.F([ctr, top[i], top[j]], [NF]*3,
            [(ku, kv), (ku - kr*math.cos(ang[i]), kv + kr*math.sin(ang[i])),
             (ku - kr*math.cos(ang[j]), kv + kr*math.sin(ang[j]))])


def sweep_handle(m):
    HW, R, Yg = 0.090, 0.016, hy + 0.052
    path = [(-HW, hy - 0.004), (-HW, Yg - R)]
    for k in range(1, 5):
        a = math.pi - (math.pi/2)*k/4
        path.append((-HW + R + R*math.cos(a), Yg - R + R*math.sin(a)))
    for k in range(1, 4):
        path.append((-HW + R + (2*HW - 2*R)*k/3, Yg))
    for k in range(1, 5):
        a = math.pi/2 - (math.pi/2)*k/4
        path.append((HW - R + R*math.cos(a), Yg - R + R*math.sin(a)))
    path.append((HW, hy - 0.004))
    n = len(path)
    tans = []
    for i in range(n):
        a = path[max(0, i-1)]; b = path[min(n-1, i+1)]
        tans.append(norm((b[0]-a[0], b[1]-a[1], 0)))
    CS = 8; aw, cw = 0.0085, 0.0105
    rings = []; ringN = []
    for i in range(n):
        t = tans[i]; nx, ny = -t[1], t[0]
        ring = []; rn = []
        for k in range(CS):
            th = TAU*k/CS + TAU/16
            ca, sa = math.cos(th), math.sin(th)
            ring.append(m.P(path[i][0] + nx*aw*ca, path[i][1] + ny*aw*ca, cw*sa))
            rn.append(m.Nrm((nx*ca, ny*ca, sa)))
        rings.append(ring); ringN.append(rn)
    gu0, gu1, gv0, gv1 = HANDLE
    L = [0.0]
    for i in range(1, n):
        L.append(L[-1] + math.hypot(path[i][0]-path[i-1][0], path[i][1]-path[i-1][1]))
    for i in range(n-1):
        v0 = gv0 + L[i]/L[-1]*(gv1-gv0); v1 = gv0 + L[i+1]/L[-1]*(gv1-gv0)
        for k in range(CS):
            k2 = (k+1) % CS
            u0 = gu0 + k/float(CS)*(gu1-gu0); u1 = gu0 + (k+1)/float(CS)*(gu1-gu0)
            m.F([rings[i][k], rings[i][k2], rings[i+1][k2], rings[i+1][k]],
                [ringN[i][k], ringN[i][k2], ringN[i+1][k2], ringN[i+1][k]],
                [(u0, v0), (u1, v0), (u1, v1), (u0, v1)])


def build_visual():
    m = Mesh()
    X, Z = hx-CH, hz-CH
    yb, yt = -hy+CH, hy-CH
    # ---- obrys tela (8boky, svisle zkoseni) ----
    o = [(-X, hz), (X, hz), (hx, Z), (hx, -Z), (X, -hz),
         (-X, -hz), (-hx, -Z), (-hx, Z)]
    P = len(o)
    botr = [m.P(x, yb, z) for (x, z) in o]
    topr = [m.P(x, yt, z) for (x, z) in o]
    lu0, lu1, lv0, lv1 = LSIDE
    ru0, ru1, rv0, rv1 = RSIDE
    def r_sd(z, y):
        return (ru0 + (z+hz)/(2*hz)*(ru1-ru0), rv0 + (hy-y)/(2*hy)*(rv1-rv0))
    def l_sd(z, y):
        return (lu0 + (hz-z)/(2*hz)*(lu1-lu0), lv0 + (hy-y)/(2*hy)*(lv1-lv0))
    for i in range(P):
        j = (i+1) % P
        if i in (0, 4):
            continue    # front/back nahrazuje grid
        (x0, z0), (x1, z1) = o[i], o[j]
        ni = m.Nrm((z1-z0, 0, -(x1-x0)))
        if i == 2:
            uvs = [r_sd(z0, yb), r_sd(z1, yb), r_sd(z1, yt), r_sd(z0, yt)]
        elif i == 6:
            uvs = [l_sd(z0, yb), l_sd(z1, yb), l_sd(z1, yt), l_sd(z0, yt)]
        elif i in (1, 7):
            uvs = [f_uv(x0, yb), f_uv(x1, yb), f_uv(x1, yt), f_uv(x0, yt)]
        else:
            uvs = [b_uv(x0, yb), b_uv(x1, yb), b_uv(x1, yt), b_uv(x0, yt)]
        m.F([botr[i], botr[j], topr[j], topr[i]], [ni]*4, uvs)

    # ---- vrch: obdelnik + 4 zrcadlene pasy zebrovani + ring 8->4 ----
    tu0, tu1, tv0, tv1 = TOPR
    def top_u(x): return tu0 + (x+X)/(2*X)*(tu1-tu0)
    RT = [(-X, Z), (X, Z), (X, -Z), (-X, -Z)]
    rt = [m.P(x, hy, z) for (x, z) in RT]
    NUP = m.Nrm((0, 1, 0))
    NB = 4
    zs = [Z - (2*Z)*k/NB for k in range(NB+1)]
    for k in range(NB):
        va, vb = (tv0, tv1) if k % 2 == 0 else (tv1, tv0)
        pa = m.P(-X, hy, zs[k]); pb = m.P(X, hy, zs[k])
        pc = m.P(X, hy, zs[k+1]); pd = m.P(-X, hy, zs[k+1])
        m.F([pa, pb, pc, pd], [NUP]*4,
            [(top_u(-X), va), (top_u(X), va), (top_u(X), vb), (top_u(-X), vb)])
    # ring vrch: seg->hrana/roh
    ring_map = [(0, 0, 1), (1, 1, None), (2, 1, 2), (3, 2, None),
                (4, 2, 3), (5, 3, None), (6, 3, 0), (7, 0, None)]
    def t_uv2(x, z):
        return (top_u(max(-X, min(X, x))), tv0 + (Z-z)/(2*Z)*(tv1-tv0))
    for (i, a, b) in ring_map:
        j = (i+1) % P
        (x0, z0), (x1, z1) = o[i], o[j]
        nch = m.Nrm(norm((z0-z1, 4*CH, x1-x0)))
        if b is None:
            m.F([topr[i], topr[j], rt[a]], [nch]*3,
                [t_uv2(x0, z0), t_uv2(x1, z1), t_uv2(*RT[a])])
        else:
            m.F([topr[i], topr[j], rt[b], rt[a]], [nch]*4,
                [t_uv2(x0, z0), t_uv2(x1, z1), t_uv2(*RT[b]), t_uv2(*RT[a])])
    # ---- spodek: obdelnik (bateriova dvirka) + ring ----
    ou0, ou1, ov0, ov1 = BOT
    def d_uv(x, z):
        return (ou1 - (x+hx)/(2*hx)*(ou1-ou0), ov0 + (hz-z)/(2*hz)*(ov1-ov0))
    rb = [m.P(x, -hy, z) for (x, z) in RT]
    NDN = m.Nrm((0, -1, 0))
    m.F([rb[3], rb[2], rb[1], rb[0]], [NDN]*4,
        [d_uv(*RT[3]), d_uv(*RT[2]), d_uv(*RT[1]), d_uv(*RT[0])])
    for (i, a, b) in ring_map:
        j = (i+1) % P
        (x0, z0), (x1, z1) = o[i], o[j]
        nch = m.Nrm(norm((z0-z1, -4*CH, x1-x0)))
        if b is None:
            m.F([rb[a], botr[j], botr[i]], [nch]*3,
                [d_uv(*RT[a]), d_uv(x1, z1), d_uv(x0, z0)])
        else:
            m.F([rb[b], rb[a], botr[i], botr[j]], [nch]*4,
                [d_uv(*RT[b]), d_uv(*RT[a]), d_uv(x0, z0), d_uv(x1, z1)])

    # ---- PREDNI GRID ----
    def R2M(uvrect, dz):
        u0, u1, v0, v1 = uvrect
        (xa, ya) = f_xy(u0, v1); (xb, yb2) = f_xy(u1, v0)
        return (min(xa, xb), max(xa, xb), min(ya, yb2), max(ya, yb2), hz+dz, None)
    kx0, kx1 = KEY_V
    front_details = [
        R2M(BAND_R, 0.003),
        R2M(BAND_L, 0.003),
        R2M(CONNSTRIP, 0.002),
        R2M(KEYSLOT, 0.001),
    ] + [R2M((k0, k1, KEY_V[0], KEY_V[1]), 0.009) for (k0, k1) in KEYS] + [
        R2M(VU_BLOCK, -0.0035),
        R2M(VU_METERS[0], -0.0015),
        R2M(VU_METERS[1], -0.0015),
        R2M(PLATE1, 0.0025),
        R2M(PLATE2, 0.0025),
        R2M(GRILLE, -0.0025),
        R2M(DOOR, 0.005),
        R2M(DOOR_WIN, 0.001),
        R2M(LABEL, 0.0015),
        R2M(COUNTER, -0.002),
        R2M(SBROS, 0.0025),
        R2M(PAMYAT, 0.0025),
    ]
    extrude_grid(m, -X, X, yb, yt, hz, +1, f_uv, front_details)

    # ---- valce na prednim panelu ----
    for (cu, cv, cap) in KNOBS:
        r1 = KNOB_R_UV*FSC
        cyl_front(m, cu, cv, r1, hz+0.003, 0.004, (cu, cv, KNOB_R_UV*0.88), KSIDE, seg=16)
        cyl_front(m, cu, cv, r1*0.84, hz+0.007, 0.004, cap, KSIDE, seg=16)
    for (cu, cv) in BUTTONS:
        cyl_front(m, cu, cv, BUTTON_R_UV*FSC*1.05, hz, 0.003, (cu, cv, BUTTON_R_UV), KSIDE, seg=10)
    for (cu, cv) in HUBS:
        cyl_front(m, cu, cv, HUB_R_UV*FSC*0.75, hz+0.001, 0.003, (cu, cv, HUB_R_UV), KSIDE, seg=10)
    cyl_front(m, SCREW[0], SCREW[1], 0.0028, hz, 0.003, (SCREW[0], SCREW[1], 0.006), KSIDE, seg=8)
    cyl_front(m, LED[0], LED[1], 0.0022, hz, 0.002, (LED[0], LED[1], 0.0045), KSIDE, seg=8)

    # ---- ZADNI GRID: zasuvka (recess) + pojistka (extrude) ----
    def uv_rect_map(mx0, mx1, my0, my1, uvrect):
        u0, u1, v0, v1 = uvrect
        def fn(x, y):
            return (u0 + (x-mx0)/(mx1-mx0)*(u1-u0), v1 - (y-my0)/(my1-my0)*(v1-v0))
        return fn
    sx0, sx1, sy0, sy1 = -0.103, -0.077, -0.0685, -0.0515
    fx0, fx1, fy0, fy1 = -0.102, -0.078, -0.0385, -0.0175
    back_details = [
        (sx0, sx1, sy0, sy1, -hz+0.002, uv_rect_map(sx0, sx1, sy0, sy1, SOCKET)),
        (fx0, fx1, fy0, fy1, -hz-0.001, uv_rect_map(fx0, fx1, fy0, fy1, FUSE)),
    ]
    extrude_grid(m, -X, X, yb, yt, -hz, -1, b_uv, back_details)

    # ---- rukojet + nozky ----
    sweep_handle(m)
    fu, fv, fr = FOOT
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx*(hx-0.035), sz*(hz-0.018)
            seg = 8
            ang = [TAU*i/seg for i in range(seg)]
            base = [m.P(cx + 0.008*math.cos(a), -hy, cz + 0.008*math.sin(a)) for a in ang]
            low  = [m.P(cx + 0.008*math.cos(a), -hy-0.0035, cz + 0.008*math.sin(a)) for a in ang]
            sN   = [m.Nrm((math.cos(a), 0, math.sin(a))) for a in ang]
            ND2 = m.Nrm((0, -1, 0))
            ctr = m.P(cx, -hy-0.0035, cz)
            for i in range(seg):
                j = (i+1) % seg
                m.F([base[i], base[j], low[j], low[i]], [sN[i], sN[j], sN[j], sN[i]],
                    [(fu-fr, fv), (fu+fr, fv), (fu+fr, fv), (fu-fr, fv)])
                m.F([ctr, low[j], low[i]], [ND2]*3,
                    [(fu, fv), (fu+fr*math.cos(ang[j]), fv+fr*math.sin(ang[j])),
                     (fu+fr*math.cos(ang[i]), fv+fr*math.sin(ang[i]))])
    return m


def build_geo():
    m = Mesh()
    a, b, c = hx, hz, CH
    o = [(-a+c, b), (a-c, b), (a, b-c), (a, -b+c), (a-c, -b),
         (-a+c, -b), (-a, -b+c), (-a, b-c)]
    P = len(o)
    bot = [m.P(x, -hy, z) for (x, z) in o]
    top = [m.P(x, hy, z) for (x, z) in o]
    NUP = m.Nrm((0, 1, 0)); NDN = m.Nrm((0, -1, 0))
    for i in range(P):
        j = (i+1) % P
        dx, dz = o[j][0]-o[i][0], o[j][1]-o[i][1]
        ni = m.Nrm((dz, 0, -dx))
        m.F([bot[i], bot[j], top[j], top[i]], [ni]*4, [(0, 0)]*4)
    ctr_t = m.P(0, hy, 0); ctr_b = m.P(0, -hy, 0)
    for i in range(P):
        j = (i+1) % P
        m.F([ctr_t, top[i], top[j]], [NUP]*3, [(0, 0)]*3)
        m.F([ctr_b, bot[j], bot[i]], [NDN]*3, [(0, 0)]*3)
    return m


def triangulate(mesh):
    out = []
    for (idx, nidx, uv) in mesh.faces:
        if len(idx) == 4:
            out.append(([idx[0], idx[1], idx[2]], [nidx[0], nidx[1], nidx[2]], [uv[0], uv[1], uv[2]]))
            out.append(([idx[0], idx[2], idx[3]], [nidx[0], nidx[2], nidx[3]], [uv[0], uv[2], uv[3]]))
        else:
            out.append((idx, nidx, uv))
    mesh.faces = out


def fix_winding(mesh):
    pts, npool = mesh.pts, mesh.np
    for (idx, nidx, uv) in mesh.faces:
        a, b, c = pts[idx[0]], pts[idx[1]], pts[idx[2]]
        cx = (b[1]-a[1])*(c[2]-a[2]) - (b[2]-a[2])*(c[1]-a[1])
        cy = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2])
        cz = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        nx = sum(npool[n][0] for n in nidx)/len(nidx)
        ny = sum(npool[n][1] for n in nidx)/len(nidx)
        nz = sum(npool[n][2] for n in nidx)/len(nidx)
        if cx*nx + cy*ny + cz*nz < 0:
            idx.reverse(); nidx.reverse(); uv.reverse()


def drop_degenerate(mesh):
    pts = mesh.pts
    good = []
    for (idx, nidx, uv) in mesh.faces:
        a, b, c = pts[idx[0]], pts[idx[1]], pts[idx[2]]
        cx = (b[1]-a[1])*(c[2]-a[2]) - (b[2]-a[2])*(c[1]-a[1])
        cy = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2])
        cz = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        if cx*cx + cy*cy + cz*cz > 1e-16:
            good.append((idx, nidx, uv))
    mesh.faces = good


def add_interior(mesh):
    base = len(mesh.np)
    mesh.np.extend([(-x, -y, -z) for (x, y, z) in mesh.np])
    inner = []
    for (idx, nidx, uv) in mesh.faces:
        inner.append((list(reversed(idx)), [base+n for n in reversed(nidx)], list(reversed(uv))))
    mesh.faces = mesh.faces + inner


def write(path, vis, geo, mass=3.0):
    triangulate(vis); drop_degenerate(vis); fix_winding(vis); add_interior(vis)
    triangulate(geo); fix_winding(geo)
    f = io.open(path, 'wb')
    def waz(s): f.write(s.encode('ascii')+b'\x00')
    def prop(k, v):
        f.write(ONE); waz("#Property#")
        f.write(struct.pack('<i', 128)); f.write(k.encode().ljust(64, b'\x00')); f.write(v.encode().ljust(64, b'\x00'))
    f.write(b'MLOD'); f.write(struct.pack('<i', 257)); f.write(struct.pack('<i', 3))
    def lod(res, mesh, with_uv, geom):
        pts, npool, faces = mesh.pts, mesh.np, mesh.faces
        f.write(b'P3DM'); f.write(struct.pack('<ii', 28, 256))
        f.write(struct.pack('<iii', len(pts), len(npool), len(faces)))
        f.write(struct.pack('<i', 0))
        for (x, y, z) in pts: f.write(struct.pack('<fffi', x, y, z, 0))
        for (x, y, z) in npool: f.write(struct.pack('<fff', x, y, z))
        for (idx, nidx, uv) in faces:
            nv = len(idx)
            f.write(struct.pack('<i', nv))
            for k in range(4):
                if k < nv:
                    u, v = (uv[k] if with_uv else (0.0, 0.0))
                    f.write(struct.pack('<iiff', idx[k], nidx[k], u, v))
                else:
                    f.write(struct.pack('<iiff', 0, 0, 0.0, 0.0))
            f.write(struct.pack('<i', 0))
            waz(TEX if with_uv else ""); waz(MAT if with_uv else "")
        f.write(b'TAGG')
        if with_uv:
            f.write(ONE); waz("zbytek")
            f.write(struct.pack('<i', len(pts)+len(faces))); f.write(bytes([1])*(len(pts)+len(faces)))
        if geom:
            prop("autocenter", "0")
            f.write(ONE); waz("Component01")
            f.write(struct.pack('<i', len(pts)+len(faces))); f.write(bytes([1])*(len(pts)+len(faces)))
            f.write(ONE); waz("#Mass#")
            f.write(struct.pack('<i', 4*len(pts))); per = mass/len(pts)
            for _ in pts: f.write(struct.pack('<f', per))
        f.write(ONE); waz("#EndOfFile#"); f.write(struct.pack('<i', 0))
        f.write(struct.pack('<f', res))
    lod(1.0, vis, True, False)
    lod(1.0e13, geo, False, True)
    lod(1.0e15, geo, False, False)
    f.close()
    print("  %s : vis %d pts / %d faces, geo %d pts -> %d B"
          % (os.path.basename(path), len(vis.pts), len(vis.faces), len(geo.pts), os.path.getsize(path)))


OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
write(os.path.join(OUT, "RPL_CassettePlayer.p3d"), build_visual(), build_geo())
