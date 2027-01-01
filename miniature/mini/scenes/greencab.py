"""Behind the driver of the railcar, as it rolls through a deep green wood."""

import math

import numpy as np

from ..geometry import Path, place
from ..kit import cabin, greenwood
from ..stage import Finish, Lens

SPEED = 7.5
START = 14.0


def ride(line, start=START, speed=SPEED):
    """Return where the cabin is and which way it points."""

    def at(t):
        middle, heading = line.pose(start + speed * t - 6.0, 14.0)
        a = math.radians(heading)
        nose = middle + np.array([math.cos(a), math.sin(a), 0]) * 8.4
        return (nose[0], nose[1], cabin.FLOOR), heading

    return at


def board(stage, line, start=START, speed=SPEED, **options):
    """Put the cabin on the line and fix the lens inside it."""
    at = ride(line, start, speed)
    room, driver = cabin.build(**options)
    inside = [place(mesh) for mesh in room]
    for obj in inside:
        stage.move(obj, lambda t: (at(t)[0], (0.0, 0.0, at(t)[1])))
    strap = cabin.strap()
    for k, (x, y, z) in enumerate(cabin.STRAPS):

        def swing(t, x=x, y=y, z=z, k=k):
            (px, py, pz), heading = at(t)
            a = math.radians(heading)
            lean = 2.6 * math.sin(2.3 * t + 0.35 * k) + 1.2 * math.sin(3.7 * t + k)
            return (px + x * math.cos(a) - y * math.sin(a), py + x * math.sin(a) + y * math.cos(a), pz + z), (lean, 1.5 * math.sin(1.9 * t + 0.5 * k), heading)

        inside.append(place(strap))
        stage.move(inside[-1], swing)
    if driver:
        inside.append(place(driver))
        stage.move(inside[-1], lambda t: (at(t)[0], (0.22 * math.sin(1.1 * t), 0.18 * math.sin(0.8 * t + 1), at(t)[1])))
    stage.travel = at
    stage.calm(inside)


def build(stage):
    """Fill the stage."""
    stage.whole = True
    stage.breeze = 0.6
    stage.lens = Lens(eye=(-2.5, -0.1, 1.52), target=(0, 0.0, 1.42), focus=(1.4, 0, 1.4), field=69.0, aperture=0.004)
    stage.sky("#a4cbe8", "#e8f2e4", 2.6)
    stage.sun(118, 56, 25.0, "#fff0c4", 0.7)
    stage.finish = Finish(exposure=1.1, contrast=1.16, saturation=1.1, vignette=0.28, clarity=0.2, sharpen=0.35, bloom=0.1, grain=0.007, roll=0.6)
    line = Path([(0, 0, 0), (25, 0, 0), (45, 0.8, 0), (65, 4.0, 0), (85, 8.0, 0), (105, 9.5, 0), (125, 7.5, 0), (145, 3.0, 0), (165, 0, 0), (190, 0, 0)])

    def light(s, theta):
        """Open the roof in patches, so that sunlight sweeps through the train."""
        patch = np.clip(np.sin(s * 0.42) * 0.7 + 0.4, 0, 1)
        return 1 - np.clip((np.sin(theta) - 0.5) / 0.3, 0, 1) * (0.3 + 0.6 * patch)

    greenwood.grow(stage, line, 2, 186, (18, 130), half=2.7, top=6.6, banks=(1.2, 0.8), clear=(1.95, 4.7), light=light, density=0.8, seed=11)
    board(stage, line)
