#!/usr/bin/env python3
"""Textury trezoru DZP_Safe: barva, normala, odlesk a ambientni stin.

Plech i ocel stoji na fotografickych podkladech z ambientCG (vse CC0):

    Metal063   rezavejici lakovany plech, odtud struktura, normala a drsnost
    Rust001    stekajici rez, odtud tvar lozisek i jejich barva

Sum uz jen urcuje, kde se co objevi; samotny vzhled rzi a kovu je z fotek,
protoze procedurami michana rez vychazi vzdycky stejnomerna a umela. Zdroje se
stahnou pri prvnim behu do docasneho adresare, v repozitari nejsou.

Tri materialy, kazdy se vsemi mapami, ktere rvmat umi:

    safe_*        zeleny lak na plechu, bezesvy, jedna dlazdice = TILE (26 cm)
    safe_steel_*  hola ocel: kolo, ciselnik, vlozka, ukazatel a panty
    safe_dial_*   tisk 512x512: kotouc ciselniku a stitek, mapovany 0 az 1

Ke kazdemu vznika _co (barva), _nohq (normala), _smdi (odlesk) a _as (ambientni
stin). Kanaly _smdi jsou vzate z vanilla map (sea_chest, 300roundbox): R je vzdy
255, G je sila odlesku a B jeho ostrost. _nohq je DirectX, proto se ze stazenych
sad bere NormalDX.

    py tools/make_safe_tex.py <out_dir>
"""
from __future__ import annotations

import io
import math
import os
import sys
import tempfile
import urllib.request
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SHEET = 1024
PRINT = 512
DIAL = (0.02, 0.02, 0.74, 0.74)
PLATE = (0.03, 0.80, 0.63, 0.98)

SOURCES = {
    "Metal063": "https://ambientcg.com/get?file=Metal063_1K-JPG.zip",
    "Rust001": "https://ambientcg.com/get?file=Rust001_1K-JPG.zip",
}

GREEN = (74, 96, 68)
IRON = (104, 107, 110)
POLISH = (170, 174, 178)
RUST = (126, 64, 30)

GLOSS_PAINT = (62, 150)
GLOSS_RUST = (8, 40)
GLOSS_BARE = (170, 205)
GLOSS_IRON = (165, 210)
GLOSS_POLISH = (215, 240)
GLOSS_INK = (30, 90)


def source_dir():
    """Adresar se stazenymi sadami; co chybi, dotahne."""
    root = os.path.join(tempfile.gettempdir(), "dzp_safe_tex")
    for name, url in SOURCES.items():
        folder = os.path.join(root, name)
        if os.path.isdir(folder) and os.listdir(folder):
            continue
        os.makedirs(folder, exist_ok=True)
        archive = folder + ".zip"
        print("stahuji", name)
        # bez hlavicky vraci ambientCG 403
        req = urllib.request.Request(url, headers={"User-Agent": "texture-tool"})
        with urllib.request.urlopen(req, timeout=180) as src:
            io.open(archive, "wb").write(src.read())
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
        os.remove(archive)
    return root


def load(root, asset, kind, size, mode="RGB"):
    """Jedna mapa ze stazene sady, prepocitana na pozadovanou hranu."""
    path = os.path.join(root, asset, "%s_1K-JPG_%s.jpg" % (asset, kind))
    img = Image.open(path).convert(mode)
    if img.size != (size, size):
        img = img.resize((size, size), Image.LANCZOS)
    return np.asarray(img).astype(np.float32) / 255.0


def seamless(a):
    """Z jednosmerneho dekalu udela dlazdici: zrcadli ho a zmensi zpet."""
    wide = np.concatenate([a, a[:, ::-1]], axis=1)
    wide = np.concatenate([wide, wide[::-1]], axis=0)
    img = Image.fromarray((np.clip(wide, 0, 1) * 255).astype(np.uint8))
    img = img.resize((a.shape[1], a.shape[0]), Image.LANCZOS)
    return np.asarray(img).astype(np.float32) / 255.0


def noise(size, cells, seed):
    """Periodicky hladky sum: bily sum filtrovany ve spektru, tedy bezesvy."""
    rng = np.random.default_rng(seed)
    f = np.fft.fft2(rng.normal(size=(size, size)))
    k = np.fft.fftfreq(size) * size
    kx, ky = np.meshgrid(k, k)
    r = np.sqrt(kx ** 2 + ky ** 2)
    out = np.real(np.fft.ifft2(f * np.exp(-(r / max(1.0, cells)) ** 2)))
    out -= out.min()
    if out.max() > 0:
        out /= out.max()
    return out.astype(np.float32)


