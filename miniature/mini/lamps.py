"""Draw small bright lamps the way a wide lens shows them: clean discs with a bright rim.

A path tracer needs thousands of samples to draw a tiny lamp that is far out of focus. Here
each lamp is spread over its exact blur disc, and rays through the lens find which part of
the disc is hidden by objects in front of it.
"""

import math
from dataclasses import dataclass

import bpy
import mathutils
import numpy as np


@dataclass
class Lamp:
    """A small light. size is its width in metres and power its brightness."""

    at: tuple
    color: tuple
    power: float
    size: float = 0.25
    obj: object = None
    flash: float | None = None

    def lit(self, t):
        """Return whether the lamp is on. Indicators flash 85 times a minute."""
        return self.flash is None or (t * 85 / 60 + self.flash) % 1 < 0.55

    def position(self):
        """Return the current place, following the object it is fixed to."""
        if self.obj is None:
            return np.asarray(self.at, float)
        return np.array(self.obj.matrix_world @ mathutils.Vector(self.at))


GRID = 13


def _mask(scene, graph, lens, point, right, up, visible, small=False):
    """Return which part of the lens sees a lamp. A small disc only needs a few rays for all of it."""
    cells = (np.arange(GRID) + 0.5) / GRID * 2 - 1
    mask = np.zeros((GRID, GRID), np.float32)
    eye = np.asarray(lens.eye, float)
    step = (GRID - 1) // 4 if small else 1
    for j, v in enumerate(cells):
        for i, u in enumerate(cells):
            if small and (i, j) not in ((6, 6), (6 - step, 6), (6 + step, 6), (6, 6 - step), (6, 6 + step)):
                continue
            if u * u + v * v > 1.25:
                continue
            start = eye + (right * u + up * v) * lens.aperture
            way = point - start
            far = np.linalg.norm(way)
            hit = scene.ray_cast(graph, mathutils.Vector(start), mathutils.Vector(way / far), distance=max(far - visible, 0.01))[0]
            mask[j, i] = 0.0 if hit else 1.0
    if small:
        mask[:] = mask.sum() / 5
    soft = np.pad(mask, 1, mode="edge")
    return sum(soft[1 + j : GRID + 1 + j, 1 + i : GRID + 1 + i] * w for i, j, w in ((0, 0, 0.4), (1, 0, 0.15), (-1, 0, 0.15), (0, 1, 0.15), (0, -1, 0.15)))


def _sample(grid, x, y):
    x, y = np.clip(x, 0, GRID - 1.001), np.clip(y, 0, GRID - 1.001)
    i, j = x.astype(int), y.astype(int)
    u, v = x - i, y - j
    return (grid[j, i] * (1 - u) + grid[j, i + 1] * u) * (1 - v) + (grid[j + 1, i] * (1 - u) + grid[j + 1, i + 1] * u) * v


def draw(stage, light):
    """Add every lamp of a stage to a rendered picture of linear light."""
    height, width = light.shape[:2]
    lens, scene = stage.lens, stage.scene
    right, up, forward = lens.basis()
    half = math.tan(math.radians(lens.field / 2))
    graph = bpy.context.evaluated_depsgraph_get()
    out = light.copy()
    unit = height / 2 / half
    for number, lamp in enumerate(stage.lamps):
        if not lamp.lit(stage.time):
            continue
        point = lamp.position()
        d = point - lens.eye
        depth = d @ forward
        if depth < 1:
            continue
        px = width / 2 + (d @ right / depth) * unit
        py = height / 2 - (d @ up / depth) * unit
        blur = lens.blur(point, (width, height))
        source = lamp.size * unit / depth
        wide = math.hypot(blur, source)
        radius = max(wide / 2, 0.9)
        if not (-radius < px < width + radius and -radius < py < height + radius):
            continue
        mask = _mask(scene, graph, lens, point, right, up, max(0.35, lamp.size), radius < 14)
        if not mask.any():
            continue
        x0, x1 = max(0, int(px - radius - 2)), min(width, int(px + radius + 3))
        y0, y1 = max(0, int(py - radius - 2)), min(height, int(py + radius + 3))
        yy, xx = np.mgrid[y0:y1, x0:x1]
        u, v = (xx + 0.5 - px) / radius, (yy + 0.5 - py) / radius
        r = np.hypot(u, v)
        edge = 1.2 / radius + min(0.13, radius / 260)
        grain = np.random.default_rng(number)
        uneven = 1 + 0.05 * np.sin(u * grain.uniform(1.5, 4) + v * grain.uniform(-4, 4) + grain.uniform(0, 6)) 
        large = min(max((radius - 4) / 8, 0.0), 1.0)
        sign = -1.0 if blur > 0 else 1.0
        seen = _sample(mask, (sign * u + 1) / 2 * GRID - 0.5, (-sign * v + 1) / 2 * GRID - 0.5)
        cx, cy = (px / width - 0.5) * 2 * width / height, (py / height - 0.5) * 2
        clip = np.hypot(u + 0.22 * cx, v + 0.22 * cy)
        level = lamp.power * source * source / (4 * radius * radius)
        color = np.asarray(lamp.color[:3], np.float32)
        for c, grow in enumerate((1.012, 1.0, 0.985)):
            q = r / grow
            disc = np.clip((1 - q) / edge + 0.5, 0, 1) * np.clip((1.1 - clip) / (edge + 0.03) + 0.5, 0, 1)
            rim = 1 + ((0.9 + 0.16 * np.exp(-(((q - 0.9) / 0.1) ** 2)) + 0.12 * q**2) * uneven - 1) * large
            out[y0:y1, x0:x1, c] += (disc * rim * seen * level * color[c]).astype(np.float32)
    return out
