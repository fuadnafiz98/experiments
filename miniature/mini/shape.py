"""Shapes that plain boxes cannot make: curved bodies, cut openings and organic figures."""

import math

import bpy
import mathutils
import numpy as np

from .geometry import Part, matrix, mesh_from_arrays


def _settle(mesh, *modifiers):
    """Apply modifiers to a mesh and return the result as arrays."""
    obj = bpy.data.objects.new("work", mesh)
    bpy.context.scene.collection.objects.link(obj)
    helpers = []
    for kind, settings in modifiers:
        modifier = obj.modifiers.new(kind, kind)
        for key, value in settings.items():
            if isinstance(value, bpy.types.Mesh):
                other = bpy.data.objects.new("cutter", value)
                bpy.context.scene.collection.objects.link(other)
                helpers.append(other)
                value = other
            setattr(modifier, key, value)
    graph = bpy.context.evaluated_depsgraph_get()
    done = obj.evaluated_get(graph).to_mesh()
    vertices = np.empty(len(done.vertices) * 3)
    done.vertices.foreach_get("co", vertices)
    faces = [list(p.vertices) for p in done.polygons]
    index = np.empty(len(done.polygons), int)
    done.polygons.foreach_get("material_index", index)
    obj.evaluated_get(graph).to_mesh_clear()
    for item in (obj, *helpers):
        bpy.data.objects.remove(item)
    return vertices.reshape(-1, 3), faces, index


def _collect(part, vertices, faces, index, materials, smooth=True):
    for k, material in enumerate(materials):
        chosen = [f for f, i in zip(faces, index) if i == k]
        if chosen:
            used = np.unique(np.concatenate([np.asarray(f) for f in chosen]))
            lookup = np.full(len(vertices), -1)
            lookup[used] = np.arange(len(used))
            part.raw(vertices[used], [[int(lookup[i]) for i in f] for f in chosen], material, smooth)
    return part


def skin(part, grid, pick, materials, levels=2, closed=False, smooth=True):
    """Stretch a smooth surface over a grid of points.

    grid has shape (rows, columns, 3). pick(row, column) returns which material a patch
    uses. closed joins the last column to the first.
    """
    grid = np.asarray(grid, float)
    rows, columns = grid.shape[:2]
    faces, index = [], []
    for i in range(rows - 1):
        for j in range(columns if closed else columns - 1):
            k = (j + 1) % columns
            faces.append([i * columns + j, i * columns + k, (i + 1) * columns + k, (i + 1) * columns + j])
            index.append(pick(i, j))
    mesh = mesh_from_arrays("cage", grid.reshape(-1, 3), faces, list(materials))
    mesh.polygons.foreach_set("material_index", index)
    v, f, k = _settle(mesh, ("SUBSURF", {"levels": levels, "render_levels": levels}))
    return _collect(part, v, f, k, materials, smooth)


def rounded_rectangle(width, height, radius, steps=5):
    """Return the outline of a rectangle with round corners, centred on zero."""
    points = []
    for cx, cy, start in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for t in np.linspace(0, 90, steps):
            a = math.radians(start + t)
            points.append((cx * (width / 2 - radius) + radius * math.cos(a), cy * (height / 2 - radius) + radius * math.sin(a)))
    return np.array(points)


def _plug(outline, depth, at, facing):
    """Return a closed solid of an outline, pushed along the x or y axis."""
    n = len(outline)
    layers = []
    for s in (-depth / 2, depth / 2):
        if facing == "y":
            layers.append(np.c_[outline[:, 0], np.full(n, s), outline[:, 1]])
        else:
            layers.append(np.c_[np.full(n, s), outline[:, 0], outline[:, 1]])
    v = np.r_[layers[0], layers[1]] + np.asarray(at, float)
    faces = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)] + [list(range(n))[::-1], list(range(n, 2 * n))]
    if facing == "x":
        faces = [f[::-1] for f in faces]
    return v, faces


