"""Vehicles. Each faces +x, stands on z = 0 and is centred on its length."""

from __future__ import annotations

import math

import numpy as np

from ..geometry import Part, text
from ..materials import enamel, glass, light, paint, stripes

RUBBER = "#17171a"
STEEL = "#8b9095"
DARK = "#25272a"


def across(p, outline, x0, x1, material, smooth=False):
    """Extrude a y-z outline along x."""
    with p.at(rot=(0, 0, 90)):
        p.prism(outline, -x1, -x0, material, smooth)


def rounded(width, low, high, radius=0.35, crown=0.18, steps=6):
    """Return a y-z body outline with rounded shoulders and a curved roof."""
    w = width / 2
    points = [(-w, low), (w, low)]
    a = np.linspace(0, math.pi / 2, steps)
    for t in a:
        points.append((w - radius + radius * math.cos(t), high - crown - radius + radius * math.sin(t)))
    for t in np.linspace(0, 1, 7)[1:-1]:
        y = (w - radius) * (1 - 2 * t)
        points.append((y, high - crown * (y / (w - radius)) ** 2))
    for t in a[::-1]:
        points.append((-(w - radius) - radius * math.cos(t), high - crown - radius + radius * math.sin(t)))
    return points


def wheel(p, x, y, radius, width, hub="#c9ccce"):
    """Add a road wheel whose outer face points away from the centre line."""
    out = math.copysign(1, y)
    p.cylinder(radius, width, (x, y, radius), paint(RUBBER, 0.85), "y", 24)
    p.cylinder(radius * 0.58, 0.05, (x, y + out * width / 2, radius), paint(hub, 0.35, 0.6), "y", 18)
    p.cylinder(radius * 0.2, 0.12, (x, y + out * width / 2, radius), paint(DARK, 0.5), "y", 10)


def railcar(length=20.0, width=2.85, height=3.9, floor=0.75, body="#d8431f", lower=None, roof="#77756f", stripe=None, windows=7, window=(1.25, 0.85), sill=1.55, doors=2, sign=None, lamps=None, tail=None, inside=None, units=3, unit="#b9b9b4", front="flat", wheels=True, split=1.35):
    """Build a train, tram or monorail car.

    lower paints the body below the split height, stripe adds a thin band along it, inside
    makes the windows glow, sign lights the destination board, lamps lights the headlights
    and tail lights the red lamps at the rear.
    """
    p = Part("railcar")
    skin = paint(body, 0.38, coat=0.25)
    pane = light(*inside) if inside else glass()
    half = length / 2
    outline = rounded(width, floor, height)
    across(p, outline, -half + 0.12, half - 0.12, skin, True)
    inner = [(y * 0.96, floor + 0.04 + (z - floor) * 0.975) for y, z in outline]
    across(p, inner, -half, half, skin, True)
    lid = [(y * 1.012, z + 0.03) for y, z in outline[4:-2]]
    lid = [(lid[-1][0], lid[-1][1] - 0.001), *lid[:-1]]
    across(p, lid, -half + 0.3, half - 0.3, paint(roof, 0.7, dirt=0.7), True)
    for side in (-1, 1):
        y = side * width / 2
        if lower:
            p.slab(-half + 0.1, half - 0.1, y - 0.03, y + 0.03, floor, split, paint(lower, 0.4, coat=0.2), 0.01)
        if stripe:
            p.slab(-half + 0.1, half - 0.1, y - 0.04, y + 0.04, split, split + 0.12, paint(stripe, 0.4), 0.01)
        spots = np.linspace(-half + 1.3, half - 1.3, windows + doors)
        at_door = {round((windows + doors - 1) * (k + 0.5) / doors) for k in range(doors)} if doors else set()
        for i, x in enumerate(spots):
            if i in at_door:
                p.box((1.15, 0.05, 1.95), (x, y, floor + 1.1), paint(body, 0.45, dirt=0.5), 0.02)
                p.box((0.78, 0.09, 0.85), (x, y, sill + window[1] / 2), pane, 0.03)
                p.box((0.04, 0.1, 1.95), (x, y, floor + 1.1), paint(DARK, 0.6), 0.01)
            else:
                p.box((window[0] + 0.12, 0.05, window[1] + 0.12), (x, y, sill + window[1] / 2), paint("#aeb2b2", 0.35, 0.5), 0.03)
                p.box((window[0], 0.09, window[1]), (x, y, sill + window[1] / 2), pane, 0.05)
        p.slab(-half + 0.35, half - 0.35, y * 0.93 - 0.05, y * 0.93 + 0.05, height - 0.42, height - 0.34, paint(DARK, 0.7), 0.01)
    for end in (-1, 1):
        x = end * half
        if lower:
            p.slab(x - 0.03, x + 0.03, -width / 2 + 0.05, width / 2 - 0.05, floor, split, paint(lower, 0.4), 0.02)
        if front == "flat":
            for y in (-0.92, 0, 0.92):
                p.box((0.1, 0.72 if y else 0.6, 0.85), (x, y * width / 2.85, sill + 0.5), glass(), 0.05)
                p.box((0.06, 0.8 if y else 0.68, 0.94), (x, y * width / 2.85, sill + 0.5), paint(DARK, 0.5), 0.03)
            p.box((0.07, 0.72, 2.0), (x, 0, floor + 1.15), paint(body, 0.5, dirt=0.6), 0.02)
        else:
            p.box((0.14, width * 0.86, 1.35), (x, 0, sill + 0.55), glass(), 0.12)
        board = light(*sign) if sign else paint("#1b1d1e", 0.4)
        p.box((0.14, width * (0.35 if front == "flat" else 0.7), 0.26), (x, 0, height - 0.6), board, 0.03)
        for y in (-width * 0.34, width * 0.34):
            glow = lamps if end > 0 else tail
            p.cylinder(0.13, 0.14, (x, y, floor + 0.45), light(*glow) if glow else paint("#f1ead2", 0.2), "x", 14)
            p.cylinder(0.17, 0.09, (x, y, floor + 0.45), paint(STEEL, 0.3, 0.8), "x", 14)
        p.box((0.25, width * 0.72, 0.35), (x + end * 0.05, 0, floor - 0.12), paint(DARK, 0.7), 0.05)
        p.box((0.5, 0.3, 0.25), (x + end * 0.25, 0, floor - 0.05), paint(DARK, 0.7), 0.04)
    for i in range(units):
        x = (i - (units - 1) / 2) * length / max(units, 1) * 0.86
        p.box((2.3, 1.35, 0.42), (x, 0, height + 0.17), paint(unit, 0.6, dirt=0.6), 0.12)
        p.cylinder(0.4, 0.06, (x - 0.5, 0, height + 0.4), paint(DARK, 0.7), "z", 18)
        p.cylinder(0.4, 0.06, (x + 0.5, 0, height + 0.4), paint(DARK, 0.7), "z", 18)
        p.box((0.7, 0.5, 0.25), (x + 2.0, 0.4, height + 0.08), paint(STEEL, 0.6, dirt=0.6), 0.05)
    if wheels:
        frame = paint("#2a2723", 0.85, dirt=0.8)
        for x in (-half * 0.66, half * 0.66):
            p.box((2.9, 2.1, 0.3), (x, 0, 0.55), frame, 0.06)
            for dx in (-1.05, 1.05):
                for y in (-0.78, 0.78):
                    p.cylinder(0.42, 0.13, (x + dx, y, 0.42), frame, "y", 20)
        for i in range(4):
            p.box((length * 0.09, 2.2, 0.55), ((i - 1.5) * length * 0.115, 0, 0.5), frame, 0.06)
    return p


