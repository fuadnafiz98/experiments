"""Render stills, shots and the whole film."""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

import bpy
import numpy as np
from PIL import Image

from . import compose, lamps
from .stage import Stage

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"
QUALITY = {
    "draft": {"size": (360, 640), "still": 24, "moving": 16},
    "preview": {"size": (540, 960), "still": 64, "moving": 32},
    "final": {"size": (1080, 1920), "still": 96, "moving": 48},
}


def reel():
    """Return the shot list."""
    return json.loads((ROOT / "reel.json").read_text())


def load(name):
    """Build a scene file on a new stage."""
    stage = Stage()
    if name in compose.names():
        compose.build(name, stage)
    else:
        importlib.import_module(f"mini.scenes.{name}").build(stage)
    return stage


class Renderer:
    """Renders one stage. The background is rendered once and reused for every frame."""

    def __init__(self, stage, quality="final", scale=1.0):
        self.stage = stage
        self.settings = QUALITY[quality]
        self.width, self.height = (int(v * scale) // 2 * 2 for v in self.settings["size"])
        stage.mount(self.width, self.height)
        scene = stage.scene
        scene.render.resolution_x, scene.render.resolution_y = self.width, self.height
        scene.render.resolution_percentage = 100
        scene.render.use_persistent_data = True
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "16"
        scene.render.image_settings.exr_codec = "ZIP"
        cycles = scene.cycles
        cycles.device = "CPU"
        cycles.use_denoising = True
        cycles.denoiser = "OPENIMAGEDENOISE"
        cycles.use_adaptive_sampling = True
        cycles.adaptive_threshold = 0.02
        cycles.max_bounces, cycles.diffuse_bounces, cycles.glossy_bounces = 5, 2, 2
        cycles.transmission_bounces, cycles.transparent_max_bounces = 2, 4
        cycles.caustics_reflective = cycles.caustics_refractive = False
        cycles.sample_clamp_indirect = 4.0
        self.background = None

    def _light(self, samples, region=None):
        scene = self.stage.scene
        scene.cycles.samples = samples
        scene.render.use_border = scene.render.use_crop_to_border = region is not None
        if region:
            x0, y0, x1, y1 = region
            scene.render.border_min_x, scene.render.border_max_x = x0 / self.width, x1 / self.width
            scene.render.border_min_y, scene.render.border_max_y = 1 - y1 / self.height, 1 - y0 / self.height
        with tempfile.TemporaryDirectory() as folder:
            scene.render.filepath = str(Path(folder) / "light.exr")
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(scene.render.filepath)
            w, h = image.size
            pixels = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(pixels)
            bpy.data.images.remove(image)
        return pixels.reshape(h, w, 4)[::-1, :, :3].copy()

    def still(self, t, samples=None):
        """Render a complete frame at a time in seconds."""
        self.stage.pose(t)
        return self._light(samples or self.settings["still"])

    def frame(self, t):
        """Render a frame, reusing the background outside the moving region."""
        if self.background is None:
            for obj, _ in self.stage.movers:
                obj.hide_render = True
                for child in obj.children_recursive:
                    child.hide_render = True
            self.background = self._light(self.settings["still"])
            for obj, _ in self.stage.movers:
                for child in obj.children_recursive:
                    child.hide_render = False
        self.stage.pose(t)
        region = self.stage.moving_region(self.width, self.height)
        if region is None:
            return self.background.copy()
        part = self._light(self.settings["moving"], region)
        x0, y0, x1, y1 = region
        y1, x1 = y0 + part.shape[0], x0 + part.shape[1]
        soft = max(4, self.height // 90)
        yy, xx = np.mgrid[: y1 - y0, : x1 - x0]
        far = np.full(yy.shape, soft)
        for edge, limit, distance in ((x0, 0, xx), (y0, 0, yy), (x1, self.width, x1 - x0 - 1 - xx), (y1, self.height, y1 - y0 - 1 - yy)):
            if edge != limit:
                far = np.minimum(far, distance)
        weight = (far / soft)[..., None].astype(np.float32)
        weight = weight * weight * (3 - 2 * weight)
        out = self.background.copy()
        out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1 - weight) + part * weight
        return out

    def save(self, light, path, seed=0):
        """Finish a frame and write it as a PNG."""
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = self.stage.finish.apply(lamps.draw(self.stage, light), seed)
        Image.fromarray((picture * 255 + 0.5).astype(np.uint8)).save(path)


def render_still(name, t, quality, scale=1.0, path=None):
    """Render one still of a scene."""
    began = time.time()
    renderer = Renderer(load(name), quality, scale)
    built = time.time()
    path = Path(path) if path else OUTPUT / "stills" / f"{name}.png"
    renderer.save(renderer.still(t), path)
    print(f"{name}: built in {built - began:.1f}s, rendered in {time.time() - built:.1f}s, {path}", flush=True)


def render_shot(name, seconds, start, rate, quality, scale=1.0):
    """Render every frame of a shot. Finished frames are kept, so a stopped render resumes."""
    folder = OUTPUT / "frames" / quality / name
    count = round(seconds * rate)
    todo = [i for i in range(count) if not (folder / f"{i:04d}.png").exists()]
    if not todo:
        return folder
    renderer = Renderer(load(name), quality, scale)
    began = time.time()
    for done, i in enumerate(todo, 1):
        renderer.save(renderer.frame(start + i / rate), folder / f"{i:04d}.png", i)
        print(f"{name} {i + 1}/{count}, {(time.time() - began) / done:.1f}s a frame", flush=True)
    return folder


def encode(folders, rate, path, size=(1080, 1920)):
    """Join frame folders into one video."""
    path.parent.mkdir(parents=True, exist_ok=True)
    listing = path.with_suffix(".txt")
    lines = [f"file '{frame.resolve()}'\nduration {1 / rate}" for folder in folders for frame in sorted(folder.glob("*.png"))]
    listing.write_text("\n".join(lines) + "\n")
    scale = f"scale={size[0]}:{size[1]}:flags=lanczos:out_color_matrix=bt709,fps={rate}"
    colour = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-vf", scale, "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p", *colour, "-movflags", "+faststart", str(path)], check=True)
    listing.unlink()
    return path


def main():
    """Run the command line."""
    parser = argparse.ArgumentParser(prog="python -m mini.render", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the shots in reel.json")
    still = commands.add_parser("still", help="render one picture of a scene")
    still.add_argument("scene")
    still.add_argument("--time", type=float, default=0.8)
    still.add_argument("--output")
    shot = commands.add_parser("shot", help="render one scene as a video")
    shot.add_argument("scene")
    shot.add_argument("--seconds", type=float, default=2.0)
    film = commands.add_parser("film", help="render every shot in reel.json and join them")
    film.add_argument("--only", nargs="*", help="render the frames of these scenes and skip joining")
    for command in (still, shot, film):
        command.add_argument("--quality", choices=QUALITY, default="draft")
        command.add_argument("--scale", type=float, default=1.0, help="multiply the picture size")
    options = parser.parse_args()
    plan = reel()
    if options.command == "list":
        for item in plan["shots"]:
            print(f"{item['scene']:<12} {item['seconds']}s")
    elif options.command == "still":
        render_still(options.scene, options.time, options.quality, options.scale, options.output)
    elif options.command == "shot":
        folder = render_shot(options.scene, options.seconds, 0.0, plan["rate"], options.quality, options.scale)
        print(encode([folder], plan["rate"], OUTPUT / f"{options.scene}.mp4"))
    else:
        shots = [s for s in plan["shots"] if not options.only or s["scene"] in options.only]
        folders = [render_shot(s["scene"], s["seconds"], s.get("start", 0.0), plan["rate"], options.quality, options.scale) for s in shots]
        if not options.only:
            print(encode(folders, plan["rate"], OUTPUT / "film.mp4"))


if __name__ == "__main__":
    main()
