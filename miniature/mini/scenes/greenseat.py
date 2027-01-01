"""A window seat in the railcar, with the green wood streaming past outside."""

import numpy as np

from ..geometry import Path
from ..kit import greenwood, leaves
from ..stage import Finish, Lens
from . import greencab


def build(stage):
    """Fill the stage."""
    stage.whole = True
    stage.breeze = 0.6
    stage.lens = Lens(eye=(-4.95, -0.12, 1.32), target=(-3.75, 1.32, 1.3), focus=(-3.9, 1.2, 1.3), field=60.0, aperture=0.005)
    stage.sky("#a4cbe8", "#e8f2e4", 2.6)
    stage.sun(70, 57, 27.0, "#fff0c4", 0.7)
    stage.finish = Finish(exposure=1.25, contrast=1.16, saturation=1.1, vignette=0.28, clarity=0.2, sharpen=0.35, bloom=0.1, grain=0.007, roll=0.6)
    line = Path([(0, 0, 0), (30, 0, 0), (60, -2.0, 0), (90, -7.0, 0), (120, -14.0, 0), (150, -20.0, 0)])

    def light(s, theta):
        """Leave the side where the sun stands open in patches, so that light plays over the seats."""
        patch = np.clip(np.sin(s * 0.6) * 0.8 + 0.35, 0, 1)
        return 1 - np.clip((theta - 1.0) / 0.4, 0, 1) * np.clip((2.15 - theta) / 0.2, 0, 1) * patch * 0.9

    greenwood.grow(stage, line, 2, 110, (12, 90), half=2.9, top=6.2, banks=(1.0, 0.8), clear=(1.95, 4.7), light=light, density=1.1, seed=21, crowns=(-1,))
    fresh = [leaves.bough(80 + k, leaves.leaf(greenwood.SUNNY, turned=0.0, glow=0.6), 1.3, 0.1) for k in range(7)]
    for depth, share in ((0.9, 5.0), (2.2, 6.0), (3.8, 7.0)):
        leaves.tunnel(stage, fresh, line, 4, 108, share, 2.9 + depth, 5.4 + depth * 0.4, layers=((0.0, 1.0),), keep=lambda s, theta: (theta > 2.25) * 1.0, clear=(1.95, 4.7), seed=60 + int(depth * 10), wind=2.4, rough=0.9, size=(0.9, 1.6))
    greencab.board(stage, line, start=24.0, speed=4.2, driver=False)
