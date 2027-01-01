"""Build any train or tram from a spec sheet in the trains folder.

A spec gives the shape in metres and lists what is drawn on each side. x runs from the
middle of a car towards its front, y to the left and z up from the top of the rail.
"""

import copy
import functools
import json
import math
from pathlib import Path as File

import bmesh
import mathutils
import mathutils.bvhtree
import numpy as np

from . import assets
from .geometry import Part, matrix, mesh_from_arrays
from .livery import Sheet, fingerprint
from .materials import noted, Nodes, enamel, light, paint, rgb
from .shape import _settle, rounded_rectangle

FOLDER = File(__file__).resolve().parent.parent / "trains"
FACES = ("left", "right", "front", "rear", "roof")


def spec(name):
    """Read a spec sheet."""
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def names():
    """List the spec sheets."""
    return sorted(p.stem for p in FOLDER.glob("*.json"))


def _curve(points, d):
    """Return a smooth monotone curve through (distance, value) points."""
    p = np.asarray(points, float)
    x, y = p[:, 0], p[:, 1]
    if len(p) < 3:
        return np.interp(d, x, y)
    h = np.diff(x)
    s = np.diff(y) / h
    m = np.r_[s[0], np.where(s[:-1] * s[1:] > 0, 2 * s[:-1] * s[1:] / (s[:-1] + s[1:] + 1e-12), 0), s[-1]]
    i = np.clip(np.searchsorted(x, d) - 1, 0, len(x) - 2)
    t = np.clip((d - x[i]) / h[i], 0, 1)
    return (2 * t**3 - 3 * t**2 + 1) * y[i] + (t**3 - 2 * t**2 + t) * h[i] * m[i] + (-2 * t**3 + 3 * t**2) * y[i + 1] + (t**3 - t**2) * h[i] * m[i + 1]


def outline(body, count=26):
    """Return half of the cross-section from the bottom edge over the side to the roof middle.

    The two columns are the share of the half width and the share of the height.
    """
    if "section" in body:
        return np.asarray(body["section"], float)
    low, high, top = body["bottom"], body["eaves"], body["top"]
    half, tuck, lean = body["width"] / 2, body.get("tuck", 0.0), body.get("lean", 0.0)
    power, belt = body.get("roof_power", 2.4), body.get("belt", low + (high - low) * 0.3)
    points = [(1 - tuck / half, 0.0)]
    for z in np.linspace(low, high, count)[1:]:
        inward = tuck * max(0.0, (belt - z) / (belt - low)) ** 2 if z < belt else lean * ((z - belt) / (high - belt)) ** 1.6
        points.append((1 - inward / half, (z - low) / (top - low)))
    edge = points[-1][0]
    for a in np.linspace(0, math.pi / 2, count)[1:]:
        points.append((edge * math.cos(a) ** (2 / power), (high - low + (top - high) * math.sin(a) ** (2 / power)) / (top - low)))
    return np.array(points)


class Nose:
    """How one end of a car closes."""

    def __init__(self, body, form):
        half, low, top = body["width"] / 2, body["bottom"], body["top"]
        form = form or {}
        r = form.get("corner", 0.12)
        self.length = form.get("length", max(r, 0.05))
        arc = [(r * (1 - math.cos(a)), half - r + r * math.sin(a)) for a in np.linspace(0, math.pi / 2, 9)]
        self.plan = form.get("plan") or arc + ([(self.length, half)] if self.length > r + 1e-6 else [])
        t = form.get("brow", min(r, 0.15))
        crown = [(t * (1 - math.cos(a)), top - t + t * math.sin(a)) for a in np.linspace(0, math.pi / 2, 7)]
        self.roof = form.get("roof") or crown + ([(self.length, top)] if self.length > t + 1e-6 else [])
        self.keel = form.get("keel") or [(0, low), (self.length, low)]
        self.bow = form.get("bow", 0.0)
        self.rake = form.get("rake") or [(low, 0.0), (top, 0.0)]
        self.reach = form.get("reach", max(self.length * 1.5, 0.8))
        self.half, self.low, self.top = half, low, top

    def ring(self, section, d, share=1.0):
        """Return x setback, y and z of the section at a distance from the end."""
        width = float(_curve(self.plan, np.array([d]))[0])
        high = float(_curve(self.roof, np.array([d]))[0])
        low = float(_curve(self.keel, np.array([d]))[0])
        y, z = section[:, 0] * width, low + section[:, 1] * (high - low)
        y, z = np.r_[y, -y[-2::-1]], np.r_[z, z[-2::-1]]
        if share < 1:
            middle = low + (high - low) * 0.5
            y, z = y * share, middle + (z - middle) * share
        fade = max(0.0, 1 - d / self.reach)
        back = d + (self.bow * (y / self.half) ** 2 + np.interp(z, *np.asarray(self.rake, float).T)) * fade
        return back, y, z


def _shell(car):
    """Return the vertices, faces and side of every face of a car body."""
    body = car["body"]
    section = outline(body)
    half = car["length"] / 2
    ends = car.get("ends", {})
    front, rear = Nose(body, ends.get("front")), Nose(body, ends.get("rear"))
    rings, spots = [], []

    def add(nose, d, share, sign):
        back, y, z = nose.ring(section, d, share)
        rings.append(np.c_[sign * (half - back), y, z])
        spots.append(sign * (half - d))

    def steps(nose):
        n = max(14, int(nose.length / 0.05))
        return nose.length * (np.linspace(0, 1, n + 1) ** 1.8)

    for share in np.linspace(0, 1, 12)[1:-1]:
        add(rear, 0.0, share, -1)
    for d in steps(rear):
        add(rear, d, 1, -1)
    middle = np.linspace(-half + rear.length, half - front.length, max(4, int(car["length"] / 0.5)))[1:-1]
    for x in middle:
        nose, sign = (front, 1) if x > 0 else (rear, -1)
        add(nose, half - abs(x), 1, sign)
    for d in steps(front)[::-1]:
        add(front, d, 1, 1)
    for share in np.linspace(0, 1, 12)[1:-1][::-1]:
        add(front, 0.0, share, 1)
    v = np.concatenate(rings)
    n, m = len(rings[0]), len(rings)
    i, j = np.meshgrid(np.arange(m - 1), np.arange(n), indexing="ij")
    i, j = i.ravel(), j.ravel()
    k = (j + 1) % n
    faces = np.stack([i * n + j, i * n + k, (i + 1) * n + k, (i + 1) * n + j], 1)
    a, b, c, d = (v[faces[:, q]] for q in range(4))
    normal = np.cross(c - a, d - b)
    normal /= np.linalg.norm(normal, axis=1)[:, None] + 1e-12
    centre = (a + b + c + d) / 4
    if np.mean(np.sum(normal * (centre - [0, 0, body["eaves"] * 0.6]) * [0, 1, 1], 1)) < 0:
        faces, normal = faces[:, ::-1], -normal
    side = _faces_of(normal, centre, body)
    caps = [list(range(n))[::-1], list(range((m - 1) * n, m * n))]
    under = np.abs(normal[:, 2] + 1) < 0.02
    return v, faces, side, caps, under


