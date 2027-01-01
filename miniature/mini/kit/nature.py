"""Trees, grass, hills, rocks and scatter helpers."""

from __future__ import annotations

import math

import numpy as np

from ..geometry import Part, mesh_from_arrays, noise2, place
from ..materials import foliage, paint


def _leaves(centres, normals, size, rng, length=1.5):
    n = len(centres)
    a = rng.normal(size=(n, 3)) + normals * 0.4
    a /= np.linalg.norm(a, axis=1)[:, None]
    b = np.cross(a, rng.normal(size=(n, 3)))
    b /= np.linalg.norm(b, axis=1)[:, None]
    s = size * rng.uniform(0.6, 1.3, (n, 1))
    v = np.stack([centres - a * s * length / 2, centres + b * s / 2, centres + a * s * length / 2, centres - b * s / 2], 1)
    return v.reshape(-1, 3), np.arange(n * 4).reshape(-1, 4)


def _merge(name, solid, vertices, faces, leaf):
    base = np.concatenate(solid.vertices) if solid.vertices else np.zeros((0, 3))
    every = [*solid.faces, *(faces + len(base)).tolist()]
    materials = [*solid.materials, leaf]
    index = [*solid.face_materials, *([len(solid.materials)] * len(faces))]
    return mesh_from_arrays(name, np.r_[base, vertices], every, materials, index)


