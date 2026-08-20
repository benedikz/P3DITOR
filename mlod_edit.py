# -*- coding: utf-8 -*-
r"""DayZ mini-CAD: MLOD p3d <-> samostatny HTML editor (WebGL) <-> zpet do hry.

Pouziti:
  py mlod_edit.py export <model.p3d> <textura.png> <out.html>
      - HTML editor s vlozenym meshem + texturou (material 0)
  py mlod_edit.py bake <original.p3d> <edited.json> <out.p3d>
      - nahradi visual LOD editovanym meshem (flat normaly, +interior shell,
        TAGG selekce per material), geometry LODy prevezme z originalu
  py mlod_edit.py bakenew <edited.json> <out.p3d> [hmotnost_kg]
      - novy model od nuly: geometry LOD = kolizni kvadr z bounding boxu,
        autocenter=0, Component01+#Mass#

Materialy: kazda faca nese index materialu {name, path}; bake zapise per-face
texturu (path) + rvmat (path s _co.paa -> .rvmat) a TAGG selekci se jmenem
materialu -> funguje s hiddenSelections v configu jako u vanilla DayZ.
Souradnice: DayZ levotocive vs WebGL pravotocive -> export flipuje X,
bake flipuje zpet (flag flipX v JSON).
"""
import base64, io, json, math, os, struct, sys

DEF_TEX = r"RevivalPlus\gear\cassette\data\cassette_player_co.paa"
ONE = bytes([1])


def rvmat_of(path):
    if path.lower().endswith('_co.paa'):
        return path[:-7] + '.rvmat'
    return path.rsplit('.', 1)[0] + '.rvmat'


def read_asciiz(d, i):
    j = d.index(b'\x00', i)
    return d[i:j].decode('ascii', 'replace'), j+1


def parse_lods(d):
    assert d[:4] == b'MLOD'
    nlods = struct.unpack_from('<i', d, 8)[0]
    i = 12
    lods = []
    for _ in range(nlods):
        start = i
        assert d[i:i+4] == b'P3DM'
        npts, nnorm, nfaces = struct.unpack_from('<iii', d, i+12)
        i += 28
        pts = []
        for _ in range(npts):
            x, y, z, _f = struct.unpack_from('<fffi', d, i)
            pts.append([x, y, z]); i += 16
        i += nnorm*12
        faces = []
        for _ in range(nfaces):
            nv = struct.unpack_from('<i', d, i)[0]; i += 4
            vs = []
            for s in range(4):
                pi, ni, u, v = struct.unpack_from('<iiff', d, i); i += 16
                if s < nv:
                    vs.append((pi, u, v))
            i += 4
            tx, i = read_asciiz(d, i)
            _m, i = read_asciiz(d, i)
            faces.append((vs, tx))
        assert d[i:i+4] == b'TAGG', d[i:i+8]
        i += 4
        while True:
            i += 1
            name, i = read_asciiz(d, i)
            ln = struct.unpack_from('<i', d, i)[0]; i += 4 + ln
            if name == '#EndOfFile#':
                break
        i += 4
        lods.append((start, i, npts, pts, faces))
    return lods


def strip_interior(faces):
    seen = set()
    out = []
    for f in faces:
        key = tuple(sorted(v[0] for v in f[0]))
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def cmd_export(p3d_path, tex_path, out_path):
    d = open(p3d_path, 'rb').read()
    lods = parse_lods(d)
    _s, _e, npts, pts, faces = lods[0]
    faces = strip_interior(faces)
    # materialy z unikatnich textur (poradi vyskytu)
    mats = []
    midx = {}
    tris = []
    for (vs, tx) in faces:
        if tx not in midx:
            midx[tx] = len(mats)
            mats.append({"name": "zbytek" if not mats else "sel%d" % len(mats), "path": tx or DEF_TEX})
        mi = midx[tx]
        tt = [vs] if len(vs) == 3 else [[vs[0], vs[1], vs[2]], [vs[0], vs[2], vs[3]]]
        for t in tt:
            tris.append({"v": [t[0][0], t[1][0], t[2][0]],
                         "uv": [[round(t[k][1], 5), round(t[k][2], 5)] for k in range(3)],
                         "m": mi})
    mesh = {
        "flipX": True,
        "pts": [[round(-p[0], 6), round(p[1], 6), round(p[2], 6)] for p in pts],
        "faces": tris,
        "materials": mats,
    }
    b64 = base64.b64encode(open(tex_path, 'rb').read()).decode('ascii')
    html = HTML.replace("__MESHJSON__", json.dumps(mesh, separators=(',', ':')))
    html = html.replace("__TEXB64__", b64)
    html = html.replace("__NAME__", os.path.basename(p3d_path))
    io.open(out_path, 'w', encoding='utf-8').write(html)
    print("export: %s (%d pts, %d tris, %d mat) -> %s (%d kB)"
          % (os.path.basename(p3d_path), len(pts), len(tris), len(mats), out_path, os.path.getsize(out_path)//1024))


def _load_mesh(json_path):
    mesh = json.load(io.open(json_path, encoding='utf-8'))
    pts = mesh["pts"]; tris = mesh["faces"]
    if mesh.get("flipX"):
        pts = [[-p[0], p[1], p[2]] for p in pts]
    mats = mesh.get("materials") or [{"name": "zbytek", "path": DEF_TEX}]
    return pts, tris, mats


def _write_visual(out, pts, tris, mats):
    """Visual LOD: flat normaly + interior shell + TAGG selekce per material."""
    norms = []
    faces = []
    for t in tris:
        a, b, c = (pts[t["v"][k]] for k in range(3))
        nx = (b[1]-a[1])*(c[2]-a[2]) - (b[2]-a[2])*(c[1]-a[1])
        ny = (b[2]-a[2])*(c[0]-a[0]) - (b[0]-a[0])*(c[2]-a[2])
        nz = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        l = math.sqrt(nx*nx+ny*ny+nz*nz) or 1.0
        ni = len(norms); norms.append((nx/l, ny/l, nz/l))
        faces.append((t["v"], [ni]*3, t["uv"], t.get("m", 0)))
    inner = []
    for (idx, nidx, uv, mi) in faces:
        ni = len(norms)
        n = norms[nidx[0]]
        norms.append((-n[0], -n[1], -n[2]))
        inner.append((list(reversed(idx)), [ni]*3, list(reversed(uv)), mi))
    allf = faces + inner
    out.write(b'P3DM'); out.write(struct.pack('<ii', 28, 256))
    out.write(struct.pack('<iii', len(pts), len(norms), len(allf)))
    out.write(struct.pack('<i', 0))
    for p in pts:
        out.write(struct.pack('<fffi', p[0], p[1], p[2], 0))
    for n in norms:
        out.write(struct.pack('<fff', n[0], n[1], n[2]))
    for (idx, nidx, uv, mi) in allf:
        out.write(struct.pack('<i', 3))
        for k in range(4):
            if k < 3:
                out.write(struct.pack('<iiff', idx[k], nidx[k], uv[k][0], uv[k][1]))
            else:
                out.write(struct.pack('<iiff', 0, 0, 0.0, 0.0))
        out.write(struct.pack('<i', 0))
        path = mats[mi]["path"] if mi < len(mats) else DEF_TEX
        out.write(path.encode('ascii', 'replace')+b'\x00')
        out.write(rvmat_of(path).encode('ascii', 'replace')+b'\x00')
    out.write(b'TAGG')
    for mi, mat in enumerate(mats):
        pflag = bytearray(len(pts))
        fflag = bytearray(len(allf))
        used = False
        for fi, (idx, _n, _u, fmi) in enumerate(allf):
            if fmi == mi:
                used = True
                fflag[fi] = 1
                for vi in idx:
                    pflag[vi] = 1
        if not used:
            continue
        out.write(ONE)
        out.write(mat["name"].encode('ascii', 'replace')+b'\x00')
        out.write(struct.pack('<i', len(pts)+len(allf)))
        out.write(bytes(pflag)); out.write(bytes(fflag))
    # autocenter=0 musi byt i na visual LODu, ne jen na geometry: model, ktery
    # nesedi na pocatku (napr. horni dil drticky modelovany v zavrene pozici),
    # by se jinak nechal pri zpracovani prostred a attachment by sedel jinde.
    out.write(ONE); out.write(b'#Property#\x00')
    out.write(struct.pack('<i', 128))
    out.write(b'autocenter'.ljust(64, b'\x00')); out.write(b'0'.ljust(64, b'\x00'))
    out.write(ONE); out.write(b'#EndOfFile#\x00'); out.write(struct.pack('<i', 0))
    out.write(struct.pack('<f', 1.0))


def cmd_bake(p3d_path, json_path, out_path):
    d = open(p3d_path, 'rb').read()
    lods = parse_lods(d)
    pts, tris, mats = _load_mesh(json_path)
    out = io.BytesIO()
    out.write(b'MLOD'); out.write(struct.pack('<i', 257)); out.write(struct.pack('<i', len(lods)))
    _write_visual(out, pts, tris, mats)
    for (s, e, _n, _p, _f) in lods[1:]:
        out.write(d[s:e])
    open(out_path, 'wb').write(out.getvalue())
    print("bake: %d pts, %d tris, %d mat -> %s (%d B)"
          % (len(pts), len(tris), len(mats), out_path, len(out.getvalue())))


def cmd_bakenew(json_path, out_path, mass=3.0):
    pts, tris, mats = _load_mesh(json_path)
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
    x0, x1, y0, y1, z0, z1 = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
    box = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1),
           (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    bq = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    out = io.BytesIO()
    out.write(b'MLOD'); out.write(struct.pack('<i', 257)); out.write(struct.pack('<i', 3))
    _write_visual(out, pts, tris, mats)
    def geo_lod(res, geom):
        out.write(b'P3DM'); out.write(struct.pack('<ii', 28, 256))
        out.write(struct.pack('<iii', 8, 6, 6))
        out.write(struct.pack('<i', 0))
        for (x, y, z) in box:
            out.write(struct.pack('<fffi', x, y, z, 0))
        nrm = [(0, -1, 0), (0, 1, 0), (0, 0, -1), (1, 0, 0), (0, 0, 1), (-1, 0, 0)]
        for n in nrm:
            out.write(struct.pack('<fff', *n))
        for qi, q in enumerate(bq):
            out.write(struct.pack('<i', 4))
            for k in range(4):
                out.write(struct.pack('<iiff', q[k], qi, 0.0, 0.0))
            out.write(struct.pack('<i', 0))
            out.write(b'\x00'); out.write(b'\x00')
        out.write(b'TAGG')
        if geom:
            out.write(ONE); out.write(b'#Property#\x00')
            out.write(struct.pack('<i', 128))
            out.write(b'autocenter'.ljust(64, b'\x00')); out.write(b'0'.ljust(64, b'\x00'))
            out.write(ONE); out.write(b'Component01\x00')
            out.write(struct.pack('<i', 14)); out.write(bytes([1])*14)
            out.write(ONE); out.write(b'#Mass#\x00')
            out.write(struct.pack('<i', 32))
            for _ in range(8):
                out.write(struct.pack('<f', mass/8.0))
        out.write(ONE); out.write(b'#EndOfFile#\x00'); out.write(struct.pack('<i', 0))
        out.write(struct.pack('<f', res))
    geo_lod(1.0e13, True)
    geo_lod(1.0e15, False)
    open(out_path, 'wb').write(out.getvalue())
    print("bakenew: %d pts, %d tris, %d mat, bbox %.3fx%.3fx%.3f -> %s"
          % (len(pts), len(tris), len(mats), x1-x0, y1-y0, z1-z0, out_path))


HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>DayZ CAD - __NAME__</title>
<style>
 @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Roboto+Mono:wght@400;500&display=swap');
 :root{
  --bg:#0b0b0c; --panel:#131315; --panel2:#1b1b1e; --border:#28282c; --border2:#3d3d44;
  --text:#ececec; --mut:#84848c; --inv:#ffffff;
 }
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--text);
  font:13px/1.5 'Inter',system-ui,sans-serif;overflow:hidden;user-select:none}
 #gl{position:absolute;left:0;top:0;touch-action:none}
 #ui{position:absolute;right:14px;top:14px;width:340px;background:var(--panel);
  border:1px solid var(--border);z-index:2;max-height:calc(100vh - 28px);overflow-y:auto;
  animation:slideL .35s cubic-bezier(.2,.8,.2,1)}
 #ui::-webkit-scrollbar{width:8px}
 #ui::-webkit-scrollbar-thumb{background:var(--border2)}
 #ui::-webkit-scrollbar-track{background:transparent}
 @keyframes slideL{from{opacity:0;transform:translateX(14px)}to{opacity:1;transform:none}}
 @keyframes slideU{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
 .sec{padding:12px 14px;border-bottom:1px solid var(--border)}
 .sec:last-child{border-bottom:none}
 .lbl{font:500 10px/1 'Roboto Mono',monospace;text-transform:uppercase;letter-spacing:1.4px;
  color:var(--mut);margin:0 0 8px}
 .lbl:not(:first-child){margin-top:12px}
 button{background:transparent;color:var(--text);border:1px solid var(--border2);
  margin:2px 2px 2px 0;padding:7px 10px;cursor:pointer;font:500 12.5px 'Inter',sans-serif;
  transition:background .16s,border-color .16s,color .16s,transform .06s}
 button:hover{background:var(--panel2);border-color:#55555e}
 button:active{transform:translateY(1px)}
 button.on{background:var(--inv);color:#000;border-color:var(--inv);font-weight:600}
 button.primary{background:var(--inv);color:#000;border-color:var(--inv);font-weight:600}
 button.primary:hover{background:#d8d8d8}
 button.danger:hover{border-color:#7a3030;color:#ff7b6e}
 .tools{display:grid;grid-template-columns:1fr 1fr;gap:4px}
 .tools button{width:100%;text-align:left;white-space:nowrap}
 input[type=range]{width:100%;accent-color:#fff;height:20px;background:transparent}
 select{width:100%;background:var(--panel2);color:var(--text);border:1px solid var(--border2);
  padding:6px 8px;font:12.5px 'Inter',sans-serif;outline:none}
 .val{font:500 11px 'Roboto Mono',monospace;color:var(--text)}
 #stat{position:absolute;left:14px;top:14px;background:var(--panel);border:1px solid var(--border);
  padding:7px 14px;z-index:2;font:500 11.5px 'Roboto Mono',monospace;letter-spacing:.3px;
  animation:slideU .35s cubic-bezier(.2,.8,.2,1)}
 #texwrap{position:absolute;left:14px;bottom:14px;background:var(--panel);
  border:1px solid var(--border);padding:0;z-index:2;
  animation:slideU .4s cubic-bezier(.2,.8,.2,1)}
 #texhead{font:500 10px 'Roboto Mono',monospace;text-transform:uppercase;letter-spacing:1.4px;
  color:var(--mut);padding:9px 12px;border-bottom:1px solid var(--border)}
 #texbody{padding:10px 12px 12px}
 #texcv{border:1px solid var(--border2);cursor:crosshair;display:block;background:#0a0a0b}
 /* zasouvaci panely: jazycek visi na vnitrni strane panelu, takze kdyz panel
    odjede za okraj, jazycek zustane presne na hrane obrazovky */
 #ui,#texwrap{transition:transform .28s cubic-bezier(.2,.8,.2,1)}
 #ui.off{transform:translateX(calc(100% + 14px))}
 #texwrap.off{transform:translateX(calc(-100% - 14px))}

 /* ── dialogy ve stylu dayzero-portal ─────────────────────────
    Overlay rgba(0,0,0,.75), sklenene telo, bile primarni tlacitko.
    Nahrazuje alert/confirm/prompt prohlizece - ty blokuji a vypadaji
    jako cizi prvek uprostred vlastniho UI. */
 #dlg{position:fixed;inset:0;z-index:1000;display:flex;align-items:center;
  justify-content:center;background:rgba(0,0,0,0);pointer-events:none;
  transition:background .3s ease}
 #dlg.on{background:rgba(0,0,0,.75);pointer-events:auto}
 #dlgBox{width:440px;max-width:92vw;background:rgba(20,20,20,.85);
  backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);
  border:1px solid rgba(255,255,255,.1);border-radius:14px;
  box-shadow:0 16px 48px rgba(0,0,0,.5);padding:20px 22px 16px;
  opacity:0;transform:translateY(18px) scale(.97);
  transition:opacity .3s ease,transform .3s cubic-bezier(.16,1,.3,1)}
 #dlg.on #dlgBox{opacity:1;transform:none}
 #dlgTitle{font:600 .74rem 'Inter',sans-serif;letter-spacing:.06em;
  text-transform:uppercase;color:var(--mut);margin-bottom:10px}
 #dlgMsg{font:13px/1.6 'Inter',sans-serif;color:var(--text);white-space:pre-line}
 #dlgIn{width:100%;margin-top:12px;background:rgba(255,255,255,.07);
  border:1px solid rgba(255,255,255,.1);border-radius:10px;color:#fff;
  font:13px 'Inter',sans-serif;padding:10px 12px}
 #dlgIn:focus{outline:none;border-color:rgba(255,255,255,.2);
  background:rgba(255,255,255,.1)}
 #dlgBtns{display:flex;gap:8px;justify-content:flex-end;margin-top:16px}
 #dlgBtns button{height:32px;border:none;border-radius:8px;padding:0 14px;
  font:600 .76rem 'Inter',sans-serif;cursor:pointer}
 #dlgNo{background:rgba(255,255,255,.09);color:var(--text)}
 #dlgNo:hover{background:rgba(255,255,255,.14)}
 #dlgYes{background:#fff;color:#000}
 #dlgYes:hover{background:#e6e6e6}


 /* ── ostruvek se soubory ─────────────────────────────────────
    Souborove operace patri nad scenu, ne do bocniho panelu vedle
    modelovacich nastroju. Plovouci pilulka nahore uprostred, inline. */
 #island{position:fixed;top:14px;left:50%;transform:translateX(-50%);z-index:5;
  display:flex;align-items:center;gap:5px;padding:6px;
  background:rgba(20,20,20,.85);backdrop-filter:blur(20px);
  -webkit-backdrop-filter:blur(20px);border:1px solid rgba(255,255,255,.1);
  border-radius:16px;box-shadow:0 12px 36px rgba(0,0,0,.5)}
 #island button{height:30px;margin:0;width:auto;border:none;border-radius:10px;
  padding:0 11px;background:rgba(255,255,255,.07);color:var(--text);
  font:600 .74rem 'Inter',sans-serif;display:inline-flex;align-items:center;
  gap:6px;white-space:nowrap;cursor:pointer}
 #island button:hover{background:rgba(255,255,255,.14)}
 #island button.primary{background:#fff;color:#000}
 #island button.primary:hover{background:#e6e6e6}
 #island button svg{margin:0}
 #island .isep{width:1px;height:18px;background:rgba(255,255,255,.12);margin:0 3px}
 @media (max-width:900px){#island button span{display:none}
  #island button{padding:0 9px}}
 /* ── skladaci skupiny ────────────────────────────────────────
    Panel mel osm sekci porad rozbalenych naraz. Ted je videt jen Nastroje
    a parametry aktivniho nastroje; ostatni se otevrou kliknutim a stav si
    editor pamatuje. */
 .ghead{display:flex;align-items:center;gap:7px;cursor:pointer;
  font:600 .72rem 'Inter',sans-serif;letter-spacing:.07em;text-transform:uppercase;
  color:var(--mut);user-select:none}
 .ghead:hover{color:var(--text)}
 .ghead svg{width:11px;height:11px;flex:none;margin:0;
  transition:transform .22s ease;transform:rotate(-90deg)}
 .grp.open>.ghead svg{transform:none}
 .grp.open>.ghead{color:var(--text)}
 .gbody{display:none;margin-top:9px}
 .grp.open>.gbody{display:block}
 .sub{font:500 10px 'Roboto Mono',monospace;color:var(--mut);
  text-transform:uppercase;letter-spacing:.5px;margin:11px 0 5px}
 .gbody>.sub:first-child{margin-top:0}
 /* jazycky jsou fixed a ne uvnitr panelu: #ui ma overflow-y:auto, uvnitr by
    jazycek scroloval s obsahem. Polohu jim dava placeTabs() z geometrie panelu. */
 .tab{position:fixed;width:27px;height:54px;background:#000;
  border:1px solid var(--border);cursor:pointer;z-index:4;
  display:flex;align-items:center;justify-content:center;color:#fff;
  transition:left .28s cubic-bezier(.2,.8,.2,1),right .28s cubic-bezier(.2,.8,.2,1)}
 .tab:hover{background:#17171a}
 .tab svg{width:15px;height:15px;transition:transform .28s cubic-bezier(.2,.8,.2,1)}
 #uiTab{border-radius:8px 0 0 8px;border-right:none}
 #texTab{border-radius:0 8px 8px 0;border-left:none}
 /* chevron miri ven (od stredu) = zasunout; po zasunuti se otoci dovnitr */
 .tab.flip svg{transform:scaleX(-1)}
 .hint{font:11px 'Inter',sans-serif;color:var(--mut);margin-top:8px}
 .hint b{color:var(--text);font-weight:600}
 kbd{font:500 10px 'Roboto Mono',monospace;background:var(--panel2);border:1px solid var(--border2);
  padding:1px 5px;color:var(--text)}
 button svg{width:13px;height:13px;vertical-align:-2px;margin-right:6px}
 .dgrid{display:grid;grid-template-columns:auto 1fr auto 1fr;gap:5px 8px;align-items:center;margin:4px 0}
 .dgrid label{font:500 10px 'Roboto Mono',monospace;color:var(--mut);text-transform:uppercase;
  letter-spacing:.5px;white-space:nowrap}
 input[type=number]{width:100%;background:var(--panel2);color:var(--text);
  border:1px solid var(--border2);padding:5px 7px;font:500 12px 'Roboto Mono',monospace;outline:none}
 input[type=number]:focus{border-color:#6a6a74}
</style></head><body>
<canvas id="gl"></canvas>
<div id="dlg"><div id="dlgBox">
 <div id="dlgTitle">P3DITOR</div>
 <div id="dlgMsg"></div>
 <input id="dlgIn" style="display:none">
 <div id="dlgBtns"><button id="dlgNo">Zrušit</button><button id="dlgYes">OK</button></div>
</div></div>
<div id="stat"></div>
<div id="island">
 <button id="load"><span>Otevřít</span></button>
 <button id="imp3d"><span>Přidat .p3d</span></button>
 <button id="embed"><span>Vložený</span></button>
 <div class="isep"></div>
 <button id="save" class="primary"><span>Uložit</span></button>
 <button id="saveAs"><span>Uložit jako</span></button>
</div>

<div id="uiTab" class="tab" title="Schovat panel"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg></div>
<div id="texTab" class="tab" title="Schovat atlas"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></div>
<div id="ui">
 <div class="sec">
  <div class="lbl">Nástroje</div>
  <div class="tools">
   <button id="tGrab" class="on">Táhnout</button><button id="tPull">Vytáhnout</button>
   <button id="tPush">Zatlačit</button><button id="tSmooth">Uhladit</button>
   <button id="tSel">Vybrat</button><button id="tTex">Textura</button>
   <button id="tImp">Vtisk</button><button id="tCut">Řez</button>
  </div>
 </div>
 <div class="sec" id="brushCtl">
  <div class="lbl">Štětec &middot; poloměr <span class="val" id="radV">25</span> mm
   &middot; síla <span class="val" id="strV">50</span> %</div>
  <input type="range" id="rad" min="4" max="80" value="25">
  <input type="range" id="str" min="5" max="100" value="50">
  <div class="lbl">Směr tažení</div>
  <select id="axis">
   <option value="view" selected>Volně (podle pohledu)</option>
   <option value="n">Podél povrchu (normála)</option>
   <option value="x">Jen osa X</option><option value="y">Jen osa Y</option><option value="z">Jen osa Z</option>
  </select>
 </div>
 <div class="sec" id="selCtl" style="display:none">
  <div class="lbl">Vybrat &middot; co označovat</div>
  <button id="selMA" class="on">Vše</button><button id="selMF">Jen plochy</button><button id="selME">Jen hrany</button><button id="selMO">Celý objekt</button>
  <div class="lbl">Celý objekt &middot; slepí kusy do
   <select id="objEps" style="width:64px;display:inline-block;padding:2px 4px">
    <option value="0.0005">0.5 mm</option><option value="0.001" selected>1 mm</option>
    <option value="0.002">2 mm</option><option value="0.004">4 mm</option></select>
   </div>
  <button id="selAll">Vybrat vše</button>
 </div>
 <div class="sec" id="impCtl" style="display:none">
  <div class="lbl">Vtisk &middot; režim &middot; <kbd>RMB</kbd> táhni na ploše = otočit tvar</div>
  <select id="impOp">
   <option value="sub" selected>Odečíst (vtisk)</option><option value="uni">Sloučit (přilepit)</option>
  </select>
  <div class="lbl">Vtisk &middot; tvar</div>
  <select id="impShape">
   <option value="sphere" selected>Koule</option><option value="cyl">Válec</option><option value="box">Kvádr</option>
   <option value="dia">Kosočtverec (hranol)</option>
  </select>
  <div class="lbl">Šířka <span class="val" id="impWV">20</span> &middot;
   výška <span class="val" id="impHV">20</span> &middot;
   hloubka <span class="val" id="impDV">8</span> mm</div>
  <input type="range" id="impW" min="1" max="120" value="20">
  <input type="range" id="impH" min="1" max="120" value="20">
  <input type="range" id="impD" min="1" max="120" value="8">
  <div class="lbl">Detail (polygonů) <span class="val" id="impNV">24</span></div>
  <input type="range" id="impN" min="8" max="48" step="4" value="24">
 </div>
 <div class="sec" id="cutCtl" style="display:none">
  <div class="lbl">Řez &middot; klikej body obrysu na plochu</div>
  <div class="lbl">Hloubka / výška <span class="val" id="cutDpV">6</span> mm</div>
  <input type="range" id="cutDp" min="1" max="60" value="6">
  <button id="cutOut">Vytlačit ven</button>
  <button id="cutIn">Vytlačit dovnitř</button>
  <button id="cutCancel" class="danger">Zrušit</button>
 </div>
 <div class="sec" id="dimCtl" style="display:none">
  <div class="lbl">Rozměry výběru (<kbd>U</kbd>) &middot;
   <select id="unit" style="width:auto;display:inline-block;padding:2px 6px">
    <option value="1" selected>mm</option><option value="10">cm</option><option value="1000">m</option>
   </select></div>
  <div class="dgrid">
   <label>Šířka X</label><input type="number" id="dimX" step="any">
   <label>Výška Y</label><input type="number" id="dimY" step="any">
   <label>Hloubka Z</label><input type="number" id="dimZ" step="any">
   <label>Střed X</label><input type="number" id="posX" step="any">
   <label>Střed Y</label><input type="number" id="posY" step="any">
   <label>Střed Z</label><input type="number" id="posZ" step="any">
  </div>
  <div class="lbl">Rotace &middot; <span class="val" id="rotV">15</span>&deg;</div>
  <input type="range" id="rotA" min="1" max="180" value="15">
  <button id="rotX">Otočit X</button><button id="rotY">Otočit Y</button><button id="rotZ">Otočit Z</button>
 </div>
 <div class="sec grp" id="gShapes">
  <div class="ghead"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>Přidat tvar</div>
  <div class="gbody">
  <div class="tools" style="grid-template-columns:1fr 1fr 1fr">
   <button id="pBox">Kvádr</button><button id="pCyl">Válec</button><button id="pSph">Koule</button>
   <button id="pPl">Deska</button><button id="pCone">Kužel</button><button id="pPyr">Jehlan</button>
   <button id="pWedge">Klín</button><button id="pTube">Trubka</button><button id="pHex">Šestihran</button>
  </div>
  <button id="pNew" class="danger" style="margin-top:6px">Nový prázdný</button>
  </div></div>
 <div class="sec grp" id="gEdit">
  <div class="ghead"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>Úpravy výběru</div>
  <div class="gbody">
  <div class="sub">Síť</div>
  <button id="meshUp">Zjemnit</button><button id="meshDn">Zjednodušit</button>
  <button id="meshExt">Extrude</button>
  <button id="meshIn">Ke středu</button><button id="meshOut">Od středu</button>
  <button id="meshJoin">Sloučit výběr (CSG)</button>
  <div class="sub">Hrana &middot; šířka
   <input type="number" id="bevW" value="2" min="0.1" step="0.5" style="width:56px;display:inline-block;padding:2px 6px"> mm
   &middot; segmenty
   <input type="number" id="bevS" value="3" min="1" max="12" step="1" style="width:44px;display:inline-block;padding:2px 6px"></div>
  <button id="meshBev">Zkosit / Zaoblit hranu</button>
  <div class="sub">Zrcadlení &middot; osa
   <select id="mirAx" style="width:48px;display:inline-block;padding:2px 4px">
    <option value="0">X</option><option value="1">Y</option><option value="2">Z</option></select>
   &middot; rovina
   <select id="mirAt" style="width:104px;display:inline-block;padding:2px 4px">
    <option value="mc">střed modelu</option><option value="c">střed výběru</option>
    <option value="mn">min výběru</option><option value="mx">max výběru</option>
    <option value="0">nula</option></select></div>
  <button id="meshMir">Zrcadlit výběr</button>
  <button id="meshOrig">Výběr na (0,0,0)</button>
  <div class="lbl"><label><input type="checkbox" id="mirLive"> symetrie při sochání</label>
   &middot; bez výběru bere střed modelu</div>
  <div class="sub">Odebrat</div>
  <button id="meshDel" class="danger">Smazat výběr</button>
  </div></div>
 <div class="sec grp" id="gMat">
  <div class="ghead"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>Materiály &middot; DayZ selekce</div>
  <div class="gbody">
  <select id="matSel"></select>
  <div style="margin-top:6px">
   <button id="matAdd">Nový</button>
   <button id="matImg">Obrázek</button>
   <button id="matAssign">Přiřadit výběru</button>
   <button id="matDel" class="danger">Smazat</button>
  </div>
  <input type="file" id="fileTex" accept="image/*" style="display:none">
  </div></div>

 <div class="sec grp" id="gView">
  <div class="ghead"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>Zobrazení a historie</div>
  <div class="gbody">
  <button id="undo">Zpět</button>
  <button id="wire">Drátovka</button>
  <button id="orbitBtn">Orbit</button>
  <button id="grid" class="on">Mřížka</button>
  <div class="sub">Snap ke mřížce</div>
  <select id="snapSel">
   <option value="0" selected>Vypnuto</option>
   <option value="0.001">1 mm</option><option value="0.005">5 mm</option>
   <option value="0.01">10 mm</option><option value="0.05">50 mm</option>
  </select>
  </div></div>
 <div class="sec grp" id="gHelp">
  <div class="ghead"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>Nápověda</div>
  <div class="gbody">
  <div class="hint" style="margin-top:0">
   <kbd>RMB</kbd>/2 prsty rotace &middot; <kbd>Shift+RMB</kbd> posun &middot; pinch/kolečko zoom &middot;
   <kbd>WSAD/QE</kbd> let &middot; <kbd>Ctrl+Z</kbd> zpět &middot; <kbd>Del</kbd> smazat<br>
   <b>Vybrat</b>: najeď na hranu (zvýrazní se) a klikni; klik na plochu = rovina;
   dvojklik = celý kus; <kbd>Alt</kbd>+klik = oblý povrch (plášť válce).
   Kliknutá hrana jde <b>Zkosit / Zaoblit</b> (Úpravy výběru).
    <b>Celý objekt</b> slepuje kusy podle vzdálenosti vrcholů &mdash; kolik toho klik
    vzal, ukazuje počet facet ve stavovém řádku vlevo nahoře.
   Šipky gizma = posun, <kbd>Shift</kbd>+šipka = škálování v ose,
   žlutý střed = ke středu / od středu. Klávesové šipky = mm posuny.<br>
   Uložený <b>.json</b> mi předej &mdash; zapeču do hry (bake / bakenew).
  </div>
  </div></div>
 <input type="file" id="fileModel" accept=".json,application/json" style="display:none">
 <input type="file" id="fileP3d" accept=".p3d,image/*" multiple style="display:none">
</div>
<div id="texwrap">
 <div id="texhead">Atlas textury</div>
 <div id="texbody">
  <canvas id="texcv" width="420" height="420"></canvas>
  <div style="margin-top:8px">
   <button id="texAddM" class="on">Přidat px</button>
   <button id="texSubM">Odebrat px</button>
   <button id="texClr">Vyčistit</button>
   <button id="texBig">Větší</button>
  </div>
  <div>
   <button id="texApply" class="primary">Použít na výběr</button>
   <button id="texRot">90&deg;</button>
   <button id="texMir">Zrcadlit</button>
  </div>
  <div class="lbl" style="margin-top:10px">UV dump &middot; list
   <select id="uvSize" style="width:74px;display:inline-block;padding:2px 4px">
    <option>512</option><option selected>1024</option><option>2048</option>
    <option>4096</option></select>
   &middot; gutter
   <select id="uvPad" style="width:56px;display:inline-block;padding:2px 4px">
    <option>2</option><option>4</option><option selected>8</option>
    <option>16</option></select> px
   &middot; úhel
   <select id="uvAng" style="width:60px;display:inline-block;padding:2px 4px">
    <option>25</option><option selected>40</option><option>55</option>
    <option>70</option></select>&deg;</div>
  <button id="uvDump">Rozbalit a stáhnout UV</button>
  <div class="hint" style="max-width:420px">
   Kolečko zoom &middot; <kbd>RMB</kbd> posun &middot; <kbd>LMB</kbd> maluje výběr (zelený)
   &middot; výřez = obálka výběru
  </div>
 </div>
</div>
<script>
const MESH=__MESHJSON__;
const MESH_NAME="__NAME__";
// Start je prazdna plocha - materialy a textura se nactou, mesh ne. Vlozeny
// model je porad tady, jen se na nej musi kliknout ("Vložený model").
let pts=[], faces=[];
let materials=(MESH.materials||[{name:'zbytek',path:''}]).map(m=>({name:m.name,path:m.path,img:null,tex:null}));
let activeMat=0;
let tool='grab', radius=0.025, strength=0.5;
let undoStack=[];
let selF=new Set(), selV=new Set();
let giz=null;
let hoverEdge=null;  // {verts,pairs} pod kurzorem v rezimu Vybrat
let sketch=null;   // {o,n,e1,e2,p2:[[a,b]...]}
const cv=document.getElementById('gl'), gl=cv.getContext('webgl',{antialias:true});
let cam={yaw:0.6,pitch:0.35,dist:0.65,cx:0,cy:0.05,cz:0};
let wire=false, hover=null, stroke=null, lastName=null;

function snap(){undoStack.push(JSON.stringify({p:pts,f:faces}));if(undoStack.length>40)undoStack.shift();}
function undo(){if(!undoStack.length)return;const s=JSON.parse(undoStack.pop());
 pts=s.p;faces=s.f;selF.clear();selV.clear();selEdge=null;buildAdj();rebuild();drawTex();}

function cross(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];}
function norm3(v){const l=Math.hypot(v[0],v[1],v[2])||1;return [v[0]/l,v[1]/l,v[2]/l];}
function sub3(a,b){return [a[0]-b[0],a[1]-b[1],a[2]-b[2]];}
function dot3(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}

function persp(fov,asp,n,f){const t=1/Math.tan(fov/2);
 return [t/asp,0,0,0, 0,t,0,0, 0,0,(f+n)/(n-f),-1, 0,0,2*f*n/(n-f),0];}
function mul(a,b){const o=new Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++){let s=0;
 for(let k=0;k<4;k++)s+=a[k*4+j]*b[i*4+k];o[i*4+j]=s;}return o;}
function viewMat(){const cy=Math.cos(cam.yaw),sy=Math.sin(cam.yaw),cp=Math.cos(cam.pitch),sp=Math.sin(cam.pitch);
 const ex=cam.cx+cam.dist*cp*sy, ey=cam.cy+cam.dist*sp, ez=cam.cz+cam.dist*cp*cy;
 const f=norm3([cam.cx-ex,cam.cy-ey,cam.cz-ez]), up=[0,1,0];
 const s=norm3(cross(f,up)), u=cross(s,f);
 return {m:[s[0],u[0],-f[0],0, s[1],u[1],-f[1],0, s[2],u[2],-f[2],0,
   -(s[0]*ex+s[1]*ey+s[2]*ez), -(u[0]*ex+u[1]*ey+u[2]*ez), (f[0]*ex+f[1]*ey+f[2]*ez),1],
   eye:[ex,ey,ez], fwd:f, right:s, up:u};}

function sh(type,src){const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
 if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw gl.getShaderInfoLog(s);return s;}
const prog=gl.createProgram();
gl.attachShader(prog,sh(gl.VERTEX_SHADER,`attribute vec3 p;attribute vec2 t;attribute vec3 n;
 uniform mat4 mvp;varying vec2 vt;varying vec3 vn;
 void main(){gl_Position=mvp*vec4(p,1.);vt=t;vn=n;gl_PointSize=8.0;}`));
gl.attachShader(prog,sh(gl.FRAGMENT_SHADER,`precision mediump float;varying vec2 vt;varying vec3 vn;
 uniform sampler2D tex;uniform int mode;
 void main(){
  if(mode==1){gl_FragColor=vec4(0.1,0.9,1.0,1.0);return;}
  if(mode==2){gl_FragColor=vec4(1.0,0.55,0.1,1.0);return;}
  if(mode==3){gl_FragColor=vec4(1.0,0.45,0.15,0.35);return;}
  if(mode==4){gl_FragColor=vec4(0.95,0.2,0.2,0.45);return;}
  if(mode==5){gl_FragColor=vec4(0.2,0.9,0.25,0.45);return;}
  if(mode==6){gl_FragColor=vec4(0.25,0.45,1.0,0.45);return;}
  if(mode==8){gl_FragColor=vec4(0.95,0.85,0.2,0.55);return;}
  if(mode==9){gl_FragColor=vec4(0.36,0.36,0.42,0.22);return;}
  if(mode==10){gl_FragColor=vec4(0.5,0.5,0.58,0.4);return;}
  if(mode==11){gl_FragColor=vec4(0.72,0.72,0.8,0.6);return;}
  vec3 L=normalize(vec3(0.5,0.75,0.45));
  float lam=max(0.35,abs(dot(normalize(vn),L)));
  if(mode==7){gl_FragColor=vec4(vec3(0.55,0.58,0.62)*lam,1.0);return;}
  gl_FragColor=vec4(texture2D(tex,vt).rgb*lam,1.0);}`));
gl.linkProgram(prog);gl.useProgram(prog);
const loc={p:gl.getAttribLocation(prog,'p'),t:gl.getAttribLocation(prog,'t'),
 n:gl.getAttribLocation(prog,'n'),
 mvp:gl.getUniformLocation(prog,'mvp'),mode:gl.getUniformLocation(prog,'mode')};
const bufT=gl.createBuffer(), bufL=gl.createBuffer(), bufB=gl.createBuffer(),
      bufS=gl.createBuffer(), bufG=gl.createBuffer(), bufGrid=gl.createBuffer();
let nTri=0,nLine=0,nSel=0,matRanges=[];
let gridOn=true,gridRanges=null;
function buildGrid(){
 const E=0.6,minor=[],major=[],axes=[];
 for(let i=-60;i<=60;i++){
  const t=i*0.01;
  const dst=(i===0)?axes:(i%5===0?major:minor);
  dst.push(t,0,-E, t,0,E,  -E,0,t, E,0,t);}
 const all=new Float32Array([...minor,...major,...axes]);
 gl.bindBuffer(gl.ARRAY_BUFFER,bufGrid);gl.bufferData(gl.ARRAY_BUFFER,all,gl.STATIC_DRAW);
 gridRanges={minor:[0,minor.length/3],major:[minor.length/3,major.length/3],
             axes:[(minor.length+major.length)/3,axes.length/3]};}
buildGrid();

function makeGLTex(image){const tx=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,tx);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
 // WebGL1 zvlada REPEAT jen na mocninach dvou, na cemkoli jinem vrati cernou.
 // Atlas 1254x1254 se takhle kreslil uplne cerny, kazetak 1024 fungoval.
 const pot=x=>x>0&&(x&(x-1))===0;
 const w=image.naturalWidth||image.width, h=image.naturalHeight||image.height;
 const wrap=(pot(w)&&pot(h))?gl.REPEAT:gl.CLAMP_TO_EDGE;
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,wrap);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,wrap);return tx;}
function loadMatImage(mi,src){const im=new Image();
 im.onload=function(){materials[mi].img=im;materials[mi].tex=makeGLTex(im);
  if(mi===activeMat){fitTex();drawTex();}render();};
 im.src=src;}
