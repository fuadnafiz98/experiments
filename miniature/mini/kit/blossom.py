"""Plum trees in flower, meadows of milk vetch and tall white umbels."""

from __future__ import annotations

import functools
import math

import numpy as np

from ..geometry import Part, mesh_from_arrays
from ..materials import Nodes, foliage, paint, rgb


@functools.lru_cache(maxsize=None)
def petal(base, tip, deep, glow=0.32):
    """A petal that runs from one colour at its foot to another at its edge. Every flower differs a little.

    Its surface is lit as if it lay flatter than it does, the way thin petals pass light around.
    """
    n = Nodes("petal")
    tone = n.add("Attribute", attribute_name="tone").outputs["Fac"]
    own = n.add("NewGeometry").outputs["Random Per Island"]
    place_ = n.add("ObjectInfo").outputs["Random"]
    edge = n.mix(n.math("ADD", n.math("MULTIPLY", own, 0.65), n.math("MULTIPLY", place_, 0.25)), rgb(tip), rgb(deep))
    color = n.mix(n.ramp(tone, 0.2, 0.95), rgb(base), edge)
    own_way = n.add("VectorMath", {0: n.add("NewGeometry").outputs["Normal"], 1: (0.45, 0.45, 0.45)}, operation="MULTIPLY").outputs[0]
    soft = n.add("VectorMath", {0: own_way, 1: (0.0, 0.0, 0.8)}, operation="ADD").outputs[0]
    soft = n.add("VectorMath", {0: soft}, operation="NORMALIZE").outputs[0]
    front = n.add("BsdfDiffuse", {"Color": color, "Normal": soft}).outputs[0]
    back = n.add("BsdfTranslucent", {"Color": color}).outputs[0]
    return n.finish(n.add("MixShader", {0: glow, 1: front, 2: back}).outputs[0])


def _toned(mesh, tone):
    """Store how far every point lies towards the edge of its petal."""
    mesh.attributes.new("tone", "FLOAT", "POINT").data.foreach_set("value", np.asarray(tone, np.float32))
    return mesh


def _petals(centres, facing, long, wide, rng, count, open_, curl=0.35, turn=0.0):
    """Return curved petals around flower centres: points, faces and tones.

    open_ is the angle in degrees between a petal and the axis of its flower.
    """
    n = len(centres)
    facing = facing / (np.linalg.norm(facing, axis=1)[:, None] + 1e-9)
    side = np.cross(facing, rng.normal(size=(n, 3)))
    side /= np.linalg.norm(side, axis=1)[:, None] + 1e-9
    up = np.cross(facing, side)
    size = rng.uniform(0.82, 1.15, n)[:, None]
    points, tones = [], []
    for k in range(count):
        a = 2 * math.pi * (k + turn) / count + rng.normal(0, 0.12, n)[:, None]
        out = side * np.cos(a) + up * np.sin(a)
        across = np.cross(facing, out)
        lean = np.radians(open_ + rng.normal(0, 7, n))[:, None]
        for t, w in ((0.0, 0.14), (0.4, 0.8), (0.78, 1.0), (1.0, 0.42)):
            bend = lean * (1 - curl * t)
            at = centres + (out * np.sin(bend) + facing * np.cos(bend)) * long * size * t
            half = across * wide * size * w / 2
            points += [at - half, at + half]
            tones += [t, t]
    v = np.stack(points, 1).reshape(-1, 3)
    first = np.arange(n * count)[:, None, None] * 8 + np.arange(3)[None, :, None] * 2
    return v, (first + np.array([0, 1, 3, 2])).reshape(-1, 4), np.tile(tones, n)


def _join(name, solid, pieces):
    """Join solid parts and (points, faces, tones, material) pieces into one mesh."""
    base = np.concatenate(solid.vertices) if solid.vertices else np.zeros((0, 3))
    vertices, faces, index, tones = [base], [*solid.faces], [*solid.face_materials], [np.zeros(len(base))]
    materials, count = [*solid.materials], len(base)
    for v, f, tone, coat in pieces:
        if coat not in materials:
            materials.append(coat)
        vertices.append(v)
        faces += (f + count).tolist()
        index += [materials.index(coat)] * len(f)
        tones.append(tone)
        count += len(v)
    return _toned(mesh_from_arrays(name, np.concatenate(vertices), faces, materials, index, [*solid.smooth, *([False] * (len(faces) - len(solid.faces)))]), np.concatenate(tones))


