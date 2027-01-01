"""Build a whole scene from a sheet in the scenes folder.

A sheet names the lens, the light, the materials, the plants and the lines, then lists the
pieces to add. Positions are either metres or, when the sheet says "traced": true, pixels
in a 1080 x 1920 reference picture. A traced position can also be an object:
{"x": 540, "y": 900, "z": 2} is at height z behind that pixel,
{"x": 540, "y": 900, "depth": 150} is 150 metres away along the view, and
{"m": [1, 80, 0]} is in metres.
"""

from __future__ import annotations

import inspect
import json
import math
from pathlib import Path as File

import numpy as np

from . import assets, materials, rolling
from .geometry import Part, Path, noise2, place, terrain, text
from .kit import birds, buildings, homes, nature, people, rail, site, street, vehicles
from .kit.people import stroll
from .stage import Finish, Lens

FOLDER = File(__file__).resolve().parent.parent / "scenes"
PIECES = {}


def names():
    """Return the scenes that have a sheet."""
    return sorted(f.stem for f in FOLDER.glob("*.json"))


def piece(function):
    """Register a kind of thing a sheet can add."""
    PIECES[function.__name__.rstrip("_")] = function
    return function


def frozen(value):
    """Turn lists into tuples so that materials can be reused."""
    return tuple(frozen(v) for v in value) if isinstance(value, list) else value


