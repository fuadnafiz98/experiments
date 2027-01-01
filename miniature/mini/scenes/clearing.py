"""The lens follows the ivory railcar out of the leaves, and Mount Fuji opens up ahead.

The last moments overlap the first ones of plumcurve. Both see the same mountain from the same place,
so only the foreground changes while one shot melts into the other.
"""

import numpy as np

from ..geometry import Path, noise2, place, terrain
from ..kit import blossom, journey, leaves, nature, rail
from ..materials import foliage, photo
from . import plumcurve
from .leaftunnel import GREENS, SUNNY

BEGIN = -5.21
STILL = 0.75
MEET = 0.4
DEEP = 28.0
MOUTH = 5.0
BASE = 0.42
MOSS = 0.92


def _ease(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def build(stage):
    """Fill the stage."""
    stage.breeze = 0.6
    stage.whole = True
    trees = plumcurve.view(stage)

    def travel(t):
        left = np.clip((STILL - t) / (STILL - BEGIN), 0, 1.1)
        return 0.0, -DEEP * float(left**1.5), 0.0

    stage.travel = travel
    open_air = stage.finish.exposure

    def adapt(t):
        """Let the picture get used to the daylight outside, as an eye does."""
        inside = 1 - _ease((t - BEGIN - 0.6) / 3.6)
        stage.finish.exposure = open_air + 0.62 * float(inside)

    stage.ticks.append(adapt)

    def rise(t):
        """Begin level, as grove ends, and look up as the mountain appears."""
        stage.scene.camera.data.shift_y = -0.078 * float(1 - _ease((t - BEGIN) / 4.2))

    stage.ticks.append(rise)

    line = Path([(0, -80, 0.8), (0, -40, 0.8), (0, 0, 0.8), (0, 22, 0.8), (-1.2, 31, 0.8), (-4.6, 42, 0.8), (-11.5, 57, 0.8), (-21, 73, 0.8), (-34, 90, 0.8), (-52, 108, 0.8), (-74, 124, 0.8)])

    def middle(y):
        return np.interp(y, line.points[:, 1], line.points[:, 0])

    def lay(x, y):
        away = np.abs(x - middle(y))
        fall = np.clip((away - 2.4) / 3.0, 0, 1) * np.clip((y - MOUTH) / 8, 0, 1)
        ground = MOSS + (BASE - MOSS) * _ease((y - MOUTH + 1) / 5)
        return ground - 0.7 * fall * fall * (3 - 2 * fall) + 0.16 * noise2(x / 5 + 40, y / 5 + 40, 6) * np.clip(away - 2.3, 0, 1)

    def free(x, y):
        return (np.abs(x - middle(y)) > 1.5) * 1.0

    soil = photo("withered_grass", 2.6, tint="#5c6a30", tint_amount=0.65, brightness=0.85, rough=0.95)
    terrain("ground", -48, 45, -60, 130, 0.4, lay, soil)
    edge = 80 + MOUTH + 1.5
    rail.track(line, reach=(35, edge), density=0, bed=False, rail="#7a5a48").object()
    rail.track(line, reach=(edge, line.length), density=260, seed=4).object()
    rng = np.random.default_rng(6)

    def mossy(x, y):
        return np.where(np.abs(np.abs(x) - 0.5335) < 0.055, 0, np.where(np.abs(x) < 1.0, 0.9, 0.6)) * (1 - _ease((y - MOUTH + 1) / 3.5))

    nature.grass(nature.spread(-2.8, 2.8, -24, 10, 120000, 31, lay, mossy), 0.09, 0.009, ("#2f5a1a", "#5f8c26", "#9aae3c"), 31, 0.5, 3, 0.05)
    def fringe(x, y):
        ragged = _ease((y - MOUTH - 1.3) / 5.5) + 0.55 * noise2(x / 0.5 + 9, y / 0.8, 12)
        return np.where(np.abs(np.abs(x) - 0.5335) < 0.06, 0, np.clip(1 - 1.5 * ragged, 0, 1))

    def crest(x, y):
        return np.maximum(lay(x, y), MOSS - 0.05 - 0.55 * np.clip(np.abs(x) - 1.6, 0, 1))

    nature.grass(nature.spread(-2.9, 2.9, MOUTH - 0.8, MOUTH + 7, 60000, 36, crest, fringe), 0.17, 0.01, ("#3f6a22", "#6c9632", "#a3b552"), 36, 0.6, 2, 0.05)
    tufts = [nature.reeds(k, 0.4, ("#4a6e22", "#7c9c38", "#b8bc62"), 130) for k in range(4)]
    for k in range(70):
        x, y = rng.choice((-1, 1)) * rng.uniform(0.75, 3.0), MOUTH + 0.8 + 3.6 * rng.random() ** 1.8
        stage.sway(place(tufts[k % 4], (x, y, float(crest(np.array(x), np.array(y))) - 0.03), rng.uniform(0, 360), rng.uniform(0.6, 1.2)), 3.0)
    weed = [leaves.sprig(k, leaves.leaf(("#1f4a18", "#4a7c24", "#8fab3a")), 0.16, 0.06) for k in range(5)]
    for at in nature.spread(-2.4, 2.4, -24, -5, 1000, 35, lay, lambda x, y: np.where(np.abs(np.abs(x) - 0.5335) < 0.14, 0, np.clip(np.abs(x) * 0.8, 0.25, 1))):
        place(weed[int(at[1] * 7) % 5], tuple(at), at[0] * 400, 0.6 + 0.8 * abs(np.sin(at[1] * 9)))
    nature.grass(nature.spread(-12, 12, 6, 60, 170000, 32, lay, free), 0.2, 0.013, ("#3f6a22", "#6c9632", "#a3b552"), 32, 0.5)
    nature.grass(nature.spread(-22, 22, 45, 112, 90000, 33, lay, free), 0.28, 0.03, ("#55702c", "#86984a", "#b8b066"), 33, 0.5)

    gold = [blossom.rape(k) for k in range(8)]
    beds = nature.spread(-9, 9, 8, 62, 6500, 34, lay, lambda x, y: np.clip((np.abs(x - middle(y)) - 1.9) / 0.8, 0, 1) * np.clip(0.75 + noise2(x / 4, y / 7, 9), 0.1, 1))
    for at in beds:
        stage.sway(place(gold[rng.integers(8)], tuple(at), rng.uniform(0, 360), rng.uniform(0.7, 1.2)), 4.0)
    white = [blossom.plum(k, 6.4) for k in range(3)]
    red = [blossom.plum(10 + k, 6.8, ("#c22a5a", "#f07aa0", "#dd4a7c"), 12000) for k in range(2)]
    for mesh, x, y, size in ((white[0], 6.6, 27, 0.95), (red[0], 7.2, 36, 1.05), (white[2], 5.8, 46, 1.0), (red[1], 8.4, 55, 1.1), (white[1], 5.0, 63, 1.05), (red[0], 2.6, 76, 1.05), (white[0], -2.0, 90, 1.1), (white[1], -7.6, 33, 0.9), (red[1], -11.0, 45, 0.95), (white[2], -16.0, 58, 1.0)):
        stage.sway(place(mesh, (x, y, float(lay(np.array(x), np.array(y))) - 0.05), rng.uniform(0, 360), size), 0.5)
    nature.scatter(trees, nature.spread(-46, -18, 62, 112, 22, 8, lay), (0.45, 0.7), 8)
    nature.scatter(trees, nature.spread(9, 30, 82, 118, 16, 9, lay), (0.45, 0.65), 9)

    deep, sunny = leaves.leaf(GREENS), leaves.leaf(SUNNY, turned=0.05, glow=0.55)
    dark = [leaves.bough(k, deep, 1.15, 0.085) for k in range(9)] + [leaves.bough(20 + k, deep, 1.0, 0.07, 0.36, 15) for k in range(4)]
    bright = [leaves.bough(40 + k, sunny, 1.1, 0.08) for k in range(7)]

    def opening(s, theta):
        """Thin the roof where the sun should reach the track."""
        y = s - 80
        gap = 0.7 * np.exp(-(((y + 13) / 3) ** 2)) + 0.8 * np.exp(-(((y + 3) / 2.5) ** 2))
        return 1 - np.clip(gap, 0, 1) * np.clip((np.sin(theta) - 0.5) / 0.3, 0, 1) * 0.9

    room = (1.75, 4.6 + MOSS)
    leaves.tunnel(stage, dark, line, 40, 80 + MOUTH, 5.0, 2.05, 5.0, keep=opening, clear=room, seed=1, wind=2.2, ground=BASE)
    leaves.tunnel(stage, bright, line, 44, 80 + MOUTH + 0.6, 2.4, 2.02, 4.95, layers=((1.0, 1.0),), keep=opening, clear=room, seed=3, wind=2.6, ground=BASE)
    hedge = [nature.bush(k, 5.5, ("#0c2410", "#1c4418", "#356422"), 2600, 0.3) for k in range(4)]
    for y in np.arange(-44, MOUTH - 1, 2.6):
        for side in (-1, 1):
            place(hedge[rng.integers(4)], (side * rng.uniform(6.4, 7.4), y, 0), rng.uniform(0, 360), rng.uniform(0.9, 1.25))
    leaves.skylight((0, -16, 5.3), (0, -8, 1.0), (2.0, 7.0), 260)
    leaves.skylight((0, -25, 5.3), (0, -16, 1.0), (2.0, 7.0), 260)
    leaves.skylight((0, -6, 5.3), (0, 2, 1.0), (2.0, 5.0), 260)

    cars, length = journey.railcar("tail", 2.0)
    met = plumcurve.LINE.point(np.array([plumcurve.nose(MEET)]))[0]
    goal = float(np.interp(met[1], line.points[:, 1], np.r_[0, np.cumsum(np.linalg.norm(np.diff(line.points, axis=0), axis=1))]))
    first, begin, long = 79.6, 4.6, MEET - BEGIN
    gain = 2 * (goal - first - begin * long) / long**2

    def front(t):
        """Pull away so that the tail reaches the place where the nose is in the next shot."""
        u = t - BEGIN
        return first + length + begin * u + gain * u * u / 2

    journey.drive(stage, cars, line, front)
    leaves.falling(stage, leaves.leaf(("#8a9a2c", "#b7b43a", "#d9c34a"), turned=0.2, glow=0.6), (-1.7, 1.7, -14, 4, 0.6, 5.4), 14, 5)
    petal = foliage(("#f3dfe2", "#fbf2f0", "#ffffff"), 0.5, 0.8)
    leaves.falling(stage, petal, (-5, 6, 14, 36, 0.5, 7.0), 30, 6, 0.035, 0.5)