class Openings:
    """Window and door holes with matching rubber seals and panes."""

    def __init__(self):
        self.vertices, self.faces, self.count = [], [], 0
        self.items = []

    def add(self, at, width, height, facing, radius=0.06, depth=0.5):
        """Add a hole. facing is x for a front and y for a side."""
        v, f = _plug(rounded_rectangle(width, height, radius), depth, at, facing)
        self.vertices.append(v)
        self.faces += [[i + self.count for i in face] for face in f]
        self.count += len(v)
        self.items.append((np.asarray(at, float), width, height, facing, radius))
        return self

    def cut(self, part, solid, material, hollow=None):
        """Cut every hole, and an optional hollow inside, out of a solid body."""
        body = mesh_from_arrays("body", solid[0], solid[1], [material])
        steps = []
        if hollow is not None:
            steps.append(("BOOLEAN", {"operation": "DIFFERENCE", "solver": "EXACT", "object": mesh_from_arrays("hollow", *hollow, [material])}))
        if self.count:
            steps.append(("BOOLEAN", {"operation": "DIFFERENCE", "solver": "EXACT", "object": mesh_from_arrays("holes", np.concatenate(self.vertices), self.faces, [material])}))
        v, f, k = _settle(body, *steps)
        part.raw(v, f, material)
        return part

    def seal(self, part, seal, pane, wide=0.045, proud=0.012, recess=0.015, only=None):
        """Add a rubber ring and a pane of glass to every hole."""
        for number, (at, width, height, facing, radius) in enumerate(self.items):
            if only is not None and number not in only:
                continue
            axis = 1 if facing == "y" else 0
            side = math.copysign(1, at[axis])
            outer = rounded_rectangle(width + wide, height + wide, radius + wide / 2)
            inner = rounded_rectangle(width - wide, height - wide, max(radius - wide / 2, 0.01))
            n = len(outer)

            def lay(outline, offset, at=at, axis=axis, side=side):
                v = np.zeros((n, 3))
                v[:, 1 - axis], v[:, 2], v[:, axis] = outline[:, 0], outline[:, 1], side * offset
                return v + at

            rings = [lay(outer, 0.0), lay(outer, proud), lay(inner, proud), lay(inner, -recess * 2)]
            faces = []
            for r in range(3):
                for i in range(n):
                    j = (i + 1) % n
                    faces.append([r * n + i, r * n + j, (r + 1) * n + j, (r + 1) * n + i])
            turned = (side > 0) == (facing == "y")
            part.raw(np.concatenate(rings), faces if turned else [f[::-1] for f in faces], seal)
            face = list(range(n))
            part.raw(lay(inner, -recess), [face[::-1] if turned else face], pane)
        return part


def carriage(sections, ends):
    """Return a closed solid from y-z outlines placed along x."""
    n = len(sections[0])
    v = np.concatenate([np.c_[np.full(n, x), np.asarray(outline, float)] for x, outline in zip(ends, sections)])
    faces = []
    for r in range(len(sections) - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append([r * n + i, r * n + j, (r + 1) * n + j, (r + 1) * n + i][::-1])
    last = (len(sections) - 1) * n
    faces += [list(range(n))[::-1], [last + i for i in range(n)]]
    solid = np.asarray(v)
    volume = sum(np.dot(solid[f[0]], np.cross(solid[f[i]], solid[f[i + 1]])) for f in faces for i in range(1, len(f) - 1))
    return solid, faces if volume > 0 else [f[::-1] for f in faces]


def _limb(a, b, ra, rb, segments=10, rings=5):
    """Return a capsule between two points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    length = np.linalg.norm(d)
    turn = np.array(mathutils.Vector(d / max(length, 1e-6)).to_track_quat("Z", "Y").to_matrix())
    angle = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    profile = [(ra * math.cos(t), -ra * math.sin(t)) for t in np.linspace(math.pi / 2, 0, rings)] + [(rb * math.cos(t), length + rb * math.sin(t)) for t in np.linspace(0, math.pi / 2, rings)]
    v = np.concatenate([np.c_[np.cos(angle) * max(r, 1e-4), np.sin(angle) * max(r, 1e-4), np.full(segments, z)] for r, z in profile])
    v = v @ turn.T + a
    faces = []
    for r in range(len(profile) - 1):
        for i in range(segments):
            j = (i + 1) % segments
            faces.append([r * segments + i, r * segments + j, (r + 1) * segments + j, (r + 1) * segments + i])
    faces += [list(range(segments))[::-1], [(len(profile) - 1) * segments + i for i in range(segments)]]
    return v, faces


def blend(part, limbs, detail=0.022, soften=6):
    """Melt capsules into one organic shape. Each limb is (a, b, radius a, radius b, material)."""
    vertices, faces, count = [], [], 0
    for a, b, ra, rb, _ in limbs:
        v, f = _limb(a, b, ra, rb)
        vertices.append(v)
        faces += [[i + count for i in face] for face in f]
        count += len(v)
    materials = []
    for *_, material in limbs:
        if material not in materials:
            materials.append(material)
    mesh = mesh_from_arrays("limbs", np.concatenate(vertices), faces, materials[:1])
    v, f, _ = _settle(mesh, ("REMESH", {"mode": "VOXEL", "voxel_size": detail}), ("SMOOTH", {"factor": 0.5, "iterations": soften}))
    centre = np.array([v[face].mean(0) for face in f])
    best, index = np.full(len(f), 1e9), np.zeros(len(f), int)
    for a, b, ra, rb, material in limbs:
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = b - a
        t = np.clip((centre - a) @ d / max(d @ d, 1e-9), 0, 1)
        gap = np.linalg.norm(centre - a - t[:, None] * d, axis=1) - (ra + (rb - ra) * t)
        closer = gap < best
        best[closer], index[closer] = gap[closer], materials.index(material)
    return _collect(part, v, f, index, materials)


__all__ = ["Openings", "Part", "blend", "carriage", "matrix", "rounded_rectangle", "skin"]