def inside(points, outline):
    """Return which x-y points lie inside an outline."""
    x, y = points[:, 0], points[:, 1]
    hit = np.zeros(len(points), bool)
    outline = [tuple(q) for q in outline]
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        cross = (ay > y) != (by > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            hit ^= cross & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
    return hit


class Scene:
    """A sheet being built. Pieces use it to find positions, materials, plants and lines."""

    def __init__(self, stage, sheet):
        self.stage, self.sheet = stage, sheet
        self.traced = sheet.get("traced", False)
        self.rng = np.random.default_rng(sheet.get("seed", 0))
        self.made, self.plants, self.lines, self.trains = {}, {}, {}, []
        self.lens = self._lens(sheet["lens"])
        stage.lens = self.lens
        self._light(sheet)
        stage.finish = Finish(**sheet.get("finish", {}))

    def _lens(self, spec):
        eye = np.array(spec["eye"], float)
        down, turn = math.radians(spec.get("down", 0)), math.radians(spec.get("turn", 0))
        target = eye + 100 * np.array([math.sin(turn) * math.cos(down), math.cos(turn) * math.cos(down), -math.sin(down)])
        if "target" in spec:
            target = np.array(spec["target"], float)
        lens = Lens(eye=tuple(eye), target=tuple(target), focus=tuple(spec.get("focus", eye + (target - eye) * 0.85)), field=spec["field"], aperture=spec.get("aperture", 1.0), tilt=spec.get("tilt", 0.0), swing=spec.get("swing", 0.0), shift=tuple(spec.get("shift", (0, 0))), ring=spec.get("ring", 0.3), plain=spec.get("plain", False))
        self.lens = lens
        if "blur" in spec:
            samples = [(self.spot(q), wide) for q, wide in spec["blur"]]
            lens.tune(spec["aperture"], samples) if "aperture" in spec else lens.solve(samples)
        return lens

    def _light(self, sheet):
        sky = sheet.get("sky", {})
        if "photo" in sky:
            self.stage.sky_photo(sky["photo"], sky.get("strength", 1.0), sky.get("turn", 0.0), sky.get("size", "2k"), sky.get("seen", 1.0), sky.get("brightest", 4.0))
        elif sky:
            self.stage.sky(sky["top"], sky["horizon"], sky.get("strength", 1.0), seen=sky.get("seen", 1.0))
        self.stage.air, self.stage.mirror = sheet.get("air"), sheet.get("mirror", False)
        if "sun" in sheet:
            self.stage.sun(**sheet["sun"])

    def spot(self, value, lift=0.0):
        """Return a position in metres."""
        if isinstance(value, dict):
            if "m" in value:
                q = np.array([*value["m"], 0.0][:3], float)
            elif "depth" in value:
                q = self.lens.at_depth(value["x"], value["y"], value["depth"])
            else:
                q = self.lens.ground(value["x"], value["y"], value.get("z", 0.0))
        elif self.traced:
            q = self.lens.ground(value[0], value[1], value[2] if len(value) > 2 else 0.0)
        else:
            q = np.array([*value, 0.0][:3], float)
        return np.array([q[0], q[1], q[2] + lift])

    def spots(self, area, count, z=0.0):
        """Sprinkle positions evenly over an outline, or over the picture of it when traced."""
        if area and isinstance(area[0], dict):
            return np.array([self.spot(q, z) for q in area])
        box = np.array(area, float)
        q = self.rng.uniform(box.min(0), box.max(0), (count * 4, 2))
        q = q[inside(q, area)][:count]
        return np.array([self.spot((*v, z)) for v in q])

    def material(self, value):
        """Return a material by name, by recipe, or a plain weathered paint from a colour."""
        key = json.dumps(value, sort_keys=True)
        if key not in self.made:
            if isinstance(value, str):
                named = self.sheet.get("materials", {}).get(value)
                self.made[key] = self.material(named) if named is not None else materials.enamel(value, 0.45, 0.45)
            else:
                recipe = {k: frozen(v) for k, v in value.items()}
                kind = next(k for k in ("photo", "enamel", "paint", "matte", "light", "lit_windows", "foliage", "ground", "wet_road") if k in recipe)
                first = recipe.pop(kind)
                if kind in ("light", "lit_windows"):
                    self.made[key] = getattr(materials, kind)(*first)
                else:
                    self.made[key] = getattr(materials, kind)(first, **recipe)
        return self.made[key]

    def plant(self, name):
        """Return the meshes of a named plant from the sheet's plants list."""
        if name not in self.plants:
            recipe = {k: frozen(v) for k, v in self.sheet["plants"][name].items()}
            kind, count = recipe.pop("kind"), recipe.pop("count", 4)
            if kind == "model":
                self.plants[name] = assets.model(recipe["name"])
            else:
                self.plants[name] = [getattr(nature, kind)(k + recipe.get("first", 0), **{a: b for a, b in recipe.items() if a != "first"}) for k in range(count)]
        return self.plants[name]

    def line(self, value):
        """Return a path by name or through a list of positions."""
        if isinstance(value, str):
            if value not in self.lines:
                self.lines[value] = self.line(self.sheet["lines"][value])
            return self.lines[value]
        smooth = True
        if isinstance(value, dict):
            smooth, value = value.get("smooth", True), value["through"]
        return Path([tuple(self.spot(q)) for q in value], smooth=smooth)

    def facing(self, along, at):
        """Return the direction of a named line nearest to a place, so things can line up with it."""
        if along is None:
            return 0.0
        path = self.line(along)
        return float(path.heading(self.near(path, at)))

    def near(self, line, value):
        """Return how far along a line a position lies. Numbers are taken as metres."""
        if isinstance(value, (int, float)):
            return float(value)
        at = self.spot(value)
        return float(line.distance[np.argmin(np.linalg.norm(line.points[:, :2] - at[:2], axis=1))])


@piece
def ground(s, area, material, top=0.0, bottom=-0.6):
    """A flat field, road or yard with the given outline."""
    p = Part("ground")
    p.deck([tuple(s.spot(q)[:2]) for q in area], bottom, top, s.material(material))
    p.object()


@piece
def strip(s, line, width, material, lift=0.03):
    """A ditch, path or painted mark along a line."""
    p = Part("strip")
    p.ribbon(s.line(line).points, width, s.material(material), lift)
    p.object()


@piece
def section(s, line, shape, material, smooth=False):
    """Any cross-section pulled along a line: a bank, kerb, wall or gutter."""
    p = Part("section")
    p.sweep(s.line(line).points, [tuple(q) for q in shape], s.material(material), smooth)
    p.object()


@piece
def grass(s, area, count, height, width=0.02, colors=("#a98f60", "#dcc490", "#f6e8c4"), lean=0.6, blades=5, spread=0.12, patches=0.0, patch=6.0, clear=(), seed=0):
    """Short grass. patches thins it out in natural drifts, clear keeps it off strips."""
    q = s.spots(area, count)
    if patches:
        n = noise2(q[:, 0] / patch, q[:, 1] / patch, seed + 5)
        q = q[s.rng.random(len(q)) < np.clip(1 - patches * (0.5 - n * 1.6), 0, 1)]
    for line, wide in clear:
        path = s.line(line)
        gap = np.full(len(q), np.inf)
        for at in path.points[::2]:
            gap = np.minimum(gap, np.hypot(q[:, 0] - at[0], q[:, 1] - at[1]))
        q = q[gap > wide / 2]
    nature.grass(q, height, width, frozen(list(colors)), seed, lean, blades, spread)


@piece
def scatter(s, plant, area, count=1, size=(0.7, 1.3), sink=0.05, z=0.0, patches=0.0, patch=5.0, flat=False, seed=0, wind=0.0):
    """Copies of a plant or rock. patches gathers them into natural groups, wind sways them by some degrees."""
    q = s.spots(area, count, z)
    if patches:
        n = noise2(q[:, 0] / patch + 40, q[:, 1] / patch, seed + 9)
        q = q[s.rng.random(len(q)) < np.clip(0.5 + n * 3 * patches, 0, 1)]
    if flat:
        nature.scatter_flat(s.plant(plant), q, scale=tuple(size), seed=seed)
    else:
        for made in nature.scatter(s.plant(plant), q, tuple(size), seed, sink):
            if wind:
                s.stage.sway(made, wind)


@piece
def plant(s, plant, at, size=1.0, turn=None, which=None, wind=0.0):
    """One plant or model at a place."""
    meshes = s.plant(plant)
    mesh = meshes[s.rng.integers(len(meshes)) if which is None else which]
    made = place(mesh, tuple(s.spot(at)), s.rng.uniform(0, 360) if turn is None else turn, size)
    if wind:
        s.stage.sway(made, wind)


@piece
def ridge(s, depth, crest, colors, foot=0.0, rough=10.0, haze="#8a9da0", mist=0.02, woods=None, scale=9.0):
    """A hill whose skyline follows points in the picture. woods covers it with trees."""
    unit = 960 / math.tan(math.radians(s.lens.field / 2)) / depth
    xs, ys = np.array(crest, float).T
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]

    def hill(x, y):
        px = 540 + (x * depth / np.maximum(y, 1)) * unit
        top = s.lens.at_depth(540, 0, depth)[2] - np.interp(px, xs, ys) / unit
        rise = np.clip((y - depth * 0.72) / (depth * 0.28), 0, 1)
        return (top - foot) * rise**0.8 + rough * 0.35 * noise2(x, y, 5, scale=depth / 22) * rise * (1 - 0.6 * rise)

    terrain("hill", -depth * 0.32, depth * 0.32, depth * 0.7, depth, depth / 180, hill, materials.matte(frozen(colors), depth / scale, haze, mist))
    if woods:
        meshes = [m for name in woods["plants"] for m in s.plant(name)]
        side = woods.get("side", 0.3) * depth
        nature.scatter(meshes, nature.spread(-side, side, depth * 0.725, depth * 0.99, woods["count"], 4, hill), tuple(woods.get("size", (0.7, 1.2))), 4, 1.0)


