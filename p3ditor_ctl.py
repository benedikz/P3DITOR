"""Remote control for the running P3DITOR editor (the bridge Claude uses).

    py p3ditor_ctl.py status                       is the page open, which model
    py p3ditor_ctl.py open  <model.p3d>            open a model in the editor
    py p3ditor_ctl.py state                        LODs, selections, camera, animation values
    py p3ditor_ctl.py shot  out.png [w h]          screenshot of the viewport (default 1600x900)
    py p3ditor_ctl.py cam   yaw=0.6 pitch=0.3 dist=9 target=0,1,0   (radians, metres, engine coords)
    py p3ditor_ctl.py cam   fit [selection]        frame the model or a selection
    py p3ditor_ctl.py look  from=x,y,z at=x,y,z    camera by position (engine coords)
    py p3ditor_ctl.py lod   <index|res|kind>       active LOD (e.g. 0, 1e13, geometry, memory)
    py p3ditor_ctl.py show  <lod,...> [--only]     make LODs visible (--only hides the rest)
    py p3ditor_ctl.py hide  <lod,...>
    py p3ditor_ctl.py select <name> [more...]      highlight selections of the active LOD
    py p3ditor_ctl.py select none
    py p3ditor_ctl.py anim  <source> <value>       set an animation source (e.g. DoorsDriver 1)
    py p3ditor_ctl.py anim  reset
    py p3ditor_ctl.py move  [<motion> [speed|at=0.4]] motions of a skinned model: list, play, or stand still at a part
    py p3ditor_ctl.py move  stop | bones | nobones
    py p3ditor_ctl.py mem   set <name> x y z       move/create a memory point (engine coords)
    py p3ditor_ctl.py mem   del <name>
    py p3ditor_ctl.py proxy list | set <sel> pos=x,y,z [rot=rx,ry,rz deg] | del <sel>
    py p3ditor_ctl.py prop  set <key> <value> [lod]     #Property# on the active LOD
    py p3ditor_ctl.py view  key=value ...          wire=1 labels=0 proxies=1 geoAlpha=0.35 space=engine|file
    py p3ditor_ctl.py say   "text"                 toast for the user
    py p3ditor_ctl.py mark  x,y,z "label"          3D marker the user sees (mark clear)
    py p3ditor_ctl.py heat  [min]                   focus heatmap the user painted
    py p3ditor_ctl.py heat  clear | note "text"
    py p3ditor_ctl.py save  [path]                 write the model (backup kept)
    py p3ditor_ctl.py eval  "<js>"                 run JS in the page (returns JSON)
    py p3ditor_ctl.py fly   from=x,y,z at=x,y,z [ms=900]   visible camera move
    py p3ditor_ctl.py activity "text"              what Claude is doing (line under the indicator)
    py p3ditor_ctl.py review spec.json [out.json]  faces to approve: {title,text,faces,lod,views:[{from,at,label}]}
    py p3ditor_ctl.py nudge spec.json              user moves parts in mm steps: {title,text,parts:[{sel,label,pivot}],view}
    py p3ditor_ctl.py nudge-poll [out.json]        the user's offsets once they pressed Hotovo
    py p3ditor_ctl.py raw   <op> '<json args>'
Environment: P3DITOR_PORT (default 8765).
"""
import json
import os
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass
PORT = int(os.environ.get("P3DITOR_PORT", "8765"))
BASE = "http://127.0.0.1:%d" % PORT


def call(op, args=None, timeout=30, out=None):
    body = {"op": op, "args": args or {}, "timeout": timeout}
    if out:
        body["out"] = os.path.abspath(out)
    req = urllib.request.Request(BASE + "/api/cmd", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout + 5) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        return {"ok": False, "error": "server neběží na %s (%s) - spusť: py mlod_edit.py serve" % (BASE, e)}


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        return {"ok": False, "error": "server neběží na %s (%s)" % (BASE, e)}


