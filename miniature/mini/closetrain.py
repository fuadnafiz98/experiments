"""Render a train from its spec sheet near the lens: python -m mini.closetrain hiroden_800."""

import argparse
import math
from pathlib import Path

import bpy
import mathutils

from . import rolling
from .geometry import Part, place
from .geometry import Path as Line
from .kit.rail import track
from .materials import photo, rgb
from .render import OUTPUT, Renderer
from .stage import Finish, Lens, Stage


def panel(at, aim, size, watts, color="#ffffff"):
    """Hang a soft light that shows up as a clean bar in reflections."""
    data = bpy.data.lights.new("panel", "AREA")
    data.shape, data.size, data.size_y = "RECTANGLE", *size
    data.energy, data.color = watts, rgb(color)[:3]
    obj = bpy.data.objects.new("panel", data)
    obj.location = at
    obj.rotation_euler = (mathutils.Vector(at) - mathutils.Vector(aim)).to_track_quat("Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(obj)


def studio(stage, angle):
    """Build a dark room with a polished floor and long soft lights."""
    stage.sky("#0b0d11", "#050608", 0.25)
    Part("floor").slab(-60, 60, -60, 60, -0.3, 0, photo("concrete_floor_worn_001", 6, brightness=0.35, rough=0.22, stain=0.2), 0).object()
    side = 1 if angle >= 0 else -1
    panel((-7, 0, 9.5), (-7, 0, 0), (26, 1.6), 2600, "#fff4e4")
    panel((-6, side * 9, 5.5), (-6, 0, 1.6), (24, 0.9), 1500, "#ffffff")
    panel((9, -side * 6, 5.0), (0, 0, 2.0), (1.0, 5.0), 900, "#dfeaff")
    panel((10, side * 4.5, 6.5), (0, 0, 1.5), (5.0, 1.0), 700, "#ffe6c6")


def outside(stage, sky, turn):
    """Stand the train on ballasted track at a photographed place, which its windows reflect."""
    stage.sky_photo(sky, 1.0, turn, "4k")
    Part("ground").slab(-70, 70, -70, 70, -0.9, -0.62, photo("aerial_grass_rock", 9, stain=0.2), 0).object()
    track(Line([(-60, 0, -0.306), (40, 0, -0.306)], smooth=False), reach=(38, 78)).object()


def main():
    """Run the command line."""
    parser = argparse.ArgumentParser(prog="python -m mini.closetrain", description=__doc__)
    parser.add_argument("train", choices=rolling.names())
    parser.add_argument("--angle", type=float, default=35, help="degrees around the front")
    parser.add_argument("--height", type=float, default=22)
    parser.add_argument("--distance", type=float, default=34)
    parser.add_argument("--aim", type=float, nargs=3, default=(-4.5, 0, 1.9))
    parser.add_argument("--field", type=float, default=24)
    parser.add_argument("--samples", type=int, default=48)
    parser.add_argument("--size", type=int, nargs=2, default=(960, 720))
    parser.add_argument("--sky", default="autumn_field", help="any Poly Haven sky photo")
    parser.add_argument("--turn", type=float, default=0.0, help="spin the sky photo in degrees")
    parser.add_argument("--studio", action="store_true", help="use a dark room with long soft lights")
    parser.add_argument("--output")
    options = parser.parse_args()
    stage = Stage()
    if options.studio:
        studio(stage, options.angle)
    else:
        outside(stage, options.sky, options.turn)
    for at, turned, body, extra in rolling.train(options.train):
        for mesh in (body, extra):
            if mesh is not None:
                place(mesh, (at, 0, 0), 180 if turned else 0)
    a, h = math.radians(options.angle), math.radians(options.height)
    x, y, z = options.aim
    d = options.distance
    eye = (x + d * math.cos(a) * math.cos(h), y + d * math.sin(a) * math.cos(h), z + d * math.sin(h))
    stage.lens = Lens(eye=eye, target=(x, y, z), focus=(x, y, z), field=options.field, aperture=0.01)
    stage.finish = Finish(exposure=0.1, contrast=1.1)
    renderer = Renderer(stage, "preview")
    renderer.width, renderer.height = options.size
    stage.mount(*options.size)
    stage.scene.render.resolution_x, stage.scene.render.resolution_y = options.size
    path = Path(options.output) if options.output else OUTPUT / "trains" / f"{options.train}.png"
    renderer.save(renderer.still(0, options.samples), path)
    print(path)


if __name__ == "__main__":
    main()
