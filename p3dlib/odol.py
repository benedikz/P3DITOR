"""Binarised p3d (ODOL) - header only, read-only.

DayZ ships ODOL version 54. Full LOD decoding (LZSS-compressed vertex
tables, sections, skeleton) is not implemented yet; what the editor needs
today from a vanilla proxy or a reference vehicle is the LOD list and the
bounding box, so a wire box with the name can stand in for the mesh.

Header (little endian):
  "ODOL" u32 version u32 nlods f32 resolutions[nlods]
  ModelInfo: u32 special f32 boundingSphere f32 geometrySphere u32 remarks
             u32 andHints u32 orHints xyz aimingCenter u32 mapIconColor
             u32 mapSelectedColor f32 viewDensity xyz bboxMin xyz bboxMax ...
The bbox offsets were checked against Truck_01_Cargo.p3d; a sanity check
(min < max, |v| < 200) guards other layouts.
"""
import struct

from .mlod import lod_kind


def read_header(path):
    with open(path, "rb") as f:
        d = f.read(4096)
    if d[:4] != b"ODOL":
        raise ValueError("not ODOL")
    version, nlods = struct.unpack_from("<II", d, 4)
    if nlods > 64:
        raise ValueError("implausible LOD count %d" % nlods)
    res = list(struct.unpack_from("<%df" % nlods, d, 12))
    o = 12 + 4 * nlods
    info = {"path": path, "format": "ODOL", "version": version, "nlods": nlods,
            "resolutions": res,
            "lods": [{"res": r, "kind": lod_kind(r)[0], "cat": lod_kind(r)[1]} for r in res],
            "bbox": None, "boundingSphere": None}
    try:
        special, bsphere, gsphere = struct.unpack_from("<Iff", d, o)
        info["boundingSphere"] = bsphere
        # remarks, andHints, orHints, aimingCenter(12), mapIconColor, mapSelectedColor, viewDensity
        p = o + 12 + 12 + 12 + 4 + 4 + 4
        mn = struct.unpack_from("<3f", d, p)
        mx = struct.unpack_from("<3f", d, p + 12)
        if all(mn[i] < mx[i] for i in range(3)) and all(abs(v) < 200 for v in mn + mx):
            info["bbox"] = [list(mn), list(mx)]
    except struct.error:
        pass
    return info
