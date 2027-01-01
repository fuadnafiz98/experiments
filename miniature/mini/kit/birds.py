"""Birds with beating wings."""

import math
from functools import lru_cache

import numpy as np

from ..geometry import Part
from ..materials import paint
from ..shape import blend

BEATS = 12
KINDS = {
    "egret": {"span": 1.15, "long": 0.62, "body": "#f4f1e8", "wing": "#fbf9f2", "beak": "#e0a030", "legs": "#23211f", "rate": 2.6},
    "pigeon": {"span": 0.72, "long": 0.34, "body": "#8b929c", "wing": "#b4bac2", "beak": "#4a4642", "legs": None, "rate": 5.0},
}


def bird(kind="egret", beat=0.0):
    """Build a flying bird facing +x. beat runs from 0 to 1 through one wing beat."""
    look = KINDS[kind]
    long, half = look["long"], look["span"] / 2
    body, wing = paint(look["body"], 0.8, dirt=0.05), paint(look["wing"], 0.8, dirt=0.02)
    beak = paint(look["beak"], 0.5, dirt=0.0)
    p = Part("bird")
    limbs = [((-0.42 * long, 0, 0), (0.24 * long, 0, 0.01), 0.07 * long, 0.13 * long, body), ((0.24 * long, 0, 0.02), (0.44 * long, 0, 0.09 * long), 0.11 * long, 0.075 * long, body), ((0.48 * long, 0, 0.08 * long), (0.68 * long, 0, 0.05 * long), 0.035 * long, 0.018 * long, beak)]
    if look["legs"]:
        limbs.append(((-0.42 * long, 0, 0), (-0.86 * long, 0, -0.02), 0.022, 0.018, paint(look["legs"], 0.6, dirt=0.0)))
    blend(p, limbs, 0.016)
    lift = math.sin(2 * math.pi * beat)
    fold = math.sin(2 * math.pi * beat - 1.1)
    inner, outer = math.radians(8 + 34 * lift), math.radians(4 + 34 * lift + 26 * fold)
    for side in (-1, 1):
        rows, y, z = [], 0.05 * long, 0.05 * long
        for k in range(9):
            share = k / 8
            chord = long * (0.5 - 0.1 * share - 0.3 * share**3)
            front = long * (0.2 + 0.12 * math.sin(math.pi * share) - 0.16 * share**2)
            rows += [(front, side * y, z), (front - chord * 0.5, side * y, z + 0.015), (front - chord, side * y, z)]
            angle = inner if share < 0.45 else outer
            y, z = y + half / 8 * math.cos(angle), z + half / 8 * math.sin(angle)
        faces = [[3 * k + j, 3 * k + j + 1, 3 * k + j + 4, 3 * k + j + 3] for k in range(8) for j in range(2)]
        p.raw(np.array(rows), faces, wing, True)
    return p


@lru_cache
def beats(kind="egret"):
    """Return the meshes of one wing beat."""
    return [bird(kind, k / BEATS).mesh() for k in range(BEATS)]


def flock(stage, at, toward, count=6, speed=8.0, kind="egret", spread=4.0, size=1.0, seed=0):
    """Fly a loose flock. It is at the first position at time 0."""
    rng = np.random.default_rng(seed)
    at, toward = np.asarray(at, float), np.asarray(toward, float)
    way = (toward - at) / np.linalg.norm(toward - at)
    side = np.array([-way[1], way[0], 0.0])
    heading = math.degrees(math.atan2(way[1], way[0]))
    meshes, rate = beats(kind), KINDS[kind]["rate"]
    for k in range(count):
        row = (k + 1) // 2
        home = at - way * (row * spread * 0.5 + rng.uniform(-0.4, 0.4) * spread) + side * ((-1) ** k * row * spread * 0.45 + rng.uniform(-0.2, 0.2) * spread) + (0, 0, rng.uniform(-0.15, 0.15) * spread)
        phase, own, sway = rng.uniform(0, 1), rate * rng.uniform(0.9, 1.1), rng.uniform(0, 6)

        def motion(t, home=home, phase=phase, own=own, sway=sway):
            bob = -0.05 * size * math.sin(2 * math.pi * (own * t + phase))
            drift = 0.12 * spread * math.sin(0.9 * t + sway)
            return tuple(home + way * speed * t + side * drift + (0, 0, bob)), heading

        stage.act(motion, meshes, lambda t, phase=phase, own=own: own * t + phase, size)
