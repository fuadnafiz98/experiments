"""The inside of the front of a one-man railcar: driver, windscreen, fare box, rails and green seats.

x points forward and z is measured from the floor. The wall behind the driver is at x = 0.
"""

from __future__ import annotations

import functools

import bpy
import numpy as np
from PIL import Image, ImageDraw

from ..geometry import Part, mesh_from_arrays, text
from ..livery import font
from ..materials import Nodes, enamel, light, noted, paint, rgb
from ..rolling import clear_glass
from . import citizens

HALF = 1.32
CEILING = 2.26
NOSE = 1.62
BACK = -8.2
FLOOR = 1.27


@functools.lru_cache(maxsize=None)
@noted
def velvet():
    """The mossy green plush of Japanese railway seats, with a small woven pattern."""
    n = Nodes("velvet")
    where = n.add("TexCoord").outputs["Object"]
    fine = n.noise(where, 260.0, 2.0)
    dots = n.add("TexVoronoi", {"Vector": where, "Scale": 26.0}).outputs["Distance"]
    color = n.mix(n.ramp(fine, 0.35, 0.65), rgb("#1f4a26"), rgb("#2f6a36"))
    color = n.mix(n.math("LESS_THAN", dots, 0.16), color, rgb("#7fa650"))
    return n.finish(n.add("BsdfPrincipled", {"Base Color": color, "Roughness": 0.85, "Sheen Weight": 0.7, "Sheen Roughness": 0.4, "Sheen Tint": rgb("#a8d890")}).outputs[0])


def _rounded(x0, x1, z0, z1, r, steps=7):
    out = []
    for cx, cz, start in ((x1 - r, z1 - r, 0), (x0 + r, z1 - r, 90), (x0 + r, z0 + r, 180), (x1 - r, z0 + r, 270)):
        for a in np.radians(np.linspace(start, start + 90, steps)):
            out.append((cx + r * np.cos(a), cz + r * np.sin(a)))
    return np.array(out)


def _stand(facing, at):
    """Return a function that puts flat points on a wall across the train (x) or along it (y)."""
    if facing == "x":
        return lambda q, deep: np.c_[np.full(len(q), at + deep), q[:, 0], q[:, 1]]
    return lambda q, deep: np.c_[q[:, 0], np.full(len(q), at + deep), q[:, 1]]


def pane(p, facing, at, outer, hole, skin, rubber, radius=0.07, thick=0.05, glazed=True):
    """Add a wall panel with a rounded window. outer and hole are limits along the wall and in height."""
    put = _stand(facing, at)
    ring = _rounded(*hole, radius)
    edge = ring.copy()
    x0, x1, z0, z1 = outer
    middle = np.array([(hole[0] + hole[1]) / 2, (hole[2] + hole[3]) / 2])
    corner = np.array([[x1, z1], [x0, z1], [x0, z0], [x1, z0]])
    steps = len(ring) // 4
    for k in range(4):
        part = slice(k * steps, (k + 1) * steps)
        t = np.linspace(-1, 1, steps)
        ahead, behind = corner[(k + 1) % 4], corner[(k - 1) % 4]
        inner = ring[part]
        edge[part] = np.where((t < 0)[:, None], corner[k] + (behind - corner[k]) * 0.0, corner[k])
        edge[part][0] = corner[k]
        for j in range(steps):
            if j == 0:
                edge[k * steps] = _project(inner[0], middle, outer, behind, corner[k])
            if j == steps - 1:
                edge[k * steps + j] = _project(inner[-1], middle, outer, corner[k], ahead)
    n = len(ring)
    faces = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
    for deep in (-thick / 2, thick / 2):
        p.raw(np.r_[put(edge, deep), put(ring, deep)], faces, skin)
    p.raw(np.r_[put(ring, -thick / 2), put(ring, thick / 2)], faces, rubber)
    for deep in (-thick / 2, thick / 2):
        p.tube(put(np.r_[ring], deep), 0.011, rubber, 6, closed=True)
    if glazed:
        p.raw(put(ring, 0.0), [list(range(n))], clear_glass())


def _project(point, middle, outer, a, b):
    """Return the foot of a window corner on the edge of its panel that runs from a to b."""
    if abs(a[0] - b[0]) < 1e-9:
        return np.array([a[0], point[1]])
    return np.array([point[0], a[1]])


