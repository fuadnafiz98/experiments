"""Mount Fuji: a cone worn by rain, with snow lying in its gullies, and a belt of cloud around it."""

from __future__ import annotations

import functools
import math

import bpy
import numpy as np

from ..assets import CACHE
from ..geometry import mesh_from_arrays, noise2, place
from ..materials import Nodes, rgb

HALF = 5600.0
STEP = 7.0
STORE = CACHE / "fuji.npz"


def profile(r):
    """Return the height in metres of the untouched cone at a distance in metres from its middle."""
    r = np.asarray(r, float) / 1000
    known = [(0, 3560), (0.22, 3580), (0.36, 3745), (0.5, 3690), (0.8, 3485), (1.2, 3205), (1.8, 2800), (2.6, 2330), (3.6, 1870), (5, 1420), (7, 1030), (10, 700), (14, 430), (20, 200), (30, 60), (45, 0)]
    a, b = np.array(known, float).T
    return np.interp(r, a, b)


def _ease(x):
    return x * x * (3 - 2 * x)


def _soft(z, times):
    for _ in range(times):
        z = (4 * z + np.roll(z, 1, 0) + np.roll(z, -1, 0) + np.roll(z, 1, 1) + np.roll(z, -1, 1)) / 8
    return z


def _wear(z, rng, drops=230000, rounds=9, steps=170):
    """Let rain run down the cone. Every drop digs where it is fast and leaves gravel where it slows down."""
    n = z.shape[0]
    for _ in range(rounds):
        p = rng.uniform(2, n - 3, (drops, 2))
        way = np.zeros((drops, 2))
        load = np.zeros(drops)
        for _ in range(steps):
            i = p.astype(int)
            f = p - i
            k = i[:, 0] * n + i[:, 1]
            flat = z.ravel()
            a, b, c, d = flat[k], flat[k + 1], flat[k + n], flat[k + n + 1]
            slope = np.stack([(c - a) * (1 - f[:, 1]) + (d - b) * f[:, 1], (b - a) * (1 - f[:, 0]) + (d - c) * f[:, 0]], 1)
            here = a * (1 - f[:, 0]) * (1 - f[:, 1]) + b * (1 - f[:, 0]) * f[:, 1] + c * f[:, 0] * (1 - f[:, 1]) + d * f[:, 0] * f[:, 1]
            way = way * 0.25 - slope * 0.75
            way /= np.linalg.norm(way, axis=1)[:, None] + 1e-9
            q = np.clip(p + way, 2, n - 3)
            j = q.astype(int)
            fall = np.clip(here - flat[j[:, 0] * n + j[:, 1]], 0, 12)
            room = 0.55 * fall
            change = np.where(load > room, -(load - room) * 0.25, np.minimum((room - load) * 0.16, 0.5))
            load += change
            for dk, w in ((0, (1 - f[:, 0]) * (1 - f[:, 1])), (1, (1 - f[:, 0]) * f[:, 1]), (n, f[:, 0] * (1 - f[:, 1])), (n + 1, f[:, 0] * f[:, 1])):
                flat -= np.bincount(k + dk, change * w, n * n)
            z = flat.reshape(n, n)
            p = q
        z = _soft(z, 1)
    return z


def _around(a, r, turns, seed, reach, octaves=3):
    """Return noise that runs down the slope as ribs. turns is about six ribs for each unit."""
    return noise2(np.cos(a) * turns + r / reach + 40, np.sin(a) * turns - r / reach + 40, seed, octaves)