def pantograph(p, x, z):
    """Add a folded current collector on a roof."""
    bar = paint("#3a3d40", 0.5, 0.6)
    p.box((1.3, 1.0, 0.08), (x, 0, z + 0.05), bar, 0.01)
    for y in (-0.4, 0.4):
        p.beam((x - 0.6, y, z + 0.1), (x + 0.5, y * 0.8, z + 0.6), 0.06, bar)
        p.beam((x + 0.5, y * 0.8, z + 0.6), (x - 0.1, y, z + 1.1), 0.05, bar)
    p.beam((x - 0.1, -0.8, z + 1.12), (x - 0.1, 0.8, z + 1.12), 0.09, bar)


def cab(p, x0, x1, width, low, high, body, slope=0.35, lamps=None, crew=False, trim="#1e2022"):
    """Add a cab-over lorry cab whose windscreen faces +x."""
    skin = paint(body, 0.3, coat=0.5, dirt=0.2)
    w = width / 2
    belt = low + (high - low) * 0.5
    side = [(x0, low), (x1, low), (x1 + 0.03, belt), (x1 - slope, high - 0.08), (x1 - slope - 0.12, high), (x0, high)]
    p.prism(side, -w, w, skin)
    dark = glass()
    lean = math.degrees(math.atan2(slope + 0.03, high - 0.08 - belt))
    p.box((0.05, width * 0.88, (high - belt) * 0.92), (x1 - slope / 2 + 0.03, 0, (belt + high) / 2 - 0.02), dark, 0.05, (0, -lean, 0))
    count = 2 if crew else 1
    span = (x1 - slope - 0.1 - x0) / count
    for sign in (-1, 1):
        for k in range(count):
            a = x0 + 0.1 + k * span
            b = a + span - 0.16
            top = high - 0.16
            tip = b + (slope * 0.75 if k == count - 1 else 0)
            shape = [(a, belt + 0.05), (tip, belt + 0.05), (b, top), (a, top)]
            y = sign * (w + 0.01)
            p.prism(shape, y - 0.02, y + 0.02, dark)
            p.box((0.02, 0.03, high - low - 0.25), (a - 0.05, sign * (w + 0.006), (low + high) / 2 - 0.05), paint(trim, 0.6), 0.005)
            p.box((0.18, 0.05, 0.05), (a + 0.2, sign * (w + 0.02), belt - 0.12), paint(trim, 0.5), 0.01)
        p.box((0.1, 0.3, 0.42), (x1 + 0.12, sign * (w + 0.2), belt + 0.35), paint(trim, 0.5), 0.05)
        p.beam((x1 - 0.05, sign * w, belt + 0.55), (x1 + 0.12, sign * (w + 0.15), belt + 0.5), 0.04, paint(trim, 0.5))
        p.box((0.08, width * 0.17, 0.2), (x1 + 0.05, sign * width * 0.36, low + 0.32), light(*lamps) if lamps else paint("#f3f1e4", 0.12, coat=1.0, dirt=0.0), 0.04)
    p.box((0.05, width * 0.5, 0.3), (x1 + 0.03, 0, low + 0.42), paint(trim, 0.5), 0.03)
    p.box((0.04, width * 0.2, 0.05), (x1 + 0.06, 0, low + 0.45), paint("#d9dcdd", 0.2, 0.9), 0.01)
    p.box((0.2, width * 0.98, 0.3), (x1 + 0.04, 0, low + 0.02), paint("#d6d8d8", 0.3, 0.3), 0.05)
    p.box((0.03, 0.44, 0.22), (x1 + 0.15, 0, low + 0.02), paint("#f2f2ea", 0.5), 0.01)


def chassis(p, x0, x1, axles, width, radius=0.5):
    """Add a frame and wheels. Rear axles are listed after the first."""
    p.slab(x0, x1, -0.45, 0.45, radius * 0.9, radius * 0.9 + 0.3, paint(DARK, 0.8), 0.03)
    for k, x in enumerate(axles):
        for sign in (-1, 1):
            wheel(p, x, sign * (width / 2 - 0.16), radius, 0.3 if k == 0 else 0.5)
            p.box((radius * 2.5, 0.42, 0.06), (x, sign * (width / 2 - 0.2), radius * 2.18), paint(DARK, 0.7), 0.02)


def tipper(body="#eef0ee", bed="#e8e6e0", load="#c08a5a"):
    """Build a small tipping lorry."""
    p = Part("tipper")
    chassis(p, -2.7, 2.6, (1.75, -1.35), 2.0, 0.42)
    cab(p, 1.1, 2.75, 2.0, 0.55, 2.35, body, 0.38)
    metal = paint(bed, 0.45, dirt=0.4)
    p.slab(-2.8, 0.95, -1.05, 1.05, 0.95, 1.08, paint(DARK, 0.7), 0.02)
    p.slab(-2.8, 0.95, -1.0, 1.0, 1.08, 1.16, paint(load, 0.9), 0.01)
    for sign in (-1, 1):
        p.slab(-2.8, 0.95, sign * 1.02 - 0.04, sign * 1.02 + 0.04, 1.02, 1.62, metal, 0.02)
        for x in np.linspace(-2.7, 0.85, 5):
            p.box((0.09, 0.1, 0.62), (x, sign * 1.07, 1.32), metal, 0.02)
        p.slab(-1.0, 0.8, sign * 0.95 - 0.02, sign * 0.95 + 0.02, 0.5, 0.85, paint("#1c4d3a", 0.6), 0.01)
    p.slab(-2.84, -2.76, -1.0, 1.0, 1.02, 1.6, metal, 0.02)
    p.slab(0.9, 1.0, -1.0, 1.0, 1.02, 2.1, metal, 0.02)
    p.box((0.05, 1.8, 0.16), (-2.8, 0, 0.7), paint("#b02318", 0.4), 0.02)
    return p


def beacons(p, x, width, z, glowing=False):
    """Add a red light bar across a roof."""
    lamp = light("#ff2a14", 9) if glowing else paint("#d0200f", 0.12, coat=1.0, dirt=0.0)
    p.box((0.3, width * 0.86, 0.06), (x, 0, z + 0.03), paint(STEEL, 0.3, 0.8), 0.02)
    for y in (-width * 0.3, width * 0.3):
        p.box((0.28, width * 0.24, 0.2), (x, y, z + 0.15), lamp, 0.06)
    p.box((0.2, width * 0.2, 0.16), (x, 0, z + 0.13), paint("#e8e8e4", 0.3), 0.03)