@piece
def track(s, line, reach=None, lift=0.0, **options):
    """Railway track with loose ballast near the lens."""
    path = s.line(line)
    if reach:
        reach = sorted(s.near(path, q) for q in reach)
    if options.get("sleepers") in s.sheet.get("materials", {}):
        options["sleepers"] = s.material(options["sleepers"])
    raised = Path([(*q[:2], q[2] + lift) for q in path.points], smooth=False)
    rail.track(raised, reach=reach, **{k: frozen(v) for k, v in options.items()}).object()


@piece
def train(s, train, line, front, speed=8.0, lift=0.0, reverse=False, changes=None, brake=None, lamps=()):
    """A train from the trains folder with its nose at front. brake makes it stop there after that many seconds.

    lamps lights lamps on the first car, each with a place from its middle, a color, a power and a size.
    """
    path = s.line(line)
    start = s.near(path, front)
    for k, (offset, turned, body, extra) in enumerate(rolling.train(train, **(changes or {}))):
        parts = [place(m, (0, 0, 0)) for m in (body, extra) if m is not None]
        s.trains += parts
        for item in lamps if k == 0 else ():
            s.stage.lamp(obj=parts[0], **item)
        for obj in parts:

            def motion(t, offset=offset, turned=turned):
                way = -1 if reverse else 1
                gone = speed * t if brake is None else -speed * max(brake - t, 0) ** 2 / (2 * brake)
                at, heading = path.pose(start + way * (gone + offset), 14.0)
                return (at[0], at[1], at[2] + lift), heading + (180 if reverse else 0) + (180 if turned else 0)

            s.stage.move(obj, motion)


