"""Clothed figures in natural poses."""

import math

import numpy as np

from ..geometry import Part
from ..materials import paint
from ..shape import blend

COATS = ("#23283a", "#4a4e57", "#6b3a30", "#b9ab92", "#39463b", "#17181c", "#7d8794", "#8a2f2a", "#d5d0c4", "#31527a")
TROUSERS = ("#1b1d24", "#2b3347", "#4b4438", "#15161a", "#6d675c")
SKIN = ("#d8a888", "#c48f6d", "#a5714f", "#e2b798")
HAIR = ("#15110f", "#2a1c14", "#4a3527", "#6d6a66")


def person(seed=0, pose=None, coat=None, bag=None, helmet=None, vest=None):
    """Build a figure 1.7 m tall facing +x. pose is stand, walk, wait or sit."""
    rng = np.random.default_rng(seed + 100)
    pose = pose or ("stand", "walk", "wait", "walk")[rng.integers(4)]
    cloth = paint(coat or COATS[rng.integers(len(COATS))], 0.92, dirt=0.15)
    legs = paint(TROUSERS[rng.integers(len(TROUSERS))], 0.92, dirt=0.15)
    skin = paint(SKIN[rng.integers(4)], 0.6, dirt=0.0)
    hair = paint(HAIR[rng.integers(4)], 0.7, dirt=0.0)
    shoe = paint(("#131313", "#d8d5cc", "#3a2a20")[rng.integers(3)], 0.5, dirt=0.2)
    top = paint(vest, 0.7, dirt=0.1) if vest else cloth
    stride = {"walk": rng.uniform(0.2, 0.3), "stand": 0.02, "wait": 0.05, "sit": 0.0}[pose]
    lean = {"walk": 0.05, "stand": 0.0, "wait": -0.01, "sit": -0.02}[pose]
    hip, neck = (0.0, 0.0, 0.9), (lean, 0.0, 1.42)
    long = rng.random() < 0.35 and pose != "sit"
    limbs = []
    for s in (-1, 1):
        ahead = s * stride
        start = (0.0, s * 0.085, 0.88)
        if pose == "sit":
            knee, heel = (0.42, s * 0.1, 0.9), (0.44, s * 0.1, 0.5)
        else:
            knee = (ahead * 0.55 + 0.03, s * 0.095, 0.49)
            heel = (ahead - (0.05 if ahead < 0 else 0.0), s * 0.1, 0.09 + (0.05 if ahead < -0.1 else 0.0))
        limbs += [(start, knee, 0.088, 0.062, legs), (knee, heel, 0.06, 0.045, legs)]
        limbs.append(((heel[0] - 0.03, heel[1], heel[2] - 0.045), (heel[0] + 0.14, heel[1] * 1.12, heel[2] - 0.055), 0.042, 0.036, shoe))
        shoulder = (lean * 0.9, s * 0.185, 1.36)
        swing = -ahead * 0.75
        if pose == "wait" and s > 0:
            elbow, hand = (0.05, 0.25, 1.1), (0.27, 0.12, 1.22)
        else:
            elbow, hand = (swing * 0.4 - 0.02, s * 0.25, 1.1), (swing * 0.9 + 0.08, s * 0.245, 0.87)
        limbs += [(shoulder, elbow, 0.062, 0.05, cloth), (elbow, tuple(np.array(elbow) + (np.array(hand) - elbow) * 0.86), 0.048, 0.04, cloth), (hand, tuple(np.array(hand) + (0.02, 0, -0.04)), 0.036, 0.03, skin)]
        limbs.append(((lean * 0.85, s * 0.06, 1.33), (0.0, s * 0.055, 0.98), 0.115, 0.1, top))
        limbs.append((shoulder, neck, 0.066, 0.06, cloth))
    limbs.append((hip, (0, 0, 0.66 if long else 0.86), 0.125, 0.135 if long else 0.12, cloth))
    limbs.append((neck, (lean + 0.01, 0, 1.52), 0.05, 0.048, skin))
    head = np.array([lean + 0.025, 0, 1.6])
    limbs.append((tuple(head + (0.005, 0, -0.03)), tuple(head + (0, 0, 0.045)), 0.074, 0.084, skin))
    limbs.append((tuple(head + (-0.028, 0, 0.0)), tuple(head + (-0.012, 0, 0.066)), 0.084, 0.088, hair))
    if rng.random() < 0.4:
        limbs.append((tuple(head + (-0.05, 0, 0.0)), tuple(head + (-0.05, 0, -0.13)), 0.07, 0.05, hair))
    if bag if bag is not None else rng.random() < 0.45:
        sack = paint(("#1f1c1a", "#5b4030", "#2e4054", "#8c8577")[rng.integers(4)], 0.7, dirt=0.2)
        if rng.random() < 0.5:
            limbs.append(((-0.17, 0, 1.28), (-0.17, 0, 1.02), 0.105, 0.115, sack))
        else:
            limbs.append(((0.02, 0.27, 0.86), (0.02, 0.27, 0.74), 0.08, 0.09, sack))
    p = Part("person")
    with p.at(scale=float(rng.uniform(0.92, 1.05))):
        blend(p, limbs)
        if helmet:
            p.cylinder(0.115, 0.08, tuple(head + (0, 0, 0.09)), paint(helmet, 0.3, dirt=0.1), segments=20, top=0.05)
            p.cylinder(0.125, 0.015, tuple(head + (0.015, 0, 0.05)), paint(helmet, 0.3, dirt=0.1), segments=20)
    return p


def crowd(count=12, **options):
    """Return the meshes of several different people."""
    return [person(k, **options).mesh() for k in range(count)]


def heading_to(a, b):
    """Return the direction from one point to another in degrees."""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
