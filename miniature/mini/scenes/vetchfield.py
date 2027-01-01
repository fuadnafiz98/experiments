"""The ivory railcar crosses in front of Mount Fuji behind a field of pink milk vetch."""

import numpy as np

from ..geometry import Part, Path, noise2, place, terrain
from ..kit import birds, blossom, fuji, journey, nature, rail, site
from ..materials import photo
from ..stage import Finish, Lens

FAR = 112.0
TOP = 3.9


def build(stage):
    """Fill the stage."""
    stage.breeze = 0.7
    stage.whole = True
    stage.lens = Lens(eye=(0, 0, 0.92), target=(0, 100, 5.55), focus=(0, 30, 2), field=23.0, aperture=0.0042)
    stage.sky("#1f60cc", "#9cc6f0", 1.05, "#dbe9f8", 0.12, 1.7, drift=0.028, stretch=3.0)
    stage.sun(206, 38, 5.2, "#fff0da", 0.55)
    stage.finish = Finish(exposure=0.3, warmth=0.02, contrast=1.18, saturation=1.24, vignette=0.2, clarity=0.2, sharpen=0.35, bloom=0.04, grain=0.005, roll=0.3)
    stage.air = {"color": "#7fa6d6", "strength": 0.62, "start": 300.0, "reach": 23000.0}

    peak = (350, 20000)
    fuji.mountain(stage, peak, 25, 2500)
    fuji.snow_banner(stage, fuji.summit(peak, 250))
    fuji.cloud_belt(stage, (-900, 12600, 1010), 7200, 560, seed=11, cover=1.6, strength=0.72, bright=(1.0, 0.985, 0.96), shade=(0.4, 0.5, 0.68), dense=0.7, speed=26.0)
    fuji.cloud_belt(stage, (-300, 13800, 860), 7600, 1300, seed=5, cover=2.4, strength=0.8, bright=(1.0, 0.985, 0.96), shade=(0.36, 0.46, 0.64), dense=0.96)

    def hills(x, y):
        return 60 + 150 * np.clip(noise2(x / 900 + 7, y / 900 + 7, 4), -0.2, 1) + 0.04 * (y - 2500) + 90 * np.clip(x / 700, 0, 1.4)

    terrain("hills", -1500, 1500, 1800, 4200, 14, hills, fuji.forest(("#1d3318", "#33502a", "#4f6838"), 6.0))
    trees = [nature.tree(k, 11, 9, ("#1f3d18", "#3f6526", "#7a9a3c"), 12000, 0.21) for k in range(4)]
    far = nature.scatter(trees, nature.spread(-60, 60, 170, 330, 150, 3), (0.5, 0.85), 3)
    for obj in far:
        stage.sway(obj, 0.9)

    meadow = photo("brown_mud_leaves_01", 2.6, tint="#5a6a2c", tint_amount=0.7, brightness=0.8, rough=0.95)
    Part("ground").slab(-200, 200, -5, 420, -0.5, 0.0, meadow, 0).object()
    line = Path([(90, FAR, TOP), (-90, FAR, TOP)], smooth=False)
    turf = photo("withered_grass", 3.0, tint="#5f8a2c", tint_amount=0.65, brightness=0.9, rough=0.95)
    Part("bank").prism([(-90, 1.0), (90, 1.0), (90, 1.001), (-90, 1.001)], FAR - 7, FAR + 7, turf).object()
    bank = Part("slope")
    for s, side in ((-1, FAR - 2.6), (1, FAR + 2.6)):
        a, b = side + s * 4.6, side
        bank.raw([(-90, a, 1.2), (90, a, 1.2), (90, b, TOP - 0.4), (-90, b, TOP - 0.4)], [[0, 1, 2, 3]], turf)
    bank.slab(-90, 90, FAR - 2.7, FAR + 2.7, 0.5, TOP - 0.38, turf, 0)
    bank.slab(-90, 90, FAR - 7.6, FAR - 7.15, -0.2, 1.45, photo("concrete_layers_02", 3.0, brightness=0.8, stain=0.7), 0.03)
    bank.object()
    q = nature.spread(-20, 20, FAR - 7.1, FAR - 2.6, 60000, 9)
    q[:, 2] = 1.2 + (q[:, 1] - (FAR - 7.2)) / 4.6 * (TOP - 1.6)
    nature.grass(q, 0.34, 0.035, ("#3f6a1c", "#76a030", "#a9bf4c"), 9, 0.5)
    rail.track(line, reach=(68, 112), density=160).object()
    rows = Path([(-22, FAR - 7.35, 1.45), (22, FAR - 7.35, 1.45)], smooth=False)
    site.fence(rows, 1.25, 1.8, 4, "#b9bfbd", 0.018).object()
    for x in (-14.5, 6.6, 27):
        site.pole(8.2, 1, "#9b9a92").object((x, FAR + 3.4, TOP - 0.5), 90)
    for y, z in ((-0.8, 0), (-0.35, 0), (0.35, 0), (0.8, 0)):
        site.wires([(x, FAR + 3.4 + 0.1, TOP + 7.35) for x in (-36, -14.5, 6.6, 27, 48)], 0.35 + abs(y) * 0.2, 0.012).object((y, 0, z))

    patches = [blossom.vetch(k) for k in range(7)]
    rng = np.random.default_rng(5)
    for y in np.arange(3.6, FAR - 11, 1.25):
        half = y * 0.128 + 1.8
        for x in np.arange(-half, half + 1, 1.25):
            at = (x + rng.uniform(-0.2, 0.2), y + rng.uniform(-0.2, 0.2), 0)
            obj = place(patches[rng.integers(7)], at, rng.integers(4) * 90 + rng.uniform(-8, 8), rng.uniform(0.92, 1.12))
            if y < 30:
                stage.sway(obj, 1.6)
    edge = nature.spread(-20, 20, FAR - 10.5, FAR - 7.7, 16000, 4)
    nature.grass(edge, 0.4, 0.03, ("#4a6e22", "#86a038", "#c0b860"), 4, 0.5)
    tall = [blossom.umbel(k) for k in range(8)]
    for k in range(46):
        y = 5.2 + 26 * rng.random() ** 1.4
        x = rng.uniform(-1, 1) * (y * 0.13 + 0.4)
        stage.sway(place(tall[k % 8], (x, y, 0), rng.uniform(0, 360), rng.uniform(0.55, 0.95)), 4.0)

    cars, _ = journey.railcar("head", 2.0)
    journey.drive(stage, cars, line, journey.slow(82.0, 7.0))
    birds.flock(stage, (7, 80, 9.6), (-60, 90, 12), 3, 5.5, "egret", 2.6, 1.0, 3)
