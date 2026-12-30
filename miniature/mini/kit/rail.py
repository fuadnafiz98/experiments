"""Track, platforms, canopies and viaducts."""

from __future__ import annotations

import functools
import math

import numpy as np

from ..geometry import Part, Path, mesh_from_arrays, place
from ..materials import Nodes, enamel, ground, paint, photo, rgb


def _stone_shapes(count=14, seed=3):
    """Return jagged stone shapes built from a jittered icosahedron."""
    g = (1 + 5**0.5) / 2
    base = np.array([(-1, g, 0), (1, g, 0), (-1, -g, 0), (1, -g, 0), (0, -1, g), (0, 1, g), (0, -1, -g), (0, 1, -g), (g, 0, -1), (g, 0, 1), (-g, 0, -1), (-g, 0, 1)], float)
    base /= np.linalg.norm(base[0])
    faces = np.array([(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)])
    rng = np.random.default_rng(seed)
    return np.stack([base * rng.uniform(0.62, 1.25, (12, 1)) * rng.uniform((0.8, 0.7, 0.5), (1.3, 1.1, 0.8)) for _ in range(count)]), faces


def stones(points, size=0.035, seed=0, colors=("#8d7f6d", "#6d6156", "#a89a86", "#574d45")):
    """Scatter loose angular stones, about size metres in radius, at points."""
    rng = np.random.default_rng(seed)
    points = np.asarray(points, float)
    n = len(points)
    shapes, faces = _stone_shapes()
    v = shapes[rng.integers(len(shapes), size=n)]
    q = rng.normal(size=(n, 4))
    q /= np.linalg.norm(q, axis=1)[:, None]
    a, b, c, d = q.T
    turn = np.stack([1 - 2 * (c * c + d * d), 2 * (b * c - a * d), 2 * (b * d + a * c), 2 * (b * c + a * d), 1 - 2 * (b * b + d * d), 2 * (c * d - a * b), 2 * (b * d - a * c), 2 * (c * d + a * b), 1 - 2 * (b * b + c * c)], 1).reshape(n, 3, 3)
    v = np.einsum("nij,nkj->nki", turn, v) * (size * rng.lognormal(0, 0.32, n))[:, None, None] + points[:, None]
    f = (faces[None] + np.arange(n)[:, None, None] * 12).reshape(-1, 3)
    return place(mesh_from_arrays("stones", v.reshape(-1, 3), f, [grit(colors)]))


@functools.lru_cache(maxsize=None)
def grit(colors):
    """Broken stone, each piece its own shade, with rust and dust in patches."""
    n = Nodes("grit")
    geometry = n.add("NewGeometry")
    island, here = geometry.outputs["Random Per Island"], geometry.outputs["Position"]
    color = n.mix(n.ramp(island, 0.1, 0.45), rgb(colors[0]), rgb(colors[1]))
    color = n.mix(n.ramp(island, 0.62, 0.7), color, rgb(colors[2]))
    color = n.mix(n.ramp(island, 0.88, 0.92), color, rgb(colors[3]))
    color = n.mix(n.math("MULTIPLY", n.ramp(n.noise(here, 0.9, 5.0), 0.45, 0.7), 0.45), color, rgb("#6e4a30"))
    fine = n.noise(here, 60.0, 4.0, 0.7)
    color = n.mix(0.35, color, n.add("CombineColor", {"Red": fine, "Green": fine, "Blue": fine}).outputs[0], "OVERLAY")
    return n.finish(n.add("BsdfPrincipled", {"Base Color": color, "Roughness": 0.85, "Normal": n.add("Bump", {"Height": fine, "Strength": 0.5, "Distance": 0.01}).outputs[0]}).outputs[0])