const EMBED_TEX="data:image/png;base64,__TEXB64__";
let sceneName=null;   // jmeno toho, co je vazne ve scene (ne vlozeneho modelu)

function faceNormal(f){const a=pts[f.v[0]],b=pts[f.v[1]],c=pts[f.v[2]];
 return norm3(cross(sub3(b,a),sub3(c,a)));}
function vertexNormals(){
 const vn=pts.map(()=>[0,0,0]);
 for(const f of faces){const n=faceNormal(f);
  for(const vi of f.v){vn[vi][0]+=n[0];vn[vi][1]+=n[1];vn[vi][2]+=n[2];}}
 return vn.map(norm3);}
let adj=null;
function buildAdj(){adj=pts.map(()=>new Set());
 for(const f of faces)for(let k=0;k<3;k++){
  adj[f.v[k]].add(f.v[(k+1)%3]);adj[f.v[k]].add(f.v[(k+2)%3]);}}
buildAdj();

function rebuild(){
 // serazeni faci dle materialu -> draw ranges
 const order=faces.map((_,i)=>i).sort((a,b)=>faces[a].m-faces[b].m);
 const fb=new Float32Array(faces.length*3*8);
 matRanges=materials.map(()=>({start:0,count:0}));
 let o=0,tri=0;
 let cur=-1;
 for(const fi of order){const f=faces[fi];
  if(f.m!==cur){cur=f.m;if(matRanges[cur])matRanges[cur].start=tri*3;}
  if(matRanges[f.m])matRanges[f.m].count+=3;
  const n=faceNormal(f);
  for(let k=0;k<3;k++){const p=pts[f.v[k]];
   fb[o++]=p[0];fb[o++]=p[1];fb[o++]=p[2];
   fb[o++]=f.uv[k][0];fb[o++]=f.uv[k][1];
   fb[o++]=n[0];fb[o++]=n[1];fb[o++]=n[2];}
  tri++;}
 nTri=faces.length*3;
 gl.bindBuffer(gl.ARRAY_BUFFER,bufT);gl.bufferData(gl.ARRAY_BUFFER,fb,gl.DYNAMIC_DRAW);
 const sb=[];
 for(const fi of selF){if(fi>=faces.length)continue;const f=faces[fi];
  for(let k=0;k<3;k++)sb.push(...pts[f.v[k]]);}
 nSel=sb.length/3;
 gl.bindBuffer(gl.ARRAY_BUFFER,bufS);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(sb),gl.DYNAMIC_DRAW);
 if(wire){const es=new Set(),la=[];
  for(const f of faces)for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;if(es.has(key))continue;es.add(key);
   la.push(...pts[a],...pts[b]);}
  nLine=la.length/3;
  gl.bindBuffer(gl.ARRAY_BUFFER,bufL);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(la),gl.DYNAMIC_DRAW);}
 document.getElementById('stat').textContent=
  (faces.length?(sceneName||MESH_NAME):"prázdná scéna")+
  " | "+pts.length+" bodů, "+faces.length+" tri | mat: "+materials[activeMat].name+
  (selF.size||selV.size?(" | výběr "+selF.size+"f/"+selV.size+"v"):"");
 try{if(dimOn)updateDims();}catch(_e){}
 render();}

