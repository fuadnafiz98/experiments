"""An ivory railcar rolls away through a tunnel of leaves."""

import numpy as np

from ..geometry import Part, Path, place
from ..kit import journey, leaves, nature, rail
from ..materials import photo
from ..stage import Finish, Lens

GREENS = ("#123616", "#2f6e20", "#76a82a")
SUNNY = ("#2c5a16", "#6f9a22", "#b8c238")
SPEED = 3.0
START = 47.0


def build(stage, coming=False):
    """Fill the stage. coming turns the train round, so that it rolls towards the lens with its lights on."""
    stage.whole = True
    stage.breeze = 0.6
    stage.lens = Lens(eye=(0, 0, 2.35), target=(100, 0, 1.55), focus=(START + 4, 0, 1.8), field=18.4, aperture=0.04, ring=0.25)
    stage.sky("#b9d2e6", "#e6efe6", 1.15)
    stage.sun(205, 52, 9.0, "#fff0c8", 1.2)
    stage.finish = Finish(exposure=0.98, contrast=1.24, saturation=1.16, vignette=0.34, clarity=0.22, sharpen=0.35, bloom=0.06, warmth=0.01, grain=0.006, roll=0.4)
    stage.air = {"color": "#9fc4a6", "strength": 0.35, "start": 45.0, "reach": 420.0}

    line = Path([(-5, 0, 0), (170, 0, 0)], smooth=False)
    soil = photo("brown_mud_leaves_01", 2.4, tint="#3b3a22", tint_amount=0.5, brightness=0.7, stain=0.4, bump=1.2, rough=0.95)
    Part("ground").slab(-10, 220, -40, 40, -0.6, 0.12, soil, 0).object()
    rail.track(line, density=0, bed=False, rail="#7a5a48").object()

    rng = np.random.default_rng(2)
    turf = ("#2f5a1a", "#5f8c26", "#9aae3c")
    for x0, x1, count, height, width in ((9, 32, 42000, 0.075, 0.007), (32, 105, 70000, 0.1, 0.012)):
        q = nature.spread(x0, x1, -2.6, 2.6, count, int(x0), keep=lambda x, y: np.where(np.abs(np.abs(y) - 0.5335) < 0.055, 0, np.where(np.abs(y) < 1.0, 0.9, 0.5)))
        q[:, 2] = 0.12
        nature.grass(q, height, width, turf, int(x0), 0.5, 3, 0.05)
    weed = [leaves.sprig(k, leaves.leaf(("#1f4a18", "#4a7c24", "#8fab3a")), 0.16, 0.06) for k in range(5)]
    for x, y, _ in nature.spread(9, 100, -2.4, 2.4, 2600, 8, keep=lambda x, y: np.where(np.abs(np.abs(y) - 0.5335) < 0.14, 0, np.clip(np.abs(y) * 0.8, 0.25, 1))):
        place(weed[rng.integers(5)], (x, y, 0.1), rng.uniform(0, 360), rng.uniform(0.6, 1.5))
    litter = leaves.leaf(("#6b5a24", "#a88a30", "#c7b04a"), turned=0.2)
    v, tips, middle = leaves.blades(np.zeros((1, 3)), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]), np.array([0.075]), np.array([0.036]))
    fallen = leaves._finish("fallen", Part("fallen"), (v, tips, middle), litter)
    for x, y, _ in nature.spread(10, 60, -2.0, 2.0, 1500, 12):
        place(fallen, (x, y, 0.2 + 0.05 * rng.random()), 0, rng.uniform(0.7, 1.3), rot=(rng.normal(0, 25), rng.normal(0, 25), rng.uniform(0, 360)))

    deep, sunny = leaves.leaf(GREENS), leaves.leaf(SUNNY, turned=0.05, glow=0.55)
    dark = [leaves.bough(k, deep, 1.25, 0.095) for k in range(9)] + [leaves.bough(20 + k, deep, 1.1, 0.07, 0.36, 15) for k in range(4)]
    bright = [leaves.bough(40 + k, sunny, 1.15, 0.085) for k in range(7)]

    def opening(s, theta):
        """Thin the roof where the sun should reach the train."""
        gap = 0.5 * np.exp(-(((s - 40) / 6) ** 2)) + np.exp(-(((s - 74) / 12) ** 2)) + 0.6 * np.exp(-(((s - 27) / 3) ** 2))
        return 1 - np.clip(gap, 0, 1) * np.clip((np.sin(theta) - 0.55) / 0.3, 0, 1) * 0.93

    free = (1.72, 4.55)
    leaves.tunnel(stage, dark, line, 8, 50, 5.2, 2.05, 4.7, keep=opening, clear=free, seed=1, wind=2.2)
    leaves.tunnel(stage, dark, line, 50, 125, 4.2, 2.35, 5.5, keep=opening, clear=free, seed=2, size=(0.9, 1.5), wind=1.8, rough=0.35)
    leaves.tunnel(stage, bright, line, 44, 100, 3.6, 2.3, 5.3, layers=((1.0, 1.0),), keep=opening, clear=free, seed=3, wind=2.4, rough=0.3)
    leaves.tunnel(stage, bright, line, 10, 50, 1.1, 2.0, 4.8, layers=((1.05, 1.0),), clear=free, seed=4, wind=2.6)
    wood = photo("weathered_planks", 1.2, tint="#3a3126", tint_amount=0.8, brightness=0.6, rough=0.95)
    limbs = Part("limbs")
    for x in np.arange(11, 120, 3.1):
        side = 1 if rng.random() < 0.5 else -1
        lean = rng.uniform(-1.5, 1.5)
        y = 3.6 + rng.uniform(0, 1.2)
        limbs.tube([(x, side * y, 0), (x + lean * 0.4, side * (y + 0.1), 2.6), (x + lean, side * (y - 0.9), 5.0), (x + lean * 1.6, side * 0.8, 6.4)], [0.13, 0.1, 0.07, 0.03], wood, 9)
    limbs.object()
    hedge = [nature.bush(k, 5.5, ("#0c2410", "#1c4418", "#356422"), 2600, 0.3) for k in range(4)]
    for x in np.arange(6, 135, 2.6):
        for side in (-1, 1):
            place(hedge[rng.integers(4)], (x, side * rng.uniform(6.2, 7.2), 0), rng.uniform(0, 360), rng.uniform(0.9, 1.25))
    for x in np.arange(128, 150, 3.0):
        for y in np.arange(-5, 6, 2.5):
            place(hedge[rng.integers(4)], (x, y, rng.uniform(0, 3)), rng.uniform(0, 360), 1.2)

    leaves.skylight((START - 9, 0, 4.4), (START + 8, 0, 1.5), (1.8, 6.0), 230)
    leaves.skylight((START + 29, 0, 5.7), (START + 14, 0, 2.5), (2.4, 5.0), 420)

    if coming:
        cars, _ = journey.railcar("head", 2.6)
        back = Path([(170, 0, 0), (-5, 0, 0)], smooth=False)
        journey.drive(stage, cars, back, journey.slow(170 - START - 11.0, SPEED * 0.85), beams=7.0)
    else:
        cars, length = journey.railcar("tail")
        journey.drive(stage, cars, line, journey.slow(START + length - 1.75, SPEED))
    leaves.falling(stage, leaves.leaf(("#8a9a2c", "#b7b43a", "#d9c34a"), turned=0.2, glow=0.6), (18, 38 if coming else 46, -1.7, 1.7, 0.2, 5.2), 16, 5)
