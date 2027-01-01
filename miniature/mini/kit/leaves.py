"""Leafy branches seen from close by, and the tunnels and thickets made from them."""

from __future__ import annotations

import functools
import math

import bpy
import mathutils
import numpy as np

from ..geometry import Part, mesh_from_arrays, noise2, place
from ..materials import Nodes, noted, paint, rgb


@functools.lru_cache(maxsize=None)
@noted
def leaf(colors, turning="#c9a227", turned=0.03, glow=0.45, gloss=0.42):
    """A living leaf: waxy on top, lit through from behind, and a little different on every branch.

    colors run from deep shade to young growth. turned is the share of leaves that went yellow.
    """
    n = Nodes("leaf")
    where = n.add("NewGeometry").outputs
    branch = n.add("ObjectInfo").outputs["Random"]
    own = where["Random Per Island"]
    drift = n.noise(where["Position"], 0.35, 3.0)
    pick = n.math("ADD", n.math("MULTIPLY", drift, 0.7), n.math("ADD", n.math("MULTIPLY", branch, 0.3), n.math("MULTIPLY", own, 0.25)))
    color = n.mix(n.ramp(pick, 0.32, 0.62), rgb(colors[0]), rgb(colors[1]))
    color = n.mix(n.ramp(pick, 0.6, 0.86), color, rgb(colors[2]))
    color = n.mix(n.math("LESS_THAN", own, turned), color, rgb(turning))
    young = n.add("HueSaturation", {"Color": color, "Hue": 0.485, "Saturation": 1.12, "Value": 1.5}).outputs[0]
    front = n.add("BsdfDiffuse", {"Color": color}).outputs[0]
    through = n.add("BsdfTranslucent", {"Color": young}).outputs[0]
    body = n.add("MixShader", {0: glow, 1: front, 2: through}).outputs[0]
    wax = n.add("BsdfGlossy", {"Color": (0.8, 0.92, 0.7, 1), "Roughness": gloss}).outputs[0]
    shine = n.math("MULTIPLY", n.add("Fresnel", {"IOR": 1.42}).outputs[0], 0.4)
    camera = n.add("LightPath").outputs["Is Camera Ray"]
    return n.finish(n.add("MixShader", {0: n.math("MULTIPLY", shine, camera), 1: body, 2: wax}).outputs[0])


def _unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def blades(base, way, up, long, wide, fold=0.22, droop=0.25):
    """Return the points and faces of folded, pointed leaves that grow from base along way."""
    way = _unit(way)
    side = _unit(np.cross(up, way))
    up = np.cross(way, side)
    long, wide = np.asarray(long)[:, None], np.asarray(wide)[:, None]

    def at(t, across):
        sink = -droop * long * t**2 + fold * np.abs(across) * wide
        return base + way * long * t + side * wide * across + up * sink

    rows = [at(0.0, 0), at(0.3, -0.46), at(0.3, 0), at(0.3, 0.46), at(0.65, -0.36), at(0.65, 0), at(0.65, 0.36), at(1.0, 0)]
    v = np.stack(rows, 1).reshape(-1, 3)
    k = np.arange(len(base))[:, None, None] * 8
    tips = (k + np.array([[0, 2, 1], [0, 3, 2], [4, 5, 7], [5, 6, 7]])).reshape(-1, 3)
    middle = (k + np.array([[1, 2, 5, 4], [2, 3, 6, 5]])).reshape(-1, 4)
    return v, tips, middle


def _finish(name, solid, leaves, coat):
    base = np.concatenate(solid.vertices) if solid.vertices else np.zeros((0, 3))
    v, tips, middle = leaves
    faces = [*solid.faces, *(tips + len(base)).tolist(), *(middle + len(base)).tolist()]
    index = [*solid.face_materials, *([len(solid.materials)] * (len(tips) + len(middle)))]
    return mesh_from_arrays(name, np.r_[base, v], faces, [*solid.materials, coat], index, smooth=True)