function render(){
 const w=innerWidth,h=innerHeight;
 if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
 gl.viewport(0,0,w,h);
 gl.clearColor(0.105,0.11,0.125,1);gl.enable(gl.DEPTH_TEST);
 gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 gl.disable(gl.CULL_FACE);
 const vm=viewMat();
 const mvp=mul(persp(0.9,w/h,0.005,50),vm.m);
 gl.uniformMatrix4fv(loc.mvp,false,new Float32Array(mvp));
 gl.bindBuffer(gl.ARRAY_BUFFER,bufT);
 gl.enableVertexAttribArray(loc.p);gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,32,0);
 gl.enableVertexAttribArray(loc.t);gl.vertexAttribPointer(loc.t,2,gl.FLOAT,false,32,12);
 gl.enableVertexAttribArray(loc.n);gl.vertexAttribPointer(loc.n,3,gl.FLOAT,false,32,20);
 for(let mi=0;mi<materials.length;mi++){
  const r=matRanges[mi];if(!r||!r.count)continue;
  if(materials[mi].tex){gl.bindTexture(gl.TEXTURE_2D,materials[mi].tex);gl.uniform1i(loc.mode,0);}
  else gl.uniform1i(loc.mode,7);
  gl.drawArrays(gl.TRIANGLES,r.start,r.count);}
 gl.disableVertexAttribArray(loc.t);gl.disableVertexAttribArray(loc.n);
 gl.vertexAttrib2f(loc.t,0,0);gl.vertexAttrib3f(loc.n,0,1,0);
 // podlahova mrizka (1 cm bunky, 5 cm hlavni, osy svetleji)
 if(gridOn&&gridRanges){
  gl.bindBuffer(gl.ARRAY_BUFFER,bufGrid);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
  gl.uniform1i(loc.mode,9);gl.drawArrays(gl.LINES,gridRanges.minor[0],gridRanges.minor[1]);
  gl.uniform1i(loc.mode,10);gl.drawArrays(gl.LINES,gridRanges.major[0],gridRanges.major[1]);
  gl.uniform1i(loc.mode,11);gl.drawArrays(gl.LINES,gridRanges.axes[0],gridRanges.axes[1]);
  gl.disable(gl.BLEND);}
 if(wire&&nLine){gl.bindBuffer(gl.ARRAY_BUFFER,bufL);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,1);gl.drawArrays(gl.LINES,0,nLine);}
 if(nSel){gl.bindBuffer(gl.ARRAY_BUFFER,bufS);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,3);
  gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
  gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(-1.5,-1.5);
  gl.drawArrays(gl.TRIANGLES,0,nSel);
  gl.disable(gl.POLYGON_OFFSET_FILL);gl.disable(gl.BLEND);}
 // vybrane vrcholy + gizmo
 // hover hrana (azurova) v rezimu Vybrat
 if(tool==='sel'&&hoverEdge&&hoverEdge.pairs.length){
  const la=[];
  for(const [a,b] of hoverEdge.pairs)la.push(...pts[a],...pts[b]);
  gl.bindBuffer(gl.ARRAY_BUFFER,bufB);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(la),gl.DYNAMIC_DRAW);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,1);gl.disable(gl.DEPTH_TEST);
  gl.drawArrays(gl.LINES,0,la.length/3);
  gl.drawArrays(gl.POINTS,0,la.length/3);gl.enable(gl.DEPTH_TEST);}
 if((tool==='sel'||tool==='tex')&&(selV.size||selF.size)){
  gl.disable(gl.DEPTH_TEST);
  if(selV.size){
   const pa=[];for(const vi of selV)pa.push(...pts[vi]);
   gl.bindBuffer(gl.ARRAY_BUFFER,bufG);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(pa),gl.DYNAMIC_DRAW);
   gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
   gl.uniform1i(loc.mode,2);gl.drawArrays(gl.POINTS,0,selV.size);
   // oranzove linky mezi vybranymi vrcholy sdilejicimi hranu
   const el=[];const done2=new Set();
   for(const f of faces)for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
    if(!selV.has(a)||!selV.has(b))continue;
    const key=a<b?a+'_'+b:b+'_'+a;if(done2.has(key))continue;done2.add(key);
    el.push(...pts[a],...pts[b]);}
   if(el.length){
    gl.bindBuffer(gl.ARRAY_BUFFER,bufG);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(el),gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
    gl.uniform1i(loc.mode,2);gl.drawArrays(gl.LINES,0,el.length/3);}}
  const g=gizmoPos();
  if(g){const L=gizmoLen();
   gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
   for(let a=0;a<3;a++){
    const ax=AXES[a],o1=AXES[(a+1)%3],o2=AXES[(a+2)%3];
    const rS=L*0.017,rC=L*0.05,Ls=L*0.72;   // valec + kuzel
    const SEG=10,tri=[];
    const at=(t,r,th)=>[g[0]+ax[0]*t+ (o1[0]*Math.cos(th)+o2[0]*Math.sin(th))*r,
                        g[1]+ax[1]*t+ (o1[1]*Math.cos(th)+o2[1]*Math.sin(th))*r,
                        g[2]+ax[2]*t+ (o1[2]*Math.cos(th)+o2[2]*Math.sin(th))*r];
    for(let i=0;i<SEG;i++){
     const t0=i/SEG*Math.PI*2,t1=(i+1)/SEG*Math.PI*2;
     // plast valce
     tri.push(...at(0,rS,t0),...at(0,rS,t1),...at(Ls,rS,t1));
     tri.push(...at(0,rS,t0),...at(Ls,rS,t1),...at(Ls,rS,t0));
     // podstava kuzelu
     tri.push(...at(Ls,0,0),...at(Ls,rC,t1),...at(Ls,rC,t0));
     // plast kuzelu
     tri.push(...at(Ls,rC,t0),...at(Ls,rC,t1),...at(L,0,0));}
    gl.bindBuffer(gl.ARRAY_BUFFER,bufG);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(tri),gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
    gl.uniform1i(loc.mode,4+a);gl.drawArrays(gl.TRIANGLES,0,tri.length/3);}
   // zluty stredovy uchyt = uniformni skalovani (ke stredu / od stredu)
   {const hs=L*0.055,ct=[];
    const C=[[-hs,-hs,-hs],[hs,-hs,-hs],[hs,hs,-hs],[-hs,hs,-hs],
             [-hs,-hs,hs],[hs,-hs,hs],[hs,hs,hs],[-hs,hs,hs]].map(c=>[g[0]+c[0],g[1]+c[1],g[2]+c[2]]);
    const Q=[[0,1,2,3],[7,6,5,4],[0,4,5,1],[1,5,6,2],[2,6,7,3],[3,7,4,0]];
    for(const q of Q){ct.push(...C[q[0]],...C[q[1]],...C[q[2]],...C[q[0]],...C[q[2]],...C[q[3]]);}
    gl.bindBuffer(gl.ARRAY_BUFFER,bufG);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(ct),gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
    gl.uniform1i(loc.mode,8);gl.drawArrays(gl.TRIANGLES,0,ct.length/3);}
   gl.disable(gl.BLEND);}
  gl.enable(gl.DEPTH_TEST);}
 // nacrt rezu
 if(sketch&&sketch.p2.length){
  const la=[];
  const P3=ab=>[sketch.o[0]+ab[0]*sketch.e1[0]+ab[1]*sketch.e2[0],
                sketch.o[1]+ab[0]*sketch.e1[1]+ab[1]*sketch.e2[1],
                sketch.o[2]+ab[0]*sketch.e1[2]+ab[1]*sketch.e2[2]];
  for(let i=0;i<sketch.p2.length;i++){
   const a=P3(sketch.p2[i]),b=P3(sketch.p2[(i+1)%sketch.p2.length]);
   la.push(...a,...b);}
  gl.bindBuffer(gl.ARRAY_BUFFER,bufG);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(la),gl.DYNAMIC_DRAW);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,2);gl.disable(gl.DEPTH_TEST);
  gl.drawArrays(gl.LINES,0,la.length/3);
  gl.drawArrays(gl.POINTS,0,la.length/3);gl.enable(gl.DEPTH_TEST);}
 // ghost vtisku
 if(hover&&tool==='imp'){
  const P=impParams(hover);
  const seg=[];
  function ellipse(c,ax1,ax2,r1,r2){
   for(let i=0;i<32;i++){const a=i/32*Math.PI*2,b=(i+1)/32*Math.PI*2;
    seg.push(c[0]+Math.cos(a)*r1*ax1[0]+Math.sin(a)*r2*ax2[0],
             c[1]+Math.cos(a)*r1*ax1[1]+Math.sin(a)*r2*ax2[1],
             c[2]+Math.cos(a)*r1*ax1[2]+Math.sin(a)*r2*ax2[2],
             c[0]+Math.cos(b)*r1*ax1[0]+Math.sin(b)*r2*ax2[0],
             c[1]+Math.cos(b)*r1*ax1[1]+Math.sin(b)*r2*ax2[1],
             c[2]+Math.cos(b)*r1*ax1[2]+Math.sin(b)*r2*ax2[2]);}}
  const off=k=>[P.c[0]+P.n[0]*k,P.c[1]+P.n[1]*k,P.c[2]+P.n[2]*k];
  if(P.shape==='sphere'){
   ellipse(P.c,P.t1,P.t2,P.hw,P.hv);
   ellipse(P.c,P.t1,P.n,P.hw,P.hn);
   ellipse(P.c,P.t2,P.n,P.hv,P.hn);}
  else if(P.shape==='cyl'){
   ellipse(off(P.hn),P.t1,P.t2,P.hw,P.hv);
   ellipse(off(-P.hn),P.t1,P.t2,P.hw,P.hv);
   for(const [sa,sb] of [[1,0],[-1,0],[0,1],[0,-1]])
    seg.push(P.c[0]+P.t1[0]*P.hw*sa+P.t2[0]*P.hv*sb+P.n[0]*P.hn,
             P.c[1]+P.t1[1]*P.hw*sa+P.t2[1]*P.hv*sb+P.n[1]*P.hn,
             P.c[2]+P.t1[2]*P.hw*sa+P.t2[2]*P.hv*sb+P.n[2]*P.hn,
             P.c[0]+P.t1[0]*P.hw*sa+P.t2[0]*P.hv*sb-P.n[0]*P.hn,
             P.c[1]+P.t1[1]*P.hw*sa+P.t2[1]*P.hv*sb-P.n[1]*P.hn,
             P.c[2]+P.t1[2]*P.hw*sa+P.t2[2]*P.hv*sb-P.n[2]*P.hn);}
  else if(P.shape==='dia'){
   // kosoctverc ma vrcholy NA osach t1/t2 (sirka a vyska jsou uhlopricky) -
   // duch kresleny obdelnikovym obrysem by byl proti rezu otoceny o 45 stupnu
   const cs=[];
   for(const sh2 of [-1,1])
    for(const [a,b] of [[1,0],[0,1],[-1,0],[0,-1]])
     cs.push([P.c[0]+P.t1[0]*P.hw*a+P.t2[0]*P.hv*b+P.n[0]*P.hn*sh2,
              P.c[1]+P.t1[1]*P.hw*a+P.t2[1]*P.hv*b+P.n[1]*P.hn*sh2,
              P.c[2]+P.t1[2]*P.hw*a+P.t2[2]*P.hv*b+P.n[2]*P.hn*sh2]);
   const ed=[[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
   for(const [a,b] of ed)seg.push(...cs[a],...cs[b]);}
  else{
   const cs=[];
   for(const sa of [-1,1])for(const sb of [-1,1])for(const sh2 of [-1,1])
    cs.push([P.c[0]+P.t1[0]*P.hw*sa+P.t2[0]*P.hv*sb+P.n[0]*P.hn*sh2,
             P.c[1]+P.t1[1]*P.hw*sa+P.t2[1]*P.hv*sb+P.n[1]*P.hn*sh2,
             P.c[2]+P.t1[2]*P.hw*sa+P.t2[2]*P.hv*sb+P.n[2]*P.hn*sh2]);
   const ed=[[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]];
   for(const [a,b] of ed)seg.push(...cs[a],...cs[b]);}
  gl.bindBuffer(gl.ARRAY_BUFFER,bufB);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(seg),gl.DYNAMIC_DRAW);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,2);gl.drawArrays(gl.LINES,0,seg.length/3);}
 // kruh stetce
 if(hover&&['grab','pull','push','smooth'].includes(tool)){const n=hover.n;
  let t1=cross(n,Math.abs(n[1])<0.9?[0,1,0]:[1,0,0]);t1=norm3(t1);
  const t2=cross(n,t1);
  const ring=[];
  for(let i=0;i<=32;i++){const a=i/32*Math.PI*2;
   ring.push(hover.p[0]+radius*(Math.cos(a)*t1[0]+Math.sin(a)*t2[0])+n[0]*0.001,
             hover.p[1]+radius*(Math.cos(a)*t1[1]+Math.sin(a)*t2[1])+n[1]*0.001,
             hover.p[2]+radius*(Math.cos(a)*t1[2]+Math.sin(a)*t2[2])+n[2]*0.001);}
  gl.bindBuffer(gl.ARRAY_BUFFER,bufB);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(ring),gl.DYNAMIC_DRAW);
  gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,12,0);
  gl.uniform1i(loc.mode,2);gl.disable(gl.DEPTH_TEST);
  gl.drawArrays(gl.LINE_STRIP,0,33);gl.enable(gl.DEPTH_TEST);}
 gl.enableVertexAttribArray(loc.t);gl.enableVertexAttribArray(loc.n);
}

// ---- ray/pick ----
function ray(ev){
 const w=innerWidth,h=innerHeight,vm=viewMat();
 const x=(ev.clientX/w)*2-1, y=1-(ev.clientY/h)*2;
 const t=Math.tan(0.45), asp=w/h;
 const dx=x*t*asp, dy=y*t, dz=-1;
 const m=vm.m;
 const d=[m[0]*dx+m[1]*dy+m[2]*dz, m[4]*dx+m[5]*dy+m[6]*dz, m[8]*dx+m[9]*dy+m[10]*dz];
 return {o:vm.eye,d:norm3(d),vm:vm};}
function hitMesh(r){let bt=1e9,bi=-1;
 for(let i=0;i<faces.length;i++){const f=faces[i];
  const a=pts[f.v[0]],b=pts[f.v[1]],c=pts[f.v[2]];
  const e1=sub3(b,a),e2=sub3(c,a),p=cross(r.d,e2),det=dot3(e1,p);
  if(Math.abs(det)<1e-12)continue;
  const inv=1/det,tv=sub3(r.o,a);
  const u=dot3(tv,p)*inv;if(u<0||u>1)continue;
  const q=cross(tv,e1);
  const v=dot3(r.d,q)*inv;if(v<0||u+v>1)continue;
  const tt=dot3(e2,q)*inv;
  if(tt>0.001&&tt<bt){bt=tt;bi=i;}}
 if(bi<0)return null;
 const hp=[r.o[0]+r.d[0]*bt,r.o[1]+r.d[1]*bt,r.o[2]+r.d[2]*bt];
 return {p:hp,n:faceNormal(faces[bi]),t:bt,fi:bi};}
function project(p){
 const w=innerWidth,h=innerHeight,vm=viewMat();
 const mvp=mul(persp(0.9,w/h,0.005,50),vm.m);
 const X=mvp[0]*p[0]+mvp[4]*p[1]+mvp[8]*p[2]+mvp[12];
 const Y=mvp[1]*p[0]+mvp[5]*p[1]+mvp[9]*p[2]+mvp[13];
 const W=mvp[3]*p[0]+mvp[7]*p[1]+mvp[11]*p[2]+mvp[15];
 return [(X/W+1)/2*w,(1-Y/W)/2*h];}

// ---- vyber ----
function selVerts(){
 const s=new Set(selV);
 for(const fi of selF){if(fi<faces.length)for(const vi of faces[fi].v)s.add(vi);}
 return s;}
function gizmoPos(){
 const s=selVerts();if(!s.size)return null;
 let g=[0,0,0];
 for(const vi of s){g[0]+=pts[vi][0];g[1]+=pts[vi][1];g[2]+=pts[vi][2];}
 return [g[0]/s.size,g[1]/s.size,g[2]/s.size];}
const AXES=[[1,0,0],[0,1,0],[0,0,1]];
function gizmoLen(){return cam.dist*0.11;}
function gizmoHit(ev){
 const g=gizmoPos();if(!g)return -1;
 const L=gizmoLen(),p0=project(g);
 if(p0&&Math.hypot(p0[0]-ev.clientX,p0[1]-ev.clientY)<13)return 3;  // stredovy uchyt
 let best=-1,bd=14;
 for(let a=0;a<3;a++){
  const p1=project([g[0]+AXES[a][0]*L,g[1]+AXES[a][1]*L,g[2]+AXES[a][2]*L]);
  const dx=p1[0]-p0[0],dy=p1[1]-p0[1],L2=dx*dx+dy*dy||1;
  let t=((ev.clientX-p0[0])*dx+(ev.clientY-p0[1])*dy)/L2;t=Math.max(0,Math.min(1,t));
  const d=Math.hypot(p0[0]+t*dx-ev.clientX,p0[1]+t*dy-ev.clientY);
  if(d<bd){bd=d;best=a;}}
 return best;}
function axisParam(r,g,a){
 const w0=sub3(r.o,g),B=dot3(a,r.d),c=dot3(w0,a),ee=dot3(w0,r.d);
 // pohled temer podel osy: parametr je numericky nestabilni a skace o rady
 const det=1-B*B;if(det<0.02)return null;
 return (B*ee-c)/det;}
function floodPlane(fi){
 const n0=faceNormal(faces[fi]);
 const em={};
 for(let i=0;i<faces.length;i++){const f=faces[i];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   (em[key]=em[key]||[]).push(i);}}
 const out=new Set([fi]),q=[fi];
 while(q.length){const ci=q.pop();const f=faces[ci];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   for(const nb of em[key]||[]){
    if(out.has(nb))continue;
    if(dot3(faceNormal(faces[nb]),n0)>0.985){out.add(nb);q.push(nb);}}}}
 return out;}
function floodSmooth(fi){
 // souvisly obly povrch (plast valce, pas zaobleni): siri se pres hrany, dokud
 // se sousedni normaly lisi jen o "krok" facetovani; prah se odvodi adaptivne
 // z nejmensiho nenuloveho lomu kolem kliknute plochy, viko valce tak nikdy neprojde
 const em={};
 for(let i=0;i<faces.length;i++){const f=faces[i];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   (em[key]=em[key]||[]).push(i);}}
 const ns=faces.map(f=>faceNormal(f));
 let step=null;
 {const f=faces[fi];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   for(const nb of em[key]||[]){
    if(nb===fi)continue;
    const ang=Math.acos(Math.max(-1,Math.min(1,dot3(ns[fi],ns[nb]))));
    if(ang>0.02&&(step===null||ang<step))step=ang;}}}
 const lim=Math.cos(Math.min(60*Math.PI/180,Math.max(20*Math.PI/180,(step===null?0.02:step)*1.6)));
 const out=new Set([fi]),q=[fi];
 while(q.length){const ci=q.pop(),f=faces[ci];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   for(const nb of em[key]||[]){
    if(!out.has(nb)&&dot3(ns[ci],ns[nb])>=lim){out.add(nb);q.push(nb);}}}}
 return out;}
// Vyber celeho objektu nesmi jit po sdilenych hranach: supiny chmelove hlavky
// jsou samostatne klapky, takze floodIsland vrati jen telo (98 z 600 facet).
// Grupuje se proto podle blizkosti VRCHOLU, s volitelnou toleranci.
//
// Pozor, neni to spolehlive vzdycky: kdyz je mezera uvnitr objektu srovnatelna
// s mezerou mezi objekty, zadna tolerance je nerozdeli. U tri chmelovych hlavek
// je supina 1.3 mm od svého tela a hlavky 5 mm od sebe, takze do 1 mm vyjdou
// samotna tela (98 facet), pri 2 mm se dva kusy sliji (400) a pri 3 mm je vse
// jeden kus (600). Proto je tolerance videt v UI a pocet vybranych facet ve
// stavovem radku - at je hned poznat, co klik vlastne vzal.
function floodObject(fi){
 const eps=+document.getElementById('objEps').value;
 const cell=eps*2, grid={};
 pts.forEach((p,i)=>{const k=Math.floor(p[0]/cell)+'_'+Math.floor(p[1]/cell)+'_'+
  Math.floor(p[2]/cell);(grid[k]=grid[k]||[]).push(i);});
 const par=pts.map((_,i)=>i);
 const find=x=>{while(par[x]!==x){par[x]=par[par[x]];x=par[x];}return x;};
 pts.forEach((p,i)=>{
  const bx=Math.floor(p[0]/cell),by=Math.floor(p[1]/cell),bz=Math.floor(p[2]/cell);
  for(let dx=-1;dx<=1;dx++)for(let dy=-1;dy<=1;dy++)for(let dz=-1;dz<=1;dz++){
   const l=grid[(bx+dx)+'_'+(by+dy)+'_'+(bz+dz)];if(!l)continue;
   for(const j of l){if(j<=i)continue;const q=pts[j];
    if(Math.hypot(p[0]-q[0],p[1]-q[1],p[2]-q[2])<=eps){
     const a=find(i),b=find(j);if(a!==b)par[a]=b;}}}});
 faces.forEach(f=>{const a=find(f.v[0]);
  for(const v of f.v){const b=find(v);if(a!==b)par[b]=a;}});
 const r=find(faces[fi].v[0]), out=[];
 faces.forEach((f,i)=>{if(find(f.v[0])===r)out.push(i);});
 return out;
}
function floodIsland(fi){
 const v2f={};
 for(let i=0;i<faces.length;i++)for(const vi of faces[i].v)(v2f[vi]=v2f[vi]||[]).push(i);
 const out=new Set([fi]),q=[fi];
 while(q.length){const ci=q.pop();
  for(const vi of faces[ci].v)for(const nb of v2f[vi]||[])
   if(!out.has(nb)){out.add(nb);q.push(nb);}}
 return out;}
function makeProj(){
 const w=innerWidth,h=innerHeight,vm=viewMat();
 const mvp=mul(persp(0.9,w/h,0.005,50),vm.m);
 return function(p){
  const X=mvp[0]*p[0]+mvp[4]*p[1]+mvp[8]*p[2]+mvp[12];
  const Y=mvp[1]*p[0]+mvp[5]*p[1]+mvp[9]*p[2]+mvp[13];
  const W=mvp[3]*p[0]+mvp[7]*p[1]+mvp[11]*p[2]+mvp[15];
  if(W<=0)return null;
  return [(X/W+1)/2*w,(1-Y/W)/2*h];};}
function pickEdgeChain(ev){
 const prj=makeProj();
 const scr={};
 const S=vi=>{if(scr[vi]===undefined)scr[vi]=prj(pts[vi]);return scr[vi];};
 const done=new Set(),cands=[];
 for(const f of faces)for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
  const key=a<b?a+'_'+b:b+'_'+a;if(done.has(key))continue;done.add(key);
  const pa=S(a),pb=S(b);
  if(!pa||!pb)continue;
  const dx=pb[0]-pa[0],dy=pb[1]-pa[1],L2=dx*dx+dy*dy||1;
  let t=((ev.clientX-pa[0])*dx+(ev.clientY-pa[1])*dy)/L2;t=Math.max(0,Math.min(1,t));
  const d=Math.hypot(pa[0]+t*dx-ev.clientX,pa[1]+t*dy-ev.clientY);
  if(d<14)cands.push([d,a,b]);}
 // nabizi se nejblizsi hrana, ktera je opravdu videt - zakryte se preskoci
 cands.sort((x,y)=>x[0]-y[0]);
 const r0=ray(ev);
 const seen=(a,b)=>{
  for(const t of [0.5,0.25,0.75]){
   const m=[pts[a][0]+(pts[b][0]-pts[a][0])*t,
            pts[a][1]+(pts[b][1]-pts[a][1])*t,
            pts[a][2]+(pts[b][2]-pts[a][2])*t];
   const dv=sub3(m,r0.o),L=Math.hypot(dv[0],dv[1],dv[2])||1e-9;
   const h=hitMesh({o:r0.o,d:[dv[0]/L,dv[1]/L,dv[2]/L]});
   if(!h||h.t>=L-(0.001+L*1e-4))return true;}
  return false;};
 let best=null;
 for(let i=0;i<cands.length&&i<12;i++)
  if(seen(cands[i][1],cands[i][2])){best=[cands[i][1],cands[i][2]];break;}
 if(!best)return null;
 const vadj={};
 done.clear();
 for(const f of faces)for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
  const key=a<b?a+'_'+b:b+'_'+a;if(done.has(key))continue;done.add(key);
  (vadj[a]=vadj[a]||[]).push(b);(vadj[b]=vadj[b]||[]).push(a);}
 const chain=new Set(best);
 const pairs=[[best[0],best[1]]];
 const dir=norm3(sub3(pts[best[1]],pts[best[0]]));
 for(let end of [0,1]){
  let cur=best[end],prev=best[1-end];
  for(let it=0;it<300;it++){
   let nx=null;
   for(const w of vadj[cur]||[]){
    if(w===prev||chain.has(w))continue;
    const d2=norm3(sub3(pts[w],pts[cur]));
    if(Math.abs(dot3(d2,dir))>0.95){nx=w;break;}}
   if(nx===null)break;
   chain.add(nx);pairs.push([cur,nx]);prev=cur;cur=nx;}}
 return {verts:chain,pairs:pairs};}

// ---- zrcadleni ----
// Rovina je urcena osou a jednou souradnici. Stetce jsou cele polohove - vazi
// podle vzdalenosti od bodu zasahu - takze symetrie je u nich jen "udelej to
// jeste raz u zrcadleneho bodu" a nepotrebuje parovani vrcholu mezi pulkami.
function mirrorAxis(){return +document.getElementById('mirAx').value;}
function modelMid(a){let mn=1e9,mx=-1e9;
 for(const p of pts){if(p[a]<mn)mn=p[a];if(p[a]>mx)mx=p[a];}
 return pts.length?(mn+mx)/2:0;}
function mirrorCoord(){
 const a=mirrorAxis(), at=document.getElementById('mirAt').value;
 if(at==='0')return 0;
 if(at==='mc')return modelMid(a);
 const b=selBBox();
 if(!b)return null;
 return at==='mn'?b.mn[a]:at==='mx'?b.mx[a]:b.c[a];}
function mirrorPt(p,a,c){const q=[p[0],p[1],p[2]];q[a]=2*c-q[a];return q;}
function liveMirror(){return document.getElementById('mirLive').checked;}

// ---- stetce ----
function falloff(d){const x=d/radius;return x>=1?0:Math.pow(1-x*x,2);}
function grabMove(list,delta){
 for(const [vi,w,p0] of list){
  pts[vi][0]=p0[0]+delta[0]*w*strength*2;
  pts[vi][1]=p0[1]+delta[1]*w*strength*2;
  pts[vi][2]=p0[2]+delta[2]*w*strength*2;}}