def fire_engine(kind="pumper", body="#cf2012"):
    """Build a fire engine. kind is pumper, rescue, ladder or van."""
    p = Part("fire " + kind)
    red = paint(body, 0.28, coat=0.6, dirt=0.18)
    white = paint("#eeeee8", 0.4)
    alloy = paint("#b9bec1", 0.35, 0.5, dirt=0.3)
    gold = paint("#e9c13c", 0.35)
    if kind == "van":
        p.prism([(-2.3, 0.45), (2.35, 0.45), (2.4, 1.05), (1.55, 1.22), (0.95, 1.95), (-2.2, 1.98), (-2.35, 1.2)], -0.92, 0.92, red)
        p.box((0.05, 1.55, 0.86), (1.27, 0, 1.58), glass(), 0.04, (0, -39, 0))
        for s in (-1, 1):
            p.prism([(0.0, 1.22), (1.35, 1.22), (0.85, 1.82), (0.0, 1.82)], s * 0.93 - 0.02, s * 0.93 + 0.02, glass())
            p.box((1.0, 0.04, 0.58), (-0.6, s * 0.93, 1.52), glass(), 0.03)
            p.box((0.9, 0.04, 0.58), (-1.65, s * 0.93, 1.52), glass(), 0.03)
            p.slab(-2.3, 2.3, s * 0.93 - 0.015, s * 0.93 + 0.015, 0.95, 1.02, white, 0.005)
            for x in (1.45, -1.45):
                wheel(p, x, s * 0.82, 0.34, 0.24)
            p.box((0.08, 0.34, 0.2), (2.37, s * 0.7, 0.9), paint("#f4f2e6", 0.1, coat=1.0), 0.03)
        p.box((0.06, 0.8, 0.2), (2.4, 0, 0.85), paint(DARK, 0.5), 0.02)
        p.box((0.16, 1.8, 0.22), (2.36, 0, 0.55), white, 0.04)
        beacons(p, 0.7, 1.7, 1.98)
        return p
    if kind == "ladder":
        chassis(p, -5.2, 5.0, (3.55, -2.3, -3.65), 2.5, 0.52)
        cab(p, 2.7, 5.2, 2.5, 0.62, 3.05, body, 0.3, crew=True)
        for s in (-1, 1):
            p.slab(-5.3, 2.6, s * 1.24 - 0.02, s * 1.24 + 0.02, 0.75, 1.55, red, 0.02)
            p.slab(-5.2, 5.0, s * 1.27 - 0.012, s * 1.27 + 0.012, 1.18, 1.25, gold, 0.004)
            for x in np.arange(-4.9, 2.2, 0.95):
                p.box((0.86, 0.04, 0.62), (x, s * 1.26, 1.2 if abs(x + 3) > 1.6 else 1.4), alloy if (round(x * 10) % 3) else red, 0.02)
        p.slab(-5.3, 2.6, -1.24, 1.24, 1.5, 1.72, alloy, 0.03)
        for x in np.arange(-4.8, 2.4, 0.8):
            p.box((0.05, 2.45, 0.05), (x, 0, 1.74), paint(DARK, 0.7), 0.01)
        beacons(p, 3.6, 2.3, 3.05)
        p.cylinder(0.85, 0.5, (-2.9, 0, 1.95), red, "z", 26)
        p.box((1.9, 1.5, 0.9), (-3.0, 0, 2.5), red, 0.1)
        p.box((0.9, 0.7, 1.0), (-3.4, 1.05, 2.6), red, 0.08)
        p.box((0.6, 0.6, 0.5), (-3.3, 1.05, 3.0), glass(), 0.05)
        ladder(p, (-4.3, 0, 2.95), (5.6, 0, 3.55), 1.25, 0.62, "#c3c7c8", 24)
        ladder(p, (-3.9, 0, 3.12), (5.2, 0, 3.7), 0.95, 0.5, "#d8dadb", 22)
        with p.at((5.55, 0, 3.35)):
            p.box((1.0, 1.9, 0.12), (0, 0, -0.2), alloy, 0.03)
            p.box((0.08, 1.95, 0.72), (0.5, 0, 0.12), stripes("#f0a818", "#f4f2ea", 0.42), 0.02)
            for s in (-1, 1):
                p.box((1.0, 0.06, 0.6), (0, s * 0.95, 0.1), stripes("#f0a818", "#f4f2ea", 0.42), 0.02)
        for s in (-1, 1):
            p.beam((-2.4, s * 0.45, 2.6), (0.4, s * 0.35, 3.25), 0.17, alloy)
            for x in (1.9, -4.7):
                p.box((0.4, 0.35, 0.9), (x, s * 1.05, 1.0), stripes("#1c1c1c", "#e8b81e", 0.3), 0.03)
        return p
    long = 1.0 if kind == "pumper" else 1.12
    chassis(p, -3.3 * long, 3.0, (2.1, -1.75), 2.2, 0.45)
    cab(p, 0.75, 3.15, 2.2, 0.58, 2.6, body, 0.34, crew=True)
    top = 2.35 if kind == "pumper" else 3.05
    p.slab(-3.4 * long, 0.66, -1.1, 1.1, 0.8, top, red, 0.05)
    for s in (-1, 1):
        y = s * 1.11
        for k, x in enumerate(np.linspace(-2.85 * long, 0.1, 3)):
            face = paint("#a9afb2", 0.4, 0.5) if kind == "pumper" else red
            p.box((0.98 * long, 0.05, top - 1.25), (x, y, (top + 1.05) / 2), face, 0.02)
            for z in np.arange(1.2, top - 0.2, 0.16):
                p.box((0.94 * long, 0.07, 0.02), (x, y, z), paint("#8f9598", 0.5) if kind == "pumper" else paint(body, 0.5), 0.004)
        p.slab(-3.3 * long, 3.0, s * 1.12 - 0.015, s * 1.12 + 0.015, 0.98, 1.05, gold if kind == "rescue" else white, 0.004)
        if kind == "pumper":
            p.cylinder(0.2, 0.12, (-0.3, y, 0.95), alloy, "y", 16)
            p.cylinder(0.32, 0.2, (-1.9, y, 1.5), paint("#e7ddc0", 0.8), "y", 18)
    beacons(p, 1.9, 2.05, 2.6)
    if kind == "pumper":
        for x in (-2.6, -1.7, -0.8, 0.1):
            p.box((0.8, 1.9, 0.22), (x, 0, top + 0.1), alloy, 0.05)
        ladder(p, (-3.2, 0.75, top + 0.42), (0.6, 0.75, top + 0.42), 0.45, 0.12, "#c3c7c8", 11)
        p.tube([(-3.2, -0.7, top + 0.35), (0.5, -0.7, top + 0.35)], 0.09, paint("#23242a", 0.6))
    else:
        p.box((2.6, 1.5, 0.4), (-1.4, 0, top + 0.18), alloy, 0.08)
        for x in (-2.2, -1.4, -0.6):
            p.box((0.5, 1.2, 0.16), (x, 0, top + 0.44), paint("#8e9497", 0.5), 0.03)
    return p


