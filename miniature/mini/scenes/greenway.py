"""A teal train comes out of a sunlit thicket."""

import math

import numpy as np

from .. import rolling
from ..geometry import Part, Path, place
from ..kit import leaves, nature, rail
from ..materials import paint, photo
from ..stage import Finish, Lens

GREENS = ("#12380f", "#357a1c", "#86b82a")
SUNNY = ("#3f7d16", "#7fb322", "#c6dc3c")
SPEED = 3.4
START = 62.0


def build(stage):
    """Fill the stage."""
    stage.whole = True
    stage.breeze = 0.6
    stage.lens = Lens(eye=(0, 0, 2.5), target=(100, 0.0, 3.4), focus=(47, 0, 2.2), field=13.6, aperture=0.035, ring=0.25)
    stage.sky("#8fbbe6", "#e4efe8", 0.95)
    stage.sun(128, 57, 11.0, "#fff0c4", 0.6)
    stage.finish = Finish(exposure=0.45, contrast=1.3, saturation=1.08, vignette=0.24, clarity=0.3, sharpen=0.4, bloom=0.06, grain=0.006, roll=0.5)
    stage.air = {"color": "#b5d8a8", "strength": 0.4, "start": 60.0, "reach": 500.0}

    line = Path([(12, -0.55, 0), (20, -0.35, 0), (30, 0.0, 0), (46, 0.55, 0), (60, 0.85, 0), (78, 1.0, 0), (100, 1.0, 0), (150, 1.0, 0)])
    soil = photo("brown_mud_leaves_01", 2.4, tint="#4a4526", tint_amount=0.5, brightness=0.75, stain=0.4, bump=1.2, rough=0.95)
    Part("ground").slab(-10, 220, -40, 40, -0.6, 0.12, soil, 0).object()
    rail.track(line, density=0, bed=False, rail="#7a5a48").object()

    rng = np.random.default_rng(6)

    def gap(x, y):
        """Return how far a place is from the middle of the track."""
        return y - np.interp(x, line.points[:, 0], line.points[:, 1])

    q = nature.spread(15, 75, -4.5, 4.5, 90000, 3, keep=lambda x, y: np.where(np.abs(np.abs(gap(x, y)) - 0.5335) < 0.06, 0, 0.8))
    q[:, 2] = 0.12
    nature.grass(q, 0.13, 0.011, ("#3a6c1a", "#74a428", "#b4c844"), 3, 0.55, 3, 0.05)
    weed = [leaves.sprig(k, leaves.leaf(("#2c6018", "#62982a", "#a8c840")), 0.24, 0.075) for k in range(6)]
    for x, y, _ in nature.spread(15, 70, -3.6, 3.6, 4200, 8, keep=lambda x, y: np.where(np.abs(np.abs(gap(x, y)) - 0.5335) < 0.16, 0, np.clip(np.abs(gap(x, y)) * 0.6, 0.35, 1))):
        big = 0.7 if abs(gap(x, y)) < 1.4 else 1.7
        stage.sway(place(weed[rng.integers(6)], (x, y, 0.1), rng.uniform(0, 360), rng.uniform(0.6, 1.3) * big), 3.0)

    deep, sunny = leaves.leaf(GREENS, turned=0.01), leaves.leaf(SUNNY, turned=0.01, glow=0.55)
    dark = [leaves.bough(k, deep, 1.25, 0.105) for k in range(8)] + [leaves.bough(20 + k, deep, 1.3, 0.13, 0.5, 11) for k in range(4)]
    bright = [leaves.bough(40 + k, sunny, 1.2, 0.095) for k in range(8)]
    bamboo = [leaves.bough(60 + k, sunny, 1.3, 0.13, 0.17, 15, "#7c8a3a", 0.55) for k in range(5)]

    def light(s, theta):
        """Open the roof in patches so that the sun reaches the leaves and the train."""
        patch = np.clip(np.sin(s * 0.55) * 0.6 + 0.35, 0, 1)
        return 1 - np.clip((np.sin(theta) - 0.6) / 0.25, 0, 1) * (0.45 + 0.5 * patch)

    end = line.length
    leaves.tunnel(stage, dark, line, 6, 34, 4.4, 2.35, 6.4, keep=light, seed=1, wind=2.4, rough=0.6)
    leaves.tunnel(stage, dark, line, 34, 80, 4.2, 2.45, 6.6, keep=light, seed=2, size=(0.9, 1.5), wind=2.0)
    leaves.tunnel(stage, bright, line, 8, 80, 2.0, 2.45, 6.6, layers=((1.05, 1.0), (1.8, 0.5)), keep=light, seed=3, wind=2.8)
    leaves.tunnel(stage, bamboo, line, 10, 30, 1.6, 2.55, 3.0, layers=((1.0, 1.0),), seed=4, wind=3.4, keep=lambda s, theta: (theta > 1.9) * 1.0)
    leaves.tunnel(stage, [*dark, *bright], line, 80, min(130, end), 3.0, 2.2, 5.6, seed=5, size=(1.1, 1.8), wind=1.5)

    crown = [nature.tree(k, 11, 8, ("#17400f", "#3d7a1c", "#8ab52e"), 9000, 0.24) for k in range(4)]
    for x in np.arange(20, 120, 5.0):
        for side in (-1, 1):
            place(crown[rng.integers(4)], (x + rng.uniform(-1, 1), side * rng.uniform(7.0, 9.5), 0), rng.uniform(0, 360), rng.uniform(0.85, 1.25))
    for x in np.arange(96, 135, 6.0):
        for y in np.arange(-6, 9, 4.0):
            place(crown[rng.integers(4)], (x, y, rng.uniform(1.5, 4)), rng.uniform(0, 360), rng.uniform(1.0, 1.4))

    for k in range(46):
        x = rng.uniform(17, 27)
        spot = (x, rng.uniform(0.035, 0.085) * x, 2.5 + rng.uniform(0.105, 0.17) * x)
        stage.sway(place(bright[k % 8], spot, 0, rng.uniform(0.7, 1.1), rot=leaves.aim((rng.normal(0, 0.5), -1, rng.uniform(-0.9, -0.1)), rng.normal(0, 25))), 3.2)

    wire = Part("wire")
    copper = paint("#2b2a28", 0.6)
    wire.tube([(x, y, 5.12) for x, y, _ in line.points[::20]], 0.008, copper, 5)
    wire.object()

    cars = rolling.train("choshi_3000", interior={"light": 1.2})
    brake = 9.0

    leaves.skylight((41, 0.4, 4.9), (56, 0.8, 1.9), (2.4, 6.0), 900)
    leaves.skylight((34, 0.0, 3.4), (56, 0.8, 1.6), (2.0, 2.0), 500)

    def roll(offset, turned):
        def motion(t):
            gone = SPEED * (t - max(t, 0) ** 2 / (2 * brake))
            at, heading = line.pose(START - gone - offset, 12.0)
            return (at[0], at[1], 0.309), (0.14 * math.sin(2.3 * t + offset), 0.0, heading + (0 if turned else 180))

        return motion

    for offset, turned, body, extra in cars:
        for mesh in (body, extra):
            if mesh is not None:
                stage.move(place(mesh), roll(offset, turned))
    leaves.falling(stage, sunny, (24, 42, -1.8, 1.8, 0.3, 5.5), 14, 9)