@piece
def traffic(s, line, cars, speed=8.0, lift=0.02):
    """Cars driving along a line. Each has a place, a color and optionally tall or taxi."""
    path = s.line(line)
    for car in cars:
        car = dict(car)
        start = s.near(path, car.pop("at"))
        obj = place(vehicles.car(car.pop("color"), **car).mesh())

        def motion(t, start=start):
            at, heading = path.pose(start + speed * t, 2.6)
            return (at[0], at[1], at[2] + lift), heading

        s.stage.move(obj, motion)


@piece
def home(s, blocks, at, turn=0.0, scale=1.0, seed=0):
    """A house made of blocks. See mini.kit.homes."""
    table = {name: s.material(name) for name in s.sheet.get("materials", {}) if any(f'"{name}"' in json.dumps(b) for b in blocks)}
    place(homes.home(blocks, table, seed).mesh(), tuple(s.spot(at)), turn, scale)


@piece
def village(s, area, count, walls, roofs, wide=(6.0, 9.5), high=(4.0, 5.8), turn=(-20, 30), seed=0):
    """A crowd of simple houses for the background."""
    rng = np.random.default_rng(seed)
    for k, at in enumerate(s.spots(area, count)):
        w, d, h = rng.uniform(*wide), rng.uniform(5.0, 7.5), rng.uniform(*high)
        cover = ("tile", "sheet", "slate")[rng.integers(3)]
        openings = [{"side": side, "at": x, "z": h * 0.62, "size": [1.4, 1.1]} for side in ("front", "left") for x in np.linspace(-0.3, 0.3, 2) * (w if side == "front" else d)]
        block = {"area": [-w / 2, w / 2, -d / 2, d / 2], "walls": [[h * 0.45, walls[(k * 2) % len(walls)]], [h, walls[k % len(walls)]]], "windows": openings, "roof": {"kind": "hip" if k % 3 else "gable", "cover": cover, "color": roofs[(k * 3) % len(roofs)], "rise": rng.uniform(1.2, 2.0), "gable": walls[k % len(walls)]}}
        place(homes.home([block], {}, seed + k).mesh(), tuple(at), rng.uniform(*turn))


def ragged(outline, wobble=0.12, step=0.25, seed=0):
    """Return an outline with uneven edges, for stains, patches and torn sheets."""
    rng = np.random.default_rng(seed)
    q = np.asarray(outline, float)
    out = []
    for a, b, c, d in zip(np.roll(q, 1, 0), q, np.roll(q, -1, 0), np.roll(q, -2, 0)):
        n = max(3, int(np.linalg.norm(c - b) / step))
        t = np.arange(n)[:, None] / n
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
    out = np.concatenate(out)
    turn = np.linspace(0, 2 * np.pi, len(out), endpoint=False)
    noise = sum(np.cos(turn[:, None] * k + rng.uniform(0, 7, 2)) * rng.normal(0, 1, 2) / k for k in range(2, 9))
    return out + noise * wobble * 0.5


