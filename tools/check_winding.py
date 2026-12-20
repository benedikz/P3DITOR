"""Split an MLOD P3D's first LOD into connected parts and give each one's signed volume.

A closed part wound with its normals out has a NEGATIVE volume in DayZ file space (see mlod_edit._write_visual).
So a part that comes out positive is inside out -- unless it is a cavity, which is meant to face inwards.
    py -3 p3d_parts.py <file.p3d>
"""
import sys

sys.path.insert(0, r"C:\repos\P3DITOR")
import mlod_edit


def parts(pts, faces):
    """group face indices by shared points"""
    up = list(range(len(pts)))

    def root(a):
        while up[a] != a:
            up[a] = up[up[a]]
            a = up[a]
        return a

    def join(a, b):
        ra, rb = root(a), root(b)
        if ra != rb:
            up[rb] = ra

    for vs, _tx in faces:
        idx = [p[0] for p in vs]
        for k in idx[1:]:
            join(idx[0], k)
    groups = {}
    for i, (vs, _tx) in enumerate(faces):
        groups.setdefault(root(vs[0][0]), []).append(i)
    return groups


def volume(pts, faces, which):
    v = 0.0
    for i in which:
        idx = [p[0] for p in faces[i][0]]
        for k in range(1, len(idx) - 1):
            a, b, c = pts[idx[0]], pts[idx[k]], pts[idx[k + 1]]
            v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                  + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return v


def box(pts, faces, which):
    xs, ys, zs = [], [], []
    for i in which:
        for p in faces[i][0]:
            x, y, z = pts[p[0]]
            xs.append(x)
            ys.append(y)
            zs.append(z)
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


raw = open(sys.argv[1], "rb").read()
_s, _e, _n, pts, faces = mlod_edit.parse_lods(raw)[0]
groups = parts(pts, faces)
print("%d parts, %d faces" % (len(groups), len(faces)))
rows = []
for key, which in groups.items():
    v = volume(pts, faces, which)
    b = box(pts, faces, which)
    rows.append((abs(v), v, len(which), b))
rows.sort(reverse=True)
for size, v, n, b in rows:
    flag = "  <-- POSITIVE" if v > 0 else ""
    print("%6d faces  volume %+12.7f   x %6.3f..%6.3f  y %6.3f..%6.3f  z %6.3f..%6.3f%s"
          % (n, v, b[0], b[1], b[2], b[3], b[4], b[5], flag))
