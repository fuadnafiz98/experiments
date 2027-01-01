"""The ivory railcar comes round a bend in a deep green wood, seen from beside the rails."""

import numpy as np

from ..geometry import Part, Path, place
from ..kit import greenwood, journey, leaves
from ..materials import photo
from ..stage import Finish, Lens


def build(stage, leaving=False):
    """Fill the stage. leaving mirrors the bend and lets the train roll away round it."""
    stage.whole = True
    stage.breeze = 0.6
    stage.sharp = (0.04, 0.3, 0.9, 0.73) if leaving else (0.1, 0.3, 0.96, 0.73)
    stage.lens = Lens(eye=(0, 0, 1.25), target=(100, 0.4 if leaving else -0.4, 7.0), focus=(35 if leaving else 31, 0, 2.0), field=24.0, aperture=0.05, ring=0.25)
    stage.sky("#a4cbe8", "#e8f2e4", 1.0)
    stage.sun(128, 54, 10.0, "#fff0c4", 0.7)
    stage.finish = Finish(exposure=0.62, contrast=1.26, saturation=1.12, vignette=0.3, clarity=0.24, sharpen=0.4, bloom=0.07, grain=0.006, roll=0.45)
    stage.air = {"color": "#b4d8a0", "strength": 0.4, "start": 45.0, "reach": 320.0}
    way = -1 if leaving else 1
    line = Path([(x, way * y, z) for x, y, z in ((-6, 2.6, 0), (0, 1.75, 0), (6, 0.7, 0), (14, -0.55, 0), (23, -1.05, 0), (32, -0.35, 0), (42, 2.4, 0), (52, 7.4, 0), (62, 14.6, 0), (71, 23.4, 0), (78, 33, 0), (84, 44, 0))])

    def light(s, theta):
        """Open the roof in patches, so that the sun reaches the train and the ground."""
        patch = np.clip(np.sin(s * 0.5 + 0.6) * 0.6 + 0.4, 0, 1)
        return 1 - np.clip((np.sin(theta) - 0.55) / 0.25, 0, 1) * (0.35 + 0.6 * patch)

    wood = greenwood.grow(stage, line, 15, line.length - 2, (8, 62), half=2.6, top=6.4, banks=(0.7, 1.5) if leaving else (1.5, 0.7), clear=(2.1, 4.8), light=light, seed=53 if leaving else 3)
    rng = np.random.default_rng(4)
    logs = photo("weathered_planks", 1.2, tint="#5a4a30", tint_amount=0.6, brightness=0.7, rough=0.95)
    wall = Part("logs")
    for s in np.arange(30, 40, 0.24):
        x, y = (float(v) for v in wood.beside(s, way * 2.35))
        wall.cylinder(0.1, rng.uniform(0.75, 0.95), (x, y, 0.42), logs, "z", 12, 0.095)
    wall.object()
    roots = Part("roots")
    for k in range(26):
        s, d = rng.uniform(26, 44), rng.uniform(2.6, 4.6)
        path = []
        for j in range(5):
            x, y = (float(v) for v in wood.beside(s + j * 0.35, way * (d - j * 0.22 + rng.normal(0, 0.08))))
            path.append((x, y, float(wood.height(x, y)) + 0.05))
        roots.tube(path, [0.06, 0.05, 0.04, 0.03, 0.015], logs, 8)
    roots.object()
    fallen = leaves.leaf(("#5c9a24", "#8fc036", "#c6de50"), turned=0.0, glow=0.5)
    v = leaves.blades(np.zeros((1, 3)), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]), np.array([0.085]), np.array([0.045]))
    loose = leaves._finish("fallen", Part("fallen"), v, fallen)
    for x, y, z in wood.strew(2, 50, 5200, 3.2, 0.0, 0.9):
        place(loose, (x, y, z + 0.06 + 0.05 * rng.random()), 0, rng.uniform(0.7, 1.4), rot=(rng.normal(0, 28), rng.normal(0, 28), rng.uniform(0, 360)))

    leaves.skylight((22, -0.6, 4.6), (32, 0.2, 1.8), (2.6, 4.0), 420)
    cars, length = journey.railcar("tail" if leaving else "head", 2.4)
    if leaving:
        journey.drive(stage, cars, line, journey.slow(33.0 + length, 2.5))
    else:
        back = Path(line.points[::-1], smooth=False)
        journey.drive(stage, cars, back, journey.slow(back.length - 52.0, 2.3), beams=6.0)
    leaves.falling(stage, fallen, (17, 31, -2.6, 2.0, 0.3, 5.0), 16, 9)
