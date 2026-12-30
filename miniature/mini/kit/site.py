"""Small things: people, cones, pipes, poles, fences, lamps and signs."""

from __future__ import annotations

import math

import numpy as np

from ..geometry import Part
from ..materials import glass, light, paint


def person(top="#2b3a5c", legs="#23262e", hat=None, vest=None):
    """Build a standing figure."""
    p = Part("person")
    skin = paint("#d9a987", 0.8)
    cloth, trousers = paint(top, 0.9), paint(legs, 0.9)
    for y in (-0.1, 0.1):
        p.box((0.17, 0.15, 0.82), (0, y, 0.42), trousers, 0.04)
        p.box((0.27, 0.13, 0.1), (0.04, y, 0.05), paint("#1a1a1a", 0.8), 0.03)
    p.box((0.26, 0.42, 0.6), (0, 0, 1.12), cloth, 0.08)
    for y in (-0.27, 0.27):
        p.box((0.14, 0.12, 0.6), (0.02, y, 1.08), cloth, 0.04, (0, 8, 0))
        p.box((0.09, 0.08, 0.12), (0.07, y, 0.75), skin, 0.03)
    if vest:
        p.box((0.29, 0.36, 0.45), (0, 0, 1.16), paint(vest, 0.7), 0.06)
    p.cylinder(0.11, 0.24, (0, 0, 1.55), skin, segments=12)
    p.cylinder(0.13, 0.13, (0, 0, 1.7), paint(hat or "#201a16", 0.4 if hat else 0.9), segments=14, top=0.08)
    if hat:
        p.cylinder(0.18, 0.03, (0.02, 0, 1.64), paint(hat, 0.4), segments=14)
    return p


def cone(color="#e8490f"):
    """Build a traffic cone."""
    p = Part("cone")
    p.box((0.42, 0.42, 0.05), (0, 0, 0.025), paint("#222222", 0.8), 0.01)
    p.cylinder(0.15, 0.7, (0, 0, 0.4), paint(color, 0.5), segments=14, top=0.03)
    p.cylinder(0.112, 0.14, (0, 0, 0.46), paint("#f4f2ec", 0.4), segments=14, top=0.092)
    return p


def concrete_ring(radius=3.2, height=3.2, wall=0.55, color="#a9a8a1", band=None, segments=48, filled=False):
    """Build a hollow concrete shaft segment."""
    p = Part("ring")
    stone = paint(color, 0.9, dirt=0.5, size=1.6, bump=0.2)
    a = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    unit = np.stack([np.cos(a), np.sin(a)], 1)
    rings = [(radius, 0), (radius, height), (radius - wall, height), (radius - wall, 0.05)]
    v = np.concatenate([np.c_[unit * r, np.full(segments, z)] for r, z in rings])
    faces = [[k * segments + i, k * segments + (i + 1) % segments, (k + 1) * segments + (i + 1) % segments, (k + 1) * segments + i] for k in range(3) for i in range(segments)]
    p.raw(v, faces, stone)
    p.cylinder(radius - wall * 0.9, 0.06, (0, 0, 0.05), paint("#2c2a27", 0.95), segments=segments)
    for i in range(0, segments, 2):
        x, y = unit[i] * (radius - wall / 2)
        p.box((0.12, 0.12, 0.1), (x, y, height + 0.03), paint(band or "#5f5d58", 0.6), 0.02)
    if band:
        v = np.concatenate([np.c_[unit * (radius + 0.09), np.full(segments, z)] for z in (height * 0.62, height + 0.12)])
        p.raw(v, [[i, (i + 1) % segments, segments + (i + 1) % segments, segments + i] for i in range(segments)], paint(band, 0.7), True)
        v = np.concatenate([np.c_[unit * r, np.full(segments, height + 0.12)] for r in (radius + 0.09, radius - 0.25)])
        p.raw(v, [[i, (i + 1) % segments, segments + (i + 1) % segments, segments + i] for i in range(segments)], paint(band, 0.7))
    if filled:
        p.cylinder(radius - wall * 0.95, 0.3, (0, 0, height * 0.86), paint("#4d4b47", 0.95, dirt=0.8, bump=1.0), segments=segments)
        rng = np.random.default_rng(3)
        for _ in range(60):
            r, t = (radius - wall) * math.sqrt(rng.random()) * 0.9, rng.uniform(0, 6.28)
            p.box(tuple(rng.uniform(0.15, 0.7, 3)), (r * math.cos(t), r * math.sin(t), height * 0.93), paint(["#5a5853", "#3c3a37", "#77746c"][rng.integers(3)], 0.9), 0.04, tuple(rng.uniform(0, 90, 3)))
    return p