@functools.lru_cache(maxsize=None)
@noted
def _coat(name, paths, settings):
    """Turn livery pictures into one material with real glass."""
    settings = dict(settings)
    paths = dict(paths)
    n = Nodes("coat " + name)
    where = n.add("UVMap", uv_map="livery").outputs[0]
    place = n.add("TexCoord").outputs["Object"]

    def picture(key, data):
        node = n.add("TexImage", {"Vector": where}, extension="EXTEND", interpolation="Cubic")
        node.image = assets.image(paths[key], data)
        return node.outputs[0]

    color = picture("color", False)
    marks = n.add("SeparateColor", {"Color": picture("surface", True)})
    pane, metal, glow = marks.outputs
    level = picture("level", True)
    dirt = settings.get("dirt", 0.3)
    broad = n.noise(place, 0.7, 5.0, 0.6)
    fine = n.noise(place, 14.0, 6.0, 0.7)
    run = n.add("Mapping", {"Vector": place, "Scale": (6.0, 6.0, 0.4)}).outputs[0]
    streak = n.math("MULTIPLY", n.ramp(n.noise(run, 1.7, 6.0, 0.68), 0.5, 0.78), dirt * 0.9)
    corner = n.math("SUBTRACT", 1.0, n.add("AmbientOcclusion", {"Distance": 0.25}, samples=4).outputs["AO"])
    height = n.add("SeparateXYZ", {"Vector": place}).outputs[2]
    foot = n.add("MapRange", {"Value": height, "From Min": settings.get("bottom", 0.8), "From Max": settings.get("bottom", 0.8) + 0.9, "To Min": 1.0, "To Max": 0.0}).outputs[0]
    dust = n.math("MULTIPLY", foot, n.math("MULTIPLY", n.math("ADD", broad, n.math("MULTIPLY", fine, 0.4)), dirt * 1.5))
    rain = settings.get("rain", 0.0)
    drops = None
    if rain:
        for scale, share in ((22.0, 0.45), (55.0, 0.6)):
            cell = n.add("TexVoronoi", {"Vector": n.add("Mapping", {"Vector": place, "Scale": (1.0, 1.0, 0.8)}).outputs[0], "Scale": scale, "Randomness": 1.0})
            size = n.math("MULTIPLY", n.add("SeparateColor", {"Color": cell.outputs["Color"]}).outputs[0], 0.42)
            keep = n.math("LESS_THAN", n.add("SeparateColor", {"Color": cell.outputs["Color"]}).outputs[1], share * rain)
            dome = n.math("SQRT", n.math("MAXIMUM", n.math("SUBTRACT", 1.0, n.math("POWER", n.math("DIVIDE", cell.outputs["Distance"], n.math("ADD", size, 0.04)), 2.0)), 0.0))
            bead = n.math("MULTIPLY", n.math("MULTIPLY", dome, keep), n.math("MULTIPLY", size, 1.0 / scale))
            drops = bead if drops is None else n.math("MAXIMUM", drops, bead)
    grime = n.math("MINIMUM", n.math("ADD", n.math("ADD", streak, n.math("MULTIPLY", n.ramp(corner, 0.45, 0.95), dirt)), dust), 0.9)
    fade = n.add("HueSaturation", {"Color": color, "Saturation": 1.0, "Value": n.math("ADD", 0.9, n.math("MULTIPLY", broad, 0.2))}).outputs[0]
    base = n.mix(grime, fade, rgb(settings.get("dirt_color", "#3d3126")))
    if settings.get("weather"):
        wear = settings["weather"]
        large = n.noise(n.add("Mapping", {"Vector": place, "Scale": (0.5, 2.2, 1.0)}).outputs[0], 1.1, 8.0, 0.7, 0.6)
        spots = n.ramp(n.math("ADD", n.math("MULTIPLY", large, 0.7), n.math("MULTIPLY", fine, 0.3)), 0.42, 0.62)
        base = n.mix(n.math("MULTIPLY", spots, wear), base, rgb(settings.get("weather_color", "#2b2925")))
        pale = n.ramp(n.noise(place, 2.3, 8.0, 0.75), 0.56, 0.72)
        base = n.mix(n.math("MULTIPLY", pale, wear * 0.55), base, rgb(settings.get("weather_light", "#b9b3a5")))
    rough = n.math("ADD", settings.get("rough", 0.24), n.math("ADD", n.math("MULTIPLY", grime, 0.45), n.math("MULTIPLY", fine, 0.08)))
    ripple = n.math("ADD", n.math("MULTIPLY", level, 1.0), n.math("MULTIPLY", broad, 0.05))
    normal = n.add("Bump", {"Height": ripple, "Strength": 1.0, "Distance": 0.05}).outputs[0]
    peel = n.add("Bump", {"Height": n.math("ADD", n.math("MULTIPLY", level, 1.0), n.math("MULTIPLY", n.noise(place, 1.1, 2.0), 0.06)), "Strength": 0.7, "Distance": 0.05}).outputs[0]
    if drops is not None:
        peel = n.add("Bump", {"Height": drops, "Strength": 1.0, "Distance": 1.0, "Normal": peel}).outputs[0]
    clear = n.math("MULTIPLY", n.math("SUBTRACT", 1.0, grime), n.math("MULTIPLY", n.math("SUBTRACT", 1.0, metal), settings.get("coat", 1.0)))
    paintwork = n.add(
        "BsdfPrincipled",
        {
            "Base Color": base,
            "Roughness": n.add("Mix", {0: metal, 2: rough, 3: 0.3}).outputs[0],
            "Metallic": n.math("MULTIPLY", metal, 0.9),
            "Coat Weight": clear,
            "Coat Roughness": 0.03,
            "Coat Normal": peel,
            "Normal": normal,
            "Emission Color": color,
            "Emission Strength": n.math("MULTIPLY", glow, settings.get("sign", 4.0)),
        },
    ).outputs[0]
    wave = n.add("Bump", {"Height": n.noise(place, 0.9, 2.0), "Strength": 0.035, "Distance": 0.05}).outputs[0]
    if drops is not None:
        wave = n.add("Bump", {"Height": drops, "Strength": 1.0, "Distance": 1.0, "Normal": wave}).outputs[0]
    shade = settings.get("tint", "#8fa39c")
    through = n.add("BsdfTransparent", {"Color": rgb(shade)}).outputs[0]
    shine = n.add("BsdfGlossy", {"Color": (1, 1, 1, 1), "Roughness": 0.015, "Normal": wave}).outputs[0]
    film = n.add("BsdfDiffuse", {"Color": rgb("#8d8778")}).outputs[0]
    mirror = n.math("MINIMUM", n.math("MULTIPLY", n.add("Fresnel", {"IOR": 1.52, "Normal": wave}).outputs[0], 2.0), 1.0)
    pane_shader = n.add("MixShader", {0: mirror, 1: through, 2: shine}).outputs[0]
    pane_shader = n.add("MixShader", {0: n.math("MULTIPLY", grime, settings.get("film", 0.1)), 1: pane_shader, 2: film}).outputs[0]
    outside = n.add("MixShader", {0: pane, 1: paintwork, 2: pane_shader}).outputs[0]
    lining = n.add("BsdfDiffuse", {"Color": rgb(settings.get("lining", "#cfc8b4"))}).outputs[0]
    inside = n.add("MixShader", {0: pane, 1: lining, 2: through}).outputs[0]
    back = n.add("NewGeometry").outputs["Backfacing"]
    full = n.add("MixShader", {0: back, 1: outside, 2: inside}).outputs[0]
    simple = n.add("BsdfDiffuse", {"Color": color}).outputs[0]
    quick = n.add("MixShader", {0: pane, 1: simple, 2: through}).outputs[0]
    seen = n.add("LightPath").outputs["Is Camera Ray"]
    return n.finish(n.add("MixShader", {0: seen, 1: quick, 2: full}).outputs[0])


