"""Houses, blocks, sheds and lit towers."""

from __future__ import annotations

import numpy as np

from ..geometry import Part
from ..materials import glass, light, lit_windows, paint


def house(width=9.0, depth=7.0, storeys=2, wall="#e6dfcf", roof="#4a4e55", kind="hip", trim="#4a3c33", base="#8d5a44", seed=0, annex=True):
    """Build a tiled house centred on the origin."""
    rng = np.random.default_rng(seed)
    p = Part("house")
    plaster, tile, wood = paint(wall, 0.9, dirt=0.35, size=2.0), paint(roof, 0.55, dirt=0.5, size=1.5), paint(trim, 0.7)
    high = 2.9 * storeys + 0.3
    w, d = width / 2, depth / 2
    p.slab(-w, w, -d, d, 0, high, plaster, 0.05)
    p.slab(-w - 0.03, w + 0.03, -d - 0.03, d + 0.03, 0, 1.0, paint(base, 0.9), 0.03)

    def windows(level):
        z = 1.6 + level * 2.9
        for side, span, flat in ((-d, w, True), (d, w, True), (-w, d, False), (w, d, False)):
            for at in np.arange(-span + 1.4, span - 0.6, 2.3):
                if rng.random() < 0.2:
                    continue
                wide, tall = rng.choice([1.1, 1.6, 1.7]), rng.choice([1.0, 1.2, 1.8])
                for size, grow, mat in ((0.1, 0.16, wood), (0.16, 0.0, glass("#1a2830"))):
                    box = (wide + grow, size, tall + grow) if flat else (size, wide + grow, tall + grow)
                    p.box(box, (at, side, z) if flat else (side, at, z), mat, 0.02)
                box = (0.06, 0.18, tall) if flat else (0.18, 0.06, tall)
                p.box(box, (at, side, z) if flat else (side, at, z), wood, 0.01)

    for level in range(storeys):
        windows(level)

    def top(x0, x1, y0, y1, z, rise, style):
        o = 0.75
        x0, x1, y0, y1 = x0 - o, x1 + o, y0 - o, y1 + o
        inset = min((x1 - x0), (y1 - y0)) / 2 * (1.0 if style == "hip" else 0.0)
        middle = (y0 + y1) / 2
        v = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), (x0 + inset, middle, z + rise), (x1 - inset, middle, z + rise)]
        p.raw(v, [[0, 1, 5, 4], [1, 2, 5], [2, 3, 4, 5], [3, 0, 4]], tile)
        p.slab(x0, x1, y0, y1, z - 0.18, z, wood, 0.03)
        p.beam(v[4], v[5], 0.34, tile, 0.3)
        slope = np.hypot(rise, middle - y0)
        lean = np.degrees(np.arctan2(rise, middle - y0))
        for row in np.arange(0.35, slope, 0.42):
            u = row / slope
            for side in (-1, 1):
                y = middle + side * (middle - y0) * (1 - u)
                x_in = inset * u
                p.box((x1 - x0 - 2 * x_in, 0.3, 0.05), ((x0 + x1) / 2, y, z + rise * u + 0.03), tile, 0.02, (-side * lean, 0, 0))
        if style == "hip":
            for a, b in ((0, 4), (3, 4), (1, 5), (2, 5)):
                p.beam(v[a], v[b], 0.24, tile, 0.2)

    top(-w, w, -d, d, high, depth * 0.27, kind)
    if annex:
        p.slab(w, w + 3.2, -d, d * 0.4, 0, 2.7, plaster, 0.05)
        top(w - 0.4, w + 3.2, -d, d * 0.4, 2.7, 1.1, "gable")
    p.cylinder(0.06, 2.2, (-w * 0.4, 0, high + depth * 0.27 + 0.8), paint("#999999", 0.4, 0.7), segments=6)
    return p


def shed(width=14.0, depth=9.0, height=5.0, wall="#b9bcb8", roof="#6d8a94", rise=1.4):
    """Build a corrugated shed."""
    p = Part("shed")
    w, d = width / 2, depth / 2
    skin, top = paint(wall, 0.6, dirt=0.5, size=2.0), paint(roof, 0.5, dirt=0.6, size=2.0)
    p.slab(-w, w, -d, d, 0, height, skin, 0.04)
    with p.at(rot=(0, 0, 90)):
        p.prism([(-d - 0.4, height), (d + 0.4, height), (0, height + rise)], -w - 0.4, w + 0.4, top)
    lean = np.degrees(np.arctan2(rise, d + 0.4))
    length = np.hypot(rise, d + 0.4)
    for x in np.arange(-w, w + 0.1, 0.7):
        for side in (-1, 1):
            p.box((0.1, length, 0.1), (x, side * (d + 0.4) / 2, height + rise / 2 + 0.03), top, 0.02, (-side * lean, 0, 0))
        for side in (-d, d):
            p.box((0.1, 0.1, height), (x, side, height / 2), skin, 0.02)
    p.box((3.6, 0.12, 3.6), (-w * 0.4, -d, 1.8), paint("#7f8a8c", 0.5), 0.03)
    for x in np.arange(0.5, w - 1, 2.6):
        p.box((1.8, 0.14, 1.0), (x, -d, height * 0.62), glass(), 0.03)
    return p


