"""py -3 tests/test_glb.py [OUT_FOLDER]   A cottage and a creature written as .glb the way Blender does, read back and compared."""
import json
import os
import struct
import sys
import tempfile
from io import BytesIO

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from p3dlib import e3m, glb  # noqa: E402


class Writer:
    def __init__(self):
        self.bin = b""
        self.j = {"asset": {"version": "2.0"}, "bufferViews": [], "accessors": [], "meshes": [], "nodes": [], "materials": [], "scene": 0,
                  "scenes": [{"nodes": []}], "textures": [], "images": []}

    def raw(self, b):
        self.bin += b"\0" * (-len(self.bin) % 4)
        self.j["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(b)})
        self.bin += b
        return len(self.j["bufferViews"]) - 1

    def array(self, a, kind, comp=5126):
        a = np.asarray(a, {5126: "<f4", 5123: "<u2", 5125: "<u4"}[comp])
        self.j["accessors"].append({"bufferView": self.raw(a.tobytes()), "componentType": comp, "count": len(a), "type": kind,
                                    **({"min": a.min(0).tolist(), "max": a.max(0).tolist()} if kind == "VEC3" else {})})
        return len(self.j["accessors"]) - 1

    def picture(self, im):
        b = BytesIO()
        im.save(b, "PNG")
        self.j["images"].append({"bufferView": self.raw(b.getvalue()), "mimeType": "image/png"})
        self.j["textures"].append({"source": len(self.j["images"]) - 1})
        return {"index": len(self.j["textures"]) - 1}

    def mesh(self, p, n, uv, f, material=None, **more):
        a = {"POSITION": self.array(p, "VEC3"), "NORMAL": self.array(n, "VEC3"), "TEXCOORD_0": self.array(uv, "VEC2"), **more}
        prim = {"attributes": a, "indices": self.array(np.asarray(f).reshape(-1), "SCALAR", 5125)}
        if material is not None:
            prim["material"] = material
        self.j["meshes"].append({"primitives": [prim]})
        return len(self.j["meshes"]) - 1

    def node(self, name, top=True, **n):
        self.j["nodes"].append({"name": name, **n})
        if top:
            self.j["scenes"][0]["nodes"].append(len(self.j["nodes"]) - 1)
        return len(self.j["nodes"]) - 1

    def write(self, path):
        self.j["buffers"] = [{"byteLength": len(self.bin)}]
        j = json.dumps({k: v for k, v in self.j.items() if v != []}).encode()
        j += b" " * (-len(j) % 4)
        b = self.bin + b"\0" * (-len(self.bin) % 4)
        with open(path, "wb") as f:
            f.write(b"glTF" + struct.pack("<III", 2, 28 + len(j) + len(b), len(j)) + b"JSON" + j + struct.pack("<I", len(b)) + b"BIN\0" + b)


def box(half, at=(0, 0, 0)):
    p, n, uv, f = [], [], [], []
    for a in range(3):
        for s in (1, -1):
            u, v = np.eye(3)[(a + 1) % 3], np.eye(3)[(a + 2) % 3]
            w = np.eye(3)[a] * s
            k = len(p)
            for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p.append((w + u * x * s + v * y) * half + at)
                n.append(w)
                uv.append(((x + 1) / 2, (1 - y) / 2))
            f += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
    return np.array(p), np.array(n), np.array(uv), np.array(f)


def bricks():
    y, x = np.mgrid[:256, :256]
    row = y // 32
    line = (y % 32 < 3) | ((x + 32 * (row % 2)) % 64 < 3)
    c = np.where(line[..., None], (150, 145, 138), np.stack([150 + 14 * np.sin(row * 7.0 + (x + 32 * (row % 2)) // 64 * 3), 0 * x + 74.0, 0 * x + 56.0], -1))
    orm = np.stack([0 * x + 255, np.where(line, 240, 190), 0 * x], -1)
    return Image.fromarray(c.astype(np.uint8)), Image.fromarray(orm.astype(np.uint8))


def cottage(path):
    w = Writer()
    c, o = bricks()
    w.j["materials"] = [
        {"name": "Red Brick", "pbrMetallicRoughness": {"baseColorTexture": w.picture(c), "metallicRoughnessTexture": w.picture(o), "metallicFactor": 0}},
        {"name": "Wood.001", "pbrMetallicRoughness": {"baseColorFactor": [0.25, 0.13, 0.06, 1], "roughnessFactor": 0.8, "metallicFactor": 0}},
        {"name": "Tiles", "pbrMetallicRoughness": {"baseColorFactor": [0.3, 0.09, 0.05, 1], "roughnessFactor": 0.7, "metallicFactor": 0}}]
    walls = {"back": ((2, 1.25, .1), (0, 1.25, -1.5)), "left": ((.1, 1.25, 1.4), (1.9, 1.25, 0)), "right": ((.1, 1.25, 1.4), (-1.9, 1.25, 0)),
             "front_a": ((.7, 1.25, .1), (1.3, 1.25, 1.5)), "front_b": ((.7, 1.25, .1), (-1.3, 1.25, 1.5)), "above": ((.6, .2, .1), (0, 2.3, 1.5))}
    parts = [box(*x) for x in walls.values()]
    at = np.cumsum([0] + [len(q[0]) for q in parts])
    p, n = np.vstack([q[0] for q in parts]), np.vstack([q[1] for q in parts])
    flat = np.where(np.abs(n[:, :1]) > .5, p[:, [2, 1]], np.where(np.abs(n[:, 1:2]) > .5, p[:, [0, 2]], p[:, [0, 1]]))
    w.node("Walls", mesh=w.mesh(p, n, flat, np.vstack([q[3] + a for q, a in zip(parts, at)]), 0))
    for k, x in walls.items():
        b = box(*x)
        w.node("col_" + k, mesh=w.mesh(*b))
    # The left half of the roof is the right one mirrored, as Blender does with a scale of -1.
    b = box((1.35, .06, 1.8))
    s = np.sin(np.radians(17.5)), np.cos(np.radians(17.5))
    r = w.mesh(*b, 2)
    w.node("Roof L", mesh=r, translation=[1.1, 3.2, 0], rotation=[0, 0, -s[0], s[1]])
    w.node("Roof R", mesh=r, translation=[-1.1, 3.2, 0], rotation=[0, 0, s[0], s[1]], scale=[-1, 1, 1])
    w.node("col_roof_l", mesh=r, translation=[1.1, 3.2, 0], rotation=[0, 0, -s[0], s[1]])
    w.node("col_roof_r", mesh=r, translation=[-1.1, 3.2, 0], rotation=[0, 0, s[0], s[1]])
    door = w.node("Door", top=False, mesh=w.mesh(*box((.58, 1.03, .04), (-.58, 1.03, 0)), 1))
    w.node("Hinge holder", translation=[.6, 0, 1.6], rotation=[0, np.sin(np.radians(25)), 0, np.cos(np.radians(25))], children=[door])
    w.node("Door_LOD1", mesh=w.mesh(*box((.58, 1.03, .01), (0, 1.03, 1.5)), 1))
    w.node("Hinge", translation=[.6, 0, 1.5])
    w.write(path)


def creature(path):
    """two bones whose rests are turned, as those of Blender always are; walks 1.2 m, bends its upper half"""
    w = Writer()
    w.j["materials"] = [{"name": "Skin", "pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.4, 0.3, 1], "metallicFactor": 0}}]
    q = box((.15, .15, .15))
    parts = [(q[0] + (0, .15 + .3 * k, 0), q[1], q[2], q[3] + 24 * k) for k in range(4)]
    p, n, uv, f = (np.vstack([x[i] for x in parts]) for i in range(4))
    js = np.zeros((len(p), 4), int)
    ws = np.zeros((len(p), 4))
    ws[:, 1] = np.clip((p[:, 1] - .45) / .3, 0, 1)
    ws[:, 0], js[:, 1] = 1 - ws[:, 1], 1
    turn = lambda a, deg: [*(np.eye(3)[a] * np.sin(np.radians(deg / 2))), np.cos(np.radians(deg / 2))]  # noqa: E731
    # hip rests turned by 90 about X, the chest 0.6 up along the hip's own axis
    hip = w.node("Hip", top=False, translation=[0, 0, 0], rotation=turn(0, -90))
    chest = w.node("mixamorig:Chest", top=False, translation=[0, 0, .6], rotation=turn(1, 35))
    w.j["nodes"][hip]["children"] = [chest]
    w.node("Armature", children=[hip])
    g = glb.Glb.__new__(glb.Glb)
    g.nodes, g.moved, g.up = w.j["nodes"], {}, {i: k for k, x in enumerate(w.j["nodes"]) for i in x.get("children", [])}
    inv = np.array([np.linalg.inv(g.place(i)).T.reshape(-1) for i in (hip, chest)])
    skin = {"joints": [hip, chest], "inverseBindMatrices": w.array(inv, "MAT4")}
    w.j["skins"] = [skin]
    m = w.mesh(p, n, uv, f, 0, JOINTS_0=w.array(js, "VEC4", 5123), WEIGHTS_0=w.array(ws, "VEC4"))
    w.node("Body", mesh=m, skin=0, translation=[5, 5, 5])
    t = np.array([0, .5, 1.0])
    base = glb.turned(turn(1, 35))
    keys = np.array([turn(1, 35), turn(1, 35), turn(1, 35)])
    keys[1] = [np.sin(np.radians(30)), 0, 0, np.cos(np.radians(30))]
    del base
    w.j["animations"] = [{"name": "Walk", "samplers": [
        {"input": w.array(t[:, None], "SCALAR"), "output": w.array(keys, "VEC4")},
        {"input": w.array(t[[0, 2], None], "SCALAR"), "output": w.array([[0, 0, 0], [0, 0, 1.2]], "VEC3")}],
        "channels": [{"sampler": 0, "target": {"node": chest, "path": "rotation"}}, {"sampler": 1, "target": {"node": hip, "path": "translation"}}]}]
    w.write(path)
    return p, ws[:, :2]


def outward(m):
    """share of triangles that face the way their normals do, and the volume inside, in the engine's space"""
    st = m.streams[0]
    p, n, f = st["POSITION"].reshape(-1, 3).astype(float), st["NORMAL"].reshape(-1, 3).astype(float), st["INDEX"].reshape(-1, 3)
    c = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    return (np.einsum("ij,ij->i", c, n[f].sum(1)) > 0).mean(), np.einsum("ij,ij->i", p[f[:, 0]], c).sum() / 6


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    a, b = os.path.join(out, "cottage.glb"), os.path.join(out, "creature.glb")
    cottage(a)
    rest, ws = creature(b)

    m, notes = glb.load(a, textures=os.path.join(out, "textures"))
    names = [x["name"] for x in m.meta["meshes"]]
    assert names == ["visual0", "visual1", "collision"], names
    assert m.facts["hulls"] == 8 and m.facts["own"] and not notes, (m.facts, notes)
    share, volume = outward(m)
    assert share == 1 and volume > 0, (share, volume)
    parts = [p["name"] if isinstance(p, dict) else p for p in m.meta["meshes"][0]["parts"]]
    assert {"walls", "door", "roof_l", "roof_r"} <= set(parts), parts
    assert [p["name"] for p in m.meta["points"]] == ["hinge"] and np.allclose(m.meta["points"][0]["at"], [[.6, 0, 1.5]], atol=1e-4), m.meta["points"]
    look = {x["name"]: x for x in m.meta["materials"]}
    assert set(look) - {"none"} == {"red_brick", "wood_001", "tiles"} and set(look["red_brick"]["maps"]) == {"color", "orm"}, look
    # The door turned with its holder: its far edge has come out of the wall.
    p = m.streams[0]["POSITION"].reshape(-1, 3)
    assert 2.3 < p[:, 2].max() < 2.7, p[:, 2].max()
    size, found = e3m.write(os.path.join(out, "cottage.e3m"), m, p3d_block=False)
    assert not [x for x in found if x["level"] == "error"], found

    m, notes = glb.load(b)
    p = m.streams[0]["POSITION"].reshape(-1, 3)
    assert {tuple(x) for x in (np.round(p, 3) + 0.0).tolist()} == {tuple(x) for x in (np.round(rest.astype("f4"), 3) + 0.0).tolist()}, "the skin lies where its bones rest, not at its object"
    assert [(x["name"], x.get("parent")) for x in m.meta["bones"]] == [("hip", None), ("chest", "hip")], m.meta["bones"]
    c, = glb.clips(b)
    assert c["loops"] and np.allclose(c["travel"], [0, 0, 1.2], atol=1e-5) and len(c["frames"]) == 31, (c["loops"], c["travel"])
    # Bent by the clip the way the engine does it, against the file's own matrices.
    g = glb.Glb(b)
    order, _, rests = glb.skeleton(g)
    f = np.concatenate([c["frames"][15], np.tile([[[0, 0, 0, 1.0]]], (2, 1, 1))], 1)
    whole = [f[0], f[0] @ f[1]]
    own = {order[0]: {"translation": [0, 0, .6]}, order[1]: {"rotation": [np.sin(np.radians(30)), 0, 0, np.cos(np.radians(30))]}}
    hip = g.place(g.up[order[0]]) @ g.own(order[0], own[order[0]])
    true = [hip @ np.linalg.inv(rests[order[0]]), hip @ g.own(order[1], own[order[1]]) @ np.linalg.inv(rests[order[1]])]
    spots = np.c_[rest, np.ones(len(rest))]
    bend = lambda d: sum(ws[:, k:k + 1] * (spots @ d[k].T)[:, :3] for k in range(2))  # noqa: E731
    off = np.abs(bend(whole) + (0, 0, .6) - bend(true)).max()
    assert off < 1e-3, off
    assert np.abs(bend(true) - rest).max() > .3
    e3m.write(os.path.join(out, "creature.e3m"), m, p3d_block=False)
    print("glb: everything as it should be")


if __name__ == "__main__":
    main()