@piece
def patch(s, area, z, material, wobble=0.12, step=0.25, thick=0.012, seed=0):
    """A stain, puddle or loose sheet with uneven edges."""
    p = Part("patch")
    p.deck([tuple(q) for q in ragged([s.spot((*q, z))[:2] for q in area], wobble, step, seed)], z, z + thick, s.material(material))
    p.object()


@piece
def canopy(s, area, posts, height=3.9, thick=0.3, top="#d8ccb4", edge="#5f2a1c", under="#4a443e", post="#1f1a1c", rim="#e6ddc9", seam=2.4, along=None, braces=True):
    """A platform roof with a raised rim, sheet joints, a deep edge and braced posts."""
    p = Part("canopy")
    q = np.array([s.spot((*v, height))[:2] for v in area])
    skin, side = s.material(top), s.material(edge)
    p.deck([tuple(v) for v in q], height - thick, height - 0.02, s.material(under), side)
    p.deck([tuple(v) for v in q], height - 0.02, height + 0.03, skin)
    signed = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(q, np.roll(q, -1, 0)))
    lip, joint = s.material(rim), s.material("#8f8470")
    for a, b in zip(q, np.roll(q, -1, 0)):
        long = np.linalg.norm(b - a)
        if long < 0.1:
            continue
        way = (b - a) / long
        inward = np.array([-way[1], way[0]]) * np.sign(signed)
        c, d = a + inward * 0.07, b + inward * 0.07
        p.beam((*c, height + 0.06), (*d, height + 0.06), 0.14, lip, 0.09)
        p.beam((*(a - inward * 0.03), height - 0.17), (*(b - inward * 0.03), height - 0.17), 0.05, side, 0.34)
        for k in np.arange(1.2, long, 2.4):
            m = a + way * k - inward * 0.06
            p.beam((*m, height - 0.33), (*m, height - 0.02), 0.035, side)
    if along:
        path = s.line(along)
        far = 60.0
        low, high = q.min(0), q.max(0)
        for d in np.arange(0, path.length, seam):
            at, heading = path.pose(d)
            a = math.radians(heading + 90)
            t = np.linspace(-far, far, 480)
            ray = at[:2] + t[:, None] * (math.cos(a), math.sin(a))
            hit = inside(ray, [tuple(v) for v in q]) & (ray > low).all(1) & (ray < high).all(1)
            edges = np.flatnonzero(np.diff(np.r_[0, hit.astype(int), 0]))
            for i, j in zip(edges[::2], edges[1::2]):
                if j - i > 3:
                    p.beam((*ray[i], height + 0.032), (*ray[j - 1], height + 0.032), 0.025, joint, 0.012)
    dark = s.material(post)
    for v in posts:
        b = s.spot((*v, height))[:2]
        turn = s.facing(along, {"m": [*b]})
        with p.at((*b, 0), (0, 0, turn)):
            p.pill((0.3, 0.3, height - 0.2), (0, 0, height / 2 - 0.1), dark, 0.02)
            p.pill((0.5, 0.5, 0.06), (0, 0, 0.14), dark, 0.01)
            if braces:
                for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    p.beam((0, 0, height - 1.0), (x * 0.95, y * 0.95, height - 0.32), 0.08, dark, 0.1)
    p.object()