def shape():
    """Return the worn heights, how deep every place lies in a gully, and how broken the rock is.

    The result is kept on disk.
    """
    if STORE.exists():
        with np.load(STORE) as kept:
            return kept["z"], kept["gully"], kept["crag"]
    rng = np.random.default_rng(4)
    line = np.arange(-HALF, HALF + 1, STEP)
    y, x = np.meshgrid(line, line, indexing="ij")
    r, a = np.hypot(x, y), np.arctan2(y, x)
    bent = a + 0.09 * noise2(x / 1500 + 20, y / 1500 + 20, 17, 4) + 0.018 * noise2(x / 320 + 20, y / 320 + 20, 18, 3)
    lean = r * (1 + 0.035 * noise2(np.cos(a) * 1.4 + 9, np.sin(a) * 1.4 + 9, 5, 3))
    rim = np.exp(-(((r - 400) / 260) ** 2)) * 42 * noise2(np.cos(a) * 2.6 + 5, np.sin(a) * 2.6 + 5, 21, 4)
    far = np.clip(r / 2000, 0.1, 1)
    fine = np.clip((r - 300) / 900, 0.15, 1)
    ribs = 55 * _around(bent, r, 9, 8, 2600, 4) * far
    ribs += 30 * (0.35 - np.abs(_around(bent, r, 24, 9, 1500))) * fine + 13 * (0.35 - np.abs(_around(bent, r, 62, 10, 700))) * fine
    rough = 26 * noise2(x / 700 + 40, y / 700 + 40, 3) * far + 7 * noise2(x / 130 + 40, y / 130 + 40, 13, 4) * fine
    bowl = np.hypot(x - 1500, y + 1500)
    crater = -190 * np.exp(-((bowl / 330) ** 2)) + 95 * np.exp(-(((bowl - 520) / 210) ** 2)) * np.clip((r - 1900) / 500, 0, 1)
    start = profile(lean) + rim + ribs + rough + crater
    z = _wear(start, rng)
    top = np.clip((r - 450) / 1500, 0, 1)
    z = start + (z - start) * (0.3 + 0.7 * top)
    near = _soft(z, 6)
    gully = np.clip((_soft(z, 90) - z) / 13, -1, 1)
    crag = np.clip((z - near) / 2.2, -1, 1)
    edge = np.clip((HALF - np.maximum(np.abs(x), np.abs(y))) / 900, 0, 1)
    z = profile(r) + (z - profile(r)) * _ease(edge)
    STORE.parent.mkdir(exist_ok=True)
    kept = [q.astype(np.float32) for q in (z, gully, crag)]
    np.savez(STORE, z=kept[0], gully=kept[1], crag=kept[2])
    return kept


@functools.lru_cache(maxsize=None)
def _coat(rock, wood, snow, rough, shadow, wind):
    """Bare lava above, forest below and snow where the mesh says so. Shadows of clouds drift across it all.

    Returns the material and the socket that moves the shadows.
    """
    n = Nodes("fuji")
    z = n.add("SeparateXYZ", {"Vector": n.add("TexCoord").outputs["Object"]}).outputs[2]
    here = n.add("TexCoord").outputs["Object"]
    lava = n.mix(n.ramp(n.noise(here, 0.004, 6.0, 0.65), 0.35, 0.68), rgb(rock[0]), rgb(rock[1]))
    trees = n.mix(n.ramp(n.noise(here, 0.0035, 10.0, 0.78), 0.4, 0.62), rgb(wood[0]), rgb(wood[1]))
    line = n.math("ADD", z, n.math("MULTIPLY", n.noise(here, 0.002, 6.0, 0.6), 1100.0))
    color = n.mix(n.ramp(line, 2150.0, 2750.0), trees, lava)
    cover = n.add("Attribute", attribute_name="snow").outputs["Fac"]
    fine = n.math("ADD", cover, n.math("MULTIPLY", n.math("SUBTRACT", n.noise(here, 0.02, 5.0, 0.7), 0.5), 0.55))
    color = n.mix(n.ramp(fine, 0.4, 0.6), color, rgb(snow))
    crag = n.add("Attribute", attribute_name="crag").outputs["Fac"]
    color = n.mix(n.math("MULTIPLY", n.ramp(crag, -0.1, -0.9), 0.35), color, rgb("#2b3040"))
    pass_ = n.add("CombineXYZ", {"X": 0.0})
    moved = n.add("VectorMath", {0: n.add("NewGeometry").outputs["Position"], 1: pass_.outputs[0]}, operation="SUBTRACT").outputs[0]
    cloud = n.ramp(n.noise(moved, 0.00042, 4.0, 0.5), 0.5, 0.66)
    color = n.mix(n.math("MULTIPLY", cloud, shadow), color, rgb("#26355a"), "MULTIPLY")
    bump = n.add("Bump", {"Height": n.noise(here, 0.018, 9.0, 0.75), "Strength": rough, "Distance": 11.0}).outputs[0]
    return n.finish(n.add("BsdfDiffuse", {"Color": color, "Normal": bump}).outputs[0]), pass_.inputs[0]


