"""P3DITOR local server: gives the browser editor the P: drive and gives
Claude a remote control over the editor the user is looking at.

    py mlod_edit.py serve [model.p3d] [--port 8765] [--no-browser]
    py p3ditor_server.py  [model.p3d] [--port 8765] [--no-browser]

Editor endpoints (GET unless noted)
  /                         editor page (vehicle mode scripts served from /veh/)
  /api/model?path=          MLOD parsed to JSON (all LODs, TAGGs, proxies) + model.cfg
                            + the CfgVehicles class + vehicle detection; ODOL: header only
  /api/proxy?path=          referenced proxy p3d (game path or absolute), same JSON
  /api/tex?path=            PNG for a .paa / .png / '#(argb..)color(..)' texture
  /api/rvmat?path=          parsed rvmat
  /api/browse?dir=&ext=     directory listing (folders + .p3d, or files of ext)
  /api/resolve?path=        game path -> absolute path
  POST /api/save            {path, lods:[..], backup:true, e3m:meta} -> writes MLOD or E3M by the extension (+ .bak)
  POST /api/e3m/check       {lods, e3m, source} -> the checker's findings for the unsaved model
  POST /api/shot            {png:dataURL, name} -> .cache/shots/name.png

Claude bridge
  POST /api/cmd             {op, args, timeout} -> waits for the browser's result
  GET  /api/poll?wait=25    browser long-poll for commands
  POST /api/result          {id, ok, result|error} from the browser
  POST /api/progress        {label, step, steps, done} - build progress for the
                            indicator in the editor (see progress.py)
  GET  /api/status          {client, model, pending}

Livery editor (editor/veh/80_livery.js)
  /api/fonts                installed families with their faces (p3dlib.fonts)
  /api/font?file=&index=    one face as a standalone sfnt for FontFace
  /api/livery/list?dir=     *.livery.json in a folder (and its livery/ subfolder)
  /api/livery/load?path=    a livery project
  /api/livery/img?path=     a project's layer PNG
  POST /api/livery/save     {path, project, images:{name: dataURL}} -> PNGs + JSON
  POST /api/livery/bake     {path} -> runs the project's "bake" steps in the
                            background, progress on the editor's indicator
"""
import base64
import json
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from p3dlib import mlod, cfg, paa, odol, fonts, e3m  # noqa: E402
import subprocess  # noqa: E402

P_DRIVE = "P:\\"
VEH_DIR = os.path.join(HERE, "editor", "veh")
SHOT_DIR = os.path.join(HERE, ".cache", "shots")
DEFAULT_PORT = 8765

LOCK = threading.RLock()
STATE = {
    "models": OrderedDict(),      # abs path -> {"lods": [...], "mtime": .., "json": cached}
    "current": None,              # abs path of the model the browser opened last
    "prefix_map": {},             # lower prefix -> directory
    "client_seen": 0.0,
    "start_path": None,
}
BRIDGE = {"cond": threading.Condition(), "queue": deque(), "pending": {}, "next_id": 1, "log": deque(maxlen=200)}

# Build progress, posted by whatever is rebuilding the model (see progress.py).
# The editor draws it under the Claude indicator so the user can see how far a
# rebuild has got without reading a terminal.
PROGRESS = {"label": "", "step": 0, "steps": 0, "done": True, "t": 0.0, "seq": 0}


# ---------------------------------------------------------------- paths

def norm_game_path(p):
    p = (p or "").strip().strip('"').replace("/", "\\")
    while p.startswith("\\"):
        p = p[1:]
    return p


def refresh_drive_prefixes():
    try:
        for name in os.listdir(P_DRIVE):
            full = os.path.join(P_DRIVE, name)
            if os.path.isdir(full):
                STATE["prefix_map"].setdefault(name.lower(), full)
    except OSError:
        pass


def infer_prefix_map(model_path, lods):
    """Map the first path component of referenced textures/materials/proxies
    onto an ancestor directory of the model, so a model opened from a repo
    resolves its own files there and not on a stale P: copy."""
    refs = set()
    for L in lods:
        refs.update(L.textures)
        refs.update(L.materials)
        for pr in L.proxies():
            refs.add(pr["path"] + ".p3d")
    mdir = os.path.dirname(os.path.abspath(model_path))
    ancestors = []
    d = mdir
    for _ in range(8):
        ancestors.append(d)
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    found = {}
    for r in refs:
        q = norm_game_path(r)
        if not q or q.startswith("#") or "\\" not in q:
            continue
        pref, rest = q.split("\\", 1)
        if pref.lower() in found:
            continue
        for a in ancestors:
            if os.path.basename(a).lower() == pref.lower() or os.path.exists(os.path.join(a, rest)):
                if os.path.exists(os.path.join(a, rest)):
                    found[pref.lower()] = a
                    break
    with LOCK:
        STATE["prefix_map"].update(found)
    return found


