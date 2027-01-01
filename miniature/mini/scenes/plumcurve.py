"""The ivory railcar rounds a curve past plum trees in flower, with Mount Fuji behind."""

import numpy as np

from ..geometry import Part, Path, noise2, place, terrain
from ..kit import blossom, fuji, journey, leaves, nature, rail, site
from ..materials import foliage, matte, photo
from ..stage import Finish, Lens

LINE = Path([(5.2, 6, 0.8), (3.0, 16, 0.8), (0.0, 28, 0.8), (-4.6, 42, 0.8), (-11.5, 57, 0.8), (-21, 73, 0.8), (-34, 90, 0.8), (-52, 108, 0.8)][::-1])
nose = journey.slow(LINE.length - 34.0, 2.3)


def view(stage):
    """Fill everything beyond the track: sky, sun, Mount Fuji, clouds and the wooded valley. Return the trees."""
    stage.lens = Lens(eye=(0, 0, 2.7), target=(0, 100, 6.6), focus=(-0.6, 31, 2.8), field=28.0, aperture=0.018)
    stage.sky("#2868cc", "#a8ccf0", 1.05, "#e4eefa", 0.2, 1.5, drift=0.028, stretch=2.6)
    stage.sun(222, 38, 4.8, "#ffecd0", 0.55)
    stage.finish = Finish(exposure=0.16, contrast=1.18, saturation=1.2, vignette=0.22, clarity=0.22, sharpen=0.35, bloom=0.05, grain=0.005, roll=0.35)
    stage.air = {"color": "#86a9d4", "strength": 0.6, "start": 250.0, "reach": 24000.0}

    peak = (520, 14600)
    fuji.mountain(stage, peak, 48, 2050, 460)
    fuji.snow_banner(stage, fuji.summit(peak, 200), 1200, 520)
    fuji.cloud_belt(stage, (120, 6500, 690), 3600, 420, seed=21, cover=0.9, strength=0.85, shade=(0.45, 0.55, 0.72), dense=0.85, speed=28.0)

    towns = matte(("#22361f", "#35492a", "#54603a"), 60.0)

    def valley(x, y):
        return -6 + 0.006 * y + 22 * np.clip(noise2(x / 400 + 9, y / 400 + 9, 8), -0.3, 1)

    terrain("valley", -900, 900, 132, 2600, 12, valley, towns)
    trees = [nature.tree(k, 9, 7, ("#24401f", "#48682c", "#8a8f42"), 8000, 0.22) for k in range(3)] + [nature.conifer(k, 12, 4.6, leaves=7000, leaf=0.26) for k in range(3)]
    for obj in nature.scatter(trees, nature.spread(-90, 110, 120, 560, 1500, 5), (0.55, 0.95), 5, 5.0):
        stage.sway(obj, 0.8)
    nature.scatter(trees, nature.spread(-420, 460, 560, 2500, 5200, 15, valley, lambda x, y: np.clip(0.55 + noise2(x / 160, y / 160, 4), 0.08, 1)), (0.7, 1.3), 15, 0.4)
    return trees