function brushAt(p,vn){
 if(tool==='pull'||tool==='push'){
  const step=(tool==='pull'?1:-1)*0.0007*strength*2;
  for(let vi=0;vi<pts.length;vi++){
   const d=Math.hypot(pts[vi][0]-p[0],pts[vi][1]-p[1],pts[vi][2]-p[2]);
   const w=falloff(d);if(!w)continue;
   pts[vi][0]+=vn[vi][0]*step*w;pts[vi][1]+=vn[vi][1]*step*w;pts[vi][2]+=vn[vi][2]*step*w;}}
 else if(tool==='smooth'){
  const lam=0.35*strength;
  const upd=[];
  for(let vi=0;vi<pts.length;vi++){
   const d=Math.hypot(pts[vi][0]-p[0],pts[vi][1]-p[1],pts[vi][2]-p[2]);
   const w=falloff(d);if(!w||!adj[vi].size)continue;
   let ax=0,ay=0,az=0;
   for(const nb of adj[vi]){ax+=pts[nb][0];ay+=pts[nb][1];az+=pts[nb][2];}
   const n=adj[vi].size;
   upd.push([vi,pts[vi][0]+(ax/n-pts[vi][0])*lam*w,
                pts[vi][1]+(ay/n-pts[vi][1])*lam*w,
                pts[vi][2]+(az/n-pts[vi][2])*lam*w]);}
  for(const [vi,x,y,z] of upd){pts[vi]=[x,y,z];}}}
function applyBrush(hit,r){
 if(tool==='grab'&&stroke&&stroke.grab){
  const pl=stroke.plane;
  const denom=dot3(r.d,pl.n);
  if(Math.abs(denom)<1e-9)return;
  const tt=(pl.d-dot3(r.o,pl.n))/denom;
  const ht=[r.o[0]+r.d[0]*tt,r.o[1]+r.d[1]*tt,r.o[2]+r.d[2]*tt];
  let delta=sub3(ht,stroke.h0);
  const ax=document.getElementById('axis').value;
  if(ax==='x')delta=[delta[0],0,0];
  else if(ax==='y')delta=[0,delta[1],0];
  else if(ax==='z')delta=[0,0,delta[2]];
  else if(ax==='n'){const n0=stroke.n0,k=dot3(delta,n0);delta=[n0[0]*k,n0[1]*k,n0[2]*k];}
  grabMove(stroke.grab,delta);
  if(stroke.grabM){
   // odraz vektoru pres rovinu kolmou na osu = zmena znaménka te slozky
   const dm=[delta[0],delta[1],delta[2]];dm[stroke.mirAx]=-dm[stroke.mirAx];
   grabMove(stroke.grabM,dm);}
  rebuild();return;}
 if(!hit)return;
 const vn=vertexNormals();
 brushAt(hit.p,vn);
 if(liveMirror()){
  const a=mirrorAxis(), c=mirrorCoord();
  brushAt(mirrorPt(hit.p,a,c===null?modelMid(a):c),vn);}
 rebuild();}

// ---- VTISK ----
let impRot=0;   // rotace vtisknuteho tvaru kolem normaly (RMB tazeni)
function impParams(hit){
 const w=document.getElementById('impW').value/1000;
 const v=document.getElementById('impH').value/1000;
 const d=document.getElementById('impD').value/1000;
 const n=hit.n;
 let t1=norm3(cross(n,Math.abs(n[1])<0.9?[0,1,0]:[1,0,0]));
 let t2=cross(n,t1);
 if(impRot){const ca=Math.cos(impRot),sa=Math.sin(impRot);
  const r1=[t1[0]*ca+t2[0]*sa,t1[1]*ca+t2[1]*sa,t1[2]*ca+t2[2]*sa];
  t2=[t2[0]*ca-t1[0]*sa,t2[1]*ca-t1[1]*sa,t2[2]*ca-t1[2]*sa];
  t1=r1;}
 // sub: nastroj presahuje nad povrch, rez je presne d hluboko;
 // uni: tvar stoji presne d nad povrchem a je mirne zapusteny, aby byl spoj vodotesny
 const over=Math.max(0.001,d*0.15);
 const op=document.getElementById('impOp').value;
 const n0=op==='sub'?-d:-over, n1=op==='sub'?over:d;
 const hn=(n1-n0)/2;
 const c=[hit.p[0]+n[0]*(n0+hn),hit.p[1]+n[1]*(n0+hn),hit.p[2]+n[2]*(n0+hn)];
 return {shape:document.getElementById('impShape').value,
         seg:+document.getElementById('impN').value||24,
         c:c,n:n,t1:t1,t2:t2,hw:w/2,hv:v/2,hn:hn};}
// rozdeleni oznacenych hran (bez prasklin, T-spoje resene 1/2/3-split)
function splitEdges(marks){
  const mid={};
  function midOf(a,b){const key=a<b?a+'_'+b:b+'_'+a;
   if(mid[key]===undefined){
    pts.push([(pts[a][0]+pts[b][0])/2,(pts[a][1]+pts[b][1])/2,(pts[a][2]+pts[b][2])/2]);
    mid[key]=pts.length-1;}
   return mid[key];}
  const nf=[];
  for(const f of faces){
   const sp=[];
   for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
    sp.push(marks.has(a<b?a+'_'+b:b+'_'+a));}
   const cnt=sp[0]+sp[1]+sp[2];
   if(!cnt){nf.push(f);continue;}
   const V=f.v,U=f.uv,mm=f.m;
   const M=[],MU=[];
   for(let k=0;k<3;k++){
    if(sp[k]){M[k]=midOf(V[k],V[(k+1)%3]);
     MU[k]=[(U[k][0]+U[(k+1)%3][0])/2,(U[k][1]+U[(k+1)%3][1])/2];}}
   if(cnt===3){
    nf.push({v:[V[0],M[0],M[2]],uv:[U[0],MU[0],MU[2]],m:mm});
    nf.push({v:[V[1],M[1],M[0]],uv:[U[1],MU[1],MU[0]],m:mm});
    nf.push({v:[V[2],M[2],M[1]],uv:[U[2],MU[2],MU[1]],m:mm});
    nf.push({v:[M[0],M[1],M[2]],uv:[MU[0],MU[1],MU[2]],m:mm});}
   else if(cnt===2){
    let k=sp[0]&&sp[1]?0:(sp[1]&&sp[2]?1:2);
    const k1=(k+1)%3,k2=(k+2)%3;
    nf.push({v:[V[k1],M[k1],M[k]],uv:[U[k1],MU[k1],MU[k]],m:mm});
    nf.push({v:[V[k],M[k],M[k1]],uv:[U[k],MU[k],MU[k1]],m:mm});
    nf.push({v:[V[k],M[k1],V[k2]],uv:[U[k],MU[k1],U[k2]],m:mm});}
   else{
    const k=sp[0]?0:(sp[1]?1:2);
    const k1=(k+1)%3,k2=(k+2)%3;
    nf.push({v:[V[k],M[k],V[k2]],uv:[U[k],MU[k],U[k2]],m:mm});
    nf.push({v:[M[k],V[k1],V[k2]],uv:[MU[k],U[k1],U[k2]],m:mm});}}
  faces=nf;}
// adaptivni zjemneni: deli nejdelsi hranu fac splnujicich nearFn
function refine(nearFn,minLen,passes){
 for(let pass=0;pass<passes&&faces.length<30000;pass++){
  const marks=new Set();
  for(const f of faces){
   if(!nearFn(f))continue;
   let bl=-1,bk=-1;
   for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
    const L=Math.hypot(pts[a][0]-pts[b][0],pts[a][1]-pts[b][1],pts[a][2]-pts[b][2]);
    if(L>bl){bl=L;bk=k;}}
   if(bl>minLen){const a=f.v[bk],b=f.v[(bk+1)%3];
    marks.add(a<b?a+'_'+b:b+'_'+a);}}
  if(!marks.size)return;
  splitEdges(marks);}}
// zjemneni vyberu: rozdeli VSECHNY hrany vybranych faci (1 klik = 4x vic)
function subdivideSel(){
 if(!selF.size){alert('Nejdriv vyber plochu (Vybrat/Textura).');return;}
 snap();
 const marks=new Set();
 for(const fi of selF){const f=faces[fi];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   marks.add(a<b?a+'_'+b:b+'_'+a);}}
 // zapamatuj si stred vyberu pro re-selekci pres floodPlane
 const seedN=faceNormal(faces[[...selF][0]]);
 const seedP=gizmoPos();
 splitEdges(marks);
 selF.clear();selV.clear();
 // re-selekce: faca nejbliz puvodnimu stredu se stejnou normalou
 if(seedP){let bi=-1,bd=1e9;
  for(let i=0;i<faces.length;i++){
   if(dot3(faceNormal(faces[i]),seedN)<0.985)continue;
   const a=pts[faces[i].v[0]];
   const d=Math.hypot(a[0]-seedP[0],a[1]-seedP[1],a[2]-seedP[2]);
   if(d<bd){bd=d;bi=i;}}
  if(bi>=0)for(const i of floodPlane(bi))selF.add(i);}
 buildAdj();rebuild();drawTex();}
// zjednoduseni vyberu: kolaps nejkratsich hran (~35 % za klik)
function simplifySel(){
 if(!selF.size){alert('Nejdriv vyber plochu (Vybrat/Textura).');return;}
 snap();
 const seen=new Set(),edges=[];
 for(const fi of selF){const f=faces[fi];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;if(seen.has(key))continue;seen.add(key);
   edges.push([a,b,Math.hypot(pts[a][0]-pts[b][0],pts[a][1]-pts[b][1],pts[a][2]-pts[b][2])]);}}
 edges.sort((x,y)=>x[2]-y[2]);
 const remap={};
 const find=v=>{while(remap[v]!==undefined)v=remap[v];return v;};
 let target=Math.ceil(edges.length*0.35);
 const touched=new Set();
 for(const [a,b] of edges){
  if(target<=0)break;
  const ra=find(a),rb=find(b);
  if(ra===rb||touched.has(ra)||touched.has(rb))continue;
  pts[ra]=[(pts[ra][0]+pts[rb][0])/2,(pts[ra][1]+pts[rb][1])/2,(pts[ra][2]+pts[rb][2])/2];
  remap[rb]=ra;touched.add(ra);touched.add(rb);target--;}
 const nf=[];
 for(const f of faces){
  const v2=f.v.map(find);
  if(v2[0]===v2[1]||v2[1]===v2[2]||v2[0]===v2[2])continue;
  nf.push({v:v2,uv:f.uv,m:f.m});}
 faces=nf;
 selF.clear();selV.clear();buildAdj();rebuild();drawTex();}
// ---- CSG (BSP) - presne booleovske operace ----
const CSG_EPS=1e-6;
function csgPlane(v){
 const c=cross(sub3(v[1],v[0]),sub3(v[2],v[0]));
 if(Math.hypot(c[0],c[1],c[2])<1e-12)return null;
 const n=norm3(c);
 return [n[0],n[1],n[2],dot3(n,v[0])];}
function csgFlip(p){p.v.reverse();p.uv.reverse();p.pl=[-p.pl[0],-p.pl[1],-p.pl[2],-p.pl[3]];}
function csgSplit(pl,p,coF,coB,F,B){
 let type=0;const ts=[];
 for(const v of p.v){const t=dot3(pl,v)-pl[3];ts.push(t);type|=t<-CSG_EPS?2:(t>CSG_EPS?1:0);}
 if(type===0)(dot3(pl,p.pl)>0?coF:coB).push(p);
 else if(type===1)F.push(p);
 else if(type===2)B.push(p);
 else{const f=[],b=[],fu=[],bu=[];
  for(let i=0;i<p.v.length;i++){
   const j=(i+1)%p.v.length,ti=ts[i],tj=ts[j],vi=p.v[i],vj=p.v[j],ui=p.uv[i],uj=p.uv[j];
   if(ti>=-CSG_EPS){f.push(vi);fu.push(ui);}
   if(ti<=CSG_EPS){b.push(vi);bu.push(ui);}
   if((ti>CSG_EPS&&tj<-CSG_EPS)||(ti<-CSG_EPS&&tj>CSG_EPS)){
    const t=ti/(ti-tj);
    const v=[vi[0]+(vj[0]-vi[0])*t,vi[1]+(vj[1]-vi[1])*t,vi[2]+(vj[2]-vi[2])*t];
    const u=[ui[0]+(uj[0]-ui[0])*t,ui[1]+(uj[1]-ui[1])*t];
    f.push(v);fu.push(u);b.push([v[0],v[1],v[2]]);bu.push([u[0],u[1]]);}}
  if(f.length>=3)F.push({v:f,uv:fu,m:p.m,pl:p.pl});
  if(b.length>=3)B.push({v:b,uv:bu,m:p.m,pl:p.pl});}}
function csgNode(){return {pl:null,f:null,b:null,po:[]};}
function csgBuild(n,polys){
 if(!polys.length)return;
 if(!n.pl)n.pl=polys[0].pl.slice();
 const F=[],B=[];
 for(const p of polys)csgSplit(n.pl,p,n.po,n.po,F,B);
 if(F.length){if(!n.f)n.f=csgNode();csgBuild(n.f,F);}
 if(B.length){if(!n.b)n.b=csgNode();csgBuild(n.b,B);}}
function csgInvert(n){
 for(const p of n.po)csgFlip(p);
 if(n.pl)n.pl=[-n.pl[0],-n.pl[1],-n.pl[2],-n.pl[3]];
 if(n.f)csgInvert(n.f);
 if(n.b)csgInvert(n.b);
 const t=n.f;n.f=n.b;n.b=t;}
function csgClipPolys(n,polys){
 if(!n.pl)return polys.slice();
 let F=[],B=[];
 for(const p of polys)csgSplit(n.pl,p,F,B,F,B);
 if(n.f)F=csgClipPolys(n.f,F);
 B=n.b?csgClipPolys(n.b,B):[];   // bez zadniho podstromu = uvnitr telesa -> pryc
 return F.concat(B);}
function csgClipTo(a,b){
 a.po=csgClipPolys(b,a.po);
 if(a.f)csgClipTo(a.f,b);
 if(a.b)csgClipTo(a.b,b);}
function csgAll(n){
 let r=n.po.slice();
 if(n.f)r=r.concat(csgAll(n.f));
 if(n.b)r=r.concat(csgAll(n.b));
 return r;}
function csgOp(pa,pb,op){
 const A=csgNode(),B=csgNode();
 csgBuild(A,pa);csgBuild(B,pb);
 if(op==='sub')csgInvert(A);
 csgClipTo(A,B);csgClipTo(B,A);
 csgInvert(B);csgClipTo(B,A);csgInvert(B);
 csgBuild(A,csgAll(B));
 if(op==='sub')csgInvert(A);
 return csgAll(A);}
function facePoly(f){
 const v=f.v.map(i=>[pts[i][0],pts[i][1],pts[i][2]]);
 const pl=csgPlane(v);
 return pl?{v:v,uv:f.uv.map(u=>[u[0],u[1]]),m:f.m,pl:pl}:null;}
function polysToMesh(polys){
 const P=[],F=[],map={};
 const idx=v=>{const k=v[0].toFixed(6)+'_'+v[1].toFixed(6)+'_'+v[2].toFixed(6);
  if(map[k]===undefined){P.push([v[0],v[1],v[2]]);map[k]=P.length-1;}
  return map[k];};
 for(const p of polys)for(let i=2;i<p.v.length;i++){
  const a=idx(p.v[0]),b=idx(p.v[i-1]),c=idx(p.v[i]);
  if(a===b||b===c||a===c)continue;
  const n=cross(sub3(P[b],P[a]),sub3(P[c],P[a]));
  if(Math.hypot(n[0],n[1],n[2])<1e-12)continue;
  F.push({v:[a,b,c],uv:[[p.uv[0][0],p.uv[0][1]],[p.uv[i-1][0],p.uv[i-1][1]],[p.uv[i][0],p.uv[i][1]]],m:p.m});}
 return {p:P,f:F};}
function impToolPolys(P,mat){
 const V=(a,b,h)=>[P.c[0]+P.t1[0]*a+P.t2[0]*b+P.n[0]*h,
                   P.c[1]+P.t1[1]*a+P.t2[1]*b+P.n[1]*h,
                   P.c[2]+P.t1[2]*a+P.t2[2]*b+P.n[2]*h];
 const out=[];
 const add=vs=>{const pl=csgPlane(vs);
  if(pl)out.push({v:vs,uv:vs.map(()=>[0,0]),m:mat,pl:pl});};
 if(P.shape==='dia'){
  // kosoctvercovy hranol: prurez je kosoctverc s vrcholy na osach (sirka/vyska
  // jsou uhlopricky), vytazeny po normale - jako zub drticky
  const s=P.hw,u=P.hv,h=P.hn;
  const c=[[s,0,-h],[0,u,-h],[-s,0,-h],[0,-u,-h],
           [s,0,h],[0,u,h],[-s,0,h],[0,-u,h]].map(q=>V(q[0],q[1],q[2]));
  for(const [i,j,k,l] of [[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]])
   add([c[i],c[j],c[k],c[l]]);}
 else if(P.shape==='box'){
  const s=P.hw,u=P.hv,h=P.hn;
  const c=[[-s,-u,-h],[s,-u,-h],[s,u,-h],[-s,u,-h],
           [-s,-u,h],[s,-u,h],[s,u,h],[-s,u,h]].map(q=>V(q[0],q[1],q[2]));
  for(const [i,j,k,l] of [[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]])
   add([c[i],c[j],c[k],c[l]]);}
 else if(P.shape==='cyl'){
  const N=Math.max(6,Math.round(P.seg||24)),h=P.hn;
  const ring=hh=>{const r=[];
   for(let i=0;i<N;i++){const a=i/N*2*Math.PI;r.push(V(Math.cos(a)*P.hw,Math.sin(a)*P.hv,hh));}
   return r;};
  const lo=ring(-h),hi=ring(h);
  for(let i=0;i<N;i++){const j=(i+1)%N;add([lo[i],lo[j],hi[j],hi[i]]);}
  add(hi.slice());
  add(lo.slice().reverse());}
 else{
  const LO=Math.max(6,Math.round(P.seg||24)),LA=Math.max(4,Math.round(LO/2));
  const pt=(li,lo)=>{const th=-Math.PI/2+li/LA*Math.PI,ph=lo/LO*2*Math.PI;
   return V(Math.cos(th)*Math.cos(ph)*P.hw,Math.cos(th)*Math.sin(ph)*P.hv,Math.sin(th)*P.hn);};
  for(let li=0;li<LA;li++)for(let lo=0;lo<LO;lo++){
   const p00=pt(li,lo),p10=pt(li,lo+1),p11=pt(li+1,lo+1),p01=pt(li+1,lo);
   if(li===0)add([p00,p11,p01]);
   else if(li===LA-1)add([p00,p10,p11]);
   else add([p00,p10,p11,p01]);}}
 return out;}
// ---- uklid koplanarnich trisek (stejny algoritmus jako tools/optimize_json.py) ----
function earClip2D(ring){
 const idx=[...Array(ring.length).keys()],out=[];
 let guard=0;
 while(idx.length>3&&guard++<10000){
  let clipped=false;
  for(let k=0;k<idx.length;k++){
   const i0=idx[(k+idx.length-1)%idx.length],i1=idx[k],i2=idx[(k+1)%idx.length];
   const ax=ring[i0][0],ay=ring[i0][1],bx=ring[i1][0],by=ring[i1][1],cx=ring[i2][0],cy=ring[i2][1];
   if((bx-ax)*(cy-ay)-(by-ay)*(cx-ax)<=1e-16)continue;
   let ok=true;
   for(const j of idx){
    if(j===i0||j===i1||j===i2)continue;
    const px=ring[j][0],py=ring[j][1];
    if((bx-ax)*(py-ay)-(by-ay)*(px-ax)>=-1e-16&&
       (cx-bx)*(py-by)-(cy-by)*(px-bx)>=-1e-16&&
       (ax-cx)*(py-cy)-(ay-cy)*(px-cx)>=-1e-16){ok=false;break;}}
   if(ok){out.push([i0,i1,i2]);idx.splice(k,1);clipped=true;break;}}
  if(!clipped)return null;}
 if(idx.length===3)out.push([idx[0],idx[1],idx[2]]);
 return out;}
function cleanCoplanarMesh(P,F){
 const planeOf=f=>{const a=P[f.v[0]],b=P[f.v[1]],c=P[f.v[2]];
  const cr=cross(sub3(b,a),sub3(c,a)),l=Math.hypot(cr[0],cr[1],cr[2]);
  if(l<2e-12)return null;
  const n=[cr[0]/l,cr[1]/l,cr[2]/l];
  return {n:n,d:dot3(n,a),area:l/2};};
 F=F.filter(f=>planeOf(f));
 let passes=0,changed=true;
 while(changed&&passes<40){
  passes++;changed=false;
  const planes=F.map(planeOf);
  const byEdge={};
  F.forEach((f,fi)=>{for(let k=0;k<3;k++){
   const a=f.v[k],b=f.v[(k+1)%3],key=a<b?a+'_'+b:b+'_'+a;
   (byEdge[key]=byEdge[key]||[]).push(fi);}});
  const uvAt=F.map(f=>{const m={};for(let k=0;k<3;k++)m[f.v[k]]=f.uv[k];return m;});
  const compat=(fi,fj)=>{
   const pi=planes[fi],pj=planes[fj];
   if(!pi||!pj||F[fi].m!==F[fj].m)return false;
   if(1-dot3(pi.n,pj.n)>1e-7||Math.abs(pi.d-pj.d)>2e-7)return false;
   for(const v in uvAt[fi]){const u=uvAt[fi][v],o=uvAt[fj][v];
    if(o&&(Math.abs(u[0]-o[0])>2e-5||Math.abs(u[1]-o[1])>2e-5))return false;}
   return true;};
  const region=new Array(F.length).fill(-1);
  let rid=0;
  for(let seed=0;seed<F.length;seed++){
   if(region[seed]!==-1)continue;
   region[seed]=rid;
   const stack=[seed];
   while(stack.length){const fi=stack.pop(),f=F[fi];
    for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
     for(const fj of byEdge[a<b?a+'_'+b:b+'_'+a])
      if(region[fj]===-1&&compat(fi,fj)){region[fj]=rid;stack.push(fj);}}}
   rid++;}
  const incident={};
  F.forEach((f,fi)=>{for(const v of f.v)(incident[v]=incident[v]||[]).push(fi);});
  const dead=new Set(),added=[],locked=new Set();
  for(const vs in incident){
   const v=+vs,fis=incident[vs];
   if(fis.some(fi=>dead.has(fi)||!planes[fi]))continue;
   const r0=region[fis[0]];
   if(fis.some(fi=>region[fi]!==r0))continue;   // hranicni vrchol - nedotykat
   const nxt={},uvring={};
   let ok=true;
   for(const fi of fis){const f=F[fi],k=f.v.indexOf(v);
    const a=f.v[(k+1)%3],b=f.v[(k+2)%3];
    if(nxt[a]!==undefined){ok=false;break;}
    nxt[a]=b;uvring[a]=f.uv[(k+1)%3];uvring[b]=f.uv[(k+2)%3];}
   if(!ok||Object.keys(nxt).length!==fis.length)continue;
   const start=+Object.keys(nxt)[0],ring=[start];
   for(;;){const cur=nxt[ring[ring.length-1]];
    if(cur===undefined||locked.has(cur)){ok=false;break;}
    if(cur===start)break;
    if(ring.includes(cur)){ok=false;break;}
    ring.push(cur);}
   if(!ok||ring.length!==fis.length||ring.length<3)continue;
   // geometrii smi zmenit jen dokonale rovinny vejir (2 nm)
   let big=fis[0];
   for(const fi of fis)if(planes[fi].area>planes[big].area)big=fi;
   const n=planes[big].n,dpl=planes[big].d;
   if(Math.abs(dot3(n,P[v])-dpl)>2e-9)continue;
   if(ring.some(rv=>Math.abs(dot3(n,P[rv])-dpl)>2e-9))continue;
   const e1=norm3(cross(n,Math.abs(n[1])<0.9?[0,1,0]:[1,0,0])),e2=cross(n,e1);
   const tris=earClip2D(ring.map(rv=>[dot3(P[rv],e1),dot3(P[rv],e2)]));
   if(!tris||tris.length!==ring.length-2)continue;
   for(const [i0,i1,i2] of tris)
    added.push({v:[ring[i0],ring[i1],ring[i2]],
     uv:[uvring[ring[i0]],uvring[ring[i1]],uvring[ring[i2]]],m:F[fis[0]].m});
   for(const fi of fis)dead.add(fi);
   locked.add(v);
   for(const rv of ring)locked.add(rv);
   changed=true;}
  if(changed)F=F.filter((_,fi)=>!dead.has(fi)).concat(added);}
 const remap={},NP=[];
 for(const f of F)f.v=f.v.map(i=>{
  if(remap[i]===undefined){remap[i]=NP.length;NP.push(P[i]);}
  return remap[i];});
 return {p:NP,f:F};}