@piece
def paving(s, line, across, material, stone=(0.62, 0.36), gap=0.03, base="#241a14", z=0.03, start=None, stop=None, skip=(), avoid=None, seed=0):
    """Rows of real paving stones along a line. skip leaves room for rails, avoid keeps clear of (line, distance)."""
    path = s.line(line)
    rng = np.random.default_rng(seed)
    first, last = (0.0 if start is None else s.near(path, start)), (path.length if stop is None else s.near(path, stop))
    p = Part("paving")
    mid = (across[0] + across[1]) / 2
    p.sweep(path.offset(mid).points, [(-(across[1] - across[0]) / 2, z - 0.035), ((across[1] - across[0]) / 2, z - 0.035)], s.material(base))
    mats = [s.material(m) for m in (material if isinstance(material, list) else [material])]
    other = s.line(avoid[0]).points[:, :2] if avoid else None
    walls = [across[0], *(k + e for k in skip for e in (-0.05, 0.05)), across[1]]
    for row, d in enumerate(np.arange(first, last, stone[1])):
        at, heading = path.pose(d, 0.5)
        with p.at(tuple(at), (0, 0, heading)):
            for x0, x1 in zip(walls[::2], walls[1::2]):
                count = max(1, round((x1 - x0) / stone[0]))
                cuts = np.linspace(x0, x1, count + 1)
                if count > 1:
                    cuts[1:-1] += (0.25 if row % 2 else -0.25) * stone[0] + rng.normal(0, 0.03, count - 1)
                for u, v in zip(cuts, cuts[1:]):
                    middle, w = (u + v) / 2, v - u
                    side = math.radians(heading)
                    where = np.array([at[0] + math.sin(side) * middle, at[1] - math.cos(side) * middle])
                    if other is not None and np.linalg.norm(other - where, axis=1).min() < avoid[1]:
                        continue
                    p.box((stone[1] - gap, w - gap, 0.06), (0, -middle, z - 0.03 + rng.normal(0, 0.004)), mats[rng.integers(len(mats))], 0.012, (rng.normal(0, 0.4), rng.normal(0, 0.4), rng.normal(0, 0.5)))
    p.object()


@piece
def street_rails(s, line, gauge=1.435, color="#9a7a66", z=0.03):
    """Grooved tram rails set flush in a street."""
    path = s.line(line)
    p = Part("street rails")
    steel, groove = materials.enamel(color, 0.24, 0.5, "#4a2f20", metal=0.9, coat=0.0), s.material("#120d0b")
    for side in (-1, 1):
        q = path.offset(side * gauge / 2).points
        p.sweep(q, [(-0.09, z - 0.03), (-0.09, z + 0.012), (0.09, z + 0.012), (0.09, z - 0.03)], steel)
        p.sweep(path.offset(side * (gauge / 2 - 0.035)).points, [(-0.022, z + 0.0135), (0.022, z + 0.0135)], groove)
    p.object()


@piece
def marks(s, lines, material, width=0.15, z=0.04):
    """Painted lines on a road."""
    p = Part("marks")
    for item in lines:
        points, wide = (item["through"], item.get("width", width)) if isinstance(item, dict) else (item, width)
        q = [s.spot((*v, z)) for v in points]
        p.ribbon(np.array(q) if len(q) == 2 else Path([tuple(v) for v in q]).points, wide, s.material(material))
    p.object()