def resolve_path(p, rel_dir=None):
    """Game path or absolute path -> existing absolute path or None."""
    if not p:
        return None
    raw = p.strip().strip('"')
    if os.path.isabs(raw) and os.path.exists(raw):
        return os.path.abspath(raw)
    q = norm_game_path(raw)
    if not q:
        return None
    cands = []
    pm = STATE["prefix_map"]
    parts = q.split("\\", 1)
    if parts[0].lower() in pm and len(parts) > 1:
        cands.append(os.path.join(pm[parts[0].lower()], parts[1]))
    cands.append(os.path.join(P_DRIVE, q))
    if rel_dir:
        cands.append(os.path.join(rel_dir, q))
    if os.sep != "\\":                       # game paths have backslashes, this system does not
        cands = [c.replace("\\", os.sep) for c in cands]
    for c in cands:
        if os.path.exists(c):
            return os.path.abspath(c)
    return None


# ---------------------------------------------------------------- model json

VEHICLE_CLASS_PROPS = {"vehicle", "car", "tank", "truck", "plane", "helicopter", "ship", "boat", "motorcycle"}


def detect_vehicle(lods, modelcfg, vehicle_cfg):
    reasons = []
    score = 0
    for L in lods:
        kind, cat = L.kind()
        if kind == "Geometry":
            c = (L.get_property("class") or "").lower()
            if c in VEHICLE_CLASS_PROPS:
                reasons.append("geometry class=%s" % c)
                score += 2
        if kind == "Memory":
            names = [n.lower() for n in L.selections()]
            wheels = [n for n in names if re.match(r"wheel_\d_\d", n)]
            if wheels:
                reasons.append("paměť: %d wheel_* bodů" % len(wheels))
                score += 1
            if any(n.startswith("pos_driver") or n == "pos driver" for n in names):
                reasons.append("paměť: pos_driver")
                score += 1
        if cat == "visual":
            pr = [p for p in L.proxies() if re.search(r"wheel|door|kolo|dvere", p["path"], re.I)]
            if pr:
                reasons.append("proxy kol/dveří ve vizuálním LODu")
                score += 1
                break
    if modelcfg and modelcfg.get("animations"):
        srcs = " ".join(str(a.get("source", "")) for a in modelcfg["animations"]).lower()
        if re.search(r"wheel|damper|door|drivingwheel|steering", srcs):
            reasons.append("model.cfg: animace kol/tlumičů/dveří")
            score += 1
    if vehicle_cfg:
        chain = " ".join(str(vehicle_cfg.get(k, "")) for k in ("__parent__",)).lower()
        if "car" in chain or vehicle_cfg.get("SimulationModule") is not None:
            reasons.append("config: SimulationModule / CarScript")
            score += 2
    return {"isVehicle": score >= 2, "score": score, "reasons": reasons}


def _cfg_stamp(path):
    """Size+mtime of the model.cfg and config.cpp that apply to this model."""
    out = []
    for name in ("model.cfg", "config.cpp"):
        f = cfg.find_up(os.path.dirname(os.path.abspath(path)), name)
        try:
            st = os.stat(f) if f else None
            out.append((f, st.st_size, st.st_mtime) if st else (name, 0, 0))
        except OSError:
            out.append((name, 0, 0))
    return tuple(out)