def picture(name, image, corners, glow=0.0, rough=0.4):
    """Return a mesh that shows a drawn picture on four corners, listed from the lower left."""
    pixels = np.asarray(image.convert("RGBA"), np.float32)[::-1] / 255
    data = bpy.data.images.new(name, image.width, image.height)
    data.pixels.foreach_set(pixels.ravel())
    data.pack()
    n = Nodes(name)
    node = n.add("TexImage", {"Vector": n.add("UVMap", uv_map="UVMap").outputs[0]}, extension="EXTEND")
    node.image = data
    if glow:
        coat = n.add("Emission", {"Color": node.outputs[0], "Strength": glow}).outputs[0]
    else:
        coat = n.add("BsdfPrincipled", {"Base Color": node.outputs[0], "Roughness": rough}).outputs[0]
    return mesh_from_arrays(name, np.array(corners, float), np.array([[0, 1, 2, 3]]), [n.finish(coat)], uv=[(0, 0), (1, 0), (1, 1), (0, 1)])


def _screen():
    """Draw the display with the next stops."""
    im = Image.new("RGB", (1120, 460), "#0b1420")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 1120, 92), fill="#12301f")
    d.text((28, 14), "つぎは", font=font(52), fill="#bfe6b0")
    d.text((260, 8), "青葉の森", font=font(66), fill="#ffffff")
    d.text((760, 24), "Aoba-no-mori", font=font(44), fill="#d6ecd0")
    for k, (name, latin) in enumerate((("青葉の森", "Aoba-no-mori"), ("苔の沢", "Koke-no-sawa"), ("緑ヶ谷", "Midorigaya"))):
        y = 128 + k * 106
        d.line((86, 140, 86, 390), fill="#79c25a", width=12)
        d.ellipse((60, y + 6, 112, y + 58), fill="#ffffff" if k else "#ffd84a", outline="#79c25a", width=8)
        d.text((150, y - 4), name, font=font(54), fill="#ffffff")
        d.text((420, y + 12), latin, font=font(36), fill="#a9c7a4")
        d.text((930, y - 2), f"{180 + 40 * k}円", font=font(50), fill="#ffd84a")
    return im


def _notice(seed):
    """Draw a poster or a small line map for the slope above the windows."""
    rng = np.random.default_rng(seed)
    im = Image.new("RGB", (900, 420), ("#f1f3e6", "#e4efe0", "#f5efdc")[seed % 3])
    d = ImageDraw.Draw(im)
    if seed % 2:
        d.text((40, 26), "森の路線図", font=font(56), fill="#2c5a2a")
        x = np.linspace(80, 820, 9)
        y = 230 + 60 * np.sin(np.linspace(0, 5, 9) + seed)
        d.line(list(zip(x, y)), fill="#4c9a3a", width=16)
        for a, b in zip(x, y):
            d.ellipse((a - 17, b - 17, a + 17, b + 17), fill="#ffffff", outline="#2c5a2a", width=6)
            d.line((a, b + 30, a, b + 30 + rng.integers(40, 90)), fill="#6b7a66", width=9)
    else:
        for _ in range(70):
            a, b, r = rng.uniform(380, 900), rng.uniform(0, 420), rng.uniform(20, 70)
            d.ellipse((a - r, b - r, a + r, b + r), fill=("#3f7f2e", "#67a83c", "#9ccb52", "#2f6426")[rng.integers(4)])
        d.text((36, 90), "新緑の", font=font(92), fill="#2c5a2a")
        d.text((36, 210), "小さな旅", font=font(76), fill="#2c5a2a")
    return im


def _wide(p, x, y, width, plush, steel):
    """Add a bench that faces the aisle or the front: cushion, rounded back and a steel grip."""
    p.pill((0.46, width, 0.17), (x, y, 0.42), plush, 0.07, steps=6)
    p.pill((0.13, width, 0.62), (x - 0.24, y, 0.78), plush, 0.06, (0, -9, 0), steps=6)
    p.pill((0.36, width * 0.9, 0.3), (x, y, 0.19), paint("#4b4f4c", 0.6), 0.03)
    a, b = y - width / 2 - 0.02, y + width / 2 + 0.02
    p.tube([(x - 0.28, a, 0.7), (x - 0.31, a, 1.05), (x - 0.31, a + 0.06, 1.12), (x - 0.31, b - 0.06, 1.12), (x - 0.31, b, 1.05), (x - 0.28, b, 0.7)], 0.014, steel, 10)


