"""A deep green wood around a railway line. Every shot of the greens film is set in one."""

from __future__ import annotations

import numpy as np

from ..geometry import Part, noise2, place, terrain
from ..materials import photo
from . import leaves, nature, rail

DEEP = ("#143a12", "#2f7420", "#76ac2c")
SUNNY = ("#3a7a18", "#74ae24", "#bcd83c")
TURF = ("#2c5f18", "#5c9626", "#a2c23c")


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Wood:
    """Keeps the line and the shape of the ground, so that plants can be set beside the track."""

    def __init__(self, line, banks=(0.8, 0.8), seed=0):
        self.line, self.banks, self.seed = line, banks, seed
        self.rng = np.random.default_rng(seed)

    def beside(self, s, side):
        """Return places at distances along the line and to its left."""
        at = self.line.point(np.asarray(s, float))
        turn = np.radians(self.line.heading(np.asarray(s, float)))
        return at[..., 0] - np.sin(turn) * side, at[..., 1] + np.cos(turn) * side

    def aside(self, x, y):
        """Return how far places are to the left of the line. Places to the right are negative."""
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        flat = np.stack([x.ravel(), y.ravel()], 1)
        points = self.line.points[:, :2]
        way = np.gradient(points, axis=0)
        way /= np.linalg.norm(way, axis=1)[:, None]
        out = np.empty(len(flat))
        for k in range(0, len(flat), 20000):
            part = flat[k : k + 20000]
            near = ((part[:, None] - points[None]) ** 2).sum(-1).argmin(1)
            d = part - points[near]
            out[k : k + 20000] = np.sign(way[near, 0] * d[:, 1] - way[near, 1] * d[:, 0]) * np.linalg.norm(d, axis=1)
        return out.reshape(x.shape)

    def height(self, x, y):
        """Return the height of the ground: level by the rails, with a mossy bank on both sides."""
        d = self.aside(x, y)
        far = np.abs(d)
        bank = np.where(d > 0, self.banks[0], self.banks[1])
        rough = noise2(np.asarray(x) / 2.2 + 30, np.asarray(y) / 2.2 + 30, 5)
        return 0.12 + bank * _smooth((far - 2.2) / 3.4) + rough * 0.3 * _smooth((far - 1.7) / 2)

    def strew(self, first, last, count, reach, bare=0.06, lean=1.0):
        """Return ground points along the line, thinning out away from it and leaving the rails free."""
        s = self.rng.uniform(first, last, count)
        d = self.rng.choice((-1, 1), count) * reach * self.rng.random(count) ** lean
        free = np.abs(np.abs(d) - 0.5335) > bare
        x, y = self.beside(s[free], d[free])
        return np.stack([x, y, self.height(x, y)], 1)


