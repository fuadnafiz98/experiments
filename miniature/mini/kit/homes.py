"""Build detailed houses from a short description of their blocks.

A house is a list of blocks. Each block has a footprint, wall bands from the ground up, a
roof and windows, so the same code makes a Japanese villa, a German farmhouse or a shed.
"""

from __future__ import annotations

import math

import numpy as np

from ..geometry import Part
from ..materials import clear_pane, enamel, paint, photo

SIDES = {"front": (0, -1), "back": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _profile(kind, u):
    """Return the height of a roof covering across its width, in metres."""
    if kind == "tile":
        t = np.mod(u / 0.27, 1.0)
        return np.where(t < 0.62, -0.028 * np.sin(np.pi * t / 0.62), 0.034 * np.sin(np.pi * (t - 0.62) / 0.38))
    if kind == "pantile":
        return 0.03 * np.sin(2 * np.pi * u / 0.22)
    if kind == "sheet":
        t = np.mod(u / 0.42, 1.0)
        return np.where(t < 0.1, 0.035, 0.0)
    if kind == "corrugated":
        return 0.018 * np.sin(2 * np.pi * u / 0.09)
    return np.zeros_like(u)


ROWS = {"tile": 0.235, "pantile": 0.32, "slate": 0.2}
ACROSS = {"tile": 0.03, "pantile": 0.028, "sheet": 0.042, "corrugated": 0.0225, "slate": 0.15}


def covering(p, corners, kind, material, seed=0):
    """Cover a flat three- or four-sided roof face with real tiles or sheets. The first edge is the eave."""
    q = np.asarray(corners, float)
    along = q[1] - q[0]
    width = np.linalg.norm(along)
    along /= width
    normal = np.cross(along, q[2] - q[1])
    normal /= np.linalg.norm(normal)
    if normal[2] < 0:
        normal = -normal
    up = np.cross(normal, along)
    up = up if up[2] > 0 else -up
    flat = np.stack([(q - q[0]) @ along, (q - q[0]) @ up], 1)
    high = flat[:, 1].max()
    row = ROWS.get(kind)
    u = np.arange(flat[:, 0].min(), flat[:, 0].max() + 1e-6, ACROSS.get(kind, 0.2))
    v = np.linspace(0, high, 6) if row is None else np.sort(np.r_[np.arange(0, high, row), np.arange(row, high, row) - 0.004, high])
    uu, vv = np.meshgrid(u, v)
    lift = _profile(kind, uu)
    if row:
        lift = lift + 0.03 * (1 - np.mod(vv + 1e-6, row) / row)
        rng = np.random.default_rng(seed)
        ids = (np.floor(uu / 0.27).astype(int) % 97) + 101 * (np.floor((vv + 1e-6) / row).astype(int) % 89)
        lift = lift + rng.normal(0, 0.0035, 101 * 90)[ids % (101 * 90)]
    points = q[0] + uu[..., None] * along + vv[..., None] * up + lift[..., None] * normal
    n, m = uu.shape
    i = np.arange(n * m).reshape(n, m)
    faces = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
    middle = np.stack([uu, vv], -1).reshape(-1, 2)[faces].mean(1)
    inside = np.ones(len(middle), bool)
    centre = flat.mean(0)
    for a, b in zip(flat, np.roll(flat, -1, 0)):
        edge = b - a
        side = edge[0] * (middle[:, 1] - a[1]) - edge[1] * (middle[:, 0] - a[0])
        inside &= side * np.sign(edge[0] * (centre[1] - a[1]) - edge[1] * (centre[0] - a[0])) > -1e-6
    p.raw(points.reshape(-1, 3), faces[inside].tolist(), material, True)


def _ridge(p, a, b, material, radius=0.11):
    a, b = np.asarray(a, float), np.asarray(b, float)
    long = np.linalg.norm(b - a)
    count = max(2, int(long / 0.3))
    for k in range(count):
        s, e = a + (b - a) * k / count, a + (b - a) * (k + 1.06) / count
        p.tube([s, e], radius * (1.0 if k % 2 else 1.04), material, 12)


def window(p, side, at, z, size, frame="#d9dad6", style="slide", curtain=None, sill=True, seed=0, hood=False):
    """Set a real window into a wall: frame, two sliding panes, a dark room and a curtain."""
    w, h = size
    metal = enamel(frame, 0.35, 0.3, metal=0.3)
    angle = {"front": 0, "back": 180, "left": -90, "right": 90}[side]
    rng = np.random.default_rng(seed)
    with p.at((at[0], at[1], z), (0, 0, angle)):
        p.slab(-w / 2, w / 2, -0.004, 0.0, -h / 2, h / 2, paint("#0c0e10", 0.9), 0)
        if curtain:
            share = 1.0 if curtain == "full" else rng.uniform(0.25, 0.5)
            cloth = paint(rng.choice(["#e9e4d8", "#d8cdb8", "#c9cfd2"]), 0.95)
            x = np.linspace(-w / 2, -w / 2 + w * share, 30)
            fold = -0.012 - 0.01 * np.sin(np.arange(30) * 1.9)
            v = np.r_[np.stack([x, fold, np.full(30, -h / 2)], 1), np.stack([x, fold, np.full(30, h / 2)], 1)]
            p.raw(v, [[k, k + 1, k + 31, k + 30] for k in range(29)], cloth, True)
        t = 0.055
        for x in (-w / 2, w / 2):
            p.pill((t, 0.11, h + t), (x, -0.05, 0), metal, 0.008, steps=2)
        for y in (-h / 2, h / 2):
            p.pill((w + t, 0.11, t), (0, -0.05, y), metal, 0.008, steps=2)
        if style == "slide":
            for x, y in ((-w / 4, -0.045), (w / 4, -0.07)):
                p.slab(x - w / 4, x + w / 4, y, y + 0.004, -h / 2, h / 2, clear_pane(), 0)
                for e in (-w / 4 + 0.02, w / 4 - 0.02):
                    p.pill((0.04, 0.03, h), (x + e, y, 0), metal, 0.006, steps=2)
        else:
            p.slab(-w / 2, w / 2, -0.05, -0.046, -h / 2, h / 2, clear_pane(), 0)
            if style == "cross":
                p.pill((0.05, 0.05, h), (0, -0.06, 0), metal, 0.008, steps=2)
                p.pill((w, 0.05, 0.05), (0, -0.06, h * 0.16), metal, 0.008, steps=2)
        if sill:
            p.pill((w + 0.16, 0.16, 0.05), (0, -0.08, -h / 2 - 0.05), metal, 0.01, steps=2)
        if hood:
            p.pill((w + 0.4, 0.42, 0.06), (0, -0.2, h / 2 + 0.16), metal, 0.015, steps=2)


def _finish(value, table):
    if not isinstance(value, str):
        return value
    if value in table:
        return table[value]
    return photo("painted_plaster_wall", 2.5, tint=value, tint_amount=0.92, brightness=1.25, stain=0.3, bump=0.35)


def home(blocks, materials=None, seed=0):
    """Build a house from its blocks. Front faces -y."""
    p = Part("home")
    table = materials or {}
    for number, b in enumerate(blocks):
        x0, x1, y0, y1 = b["area"]
        floor, z = b.get("floor", 0.0), b.get("floor", 0.0)
        for high, finish in b["walls"]:
            p.slab(x0, x1, y0, y1, z, high, _finish(finish, table), 0.01)
            if z > floor:
                p.slab(x0 - 0.02, x1 + 0.02, y0 - 0.02, y1 + 0.02, z - 0.04, z + 0.05, enamel(b.get("trim", "#4b4a48"), 0.5, 0.4), 0.008)
            z = high
        for k, w in enumerate(b.get("windows", [])):
            nx, ny = SIDES[w["side"]]
            across = w["at"]
            spot = ((x0 if nx < 0 else x1), across) if nx else (across, (y0 if ny < 0 else y1))
            window(p, w["side"], spot, w["z"], w["size"], **{"frame": b.get("frame", "#d9dad6"), "seed": seed * 31 + number * 7 + k, **{n: v for n, v in w.items() if n not in ("side", "at", "z", "size")}})
        roof = b.get("roof")
        if roof:
            _roof(p, (x0, x1, y0, y1), z, roof, table, seed + number)
        for x, y in b.get("pipes", []):
            p.tube([(x, y, z - 0.05), (x, y, floor + 0.05)], 0.035, enamel(b.get("pipe", "#d8d5cc"), 0.4, 0.4), 10)
        if b.get("cooler"):
            x, y, h = b["cooler"]
            p.pill((0.8, 0.3, 0.6), (x, y, h), enamel("#d9d8d0", 0.4, 0.4), 0.03)
            p.cylinder(0.22, 0.02, (x - 0.12, y - 0.155, h), paint("#2b2c2d", 0.6), "y", 24)
    return p


def _roof(p, area, z, roof, table, seed):
    x0, x1, y0, y1 = area
    over, kind = roof.get("over", 0.55), roof.get("cover", "tile")
    color = roof.get("color", "#2f3338")
    skin = table[color] if color in table else enamel(color, roof.get("rough", 0.32), roof.get("dirt", 0.55), roof.get("grime", "#6b6558"), coat=roof.get("gloss", 0.25))
    wood = enamel(roof.get("eave", "#5b4a3f"), 0.55, 0.5, coat=0.1)
    turned = roof.get("along", "x") == "y"
    if turned:
        x0, x1, y0, y1 = y0, y1, -x1, -x0
    a0, a1, b0, b1 = x0 - over, x1 + over, y0 - over, y1 + over
    middle, rise = (b0 + b1) / 2, roof.get("rise", (b1 - b0) * 0.24)
    inset = min(a1 - a0, b1 - b0) / 2 if roof.get("kind", "gable") == "hip" else 0.0
    with p.at((0, 0, 0), (0, 0, 90 if turned else 0)):
        if roof.get("kind") == "lean":
            face = [(a0, b0, z), (a1, b0, z), (a1, b1, z + rise), (a0, b1, z + rise)]
            p.raw(np.array(face) - (0, 0, 0.06), [[3, 2, 1, 0]], wood)
            covering(p, face, kind, skin, seed)
            p.box((a1 - a0, 0.05, 0.16), ((a0 + a1) / 2, b0, z - 0.03), wood, 0.01)
            return
        e = [(a0, b0, z), (a1, b0, z), (a1, b1, z), (a0, b1, z)]
        r0, r1 = (a0 + inset, middle, z + rise), (a1 - inset, middle, z + rise)
        covering(p, [e[0], e[1], r1, r0], kind, skin, seed)
        covering(p, [e[2], e[3], r0, r1], kind, skin, seed + 1)
        p.slab(a0 + 0.02, a1 - 0.02, b0 + 0.02, b1 - 0.02, z - 0.1, z - 0.02, wood, 0.01)
        if inset:
            covering(p, [e[1], e[2], r1], kind, skin, seed + 2)
            covering(p, [e[3], e[0], r0], kind, skin, seed + 3)
            for a, b in ((e[0], r0), (e[3], r0), (e[1], r1), (e[2], r1)):
                _ridge(p, np.array(a) + (0, 0, 0.05), np.array(b) + (0, 0, 0.05), skin, 0.085)
        else:
            wall = _finish(roof.get("gable", "#d9ceb4"), table)
            for x, s in ((x0, -1), (x1, 1)):
                p.raw([(x, b0 + over, z), (x, b1 - over, z), (x, middle, z + rise * (1 - over / (middle - b0)))], [[0, 1, 2], [2, 1, 0]], wall)
            for x in (a0, a1):
                for y in (b0, b1):
                    p.beam((x, y, z - 0.02), (x, middle, z + rise - 0.02), 0.05, wood, 0.2)
        if kind in ("tile", "pantile"):
            _ridge(p, np.array(r0) + (0, 0, 0.06), np.array(r1) + (0, 0, 0.06), skin, 0.13)
            _ridge(p, np.array(r0) + (0, 0, 0.2), np.array(r1) + (0, 0, 0.2), skin, 0.1)
        else:
            p.box((math.dist(r0, r1), 0.34, 0.05), ((r0[0] + r1[0]) / 2, middle, z + rise + 0.05), skin, 0.02)
        gutter = enamel(roof.get("gutter", "#4c4540"), 0.35, 0.4)
        for y in (b0 - 0.06, b1 + 0.06):
            p.tube([(a0, y, z - 0.03), (a1, y, z - 0.03)], 0.055, gutter, 12)
        if inset:
            for x in (a0 - 0.06, a1 + 0.06):
                p.tube([(x, b0, z - 0.03), (x, b1, z - 0.03)], 0.055, gutter, 12)


__all__ = ["covering", "home", "window"]