def ladder(p, a, b, width, depth, color, rungs):
    """Add a trussed ladder between two points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    metal = paint(color, 0.35, 0.45, dirt=0.3)
    t = (b - a) / np.linalg.norm(b - a)
    side = np.cross((0, 0, 1.0), t)
    side /= np.linalg.norm(side)
    up = np.cross(t, side)
    for s in (-1, 1):
        low, high = a + side * s * width / 2, a + side * s * width / 2 + up * depth
        p.beam(low, low + (b - a), 0.09, metal)
        p.beam(high, high + (b - a), 0.07, metal)
        for k in range(rungs):
            u, v = k / rungs, (k + 1) / rungs
            first, second = (low, high) if k % 2 else (high, low)
            p.beam(first + (b - a) * u, second + (b - a) * v, 0.05, metal)
    for k in range(rungs + 1):
        m = a + (b - a) * k / rungs
        p.beam(m - side * width / 2, m + side * width / 2, 0.06, metal)


def car(color="#c8ccce", lamps=None, tail=None, tall=False, taxi=False):
    """Build a passenger car, or a boxy one when tall is set, as one smooth curved body."""
    p = Part("car")
    skin = enamel(color, 0.18, 0.12)
    pane, rubber = glass(), enamel("#101113", 0.5, 0.3)
    roof = 1.7 if tall else 1.44
    if tall:
        low = [(-2.15, 0.72), (-2.12, 0.98), (-1.9, 1.02), (0.95, 1.0), (1.75, 0.93), (2.08, 0.8), (2.18, 0.62)]
        high = [(-2.12, 0.99), (-1.98, roof - 0.12), (-1.8, roof - 0.02), (-0.6, roof), (0.35, roof - 0.04), (0.62, roof - 0.14), (1.4, 0.97)]
    else:
        low = [(-2.2, 0.7), (-2.16, 0.93), (-1.95, 1.0), (0.95, 0.95), (1.7, 0.85), (2.08, 0.72), (2.2, 0.56)]
        high = [(-1.92, 1.0), (-1.45, roof - 0.12), (-1.2, roof - 0.03), (-0.4, roof), (0.15, roof - 0.04), (0.4, roof - 0.13), (1.25, 0.93)]
    low, high = np.array(low), np.array(high)
    stations = np.linspace(low[0, 0], low[-1, 0], 57)
    rows = []
    for x in stations:
        shoulder = np.interp(x, low[:, 0], low[:, 1])
        crown = np.interp(x, high[:, 0], high[:, 1], left=shoulder, right=shoulder)
        crown = max(crown, shoulder + 0.012)
        end = min(x - stations[0], stations[-1] - x)
        half = 0.86 * (1 - 0.2 * max(0.0, 1 - end / 0.45) ** 2.2)
        arch = 0.0
        for wheel_x in (-1.32, 1.34):
            arch = max(arch, math.sqrt(max(0.0, 0.37**2 - (x - wheel_x) ** 2)))
        foot = max(0.24 + 0.16 * max(0.0, 1 - end / 0.3), 0.32 + arch if arch else 0.0)
        foot = min(foot, shoulder - 0.05)
        lean = 0.17 * (crown - shoulder) / 0.5
        ring = [(half - 0.05, foot), (half, foot + 0.05), (half + 0.012, (foot + shoulder) / 2), (half, shoulder - 0.06), (half - 0.03, shoulder)]
        for t in (0.12, 0.45, 0.78):
            ring.append((half - 0.06 - lean * t, shoulder + (crown - shoulder) * t))
        ring += [(half - 0.12 - lean, crown - (crown - shoulder) * 0.06), (half * 0.55, crown + 0.012), (0.0, crown + 0.025)]
        ring = [(y, z) for y, z in ring]
        rows.append([(x, y, z) for y, z in ring] + [(x, -y, z) for y, z in ring[-2::-1]])
    v = np.array(rows)
    n = v.shape[1]
    half_ring = (n + 1) // 2
    faces, windows = [], []
    front, back = high[-1, 0], high[0, 0]
    roof_front, roof_back = high[-2, 0], high[1, 0]
    pillar = (roof_front + roof_back) / 2 + 0.12
    for i in range(len(stations) - 1):
        x = (stations[i] + stations[i + 1]) / 2
        for k in range(n - 1):
            m = min(k, n - 2 - k)
            f = [i * n + k, i * n + k + 1, (i + 1) * n + k + 1, (i + 1) * n + k]
            sloped = roof_front + 0.03 < x < front - 0.03 or back + 0.05 < x < roof_back - 0.03
            side = 5 <= m <= 6 and back + 0.28 < x < front - 0.3 and abs(x - pillar) > 0.05
            screen = m >= half_ring - 3 and sloped
            (windows if side or screen else faces).append(f)
    faces += [list(range(n)), list(range((len(stations) - 1) * n, len(stations) * n))[::-1]]
    points = v.reshape(-1, 3)
    p.raw(points, faces, skin, True)
    p.raw(points, windows, pane, True)
    p.pill((3.9, 1.5, 0.2), (0, 0, 0.33), rubber, 0.05)
    for s in (-1, 1):
        for x in (-1.32, 1.34):
            wheel(p, x, s * 0.75, 0.32, 0.22)
        p.pill((0.16, 0.36, 0.13), (2.03, s * 0.58, 0.68), light(*lamps) if lamps else paint("#f1efe2", 0.1, coat=1.0), 0.05, (0, 0, -s * 14))
        if tall:
            p.pill((0.09, 0.15, 0.42), (-2.09, s * 0.71, 0.93), light(*tail) if tail else paint("#a3150c", 0.15, coat=1.0), 0.04)
        else:
            p.pill((0.1, 0.44, 0.15), (-2.13, s * 0.55, 0.8), light(*tail) if tail else paint("#a3150c", 0.15, coat=1.0), 0.045)
        p.pill((0.12, 0.2, 0.13), (0.75, s * 0.95, 1.02), skin, 0.04)
    p.pill((0.02, 0.36, 0.17), (-2.2, 0, 0.72), light("#f4f2e6", 0.7) if tail else paint("#f4f2e6", 0.4), 0.01)
    p.pill((0.02, 0.36, 0.17), (2.17, 0, 0.45), paint("#f4f2e6", 0.4), 0.01)
    if tail:
        p.pill((0.05, 0.4, 0.05), (roof_back - 0.02, 0, roof - 0.13), light(*tail), 0.015)
    if taxi:
        p.pill((0.16, 0.46, 0.15), (-0.2, 0, roof + 0.09), light("#ffd63a", 7.0), 0.05)
    return p


def dump_truck(body="#e9a512", load="#8a6a48"):
    """Build a large quarry dump truck."""
    p = Part("dump truck")
    skin = paint(body, 0.4, dirt=0.45)
    chassis(p, -3.9, 3.9, (2.7, -2.2), 4.2, 0.95)
    p.slab(1.6, 4.3, -1.9, 1.9, 1.3, 2.5, skin, 0.1)
    p.box((0.2, 1.7, 1.1), (4.33, 0, 1.8), paint(DARK, 0.7), 0.05)
    p.slab(1.7, 3.7, 0.2, 1.9, 2.5, 4.0, skin, 0.08)
    p.box((1.7, 1.75, 0.8), (2.7, 1.05, 3.35), glass(), 0.05)
    p.slab(1.7, 4.3, -2.0, 2.0, 2.45, 2.55, skin, 0.03)
    for y in (-1.9, 1.9):
        p.tube([(4.2, y, 2.5), (4.2, y, 3.3)], 0.04, skin)
    p.tube([(4.2, -1.9, 3.3), (4.2, 0.1, 3.3)], 0.04, skin)
    p.prism([(-4.6, 3.3), (-3.6, 2.0), (1.2, 2.3), (1.7, 3.9), (4.2, 4.25), (4.2, 4.4), (1.5, 4.15), (-4.6, 3.6)], -2.2, 2.2, skin)
    for s in (-1, 1):
        p.prism([(-4.6, 3.3), (-3.6, 2.0), (1.2, 2.3), (1.7, 4.3), (-4.6, 3.95)], s * 2.25 - 0.08, s * 2.25 + 0.08, skin)
        for x in (-3.0, -1.6, -0.2):
            p.box((0.2, 0.2, 1.7), (x, s * 2.35, 3.1), skin, 0.04)
    p.prism([(-3.9, 3.6), (1.4, 3.9), (0.4, 4.7), (-1.6, 4.9), (-3.2, 4.4)], -1.9, 1.9, paint(load, 0.95, bump=0.8, dirt=0.7))
    for y in (-1.5, 1.5):
        p.box((0.1, 0.45, 0.25), (4.4, y, 1.7), paint("#f5f2e2", 0.15, coat=1.0), 0.04)
    return p


def crawler(p, length, gauge, height, width, color="#2b2c2e"):
    """Add a pair of tracks centred on the origin."""
    link = paint(color, 0.75, 0.2, dirt=0.7)
    r = height / 2
    for s in (-1, 1):
        y = s * gauge / 2
        outline = [((length / 2 - r) + r * math.cos(t), r + r * math.sin(t)) for t in np.linspace(-math.pi / 2, math.pi / 2, 9)]
        outline += [(-(length / 2 - r) + r * math.cos(t), r + r * math.sin(t)) for t in np.linspace(math.pi / 2, 3 * math.pi / 2, 9)]
        p.prism(outline, y - width / 2, y + width / 2, link)
        for x in np.arange(-length / 2 + r, length / 2 - r + 0.01, height * 0.32):
            for z in (0.0, height):
                p.box((height * 0.12, width * 1.04, 0.09), (x, y, z), link, 0.01)
        for x in np.linspace(-length / 2 + r, length / 2 - r, 6):
            p.cylinder(r * 0.55, width * 1.03, (x, y, r * 0.95), paint("#454037", 0.8, dirt=0.8), "y", 14)


def excavator(boom=38.0, stick=-58.0, bucket=-60.0, body="#efb10f"):
    """Build an excavator as separate tracks and a turning upper part with its arm."""
    base = Part("excavator tracks")
    crawler(base, 4.4, 2.3, 0.95, 0.6)
    base.box((1.8, 1.5, 0.5), (0, 0, 0.75), paint(DARK, 0.7), 0.05)
    base.cylinder(0.75, 0.25, (0, 0, 1.05), paint(DARK, 0.7))
    p = Part("excavator upper")
    skin = paint(body, 0.38, dirt=0.3)
    dark = paint(DARK, 0.6)
    p.slab(-2.4, 1.3, -1.3, 1.3, 1.15, 1.4, dark, 0.05)
    p.slab(-2.5, -0.5, -1.3, 1.3, 1.4, 2.35, skin, 0.16)
    p.slab(-0.5, 0.9, -1.3, -0.35, 1.4, 2.1, skin, 0.1)
    p.box((1.3, 0.06, 0.45), (-1.4, 1.31, 1.9), dark, 0.02)
    p.box((1.3, 0.06, 0.45), (-1.4, -1.31, 1.9), dark, 0.02)
    p.prism([(-0.4, 1.4), (1.2, 1.4), (1.3, 2.0), (1.0, 3.0), (-0.4, 3.0)], 0.3, 1.28, skin)
    p.prism([(-0.25, 2.0), (1.25, 2.0), (0.98, 2.88), (-0.25, 2.88)], 0.27, 1.31, glass())
    p.box((0.05, 0.85, 1.0), (1.17, 0.79, 2.4), glass(), 0.03, (0, -15, 0))
    p.cylinder(0.07, 0.6, (-1.9, -0.7, 2.6), dark)
    a = np.array([1.0, 0.0, 1.7])
    up = math.radians(boom)
    knee = a + 2.6 * np.array([math.cos(up + 0.45), 0, math.sin(up + 0.45)])
    tip = knee + 2.6 * np.array([math.cos(up - 0.5), 0, math.sin(up - 0.5)])
    p.beam(a, knee, 0.42, skin, 0.6)
    p.beam(knee, tip, 0.38, skin, 0.5)
    down = math.radians(stick)
    wrist = tip + 2.7 * np.array([math.cos(down), 0, math.sin(down)])
    back = tip - 0.7 * np.array([math.cos(down), 0, math.sin(down)])
    p.beam(back, wrist, 0.3, skin, 0.4)
    chrome = paint("#c9cdd0", 0.2, 0.9, dirt=0.1)
    for s in (-0.3, 0.3):
        p.beam(a + (0.3, s, -0.2), knee + (0.1, s, -0.35), 0.13, chrome)
    p.beam(knee + (0.2, 0, 0.45), back + (0, 0, 0.12), 0.15, chrome)
    p.beam(tip + (0.25, 0, -0.2), wrist + (0.3, 0, 0.25), 0.12, chrome)
    turn = math.degrees(math.radians(bucket))
    with p.at(tuple(wrist), (0, -turn, 0)):
        p.prism([(0, 0.18), (0, -0.2), (0.35, -0.75), (0.95, -0.8), (1.25, -0.35), (1.1, -0.35), (0.85, -0.62), (0.45, -0.58), (0.25, -0.1), (0.3, 0.18)], -0.5, 0.5, skin)
        for s in (-1, 1):
            p.prism([(0, 0.15), (0.05, -0.2), (0.4, -0.75), (0.95, -0.78), (1.2, -0.35)], s * 0.5 - 0.03, s * 0.5 + 0.03, skin)
        for y in (-0.4, -0.13, 0.13, 0.4):
            p.box((0.3, 0.09, 0.07), (1.28, y, -0.27), paint(STEEL, 0.5, 0.5), 0.01, (0, -40, 0))
    return base, p


def lattice(p, a, b, width, color, bays, taper=(1.0, 1.0), chord=0.16):
    """Add a square lattice boom between two points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    metal = paint(color, 0.4, dirt=0.25)
    t = (b - a) / np.linalg.norm(b - a)
    side = np.cross((0, 0, 1.0), t)
    side /= np.linalg.norm(side)
    up = np.cross(t, side)
    signs = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    rings = []
    for k in range(bays + 1):
        u = k / bays
        w = width / 2 * (taper[0] * (1 - u) + taper[1] * u)
        rings.append([a + (b - a) * u + side * s * w + up * h * w for s, h in signs])
    for low, high in zip(rings, rings[1:]):
        for c in range(4):
            p.beam(low[c], high[c], chord, metal)
            p.beam(low[c], high[(c + 1) % 4], chord * 0.55, metal)
    for ring in (rings[0], rings[-1]):
        for c in range(4):
            p.beam(ring[c], ring[(c + 1) % 4], chord, metal)


