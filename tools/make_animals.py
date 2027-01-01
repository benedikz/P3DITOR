"""Makes the seven animals of models/<name>/src fit for the game: one scale and density, levels of detail, bones, coats,
warmth and motions.

    py -3 tools/make_animals.py [names] [--shape] [--move] [--to folder]

Writes <folder>/<name>.e3m with textures/ beside it and its motions in <folder>/anims; the folder is models/<name> unless said.
Shapes live in animals_mesh.py and animals_mouth.py, postures in animals_pose.py, coats in animals_coat.py, motions in animals_move.py;
animals_iron.py takes the creases out of the skin.
"""
import pickle
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import animals_coat as coats  # noqa: E402
import animals_iron as iron  # noqa: E402
import animals_mesh as mesh  # noqa: E402
import animals_pose as poses  # noqa: E402
from animals_mesh import ANIMALS, ROOT, V  # noqa: E402

from p3dlib import e3m, mlod  # noqa: E402

KEPT = ROOT / "models/.animals"

# What each gives off at rest in watts (Kleiber: 3.4 W × kg^0.75), how much it weighs and how thick its coat is.
WARM = {"zajic": (4.0, 0.016), "vlk": (38, 0.045), "jelen": (165, 0.030), "kocka": (4.5, 0.014), "kocka2": (4.8, 0.016), "kocka3": (4.3, 0.012), "krava": (600, 0.008)}
WARM = {k: dict(mass=m, power=round(3.4 * m**0.75, 1), coat=c) for k, (m, c) in WARM.items()}


def shaped(name, again=False):
    """the animal at its rest with its levels; reckoned once"""
    KEPT.mkdir(exist_ok=True)
    f = KEPT / f"{name}.pickle"
    code = max((Path(__file__).parent / n).stat().st_mtime for n in ("animals_mesh.py", "animals_mouth.py", "animals_pose.py", "animals_iron.py"))
    if f.exists() and f.stat().st_mtime > code and not again:
        return pickle.loads(f.read_bytes())
    b, fine, goals = mesh.shape(name)
    b = poses.rested(b)
    # A cat's ears are folds themselves.
    if not name.startswith("kocka"):
        print(name, mesh.unfolded(b))
    if name == "jelen":
        # Its withers came as a corner.
        print(name, mesh.softened(b, mesh.V(0, 1.305, 0.43), 0.24))
    b.size = float(np.ptp(b.p[b.part == 0][:, 2]))
    b.kinds = mesh.kinds(b)
    if name == "kocka3":
        # What is left of its own whiskers and brows lies on it like patches.
        gone = [i for i, k in b.kinds.items() if k == "whisker" and (b.part == i).sum() < 16]
        b.lods[0] = b.lods[0][~np.isin(b.part[b.lods[0][:, 0]], gone)]
        b.kinds = {i: k for i, k in b.kinds.items() if i not in gone}
    b.girth = mesh.girth(b, b.lods[0])
    if "mouth" in b.spec:
        mesh.jawed(b)
    # Eyes go with the head, or the lids would carry them off.
    for i, k in b.kinds.items():
        if k.startswith("eye"):
            own = "eye_" + "lr"[int(k[3])]
            b.w[b.part == i] = np.eye(len(b.names))[b.i(own if b.has(own) else "head")]
        elif k == "whisker":
            b.w[b.part == i] = np.eye(len(b.names))[b.i("head")]
    print(name, mesh.righted(b))
    more, said = mesh.levels(b, b.lods[0], goals[1:])
    b.lods = [b.lods[0], *more]
    b.ao = coats.shade(b.p0, b.n0, b.lods[0])
    said += f"; {mesh.recoloured(b)} recoloured"
    b.w = iron.ironed(b)
    used, f_ = np.unique(fine[3], return_inverse=True)
    p, f_ = fine[2][used], f_.reshape(-1, 3)
    b.fine_ao = (p, coats.shade(p, mesh.normals(p, f_), f_))
    print(name, [len(x) for x in b.lods], said, {k: list(b.kinds.values()).count(k) for k in sorted(set(b.kinds.values()))})
    f.write_bytes(pickle.dumps((b, fine)))
    return b, fine