def tree(seed=0, height=9.0, width=6.5, colors=("#2c4a1c", "#4f7030", "#7f8f3d"), leaves=5200, leaf=0.3, bark="#4b3c2f", trunk=0.3):
    """Return the mesh of a leafy tree made from clumps, like a model railway tree."""
    rng = np.random.default_rng(seed)
    p = Part("tree")
    wood = paint(bark, 0.95, bump=0.5)
    base = height * trunk
    p.tube([(0, 0, 0), (0.05, 0, base * 0.6), (0.1, 0.05, base * 1.3), (0, 0.1, height * 0.62)], [0.032 * height, 0.024 * height, 0.017 * height, 0.006 * height], wood, 7)
    clumps = []
    count = 17
    for k in range(count):
        a = k * 2.39996 + rng.uniform(-0.3, 0.3)
        u = (k + 0.5) / count
        z = base + (height - base) * (0.2 + 0.68 * u)
        r = width / 2 * math.sqrt(max(0.05, 1 - (2 * u - 0.75) ** 2 * 0.72)) * rng.uniform(0.35, 0.72)
        at = np.array([r * math.cos(a), r * math.sin(a), z])
        clumps.append((at, width * rng.uniform(0.17, 0.26)))
        if k % 2 == 0:
            p.tube([(0.05, 0.03, base * rng.uniform(0.8, 1.5)), at * (0.5, 0.5, 0.8), at], [0.012 * height, 0.008 * height, 0.003 * height], wood, 5)
    pick = rng.integers(0, count, leaves)
    d = rng.normal(size=(leaves, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    centre = np.array([c[0] for c in clumps])[pick]
    radius = np.array([c[1] for c in clumps])[pick]
    at = centre + d * (radius * rng.uniform(0.55, 1.0, leaves) ** 0.4)[:, None] * (1, 1, 0.8)
    v, f = _leaves(at, d, leaf, rng)
    return _merge("tree", p, v, f, foliage(colors))


def conifer(seed=0, height=13.0, width=5.0, colors=("#1c3219", "#33502a", "#4c6332"), leaves=5200, leaf=0.34):
    """Return the mesh of a cedar or fir."""
    rng = np.random.default_rng(seed)
    p = Part("conifer")
    p.tube([(0, 0, 0), (0, 0, height * 0.5), (0, 0, height * 0.96)], [0.02 * height, 0.013 * height, 0.003 * height], paint("#463528", 0.95), 7)
    u = 1 - np.sqrt(rng.random(leaves))
    tier = 0.72 + 0.28 * np.mod(u * 11, 1.0)[::-1]
    a = rng.uniform(0, 2 * math.pi, leaves)
    r = width / 2 * (1 - u) ** 0.85 * tier * rng.uniform(0.25, 1.0, leaves) ** 0.45 * (1 + 0.18 * np.sin(a * 3 + seed))
    z = height * (0.1 + 0.9 * u) - r * 0.32
    d = np.stack([np.cos(a), np.sin(a), np.full(leaves, 0.25)], 1)
    v, f = _leaves(np.stack([r * np.cos(a), r * np.sin(a), z], 1), d, leaf, rng, 2.0)
    return _merge("conifer", p, v, f, foliage(colors))


def bare_tree(seed=0, height=5.0, bark="#6a5a49"):
    """Return the mesh of a leafless tree."""
    rng = np.random.default_rng(seed)
    p = Part("bare tree")
    wood = paint(bark, 0.95)

    def grow(at, way, length, radius, depth):
        end = at + way * length
        p.tube([at, (at + end) / 2 + rng.normal(size=3) * length * 0.05, end], [radius, radius * 0.8, radius * 0.6], wood, 5)
        if depth:
            for _ in range(3):
                turn = way + rng.normal(size=3) * 0.55 + (0, 0, 0.12)
                grow(end, turn / np.linalg.norm(turn), length * rng.uniform(0.6, 0.8), radius * 0.55, depth - 1)

    grow(np.zeros(3), np.array([0, 0, 1.0]), height * 0.32, height * 0.022, 4)
    return p.mesh()


def bush(seed=0, size=1.6, colors=("#3d5524", "#68763a", "#a08a3e"), leaves=900, leaf=0.17):
    """Return the mesh of a low bush."""
    rng = np.random.default_rng(seed)
    d = rng.normal(size=(leaves, 3))
    d[:, 2] = np.abs(d[:, 2])
    d /= np.linalg.norm(d, axis=1)[:, None]
    bump = 0.75 + 0.35 * noise2(d[:, 0] * 2 + 9, d[:, 1] * 2 + d[:, 2] + 9, seed)
    at = d * (size / 2 * bump * rng.uniform(0.4, 1, leaves) ** 0.4)[:, None] * (1, 1, 0.9)
    v, f = _leaves(at, d, leaf, rng)
    return mesh_from_arrays("bush", v, f, [foliage(colors)])


def reeds(seed=0, height=0.9, colors=("#a98f60", "#dcc490", "#f6e8c4"), blades=260, width=0.012, root=0.12, lean=0.55, plume=0.0):
    """Return the mesh of a clump of long dry grass that arches outwards. plume adds feathery tips."""
    rng = np.random.default_rng(seed)
    turn = rng.uniform(0, 2 * math.pi, blades)
    out = np.stack([np.cos(turn), np.sin(turn), np.zeros(blades)], 1)
    side = np.stack([-np.sin(turn), np.cos(turn), np.zeros(blades)], 1)
    long = (height * rng.uniform(0.45, 1.15, blades))[:, None]
    bend = (lean * rng.beta(1.6, 2.2, blades) * 2)[:, None]
    base = out * (root * np.sqrt(rng.random(blades)))[:, None] * (height / 0.9)
    wind = np.array([0.18, -0.06, 0]) * rng.uniform(0.5, 1.4, (blades, 1))
    steps = np.linspace(0, 1, 6)
    rings = []
    for t in steps:
        at = base + (out * bend * 0.75 + wind) * long * t**1.8 + np.array([0, 0, 1.0]) * long * (t - 0.42 * np.minimum(bend, 1.2) * t**2.4)
        wide = width * (1 - 0.85 * t) * (height / 0.9) ** 0.4 * rng.uniform(0.8, 1.3, (blades, 1))
        rings.append(np.stack([at - side * wide / 2, at + side * wide / 2], 1))
    v = np.stack(rings, 1)
    k = np.arange(blades)[:, None, None] * 12 + np.arange(5)[None, :, None] * 2 + np.array([0, 1, 3, 2])
    faces = k.reshape(-1, 4)
    points = v.reshape(-1, 3)
    if plume:
        tip = rng.random(blades) < plume
        ends, near = v[tip][:, 5].mean(1), v[tip][:, 3].mean(1)
        n = 26
        t = rng.random((len(ends), n, 1))
        at = (near[:, None] * (1 - t) + ends[:, None] * t).reshape(-1, 3)
        fluff, f = _leaves(at, np.tile((0, 0, 1.0), (len(at), 1)), 0.022, rng, 3.5)
        points, faces = np.r_[points, fluff], np.r_[faces, f + len(points)]
    return mesh_from_arrays("reeds", points, faces, [foliage(colors, 0.5, 0.75)])


def rock(seed=0, size=1.0, color="#8d877c"):
    """Return the mesh of a rock."""
    rng = np.random.default_rng(seed)
    p = Part("rock")
    d = rng.normal(size=(26, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    points = d * rng.uniform(0.75, 1.0, (26, 1)) * size / 2 * (1.2, 1.0, 0.75)
    faces = _hull(points)
    p.raw(points, faces, paint(color, 0.95, dirt=0.5, bump=0.6))
    return p.mesh()


def _hull(points):
    import bmesh

    mesh = bmesh.new()
    for i, at in enumerate(points):
        mesh.verts.new(at).index = i
    mesh.verts.ensure_lookup_table()
    result = bmesh.ops.convex_hull(mesh, input=mesh.verts)
    faces = [[v.index for v in f.verts] for f in result["geom"] if isinstance(f, bmesh.types.BMFace)]
    mesh.free()
    return faces


def grass(points, height=0.35, width=0.05, colors=("#6b7a32", "#93904a", "#b9a45c"), seed=0, lean=0.45, blades=1, spread=0.12):
    """Create blades of grass at points. Returns one object."""
    rng = np.random.default_rng(seed)
    p = np.repeat(np.asarray(points, float), blades, 0)
    n = len(p)
    if blades > 1:
        p = p + np.c_[rng.normal(0, spread, (n, 2)), np.zeros(n)]
    a = rng.uniform(0, 2 * math.pi, n)
    side = np.stack([np.cos(a), np.sin(a), np.zeros(n)], 1) * width / 2
    h = (height * rng.uniform(0.5, 1.3, n))[:, None]
    bend = np.c_[rng.normal(0, lean, (n, 2)), np.ones(n)] * h
    v = np.stack([p - side, p + side, p + bend * 0.55 + side * 0.7, p + bend * (1.0, 1.0, 0.92), p + bend * 0.55 - side * 0.7], 1)
    faces = np.arange(n * 5).reshape(-1, 5)
    return place(mesh_from_arrays("grass", v.reshape(-1, 3), faces, [foliage(colors, 0.3, 0.8)]))


def spread(x0, x1, y0, y1, count, seed=0, height=None, keep=None):
    """Return random points on the ground. keep(x, y) returns a chance between 0 and 1."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(x0, x1, count), rng.uniform(y0, y1, count)
    if keep is not None:
        chosen = rng.random(count) < keep(x, y)
        x, y = x[chosen], y[chosen]
    z = height(x, y) if height is not None else np.zeros(len(x))
    return np.stack([x, y, np.broadcast_to(z, x.shape)], 1)


def scatter(meshes, points, scale=(0.75, 1.25), seed=0, sink=0.0):
    """Place copies of meshes at points with random turns and sizes."""
    rng = np.random.default_rng(seed)
    made = []
    for at in points:
        size = rng.uniform(*scale)
        made.append(place(meshes[rng.integers(len(meshes))], (at[0], at[1], at[2] - sink), rng.uniform(0, 360), size))
    return made


def scatter_flat(meshes, points, **options):
    """Scatter with extra tilt, for rocks and rubble."""
    rng = np.random.default_rng(options.get("seed", 0))
    low, high = options.get("scale", (0.5, 1.3))
    for at in points:
        place(meshes[rng.integers(len(meshes))], at, scale=rng.uniform(low, high), rot=rng.uniform(0, 360, 3))