function meshVolumeArea(P,F){
 let v=0,a=0;
 for(const f of F){const p0=P[f.v[0]],p1=P[f.v[1]],p2=P[f.v[2]];
  const cr=cross(sub3(p1,p0),sub3(p2,p0));
  a+=Math.hypot(cr[0],cr[1],cr[2])/2;
  v+=dot3(p0,cross(p1,p2))/6;}
 return [v,a];}
function cleanCoplanar(){
 const [v0,a0]=meshVolumeArea(pts,faces);
 const r=cleanCoplanarMesh(pts.map(p=>[...p]),
  faces.map(f=>({v:[...f.v],uv:f.uv.map(u=>[u[0],u[1]]),m:f.m})));
 if(!r||!r.f.length)return;
 const [v1,a1]=meshVolumeArea(r.p,r.f);
 // stejna brana jako tools/optimize_json.py: pod kvantizaci float32 v bake
 if(Math.abs(v1-v0)/Math.max(Math.abs(v0),1e-12)>2e-8||
    Math.abs(a1-a0)/Math.max(a0,1e-12)>2e-8)return;
 pts=r.p;faces=r.f;}
function applyPolys(out){
 const r=polysToMesh(out);
 pts=r.p;faces=r.f;
 cleanCoplanar();
 buildAdj();selF.clear();selV.clear();selEdge=null;rebuild();drawTex();}
function imprint(hit){
 const P=impParams(hit);
 const op=document.getElementById('impOp').value;
 snap();
 const out=csgOp(faces.map(facePoly).filter(Boolean),impToolPolys(P,activeMat),op);
 if(!out.length){undoStack.pop();alert('CSG nevrátilo žádné plochy.');return;}
 applyPolys(out);}
function joinSel(){
 if(!selF.size){alert('Nejdřív vyber kus (Ctrl+klik = ostrov, dvojklik = celý kus).');return;}
 if(selF.size===faces.length){alert('Je vybraná celá síť, není co s čím sloučit.');return;}
 snap();
 const sel=[],rest=[];
 faces.forEach((f,fi)=>{const p=facePoly(f);
  if(p)(selF.has(fi)?sel:rest).push(p);});
 const out=csgOp(rest,sel,'uni');
 if(!out.length){undoStack.pop();alert('CSG nevrátilo žádné plochy.');return;}
 applyPolys(out);}
document.getElementById('meshJoin').onclick=joinSel;

// ---- REZ (nacrt polygonu + vytlaceni) ----
function polyDist(p2){ // vzdalenost od hranice polygonu + znamenko (uvnitr <0)
 const P=sketch.p2,n=P.length;
 let dmin=1e9,inside=false;
 for(let i=0,j=n-1;i<n;j=i++){
  const xi=P[i][0],yi=P[i][1],xj=P[j][0],yj=P[j][1];
  if(((yi>p2[1])!==(yj>p2[1]))&&(p2[0]<(xj-xi)*(p2[1]-yi)/(yj-yi)+xi))inside=!inside;
  const dx=xj-xi,dy=yj-yi,L2=dx*dx+dy*dy||1e-12;
  let t=((p2[0]-xi)*dx+(p2[1]-yi)*dy)/L2;t=Math.max(0,Math.min(1,t));
  dmin=Math.min(dmin,Math.hypot(xi+t*dx-p2[0],yi+t*dy-p2[1]));}
 return inside?-dmin:dmin;}
function cutApply(sign){
 if(!sketch||sketch.p2.length<3)return;
 snap();
 const dp=document.getElementById('cutDp').value/1000;
 const o=sketch.o,n=sketch.n,e1=sketch.e1,e2=sketch.e2;
 // bbox nacrtu -> minLen
 let bb=0;
 for(const p of sketch.p2)bb=Math.max(bb,Math.abs(p[0]),Math.abs(p[1]));
 const minLen=Math.max(0.002,Math.min(0.01,bb/8));
 function loc(p){const q=sub3(p,o);
  return [dot3(q,e1),dot3(q,e2),dot3(q,n)];}
 refine(f=>{
  let anyNear=false,anyIn=false,anyOut=false;
  for(const vi of f.v){const l=loc(pts[vi]);
   if(Math.abs(l[2])>Math.max(dp,0.01)+0.005)return false;
   const d=polyDist([l[0],l[1]]);
   if(Math.abs(d)<minLen*2)anyNear=true;
   if(d<0)anyIn=true;else anyOut=true;}
  return anyNear||(anyIn&&anyOut);},minLen,6);
 for(let vi=0;vi<pts.length;vi++){
  const l=loc(pts[vi]);
  if(Math.abs(l[2])>0.004)continue;      // jen body na rovine nacrtu
  const d=polyDist([l[0],l[1]]);
  if(d>=0)continue;
  if(sign>0){ // ven
   pts[vi][0]+=n[0]*dp;pts[vi][1]+=n[1]*dp;pts[vi][2]+=n[2]*dp;}
  else{      // dovnitr: bliz k hranici = stena, jinak dno
   if(-d<dp){ // presun na hranici v rovine
    // najdi nejblizsi bod hranice
    const P=sketch.p2;let bx=0,by=0,bd=1e9;
    for(let i=0,j=P.length-1;i<P.length;j=i++){
     const xi=P[i][0],yi=P[i][1],xj=P[j][0],yj=P[j][1];
     const dx=xj-xi,dy=yj-yi,L2=dx*dx+dy*dy||1e-12;
     let t=((l[0]-xi)*dx+(l[1]-yi)*dy)/L2;t=Math.max(0,Math.min(1,t));
     const qx=xi+t*dx,qy=yi+t*dy,dd=Math.hypot(qx-l[0],qy-l[1]);
     if(dd<bd){bd=dd;bx=qx;by=qy;}}
    pts[vi]=[o[0]+bx*e1[0]+by*e2[0]+n[0]*l[2],
             o[1]+bx*e1[1]+by*e2[1]+n[1]*l[2],
             o[2]+bx*e1[2]+by*e2[2]+n[2]*l[2]];}
   else{
    pts[vi][0]-=n[0]*dp;pts[vi][1]-=n[1]*dp;pts[vi][2]-=n[2]*dp;}}}
 sketch=null;buildAdj();rebuild();}

// ---- primitivy (od nuly) ----
// seed=true zaradi i uz existujici body, takze se nove svari s temi na miste;
// bez toho by zrcadleni nechalo na svu dvojici nesvarenych vrcholu
function weldMap(seed){const map={};
 if(seed)for(let i=0;i<pts.length;i++){const p=pts[i];
  map[p[0].toFixed(5)+'_'+p[1].toFixed(5)+'_'+p[2].toFixed(5)]=i;}
 return function(x,y,z){
 const k=x.toFixed(5)+'_'+y.toFixed(5)+'_'+z.toFixed(5);
 if(map[k]===undefined){pts.push([x,y,z]);map[k]=pts.length-1;}
 return map[k];};}
function addPrim(kind){
 snap();
 const c=[cam.cx,cam.cy,cam.cz],s=0.05,mi=activeMat;
 const V=weldMap();
 function quad(a,b,cc,d,uva,uvb,uvc,uvd){
  faces.push({v:[a,b,cc],uv:[uva,uvb,uvc],m:mi});
  faces.push({v:[a,cc,d],uv:[uva,uvc,uvd],m:mi});}
 if(kind==='box'){
  const SEG=1;   // kazda strana = jedna cela plocha; zjemnis tlacitkem Zjemnit
  const bases=[[[0,0,1],[1,0,0],[0,1,0]],[[0,0,-1],[-1,0,0],[0,1,0]],
               [[1,0,0],[0,0,-1],[0,1,0]],[[-1,0,0],[0,0,1],[0,1,0]],
               [[0,1,0],[1,0,0],[0,0,-1]],[[0,-1,0],[1,0,0],[0,0,1]]];
  for(const [n,e1,e2] of bases){
   for(let i=0;i<SEG;i++)for(let j=0;j<SEG;j++){
    const a0=-s+2*s*i/SEG,a1=-s+2*s*(i+1)/SEG,b0=-s+2*s*j/SEG,b1=-s+2*s*(j+1)/SEG;
    const P=(a,b)=>V(c[0]+n[0]*s+e1[0]*a+e2[0]*b, c[1]+n[1]*s+e1[1]*a+e2[1]*b, c[2]+n[2]*s+e1[2]*a+e2[2]*b);
    const va=(a,b)=>[(a+s)/(2*s),1-(b+s)/(2*s)];
    quad(P(a0,b0),P(a1,b0),P(a1,b1),P(a0,b1),va(a0,b0),va(a1,b0),va(a1,b1),va(a0,b1));}}}
 else if(kind==='cyl'||kind==='hex'){
  const SEG=kind==='hex'?6:16,RG=1,R=s,H=s*1.4;
  for(let i=0;i<SEG;i++)for(let j=0;j<RG;j++){
   const a0=i/SEG*Math.PI*2,a1=(i+1)/SEG*Math.PI*2;
   const y0=-H+2*H*j/RG,y1=-H+2*H*(j+1)/RG;
   const P=(a,y)=>V(c[0]+R*Math.cos(a),c[1]+y,c[2]+R*Math.sin(a));
   quad(P(a0,y0),P(a1,y0),P(a1,y1),P(a0,y1),
    [i/SEG,1-(y0+H)/(2*H)],[(i+1)/SEG,1-(y0+H)/(2*H)],[(i+1)/SEG,1-(y1+H)/(2*H)],[i/SEG,1-(y1+H)/(2*H)]);}
  for(const sgn of [1,-1]){
   const cy=V(c[0],c[1]+sgn*H,c[2]);
   for(let i=0;i<SEG;i++){
    const a0=i/SEG*Math.PI*2,a1=(i+1)/SEG*Math.PI*2;
    const p0=V(c[0]+s*Math.cos(a0),c[1]+sgn*H,c[2]+s*Math.sin(a0));
    const p1=V(c[0]+s*Math.cos(a1),c[1]+sgn*H,c[2]+s*Math.sin(a1));
    const t=sgn>0?[cy,p0,p1]:[cy,p1,p0];
    faces.push({v:t,uv:[[0.5,0.5],[0.5+0.5*Math.cos(a0),0.5+0.5*Math.sin(a0)],
     [0.5+0.5*Math.cos(a1),0.5+0.5*Math.sin(a1)]],m:mi});}}}
 else if(kind==='sphere'){
  const LA=10,LO=14,R=s*1.2;
  const P=(la,lo)=>{const th=la/LA*Math.PI,ph=lo/LO*Math.PI*2;
   return V(c[0]+R*Math.sin(th)*Math.cos(ph),c[1]+R*Math.cos(th),c[2]+R*Math.sin(th)*Math.sin(ph));};
  for(let la=0;la<LA;la++)for(let lo=0;lo<LO;lo++){
   const uvf=(la,lo)=>[lo/LO,la/LA];
   const a=P(la,lo),b=P(la,lo+1),cc=P(la+1,lo+1),d=P(la+1,lo);
   if(la>0)faces.push({v:[a,b,cc],uv:[uvf(la,lo),uvf(la,lo+1),uvf(la+1,lo+1)],m:mi});
   if(la<LA-1)faces.push({v:[a,cc,d],uv:[uvf(la,lo),uvf(la+1,lo+1),uvf(la+1,lo)],m:mi});}}
 else if(kind==='cone'){
  const SEG=16,R=s,H=s*1.4;
  const ap=V(c[0],c[1]+H,c[2]);
  const cb=V(c[0],c[1]-H,c[2]);
  for(let i=0;i<SEG;i++){
   const a0=i/SEG*Math.PI*2,a1=(i+1)/SEG*Math.PI*2;
   const p0=V(c[0]+R*Math.cos(a0),c[1]-H,c[2]+R*Math.sin(a0));
   const p1=V(c[0]+R*Math.cos(a1),c[1]-H,c[2]+R*Math.sin(a1));
   faces.push({v:[p0,p1,ap],uv:[[i/SEG,1],[(i+1)/SEG,1],[(i+0.5)/SEG,0]],m:mi});
   faces.push({v:[cb,p1,p0],uv:[[0.5,0.5],
    [0.5+0.5*Math.cos(a1),0.5+0.5*Math.sin(a1)],[0.5+0.5*Math.cos(a0),0.5+0.5*Math.sin(a0)]],m:mi});}}
 else if(kind==='pyr'){
  const R=s*1.2,H=s*1.4;
  const ap=V(c[0],c[1]+H,c[2]);
  const b=[V(c[0]-R,c[1]-H,c[2]-R),V(c[0]+R,c[1]-H,c[2]-R),
           V(c[0]+R,c[1]-H,c[2]+R),V(c[0]-R,c[1]-H,c[2]+R)];
  for(let i=0;i<4;i++){
   const j=(i+1)%4;
   faces.push({v:[b[i],b[j],ap],uv:[[0,1],[1,1],[0.5,0]],m:mi});}
  quad(b[3],b[2],b[1],b[0],[0,1],[1,1],[1,0],[0,0]);}
 else if(kind==='wedge'){
  const X=s*1.4,Y=s,Z=s;
  const A=V(c[0]-X,c[1]-Y,c[2]-Z),B2=V(c[0]+X,c[1]-Y,c[2]-Z),
        C2=V(c[0]+X,c[1]-Y,c[2]+Z),D2=V(c[0]-X,c[1]-Y,c[2]+Z),
        E2=V(c[0]-X,c[1]+Y,c[2]-Z),F2=V(c[0]-X,c[1]+Y,c[2]+Z);
  quad(D2,C2,B2,A,[0,1],[1,1],[1,0],[0,0]);                 // dno
  faces.push({v:[A,B2,E2],uv:[[0,1],[1,1],[0,0]],m:mi});    // zadni trojuhelnik
  faces.push({v:[D2,F2,C2],uv:[[0,1],[0,0],[1,1]],m:mi});   // predni trojuhelnik
  quad(B2,C2,F2,E2,[0,1],[1,1],[1,0],[0,0]);                // sikma plocha
  quad(A,E2,F2,D2,[0,1],[0,0],[1,0],[1,1]);                 // leva stena
 }
 else if(kind==='tube'){
  const SEG=16,R=s,r2=s*0.55,H=s*1.2;
  for(let i=0;i<SEG;i++){
   const a0=i/SEG*Math.PI*2,a1=(i+1)/SEG*Math.PI*2;
   const u0=i/SEG,u1=(i+1)/SEG;
   const O=(a,y)=>V(c[0]+R*Math.cos(a),c[1]+y,c[2]+R*Math.sin(a));
   const I=(a,y)=>V(c[0]+r2*Math.cos(a),c[1]+y,c[2]+r2*Math.sin(a));
   quad(O(a0,-H),O(a1,-H),O(a1,H),O(a0,H),[u0,1],[u1,1],[u1,0],[u0,0]);   // vnejsi
   quad(I(a0,H),I(a1,H),I(a1,-H),I(a0,-H),[u0,0],[u1,0],[u1,1],[u0,1]);   // vnitrni
   quad(O(a0,H),O(a1,H),I(a1,H),I(a0,H),[u0,0],[u1,0],[u1,0.3],[u0,0.3]); // horni prstenec
   quad(I(a0,-H),I(a1,-H),O(a1,-H),O(a0,-H),[u0,0.7],[u1,0.7],[u1,1],[u0,1]);}} // dolni
 else{ // deska
  const SEG=1,S2=s*1.6;
  for(let i=0;i<SEG;i++)for(let j=0;j<SEG;j++){
   const x0=-S2+2*S2*i/SEG,x1=-S2+2*S2*(i+1)/SEG,z0=-S2+2*S2*j/SEG,z1=-S2+2*S2*(j+1)/SEG;
   const P=(x,z)=>V(c[0]+x,c[1],c[2]+z);
   const uvf=(x,z)=>[(x+S2)/(2*S2),(z+S2)/(2*S2)];
   quad(P(x0,z0),P(x1,z0),P(x1,z1),P(x0,z1),uvf(x0,z0),uvf(x1,z0),uvf(x1,z1),uvf(x0,z1));}}
 buildAdj();rebuild();}
async function newScene(){
 if(!await dzConfirm('Smazat celý model a začít od nuly?','Nová scéna'))return;
 snap();pts=[];faces=[];selF.clear();selV.clear();sceneName=null;
 buildAdj();rebuild();drawTex();}
function loadEmbedded(){
 if(!MESH.pts||!MESH.pts.length){alert('V tomhle editoru není vložený žádný model.');return;}
 snap();
 sceneName=MESH_NAME;
 if(!materials[0].img)loadMatImage(0,EMBED_TEX);   // textura patri k vlozenemu modelu
 const base=pts.length, f0=faces.length;
 for(const p of MESH.pts)pts.push([p[0],p[1],p[2]]);
 for(const f of MESH.faces)
  faces.push({v:f.v.map(v=>base+v),uv:f.uv.map(t=>[t[0],t[1]]),m:f.m===undefined?0:f.m});
 selF.clear();selV.clear();
 for(let k=f0;k<faces.length;k++)selF.add(k);
 buildAdj();rebuild();drawTex();}
document.getElementById('embed').onclick=loadEmbedded;

// ---- mys ----
let drag=null;
cv.addEventListener('contextmenu',e=>e.preventDefault());
cv.addEventListener('dblclick',e=>{
 if(tool!=='sel')return;
 const hit=hitMesh(ray(e));
 if(!hit)return;
 if(!e.shiftKey){selF.clear();selV.clear();}
 for(const i of floodIsland(hit.fi))selF.add(i);
 rebuild();drawTex();});
cv.addEventListener('mousedown',e=>{
 if(e.button===0){
  if((tool==='sel'||tool==='tex')&&(selF.size||selV.size)){
   const ah=gizmoHit(e);
   if(ah===3){snap();
    giz={uniform:true,g:gizmoPos(),x0:e.clientX,
         orig:[...selVerts()].map(vi=>[vi,[...pts[vi]]])};
    return;}
   if(ah>=0){
    const r=ray(e),g=gizmoPos(),s0=axisParam(r,g,AXES[ah]);
    if(s0!==null){snap();
     const orig=[...selVerts()].map(vi=>[vi,[...pts[vi]]]);
     const bbMin=[1e9,1e9,1e9];
     for(const [_vi,p0] of orig)for(let k=0;k<3;k++)bbMin[k]=Math.min(bbMin[k],p0[k]);
     giz={axis:ah,g:g,s0:s0,scale:e.shiftKey,orig:orig,bbMin:bbMin};
     return;}}}
  const r=ray(e);
  if(tool==='cut'){
   if(!sketch){const hit=hitMesh(r);
    if(!hit)return;
    let t1=norm3(cross(hit.n,Math.abs(hit.n[1])<0.9?[0,1,0]:[1,0,0]));
    sketch={o:hit.p,n:hit.n,e1:t1,e2:cross(hit.n,t1),p2:[[0,0]]};}
   else{
    const denom=dot3(r.d,sketch.n);
    if(Math.abs(denom)<1e-9)return;
    const tt=(dot3(sketch.o,sketch.n)-dot3(r.o,sketch.n))/denom;
    const hp=[r.o[0]+r.d[0]*tt,r.o[1]+r.d[1]*tt,r.o[2]+r.d[2]*tt];
    const q=sub3(hp,sketch.o);
    sketch.p2.push([dot3(q,sketch.e1),dot3(q,sketch.e2)]);}
   render();return;}
  const hit=hitMesh(r);
  if(tool==='sel'){
   if(!e.shiftKey){selF.clear();selV.clear();selEdge=null;}
   if(e.ctrlKey&&hit){for(const i of floodIsland(hit.fi))selF.add(i);
    rebuild();drawTex();return;}
   if(e.altKey&&hit){for(const i of floodSmooth(hit.fi))selF.add(i);
    rebuild();drawTex();return;}
   if(selMode==='obj'){
    if(hit)for(const i of floodObject(hit.fi))selF.add(i);
    rebuild();drawTex();return;}
   const ch=selMode==='face'?null:(hoverEdge||pickEdgeChain(e));
   if(ch){selEdge=ch;for(const v of ch.verts)selV.add(v);}
   else if(hit&&selMode!=='edge'){const pl=floodPlane(hit.fi);for(const i of pl)selF.add(i);}
   rebuild();drawTex();return;}
  if(!hit){if(tool==='tex'&&!e.shiftKey){selF.clear();selV.clear();rebuild();drawTex();}return;}
  if(tool==='tex'){
   const pl=e.altKey?floodSmooth(hit.fi):floodPlane(hit.fi);
   if(!e.shiftKey){selF.clear();selV.clear();}
   for(const i of pl)selF.add(i);
   rebuild();drawTex();return;}
  if(tool==='imp'){imprint(hit);return;}
  snap();
  stroke={h0:hit.p,n0:hit.n,plane:{n:r.vm.fwd.map(v=>-v),d:0},grab:null};
  stroke.plane.d=dot3(stroke.plane.n,hit.p);
  if(tool==='grab'){stroke.grab=[];
   for(let vi=0;vi<pts.length;vi++){
    const d=Math.hypot(pts[vi][0]-hit.p[0],pts[vi][1]-hit.p[1],pts[vi][2]-hit.p[2]);
    const w=falloff(d);
    if(w)stroke.grab.push([vi,w,[pts[vi][0],pts[vi][1],pts[vi][2]]]);}
   if(liveMirror()){
    const a=mirrorAxis(), cc=mirrorCoord();
    const mp=mirrorPt(hit.p,a,cc===null?modelMid(a):cc);
    const taken=new Set(stroke.grab.map(g=>g[0]));
    stroke.mirAx=a;stroke.grabM=[];
    for(let vi=0;vi<pts.length;vi++){
     if(taken.has(vi))continue;      // u roviny by si dva tahy prepisovaly vrchol
     const d=Math.hypot(pts[vi][0]-mp[0],pts[vi][1]-mp[1],pts[vi][2]-mp[2]);
     const w=falloff(d);
     if(w)stroke.grabM.push([vi,w,[pts[vi][0],pts[vi][1],pts[vi][2]]]);}}}
  else applyBrush(hit,r);}
 else{
  if(e.button===2&&tool==='imp'&&!e.shiftKey&&hitMesh(ray(e))){
   drag={x:e.clientX,y:e.clientY,b:2,imp:true};return;}
  drag={x:e.clientX,y:e.clientY,b:e.button,shift:e.shiftKey};}});