@functools.lru_cache(maxsize=None)
def forest(colors=("#16290f", "#35531f", "#64783a"), crown=9.0):
    """Wooded hills seen from far away. crown is the width of a treetop in metres."""
    n = Nodes("forest")
    here = n.add("NewGeometry").outputs["Position"]
    cell = n.add("TexVoronoi", {"Vector": here, "Scale": 1 / crown, "Randomness": 1.0})
    own = n.add("SeparateColor", {"Color": cell.outputs["Color"]}).outputs[0]
    color = n.mix(own, rgb(colors[0]), rgb(colors[1]))
    color = n.mix(n.ramp(n.noise(here, 0.25 / crown, 6.0, 0.65), 0.45, 0.68), color, rgb(colors[2]))
    color = n.mix(n.ramp(cell.outputs["Distance"], 0.35, 0.8), color, rgb("#0b1508"))
    round_ = n.math("SUBTRACT", 1.0, cell.outputs["Distance"])
    bump = n.add("Bump", {"Height": round_, "Strength": 0.7, "Distance": crown * 0.5}).outputs[0]
    return n.finish(n.add("BsdfDiffuse", {"Color": color, "Normal": bump}).outputs[0])


def mountain(stage, at=(0, 20000), turn=0.0, snowline=2500.0, soft=520.0, rock=("#4a4048", "#6d5a58"), wood=("#24352c", "#3d4a38"), snow="#f3f6fb", rough=0.8, shadow=0.55, wind=60.0):
    """Place the mountain, seen from the origin, which lies on its lowest slope. snowline is the height in metres above which more than half is white.
    wind is how fast the shadows of clouds cross it, in metres a second."""
    z, gully, crag = shape()
    line = np.arange(-HALF, HALF + 1, STEP)
    y, x = np.meshgrid(line, line, indexing="ij")
    north, east = np.gradient(z, STEP)
    steep = np.hypot(north, east)
    patch = noise2(x / 900 + 70, y / 900 + 70, 12, 5)
    cover = 0.5 + (z - snowline) / soft * 0.5 + gully * 0.5 - np.clip(crag, 0, 1) * 0.42 * np.clip((snowline + 1500 - z) / 900, 0.25, 1) + patch * 0.35 - np.clip(steep - 0.72, 0, 1) * 1.0
    n = len(line)
    a = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
    faces = np.stack([a, a + 1, a + n + 1, a + n], 1)
    back = x * math.sin(math.radians(turn)) + y * math.cos(math.radians(turn))
    faces = faces[back.ravel()[a] < 900]
    coat, drift = _coat(rock, wood, snow, rough, shadow, wind)
    stage.ticks.append(lambda t: setattr(drift, "default_value", wind * t))
    mesh = mesh_from_arrays("fuji", np.stack([x, y, z], -1).reshape(-1, 3), faces, [coat], None, True)
    mesh.attributes.new("snow", "FLOAT", "POINT").data.foreach_set("value", np.clip(cover, 0, 1).astype(np.float32).ravel())
    mesh.attributes.new("crag", "FLOAT", "POINT").data.foreach_set("value", crag.astype(np.float32).ravel())
    turns = np.linspace(0, 2 * math.pi, 361)
    away = math.hypot(at[0], at[1])
    end, here = 0.82 * away, float(profile(away)) + 30
    rings = np.geomspace(HALF * 1.0, end, 60)
    g, t = np.meshgrid(rings, turns, indexing="ij")
    sx, sy = g * np.cos(t), g * np.sin(t)
    sz = profile(g) + 90 * noise2(sx / 2500 + 60, sy / 2500 + 60, 31) * np.clip((g - 8000) / 2500, 0, 1) - 4 - (profile(end) - here + 70) * np.clip((g - 8000) / (end - 8000), 0, 1) ** 2
    m = len(turns)
    b = (np.arange(len(rings) - 1)[:, None] * m + np.arange(m - 1)).ravel()
    skirt = mesh_from_arrays("foothills", np.stack([sx, sy, sz], -1).reshape(-1, 3), np.stack([b, b + m, b + m + 1, b + 1], 1), [coat], None, True)
    keep = np.hypot(sx, sy).reshape(-1)
    skirt.attributes.new("snow", "FLOAT", "POINT").data.foreach_set("value", np.zeros(len(keep), np.float32))
    return [place(part, (at[0], at[1], -here), turn) for part in (mesh, skirt)]


