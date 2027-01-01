"""People who walk, stand and talk. Their shapes come from mini.kit.citizens."""

import math

import numpy as np

from .citizens import REST_SECONDS, rests, stride, strides


def linger(stage, at, heading=0.0, seed=0):
    """Let a person stand about, turning now and then."""
    rng = np.random.default_rng(seed + 300)
    wide, slow, late = rng.uniform(14, 34), rng.uniform(0.7, 1.2), rng.uniform(0, 6)

    def motion(t):
        return tuple(at), heading + wide * math.sin(slow * t + late)

    stage.act(motion, rests(seed), lambda t: t / (2 * REST_SECONDS) + late)


def pace(stage, at, heading=0.0, reach=2.4, speed=1.1, seed=0, height=None):
    """Let a person walk up and down, turning round at both ends."""
    rng = np.random.default_rng(seed + 400)
    at = np.asarray(at, float)
    way = np.array([math.cos(math.radians(heading)), math.sin(math.radians(heading)), 0.0])
    pause = 0.7
    leg = reach / speed + pause
    late = rng.uniform(0, 2 * leg)

    def state(t):
        number, inside = divmod(t + late, leg)
        gone = min(inside * speed, reach)
        turning = max(inside - reach / speed, 0.0) / pause
        turning = turning * turning * (3 - 2 * turning)
        back = int(number) % 2
        return number * reach + gone, (reach - gone if back else gone) - reach / 2, 180 * (back + turning)

    def motion(t):
        _, along, turned = state(t)
        q = at + way * along
        return (q[0], q[1], q[2] if height is None else float(height(q[0], q[1]))), heading + turned

    stage.act(motion, strides(seed), lambda t: state(t)[0] / stride(seed))


def gather(stage, spots, seed=0, turn=None, height=None):
    """Bring people to a place. Some walk up and down, the others stand and talk."""
    rng = np.random.default_rng(seed + 200)
    for k, at in enumerate(spots):
        heading = rng.uniform(0, 360) if turn is None else turn + rng.normal(0, 25)
        if k % 5 in (0, 2, 3):
            pace(stage, at, heading, rng.uniform(1.6, 3.0), rng.uniform(0.9, 1.4), seed + k, height)
        else:
            linger(stage, at, heading, seed + k)


def stroll(stage, at, toward, speed=1.3, seed=0, height=None):
    """Walk a person along a straight way. They are at the first position at time 0.

    height is a function from x and y to the height of sloping ground.
    """
    at, toward = np.asarray(at, float), np.asarray(toward, float)
    way = (toward - at) * (1, 1, 0)
    way /= np.linalg.norm(way)
    heading = heading_to((0, 0), way)

    def motion(t):
        q = at + way * speed * t
        return (q[0], q[1], q[2] if height is None else float(height(q[0], q[1]))), heading

    stage.act(motion, strides(seed), lambda t: speed * t / stride(seed) + seed * 0.37)


def heading_to(a, b):
    """Return the direction from one point to another in degrees."""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