addEventListener('mousemove',e=>{
 if(giz){
  if(giz.uniform){
   const f=Math.max(0.02,1+(e.clientX-giz.x0)/150);
   for(const [vi,p0] of giz.orig){
    pts[vi][0]=giz.g[0]+(p0[0]-giz.g[0])*f;
    pts[vi][1]=giz.g[1]+(p0[1]-giz.g[1])*f;
    pts[vi][2]=giz.g[2]+(p0[2]-giz.g[2])*f;}
   rebuild();return;}
  const r=ray(e),s=axisParam(r,giz.g,AXES[giz.axis]);
  if(s!==null){let d=s-giz.s0;const a=AXES[giz.axis];
   // snap: hrana obalky vyberu se prichyti na nasobky kroku
   const S=+document.getElementById('snapSel').value;
   if(S>0&&!giz.scale){
    const t=giz.bbMin[giz.axis]+d;
    d=Math.round(t/S)*S-giz.bbMin[giz.axis];}
   if(giz.scale){
    // pomer vzdalenosti od stredu gizma: nezavisi na zoomu a nemuze ujet o rady
    let f=Math.abs(giz.s0)>1e-4?s/giz.s0:1+d/Math.max(gizmoLen(),1e-6);
    f=Math.max(0.05,Math.min(20,f));
    for(const [vi,p0] of giz.orig){
     for(let k=0;k<3;k++){
      pts[vi][k]=a[k]?giz.g[k]+(p0[k]-giz.g[k])*f:p0[k];}}}
   else for(const [vi,p0] of giz.orig){
    pts[vi][0]=p0[0]+a[0]*d;pts[vi][1]=p0[1]+a[1]*d;pts[vi][2]=p0[2]+a[2]*d;}
   rebuild();}
  return;}
 if(stroke){const r=ray(e);applyBrush(hitMesh(r),r);return;}
 if(drag){
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(drag.imp){impRot+=dx*0.01;drag.x=e.clientX;drag.y=e.clientY;render();return;}
  if(drag.b===2&&!drag.shift){cam.yaw-=dx*0.008;cam.pitch=Math.max(-1.5,Math.min(1.5,cam.pitch+dy*0.008));}
  else{const s=cam.dist*0.0015,vm=viewMat();
   cam.cx-=vm.right[0]*dx*s;cam.cy+=dy*s;cam.cz-=vm.right[2]*dx*s;}
  drag.x=e.clientX;drag.y=e.clientY;render();return;}
 if(e.target===cv){
  hover=hitMesh(ray(e));
  hoverEdge=(tool==='sel'&&selMode!=='face'&&selMode!=='obj')?pickEdgeChain(e):null;
  render();}});
addEventListener('mouseup',()=>{stroke=null;drag=null;giz=null;});
cv.addEventListener('wheel',e=>{
 if(e.ctrlKey||e.deltaMode!==0){// pinch (ctrlKey) nebo krokove kolecko mysi = zoom
  cam.dist*=Math.exp(e.deltaMode===0?e.deltaY*0.01:Math.sign(e.deltaY)*0.1);
  cam.dist=Math.max(0.02,Math.min(10,cam.dist));}
 else{// dvouprsty swipe na touchpadu = orbit, znamenka pro natural scrolling
  cam.yaw+=e.deltaX*0.005;
  cam.pitch=Math.max(-1.5,Math.min(1.5,cam.pitch-e.deltaY*0.005));}
 render();e.preventDefault();},{passive:false});
addEventListener('resize',render);

// ---- UI ----
let selMode='auto';   // auto | face | edge | obj - co smi plain klik oznacit
for(const [id,mo] of [['selMA','auto'],['selMF','face'],['selME','edge'],['selMO','obj']])
 document.getElementById(id).onclick=function(){selMode=mo;
  for(const bid of ['selMA','selMF','selME'])
   document.getElementById(bid).classList.toggle('on',bid===id);
  hoverEdge=null;render();};
for(const [id,t] of [['tGrab','grab'],['tPull','pull'],['tPush','push'],['tSmooth','smooth'],
                     ['tSel','sel'],['tTex','tex'],['tImp','imp'],['tCut','cut']])
 document.getElementById(id).onclick=function(){tool=t;
  document.querySelectorAll('.tools button').forEach(b=>b.classList.remove('on'));
  this.classList.add('on');
  document.getElementById('selCtl').style.display=(t==='sel')?'block':'none';
  document.getElementById('impCtl').style.display=(t==='imp')?'block':'none';
  document.getElementById('cutCtl').style.display=(t==='cut')?'block':'none';
  document.getElementById('brushCtl').style.display=['grab','pull','push','smooth'].includes(t)?'block':'none';
  if(t!=='cut')sketch=null;
  hoverEdge=null;
  render();};
document.getElementById('rad').oninput=function(){radius=this.value/1000;
 document.getElementById('radV').textContent=this.value;render();};
document.getElementById('str').oninput=function(){strength=this.value/100;
 document.getElementById('strV').textContent=this.value;};
for(const [sl,lb] of [['impW','impWV'],['impH','impHV'],['impD','impDV'],['impN','impNV']])
 document.getElementById(sl).oninput=function(){
  document.getElementById(lb).textContent=this.value;render();};
document.getElementById('cutDp').oninput=function(){
 document.getElementById('cutDpV').textContent=this.value;};
document.getElementById('cutOut').onclick=()=>cutApply(1);
document.getElementById('cutIn').onclick=()=>cutApply(-1);
document.getElementById('cutCancel').onclick=()=>{sketch=null;render();};
document.getElementById('wire').onclick=function(){wire=!wire;this.classList.toggle('on',wire);rebuild();};
document.getElementById('grid').onclick=function(){gridOn=!gridOn;this.classList.toggle('on',gridOn);render();};
// ---- orbit: kamera pomalu koluje kolem modelu ----
let orbitOn=false, orbitPrev=null;
function orbitTick(ts){
 if(!orbitOn)return;
 if(orbitPrev!==null){cam.yaw+=(ts-orbitPrev)*0.00025;render();}   // otacka ~25 s
 orbitPrev=ts;
 requestAnimationFrame(orbitTick);}
document.getElementById('orbitBtn').onclick=function(){
 orbitOn=!orbitOn;this.classList.toggle('on',orbitOn);orbitPrev=null;
 if(orbitOn)requestAnimationFrame(orbitTick);};
// rucni rotace kamery (RMB) orbit vypne, at se neperou o yaw
cv.addEventListener('mousedown',e=>{
 if(orbitOn&&e.button===2){orbitOn=false;orbitPrev=null;
  document.getElementById('orbitBtn').classList.remove('on');}});
document.getElementById('undo').onclick=undo;
document.getElementById('meshUp').onclick=subdivideSel;
document.getElementById('meshDn').onclick=simplifySel;
function extrudeSel(){
 if(!selF.size){alert('Nejdřív vyber plochu (nástroj Vybrat/Textura).');return;}
 snap();
 // prumerna normala vyberu
 let n=[0,0,0];
 for(const fi of selF){const fn=faceNormal(faces[fi]);n[0]+=fn[0];n[1]+=fn[1];n[2]+=fn[2];}
 n=norm3(n);
 const d0=0.005;   // vychozi vytazeni 5 mm, dal tahnes gizmem
 // duplikace vrcholu vyberu
 const map={};
 function dup(vi){
  if(map[vi]===undefined){
   pts.push([pts[vi][0]+n[0]*d0,pts[vi][1]+n[1]*d0,pts[vi][2]+n[2]*d0]);
   map[vi]=pts.length-1;}
  return map[vi];}
 // obvodove hrany = hrany patrici prave jedne vybrane face
 const cnt={};
 for(const fi of selF){const f=faces[fi];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;cnt[key]=(cnt[key]||0)+1;}}
 // steny po obvodu (orientovane hrany, sliver UV)
 for(const fi of [...selF]){const f=faces[fi];
  for(let k=0;k<3;k++){const a=f.v[k],b=f.v[(k+1)%3];
   const key=a<b?a+'_'+b:b+'_'+a;
   if(cnt[key]!==1)continue;
   const a2=dup(a),b2=dup(b);
   const ua=f.uv[k],ub=f.uv[(k+1)%3];
   faces.push({v:[a,b,b2],uv:[ua,ub,ub],m:f.m});
   faces.push({v:[a,b2,a2],uv:[ua,ub,ua],m:f.m});}}
 // vybrane facy presunout na nove vrcholy (cap zustava vybrany)
 for(const fi of selF){const f=faces[fi];
  f.v=f.v.map(dup);}
 selV.clear();
 for(const fi of selF)for(const vi of faces[fi].v)selV.add(vi);
 buildAdj();rebuild();drawTex();}
document.getElementById('meshExt').onclick=extrudeSel;

// ---- zkoseni / zaobleni hrany ----
let selEdge=null;  // posledni kliknuty retez hran {verts,pairs}
function bevelChain(P,F,pairs,w,k){
 const edgeKey=(a,b)=>a<b?a+'_'+b:b+'_'+a;
 const adjV={};
 for(const [a,b] of pairs){(adjV[a]=adjV[a]||[]).push(b);(adjV[b]=adjV[b]||[]).push(a);}
 const ends=Object.keys(adjV).map(Number).filter(v=>adjV[v].length===1);
 if(ends.length!==2)return 'vyber otevreny (nekruhovy) retez hran';
 const order=[ends[0]];
 for(;;){const cur=order[order.length-1],prev=order[order.length-2];
  const nx=(adjV[cur]||[]).find(x=>x!==prev);
  if(nx===undefined)break;
  order.push(nx);}
 const chainSet=new Set(order);
 const chainEdges=new Set(pairs.map(([a,b])=>edgeKey(a,b)));
 const touch=[],perEdge={};
 F.forEach((f,fi)=>{let t=false;
  for(let j=0;j<3;j++){if(chainSet.has(f.v[j]))t=true;
   const key=edgeKey(f.v[j],f.v[(j+1)%3]);
   if(chainEdges.has(key))(perEdge[key]=perEdge[key]||[]).push(fi);}
  if(t)touch.push(fi);});
 for(const key of chainEdges)
  if((perEdge[key]||[]).length!==2)return 'hrana nema prave 2 plochy (neni manifold)';
 // strany: soubezny BFS z obou ploch prvni hrany pres sdilene ne-retezove hrany
 const byEdge={};
 for(const fi of touch){const f=F[fi];
  for(let j=0;j<3;j++){const key=edgeKey(f.v[j],f.v[(j+1)%3]);
   if(!chainEdges.has(key))(byEdge[key]=byEdge[key]||[]).push(fi);}}
 const firstKey=edgeKey(order[0],order[1]);
 const flood=seed=>{const d={};d[seed]=0;const q=[seed];
  while(q.length){const fi=q.shift(),f=F[fi];
   for(let j=0;j<3;j++)for(const nf of byEdge[edgeKey(f.v[j],f.v[(j+1)%3])]||[])
    if(d[nf]===undefined){d[nf]=d[fi]+1;q.push(nf);}}
  return d;};
 const dl=flood(perEdge[firstKey][0]),dr=flood(perEdge[firstKey][1]);
 const side={};
 for(const fi of touch){const l=dl[fi]??1e9,r=dr[fi]??1e9;side[fi]=l<=r?'L':'R';}
 const fN=f=>{const a=P[f.v[0]],b=P[f.v[1]],c=P[f.v[2]];return norm3(cross(sub3(b,a),sub3(c,a)));};
 const vFaces={};
 for(const fi of touch)for(const v of F[fi].v)if(chainSet.has(v))(vFaces[v]=vFaces[v]||[]).push(fi);
 // geometrie vsech radku se pocita drive, nez se cokoli pohne
 const rowGeo=[];
 for(let i=0;i<order.length;i++){const vi=order[i];
  const t=norm3(sub3(P[order[Math.min(i+1,order.length-1)]],P[order[Math.max(i-1,0)]]));
  const sideDir=s=>{let n=[0,0,0],c=[0,0,0],m=0;
   for(const fi of vFaces[vi]||[]){if(side[fi]!==s)continue;
    const fn=fN(F[fi]);n=[n[0]+fn[0],n[1]+fn[1],n[2]+fn[2]];m++;
    for(const v of F[fi].v)for(let a=0;a<3;a++)c[a]+=P[v][a]/3;}
   if(!m)return null;
   let d=norm3(cross(norm3(n),t));
   const cd=sub3([c[0]/m,c[1]/m,c[2]/m],P[vi]);
   if(dot3(d,cd)<0)d=[-d[0],-d[1],-d[2]];
   return d;};
  const l=sideDir('L'),r=sideDir('R');
  if(!l||!r)return 'u vrcholu retezu chybi plochy na jedne strane';
  rowGeo.push({vi:vi,
   p0:[P[vi][0]+l[0]*w,P[vi][1]+l[1]*w,P[vi][2]+l[2]*w],
   p2:[P[vi][0]+r[0]*w,P[vi][1]+r[1]*w,P[vi][2]+r[2]*w],
   c:[...P[vi]]});}
 // od tud se meni geometrie: puvodni vrchol = levy kraj radku, oblouk pres puvodni roh
 const rows={};
 for(const g of rowGeo){const row=[g.vi];
  P[g.vi]=g.p0;
  for(let j=1;j<=k;j++){const s=j/k,a=(1-s)*(1-s),b=2*s*(1-s),c=s*s;
   P.push([a*g.p0[0]+b*g.c[0]+c*g.p2[0],a*g.p0[1]+b*g.c[1]+c*g.p2[1],a*g.p0[2]+b*g.c[2]+c*g.p2[2]]);
   row.push(P.length-1);}
  rows[g.vi]=row;}
 const uvOf=(f,vi)=>{for(let j=0;j<3;j++)if(f.v[j]===vi)return f.uv[j];return f.uv[0];};
 for(const fi of touch){const f=F[fi];
  if(side[fi]!=='L')f.v=f.v.map(v=>chainSet.has(v)?rows[v][k]:v);}
 // pas mezi radky; sdilena hrana bezi opacne nez v leve plose
 for(const [a,b] of pairs){const [f1,f2]=perEdge[edgeKey(a,b)];
  const Lf=side[f1]==='L'?f1:f2,f=F[Lf];
  let fwd=false;
  for(let j=0;j<3;j++)if(f.v[j]===a&&f.v[(j+1)%3]===b)fwd=true;
  const ua=uvOf(f,a),A=rows[a],B=rows[b];
  for(let j=0;j<k;j++){
   if(fwd){F.push({v:[B[j],A[j],A[j+1]],uv:[ua,ua,ua],m:f.m});
    F.push({v:[B[j],A[j+1],B[j+1]],uv:[ua,ua,ua],m:f.m});}
   else{F.push({v:[A[j],B[j],B[j+1]],uv:[ua,ua,ua],m:f.m});
    F.push({v:[A[j],B[j+1],A[j+1]],uv:[ua,ua,ua],m:f.m});}}}
 // rohy: useknuty vrchol necha v koncove plose diru podel oblouku - dolepit vejirem
 const rowSet=new Set();
 for(const g of rowGeo)for(const v of rows[g.vi])rowSet.add(v);
 const dir={};
 for(const f of F)for(let j=0;j<3;j++)dir[f.v[j]+'>'+f.v[(j+1)%3]]=f;
 const step={};
 for(const key in dir){const i=key.indexOf('>');const a=+key.slice(0,i),b=+key.slice(i+1);
  if(dir[b+'>'+a]!==undefined)continue;
  if(!(rowSet.has(a)||rowSet.has(b)))continue;
  step[b]=step[b]===undefined?a:-1;}   // -1 = viceznacne, nevyplnovat
 const used=new Set();
 for(const s0 in step){const s=+s0;
  if(used.has(s)||step[s]===-1)continue;
  const loop=[s];let cur=step[s];
  while(cur!==undefined&&cur!==-1&&cur!==s&&loop.length<=k+6){loop.push(cur);cur=step[cur];}
  if(cur!==s||loop.length<3)continue;
  for(const v of loop)used.add(v);
  const bf=dir[loop[1]+'>'+loop[0]];
  const uu=uvOf(bf,loop[0]);
  for(let i=1;i<loop.length-1;i++)F.push({v:[loop[0],loop[i],loop[i+1]],uv:[uu,uu,uu],m:bf.m});}
 return [...rowSet];}
function bevelSel(){
 if(!selEdge||!selEdge.pairs.length){alert('Nejdřív klikni na hranu nástrojem Vybrat.');return;}
 const w=Math.max(0.05,+document.getElementById('bevW').value||2)/1000;
 const k=Math.max(1,Math.min(12,Math.round(+document.getElementById('bevS').value||3)));
 snap();
 const res=bevelChain(pts,faces,selEdge.pairs,w,k);
 if(typeof res==='string'){undoStack.pop();alert('Zkosení: '+res);return;}
 selF.clear();selV.clear();selEdge=null;
 for(const v of res)selV.add(v);
 buildAdj();rebuild();drawTex();}
document.getElementById('meshBev').onclick=bevelSel;
function scaleSel(f){
 const s=selVerts();if(!s.size)return;
 const g=gizmoPos();if(!g)return;
 snap();
 for(const vi of s){
  pts[vi][0]=g[0]+(pts[vi][0]-g[0])*f;
  pts[vi][1]=g[1]+(pts[vi][1]-g[1])*f;
  pts[vi][2]=g[2]+(pts[vi][2]-g[2])*f;}
 rebuild();}
document.getElementById('meshIn').onclick=()=>scaleSel(0.9);
document.getElementById('meshOut').onclick=()=>scaleSel(1.1);
function deleteSel(){
 if(!selF.size&&!selV.size)return;
 snap();
 if(selF.size)faces=faces.filter((_,i)=>!selF.has(i));
 else faces=faces.filter(f=>!f.v.every(vi=>selV.has(vi)));
 selF.clear();selV.clear();buildAdj();rebuild();drawTex();}
document.getElementById('meshDel').onclick=deleteSel;
// Posune vyber tak, aby stred jeho obalky sedel na pocatku. DayZ item ma byt
// vycentrovany kolem originu (geometry LOD ma autocenter=0), takze tohle je
// posledni krok pred bake.
function selToOrigin(){
 const b=selBBox();
 if(!b){alert('Nejdřív vyber (nástroj Vybrat, režim Celý objekt).');return;}
 snap();
 for(const vi of b.s){pts[vi][0]-=b.c[0];pts[vi][1]-=b.c[1];pts[vi][2]-=b.c[2];}
 buildAdj();rebuild();drawTex();
 const f=unitF();
 alert('Posunuto o '+(-b.c[0]*f).toFixed(2)+', '+(-b.c[1]*f).toFixed(2)+', '+
  (-b.c[2]*f).toFixed(2)+' — střed výběru je teď na (0,0,0).');}
document.getElementById('meshOrig').onclick=selToOrigin;
document.getElementById('selAll').onclick=()=>{
 selF.clear();selV.clear();selEdge=null;
 faces.forEach((_,i)=>selF.add(i));
 rebuild();drawTex();};

function mirrorSel(){
 if(!selF.size){alert('Nejdřív vyber facy (nástroj Vybrat).');return;}
 const a=mirrorAxis(), c=mirrorCoord();
 if(c===null){alert('Zvolená rovina se počítá z výběru — vyber facy, nebo zvol střed modelu / nulu.');return;}
 snap();
 const add=weldMap(true);
 const nf=[];
 for(const fi of selF){
  const f=faces[fi];
  const nv=f.v.map(vi=>{const q=mirrorPt(pts[vi],a,c);return add(q[0],q[1],q[2]);});
  if(nv[0]===nv[1]||nv[1]===nv[2]||nv[0]===nv[2])continue;   // faca lezela v rovine
  // zrcadleni obraci orientaci, takze poradi zpet aby normala mirila ven
  nf.push({v:[nv[0],nv[2],nv[1]],uv:[f.uv[0],f.uv[2],f.uv[1]],m:f.m});}
 if(!nf.length){alert('Zrcadlení nic nepřidalo — výběr leží přímo v rovině zrcadlení.');return;}
 const base=faces.length;
 faces=faces.concat(nf);
 selF.clear();selV.clear();
 for(let i=0;i<nf.length;i++)selF.add(base+i);   // nova pulka zustane vybrana
 buildAdj();rebuild();drawTex();}
document.getElementById('meshMir').onclick=mirrorSel;
document.getElementById('matDel').onclick=async()=>{
 if(materials.length<2){alert('Základní materiál nelze smazat.');return;}
 if(!await dzConfirm('Smazat materiál "'+materials[activeMat].name+
  '"? Jeho facy přejdou na materiál 0.','Smazat materiál'))return;
 snap();
 const del=activeMat;
 for(const f of faces){if(f.m===del)f.m=0;else if(f.m>del)f.m--;}
 materials.splice(del,1);
 activeMat=0;refreshMats();fitTex();rebuild();drawTex();};
document.getElementById('pNew').onclick=newScene;
for(const [id,k] of [['pBox','box'],['pCyl','cyl'],['pSph','sphere'],['pPl','plane'],
 ['pCone','cone'],['pPyr','pyr'],['pWedge','wedge'],['pTube','tube'],['pHex','hex']])
 document.getElementById(id).onclick=()=>addPrim(k);

// ---- panel Rozmery (U) ----
let dimOn=false;
function selBBox(){
 const s=selVerts();if(!s.size)return null;
 const mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9];
 for(const vi of s)for(let k=0;k<3;k++){
  mn[k]=Math.min(mn[k],pts[vi][k]);mx[k]=Math.max(mx[k],pts[vi][k]);}
 return {s:s,mn:mn,mx:mx,c:[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2]};}
function unitF(){return 1000/(+document.getElementById('unit').value);}  // m -> jednotka
function updateDims(){
 const el=document.getElementById('dimCtl');
 const bb=selBBox();
 if(!bb||!dimOn){el.style.display='none';return;}
 el.style.display='block';
 const f=unitF();
 const set=(id,v)=>{document.getElementById(id).value=Math.round(v*f*100)/100;};
 set('dimX',bb.mx[0]-bb.mn[0]);set('dimY',bb.mx[1]-bb.mn[1]);set('dimZ',bb.mx[2]-bb.mn[2]);
 set('posX',bb.c[0]);set('posY',bb.c[1]);set('posZ',bb.c[2]);}
function applyDim(axis){
 const bb=selBBox();if(!bb)return;
 const f=unitF();
 const v=+document.getElementById(['dimX','dimY','dimZ'][axis]).value/f;
 const old=bb.mx[axis]-bb.mn[axis];
 if(!(v>0)||old<1e-6){updateDims();return;}
 snap();
 const k=v/old;
 for(const vi of bb.s)pts[vi][axis]=bb.c[axis]+(pts[vi][axis]-bb.c[axis])*k;
 rebuild();}
function applyPos(axis){
 const bb=selBBox();if(!bb)return;
 const f=unitF();
 const v=+document.getElementById(['posX','posY','posZ'][axis]).value/f;
 if(!isFinite(v)){updateDims();return;}
 snap();
 const d=v-bb.c[axis];
 for(const vi of bb.s)pts[vi][axis]+=d;
 rebuild();}
for(let a=0;a<3;a++){
 document.getElementById(['dimX','dimY','dimZ'][a]).onchange=()=>applyDim(a);
 document.getElementById(['posX','posY','posZ'][a]).onchange=()=>applyPos(a);}
document.getElementById('unit').onchange=updateDims;
document.getElementById('rotA').oninput=function(){
 document.getElementById('rotV').textContent=this.value;};
function rotSel(axis){
 const bb=selBBox();if(!bb)return;
 snap();
 const ang=+document.getElementById('rotA').value*Math.PI/180;
 const ca=Math.cos(ang),sa=Math.sin(ang);
 const i=(axis+1)%3,j=(axis+2)%3;
 for(const vi of bb.s){
  const a=pts[vi][i]-bb.c[i],b=pts[vi][j]-bb.c[j];
  pts[vi][i]=bb.c[i]+a*ca-b*sa;
  pts[vi][j]=bb.c[j]+a*sa+b*ca;}
 rebuild();}
document.getElementById('rotX').onclick=()=>rotSel(0);
document.getElementById('rotY').onclick=()=>rotSel(1);
document.getElementById('rotZ').onclick=()=>rotSel(2);
function saveJson(nm){
 const blob=new Blob([JSON.stringify({flipX:true,pts:pts,faces:faces,
  materials:materials.map(m=>({name:m.name,path:m.path}))})],{type:'application/json'});
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);
 a.download=nm.replace(/\.json$/i,'')+'.json';a.click();
 sceneName=nm;rebuild();}