def block(width=12.0, depth=10.0, height=7.0, wall="#e4ddcb", floors=2, bays=4, parapet=0.7, units=True, seed=0, pane="#22323a"):
    """Build a flat-roofed concrete building."""
    rng = np.random.default_rng(seed)
    p = Part("block")
    w, d = width / 2, depth / 2
    skin = paint(wall, 0.88, dirt=0.4, size=3.0)
    p.slab(-w, w, -d, d, 0, height, skin, 0.08)
    p.slab(-w + 0.3, w - 0.3, -d + 0.3, d - 0.3, height, height + 0.05, paint("#8c8a84", 0.95, dirt=0.6, size=2.0), 0.01)
    for a, b, c, e in ((-w, w, -d, -d + 0.3), (-w, w, d - 0.3, d), (-w, -w + 0.3, -d, d), (w - 0.3, w, -d, d)):
        p.slab(a, b, c, e, height, height + parapet, skin, 0.03)
    step = height / floors
    for level in range(floors):
        z = step * (level + 0.55)
        for side in (-1, 1):
            for k in range(bays):
                x = -w + width * (k + 0.5) / bays
                p.box((width / bays * 0.66, 0.12, step * 0.45), (x, side * d, z), glass(pane), 0.03)
                p.box((width / bays * 0.72, 0.2, 0.1), (x, side * d, z - step * 0.25), skin, 0.02)
            for k in range(max(2, bays - 1)):
                y = -d + depth * (k + 0.5) / max(2, bays - 1)
                p.box((0.12, depth / bays * 0.6, step * 0.45), (side * w, y, z), glass(pane), 0.03)
        p.slab(-w - 0.06, w + 0.06, -d - 0.06, d + 0.06, step * level + step * 0.98, step * (level + 1), paint(wall, 0.9, dirt=0.6), 0.03)
    if units:
        for _ in range(5):
            at = rng.uniform(-0.65, 0.65, 2) * (w, d)
            p.box((1.6, 1.1, 1.1), (at[0], at[1], height + 0.6), paint("#c9ccca", 0.6, dirt=0.5), 0.06)
        p.slab(-w * 0.6, -w * 0.6 + 3, -1.5, 1.5, height, height + 2.4, skin, 0.05)
    return p


def lit_tower(width, depth, height, wall="#1b1d22", glow="#ffd9a0", strength=6.0, share=0.6, sign=None, sign_at=0.86, sign_size=(0.8, 0.09), crown=None, grid=(1.6, 3.2), shop=None):
    """Build a night-time tower with lit windows and optional signs."""
    p = Part("tower")
    w, d = width / 2, depth / 2
    p.slab(-w, w, -d, d, 0, height, lit_windows(wall, glow, strength, grid[0], grid[1], share), 0.05)
    if sign:
        p.box((width * sign_size[0], 0.4, height * sign_size[1]), (0, -d - 0.25, height * sign_at), light(*sign), 0.1)
    if crown:
        p.slab(-w - 0.1, w + 0.1, -d - 0.1, d + 0.1, height, height + 1.6, light(*crown), 0.05)
    if shop:
        p.slab(-w - 0.1, w + 0.1, -d - 0.3, -d + 0.1, 0.4, 4.4, light(*shop), 0.05)
    return p


def stone_wall(length, height, lean=18.0, block_size=(1.5, 0.75), colors=("#8d7c68", "#7a6b5a", "#9d8c75"), seed=0):
    """Build a leaning wall of rough blocks along x that faces -y."""
    rng = np.random.default_rng(seed)
    p = Part("stone wall")
    mats = [paint(c, 0.95, dirt=0.6, bump=0.8) for c in colors]
    rows = int(height / block_size[1])
    with p.at(rot=(-lean, 0, 0)):
        p.slab(-length / 2, length / 2, 0.25, 1.4, -1, height, paint("#3b332a", 0.95), 0.05)
        for r in range(rows):
            for x in np.arange(-length / 2 + (r % 2) * block_size[0] / 2, length / 2, block_size[0]):
                size = (block_size[0] * rng.uniform(0.82, 0.93), rng.uniform(0.5, 0.8), block_size[1] * rng.uniform(0.78, 0.9))
                p.box(size, (x, rng.uniform(-0.1, 0.1), (r + 0.5) * block_size[1]), mats[rng.integers(3)], 0.16, tuple(rng.uniform(-3, 3, 3)))
    return p