def crawler_crane(angle=62.0, length=44.0, body="#e8410f", mast="#e9ebea"):
    """Build a lattice crane as separate tracks and a turning upper part."""
    base = Part("crane tracks")
    crawler(base, 8.6, 5.4, 1.35, 1.15, "#26241f")
    base.box((3.6, 4.4, 0.8), (0, 0, 1.0), paint(DARK, 0.7), 0.08)
    base.cylinder(1.4, 0.4, (0, 0, 1.55), paint(DARK, 0.7), segments=30)
    p = Part("crane upper")
    skin = paint(body, 0.36, coat=0.2, dirt=0.25)
    dark = paint(DARK, 0.6)
    z = 1.75
    p.slab(-5.2, 2.2, -1.7, 1.7, z, z + 0.35, dark, 0.05)
    p.slab(-4.4, 0.8, -1.75, -0.7, z + 0.35, z + 2.2, skin, 0.1)
    p.slab(-4.4, 0.0, 0.7, 1.75, z + 0.35, z + 2.2, skin, 0.1)
    for x in np.arange(-4.0, 0.4, 0.7):
        p.box((0.5, 0.05, 1.1), (x, -1.76, z + 1.25), dark if int(x * 10) % 2 else skin, 0.02)
        p.box((0.55, 0.9, 0.05), (x, -1.22, z + 2.22), dark, 0.02)
        p.box((0.55, 0.9, 0.05), (x, 1.22, z + 2.22), dark, 0.02)
    p.slab(-6.2, -4.5, -2.0, 2.0, z + 0.2, z + 2.3, paint("#34363a", 0.6), 0.12)
    p.prism([(0.4, z + 0.35), (2.5, z + 0.35), (2.7, z + 1.1), (2.35, z + 2.4), (0.4, z + 2.4)], 0.65, 1.85, skin)
    p.prism([(0.65, z + 1.1), (2.68, z + 1.1), (2.34, z + 2.25), (0.65, z + 2.25)], 0.61, 1.89, glass())
    p.box((0.05, 1.0, 1.1), (2.55, 1.25, z + 1.7), glass(), 0.03, (0, -15, 0))
    for x in (-3.2, -1.6, -0.2):
        p.cylinder(0.55, 1.3, (x, 0, z + 0.9), paint("#3b3833", 0.6, 0.4, dirt=0.6), "y", 20)
        for y in (-0.66, 0.66):
            p.cylinder(0.72, 0.06, (x, y, z + 0.9), skin, "y", 20)
    a = math.radians(angle)
    way = np.array([math.cos(a), 0, math.sin(a)])
    foot = np.array([1.7, 0, z + 0.6])
    joint = foot + way * 11.0
    lattice(p, foot, joint, 1.9, body, 7, (0.7, 1.0), 0.2)
    lattice(p, joint, foot + way * (length - 9), 1.9, mast, 14, chord=0.17)
    lattice(p, foot + way * (length - 9), foot + way * length, 1.9, body, 6, (1.0, 0.5), 0.17)
    top = np.array([-3.6, 0, z + 6.6])
    for y in (-1.1, 1.1):
        p.beam((-0.6, y, z + 2.0), top + (0, y * 0.5, 0), 0.24, skin)
        p.beam((-4.6, y, z + 1.6), top + (0, y * 0.5, 0), 0.2, skin)
        p.beam(foot + (0.2, y, 0.4), joint + (-0.9, y * 0.8, 0.2), 0.12, skin)
    p.box((1.0, 1.7, 0.7), tuple(top), skin, 0.12)
    wire = paint("#2a2a2a", 0.5, 0.5)
    for y in (-0.6, -0.2, 0.2, 0.6):
        p.beam(top + (0, y, 0.2), foot + way * length * 0.985 + (0, y * 0.6, 0.3), 0.05, wire)
        p.beam(top + (0, y, 0), (-4.9, y, z + 2.2), 0.05, wire)
    head = foot + way * length
    hook = head + (0.9, 0, -length * 0.52)
    for y in (-0.12, 0.12):
        p.beam(head + (0.9, y, 0), hook + (0, y, 0), 0.05, wire)
    p.box((0.7, 0.45, 1.3), tuple(hook), skin, 0.1)
    p.box((2.5, 0.9, 0.7), tuple(foot + way * 7.5 + np.array([-math.sin(a), 0, math.cos(a)]) * 1.7), skin, 0.1, (0, -angle + 20, 0))
    return base, p