def blur(a, radius):
    """Rozmazani s wrapem, aby dlazdice drzela i po filtrovani."""
    pad = int(radius * 3) + 1
    wide = np.pad(a, pad, mode="wrap")
    img = Image.fromarray((np.clip(wide, 0, 1) * 255).astype(np.uint8), "L")
    img = img.filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(img).astype(np.float32)[pad:-pad, pad:-pad] / 255.0


def mix(bottom, top, mask):
    """Prolnuti dvou poli pres masku; funguje na barvy i na jednotlive mapy."""
    m = mask[:, :, None] if bottom.ndim == 3 else mask
    return bottom * (1 - m) + top * m


def flat(size, value):
    """Konstantni pole, aby slo michat stejnou funkci jako mapy."""
    return np.full((size, size), float(value), np.float32)


def tint(grey, colour):
    """Obarveni sedeho podkladu danou barvou se zachovanim struktury."""
    c = np.array(colour, np.float32) / 255.0
    return np.clip(c[None, None, :] * (0.42 + 1.18 * grey[:, :, None]), 0, 1)


def to_normal(dx_map):
    """NormalDX ze stazene sady prepoctena na jednotkove vektory."""
    n = dx_map * 2.0 - 1.0
    return n / np.maximum(np.sqrt((n ** 2).sum(axis=2, keepdims=True)), 1e-6)


def normal_from_height(height, strength):
    """Normala z vyskove mapy, rozdily s wrapem."""
    gx = np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)
    gy = np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)
    n = np.stack([-gx * strength, gy * strength, np.ones_like(height)], axis=2)
    return n / np.maximum(np.sqrt((n ** 2).sum(axis=2, keepdims=True)), 1e-6)