def bough(seed, coat, length=1.25, size=0.085, narrow=0.45, twigs=13, bark="#4a3d2e", droop=0.35):
    """Return a branch along x with side twigs and alternating leaves. It hangs a little under its weight."""
    rng = np.random.default_rng(seed)
    p = Part("bough")
    wood = paint(bark, 0.9)
    bend = rng.uniform(-0.25, 0.25)

    def stem(t):
        t = np.asarray(t, float)
        return np.stack([length * t, bend * length * t**2, -droop * length * t**2], -1)

    p.tube(stem(np.linspace(0, 1, 7)), [0.011 * (1 - 0.8 * t) * length for t in np.linspace(0, 1, 7)], wood, 5)
    base, way = [], []
    for k in range(twigs):
        t = 0.14 + 0.86 * (k + rng.uniform(0, 0.6)) / twigs
        side = 1 if k % 2 else -1
        turn = side * math.radians(rng.uniform(35, 70)) * (1.05 - 0.75 * t)
        reach = length * rng.uniform(0.26, 0.42) * (1.15 - 0.6 * t)
        d = np.array([math.cos(turn), math.sin(turn), rng.uniform(-0.3, 0.35)])
        s = np.linspace(0, 1, 5)[:, None]
        line = stem(t) + d * reach * s + np.array([0, 0, -0.3 * reach]) * s**2
        p.tube(line, [0.0035 * (1 - 0.6 * q) for q in np.linspace(0, 1, 5)], wood, 4)
        n = max(4, int(reach / (size * 0.36)))
        for j in range(n):
            u = (j + 1) / n
            hand = 1 if j % 2 else -1
            spread = hand * math.radians(rng.uniform(35, 65)) * (1.0 if j < n - 1 else 0.1)
            turned = np.array([d[0] * math.cos(spread) - d[1] * math.sin(spread), d[0] * math.sin(spread) + d[1] * math.cos(spread), d[2] - 0.25])
            base.append(stem(t) + d * reach * u + np.array([0, 0, -0.3 * reach]) * u**2)
            way.append(turned + rng.normal(0, 0.18, 3))
    base, way = np.array(base), np.array(way)
    up = np.array([0, 0, 1.0]) + rng.normal(0, 0.33, (len(base), 3))
    long = size * rng.uniform(0.65, 1.25, len(base))
    return _finish("bough", p, blades(base, way, up, long, long * narrow * rng.uniform(0.85, 1.15, len(base))), coat)


def sprig(seed, coat, height=0.3, size=0.07, narrow=0.5, count=26):
    """Return a low weed: leaves on a few stalks that stand on the ground."""
    rng = np.random.default_rng(seed)
    turn = rng.uniform(0, 2 * math.pi, count)
    rise = rng.uniform(0.15, 1.0, count)
    out = np.stack([np.cos(turn), np.sin(turn), np.zeros(count)], 1)
    base = out * (0.02 + 0.2 * height * rise)[:, None] + np.array([0, 0, 1.0]) * (rise * height)[:, None]
    long = size * rng.uniform(0.7, 1.3, count)
    way = out + np.array([0, 0, 0.35]) + rng.normal(0, 0.2, (count, 3))
    return _finish("sprig", Part("sprig"), blades(base, way, np.tile((0, 0, 1.0), (count, 1)), long, long * narrow), coat)


def aim(way, roll=0.0):
    """Return the angles in degrees that point x along way and keep z as high as possible."""
    x = _unit(np.asarray(way, float))
    y = np.cross((0, 0, 1.0), x)
    y = _unit(y) if np.linalg.norm(y) > 1e-3 else np.array([0, 1.0, 0])
    z = np.cross(x, y)
    turned = mathutils.Matrix(np.stack([x, y, z], 1).tolist()) @ mathutils.Matrix.Rotation(math.radians(roll), 3, "X")
    return tuple(math.degrees(v) for v in turned.to_euler())


def _spin(turned):
    return np.array(mathutils.Euler([math.radians(v) for v in turned]).to_matrix())


def arch(theta, half, top, power=2.6):
    """Return the inner edge of a leaf tunnel as a side and a height. theta runs from 0 on the right to pi on the left."""
    c, s = np.cos(theta), np.sin(theta)
    return half * np.sign(c) * np.abs(c) ** (2 / power), top * np.abs(s) ** (2 / power)