def tram(body="#efe2a8", band="#1f5a35", length=9.6, width=2.4, number="808", sign="#ff3b1c", glow=0.0):
    """Build a classic single tram with a black windscreen surround."""
    p = Part("tram")
    skin, green = enamel(body, 0.25, 0.3, streaks=0.25), enamel(band, 0.25, 0.4, streaks=0.2)
    black, pane = enamel("#0b0c0d", 0.2, 0.1, streaks=0.1), glass("#10181c", 0.04)
    half, w, low, high = length / 2, width / 2, 0.42, 3.38
    shape = rounded(width, low, high, 0.32, 0.12, 8)
    for turn in np.linspace(0, 1, 7):
        inset, trim = 0.17 * math.sin(turn * math.pi / 2), 0.17 * (1 - math.cos(turn * math.pi / 2))
        k = 1 - trim / w
        across(p, [(y * k, low + (z - low) * (1 - trim * 0.25)) for y, z in shape], -half + 0.17 - inset, half - 0.17 + inset, skin, True)
    count = round((length - 1.96) / 1.5) + 1
    for s in (-1, 1):
        p.slab(-half + 0.14, half - 0.14, s * w - 0.012, s * w + 0.012, 0.86, 1.34, green, 0.004)
        p.slab(-half + 0.14, half - 0.14, s * w - 0.012, s * w + 0.012, 0.36, 0.72, green, 0.004)
        p.slab(-half + 0.3, half - 0.3, s * (w - 0.05) - 0.03, s * (w - 0.05) + 0.03, 3.0, 3.05, black, 0.004)
        doors = {0, 4} if s < 0 else {3}
        for i in range(count):
            x = -half + 0.98 + i * (length - 1.96) / (count - 1)
            if i in doors:
                p.box((1.2, 0.03, 2.3), (x, s * w, 1.62), enamel(band, 0.3, 0.5), 0.01)
                for dx in (-0.29, 0.29):
                    p.box((0.48, 0.05, 1.6), (x + dx, s * w, 1.86), pane, 0.03)
                p.box((0.02, 0.06, 2.25), (x, s * w, 1.6), black, 0.004)
            else:
                p.box((1.24, 0.03, 1.12), (x, s * w, 2.06), enamel("#c8c9c0", 0.3, 0.4, metal=0.6), 0.03)
                p.box((1.14, 0.05, 1.02), (x, s * w, 2.06), pane, 0.05)
                p.box((1.14, 0.06, 0.035), (x, s * w, 2.28), enamel("#c8c9c0", 0.3, 0.4, metal=0.6), 0.005)
    for end in (-1, 1):
        with p.at(rot=(0, 0, 0 if end > 0 else 180)):
            x = half
            p.box((0.05, 2.02, 1.5), (x - 0.0, 0, 2.05), black, 0.09)
            p.box((0.05, 1.2, 1.1), (x + 0.02, 0, 1.98), pane, 0.07)
            for s in (-1, 1):
                p.box((0.05, 0.36, 1.05), (x + 0.015, s * 0.81, 1.98), pane, 0.05)
                p.cylinder(0.12, 0.08, (x + 0.02, s * 0.82, 1.03), paint("#f6f1da", 0.08, coat=1.0, dirt=0.0), "x", 18)
                p.cylinder(0.15, 0.05, (x + 0.01, s * 0.82, 1.03), enamel("#c9cbca", 0.2, 0.2, metal=0.9), "x", 18)
                p.box((0.05, 0.16, 0.09), (x + 0.02, s * 0.82, 0.8), paint("#c8230f", 0.15, coat=1.0, dirt=0.0), 0.02)
                p.box((0.06, 0.06, 0.35), (x + 0.22, s * 1.25, 2.1), black, 0.02)
                p.beam((x, s * 1.1, 2.3), (x + 0.22, s * 1.25, 2.25), 0.03, black)
            p.box((0.05, 2.06, 0.46), (x + 0.0, 0, 1.08), green, 0.02)
            p.box((0.05, 2.06, 0.2), (x + 0.0, 0, 0.82), skin, 0.02)
            p.box((0.05, 1.3, 0.24), (x + 0.02, 0, 2.62), paint("#160807", 0.3), 0.02)
            with p.at((x + 0.05, 0, 2.62), (90, 0, 90)):
                text(p, "13 KAIGAN", 0.2, light(sign, 2.2), 0.004)
            with p.at((x + 0.03, 0, 1.12), (90, 0, 90)):
                text(p, number, 0.3, paint("#f4efda", 0.4), 0.02)
            p.box((0.34, 2.1, 0.3), (x + 0.02, 0, 0.58), enamel("#e6e0c0", 0.35, 0.6), 0.08)
            p.box((0.3, 2.0, 0.14), (x + 0.0, 0, 0.36), black, 0.04)
            p.beam((x + 0.05, -0.3, 1.5), (x + 0.05, 0.15, 2.2), 0.025, black)
            p.box((0.36, 1.9, 0.07), (x - 0.02, 0, 2.88), skin, 0.03)
    white, grey = enamel("#eceae2", 0.4, 0.5, streaks=0.5), enamel("#8d8f8c", 0.5, 0.7)
    p.slab(-half + 0.8, half - 0.8, -0.85, 0.85, 3.3, 3.42, enamel("#cfc8b0", 0.5, 0.8), 0.03)
    for x, long in ((half - 2.1, 1.9), (0.5, 1.0), (-half + 2.1, 1.9)):
        p.box((long, 1.4, 0.4), (x, 0, 3.6), white, 0.1)
        for dx in np.arange(-long / 2 + 0.35, long / 2 - 0.2, 0.55):
            p.cylinder(0.2, 0.03, (x + dx, 0.25, 3.81), black, segments=18)
            p.box((0.4, 0.3, 0.02), (x + dx, -0.4, 3.81), grey, 0.005)
    for y in (-0.72, 0.72):
        p.tube([(-half + 1, y, 3.47), (half - 1, y, 3.47)], 0.035, grey, 6)
    p.box((0.9, 0.7, 0.25), (1.35, 0.2, 3.52), grey, 0.05)
    p.box((0.7, 0.9, 0.3), (-0.4, -0.1, 3.54), grey, 0.05)
    pantograph(p, -1.1, 3.6)
    dark = paint("#2b241e", 0.9, dirt=0.8)
    for x in (-half * 0.55, half * 0.55):
        p.box((2.4, 1.9, 0.3), (x, 0, 0.42), dark, 0.05)
        for dx in (-0.8, 0.8):
            for y in (-0.72, 0.72):
                p.cylinder(0.33, 0.12, (x + dx, y, 0.33), dark, "y", 20)
    return p


