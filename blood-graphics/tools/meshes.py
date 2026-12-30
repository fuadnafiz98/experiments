"""Builds the parts of the Part tester and cuts them into curved tetrahedra with ten nodes each.

Needs `pip install gmsh numpy scipy`. Run `python tools/meshes.py` to write `src/meshes/*.bin`.

Lengths are in mm. A file starts with eight whole numbers of 32 bits: nodes, elements, held nodes and
loaded nodes, then four unused. Next come the places of the nodes (three 32-bit floats each), the share of
the load on each loaded node (32-bit floats), and in 16 bits the nodes of the elements, the held nodes and
the loaded nodes. The nodes are ordered so that the matrix of the solver stays narrow.
"""
import math
import pathlib
import sys

import gmsh
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import reverse_cuthill_mckee

OUT = pathlib.Path(__file__).parent.parent / "src" / "meshes"
occ = gmsh.model.occ


def girder():
    """An I-beam with round openings, held at both ends."""
    web = occ.addBox(0, -20, -2.5, 140, 40, 5)
    flanges = [(3, occ.addBox(0, y, -14, 140, 5, 28)) for y in (-20, 15)]
    whole, _ = occ.fuse([(3, web)], flanges)
    whole, _ = occ.cut(whole, [(3, occ.addCylinder(x, 0, -6, 0, 0, 12, 9)) for x in (22, 46, 70, 94, 118)])
    return 7.6, 12, lambda x, y, z: x < 0.01 or x > 139.99, lambda x, y, z: y > 19.99 and abs(x - 70) < 13


def prism(points, low, high):
    corners = [occ.addPoint(x, y, low) for x, y in points]
    lines = [occ.addLine(corners[i], corners[(i + 1) % len(corners)]) for i in range(len(corners))]
    face = occ.addPlaneSurface([occ.addCurveLoop(lines)])
    return [(3, tag) for dim, tag in occ.extrude([(2, face)], 0, 0, high - low) if dim == 3]


def rounded(volumes, radius, chosen):
    """Rounds the edges whose middle is chosen."""
    occ.synchronize()
    edges = []
    for _, tag in gmsh.model.getEntities(1):
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(1, tag)
        if chosen((x0, y0, z0), (x1, y1, z1)):
            edges.append(tag)
    return occ.fillet([tag for _, tag in volumes], edges, [radius])


def upright(low, high):
    return abs(low[0] - high[0]) < 1e-3 and abs(low[1] - high[1]) < 1e-3 and high[2] - low[2] > 1


def wrench():
    lean = math.radians(15)
    head = occ.addCylinder(0, 0, -5, 0, 0, 10, 21)
    ring = occ.addCylinder(150, 0, -5.5, 0, 0, 11, 14.5)
    handle = occ.addBox(10, -8, -3.5, 130, 16, 7)
    whole, _ = occ.fuse([(3, head)], [(3, ring), (3, handle)])
    whole = rounded(whole, 7, lambda a, b: upright(a, b) and 12 < a[0] < 140)
    jaw = [(3, occ.addBox(-30, -9, -8, 35, 18, 16))]
    jaw = rounded(jaw, 3.5, lambda a, b: upright(a, b) and a[0] > 4)
    occ.rotate(jaw, 0, 0, 0, 0, 0, 1, -lean)
    star = []
    for turn in (0, 30):
        points = [(150 + 9.6 * math.cos(math.radians(turn + 60 * k)), 9.6 * math.sin(math.radians(turn + 60 * k))) for k in range(6)]
        star += prism(points, -9, 9)
    whole, _ = occ.cut(whole, jaw + star)

    def grips(x, y, z):
        u, v = x * math.cos(lean) - y * math.sin(lean), x * math.sin(lean) + y * math.cos(lean)
        return abs(abs(v) - 9) < 0.02 and u < 2 and math.hypot(x, y) < 20.5

    return 5.4, 9, grips, lambda x, y, z: math.hypot(x - 150, y) > 14.4 and y > 7 and x > 141


