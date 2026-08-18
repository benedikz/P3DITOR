# -*- coding: utf-8 -*-
"""Automaticka detekce prvku v atlasu kazetaku -> presne UV konstanty.
Vystup: python dict k vlozeni do generatoru + overovaci overlay PNG."""
import numpy as np
from PIL import Image, ImageDraw

img = Image.open("cassette_player_co.png").convert("RGB")
A = np.asarray(img).astype(np.int32)
Ht, Wt = A.shape[:2]
R, G, B = A[..., 0], A[..., 1], A[..., 2]
L = (R*299 + G*587 + B*114)//1000

def px(u): return int(round(u*Wt))
def pyy(v): return int(round(v*Ht))
def uv_of(x, y): return (x/float(Wt), y/float(Ht))

def components(mask, min_area=30):
    """Jednoduchy 4-connected labeling (BFS)."""
    m = mask.copy()
    out = []
    ys, xs = np.nonzero(m)
    seen = np.zeros_like(m, dtype=bool)
    for (y0, x0) in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        pix = []
        while stack:
            y, x = stack.pop()
            pix.append((y, x))
            for dy, dx in ((1,0),(-1,0),(0,1),(0,-1)):
                yy, xx = y+dy, x+dx
                if 0 <= yy < m.shape[0] and 0 <= xx < m.shape[1] and m[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        if len(pix) >= min_area:
            arr = np.array(pix)
            out.append({
                "bbox": (arr[:,1].min(), arr[:,1].max(), arr[:,0].min(), arr[:,0].max()),
                "cx": arr[:,1].mean(), "cy": arr[:,0].mean(), "n": len(pix),
            })
    return out

def win(u0, u1, v0, v1):
    return (slice(pyy(v0), pyy(v1)), slice(px(u0), px(u1)))

res = {}

# ---- 1) KLAVESY: svetle/cervene na cernem, okno u 0.015-0.315, v 0.115-0.215
w = win(0.015, 0.315, 0.115, 0.215)
bright = (L[w] > 85) | ((R[w] > 110) & (R[w] > G[w] + 40))
comps = sorted(components(bright, 200), key=lambda c: c["cx"])
keys = []
for c in comps:
    x0, x1, y0, y1 = c["bbox"]
    keys.append((uv_of(x0 + px(0.015), y0 + pyy(0.115)), uv_of(x1 + px(0.015), y1 + pyy(0.115))))
res["keys"] = [(round(a[0],4), round(b[0],4), round(a[1],4), round(b[1],4)) for a, b in keys]

# slot za klavesami: velmi tmave okoli klaves
w = win(0.015, 0.315, 0.115, 0.215)
dark = L[w] < 40
comps = sorted(components(dark, 2000), key=lambda c: -c["n"])
if comps:
    x0, x1, y0, y1 = comps[0]["bbox"]
    res["keyslot"] = tuple(round(t,4) for t in (
        (x0+px(0.015))/Wt, (x1+px(0.015))/Wt, (y0+pyy(0.115))/Ht, (y1+pyy(0.115))/Ht))

# ---- 2) KNOBY: 4 svetle prstence
res["knobs"] = []
for cu in (0.377, 0.475, 0.572, 0.665):
    w = win(cu-0.033, cu+0.033, 0.062, 0.145)
    bm = L[w] > 100
    ys, xs = np.nonzero(bm)
    if len(xs) < 50:
        continue
    cx = xs.mean() + px(cu-0.033); cy = ys.mean() + pyy(0.062)
    d = np.sqrt((xs - xs.mean())**2 + (ys - ys.mean())**2)
    r = np.percentile(d, 92)
    res["knobs"].append((round(cx/Wt,4), round(cy/Ht,4), round(r/Wt,4)))

# ---- 3) MALE KNOFLIKY: 4 kulate, okno v 0.155-0.205
w = win(0.38, 0.57, 0.155, 0.205)
bm = L[w] > 105
comps = sorted([c for c in components(bm, 40)], key=lambda c: c["cx"])
res["buttons"] = []
for c in comps:
    x0, x1, y0, y1 = c["bbox"]
    r = ((x1-x0)+(y1-y0))/4.0
    res["buttons"].append((round((c["cx"]+px(0.38))/Wt,4), round((c["cy"]+pyy(0.155))/Ht,4), round(r/Wt,4)))

# ---- 4) VU blok (tmavy) + 2 kremove budiky
w = win(0.30, 0.70, 0.225, 0.365)
dk = L[w] < 55
comps = sorted(components(dk, 5000), key=lambda c: -c["n"])
if comps:
    x0, x1, y0, y1 = comps[0]["bbox"]
    res["vu_block"] = tuple(round(t,4) for t in ((x0+px(0.30))/Wt, (x1+px(0.30))/Wt, (y0+pyy(0.225))/Ht, (y1+pyy(0.225))/Ht))
cream = (R[w] > 150) & (G[w] > 140) & (B[w] > 95) & (R[w] - B[w] > 25)
comps = sorted([c for c in components(cream, 500)], key=lambda c: c["cx"])
res["vu_meters"] = []
for c in comps:
    x0, x1, y0, y1 = c["bbox"]
    res["vu_meters"].append(tuple(round(t,4) for t in ((x0+px(0.30))/Wt, (x1+px(0.30))/Wt, (y0+pyy(0.225))/Ht, (y1+pyy(0.225))/Ht)))

# ---- 5) DVIRKA: svetle bezove, okno u 0.0-0.32, v 0.22-0.47
w = win(0.0, 0.32, 0.22, 0.47)
beige = L[w] > 120
comps = sorted(components(beige, 5000), key=lambda c: -c["n"])
if comps:
    x0, x1, y0, y1 = comps[0]["bbox"]
    res["door"] = tuple(round(t,4) for t in (x0/Wt, x1/Wt, (y0+pyy(0.22))/Ht, (y1+pyy(0.22))/Ht))
# okno dvirek: tmave uvnitr dvirek
du0, du1, dv0, dv1 = res["door"]
w = win(du0+0.01, du1-0.01, dv0+0.01, dv1-0.01)
dk = L[w] < 95
comps = sorted(components(dk, 3000), key=lambda c: -c["n"])
if comps:
    x0, x1, y0, y1 = comps[0]["bbox"]
    res["door_window"] = tuple(round(t,4) for t in (
        (x0+px(du0+0.01))/Wt, (x1+px(du0+0.01))/Wt, (y0+pyy(dv0+0.01))/Ht, (y1+pyy(dv0+0.01))/Ht))
# naboje civek: skoro cerne kruhy v okne
wu0, wu1, wv0, wv1 = res["door_window"]
w = win(wu0, wu1, wv0+0.03, wv1)
dk = L[w] < 42
comps = sorted([c for c in components(dk, 200)], key=lambda c: c["cx"])
res["hubs"] = []
for c in comps[:4]:
    x0, x1, y0, y1 = c["bbox"]
    r = ((x1-x0)+(y1-y0))/4.0
    res["hubs"].append((round((c["cx"]+px(wu0))/Wt,4), round((c["cy"]+pyy(wv0+0.03))/Ht,4), round(r/Wt,4)))

# ---- 6) POCITADLO + SBROS + PAMYAT (tmave bloky), okno v 0.45-0.50
w = win(0.03, 0.16, 0.452, 0.502)
dk = L[w] < 55
comps = sorted([c for c in components(dk, 80)], key=lambda c: c["cx"])
res["counter_group"] = []
for c in comps:
    x0, x1, y0, y1 = c["bbox"]
    res["counter_group"].append(tuple(round(t,4) for t in (
        (x0+px(0.03))/Wt, (x1+px(0.03))/Wt, (y0+pyy(0.452))/Ht, (y1+pyy(0.452))/Ht)))

# ---- 7) SET LED: cervena
w = win(0.03, 0.08, 0.585, 0.625)
red = (R[w] > 110) & (R[w] > G[w]*1.8) & (R[w] > B[w]*1.8)
ys, xs = np.nonzero(red)
if len(xs) > 5:
    res["led"] = (round((xs.mean()+px(0.03))/Wt,4), round((ys.mean()+pyy(0.585))/Ht,4),
                  round((xs.max()-xs.min()+ys.max()-ys.min())/4.0/Wt,4))

# ---- 8) hrany pasu: radkove profily
def row_profile(u0, u1, v0, v1):
    w = win(u0, u1, v0, v1)
    return L[w].mean(axis=1)

# cerny horni pas -> sedy (u 0.33-0.67)
p = row_profile(0.33, 0.67, 0.10, 0.22)
th = (p.min()+p.max())/2
idx = np.nonzero(p > th)[0]
res["band_bottom_right"] = round((idx[0]+pyy(0.10))/Ht, 4) if len(idx) else None
# levy pas dolni hrana (u 0.02-0.30): cerny -> bezovy
p = row_profile(0.02, 0.30, 0.20, 0.26)
idx = np.nonzero(p > (p.min()+p.max())/2)[0]
res["band_bottom_left"] = round((idx[0]+pyy(0.20))/Ht, 4) if len(idx) else None
# horni hrana pasu
p = row_profile(0.33, 0.67, 0.0, 0.06)
idx = np.nonzero(p < (p.min()+p.max())/2)[0]
res["band_top"] = round((idx[0])/Ht, 4) if len(idx) else None

# ---- 9) MRIZKA repro: tmave slaty, sloupcovy+radkovy profil
w = win(0.30, 0.71, 0.40, 0.66)
dk = (L[w] < 70).astype(np.int32)
rows = dk.mean(axis=1); cols = dk.mean(axis=0)
ri = np.nonzero(rows > 0.25)[0]; ci = np.nonzero(cols > 0.25)[0]
if len(ri) and len(ci):
    res["grille"] = (round((ci[0]+px(0.30))/Wt,4), round((ci[-1]+px(0.30))/Wt,4),
                     round((ri[0]+pyy(0.40))/Ht,4), round((ri[-1]+pyy(0.40))/Ht,4))

# ---- 10) PODSVETKA/MIKROFON desky: svetlejsi obdelniky s tmavymi hranami
# sloupcovy profil gradientu v pasu v 0.362-0.402
w = win(0.30, 0.70, 0.362, 0.402)
seg = L[w]
gx = np.abs(np.diff(seg.mean(axis=0)))
cand = np.nonzero(gx > 8)[0]
res["plate_edges_u"] = [round((c+px(0.30))/Wt, 4) for c in cand]
p = row_profile(0.37, 0.48, 0.35, 0.42)
gy = np.abs(np.diff(p))
cand = np.nonzero(gy > 6)[0]
res["plate_edges_v"] = [round((c+pyy(0.35))/Ht, 4) for c in cand]

# ---- 11) stitek VESNA: hledej svetly ramecek (gradient)
w = win(0.02, 0.28, 0.49, 0.60)
seg = L[w]
gx = np.abs(np.diff(seg.mean(axis=0)))
cu = np.nonzero(gx > 4)[0]
gy = np.abs(np.diff(seg.mean(axis=1)))
cv = np.nonzero(gy > 3)[0]
if len(cu) and len(cv):
    res["label"] = (round((cu[0]+px(0.02))/Wt,4), round((cu[-1]+px(0.02))/Wt,4),
                    round((cv[0]+pyy(0.49))/Ht,4), round((cv[-1]+pyy(0.49))/Ht,4))

for k, v in res.items():
    print(k, "=", v)

# ---- overlay ----
ov = img.resize((1024, 1024)) if img.size != (1024, 1024) else img.copy()
dr = ImageDraw.Draw(ov)
def rect(t, col):
    u0, u1, v0, v1 = t
    dr.rectangle([u0*1024, v0*1024, u1*1024, v1*1024], outline=col, width=2)
def circ(c, col):
    cu, cv, r = c
    dr.ellipse([(cu-r)*1024, (cv-r)*1024, (cu+r)*1024, (cv+r)*1024], outline=col, width=2)
for k in res.get("keys", []): rect(k, (0,255,0))
if "keyslot" in res: rect(res["keyslot"], (255,0,255))
for k in res.get("knobs", []): circ(k, (0,255,0))
for k in res.get("buttons", []): circ(k, (255,128,0))
if "vu_block" in res: rect(res["vu_block"], (255,0,255))
for k in res.get("vu_meters", []): rect(k, (0,255,0))
if "door" in res: rect(res["door"], (0,255,255))
if "door_window" in res: rect(res["door_window"], (255,0,255))
for k in res.get("hubs", []): circ(k, (0,255,0))
for k in res.get("counter_group", []): rect(k, (255,255,0))
if "led" in res: circ(res["led"], (0,255,0))
if "grille" in res: rect(res["grille"], (255,0,255))
if "label" in res: rect(res["label"], (0,255,255))
ov.save("overlay_detect.png")
print("-> overlay_detect.png")