def load_model(path, force=False):
    path = os.path.abspath(path)
    st = os.stat(path)
    with LOCK:
        ent = STATE["models"].get(path)
        # model.cfg and config.cpp are cached inside ent["json"] but live in
        # their own files, so a p3d that did not change would keep serving the
        # old animations - the reason a rebuild needed the whole server killed
        # before a new bone showed up. Their stamps are part of the check now.
        if ent and not force and ent["mtime"] == st.st_mtime and ent["size"] == st.st_size                 and ent.get("cfg_stamp") == _cfg_stamp(path):
            return ent
    with open(path, "rb") as f:
        data = f.read()
    ent = {"path": path, "mtime": st.st_mtime, "size": st.st_size, "json": None,
           "cfg_stamp": _cfg_stamp(path)}
    if data[:4] == b"MLOD":
        lods = mlod.parse(data)
        ent["format"] = "MLOD"
        ent["lods"] = lods
        infer_prefix_map(path, lods)
    elif data[:4] == e3m.MAGIC:
        ent["format"] = "E3M"
        ent["e3m"] = e3m.parse(data)
        ent["lods"] = ent["e3m"].lods
        infer_prefix_map(path, ent["lods"])
    elif data[:4] == b"ODOL":
        ent["format"] = "ODOL"
        ent["lods"] = []
        ent["odol"] = odol.read_header(path)
    else:
        raise ValueError("not a p3d or e3m (header %r)" % data[:4])
    with LOCK:
        STATE["models"][path] = ent
        while len(STATE["models"]) > 12:
            STATE["models"].popitem(last=False)
    return ent


def model_json(path, with_cfg=True, force=False):
    ent = load_model(path, force)
    if not force:
        key = "json" if with_cfg else "json_nocfg"
        if ent.get(key) is not None:
            return ent[key]
        if with_cfg is False and ent.get("json") is not None:
            return ent["json"]          # a full parse answers a cfg=0 ask too
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    out = OrderedDict(path=path, name=name, format=ent["format"])
    if ent["format"] == "ODOL":
        h = ent["odol"]
        out.update(version=h["version"], lods=h["lods"], bbox=h["bbox"], boundingSphere=h["boundingSphere"],
                   modelcfg=None, vehicle=None, detection={"isVehicle": False, "score": 0, "reasons": ["ODOL: jen hlavička"]})
        ent["json"] = out
        return out
    lods = ent["lods"]
    out["lods"] = [L.to_json() for L in lods]
    modelcfg = vehicle = None
    errors = []
    own = ent.get("e3m")
    if own:
        out["e3m"] = own.meta
        out["e3mDraft"] = own.draft
        modelcfg = e3m.motions_to_cfg(own.meta)
        if modelcfg:
            modelcfg["file"] = path
    if with_cfg:
        mc = None if own else cfg.find_up(os.path.dirname(path), "model.cfg")
        if mc:
            try:
                modelcfg = cfg.model_cfg_info(cfg.parse_file(mc), stem)
                if modelcfg is not None:
                    modelcfg["file"] = mc
            except Exception as e:  # noqa: BLE001
                errors.append("model.cfg: %s" % e)
        cc = cfg.find_up(os.path.dirname(path), "config.cpp")
        if cc:
            try:
                r = cfg.find_vehicle_class(cfg.parse_file(cc), stem)
                if r:
                    vehicle = OrderedDict(className=r[0], file=cc, cfg=r[1])
            except Exception as e:  # noqa: BLE001
                errors.append("config.cpp: %s" % e)
    out["modelcfg"] = modelcfg
    out["vehicle"] = vehicle
    out["detection"] = detect_vehicle(lods, modelcfg, vehicle["cfg"] if vehicle else None)
    out["errors"] = errors
    out["prefixMap"] = dict(STATE["prefix_map"])
    # Only a full parse goes in the shared cache. A cfg=0 request - proxies ask
    # for those, and so does anything poking at the geometry - used to land here
    # too, and every later load got it back: the editor then reported no
    # model.cfg and the animation panel came up empty.
    # A parse whose model.cfg / config.cpp read FAILED is not cached either: a
    # rebuild writes the p3d seconds before the configs, and the editor's live
    # reload can land in between - the half-written config raised, the result
    # went into the cache, and every load until a restart came back without
    # animations. Left uncached, the next request simply parses again.
    cfg_failed = any(str(e).startswith(("model.cfg", "config.cpp")) for e in errors)
    if with_cfg and not cfg_failed:
        ent["json"] = out
    elif not with_cfg:
        ent["json_nocfg"] = out
    return out


def e3m_from_page(lods, meta, ent, path):
    """the page's LODs and E3M fields as one model; a P3D brings the bones and motions of its model.cfg along"""
    stem = os.path.splitext(os.path.basename(path))[0]
    own = ent.get("e3m") if ent else None
    if own or meta:
        m = e3m.from_lods(lods, stem, meta or own.meta, extra=own.extra if own else None)
        m.geometry = own.geometry if own else None
        return m
    page = model_json(ent["path"]) if ent else {}
    veh = page.get("vehicle")
    return e3m.from_lods(lods, stem, modelcfg=page.get("modelcfg"), vehicle=veh and veh["cfg"])


