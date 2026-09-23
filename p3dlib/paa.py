"""PAA textures for the browser: convert through DayZ Tools' ImageToPAA
(it converts both ways), procedural '#(argb,8,8,3)color(r,g,b,a,TYPE)'
textures rendered as flat PNGs, and a disk cache keyed by path + mtime.

ImageToPAA chokes on non-ASCII paths (the user's home has one), so the
source is copied into the ASCII cache dir before converting.
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess

IMAGE_TO_PAA_CANDIDATES = [
    r"C:\Program Files (x86)\Steam\steamapps\common\DayZ Tools\Bin\ImageToPAA\ImageToPAA.exe",
    r"C:\Program Files\Steam\steamapps\common\DayZ Tools\Bin\ImageToPAA\ImageToPAA.exe",
    r"C:\Program Files (x86)\Steam\steamapps\common\Arma 3 Tools\ImageToPAA\ImageToPAA.exe",
]

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(os.path.dirname(HERE), ".cache", "tex")


def image_to_paa_exe():
    for c in IMAGE_TO_PAA_CANDIDATES:
        if os.path.isfile(c):
            return c
    return None


PREVIEW_EXT = (".png", ".jpg", ".jpeg")


def _ensure_cache():
    os.makedirs(CACHE_DIR, exist_ok=True)
    return CACHE_DIR


def sibling_preview(paa_path):
    """A ready-made image shipped beside the .paa, for machines with no DayZ
    Tools to convert with - a Mac, mainly. Looked for as <dir>/preview/<stem>
    or <dir>/<stem> with a .png/.jpg extension. The disk cache cannot stand in
    here: it is keyed by absolute path and mtime, so it never matches on
    another machine.
    """
    d, name = os.path.split(paa_path)
    stem = os.path.splitext(name)[0]
    for base in (os.path.join(d, "preview"), d):
        for ext in PREVIEW_EXT:
            p = os.path.join(base, stem + ext)
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                return p
    return None


def _key(path):
    try:
        st = os.stat(path)
        sig = "%s|%d|%d" % (os.path.normcase(os.path.abspath(path)), st.st_size, int(st.st_mtime))
    except OSError:
        sig = os.path.normcase(path)
    return hashlib.sha1(sig.encode("utf-8", "replace")).hexdigest()[:20]


def paa_to_png(paa_path):
    """Path of a PNG for the given .paa (cached). Raises on failure."""
    paa_path = os.path.abspath(paa_path)
    if not os.path.isfile(paa_path):
        raise FileNotFoundError(paa_path)
    cache = _ensure_cache()
    key = _key(paa_path)
    png = os.path.join(cache, key + ".png")
    if os.path.isfile(png) and os.path.getsize(png) > 0:
        return png
    exe = image_to_paa_exe()
    if exe is None:
        sib = sibling_preview(paa_path)
        if sib:
            return sib
        raise RuntimeError("ImageToPAA.exe not found (DayZ Tools), and no "
                           "preview image beside %s" % os.path.basename(paa_path))
    src = os.path.join(cache, key + ".paa")
    shutil.copyfile(paa_path, src)
    try:
        r = subprocess.run([exe, src, png], capture_output=True, text=True, timeout=120)
        if not os.path.isfile(png) or os.path.getsize(png) == 0:
            raise RuntimeError("ImageToPAA failed: %s %s" % (r.stdout[-400:], r.stderr[-400:]))
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    return png


def png_to_paa(png_path, paa_path):
    """PNG -> PAA through ImageToPAA (type from the _co/_ca/_nohq suffix)."""
    exe = image_to_paa_exe()
    if exe is None:
        raise RuntimeError("ImageToPAA.exe not found (DayZ Tools)")
    cache = _ensure_cache()
    key = _key(png_path)
    stem = os.path.splitext(os.path.basename(paa_path))[0]
    src = os.path.join(cache, key + "_" + re.sub(r"[^A-Za-z0-9_]", "_", stem) + ".png")
    dst = os.path.join(cache, key + "_" + re.sub(r"[^A-Za-z0-9_]", "_", stem) + ".paa")
    shutil.copyfile(png_path, src)
    r = subprocess.run([exe, src, dst], capture_output=True, text=True, timeout=300)
    if not os.path.isfile(dst):
        raise RuntimeError("ImageToPAA failed: %s %s" % (r.stdout[-400:], r.stderr[-400:]))
    shutil.copyfile(dst, paa_path)
    for p in (src, dst):
        try:
            os.remove(p)
        except OSError:
            pass
    return paa_path


_PROC = re.compile(r"^#\(\s*(\w+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*(\w+)\s*\((.*)\)\s*$", re.I)


def parse_procedural(tex):
    """'#(argb,8,8,3)color(0.5,0.5,1,1,NOHQ)' -> dict or None."""
    m = _PROC.match((tex or "").strip())
    if not m:
        return None
    fmt, w, h, mips, fn, args = m.groups()
    parts = [a.strip() for a in args.split(",")] if args.strip() else []
    return {"format": fmt.lower(), "w": int(w), "h": int(h), "fn": fn.lower(), "args": parts}


def procedural_png(tex):
    """Flat PNG for a procedural colour texture; None for fresnel & co."""
    p = parse_procedural(tex)
    if not p or p["fn"] != "color":
        return None
    vals = []
    for a in p["args"][:4]:
        try:
            vals.append(max(0.0, min(1.0, float(a))))
        except ValueError:
            vals.append(1.0)
    while len(vals) < 4:
        vals.append(1.0)
    r, g, b, a = [int(round(v * 255)) for v in vals]
    cache = _ensure_cache()
    png = os.path.join(cache, "color_%02x%02x%02x%02x.png" % (r, g, b, a))
    if not os.path.isfile(png):
        _write_flat_png(png, 8, 8, (r, g, b, a))
    return png


def _write_flat_png(path, w, h, rgba):
    import zlib
    row = b"\0" + bytes(rgba) * w
    raw = row * h

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(data)


def paa_info(paa_path):
    """Type tag and mip sizes from the PAA header (no decoding)."""
    with open(paa_path, "rb") as f:
        d = f.read(64)
    tag, = struct.unpack_from("<H", d, 0)
    kinds = {0xFF01: "DXT1", 0xFF02: "DXT2", 0xFF03: "DXT3", 0xFF04: "DXT4", 0xFF05: "DXT5",
             0x4444: "ARGB4444", 0x1555: "ARGB1555", 0x8080: "AI88", 0x8888: "ARGB8888", 0x8000: "GRAY"}
    return {"type": kinds.get(tag, "0x%04x" % tag)}
