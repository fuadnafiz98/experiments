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

    def position(self):
        """Return the current place, following the object it is fixed to."""
        if self.obj is None:
            return np.asarray(self.at, float)
        return np.array(self.obj.matrix_world @ mathutils.Vector(self.at))


GRID = 13


def _mask(scene, graph, lens, point, right, up, visible):
    cells = (np.arange(GRID) + 0.5) / GRID * 2 - 1
    mask = np.zeros((GRID, GRID), np.float32)
    eye = np.asarray(lens.eye, float)
    for j, v in enumerate(cells):
        for i, u in enumerate(cells):
            if u * u + v * v > 1.25:
                continue
            start = eye + (right * u + up * v) * lens.aperture
            way = point - start
            far = np.linalg.norm(way)
            hit = scene.ray_cast(graph, mathutils.Vector(start), mathutils.Vector(way / far), distance=max(far - visible, 0.01))[0]
            mask[j, i] = 0.0 if hit else 1.0
    return mask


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
    for lamp in stage.lamps:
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
        mask = _mask(scene, graph, lens, point, right, up, max(0.35, lamp.size))
        if not mask.any():
            continue
        x0, x1 = max(0, int(px - radius - 2)), min(width, int(px + radius + 3))
        y0, y1 = max(0, int(py - radius - 2)), min(height, int(py + radius + 3))
        yy, xx = np.mgrid[y0:y1, x0:x1]
        u, v = (xx + 0.5 - px) / radius, (yy + 0.5 - py) / radius
        r = np.hypot(u, v)
        edge = 1.2 / radius
        sign = -1.0 if blur > 0 else 1.0
        seen = _sample(mask, (sign * u + 1) / 2 * GRID - 0.5, (-sign * v + 1) / 2 * GRID - 0.5)
        cx, cy = (px / width - 0.5) * 2 * width / height, (py / height - 0.5) * 2
        clip = np.hypot(u + 0.22 * cx, v + 0.22 * cy)
        level = lamp.power * source * source / (4 * radius * radius)
        color = np.asarray(lamp.color[:3], np.float32)
        for c, grow in enumerate((1.012, 1.0, 0.985)):
            q = r / grow
            disc = np.clip((1 - q) / edge + 0.5, 0, 1) * np.clip((1.1 - clip) / (edge + 0.03) + 0.5, 0, 1)
            rim = 0.82 + 0.75 * np.exp(-(((q - 0.95) / 0.05) ** 2)) + 0.12 * q**2 if radius > 5 else 1.0
            out[y0:y1, x0:x1, c] += (disc * rim * seen * level * color[c]).astype(np.float32)
    return out