def bracket():
    wall = occ.addBox(0, 0, -25, 8, 75, 50)
    shelf = occ.addBox(0, 0, -25, 85, 8, 50)
    whole, _ = occ.fuse([(3, wall)], [(3, shelf)])
    occ.synchronize()
    whole = rounded(whole, 9, lambda a, b: abs(a[0] - 8) < 1e-3 and abs(b[0] - 8) < 1e-3 and abs(a[1] - 8) < 1e-3 and abs(b[1] - 8) < 1e-3)
    rib = prism([(6, 6), (62, 6), (6, 58)], -4, 4)
    whole, _ = occ.fuse(whole, rib)
    whole = rounded(whole, 10, lambda a, b: (b[1] - a[1] > 7.9 and abs(a[0] - 85) < 1e-3 and abs(b[0] - 85) < 1e-3 and b[2] - a[2] < 1e-2))
    holes = [(3, occ.addCylinder(-2, y, z, 14, 0, 0, 4.5)) for y, z in ((60, -15), (60, 15), (22, -15), (22, 15))]
    holes += [(3, occ.addCylinder(70, -2, z, 0, 14, 0, 4.5)) for z in (-13, 13)]
    whole, _ = occ.cut(whole, holes)
    return 7.6, 8, lambda x, y, z: x < 0.01 and any(math.hypot(y - a, z - b) < 10 for a, b in ((60, -15), (60, 15), (22, -15), (22, 15))), lambda x, y, z: y > 7.99 and x > 58


def stop():
    """A stop on two guide rods and a piston rod, which stand in the body of an air cylinder."""
    whole = [(3, occ.addBox(-36, -60, -18, 72, 60, 36))]
    rods = [(3, occ.addCylinder(x, -5, 0, 0, 40, 0, r)) for x, r in ((-22, 8), (0, 5), (22, 8))]
    plate = [(3, occ.addBox(-38, 30, -20, 76, 22, 40))]
    upright = [(3, occ.addBox(-30, 48, -14, 60, 50, 14))]
    ribs = []
    for x in (-20, 12):
        corners = [occ.addPoint(x, y, z) for y, z in ((50, -2), (50, 18), (90, -2))]
        lines = [occ.addLine(corners[k], corners[(k + 1) % 3]) for k in range(3)]
        face = occ.addPlaneSurface([occ.addCurveLoop(lines)])
        ribs += [(3, tag) for dim, tag in occ.extrude([(2, face)], 8, 0, 0) if dim == 3]
    pad = [(3, occ.addBox(-20, 72, -18, 40, 16, 6))]
    whole, _ = occ.fuse(whole, rods + plate + upright + ribs + pad)
    return 11, 10, lambda x, y, z: y < -59.9, lambda x, y, z: z < -17.9 and y > 71


def wheel():
    ring = [(3, occ.addCylinder(0, 0, -8, 0, 0, 16, 45))]
    ring, _ = occ.cut(ring, [(3, occ.addCylinder(0, 0, -9, 0, 0, 18, 38))])
    hub = [(3, occ.addCylinder(0, 0, -11, 0, 0, 22, 14))]
    spokes = []
    for k in range(5):
        one = prism([(8, -5), (41, -3.4), (41, 3.4), (8, 5)], -4, 4)
        occ.rotate(one, 0, 0, 0, 0, 0, 1, math.radians(18 + 72 * k))
        spokes += one
    whole, _ = occ.fuse(ring, hub + spokes)
    whole, _ = occ.cut(whole, [(3, occ.addCylinder(0, 0, -15, 0, 0, 30, 8))])
    return 7.4, 12, lambda x, y, z: math.hypot(x, y) < 8.05, lambda x, y, z: math.hypot(x, y) > 44 and y > 42


PARTS = {"girder": girder, "wrench": wrench, "bracket": bracket, "wheel": wheel, "stop": stop}
FACES = [(0, 1, 2, 4, 5, 6), (0, 3, 1, 7, 9, 4), (1, 3, 2, 9, 8, 5), (0, 2, 3, 6, 8, 7)]