def _puffs(width, height, seed, light, cover, bright, shade):
    """Paint a bank of cumulus as an array of colour and cover, lit from the direction light."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:height, :width].astype(float)
    picture = np.zeros((height, width, 4), np.float32)
    level = height * (0.42 + 0.2 * noise2(np.arange(width) / width * 7 + 3, np.zeros(width) + 2, seed, 4))
    count = int(cover * width / 4)
    order = np.sort(rng.uniform(0, 1, count))
    light = np.asarray(light, float) / np.linalg.norm(light)
    for u in order:
        x = rng.uniform(0, width)
        size = height * rng.uniform(0.05, 0.17) * (0.7 + 0.5 * u)
        y = level[int(x)] + (u - 0.15) * height * 0.42 + rng.normal(0, height * 0.03)
        x0, x1, y0, y1 = (int(v) for v in (max(x - size * 1.5, 0), min(x + size * 1.5, width), max(y - size * 1.2, 0), min(y + size * 1.2, height)))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        a, b = (xx[y0:y1, x0:x1] - x) / (size * 1.35), (yy[y0:y1, x0:x1] - y) / size
        crinkle = noise2(xx[y0:y1, x0:x1] / height * 26 + seed, yy[y0:y1, x0:x1] / height * 26 + u * 3, seed + 1, 5)
        d = np.sqrt(a * a + b * b) + 0.2 * crinkle
        thick = np.clip((1 - d) / 0.75, 0, 1)
        thick = thick * thick * (3 - 2 * thick) * 0.85
        up = np.sqrt(np.clip(1 - np.minimum(d, 1) ** 2, 0, 1))
        glow = np.clip((a * light[0] - b * light[2] + up * -light[1]) * 0.6 + 0.42 - crinkle * 0.3, 0, 1)
        color = np.array(shade) + (np.array(bright) - np.array(shade)) * glow[..., None]
        old = picture[y0:y1, x0:x1]
        old[..., :3] = old[..., :3] * (1 - thick[..., None]) + color * thick[..., None]
        old[..., 3] = old[..., 3] * (1 - thick) + thick
    fade = np.clip(yy / (height * 0.1), 0, 1) * _ease(np.clip((height - 1 - yy) / (height * 0.42), 0, 1)) * np.clip(np.minimum(xx, width - 1 - xx) / (width * 0.05), 0, 1)
    picture[..., :3] /= np.maximum(picture[..., 3:], 1e-4)
    picture[..., 3] *= fade
    return picture


def _hang(name, coat, at, width, height):
    corners = np.array([[-width / 2, 0, -height / 2], [width / 2, 0, -height / 2], [width / 2, 0, height / 2], [-width / 2, 0, height / 2]])
    return place(mesh_from_arrays(name, corners, [[0, 1, 2, 3]], [coat], uv=[[0, 0], [1, 0], [1, 1], [0, 1]]), at)


def _veil(n, color, share, strength):
    share = n.math("MULTIPLY", share, n.add("LightPath").outputs["Is Camera Ray"])
    glow = n.add("Emission", {"Color": color, "Strength": strength}).outputs[0]
    return n.finish(n.add("MixShader", {0: share, 1: n.add("BsdfTransparent").outputs[0], 2: glow}).outputs[0])


def cloud_belt(stage, at, width, height, light=(0.5, -0.6, 0.6), seed=0, cover=1.0, bright=(1.0, 0.98, 0.95), shade=(0.5, 0.57, 0.68), strength=1.0, dense=1.0, speed=24.0, boil=0.05):
    """Hang a bank of cloud in front of the mountain. It faces -y, drifts at speed metres a second and billows."""
    picture = _puffs(2048, int(2048 * height / width), seed, light, cover, bright, shade)
    h, w = picture.shape[:2]
    image = bpy.data.images.new(f"cloud {seed}", w, h, alpha=True, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image.pixels.foreach_set(picture[::-1].astype(np.float32).ravel())
    image.pack()
    n = Nodes("cloud belt")
    where = n.add("TexCoord").outputs["UV"]
    stretched = n.add("VectorMath", {0: where, 1: (width / height, 1.0, 1.0)}, operation="MULTIPLY").outputs[0]
    puff = n.add("TexNoise", {"Vector": stretched, "Scale": 5.0, "Detail": 5.0, "Roughness": 0.6}, noise_dimensions="4D")
    push = n.add("VectorMath", {0: puff.outputs["Color"], 1: (0.5, 0.5, 0.5)}, operation="SUBTRACT").outputs[0]
    push = n.add("VectorMath", {0: push, 1: (0.05 * height / width, 0.09, 0.0)}, operation="MULTIPLY").outputs[0]
    seen = n.add("TexImage", {"Vector": n.add("VectorMath", {0: where, 1: push}, operation="ADD").outputs[0]}, extension="CLIP")
    seen.image = image
    coat = _veil(n, seen.outputs[0], n.math("MULTIPLY", seen.outputs[1], dense), strength)
    time = puff.inputs["W"]
    stage.ticks.append(lambda t: setattr(time, "default_value", seed + boil * t))
    obj = _hang("cloud belt", coat, at, width, height)
    return stage.move(obj, lambda t: ((at[0] + speed * t, at[1], at[2]), 0.0))


def snow_banner(stage, at, width=1500.0, height=620.0, color="#ffffff", strength=0.95, dense=0.95, speed=0.09):
    """Let the wind blow loose snow off the summit. at is the edge that it leaves, and it streams towards +x."""
    n = Nodes("cloud of snow")
    u, v, _ = n.add("SeparateXYZ", {"Vector": n.add("TexCoord").outputs["UV"]}).outputs
    shift = n.add("Value").outputs[0]
    along = n.math("SUBTRACT", u, shift)
    where = n.add("CombineXYZ", {"X": n.math("MULTIPLY", along, 3.2), "Y": n.math("MULTIPLY", v, 3.6), "Z": n.math("MULTIPLY", shift, 1.4)}).outputs[0]
    wisp = n.ramp(n.noise(where, 2.0, 8.0, 0.62, 0.6), 0.4, 0.72)
    middle = n.math("ADD", 0.26, n.math("MULTIPLY", n.math("POWER", u, 0.8), 0.24))
    wide = n.math("ADD", 0.045, n.math("MULTIPLY", u, 0.2))
    off = n.math("DIVIDE", n.math("SUBTRACT", v, middle), wide)
    body = n.math("EXPONENT", n.math("MULTIPLY", n.math("MULTIPLY", off, off), -1.0))
    ends = n.math("MULTIPLY", n.ramp(u, 0.0, 0.1), n.ramp(u, 1.0, 0.25))
    share = n.math("MULTIPLY", n.math("MULTIPLY", wisp, body), n.math("MULTIPLY", ends, dense))
    coat = _veil(n, rgb(color), share, strength)
    stage.ticks.append(lambda t: setattr(shift, "default_value", speed * t))
    return _hang("cloud of snow", coat, (at[0] + width / 2, at[1], at[2] + height * 0.24), width, height)


def summit(at, side=0.0):
    """Return a point just in front of the summit of a mountain placed at the same spot. side moves it to the right."""
    return at[0] + side, at[1] - 700.0, 3745.0 - float(profile(math.hypot(*at))) - 30