def tunnel(stage, meshes, path, first, last, density, half=2.15, top=5.2, layers=((1.15, 1.0), (1.9, 0.8), (3.0, 0.6)), size=(0.75, 1.3), wind=2.0, seed=0, rough=0.45, keep=None, ground=0.0, clear=None):
    """Hang branches around a path so that they leave a rounded hole for the train.

    first and last are distances along the path. Each layer is a distance behind the edge and a share
    of the density, which counts branches for every square metre. keep(along, theta) returns a chance
    between 0 and 1 and opens gaps for the sun. clear is half the width and the height of the space
    that the train needs. Branches that would reach into it move back until every leaf is outside.
    """
    shapes = {}
    for mesh in meshes if clear else ():
        v = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", v)
        shapes[mesh.name] = v.reshape(-1, 3)
    rng = np.random.default_rng(seed)
    around = 2 * top + half * 1.2
    for depth, share in layers:
        count = int((last - first) * around * density * share)
        s = rng.uniform(first, last, count)
        theta = rng.uniform(0.0, math.pi, count)
        if keep is not None:
            chosen = rng.random(count) < keep(s, theta)
            s, theta = s[chosen], theta[chosen]
        bulge = rough * noise2(s / 2.4 + 50, theta * 2.2, seed + 3)
        side, high = arch(theta, half + depth, top + depth)
        away = np.stack([np.cos(theta), np.sin(theta)], 1)
        side, high = side + away[:, 0] * bulge, high + away[:, 1] * bulge
        at = path.point(s)
        turn = np.radians(path.heading(s))
        for k in range(len(s)):
            if high[k] < 0.05:
                continue
            right = np.array([math.sin(turn[k]), -math.cos(turn[k]), 0.0])
            ahead = np.array([math.cos(turn[k]), math.sin(turn[k]), 0.0])
            spot = at[k] + right * side[k]
            inward = -right * away[k, 0] - np.array([0, 0, 1.0]) * away[k, 1] * 0.55
            way = inward + ahead * rng.normal(0, 0.75) + np.array([0, 0, rng.uniform(-0.25, 0.45)])
            mesh, scale, turned = meshes[rng.integers(len(meshes))], rng.uniform(*size), aim(way, rng.normal(0, 22))
            spot[2] = ground + high[k]
            if clear:
                room = clear[0] + abs(rng.normal(0, 0.3)), clear[1] + abs(rng.normal(0, 0.35))
                v = shapes[mesh.name] @ _spin(turned).T * scale
                aside, above = v @ right, v[:, 2] + spot[2]
                outward = 1.0 if away[k, 0] >= 0 else -1.0
                low = above < room[1]
                over = above.min() - room[1]
                if low.any():
                    reach = (aside[low] * outward).min() + side[k] * outward - room[0]
                    if reach < 0 and (abs(away[k, 0]) > 0.6 or -reach < -over):
                        spot += right * outward * -reach
                    elif reach < 0:
                        spot[2] -= over
            obj = place(mesh, tuple(spot), 0, scale, rot=turned)
            if wind:
                stage.sway(obj, wind * rng.uniform(0.6, 1.4))


def skylight(at, toward, size, watts, color="#e8f2dc"):
    """Add the soft light that falls through a gap in the leaves. The lens does not see it."""
    data = bpy.data.lights.new("skylight", "AREA")
    data.shape, data.size, data.size_y = "RECTANGLE", *size
    data.energy, data.color = watts, rgb(color)[:3]
    obj = bpy.data.objects.new("skylight", data)
    obj.location = at
    obj.rotation_euler = (mathutils.Vector(at) - mathutils.Vector(toward)).to_track_quat("Z", "X").to_euler()
    obj.visible_camera = obj.visible_glossy = False
    bpy.context.scene.collection.objects.link(obj)


def falling(stage, coat, area, count, seed=0, size=0.075, speed=0.55):
    """Let single leaves drift down through a box given as (x0, x1, y0, y1, z0, z1)."""
    rng = np.random.default_rng(seed)
    x0, x1, y0, y1, z0, z1 = area
    long = np.array([size])
    v, tips, middle = blades(np.array([[-size / 2, 0, 0]]), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]), long, long * 0.5)
    mesh = _finish("falling leaf", Part("leaf"), (v, tips, middle), coat)
    for _ in range(count):
        home = np.array([rng.uniform(x0, x1), rng.uniform(y0, y1), rng.uniform(0, z1 - z0)])
        rate, phase, swing = speed * rng.uniform(0.7, 1.3), rng.uniform(0, 6.28), rng.uniform(0.12, 0.3)
        spin = rng.uniform(40, 110) * rng.choice((-1, 1))

        def motion(t, home=home, rate=rate, phase=phase, swing=swing, spin=spin):
            z = z0 + (home[2] - rate * t) % (z1 - z0)
            a = phase + 2.6 * t
            return (home[0] + swing * math.sin(a), home[1] + swing * 0.7 * math.cos(a * 0.8), z + 0.05 * math.cos(2 * a)), (35 * math.cos(a), 30 * math.sin(a * 0.9), spin * t + math.degrees(phase))

        stage.move(place(mesh), motion)