// Ulozit pouzije jmeno, ktere uz scena ma (z importu nebo predchoziho ulozeni),
// a nic se neptá. Zeptá se jen, kdyz zadne jmeno nezna.
document.getElementById('save').onclick=async()=>{
 if(!faces.length){alert('Scéna je prázdná, není co ukládat.');return;}
 let nm=(sceneName||'').replace(/\.(p3d|json)$/i,'');
 if(!nm){nm=await dzPrompt('Název souboru:','model','Uložit');if(nm===null)return;}
 saveJson(nm||'model');};
document.getElementById('saveAs').onclick=async()=>{
 if(!faces.length){alert('Scéna je prázdná, není co ukládat.');return;}
 const nm=await dzPrompt('Název souboru:',
  (sceneName||'model').replace(/\.(p3d|json)$/i,''),'Uložit jako');
 if(nm===null)return;
 saveJson(nm||'model');};
// ---- import MLOD .p3d (prida do scenu, nenahrazuje) ----
// Stejny binarni pruchod jako parse_lods v Pythonu. Cte jen MLOD, tedy zdrojovy
// format - p3d vytazene z PBO jsou ODOL (binarizovane) a maji uplne jinou
// stavbu; ty se do editoru nedostanou a rika se to nahlas.
function parseMlod(buf){
 const dv=new DataView(buf), u8=new Uint8Array(buf);
 const four=o=>String.fromCharCode(u8[o],u8[o+1],u8[o+2],u8[o+3]);
 const head=four(0);
 if(head!=='MLOD')throw new Error('hlavička je "'+head+'", ne MLOD. '+
  (head==='ODOL'?'Tenhle p3d je binarizovaný — potřebuješ zdrojový.':'Není to p3d?'));
 const nlods=dv.getInt32(8,true);
 let i=12;
 const zstr=()=>{let s='';while(u8[i]!==0){s+=String.fromCharCode(u8[i]);i++;}i++;return s;};
 const lods=[];
 for(let L=0;L<nlods;L++){
  if(four(i)!=='P3DM')throw new Error('LOD '+L+' nezačíná P3DM');
  const npts=dv.getInt32(i+12,true),nnorm=dv.getInt32(i+16,true),nfaces=dv.getInt32(i+20,true);
  i+=28;
  const lp=[];
  for(let k=0;k<npts;k++){lp.push([dv.getFloat32(i,true),dv.getFloat32(i+4,true),
                                   dv.getFloat32(i+8,true)]);i+=16;}
  i+=nnorm*12;
  const lf=[];
  for(let k=0;k<nfaces;k++){
   const nv=dv.getInt32(i,true);i+=4;
   const vs=[];
   for(let s=0;s<4;s++){
    const pi=dv.getInt32(i,true),uu=dv.getFloat32(i+8,true),vv=dv.getFloat32(i+12,true);
    i+=16;
    if(s<nv)vs.push([pi,uu,vv]);}
   i+=4;
   const tx=zstr();zstr();
   lf.push([vs,tx]);}
  if(four(i)!=='TAGG')throw new Error('LODu '+L+' chybí TAGG');
  i+=4;
  while(true){i+=1;const nm=zstr();const ln=dv.getInt32(i,true);i+=4+ln;
   if(nm==='#EndOfFile#')break;}
  const res=dv.getFloat32(i,true);i+=4;
  lods.push({pts:lp,faces:lf,res:res});}
 return lods;}
function matNameFor(path,fallback){
 let s=(path||'').split(/[\\\/]/).pop().replace(/\.[^.]*$/,'');
 s=s.replace(/[^A-Za-z0-9_]/g,'');
 if(!s)s=fallback;
 let n=s,k=2;
 while(materials.some(m=>m.name===n))n=s+(k++);
 return n;}
function importP3d(buf,fname){
 const lods=parseMlod(buf);
 const L=lods[0];
 // stejne jako strip_interior: zahodit facy se stejnou trojici indexu (shell)
 const seen=new Set(),fs=[];
 for(const [vs,tx] of L.faces){
  const key=vs.map(v=>v[0]).slice().sort((a,b)=>a-b).join(',');
  if(seen.has(key))continue;seen.add(key);fs.push([vs,tx]);}
 snap();
 const base=pts.length, f0=faces.length;
 for(const p of L.pts)pts.push([-p[0],p[1],p[2]]);   // flipX jako v exportu
 const mmap={},added=[];
 for(const [vs,tx] of fs){
  const path=tx||'';
  if(mmap[path]===undefined){
   let mi=path?materials.findIndex(m=>m.path===path):-1;
   if(mi<0){materials.push({name:matNameFor(path,'imp'),path:path||materials[0].path,
                            img:null,tex:null});
    mi=materials.length-1;added.push(materials[mi].name);}
   mmap[path]=mi;}
  const mi=mmap[path];
  const tt=vs.length===3?[[vs[0],vs[1],vs[2]]]:[[vs[0],vs[1],vs[2]],[vs[0],vs[2],vs[3]]];
  for(const t of tt){
   const v=[base+t[0][0],base+t[1][0],base+t[2][0]];
   if(v[0]===v[1]||v[1]===v[2]||v[0]===v[2])continue;
   faces.push({v:v,uv:[[t[0][1],t[0][2]],[t[1][1],t[1][2]],[t[2][1],t[2][2]]],m:mi});}}
 selF.clear();selV.clear();
 for(let k=f0;k<faces.length;k++)selF.add(k);   // prilozeny kus zustane vybrany
 lastName=fname;sceneName=fname;
 refreshMats();buildAdj();rebuild();drawTex();
 let msg='Přidáno z '+fname+': '+(pts.length-base)+' bodů, '+(faces.length-f0)+
  ' trojúhelníků (LOD 1 z '+lods.length+', rozlišení '+L.res+').\nKus je vybraný — posuň ho gizmem.';
 if(added.length)msg+='\nNové materiály bez obrázku: '+added.join(', ');
 return msg;}

// Naparuje obrazky k materialum podle jmena souboru bez pripony: faca v p3d
// nese cestu ...\beerhop_co.paa, vybrany PNG se jmenuje beerhop_co.png, takze
// staci srovnat zakladni jmena. Diky tomu jde nacist cely paket naraz.
function baseName(p){return (p||'').split(/[\\\/]/).pop().replace(/\.[^.]*$/,'').toLowerCase();}
function bindTextures(files){
 const hit=[],miss=[];
 for(const f of files){
  const b=baseName(f.name);
  let mi=materials.findIndex(m=>baseName(m.path)===b);
  if(mi<0&&materials.length===1&&files.length===1)mi=0;   // jedina textura, jediny material
  if(mi<0){miss.push(f.name);continue;}
  hit.push(materials[mi].name+' <- '+f.name);
  const rd=new FileReader();
  const target=mi;
  rd.onload=()=>loadMatImage(target,rd.result);
  rd.readAsDataURL(f);}
 return {hit:hit,miss:miss};}
document.getElementById('imp3d').onclick=()=>document.getElementById('fileP3d').click();
document.getElementById('fileP3d').onchange=function(){
 const all=[...this.files];this.value='';
 if(!all.length)return;
 const p3d=all.filter(f=>/\.p3d$/i.test(f.name));
 const imgs=all.filter(f=>/\.(png|jpg|jpeg|bmp|tga)$/i.test(f.name));
 if(p3d.length>1){alert('Vyber jen jeden .p3d (textur klidně víc).');return;}
 const finish=(msg)=>{
  if(imgs.length){
   const r=bindTextures(imgs);
   if(r.hit.length)msg+='\nTextury: '+r.hit.join(', ');
   if(r.miss.length)msg+='\nBez odpovídajícího materiálu: '+r.miss.join(', ');}
  else if(p3d.length)msg+='\nTexturu jsi nepřidal — přilož ji do stejného výběru '+
   'a napáruje se sama podle jména.';
  alert(msg);};
 if(!p3d.length){finish('Načteno bez modelu.');return;}
 const rd=new FileReader();
 rd.onload=()=>{try{finish(importP3d(rd.result,p3d[0].name));}
  catch(err){alert('Import .p3d selhal: '+err.message);}};
 rd.readAsArrayBuffer(p3d[0]);};

document.getElementById('load').onclick=()=>document.getElementById('fileModel').click();
document.getElementById('fileModel').onchange=function(){
 const f=this.files[0];if(!f)return;
 const rd=new FileReader();
 rd.onload=()=>{
  let j;
  try{j=JSON.parse(rd.result);}catch(err){alert('Neplatný JSON: '+err);return;}
  if(!j.pts||!j.faces){alert('Soubor neobsahuje pts/faces.');return;}
  snap();
  pts=j.pts;
  if(!j.flipX)pts=pts.map(p=>[-p[0],p[1],p[2]]);   // python-space -> editor-space
  faces=j.faces;
  for(const fc of faces)if(fc.m===undefined)fc.m=0;
  const oldMats=materials;
  materials=(j.materials||[{name:'zbytek',path:oldMats[0].path}]).map(m=>{
   const same=oldMats.find(o=>o.path===m.path&&o.img);
   return {name:m.name,path:m.path,img:same?same.img:null,tex:same?same.tex:null};});
  activeMat=0;selF.clear();selV.clear();sketch=null;hoverEdge=null;
  refreshMats();fitTex();buildAdj();rebuild();drawTex();
  const noimg=materials.filter(m=>!m.img).map(m=>m.name);
  if(noimg.length)alert('Materiály bez obrázku (jen šedá): '+noimg.join(', ')+
   '\nNahraj PNG přes "Obrázek" u daného materiálu.');};
 rd.readAsText(f);this.value='';};

// ---- materialy ----
const matSel=document.getElementById('matSel');
function refreshMats(){matSel.innerHTML='';
 materials.forEach((m,i)=>{const o=document.createElement('option');
  o.value=i;o.textContent=i+': '+m.name+(m.img?'':' (bez obrázku)');matSel.appendChild(o);});
 matSel.value=activeMat;}
matSel.onchange=function(){activeMat=+this.value;fitTex();drawTex();rebuild();};
document.getElementById('matAdd').onclick=async()=>{
 const name=await dzPrompt('Název selekce/materiálu (ascii, bez mezer):','camo','Nový materiál');
 if(!name)return;
 const path='RevivalPlus\\gear\\custom\\data\\'+name+'_co.paa';
 materials.push({name:name,path:path,img:null,tex:null});
 activeMat=materials.length-1;refreshMats();
 document.getElementById('fileTex').click();};
document.getElementById('matImg').onclick=()=>document.getElementById('fileTex').click();
document.getElementById('fileTex').onchange=function(){
 const f=this.files[0];if(!f)return;
 const rd=new FileReader();
 rd.onload=()=>loadMatImage(activeMat,rd.result);
 rd.readAsDataURL(f);this.value='';};
document.getElementById('matAssign').onclick=()=>{
 if(!selF.size){alert('Nejdřív vyber facy (nástroj Vybrat/Textura).');return;}
 snap();
 for(const fi of selF)faces[fi].m=activeMat;
 rebuild();drawTex();};

// ---- panel textury (mask add/sub) ----
let TS=420;
const tcv=document.getElementById('texcv'), tctx=tcv.getContext('2d');
const mcv=document.createElement('canvas');mcv.width=512;mcv.height=512;
const mctx=mcv.getContext('2d');
const ocv=document.createElement('canvas');ocv.width=512;ocv.height=512;
const octx=ocv.getContext('2d');
let tz={s:TS/1024,ox:0,oy:0};
let texRect=null, texOrient=0, texMirror=false, texMode='add', tEdgeHover=null;
let tdrag=null, tpreview=null;
function am(){return materials[activeMat];}
function texW(){return am().img?am().img.naturalWidth:1024;}
function texH(){return am().img?am().img.naturalHeight:1024;}
function fitTex(){tz={s:TS/Math.max(texW(),texH()),ox:0,oy:0};}
function uv2cv(u,v){return [u*texW()*tz.s+tz.ox, v*texH()*tz.s+tz.oy];}
function cv2uv(x,y){return [(x-tz.ox)/tz.s/texW(), (y-tz.oy)/tz.s/texH()];}
function drawTex(){
 tctx.setTransform(1,0,0,1,0,0);
 tctx.fillStyle='#111';tctx.fillRect(0,0,TS,TS);
 const im=am().img;
 if(im){
  tctx.imageSmoothingEnabled=tz.s<0.6;
  tctx.setTransform(tz.s,0,0,tz.s,tz.ox,tz.oy);
  tctx.drawImage(im,0,0);
  tctx.setTransform(1,0,0,1,0,0);}
 // maska (zeleny overlay)
 octx.clearRect(0,0,512,512);
 octx.drawImage(mcv,0,0);
 octx.globalCompositeOperation='source-in';
 octx.fillStyle='#30d060';octx.fillRect(0,0,512,512);
 octx.globalCompositeOperation='source-over';
 tctx.globalAlpha=0.35;
 tctx.drawImage(ocv,0,0,512,512, tz.ox,tz.oy, texW()*tz.s, texH()*tz.s);
 tctx.globalAlpha=1;
 // UV obrysy vybranych faci (jen facy aktivniho materialu)
 tctx.strokeStyle='#ff5040';tctx.lineWidth=1;
 for(const fi of selF){if(fi>=faces.length)continue;const f=faces[fi];
  if(f.m!==activeMat)continue;
  tctx.beginPath();
  const a=uv2cv(f.uv[0][0],f.uv[0][1]);tctx.moveTo(a[0],a[1]);
  for(let k=1;k<3;k++){const p=uv2cv(f.uv[k][0],f.uv[k][1]);tctx.lineTo(p[0],p[1]);}
  tctx.closePath();tctx.stroke();}
 if(tpreview){
  const a=uv2cv(tpreview[0],tpreview[1]),b=uv2cv(tpreview[2],tpreview[3]);
  tctx.strokeStyle=texMode==='add'?'#40ff70':'#ff4040';tctx.lineWidth=1.5;
  tctx.setLineDash([4,3]);tctx.strokeRect(a[0],a[1],b[0]-a[0],b[1]-a[1]);tctx.setLineDash([]);}
 if(texRect){
  const a=uv2cv(texRect[0],texRect[1]),b=uv2cv(texRect[2],texRect[3]);
  tctx.strokeStyle='#40ff70';tctx.lineWidth=2;
  tctx.strokeRect(a[0],a[1],b[0]-a[0],b[1]-a[1]);
  if(tEdgeHover){
   const mid={L:[a[0],(a[1]+b[1])/2],R:[b[0],(a[1]+b[1])/2],
              T:[(a[0]+b[0])/2,a[1]],B:[(a[0]+b[0])/2,b[1]]}[tEdgeHover];
   const dir={L:[1,0],R:[1,0],T:[0,1],B:[0,1]}[tEdgeHover];
   tctx.strokeStyle='#30d060';tctx.fillStyle='#30d060';tctx.lineWidth=2;
   for(const s of [1,-1]){
    tctx.beginPath();tctx.moveTo(mid[0],mid[1]);
    tctx.lineTo(mid[0]+dir[0]*13*s,mid[1]+dir[1]*13*s);tctx.stroke();
    tctx.beginPath();
    tctx.moveTo(mid[0]+dir[0]*20*s,mid[1]+dir[1]*20*s);
    tctx.lineTo(mid[0]+dir[0]*12*s-dir[1]*5,mid[1]+dir[1]*12*s-dir[0]*5);
    tctx.lineTo(mid[0]+dir[0]*12*s+dir[1]*5,mid[1]+dir[1]*12*s+dir[0]*5);
    tctx.closePath();tctx.fill();}}}}
function texEdgeAt(mx,my){
 if(!texRect)return null;
 const a=uv2cv(texRect[0],texRect[1]),b=uv2cv(texRect[2],texRect[3]),tol=8;
 const inY=my>a[1]-tol&&my<b[1]+tol,inX=mx>a[0]-tol&&mx<b[0]+tol;
 const c=[['L',Math.abs(mx-a[0]),inY],['R',Math.abs(mx-b[0]),inY],
          ['T',Math.abs(my-a[1]),inX],['B',Math.abs(my-b[1]),inX]]
  .filter(x=>x[2]&&x[1]<tol).sort((x,y)=>x[1]-y[1]);
 return c.length?c[0][0]:null;}
function computeMaskRect(){
 const d=mctx.getImageData(0,0,512,512).data;
 let x0=513,x1=-1,y0=513,y1=-1;
 for(let y=0;y<512;y++)for(let x=0;x<512;x++){
  if(d[(y*512+x)*4+3]>10){
   if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y;}}
 texRect=x1<0?null:[x0/512,y0/512,(x1+1)/512,(y1+1)/512];}
tcv.addEventListener('contextmenu',e=>e.preventDefault());
tcv.addEventListener('wheel',e=>{
 const r=tcv.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;
 const f=e.deltaY>0?1/1.2:1.2;
 tz.ox=mx-(mx-tz.ox)*f;tz.oy=my-(my-tz.oy)*f;tz.s*=f;
 drawTex();e.preventDefault();},{passive:false});
tcv.addEventListener('mousedown',e=>{
 const r=tcv.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;
 if(e.button===0){
  const edge=texEdgeAt(mx,my);
  if(edge){tdrag={mode:'edge',edge:edge};e.preventDefault();e.stopPropagation();return;}
  const uv=cv2uv(mx,my);tdrag={mode:'rect',u0:uv[0],v0:uv[1]};
  tpreview=[uv[0],uv[1],uv[0],uv[1]];drawTex();}
 else tdrag={mode:'pan',x:mx,y:my};
 e.preventDefault();e.stopPropagation();});
tcv.addEventListener('mousemove',e=>{
 if(tdrag)return;
 const r=tcv.getBoundingClientRect();
 const h=texEdgeAt(e.clientX-r.left,e.clientY-r.top);
 if(h!==tEdgeHover){tEdgeHover=h;drawTex();}
 tcv.style.cursor=h?((h==='L'||h==='R')?'ew-resize':'ns-resize'):'crosshair';});
tcv.addEventListener('mouseleave',()=>{
 if(tEdgeHover&&!tdrag){tEdgeHover=null;drawTex();}});
addEventListener('mousemove',e=>{
 if(!tdrag)return;
 const r=tcv.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;
 if(tdrag.mode==='rect'){const uv=cv2uv(mx,my);
  tpreview=[Math.min(tdrag.u0,uv[0]),Math.min(tdrag.v0,uv[1]),
            Math.max(tdrag.u0,uv[0]),Math.max(tdrag.v0,uv[1])];}
 else if(tdrag.mode==='edge'){
  const uv=cv2uv(mx,my).map(x=>Math.min(1,Math.max(0,x)));
  const R2=texRect.slice();
  if(tdrag.edge==='L')R2[0]=Math.min(uv[0],R2[2]-0.002);
  else if(tdrag.edge==='R')R2[2]=Math.max(uv[0],R2[0]+0.002);
  else if(tdrag.edge==='T')R2[1]=Math.min(uv[1],R2[3]-0.002);
  else R2[3]=Math.max(uv[1],R2[1]+0.002);
  texRect=R2;
  mctx.clearRect(0,0,512,512);
  mctx.fillStyle='#fff';
  mctx.fillRect(R2[0]*512,R2[1]*512,(R2[2]-R2[0])*512,(R2[3]-R2[1])*512);}
 else{tz.ox+=mx-tdrag.x;tz.oy+=my-tdrag.y;tdrag.x=mx;tdrag.y=my;}
 drawTex();});
addEventListener('mouseup',()=>{
 if(tdrag&&tdrag.mode==='rect'&&tpreview){
  const [u0,v0,u1,v1]=tpreview;
  if(texMode==='add'){mctx.fillStyle='#fff';
   mctx.fillRect(u0*512,v0*512,(u1-u0)*512,(v1-v0)*512);}
  else mctx.clearRect(u0*512,v0*512,(u1-u0)*512,(v1-v0)*512);
  computeMaskRect();}
 tpreview=null;tdrag=null;drawTex();});
document.getElementById('texAddM').onclick=function(){texMode='add';
 this.classList.add('on');document.getElementById('texSubM').classList.remove('on');};
document.getElementById('texSubM').onclick=function(){texMode='sub';
 this.classList.add('on');document.getElementById('texAddM').classList.remove('on');};
document.getElementById('texClr').onclick=()=>{mctx.clearRect(0,0,512,512);texRect=null;drawTex();};
document.getElementById('texBig').onclick=function(){
 TS=TS===420?Math.min(innerHeight-150,760):420;
 tcv.width=TS;tcv.height=TS;fitTex();drawTex();
 this.classList.toggle('on',TS!==420);};
function applyTexRect(){
 if(!selF.size||!texRect)return;
 snap();
 let n=[0,0,0];
 for(const fi of selF){const fn=faceNormal(faces[fi]);n[0]+=fn[0];n[1]+=fn[1];n[2]+=fn[2];}
 n=norm3(n);
 let e1=norm3(cross(Math.abs(n[1])<0.9?[0,1,0]:[0,0,1],n));
 let e2=cross(n,e1);
 let a0=1e9,a1=-1e9,b0=1e9,b1=-1e9;
 for(const fi of selF)for(const vi of faces[fi].v){
  const p=pts[vi],a=dot3(p,e1),b=dot3(p,e2);
  a0=Math.min(a0,a);a1=Math.max(a1,a);b0=Math.min(b0,b);b1=Math.max(b1,b);}
 const [u0,v0,u1,v1]=texRect;
 for(const fi of selF){const f=faces[fi];
  f.m=activeMat;
  f.uv=f.v.map(vi=>{
   const p=pts[vi];
   let a=(dot3(p,e1)-a0)/Math.max(a1-a0,1e-9);
   let b=1-(dot3(p,e2)-b0)/Math.max(b1-b0,1e-9);
   for(let r2=0;r2<texOrient;r2++){const t=a;a=b;b=1-t;}
   if(texMirror)a=1-a;
   return [u0+a*(u1-u0), v0+b*(v1-v0)];});}
 rebuild();drawTex();}
document.getElementById('texApply').onclick=applyTexRect;
document.getElementById('texRot').onclick=()=>{texOrient=(texOrient+1)%4;
 if(selF.size&&texRect)applyTexRect();};
document.getElementById('texMir').onclick=()=>{texMirror=!texMirror;
 if(selF.size&&texRect)applyTexRect();};

// ---- klavesy ----
addEventListener('keydown',e=>{
 if(e.target&&(e.target.tagName==='INPUT'||e.target.tagName==='SELECT'))return;
 if(e.ctrlKey&&e.key==='z'){undo();e.preventDefault();return;}
 if(e.key==='Delete'){deleteSel();e.preventDefault();return;}
 if(e.key==='u'||e.key==='U'){dimOn=!dimOn;updateDims();e.preventDefault();return;}
 if(e.key==='g'||e.key==='G'){gridOn=!gridOn;
  document.getElementById('grid').classList.toggle('on',gridOn);render();e.preventDefault();return;}
 // sipky = mm posun vyberu (Shift = 5 mm)
 if(selF.size||selV.size){
  const st=e.shiftKey?0.005:0.001;
  const mv={ArrowLeft:[-st,0,0],ArrowRight:[st,0,0],ArrowUp:[0,st,0],
            ArrowDown:[0,-st,0],PageUp:[0,0,st],PageDown:[0,0,-st]}[e.key];
  if(mv){snap();
   for(const vi of selVerts()){
    pts[vi][0]+=mv[0];pts[vi][1]+=mv[1];pts[vi][2]+=mv[2];}
   rebuild();e.preventDefault();return;}}
 const k=e.key.toLowerCase();
 if(['w','a','s','d','q','e'].includes(k)){
  if(!flyKeys[k]){flyKeys[k]=true;startFly();}
  e.preventDefault();}});
addEventListener('keyup',e=>{
 const k=e.key.toLowerCase();
 if(flyKeys[k])delete flyKeys[k];});