def _sheets(car):
    """Draw every side of a car and return its materials."""
    body, livery = car["body"], car["livery"]
    length, width, top = car["length"], body["width"], body["top"] + 0.05
    key = fingerprint([car["length"], body, livery])
    base = livery["base"]
    look = dict(car.get("finish", {}))
    look.setdefault("bottom", body["bottom"])
    made, openings = [], []
    for face in FACES:
        steps = livery.get(face)
        if steps is None:
            steps = livery.get("sides", []) if face in ("left", "right") else livery.get("front", []) if face == "rear" else []
        settings = dict(look)
        if face in ("left", "right"):
            sheet = Sheet(length, top, base, length / 2 if face == "left" else -length / 2, face == "left")
        elif face in ("front", "rear"):
            sheet = Sheet(width + 0.1, top, livery.get("face_base", base), (width + 0.1) / 2 * (-1 if face == "front" else 1), face == "rear")
        else:
            sheet = Sheet(length, width + 0.1, livery.get("roof_base", "#77756f"), -length / 2)
            sheet.height = (width + 0.1) / 2
            settings.update(car.get("roof_finish", {"weather": 0.6, "rough": 0.7, "coat": 0.0}))
        sheet.draw(steps)
        openings += [(face, o) for o in sheet.openings if face != "roof"]
        paths = sheet.save(f"{key}_{face}")
        made.append(_coat(f"{key} {face}", tuple(sorted((k, str(p)) for k, p in paths.items())), tuple(sorted(settings.items()))))
    return made, openings


def _surface(tree, face, points, size):
    """Drop points of a drawing onto the body. Returns positions and outward normals."""
    out, normals = [], []
    for a, z in points:
        if face in ("left", "right"):
            s = 1 if face == "left" else -1
            start, way = (a, s * size, z), (0, -s, 0)
        else:
            s = 1 if face == "front" else -1
            start, way = (s * size, a, z), (-s, 0, 0)
        hit, normal, _, _ = tree.ray_cast(mathutils.Vector(start), mathutils.Vector(way))
        while face in ("front", "rear") and abs(a) > 0.05 and (hit is None or abs(hit[0]) < size * 0.42):
            a *= 0.985
            hit, normal, _, _ = tree.ray_cast(mathutils.Vector((s * size, a, z)), mathutils.Vector(way))
        if hit is None:
            hit, normal, _, _ = tree.find_nearest(mathutils.Vector(start) + mathutils.Vector(way) * size * 0.9)
        out.append(tuple(hit))
        normals.append(tuple(normal if normal.dot(mathutils.Vector(way)) < 0 else -normal))
    n = np.array(normals)
    n = n + np.roll(n, 1, 0) + np.roll(n, -1, 0)
    return np.array(out), n / np.linalg.norm(n, axis=1)[:, None]


def _pocket(tree, face, outline_, depth, size):
    """Return a solid that carves a recess whose floor follows the body."""
    o = np.asarray(outline_, float)
    middle = (o.min(0) + o.max(0)) / 2
    m = len(o)
    shares = (1.0, 0.8, 0.6, 0.4, 0.2, 0.04)
    layers = {}
    for name, shift in (("floor", -depth), ("lid", 0.12)):
        rows = []
        for share in shares:
            p, n = _surface(tree, face, middle + (o - middle) * share, size)
            way = np.array([0, 1, 0]) if face == "left" else np.array([0, -1, 0]) if face == "right" else np.array([1, 0, 0]) if face == "front" else np.array([-1, 0, 0])
            rows.append(p + way * shift)
        layers[name] = np.concatenate(rows)
    v = np.r_[layers["floor"], layers["lid"]]
    k = m * len(shares)
    faces = []
    for base, turned in ((0, True), (k, False)):
        for row in range(len(shares) - 1):
            for i in range(m):
                j = (i + 1) % m
                f = [base + row * m + i, base + row * m + j, base + (row + 1) * m + j, base + (row + 1) * m + i]
                faces.append(f[::-1] if turned else f)
        cap = [base + (len(shares) - 1) * m + i for i in range(m)]
        faces.append(cap[::-1] if turned else cap)
    for i in range(m):
        j = (i + 1) % m
        faces.append([i, j, k + j, k + i])
    volume = sum(np.dot(v[f[0]], np.cross(v[f[a]], v[f[a + 1]])) for f in faces for a in range(1, len(f) - 1))
    return v, faces if volume > 0 else [f[::-1] for f in faces]


