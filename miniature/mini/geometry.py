"""Mesh building: transforms, solid primitives, paths and terrain."""

from __future__ import annotations

import itertools
import math
from contextlib import contextmanager

import bpy
import mathutils
import mathutils.geometry
import numpy as np


def rotation(rx=0.0, ry=0.0, rz=0.0):
    """Return a 3x3 rotation from degrees, applied around x, then y, then z."""
    a, b, c = (math.radians(v) for v in (rx, ry, rz))
    x = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    y = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    z = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return z @ y @ x


def matrix(at=(0, 0, 0), rot=(0, 0, 0), scale=1.0):
    """Return a 4x4 transform."""
    m = np.eye(4)
    m[:3, :3] = rotation(*rot) * np.asarray(scale, float)
    m[:3, 3] = at
    return m


def _chamfered_box_template():
    corners = list(itertools.product((-1, 1), repeat=3))
    index = {}
    for corner in corners:
        for axis in range(3):
            index[(corner, axis)] = len(index)
    faces = []
    for axis in range(3):
        u, v = [k for k in range(3) if k != axis]
        for side in (-1, 1):
            ring = []
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                c = [0, 0, 0]
                c[axis], c[u], c[v] = side, a, b
                ring.append(index[(tuple(c), axis)])
            faces.append(ring)
        for a, b in itertools.product((-1, 1), repeat=2):
            low, high = [0, 0, 0], [0, 0, 0]
            low[axis], high[axis] = -1, 1
            low[u] = high[u] = a
            low[v] = high[v] = b
            low, high = tuple(low), tuple(high)
            faces.append([index[(low, u)], index[(high, u)], index[(high, v)], index[(low, v)]])
    for corner in corners:
        faces.append([index[(corner, axis)] for axis in range(3)])
    signs = np.array([corner for corner, _ in index], float)
    keep = np.array([[k == axis for k in range(3)] for _, axis in index])
    points = signs * np.where(keep, 1.0, 0.8)
    fixed = []
    for face in faces:
        p = points[face]
        normal = np.cross(p[1] - p[0], p[2] - p[0])
        fixed.append(face if normal @ p.mean(0) > 0 else face[::-1])
    return signs, keep, fixed


_BOX_SIGNS, _BOX_KEEP, _BOX_FACES = _chamfered_box_template()