def page_lods(lods_json, base_lods):
    lods = []
    for j in lods_json:
        base = next((B for B in base_lods if abs(B.res - float(j["res"])) <= max(1e-6, abs(B.res) * 1e-6)), None)
        lods.append(mlod.Lod.from_json(j, keep_raw_from=base))
    return lods


def check_page(j):
    """the checker's findings for what the page holds now, saved or not"""
    src = j.get("source")
    ent = load_model(src) if src and os.path.isfile(src) else None
    m = e3m_from_page(page_lods(j.get("lods", []), ent["lods"] if ent else []), j.get("e3m"), ent, src or "model")
    return {"ok": True, "report": e3m.check(m), "lost": m.lost, "e3m": m.meta}


def save_model(path, lods_json, backup=True, source=None, meta=None):
    """Write the editor's LODs. `source` is the file the JSON came from; its
    parsed LODs are the base for snapping unchanged values back to the
    original bits (so 'save as' of an untouched model is byte-identical)."""
    path = os.path.abspath(path)
    ent = None
    for cand in ([os.path.abspath(source)] if source else []) + [path]:
        with LOCK:
            ent = STATE["models"].get(cand)
        if ent is None and os.path.isfile(cand):
            try:
                ent = load_model(cand)
            except Exception:  # noqa: BLE001
                ent = None
        if ent is not None:
            break
    base_lods = ent["lods"] if ent and ent.get("format") in ("MLOD", "E3M") else []
    sys.stderr.write("%s save %s <- source %s: base %d LODs\n" % (time.strftime("%H:%M:%S"), path, source, len(base_lods)))
    lods = page_lods(lods_json, base_lods)
    # built before the backup, so a model that cannot be written leaves nothing behind
    m = e3m_from_page(lods, meta, ent, path) if path.lower().endswith(".e3m") else None
    bak = None
    if backup and os.path.isfile(path):
        bak = path + time.strftime(".bak_%Y%m%d_%H%M%S")
        with open(path, "rb") as f, open(bak, "wb") as g:
            g.write(f.read())
    res = {"ok": True, "backup": bak, "lods": len(lods)}
    if m:
        res["bytes"], res["report"] = e3m.write(path, m)
        res["draft"], res["lost"] = m.draft, m.lost
    else:
        res["bytes"] = mlod.write(path, lods)
        src = meta or {}
        res["left"] = [k for k in ("states", "motions", "uses", "parts") if src.get(k)]
    with LOCK:
        STATE["models"].pop(path, None)
    return res


# ---------------------------------------------------------------- html

def editor_html(serve=True):
    import mlod_edit
    html = mlod_edit.HTML
    html = html.replace("__MESHJSON__", '{"flipX":true,"pts":[],"faces":[],"materials":[{"name":"zbytek","path":""}]}')
    html = html.replace("__TEXB64__", "")
    html = html.replace("__NAME__", "")
    html = html.replace("__VEHICLEJS__", vehicle_scripts(inline=not serve))
    return html


def vehicle_files():
    if not os.path.isdir(VEH_DIR):
        return []
    return sorted(f for f in os.listdir(VEH_DIR) if f.endswith(".js"))


def vehicle_scripts(inline=False):
    files = vehicle_files()
    if inline:
        parts = []
        for f in files:
            with open(os.path.join(VEH_DIR, f), "r", encoding="utf-8") as fh:
                parts.append("// ---- %s\n%s" % (f, fh.read().replace("</script", "<\\/script")))
        return "<script>\n%s\n</script>" % "\n".join(parts)
    return "\n".join('<script src="/veh/%s?v=%d"></script>' % (f, int(os.path.getmtime(os.path.join(VEH_DIR, f)))) for f in files)


# ---------------------------------------------------------------- bridge

def bridge_submit(op, args, timeout=20.0):
    with BRIDGE["cond"]:
        cid = BRIDGE["next_id"]
        BRIDGE["next_id"] += 1
        cmd = {"id": cid, "op": op, "args": args or {}, "t": time.time()}
        ev = threading.Event()
        BRIDGE["pending"][cid] = {"event": ev, "result": None}
        BRIDGE["queue"].append(cmd)
        BRIDGE["cond"].notify_all()
    if time.time() - STATE["client_seen"] > 45:
        with BRIDGE["cond"]:
            # nobody is polling; fail fast so Claude knows the page is closed
            BRIDGE["pending"].pop(cid, None)
            try:
                BRIDGE["queue"].remove(cmd)
            except ValueError:
                pass
        return {"ok": False, "error": "editor není otevřený (žádný prohlížeč se nehlásí na /api/poll)"}
    if not ev.wait(timeout):
        with BRIDGE["cond"]:
            BRIDGE["pending"].pop(cid, None)
        return {"ok": False, "error": "timeout %.0fs waiting for the editor" % timeout, "op": op}
    with BRIDGE["cond"]:
        res = BRIDGE["pending"].pop(cid)["result"]
    return res


