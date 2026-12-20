#!/usr/bin/env python3
"""Zvuky zamku trezoru DZP_Safe, ze dvou CC0 balicku z OpenGameArt.

    Click Clips            87 cvaknuti, odtud ctyri stupne, ktere hrajou porad dokola
    Mechanical Sounds      tezke kovove rany, odtud zalomeni a otevreni

Nic se nesyntetizuje: kazdy zvuk je vyrez ze skutecne nahravky, jen orezany
o ticho, srovnany v hlasitosti a opatreny kratkym doznenim, aby se dal hrat
kazdych par desetin sekundy a neskripal na zacatku.

Stupne, ktere hrac slysi pri otaceni ciselnikem:

    miss    nic, jen plech pod prsty         nejtissi, nejvyssi
    near    neco tam je                      tissi, stredni
    pin     valecek pod paklicem             tupe a hlasiteji
    seat    valecek zapadl                   ostre cvaknuti
    jam     zamek se zalomil                 kovova rana
    open    dvirka povolila                  tezky mechanismus

    py tools/make_safe_sounds.py <out_dir> [--demo]

S --demo navic ulozi dve ukazky: jak zni uspesne paceni a jak zalomeni.
Ukazka se sklada podle stejnych pravidel, jakymi se ridi server, vcetne sumu,
takze je slyset i to, jak zpetna vazba obcas zalze.
"""
from __future__ import annotations

import io
import os
import random
import sys
import urllib.request
import wave
import zipfile

import numpy as np

RATE = 44100
OGA = "https://opengameart.org/sites/default/files/"
PACKS = {"clicks": OGA + "Click_Clips.zip"}
LOOSE = {"clank1": OGA + "clank1.wav", "mechanical1": OGA + "mechanical1.wav"}

# zdroj, cilova hlasitost, pultonu nahoru nebo dolu
PARTS = {
    "miss": ("click84.wav", 0.10, 0),
    "near": ("click19.wav", 0.26, -2),
    "pin": ("click72.wav", 0.62, -3),
    "seat": ("click3.wav", 0.85, 0),
    "jam": ("clank1.wav", 0.95, -4),
    "open": ("mechanical1.wav", 0.80, -5),
}

READ_GAP = 0.15          # s mezi ctenimi, jak je bere server
NOTCHES = 100


def source_dir():
    """Adresar se stazenymi balicky; co chybi, dotahne."""
    root = os.path.join(os.environ.get("TEMP", "."), "dzp_safe_snd")
    os.makedirs(root, exist_ok=True)
    for name, url in PACKS.items():
        folder = os.path.join(root, name)
        if os.path.isdir(folder) and os.listdir(folder):
            continue
        os.makedirs(folder, exist_ok=True)
        print("stahuji", name)
        req = urllib.request.Request(url, headers={"User-Agent": "sound-tool"})
        with urllib.request.urlopen(req, timeout=180) as src:
            data = src.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(folder)
    for name, url in LOOSE.items():
        path = os.path.join(root, name + ".wav")
        if os.path.isfile(path):
            continue
        print("stahuji", name)
        req = urllib.request.Request(url, headers={"User-Agent": "sound-tool"})
        with urllib.request.urlopen(req, timeout=180) as src:
            io.open(path, "wb").write(src.read())
    return root


def find(root, name):
    """Soubor v balicku nebo vedle nej."""
    direct = os.path.join(root, name)
    if os.path.isfile(direct):
        return direct
    for folder, _dirs, files in os.walk(root):
        if name in files:
            return os.path.join(folder, name)
    raise SystemExit("chybi " + name)


def read(path):
    with wave.open(path) as w:
        rate, frames, chans, width = (w.getframerate(), w.getnframes(),
                                      w.getnchannels(), w.getsampwidth())
        raw = w.readframes(frames)
    if width != 2:
        raise SystemExit(path + ": ceka se 16 bitu")
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    if chans > 1:
        a = a.reshape(-1, chans).mean(axis=1)
    if rate != RATE:
        want = int(len(a) * RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, want), np.arange(len(a)), a)
    return a.astype(np.float32)


def write(path, a):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes())


