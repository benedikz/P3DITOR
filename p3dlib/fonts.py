"""Installed fonts for the livery editor: what is there, under which names, and
the bytes of one face for the browser's FontFace.

No fontTools here, so the few tables that matter are read directly: `name`
(typographic family / style, falling back to the legacy pair), `OS/2` (weight,
width, italic) and `fvar` (the axes of a variable font, so Bahnschrift shows
up as one family with a weight and a width slider instead of fifteen files).
A .ttc collection is split into a standalone sfnt on request, since a browser
FontFace takes one font, not a collection.
"""
import os
import struct
import threading

FONT_DIRS = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
EXTS = (".ttf", ".otf", ".ttc")
_LOCK = threading.Lock()
_CACHE = {"stamp": None, "fonts": None}


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def _fixed(b, o):
    return struct.unpack_from(">i", b, o)[0] / 65536.0


def _offsets(data):
    """offset tables of the fonts in a file (one for ttf/otf, n for a ttc)"""
    tag = data[:4]
    if tag == b"ttcf":
        n = _u32(data, 8)
        return [_u32(data, 12 + 4 * i) for i in range(n)]
    return [0]


def _tables(data, off):
    n = _u16(data, off + 4)
    out = {}
    for i in range(n):
        r = off + 12 + 16 * i
        tag = data[r:r + 4].decode("latin-1")
        out[tag] = (_u32(data, r + 4), _u32(data, r + 8), _u32(data, r + 12))   # checksum, offset, length
    return out


def _names(data, t):
    """name id -> string, Windows Unicode English preferred"""
    if "name" not in t:
        return {}
    _c, o, _l = t["name"]
    count, sto = _u16(data, o + 2), _u16(data, o + 4)
    best = {}
    for i in range(count):
        r = o + 6 + 12 * i
        pid, eid, lid, nid, ln, off = struct.unpack_from(">HHHHHH", data, r)
        raw = data[o + sto + off:o + sto + off + ln]
        if pid == 3 and eid in (0, 1, 10):
            s = raw.decode("utf-16-be", "replace")
            rank = 0 if lid == 0x409 else (1 if (lid & 0xff) == 0x09 else 2)
        elif pid == 1 and eid == 0:
            s = raw.decode("mac-roman", "replace")
            rank = 3
        elif pid == 0:
            s = raw.decode("utf-16-be", "replace")
            rank = 4
        else:
            continue
        if nid not in best or rank < best[nid][0]:
            best[nid] = (rank, s)
    return {k: v[1] for k, v in best.items()}


def _face(path, data, off, index):
    t = _tables(data, off)
    nm = _names(data, t)
    family = nm.get(16) or nm.get(1) or os.path.splitext(os.path.basename(path))[0]
    style = nm.get(17) or nm.get(2) or "Regular"
    weight, width, italic = 400, 5, "italic" in style.lower() or "oblique" in style.lower()
    if "OS/2" in t:
        _c, o, ln = t["OS/2"]
        if ln >= 64:
            weight, width = _u16(data, o + 4), _u16(data, o + 6)
            fs = _u16(data, o + 62)
            italic = bool(fs & 1) or bool(fs & 0x200) or italic
    axes = []
    if "fvar" in t:
        _c, o, _l = t["fvar"]
        ao, n, size = _u16(data, o + 4), _u16(data, o + 8), _u16(data, o + 10)
        for i in range(n):
            r = o + ao + i * size
            axes.append({"tag": data[r:r + 4].decode("latin-1"), "min": _fixed(data, r + 4),
                         "def": _fixed(data, r + 8), "max": _fixed(data, r + 12)})
    return {"family": family, "style": style, "full": nm.get(4) or family + " " + style,
            "file": path, "index": index, "weight": weight, "width": width, "italic": italic,
            "axes": axes}


def read_faces(path):
    with open(path, "rb") as f:
        data = f.read()
    out = []
    for i, off in enumerate(_offsets(data)):
        try:
            out.append(_face(path, data, off, i))
        except (struct.error, IndexError, UnicodeDecodeError):
            continue
    return out


def _scan():
    files = []
    for d in FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for n in os.listdir(d):
            if n.lower().endswith(EXTS):
                files.append(os.path.join(d, n))
    return files


def list_fonts():
    """families, each with its faces, sorted by name (cached until the font
    folders change)"""
    files = _scan()
    stamp = (len(files), max((os.path.getmtime(f) for f in files), default=0))
    with _LOCK:
        if _CACHE["stamp"] == stamp:
            return _CACHE["fonts"]
        fam = {}
        for f in files:
            try:
                faces = read_faces(f)
            except OSError:
                continue
            for fc in faces:
                fam.setdefault(fc["family"], []).append(fc)
        out = []
        for name in sorted(fam, key=str.lower):
            faces = sorted(fam[name], key=lambda fc: (fc["italic"], fc["width"], fc["weight"], fc["style"]))
            # one file can be listed twice (system + user folder); keep the first
            seen, uniq = set(), []
            for fc in faces:
                k = (fc["style"].lower(), fc["weight"], fc["italic"], fc["width"])
                if k in seen:
                    continue
                seen.add(k)
                uniq.append(fc)
            out.append({"family": name, "faces": uniq,
                        "variable": any(fc["axes"] for fc in uniq)})
        _CACHE.update(stamp=stamp, fonts=out)
        return out


def allowed(path):
    p = os.path.normcase(os.path.abspath(path))
    return p.lower().endswith(EXTS) and any(
        d and p.startswith(os.path.normcase(os.path.abspath(d)) + os.sep) for d in FONT_DIRS)


def font_bytes(path, index=0):
    """the face as a standalone sfnt: the file itself, or one font cut out of a
    .ttc with its own table directory"""
    if not allowed(path):
        raise ValueError("not a font in the font folders: %s" % path)
    with open(path, "rb") as f:
        data = f.read()
    offs = _offsets(data)
    if data[:4] != b"ttcf":
        return data
    off = offs[index]
    t = _tables(data, off)
    tags = sorted(t)
    n = len(tags)
    es = 1
    while es * 2 <= n:
        es *= 2
    sr = es * 16
    head = struct.pack(">IHHHH", _u32(data, off), n, sr, int.bit_length(es) - 1, n * 16 - sr)
    body, dirs = b"", b""
    pos = 12 + 16 * n
    for tag in tags:
        cs, o, ln = t[tag]
        blob = data[o:o + ln]
        dirs += struct.pack(">4sIII", tag.encode("latin-1"), cs, pos + len(body), ln)
        body += blob + b"\0" * ((4 - ln % 4) % 4)
    return head + dirs + body