def kv(args):
    out = {}
    for a in args:
        if "=" not in a:
            continue
        k, v = a.split("=", 1)
        if "," in v:
            try:
                out[k] = [float(x) for x in v.split(",")]
                continue
            except ValueError:
                out[k] = v.split(",")
                continue
        try:
            out[k] = float(v) if "." in v or "e" in v.lower() else int(v)
        except ValueError:
            out[k] = {"true": True, "false": False}.get(v.lower(), v)
    return out



def _heat_text(rep):
    """The focus marks as something readable in a terminal."""
    out = []
    if rep.get("note"):
        out.append("vzkaz: %s" % rep["note"])
    if not rep.get("blobs"):
        out.append("nic není označené")
        return "\n".join(out)
    out.append("%d značek ve %d místech, souřadnice %s"
               % (rep["marks"], len(rep["blobs"]), rep.get("space", "engine")))
    for i, b in enumerate(rep["blobs"], 1):
        at = ",".join("%.3f" % v for v in b["at"])
        out.append("")
        out.append("%d. %s   r=%.0f cm   %d dotyků   síla %.2f"
                   % (i, at, b["radius"] * 100, b["dabs"], b["peak"]))
        for s in b["selections"]:
            out.append("     %-30s %5.1f %% selekce (%d b)"
                       % (s["name"], s["ofSel"] * 100, s["points"]))
    return "\n".join(out)


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "status":
        res = get("/api/status")
    elif cmd == "open":
        res = call("open", {"path": os.path.abspath(rest[0]) if os.path.exists(rest[0]) else rest[0]}, timeout=120)
    elif cmd == "heat":
        if rest and rest[0] == "clear":
            res = call("heat.clear", {})
        elif rest and rest[0] == "note":
            res = call("heat.note", {"text": rest[1] if len(rest) > 1 else ""})
        else:
            args = {"min": float(rest[0])} if rest else {}
            r = call("heat.get", args)
            if not r.get("ok"):
                print(json.dumps(r, ensure_ascii=False, indent=1))
                return 1
            print(_heat_text(r["result"]))
            return 0
    elif cmd == "state":
        res = call("state", {})
    elif cmd == "shot":
        out = rest[0] if rest else "shot.png"
        args = {}
        if len(rest) >= 3:
            args = {"w": int(rest[1]), "h": int(rest[2])}
        res = call("screenshot", args, timeout=60, out=out)
    elif cmd == "cam":
        if rest and rest[0] == "fit":
            res = call("camera.fit", {"selection": rest[1] if len(rest) > 1 else None})
        else:
            res = call("camera.set", kv(rest))
    elif cmd == "look":
        res = call("camera.look", kv(rest))
    elif cmd == "lod":
        res = call("lod.set", {"lod": rest[0]})
    elif cmd in ("show", "hide"):
        lods = rest[0].split(",") if rest else []
        res = call("lod.visible", {"lods": lods, "visible": cmd == "show", "only": "--only" in rest})
    elif cmd == "select":
        res = call("select", {"names": [] if rest == ["none"] else rest})
    elif cmd == "anim":
        if rest and rest[0] == "reset":
            res = call("anim.reset", {})
        else:
            res = call("anim.set", {"source": rest[0], "value": float(rest[1])})
    elif cmd == "move":
        if not rest:
            res = call("motion.list", {})
        elif rest[0] == "stop":
            res = call("motion.stop", {})
        elif rest[0] in ("bones", "nobones"):
            res = call("motion.bones", {"on": rest[0] == "bones"})
        elif len(rest) > 1 and rest[1].startswith("at="):
            res = call("motion.seek", {"name": rest[0], "at": float(rest[1][3:])})
        else:
            res = call("motion.play", {"name": rest[0], "speed": float(rest[1]) if len(rest) > 1 else 1})
    elif cmd == "mem":
        if rest[0] == "set":
            res = call("mem.set", {"name": rest[1], "pos": [float(rest[2]), float(rest[3]), float(rest[4])]})
        else:
            res = call("mem.del", {"name": rest[1]})
    elif cmd == "proxy":
        if rest[0] == "list":
            res = call("proxy.list", {})
        elif rest[0] == "set":
            a = kv(rest[2:])
            a["sel"] = rest[1]
            res = call("proxy.set", a)
        else:
            res = call("proxy.del", {"sel": rest[1]})
    elif cmd == "prop":
        res = call("prop.set", {"key": rest[1], "value": rest[2], "lod": rest[3] if len(rest) > 3 else None})
    elif cmd == "view":
        res = call("view", kv(rest))
    elif cmd == "say":
        res = call("say", {"text": " ".join(rest)})
    elif cmd == "mark":
        if rest and rest[0] == "clear":
            res = call("mark.clear", {})
        else:
            res = call("mark", {"pos": [float(x) for x in rest[0].split(",")], "text": " ".join(rest[1:])})
    elif cmd == "save":
        res = call("save", {"path": rest[0] if rest else None}, timeout=120)
    elif cmd == "eval":
        res = call("eval", {"js": " ".join(rest)}, timeout=60)
    elif cmd == "fly":
        res = call("camera.fly", kv(rest), timeout=30)
    elif cmd == "activity":
        res = call("activity", {"text": " ".join(rest)})
    elif cmd == "review":
        # review <spec.json> [out.json]: faces light up, the user approves,
        # rejects or edits them in the editor; blocks until the answer comes
        with open(rest[0], "r", encoding="utf-8") as f:
            spec = json.load(f)
        res = call("review.start", spec, timeout=60)
        if res.get("ok"):
            rid = res["result"]["id"]
            print("čekám na odpověď v P3DITORu (review %d, %d ploch)..." % (rid, res["result"]["faces"]), file=sys.stderr)
            while True:
                r = call("review.poll", {}, timeout=10)
                if not r.get("ok"):
                    time.sleep(2)
                    continue
                v = r["result"]
                if v.get("verdict") and v.get("id") == rid:
                    res = r
                    break
                if not v.get("pending"):
                    res = {"ok": False, "error": "revize zrušena"}
                    break
                time.sleep(1)
            if len(rest) > 1 and res.get("ok"):
                with open(rest[1], "w", encoding="utf-8") as f:
                    json.dump(res["result"], f)
                short = dict(res["result"])
                short["faces"] = len(short["faces"])
                res = {"ok": True, "result": short, "saved": rest[1]}
    elif cmd == "nudge":
        # nudge <spec.json>: panel for the user to move parts in mm steps
        # ({title,text,parts:[{sel,label,pivot?}],view?}); returns at once,
        # read the answer later with nudge-poll [out.json]
        with open(rest[0], "r", encoding="utf-8") as f:
            spec = json.load(f)
        res = call("nudge.start", spec, timeout=60)
    elif cmd == "nudge-poll":
        res = call("nudge.poll", {}, timeout=10)
        if len(rest) > 0 and res.get("ok") and res["result"].get("verdict"):
            with open(rest[0], "w", encoding="utf-8") as f:
                json.dump(res["result"], f)
            res["saved"] = rest[0]
    elif cmd == "raw":
        # JSON inline, or @file.json (Git Bash mangles backslashes in inline
        # arguments, so game paths like \dz\... are safer in a file)
        args = {}
        if len(rest) > 1:
            src = rest[1]
            if src.startswith("@"):
                with open(src[1:], "r", encoding="utf-8") as f:
                    src = f.read()
            args = json.loads(src)
        res = call(rest[0], args, timeout=60)
    else:
        print("unknown command", cmd)
        print(__doc__)
        return 2
    out = json.dumps(res, ensure_ascii=False, indent=1)
    if sys.stdout.isatty() and len(out) > 20000:
        out = out[:20000] + "\n... (zkráceno; přesměruj do souboru pro celý výstup)"
    print(out)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