def strap():
    """Return a hand strap that hangs from its rail at the origin."""
    p = Part("strap")
    ring = paint("#e9ebe2", 0.4)
    p.beam((0, 0, 0.012), (0, 0, -0.18), 0.02, ring, 0.006)
    a = np.linspace(0, 2 * np.pi, 28, endpoint=False)
    p.tube(np.c_[np.zeros(28), 0.055 * np.cos(a), -0.235 + 0.06 * np.sin(a)], 0.008, ring, 8, closed=True)
    return p.mesh()


STRAPS = [(x, side * 0.86, 1.9) for side in (-1, 1) for x in np.arange(-6.6, -1.2, 0.42)]


def build(lamps=9.0, driver=True):
    """Return the meshes of the cabin, which are all fixed to the train."""
    p = Part("cabin")
    wall = enamel("#c9ccbe", 0.42, 0.14, streaks=0.1, coat=0.1)
    slope = enamel("#d8dacd", 0.45, 0.1, streaks=0.1, coat=0.1)
    grey, dark = paint("#8d928c", 0.5), paint("#17191a", 0.55)
    rubber, steel = paint("#0e0f10", 0.6), enamel("#cfd2d0", 0.16, 0.06, metal=0.95)
    lino, plush = paint("#5d6a5c", 0.42, dirt=0.4), velvet()
    p.slab(BACK, NOSE + 0.1, -HALF - 0.05, HALF + 0.05, -0.12, 0.0, lino, 0)
    p.slab(BACK, NOSE + 0.2, -HALF - 0.05, HALF + 0.05, CEILING + 0.05, CEILING + 0.12, grey, 0)
    p.slab(BACK, 0, -0.98, 0.98, CEILING, CEILING + 0.03, slope, 0)
    p.slab(BACK - 0.05, BACK, -HALF, HALF, 0, CEILING, wall, 0)
    p.slab(BACK, -0.05, -0.2, 0.2, CEILING - 0.03, CEILING, grey, 0.01)
    for y in np.linspace(-0.17, 0.17, 7):
        p.slab(BACK, -0.05, y - 0.007, y + 0.007, CEILING - 0.045, CEILING - 0.03, dark, 0)
    tube = light("#fff4dc", lamps)
    for x0, x1 in ((-7.6, -6.2), (-5.4, -4.0), (-3.0, -1.6), (-1.3, -0.25)):
        for y in (-0.52, 0.52):
            p.pill((x1 - x0 + 0.12, 0.15, 0.04), ((x0 + x1) / 2, y, CEILING - 0.02), slope, 0.015)
            p.cylinder(0.019, x1 - x0, ((x0 + x1) / 2, y, CEILING - 0.075), tube, "x", 14)
            for x in (x0, x1):
                p.pill((0.05, 0.07, 0.085), (x, y, CEILING - 0.06), slope, 0.012)

    windows = [(-0.98, -0.42, 0.62, 1.78), (-3.1, -1.5, 0.92, 1.76), (-5.0, -3.4, 0.92, 1.76), (-6.9, -5.3, 0.92, 1.76)]
    edges = [(-1.3, 0.0), (-3.25, -1.3), (-5.15, -3.25), (-7.05, -5.15)]
    for side in (-1, 1):
        for (a, b), hole in zip(edges, windows):
            pane(p, "y", side * HALF, (a, b, 0.0, 1.86), hole, wall, rubber, 0.09)
            if b - a > 1.5:
                p.tube([(hole[0] + 0.02, side * (HALF - 0.03), 1.36), (hole[1] - 0.02, side * (HALF - 0.03), 1.36)], 0.012, steel, 8)
        p.slab(BACK, -7.05, side * HALF - 0.03, side * HALF + 0.03, 0, 1.86, wall, 0)
        q = np.array([(BACK, side * (HALF - 0.02), 1.84), (0, side * (HALF - 0.02), 1.84), (0, side * 0.96, CEILING), (BACK, side * 0.96, CEILING)])
        p.raw(q, [[0, 1, 2, 3]], slope)
        p.tube([(BACK, side * 0.86, 1.9), (-0.7, side * 0.86, 1.9)], 0.013, steel, 10)

    pane(p, "x", 0.0, (0.36, HALF, 0.0, 2.1), (0.42, 1.22, 0.86, 1.78), wall, rubber, 0.05)
    pane(p, "x", 0.0, (-0.3, 0.36, 0.0, 2.1), (-0.235, 0.295, 0.74, 2.04), wall, rubber, 0.05)
    pane(p, "x", 0.0, (-HALF, -0.3, 0.0, 2.1), (-1.25, -0.365, 0.7, 2.04), wall, rubber, 0.06)
    p.slab(-0.025, 0.025, -HALF, HALF, 2.1, CEILING + 0.05, wall, 0)
    for y in (-0.3, 0.36):
        p.pill((0.075, 0.03, 2.1), (0, y, 1.05), slope, 0.01)
    p.pill((0.05, 0.1, 0.022), (-0.05, -0.2, 0.98), steel, 0.009)
    p.pill((0.03, 0.035, 0.09), (-0.03, -0.24, 0.98), steel, 0.009)

    shell = enamel("#6f7a70", 0.55, 0.15, coat=0.0)
    for a, b, z0 in ((0.27, 1.24, 0.9), (-0.215, 0.215, 0.9), (-1.24, -0.27, 0.9)):
        outer = {0.27: (0.243, HALF), -0.215: (-0.243, 0.243), -1.24: (-HALF, -0.243)}[a]
        pane(p, "x", NOSE, (*outer, 0.0, CEILING + 0.05), (a, b, z0, 2.2), shell, rubber, 0.08, 0.07)
    for side in (-1, 1):
        pane(p, "y", side * HALF, (0.0, NOSE, 0.0, CEILING + 0.05), (0.5, 1.4, 0.92, 1.95), shell, rubber, 0.07)
    p.pill((0.46, HALF * 1.96, 0.08), (NOSE - 0.28, 0, 0.76), dark, 0.03)
    p.slab(NOSE - 0.5, NOSE - 0.05, -HALF, HALF, 0, 0.74, shell, 0)
    p.pill((0.2, 0.72, 0.2), (NOSE - 0.28, 0.72, 0.87), dark, 0.03, (0, -22, 0))
    p.pill((0.16, 0.3, 0.13), (NOSE - 0.3, -0.62, 0.85), dark, 0.02)
    p.pill((0.12, 0.2, 0.17), (NOSE - 0.3, -0.98, 0.87), grey, 0.02)
    for y in (0.52, 0.66, 0.8, 0.94):
        p.cylinder(0.052, 0.012, (NOSE - 0.39, y, 0.89), light("#e8f2dc", 0.35), "x", 20)
    p.cylinder(0.014, 0.16, (NOSE - 0.52, 0.45, 0.88), steel, "z", 10)
    p.pill((0.05, 0.14, 0.05), (NOSE - 0.52, 0.45, 0.96), dark, 0.02)
    for y, lean in ((0.62, 0.16), (-0.62, -0.16)):
        p.tube([(NOSE + 0.06, y, 0.93), (NOSE + 0.07, y + lean, 1.32)], 0.009, rubber, 6)
        p.tube([(NOSE + 0.07, y + lean - 0.05, 1.12), (NOSE + 0.07, y + lean + 0.06, 1.62)], 0.008, rubber, 6)
    p.pill((0.02, 0.26, 0.15), (NOSE - 0.32, 0.1, 1.92), dark, 0.03)
    p.raw([(NOSE - 0.335, -0.01, 1.86), (NOSE - 0.335, 0.21, 1.86), (NOSE - 0.335, 0.21, 1.98), (NOSE - 0.335, -0.01, 1.98)], [[0, 1, 2, 3]], enamel("#e8eeee", 0.03, 0.0, metal=1.0, coat=0.0))
    p.tube([(NOSE - 0.32, 0.1, 1.99), (NOSE - 0.2, 0.1, 2.2)], 0.008, dark, 6)

    p.tube([(-0.1, -0.34, 0.72), (-0.22, -0.34, 0.86), (-0.22, -0.4, 0.92), (-0.22, -1.2, 0.92), (-0.2, -HALF + 0.02, 0.92)], 0.017, steel, 12)
    p.tube([(-0.75, 0.88, 0.0), (-0.75, 0.88, CEILING)], 0.017, steel, 12)
    p.tube([(-1.4, -0.72, 0.0), (-1.4, -0.72, CEILING)], 0.017, steel, 12)
    box, cap = enamel("#8b9166", 0.45, 0.2, coat=0.1), paint("#24282a", 0.5)
    p.pill((0.36, 0.42, 0.9), (-0.3, 0.62, 0.45), box, 0.03)
    p.pill((0.4, 0.46, 0.13), (-0.3, 0.62, 0.95), cap, 0.035, (0, 7, 0))
    p.pill((0.02, 0.4, 0.075), (-0.495, 0.62, 0.86), paint("#e2b91e", 0.45), 0.006)
    p.pill((0.02, 0.24, 0.24), (-0.488, 0.64, 0.6), cap, 0.008)
    p.pill((0.06, 0.09, 0.13), (-0.4, 0.78, 1.08), light("#d8f0c8", 0.8), 0.012, (0, -30, 0))
    ink, pale = paint("#1c1c1a", 0.6), paint("#d9dccb", 0.5)
    with p.at((-0.507, 0.62, 0.86), (90, 0, -90)):
        text(p, "お降りのとき", 0.05, ink, 0.001)
    with p.at((-0.5, 0.64, 0.63), (90, 0, -90)):
        text(p, "運賃箱", 0.07, pale, 0.001)
    with p.at((-0.5, 0.64, 0.54), (90, 0, -90)):
        text(p, "Fare Box", 0.035, pale, 0.001)

    _wide(p, -0.72, -0.86, 0.9, plush, steel)
    for x in (-2.1, -2.95, -3.8, -4.65, -5.5, -6.35):
        for y in (-0.86, 0.86):
            _wide(p, x, y, 0.84, plush, steel)

    p.pill((0.07, 0.56, 0.27), (-0.12, 0.62, 2.02), cap, 0.02, (0, -8, 0))
    out = [p]
    meshes = []
    meshes.append(picture("screen", _screen(), [(-0.1435, 0.88, 1.912), (-0.1435, 0.36, 1.912), (-0.1735, 0.36, 2.125), (-0.1735, 0.88, 2.125)], 2.6))
    for k, x in enumerate((-1.55, -2.65, -3.75, -4.85, -5.95)):
        for side in (-1, 1):
            low, high = np.array([side * (HALF - 0.06), 1.875]), np.array([side * 1.0, 2.215])
            a, b = (x - 0.72, x) if side > 0 else (x, x - 0.72)
            meshes.append(picture(f"notice {k} {side}", _notice(k * 2 + (side > 0) + k), [(a, low[0], low[1]), (b, low[0], low[1]), (b, high[0], high[1]), (a, high[0], high[1])], 0.0, 0.35))
    if driver:
        man = Part("driver")
        man.pill((0.42, 0.46, 0.12), (NOSE - 0.92, 0.76, 0.52), dark, 0.05)
        man.pill((0.1, 0.44, 0.5), (NOSE - 1.14, 0.76, 0.84), dark, 0.05)
        with man.at((NOSE - 0.9, 0.76, -0.4), (0, 0, 0), 0.97):
            citizens.stand_in(man, 8, 0)
            crown = citizens.facts(8)["stand"][0]
            peak = crown[crown[:, 2].argmax()]
            head = crown[crown[:, 2] > peak[2] - 0.12].mean(0)
            felt, band = paint("#1b2230", 0.8), paint("#b99a3c", 0.4)
            man.cylinder(0.099, 0.05, (head[0], head[1], peak[2] - 0.05), felt, "z", 32)
            man.cylinder(0.101, 0.012, (head[0], head[1], peak[2] - 0.062), band, "z", 32)
            man.cylinder(0.105, 0.045, (head[0], head[1], peak[2] - 0.004), felt, "z", 32, 0.128)
            man.cylinder(0.128, 0.018, (head[0], head[1], peak[2] + 0.027), felt, "z", 32, 0.115)
            man.pill((0.12, 0.17, 0.012), (head[0] + 0.125, head[1], peak[2] - 0.075), dark, 0.005, (0, 12, 0))
    return [*meshes, *(q.mesh() for q in out)], man.mesh() if driver else None
