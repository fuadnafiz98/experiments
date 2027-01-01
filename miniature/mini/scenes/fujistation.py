"""The ivory railcar stops at a wooden platform below Mount Fuji at dusk."""

import numpy as np
from PIL import Image, ImageDraw

from ..geometry import Part, Path, noise2, place, terrain
from ..kit import birds, fuji, journey, leaves, nature, people, rail, site, street
from ..livery import font
from ..materials import enamel, light, paint, photo
from ..stage import Finish, Lens

EDGE = 24.0
BACK = 28.6
FLOOR = 0.95
AMBER = "#ffb45a"


def _name():
    """Return the station sign as a lit box."""
    w, h, k = 1.9, 0.92, 420
    im = Image.new("RGB", (int(w * k), int(h * k)), "#7a4a22")
    d = ImageDraw.Draw(im)
    ink = "#fff3dc"
    d.rectangle([14, 14, im.width - 15, im.height - 15], outline=ink, width=5)
    d.text((im.width / 2, im.height * 0.31), "富 士 山", ink, font=font(118), anchor="mm")
    d.text((im.width / 2, im.height * 0.62), "ふじさん", ink, font=font(58), anchor="mm")
    d.text((im.width / 2, im.height * 0.82), "Fujisan", ink, font=font(44), anchor="mm")
    return street._panel(street._screen("station name", im, w, h, 0.9), w, h, 0.2, "#4a2d16")


def _post(stage, x, y):
    """Add a timber post with a plate and four globe lamps."""
    p = Part("post")
    wood = photo("weathered_planks", 1.1, tint="#a06a36", tint_amount=0.6, brightness=1.7, rough=0.7, turn=90)
    iron, globe = enamel("#2c2926", 0.4, 0.4, metal=0.6), light("#ffd9a0", 9.0)
    p.slab(x - 0.19, x + 0.19, y - 0.19, y + 0.19, FLOOR, 4.35, wood, 0.02)
    p.slab(x - 0.23, x + 0.23, y - 0.23, y + 0.23, FLOOR, FLOOR + 0.16, iron, 0.02)
    for a, b in ((1, 0), (-1, 0), (0, -1), (0, 1)):
        p.tube([(x + a * 0.18, y + b * 0.18, 3.72), (x + a * 0.36, y + b * 0.36, 3.78), (x + a * 0.44, y + b * 0.44, 3.68)], 0.016, iron, 6)
        p.cylinder(0.05, 0.06, (x + a * 0.44, y + b * 0.44, 3.66), iron, "z", 12)
        p.pill((0.2, 0.2, 0.2), (x + a * 0.44, y + b * 0.44, 3.54), globe, 0.099, steps=5)
        stage.glow((x + a * 0.6, y + b * 0.6, 3.34), AMBER, 26, 0.08, gloss=False)
    p.object()


def _roof(x0, x1):
    """Add a timber roof that leans up towards the lens, with a row of round tiles along its edge."""
    p = Part("roof")
    wood = photo("weathered_planks", 1.4, tint="#9a6636", tint_amount=0.6, brightness=1.0, rough=0.7, turn=90)
    beam = photo("weathered_planks", 1.0, tint="#8a5a30", tint_amount=0.7, brightness=1.3, rough=0.75)
    tile = enamel("#5a4a42", 0.55, 0.6, coat=0.0)
    y0, y1, z0, z1 = EDGE - 0.5, BACK - 0.2, 4.95, 4.3
    p.raw([(x0, y0, z0), (x1, y0, z0), (x1, y1, z1), (x0, y1, z1)], [[3, 2, 1, 0]], wood)
    p.raw([(x0, y0, z0 + 0.12), (x1, y0, z0 + 0.12), (x1, y1, z1 + 0.12), (x0, y1, z1 + 0.12)], [[0, 1, 2, 3]], tile)
    for x in np.arange(x0 + 0.06, x1, 0.2):
        p.beam((x, y0 + 0.02, z0 - 0.045), (x, y1, z1 - 0.045), 0.055, beam, 0.09)
    for x in np.arange(x0 + 0.05, x1, 0.215):
        p.tube([(x, y0 - 0.06, z0 + 0.13), (x, y1, z1 + 0.13)], 0.1, tile, 10)
    p.slab(x0, x1, y0 - 0.02, y0 + 0.05, z0 - 0.12, z0 + 0.1, beam, 0.01)
    for y in (26.0,):
        p.slab(x0, x1, y - 0.12, y + 0.12, 4.32, 4.58, beam, 0.01)
    p.object()