def _tree_stamp(path, exts):
    """Newest mtime and total size under a directory, for files with `exts`."""
    newest, total, n = 0.0, 0, 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                if exts and not f.lower().endswith(exts):
                    continue
                try:
                    st = os.stat(os.path.join(root, f))
                except OSError:
                    continue
                newest = max(newest, st.st_mtime)
                total += st.st_size
                n += 1
    except OSError:
        pass
    return [round(newest, 3), total, n]


def watch_stamp():
    """What the editor watches so it can reload a model as it is rebuilt.

    Separate stamps for the model itself, its proxies, its textures and its
    config: a texture-only change needs no reparse, just a cache drop.
    """
    with LOCK:
        path = STATE["current"] or STATE["start_path"]
    if not path or not os.path.isabs(path):
        return None
    d = os.path.dirname(path)
    try:
        st = os.stat(path)
        model = [round(st.st_mtime, 3), st.st_size, 1]
    except OSError:
        model = [0.0, 0, 0]
    return {"model": model,
            "proxy": _tree_stamp(os.path.join(d, "proxy"), (".p3d", ".e3m")),
            "tex": _tree_stamp(os.path.join(d, "data"), (".paa", ".png", ".rvmat")),
            "cfg": _cfg_stamp_list(path)}


def _cfg_stamp_list(path):
    out = [0.0, 0, 0]
    for name in ("model.cfg", "config.cpp"):
        f = cfg.find_up(os.path.dirname(os.path.abspath(path)), name)
        try:
            st = os.stat(f) if f else None
        except OSError:
            st = None
        if st:
            out[0] = max(out[0], round(st.st_mtime, 3))
            out[1] += st.st_size
            out[2] += 1
    return out


def bridge_poll(wait):
    """Long-poll for commands, returning early when there is other news.

    A rebuild writing the model, or a build step posting progress, ends the wait
    so the editor picks it up within a second instead of sitting out the full
    25 s. The file stamps are read outside BRIDGE's condition, never while
    holding it, so the two locks are only ever taken one at a time.
    """
    deadline = time.time() + wait
    base_watch = watch_stamp()
    with LOCK:
        base_seq = PROGRESS["seq"]
    while True:
        with BRIDGE["cond"]:
            STATE["client_seen"] = time.time()
            if not BRIDGE["queue"] and time.time() < deadline:
                BRIDGE["cond"].wait(min(0.8, max(0.01, deadline - time.time())))
            if BRIDGE["queue"]:
                cmds = list(BRIDGE["queue"])
                BRIDGE["queue"].clear()
                STATE["client_seen"] = time.time()
                return cmds
            out_of_time = time.time() >= deadline
        if out_of_time:
            return []
        with LOCK:
            seq = PROGRESS["seq"]
        if seq != base_seq or watch_stamp() != base_watch:
            return []


def bridge_result(j):
    with BRIDGE["cond"]:
        p = BRIDGE["pending"].get(int(j.get("id", -1)))
        if p is None:
            return False
        p["result"] = {"ok": bool(j.get("ok", True)), "result": j.get("result"), "error": j.get("error")}
        BRIDGE["log"].append({"t": time.time(), "id": j.get("id"), "ok": p["result"]["ok"]})
        p["event"].set()
    return True


# ---------------------------------------------------------------- livery projects

def livery_list(d):
    out = []
    for folder in (d, os.path.join(d, "livery")):
        if not folder or not os.path.isdir(folder):
            continue
        for n in sorted(os.listdir(folder), key=str.lower):
            if n.lower().endswith(".livery.json"):
                f = os.path.join(folder, n)
                out.append({"name": n[:-len(".livery.json")], "path": f, "mtime": os.path.getmtime(f)})
    return {"ok": True, "projects": out}


def _safe_rel(name):
    name = name.replace("\\", "/").lstrip("/")
    if not name or ".." in name.split("/") or ":" in name:
        raise ValueError("bad image name: %s" % name)
    return name