class Part:
    """Collects primitives into one mesh with several materials.

    Lengths are metres at real-world scale, x is forward for vehicles and z is up.
    """

    def __init__(self, name="part"):
        self.name = name
        self.vertices = []
        self.faces = []
        self.face_materials = []
        self.smooth = []
        self.materials = []
        self.count = 0
        self.skins = []
        self.stack = [np.eye(4)]

    @contextmanager
    def at(self, at=(0, 0, 0), rot=(0, 0, 0), scale=1.0):
        """Place everything built inside the block relative to this transform."""
        self.stack.append(self.stack[-1] @ matrix(at, rot, scale))
        try:
            yield self
        finally:
            self.stack.pop()

    def raw(self, vertices, faces, material, smooth=False):
        """Add vertices and faces directly."""
        v = np.asarray(vertices, float)
        m = self.stack[-1]
        v = v @ m[:3, :3].T + m[:3, 3]
        if material not in self.materials:
            self.materials.append(material)
        k = self.materials.index(material)
        flip = np.linalg.det(m[:3, :3]) < 0
        for face in faces:
            ids = [int(i) + self.count for i in face]
            self.faces.append(ids[::-1] if flip else ids)
        self.face_materials += [k] * len(faces)
        self.smooth += [smooth] * len(faces)
        self.vertices.append(v)
        self.count += len(v)
        return self

    def box(self, size, at, material, bevel=0.03, rot=(0, 0, 0)):
        """Add a chamfered box centred on a point."""
        half = np.asarray(size, float) / 2
        b = min(bevel, half.min() * 0.9)
        v = _BOX_SIGNS * np.where(_BOX_KEEP, half, half - b)
        v = v @ rotation(*rot).T + np.asarray(at, float)
        return self.raw(v, _BOX_FACES, material)

    def pill(self, size, at, material, radius=0.04, rot=(0, 0, 0), steps=4):
        """Add a box with smoothly rounded edges, which catch highlights."""
        half = np.asarray(size, float) / 2
        r = min(radius, half.min() * 0.98)
        n = steps * 2
        line = np.tan(np.linspace(-math.pi / 4, math.pi / 4, n))
        core = np.r_[np.full(n // 2, -1.0), np.full(n // 2, 1.0)]
        v, faces = [], []
        for axis in range(3):
            for side in (-1, 1):
                a, b = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
                u, w = (axis + 1) % 3, (axis + 2) % 3
                d = np.zeros((n, n, 3))
                corner = np.zeros((n, n, 3))
                d[..., axis], d[..., u], d[..., w] = side, line[a], line[b]
                corner[..., axis], corner[..., u], corner[..., w] = side, core[a], core[b]
                d[..., u] = np.where(core[a] < 0, np.minimum(line[a] * 2 + 1, 0), np.maximum(line[a] * 2 - 1, 0))
                d[..., w] = np.where(core[b] < 0, np.minimum(line[b] * 2 + 1, 0), np.maximum(line[b] * 2 - 1, 0))
                d /= np.linalg.norm(d, axis=-1)[..., None]
                start = len(v) * n * n
                v.append((corner * (half - r) + d * r).reshape(-1, 3))
                for i in range(n - 1):
                    for j in range(n - 1):
                        f = [start + i * n + j, start + (i + 1) * n + j, start + (i + 1) * n + j + 1, start + i * n + j + 1]
                        faces.append(f if side > 0 else f[::-1])
        v = np.concatenate(v) @ rotation(*rot).T + np.asarray(at, float)
        return self.raw(v, faces, material, True)

    def slab(self, x0, x1, y0, y1, z0, z1, material, bevel=0.03):
        """Add a chamfered box from its limits."""
        return self.box((x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), material, bevel)

    def cylinder(self, radius, length, at, material, axis="z", segments=20, top=None):
        """Add a cylinder or cone centred on a point."""
        top = radius if top is None else top
        a = np.linspace(0, 2 * math.pi, segments, endpoint=False)
        ring = np.stack([np.cos(a), np.sin(a)], 1)
        low = np.c_[ring * radius, np.full(segments, -length / 2)]
        high = np.c_[ring * top, np.full(segments, length / 2)]
        v = np.r_[low, high]
        order = {"z": (0, 1, 2), "x": (2, 0, 1), "y": (1, 2, 0)}[axis]
        v = v[:, order] + np.asarray(at, float)
        n = segments
        sides = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
        self.raw(v, sides, material, True)
        return self.raw(v, [list(range(n))[::-1], list(range(n, 2 * n))], material)

    def tube(self, points, radius, material, segments=8, closed=False):
        """Add a round tube that follows a list of points."""
        p = np.asarray(points, float)
        n = len(p)
        tangent = np.gradient(p, axis=0)
        tangent /= np.linalg.norm(tangent, axis=1)[:, None] + 1e-12
        up = np.where(np.abs(tangent[:, 2:]) > 0.95, [[1.0, 0, 0]], [[0, 0, 1.0]])
        side = np.cross(up, tangent)
        side /= np.linalg.norm(side, axis=1)[:, None] + 1e-12
        above = np.cross(tangent, side)
        a = np.linspace(0, 2 * math.pi, segments, endpoint=False)
        r = np.broadcast_to(np.asarray(radius, float), (n,))
        v = p[:, None] + r[:, None, None] * (np.cos(a)[None, :, None] * side[:, None] + np.sin(a)[None, :, None] * above[:, None])
        faces = []
        for i in range(n if closed else n - 1):
            j = (i + 1) % n
            for k in range(segments):
                q = (k + 1) % segments
                faces.append([i * segments + k, i * segments + q, j * segments + q, j * segments + k])
        self.raw(v.reshape(-1, 3), faces, material, True)
        if not closed:
            caps = [list(range(segments))[::-1], list(range((n - 1) * segments, n * segments))]
            self.raw(v.reshape(-1, 3), caps, material)
        return self

    def beam(self, a, b, width, material, height=None):
        """Add a square bar between two points."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = b - a
        length = np.linalg.norm(d)
        yaw = math.degrees(math.atan2(d[1], d[0]))
        pitch = -math.degrees(math.asin(np.clip(d[2] / length, -1, 1)))
        return self.box((length, width, height or width), (a + b) / 2, material, 0.01, (0, pitch, yaw))

    def prism(self, outline, y0, y1, material, smooth=False):
        """Extrude an x-z outline, listed anticlockwise when seen from -y, along y."""
        o = np.asarray(outline, float)
        n = len(o)
        v = np.r_[np.c_[o[:, 0], np.full(n, y0), o[:, 1]], np.c_[o[:, 0], np.full(n, y1), o[:, 1]]]
        sides = [[(i + 1) % n, i, n + i, n + (i + 1) % n] for i in range(n)]
        self.raw(v, sides, material, smooth)
        return self.raw(v, [list(range(n)), list(range(n, 2 * n))[::-1]], material)

    def deck(self, outline, z0, z1, material, edge=None):
        """Extrude an x-y outline upward. edge gives the sides their own material."""
        o = np.asarray(outline, float)[:, :2]
        area = np.sum(o[:, 0] * np.roll(o[:, 1], -1) - np.roll(o[:, 0], -1) * o[:, 1])
        o = o if area > 0 else o[::-1]
        n = len(o)
        v = np.r_[np.c_[o, np.full(n, z0)], np.c_[o, np.full(n, z1)]]
        self.raw(v, [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)], edge or material)
        for z, flip in ((z1, False), (z0, True)):
            triangles = triangulate(o)
            if flip:
                triangles = [t[::-1] for t in triangles]
            self.raw(np.c_[o, np.full(n, z)], triangles, material)
        return self

    def ribbon(self, points, width, material, lift=0.0):
        """Lay a flat strip along points, such as a painted line."""
        p = np.asarray(points, float)
        return self.sweep(p, [(-width / 2, lift), (width / 2, lift)], material)

    def sweep(self, path, section, material, smooth=False):
        """Sweep an open offset-height section along a path of points."""
        p = np.asarray(path, float)
        s = np.asarray(section, float)
        t = np.gradient(p, axis=0)
        t[:, 2] = 0
        t /= np.linalg.norm(t, axis=1)[:, None]
        side = np.c_[t[:, 1], -t[:, 0], np.zeros(len(p))]
        v = p[:, None] + side[:, None] * s[None, :, :1]
        v[..., 2] += s[None, :, 1]
        m = len(s)
        faces = []
        for i in range(len(p) - 1):
            for k in range(m - 1):
                faces.append([i * m + k, (i + 1) * m + k, (i + 1) * m + k + 1, i * m + k + 1])
        return self.raw(v.reshape(-1, 3), faces, material, smooth)

    def merge(self, other):
        """Copy another part into this one at the current transform."""
        start = 0
        v = np.concatenate(other.vertices)
        for k, material in enumerate(other.materials):
            for flag in (False, True):
                picked = [f for f, m, s in zip(other.faces, other.face_materials, other.smooth) if m == k and s == flag]
                if picked:
                    self.raw(v, picked, material, flag)
        return start

    def mesh(self):
        """Create the Blender mesh."""
        uv = None
        if self.skins:
            starts = np.r_[0, np.cumsum([len(f) for f in self.faces])]
            uv = np.zeros((starts[-1], 2), np.float32)
            for face, corners in self.skins:
                uv[starts[face] : starts[face] + len(corners)] = corners
        return mesh_from_arrays(self.name, np.concatenate(self.vertices), self.faces, self.materials, self.face_materials, self.smooth, uv)

    def object(self, at=(0, 0, 0), heading=0.0):
        """Create and link a Blender object."""
        return place(self.mesh(), at, heading)


def mesh_from_arrays(name, vertices, faces, materials, face_materials=None, smooth=False, uv=None):
    """Create a mesh quickly from an array of vertices and a list or array of faces.

    uv gives every corner of every face its place in a picture.
    """
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(vertices))
    mesh.vertices.foreach_set("co", np.asarray(vertices, np.float32).ravel())
    if isinstance(faces, np.ndarray):
        sizes = np.full(len(faces), faces.shape[1], np.int32)
        flat = faces.ravel().astype(np.int32)
    else:
        sizes = np.fromiter((len(f) for f in faces), np.int32, len(faces))
        flat = np.fromiter(itertools.chain.from_iterable(faces), np.int32, int(sizes.sum()))
    mesh.loops.add(len(flat))
    mesh.loops.foreach_set("vertex_index", flat)
    mesh.polygons.add(len(sizes))
    mesh.polygons.foreach_set("loop_start", np.r_[0, np.cumsum(sizes)[:-1]].astype(np.int32))
    for material in materials:
        mesh.materials.append(material)
    if face_materials is not None:
        mesh.polygons.foreach_set("material_index", np.asarray(face_materials, np.int32))
    if uv is not None:
        mesh.uv_layers.new(name="UVMap").uv.foreach_set("vector", np.asarray(uv, np.float32).ravel())
    mesh.update(calc_edges=True)
    flags = np.broadcast_to(np.asarray(smooth, bool), (len(sizes),))
    mesh.polygons.foreach_set("use_smooth", flags.copy())
    mesh.validate()
    return mesh


def triangulate(outline):
    """Split a simple x-y polygon into triangles."""
    points = [mathutils.Vector((float(a), float(b), 0.0)) for a, b in outline]
    triangles = []
    for t in mathutils.geometry.tessellate_polygon([points]):
        a, b, c = (points[i] for i in t)
        triangles.append(list(t) if (b - a).cross(c - a).z > 0 else list(t)[::-1])
    return triangles


def place(mesh, at=(0, 0, 0), heading=0.0, scale=1.0, rot=None):
    """Link a mesh into the scene as an object. Objects can share one mesh."""
    obj = bpy.data.objects.new(mesh.name, mesh)
    obj.location = at
    obj.rotation_euler = tuple(math.radians(v) for v in rot) if rot is not None else (0, 0, math.radians(heading))
    obj.scale = (scale,) * 3 if np.isscalar(scale) else scale
    bpy.context.scene.collection.objects.link(obj)
    return obj


class Path:
    """A smooth line through points that can be sampled by distance."""

    def __init__(self, points, smooth=True, step=0.5):
        p = np.asarray(points, float)
        if p.shape[1] == 2:
            p = np.c_[p, np.zeros(len(p))]
        if smooth and len(p) > 2:
            padded = np.r_[[2 * p[0] - p[1]], p, [2 * p[-1] - p[-2]]]
            out = []
            t = np.linspace(0, 1, 24, endpoint=False)[:, None]
            for a, b, c, d in zip(padded, padded[1:], padded[2:], padded[3:]):
                out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
            p = np.r_[np.concatenate(out), p[-1:]]
        distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        self.length = float(distance[-1])
        self.distance = np.linspace(0, self.length, max(2, int(self.length / step) + 1))
        self.points = np.stack([np.interp(self.distance, distance, p[:, k]) for k in range(3)], 1)

    def point(self, s):
        """Return the position at a distance, continuing straight past both ends."""
        s = np.asarray(s, float)
        p = np.stack([np.interp(s, self.distance, self.points[:, k]) for k in range(3)], -1)
        first = (self.points[1] - self.points[0]) / (self.distance[1] - self.distance[0])
        last = (self.points[-1] - self.points[-2]) / (self.distance[-1] - self.distance[-2])
        return p + np.minimum(s, 0)[..., None] * first + np.maximum(s - self.length, 0)[..., None] * last

    def heading(self, s, base=1.0):
        """Return the heading in degrees at a distance."""
        d = self.point(s + base / 2) - self.point(s - base / 2)
        return np.degrees(np.arctan2(d[..., 1], d[..., 0]))

    def pose(self, s, base=1.0):
        """Return the position of the middle of an axle pair and its heading."""
        a, b = self.point(s - base / 2), self.point(s + base / 2)
        d = b - a
        return (a + b) / 2, math.degrees(math.atan2(d[1], d[0]))

    def offset(self, side, lift=0.0):
        """Return a parallel path, positive to the right."""
        t = np.gradient(self.points, axis=0)
        t[:, 2] = 0
        t /= np.linalg.norm(t, axis=1)[:, None]
        q = self.points + np.c_[t[:, 1], -t[:, 0], np.zeros(len(t))] * side
        q[:, 2] += lift
        return Path(q, smooth=False)


def noise2(x, y, seed=0, octaves=5, scale=1.0, gain=0.5):
    """Return smooth fractal noise between about -1 and 1."""
    rng = np.random.default_rng(seed)
    table = rng.random((256, 256)) * 2 - 1
    total, weight, amount = 0.0, 0.0, 1.0
    x, y = np.asarray(x, float) / scale, np.asarray(y, float) / scale
    for _ in range(octaves):
        i, j = np.floor(x).astype(int), np.floor(y).astype(int)
        u, v = x - i, y - j
        u, v = u * u * u * (u * (6 * u - 15) + 10), v * v * v * (v * (6 * v - 15) + 10)
        a, b = table[i % 256, j % 256], table[(i + 1) % 256, j % 256]
        c, d = table[i % 256, (j + 1) % 256], table[(i + 1) % 256, (j + 1) % 256]
        total = total + amount * ((a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v)
        weight += amount
        amount *= gain
        x, y = x * 2.03 + 17.1, y * 2.03 + 5.7
    return total / weight * 1.6


def terrain(name, x0, x1, y0, y1, step, height, material):
    """Create a ground surface from a height function that takes x and y arrays."""
    xs = np.linspace(x0, x1, max(2, int((x1 - x0) / step) + 1))
    ys = np.linspace(y0, y1, max(2, int((y1 - y0) / step) + 1))
    gx, gy = np.meshgrid(xs, ys)
    z = np.broadcast_to(height(gx, gy), gx.shape)
    n, m = len(xs), len(ys)
    a = (np.arange(m - 1)[:, None] * n + np.arange(n - 1)).ravel()
    faces = np.stack([a, a + 1, a + n + 1, a + n], 1)
    v = np.stack([gx, gy, z], -1).reshape(-1, 3)
    return place(mesh_from_arrays(name, v, faces, [material], None, True))


def text(part, words, size, material, depth=0.01):
    """Add raised lettering on the x-y plane at the current transform, centred."""
    curve = bpy.data.curves.new("text", "FONT")
    curve.body, curve.size, curve.extrude = words, size, depth
    curve.align_x, curve.align_y = "CENTER", "CENTER"
    obj = bpy.data.objects.new("text", curve)
    mesh = obj.to_mesh()
    v = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", v)
    part.raw(v.reshape(-1, 3), [list(p.vertices) for p in mesh.polygons], material)
    obj.to_mesh_clear()
    bpy.data.objects.remove(obj)
    return part
