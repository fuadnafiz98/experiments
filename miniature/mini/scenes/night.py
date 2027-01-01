"""Two trams wait at night above a queue of cars, with the city melting into light.

The layout is traced from a reference picture in 1080 x 1920 pixels, like the tram scene.
"""

import math

import bpy
import numpy as np

from .. import rolling
from ..geometry import Part, Path, place
from ..kit import people, site, street, vehicles
from ..materials import clear_pane, enamel, light, photo, wet_road
from ..stage import Finish, Lens

RED, AMBER, WHITE, CYAN = "#ff2408", "#ff9a2a", "#fff3dc", "#9fe6ff"


def sink(y):
    """Return the height of the lower road, which dives beside the wall."""
    return np.interp(y, (40, 69, 100, 123, 144, 243, 370, 600), (-1.2, -1.4, -2.0, -3.0, -4.0, -6.1, -8.6, -9.0))


def rise(y):
    """Return the height of the upper road, which climbs towards the station."""
    return 0.055 * np.clip(np.asarray(y, float) - 150, 0, 70)


def build(stage):
    """Build the street."""
    drop = math.radians(2.6)
    lens = Lens(eye=(0, 0, 8.35), target=(0, math.cos(drop) * 100, 8.35 - math.sin(drop) * 100), focus=(0, 150, 0), field=20)
    stage.lens = lens
    rng = np.random.default_rng(8)

    def depth_of(point):
        return float((np.asarray(point) - lens.eye) @ lens.basis()[2])

    def at(x, y, z=0.0):
        high = 0.0
        for _ in range(16):
            q = lens.ground(x, y, z + high)
            high = 0.5 * high + 0.5 * float(rise(q[1]))
        return (q[0], q[1], z + high)

    def low(x, y, lift=0.0):
        z = 0.0
        for _ in range(24):
            q = lens.ground(x, y, z + lift)
            z = z * 0.5 + 0.5 * float(sink(np.clip(q[1], 0, 600)))
        return np.array([q[0], q[1], z + lift])

    def up(x, y, depth):
        return tuple(lens.at_depth(x, y, depth))

    lens.solve([(at(545, 1000), 0), (up(500, 860, 150), 0), (low(305, 1680), 76), (up(600, 600, 330), -44), (up(600, 300, 330), -58)])
    lens.ring = 0.3
    stage.sky("#8d8a8c", "#a3968c", 0.42, seen=0.05)

    tar = wet_road("asphalt_02", 7.0, 0.42, "#a9aab0", 5.0)
    damp = wet_road("asphalt_02", 7.0, 0.1, "#77777c", 6.0, 0.3)
    grey = photo("concrete_floor_worn_001", 5, brightness=1.5, tint="#a29c98", tint_amount=0.6, stain=0.45, bump=0.3, wet=0.25)
    stone = photo("rough_block_wall", 3.4, brightness=1.7, tint="#a58468", tint_amount=0.5, stain=0.55, bump=1.2)
    steel = enamel("#8d8a88", 0.35, 0.4, metal=0.5)
    dark = enamel("#17171a", 0.35, 0.4)
    white = photo("concrete_floor_02", 3, tint="#dcd8d0", tint_amount=0.9, brightness=1.7, stain=0.5, bump=0.1)

    level = Part("tram level")
    traced = ((60, 812, 935), (100, 836, 962), (200, 900, 1036), (300, 960, 1104), (400, 1028, 1180), (464, 1082, 1222), (560, 1165, 1290), (800, 1370, 1480), (1080, 1590, 1730), (1400, 1840, 2000))
    foot = [low(x, y) for x, _, y in traced]
    crown = np.array([lens.at_depth(x, y, depth_of(q)) for (x, y, _), q in zip(traced, foot)])
    crown[:, 2] = np.maximum(crown[:, 2], 0.0)
    foot = np.array(foot) - (0, 0, 0.1)
    top = crown + (0.3, 0.6, 0)
    edge = Path([tuple(q[:2]) for q in top[::-1]], smooth=False).points
    v, f = [], []
    for y in np.r_[np.arange(20, 150, 6), np.arange(150, 226, 5), 300, 600]:
        x = float(np.interp(y, edge[:, 1], edge[:, 0]))
        v += [(x, y, float(rise(y))), (300, y, float(rise(y)))]
    for i in range(len(v) // 2 - 1):
        f.append([2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2])
    level.raw(np.array(v), f, tar)
    level.object()
    road = Part("low road")
    v, f = [], []
    for y in (20, 40, 55, 69, 85, 100, 112, 123, 134, 144, 170, 200, 243, 300, 370, 600):
        z = float(sink(y)) - 0.02
        v += [(-220, y, z), (220, y, z)]
    for i in range(len(v) // 2 - 1):
        f.append([2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2])
    road.raw(np.array(v), f, damp)
    road.object()

    wall = Part("wall")
    for i in range(len(foot) - 1):
        for k in range(8):
            a0, a1 = k / 8, (k + 1) / 8
            f0, f1 = foot[i] * (1 - a0) + foot[i + 1] * a0, foot[i] * (1 - a1) + foot[i + 1] * a1
            c0, c1 = crown[i] * (1 - a0) + crown[i + 1] * a0, crown[i] * (1 - a1) + crown[i + 1] * a1
            wall.raw([f0, f1, c1, c0], [[0, 1, 2, 3], [3, 2, 1, 0]], stone if i < 5 else grey)
    wall.sweep(crown, [(-0.18, -0.35), (-0.18, 0.12), (0.5, 0.12), (0.5, -0.35)], grey)
    wall.object()
    barrier = Path([tuple(at(x, y)) for x, y in ((150, 851), (200, 884), (280, 926), (400, 1002), (500, 1083), (600, 1160), (700, 1240), (900, 1415), (1080, 1580), (1300, 1780))])
    rail = Part("railing")
    chalk = enamel("#e9e2d8", 0.3, 0.2)
    for d in np.arange(0, barrier.length, 0.32):
        q, heading = barrier.pose(d)
        rail.box((0.035, 0.035, 1.0), (q[0], q[1], q[2] + 0.62), chalk, 0.0, (0, 0, heading))
    for d in np.arange(0, barrier.length, 2.4):
        q, heading = barrier.pose(d)
        rail.box((0.09, 0.09, 1.2), (q[0], q[1], q[2] + 0.6), chalk, 0.01, (0, 0, heading))
    rail.sweep(barrier.points + (0, 0, 1.18), [(-0.06, 0), (-0.06, 0.1), (0.06, 0.1), (0.06, 0)], chalk)
    rail.sweep(barrier.points + (0, 0, 0.12), [(-0.03, 0), (-0.03, 0.05), (0.03, 0.05), (0.03, 0)], chalk)
    rail.sweep(barrier.points, [(-0.2, 0), (-0.2, 0.16), (0.2, 0.16), (0.2, 0)], grey)
    rail.object()

    kerb = Path([tuple(low(x, y)[:2]) for x, y in ((-20, 925), (24, 950), (100, 1002), (200, 1066), (300, 1134), (400, 1202), (430, 1226))])
    q = np.array([[a, b, float(sink(b))] for a, b in kerb.points[:, :2]])
    rail = Part("kerb")
    rail.sweep(q, [(-0.45, 0), (-0.45, 0.5), (0.45, 0.5), (0.45, 0)], grey)
    rail.sweep(q + (0, 0, 0.5), [(-0.12, 0), (-0.12, 0.35), (0.12, 0.35), (0.12, 0)], enamel("#a5301c", 0.3, 0.3))
    rail.object()

    line = Path([tuple(low(x, y)[:2]) for x, y in ((28, 1000), (70, 1026), (110, 1050), (150, 1092), (178, 1130), (200, 1180), (226, 1222), (262, 1262), (300, 1296), (345, 1340), (385, 1382), (430, 1424), (485, 1476), (545, 1536), (620, 1622), (695, 1700), (780, 1790), (880, 1890), (1000, 2010))])
    for s in np.arange(0, line.length, 3.0):
        a = line.point(s)
        z = float(sink(a[1]))
        post = Part("post")
        post.cylinder(0.05, 0.75, (0, 0, 0.38), enamel("#c9d23a", 0.4, 0.3), segments=12)
        post.cylinder(0.14, 0.05, (0, 0, 0.03), dark, segments=16)
        post.cylinder(0.085, 0.4, (0, 0, 0.6), light("#cdd46a" if rng.random() < 0.7 else "#e6ead0", 0.9), segments=12)
        post.object((a[0], a[1], z))
        stage.lamp((a[0], a[1], z + 0.62), "#b3b85a" if a[1] < 110 else "#d8e04a", (0.55 if a[1] < 80 else 0.25) + 0.16 * rng.random(), 0.36)

    marks = Part("markings")
    for a, b in (((400, 1690), (480, 1800)), ((250, 1420), (300, 1500)), ((520, 1850), (600, 1960)), ((60, 1560), (75, 1680)), ((40, 1800), (55, 1960))):
        p0, p1 = low(*a, 0.03), low(*b, 0.03)
        marks.beam(p0, p1, 0.16, white, 0.02)
    marks.object()

    paints = ["#d9dbdc", "#2a2c31", "#c9c4ba", "#8a8f95", "#e9e9e6", "#43464c", "#a7abb0"]

    def follow(obj, here, speed, where, heading, extra=(0.0, 0.0, 0.0)):
        """Drive along the nearest road line, away from the lens, keeping to the same lane."""
        road, height = (line, sink) if where is low else (barrier, rise)
        start = float(road.distance[int(np.argmin(np.linalg.norm(road.points[:, :2] - here[:2], axis=1)))])
        first, way = road.pose(start, 8.0)
        lane = here[:2] - first[:2]
        above = here[2] - float(height(here[1]))

        def motion(t):
            spot, turn = road.pose(start - speed * t, 8.0)
            a = math.radians(turn - way)
            x = spot[0] + lane[0] * math.cos(a) - lane[1] * math.sin(a)
            y = spot[1] + lane[0] * math.sin(a) + lane[1] * math.cos(a)
            return (x + extra[0], y + extra[1], float(height(y)) + above + extra[2]), heading + turn - way

        stage.move(obj, motion)

    def drive(x, y, heading, back=True, color=None, tall=False, where=low, power=26, blink=False, taxi=False, speed=0.0):
        body = vehicles.car(color or paints[rng.integers(7)], (WHITE, 5.0), (RED, 3.0 if back else 0.2), tall, taxi)
        obj = place(body.mesh(), tuple(where(x, y)), heading)
        for side in (-1, 1):
            if back:
                stage.lamp((-2.24, side * 0.6, 0.84), "#ff4a14" if y > 1240 else RED, power, 0.3, obj)
                stage.lamp((-2.24, side * 0.5, 0.82), "#ffc02a" if blink else "#ff3a10", power * (0.9 if blink else 0.6), 0.17, obj, (x % 97) / 97 if blink else None)
            else:
                stage.lamp((2.24, side * 0.58, 0.68), "#f1ecff", power * 2.2, 0.24, obj)
        if back:
            here = np.array(obj.location)
            if power > 15:
                shine = stage.glow(tuple(here + (0.0, -3.0, 0.7)), "#ff2a0a", 26 if where is low else 70, 0.5)
                if speed:
                    follow(shine, here, speed, where, 0.0, (0.0, -3.0, 0.7))
        if speed:
            follow(obj, np.array(obj.location), speed, where, heading)
        return obj

    ahead = 97
    for x, y, tall, blink in ((8, 1016, False, False), (45, 1034, True, True), (66, 1078, False, True), (4, 1072, True, False), (20, 1130, False, False), (122, 1146, False, True), (120, 1206, True, True), (10, 1200, True, False), (64, 1318, False, False), (230, 1334, False, False)):
        drive(x, y, ahead + rng.uniform(-3, 3), tall=tall, blink=blink, color="#e6e4de" if y > 1140 else None, speed=4.5)
    ahead_car = drive(405, 1515, 100, color="#ececea", power=22, speed=4.5)
    drive(306, 1690, 95, color="#e4e6e8", tall=True, power=30, speed=4.5)
    drive(812, 2010, 100, color="#e9e9e6", power=30, speed=4.5)
    drive(560, 2420, 98, color="#b9bcc0", power=30, speed=6.0)
    drive(980, 2900, 100, color="#7d2018", tall=True, power=30, speed=4.5)
    stage.lamp((-2.1, 0.86, 0.95), "#ff8a1e", 24, 0.3, ahead_car, 0.1)
    for x, y, blink, taxi, tall, tone in ((268, 932, False, False, True, "#7d2018"), (300, 956, True, False, True, "#7d2018"), (340, 984, False, False, False, "#8d8f90"), (380, 1012, True, True, False, "#2a2c31"), (425, 1044, False, False, False, "#d9d9d6"), (478, 1084, True, True, False, "#5a2018"), (545, 1138, True, False, False, "#efefec")):
        near = int(np.argmin(np.linalg.norm(barrier.points[:, :2] - at(x, y)[:2], axis=1)))
        drive(x, y, barrier.pose(barrier.distance[near], 6.0)[1] + 180, where=at, power=15, blink=blink, taxi=taxi, tall=tall, color=tone, speed=1.6)
    for x, y, back in ((885, 1150, False), (1035, 1155, False), (940, 1196, False), (1066, 1216, False), (1050, 1120, True)):
        drive(x, y, -70 if not back else 100, back, where=at, power=20, speed=1.8 if back else -1.8)

    def tram(name, light_inside):
        made = rolling.train(name, interior={"light": light_inside, "people": 8}, finish={"rain": 0.5, "sign": 24.0, "tint": "#d3dad8", "dirt": 0.3}, lamp_power=4.0)
        parts = [(offset, turned, place(m, (0, 0, 0))) for offset, turned, body, extra in made for m in (body, extra) if m is not None]
        stage.trains = getattr(stage, "trains", []) + [q for _, _, q in parts]
        return parts

    left_tram, right_tram = tram("hiroden_5200", 13.0), tram("hiroden_5100", 13.0)
    route = []
    for front, rear, car in (((418, 985), (215, 199), left_tram), ((578, 1003), (405, 189), right_tram)):
        a = np.array(at(*front))
        b = np.array(up(rear[0], 900, rear[1])) * (1, 1, 0)
        way = (a - b) / np.linalg.norm(a - b)
        track = Path([tuple((b - way * 60)[:2]), tuple((a + way * 120)[:2])], smooth=False)
        route.append(track)
        start = 60 + float(np.linalg.norm(a - b))
        speed = 2.5 if car is right_tram else 1.1
        for offset, turned, obj in car:

            def motion(t, offset=offset, turned=turned, track=track, start=start, speed=speed):
                spot, heading = track.pose(start + speed * t + offset, 8.0)
                return (spot[0], spot[1], float(rise(spot[1])) + 0.02), (0, -3.15 if turned else 3.15, heading + (180 if turned else 0))

            stage.move(obj, motion)
        rails = Part("rails")
        for side in (-0.72, 0.72):
            climb = track.offset(side).points
            climb = np.c_[climb[:, :2], rise(climb[:, 1])]
            rails.sweep(climb, [(-0.05, 0.0), (-0.05, 0.02), (0.05, 0.02), (0.05, 0.0)], enamel("#b9b4ac", 0.15, 0.2, metal=1.0))
        rails.object()
        site.wires([tuple(track.point(s) + (0, 0, 6.0 + float(rise(track.point(s)[1])))) for s in np.arange(0, track.length, 20)], 0.1, 0.018).object()
    cards = Part("city lights for reflections")
    for x, y, z, w, h, color, power in ((-9, 150, 9, 0.5, 4.0, "#ffffff", 26), (-4, 132, 11, 5.0, 0.5, "#ffd9a0", 22), (5, 138, 8, 0.4, 3.0, "#8fe6ff", 24), (12, 146, 7, 3.0, 0.5, "#ffb060", 20), (18, 152, 10, 0.5, 4.0, "#ffffff", 24), (0, 126, 15, 9.0, 0.6, "#fff0dc", 20)):
        cards.box((w, 0.05, h), (x, y, z), light(color, power), 0.0)
    for y in np.arange(160, 215, 5.5):
        cards.box((0.05, 2.6, 0.45), (-46 + (y - 160) * -0.35, y, 7.5 + 0.04 * (y - 160)), light("#ffe9cf" if int(y) % 2 else "#dff4ff", 30), 0.0)
        cards.box((0.05, 0.4, 3.0), (-46 + (y - 160) * -0.35, y + 2, 4.5), light("#ffb070", 16), 0.0)
    cards = cards.object()
    cards.visible_camera = False
    q = np.array(at(578, 1012))
    stage.glow(tuple(q + (0.5, -2.5, 1.6)), "#ff5a14", 60, 0.5)
    stage.glow(tuple(np.array(at(415, 1000)) + (0, -2.0, 2.2)), "#8fe8ff", 40, 0.5)
    amber = Part("amber boards")
    for x, y in ((548, 985), (605, 985), (715, 1035), (750, 1060)):
        c = np.array(at(x, y))
        amber.box((1.1, 0.08, 0.7), tuple(c + (0, 0, 2.6)), light("#ff6a14", 13.0), 0.02)
    amber = amber.object()
    amber.visible_camera = False

    hoarding = Part("site hoarding")
    fence = Path([tuple(at(x, y)[:2]) for x, y in ((632, 975), (700, 1020), (780, 1078), (860, 1140), (960, 1215), (1100, 1330))])
    board = photo("concrete_wall_008", 3, brightness=1.5, tint="#c9b9a4", tint_amount=0.6, stain=0.4, wet=0.3)
    hoarding.sweep(fence.points, [(-0.08, 0), (-0.08, 1.35), (0.08, 1.35), (0.08, 0)], board)
    hoarding.sweep(fence.points + (0, 0, 1.35), [(-0.12, 0), (-0.12, 0.12), (0.12, 0.12), (0.12, 0)], chalk)
    for d in np.arange(0, fence.length, 2.0):
        c, heading = fence.pose(d)
        hoarding.box((0.12, 0.26, 1.4), (c[0], c[1], 0.7), steel, 0.02, (0, 0, heading))
    hoarding.object()
    for x, y, watts in ((690, 1050, 190), (745, 1090, 260), (560, 1060, 90)):
        stage.glow(tuple(np.array(at(x, y)) + (-0.6, -1.4, 1.3)), "#ff7a1e", watts, 0.4)
    spot = at(752, 965)
    place(vehicles.excavator(78, -32, -30, "#f08a12")[0].mesh(), spot, 75, 0.62)
    digs = []
    for k in range(120):
        a = 2 * math.pi * k / 120
        digs.append(vehicles.excavator(66 + 14 * math.sin(a), -46 + 20 * math.sin(a - 0.9), -45 + 35 * math.sin(a - 1.6), "#f08a12")[1].mesh())
    stage.act(lambda t: (spot, 75 + 38 * math.sin(2 * math.pi * t / 7 + 0.6)), digs, lambda t: t / 5, 0.62)
    stage.glow((spot[0] - 3, spot[1] - 6, 6), "#ffd9a0", 700, 0.6)

    poles = Part("poles")
    for x, y, high, wide, mat in ((365, 985, 11, 0.55, enamel("#a55a4a", 0.4, 0.4)), (625, 992, 13, 0.5, enamel("#9c8a86", 0.4, 0.4)), (800, 1290, 7.2, 0.42, enamel("#a9a8ab", 0.4, 0.4)), (150, 850, 9.5, 0.4, steel), (75, 880, 8, 0.4, dark), (200, 845, 10, 0.3, steel), (505, 850, 10, 0.3, steel), (330, 835, 10, 0.35, enamel("#a55a4a", 0.4, 0.4)), (880, 900, 9, 0.3, steel)):
        c = np.array(at(x, y))
        poles.cylinder(wide / 2, high, tuple(c + (0, 0, high / 2)), mat, segments=16)
        poles.cylinder(wide / 2 + 0.05, 0.25, tuple(c + (0, 0, high)), mat, segments=16)
    poles.object()
    for x, y, d, color, power, size in ((180, 768, 150, "#ffa010", 16, 0.32), (180, 771, 150, "#ff2a10", 14, 0.46), (8, 810, 150, "#22e6ff", 70, 0.34), (38, 938, 128, "#ff3a14", 26, 0.2), (65, 958, 128, "#ff5a1c", 26, 0.2), (660, 893, 158, "#5ff0d8", 40, 0.25), (292, 856, 150, "#bff4ff", 45, 0.2), (500, 888, 152, "#ffc84a", 40, 0.18), (495, 1102, 118, "#ff9a20", 50, 0.24), (530, 1120, 116, "#ffa62a", 50, 0.28)):
        stage.lamp(up(x, y, d), color, power, size)

    deckd = 235
    hall = Part("station bridge")

    def panel(x0, y0, x1, y1, d, material, thick=1.0, part=hall):
        a, b = np.array(up(x0, y1, d)), np.array(up(x1, y0, d))
        part.slab(a[0], b[0], d, d + thick, a[2], b[2], material, 0.05)

    panel(240, 700, 900, 728, deckd - 2, enamel("#7d7a78", 0.5, 0.4), 14)
    panel(300, 728, 885, 806, deckd + 3, light("#ffcf78", 1.35))
    for x in np.arange(300, 900, 47):
        panel(x, 726, x + 5, 812, deckd + 1, dark, 0.4)
    for x in (350, 484, 628, 776):
        panel(x, 726, x + 14, 812, deckd + 0.5, enamel("#5a5553", 0.5), 0.4)
    panel(300, 784, 500, 812, deckd + 0.4, enamel("#4a4038", 0.5), 0.4)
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
    panel(255, -60, 1100, 125, d + 14, light("#3a3231", 0.75), 2, far)
    panel(-60, 292, 285, 640, d, light("#d8d0c2", 0.6), 30, far)
    panel(-60, 286, 290, 338, d - 1, enamel("#8f8c88", 0.4, 0.3), 2, far)
    panel(-60, 415, 280, 470, d - 1, light("#e8c070", 0.75), 0.5, far)
    for x in np.arange(-40, 285, 46):
        panel(x, 338, x + 7, 640, d - 2, enamel("#6e6963", 0.5), 0.5, far)
    for y in (372, 474, 520, 566):
        panel(-60, y, 282, y + 11, d - 2, enamel("#59544f", 0.5), 0.5, far)
    panel(285, 120, 498, 640, d + 10, light("#3a3030", 0.75), 30, far)
    panel(262, 196, 495, 250, d - 4, light("#ffc04a", 1.5), 1, far)
    panel(330, 122, 465, 185, d - 4, light("#8e99b0", 0.35), 1, far)
    panel(330, 303, 470, 338, d - 4, light("#8a2a1c", 0.6), 1, far)
    panel(332, 346, 458, 402, d - 4, light("#a9d8d4", 0.7), 1, far)
    panel(285, 418, 485, 478, d - 4, light("#ff7a1c", 1.3), 1, far)
    panel(315, 505, 450, 570, d - 4, light("#c98a4a", 0.5), 1, far)
    panel(498, 152, 708, 298, d - 6, light("#cfdcc0", 0.9), 8, far)
    panel(500, 298, 706, 640, d - 6, light("#e4ddd4", 0.95), 8, far)
    for x in np.arange(500, 710, 26):
        panel(x, 298, x + 4, 640, d - 7, enamel("#5e5a58", 0.5), 0.5, far)
    for y in np.arange(320, 640, 44):
        panel(500, y, 706, y + 6, d - 7, enamel("#4a4644", 0.5), 0.5, far)
    panel(708, 120, 895, 640, d + 4, light("#5a463a", 0.5), 30, far)
    for x in (722, 762, 800, 838, 872):
        for k, (y0, y1, s) in enumerate(((320, 420, 0.25), (420, 510, 0.5), (510, 595, 1.1))):
            panel(x, y0, x + 13, y1, d - 1, light("#e8903a", s * 0.55), 0.5, far)
    panel(712, 140, 915, 178, d - 4, light("#c9702a", 0.8), 1, far)
    panel(712, 212, 915, 258, d - 4, light("#ffab3a", 1.35), 1, far)
    panel(706, 76, 925, 120, d - 5, light("#1a7cff", 1.7), 1, far)
    panel(706, -30, 925, 74, d - 5, light("#dfeaf2", 1.2), 1, far)
    panel(905, 20, 1030, 70, d - 5, light("#dfeef6", 1.2), 1, far)
    panel(-60, -60, 260, 292, d + 12, light("#352c2d", 0.75), 30, far)
    for x0, x1, y0, y1, color, s in ((292, 420, 575, 612, "#cffcff", 3.2), (300, 372, 622, 645, "#9fe8ff", 2.0), (500, 620, 620, 664, "#fff08a", 3.0), (690, 765, 620, 655, "#e4f59a", 2.2), (790, 870, 618, 684, "#fff4b8", 3.0), (400, 480, 622, 684, "#e8a93a", 1.4), (640, 690, 630, 668, "#ffcf4a", 1.8), (0, 100, 560, 590, "#f4fff4", 2.2), (500, 860, 672, 694, "#bfe6e8", 1.2), (0, 60, 610, 690, "#ffc46a", 1.4), (90, 240, 620, 690, "#a8886a", 0.5)):
        panel(x0, y0, x1, y1, 262, light(color, s), 0.8, far)
    panel(-60, 600, 900, 705, 266, enamel("#3a332e", 0.5, 0.3), 3, far)
    far.object()

    balls = [(45, 58, WHITE, 300), (28, 52, CYAN, 160), (95, 55, "#c9d4d8", 60), (60, 150, "#ff8a1e", 110), (0, 245, "#ff8a1e", 110), (30, 245, "#ff8a1e", 60), (85, 243, WHITE, 90), (108, 243, WHITE, 120), (160, 245, "#ff8a1e", 80), (195, 245, "#ff8a1e", 90), (300, 275, "#e4ecff", 170), (326, 275, WHITE, 200), (352, 275, "#dfe8ff", 150), (468, 262, "#ff7a14", 150), (100, 340, "#c9c4bc", 26), (112, 385, "#c9c4bc", 34), (0, 345, "#e8f0ea", 70), (0, 465, WHITE, 60), (87, 467, WHITE, 60), (448, 448, "#e4f0f4", 160), (328, 470, "#ff7a1c", 90), (300, 445, "#ff8a2a", 60), (465, 435, "#ff6a10", 110), (390, 522, "#e8b88a", 90), (725, 582, "#e8c9a0", 90), (778, 575, "#ff8a1e", 140), (828, 572, "#ffa02a", 170), (870, 565, "#e8761e", 110), (722, 252, "#ffb04a", 130), (755, 258, "#ffb85a", 130), (775, 262, "#ffa23a", 90)]
    for x, y, color, power in balls:
        stage.lamp(up(x, y, d - 8), color, min(power, 130) * 0.04, 1.6)
    for x, y, deep, color, power, speed in ((330, 668, 236, "#fff1d2", 22, 9), (520, 668, 236, "#fff1d2", 22, 9), (760, 668, 236, "#fff1d2", 22, 9), (420, 682, 233, RED, 18, -8), (610, 682, 233, RED, 18, -8), (850, 682, 233, "#ff6a2a", 18, -8), (250, 632, 300, "#ffd9a0", 26, 6), (640, 632, 300, "#e4f0ff", 26, 6)):
        home = np.array(up(x, y, deep))
        far_car = bpy.data.objects.new("far car", None)
        stage.scene.collection.objects.link(far_car)
        stage.move(far_car, lambda t, home=home, speed=speed: (tuple(home + (speed * t, 0, 0)), 0.0))
        stage.lamp((0, 0, 0), color, power, 0.5, far_car)
    for x, y, color, late in ((498, 150, "#ff3010", 0.1), (706, 74, "#ff3010", 0.6), (285, 122, "#ff3010", 0.35)):
        stage.lamp(up(x, y, d - 8), color, 5, 1.2, None, late)
    street_lights = [(20, 548, "#fff6cf"), (50, 555, WHITE), (78, 560, WHITE), (30, 572, "#e8ffff"), (110, 572, WHITE), (148, 572, "#dffcff"), (34, 620, "#e4ecf4"), (88, 620, "#d8ccb8"), (240, 622, WHITE), (245, 638, "#fff2dc"), (216, 712, "#dfe4e4"), (300, 602, "#cffcff"), (325, 588, "#dffcff"), (350, 590, WHITE), (375, 590, "#dffcff"), (400, 602, "#cffcff"), (318, 632, "#bff4ff"), (345, 632, "#bff4ff"), (430, 652, "#ffd23a"), (455, 652, "#ffd84a"), (472, 635, "#cfeaff"), (478, 668, "#cfeaff"), (520, 652, "#ffe04a"), (552, 652, "#ffd23a"), (582, 652, "#ffd84a"), (505, 632, "#f4ffe0"), (608, 632, "#fff8d0"), (648, 652, "#ffd02a"), (700, 645, "#cff4ff"), (745, 650, "#ffe88a"), (800, 645, "#f0ff9a"), (835, 648, "#fff2b0"), (862, 668, "#fff8d8")]
    for x, y, color in street_lights:
        stage.lamp(up(x, y, 258), color, rng.uniform(2.0, 5.0), 1.1)

    shop, windows = Part("shops"), []
    a, b = np.array(at(868, 985)), np.array(at(1200, 1075))
    heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    long = float(np.linalg.norm(b - a))
    with shop.at(tuple(a), (0, 0, heading)):
        shop.slab(0, long + 6, 0.0, 26, 4.6, 48, photo("concrete_wall_008", 6, brightness=0.95, tint="#8f8a88", tint_amount=0.7, stain=0.3), 0.05)
        shop.slab(0, long + 6, 0.8, 26, 0, 4.6, dark, 0.02)
        shop.slab(-0.2, long + 6, -0.6, 0.3, 3.5, 4.7, enamel("#121214", 0.3, 0.3), 0.04)
        for x in np.arange(0.8, long + 4, 0.8):
            shop.box((0.06, 0.1, 41), (x, -0.05, 27), enamel("#6c6866", 0.5), 0.01)
        for z in (6.4, 10.6):
            shop.slab(-0.25, long + 6, -0.3, 0.1, z, z + 0.5, enamel("#a19c98", 0.4, 0.3), 0.03)
        for k, x in enumerate(np.arange(0.9, long + 4, 2.3)):
            shop.box((2.0, 0.02, 2.8), (x + 0.6, 0.5, 1.7), clear_pane(gloss=0.35), 0)
            shop.box((2.0, 0.06, 0.16), (x + 0.6, 0.62, 3.2), light(["#5fd8ff", "#ffe2b0", "#fff0d0"][k % 3], 6.0), 0.01)
            windows.append((x + 0.6, ("shelves", "cafe", "shelves", "laundry", "cafe", "screen")[k % 6], k))
            shop.box((0.1, 0.2, 3.4), (x - 0.5, 0.65, 1.7), dark, 0.01)
    shop.object()
    turn = math.radians(heading)
    for u, kind, k in windows:
        spot = a + np.array([math.cos(turn) * u - math.sin(turn) * 0.72, math.sin(turn) * u + math.cos(turn) * 0.72, 1.7])
        place(street.interior(2.0, 2.8, kind, k, 3.0), tuple(spot), heading)
    for u, w, h, words, back, ink, power in ((3.0, 4.6, 1.15, "SALON", "#1a0503", "#ff2a10", 9.0), (long * 0.72, 5.0, 1.05, "HC CAFE", "#0c0d12", "#f4f6ff", 7.0)):
        spot = a + np.array([math.cos(turn) * u + math.sin(turn) * 0.7, math.sin(turn) * u - math.cos(turn) * 0.7, 4.1])
        place(street.sign(w, h, words, back, ink, power), tuple(spot), heading)
    c = a + (b - a) * 0.2
    stage.glow(tuple(c + (0, -2.5, 2.2)), "#66d8ff", 420, 1.0, False)
    board = Part("white sign")
    panel(866, 590, 988, 668, 118, light("#f1fff8", 3.2), 0.5, board)
    panel(860, 584, 994, 674, 118.6, dark, 0.8, board)
    panel(1072, 612, 1130, 690, 100, light("#ff4a14", 2.4), 0.5, board)
    board.object()

    walkers = ((652, 905), (690, 915), (720, 902), (905, 1005), (930, 1012), (850, 1015), (880, 1020), (1000, 1035), (1040, 1050), (640, 940), (905, 1040), (965, 1050), (1010, 1075), (225, 865))
    for k, (x, y, u, v) in enumerate(((880, 1006, 1040, 1046), (1060, 1062, 900, 1020), (930, 1030, 1070, 1068), (1020, 1040, 860, 1000), (850, 1024, 960, 1056), (700, 920, 660, 960), (640, 930, 720, 915))):
        people.stroll(stage, at(x, y), at(u, v), (1.4, 1.2, 1.6, 1.3, 1.1, 1.2, 1.4)[k], k + 20)
    people.gather(stage, [at(x, y) for x, y in walkers], 60, height=lambda x, y: rise(y))
    for x, y in ((40, 965), (66, 975), (95, 990)):
        site.cone().object(tuple(low(x, y)), 0)
    clutter = Part("site clutter")
    for _ in range(46):
        x, y = rng.uniform(640, 880), rng.uniform(880, 935)
        size = rng.uniform((0.4, 0.4, 0.3), (2.2, 1.2, 1.6))
        clutter.box(tuple(size), tuple(np.array(at(x, y)) + (0, 0, size[2] / 2)), enamel(["#2a2c30", "#5a5c60", "#1f3f7a", "#8a8c8e", "#7a3a24"][rng.integers(5)], 0.4, 0.5), 0.05, (0, 0, rng.uniform(0, 180)))
    clutter.object()
    for x, y, color, watts, high in ((820, 1350, "#eef0f6", 2000, 12), (980, 1200, "#efeaff", 1400, 11), (620, 1400, "#eef0f6", 300, 10), (900, 1550, "#eef0f6", 1300, 10), (200, 1600, "#eef0f6", 420, 8), (760, 1260, "#f0f0f6", 5200, 11), (640, 1150, "#f0f0f6", 900, 9), (960, 1480, "#f0f0f6", 4200, 9), (120, 950, "#ff8a5a", 900, 8), (500, 850, "#f1e8e2", 700, 14), (470, 1010, "#eef0f6", 620, 8), (330, 960, "#eef0f6", 900, 8), (170, 1130, "#ff5a26", 420, 2.2), (300, 1230, "#ff5a26", 330, 2.0), (90, 1070, "#ff5a26", 420, 2.2), (240, 1180, "#ff6a30", 380, 2.2)):
        fill = 0.45 if high > 5 else 1.0
        stage.glow(tuple(np.array(low(x, y) if x < 450 else at(x, y)) + (0, 0, high)), color, watts * fill, 1.2, high < 5)
    for u, watts, color in ((0.3, 5200, "#ffd2b0"), (1.0, 4200, "#ffb890"), (1.8, 2600, "#ff8a50"), (2.6, 1700, "#ff6a34"), (3.5, 1200, "#ff6a34"), (4.4, 1000, "#ffc8a0")):
        k = int(u)
        c, b = crown[k] * (1 - u + k) + crown[k + 1] * (u - k), foot[k] * (1 - u + k) + foot[k + 1] * (u - k)
        stage.glow(tuple((c + b) / 2 + (-9.5, -8.0, 1.5)), color, watts, 1.0, False)
    stage.glow((-6, 24, 15), "#e9ecf4", 700, 3.0, False)
    for x, y, watts in ((560, 1420, 700), (760, 1620, 700), (980, 1830, 600)):
        stage.glow(tuple(low(x, y, 3.2) + (-2.5, -3.0, 0)), "#efeceb", watts * 0.4, 1.2, False)
    for x, y, watts in ((600, 470, 6000), (120, 420, 9000)):
        stage.glow(up(x, y, 150), "#efe6dc", watts, 6.0, False)
    wall_way = np.array([math.sin(turn), -math.cos(turn), 0])
    for u, high, watts in ((4, 10, 760), (14, 10, 760), (4, 24, 700), (14, 24, 700), (8, 40, 700)):
        stage.glow(tuple(a + np.array([math.cos(turn), math.sin(turn), 0]) * u + wall_way * 9 + (0, 0, high)), "#e6e6ec", watts * 0.85, 3.0, False)
    stage.finish = Finish(exposure=0.35, warmth=-0.02, contrast=1.42, saturation=1.22, roll=0.9, bloom=0.12, bloom_level=1.2, vignette=0.2, clarity=0.3, sharpen=0.45)