@piece
def fence(s, line, height=1.1, posts=1.5, bars=0.13, rails=2, color="#4a4038", radius=0.02, z=0.0):
    """A railing with thin upright bars, or plain rails when bars is 0."""
    path = s.line(line)
    p = Part("fence")
    metal = s.material(color)
    for d in np.arange(0, path.length + 0.01, posts):
        a = path.point(min(d, path.length))
        p.cylinder(radius * 1.6, height, (a[0], a[1], a[2] + z + height / 2), metal, segments=10)
    points = path.points[:: max(1, len(path.points) // 60)]
    points = np.r_[points, path.points[-1:]]
    for k in range(rails):
        p.tube(points + (0, 0, z + height * (1 - k / max(1, rails - 1) * 0.85) - 0.02), radius, metal, 8)
    if bars:
        for d in np.arange(bars, path.length, bars):
            a = path.point(d)
            p.cylinder(radius * 0.5, height * 0.85, (a[0], a[1], a[2] + z + height * 0.56), metal, segments=6)
    p.object()


@piece
def wall(s, line, height, thick=0.5, material="#9a9896", rib=0.0, cap=None):
    """An upright wall along a line, with optional ribs and a cap."""
    path = s.line(line)
    p = Part("wall")
    skin = s.material(material)
    w = thick / 2
    p.sweep(path.points, [(-w, 0), (-w, height), (w, height), (w, 0)], skin)
    if rib:
        for d in np.arange(0, path.length, rib):
            a, heading = path.pose(d)
            p.box((0.16, thick + 0.24, height), (a[0], a[1], a[2] + height / 2), skin, 0.02, (0, 0, heading))
    if cap:
        p.sweep(path.points, [(-w - 0.06, height), (-w - 0.06, height + 0.1), (w + 0.06, height + 0.1), (w + 0.06, height)], s.material(cap))
    p.object()


@piece
def parts(s, items, at=None, turn=0.0, scale=1.0, along=None):
    """Anything else, made of simple solids. Each item is [solid, options], or a group's name."""
    p = Part("parts")
    items = s.sheet["groups"][items] if isinstance(items, str) else items
    turn += s.facing(along, at)
    origin = tuple(s.spot(at)) if at is not None else (0, 0, 0)
    with p.at(origin, (0, 0, turn), scale):
        for solid, options in items:
            options = {k: frozen(v) for k, v in options.items()}
            options["material"] = s.material(options["material"] if not isinstance(options["material"], tuple) else list(options["material"]))
            if solid == "words":
                with p.at(options.pop("at"), options.pop("rot", (90, 0, 0))):
                    text(p, options["value"], options["size"], options["material"], options.get("depth", 0.02))
            else:
                getattr(p, solid)(**options)
    p.object()


@piece
def panel(s, box, depth, material, thick=1.0, bevel=0.05):
    """An upright slab that fills a rectangle of the picture at a distance."""
    x0, y0, x1, y1 = box
    a, b = s.lens.at_depth(x0, y1, depth), s.lens.at_depth(x1, y0, depth)
    p = Part("panel")
    p.slab(a[0], b[0], a[1], a[1] + thick, a[2], b[2], s.material(material), bevel)
    p.object()


@piece
def ledge(s, edge, depth, drop, top, face):
    """A window ledge close to the lens, traced across the foot of the picture."""
    (x0, y0), (x1, y1) = edge
    at = s.lens.at_depth
    a, b, c, d = at(x0, y0, depth), at(x1, y1, depth), at(x1, y1 + drop, depth - 1), at(x0 - 30, y0 + drop, depth - 1)
    p = Part("ledge")
    p.raw([a, b, c, d], [[0, 1, 2, 3], [3, 2, 1, 0]], s.material(top))
    p.raw([d, c, at(x1, 2050, depth - 2), at(x0 - 30, 2050, depth - 2)], [[0, 1, 2, 3], [3, 2, 1, 0]], s.material(face))
    p.object()


@piece
def kit(s, thing, at, turn=0.0, scale=1.0, along=None, speed=0.0, **options):
    """A ready-made thing from the kit, such as pole, cone, cabin, shed, block or car. speed drives it forwards."""
    turn += s.facing(along, at)
    for module in (site, street, buildings, vehicles, people, nature):
        if hasattr(module, thing):
            made = getattr(module, thing)(**{k: frozen(v) for k, v in options.items()})
            mesh = made.mesh() if hasattr(made, "vertices") and isinstance(made, Part) else made
            home = s.spot(at)
            obj = place(mesh, tuple(home), turn, scale)
            if speed:
                way = np.array([math.cos(math.radians(turn)), math.sin(math.radians(turn)), 0.0])
                s.stage.move(obj, lambda t: (tuple(home + way * speed * t), turn))
            return
    raise ValueError(f"The kit has no {thing}")


@piece
def crowd(s, at, seed=0, turn=None):
    """People at places. Some walk up and down, the others stand and talk."""
    people.gather(s.stage, [s.spot(q) for q in at], seed, turn)


@piece
def walk(s, people, speed=1.3):
    """People walking. Each has at, toward and optionally speed and seed, and is at the first place at time 0."""
    for k, item in enumerate(people):
        stroll(s.stage, s.spot(item["at"]), s.spot(item["toward"]), item.get("speed", speed), item.get("seed", k))


@piece
def flock(s, at, toward, kind_of="egret", **options):
    """Birds flying from one place towards another. See mini.kit.birds."""
    birds.flock(s.stage, s.spot(at), s.spot(toward), kind=kind_of, **options)


@piece
def wires(s, line, height, sag=0.3, radius=0.012, spacing=20.0):
    """An overhead wire above a line."""
    path = s.line(line)
    site.wires([tuple(path.point(d) + (0, 0, height)) for d in np.arange(0, path.length, spacing)], sag, radius).object()


@piece
def street_front(s, at, turn, length, low=9.0, high=20.0, country="Japan", glow=1.0, seed=0):
    """A row of shop buildings with lit signs. Fronts face the viewer before turning."""
    street.row(tuple(s.spot(at)), turn, length, low, high, seed, country, glow)


@piece
def street_lamps(s, line, side, spacing=18.0, start=4.0, height=7.5, reach=2.2, color="#ffe9c8", watts=350, strength=60.0):
    """Street lamps along a line. side is the distance from it, positive to the right."""
    path = s.line(line)
    mesh = street.street_lamp(height, reach, color, strength).mesh()
    beside = path.offset(side)
    for d in np.arange(start, path.length, spacing):
        at, heading = beside.pose(d)
        turn = heading + (180 if side > 0 else 0)
        place(mesh, tuple(at), turn)
        a = math.radians(turn - 90)
        s.stage.glow((at[0] + math.cos(a) * (reach + 0.2), at[1] + math.sin(a) * (reach + 0.2), at[2] + height - 0.3), color, watts, 0.18)


@piece
def lamp(s, at, color, power=30.0, size=0.25):
    """A small bright lamp that the lens turns into a clean disc."""
    s.stage.lamp(tuple(s.spot(at)), color, power, size)


@piece
def glow(s, at, color, watts, size=1.0, gloss=True):
    """Light without a visible source."""
    s.stage.glow(tuple(s.spot(at)), color, watts, size, gloss)


def sheet(name):
    """Read a scene sheet. like names a sheet to start from. without drops its items of
    the named kinds or things, and also adds items to it."""
    found = json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
    if "like" not in found:
        return found
    base = sheet(found.pop("like"))
    extra, gone = found.pop("also", []), found.pop("without", [])
    base["add"] = [q for q in base["add"] if q["kind"] not in gone and q.get("thing") not in gone]
    for key, value in found.items():
        base[key] = {**base[key], **value} if isinstance(value, dict) and isinstance(base.get(key), dict) else value
    base["add"] = base["add"] + extra
    return base


def build(name, stage):
    """Build a sheet on a stage. Mistakes name the item that caused them."""
    plan = sheet(name) if isinstance(name, str) else name
    s = Scene(stage, plan)
    for number, item in enumerate(plan["add"]):
        options = {k: v for k, v in item.items() if k not in ("kind", "note")}
        kind = item.get("kind")
        if kind not in PIECES:
            raise ValueError(f"Item {number} has the unknown kind {kind!r}. Known kinds: {', '.join(sorted(PIECES))}")
        try:
            inspect.signature(PIECES[kind]).bind(s, **options)
        except TypeError as problem:
            raise ValueError(f"Item {number}, {kind}: {problem}") from problem
        PIECES[kind](s, **options)
    if plan.get("rush"):
        stage.pose(plan["rush"].get("time", 0.0))
        stage.rush(plan["rush"]["way"], s.trains)
        stage.movers.clear()
    return s