def build(stage):
    """Fill the stage."""
    stage.breeze = 0.6
    stage.whole = True
    trees = view(stage)
    line = LINE

    def lay(x, y):
        middle = np.interp(y, line.points[::-1, 1], line.points[::-1, 0])
        away = np.abs(x - middle)
        fall = np.clip((away - 2.4) / 3.0, 0, 1)
        return 0.42 - 0.75 * fall * fall * (3 - 2 * fall) + 0.16 * noise2(x / 5 + 40, y / 5 + 40, 6) * np.clip(away - 2.3, 0, 1) + np.where(x < middle, 0.12, -0.02) * np.clip(away - 5, 0, 14)

    soil = photo("withered_grass", 2.6, tint="#5c6a30", tint_amount=0.65, brightness=0.85, rough=0.95)
    terrain("ground", -45, 45, 2, 130, 0.4, lay, soil)
    rail.track(line, reach=(line.length - 95, line.length), density=330, seed=3).object()

    def free(x, y):
        return (np.abs(x - np.interp(y, line.points[::-1, 1], line.points[::-1, 0])) > 2.5) * 1.0

    nature.grass(nature.spread(-13, 13, 5, 60, 60000, 2, lay, free), 0.2, 0.012, ("#6d6a30", "#9a9048", "#c9b873"), 2, 0.6)
    nature.grass(nature.spread(-11, 11, 5, 45, 150000, 3, lay, free), 0.17, 0.012, ("#3f6a22", "#6c9632", "#98b04a"), 3, 0.5)
    nature.grass(nature.spread(-9, 20, 26, 95, 120000, 12, lay, free), 0.26, 0.03, ("#55702c", "#86984a", "#b8b066"), 12, 0.5)
    tufts = [nature.reeds(k, 0.6, blades=130) for k in range(4)]
    for at in nature.spread(-12, 12, 8, 55, 120, 7, lay, free):
        stage.sway(place(tufts[int(at[0] * 7) % 4], tuple(at), at[1] * 40, 0.6 + 0.5 * abs(np.sin(at[0] * 9))), 3.0)

    gold = [blossom.rape(k) for k in range(8)]
    pick = np.random.default_rng(9)

    def bed(x, y):
        middle = np.interp(y, line.points[::-1, 1], line.points[::-1, 0])
        return free(x, y) * np.where(x < middle, np.clip((middle - x - 2.5) / 0.7, 0, 1), 0.10)

    for at in nature.spread(-8, 9, 7, 40, 5200, 21, lay, bed):
        stage.sway(place(gold[pick.integers(8)], tuple(at), pick.uniform(0, 360), pick.uniform(0.65, 1.15)), 4.0)

    white = [blossom.plum(k, 6.4) for k in range(3)]
    red = [blossom.plum(10 + k, 6.8, ("#c22a5a", "#f07aa0", "#dd4a7c"), 12000) for k in range(2)]
    rng = np.random.default_rng(3)
    for mesh, x, y, size in ((white[2], 4.7, 32.5, 1.12), (red[0], 5.0, 42, 1.3), (white[0], 7.4, 38, 0.95), (white[1], 8.6, 41, 1.0), (red[0], 7.6, 49, 1.12), (red[1], 12.6, 53, 1.15), (white[2], 3.4, 53, 0.95), (red[1], 1.6, 66, 0.95), (white[0], 13, 62, 1.1), (white[1], 6.6, 72, 1.1), (red[0], -1.8, 82, 1.0), (white[2], 13.5, 80, 1.2)):
        stage.sway(place(mesh, (x, y, float(lay(np.array(x), np.array(y))) - 0.05), rng.uniform(0, 360), size), 0.5)

    nature.scatter(trees, nature.spread(-34, -13, 38, 80, 16, 8, lay, free), (0.5, 0.75), 8)

    spots = [(-3.5, 26.5), (-9.8, 41.0), (-19.0, 62.0), (-33.0, 84.0)]
    tops = []
    for x, y in spots:
        z = float(lay(np.array(x), np.array(y)))
        site.pole(8.6, 2, "#8f8d84", transformer=y == 41.0).object((x, y, z), 62)
        tops.append((x, y, z + 8.25))
    tops = [(2.0, 1.0, 8.9), *tops]
    for dx, dz in ((-0.7, 0), (0.7, 0), (-0.7, -0.9), (0.7, -0.9)):
        site.wires([(x + dx, y - dx * 0.4, z + dz) for x, y, z in tops], 0.5, 0.02).object()

    cars, _ = journey.railcar("head", 1.6)
    journey.drive(stage, cars, line, nose, beams=5.0)
    petal = foliage(("#f3dfe2", "#fbf2f0", "#ffffff"), 0.5, 0.8)
    leaves.falling(stage, petal, (2.0, 7.5, 18, 34, 0.4, 7.5), 34, 6, 0.03, 0.5)