def plum(seed=0, height=6.0, colors=("#f0b9c6", "#ffffff", "#fff1f3"), flowers=12000, size=0.05, bark="#3c312b"):
    """Return the mesh of a pruned plum tree covered with flowers along its shoots."""
    rng = np.random.default_rng(seed)
    p = Part("plum")
    wood = paint(bark, 0.95, bump=0.6)
    shoots = []

    def grow(at, way, length, radius, depth):
        middle = at + way * length * 0.5 + rng.normal(size=3) * length * 0.09
        end = at + way * length
        p.tube([at, middle, end], [radius, radius * 0.82, radius * 0.62], wood, 7 if depth > 2 else 4)
        if depth <= 2:
            shoots.append((at, middle, end, 1.0 if depth < 2 else 0.5))
        if depth:
            for _ in range(4 if depth in (2, 3) else 3):
                turn = way * 0.75 + rng.normal(size=3) * 0.58 + (0, 0, 0.16 if depth > 1 else 0.34)
                turn[2] = max(turn[2], -0.12)
                grow(end if rng.random() < 0.7 else middle, turn / np.linalg.norm(turn), length * rng.uniform(0.62, 0.86), radius * 0.56, depth - 1)

    grow(np.zeros(3), np.array([rng.normal(0, 0.12), rng.normal(0, 0.12), 1.0]), height * 0.24, height * 0.021, 5)
    a, b, c, share = (np.array(q) for q in zip(*shoots))
    long = np.linalg.norm(c - a, axis=1) * share
    k = rng.choice(len(a), flowers, p=long / long.sum())
    t = rng.random(flowers)[:, None]
    along = np.where(t < 0.5, a[k] + (b[k] - a[k]) * t * 2, b[k] + (c[k] - b[k]) * (t * 2 - 1))
    out = rng.normal(size=(flowers, 3)) + (0, 0, 0.25)
    out /= np.linalg.norm(out, axis=1)[:, None]
    at = along + out * rng.uniform(0.012, 0.05, flowers)[:, None]
    bloom = _petals(at, out, size * 0.55, size * 0.5, rng, 5, 68)
    eye = _petals(at + out * 0.002, out, size * 0.2, size * 0.07, rng, 4, 28)
    return _join("plum", p, [(*bloom, petal(*colors)), (*eye, petal("#d8c05a", "#f0dc7a", "#e8c84a"))])


def vetch(seed=0, width=1.6, heads=330, height=0.2, pink=("#fff6f8", "#ff9dc2", "#f0709f"), green=("#33601f", "#64942f", "#94b848"), size=0.036):
    """Return a square patch of milk vetch: crowns of white and pink petals over small round leaves."""
    rng = np.random.default_rng(seed)
    p = Part("vetch")
    stem = paint("#5f8238", 0.8)
    at = np.c_[rng.uniform(-width / 2, width / 2, (heads, 2)), height * rng.uniform(0.62, 1.2, heads)]
    foot = at * (1, 1, 0) + np.c_[rng.normal(0, 0.03, (heads, 2)), np.zeros(heads)]
    for low, top in zip(foot, at):
        p.tube([low, (low + top) / 2 + (0.006, 0, 0), top], 0.0016, stem, 3)
    up = np.c_[rng.normal(0, 0.22, (heads, 2)), np.ones(heads)]
    outer = _petals(at, up, size * 0.66, size * 0.2, rng, 11, 88, 0.3)
    inner = _petals(at + (0, 0, size * 0.05), up, size * 0.5, size * 0.17, rng, 7, 52, 0.2, 0.5)
    n = heads * 9
    low = np.c_[rng.uniform(-width / 2, width / 2, (n, 2)), height * rng.uniform(0.12, 0.72, n)]
    leaf = _petals(low, rng.normal(0, 0.5, (n, 3)) + (0, 0, 1.0), 0.03, 0.022, rng, 1, 80, 0.2)
    return _join("vetch", p, [(*outer, petal(*pink)), (*inner, petal("#ffffff", "#ffc4d8", "#ff94b8")), (*leaf, foliage(green, 0.4, 0.9))])