def track(path, gauge=1.067, ballast=("#8d7f6d", "#6d6156", "#a89a86", "#574d45"), sleepers="wood", bed=True, rail="#6a4a36", spacing=0.61, reach=None, density=420, seed=0, fine=None):
    """Lay rails, sleepers and loose ballast along a path.

    sleepers is wood, concrete, steel or a material. reach limits loose stones to a stretch of the path,
    given as two distances, because they are heavy.
    """
    p = Part("track")
    line = path.points
    under = photo("gravel_floor_02", 2.2, brightness=0.8, tint=ballast[1], tint_amount=0.4, stain=0.4)
    shape = [(-2.35, -0.42), (-1.5, 0.05), (1.5, 0.05), (2.35, -0.42)]
    if bed:
        p.sweep(line, shape, under)
    tie = {"wood": photo("weathered_planks", 1.6, tint="#6d5a48", tint_amount=0.55, stain=0.5, bump=1.0), "concrete": photo("concrete_floor_worn_001", 2.0, brightness=1.15, stain=0.35), "steel": enamel("#5b4334", 0.6, 0.7, coat=0.0)}[sleepers] if isinstance(sleepers, str) else sleepers
    rust, dark = enamel("#5a3d2c", 0.7, 0.6, "#3a2a20", metal=0.2, coat=0.0), enamel("#4d4540", 0.5, 0.5, metal=0.6)
    half = gauge / 2 + 0.52
    rng = np.random.default_rng(seed)
    near = reach or (0, path.length)
    for s in np.arange(0.3, path.length, spacing):
        at, heading = path.pose(s, 0.5)
        close = near[0] - 3 < s < near[1] + 3
        with p.at((at[0], at[1], at[2]), (0, 0, heading + rng.normal(0, 0.5))):
            if close:
                p.pill((0.23, half * 2 + rng.normal(0, 0.015), 0.16), (0, rng.normal(0, 0.01), 0.055), tie, 0.018, steps=2)
                for y in (-gauge / 2, gauge / 2):
                    p.box((0.17, 0.32, 0.018), (0, y, 0.143), rust, 0.004)
                    for d in (-0.105, 0.105):
                        p.cylinder(0.02, 0.05, (d * 0.55, y + d, 0.165), dark, "z", 6)
                        p.box((0.06, 0.05, 0.016), (d * 0.55, y + d * 0.8, 0.158), dark, 0.004)
            else:
                p.box((0.23, half * 2, 0.16), (0, 0, 0.055), tie, 0.01)
    web, head = enamel(rail, 0.7, 0.6, "#3c2a20", metal=0.3, coat=0.0), paint("#cfcac8", 0.34, 0.9, dirt=0.1)
    for side in (-gauge / 2, gauge / 2):
        q = path.offset(side + math.copysign(0.032, side)).points
        base = 0.15
        section = [(-0.064, 0), (-0.064, 0.011), (-0.02, 0.024), (-0.008, 0.04), (-0.008, 0.108), (-0.03, 0.122), (-0.032, 0.146), (-0.026, 0.153)]
        section = section + [(-a, b) for a, b in section[::-1]]
        p.sweep(q, [(a, b + base) for a, b in section], web)
        p.sweep(q, [(-0.027, 0.1525 + base), (-0.014, 0.156 + base), (0.014, 0.156 + base), (0.027, 0.1525 + base)], head, True)
    if density:
        count = int((near[1] - near[0]) * 4.6 * density)
        s, across = rng.uniform(*near, count), rng.uniform(-2.35, 2.35, count)
        q = path.point(s)
        turn = np.radians(path.heading(s))
        level = np.interp(across, [a for a, _ in shape], [b for _, b in shape])
        keep = ~((np.abs(np.abs(across) - gauge / 2) < 0.075) | ((np.abs((s - 0.3 + spacing / 2) % spacing - spacing / 2) < 0.125) & (np.abs(across) < half) & (rng.random(count) < 0.93)))
        at = np.stack([q[:, 0] + np.sin(turn) * across, q[:, 1] - np.cos(turn) * across, q[:, 2] + level + rng.uniform(-0.03, 0.02, count)], 1)[keep]
        stones(at, 0.034, seed, tuple(ballast) if len(ballast) == 4 else (*ballast, ballast[1])[:4])
    return p


def sunk_track(path, surface=("#6a4a38", "#7d5a45", "#59402f"), gauge=1.067, width=2.6):
    """Lay tram track set in brown paving."""
    p = Part("sunk track")
    p.sweep(path.points, [(-width / 2, 0.03), (width / 2, 0.03)], ground(surface, 0.3, bump=0.8))
    joint = paint("#4a3428", 0.9)
    for s in np.arange(0.3, path.length, 0.7):
        at, heading = path.pose(s, 0.5)
        p.box((0.06, width * 0.96, 0.03), (at[0], at[1], at[2] + 0.035), joint, 0.005, (0, 0, heading))
    for side in (-gauge / 2, gauge / 2):
        p.sweep(path.offset(side).points, [(-0.05, 0.03), (-0.05, 0.09), (0.05, 0.09), (0.05, 0.03)], paint("#b98a5e", 0.35, 0.8, dirt=0.4))
    return p


def platform(path, side, width=3.0, height=0.9, face="#a49c8e", top=("#a8a49a", "#97938a"), edge="#e3b21f"):
    """Add a raised platform beside a path."""
    p = Part("platform")
    q = path.offset(side).points
    w = width / 2
    p.sweep(q, [(-w, 0), (-w, height)], paint(face, 0.9, dirt=0.6))
    p.sweep(q, [(-w, height), (w, height)], ground(top, 0.4, bump=0.2))
    p.sweep(q, [(w, height), (w, 0)], paint(face, 0.9, dirt=0.6))
    near = -np.sign(side)
    p.sweep(path.offset(side + near * (w - 0.55)).points, [(-0.16, height + 0.012), (0.16, height + 0.012)], paint(edge, 0.8, dirt=0.4))
    return p


