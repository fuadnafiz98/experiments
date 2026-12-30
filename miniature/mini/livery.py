"""Draw the outside of a vehicle in metres: paint, windows, doors, lettering, seams and signs."""

import functools
import hashlib
import json
import math
import os

import bpy
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import assets
from .shape import rounded_rectangle

SCALE = 200
OVER = 2


@functools.lru_cache(maxsize=64)
def font(size):
    """Return a typeface that also covers Japanese, Chinese and Korean."""
    folder = os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles", "fonts")
    names = sorted(os.listdir(folder))
    wanted = [n for n in names if "CJK" in n] or [n for n in names if n.startswith("Inter")] or names
    return ImageFont.truetype(os.path.join(folder, wanted[0]), max(size, 4))


def _many(value):
    """Expand a list, a number or {from, step, count} into positions."""
    if isinstance(value, dict):
        return [value["from"] + value["step"] * k for k in range(value["count"])]
    return value if isinstance(value, list) else [value]


class Sheet:
    """One side of a vehicle as colour, height and surface pictures.

    across and up are metres. The surface picture holds glass in red, bare metal in green
    and light in blue.
    """

    def __init__(self, width, height, base, origin=0.0, flip=False):
        self.width, self.height, self.origin, self.flip = width, height, origin, flip
        self.k = SCALE * OVER
        size = (max(8, round(width * self.k)), max(8, round(height * self.k)))
        self.color = Image.new("RGB", size, base)
        self.level = Image.new("L", size, 128)
        self.glass, self.metal, self.glow = (Image.new("L", size, 0) for _ in range(3))
        self.openings = []

    def at(self, a, z):
        """Return the pixel of a point in metres."""
        a = (self.origin - a) if self.flip else (a - self.origin)
        return a * self.k, (self.height - z) * self.k

    def _box(self, a0, a1, z0, z1):
        x0, y0 = self.at(a0, z1)
        x1, y1 = self.at(a1, z0)
        return min(x0, x1), y0, max(x0, x1), y1

    def _shape(self, picture, box, radius, fill):
        if box[2] - box[0] >= 1 and box[3] - box[1] >= 1:
            ImageDraw.Draw(picture).rounded_rectangle(box, radius * self.k, fill=fill)

    def patch(self, a0, a1, z0, z1, color=None, radius=0.0, level=None, glass=None, metal=None, glow=None):
        """Fill a rounded rectangle on any of the pictures."""
        box = self._box(a0, a1, z0, z1)
        for picture, value in ((self.color, color), (self.level, level), (self.glass, glass), (self.metal, metal), (self.glow, glow)):
            if value is not None:
                self._shape(picture, box, radius, value)

    def band(self, z, color, a=None):
        """Paint a stripe."""
        a = a or (self.origin - 99, self.origin + 99)
        self.patch(max(a[0], self.origin - self.width), min(a[1], self.origin + self.width), z[0], z[1], color)

    def pane(self, points, seal="#0b0b0c", rim=0.03, frame=None, tint=255, smooth=0.0):
        """Cut a window of any outline."""
        points = _soften(points, smooth * 2.2) if smooth else points
        self.openings.append({"kind": "pane", "outline": points, "seal": seal, "frame": frame, "rim": rim})
        pixels = [self.at(*p) for p in points]
        mask = Image.new("L", self.color.size, 0)
        ImageDraw.Draw(mask).polygon(pixels, fill=255)
        for width, tone, level in ((rim * 2.2, frame, 150), (rim, seal, 168)):
            if tone is not None:
                ring = self._grow(mask, width)
                self.color.paste(tone, mask=ring)
                self.level.paste(level, mask=ring)
                self.glass.paste(0, mask=ring)
                self.metal.paste(150 if tone == frame else 0, mask=ring)
        self.color.paste("#10151a", mask=mask)
        self.level.paste(92, mask=mask)
        self.metal.paste(0, mask=mask)
        self.glass.paste(tint, mask=mask)

    def _grow(self, mask, metres):
        n = max(1, round(metres * self.k))
        small = mask
        while n > 0:
            step = min(n, 4)
            small = small.filter(ImageFilter.MaxFilter(step * 2 + 1))
            n -= step
        return small

    def window(self, x, z, w, h, r=0.06, frame=None, seal="#0b0b0c", rim=0.022, split=None, bar=None, tint=255, blind=0.0):
        """Cut a rounded window. split adds a rail at that share of its height."""
        for a in _many(x):
            corners = rounded_rectangle(w, h, min(r, w / 2 - 0.01, h / 2 - 0.01), 7) + [a, z]
            self.openings.append({"kind": "window", "outline": corners.tolist(), "seal": seal, "frame": frame, "rim": rim, "split": [a, w, z - h / 2 + h * split] if split else None, "bar": bar or frame or seal})
            if frame:
                self.patch(a - w / 2 - rim * 2, a + w / 2 + rim * 2, z - h / 2 - rim * 2, z + h / 2 + rim * 2, frame, r + rim * 2, 146, 0, 190)
            self.patch(a - w / 2 - rim, a + w / 2 + rim, z - h / 2 - rim, z + h / 2 + rim, seal, r + rim, 164, 0, 0)
            self.patch(a - w / 2, a + w / 2, z - h / 2, z + h / 2, "#10151a", r, 92, tint, 0)
            if blind:
                self.patch(a - w / 2, a + w / 2, z + h / 2 - h * blind, z + h / 2, "#c9bf9f", r * 0.5, 96, 40, 0)
            if split:
                level = z - h / 2 + h * split
                self.patch(a - w / 2, a + w / 2, level - 0.018, level + 0.018, bar or frame or seal, 0, 150, 0, 170)

    def door(self, x, w, z, leaves=1, color=None, glass=None, inset=0.12, seal="#121213", glass_r=0.05, handle=False):
        """Draw a doorway whose leaves have windows."""
        for a in _many(x):
            self.patch(a - w / 2 - 0.02, a + w / 2 + 0.02, z[0] - 0.02, z[1] + 0.02, seal, 0.05, 70, 0, 0)
            each = w / leaves
            self.openings.append({"kind": "door", "outline": (rounded_rectangle(w, z[1] - z[0], 0.05, 5) + [a, (z[0] + z[1]) / 2]).tolist(), "seal": seal, "frame": None, "rim": 0.02})
            for k in range(leaves):
                c = a - w / 2 + each * (k + 0.5)
                box = (c - each / 2 + 0.008, c + each / 2 - 0.008, z[0], z[1])
                if color:
                    self.patch(*box, color, 0.03, 104)
                else:
                    self._shape(self.level, self._box(*box), 0.03, 104)

                    self._restore(box)
                if glass:
                    side = min(inset, each * 0.28)
                    self.window(c, (glass[0] + glass[1]) / 2, each - side * 2, glass[1] - glass[0], glass_r)
                if handle:
                    self.patch(c + each * 0.28, c + each * 0.36, z[0] + 0.95, z[0] + 1.05, "#c9c9c4", 0.01, 160, 0, 255)
            self.patch(a - w / 2, a + w / 2, z[0] - 0.05, z[0], "#8c8a84", 0, 150, 0, 220)

    def keep(self):
        """Remember the plain paint, so doors can continue it."""
        self.plain = self.color.copy()

    def _restore(self, box):
        x0, y0, x1, y1 = (round(v) for v in self._box(*box))
        self.color.paste(self.plain.crop((x0, y0, x1, y1)), (x0, y0))

    def seam(self, points, width=0.006, depth=60, color=None):
        """Draw a panel gap."""
        pixels = [self.at(*p) for p in points]
        ImageDraw.Draw(self.level).line(pixels, fill=depth, width=max(1, round(width * self.k)))
        ImageDraw.Draw(self.color).line(pixels, fill=color or "#1a1512", width=max(1, round(width * self.k * 0.6)))

    def grille(self, x, z, w, h, slats=8, color="#26282a", upright=False):
        """Draw a slatted vent."""
        for a in _many(x):
            self.patch(a - w / 2, a + w / 2, z - h / 2, z + h / 2, color, 0.015, 76)
            for k in range(slats):
                t = (k + 0.5) / slats
                if upright:
                    c = a - w / 2 + w * t
                    self._shape(self.level, self._box(c - w / slats * 0.28, c + w / slats * 0.28, z - h / 2 + 0.02, z + h / 2 - 0.02), 0, 160)
                else:
                    c = z - h / 2 + h * t
                    self._shape(self.level, self._box(a - w / 2 + 0.02, a + w / 2 - 0.02, c - h / slats * 0.28, c + h / slats * 0.28), 0, 160)

    def words(self, x, z, size, value, color="#f4f4f0", glow=0, metal=0, wide=None):
        """Write lettering centred on a point."""
        face = font(int(size * self.k * 1.3))
        for a in _many(x):
            px, py = self.at(a, z)
            for picture, fill in ((self.color, color), (self.glow, glow or None), (self.metal, metal or None)):
                if fill is not None:
                    ImageDraw.Draw(picture).text((px, py), value, fill=fill, font=face, anchor="mm")

    def display(self, x, z, w, h, value, color="#ff7a1c", back="#050506", size=None, r=0.02):
        """Draw a dot-matrix destination sign behind glass."""
        self.patch(x - w / 2, x + w / 2, z - h / 2, z + h / 2, back, r, 100, 0, 0)
        face = font(int((size or h * 0.72) * self.k))
        mask = Image.new("L", self.color.size, 0)
        ImageDraw.Draw(mask).text(self.at(x, z), value, fill=255, font=face, anchor="mm")
        step = max(2, round(0.011 * self.k))
        dots = np.zeros((step, step), np.uint8)
        dots[: max(1, int(step * 0.78)), : max(1, int(step * 0.78))] = 255
        grid = Image.fromarray(np.tile(dots, (mask.height // step + 1, mask.width // step + 1))[: mask.height, : mask.width])
        mask = ImageChops.multiply(mask, grid)
        self.color.paste(color, mask=mask)
        self.glow.paste(255, mask=mask)

    def draw(self, steps):
        """Run drawing steps from a spec sheet."""
        self.keep()
        for step in steps:
            step = dict(step)
            name = step.pop("draw")
            getattr(self, name)(**step)
            if name in ("band", "patch"):
                self.keep()

    def save(self, name):
        """Write the pictures and return their paths."""
        folder = assets.CACHE / "liveries"
        folder.mkdir(parents=True, exist_ok=True)
        size = (max(4, self.color.width // OVER), max(4, self.color.height // OVER))
        surface = Image.merge("RGB", (self.glass, self.metal, self.glow))
        out = {}
        for key, picture in (("color", self.color), ("level", self.level), ("surface", surface)):
            path = folder / f"{name}_{key}.png"
            picture.resize(size, Image.LANCZOS).save(path, compress_level=1)
            out[key] = path
        return out


def _soften(points, radius, steps=7):
    """Round the corners of an outline."""
    p = np.asarray(points, float)
    out = []
    for a, b, c in zip(np.roll(p, 1, 0), p, np.roll(p, -1, 0)):
        d0, d1 = np.linalg.norm(a - b), np.linalg.norm(c - b)
        s0, s1 = b + (a - b) * min(0.45, radius / d0), b + (c - b) * min(0.45, radius / d1)
        for t in np.linspace(0, 1, steps):
            out.append(((1 - t) ** 2 * s0 + 2 * t * (1 - t) * b + t * t * s1).tolist())
    return out


def fingerprint(value):
    """Return a short name for a spec, used to name its pictures."""
    return hashlib.md5(json.dumps(value, sort_keys=True).encode()).hexdigest()[:10]


__all__ = ["Sheet", "fingerprint", "font", "math"]