def shares(faces, places, count):
    """The share of an even pull that each node of curved triangles with six nodes carries."""
    out = np.zeros(count)
    for r, s in ((1 / 6, 1 / 6), (2 / 3, 1 / 6), (1 / 6, 2 / 3)):
        t = 1 - r - s
        value = np.array([t * (2 * t - 1), r * (2 * r - 1), s * (2 * s - 1), 4 * t * r, 4 * r * s, 4 * s * t])
        by_r = np.array([1 - 4 * t, 4 * r - 1, 0, 4 * (t - r), 4 * s, -4 * s])
        by_s = np.array([1 - 4 * t, 0, 4 * s - 1, -4 * r, 4 * r, 4 * (t - s)])
        a, b = np.einsum("k,fkd->fd", by_r, places[faces]), np.einsum("k,fkd->fd", by_s, places[faces])
        size = np.linalg.norm(np.cross(a, b), axis=1) / 6
        for k in range(6):
            np.add.at(out, faces[:, k], value[k] * size)
    return out


def build(name):
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add(name)
    size, curve, held, loaded = PARTS[name]()
    occ.synchronize()
    volumes = gmsh.model.getEntities(3)
    assert len(volumes) == 1, (name, volumes)
    for key, value in {"MeshSizeMax": size, "MeshSizeMin": size * 0.45, "MeshSizeFromCurvature": curve, "Algorithm3D": 1, "Optimize": 1, "ElementOrder": 2, "HighOrderOptimize": 2}.items():
        gmsh.option.setNumber("Mesh." + key, value)
    gmsh.model.mesh.generate(3)
    tags, places, _ = gmsh.model.mesh.getNodes()
    places = places.reshape(-1, 3)
    where = np.zeros(int(tags.max()) + 1, int)
    where[tags.astype(int)] = np.arange(len(tags))
    kinds, _, nodes = gmsh.model.mesh.getElements(3)
    assert list(kinds) == [11], kinds
    parts = where[nodes[0].astype(int).reshape(-1, 10)]
    worst = min(gmsh.model.mesh.getElementQualities(gmsh.model.mesh.getElementsByType(11)[0], "minSICN"))
    gmsh.finalize()
    used = np.unique(parts)
    fresh = np.full(len(places), -1)
    fresh[used] = np.arange(len(used))
    places, parts = places[used], fresh[parts]
    count = len(places)
    a, b = np.repeat(parts, 10, 1).ravel(), np.tile(parts, (1, 10)).ravel()
    order = reverse_cuthill_mckee(coo_matrix((np.ones(len(a)), (a, b)), (count, count)).tocsr(), True)
    new = np.empty(count, int)
    new[order] = np.arange(count)
    places, parts = places[order], new[parts]
    parts = parts[np.argsort(parts.min(1))]
    first = np.arange(count)
    for row in parts:
        np.minimum.at(first, row, row.min())
    faces = np.concatenate([parts[:, face] for face in FACES])
    _, back, seen = np.unique(np.sort(faces[:, :3], 1), axis=0, return_inverse=True, return_counts=True)
    skin = faces[seen[back.ravel()] == 1]
    middle = places[skin].mean(1)
    fixed = np.unique(skin[[bool(held(*place)) for place in middle]])
    pulled = skin[[bool(loaded(*place)) for place in middle]]
    weight = shares(pulled, places, count)
    on = np.flatnonzero(np.isin(np.arange(count), pulled))
    weight = weight[on] / weight[on].sum()
    assert len(fixed) and len(on) and not np.isin(on, fixed).any(), name
    fill = int(((np.arange(count) - first + 1) * 9).sum())
    OUT.mkdir(exist_ok=True)
    with open(OUT / f"{name}.bin", "wb") as file:
        file.write(np.array([count, len(parts), len(fixed), len(on), 0, 0, 0, 0], "<u4").tobytes())
        file.write(places.astype("<f4").tobytes() + weight.astype("<f4").tobytes())
        file.write(parts.astype("<u2").tobytes() + fixed.astype("<u2").tobytes() + on.astype("<u2").tobytes())
    print(f"{name}: {count} nodes, {len(parts)} elements, {len(skin)} faces, {len(fixed)} held, {len(on)} loaded, envelope {fill / 1e6:.1f} M, worst shape {worst:.2f}")


if __name__ == "__main__":
    for name in sys.argv[1:] or PARTS:
        build(name)
