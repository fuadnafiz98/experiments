"""Track, platforms, canopies and viaducts."""

from __future__ import annotations

import numpy as np

from ..geometry import Part, Path
from ..materials import ground, paint


def track(path, gauge=1.067, ballast=("#8a7a66", "#6f6153", "#a39480"), sleepers="#5d5148", bed=True, rail="#7b6a5c"):
    """Lay rails, sleepers and ballast along a path."""
    p = Part("track")
    line = path.points
    if bed:
        p.sweep(line, [(-2.3, -0.25), (-1.55, 0.02), (1.55, 0.02), (2.3, -0.25)], ground(ballast, 0.25, bump=1.0))
    wood = paint(sleepers, 0.9, dirt=0.6, bump=0.4)
    for s in np.arange(0.3, path.length, 0.62):
        at, heading = path.pose(s, 0.5)
        p.box((0.22, 2.1, 0.14), (at[0], at[1], at[2] + 0.05), wood, 0.02, (0, 0, heading))
    steel, shine = paint(rail, 0.6, 0.4, dirt=0.6), paint("#c9c6c0", 0.22, 0.9, dirt=0.1)
    for side in (-gauge / 2, gauge / 2):
        q = path.offset(side).points
        p.sweep(q, [(-0.07, 0.1), (-0.035, 0.13), (-0.035, 0.25), (0.035, 0.25), (0.035, 0.13), (0.07, 0.1)], steel)
        p.sweep(q, [(-0.036, 0.252), (0.036, 0.252)], shine)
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
