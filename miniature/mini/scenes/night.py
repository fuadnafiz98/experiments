"""Two trams wait at night above a queue of cars, with the city melting into light.

The layout is traced from a reference picture in 1080 x 1920 pixels, like the tram scene.
"""

import math

import numpy as np

from ..geometry import Part, Path, place, text
from ..kit import site, vehicles
from ..materials import enamel, light, lit_windows, photo
from ..stage import Finish, Lens

RED, AMBER, WHITE, CYAN = "#ff2408", "#ff9a2a", "#fff3dc", "#9fe6ff"


def build(stage):
    """Build the street."""
    drop = math.radians(2.6)
    lens = Lens(eye=(0, 0, 8.35), target=(0, math.cos(drop) * 100, 8.35 - math.sin(drop) * 100), focus=(0, 150, 0), field=20)
    stage.lens = lens
    rng = np.random.default_rng(8)

    def depth_of(point):
        return float((np.asarray(point) - lens.eye) @ lens.basis()[2])

    def at(x, y, z=0.0):
        return tuple(lens.ground(x, y, z))

    def low(x, y, lift=0.0):
        z = 0.0
        for _ in range(12):
            q = lens.ground(x, y, z + lift)
            z = -2.7 * np.clip((q[1] - 52) / 48, 0, 1)
        return np.array([q[0], q[1], z + lift])

    def up(x, y, depth):
        return tuple(lens.at_depth(x, y, depth))

    lens.solve([(at(545, 1000), 0), (up(500, 860, 150), 0), (low(305, 1680), 76), (up(600, 600, 330), -44), (up(600, 300, 330), -58)])
    lens.ring = 0.3
    stage.sky("#8d8a8c", "#a3968c", 0.42, seen=0.05)

    tar = photo("asphalt_02", 7, brightness=0.85, tint="#5f6068", tint_amount=0.5, stain=0.5, bump=0.35, wet=0.55, stain_size=1.2)
    grey = photo("concrete_floor_worn_001", 5, brightness=1.5, tint="#a29c98", tint_amount=0.6, stain=0.45, bump=0.3, wet=0.25)
    stone = photo("rough_block_wall", 3.4, brightness=0.95, tint="#a58468", tint_amount=0.5, stain=0.55, bump=1.2)
    steel = enamel("#8d8a88", 0.35, 0.4, metal=0.5)
    dark = enamel("#17171a", 0.35, 0.4)
    white = photo("concrete_floor_02", 3, tint="#dcd8d0", tint_amount=0.9, brightness=1.7, stain=0.5, bump=0.1)

    level = Part("tram level")
    traced = ((60, 838, 945), (90, 860, 965), (250, 975, 1095), (410, 1092, 1215), (480, 1140, 1250), (560, 1205, 1312), (800, 1385, 1500), (1080, 1600, 1740), (1400, 1850, 2010))
    foot = [low(x, y) for x, _, y in traced]
    crown = np.array([lens.at_depth(x, y, depth_of(q)) for (x, y, _), q in zip(traced, foot)])
    foot = np.array(foot) - (0, 0, 0.1)
    top = crown + (0.3, 0.6, 0)
    outline = [(q[0], q[1]) for q in top] + [(200, 30), (400, 600), (-300, 600)]
    level.deck(outline, -0.3, 0.0, tar)
    level.object()
    street = Part("low road")
    rows = [low(0, y)[1] for y in np.linspace(1990, 760, 60)]
    v, f = [], []
    for y in [20, *rows, 600]:
        z = -2.72 * np.clip((y - 52) / 48, 0, 1) - 0.02
        v += [(-220, y, z), (220, y, z)]
    for i in range(len(v) // 2 - 1):
        f.append([2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2])
    street.raw(np.array(v), f, tar)
    street.object()

    wall = Part("wall")
    for i in range(len(foot) - 1):
        wall.raw([foot[i], foot[i + 1], crown[i + 1], crown[i]], [[0, 1, 2, 3], [3, 2, 1, 0]], stone if i < 4 else grey)
    wall.sweep(crown, [(-0.1, -0.1), (-0.1, 0.18), (0.6, 0.18), (0.6, -0.1)], grey)
    crest = Path([(q[0], q[1]) for q in crown])
    wall.sweep(crest.offset(-2.2).points, [(-1.4, 0.0), (-1.4, 0.16), (1.4, 0.16), (1.4, 0.0)], grey)
    wall.object()
    rail = Part("railing")
    for a, b in zip(crown, crown[1:]):
        n = max(2, int(np.linalg.norm(b - a) / 1.6))
        for k in range(n):
            q = a + (b - a) * k / n
            rail.box((0.05, 0.05, 1.0), tuple(q + (0.2, 0, 0.65)), steel, 0.01)
        for z in (0.45, 0.8, 1.15):
            rail.beam(a + (0.2, 0, z), b + (0.2, 0, z), 0.045, steel)
    rail.object()
    site.fence(crest.offset(-4.0), 1.1, 1.6, 4, "#a5a3a0", 0.03).object()

    kerb = Path([tuple(low(x, y)[:2]) for x, y in ((-60, 905), (30, 965), (150, 1050), (280, 1140), (420, 1235), (560, 1345), (740, 1500), (900, 1650), (1080, 1830))])
    q = np.array([[a, b, -2.7 * np.clip((b - 52) / 48, 0, 1)] for a, b in kerb.points[:, :2]])
    rail = Part("kerb")
    rail.sweep(q, [(-0.35, 0), (-0.35, 0.45), (0.35, 0.45), (0.35, 0)], grey)
    rail.sweep(q + (0, 0, 0.45), [(-0.12, 0), (-0.12, 0.5), (0.12, 0.5), (0.12, 0)], enamel("#8d2a1c", 0.4, 0.5))
    rail.object()

    line = Path([tuple(low(x, y)[:2]) for x, y in ((40, 1010), (100, 1055), (165, 1110), (200, 1185), (260, 1255), (330, 1325), (410, 1395), (490, 1470), (570, 1560), (690, 1690), (830, 1850), (980, 2020))])
    for s in np.arange(0, line.length, 3.0):
        a = line.point(s)
        z = -2.7 * np.clip((a[1] - 52) / 48, 0, 1)
        post = Part("post")
        post.cylinder(0.05, 0.75, (0, 0, 0.38), enamel("#c9d23a", 0.4, 0.3), segments=10)
        post.cylinder(0.13, 0.05, (0, 0, 0.03), dark, segments=12)
        post.cylinder(0.12, 0.42, (0, 0, 0.55), light("#cdd46a", 0.75), segments=10)
        post.object((a[0], a[1], z))
        stage.lamp((a[0], a[1], z + 0.62), "#b9bf62", 0.22 + 0.2 * rng.random(), 0.42)

    marks = Part("markings")
    for a, b in (((400, 1690), (480, 1800)), ((250, 1420), (300, 1500)), ((520, 1850), (600, 1960)), ((60, 1560), (75, 1680)), ((40, 1800), (55, 1960))):
        p0, p1 = low(*a, 0.03), low(*b, 0.03)
        marks.beam(p0, p1, 0.16, white, 0.02)
    marks.object()

    paints = ["#d9dbdc", "#2a2c31", "#c9c4ba", "#8a8f95", "#e9e9e6", "#43464c", "#a7abb0"]

    def drive(x, y, heading, back=True, color=None, tall=False, scale=1.0, where=low, power=26, blink=False):
        c = vehicles.car(color or paints[rng.integers(7)], (WHITE, 5.0), (RED, 3.0), tall)
        obj = place(c.mesh(), tuple(where(x, y)), heading, scale)
        for s in (-1, 1):
            if back:
                stage.lamp((-2.22, s * 0.64, 0.82), RED, power, 0.36, obj)
                stage.lamp((-2.22, s * 0.52, 0.80), "#ff7a1c" if blink else "#ff3a10", power * 0.8, 0.22, obj)
            else:
                stage.lamp((2.2, s * 0.62, 0.72), "#f1ecff", power * 2.2, 0.26, obj)
        if back:
            stage.lamp((-1.74, 0, (1.72 if tall else 1.45) - 0.12), RED, power * 0.45, 0.16, obj)
            here = np.array(obj.location)
            if power > 15:
                stage.glow(tuple(here + (0.0, -3.0, 0.7)), "#ff2a0a", 20, 0.5)
        return obj

    ahead = 97
    for x, y, tall, blink in ((50, 1015, False, False), (15, 1032, True, False), (72, 1058, False, True), (28, 1090, True, False), (122, 1132, True, True), (40, 1165, False, False), (122, 1200, False, True), (28, 1235, True, False), (68, 1322, True, True), (232, 1338, False, True)):
        drive(x, y, ahead + rng.uniform(-3, 3), tall=tall, blink=blink)
    drive(405, 1515, 100, color="#ececea", power=9)
    drive(306, 1690, 95, color="#e4e6e8", tall=True, power=11, blink=True)
    drive(770, 1985, 100, color="#e9e9e6", power=14)
    stage.lamp(tuple(low(372, 1412, 0.9)), "#ff8a1e", 14, 0.5)
    for x, y in ((250, 962), (300, 985), (345, 1012), (395, 1042), (440, 1072), (478, 1092), (545, 1140)):
        drive(x, y, 120, where=at, power=22, blink=x in (300, 440))
    for x, y, back in ((872, 1140, False), (1022, 1148, False), (930, 1175, False), (1062, 1210, False), (1050, 1120, True)):
        drive(x, y, -70 if not back else 100, back, where=at, power=8)

    left_tram, right_tram = vehicles.city_tram("#7ff0ff", "8 HON DORI", 5).object(), vehicles.city_tram("#ffd24a", "2 MIYAJIMA", 5, shell="#e2e0da").object()
    route = []
    for front, rear, car in (((418, 985), (215, 199), left_tram), ((578, 1003), (405, 189), right_tram)):
        a = np.array(at(*front))
        b = np.array(up(rear[0], 900, rear[1])) * (1, 1, 0)
        way = (a - b) / np.linalg.norm(a - b)
        track = Path([tuple((b - way * 60)[:2]), tuple((a + way * 120)[:2])], smooth=False)
        route.append(track)
        stage.run([(car, 31)], track, 60 + float(np.linalg.norm(a - b)), 2.5 if car is right_tram else 0.0)
        rails = Part("rails")
        for side in (-0.72, 0.72):
            rails.sweep(track.offset(side).points, [(-0.05, 0.0), (-0.05, 0.02), (0.05, 0.02), (0.05, 0.0)], enamel("#b9b4ac", 0.15, 0.2, metal=1.0))
        rails.object()
        site.wires([tuple(track.point(s) + (0, 0, 6.0)) for s in np.arange(0, track.length, 20)], 0.1, 0.018).object()
    q = np.array(at(578, 1012))
    stage.glow(tuple(q + (0.5, -2.5, 1.6)), "#ff5a14", 240, 0.8)
    stage.glow(tuple(np.array(at(415, 1000)) + (0, -2.0, 2.2)), "#8fe8ff", 90, 0.6)

    barrier = Part("site hoarding")
    a, b = np.array(at(630, 1000)), np.array(at(790, 1130))
    barrier.beam(a + (0, 0, 0.75), b + (0, 0, 0.75), 0.12, enamel("#c9702a", 0.3, 0.5), 1.5)
    for u in np.linspace(0, 1, 15):
        c = a * (1 - u) + b * u
        barrier.box((0.1, 0.22, 1.7), tuple(c + (0, 0, 0.85)), dark, 0.02)
        barrier.box((0.2, 0.2, 0.12), tuple(c + (0, 0, 1.62)), light("#ff9a30", 6.0), 0.03)
    barrier.object()
    stage.glow(tuple((a + b) / 2 + (-2.0, -2.0, 1.6)), "#ff7a1e", 700, 1.0)
    base, upper = vehicles.excavator(58, -118, -40)
    spot = at(752, 965)
    base.object(spot, 200), upper.object(spot, 200)
    stage.glow((spot[0] - 3, spot[1] - 6, 6), "#ffd9a0", 700, 0.6)

    poles = Part("poles")
    for x, y, high, wide, mat in ((365, 985, 11, 0.34, enamel("#a55a4a", 0.4, 0.4)), (625, 992, 13, 0.32, enamel("#9c8a86", 0.4, 0.4)), (800, 1290, 7.2, 0.42, enamel("#a9a8ab", 0.4, 0.4)), (150, 850, 9.5, 0.4, steel), (75, 880, 8, 0.4, dark), (200, 845, 10, 0.3, steel), (505, 850, 10, 0.3, steel), (330, 835, 10, 0.35, enamel("#a55a4a", 0.4, 0.4)), (880, 900, 9, 0.3, steel)):
        c = np.array(at(x, y))
        poles.cylinder(wide / 2, high, tuple(c + (0, 0, high / 2)), mat, segments=16)
        poles.box((3.0, 0.12, 0.12), tuple(c + (1.2, 0, high - 0.3)), mat, 0.02)
    poles.object()
    for x, y, d, color, power, size in ((180, 768, 150, "#ffb020", 90, 0.32), (180, 771, 150, "#ff2a10", 60, 0.42), (8, 810, 150, "#22e6ff", 70, 0.34), (38, 938, 128, "#ff3a14", 26, 0.2), (65, 958, 128, "#ff5a1c", 26, 0.2), (660, 893, 158, "#5ff0d8", 40, 0.25), (292, 856, 150, "#bff4ff", 45, 0.2), (500, 888, 152, "#ffc84a", 40, 0.18), (495, 1102, 118, "#ff9a20", 50, 0.24), (530, 1120, 116, "#ffa62a", 50, 0.28)):
        stage.lamp(up(x, y, d), color, power, size)

    deckd = 235
    hall = Part("station bridge")

    def panel(x0, y0, x1, y1, d, material, thick=1.0, part=hall):
        a, b = np.array(up(x0, y1, d)), np.array(up(x1, y0, d))
        part.slab(a[0], b[0], d, d + thick, a[2], b[2], material, 0.05)

    panel(240, 700, 900, 728, deckd - 2, enamel("#7d7a78", 0.5, 0.4), 14)
    panel(300, 728, 885, 806, deckd + 3, lit_windows("#16130f", "#ffc45e", 3.0, 1.5, 3.4, 0.95, 0.12))
    for x in np.arange(300, 900, 42):
        panel(x, 726, x + 5, 812, deckd + 1, dark, 0.4)
    panel(300, 762, 885, 767, deckd + 1, dark, 0.4)
    for a, b in (((640, 806), (720, 728)), ((720, 728), (790, 806)), ((790, 806), (870, 728))):
        hall.beam(up(*a, deckd - 1), up(*b, deckd - 1), 0.5, steel)
    panel(700, 806, 890, 850, deckd - 6, enamel("#1d2c55", 0.4, 0.4), 2)
    panel(0, 640, 60, 850, deckd - 30, light("#d99a4a", 0.5), 3)
    for x in np.arange(0, 300, 36):
        panel(x, 640, x + 9, 870, deckd - 34, dark, 0.6)
    hall.object()

    far = Part("towers")
    d = 330
    panel(-60, 292, 285, 640, d, lit_windows("#4a4640", "#ffe2a0", 1.0, 2.6, 3.6, 0.9, 0.12), 30, far)
    panel(-60, 286, 290, 338, d - 1, enamel("#8f8c88", 0.4, 0.3), 2, far)
    panel(-60, 415, 280, 470, d - 1, light("#c9a45a", 0.5), 0.5, far)
    panel(285, 120, 498, 640, d + 10, enamel("#1b1819", 0.5, 0.3), 30, far)
    panel(262, 196, 495, 250, d - 4, light("#ffc04a", 1.5), 1, far)
    panel(330, 122, 465, 185, d - 4, light("#8e99b0", 0.35), 1, far)
    panel(330, 303, 470, 338, d - 4, light("#8a2a1c", 0.6), 1, far)
    panel(332, 346, 458, 402, d - 4, light("#a9d8d4", 0.7), 1, far)
    panel(285, 418, 485, 478, d - 4, light("#ff7a1c", 1.3), 1, far)
    panel(315, 505, 450, 570, d - 4, light("#c98a4a", 0.5), 1, far)
    panel(498, 152, 708, 298, d - 6, light("#bccdb0", 0.75), 8, far)
    panel(500, 298, 706, 640, d - 6, light("#cfc8c4", 0.6), 8, far)
    for x in np.arange(500, 710, 26):
        panel(x, 298, x + 4, 640, d - 7, enamel("#5e5a58", 0.5), 0.5, far)
    for y in np.arange(320, 640, 44):
        panel(500, y, 706, y + 6, d - 7, enamel("#4a4644", 0.5), 0.5, far)
    panel(708, 120, 895, 640, d + 4, enamel("#2a211c", 0.5, 0.3), 30, far)
    for x in (722, 762, 800, 838, 872):
        for k, (y0, y1, s) in enumerate(((320, 420, 0.25), (420, 510, 0.5), (510, 595, 1.1))):
            panel(x, y0, x + 13, y1, d - 1, light("#d8752a", s), 0.5, far)
    panel(712, 140, 915, 178, d - 4, light("#c9702a", 0.8), 1, far)
    panel(712, 212, 915, 258, d - 4, light("#ffab3a", 1.35), 1, far)
    panel(706, 76, 925, 120, d - 5, light("#1a7cff", 1.7), 1, far)
    panel(706, -30, 925, 74, d - 5, light("#dfeaf2", 1.2), 1, far)
    panel(905, 20, 1030, 70, d - 5, light("#dfeef6", 1.2), 1, far)
    panel(895, -60, 1200, 640, d + 2, lit_windows("#3a3634", "#6a5a4a", 0.15, 1.6, 3.2, 0.4), 30, far)
    panel(-60, -60, 260, 292, d + 12, enamel("#171314", 0.6, 0.3), 30, far)
    for x0, x1, y0, y1, color, s in ((292, 420, 575, 612, "#cffcff", 3.2), (300, 372, 622, 645, "#9fe8ff", 2.0), (500, 620, 620, 664, "#fff08a", 3.0), (690, 765, 620, 655, "#e4f59a", 2.2), (790, 870, 618, 684, "#fff4b8", 3.0), (400, 480, 622, 684, "#e8a93a", 1.4), (640, 690, 630, 668, "#ffcf4a", 1.8), (0, 100, 560, 590, "#f4fff4", 2.2), (500, 860, 672, 694, "#bfe6e8", 1.2), (0, 60, 610, 690, "#ffc46a", 1.4), (90, 240, 620, 690, "#a8886a", 0.5)):
        panel(x0, y0, x1, y1, 262, light(color, s), 0.8, far)
    panel(-60, 600, 900, 705, 266, enamel("#3a332e", 0.5, 0.3), 3, far)
    far.object()

    balls = [(45, 58, WHITE, 300), (28, 52, CYAN, 160), (95, 55, "#c9d4d8", 60), (60, 150, "#ff8a1e", 110), (0, 245, "#ff8a1e", 110), (30, 245, "#ff8a1e", 60), (85, 243, WHITE, 90), (108, 243, WHITE, 120), (160, 245, "#ff8a1e", 80), (195, 245, "#ff8a1e", 90), (300, 275, "#e4ecff", 170), (326, 275, WHITE, 200), (352, 275, "#dfe8ff", 150), (468, 262, "#ff7a14", 150), (100, 340, "#c9c4bc", 26), (112, 385, "#c9c4bc", 34), (0, 345, "#e8f0ea", 70), (0, 465, WHITE, 60), (87, 467, WHITE, 60), (448, 448, "#e4f0f4", 160), (328, 470, "#ff7a1c", 90), (300, 445, "#ff8a2a", 60), (465, 435, "#ff6a10", 110), (390, 522, "#e8b88a", 90), (725, 582, "#e8c9a0", 90), (778, 575, "#ff8a1e", 140), (828, 572, "#ffa02a", 170), (870, 565, "#e8761e", 110), (722, 252, "#ffb04a", 130), (755, 258, "#ffb85a", 130), (775, 262, "#ffa23a", 90)]
    for x, y, color, power in balls:
        stage.lamp(up(x, y, d - 8), color, min(power, 130) * 0.2, 0.8)
    street_lights = [(20, 548, "#fff6cf"), (50, 555, WHITE), (78, 560, WHITE), (30, 572, "#e8ffff"), (110, 572, WHITE), (148, 572, "#dffcff"), (34, 620, "#e4ecf4"), (88, 620, "#d8ccb8"), (155, 620, "#c9f0ff"), (216, 640, "#bfeaff"), (240, 622, WHITE), (245, 638, "#fff2dc"), (216, 712, "#dfe4e4"), (300, 602, "#cffcff"), (325, 588, "#dffcff"), (350, 590, WHITE), (375, 590, "#dffcff"), (400, 602, "#cffcff"), (318, 632, "#bff4ff"), (345, 632, "#bff4ff"), (430, 652, "#ffd23a"), (455, 652, "#ffd84a"), (472, 635, "#cfeaff"), (478, 668, "#cfeaff"), (520, 652, "#ffe04a"), (552, 652, "#ffd23a"), (582, 652, "#ffd84a"), (505, 632, "#f4ffe0"), (608, 632, "#fff8d0"), (648, 652, "#ffd02a"), (700, 645, "#cff4ff"), (745, 650, "#ffe88a"), (800, 645, "#f0ff9a"), (835, 648, "#fff2b0"), (862, 668, "#fff8d8")]
    for x, y, color in street_lights:
        stage.lamp(up(x, y, 258), color, rng.uniform(16, 34), 0.55)

    shop = Part("shops")
    a, b = np.array(at(868, 985)), np.array(at(1200, 1075))
    heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    long = float(np.linalg.norm(b - a))
    with shop.at(tuple(a), (0, 0, heading)):
        shop.slab(0, long + 6, 0.0, 26, 4.6, 14.5, photo("concrete_wall_008", 6, brightness=0.95, tint="#8f8a88", tint_amount=0.7, stain=0.3), 0.05)
        shop.slab(0, long + 6, 0.8, 26, 0, 4.6, dark, 0.02)
        shop.slab(-0.2, long + 6, -0.6, 0.3, 3.5, 4.7, enamel("#121214", 0.3, 0.3), 0.04)
        for x in np.arange(0.8, long + 4, 0.8):
            shop.box((0.06, 0.1, 9), (x, -0.05, 9.5), enamel("#6c6866", 0.5), 0.01)
        for k, x in enumerate(np.arange(0.9, long + 4, 2.3)):
            shop.box((2.0, 0.1, 2.8), (x + 0.6, 0.72, 1.7), light(["#5fd8ff", "#7fe4ff", "#ffe2b0", "#ffd9a0", "#fff0d0", "#ffcf90"][k % 6], [2.6, 2.2, 1.2, 0.8, 1.6, 1.0][k % 6]), 0.02)
            shop.box((0.1, 0.2, 3.4), (x - 0.5, 0.65, 1.7), dark, 0.01)
        with shop.at((2.6, -0.65, 4.1), (90, 0, 0)):
            text(shop, "SALON", 1.25, light("#ff2a14", 7.0), 0.05)
        with shop.at((long * 0.66, -0.65, 4.1), (90, 0, 0)):
            text(shop, "HC CAFE", 0.95, light("#eef2ff", 5.0), 0.05)
    shop.object()
    c = a + (b - a) * 0.2
    stage.glow(tuple(c + (0, -2.5, 2.2)), "#66d8ff", 420, 1.0)
    board = Part("white sign")
    panel(866, 590, 988, 668, 170, light("#f1fff8", 3.2), 0.5, board)
    panel(860, 584, 994, 674, 170.6, dark, 0.8, board)
    panel(1072, 612, 1130, 690, 160, light("#ff4a14", 2.4), 0.5, board)
    board.object()

    for x, y in ((652, 905), (690, 915), (720, 902), (905, 1005), (930, 1012), (850, 1015), (880, 1020), (1000, 1035), (1040, 1050), (640, 940), (300, 900), (225, 865)):
        site.person(["#1c1f26", "#3a3f4c", "#5a2f2a", "#c9c2b2"][rng.integers(4)]).object(at(x, y), rng.uniform(0, 360))
    for x, y in ((40, 965), (66, 975), (95, 990)):
        site.cone().object(tuple(low(x, y)), 0)
    clutter = Part("site clutter")
    for _ in range(46):
        x, y = rng.uniform(640, 880), rng.uniform(880, 935)
        size = rng.uniform((0.4, 0.4, 0.3), (2.2, 1.2, 1.6))
        clutter.box(tuple(size), tuple(np.array(at(x, y)) + (0, 0, size[2] / 2)), enamel(["#2a2c30", "#5a5c60", "#1f3f7a", "#8a8c8e", "#7a3a24"][rng.integers(5)], 0.4, 0.5), 0.05, (0, 0, rng.uniform(0, 180)))
    clutter.object()
    for x, y, color, watts, high in ((820, 1350, "#eef0f6", 2300, 12), (980, 1200, "#efeaff", 1600, 11), (420, 1420, "#eef0f6", 1100, 11), (200, 1600, "#eef0f6", 600, 9), (700, 1200, "#ffe2c0", 1500, 12), (120, 950, "#ff8a5a", 900, 8), (500, 850, "#ffd9a0", 1800, 12), (470, 1010, "#ffeeda", 900, 7), (330, 960, "#ffeeda", 900, 7), (170, 1130, "#ff5a26", 420, 2.2), (300, 1230, "#ff5a26", 330, 2.0), (90, 1070, "#ff5a26", 420, 2.2), (240, 1180, "#ff6a30", 380, 2.2)):
        stage.glow(tuple(np.array(low(x, y) if x < 450 else at(x, y)) + (0, 0, high)), color, watts, 1.2)
    stage.glow((-6, 24, 15), "#e9ecf4", 5200, 3.0)
    stage.finish = Finish(exposure=0.35, warmth=0.0, contrast=1.3, saturation=1.35, bloom=0.09, bloom_level=1.2, vignette=0.2, clarity=0.3, sharpen=0.45)
