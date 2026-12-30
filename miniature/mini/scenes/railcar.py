"""A vermilion railcar runs beside golden winter fields at the foot of a dark mountain.

The layout is traced from a reference picture in 1080 x 1920 pixels.
"""

import math

import numpy as np
from mathutils import Matrix

from .. import assets
from ..geometry import Part, Path, noise2, place, terrain
from ..kit import buildings, nature, site, vehicles
from ..materials import enamel, matte, photo
from ..stage import Finish, Lens


def inside(points, outline):
    """Return which x-y points lie inside an outline."""
    x, y = points[:, 0], points[:, 1]
    hit = np.zeros(len(points), bool)
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        cross = (ay > y) != (by > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            hit ^= cross & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
    return hit


def build(stage):
    """Build the valley, the line and the village."""
    drop = math.radians(4.3)
    lens = Lens(eye=(0, 0, 12.7), target=(0, math.cos(drop) * 100, 12.7 - math.sin(drop) * 100), focus=(0, 85, 0), field=23.8)
    stage.lens = lens
    rng = np.random.default_rng(3)

    def at(x, y, z=0.0):
        return tuple(lens.ground(x, y, z))

    lens.solve([(at(720, 1290), 0), (lens.at_depth(720, 1120, 86), 0), (at(720, 1700), 27), (lens.at_depth(500, 300, 900), -30), (at(300, 830), -13)])
    lens.ring = 0.3
    stage.sky_photo("kloofendal_48d_partly_cloudy_puresky", 0.85, 215, seen=1.7)
    stage.sun(236, 38, 4.3, "#ffe2b0", 0.6)

    def spots(outline, count, z=0.0):
        """Sprinkle points evenly over the picture, so detail follows the lens."""
        box = np.array(outline, float)
        low, high = box.min(0), box.max(0)
        p = rng.uniform(low, high, (count * 3, 2))
        p = p[inside(p, outline)][:count]
        return np.array([at(x, y, z) for x, y in p])

    straw = photo("leafy_grass", 5, tint="#d6bb88", tint_amount=0.86, brightness=1.3, contrast=1.3, stain=0.35, stain_color="#6a4c26", stain_size=5, bump=0.8, rough=0.95)
    olive = photo("leafy_grass", 6, tint="#8c8246", tint_amount=0.85, brightness=0.95, contrast=1.3, stain=0.5, stain_size=6, bump=0.8, rough=0.95)
    soil = photo("brown_mud_dry", 4, tint="#5c4029", tint_amount=0.75, brightness=0.65, stain=0.5, stain_size=3, bump=1.0, rough=0.95)
    ditch = photo("brown_mud_dry", 3, tint="#2c2217", tint_amount=0.8, brightness=0.4, rough=0.9)
    p = Part("fields")
    p.deck([(-400, 15), (400, 15), (400, 640), (-400, 640)], -0.6, -0.02, straw)
    p.deck([at(x, y)[:2] for x, y in ((-400, 812), (372, 812), (398, 940), (-400, 950))], 0, 0.02, olive)
    p.deck([at(x, y)[:2] for x, y in ((360, 790), (430, 860), (510, 1000), (600, 1160), (700, 1340), (830, 1560), (1000, 1850), (1040, 2100), (420, 2100), (470, 1600), (420, 1300), (370, 1120), (385, 960), (350, 800))], 0, 0.03, soil)
    for a, b, width in (((-200, 1109), (372, 1109), 0.5), ((370, 1105), (374, 1200), 0.35), ((-200, 1451), (440, 1440), 0.4), ((-200, 1606), (480, 1590), 0.24), ((-200, 1770), (560, 1795), 0.4), ((-100, 970), (390, 966), 1.0)):
        p.ribbon(Path([at(*a)[:2], at(*b)[:2]], smooth=False).points, width, ditch, 0.035)
    p.object()

    bank = Path([at(x, y)[:2] for x, y in ((-150, 1060), (40, 1040), (130, 1040), (210, 1070), (310, 1092), (430, 1112))])
    heap = Part("bank")
    heap.sweep(bank.points, [(-1.8, 0), (-1.0, 0.55), (0, 0.8), (1.0, 0.5), (1.8, 0)], olive)
    heap.object()

    gold, brown, moss = ("#a98f60", "#dcc490", "#f6e8c4"), ("#5b4633", "#8f7557", "#c2a67c"), ("#5d5b2e", "#8f8748", "#b8a868")
    everywhere = [(-10, 970), (400, 970), (480, 1300), (520, 1700), (640, 1930), (-10, 1930)]
    field = spots(everywhere, 60000)
    keep = np.ones(len(field), bool)
    for a, b, width in (((-200, 1109), (372, 1109), 0.45), ((-200, 1451), (440, 1440), 0.35), ((-200, 1606), (480, 1590), 0.2), ((-200, 1770), (560, 1795), 0.35), ((370, 1105), (374, 1200), 0.3)):
        a, b = np.array(at(*a)[:2]), np.array(at(*b)[:2])
        way = (b - a) / np.linalg.norm(b - a)
        d = field[:, :2] - a
        along = d @ way
        keep &= (np.abs(d @ np.array([-way[1], way[0]])) > width * 0.7) | (along < 0) | (along > np.linalg.norm(b - a))
    nature.grass(field[keep], 0.16, 0.022, gold, 1, 0.7, 3, 0.12)
    fluffy = [(-10, 1205), (380, 1205), (450, 1300), (430, 1435), (-10, 1440)]
    nature.grass(spots(fluffy, 9000), 0.62, 0.03, gold, 2, 0.75, 7, 0.22)
    nature.grass(spots([(-10, 1470), (460, 1470), (560, 1660), (470, 1700), (-10, 1590)], 1500), 0.4, 0.03, gold, 7, 0.8, 7, 0.3)
    brush = [(395, 1080), (500, 1020), (600, 1200), (670, 1370), (790, 1580), (960, 1880), (980, 1930), (560, 1930), (470, 1700), (450, 1440), (385, 1210)]
    nature.grass(spots(brush, 16000), 0.62, 0.03, brown, 3, 0.65, 6, 0.25)
    nature.grass(spots([(430, 1300), (560, 1300), (700, 1700), (760, 1930), (520, 1930), (450, 1500)], 4200), 0.7, 0.03, gold, 4, 0.7, 6, 0.35)
    nature.grass(spots([(-10, 815), (370, 815), (396, 938), (-10, 944)], 14000), 1.5, 0.07, moss, 5, 0.4, 4, 0.5)
    nature.grass(spots([(-10, 940), (390, 935), (400, 966), (-10, 966)], 5000), 1.1, 0.05, gold, 6, 0.5, 5, 0.4)
    nature.grass(np.array([bank.point(rng.uniform(0, bank.length)) + (rng.normal(0, 0.8), rng.normal(0, 0.8), 0.4) for _ in range(9000)]), 0.45, 0.03, moss, 8, 0.6, 4, 0.2)
    tufts = [nature.bush(k, 1.0, ("#a5875a", "#dcc392", "#fbeecb"), 1500, 0.1) for k in range(4)]
    for where, count, scale in ((fluffy, 420, (0.7, 1.5)), (everywhere, 260, (0.3, 0.75)), ([(-10, 1470), (540, 1470), (600, 1700), (-10, 1590)], 60, (0.35, 0.9))):
        nature.scatter(tufts, spots(where, count), scale, count, 0.15)
    scrub = [nature.bush(10 + k, 1.2, ("#46321f", "#775a3a", "#a98a5e"), 1700, 0.1) for k in range(4)]
    nature.scatter(scrub, spots(brush, 330), (0.35, 1.0), 12, 0.1)
    nature.scatter(scrub, spots([(395, 840), (440, 880), (520, 1000), (560, 1090), (470, 1090), (400, 960)], 130), (0.4, 1.0), 13, 0.1)
    right = [(800, 1290), (870, 1290), (1090, 1500), (1090, 1720), (960, 1560)]
    nature.grass(spots(right, 9000), 0.5, 0.03, gold, 9, 0.6, 5, 0.2)
    nature.grass(spots([(800, 1255), (1090, 1275), (1090, 1500), (860, 1330)], 7000), 0.3, 0.025, ("#7d6a45", "#b59a62", "#d8c08a"), 10, 0.6, 4, 0.2)
    nature.grass(spots([(420, 830), (480, 870), (560, 960), (520, 950), (440, 880)], 2500), 0.9, 0.05, gold, 11, 0.5, 5, 0.3)

    line = Path([at(x, y)[:2] for x, y in ((345, 795), (392, 865), (452, 960), (505, 1040), (640, 1205), (732, 1340), (846, 1500), (985, 1700), (1130, 1910), (1290, 2140))])
    bed = Part("track")
    bed.sweep(line.points, [(-2.4, 0.0), (-1.55, 0.28), (1.55, 0.28), (2.4, 0.0)], photo("rocks_ground_02", 2.6, tint="#6b4f38", tint_amount=0.85, brightness=0.85, stain=0.5, bump=1.2))
    tie = photo("concrete_floor_02", 2.0, tint="#c2a273", tint_amount=0.8, brightness=1.35, stain=0.55)
    for s in np.arange(0.4, line.length, 0.68):
        q, heading = line.pose(s, 1)
        bed.box((0.24, 2.0, 0.16), (q[0], q[1], 0.33), tie, 0.02, (0, 0, heading + rng.uniform(-1, 1)))
    iron = enamel("#7d6a60", 0.32, 0.5, metal=0.7, coat=0.0)
    shine = enamel("#6f625a", 0.4, 0.4, metal=0.6, coat=0.0)
    for side in (-0.565, 0.565):
        bed.sweep(line.offset(side).points, [(-0.065, 0.41), (-0.065, 0.44), (-0.018, 0.46), (-0.018, 0.54), (0.018, 0.54), (0.018, 0.46), (0.065, 0.44), (0.065, 0.41)], iron)
        bed.sweep(line.offset(side).points, [(-0.036, 0.54), (-0.036, 0.575), (0.036, 0.575), (0.036, 0.54)], shine)
    bed.object()

    def ridge(x):
        crest = np.interp(x, (-300, 0, 60, 180, 260, 430, 620, 760, 880, 985, 1100, 1400), (230, 205, 190, 138, 152, 186, 230, 275, 312, 352, 350, 330))
        return crest

    for name, d, low, crest, colors, rough in (("mountain", 900, 780, ridge, ("#0c1a19", "#122220", "#081312"), 14), ("foothill", 520, 780, lambda x: np.interp(x, (-300, 0, 150, 330, 480, 600, 700, 850, 1000, 1400), (640, 650, 640, 610, 560, 505, 470, 440, 420, 400)), ("#13261a", "#1c3420", "#0f1e16"), 5)):
        unit = 4556 / d

        def hill(x, y, d=d, crest=crest, unit=unit, rough=rough):
            px = 540 + (x * d / np.maximum(y, 1)) * unit
            top = lens.at_depth(540, 0, d)[2] - crest(px) / unit
            rise = np.clip((y - d * 0.72) / (d * 0.28), 0, 1)
            return (top - (0 if d > 600 else 7)) * rise ** 0.8 + rough * 0.35 * noise2(x, y, 5, scale=d / 22) * rise * (1 - 0.6 * rise)

        step = d / 180
        terrain(name, -d * 0.32, d * 0.32, d * 0.7, d, step, hill, matte(colors, d / 9, "#8a9da0", 0.02 if d > 600 else 0.012))
        if d < 600:
            woods = [nature.tree(k, 11, 9, ("#16301c", "#23441f", "#2f5626"), 1500, 0.6) for k in range(3)] + [nature.conifer(k, 13, 6, ("#12281a", "#1c3a20", "#2a4a26"), 1500, 0.6) for k in range(2)]
            nature.scatter(woods, nature.spread(-150, 150, 376, 515, 2600, 4, hill), (0.7, 1.2), 4, 1.0)
    bamboo = [nature.tree(20 + k, 12, 8, ("#4f7a1c", "#7fa32c", "#a3bf3e"), 3500, 0.4) for k in range(3)]
    nature.scatter(bamboo, [lens.at_depth(x, y, 330) - (0, 0, 6) for x, y in ((580, 690), (610, 670), (640, 690), (720, 640), (760, 660), (800, 640), (850, 650), (890, 630), (930, 660), (960, 640), (840, 690), (900, 700))], (0.6, 0.95), 5)
    nature.scatter([nature.tree(30 + k, 12, 10, ("#16301a", "#24451f", "#335a26"), 5000, 0.4) for k in range(3)], [lens.at_depth(x, y, 320) - (0, 0, 7) for x, y in zip(rng.uniform(560, 1080, 70), rng.uniform(640, 770, 70))], (0.7, 1.2), 6)

    def home(x, y, w, d, high, wall, roof, turn, storeys=2, kind="hip", seed=0):
        q = at(x, y)
        size = high / (3.0 * storeys + 1.6)
        place(buildings.house(w / size, d / size, storeys, wall, roof, kind, seed=seed).mesh(), q, turn, size)

    tile = "#3c3f45"
    home(1035, 1240, 6.4, 7.5, 7.4, "#cdbf9f", "#484a50", 8, 2, "hip", 1)
    home(905, 1225, 3.6, 4.0, 3.6, "#a59478", tile, 8, 1, "hip", 2)
    home(925, 1085, 10.5, 9, 6.4, "#d9ceb4", "#e7e6e0", 4, 2, "gable", 3)
    home(706, 1010, 3.6, 7, 6.0, "#9a7462", "#a08a78", 4, 2, "gable", 4)
    home(600, 965, 6.5, 7, 5.6, "#aab0b8", "#6e727a", 6, 2, "hip", 5)
    home(560, 905, 8, 8, 6.0, "#c9bfae", "#8a6a58", 8, 2, "gable", 6)
    low = Part("shed row")
    q = np.array(at(985, 1275))
    with low.at(tuple(q), (0, 0, 6)):
        low.slab(-2.2, 4.5, 0, 4, 0, 1.1, photo("painted_plaster_wall", 3, brightness=1.3, stain=0.5), 0.03)
        low.slab(-2.2, 4.5, 0.02, 4, 1.1, 2.1, photo("box_profile_metal_sheet", 2.0, brightness=0.55, stain=0.6), 0.03)
        low.slab(-2.4, 4.7, -0.3, 4.2, 2.1, 2.25, enamel("#4a2a22", 0.5, 0.6), 0.03)
    q = np.array(at(780, 1130))
    with low.at(tuple(q), (0, 0, 6)):
        low.slab(-0.9, 0.9, 0, 2.2, 0, 1.6, photo("corrugated_iron_02", 1.5, tint="#d8dcd8", tint_amount=0.8, brightness=2.2), 0.03)
        low.box((2.2, 2.8, 0.08), (0, 1.1, 1.75), photo("corrugated_iron_02", 1.5, tint="#dfe2dc", tint_amount=0.8, brightness=2.6), 0.02, (8, 0, 0))
    low.object()
    shades = ["#e4ddcc", "#c6b8a2", "#b0a89e", "#d8d2c6", "#a98a74"]
    roofs = ["#5a5d63", "#7a4a3a", "#8d9095", "#3f444c", "#a7a49c"]
    for k in range(38):
        x = rng.uniform(380, 1080) if k % 6 else rng.uniform(200, 420)
        y = rng.uniform(800, 868) if x > 480 else rng.uniform(797, 812)
        home(x, y, rng.uniform(6, 9.5), 6, rng.uniform(4.0, 5.8), shades[k % 5], roofs[(k * 3) % 5], rng.uniform(-20, 30), 1 + k % 2, "hip" if k % 3 else "gable", k)

    twigs = [nature.bare_tree(k, 3.0, "#6d543c") for k in range(4)]
    for x, y, size in ((212, 1034, 1.0), (775, 1120, 1.1), (800, 1140, 0.9), (842, 1175, 0.8), (690, 1010, 1.2), (455, 1120, 0.6), (820, 1225, 0.7)):
        place(twigs[rng.integers(4)], at(x, y), rng.uniform(0, 360), size)
    shrubs = assets.model("shrub_04")[:1]
    tall = max(v.co.z for v in shrubs[0].vertices)
    for x, y in ((845, 1080), (860, 1070), (812, 1200), (835, 1240), (1060, 1260), (770, 1060), (650, 1000)):
        place(shrubs[0], at(x, y), rng.uniform(0, 360), 1.3 / tall)
    posts = Part("posts")
    for x, y, high in ((446, 1090, 1.6), (478, 1100, 1.9), (486, 1150, 0.9), (460, 1110, 0.8)):
        q = np.array(at(x, y))
        posts.cylinder(0.05, high, tuple(q + (0, 0, high / 2)), enamel("#33302c", 0.6, 0.5), segments=8)
        posts.box((0.22, 0.05, 0.35), tuple(q + (0, 0, high - 0.1)), enamel("#d8d8d2" if high < 1.8 else "#7fa6b8", 0.4, 0.4), 0.01)
    q = np.array(at(930, 1432))
    posts.cylinder(0.05, 1.5, tuple(q + (0, 0, 0.7)), enamel("#55504a", 0.5, 0.5), segments=8)
    posts.box((0.42, 0.34, 0.62), tuple(q + (0.18, 0, 1.25)), enamel("#d3d6d6", 0.4, 0.4), 0.03)
    posts.object()
    for x, y, high in ((640, 985, 9), (905, 1120, 9), (560, 900, 9), (1075, 1000, 9)):
        site.pole(high, 2, "#8a857c").object(at(x, y), 10)
    nature.scatter_flat([nature.rock(k, 0.3) for k in range(3)], spots([(800, 1300), (860, 1310), (1080, 1620), (1080, 1760)], 160), scale=(0.3, 0.9), seed=4)

    cars = [vehicles.diesel("#e2461a").object(), vehicles.diesel("#e2461a").object()]
    for car in cars:
        car.data.transform(Matrix.Translation((0, 0, 0.14)))
    front = float(line.distance[np.argmin(np.linalg.norm(line.points[:, :2] - np.array(at(716, 1312))[:2], axis=1))])
    stage.run([(car, 20.6) for car in cars], line, front, 11.0, 0.7)
    stage.finish = Finish(exposure=0.4, warmth=0.03, contrast=1.38, saturation=1.14, clarity=0.35, vignette=0.18, sharpen=0.45)