def trim(a, floor=0.02):
    """Orez ticha na obou koncich, aby zvuk zacal v okamziku prehrani."""
    env = np.abs(a)
    live = np.where(env > env.max() * floor)[0]
    if len(live) == 0:
        return a
    return a[live[0]:live[-1] + 1]


def shift(a, semitones):
    """Posun vysky prevzorkovanim: tupejsi zvuk pusobi jako tezsi kov."""
    if semitones == 0:
        return a
    ratio = 2.0 ** (-semitones / 12.0)
    want = max(int(len(a) * ratio), 2)
    return np.interp(np.linspace(0, len(a) - 1, want), np.arange(len(a)), a).astype(np.float32)


def shape(a, peak):
    """Srovnani hlasitosti a kratke dozneni, aby konec necvakl."""
    a = trim(a)
    top = np.abs(a).max()
    if top > 0:
        a = a * (peak / top)
    fade = min(int(RATE * 0.012), len(a) // 3)
    if fade > 1:
        a[-fade:] = a[-fade:] * np.linspace(1, 0, fade)
        a[:2] = a[:2] * np.linspace(0, 1, 2)
    return a


def build(root):
    """Vsech sest kousku, hotovych k prehrani."""
    out = {}
    for name, (src, peak, semi) in PARTS.items():
        out[name] = shape(shift(read(find(root, src)), semi), peak)
    return out


def place(track, piece, at):
    """Primicha kousek na dane misto stopy."""
    start = int(at * RATE)
    end = min(start + len(piece), len(track))
    if end > start:
        track[start:end] = track[start:end] + piece[:end - start]


def feel(gap, window, noise, rng):
    """Co hrac slysi v dane vzdalenosti od valecku, i s tim, ze to obcas zalze."""
    grade = 0
    if gap <= window:
        grade = 2
    elif gap <= window * 3:
        grade = 1
    if rng.random() < noise:
        grade = grade + (1 if rng.random() < 0.5 else -1)
    return min(max(grade, 0), 2)


def hunt(rng, pins, window, noise, settle, jam_at_end):
    """Nasimuluje jedno paceni a vrati seznam (cas, kousek)."""
    events = []
    now = 0.5
    names = ("miss", "near", "pin")
    for index in range(pins):
        pin = rng.randrange(NOTCHES)
        at = (pin + rng.randrange(20, 46)) % NOTCHES     # zacina opodal
        held = 0.0
        while True:
            gap = min(abs(at - pin), NOTCHES - abs(at - pin))
            events.append((now, names[feel(gap, window, noise, rng)]))
            now = now + READ_GAP
            if gap <= window:
                held = held + READ_GAP
                if held >= settle:
                    events.append((now, "seat"))
                    now = now + 0.55
                    break
            else:
                held = 0.0
                at = (at + (1 if gap > window else 0) * (1 if ((pin - at) % NOTCHES) <
                                                         NOTCHES / 2 else -1)) % NOTCHES
        if jam_at_end and index == pins - 2:
            events.append((now, "jam"))
            return events
    events.append((now, "open"))
    return events


def demo(parts, out, name, seed, pins, window, noise, settle, jammed):
    rng = random.Random(seed)
    events = hunt(rng, pins, window, noise, settle, jammed)
    length = int((events[-1][0] + 1.5) * RATE)
    track = np.zeros(length, np.float32)
    for at, which in events:
        place(track, parts[which], at)
    write(os.path.join(out, name), track * 0.9)
    return events[-1][0]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else "."
    os.makedirs(out, exist_ok=True)
    root = source_dir()
    parts = build(root)
    for name, piece in parts.items():
        write(os.path.join(out, "safe_" + name + ".wav"), piece)
        print("  safe_%-5s %.3f s" % (name, len(piece) / RATE))
    if "--demo" in sys.argv:
        one = demo(parts, out, "demo_open.wav", 7, 3, 6, 0.15, 0.8, False)
        two = demo(parts, out, "demo_jam.wav", 11, 4, 4, 0.22, 1.1, True)
        print("ukazky: demo_open %.1f s, demo_jam %.1f s" % (one, two))
    return 0


if __name__ == "__main__":
    sys.exit(main())