def livery_save(j):
    path = j.get("path")
    if not path or not os.path.isabs(path) or not path.lower().endswith(".livery.json"):
        raise ValueError("path must be an absolute *.livery.json")
    base = os.path.dirname(path)
    os.makedirs(base, exist_ok=True)
    written = []
    for name, data in (j.get("images") or {}).items():
        m = re.match(r"^data:image/png;base64,(.*)$", data or "", re.S)
        if not m:
            raise ValueError("png dataURL expected for %s" % name)
        out = os.path.join(base, _safe_rel(name))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = out + ".tmp"
        with open(tmp, "wb") as f:
            f.write(base64.b64decode(m.group(1)))
        os.replace(tmp, out)
        written.append(out)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(j.get("project") or {}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return {"ok": True, "path": path, "images": written}


BAKE = {"running": False, "log": None}


def livery_bake(j):
    """run the project's "bake" steps one after another in the background:
    [{"label": "...", "cmd": [...], "cwd": "..."}]; progress goes to the
    editor's indicator, output to bake.log beside the project"""
    path = j.get("path")
    with open(path, encoding="utf-8") as f:
        proj = json.load(f)
    steps = proj.get("bake") or []
    if not steps:
        raise ValueError("the project has no bake steps")
    with LOCK:
        if BAKE["running"]:
            raise ValueError("a bake is already running")
        BAKE["running"] = True
    log = os.path.join(os.path.dirname(path), "bake.log")
    BAKE["log"] = log

    def post(label, step, done=False):
        with LOCK:
            PROGRESS.update({"label": label, "step": step, "steps": len(steps), "done": done,
                             "t": time.time(), "seq": PROGRESS["seq"] + 1})

    def run():
        ok = True
        try:
            with open(log, "w", encoding="utf-8") as lf:
                for i, st in enumerate(steps):
                    post(st.get("label") or " ".join(st["cmd"]), i)
                    lf.write("== %s\n" % " ".join(st["cmd"]))
                    lf.flush()
                    r = subprocess.run(st["cmd"], cwd=st.get("cwd") or os.path.dirname(path),
                                       stdout=lf, stderr=subprocess.STDOUT)
                    if r.returncode != 0:
                        ok = False
                        lf.write("!! exit %d\n" % r.returncode)
                        break
        finally:
            post("zapečeno" if ok else "zapékání selhalo, viz bake.log", len(steps), True)
            with LOCK:
                BAKE["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "started": True, "steps": len(steps), "log": log}


# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = "P3DITOR/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/api/poll" in msg or "/api/tex" in msg or "/veh/" in msg:
            return
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))

    # -- helpers
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=_json_default))

    def _err(self, msg, code=400):
        self._json({"ok": False, "error": msg}, code)

    def _file(self, path, ctype=None, cache=False):
        if not os.path.isfile(path):
            return self._err("not found: %s" % path, 404)
        with open(path, "rb") as f:
            data = f.read()
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        extra = {"Cache-Control": "max-age=3600"} if cache else None
        self._send(200, data, ctype, extra)

    def _body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        return json.loads(raw.decode("utf-8")) if raw else {}

    # -- GET
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        try:
            if p in ("/", "/index.html"):
                return self._send(200, editor_html(True), "text/html; charset=utf-8")
            if p.startswith("/veh/"):
                f = os.path.join(VEH_DIR, os.path.basename(p))
                return self._file(f, "application/javascript; charset=utf-8")
            if p == "/api/status":
                with LOCK:
                    return self._json({"ok": True, "client": time.time() - STATE["client_seen"] < 45,
                                       "clientSeen": STATE["client_seen"], "current": STATE["current"],
                                       "startPath": STATE["start_path"], "pending": len(BRIDGE["pending"]),
                                       "models": list(STATE["models"].keys())})
            if p == "/api/model":
                path = resolve_path(q.get("path", ""))
                if not path:
                    return self._err("model not found: %s" % q.get("path"), 404)
                j = model_json(path, with_cfg=q.get("cfg", "1") != "0", force=q.get("force") == "1")
                with LOCK:
                    STATE["current"] = path
                return self._json(j)
            if p == "/api/proxy":
                rel = q.get("rel")
                raw = q.get("path", "")
                if raw.lower().endswith((".p3d", ".e3m")):
                    path = resolve_path(raw, rel)
                else:
                    path = resolve_path(raw + ".e3m", rel) or resolve_path(raw + ".p3d", rel)
                if not path:
                    return self._json({"ok": False, "error": "proxy not found", "path": raw}, 404)
                return self._json(model_json(path, with_cfg=False))
            if p == "/api/tex":
                return self._tex(q.get("path", ""), q.get("rel"))
            if p == "/api/rvmat":
                path = resolve_path(q.get("path", ""), q.get("rel"))
                if not path:
                    return self._json({"ok": False, "error": "rvmat not found", "path": q.get("path")}, 404)
                rv = cfg.parse_rvmat(path)
                rv["ok"] = True
                return self._json(rv)
            if p == "/api/resolve":
                return self._json({"ok": True, "path": resolve_path(q.get("path", ""), q.get("rel"))})
            if p == "/api/browse":
                return self._browse(q.get("dir", ""), q.get("ext", ""))
            if p == "/api/file":
                path = resolve_path(q.get("path", ""))
                if not path:
                    return self._err("not found", 404)
                return self._file(path, "text/plain; charset=utf-8" if path.lower().endswith((".cfg", ".cpp", ".rvmat", ".txt", ".hpp")) else None)
            if p == "/api/poll":
                wait = min(30.0, max(0.0, float(q.get("wait", "25"))))
                cmds = bridge_poll(wait)
                with LOCK:
                    prog = dict(PROGRESS)
                return self._json({"ok": True, "cmds": cmds, "progress": prog,
                                   "watch": watch_stamp()})
            if p == "/api/fonts":
                return self._json({"ok": True, "fonts": fonts.list_fonts()})
            if p == "/api/font":
                data = fonts.font_bytes(q.get("file", ""), int(q.get("index", "0") or 0))
                return self._send(200, data, "font/ttf")
            if p == "/api/livery/list":
                return self._json(livery_list(q.get("dir", "")))
            if p == "/api/livery/load":
                path = q.get("path", "")
                if not os.path.isfile(path):
                    return self._err("no project at %s" % path, 404)
                with open(path, encoding="utf-8") as f:
                    return self._json({"ok": True, "path": path, "project": json.load(f)})
            if p == "/api/livery/img":
                path = q.get("path", "")
                if not path.lower().endswith(".png"):
                    return self._err("png only", 400)
                return self._file(path, "image/png")
            if p == "/api/log":
                return self._json({"ok": True, "log": list(BRIDGE["log"]),
                                   "jsErrors": [r for r in BRIDGE["log"] if r.get("js")]})
            return self._err("unknown endpoint %s" % p, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._err("%s: %s" % (type(e).__name__, e), 500)

    def _tex(self, raw, rel):
        raw = raw.strip()
        if raw.startswith("#("):
            png = paa.procedural_png(raw)
            if not png:
                return self._err("procedural texture without a colour", 404)
            return self._file(png, "image/png", cache=True)
        path = resolve_path(raw, rel)
        if not path:
            return self._err("texture not found: %s" % raw, 404)
        low = path.lower()
        if low.endswith(".paa"):
            try:
                png = paa.paa_to_png(path)
            except Exception as e:  # noqa: BLE001
                return self._err("paa: %s" % e, 500)
            # type from the extension: with no DayZ Tools to convert with, this
            # can be a JPEG preview shipped beside the .paa, not a PNG
            return self._file(png, None, cache=True)
        return self._file(path, None)            # a PNG beside a model is often drawn anew while it is open

    def _browse(self, d, ext=""):
        d = (d or "").strip().strip('"')
        want = "." + ext.strip().lstrip(".").lower() if ext else (".p3d", ".e3m")
        if not d:
            roots = [P_DRIVE]
            for extra in (os.path.dirname(HERE), "C:\\repos"):
                if os.path.isdir(extra) and extra not in roots:
                    roots.append(extra)
            return self._json({"ok": True, "dir": "", "parent": None,
                               "dirs": [{"name": r, "path": r} for r in roots if os.path.isdir(r)], "files": []})
        d = os.path.abspath(d)
        if not os.path.isdir(d):
            return self._err("not a directory: %s" % d, 404)
        dirs, files = [], []
        try:
            for name in sorted(os.listdir(d), key=str.lower):
                full = os.path.join(d, name)
                if os.path.isdir(full):
                    dirs.append({"name": name, "path": full})
                elif name.lower().endswith(want):
                    files.append({"name": name, "path": full, "size": os.path.getsize(full)})
        except PermissionError:
            pass
        parent = os.path.dirname(d)
        if parent == d:
            parent = ""
        return self._json({"ok": True, "dir": d, "parent": parent, "dirs": dirs, "files": files})

    # -- POST
    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        p = u.path
        try:
            j = self._body_json()
            if p == "/api/save":
                path = j.get("path")
                if not path:
                    return self._err("path missing")
                if not os.path.isabs(path):
                    r = resolve_path(path)
                    if not r:
                        return self._err("cannot resolve %s" % path)
                    path = r
                res = save_model(path, j.get("lods", []), backup=bool(j.get("backup", True)), source=j.get("source"),
                                 meta=j.get("e3m"))
                return self._json(res)
            if p == "/api/e3m/check":
                return self._json(check_page(j))
            if p == "/api/shot":
                os.makedirs(SHOT_DIR, exist_ok=True)
                data = j.get("png", "")
                m = re.match(r"^data:image/png;base64,(.*)$", data, re.S)
                if not m:
                    return self._err("png dataURL expected")
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", j.get("name") or time.strftime("shot_%Y%m%d_%H%M%S"))
                if not name.lower().endswith(".png"):
                    name += ".png"
                out = j.get("out") or os.path.join(SHOT_DIR, name)
                with open(out, "wb") as f:
                    f.write(base64.b64decode(m.group(1)))
                return self._json({"ok": True, "path": out})
            if p == "/api/cmd":
                res = bridge_submit(j.get("op", ""), j.get("args") or {}, float(j.get("timeout") or 20))
                if res.get("ok") and isinstance(res.get("result"), dict) and "png" in res["result"] and j.get("out"):
                    data = res["result"].pop("png")
                    m = re.match(r"^data:image/png;base64,(.*)$", data or "", re.S)
                    if m:
                        with open(j["out"], "wb") as f:
                            f.write(base64.b64decode(m.group(1)))
                        res["result"]["saved"] = j["out"]
                return self._json(res)
            if p == "/api/result":
                return self._json({"ok": bridge_result(j)})
            if p == "/api/livery/save":
                return self._json(livery_save(j))
            if p == "/api/livery/bake":
                return self._json(livery_bake(j))
            if p == "/api/progress":
                with LOCK:
                    PROGRESS.update({"label": str(j.get("label") or ""),
                                     "step": int(j.get("step") or 0),
                                     "steps": int(j.get("steps") or 0),
                                     "done": bool(j.get("done")),
                                     "t": time.time(),
                                     "seq": PROGRESS["seq"] + 1})
                    return self._json({"ok": True, "seq": PROGRESS["seq"]})
            if p == "/api/jserror":
                rec = {"t": time.time(), "js": True, "msg": j.get("msg"), "file": j.get("file"), "line": j.get("line"), "col": j.get("col")}
                BRIDGE["log"].append(rec)
                sys.stderr.write("%s JS ERROR %s:%s:%s %s\n" % (time.strftime("%H:%M:%S"), rec["file"], rec["line"], rec["col"], rec["msg"]))
                return self._json({"ok": True})
            if p == "/api/open":
                path = resolve_path(j.get("path", ""))
                if not path:
                    return self._err("not found", 404)
                with LOCK:
                    STATE["start_path"] = path
                return self._json({"ok": True, "path": path})
            return self._err("unknown endpoint %s" % p, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._err("%s: %s" % (type(e).__name__, e), 500)


def _json_default(o):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:
        pass
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


# ---------------------------------------------------------------- main

def main(argv):
    port = DEFAULT_PORT
    open_browser = True
    start = None
    it = iter(argv)
    for a in it:
        if a == "--port":
            port = int(next(it))
        elif a.startswith("--port="):
            port = int(a.split("=", 1)[1])
        elif a == "--no-browser":
            open_browser = False
        elif not a.startswith("--"):
            start = os.path.abspath(a)
    refresh_drive_prefixes()
    if start:
        if not os.path.isfile(start):
            print("model not found:", start)
            return 2
        STATE["start_path"] = start
        try:
            load_model(start)
        except Exception as e:  # noqa: BLE001
            print("warning: cannot parse %s: %s" % (start, e))
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = "http://127.0.0.1:%d/" % port
    if start:
        url += "?open=" + urllib.parse.quote(start)
    print("P3DITOR server: %s  (Ctrl+C ukončí)" % url)
    print("  ovládání: py p3ditor_ctl.py status | shot out.png | cam ... | help")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