def build(stage):
    """Fill the stage."""
    stage.breeze = 0.5
    stage.whole = True
    stage.lens = Lens(eye=(0, 0, 3.2), target=(0, 100, 8.6), focus=(0, 25.6, 3), field=30.0, aperture=0.02)
    stage.sky("#3b6fb8", "#f0c8b0", 0.62, "#ffc2b4", 0.42, 1.5, drift=0.034)
    stage.sun(196, 9, 2.6, "#ffb287", 0.6)
    stage.finish = Finish(exposure=0.72, contrast=1.14, saturation=1.14, vignette=0.26, clarity=0.22, sharpen=0.35, bloom=0.09, bloom_level=1.2, grain=0.005, roll=0.45, warmth=0.01)
    stage.air = {"color": "#8f9cc8", "strength": 0.4, "start": 300.0, "reach": 30000.0}

    peak = (-250, 13200)
    fuji.mountain(stage, peak, 118, 2100, 520, shadow=0.4)
    fuji.snow_banner(stage, fuji.summit(peak, 200), 1200, 520, "#ffcfc4", 0.75, 0.9)
    fuji.cloud_belt(stage, (-120, 5500, 660), 2900, 360, light=(-0.9, -0.3, 0.3), seed=31, cover=0.8, strength=0.7, bright=(1.0, 0.72, 0.62), shade=(0.36, 0.34, 0.52), dense=0.8, speed=20.0)

    gravel = photo("gravel_floor_02", 2.4, brightness=0.7, stain=0.5)
    Part("ground").slab(-60, 60, -4, 60, -0.8, -0.35, gravel, 0).object()
    for y, seed in ((14.6, 1), (20.6, 2), (31.0, 3)):
        rail.track(Path([(-60, y, 0), (60, y, 0)], smooth=False), reach=(50, 70), density=260, seed=seed).object()

    deck = Part("platform")
    slabs = photo("concrete_floor_worn_001", 3.2, brightness=0.8, stain=0.5, wet=0.15)
    wall = photo("concrete_layers_02", 3.0, brightness=0.7, stain=0.7)
    deck.slab(-60, 60, EDGE - 1.7, BACK + 0.6, -0.4, FLOOR - 0.12, wall, 0.02)
    deck.slab(-60, 60, EDGE - 1.8, BACK + 0.7, FLOOR - 0.12, FLOOR, slabs, 0.02)
    yellow = paint("#d9a21c", 0.7, dirt=0.4)
    for y in (EDGE - 1.0, BACK - 0.1):
        deck.slab(-60, 60, y - 0.15, y + 0.15, FLOOR, FLOOR + 0.006, yellow, 0)
        for x in np.arange(-6, 6, 0.075):
            for d in (-0.1, -0.035, 0.035, 0.1):
                deck.cylinder(0.014, 0.008, (x, y + d, FLOOR + 0.009), yellow, "z", 6)
    white = paint("#e6e3da", 0.7, dirt=0.4)
    for y in (EDGE - 1.75, BACK + 0.65):
        deck.slab(-60, 60, y - 0.05, y + 0.05, FLOOR, FLOOR + 0.004, white, 0)
    deck.object()

    _roof(-3.7, 14.0)
    for x in (-2.75, 2.95, 8.6):
        _post(stage, x, 26.0)
    place(_name(), (0.15, 25.2, 3.62))
    hangers = Part("hangers")
    for x in (-0.65, 0.95):
        hangers.cylinder(0.014, 0.7, (x, 25.3, 4.4), enamel("#2c2926", 0.4, 0.4, metal=0.6), "z", 8)
    hangers.object()
    plank = photo("weathered_planks", 0.9, tint="#a8743c", tint_amount=0.55, brightness=1.1, rough=0.6)
    seat, iron = Part("bench"), enamel("#2f3a34", 0.4, 0.4, metal=0.5)
    for k in range(4):
        seat.pill((1.9, 0.1, 0.035), (0.35, 25.5 + k * 0.12, FLOOR + 0.44), plank, 0.012, steps=2)
        seat.pill((1.9, 0.03, 0.1), (0.35, 25.98 + k * 0.022, FLOOR + 0.55 + k * 0.125), plank, 0.012, steps=2)
    for x in (-0.4, 1.1):
        seat.beam((x, 25.48, FLOOR), (x, 25.5, FLOOR + 0.42), 0.05, iron)
        seat.beam((x, 25.92, FLOOR), (x, 26.07, FLOOR + 0.98), 0.05, iron)
        seat.beam((x, 25.48, FLOOR + 0.41), (x, 25.95, FLOOR + 0.41), 0.05, iron)
    seat.object()

    cars, length = journey.railcar("head", 18.0)
    line = Path([(60, 31.0, 0), (-60, 31.0, 0)], smooth=False)
    journey.drive(stage, cars, line, journey.slow(54.9, 3.0, 5.6))
    people.linger(stage, (2.0, 26.9, FLOOR), 100, 3)
    people.pace(stage, (-1.6, 27.3, FLOOR), 180, 1.6, 0.9, 6)
    people.linger(stage, (3.85, 27.2, FLOOR), 80, 9)

    fence = Part("fence")
    slat = photo("weathered_planks", 1.0, tint="#4a3626", tint_amount=0.6, brightness=0.6, rough=0.85)
    for x in np.arange(-14, 14, 0.13):
        fence.slab(x - 0.05, x + 0.05, 34.6, 34.64, -0.4, 1.7, slat, 0)
    fence.object()
    town = fuji.forest(("#1c2a1c", "#3c4a28", "#7a5a2c"), 8.0)
    terrain("town", -800, 800, 60, 2600, 12, lambda x, y: -2 + 0.012 * y + 40 * np.clip(noise2(x / 420 + 5, y / 420 + 5, 9), -0.2, 1) * np.clip((y - 150) / 400, 0, 1), town)
    trees = [nature.conifer(k, 13, 5, leaves=9000, leaf=0.24) for k in range(3)] + [nature.tree(k, 10, 8, ("#5a3a1c", "#8a5a24", "#b8842c"), 9000, 0.22) for k in range(3)]
    for obj in nature.scatter(trees, nature.spread(-60, 70, 75, 260, 130, 5), (0.6, 0.95), 5, 0.5):
        stage.sway(obj, 0.9)
    birds.flock(stage, (3.5, 60, 15.5), (-40, 75, 19), 5, 4.0, "egret", 2.2, 0.8, 4)
    turned = leaves.leaf(("#a8481c", "#d07a24", "#e8b04a"), turned=0.2, glow=0.6)
    leaves.falling(stage, turned, (-4.5, 4.5, 21.0, 23.2, -0.3, 7.5), 9, 5, 0.09, 0.5)
    for x, y, turn in ((-8.5, 62, 15), (9.5, 70, -20), (0.5, 78, 5)):
        site.pole(9.5, 2, "#6f6d66").object((x, y, 0), turn)
    site.wires([(-30, 60, 9.4), (-8.5, 62, 9.1), (9.5, 70, 9.1), (30, 74, 9.4)], 0.5, 0.014).object()
