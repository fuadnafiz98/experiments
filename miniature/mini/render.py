"""Render stills, shots and the whole film."""

from __future__ import annotations

import argparse
import importlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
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
    "final": {"size": (1080, 1920), "still": 160, "moving": 48},
}


def reel(name="reel"):
    """Return a shot list: reel.json, or a file from the reels folder."""
    return json.loads((ROOT / "reel.json" if name == "reel" else ROOT / "reels" / f"{name}.json").read_text(encoding="utf-8"))


def load(name):
    """Build a scene file on a new stage."""
    stage = Stage()
    if name in compose.names():
        compose.build(name, stage)
    else:
        importlib.import_module(f"mini.scenes.{name}").build(stage)
    return stage


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _spread(x, size):
    kernel = np.ones(size) / size
    for axis in (0, 1):
        pad = [(size // 2, size // 2) if k == axis else (0, 0) for k in (0, 1)]
        x = np.apply_along_axis(np.convolve, axis, np.pad(x, pad, mode="edge"), kernel, "valid")
    return x


def _changed(new, old, size=13):
    """Return how surely each pixel differs, so that noise in still parts never flickers.

    Noise in gravel or grass averages out over a small area, but a shadow or a train does not.
    """
    size = size if min(new.shape[:2]) > size * 2 else 1
    level = _spread(old.mean(-1), size) + 0.02
    moved = np.max([np.abs(_spread(new[..., k] - old[..., k], size)) for k in range(3)], 0)
    rough = np.max([_spread(np.abs(new[..., k] - old[..., k]), size) for k in range(3)], 0)
    shift = _smooth((moved / level - 0.03) / 0.05)
    detail = _smooth((rough / level - 0.2) / 0.15)
    sure = np.maximum(shift, detail)
    return np.maximum(sure, _smooth(_spread(sure, size) * 2.5 - 0.5)).astype(np.float32)


def _enlarge(picture, width, height):
    """Resize linear light smoothly."""
    layers = [Image.fromarray(picture[..., k]).resize((width, height), Image.Resampling.BICUBIC) for k in range(3)]
    return np.stack([np.asarray(layer) for layer in layers], -1)


def _zoom(picture, size, middle):
    """Enlarge a picture around a point, given as shares of its width and height."""
    if size == 1.0:
        return picture
    height, width = picture.shape[:2]
    x, y = (1 - 1 / size) * middle[0] * width, (1 - 1 / size) * middle[1] * height
    box = (x, y, x + width / size, y + height / size)
    return np.stack([np.asarray(Image.fromarray(picture[..., c].astype(np.float32)).resize((width, height), Image.BICUBIC, box)) for c in range(3)], 2)


def _border(low, high, size, soft):
    """Return a weight that fades out at the edges of a box, except along the edges of the picture."""
    yy, xx = np.mgrid[low[1] : high[1], low[0] : high[0]]
    far = np.full(yy.shape, soft, float)
    for edge, limit, distance in ((low[0], 0, xx - low[0]), (low[1], 0, yy - low[1]), (high[0], size[0], high[0] - 1 - xx), (high[1], size[1], high[1] - 1 - yy)):
        if edge != limit:
            far = np.minimum(far, distance)
    return _smooth(far / soft)[..., None].astype(np.float32)


def graphics():
    """Turn on the graphics chip and return its kind, or None when there is none.

    OPTIX and CUDA are NVIDIA cards and METAL is a Mac. OPTIX is the faster of the two on RTX cards.
    """
    preferences = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "METAL"):
        try:
            preferences.compute_device_type = kind
        except TypeError:
            continue
        preferences.refresh_devices()
        for device in preferences.devices:
            device.use = device.type == kind
        if any(device.use for device in preferences.devices):
            return kind
    return None


class Renderer:
    """Renders one stage. The background is rendered once and reused for every frame."""

    def __init__(self, stage, quality="final", scale=1.0, keep=None, rate=24, device="auto", size=None):
        self.stage, self.keep = stage, keep
        self.shutter = 0.5 / rate
        self.settings = QUALITY[quality]
        self.width, self.height = (int(v * scale) // 2 * 2 for v in size or self.settings["size"])
        kind = None if device.startswith("cpu") else graphics()
        gpu = kind is not None
        if device == "gpu" and not gpu:
            sys.exit("No NVIDIA or Apple graphics chip was found.")
        print(f"Rendering on {kind or 'the processor'}", flush=True)
        stage.mount(self.width, self.height, portal=gpu or device == "cpu-portal")
        scene = stage.scene
        scene.render.resolution_x, scene.render.resolution_y = self.width, self.height
        scene.render.resolution_percentage = 100
        scene.render.use_persistent_data = True
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "16"
        scene.render.image_settings.exr_codec = "ZIP"
        cycles = scene.cycles
        cycles.device = "GPU" if gpu else "CPU"
        cycles.use_denoising = True
        cycles.denoiser = "OPENIMAGEDENOISE"
        cycles.denoising_use_gpu = gpu
        cycles.use_adaptive_sampling = True
        cycles.adaptive_threshold = 0.02
        cycles.max_bounces, cycles.diffuse_bounces, cycles.glossy_bounces = 8, 2, 4
        cycles.transmission_bounces, cycles.transparent_max_bounces = 4, 16
        cycles.caustics_reflective = cycles.caustics_refractive = False
        cycles.sample_clamp_indirect = 4.0
        self.background = None
        self.saver, self.saving = ThreadPoolExecutor(1), None

    def _light(self, samples, region=None, half=False):
        """Render the picture, or a region of it, as linear light.

        Blender rounds the borders of a region down, so they aim at the middle of a pixel.
        """
        scene = self.stage.scene
        scene.render.resolution_percentage = 50 if half else 100
        scene.cycles.samples = samples
        scene.cycles.adaptive_threshold = 0.02 if samples >= self.settings["still"] else 0.05
        scene.render.use_border = scene.render.use_crop_to_border = region is not None
        if region:
            x0, y0, x1, y1 = region
            scene.render.border_min_x, scene.render.border_max_x = (x0 + 0.5) / self.width, (x1 + 0.5) / self.width
            scene.render.border_min_y, scene.render.border_max_y = 1 - (y1 - 0.5) / self.height, 1 - (y0 - 0.5) / self.height
        with tempfile.TemporaryDirectory() as folder:
            scene.render.filepath = str(Path(folder) / "light.exr")
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(scene.render.filepath)
            w, h = image.size
            pixels = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(pixels)
            bpy.data.images.remove(image)
        return pixels.reshape(h, w, 4)[::-1, :, :3] / self.stage.dim

    def still(self, t, samples=None):
        """Render a complete frame at a time in seconds."""
        self.stage.pose(t, self.shutter)
        return self._light(samples or self.settings["still"])

    def _hide(self, hidden):
        for obj, _ in self.stage.movers:
            for part in (obj, *obj.children_recursive):
                part.hide_render = hidden

    def frame(self, t):
        """Render a frame, reusing the still background.

        Movement that is out of focus is drawn at half size, where nothing is lost. Only the part
        that is in focus is drawn at full size. On a stage marked whole everything moves, so every
        frame is drawn completely.
        """
        if self.stage.whole:
            self.stage.pose(t, self.shutter)
            return self._focus() if self.stage.sharp else self._light(self.settings["moving"])
        if self.background is None and self.keep and self.keep.exists():
            with np.load(self.keep) as kept:
                self.background, self.rough = kept["background"], kept["rough"]
        if self.background is None:
            self._hide(True)
            self.background = self._light(self.settings["still"])
            self.rough = self._light(self.settings["still"], half=True)
            self._hide(False)
            if self.keep:
                self.keep.parent.mkdir(parents=True, exist_ok=True)
                np.savez(self.keep, background=self.background, rough=self.rough)
        self.stage.pose(t, self.shutter)
        region = self.stage.moving_region(self.width, self.height)
        if region is None:
            return self.background.copy()
        out = self.background.copy()
        if self.stage.mirror:
            return self._redraw(out, region)
        x0, y0, x1, y1 = (v // 2 for v in region)
        part = self._light(self.settings["moving"] // 2, (x0 * 2, y0 * 2, x1 * 2, y1 * 2), half=True)
        y1, x1 = y0 + part.shape[0], x0 + part.shape[1]
        before = self.rough[y0:y1, x0:x1]
        change = (part - before) * _changed(part, before)[..., None]
        change *= _border((x0, y0), (x1, y1), (self.width // 2, self.height // 2), max(4, self.height // 160))
        wide = np.zeros_like(self.rough)
        wide[y0:y1, x0:x1] = change
        wide = _enlarge(wide, self.width, self.height)
        out = np.maximum(out + wide, 0)
        sharp = self._crisp(wide, self.stage.moving_region(self.width, self.height, 5.0 * self.height / 1920))
        return self._redraw(out, sharp) if sharp else out

    def _focus(self):
        """Draw the blurred surroundings at half size and the part named by stage.sharp at full size.

        stage.sharp gives the left, top, right and bottom as shares of the picture.
        """
        out = np.maximum(_enlarge(self._light(self.settings.get("soft", self.settings["moving"]), half=True), self.width, self.height), 0)
        x0, y0, x1, y1 = (int(v * s) // 2 * 2 for v, s in zip(self.stage.sharp, (self.width, self.height) * 2))
        part = self._light(self.settings["moving"], (x0, y0, x1, y1))
        y1, x1 = y0 + part.shape[0], x0 + part.shape[1]
        weight = _border((x0, y0), (x1, y1), (self.width, self.height), max(8, self.height // 24))
        out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1 - weight) + part * weight
        return out

    def _redraw(self, out, region):
        """Draw a part of the picture again at full size."""
        x0, y0, x1, y1 = region
        part = self._light(self.settings["moving"], region)
        y1, x1 = y0 + part.shape[0], x0 + part.shape[1]
        weight = _border(region[:2], (x1, y1), (self.width, self.height), max(6, self.height // 60))
        still = self.background[y0:y1, x0:x1]
        part = still + (part - still) * _changed(part, still)[..., None]
        out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1 - weight) + part * weight
        return out

    def _crisp(self, change, region):
        """Grow the full size region over sharp still things that a shadow or reflection falls on.

        A field of swaying plants changes everywhere, so there the region stays as it is.
        """
        if len(self.stage.swaying) > 1000:
            return region
        level = _spread(self.background.mean(-1), 5) + 0.02
        fine = _spread(np.abs(self.background - _enlarge(self.rough, self.width, self.height)).mean(-1), 5) / level
        touched = _spread(np.abs(change).mean(-1), 5) / level
        both = _spread(((fine > 0.06) & (touched > 0.06)).astype(float), 5) > 0.5
        if not both.any():
            return region
        rows, columns = np.flatnonzero(both.any(1)), np.flatnonzero(both.any(0))
        pad = self.height // 60 + 4
        x0, y0 = max(int(columns[0]) - pad, 0), max(int(rows[0]) - pad, 0)
        x1, y1 = min(int(columns[-1]) + pad, self.width), min(int(rows[-1]) + pad, self.height)
        if region is None:
            return x0, y0, x1, y1
        return min(x0, region[0]), min(y0, region[1]), max(x1, region[2]), max(y1, region[3])

    def save(self, light, path, seed=0, zoom=None):
        """Finish a frame and write it as a PNG. zoom is a size and the point of the picture to close in on."""
        self._write(lamps.draw(self.stage, light), path, seed, zoom)

    def later(self, light, path, seed=0, zoom=None):
        """Save like save, but in the background, so that the graphics chip can start the next frame."""
        self.wait()
        self.saving = self.saver.submit(self._write, lamps.draw(self.stage, light), path, seed, zoom)

    def wait(self):
        """Wait for the frame that is being saved."""
        if self.saving:
            self.saving.result()
            self.saving = None

    def _write(self, light, path, seed, zoom):
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = self.stage.finish.apply(_zoom(light, *(zoom or (1.0, (0.5, 0.5)))), seed)
        part = path.with_suffix(".part")
        Image.fromarray((picture * 255 + 0.5).astype(np.uint8)).save(part, "PNG")
        part.replace(path)


def render_still(name, t, quality, scale=1.0, path=None):
    """Render one still of a scene."""
    began = time.time()
    renderer = Renderer(load(name), quality, scale)
    built = time.time()
    path = Path(path) if path else OUTPUT / "stills" / f"{name}.png"
    renderer.save(renderer.still(t), path)
    print(f"{name}: built in {built - began:.1f}s, rendered in {time.time() - built:.1f}s, {path}", flush=True)


def render_shot(name, seconds, start, rate, quality, scale=1.0, zoom=None, samples=None, soft=None):
    """Render every frame of a shot. Finished frames are kept, so a stopped render resumes.

    samples overrides how much light is gathered for moving parts. Daylight needs less than night.
    soft does the same for the blurred surroundings of a stage with a sharp part.
    zoom slowly closes in, such as {"from": 1.0, "to": 1.05, "at": [0.5, 0.6]}.
    """
    folder = OUTPUT / "frames" / quality / name
    count = round(seconds * rate)
    todo = [i for i in range(count) if not (folder / f"{i:04d}.png").exists()]
    if not todo:
        return folder
    renderer = Renderer(load(name), quality, scale, folder / "still.npz", rate)
    renderer.settings = {**renderer.settings, **({"moving": samples} if samples else {}), **({"soft": soft} if soft else {})}
    began = time.time()
    for done, i in enumerate(todo, 1):
        near = None
        if zoom:
            near = zoom["from"] + (zoom["to"] - zoom["from"]) * i / max(count - 1, 1), zoom["at"]
        renderer.later(renderer.frame(start + i / rate), folder / f"{i:04d}.png", i, near)
        print(f"{name} {i + 1}/{count}, {(time.time() - began) / done:.1f}s a frame", flush=True)
    renderer.wait()
    return folder


def melts(plan):
    """Return for each shot how many frames it shares with the shot before it."""
    usual = plan.get("dissolve", 0)
    return [round(s.get("dissolve", usual) * plan["rate"]) if k else 0 for k, s in enumerate(plan["shots"])]


def _framed(path, share, match, side, into):
    """Drift a finished frame towards the point where it lines up with the shot next to it.

    match names one landmark, such as a summit. before and after are its places in the two shots,
    meet is where both shots show it while they melt, and sizes are how much each is enlarged.
    """
    if not share:
        return path
    spot, size = np.array(match[("before", "after")[side]]), 1 + (match["sizes"][side] - 1) * share
    goal = spot + (np.array(match["meet"]) - spot) * share
    image = Image.open(path)
    full = np.array(image.size)
    corner = np.clip(spot - goal / size, 0, 1 - 1 / size) * full
    out = into / f"drift_{path.parent.name}_{path.name}"
    image.resize(image.size, Image.Resampling.LANCZOS, (*corner, *np.minimum(corner + full / size, full))).save(out)
    return out


def dissolve(folders, counts, into, matches=None):
    """Link the frames of all shots into one folder, melting each shot into the one before it over its count of frames."""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    out = []
    for folder, count, match in zip(folders, counts, matches or [None] * len(folders)):
        frames = sorted(folder.glob("[0-9]*.png"))
        if match:
            glide = match["frames"]
            for k in range(1, min(glide + count, len(out)) + 1):
                out[-k] = _framed(out[-k], float(_smooth((glide + count - k + 1) / glide)), match, 0, into)
            for k in range(min(glide + count, len(frames))):
                frames[k] = _framed(frames[k], float(_smooth((glide + count - k) / glide)), match, 1, into)
        for k in range(count):
            share = float(_smooth((k + 1) / (count + 1)))
            first, second = (np.asarray(Image.open(p), np.float32) for p in (out[k - count], frames[k]))
            path = into / f"mix_{folder.name}_{k:04d}.png"
            Image.fromarray((first + (second - first) * share + 0.5).astype(np.uint8)).save(path)
            out[k - count] = path
        out += frames[count:]
    for i, path in enumerate(out):
        (into / f"{i:04d}.png").hardlink_to(path)
    return into


def encode(folders, rate, path, size=(1080, 1920), sound=None):
    """Join frame folders into one video, with a sound file if there is one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    listing = path.with_suffix(".txt")
    lines = [f"file '{frame.resolve().as_posix()}'\nduration {1 / rate}" for folder in folders for frame in sorted(folder.glob("[0-9]*.png"))]
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    scale = f"scale={size[0]}:{size[1]}:flags=lanczos:out_color_matrix=bt709,fps={rate}"
    colour = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    extra = ["-i", str(sound), "-c:a", "copy", "-shortest"] if sound else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), *extra, "-vf", scale, "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p", *colour, "-movflags", "+faststart", str(path)], check=True)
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
    film.add_argument("--together", action="store_true", help="render the shots at the same time, which keeps many cores busy")
    film.add_argument("--reel", default="reel", help="a shot list from the reels folder, such as leaves")
    for command in (still, shot, film):
        command.add_argument("--quality", choices=QUALITY, default="draft")
        command.add_argument("--scale", type=float, default=1.0, help="multiply the picture size")
    options = parser.parse_args()
    plan = reel(getattr(options, "reel", "reel"))
    if options.command == "list":
        for item in plan["shots"]:
            print(f"{item['scene']:<12} {item['seconds']}s")
    elif options.command == "still":
        render_still(options.scene, options.time, options.quality, options.scale, options.output)
    elif options.command == "shot":
        folder = render_shot(options.scene, options.seconds, 0.0, plan["rate"], options.quality, options.scale)
        print(encode([folder], plan["rate"], OUTPUT / f"{options.scene}.mp4"))
    else:
        if options.together:
            names = [s["scene"] for s in plan["shots"] if not options.only or s["scene"] in options.only]
            same = ["--quality", options.quality, "--scale", str(options.scale)]
            running = [subprocess.Popen([sys.executable, "-m", "mini.render", "film", "--reel", options.reel, "--only", name, *same]) for name in names]
            if any([p.wait() for p in running]):
                sys.exit("A shot failed. Run the command again to continue from the finished frames.")
        shots = [s for s in plan["shots"] if not options.only or s["scene"] in options.only]
        folders = [render_shot(s["scene"], s["seconds"], s.get("start", 0.0), plan["rate"], options.quality, options.scale, s.get("zoom"), *((s.get("samples"), s.get("soft")) if options.quality == "final" else (None, None))) for s in shots]
        if not options.only:
            if any(melts(plan)):
                folders = [dissolve(folders, melts(plan), OUTPUT / "frames" / options.quality / f"{options.reel}_joined", [s.get("match") for s in plan["shots"]])]
            print(encode(folders, plan["rate"], OUTPUT / ("film.mp4" if options.reel == "reel" else f"{options.reel}.mp4"), sound=ROOT / plan["sound"] if plan.get("sound") else None))


if __name__ == "__main__":
    main()