def grow(stage, line, first, last, close, half=2.45, top=6.2, banks=(0.8, 0.8), clear=(1.85, 4.7), light=None, density=1.0, seed=0, crowns=True, bounds=None):
    """Fill the surroundings of a line with moss, weeds, branches, trunks and trees. Return the wood.

    first and last are distances along the line, and close is the stretch in which small plants grow.
    light(s, theta) thins the leaves where the sun should come in, as in leaves.tunnel. crowns can name
    the sides that get tall trees close by, 1 for the left. The other side then gets them further out.
    """
    wood = Wood(line, banks, seed)
    rng = wood.rng
    p = line.points
    x0, y0, x1, y1 = bounds or (p[:, 0].min() - 8, p[:, 1].min() - 16, p[:, 0].max() + 8, p[:, 1].max() + 16)
    soil = photo("brown_mud_leaves_01", 2.4, tint="#34501c", tint_amount=0.8, brightness=0.75, stain=0.3, bump=1.2, rough=0.95)
    terrain("ground", x0, x1, y0, y1, 0.5, wood.height, soil)
    rail.track(line, density=0, bed=False, rail="#7a5a48").object()

    a, b = close
    nature.grass(wood.strew(a, b, int((b - a) * 2600 * density), 5.0, lean=1.2), 0.11, 0.011, TURF, seed + 1, 0.55, 3, 0.05)
    weed = [leaves.sprig(k, leaves.leaf(("#24581a", "#549028", "#9cc63c")), 0.24, 0.075) for k in range(6)]
    for x, y, z in wood.strew(a, b, int((b - a) * 60 * density), 5.0, 0.16, 0.9):
        big = 0.55 if abs(float(wood.aside(x, y))) < 1.4 else 1.5
        stage.sway(place(weed[rng.integers(6)], (x, y, z - 0.02), rng.uniform(0, 360), rng.uniform(0.6, 1.3) * big), 3.0)

    deep, sunny = leaves.leaf(DEEP, turned=0.0), leaves.leaf(SUNNY, turned=0.0, glow=0.55)
    dark = [leaves.bough(k, deep, 1.25, 0.1) for k in range(8)] + [leaves.bough(20 + k, deep, 1.3, 0.125, 0.5, 11) for k in range(4)]
    bright = [leaves.bough(40 + k, sunny, 1.2, 0.092) for k in range(8)]
    leaves.tunnel(stage, dark, line, first, last, 3.2 * density, half, top, keep=light, clear=clear, seed=seed + 1, wind=2.0, rough=0.7, size=(0.9, 1.5))
    leaves.tunnel(stage, bright, line, first, last, 2.0 * density, half, top, layers=((1.0, 1.0), (1.8, 0.5)), keep=light, clear=clear, seed=seed + 3, wind=2.6, rough=0.6, size=(0.8, 1.4))

    bark = photo("weathered_planks", 1.2, tint="#3f4a2a", tint_amount=0.75, brightness=0.6, rough=0.95)
    trunks = Part("trunks")
    for s in np.arange(first, last, 2.3):
        for side in (-1, 1):
            if rng.random() < 0.35:
                continue
            d = side * (half + rng.uniform(1.1, 3.6))
            x, y = (float(v) for v in wood.beside(s + rng.uniform(-1, 1), d))
            z, thick, lean = float(wood.height(x, y)) - 0.2, rng.uniform(0.07, 0.19), rng.normal(0, 0.35, 2)
            trunks.tube([(x, y, z), (x + lean[0] * 0.3, y + lean[1] * 0.3, z + 2.5), (x + lean[0], y + lean[1], z + 5.5), (x + lean[0] * 1.8, y + lean[1] * 1.8, z + 10)], [thick * 1.3, thick, thick * 0.85, thick * 0.5], bark, 10)
    trunks.object()
    hedge = [nature.bush(k, 5.0, ("#14380f", "#2c661a", "#62982a"), 2600, 0.24) for k in range(4)]
    for s in np.arange(first, last + 10, 2.4):
        for side in (-1, 1):
            x, y = (float(v) for v in wood.beside(s, side * rng.uniform(7.4, 9.0)))
            if abs(float(wood.aside(x, y))) > 6.4:
                place(hedge[rng.integers(4)], (x, y, float(wood.height(x, y)) - 0.4), rng.uniform(0, 360), rng.uniform(0.85, 1.2))
    if crowns:
        trees = [nature.tree(k, 11, 8, ("#17400f", "#3a7a1c", "#86b52e"), 9000, 0.24) for k in range(4)]
        for s in np.arange(first, last + 12, 4.2):
            for side in (-1, 1):
                near = crowns is True or side in crowns
                for row in (6.6, 11.5) if near else (15.0, 19.0, 23.0):
                    x, y = (float(v) for v in wood.beside(s + rng.uniform(-1.5, 1.5), side * (row + rng.uniform(0, 2.2))))
                    if abs(float(wood.aside(x, y))) > 5.5:
                        place(trees[rng.integers(4)], (x, y, float(wood.height(x, y)) - 0.3), rng.uniform(0, 360), rng.uniform(0.85, 1.3))
    return wood