def save_normal(n, path):
    Image.fromarray(np.clip((n * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8),
                    "RGB").save(path)


def save_smdi(spec, gloss, path):
    out = np.stack([np.full_like(spec, 255.0), spec, gloss], axis=2)
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB").save(path)


def save_ao(ao, path):
    grey = np.clip(ao * 255, 0, 255).astype(np.uint8)
    Image.fromarray(np.stack([grey, grey, grey], axis=2), "RGB").save(path)


def save_colour(colour, path):
    Image.fromarray(np.clip(colour * 255, 0, 255).astype(np.uint8),
                    "RGB").save(path)


def feather(h, w):
    """Mekky okraj vyrezu, aby po nalepeni nebyl videt jeho obrys."""
    fy = np.clip(np.minimum(np.arange(h), h - 1 - np.arange(h)) / (h * 0.3), 0, 1)
    fx = np.clip(np.minimum(np.arange(w), w - 1 - np.arange(w)) / (w * 0.3), 0, 1)
    return (fy[:, None] * fx[None, :]) ** 1.4


def scatter(size, maps, count, seed):
    """Rozsype vyrezy dekalu po plose s wrapem; prvni mapa rozhoduje.

    Dekal stekajici rzi ma svuj smer a svuj okraj, takze se neda polozit pres
    celou dlazdici: zrcadlit ho je videt jako osa soumernosti a opakovat jako
    mrizka. Mistem kusy s mekkym okrajem, kazdy jinak velky a jinak otoceny.
    Vsechny mapy se posouvaji spolu, jinak by barva rzi nesedela na jeji tvar.
    """
    rng = np.random.default_rng(seed)
    out = [np.zeros((size, size) + m.shape[2:], np.float32) for m in maps]
    for _ in range(count):
        side = int(size * rng.uniform(0.18, 0.42))
        sy, sx = rng.integers(0, size - side, 2)
        turn = int(rng.integers(0, 4))
        flip = rng.random() < 0.5
        strength = rng.uniform(0.7, 1.0)
        oy, ox = rng.integers(0, size, 2)
        ys = (np.arange(side) + oy) % size
        xs = (np.arange(side) + ox) % size
        soft = feather(side, side)
        win = None
        for k, m in enumerate(maps):
            patch = m[sy:sy + side, sx:sx + side]
            patch = np.rot90(patch, turn)
            if flip:
                patch = patch[:, ::-1]
            if k == 0:
                patch = patch * soft * strength
                win = patch > out[0][np.ix_(ys, xs)]
                out[0][np.ix_(ys, xs)] = np.where(win, patch, out[0][np.ix_(ys, xs)])
            else:
                mask = win[:, :, None] if patch.ndim == 3 else win
                cur = out[k][np.ix_(ys, xs)]
                out[k][np.ix_(ys, xs)] = np.where(mask, patch, cur)
    return out


def rust_layer(size, root):
    """Rez: maska, barva, normala a stin, vsechno z jednoho rozsypu."""
    opacity = load(root, "Rust001", "Opacity", size, "L")
    colour = load(root, "Rust001", "Color", size)
    normal = load(root, "Rust001", "NormalDX", size)
    occ = load(root, "Rust001", "AmbientOcclusion", size, "L")
    m, colour, normal, occ = scatter(size, [opacity, colour, normal, occ], 11, 20)
    m = np.clip(m * (0.45 + 0.75 * noise(size, 24, 21)) * 1.5, 0, 1)
    # dekal ma mimo rez cerne pozadi, takze se barva deli vlastni pruhlednosti
    # a pak se vrati do rezaveho odstinu, ktery tim delenim vybledl
    colour = np.clip(colour / np.maximum(m, 0.35)[:, :, None], 0, 1)
    colour = mix(colour, tint(colour.mean(axis=2), RUST), 0.6 * np.ones(m.shape, np.float32))
    normal = np.where(np.abs(normal - 0.5).sum(axis=2, keepdims=True) < 0.02,
                      np.array([0.5, 0.5, 1.0], np.float32), normal)
    return m, colour, to_normal(normal), np.clip(occ + (1 - m), 0, 1)


def sheet(root):
    """Zeleny lak na fotografickem plechu, s rzi a odrenymi mistmy."""
    size = SHEET
    metal = load(root, "Metal063", "Color", size)
    rough = load(root, "Metal063", "Roughness", size, "L")
    nrm = to_normal(load(root, "Metal063", "NormalDX", size))
    grey = metal.mean(axis=2)

    colour = tint(grey, GREEN)
    spec = flat(size, GLOSS_PAINT[0])
    gloss = (1.0 - rough) * 255.0 * 0.85 + 30.0
    ao = np.ones((size, size), np.float32)

    # odrena mista: lak chybi a prosvita holy kov z fotky
    wear = np.clip((noise(size, 70, 3) - 0.86) * 9.0, 0, 1) * noise(size, 300, 31)
    wear = np.clip(wear * 1.6, 0, 0.7)
    colour = mix(colour, np.clip(metal * 1.25, 0, 1), wear)
    spec = mix(spec, flat(size, GLOSS_BARE[0]), wear)
    gloss = mix(gloss, flat(size, GLOSS_BARE[1]), wear)

    # rez: barva, tvar i normala ze stekajici rzi
    m, rust_c, rust_n, rust_ao = rust_layer(size, root)
    colour = mix(colour, np.clip(rust_c * 1.15, 0, 1), m)
    nrm = mix(nrm, rust_n, m)
    ao = mix(ao, 0.45 + 0.55 * rust_ao, m)
    spec = mix(spec, flat(size, GLOSS_RUST[0]), m)
    gloss = mix(gloss, flat(size, GLOSS_RUST[1]), m)

    return colour, nrm, spec, gloss, ao


def steel(root):
    """Hola ocel z fotografickeho plechu: vyleskla mista a par fleku rzi."""
    size = SHEET
    metal = load(root, "Metal063", "Color", size)
    rough = load(root, "Metal063", "Roughness", size, "L")
    nrm = to_normal(load(root, "Metal063", "NormalDX", size))
    grey = metal.mean(axis=2)

    colour = tint(grey, IRON)
    spec = flat(size, GLOSS_IRON[0])
    gloss = (1.0 - rough) * 255.0 * 0.95 + 60.0
    ao = np.ones((size, size), np.float32)

    shine = np.clip((noise(size, 40, 23) - 0.74) * 5.0, 0, 0.75)
    colour = mix(colour, tint(np.clip(grey * 1.3, 0, 1), POLISH), shine)
    spec = mix(spec, flat(size, GLOSS_POLISH[0]), shine)
    gloss = mix(gloss, flat(size, GLOSS_POLISH[1]), shine)

    m, rust_c, _n, _ao = rust_layer(size, root)
    m = m * 0.45
    colour = mix(colour, np.clip(rust_c * 1.1, 0, 1), m)
    spec = mix(spec, flat(size, GLOSS_RUST[0]), m)
    gloss = mix(gloss, flat(size, GLOSS_RUST[1]), m)

    return colour, nrm, spec, gloss, ao


def font(size):
    for name in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def stamp(size, draw_on):
    """Pomocna kresba do masky: co se nakresli bile, to se pak vyryje."""
    img = Image.new("L", (size, size), 0)
    draw_on(ImageDraw.Draw(img))
    return np.asarray(img).astype(np.float32) / 255.0


def solid(size, rgb):
    """Jednolita barva ve tvaru obrazku, aby ji slo prolnout maskou."""
    return np.ones((size, size, 3), np.float32) * np.array(rgb, np.float32)


def print_sheet(root):
    """Tisk: kotouc se stupnici a cisly, nad nim razeny stitek."""
    size = PRINT
    metal = load(root, "Metal063", "Color", size)
    grey = metal.mean(axis=2)
    colour = tint(grey, IRON)
    height = np.full((size, size), 0.5, np.float32)
    spec = flat(size, GLOSS_IRON[0])
    gloss = flat(size, GLOSS_IRON[1])

    u0, v0, u1, _v1 = DIAL
    x0, y0 = int(u0 * size), int(v0 * size)
    w = int((u1 - u0) * size)
    cx, cy = x0 + w / 2.0, y0 + w / 2.0
    r = w / 2.0 - 4

    face = stamp(size, lambda d: d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255))
    colour = mix(colour, solid(size, (0.09, 0.09, 0.10)), face)
    spec = mix(spec, flat(size, GLOSS_INK[0]), face)
    gloss = mix(gloss, flat(size, GLOSS_INK[1]), face)
    height -= face * 0.02

    def ticks(d):
        for i in range(100):
            a = math.radians(i * 3.6 - 90)
            long_tick = (i % 5 == 0)
            ri = r - (r * 0.16 if long_tick else r * 0.08)
            d.line([cx + ri * math.cos(a), cy + ri * math.sin(a),
                    cx + (r - 3) * math.cos(a), cy + (r - 3) * math.sin(a)],
                   fill=255, width=3 if long_tick else 2)
        f = font(int(r * 0.20))
        for i in range(0, 100, 10):
            a = math.radians(i * 3.6 - 90)
            rt = r * 0.64
            txt = str(i)
            tb = d.textbbox((0, 0), txt, font=f)
            d.text((cx + rt * math.cos(a) - (tb[2] - tb[0]) / 2,
                    cy + rt * math.sin(a) - (tb[3] - tb[1]) / 2), txt, font=f, fill=255)

    cut = stamp(size, ticks)
    colour = mix(colour, solid(size, (0.93, 0.93, 0.92)), cut)
    spec = mix(spec, flat(size, GLOSS_POLISH[0]), cut)
    gloss = mix(gloss, flat(size, GLOSS_POLISH[1]), cut)
    height -= cut * 0.07

    pu0, pv0, pu1, pv1 = PLATE
    px0, py0 = int(pu0 * size), int(pv0 * size)
    pw, ph = int((pu1 - pu0) * size), int((pv1 - pv0) * size)
    plate_m = stamp(size, lambda d: d.rectangle([px0, py0, px0 + pw, py0 + ph], fill=255))
    colour = mix(colour, tint(np.clip(grey * 1.15, 0, 1), POLISH), plate_m)
    height += plate_m * 0.03

    def label(d):
        d.rectangle([px0 + 3, py0 + 3, px0 + pw - 4, py0 + ph - 4], outline=255, width=3)
        f = font(int(ph * 0.52))
        txt = "BLUDTECH"
        tb = d.textbbox((0, 0), txt, font=f)
        d.text((px0 + (pw - (tb[2] - tb[0])) / 2 - tb[0],
                py0 + (ph - (tb[3] - tb[1])) / 2 - tb[1]), txt, font=f, fill=255)

    text = stamp(size, label)
    colour = mix(colour, solid(size, (0.20, 0.20, 0.19)), text)
    height -= text * 0.09
    spec = mix(spec, flat(size, 90), text)
    gloss = mix(gloss, flat(size, 150), text)

    nrm = normal_from_height(height, 30.0)
    ao = np.clip(1.0 + (height - blur(height, 2.0)) * 3.0, 0.35, 1.0)
    return colour, nrm, spec, gloss, ao