def umbel(seed=0, height=0.8, white=("#f4f6dc", "#ffffff", "#fffaf0"), green="#7a9c4c"):
    """Return a tall wild flower whose white heads are domes of tiny five-petalled flowers."""
    rng = np.random.default_rng(seed)
    p = Part("umbel")
    stem = paint(green, 0.8)
    top = np.array([rng.normal(0, 0.06), rng.normal(0, 0.06), height])
    p.tube([(0, 0, 0), top * (0.35, 0.35, 0.5), top], [0.005, 0.004, 0.0028], stem, 6)
    centres, ways = [], []
    for k in range(rng.integers(4, 7)):
        turn, reach = rng.uniform(0, 6.28), rng.uniform(0.07, 0.17) * (k > 0)
        start = top * (rng.uniform(0.55, 0.9) if k else 0.94)
        end = start + np.array([math.cos(turn) * reach, math.sin(turn) * reach, 0.09 + reach * 0.7])
        p.tube([start, (start + end) / 2 - (0, 0, 0.012), end], [0.0026, 0.0022, 0.0018], stem, 5)
        dome = rng.uniform(0.045, 0.07)
        rays = 26
        r = np.sqrt((np.arange(rays) + 0.5) / rays)
        a = np.arange(rays) * 2.39996
        heads = end + np.stack([r * np.cos(a) * dome, r * np.sin(a) * dome, 0.03 + 0.022 * (1 - r**2)], 1)
        for head in heads:
            p.tube([end, head], 0.0008, stem, 3)
        tiny = np.repeat(heads, 6, 0) + rng.normal(0, 0.0055, (rays * 6, 3)) * (1, 1, 0.35)
        centres.append(tiny)
        ways.append((tiny - end) / dome + (0, 0, 0.8))
    bloom = _petals(np.concatenate(centres), np.concatenate(ways), 0.0062, 0.0058, rng, 5, 74)
    return _join("umbel", p, [(*bloom, petal(*white, 0.35))])


def rape(seed=0, height=0.55, yellow=("#f2dc3a", "#fff04a", "#ffe630"), green=("#3f6a22", "#6c9a34", "#9ab84a")):
    """Return a stalk of rapeseed with a yellow crown."""
    rng = np.random.default_rng(seed)
    p = Part("rape")
    stem = paint("#6f9440", 0.8)
    centres = []
    for k in range(4):
        turn = rng.uniform(0, 6.28)
        top = np.array([math.cos(turn) * 0.07 * (k > 0), math.sin(turn) * 0.07 * (k > 0), height * (1 if k == 0 else rng.uniform(0.7, 0.92))])
        p.tube([(0, 0, 0), top * (0.5, 0.5, 0.55), top], [0.004, 0.003, 0.0018], stem, 5)
        a = rng.uniform(0, 6.28, 24)
        z = rng.uniform(-0.075, 0.02, 24)
        r = 0.03 * np.sqrt(np.clip(1 - (z + 0.03) / 0.055, 0.08, 1))
        centres.append(top + np.stack([np.cos(a) * r, np.sin(a) * r, z], 1))
    at = np.concatenate(centres)
    way = np.c_[rng.normal(0, 0.6, (len(at), 2)), np.ones(len(at)) * 0.8]
    bloom = _petals(at, way, 0.0115, 0.0095, rng, 4, 76)
    low = np.c_[rng.normal(0, 0.012, (14, 2)), rng.uniform(0.05, height * 0.6, 14)]
    leaf = _petals(low, np.c_[rng.normal(0, 1, (14, 2)), np.full(14, 0.7)], 0.1, 0.03, rng, 1, 55, -0.4)
    return _join("rape", p, [(*bloom, petal(*yellow)), (*leaf, foliage(green, 0.4, 0.8))])
