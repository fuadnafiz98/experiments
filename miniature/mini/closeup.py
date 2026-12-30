"""Render one part of the kit near the lens, to check its detail."""

import argparse
import importlib
import math
from pathlib import Path

from .geometry import Part
from .materials import photo
from .render import OUTPUT, Renderer
from .stage import Finish, Lens, Stage


def main():
    """Run the command line."""
    parser = argparse.ArgumentParser(prog="python -m mini.closeup", description=__doc__)
    parser.add_argument("part", help="module and function, such as vehicles.tram")
    parser.add_argument("--angle", type=float, default=35, help="degrees around the part, 0 is the front")
    parser.add_argument("--height", type=float, default=28, help="degrees above the ground")
    parser.add_argument("--distance", type=float, default=26)
    parser.add_argument("--aim", type=float, nargs=3, default=(0, 0, 1.6))
    parser.add_argument("--field", type=float, default=22)
    parser.add_argument("--samples", type=int, default=48)
    parser.add_argument("--output")
    options = parser.parse_args()
    module, name = options.part.rsplit(".", 1)
    stage = Stage()
    stage.sky_photo("kloofendal_48d_partly_cloudy_puresky", 0.55, 60)
    stage.sun(options.angle + 70, 45, 3.4, "#ffe9cc", 0.5)
    Part("floor").slab(-60, 60, -60, 60, -0.3, 0, photo("asphalt_02", 7, brightness=1.2), 0).object()
    made = getattr(importlib.import_module(f"mini.kit.{module}"), name)()
    for part in made if isinstance(made, tuple) else (made,):
        part.object((0, 0, 0))
    a, h = math.radians(options.angle), math.radians(options.height)
    x, y, z = options.aim
    d = options.distance
    eye = (x + d * math.cos(a) * math.cos(h), y + d * math.sin(a) * math.cos(h), z + d * math.sin(h))
    stage.lens = Lens(eye=eye, target=(x, y, z), focus=(x, y, z), field=options.field, aperture=0.02)
    stage.finish = Finish(exposure=0.2, contrast=1.2)
    renderer = Renderer(stage, "preview")
    renderer.width, renderer.height = 960, 720
    stage.mount(960, 720)
    stage.scene.render.resolution_x, stage.scene.render.resolution_y = 960, 720
    path = Path(options.output) if options.output else OUTPUT / "closeups" / f"{name}.png"
    renderer.save(renderer.still(0, options.samples), path)
    print(path)


if __name__ == "__main__":
    main()