def city_tram(sign="#7ff0ff", words="8 HON DORI", sections=3, shell="#d9dcdc", accent="#17191c", tail=False):
    """Build a modern low-floor tram with a lit interior and a black curved nose."""
    p = Part("city tram")
    skin, black = enamel(shell, 0.22, 0.25, streaks=0.2), enamel(accent, 0.14, 0.1, streaks=0.1)
    _pane, _inside = glass("#1a2024", 0.03), light("#ffe9c4", 2.6)
    part, w = 6.2, 1.22
    half = part * sections / 2
    shape = rounded(2 * w, 0.28, 3.35, 0.28, 0.08, 7)
    for k in range(sections):
        x0 = -half + k * part + (0.12 if k else 1.2)
        x1 = -half + (k + 1) * part - (0.12 if k < sections - 1 else 1.2)
        across(p, shape, x0, x1, skin, True)
        if k:
            across(p, rounded(2 * w - 0.16, 0.4, 3.22, 0.25, 0.08, 6), x0 - 0.3, x0 + 0.05, black, True)
        for s in (-1, 1):
            p.slab(x0 + 0.1, x1 - 0.1, s * w - 0.015, s * w + 0.015, 1.0, 2.78, black, 0.005)
            n = max(2, round((x1 - x0) / 1.25))
            for i in range(n):
                x = x0 + (i + 0.5) * (x1 - x0) / n
                wide = (x1 - x0) / n - 0.12
                door = i % 3 == 1
                p.box((wide, 0.05, 2.1 if door else 1.45), (x, s * w, 1.6 if door else 1.95), light("#f4dcae", 0.2 if i % 2 else 0.34), 0.04)
                p.box((wide, 0.075, 0.04), (x, s * w, 2.3), black, 0.005)
                if door:
                    p.box((0.05, 0.08, 2.1), (x, s * w, 1.6), black, 0.005)
        p.box((x1 - x0 - 1.0, 1.7, 0.34), ((x0 + x1) / 2, 0, 3.48), enamel("#5b5e60", 0.4, 0.6), 0.08)
        for dx in np.arange(-1.4, 1.5, 0.7):
            p.box((0.5, 1.2, 0.05), ((x0 + x1) / 2 + dx, 0, 3.67), enamel("#2f3133", 0.5, 0.5), 0.01)
    for end in (-1, 1):
        with p.at(rot=(0, 0, 0 if end > 0 else 180)):
            x = half - 1.2
            for turn in np.linspace(0, 1, 9)[1:]:
                reach = 1.2 * math.sin(turn * math.pi / 2)
                trim = 1 - 0.34 * (1 - math.cos(turn * math.pi / 2))
                outline = [(y * trim, 0.28 + (z - 0.28) * (1 - 0.16 * turn**3)) for y, z in shape]
                across(p, outline, x - 0.05, x + reach, black if turn > 0.3 else skin, True)
            nose = x + 1.2
            p.box((0.05, 1.2, 1.15), (nose + 0.0, 0, 1.75), light("#ffdca0", 0.16), 0.12)
            p.box((0.07, 0.36, 0.7), (nose, 0.15, 1.55), paint("#20242c", 0.6), 0.1)
            p.box((0.06, 1.24, 0.36), (nose + 0.02, 0, 2.52), black, 0.04)
            with p.at((nose + 0.06, 0, 2.52), (90, 0, 90)):
                text(p, words, 0.25, light(sign, 7.0), 0.004)
            p.box((0.05, 1.3, 0.16), (nose + 0.0, 0, 1.0), skin, 0.05)
            for s in (-1, 1):
                p.box((0.08, 0.26, 0.12), (nose - 0.02, s * 0.62, 0.78), light("#ff2a12" if tail else "#ffe6f0", 9.0), 0.04)
                p.box((0.05, 0.05, 0.42), (nose - 0.7, s * 1.42, 2.0), black, 0.02)
                p.beam((nose - 0.8, s * 1.1, 2.3), (nose - 0.7, s * 1.42, 2.2), 0.04, black)
            p.box((0.5, 1.5, 0.16), (nose - 0.25, 0, 0.3), black, 0.05)
    pantograph(p, 0.0, 3.6)
    return p