def checker(size, squares):
    """Sachovnice na kontrolu hustoty texelu: pole musi byt vsude stejne velke."""
    a = np.indices((size, size)) // (size // squares)
    even = (a[0] + a[1]) % 2 == 0
    grey = np.where(even, 210, 40).astype(np.uint8)
    rgb = np.stack([grey, grey, grey], axis=2)
    rgb[:, :, 0] = np.where(even, 210, 95)
    return Image.fromarray(rgb, "RGB")


def write(out, name, data):
    """Ulozi vsechny ctyri mapy jednoho materialu."""
    colour, nrm, spec, gloss, ao = data
    save_colour(colour, os.path.join(out, name + "_co.png"))
    save_normal(nrm, os.path.join(out, name + "_nohq.png"))
    save_smdi(spec, gloss, os.path.join(out, name + "_smdi.png"))
    save_ao(ao, os.path.join(out, name + "_as.png"))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(out, exist_ok=True)
    root = source_dir()
    write(out, "safe", sheet(root))
    write(out, "safe_steel", steel(root))
    write(out, "safe_dial", print_sheet(root))
    checker(SHEET, 8).save(os.path.join(out, "safe_checker_co.png"))
    print("lak a ocel %dx%d, tisk %dx%d, ke kazdemu _co _nohq _smdi _as"
          % (SHEET, SHEET, PRINT, PRINT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