addEventListener('blur',()=>{for(const k in flyKeys)delete flyKeys[k];});
// plynuly let kamery (WSAD/QE)
const flyKeys={};
let flyLast=0,flyOn=false;
function startFly(){if(flyOn)return;flyOn=true;flyLast=performance.now();
 requestAnimationFrame(flyStep);}
function flyStep(ts){
 const dt=Math.min(0.05,(ts-flyLast)/1000);flyLast=ts;
 const ks=Object.keys(flyKeys);
 if(!ks.length){flyOn=false;return;}
 const vm=viewMat(),sp=cam.dist*1.6*dt;
 for(const k of ks){
  if(k==='w'){cam.cx+=vm.fwd[0]*sp;cam.cy+=vm.fwd[1]*sp;cam.cz+=vm.fwd[2]*sp;}
  else if(k==='s'){cam.cx-=vm.fwd[0]*sp;cam.cy-=vm.fwd[1]*sp;cam.cz-=vm.fwd[2]*sp;}
  else if(k==='a'){cam.cx-=vm.right[0]*sp;cam.cy-=vm.right[1]*sp;cam.cz-=vm.right[2]*sp;}
  else if(k==='d'){cam.cx+=vm.right[0]*sp;cam.cy+=vm.right[1]*sp;cam.cz+=vm.right[2]*sp;}
  else if(k==='q'){cam.cy-=sp;}
  else if(k==='e'){cam.cy+=sp;}}
 render();
 requestAnimationFrame(flyStep);}
// ---- SVG ikonky (bile, currentColor -> na aktivnim tlacitku cerne) ----
// ---- skladaci skupiny panelu ----
for(const g of document.querySelectorAll('.grp')){
 const key='p3d.grp.'+g.id;
 const st=localStorage.getItem(key);
 if(st==='1')g.classList.add('open');
 else if(st==='0')g.classList.remove('open');
 g.querySelector('.ghead').addEventListener('click',()=>{
  g.classList.toggle('open');
  localStorage.setItem(key,g.classList.contains('open')?'1':'0');
  placeTabs();});}

// ---- dialogy ----
// Prohlizecovy alert/confirm/prompt blokuji vlakno a vypadaji jako cizi okno
// uprostred vlastniho UI. Tohle jsou stejne dialogy ve stylu portalu, ale
// asynchronni: alert se prepisuje globalne, takze vsechna existujici volani
// funguji dal, jen uz neblokuji.
let dlgResolve=null;
function dlgOpen(kind,msg,title,def){
 const d=document.getElementById('dlg');
 document.getElementById('dlgMsg').textContent=msg;
 document.getElementById('dlgTitle').textContent=title||'P3DITOR';
 const inp=document.getElementById('dlgIn');
 inp.style.display=kind==='prompt'?'block':'none';
 if(kind==='prompt')inp.value=def||'';
 document.getElementById('dlgNo').style.display=kind==='alert'?'none':'inline-block';
 d.classList.add('on');
 if(kind==='prompt')setTimeout(()=>{inp.focus();inp.select();},60);
 return new Promise(res=>{dlgResolve=res;});
}
function dlgClose(val){
 document.getElementById('dlg').classList.remove('on');
 const r=dlgResolve;dlgResolve=null;
 if(r)r(val);
}
document.getElementById('dlgYes').onclick=()=>dlgClose(
 document.getElementById('dlgIn').style.display==='block'
  ? document.getElementById('dlgIn').value : true);
document.getElementById('dlgNo').onclick=()=>dlgClose(null);
document.getElementById('dlg').addEventListener('mousedown',e=>{
 if(e.target.id==='dlg')dlgClose(null);});
addEventListener('keydown',e=>{
 if(!dlgResolve)return;
 if(e.key==='Escape'){e.preventDefault();dlgClose(null);}
 else if(e.key==='Enter'){e.preventDefault();document.getElementById('dlgYes').click();}},true);
window.alert=m=>dlgOpen('alert',m);
function dzConfirm(m,t){return dlgOpen('confirm',m,t).then(v=>v===true);}
function dzPrompt(m,def,t){return dlgOpen('prompt',m,t,def);}

// ---- UV: rozbalit a naskladat na ctverec ----
// Port tools/uv_pack.py. Ostrovy pres sdilene hrany dokud se normaly nerozejdou
// o vic nez uhel, projekce do roviny prumerne normaly, otoceni podle hlavni osy,
// jedno spolecne meritko pro vsechny (rovnomerna hustota) a skyline skladani.
// Gutter je i u hranice listu, jinak pri mipmapovani prosakne barva pres okraj.
function uvCharts(angDeg){
 const cosLim=Math.cos(angDeg*Math.PI/180);
 const nf=faces.map(f=>faceNormal(f));
 const by={};
 faces.forEach((f,fi)=>{for(let k=0;k<3;k++){
  const a=f.v[k],b=f.v[(k+1)%3];const key=a<b?a+'_'+b:b+'_'+a;
  (by[key]=by[key]||[]).push(fi);}});
 const par=faces.map((_,i)=>i);
 const find=x=>{while(par[x]!==x){par[x]=par[par[x]];x=par[x];}return x;};
 for(const key in by){const fl=by[key];
  for(let i=0;i<fl.length;i++)for(let j=i+1;j<fl.length;j++){
   const a=fl[i],b=fl[j];
   if(dot3(nf[a],nf[b])<cosLim)continue;
   const ra=find(a),rb=find(b);if(ra!==rb)par[ra]=rb;}}
 const g={};faces.forEach((_,fi)=>{const r=find(fi);(g[r]=g[r]||[]).push(fi);});
 return Object.values(g);
}
function uvFlatten(idx){
 // prumerna normala vazena plochou
 let n=[0,0,0];
 for(const fi of idx){const f=faces[fi];
  const a=pts[f.v[0]],b=pts[f.v[1]],c=pts[f.v[2]];
  const cr=cross(sub3(b,a),sub3(c,a));
  n=[n[0]+cr[0],n[1]+cr[1],n[2]+cr[2]];}
 const ln=Math.hypot(n[0],n[1],n[2]);
 n=ln>1e-20?[n[0]/ln,n[1]/ln,n[2]/ln]:[0,0,1];
 const h=Math.abs(n[1])<0.9?[0,1,0]:[1,0,0];
 let e1=norm3(cross(h,n)); const e2=cross(n,e1);
 const vs=[...new Set(idx.flatMap(fi=>faces[fi].v))];
 let P=vs.map(v=>[dot3(pts[v],e1),dot3(pts[v],e2)]);
 const mx=P.reduce((s,p)=>[s[0]+p[0],s[1]+p[1]],[0,0]).map(x=>x/P.length);
 P=P.map(p=>[p[0]-mx[0],p[1]-mx[1]]);
 // PCA ve 2D: uhel hlavni osy z kovariance, otocit tak aby lezela vodorovne
 let sxx=0,sxy=0,syy=0;
 for(const p of P){sxx+=p[0]*p[0];sxy+=p[0]*p[1];syy+=p[1]*p[1];}
 const th=0.5*Math.atan2(2*sxy,sxx-syy), ct=Math.cos(-th), st=Math.sin(-th);
 P=P.map(p=>[p[0]*ct-p[1]*st,p[0]*st+p[1]*ct]);
 let lo=[1e9,1e9],hi=[-1e9,-1e9];
 for(const p of P){for(let k=0;k<2;k++){lo[k]=Math.min(lo[k],p[k]);hi[k]=Math.max(hi[k],p[k]);}}
 const uv2={};vs.forEach((v,k)=>{uv2[v]=[P[k][0]-lo[0],P[k][1]-lo[1]];});
 return {uv2:uv2,ext:[hi[0]-lo[0],hi[1]-lo[1]]};
}
function uvSkyline(sizes,W,H){
 const ord=[...sizes.keys()].sort((a,b)=>Math.max(...sizes[b])-Math.max(...sizes[a]));
 let shelf=[[0,0,W]];const out=new Array(sizes.length).fill(null);
 for(const i of ord){
  let best=null;
  for(let rot=0;rot<2;rot++){
   const w=rot?sizes[i][1]:sizes[i][0], h=rot?sizes[i][0]:sizes[i][1];
   if(w>W||h>H)continue;
   for(let si=0;si<shelf.length;si++){
    const x=shelf[si][0]; if(x+w>W)continue;
    let y=0,acc=0,sj=si;
    while(sj<shelf.length&&acc<w-1e-12){y=Math.max(y,shelf[sj][1]);acc+=shelf[sj][2];sj++;}
    if(acc<w-1e-12||y+h>H)continue;
    if(!best||y<best[0]-1e-12||(Math.abs(y-best[0])<1e-12&&x<best[1]))best=[y,x,rot,w,h];}}
  if(!best)return null;
  const [y,x,rot,w,h]=best; out[i]=[x,y,rot];
  const ns=[];
  for(const [sx,sy,sw] of shelf){
   if(sx+sw<=x+1e-12||sx>=x+w-1e-12){ns.push([sx,sy,sw]);continue;}
   if(sx<x)ns.push([sx,sy,x-sx]);
   const o0=Math.max(sx,x),o1=Math.min(sx+sw,x+w);
   ns.push([o0,y+h,o1-o0]);
   if(sx+sw>x+w)ns.push([x+w,sy,sx+sw-(x+w)]);}
  ns.sort((a,b)=>a[0]-b[0]);
  const mg=[];
  for(const sg of ns){const L=mg[mg.length-1];
   if(L&&Math.abs(L[1]-sg[1])<1e-12&&Math.abs(L[0]+L[2]-sg[0])<1e-12)L[2]+=sg[2];
   else mg.push(sg.slice());}
  shelf=mg;}
 return out;
}
function uvRaster(charts,place,scale,size,pad,lab){
 // vlastni scanline bez antialiasingu: id ostrova musi zustat presne
 let overlap=0;
 charts.forEach((c,ci)=>{
  const [x,y,rot]=place[ci];
  for(const fi of c.faces){
   const P=faces[fi].v.map(v=>{let p=c.uv2[v].map(t=>t*scale);
    if(rot)p=[p[1],p[0]];return [p[0]+x+pad,p[1]+y+pad];});
   const x0=Math.max(Math.floor(Math.min(...P.map(p=>p[0]))),0);
   const x1=Math.min(Math.ceil(Math.max(...P.map(p=>p[0])))+1,size);
   const y0=Math.max(Math.floor(Math.min(...P.map(p=>p[1]))),0);
   const y1=Math.min(Math.ceil(Math.max(...P.map(p=>p[1])))+1,size);
   const e1=[P[1][0]-P[0][0],P[1][1]-P[0][1]], e2=[P[2][0]-P[0][0],P[2][1]-P[0][1]];
   const den=e1[0]*e2[1]-e1[1]*e2[0]; if(Math.abs(den)<1e-12)continue;
   for(let py=y0;py<y1;py++)for(let px=x0;px<x1;px++){
    const dx=px+0.5-P[0][0], dy=py+0.5-P[0][1];
    const a=(dx*e2[1]-dy*e2[0])/den, b=(e1[0]*dy-e1[1]*dx)/den;
    if(a<-1e-9||b<-1e-9||a+b>1+1e-9)continue;
    const o=py*size+px;
    if(lab[o]&&lab[o]!==ci+1)overlap++;
    lab[o]=ci+1;}}});
 return overlap;
}
function uvGutter(lab,size,pad){
 // pad kroku rustu; kdyz na jeden texel dosahnou dva ostrovy, gutter neplati
 let cur=lab, bad=0;
 for(let it=0;it<pad;it++){
  const nx=cur.slice();
  for(let y=0;y<size;y++)for(let x=0;x<size;x++){
   const o=y*size+x; if(cur[o])continue;
   let id=0,two=false;
   for(let k=0;k<4;k++){
    const xx=x+(k===0?-1:k===1?1:0), yy=y+(k===2?-1:k===3?1:0);
    if(xx<0||yy<0||xx>=size||yy>=size)continue;
    const v=cur[yy*size+xx]; if(!v)continue;
    if(id&&v!==id)two=true; else id=v;}
   if(two)bad++; else if(id)nx[o]=id;}
  cur=nx;}
 return bad;
}
async function uvDump(){
 if(!faces.length){alert('Scéna je prázdná.');return;}
 const size=+document.getElementById('uvSize').value;
 const pad=+document.getElementById('uvPad').value;
 const ang=+document.getElementById('uvAng').value;
 if(!await dzConfirm('Rozbalí UV celého modelu na list '+size+'×'+size+' (gutter '+pad+
  ' px) a přepíše stávající UV.\nPůvodní atlas tím přestane platit. Zpět = Undo.',
  'Rozbalit UV'))return;
 snap();
 const groups=uvCharts(ang);
 const charts=groups.map(g=>{const r=uvFlatten(g);return {faces:g,uv2:r.uv2,ext:r.ext};});
 const inner=size-2*pad;
 let lo=1e-9,hi=1e6,best=null;
 for(let it=0;it<60;it++){
  const s=Math.sqrt(lo*hi);
  const sizes=charts.map(c=>[c.ext[0]*s+2*pad,c.ext[1]*s+2*pad]);
  const pl=uvSkyline(sizes,inner,inner);
  if(!pl)hi=s; else {lo=s;best=[s,pl,sizes];}
  if(hi/lo<1.0005)break;}
 if(!best){alert('Nevejde se ani při nejmenším měřítku — zvyš list.');return;}
 let [scale,place,sizes]=best;
 place=place.map(p=>[p[0]+pad,p[1]+pad,p[2]]);
 // prepsat UV
 charts.forEach((c,ci)=>{const [x,y,rot]=place[ci];
  for(const fi of c.faces)
   faces[fi].uv=faces[fi].v.map(v=>{let p=c.uv2[v].map(t=>t*scale);
    if(rot)p=[p[1],p[0]];
    return [(p[0]+x+pad)/size,(p[1]+y+pad)/size];});});
 let outside=0;
 for(const f of faces)for(const t of f.uv)
  if(t[0]<0||t[0]>1||t[1]<0||t[1]>1)outside++;
 const lab=new Int32Array(size*size);
 const overlap=uvRaster(charts,place,scale,size,pad,lab);
 const gut=uvGutter(lab,size,pad);
 // obrazky
 const mk=(wire)=>{const cv=document.createElement('canvas');cv.width=cv.height=size;
  const g=cv.getContext('2d');
  g.fillStyle=wire?'#0a0a0c':'#000';g.fillRect(0,0,size,size);
  charts.forEach((c,ci)=>{const [x,y,rot]=place[ci];
   for(const fi of c.faces){
    const P=faces[fi].v.map(v=>{let p=c.uv2[v].map(t=>t*scale);
     if(rot)p=[p[1],p[0]];return [p[0]+x+pad,p[1]+y+pad];});
    g.beginPath();g.moveTo(P[0][0],P[0][1]);g.lineTo(P[1][0],P[1][1]);
    g.lineTo(P[2][0],P[2][1]);g.closePath();
    g.fillStyle=wire?'#96969b':'#fff';g.fill();
    if(wire){g.strokeStyle='#46464c';g.lineWidth=1;g.stroke();}}});
  return cv;};
 const dl=(cv,name)=>cv.toBlob(b=>{const a=document.createElement('a');
  a.href=URL.createObjectURL(b);a.download=name;a.click();});
 const base=(lastName||MESH_NAME||'model').replace(/\.(p3d|json)$/i,'');
 dl(mk(true),base+'_uv_layout.png');
 dl(mk(false),base+'_uv_mask.png');
 buildAdj();rebuild();drawTex();
 const cover=sizes.reduce((s,q)=>s+q[0]*q[1],0)/(inner*inner)*100;
 alert('Ostrovů: '+charts.length+
  '\nMěřítko: '+scale.toFixed(0)+' texelů/m ('+(1000/scale).toFixed(3)+' mm na texel)'+
  '\nObálky zaberou '+cover.toFixed(1)+' % použitelné plochy'+
  '\n\nKontroly — UV mimo <0,1>: '+outside+
  '\n  texelů pro dva ostrovy: '+overlap+
  '\n  porušení gutteru: '+gut+
  '\n\nStaženo: '+base+'_uv_layout.png a _uv_mask.png'+
  '\nUV modelu je přepsané — ulož si .json k té nové textuře.');
}
document.getElementById('uvDump').onclick=uvDump;

// ---- zasouvaci panely ----
// Jazycek sedi na vnitrni hrane panelu, kdyz je vysunuty, a na hrane obrazovky,
// kdyz je zasunuty. Poloha se pocita z realne geometrie panelu, protoze atlas
// meni sirku podle velikosti nahledu.
function placeTabs(){
 for(const [tid,pid,side] of [['uiTab','ui','right'],['texTab','texwrap','left']]){
  const tab=document.getElementById(tid), pan=document.getElementById(pid);
  const off=pan.classList.contains('off');
  const r=pan.getBoundingClientRect();
  tab.style.top=Math.round(r.top+r.height/2-27)+'px';
  if(side==='right')tab.style.right=off?'0px':Math.round(innerWidth-r.left)+'px';
  else tab.style.left=off?'0px':Math.round(r.right)+'px';
  tab.classList.toggle('flip',off);
  tab.title=(off?'Vysunout ':'Schovat ')+(pid==='ui'?'panel':'atlas');}}
for(const [tid,pid] of [['uiTab','ui'],['texTab','texwrap']])
 document.getElementById(tid).addEventListener('click',e=>{
  e.stopPropagation();
  document.getElementById(pid).classList.toggle('off');
  placeTabs();});
addEventListener('resize',placeTabs);
placeTabs();

function ic(body){return '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" '+
 'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>';}
const ICONS={
 tGrab:'<path d="M8 1v14M1 8h14M8 1L6 3m2-2l2 2M8 15l-2-2m2 2l2-2M1 8l2-2m-2 2l2 2M15 8l-2-2m2 2l2 2"/>',
 tPull:'<path d="M2 13h12M8 10V2m0 0L5 5m3-3l3 3"/>',
 tPush:'<path d="M2 13h12M8 2v8m0 0L5 7m3 3l3-3"/>',
 tSmooth:'<path d="M1 10c2-4 4-4 6 0s4 4 6 0"/>',
 tSel:'<path d="M4 2l9 7-5 1-2 4z" fill="currentColor"/>',
 tTex:'<path d="M2 2h12v12H2z"/><path d="M2 2h6v6H2zM8 8h6v6H8z" fill="currentColor" stroke="none" opacity="0.7"/>',
 tImp:'<circle cx="8" cy="8" r="4"/><path d="M1 13h3a5 5 0 008 0h3"/>',
 tCut:'<path d="M4 2l8 10M12 2L4 12"/><circle cx="3.2" cy="13.2" r="1.6"/><circle cx="12.8" cy="13.2" r="1.6"/>',
 meshUp:'<path d="M5.5 2v12M10.5 2v12M2 5.5h12M2 10.5h12"/>',
 meshDn:'<path d="M8 2v12M2 8h12"/>',
 meshExt:'<path d="M3 9h10v5H3zM8 7V1m0 0L5 3m3-2l3 2"/>',
 meshIn:'<path d="M6 6L2.5 2.5M10 6l3.5-3.5M6 10l-3.5 3.5M10 10l3.5 3.5M6 6h.01M10 6h.01"/>',
 meshOut:'<path d="M2.5 2.5L6 6M13.5 2.5L10 6M2.5 13.5L6 10M13.5 13.5L10 10"/>',
 meshDel:'<path d="M3 4h10M6 4V2h4v2M4.5 4l1 10h5l1-10"/>',
 pNew:'<path d="M8 3v10M3 8h10"/>',
 pBox:'<path d="M3 5l5-3 5 3v6l-5 3-5-3zM3 5l5 3 5-3M8 8v7"/>',
 pCyl:'<ellipse cx="8" cy="4" rx="5" ry="1.8"/><path d="M3 4v8c0 1 2.2 1.8 5 1.8S13 13 13 12V4"/>',
 pSph:'<circle cx="8" cy="8" r="6"/><path d="M2 8c2 2.4 10 2.4 12 0"/>',
 pPl:'<path d="M2 11l4-5h8l-4 5z"/>',
 pCone:'<path d="M8 2l5 10M8 2L3 12"/><ellipse cx="8" cy="12" rx="5" ry="1.8"/>',
 pPyr:'<path d="M8 2l6 10H2zM2 12l6-2 6 2M8 2v8"/>',
 pWedge:'<path d="M2 13V4l12 9z"/>',
 pTube:'<circle cx="8" cy="8" r="6"/><circle cx="8" cy="8" r="2.6"/>',
 pHex:'<path d="M8 2l5 3v6l-5 3-5-3V5z"/>',
 matAdd:'<path d="M8 3v10M3 8h10"/>',
 matImg:'<path d="M2 3h12v10H2z"/><circle cx="5.5" cy="6.5" r="1.2"/><path d="M3 12l4-4 3 3 2-2 2 2"/>',
 matAssign:'<path d="M2 8l6-6h6v6l-6 6z"/><circle cx="11" cy="5" r="1"/>',
 matDel:'<path d="M3 8h10"/>',
 save:'<path d="M3 3h8l2 2v8H3zM5 3v4h6V3M5 13V9h6v4"/>',
 saveAs:'<path d="M3 3h7l2 2v4M3 3v10h5M11 11h4M13 9v4"/>',
 imp3d:'<path d="M8 2L14 5v6l-6 3-6-3V5zM2 5l6 3 6-3M8 8v6"/>',
 embed:'<path d="M2 4h12v9H2zM2 7h12M5 4v3"/>',
 load:'<path d="M1 4h5l2 2h7v7H1z"/>',
 undo:'<path d="M4 7L1 4l3-3M1 4h9a5 5 0 010 10H6"/>',
 wire:'<path d="M2 13L8 3l6 10zM5.5 8.5h5M8 13V8.5"/>',
 grid:'<path d="M2 2h12v12H2zM6 2v12M10 2v12M2 6h12M2 10h12"/>',
 rotX:'<path d="M12.5 4v3h-3M12.7 6.5A5 5 0 103 8"/>',
 rotY:'<path d="M12.5 4v3h-3M12.7 6.5A5 5 0 103 8"/>',
 rotZ:'<path d="M12.5 4v3h-3M12.7 6.5A5 5 0 103 8"/>',
 texAddM:'<path d="M2 2h12v12H2zM8 5v6M5 8h6"/>',
 texSubM:'<path d="M2 2h12v12H2zM5 8h6"/>',
 texClr:'<path d="M3 3l10 10M13 3L3 13"/>',
 texBig:'<path d="M2 6V2h4M14 10v4h-4M2 2l5 5M14 14L9 9"/>',
 texApply:'<path d="M2 9l4 4 8-9"/>',
 texRot:'<path d="M12.5 4v3h-3M12.7 6.5A5 5 0 103 8"/>',
 texMir:'<path d="M8 2v12"/><path d="M5 5L2 8l3 3zM11 5l3 3-3 3z" fill="currentColor" stroke="none"/>',
 cutOut:'<path d="M2 13h12M8 10V3m0 0L5 6m3-3l3 3"/>',
 cutIn:'<path d="M2 13h12M8 3v7m0 0L5 7m3 3l3-3"/>',
 cutCancel:'<path d="M3 3l10 10M13 3L3 13"/>',
};
for(const id in ICONS){
 const b=document.getElementById(id);
 if(b)b.insertAdjacentHTML('afterbegin',ic(ICONS[id])+' ');}
refreshMats();fitTex();buildAdj();rebuild();drawTex();
</script></body></html>
"""

if __name__ == '__main__':
    if len(sys.argv) >= 5 and sys.argv[1] == 'export':
        cmd_export(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) >= 5 and sys.argv[1] == 'bake':
        cmd_bake(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) >= 4 and sys.argv[1] == 'bakenew':
        cmd_bakenew(sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 3.0)
    else:
        print(__doc__)