def canopy(path, side, width=3.6, height=3.4, base=0.9, start=0.0, stop=None, roof="#d9d2c2", post="#5a2a22", fascia="#6d3129", spacing=6.0):
    """Add a platform roof on a row of posts."""
    p = Part("canopy")
    stop = path.length if stop is None else stop
    line = path.offset(side)
    points = line.point(np.arange(start, stop, 0.5))
    w = width / 2
    top = base + height
    p.sweep(points, [(-w, top - 0.16), (-w, top + 0.06), (0, top + 0.14), (w, top + 0.06), (w, top - 0.16)], paint(roof, 0.85, dirt=0.75, dirt_color="#5b5043", size=2.5))
    p.sweep(points, [(w, top - 0.16), (-w, top - 0.16)], paint("#b5ab99", 0.9))
    for s in (-w - 0.02, w + 0.02):
        p.sweep(points, [(s - 0.03, top - 0.24), (s - 0.03, top + 0.02), (s + 0.03, top + 0.02), (s + 0.03, top - 0.24)], paint(fascia, 0.6))
    steel = paint(post, 0.6, dirt=0.4)
    for k, s in enumerate(np.arange(start + 1, stop - 0.5, spacing)):
        at, heading = line.pose(s, 0.5)
        with p.at(tuple(at), (0, 0, heading)):
            p.box((0.18, 0.18, height), (0, 0, base + height / 2), steel, 0.02)
            p.beam((0, 0, top - 0.8), (0, w * 0.8, top - 0.2), 0.1, steel)
            p.beam((0, 0, top - 0.8), (0, -w * 0.8, top - 0.2), 0.1, steel)
            if k % 2:
                p.box((0.35, 0.35, 0.7), (0, w * 0.2, top + 0.4), paint("#6e6a63", 0.8), 0.04)
    return p


def monorail_beam(path, width=1.4, depth=1.6, color="#9d9c95", pier="#a5a49c", ground_at=0.0, spacing=24.0, walk=True):
    """Add a guideway on concrete piers. The path is the top of the beam."""
    p = Part("beam")
    stone = paint(color, 0.9, dirt=0.6, size=3.0, dirt_color="#5a554b")
    w = width / 2
    deck = 2.6
    p.sweep(path.points, [(-deck, -0.5), (-deck, 0.75), (-deck + 0.2, 0.75), (-deck + 0.2, 0.0), (deck - 0.2, 0.0), (deck - 0.2, 0.75), (deck, 0.75), (deck, -0.5), (w + 0.4, -depth), (-w - 0.4, -depth), (-deck, -0.5)], stone)
    rail = paint("#d7d9d6", 0.5)
    if walk:
        for s in np.arange(1, path.length, 2.2):
            at, heading = path.pose(s, 1)
            with p.at(tuple(at), (0, 0, heading)):
                for side in (-deck + 0.1, deck - 0.1):
                    p.box((0.08, 0.08, 0.75), (0, side, 1.1), rail, 0.01)
        for side in (-deck + 0.1, deck - 0.1):
            p.sweep(path.offset(side, 1.45).points, [(-0.04, -0.04), (-0.04, 0.04), (0.04, 0.04), (0.04, -0.04)], rail)
    concrete = paint(pier, 0.9, dirt=0.55, size=3.0)
    for s in np.arange(spacing / 2, path.length, spacing):
        at, heading = path.pose(s, 2)
        with p.at((at[0], at[1], 0), (0, 0, heading)):
            top = at[2] - depth
            p.slab(-1.0, 1.0, -0.9, 0.9, ground_at, top, concrete, 0.12)
            with p.at(rot=(0, 0, 90)):
                p.prism([(-0.9, top - 2.2), (0.9, top - 2.2), (2.3, top - 0.3), (2.3, top + 0.1), (-2.3, top + 0.1), (-2.3, top - 0.3)], -1.0, 1.0, concrete)
    return p


def road_bridge(a, b, top, width=9.0, spans=6, color="#c6c5bd", ground_at=0.0):
    """Add a straight concrete road bridge on twin columns."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    length = float(np.linalg.norm(b - a))
    heading = float(np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0])))
    p = Part("bridge")
    stone = paint(color, 0.9, dirt=0.4, size=5.0)
    with p.at((*((a + b) / 2), 0), (0, 0, heading)):
        p.slab(-length / 2, length / 2, -width / 2, width / 2, top - 1.6, top, stone, 0.1)
        for side in (-width / 2, width / 2):
            p.slab(-length / 2, length / 2, side - 0.15, side + 0.15, top, top + 1.0, stone, 0.03)
        for k in range(spans + 1):
            x = (k / spans - 0.5) * length * 0.96
            p.slab(x - 1.1, x + 1.1, -width / 2 + 0.6, width / 2 - 0.6, top - 3.0, top - 1.5, stone, 0.1)
            for y in (-width * 0.27, width * 0.27):
                p.slab(x - 0.9, x + 0.9, y - 0.9, y + 0.9, ground_at, top - 2.8, stone, 0.1)
    return p


def straight(a, b):
    """Return a straight path."""
    return Path([a, b], smooth=False)
