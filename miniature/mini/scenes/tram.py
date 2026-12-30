"""A cream and green tram leaves a terminal between long platform roofs.

The layout is traced from a reference picture: every pixel pair below is a position in a
1080 x 1920 frame, dropped onto the ground or a roof through the lens.
"""

import math

import numpy as np

from .. import assets
from ..geometry import Part, Path, place
from ..kit import nature, site, vehicles
from ..materials import enamel, glass, paint, photo
from ..stage import Finish, Lens

RUST = "#5f2a1c"


def build(stage):
    """Build the terminal."""
    turn, pitch, far = math.radians(115), math.radians(38), 112
    forward = np.array([math.cos(turn) * math.cos(pitch), math.sin(turn) * math.cos(pitch), -math.sin(pitch)])
    lens = Lens(eye=(0, 0, 60), target=(0, 0, 0), focus=(0, 0, 0), field=26)
    middle = np.array([0.0, 0.0, 0.0])
    lens.eye, lens.target = tuple(middle - forward * far), tuple(middle)
    lens.tune(2.5, [(lens.ground(545, 550), -56), (lens.ground(545, 1320), 0), (lens.ground(545, 1700), 22)])
    stage.lens = lens
    rng = np.random.default_rng(5)

    def at(x, y, z=0.0):
        return tuple(lens.ground(x, y, z))

    def trace(points, z=0.0):
        return np.array([at(x, y, z) for x, y in points])

    stage.sky_photo("kloofendal_48d_partly_cloudy_puresky", 0.75, 60)
    stage.sun(318, 50, 3.3, "#ffe6c4", 2.0)

    slab = photo("concrete_floor_02", 7, brightness=1.5, tint="#a89d90", tint_amount=0.55, stain=0.5, bump=0.3)
    photo("asphalt_02", 9, brightness=1.15, tint="#6a6b72", tint_amount=0.5, stain=0.4, bump=0.4, stain_size=2)
    worn = photo("aerial_asphalt_01", 22, brightness=1.0, tint="#72727c", tint_amount=0.45, stain=0.4, bump=0.2, stain_size=2.5)
    setts = photo("pavement_03", 3.2, brightness=1.15, tint="#7d5038", tint_amount=0.7, contrast=1.25, stain=0.5, stain_color="#1d120c", bump=1.0)
    pale = photo("painted_plaster_wall", 5, brightness=1.12, tint="#e9dcc4", tint_amount=0.55, stain=0.5, stain_color="#5c4a38", stain_size=1.3, bump=0.25, rough=0.85)
    under = photo("concrete_wall_008", 5, brightness=0.5, stain=0.5)
    rust = enamel(RUST, 0.5, 0.6, streaks=0.5, coat=0.15)
    dark = enamel("#1f1a1c", 0.45, 0.4, coat=0.15)
    amber = photo("concrete_floor_02", 3, tint="#e08a1c", tint_amount=0.93, brightness=1.7, stain=0.45, bump=0.1)
    white = photo("concrete_floor_02", 3, tint="#efece4", tint_amount=0.9, brightness=1.9, stain=0.4, bump=0.1)

    ground = Part("ground")
    ground.deck([(-160, -120), (160, -120), (160, 260), (-160, 260)], -0.6, -0.02, slab)
    ground.object()
    p = Part("surfaces")
    p.deck(trace([(0, 1560), (110, 1500), (230, 1450), (330, 1395), (425, 1340), (600, 1165), (800, 955), (1000, 755), (1080, 690), (1200, 560), (1300, 640), (1080, 820), (960, 920), (800, 1095), (640, 1300), (575, 1400), (440, 1425), (330, 1480), (180, 1600), (60, 1760), (0, 1800), (-200, 1800), (-200, 1640)]), -0.02, 0.03, setts)
    p.deck(trace([(-50, 1400), (150, 1320), (330, 1230), (470, 1130), (440, 1310), (300, 1390), (130, 1470), (-50, 1540)]), -0.02, 0.12, photo("asphalt_02", 6, brightness=1.0, tint="#5c5d6c", tint_amount=0.6, stain=0.5))
    p.deck(trace([(690, 1470), (770, 1360), (900, 1215), (1070, 1020), (1200, 880), (1200, 960), (1080, 1095), (930, 1270), (862, 1345), (830, 1480), (760, 1640), (690, 1760), (600, 1900), (520, 1900), (640, 1640)]), -0.02, 0.14, photo("concrete_floor_worn_001", 6, brightness=1.3, tint="#8a7d74", tint_amount=0.7, stain=0.55, stain_size=2))
    p.deck(trace([(862, 1345), (930, 1270), (1080, 1095), (1400, 760), (1700, 1100), (1500, 2300), (560, 2300), (690, 1780), (830, 1490)]), -0.02, 0.03, worn)
    p.deck(trace([(0, 1000), (440, 640), (520, 660), (560, 760), (300, 1000), (150, 1240), (0, 1300), (-200, 1300), (-200, 1100)]), -0.02, 0.02, photo("concrete_floor_worn_001", 8, brightness=1.5, tint="#8f8a80", tint_amount=0.6, stain=0.6))
    p.deck(trace([(250, 1010), (470, 860), (470, 1010), (420, 1080), (190, 1230), (160, 1225)]), 0.0, 0.1, photo("asphalt_02", 6, brightness=0.8, tint="#565260", tint_amount=0.5, stain=0.6))
    p.object()

    marks = Part("markings")
    for points, width in (([(0, 1472), (130, 1445), (270, 1375), (400, 1292), (450, 1235)], 0.18), ([(735, 1385), (860, 1235), (1062, 1005), (1150, 900)], 0.22), ([(186, 1225), (246, 1088), (345, 1005), (470, 918)], 0.34), ([(120, 1430), (215, 1370)], 0.1)):
        q = Path([at(x, y, 0.14)[:2] for x, y in points])
        marks.ribbon(q.points, width, amber, 0.155 if width != 0.34 else 0.115)
    for a, b, width, mat in (((860, 1640), (918, 1545), 1.15, amber), ((795, 1630), (850, 1535), 0.3, white), ((922, 1640), (970, 1552), 0.3, white), ((790, 1760), (832, 1680), 0.6, white), ((912, 1436), (962, 1355), 0.18, white), ((1036, 1445), (1080, 1365), 0.18, white), ((895, 1325), (970, 1331), 0.16, white), ((970, 1331), (1018, 1250), 0.16, white), ((1018, 1250), (945, 1246), 0.16, white), ((945, 1246), (895, 1325), 0.16, white), ((1000, 1205), (1050, 1207), 0.14, white), ((1050, 1207), (1100, 1125), 0.14, white), ((1010, 1130), (1100, 1125), 0.14, white), ((940, 1800), (985, 1720), 0.3, white), ((700, 1930), (750, 1845), 0.5, white)):
        marks.ribbon([at(*a), at(*b)], width, mat, 0.045)
    marks.object()

    rails = Part("rails")
    steel = enamel("#a8683c", 0.35, 0.5, metal=0.8, coat=0.0)
    first = Path([at(x, y)[:2] for x, y in [(-120, 1720), (60, 1610), (250, 1500), (400, 1405), (492, 1342), (660, 1160), (800, 1010), (925, 868), (1045, 742), (1200, 600)]])
    second = Path([at(x, y)[:2] for x, y in [(-120, 1840), (90, 1700), (260, 1590), (400, 1490), (520, 1400), (620, 1290), (760, 1130), (900, 975), (1020, 845), (1140, 720), (1300, 560)]])
    for line in (first, second):
        for side in (-0.53, 0.53):
            rails.sweep(line.offset(side).points, [(-0.09, 0.02), (-0.09, 0.06), (-0.035, 0.06), (-0.035, 0.09), (0.035, 0.09), (0.035, 0.02)], steel)
        rails.sweep(line.offset(0).points, [(-0.42, 0.034), (0.42, 0.034)], photo("pavement_03", 3.0, brightness=0.95, tint="#74462f", tint_amount=0.75, contrast=1.25, stain=0.6, bump=1.0))
    curb = Path([at(x, y)[:2] for x, y in [(-60, 1600), (100, 1535), (240, 1470), (380, 1365), (440, 1320)]])
    rails.sweep(curb.points, [(-0.16, 0), (-0.16, 0.22), (0.16, 0.22), (0.16, 0)], enamel("#b0481a", 0.6, 0.6, coat=0.0))
    rails.object()

    def roof(outline, posts, z=3.9, thick=0.26, name="roof"):
        q = Part(name)
        points = trace(outline, z)[:, :2]
        q.deck(points, z - thick, z, under)
        q.deck(points, z, z + 0.05, pale, rust)
        loop = np.r_[points, points[:1]]
        for a, b in zip(loop, loop[1:]):
            if np.linalg.norm(b - a) > 0.1:
                q.beam((*a, z - 0.1), (*b, z - 0.1), 0.1, rust, 0.36)
        for x, y in posts:
            base = np.array(at(x, y, z))[:2]
            q.box((0.24, 0.24, z - 0.1), (*base, z / 2), dark, 0.03)
            for angle in (0, 90, 180, 270):
                a = math.radians(angle + 25)
                q.beam((*base, z - 1.1), (*(base + 1.2 * np.array([math.cos(a), math.sin(a)])), z - 0.3), 0.09, dark)
        q.object()

    left = [(-80, 1435), (0, 1402), (190, 1328), (300, 1272), (400, 1210), (520, 1112), (700, 978), (860, 822), (990, 700), (1080, 612), (1150, 540), (1000, 560), (900, 690), (760, 690), (640, 742), (560, 802), (470, 920), (385, 1030), (438, 1046), (380, 1100), (290, 1166), (190, 1222), (100, 1278), (0, 1327), (-80, 1355)]
    roof(left, [(248, 1262), (386, 1192), (60, 1355), (560, 1055), (700, 935), (830, 810), (520, 960), (660, 800)])
    right = [(584, 1290), (735, 1301), (800, 1196), (905, 1096), (1080, 905), (1200, 770), (1200, 660), (1080, 792), (1000, 792), (880, 922), (760, 1062), (690, 1150)]
    roof(right, [(655, 1262), (735, 1270), (790, 1185), (890, 1080), (1000, 965)])
    roof([(-60, 1580), (55, 1562), (172, 1577), (112, 1680), (0, 1712), (-60, 1712)], [(90, 1640)], 3.6)

    stubs = Part("roof details")
    for x, y in [(88, 1310), (377, 1150), (524, 1010), (722, 1195), (850, 1045), (650, 890), (600, 905), (960, 920)]:
        s = np.array(at(x, y, 3.95))
        stubs.box((0.22, 0.22, 1.1), tuple(s + (0, 0, 0.5)), enamel("#6d4a3c", 0.6, 0.6, coat=0.0), 0.03)
        stubs.box((0.34, 0.34, 0.08), tuple(s + (0, 0, 1.08)), enamel("#6d4a3c", 0.6, 0.6, coat=0.0), 0.02)
    tarp = photo("clean_asphalt", 2, brightness=0.35, stain=0.3)
    for blob, z in (([(265, 1200), (300, 1170), (360, 1172), (366, 1188), (300, 1202)], 3.96), ([(0, 1325), (50, 1318), (52, 1338), (10, 1343)], 3.96), ([(740, 1240), (755, 1222), (772, 1226), (765, 1246)], 3.96), ([(640, 850), (690, 795), (712, 800), (660, 856)], 3.96), ([(675, 1228), (688, 1216), (694, 1224), (684, 1232)], 3.96)):
        stubs.deck(trace(blob, z)[:, :2], z, z + 0.03, tarp)
    stubs.object()

    hut = Part("slatted shelter")
    corners = trace([(628, 1448), (752, 1466), (795, 1380), (678, 1360)], 3.0)
    for a, b in zip(corners, np.roll(corners, -1, 0)):
        hut.beam(a, b, 0.16, rust, 0.3)
    for u in np.linspace(0.04, 0.96, 13):
        a, b = corners[0] * (1 - u) + corners[3] * u, corners[1] * (1 - u) + corners[2] * u
        hut.beam(a, b, 0.12, enamel("#dccfb6", 0.6, 0.6, coat=0.0), 0.05)
    hut.deck(corners[:, :2], 2.62, 2.7, enamel("#6e4030", 0.6, 0.6, coat=0.0))
    for c in corners:
        hut.beam(c - (0, 0, 3.0), c, 0.16, dark)
    hut.object()

    hall = Part("green roofed hall")
    top = 4.4
    plan = trace([(372, 1692), (548, 1724), (668, 1493), (500, 1476)], top)[:, :2]
    red = photo("box_profile_metal_sheet", 3, tint="#a02c12", tint_amount=0.5, brightness=1.2, stain=0.4)
    hall.deck(plan, 0, top, red)
    middle = plan.mean(0)
    grow = lambda k: middle + (plan - middle) * k
    hall.deck(grow(1.05), top, top + 0.25, enamel("#7e2415", 0.4, 0.5))
    hall.deck(grow(0.98), top + 0.25, top + 0.3, photo("leafy_grass", 14, tint="#2c6a22", tint_amount=0.93, brightness=0.9, stain=0.3, bump=0.1, rough=0.8))
    ring = grow(1.02)
    for a, b in zip(ring, np.roll(ring, -1, 0)):
        n = max(2, int(np.linalg.norm(b - a) / 0.35))
        for k in range(n):
            q = a + (b - a) * k / n
            hall.box((0.06, 0.06, 1.15), (*q, top + 0.85), dark, 0.005)
        for z in (0.35, 1.42):
            hall.beam((*a, top + z), (*b, top + z), 0.06, dark)
    side = Path([plan[1], plan[2]], smooth=False)
    out = np.array([1.0, 0.4]) / math.hypot(1, 0.4)
    for s in np.arange(0.6, side.length - 0.4, 1.25):
        q = side.point(s)
        heading = float(side.heading(s))
        hall.box((0.9, 0.12, 1.5), (q[0] + out[0] * 0.12, q[1] + out[1] * 0.12, 2.3), enamel("#ddd5c4", 0.4, 0.5), 0.03, (0, 0, heading))
        hall.box((0.55, 0.14, 0.8), (q[0] + out[0] * 0.13, q[1] + out[1] * 0.13, 2.5), glass("#24303a"), 0.03, (0, 0, heading))
    a, b = side.point(0.1), side.point(side.length - 0.1)
    hall.beam((*(a[:2] + out * 0.16), 4.05), (*(b[:2] + out * 0.16), 4.05), 0.34, enamel("#a92c10", 0.4, 0.5), 0.5)
    hall.beam((*(a[:2] + out * 0.2), 4.12), (*(a[:2] + out * 0.2 + (b[:2] - a[:2]) * 0.42), 4.12), 0.4, enamel("#e59a24", 0.35, 0.4), 0.55)
    for u, v in ((0.3, 0.25), (0.7, 0.3)):
        q = plan[0] * (1 - u) * (1 - v) + plan[1] * u * (1 - v) + plan[2] * u * v + plan[3] * (1 - u) * v
        hall.box((0.5, 0.4, 0.45), (*q, top + 0.5), enamel("#c9c9c2", 0.4, 0.6), 0.05, (0, 0, 20))
    hall.object()

    poles = Part("poles")
    for x, y, high, wide, mat in ((810, 1452, 11.5, 0.2, dark), (550, 1545, 7.0, 0.12, dark), (580, 1482, 4.3, 0.3, enamel("#a33a1c", 0.4, 0.5)), (92, 1470, 6.5, 0.26, enamel("#a33a1c", 0.4, 0.5)), (1000, 1190, 9.0, 0.16, dark)):
        q = np.array(at(x, y))
        poles.cylinder(wide / 2, high, tuple(q + (0, 0, high / 2)), mat, segments=12)
        for k in (0.96, 0.9):
            poles.box((1.3 if wide < 0.25 else 0.5, 0.09, 0.09), tuple(q + (0, 0, high * k)), mat, 0.02, (0, 0, 25))
    wire = enamel("#15110f", 0.5, 0.1, coat=0)
    for line in (first, second):
        q = line.points[::8] + (0, 0, 5.6)
        poles.tube(q, 0.018, wire, 5)
    for s in np.arange(6, 110, 13):
        a, b = first.offset(-4).point(s), second.offset(4).point(s)
        poles.tube([a + (0, 0, 5.8), (a + b) / 2 + (0, 0, 5.62), b + (0, 0, 5.8)], 0.014, wire, 5)
    poles.object()

    def railing(points, mat, height=1.1, z=0.0):
        site.fence(Path([at(x, y, z)[:2] for x, y in points], smooth=False), height, 1.4, 4, mat, 0.028).object((0, 0, z))

    railing([(150, 1242), (205, 1130), (258, 1035), (440, 880), (520, 820)], "#5a241c", 1.3)
    railing([(300, 1480), (450, 1408)], "#5a2f26")
    railing([(500, 1432), (640, 1445)], "#6d6660", 1.3)
    railing([(405, 1535), (482, 1412)], "#d8871c", 1.0)
    railing([(300, 1680), (405, 1550)], "#b9601c", 1.0)
    railing([(560, 1378), (500, 1450)], "#d8a02a", 0.9)
    railing([(840, 1340), (820, 1480), (760, 1600), (700, 1700)], "#4a4038", 1.0)
    railing([(868, 1318), (1080, 1070)], "#5a4a40", 1.0)

    clutter = Part("clutter")
    tactile = photo("floor_pattern_02", 1.2, tint="#d9a520", tint_amount=0.9, brightness=1.6, stain=0.5)
    for points in ([(455, 1262), (330, 1345), (200, 1412), (60, 1470)], [(760, 1390), (880, 1235), (1040, 1045)]):
        clutter.ribbon(Path([at(x, y, 0.14)[:2] for x, y in points]).points, 0.3, tactile, 0.17)
    signs = ["#e8e6de", "#2b5fa8", "#d9d2bd", "#c8421f", "#3b8a4f", "#e6b32c", "#d7dbdd"]
    for x, y in ((205, 1372), (300, 1318), (345, 1290), (150, 1392), (690, 1420), (715, 1395), (820, 1272), (870, 1205), (935, 1130), (1000, 1055), (610, 1435), (640, 1420), (560, 1452), (420, 1465), (360, 1500), (250, 1560), (190, 1600)):
        q = np.array(at(x, y, 0.1))
        turned = (0, 0, 25 + rng.uniform(-12, 12))
        kind = rng.integers(4)
        color = signs[rng.integers(7)]
        if kind == 0:
            clutter.box((1.1, 0.7, 1.9), tuple(q + (0, 0, 0.95)), enamel(color, 0.3, 0.4), 0.04, turned)
            clutter.box((0.9, 0.74, 1.0), tuple(q + (0, 0, 1.25)), glass("#1c2a33", 0.05), 0.02, turned)
        elif kind == 1:
            for lift in (0.45, 0.8):
                clutter.box((1.7, 0.45 if lift < 0.5 else 0.08, 0.08), tuple(q + (0, 0 if lift < 0.5 else 0.22, lift)), enamel("#6a4632", 0.5, 0.5), 0.02, turned)
            for dx in (-0.7, 0.7):
                clutter.box((0.08, 0.4, 0.45), tuple(q + (dx, 0, 0.22)), dark, 0.01, turned)
        elif kind == 2:
            clutter.cylinder(0.04, 2.3, tuple(q + (0, 0, 1.15)), dark, segments=8)
            clutter.box((0.8, 0.06, 0.55), tuple(q + (0, 0, 2.1)), enamel(color, 0.3, 0.3), 0.02, turned)
        else:
            clutter.box((0.6, 0.6, 0.95), tuple(q + (0, 0, 0.47)), enamel(color, 0.4, 0.5), 0.06, turned)
    for x, y, size, color in ((335, 1500, (1.6, 0.9, 1.0), "#6e2118"), (390, 1475, (1.0, 0.8, 0.9), "#8a2a1c"), (350, 1358, (2.2, 1.6, 0.05), "#b9b7ac"), (465, 1530, (0.7, 0.7, 0.7), "#e9e7e0"), (315, 1585, (0.6, 0.6, 0.8), "#dfe3e4"), (458, 1500, (0.5, 0.5, 0.9), "#ee7a18"), (92, 1450, (0.12, 2.0, 2.3), "#dadcd8"), (105, 1452, (0.12, 1.2, 2.1), "#8f979c"), (735, 1580, (0.6, 0.6, 0.8), "#e8e8e4"), (1048, 1330, (1.0, 0.5, 1.2), "#5c6064"), (230, 1010, (2.2, 1.6, 1.4), "#5d8f56"), (440, 775, (5, 2.6, 2.4), "#d8cba4"), (510, 772, (2.6, 2.0, 2.4), "#33466e"), (370, 865, (2.4, 1.8, 1.7), "#4a4248"), (430, 850, (2.8, 1.8, 1.5), "#7d5a55")):
        clutter.box(size, tuple(np.array(at(x, y)) + (0, 0, size[2] / 2 + 0.05)), enamel(color, 0.4, 0.5), 0.05, (0, 0, rng.uniform(-8, 30)))
    clutter.deck(trace([(500, 770), (600, 770), (640, 695), (570, 690)], 3.2)[:, :2], 3.0, 3.2, enamel("#3f9fe0", 0.4, 0.3))
    shed = trace([(196, 898), (322, 903), (357, 852), (246, 846)], 3.4)[:, :2]
    clutter.deck(shed, 0, 3.35, photo("corrugated_iron_02", 2.5, tint="#d9cfb0", tint_amount=0.85, brightness=2.0))
    clutter.deck(shed.mean(0) + (shed - shed.mean(0)) * 1.05, 3.35, 3.5, photo("painted_plaster_wall", 4, tint="#efd9a0", tint_amount=0.8, brightness=1.3))
    for x, y, color in ((62, 1262, "#3f63a8"), (85, 1252, "#3f63a8"), (55, 1300, "#b9bfc4"), (30, 1306, "#8d949a"), (90, 1296, "#a7adb2"), (130, 1235, "#e0b070")):
        q = np.array(at(x, y))
        clutter.cylinder(0.32, 0.05, tuple(q + (0.5, 0, 0.35)), enamel("#1c1c1e", 0.4), "y", 18)
        clutter.cylinder(0.32, 0.05, tuple(q + (-0.5, 0, 0.35)), enamel("#1c1c1e", 0.4), "y", 18)
        clutter.beam(q + (-0.5, 0, 0.35), q + (0.1, 0, 0.85), 0.05, enamel(color, 0.3))
        clutter.beam(q + (0.5, 0, 0.35), q + (0.35, 0, 1.0), 0.05, enamel(color, 0.3))
    clutter.object()
    for x, y, heading in ((100, 1215, 130), (128, 1140, 122), (150, 1095, 118), (185, 1055, 112)):
        place(vehicles.car("#d3150c", tall=True).mesh(), at(x, y), heading, 0.72)

    wall = Part("panel wall")
    a, b = np.array(at(-160, 1115)), np.array(at(432, 655))
    metal = photo("concrete_layers_02", 7, brightness=1.15, tint="#9a9896", tint_amount=0.6, stain=0.35, stain_size=3, bump=0.3)
    high = 10.2
    wall.beam(a + (0, 0, high / 2), b + (0, 0, high / 2), 0.7, metal, high)
    along = (b - a) / np.linalg.norm(b - a)
    for s in np.arange(0, np.linalg.norm(b - a), 3.6):
        wall.box((0.18, 0.95, high), tuple(a + along * s + (0, 0, high / 2)), metal, 0.02, (0, 0, math.degrees(math.atan2(along[1], along[0]))))
    back = np.array([-along[1], along[0], 0])
    for k, color in enumerate(["#1c2436", "#2a4470", "#171d2c", "#8d8f98", "#1b2740", "#5a3230", "#1f3152", "#171d2c", "#2f5488", "#1b2438"] * 2):
        q = a + along * (k * 4.0 + 2) + back * 2.0
        wall.box((3.9, 0.5, 1.5), tuple(q + (0, 0, high + 0.7)), enamel(color, 0.4, 0.4), 0.05, (0, 0, math.degrees(math.atan2(along[1], along[0]))))
    wall.object()

    yard = Part("far yard")
    yard.deck(trace([(430, 650), (1080, 560), (1300, 420), (1300, 700), (900, 720), (560, 760)]), -0.01, 0.02, photo("pavement_03", 5, brightness=1.1, tint="#a08c86", tint_amount=0.5))
    yard.deck(trace([(400, 470), (1300, 470), (1300, 330), (400, 330)]), -0.01, 0.03, enamel("#1d1b20", 0.6, 0.3, coat=0.0))
    roof([(870, 700), (1045, 705), (1085, 585), (900, 590)], [(900, 680), (1040, 680)], 4.6, name="far roof")
    bus = vehicles.railcar(9.5, 2.5, 3.1, 0.4, "#f0920c", roof="#e89a20", windows=5, doors=1, wheels=False, units=1, unit="#e0a030")
    place(bus.mesh(), at(545, 585), 150)
    dim = ["#1a1c26", "#23283a", "#5a3a2a", "#3c3440", "#8a8290", "#2a2430", "#16161c", "#6a5a50"]
    for k in range(60):
        x, y = rng.uniform(420, 1080), rng.uniform(455, 520)
        size = rng.uniform((1.5, 1.5, 1.0), (5, 3, 3.4))
        yard.box(tuple(size), tuple(np.array(at(x, y)) + (0, 0, size[2] / 2)), enamel(dim[rng.integers(8)], 0.5, 0.4), 0.05, (0, 0, 25))
    yard.object()
    for x, y, color, heading in ((760, 590, "#2a3040", 10), (700, 640, "#d8d8d4", 170), (850, 660, "#d8a23a", 20), (590, 640, "#c9c4bc", 165)):
        vehicles.car(color).object(at(x, y), heading)

    beige = photo("beige_wall_001", 9, brightness=1.05, tint="#cfc3ae", tint_amount=0.7, stain=0.25, stain_size=5, bump=0.2)
    q = np.array(at(150, 455, 9))
    corner = Part("pale tower")
    with corner.at((q[0] - 3, q[1] + 8, 0), (0, 0, 25)):
        corner.slab(-11, 9.5, 0, 24, 0, 70, beige, 0.1)
        corner.slab(-40, -11, -1.6, 24, 0, 70, photo("beige_wall_001", 9, brightness=0.8, tint="#a9987e", tint_amount=0.7, stain=0.3, stain_size=5, bump=0.2), 0.1)
        for z in np.arange(12, 68, 3.4):
            corner.box((29, 0.1, 0.12), (-25.5, -1.65, z), enamel("#7d705d", 0.5), 0.01)
    corner.object()
    navy = Part("navy tower")
    q = np.array(at(800, 440))
    heading = 25
    with navy.at((q[0] + 1, q[1] + 16, 0), (0, 0, heading)):
        navy.slab(-30, 30, -10, 14, 0, 6.5, enamel("#191b22", 0.4, 0.3), 0.1)
        navy.slab(-30, 30, -10.4, 14, 6.5, 80, photo("clean_asphalt", 6, tint="#27324a", tint_amount=0.95, brightness=1.0, stain=0.1, rough=0.35), 0.1)
        for z in np.arange(9, 78, 2.6):
            navy.box((58, 0.3, 1.5), (0, -10.5, z), glass("#141c2a", 0.12), 0.03)
            navy.box((60, 0.5, 0.14), (0, -10.6, z + 1.1), enamel("#44506a", 0.4, 0.3), 0.02)
        for x in np.arange(-28, 29, 4):
            navy.box((0.4, 0.5, 6.5), (x, -10.3, 3.2), enamel("#5a4a40", 0.5), 0.05)
            navy.box((3.0, 0.3, 1.0), (x + 2, -10.4, 5.4), enamel(["#7a4a2c", "#3a3f58", "#8a6a3a", "#2c2f3a", "#6a3a3a"][int(x) % 5], 0.5), 0.03)
            navy.box((3.0, 0.2, 3.2), (x + 2, -10.2, 2.0), glass("#1a1c22"), 0.03)
    navy.object()

    ledge = Part("parapet")
    a, b, c, d = lens.at_depth(118, 1712, 78), lens.at_depth(1140, 1862, 78), lens.at_depth(1140, 1892, 77), lens.at_depth(80, 1742, 77)
    ledge.raw([a, b, c, d], [[0, 1, 2, 3], [3, 2, 1, 0]], paint("#f1efe9", 0.6, dirt=0.1))
    e, f = lens.at_depth(1140, 2050, 76), lens.at_depth(80, 2050, 76)
    ledge.raw([d, c, e, f], [[0, 1, 2, 3], [3, 2, 1, 0]], paint("#cfd0d2", 0.7, dirt=0.2))
    ledge.object()

    clothes = ["#22262e", "#3b4a66", "#6b3a34", "#c9c2b2", "#4a5a4a", "#1b1b20", "#8a8f98"]
    for x, y in ((28, 1440), (50, 1445), (266, 1345), (276, 1330), (285, 1120), (262, 1108), (380, 1012), (670, 1335), (900, 1130), (880, 1140), (965, 1060), (300, 1130), (740, 1440), (450, 1190), (620, 1080), (770, 1235)):
        site.person(clothes[rng.integers(7)]).object(at(x, y, 0.12), rng.uniform(0, 360))

    shrubs = [*assets.model("shrub_04")[:1], *assets.model("shrub_02")[:1]]
    sizes = [max(m.vertices[i].co.z for i in range(0, len(m.vertices), 7)) for m in shrubs]
    for x, y in ((835, 1400), (832, 1440), (822, 1480), (800, 1520), (780, 1555), (752, 1610), (735, 1660), (718, 1690), (842, 1370), (850, 1352), (700, 1730), (90, 1530)):
        k = rng.integers(len(shrubs))
        place(shrubs[k], at(x + rng.uniform(-6, 6), y, 0.1), rng.uniform(0, 360), rng.uniform(0.8, 1.5) / max(sizes[k], 0.1))
    weeds = [at(x + rng.normal(0, 8), y + rng.normal(0, 8), 0.12) for x, y in ((840, 1390), (825, 1470), (795, 1540), (745, 1640), (715, 1700), (860, 1345)) for _ in range(140)]
    nature.grass(weeds, 0.4, 0.05, ("#4c5a26", "#7a7a38", "#8f8450"), 2, 0.5)

    car = vehicles.tram().object()
    start = float(first.distance[np.argmin(np.linalg.norm(first.points - at(492, 1342), axis=1))])
    stage.run([(car, 9.6)], first, start - 0.9, 6.0, reverse=True)
    stage.finish = Finish(exposure=0.12, warmth=0.035, contrast=1.42, saturation=1.32, clarity=0.35, vignette=0.2, sharpen=0.5)