def pole(height=9.0, arms=2, color="#8d8b84", lamp=None, transformer=False):
    """Build a utility pole or street light."""
    p = Part("pole")
    p.cylinder(0.17, height, (0, 0, height / 2), paint(color, 0.8, dirt=0.4), segments=12, top=0.11)
    for k in range(arms):
        z = height - 0.5 - k * 0.9
        p.box((0.1, 1.9, 0.12), (0, 0, z), paint("#6e6c67", 0.7), 0.02)
        for y in (-0.8, -0.35, 0.35, 0.8):
            p.cylinder(0.05, 0.18, (0, y, z + 0.14), paint("#d8d6cc", 0.3), segments=8)
    if transformer:
        p.cylinder(0.3, 0.9, (0.35, 0, height - 3), paint("#9a9c9a", 0.6), segments=16)
    if lamp:
        p.beam((0, 0, height - 0.1), (1.6, 0, height + 0.25), 0.09, paint(color, 0.6))
        p.box((0.7, 0.28, 0.1), (1.7, 0, height + 0.2), light(*lamp), 0.03)
    return p


def wires(points, sag=0.6, radius=0.03, color="#1d1d1d"):
    """Hang a wire between points."""
    p = Part("wires")
    for a, b in zip(points, points[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        u = np.linspace(0, 1, 14)[:, None]
        q = a + (b - a) * u
        q[:, 2] -= (4 * sag * u * (1 - u))[:, 0]
        p.tube(q, radius, paint(color, 0.6), 5)
    return p


def fence(path, height=1.1, spacing=2.0, rails=3, color="#c9cbc8", radius=0.03):
    """Build a railing along a path."""
    p = Part("fence")
    metal = paint(color, 0.5, 0.3)
    for s in np.arange(0, path.length, spacing):
        at = path.point(s)
        p.box((0.07, 0.07, height), (at[0], at[1], at[2] + height / 2), metal, 0.01)
    for k in range(rails):
        q = path.points + (0, 0, height * (k + 1) / rails)
        p.tube(q[:: max(1, int(2 / (path.distance[1] - path.distance[0])))], radius, metal, 6)
    return p


def pipe(path, radius=0.25, color="#2a8fe0", rough=0.35):
    """Lay a pipe or hose along a path."""
    p = Part("pipe")
    p.tube(path.points + (0, 0, radius), radius, paint(color, rough), 14)
    return p


def stairs(length=11.0, width=1.1, rise=0.0, color="#8f5a34"):
    """Build a site ladder walkway along x."""
    p = Part("stairs")
    rust = paint(color, 0.8, 0.2, dirt=0.6)
    for y in (-width / 2, width / 2):
        p.beam((0, y, 0.2), (length, y, 0.2 + rise), 0.12, rust, 0.24)
    for x in np.arange(0.2, length, 0.42):
        p.box((0.26, width, 0.06), (x, 0, 0.24 + rise * x / length), paint("#5a4534", 0.9), 0.01)
    return p


def cabin(width=6.0, depth=2.4, height=2.6, wall="#4f7f7a", roof="#dfe3e0"):
    """Build a site cabin."""
    p = Part("cabin")
    p.slab(-width / 2, width / 2, -depth / 2, depth / 2, 0.15, height, paint(wall, 0.6, dirt=0.4), 0.04)
    p.slab(-width / 2 - 0.1, width / 2 + 0.1, -depth / 2 - 0.1, depth / 2 + 0.1, height, height + 0.14, paint(roof, 0.6, dirt=0.4), 0.03)
    for x in np.arange(-width / 2 + 1, width / 2 - 0.4, 1.8):
        p.box((1.1, depth + 0.06, 0.9), (x, 0, 1.6), glass(), 0.03)
    return p


def board(width=2.0, height=1.2, color="#f2f0e8", lean=20.0, mark="#c9301c"):
    """Build an information board leaning on legs."""
    p = Part("board")
    with p.at((0, 0, 0), (0, -lean, 0)):
        p.box((0.06, width, height), (0, 0, 0.5 + height / 2), paint(color, 0.6, dirt=0.1), 0.01)
        for y in (-width * 0.22, width * 0.22):
            p.box((0.07, width * 0.3, height * 0.4), (0.01, y, 0.55 + height * 0.55), paint("#5a6470", 0.6), 0.01)
        p.box((0.07, width * 0.7, height * 0.1), (0.01, 0, 0.5 + height * 0.15), paint(mark, 0.6), 0.01)
        for y in (-width * 0.42, width * 0.42):
            p.box((0.05, 0.06, 0.6), (0, y, 0.3), paint("#777777", 0.6), 0.01)
    return p