def diesel(body="#d8371a", length=20.6, number="47 1096", lamps=2.0, roof="#8b8781"):
    """Build a vermilion country railcar with a gangway door in its nose."""
    p = Part("diesel railcar")
    skin = enamel(body, 0.3, 0.45, dirt_color="#3a2418", streaks=0.35, coat=0.4)
    shade = enamel("#b52c14", 0.4, 0.6, dirt_color="#2a1a12", coat=0.25)
    top = enamel(roof, 0.75, 0.9, dirt_color="#3d3833", streaks=0.6, coat=0.0)
    rubber, metal = enamel("#101112", 0.5, 0.2, coat=0.1), enamel("#b9bcba", 0.3, 0.4, metal=0.8, coat=0.0)
    pane, gear = glass("#141b1e", 0.05), enamel("#2b2723", 0.8, 0.9, dirt_color="#5a4632", coat=0.0)
    half, w, low, high = length / 2, 1.45, 0.78, 3.72
    outline = rounded(2 * w, low, high, 0.42, 0.2, 9)
    for turn in np.linspace(0, 1, 6):
        reach, trim = 0.16 * math.sin(turn * math.pi / 2), 0.13 * (1 - math.cos(turn * math.pi / 2))
        across(p, [(y * (1 - trim / w), low + (z - low) * (1 - trim * 0.18)) for y, z in outline], -half + 0.16 - reach, half - 0.16 + reach, skin, True)
    lid = [(y * 0.965, z + 0.035) for y, z in outline if z > high - 0.45]
    across(p, [*lid], -half + 0.42, half - 0.42, top, True)
    for x in np.arange(-half + 0.9, half - 0.6, 0.62):
        across(p, [(y * 0.97, z + 0.055) for y, z in outline if z > high - 0.4], x - 0.02, x + 0.02, top, True)
    for s in (-1, 1):
        y = s * w
        p.slab(-half + 0.2, half - 0.2, y - 0.045, y + 0.045, high - 0.56, high - 0.5, shade, 0.01)
        p.slab(-half + 0.1, half - 0.1, y - 0.02, y + 0.02, low, low + 0.12, gear, 0.005)
        p.slab(-half + 0.15, half - 0.15, y - 0.014, y + 0.014, 1.5, 1.54, shade, 0.003)
        doors = (-half * 0.42, half * 0.42)
        for x in doors:
            p.box((1.55, 0.03, 2.2), (x, y, 1.92), rubber, 0.02)
            for dx in (-0.38, 0.38):
                p.box((0.72, 0.06, 2.14), (x + dx, y, 1.9), shade, 0.02)
                p.box((0.5, 0.085, 0.8), (x + dx, y, 2.36), rubber, 0.04)
                p.box((0.43, 0.1, 0.73), (x + dx, y, 2.36), pane, 0.03)
            p.box((1.5, 0.2, 0.06), (x, y + s * 0.05, low - 0.02), metal, 0.01)
        for x in np.arange(-half + 1.0, half - 0.8, 1.06):
            if min(abs(x - d) for d in doors) < 1.25:
                continue
            p.box((0.88, 0.035, 0.98), (x, y, 2.28), metal, 0.05)
            p.box((0.78, 0.06, 0.88), (x, y, 2.28), rubber, 0.05)
            p.box((0.71, 0.07, 0.38), (x, y, 2.5), pane, 0.03)
            p.box((0.71, 0.075, 0.36), (x, y, 2.05), pane, 0.03)
            p.box((0.76, 0.09, 0.04), (x, y, 2.28), metal, 0.005)
        with p.at((0.0, y + s * 0.022, 1.28), (90, 0, 0 if s < 0 else 180)):
            text(p, number, 0.2, paint("#f2ede0", 0.5), 0.003)
        for k, x in enumerate((-5.0, -2.9, -1.2, 0.8, 2.6, 4.6)):
            p.box(((1.7, 1.2, 0.9, 1.6, 1.1, 1.8)[k], 0.7, (0.55, 0.45, 0.5, 0.6, 0.4, 0.5)[k]), (x, s * 0.95, 0.5), gear, 0.05)
    for end in (-1, 1):
        with p.at(rot=(0, 0, 0 if end > 0 else 180)):
            x = half
            for y in (-0.93, 0.93):
                p.box((0.05, 0.92, 0.92), (x, y, 2.33), metal, 0.09)
                p.box((0.08, 0.84, 0.84), (x, y, 2.33), rubber, 0.1)
                p.box((0.1, 0.72, 0.72), (x, y, 2.33), pane, 0.08)
                p.beam((x + 0.07, y - 0.22, 1.98), (x + 0.07, y + 0.08, 2.55), 0.02, rubber)
                p.cylinder(0.15, 0.12, (x + 0.0, y * 1.02, 3.02), metal, "x", 20)
                p.cylinder(0.12, 0.14, (x + 0.01, y * 1.02, 3.02), light("#fff0c8", lamps), "x", 20)
                p.cylinder(0.115, 0.12, (x, y * 1.05, 1.48), metal, "x", 18)
                p.cylinder(0.09, 0.14, (x + 0.005, y * 1.05, 1.48), enamel("#8f1509", 0.1, 0.1), "x", 18)
                p.tube([(x + 0.05, y * 1.2, 1.35), (x + 0.12, y * 1.2, 1.4), (x + 0.12, y * 1.2, 1.85), (x + 0.05, y * 1.2, 1.9)], 0.018, metal, 6)
                p.box((0.1, 0.34, 0.3), (x + 0.02, y * 0.72, 1.12), rubber, 0.03)
                for dy in (-0.08, 0.08):
                    p.tube([(x + 0.05, y * 0.72 + dy, 1.05), (x + 0.2, y * 0.72 + dy, 0.8), (x + 0.16, y * 0.72 + dy, 0.55), (x, y * 0.72 + dy, 0.5)], 0.03, rubber, 7)
            p.box((0.07, 0.86, 2.05), (x, 0, 1.9), shade, 0.05)
            p.box((0.1, 0.78, 1.97), (x, 0, 1.9), skin, 0.06)
            p.box((0.13, 0.56, 0.78), (x, 0, 2.36), rubber, 0.07)
            p.box((0.15, 0.47, 0.69), (x, 0, 2.36), pane, 0.05)
            p.box((0.14, 0.06, 0.1), (x + 0.02, 0.3, 1.75), metal, 0.01)
            p.box((0.14, 1.0, 0.3), (x - 0.02, 0, 3.06), shade, 0.05)
            p.box((0.16, 0.86, 0.2), (x - 0.01, 0, 3.06), light("#cfe0ea", 0.35), 0.03)
            for k in range(-4, 5):
                p.box((0.17, 0.05, 0.1), (x - 0.01, k * 0.085, 3.06), rubber, 0.003)
            p.box((0.3, 2.5, 0.24), (x - 0.02, 0, 0.72), gear, 0.04)
            p.box((0.55, 0.26, 0.26), (x + 0.24, 0, 0.72), gear, 0.05)
            p.box((0.2, 0.42, 0.36), (x + 0.5, 0, 0.72), gear, 0.07)
            for y in (-1.05, 1.05):
                p.box((0.06, 0.42, 0.5), (x + 0.02, y, 0.4), gear, 0.02)
            p.box((0.5, 1.5, 0.05), (x - 0.3, 0, 3.72), metal, 0.01)
            p.cylinder(0.05, 0.35, (x - 0.7, 0.5, 3.95), metal, segments=8)
    for x in (-length * 0.3, 0.6, length * 0.3):
        p.box((2.5, 1.5, 0.34), (x, 0, high + 0.2), enamel("#d5d4cd", 0.5, 0.7, streaks=0.6, coat=0.1), 0.13)
        p.box((1.9, 1.05, 0.02), (x, 0, high + 0.385), rubber, 0.005)
        for dx in np.arange(-0.85, 0.9, 0.17):
            p.box((0.03, 1.05, 0.03), (x + dx, 0, high + 0.4), metal, 0.003)
    for x in (-length * 0.42, -length * 0.14, length * 0.18, length * 0.44):
        p.box((0.6, 0.5, 0.22), (x, 0.25, high + 0.1), top, 0.05)
        p.cylinder(0.09, 0.4, (x + 0.6, -0.55, high + 0.12), gear, segments=10)
    for x in (-half * 0.68, half * 0.68):
        p.box((2.9, 2.1, 0.3), (x, 0, 0.55), gear, 0.06)
        for y in (-1.0, 1.0):
            p.box((2.6, 0.12, 0.28), (x, y, 0.55), gear, 0.04)
            for dx in (-0.35, 0.35):
                p.cylinder(0.11, 0.32, (x + dx, y, 0.72), gear, segments=10)
        for dx in (-1.05, 1.05):
            for y in (-0.6, 0.6):
                p.cylinder(0.43, 0.13, (x + dx, y, 0.43), gear, "y", 24)
    return p
