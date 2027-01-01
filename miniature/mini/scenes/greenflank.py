"""Outside the railcar, looking forward along its side while the wood rushes by."""

import math

import numpy as np

from ..geometry import Path
from ..kit import greenwood, journey, leaves
from ..stage import Finish, Lens

SPEED = 5.0


def build(stage):
    """Fill the stage."""
    stage.whole = True
    stage.breeze = 0.6
    stage.sharp = (0.0, 0.12, 0.86, 0.72)
    stage.lens = Lens(eye=(-20.0, -2.75, 2.9), target=(0, -2.0, 2.75), focus=(-9.0, -1.5, 2.4), field=50.0, aperture=0.012)
    stage.sky("#cfe2cf", "#eef4e2", 1.8)
    stage.sun(-62, 58, 13.0, "#fff0c4", 0.7)
    stage.finish = Finish(exposure=1.05, contrast=1.24, saturation=1.12, vignette=0.28, clarity=0.22, sharpen=0.38, bloom=0.07, grain=0.006, roll=0.5)
    line = Path([(0, 0, 0), (40, 0, 0), (60, -1.2, 0), (80, -5.5, 0), (100, -13.0, 0), (118, -23.0, 0), (134, -35.0, 0), (148, -49.0, 0), (160, -64.0, 0)])

    def light(s, theta):
        """Open the roof and the right side in patches, so that sunlight slides along the train."""
        patch = np.clip(np.sin(s * 0.5) * 0.7 + 0.45, 0, 1)
        return 1 - np.clip((1.9 - theta) / 0.5, 0, 1) * np.clip((theta - 0.45) / 0.3, 0, 1) * (0.45 + 0.5 * patch)

    greenwood.grow(stage, line, 6, line.length - 2, (14, 130), half=4.0, top=7.0, banks=(1.0, 1.0), clear=(3.4, 4.8), light=light, seed=31)
    cars, _ = journey.railcar("head", 2.4)
    front = journey.slow(52.0, SPEED)
    journey.drive(stage, cars, line, front)

    def beside(t):
        middle, heading = line.pose(front(t) - 10.4 - 21.35, 14.0)
        a = math.radians(heading)
        nose = middle + np.array([math.cos(a), math.sin(a), 0]) * (10.4 + 21.35 - 10.0)
        return (nose[0], nose[1], 0.0), heading

    stage.travel = beside
    leaves.falling(stage, leaves.leaf(("#5c9a24", "#8fc036", "#c6de50"), turned=0.0, glow=0.5), (60, 100, -26, -4, 0.5, 5.0), 60, 9)
