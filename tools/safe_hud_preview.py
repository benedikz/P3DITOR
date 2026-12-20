#!/usr/bin/env python3
"""Nahled HUDu paceni trezoru, kresleny v barvach a rozmerech DAYZEROveho HUDu.

Neni to layout, jen obrazek ke schvaleni: stejna cerna 0.82, stejna zelena,
stejne klavesove cepicky a stejne 1080p pixely, jake pouziva tools/gui_lib.py.
Az bude podoba odsouhlasena, prepise se to na generator layoutu vedle
make_placing_hint.py.

    py tools/safe_hud_preview.py <out.png>
"""
from __future__ import annotations

import sys

from PIL import Image, ImageDraw, ImageFont

SCALE = 2                               # kresli se dvakrat vetsi, at je to videt
W, H = 430, 274                         # 1080p pixely stripu

BLACK = (0, 0, 0, 209)                  # 0.82
WHITE = (255, 255, 255, 255)
PAPER = (230, 230, 230, 255)
GREEN = (34, 197, 94, 255)
RED = (239, 68, 68, 255)
GREY = (92, 92, 92, 255)
DIM = (120, 120, 120, 255)
FACE = (92, 92, 92, 255)
EDGE = (52, 52, 52, 255)

SLOTS = 5                               # stredni trezor
TRIED = [([2, 1, 3, 1, 2], 2), ([3, 1, 2, 1, 2], 3)]
NOW = [3, 1, 2, 3, 2]
AT = 3                                  # slot, na kterem stoji kurzor
TRY, TRIES = 3, 3
NEED = 4                                # kolik slotu musi sedet


def font(size, bold=False):
    for name in (("arialbd.ttf", "arial.ttf") if bold else ("arial.ttf",)):
        try:
            return ImageFont.truetype(name, size * SCALE)
        except OSError:
            continue
    return ImageFont.load_default()


def px(v):
    return v * SCALE


def cap(d, x, y, label, width=None):
    """Klavesova cepicka: seda plocha nad tmavsi hranou, bily popisek."""
    f = font(11, True)
    pad = 7
    if width is None:
        width = max(d.textlength(label, font=f) / SCALE + pad * 2, 20)
    h = 22
    d.rounded_rectangle([px(x), px(y + 2), px(x + width), px(y + h)], px(4), fill=EDGE)
    d.rounded_rectangle([px(x), px(y), px(x + width), px(y + h - 3)], px(4), fill=FACE)
    d.text((px(x + width / 2), px(y + h / 2 - 2)), label, font=f, fill=WHITE, anchor="mm")
    return width


def row(d, x, y, keys, label):
    """Radek ovladani: cepicky vedle sebe, za nimi popisek."""
    at = x
    for k in keys:
        at = at + cap(d, at, y, k) + 4
    d.text((px(at + 4), px(y + 9)), label, font=font(12), fill=PAPER, anchor="lm")


def dial(d, x, y, value, live, size=34):
    """Jeden slot: ramecek s hodnotou, zvyrazneny kdyz na nem stoji kurzor."""
    edge = GREEN if live else GREY
    d.rounded_rectangle([px(x), px(y), px(x + size), px(y + size)], px(3), outline=edge,
                        width=px(2) if live else SCALE)
    d.text((px(x + size / 2), px(y + size / 2)), "I" * value, font=font(15, True),
           fill=WHITE if live else PAPER, anchor="mm")
    if live:
        d.polygon([(px(x + size / 2 - 5), px(y - 4)), (px(x + size / 2 + 5), px(y - 4)),
                   (px(x + size / 2), px(y - 11))], fill=GREEN)
        d.polygon([(px(x + size / 2 - 5), px(y + size + 4)), (px(x + size / 2 + 5), px(y + size + 4)),
                   (px(x + size / 2), px(y + size + 11))], fill=GREEN)


def past(d, x, y, guess, hit):
    """Radek jednoho odehraneho pokusu: co bylo zadano a kolik z toho sedelo."""
    f = font(12, True)
    for i, v in enumerate(guess):
        d.text((px(x + i * 22), px(y)), "I" * v, font=f, fill=DIM, anchor="mm")
    good = GREEN if hit >= len(guess) - 1 else PAPER
    d.text((px(x + SLOTS * 22 + 10), px(y)), "%d z %d" % (hit, len(guess)), font=font(12),
           fill=good, anchor="lm")


def draw():
    im = Image.new("RGBA", (px(W), px(H)), (26, 28, 26, 255))
    d = ImageDraw.Draw(im)
    panel = Image.new("RGBA", (px(W), px(H)), BLACK)
    im.alpha_composite(panel)

    d.rectangle([px(14), px(16), px(22), px(24)], fill=GREEN)
    d.text((px(32), px(20)), "TREZOR", font=font(15, True), fill=WHITE, anchor="lm")
    d.text((px(W - 14), px(20)), "POKUS %d/%d" % (TRY, TRIES), font=font(13), fill=PAPER, anchor="rm")
    d.text((px(32), px(38)), "sedět musí %d z %d" % (NEED, SLOTS), font=font(12), fill=DIM, anchor="lm")

    left = (W - (SLOTS * 34 + (SLOTS - 1) * 10)) / 2
    for i in range(SLOTS):
        dial(d, left + i * 44, 62, NOW[i], i == AT)

    d.line([px(14), px(120), px(W - 14), px(120)], fill=(255, 255, 255, 40), width=SCALE)

    d.text((px(14), px(134)), "CO UŽ JSI ZKUSIL", font=font(11, True), fill=DIM, anchor="lm")
    for i, (guess, hit) in enumerate(TRIED):
        past(d, 26, 156 + i * 20, guess, hit)

    d.line([px(14), px(198), px(W - 14), px(198)], fill=(255, 255, 255, 40), width=SCALE)

    row(d, 14, 210, ["A", "D"], "hodnota")
    row(d, 14, 238, ["W", "S"], "slot")
    row(d, 220, 210, ["F"], "zkusit")
    row(d, 220, 238, ["ESC"], "nechat být")
    return im


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "safe_hud.png"
    draw().save(out)
    print("nahled:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
