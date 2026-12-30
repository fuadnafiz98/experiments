"""Hand a scene to Bloodshot and finish the light it sends back.

python -m mini.plate write night_tram FOLDER saves shapes, materials, pictures, lamps and the lens.
python -m mini.plate finish night_tram LIGHT.exr OUT.png applies the colours of the scene to a linear picture.
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

import bpy
import numpy as np
from PIL import Image

from . import assets, compose, noise
from .materials import rgb
from .render import Renderer, load

SIDE = 1024
TURN = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)


def _facts(material):
    f = json.loads(material.get("facts", "{}"))
    for name in ("paths", "settings"):
        if name in f:
            f[name] = dict(f[name])
    return f


def _linear(image):
    x = np.asarray(image.convert("RGB"), np.float32) / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _display(x):
    x = np.clip(x, 0, 1)
    return Image.fromarray((np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255 + 0.5).astype(np.uint8))


def _relief(height, metres, side):
    """Turn a height picture in metres into a normal picture."""
    across = metres[0] / side[0], metres[1] / side[1]
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / (2 * across[0])
    dy = (np.roll(height, 1, 0) - np.roll(height, -1, 0)) / (2 * across[1])
    n = np.dstack([-dx, -dy, np.ones_like(dx)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return Image.fromarray(((n * 0.5 + 0.5) * 255 + 0.5).astype(np.uint8))


def _cloud(shape, metres, size, seed, octaves=5):
    """Smooth random patches between 0 and 1. size is their width in metres."""
    rng = np.random.default_rng(seed)
    out, weight, total = np.zeros(shape, np.float32), 1.0, 0.0
    for k in range(octaves):
        cells = [max(2, int(m / size * 2**k)) for m in (metres[1], metres[0])]
        grid = Image.fromarray(rng.random(cells).astype(np.float32))
        out += weight * np.asarray(grid.resize((shape[1], shape[0]), Image.BICUBIC))
        total += weight
        weight *= 0.55
    return out / total


def _drops(shape, metres, amount, seed=3):
    """Raindrops on a surface as heights in metres."""
    rng = np.random.default_rng(seed)
    out = np.zeros(shape, np.float32)
    ky, kx = shape[0] / metres[1], shape[1] / metres[0]
    for _ in range(int(metres[0] * metres[1] * 420 * amount)):
        r = rng.uniform(0.003, 0.009)
        x, y = rng.uniform(0, shape[1]), rng.uniform(0, shape[0])
        a, b = r * kx, r * ky
        x0, x1, y0, y1 = int(max(x - a, 0)), int(min(x + a + 2, shape[1])), int(max(y - b, 0)), int(min(y + b + 2, shape[0]))
        if x1 <= x0 or y1 <= y0:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dome = np.sqrt(np.maximum(1 - ((xx - x) / a) ** 2 - ((yy - y) / b) ** 2, 0)) * r * 0.4
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], dome)
    return out


class Plate:
    """Collects a stage in the plain form that the Bloodshot film reads."""

    def __init__(self, stage, folder):
        self.stage, self.folder = stage, Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.materials, self.pictures, self.parts, self.places = {}, [], [], []
        self.known = {}
        self.sky = [0.0] * 6

    def picture(self, image):
        self.pictures.append(f"tex{len(self.pictures)}.png")
        image.save(self.folder / self.pictures[-1], compress_level=1)
        return len(self.pictures) - 1

    def add(self, key, color=(1, 1, 1), rough=0.5, metal=0.0, glow=(0, 0, 0), glass=0.0, coat=0.0, coat_rough=0.05, maps=(), size=None, thin=0.0, coat_relief=-1):
        maps = [*maps, -1, -1, -1, -1][:4]
        self.materials[key] = {"row": [*color, rough, metal, *glow, glass, coat, coat_rough, thin, *maps, coat_relief], "id": len(self.materials), "size": size}
        return self.materials[key]

    def surface(self, material, pane=False):
        """Translate one material."""
        key = (material.name, pane)
        if key in self.materials:
            return self.materials[key]
        f = _facts(material)
        kind = f.get("kind")
        if pane or kind in ("clear_pane", "clear_glass"):
            tint = np.sqrt(np.array(rgb(f["settings"].get("tint", "#8fa39c") if pane else f.get("tint", "#eef4f2"))[:3]))
            if pane:
                rain = f["settings"].get("rain", 0)
                relief = self.picture(_relief(_drops((SIDE, SIDE), (1.4, 1.4), rain), (1.4, 1.4), (SIDE, SIDE))) if rain else -1
                return self.add(key, tuple(tint), 0.0, glass=1.52, thin=0.006, maps=(-1, -1, relief), size=1.4)
            return self.add(key, tuple(tint), 0.0, glass=1.52, thin=0.005)
        if kind == "light":
            return self.add(key, (0, 0, 0), 1.0, glow=tuple(np.array(rgb(f["color"])[:3]) * f["strength"]))
        if kind == "screen":
            image = bpy.data.images[f["image"]]
            w, h = image.size
            pixels = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(pixels)
            shown = Image.fromarray((pixels.reshape(h, w, 4)[::-1, :, :3] * 255 + 0.5).astype(np.uint8))
            return self.add(key, (0, 0, 0), 0.2, glow=(f["strength"],) * 3, maps=(-1, -1, -1, self.picture(shown)), size=("panel", *f["size"]))
        if kind == "mirror":
            return self.add(key, rgb(f["color"])[:3], 0.08, 0.95)
        if kind in ("paint", "enamel"):
            dirt = 0.22 * f["dirt"]
            color = np.array(rgb(f["color"])[:3]) * 0.9 * (1 - dirt) + np.array(rgb(f["dirt_color"])[:3]) * dirt
            return self.add(key, tuple(color), min(1, f["rough"] + 0.1 * f["dirt"]), f["metal"], coat=f["coat"] * 0.85, coat_rough=0.06)
        if kind == "photo":
            return self._photo(key, f)
        if kind == "wet_road":
            return self._road(key, f)
        if kind == "_coat":
            return self._livery(key, f)
        color = f.get("color") or (f.get("colors") or [None])[0] or f.get("wall") or f.get("a") or "#808078"
        return self.add(key, tuple(rgb(color)[:3]), f.get("rough") or 0.7)

    def _photo(self, key, f):
        maps = assets.texture(f["name"])
        side = (SIDE, SIDE)
        x = np.clip(_linear(Image.open(maps["color"]).resize(side, Image.LANCZOS)) * f["brightness"], 0, 1)
        if f["tint"]:
            grey = (x @ [0.2126, 0.7152, 0.0722])[..., None] * 2.4
            x = x * (1 - f["tint_amount"]) + grey * np.array(rgb(f["tint"])[:3]) * f["tint_amount"]
        soil = np.clip((_cloud(side, (1, 1), 0.35, 1) - 0.45) * 5, 0, 1)[..., None] * f["stain"]
        x = x * (1 - soil) + x * np.array(rgb(f["stain_color"])[:3]) * soil
        rough = f["rough"]
        surface = -1
        if rough is None and "rough" in maps:
            r = np.asarray(Image.open(maps["rough"]).convert("L").resize(side, Image.LANCZOS))
            surface, rough = self.picture(Image.fromarray(np.dstack([r * 0, r, r * 0]))), 1.0
        metres = (f["size"],) * 2
        relief = -1
        if "height" in maps and f["bump"]:
            h = np.asarray(Image.open(maps["height"]).convert("F").resize(side, Image.LANCZOS))
            h = (h - h.min()) / max(np.ptp(h), 1e-6)
            relief = self.picture(_relief(h * 0.02 * f["size"] * f["bump"] * 0.4, metres, side))
        return self.add(key, (1, 1, 1), 0.8 if rough is None else rough, f["metal"], maps=(self.picture(_display(x)), surface, relief), size=f["size"])

    def _road(self, key, f):
        maps = assets.texture(f["name"])
        size, tiles = f["size"], 8
        side = (4096, 4096)
        metres = (size * tiles,) * 2

        def spread(image):
            step = side[0] // tiles
            small = np.asarray(image.resize((step, step), Image.LANCZOS))
            return np.tile(small, (tiles, tiles) + (1,) * (small.ndim - 2))

        x = _linear(Image.fromarray(spread(Image.open(maps["color"]).convert("RGB"))))
        x = x * (0.4 + 0.6 * np.array(rgb(f["tint"])[:3]))
        h = spread(Image.open(maps["height"]).convert("F")).astype(np.float32)
        h = (h - h.min()) / max(np.ptp(h), 1e-6)
        broad = _cloud(side, metres, f["patch"], 7, 4)
        level = np.quantile(broad, 1 - (0.25 + 0.45 * f["puddles"]))
        pool = np.clip((broad - 0.05 * h - level) / 0.035 + 0.5, 0, 1)
        x = x * (1 - 0.5 * pool[..., None])
        film = 0.17 - 0.145 * pool
        surface = self.picture(Image.fromarray((np.dstack([film * 0, film, film * 0]) * 255 + 0.5).astype(np.uint8)))
        ripple = (_cloud(side, metres, 0.35, 5, 3) - 0.5) * 0.0011
        relief = self.picture(_relief(h * 0.0042 * (1 - pool) + ripple, metres, side))
        return self.add(key, (1, 1, 1), 1.0, coat=1.0, coat_rough=0.05, maps=(self.picture(_display(x)), surface, relief), size=size * tiles, coat_relief=relief)

    def _livery(self, key, f):
        paths, look = f["paths"], f["settings"]
        color = _linear(Image.open(paths["color"]))
        surface = np.asarray(Image.open(paths["surface"]).convert("RGB"), np.float32) / 255
        level = np.asarray(Image.open(paths["level"]).convert("L"), np.float32) / 255
        side = (color.shape[1], color.shape[0])
        metres = look.get("metres", (13.4, 3.4))
        soil = np.clip((_cloud(level.shape, metres, 0.6, 2) - 0.5) * 3, 0, 1) * look.get("dirt", 0.3)
        color = color * (1 - soil[..., None]) + np.array(rgb(look.get("dirt_color", "#3d3126"))[:3]) * soil[..., None]
        rough = look.get("rough", 0.24) + 0.45 * soil
        rest = self.picture(Image.fromarray((np.dstack([soil * 0, rough, surface[..., 1] * 0.9]) * 255).clip(0, 255).astype(np.uint8)))
        beads = _drops(level.shape, metres, look.get("rain", 0)) if look.get("rain") else 0
        relief = self.picture(_relief(level * 0.05, metres, side))
        wet = self.picture(_relief(level * 0.03 + beads, metres, side)) if look.get("rain") else relief
        lit = self.picture(_display(color * surface[..., 2:3]))
        glow = (look.get("sign", 4.0),) * 3 if surface[..., 2].max() > 0.1 else (0, 0, 0)
        return self.add(key, (1, 1, 1), 1.0, 1.0, glow=glow, coat=look.get("coat", 1.0) * 0.9, coat_rough=0.03, maps=(self.picture(_display(color)), rest, relief, lit if glow[0] else -1), size="livery", coat_relief=wet)

    def shape(self, mesh, slot, matrix):
        """Store the triangles of one material of a mesh and return the part numbers with their materials."""
        world = None
        material = mesh.materials[slot] if slot < len(mesh.materials) else None
        if material is None:
            return []
        kind = _facts(material).get("kind")
        fixed = kind in ("photo", "wet_road")
        key = (mesh.name, slot, tuple(np.round(np.array(matrix), 4).ravel()) if fixed else None)
        if key in self.known:
            return self.known[key]
        if fixed:
            world = np.array(matrix)
        mesh.calc_loop_triangles()
        count = len(mesh.loop_triangles)
        loops, owner = np.empty(count * 3, np.int32), np.empty(count, np.int32)
        polygon = np.empty(count, np.int32)
        mesh.loop_triangles.foreach_get("loops", loops)
        mesh.loop_triangles.foreach_get("material_index", owner)
        mesh.loop_triangles.foreach_get("polygon_index", polygon)
        corner = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("vertex_index", corner)
        place = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", place)
        normal = np.empty(len(mesh.loops) * 3, np.float32)
        mesh.corner_normals.foreach_get("vector", normal)
        place, normal = place.reshape(-1, 3), normal.reshape(-1, 3)
        loops = loops.reshape(-1, 3)[owner == slot]
        polygon = polygon[owner == slot]
        if not len(loops):
            self.known[key] = []
            return []
        groups = [(loops, False)]
        livery = None
        if kind == "_coat":
            facts = _facts(material)
            livery = np.empty(len(mesh.loops) * 2, np.float32)
            mesh.uv_layers["livery"].data.foreach_get("uv", livery)
            livery = livery.reshape(-1, 2)
            mask = np.asarray(Image.open(facts["paths"]["surface"]).convert("RGB"))[..., 0]
            spot = livery[loops].mean(1)
            seen = mask[((1 - spot[:, 1]) * mask.shape[0]).astype(int).clip(0, mask.shape[0] - 1), (spot[:, 0] * mask.shape[1]).astype(int).clip(0, mask.shape[1] - 1)] > 127
            groups = [(loops[~seen], False), (loops[seen], True)]
        out = []
        for chosen, pane in groups:
            if not len(chosen):
                continue
            surface = self.surface(material, pane)
            flat = chosen.ravel()
            p, n = place[corner[flat]], normal[flat]
            q = p if world is None else p @ world[:3, :3].T + world[:3, 3]
            size = surface["size"]
            if size == "livery":
                uv = livery[flat]
            elif isinstance(size, tuple):
                uv = np.c_[p[:, 0] / size[1] + 0.5, p[:, 2] / size[2] + 0.5]
            elif size:
                face = np.cross(q[1::3] - q[::3], q[2::3] - q[::3])
                axis = np.repeat(np.abs(face).argmax(1), 3)
                uv = np.where((axis == 0)[:, None], q[:, [1, 2]], np.where((axis == 1)[:, None], q[:, [0, 2]], q[:, [0, 1]])) / size
            else:
                uv = np.zeros((len(p), 2))
            self.parts.append((p @ TURN.T, n @ TURN.T, np.c_[uv[:, 0], 1 - uv[:, 1]]))
            out.append((len(self.parts) - 1, surface["id"]))
        self.known[key] = out
        return out

    def write(self, width, height):
        bpy.context.view_layer.update()
        for obj in self.stage.scene.objects:
            if obj.type != "MESH" or obj.hide_render:
                continue
            m = np.array(obj.matrix_world)
            for slot in range(len(obj.data.materials)):
                for part, material in self.shape(obj.data, slot, m):
                    r = TURN @ m[:3, :3] @ TURN.T
                    self.places.append([part, material, *r[:, 0], *r[:, 1], *r[:, 2], *(TURN @ m[:3, 3])])
        lights = []
        for obj in self.stage.scene.objects:
            if obj.type == "LIGHT" and obj.data.type == "POINT":
                power = np.array(obj.data.color) * obj.data.energy / (4 * np.pi)
                lights.append([*(TURN @ np.array(obj.location)), *power, obj.data.shadow_soft_size, float(obj.visible_glossy)])
        lens = self.stage.lens
        _, _, forward = lens.basis()
        eye, way = np.array(lens.eye, float), np.asarray(forward, float)
        camera = [*(TURN @ eye), *(TURN @ (eye + way)), lens.field, float((np.array(lens.focus, float) - eye) @ way), lens.aperture]

        def save(name, rows):
            np.array(rows, "<f4").tofile(self.folder / name)

        save("places.bin", self.places)
        save("materials.bin", [m["row"] for m in self.materials.values()])
        save("lights.bin", lights)
        save("lens.bin", camera)
        save("counts.bin", [len(self.pictures), width, height, *self.sky])
        self._shapes()
        print(f"{len(self.parts)} parts, {len(self.places)} places, {sum(len(p[0]) for p in self.parts) // 3} triangles, {len(self.materials)} materials, {len(self.pictures)} pictures, {len(lights)} lamps")

    def _shapes(self):
        """Write the parts as one binary glTF file, one node per part."""
        data, views, readers, meshes, nodes = [], [], [], [], []
        at = 0
        for k, columns in enumerate(self.parts):
            use = {}
            for name, values in zip(("POSITION", "NORMAL", "TEXCOORD_0"), columns):
                values = np.asarray(values, "<f4")
                raw = values.tobytes()
                views.append({"buffer": 0, "byteOffset": at, "byteLength": len(raw), "target": 34962})
                reader = {"bufferView": len(views) - 1, "componentType": 5126, "count": len(values), "type": "VEC2" if values.shape[1] == 2 else "VEC3"}
                if name == "POSITION":
                    reader |= {"min": values.min(0).tolist(), "max": values.max(0).tolist()}
                readers.append(reader)
                use[name] = len(readers) - 1
                data.append(raw)
                at += len(raw)
            order = np.arange(len(columns[0]), dtype="<u4").tobytes()
            views.append({"buffer": 0, "byteOffset": at, "byteLength": len(order), "target": 34963})
            readers.append({"bufferView": len(views) - 1, "componentType": 5125, "count": len(columns[0]), "type": "SCALAR"})
            data.append(order)
            at += len(order)
            meshes.append({"primitives": [{"attributes": use, "indices": len(readers) - 1}]})
            nodes.append({"name": f"part{k}", "mesh": k})
        head = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": meshes, "accessors": readers, "bufferViews": views, "buffers": [{"byteLength": at}]}).encode()
        head += b" " * (-len(head) % 4)
        with open(self.folder / "parts.glb", "wb") as file:
            file.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(head) + 8 + at))
            file.write(struct.pack("<I4s", len(head), b"JSON") + head)
            file.write(struct.pack("<I4s", at, b"BIN\0"))
            for raw in data:
                file.write(raw)


def _read(path):
    """Load a linear EXR picture, top row first."""
    image = bpy.data.images.load(str(Path(path).resolve()))
    image.colorspace_settings.name = "Non-Color"
    w, h = image.size
    pixels = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(pixels)
    return pixels.reshape(h, w, 4)[::-1, :, :3].copy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("write", "finish"))
    parser.add_argument("scene")
    parser.add_argument("source")
    parser.add_argument("output", nargs="?")
    parser.add_argument("--quality", default="final")
    parser.add_argument("--guides", help="folder with the albedo and normal pictures")
    options = parser.parse_args()
    stage = load(options.scene)
    if options.action == "write":
        stage.scene.frame_set(1)
        renderer = Renderer(stage, options.quality)
        plate = Plate(stage, options.source)
        sky = compose.sheet(options.scene).get("sky", {})
        if "horizon" in sky:
            low, high = (np.array(rgb(sky[k])[:3]) * sky.get("strength", 1.0) for k in ("horizon", "top"))
            plate.sky = [*low, *high]
        plate.write(renderer.width, renderer.height)
        return
    light = _read(options.source)
    guides = [_read(next(Path(options.guides).glob(f"*_{name}.exr"))) for name in ("albedo", "normal")] if options.guides else []
    picture = stage.finish.apply(noise.clean(light, *guides), 0)
    Image.fromarray((picture * 255 + 0.5).astype(np.uint8)).save(options.output)


if __name__ == "__main__":
    main()