def lod(b, k, res):
    """one level as the writer wants it: +Z behind"""
    f = b.lods[k]
    used = np.unique(f)
    where = np.full(len(b.p), -1)
    where[used] = np.arange(len(used))
    f, p, n, w, uv = where[f], b.p[used], b.n[used], b.w[used], b.uv[used]
    x = mlod.Lod(res)
    turn = V(1, 1, -1)
    x.points, x.normals = (p * turn).astype(np.float32), (-n * turn).astype(np.float32)
    x.pt_flags, x.face_nv = np.zeros(len(p), np.uint32), np.full(len(f), 3, np.uint8)
    x.face_pt = np.pad(f, ((0, 0), (0, 1))).astype(np.int32)
    x.face_nrm = x.face_pt.copy()
    x.face_uv = np.pad(uv[f], ((0, 0), (0, 1), (0, 0))).astype(np.float32)
    x.face_flags, x.face_tex, x.face_mat = np.zeros(len(f), np.uint32), np.zeros(len(f), np.int32), np.zeros(len(f), np.int32)
    x.textures, x.materials = [""], [b.name]
    for i, name in enumerate(b.names):
        if w[:, i].max() < 0.004:
            continue
        s = mlod.Selection.empty(name, len(p), len(f))
        s.pt[:] = [mlod.byte_from_weight(float(q)) if q > 0.004 else 0 for q in w[:, i]]
        s.face[:] = (w[:, i] > 0.004)[f].all(1)
        x.taggs.append((name, s))
    return x


def write(b, to):
    spec, warm = b.spec, WARM[b.name]
    bones = [dict({"name": k, "at": [round(float(q), 6) for q in b.at[k]]}, **({"parent": b.up[k]} if b.up[k] else {})) for k in b.names]
    body = [k for k in ("spine1", "spine", "pelvis") if b.has(k)][0]
    heat = {"sources": [{"name": "tělo", "part": body, "power": warm["power"], "radiant": 0.0, "inside": 1.0}],
            "layers": [{"name": "srst", "thickness": warm["coat"], "density": 45, "capacity": 1400, "conducts": 0.045, "absorbs": 0.85},
                       {"name": "kůže", "thickness": 0.002 if warm["mass"] < 60 else 0.005, "density": 1100, "capacity": 3500, "conducts": 0.35, "absorbs": 0.9},
                       {"name": "tkáň", "thickness": 0.05 if warm["mass"] > 20 else 0.02, "density": 1050, "capacity": 3500, "conducts": 0.5, "absorbs": 0.9}]}
    m = e3m.from_lods([lod(b, k, k + 1) for k in range(len(b.lods))], b.name,
                      meta={"asset": {"name": b.name, "title": spec["title"], "generator": "P3DITOR tools/make_animals.py"}, "bones": bones, "heat": heat, "physics": {"mass": warm["mass"]}})
    for k in m.meta["materials"]:
        if k["name"] == "none":
            continue
        k.update(tint=[1, 1, 1], roughness=1.0, metallic=0.0, alpha="opaque", maps={w: f"textures/{b.name}_{w}.png" for w in ("color", "normal", "orm")})
    m.meta["materials"] = [k for k in m.meta["materials"] if k["name"] != "none"] if all(d["material"] == 0 for x in m.meta["meshes"] for d in x.get("draws", [])) else m.meta["materials"]
    size, report = e3m.write(str(to / f"{b.name}.e3m"), m, p3d_block=False)
    print(b.name, size, "B", [r for r in report if r][:5])


def paint(b, fine, to):
    (to / "textures").mkdir(parents=True, exist_ok=True)
    d = coats.Dots(b, b.spec["texture"])
    for w, i in zip(("color", "normal", "orm"), coats.coat(b, d, fine)):
        Image.fromarray((np.clip(i, 0, 1) * 255 + 0.5).astype(np.uint8)).save(to / f"textures/{b.name}_{w}.png", optimize=True)


def main():
    args = sys.argv[1:]
    folder = Path(args.pop(args.index("--to") + 1)) if "--to" in args else None
    names = [a for a in args if not a.startswith("--")] or list(ANIMALS)
    all_ = not ({"--shape", "--move"} & set(args))
    for name in names:
        to = folder or ROOT / f"models/{name}"
        b, fine = shaped(name)
        if all_ or "--shape" in args:
            paint(b, fine, to)
            write(b, to)
        if all_ or "--move" in args:
            import animals_move
            animals_move.move(b, to)


if __name__ == "__main__":
    main()