def _outward(mesh):
    """Make every face of a closed mesh look outward."""
    work = bmesh.new()
    work.from_mesh(mesh)
    bmesh.ops.remove_doubles(work, verts=work.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(work, faces=work.faces)
    work.to_mesh(mesh)
    work.free()
    return mesh


def _bead(p, points, normals, profile, material):
    """Sweep a small profile round a closed line on the body."""
    q = np.asarray(points, float)
    along = np.roll(q, -1, 0) - np.roll(q, 1, 0)
    along /= np.linalg.norm(along, axis=1)[:, None] + 1e-12
    out = np.cross(along, normals)
    out /= np.linalg.norm(out, axis=1)[:, None] + 1e-12
    if np.mean(np.sum(out * (q - q.mean(0)), 1)) < 0:
        out = -out
    shape = np.asarray(profile, float)
    v = q[:, None] + out[:, None] * shape[None, :, :1] + normals[:, None] * shape[None, :, 1:]
    m, k = len(q), len(shape)
    faces = []
    for i in range(m):
        j = (i + 1) % m
        for a in range(k - 1):
            faces.append([i * k + a, i * k + a + 1, j * k + a + 1, j * k + a])
    middle = v.reshape(-1, 3)
    f = faces[k // 2 - 1]
    normal = np.cross(middle[f[1]] - middle[f[0]], middle[f[2]] - middle[f[0]])
    p.raw(middle, faces if normal @ normals[0] > 0 else [f[::-1] for f in faces], material, True)


def _round(inner, outer, height, steps=7):
    """Return the profile of a rounded bead between two offsets."""
    a = np.linspace(math.pi, 0, steps)
    middle, half = (inner + outer) / 2, (outer - inner) / 2
    return [(inner, -0.03), *[(middle + half * math.cos(t), height * math.sin(t) ** 0.7) for t in a[1:-1]], (outer, -0.004)]


def shell(car, p):
    """Return the painted body of a car, with real recesses. Seals and frames are added to p."""
    v, faces, side, caps, under = _shell(car)
    body = car["body"]
    drawn, openings = _sheets(car)
    rubber = paint("#101011", 0.42, dirt=0.25, dirt_color="#4d463c")
    materials = drawn + [paint("#22211f", 0.8), rubber]
    index = np.r_[np.where(under, 5, 0), [0, 0]]
    every = [list(map(int, f)) for f in faces] + caps
    size = car["length"]
    for kinds, depth in ((("door",), 0.035), (("window",), 0.03), (("pane",), 0.03)):
        chosen = [(face, o) for face, o in openings if o["kind"] in kinds]
        if not chosen:
            continue
        tree = mathutils.bvhtree.BVHTree.FromPolygons([tuple(q) for q in v], [tuple(f) for f in every])
        solids, holes, count = [], [], 0
        for face, o in chosen:
            a, f = _pocket(tree, face, o["outline"], depth, size)
            solids.append(a)
            holes += [[i + count for i in g] for g in f]
            count += len(a)
            points, normals = _surface(tree, face, o["outline"], size)
            rim = o["rim"]
            if o["frame"]:
                _bead(p, points, normals, _round(rim * 0.7, rim * 2.4, 0.009), enamel(o["frame"], 0.25, 0.25, metal=0.85))
            seal = rubber if o["seal"].startswith(("#0", "#1")) else paint(o["seal"], 0.4)
            _bead(p, points, normals, _round(-rim * 0.45, rim, 0.013 if o["kind"] != "door" else 0.007), seal)
            if o.get("split"):
                a0, w, z = o["split"]
                (one, two), (n0, _) = _surface(tree, face, [(a0 - w / 2, z), (a0 + w / 2, z)], size)
                p.beam(one - n0 * 0.02, two - n0 * 0.02, 0.026, enamel(o["bar"], 0.25, 0.25, metal=0.85), 0.034)
        body_mesh = _outward(mesh_from_arrays("solid", v, every, materials, index))
        cutter = mesh_from_arrays("holes", np.concatenate(solids), holes, materials)
        v, every, index = _settle(body_mesh, ("BOOLEAN", {"operation": "DIFFERENCE", "solver": "EXACT", "object": _outward(cutter)}))
    mesh = _outward(mesh_from_arrays("body", v, every, materials, index, True))
    normal = np.empty(len(mesh.polygons) * 3)
    mesh.polygons.foreach_get("normal", normal)
    normal = normal.reshape(-1, 3)
    centre = np.empty(len(mesh.polygons) * 3)
    mesh.polygons.foreach_get("center", centre)
    centre = centre.reshape(-1, 3)
    current = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", current)
    owner = np.where(current == 5, 5, _faces_of(normal, centre, body))
    mesh.polygons.foreach_set("material_index", owner.astype(np.int32))
    mesh.set_sharp_from_angle(angle=math.radians(32))
    corner = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corner)
    total = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", total)
    owner = np.repeat(owner, total)
    place_ = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", place_)
    q = place_.reshape(-1, 3)[corner]
    length, width, top = car["length"], body["width"] + 0.1, body["top"] + 0.05
    u = np.select([owner == 0, owner == 1, owner == 2, owner == 3], [0.5 - q[:, 0] / length, 0.5 + q[:, 0] / length, 0.5 + q[:, 1] / width, 0.5 - q[:, 1] / width], 0.5 + q[:, 0] / length)
    w = np.where(owner == 4, 0.5 + q[:, 1] / width, q[:, 2] / top)
    layer = mesh.uv_layers.new(name="livery")
    layer.data.foreach_set("uv", np.c_[u, w].astype(np.float32).ravel())
    return mesh


def _faces_of(normal, centre, body):
    """Say which side of the car each polygon shows."""
    side = np.where(normal[:, 1] > 0, 0, 1)
    limit = math.cos(math.radians(body.get("face_angle", 48.0)))
    side[normal[:, 0] > limit] = 2
    side[normal[:, 0] < -limit] = 3
    side[(normal[:, 2] > 0.62) & (centre[:, 2] > body["eaves"] - 0.05) & (np.abs(normal[:, 0]) < 0.72)] = 4
    return side


def bogie(p, x, wheelbase=2.1, radius=0.43, gauge=1.067, kind="coil", color="#2f2d2a", width=None):
    """Add a two-axle bogie."""
    steel, frame, dark = enamel("#8d8a85", 0.35, 0.5, metal=0.9), paint(color, 0.75, dirt=0.7, dirt_color="#5b4432"), paint("#1d1b19", 0.85)
    half = (width or gauge + 0.62) / 2
    for a in (x - wheelbase / 2, x + wheelbase / 2):
        for s in (-1, 1):
            y = s * gauge / 2
            p.cylinder(radius, 0.12, (a, y + s * 0.02, radius), steel, "y", 40)
            p.cylinder(radius + 0.028, 0.03, (a, y - s * 0.055, radius), steel, "y", 40)
            p.cylinder(radius * 0.82, 0.13, (a, y + s * 0.022, radius), frame, "y", 32)
            p.cylinder(0.14, 0.24, (a, s * half, radius), dark, "y", 20)
            p.pill((0.34, 0.2, 0.3), (a, s * half, radius + 0.03), frame, 0.03)
            if kind == "coil":
                for d in (-0.24, 0.24):
                    turns = np.linspace(0, 5 * 2 * math.pi, 60)
                    p.tube(np.c_[a + d + 0.07 * np.cos(turns), s * half + 0.07 * np.sin(turns), radius + 0.02 + turns / turns[-1] * 0.24], 0.016, dark, 5)
        p.cylinder(0.075, gauge, (a, 0, radius), steel, "y", 16)
    for s in (-1, 1):
        y = s * half
        side = [(x - wheelbase / 2 - 0.42, radius + 0.24), (x - wheelbase / 2 + 0.35, radius + 0.24), (x - 0.42, radius + 0.02), (x + 0.42, radius + 0.02), (x + wheelbase / 2 - 0.35, radius + 0.24), (x + wheelbase / 2 + 0.42, radius + 0.24), (x + wheelbase / 2 + 0.42, radius + 0.38), (x - wheelbase / 2 - 0.42, radius + 0.38)]
        p.prism(side, y - 0.07, y + 0.07, frame)
        p.cylinder(0.27, 0.3, (x, y, radius + 0.36), dark, "z", 24)
        p.cylinder(0.045, 0.5, (x + 0.3, y + s * 0.12, radius + 0.24), steel, "z", 12)
        for d in (-1, 1):
            p.pill((0.12, 0.1, 0.34), (x + d * (wheelbase / 2 - radius - 0.05), s * gauge / 2, radius), frame, 0.03)
    p.pill((0.5, half * 2, 0.24), (x, 0, radius + 0.24), frame, 0.03)


def _spun(p, at, profile, material, facing=1, segments=36, stretch=(1.0, 1.0)):
    """Turn a (radius, depth) profile round the x axis."""
    a = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    v = np.concatenate([np.c_[np.full(segments, facing * d), r * np.cos(a) * stretch[0], r * np.sin(a) * stretch[1]] for r, d in profile]) + np.asarray(at, float)
    faces = []
    for k in range(len(profile) - 1):
        for i in range(segments):
            j = (i + 1) % segments
            f = [k * segments + i, k * segments + j, (k + 1) * segments + j, (k + 1) * segments + i]
            faces.append(f if facing > 0 else f[::-1])
    p.raw(v, faces, material, True)


def lamp(p, at, radius=0.09, color="#fff0d0", power=0.0, ring="#c9cac8", facing=1, square=None):
    """Add a lamp with a rim, a mirror bowl, a bulb and a domed glass. power lights the bulb."""
    x, y, z = at
    chrome, bowl = enamel(ring, 0.16, 0.15, metal=0.95), mirror(color)
    if square:
        w, h = square
        p.pill((0.05, w + 0.036, h + 0.036), (x, y, z), chrome, 0.016)
        p.pill((0.05, w, h), (x + facing * 0.006, y, z), light(color, power) if power else bowl, 0.014)
        p.pill((0.03, w + 0.004, h + 0.004), (x + facing * 0.022, y, z), clear_glass(), 0.012)
        return
    r = radius
    a = np.linspace(0, 2 * math.pi, 9)
    _spun(p, at, [(r * 1.12 + r * 0.13 * math.cos(t), r * 0.12 + r * 0.2 * math.sin(t)) for t in a], chrome, facing)
    _spun(p, at, [(r * 1.2, -r * 1.2), (r * 1.2, r * 0.1)], chrome, facing)
    _spun(p, at, [(max(r * t, 0.002), r * (0.95 * t * t - 0.85)) for t in np.linspace(1.02, 0.02, 9)], bowl, -facing)
    _spun(p, at, [(r * 0.24 * math.cos(t), r * (-0.35 + 0.3 * math.sin(t))) for t in np.linspace(0, math.pi / 2, 6)], light(color, power) if power else paint("#f3efe2", 0.2, dirt=0.0), facing, 16)
    _spun(p, at, [(max(r * 1.03 * math.cos(t), 0.001), r * (0.12 + 0.24 * math.sin(t))) for t in np.linspace(0, math.pi / 2, 8)], clear_glass(), facing)


@functools.lru_cache(maxsize=None)
@noted
def mirror(color):
    """A bright reflector tinted by its glass."""
    n = Nodes("mirror " + color)
    return n.finish(n.add("BsdfPrincipled", {"Base Color": rgb(color), "Roughness": 0.08, "Metallic": 0.9}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def clear_glass():
    """Thin clear glass."""
    n = Nodes("clear glass")
    through = n.add("BsdfTransparent", {"Color": (0.93, 0.96, 0.95, 1)}).outputs[0]
    shine = n.add("BsdfGlossy", {"Color": (1, 1, 1, 1), "Roughness": 0.01}).outputs[0]
    share = n.math("MULTIPLY", n.add("Fresnel", {"IOR": 1.52}).outputs[0], 1.6)
    return n.finish(n.add("MixShader", {0: share, 1: through, 2: shine}).outputs[0])


def _hood(p, x, z, length, width, height, material, crown=0.2, slope=0.14, power=4.5):
    """Add a pressed-metal hood with a curved top, rolled edges and sloping ends."""
    a = np.linspace(-math.pi / 2, math.pi / 2, 33)
    section = np.c_[np.sign(np.sin(a)) * np.abs(np.sin(a)) ** (2 / power), np.abs(np.cos(a)) ** (2 / power)]
    section[:, 1] = section[:, 1] * (1 - crown) + crown * np.maximum(1 - section[:, 0] ** 2, 0) * (section[:, 1] > 0.02)
    ease = np.linspace(0, 1, 9)
    d = np.r_[slope * (1 - np.cos(ease * math.pi / 2)), np.linspace(slope, length - slope, 9)[1:-1], length - slope * (1 - np.cos(ease[::-1] * math.pi / 2))]
    v, faces, n = [], [], len(section)
    for q in d:
        end = min(q, length - q)
        lift = math.sqrt(max(0.0, 1 - (1 - min(end / slope, 1)) ** 2))
        narrow = 1 - 0.06 * (1 - lift)
        v.append(np.c_[np.full(n, x - length / 2 + q), section[:, 0] * width / 2 * narrow, z + section[:, 1] * height * (0.25 + 0.75 * lift)])
    for k in range(len(d) - 1):
        faces += [[k * n + i, (k + 1) * n + i, (k + 1) * n + i + 1, k * n + i + 1] for i in range(n - 1)]
    p.raw(np.concatenate(v), faces, material, True)
    p.raw(np.concatenate([v[0], v[-1]]), [list(range(n)), list(range(n, 2 * n))[::-1]], material)


def _louvres(p, x, y, z, length, height, skin, dark, facing=1):
    """Add a framed bank of slanted slats over a dark opening on a side wall."""
    s = 1 if y > 0 else -1
    p.box((length, 0.012, height), (x, y, z), dark, 0.0)
    for a in (-1, 1):
        p.pill((0.022, 0.034, height + 0.03), (x + a * length / 2, y + s * 0.004, z), skin, 0.006, steps=2)
        p.pill((length + 0.03, 0.034, 0.022), (x, y + s * 0.004, z + a * height / 2), skin, 0.006, steps=2)
    n = max(3, int(height / 0.034))
    for k in range(n):
        p.box((length - 0.02, 0.03, 0.005), (x, y + s * 0.012, z - height / 2 + (k + 0.6) * height / n), skin, 0.0, (s * -38, 0, 0))


def _fan(p, x, y, z, radius, skin, dark, turn=0.0):
    """Add a fan in a raised cowl with pitched blades under a wire guard."""
    a = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    circle = np.c_[np.cos(a), np.sin(a)]
    n = len(a)
    walls = [(1.13, -0.02), (1.1, 0.03), (1.05, 0.055), (1.0, 0.055), (0.97, 0.035), (0.97, -0.01)]
    v = np.concatenate([np.c_[x + circle[:, 0] * radius * r, y + circle[:, 1] * radius * r, np.full(n, z + h)] for r, h in walls])
    p.raw(v, [[k * n + i, k * n + (i + 1) % n, (k + 1) * n + (i + 1) % n, (k + 1) * n + i] for k in range(len(walls) - 1) for i in range(n)], skin, True)
    p.cylinder(radius * 0.98, 0.01, (x, y, z + 0.0), dark, "z", 40)
    blade = enamel("#3c3f41", 0.35, 0.3)
    for k in range(7):
        w = math.radians(turn) + k * 2 * math.pi / 7
        p.box((radius * 0.68, radius * 0.36, 0.006), (x + math.cos(w) * radius * 0.55, y + math.sin(w) * radius * 0.55, z + 0.022), blade, 0.0, (24, 0, math.degrees(w)))
    p.cylinder(radius * 0.2, 0.03, (x, y, z + 0.03), blade, "z", 24, radius * 0.16)
    wire = enamel("#c4c7c6", 0.3, 0.2, metal=0.8)
    for r in np.linspace(0.16, 0.98, 8):
        p.tube(np.c_[x + circle[:, 0] * radius * r, y + circle[:, 1] * radius * r, np.full(n, z + 0.062 + 0.012 * (1 - r))], 0.0036, wire, 5, True)
    for k in range(4):
        w = k * math.pi / 4
        p.tube([(x + math.cos(w) * radius * r, y + math.sin(w) * radius * r, z + 0.066 + 0.012 * (1 - abs(r))) for r in (-1.02, -0.5, 0, 0.5, 1.02)], 0.005, wire, 5)


def cooler(p, x, z, length=2.6, width=1.7, height=0.32, color="#d9d8d2", fans=2, side=True):
    """Add a roof air conditioner: pressed hood, louvred sides, guarded fans, feet and pipes."""
    skin, dark = enamel(color, 0.32, 0.4, streaks=0.35, coat=0.3), paint("#0d0e0f", 0.9)
    trim, steel = enamel("#6f7474", 0.4, 0.4, metal=0.5), enamel("#b9bdbc", 0.25, 0.2, metal=0.85)
    for a in np.linspace(-length / 2 + 0.25, length / 2 - 0.25, max(2, round(length / 0.9))):
        for s in (-1, 1):
            p.pill((0.12, 0.1, 0.16), (x + a, s * (width / 2 - 0.12), z - 0.02), paint("#17181a", 0.8), 0.015, steps=2)
    p.pill((length + 0.05, width + 0.05, 0.05), (x, 0, z + 0.045), trim, 0.014, steps=3)
    wall = height * 0.62
    p.pill((length, width, wall), (x, 0, z + 0.06 + wall / 2), skin, 0.03, steps=4)
    _hood(p, x, z + 0.03 + wall, length + 0.02, width + 0.02, height - wall + 0.02, skin)
    count = max(1, round(length / 0.85))
    pitch = (length - 0.24) / count
    for k in range(count if side else 0):
        c = x - length / 2 + 0.12 + pitch * (k + 0.5)
        for s in (-1, 1):
            _louvres(p, c, s * (width / 2 + 0.004), z + 0.06 + wall * 0.5, pitch - 0.1, wall * 0.62, skin, dark)
    lid = z + 0.05 + height
    for k in range(fans):
        c = x + (k - (fans - 1) / 2) * length / max(fans, 1) * 0.9
        _fan(p, c, 0, lid - 0.018, min(width * 0.31, length / max(fans, 1) * 0.36), skin, dark, 20 + 31 * k)
    for a in (-1, 1):
        p.box((0.006, width * 0.86, 0.004), (x + a * length * 0.46, 0, lid - 0.028), dark, 0.0)
        for s in (-1, 1):
            q = np.linspace(0, math.pi, 9)
            p.tube(np.c_[x + a * (length / 2 - 0.16) + 0.04 * np.cos(q), np.full(9, s * width * 0.36), lid - 0.03 + 0.045 * np.sin(q)], 0.008, steel, 6)
    for s in (-1, 1):
        p.tube([(x + length / 2 - 0.02, s * 0.3, z + 0.12), (x + length / 2 + 0.1, s * 0.3, z + 0.12), (x + length / 2 + 0.16, s * 0.3, z + 0.02), (x + length / 2 + 0.3, s * 0.34, z - 0.02)], 0.02, enamel("#8a5a3a", 0.35, 0.3, metal=0.6) if s > 0 else paint("#17181a", 0.6), 8)


def inverter(p, x, z, length=1.5, width=1.3, height=0.34, color="#8b9091"):
    """Add an electrical case with cooling fins, latched lids and cables."""
    skin, dark = enamel(color, 0.38, 0.45, coat=0.2, metal=0.15), paint("#101112", 0.85)
    steel = enamel("#b9bdbc", 0.25, 0.2, metal=0.85)
    for s in (-1, 1):
        p.pill((length + 0.1, 0.07, 0.07), (x, s * width * 0.36, z + 0.01), enamel("#5d6263", 0.4, 0.4, metal=0.6), 0.01, steps=2)
    p.pill((length, width * 0.72, height), (x, 0, z + 0.05 + height / 2), skin, 0.035, steps=4)
    top = z + 0.05 + height
    for k in (-1, 1):
        p.pill((length * 0.46, width * 0.62, 0.022), (x + k * length * 0.243, 0, top + 0.006), skin, 0.01, steps=3)
        for s in (-1, 1):
            p.pill((0.07, 0.022, 0.05), (x + k * length * 0.243, s * width * 0.37, top - 0.05), steel, 0.006, steps=2)
            for a in (-1, 1):
                p.cylinder(0.012, 0.01, (x + k * length * 0.243 + a * length * 0.19, s * width * 0.27, top + 0.02), steel, "z", 10)
    fins = int(length / 0.036)
    for s in (-1, 1):
        p.box((length * 0.94, 0.02, height * 0.72), (x, s * width * 0.365, z + 0.05 + height * 0.48), dark, 0.0)
        for k in range(fins):
            p.box((0.007, width * 0.13, height * 0.72), (x + (k - (fins - 1) / 2) * length * 0.93 / fins, s * width * 0.425, z + 0.05 + height * 0.48), steel, 0.0)
    for k, y in enumerate((-0.18, -0.08, 0.06, 0.17)):
        p.tube([(x - length / 2 + 0.02, y, z + 0.18), (x - length / 2 - 0.12, y, z + 0.2), (x - length / 2 - 0.2, y * 1.2, z + 0.04), (x - length / 2 - 0.42, y * 1.5, z + 0.03)], 0.016, paint(("#141516", "#a33a1c", "#141516", "#22456f")[k], 0.55), 8)


def shroud(p, x0, x1, y=1.0, z=3.2, height=0.24, color="#cfd3d2", panel=1.25):
    """Add low curved panels along both roof edges, with a gap at every joint."""
    skin = enamel(color, 0.22, 0.25)
    t = np.linspace(0, 1, 9)
    section = [(-0.1 * a**1.8, height * a) for a in t]
    section += [(q - 0.022, w - 0.004) for q, w in section[::-1]]
    n = max(1, round((x1 - x0) / panel))
    for k in range(n):
        a, b = x0 + (x1 - x0) * k / n + 0.008, x0 + (x1 - x0) * (k + 1) / n - 0.008
        for s in (-1, 1):
            outline_ = np.array([(y + q, z + w) for q, w in section])
            m = len(outline_)
            v = np.r_[np.c_[np.full(m, a), outline_[:, 0] * s, outline_[:, 1]], np.c_[np.full(m, b), outline_[:, 0] * s, outline_[:, 1]]]
            faces = [[i, (i + 1) % m, m + (i + 1) % m, m + i] for i in range(m)] + [list(range(m))[::-1], list(range(m, 2 * m))]
            p.raw(v, faces if s > 0 else [f[::-1] for f in faces], skin, True)
            for c in (a + 0.1, b - 0.1):
                p.cylinder(0.014, 0.012, (c, s * (y + 0.002 - 0.02), z + height * 0.36), enamel("#8f9494", 0.3, 0.2, metal=0.8), "y", 10)


def pantograph(p, x, z, kind="single", raised=1.1, reach=1.0, color="#8f8f8c", facing=1):
    """Add a current collector: single arm, diamond or bow."""
    steel, red, strip = enamel(color, 0.4, 0.4, metal=0.7), paint("#7c3f2c", 0.5), paint("#30302f", 0.6)
    for a in (-0.45, 0.45):
        for y in (-0.5, 0.5):
            p.cylinder(0.05, 0.16, (x + a, y, z + 0.08), red, "z", 12)
        p.beam((x + a, -0.55, z + 0.18), (x + a, 0.55, z + 0.18), 0.05, steel)
    for y in (-0.5, 0.5):
        p.beam((x - 0.5, y, z + 0.18), (x + 0.5, y, z + 0.18), 0.05, steel)
    top = z + 0.2 + raised
    if kind == "single":
        knee = (x - facing * 0.95, z + 0.2 + raised * 0.45)
        p.tube([(x + facing * 0.35, 0, z + 0.24), (knee[0], 0, knee[1])], 0.035, steel)
        for y in (-0.22, 0.22):
            p.tube([(knee[0], y * 0.5, knee[1]), (x + facing * 0.12, y * 1.6, top - 0.05)], 0.018, steel)
        p.tube([(knee[0], -0.12, knee[1]), (knee[0], 0.12, knee[1])], 0.03, steel)
    else:
        for s in (-1, 1):
            for y in (-0.42, 0.42):
                p.tube([(x + s * 0.32, y, z + 0.22), (x + s * 0.85, y * 0.8, z + 0.2 + raised * 0.5), (x + s * 0.05, y * 0.7, top - 0.05)], 0.018, steel)
    for d in (-0.13, 0.13):
        a = np.linspace(-1, 1, 21)
        p.tube(np.c_[np.full(21, x + d), a * reach, top - 0.16 * np.clip(np.abs(a) - 0.72, 0, 1) ** 1.3 * 6], 0.02, strip if d > 0 else steel, 6)


def _seats(p, car):
    """Fill a car with a floor, seats, poles, a ceiling light and a driver's desk."""
    room = car.get("interior", {})
    body = car["body"]
    if room is None:
        return
    half, inner = car["length"] / 2, body["width"] / 2 - 0.1
    floor = room.get("floor", body["bottom"] + 0.12)
    front, rear = room.get("cab_front", 1.6), room.get("cab_rear", 0.6)
    cloth = paint(room.get("seat", "#2f5a8c"), 0.9)
    trim, steel, dark = paint(room.get("trim", "#c9c1a8"), 0.7), enamel("#c9cbc8", 0.2, 0.1, metal=0.9), paint("#1b1d1f", 0.6)
    p.slab(-half + 0.15, half - 0.15, -inner, inner, floor - 0.08, floor, paint(room.get("floor_color", "#6b6a62"), 0.7), 0)
    a, b = -half + rear, half - front
    glow = room.get("light", 0.0)
    ceiling = body["eaves"] + (body["top"] - body["eaves"]) * 0.35
    p.slab(a, b, -inner * 0.8, inner * 0.8, ceiling, ceiling + 0.02, trim, 0)
    tube = light(room.get("light_color", "#fff3dc"), max(glow, 0.02))
    for y in (-0.45, 0.45):
        p.slab(a + 0.3, b - 0.3, y - 0.07, y + 0.07, ceiling - 0.04, ceiling, tube, 0)
    if room.get("cove"):
        lining = light(room.get("light_color", "#fff3dc"), glow * room["cove"])
        for s in (-1, 1):
            p.slab(a + 0.2, b - 0.2, s * inner * 0.86 - 0.05, s * inner * 0.86 + 0.05, ceiling - 0.14, ceiling - 0.1, lining, 0)
    if room.get("cab_light") and front > 0.9:
        p.slab(b + 0.3, b + 0.36, -0.7, 0.7, ceiling - 0.06, ceiling - 0.02, light("#fff6e6", room["cab_light"]), 0)
    free = [tuple(q) for q in room.get("clear", [])]
    layout = room.get("layout", "bench")
    pitch = 0.52 if layout == "bench" else room.get("pitch", 0.85)
    x = a + 0.4
    rng = np.random.default_rng(5)
    while x < b - 0.4:
        if not any(q0 < x < q1 for q0, q1 in free):
            for s in (-1, 1):
                if layout == "bench":
                    p.pill((0.5, 0.45, 0.14), (x, s * (inner - 0.28), floor + 0.42), cloth, 0.03)
                    p.pill((0.5, 0.1, 0.5), (x, s * (inner - 0.08), floor + 0.74), cloth, 0.03)
                else:
                    p.pill((0.44, 0.95, 0.12), (x, s * (inner - 0.5), floor + 0.42), cloth, 0.03)
                    p.box((0.1, 0.95, 0.72), (x - 0.24, s * (inner - 0.5), floor + 0.76), cloth, 0.05, (0, -8, 0))
        x += pitch
    x = a + 0.8
    while x < b:
        for y in (-inner * 0.42, inner * 0.42):
            p.cylinder(0.017, ceiling - floor, (x, y, (floor + ceiling) / 2), steel, "z", 10)
        x += room.get("poles", 1.6)
    for y in (-inner * 0.42, inner * 0.42):
        p.beam((a, y, floor + 1.95), (b, y, floor + 1.95), 0.025, steel)
    if front > 0.9:
        wall = b + 0.05
        p.slab(wall, wall + 0.04, -inner, -0.35, floor, ceiling, trim, 0)
        p.slab(wall, wall + 0.04, 0.35, inner, floor, ceiling, trim, 0)
        desk = half - car.get("ends", {}).get("front", {}).get("length", 0.3) * 0.55 - 0.35
        p.pill((0.45, inner * 1.5, 0.75), (desk, 0, floor + 0.45), dark, 0.03)
        p.box((0.1, inner * 0.9, 0.3), (desk - 0.02, 0, floor + 0.95), dark, 0.03, (0, -30, 0))
        p.pill((0.45, 0.45, 0.12), (desk - 0.75, 0, floor + 0.55), dark, 0.03)
        p.pill((0.1, 0.45, 0.6), (desk - 0.98, 0, floor + 0.9), dark, 0.03)
    crowd = room.get("people", 0)
    if crowd:
        from .kit import citizens

        for k in range(crowd):
            driver = k == 0 and front > 0.9
            spot = (half - front * 0.62, room.get("driver", 0.0)) if driver else (rng.uniform(a + 0.4, b - 0.4), rng.uniform(-inner * 0.6, inner * 0.6))
            with p.at((spot[0], spot[1], floor), (0, 0, 0 if driver else rng.uniform(0, 360)), 0.97 if not driver else 0.86):
                citizens.stand_in(p, k + 1, int(rng.integers(citizens.REST_FRAMES)))


def _touch(tree, at, size):
    """Slide a point along x onto the nearest end of the body."""
    s = math.copysign(1, at[0])
    hit, *_ = tree.ray_cast(mathutils.Vector((s * size, at[1], at[2])), mathutils.Vector((-s, 0, 0)))
    return (hit[0], at[1], at[2]) if hit is not None else tuple(at)


def _fit(p, car, item, tree):
    """Add one piece of equipment from a spec."""
    item = dict(item)
    kind = item.pop("part")
    color = item.pop("color", None)
    if kind == "shroud":
        shroud(p, item.pop("x0"), item.pop("x1"), **item, **({"color": color} if color else {}))
    elif kind in ("cooler", "inverter", "pantograph"):
        spots = item.pop("x")
        for x in spots if isinstance(spots, list) else [spots]:
            globals()[kind](p, x, **item, **({"color": color} if color else {}))
    elif kind == "lamp":
        at = item.pop("at")
        if item.get("power"):
            item["power"] *= car.get("lamp_power", 1.0)
        for s in (-1, 1) if item.pop("pair", True) and at[1] else (1,):
            lamp(p, _touch(tree, (at[0], at[1] * s, at[2]), car["length"]), facing=int(math.copysign(1, at[0])), **item, **({"color": color} if color else {}))
    elif kind == "box":
        p.pill(item["size"], item["at"], enamel(color or "#34322f", item.get("rough", 0.6), 0.6, coat=0.0), item.get("bevel", 0.03), item.get("rot", (0, 0, 0)))
        if item.get("mirror"):
            x, y, z = item["at"]
            p.pill(item["size"], (x, -y, z), enamel(color or "#34322f", item.get("rough", 0.6), 0.6, coat=0.0), item.get("bevel", 0.03), item.get("rot", (0, 0, 0)))
    elif kind == "tube":
        material = enamel(color or "#a9aaa7", 0.35, 0.3, metal=item.get("metal", 0.6))
        points = np.asarray(item["points"], float)
        p.tube(points, item.get("radius", 0.014), material)
        if item.get("mirror", False):
            p.tube(points * [1, -1, 1], item.get("radius", 0.014), material)
    elif kind == "cylinder":
        for s in (1, -1) if item.get("mirror") else (1,):
            x, y, z = item["at"]
            p.cylinder(item["radius"], item["length"], (x, y * s, z), enamel(color or "#8f8e89", 0.5, 0.5), item.get("axis", "z"), 24, item.get("top"))
    elif kind == "coupler":
        x, s, z = item["x"], math.copysign(1, item["x"]), item.get("z", 0.88)
        iron = paint("#2b2826", 0.6, 0.4, 0.7, "#6a4a34")
        p.pill((0.5, 0.2, 0.2), (x - s * 0.1, 0, z), iron, 0.03)
        p.pill((0.24, 0.3, 0.32), (x + s * 0.22, 0, z), iron, 0.03)
        for y in (-0.45, 0.45):
            a = np.linspace(0, 1, 9)
            p.tube(np.c_[x + s * (0.02 + 0.12 * np.sin(a * math.pi)), y + a * 0.1, z + 0.12 - 0.42 * np.sin(a * math.pi)], 0.024, paint("#141312", 0.8), 7)
    elif kind == "buffers":
        x, s = item["x"], math.copysign(1, item["x"])
        for y in (-0.875, 0.875):
            p.cylinder(0.09, 0.45, (x + s * 0.2, y, 1.05), enamel("#6d6b66", 0.4, 0.5, metal=0.8), "x", 20)
            p.pill((0.05, 0.5, 0.36), (x + s * 0.44, y, 1.05), enamel("#4a4845", 0.4, 0.5, metal=0.8), 0.03)
    elif kind == "plough":
        x, s = item["x"], math.copysign(1, item["x"])
        half, low, high = item.get("width", 2.5) / 2, item.get("low", 0.16), item.get("high", 0.55)
        iron = enamel(color or "#3a3b3c", 0.6, 0.8, coat=0.0)
        for w in (-1, 1):
            p.raw([(x + s * 0.3, 0, low), (x - s * 0.25, w * half, low), (x - s * 0.3, w * half, high), (x + s * 0.12, 0, high)], [[0, 1, 2, 3], [3, 2, 1, 0]], iron)
    elif kind == "wiper":
        x, y, z = _touch(tree, item["at"], car["length"])
        a = math.radians(item.get("angle", 60))
        n = item.get("length", 0.55)
        s = math.copysign(1, x)
        arm = [_touch(tree, (x, y + math.cos(a) * n * t, z + math.sin(a) * n * t), car["length"]) for t in np.linspace(0, 1, 6)]
        p.tube([(q[0] + s * 0.03, q[1], q[2]) for q in arm], 0.009, enamel("#2a2b2c", 0.35, 0.2), 8)
        reach = item.get("blade", 0.28)
        blade = [_touch(tree, (x, arm[-1][1], arm[-1][2] + reach * t), car["length"]) for t in np.linspace(-1, 1, 7)]
        p.tube([(q[0] + s * 0.016, q[1], q[2]) for q in blade], 0.011, paint("#0b0b0b", 0.7), 6)
        p.cylinder(0.026, 0.05, (x + s * 0.02, y, z), enamel("#2a2b2c", 0.35, 0.2), "x", 16)


def car(sheet):
    """Build one car. Returns (body mesh, equipment part)."""
    p = Part("equipment")
    _seats(p, sheet)
    for item in sheet.get("bogies", []):
        item = dict(item)
        spots = item.pop("x")
        for x in spots if isinstance(spots, list) else [spots]:
            bogie(p, x, **item)
    body = sheet["body"]
    dark = paint("#2a2826", 0.85, dirt=0.6, dirt_color="#5a4534")
    half = sheet["length"] / 2
    p.slab(-half + 0.25, half - 0.25, -body["width"] / 2 + 0.22, body["width"] / 2 - 0.22, body["bottom"] - 0.02, body["bottom"] + 0.03, dark, 0)
    skin = shell(sheet, p)
    v, faces, _, caps, _ = _shell(sheet)
    tree = mathutils.bvhtree.BVHTree.FromPolygons([tuple(q) for q in v], [tuple(map(int, f)) for f in faces] + [tuple(c) for c in caps])
    if sheet.get("underfloor"):
        _underfloor(p, sheet, **sheet["underfloor"])
    for item in sheet.get("fittings", []):
        _fit(p, sheet, item, tree)
    return skin, p


def _underfloor(p, car, low=0.3, seed=1, skip=(), share=0.85):
    """Hang tanks, cabinets, pipes and cables under the floor between the bogies."""
    rng = np.random.default_rng(seed)
    body = car["body"]
    top, side = body["bottom"] - 0.03, body["width"] / 2 - 0.12
    wheels = sorted(x for b in car.get("bogies", []) for x in (b["x"] if isinstance(b["x"], list) else [b["x"]]))
    keep = car["bogies"][0].get("wheelbase", 2.1) / 2 + 0.75
    spans = [(a + keep, b - keep) for a, b in zip(wheels, wheels[1:]) if b - a > keep * 2.6]
    tones = ("#4a453d", "#3b3a37", "#55504a", "#474c4c")
    steel, dark = enamel("#7d7a73", 0.4, 0.7, metal=0.6), paint("#1b1a19", 0.8, dirt=0.5, dirt_color="#5b4735")
    for a, b in spans:
        for s in (-1, 1):
            x = a
            while x < b - 0.4:
                w = min(float(rng.uniform(0.5, 1.7)), b - x)
                h = float(rng.uniform(0.55, 1.0)) * (top - low)
                y = s * (side - 0.32)
                tone = enamel(tones[rng.integers(4)], 0.55, 0.75, "#6b563f", coat=0.0)
                kind = rng.random()
                if rng.random() < share:
                    if kind < 0.24 and top - low > 0.4:
                        r = min(0.24, (top - low) / 2.2)
                        p.cylinder(r, w - 0.2, (x + w / 2, y, top - r - 0.05), tone, "x", 32)
                        for q in (-0.3, 0.3):
                            p.cylinder(r + 0.012, 0.05, (x + w / 2 + q * w, y, top - r - 0.05), steel, "x", 32)
                        for q in (-1, 1):
                            p.cylinder(r * 0.8, 0.08, (x + w / 2 + q * (w / 2 - 0.08), y, top - r - 0.05), tone, "x", 32, )
                    else:
                        p.pill((w - 0.08, 0.55, h), (x + w / 2, y, top - h / 2), tone, 0.025)
                        face = y + s * 0.28
                        if kind < 0.55:
                            count = max(4, int(h / 0.055))
                            for q in range(count - 1):
                                p.box((w - 0.22, 0.02, 0.022), (x + w / 2, face, top - h * 0.12 - q * h * 0.76 / count), dark, 0.004, (30 * s, 0, 0))
                        else:
                            doors = max(1, round(w / 0.6))
                            for q in range(doors):
                                c = x + 0.04 + (w - 0.08) * (q + 0.5) / doors
                                p.pill(((w - 0.08) / doors - 0.05, 0.02, h - 0.1), (c, face, top - h / 2), tone, 0.008)
                                p.pill((0.03, 0.03, 0.1), (c + (w / doors) * 0.32, face + s * 0.012, top - h / 2), steel, 0.008)
                x += w
            for k, z in enumerate((top - 0.06, top - 0.12)):
                p.tube([(a - 0.5, s * (side + 0.02 - k * 0.05), z), (b + 0.5, s * (side + 0.02 - k * 0.05), z)], 0.018 - k * 0.004, steel, 8)


def bellows(length=0.7, width=2.0, low=0.5, high=3.1, color="#202124"):
    """Return a folded gangway between two cars, centred on zero."""
    p = Part("bellows")
    rubber = paint(color, 0.85, dirt=0.3)
    outline_ = rounded_rectangle(width, high - low, 0.22, 6)
    n = len(outline_)
    folds = max(3, int(length / 0.09)) * 2 + 1
    v, faces = [], []
    for k, x in enumerate(np.linspace(-length / 2, length / 2, folds)):
        grow = 1.0 if k % 2 else 0.93
        v.append(np.c_[np.full(n, x), outline_[:, 0] * grow, outline_[:, 1] * grow + (low + high) / 2])
    for k in range(folds - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append([k * n + i, (k + 1) * n + i, (k + 1) * n + j, k * n + j])
    p.raw(np.concatenate(v), faces, rubber)
    return p


def _merged(base, extra):
    """Return a car sheet with changes applied, so cars can share a design."""
    out = copy.deepcopy(base)
    for key, value in extra.items():
        out[key] = _merged(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else copy.deepcopy(value)
    return out


def train(name, **changes):
    """Return [(offset along the train, turned round, body mesh, equipment part)] from front to back.

    changes override values of every car, such as interior={"light": 8}.
    """
    sheet = spec(name) if isinstance(name, str) else name
    cars = {}
    for key, value in sheet["cars"].items():
        base = _merged(cars[value["like"]], {k: v for k, v in value.items() if k != "like"}) if "like" in value else value
        cars[key] = _merged(base, {}) if not changes else _merged(base, changes)
    built, out, at = {}, [], 0.0
    gap = sheet.get("gap", 0.5)
    order = sheet["train"]
    for k, item in enumerate(order):
        key, turned = (item, False) if isinstance(item, str) else (item["car"], item.get("turned", False))
        if key not in built:
            body, extra = car(cars[key])
            built[key] = (body, extra.mesh())
        length = cars[key]["length"]
        out.append((at - length / 2, turned, *built[key]))
        at -= length
        if k < len(order) - 1:
            if sheet.get("bellows"):
                body = cars[key]["body"]
                joint = bellows(gap + 0.3, body["width"] - 0.34, body["bottom"] + 0.1, body["top"] - 0.16).mesh()
                out.append((at - gap / 2, False, joint, None))
            at -= gap
    return out


__all__ = ["bellows", "car", "matrix", "names", "outline", "spec", "train"]
