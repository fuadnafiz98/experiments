"""Night streets: lit signs, shop fronts, and rows of buildings with real windows."""

from __future__ import annotations

import functools
import json

import bpy
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ..geometry import Part, matrix, place
from ..livery import font
from ..materials import Nodes, clear_pane, enamel, light, photo
from . import homes

WORDS = {
    "Japan": ["ラーメン", "居酒屋", "くすり", "カフェ", "本", "寿司", "ホテル", "花屋", "写真", "食堂", "カラオケ", "薬局", "喫茶", "うどん", "酒", "靴", "眼鏡"],
    "Germany": ["Bäckerei", "Apotheke", "Café", "Blumen", "Optik", "Bücher", "Hotel", "Imbiss", "Friseur", "Weinstube", "Reisen", "Schuhe"],
}
SIGNS = [("#fff4d8", "#c8201a"), ("#d8231c", "#fff1cf"), ("#ffc21e", "#7a1a10"), ("#f4f7ff", "#1c3f9a"), ("#1f4fd0", "#ffffff"), ("#fff9ee", "#2a2a2a"), ("#0f8f5a", "#ffffff"), ("#ff7a1c", "#fff6e0"), ("#7a2bd0", "#fff2ff")]


def _picture(name, image):
    """Hand a drawn picture to Blender."""
    data = np.asarray(image.convert("RGBA"), np.float32)[::-1] / 255
    made = bpy.data.images.new(name, image.width, image.height)
    made.pixels.foreach_set(data.ravel())
    made.pack()
    return made


def _screen(name, image, w, h, strength, gloss=True):
    """A glowing printed panel, w by h metres, centred on its own origin."""
    n = Nodes(name)
    x, _, z = n.add("SeparateXYZ", {"Vector": n.add("TexCoord").outputs["Object"]}).outputs
    where = n.add("CombineXYZ", {"X": n.math("ADD", n.math("DIVIDE", x, w), 0.5), "Y": n.math("ADD", n.math("DIVIDE", z, h), 0.5)}).outputs[0]
    texture = n.add("TexImage", {"Vector": where}, extension="EXTEND")
    texture.image = _picture(name, image)
    n.material["facts"] = json.dumps({"kind": "screen", "image": texture.image.name, "size": [w, h], "strength": strength})
    glow = n.add("Emission", {"Color": texture.outputs[0], "Strength": strength}).outputs[0]
    if not gloss:
        return n.finish(glow)
    shine = n.add("BsdfAnisotropic", {"Color": (1, 1, 1, 1), "Roughness": 0.12}).outputs[0]
    return n.finish(n.add("MixShader", {0: 0.05, 1: glow, 2: shine}).outputs[0])


def _panel(material, w, h, thick=0.18, case="#2a2b2d"):
    p = Part("sign")
    if thick:
        p.pill((w + 0.06, thick, h + 0.06), (0, thick / 2 + 0.004, 0), enamel(case, 0.35, 0.4), 0.02, steps=2)
    p.raw([(-w / 2, 0, -h / 2), (w / 2, 0, -h / 2), (w / 2, 0, h / 2), (-w / 2, 0, h / 2)], [[0, 1, 2, 3]], material)
    return p.mesh()


@functools.lru_cache(maxsize=None)
def sign(w, h, words, back, ink, strength=5.0, seed=0):
    """A light box with lettering. Tall boxes set the letters one below another."""
    k = 150
    rng = np.random.default_rng(seed)
    im = Image.new("RGB", (max(8, int(w * k)), max(8, int(h * k))), back)
    d = ImageDraw.Draw(im)
    W, H = im.size
    if h > w * 1.6 and len(words) <= 6:
        size = int(min(W * 0.72, H * 0.9 / len(words)))
        f = font(size)
        step = H * 0.92 / len(words)
        for i, letter in enumerate(words):
            d.text((W / 2, H * 0.04 + step * (i + 0.5)), letter, ink, font=f, anchor="mm")
    else:
        turned = h > w * 1.6
        canvas = Image.new("RGB", (H, W), back) if turned else im
        c = ImageDraw.Draw(canvas)
        size = int(canvas.height * 0.62)
        while size > 8 and c.textlength(words, font=font(size)) > canvas.width * 0.86:
            size = int(size * 0.92)
        c.text((canvas.width / 2, canvas.height / 2), words, ink, font=font(size), anchor="mm")
        if turned:
            im = canvas.rotate(90, expand=True)
        elif rng.random() < 0.5:
            d.rectangle([0, H * 0.9, W, H], fill=ink)
    shade = Image.new("L", im.size, 255)
    s = ImageDraw.Draw(shade)
    s.rectangle([0, 0, im.width - 1, im.height - 1], outline=150, width=max(2, im.height // 22))
    shade = shade.filter(ImageFilter.GaussianBlur(max(2, im.height / 26)))
    im = Image.composite(im, Image.new("RGB", im.size, "#000000"), shade)
    return _panel(_screen("sign " + words, im, w, h, strength), w, h)


def _shelves(d, W, H, rng, rows=5):
    """Draw lit shop shelves packed with goods."""
    d.rectangle([0, 0, W, H], fill="#f3f1e8")
    goods = ["#d8332a", "#f0b429", "#2a66b8", "#3f9a57", "#e8e4da", "#8a4fb0", "#ef7f2e", "#5fb7d6", "#b8352f", "#f4d86a", "#ffffff", "#2f3f55"]
    step = H / rows
    for r in range(rows):
        top, low = r * step + step * 0.12, (r + 1) * step - step * 0.1
        x = 3
        while x < W - 6:
            run, color = rng.integers(2, 7), goods[rng.integers(len(goods))]
            w = rng.uniform(0.012, 0.03) * W
            tall = rng.uniform(0.55, 0.95) * (low - top)
            for _ in range(run):
                if x > W - w:
                    break
                d.rectangle([x, low - tall, x + w * 0.88, low], fill=color)
                d.rectangle([x + w * 0.12, low - tall * 0.62, x + w * 0.74, low - tall * 0.35], fill=goods[rng.integers(len(goods))])
                x += w
            x += rng.uniform(0, 0.01) * W
        d.rectangle([0, low, W, low + step * 0.06], fill="#b9b9b4")
        d.rectangle([0, low + step * 0.06, W, low + step * 0.12], fill="#6d6d6a")


@functools.lru_cache(maxsize=None)
def interior(w, h, kind, seed=0, strength=2.5):
    """The lit inside of a shop, seen through its window."""
    rng = np.random.default_rng(seed)
    k = 170
    im = Image.new("RGB", (int(w * k), int(h * k)), "#f4ead0")
    d = ImageDraw.Draw(im)
    W, H = im.size
    if kind == "shelves":
        _shelves(d, W, H, rng)
    elif kind == "laundry":
        d.rectangle([0, 0, W, H], fill="#eef4f8")
        cell = H / 2.3
        for r in range(2):
            for c in range(int(W / cell) + 1):
                x, y = c * cell, H * 0.1 + r * cell
                d.rectangle([x + 3, y + 3, x + cell - 3, y + cell - 3], fill="#dfe6ea", outline="#93a2ac", width=3)
                d.ellipse([x + cell * 0.2, y + cell * 0.24, x + cell * 0.8, y + cell * 0.84], fill="#1f2a33", outline="#a9b4bb", width=int(cell * 0.05) + 1)
                d.rectangle([x + cell * 0.12, y + cell * 0.07, x + cell * 0.6, y + cell * 0.15], fill="#3b78b8")
    elif kind == "screen":
        d.rectangle([0, 0, W, H], fill="#ffcf82")
        for x in np.arange(0, W, W / max(2, round(w / 0.9))):
            d.rectangle([x - 5, 0, x + 5, H], fill="#5a3218")
        for x in np.arange(0, W, W / (w * 5)):
            d.line([x, 0, x, H], fill="#d49a52", width=2)
        for y in np.arange(0, H, H / 6):
            d.line([0, y, W, y], fill="#c98a42", width=3)
    else:
        for y in range(H):
            t = y / H
            d.line([0, y, W, y], fill=(int(255 - 70 * t), int(228 - 95 * t), int(170 - 100 * t)))
        for _ in range(int(w * 1.6)):
            x, s = rng.uniform(0, W), H * rng.uniform(0.3, 0.42)
            tone = ["#33261f", "#4a3a34", "#1f2836", "#5a2a22"][rng.integers(4)]
            d.ellipse([x - s * 0.11, H - s * 1.35, x + s * 0.11, H - s * 1.1], fill="#6a4632")
            d.rounded_rectangle([x - s * 0.2, H - s * 1.08, x + s * 0.2, H], s * 0.1, fill=tone)
        for x in np.arange(W * 0.1, W, W / max(2, round(w / 1.1))):
            d.ellipse([x - H * 0.05, H * 0.12, x + H * 0.05, H * 0.22], fill="#fffbe8")
            d.line([x, 0, x, H * 0.12], fill="#4a3a2a", width=3)
        d.rectangle([0, H * 0.78, W, H * 0.82], fill="#5a3a24")
    im = im.filter(ImageFilter.GaussianBlur(1.0))
    return _panel(_screen("shop", im, w, h, strength, False), w, h, 0)


@functools.lru_cache(maxsize=None)
def _wall(kind):
    return {
        "grey": lambda: photo("concrete_wall_008", 5, brightness=1.0, tint="#8d8a86", tint_amount=0.6, stain=0.5),
        "pale": lambda: photo("white_stucco", 3, tint="#b8b0a2", tint_amount=0.8, brightness=1.1, stain=0.55, bump=0.3),
        "brick": lambda: photo("brick_wall_006", 2.6, tint="#7a3b2c", tint_amount=0.45, brightness=0.95, stain=0.4),
        "tile": lambda: photo("concrete_layers_02", 3.2, tint="#a39a8c", tint_amount=0.6, brightness=1.1, stain=0.45),
        "dark": lambda: photo("concrete_wall_008", 4, tint="#4a4a50", tint_amount=0.75, brightness=0.7, stain=0.4),
    }[kind]()


def building(width, height, depth=9.0, seed=0, country="Japan", glow=1.0, floor=3.1, open_share=0.75):
    """Build one shop building facing -y with its left foot at the origin. Returns [(mesh, position)]."""
    rng = np.random.default_rng(seed)
    p = Part("building")
    skin = _wall(["grey", "pale", "brick", "tile", "dark"][rng.integers(5)])
    metal, dark = enamel("#54565a", 0.4, 0.5), enamel("#1a1b1d", 0.45, 0.4)
    shop = 3.5
    p.slab(0, width, 0, depth, shop, height, skin, 0.02)
    p.slab(0, 0.3, 0, depth, 0, shop, skin, 0.01)
    p.slab(width - 0.3, width, 0, depth, 0, shop, skin, 0.01)
    p.slab(0.3, width - 0.3, 1.2, depth, 0, shop, dark, 0.01)
    p.slab(-0.05, width + 0.05, -0.1, 0.4, height, height + 0.35, skin, 0.03)
    extra = []
    words = WORDS[country]
    storeys = int((height - shop) / floor)
    bays = max(2, round(width / 2.3))
    style = rng.integers(3)
    for level in range(storeys):
        z = shop + floor * (level + 0.52)
        if style == 0:
            p.slab(-0.02, width + 0.02, -0.06, 0.02, shop + floor * level, shop + floor * level + 0.14, metal, 0.01)
        for b in range(bays):
            x = width * (b + 0.5) / bays
            w, h = (width / bays * 0.78, 1.45) if style != 1 else (width / bays * 0.55, 1.7)
            homes.window(p, "front", (x, 0), z, (w, h), frame="#6d7074" if style else "#b9bbb8", curtain="part" if rng.random() < 0.5 else None, seed=seed * 13 + level * 7 + b)
            if rng.random() < 0.42:
                tone = ["#ffe2ae", "#fff3dc", "#d9ecff"][rng.integers(3)]
                p.slab(x - w / 2 + 0.04, x + w / 2 - 0.04, -0.012, -0.006, z - h / 2 + 0.05, z + h / 2 - 0.05, light(tone, float(rng.uniform(0.5, 1.8) * glow)), 0)
            if rng.random() < 0.3:
                p.pill((0.8, 0.32, 0.56), (x + 0.1, -0.26, z - h / 2 - 0.45), enamel("#c9c8c0", 0.45, 0.6), 0.03, steps=2)
                p.cylinder(0.2, 0.02, (x, -0.43, z - h / 2 - 0.45), dark, "y", 20)
    for x in (0.12, width - 0.12):
        p.tube([(x, -0.07, 0.1), (x, -0.07, height)], 0.045, metal, 8)
    span = width - 0.6
    units = max(1, round(span / 4.2))
    for u in range(units):
        x0 = 0.3 + span * u / units
        w = span / units
        x = x0 + w / 2
        if rng.random() < open_share:
            kind = ["shelves", "warm", "screen", "laundry", "warm", "shelves"][rng.integers(6)]
            extra.append((interior(round(w - 0.16, 2), 2.45, kind, int(rng.integers(40)), float(rng.uniform(1.6, 3.2) * glow)), (x, 0.75, 1.35)))
            p.slab(x0 + 0.06, x0 + w - 0.06, 0.28, 0.285, 0.1, 2.6, clear_pane(), 0)
            for k in np.linspace(0, 1, max(3, round(w / 1.1) + 1)):
                p.pill((0.06, 0.08, 2.55), (x0 + 0.06 + (w - 0.12) * k, 0.26, 1.35), metal, 0.01, steps=2)
            p.slab(x0, x0 + w, 0.1, 0.4, 0, 0.14, dark, 0.01)
        else:
            p.slab(x0 + 0.05, x0 + w - 0.05, 0.2, 0.25, 0, 2.7, photo("box_profile_metal_sheet", 1.2, tint="#8a958e", tint_amount=0.6, brightness=0.9, stain=0.5, turn=0.0), 0)
            for z in np.arange(0.06, 2.65, 0.085):
                p.box((w - 0.12, 0.03, 0.05), (x, 0.19, z), enamel("#87918c", 0.4, 0.5), 0.012)
        back, ink = SIGNS[rng.integers(len(SIGNS))]
        name = words[rng.integers(len(words))]
        extra.append((sign(round(w - 0.1, 2), 0.72, name, back, ink, float(rng.uniform(1.1, 2.0) * glow), int(rng.integers(9))), (x, -0.32, 3.1)))
        p.box((w, 0.5, 0.05), (x, -0.06, 2.7), dark, 0.01)
    for k in range(rng.integers(2, 5)):
        back, ink = SIGNS[rng.integers(len(SIGNS))]
        tall = float(rng.choice([2.6, 3.4, 4.6]))
        z = shop + 0.6 + tall / 2 + (k // 2) * 4.9 + (k % 2) * 0.5
        if z + tall / 2 < height:
            x = (0.25, width - 0.25)[k % 2]
            name = words[rng.integers(len(words))]
            power = float(rng.uniform(1.1, 2.0) * glow)
            for turn in (-90, 90):
                extra.append((sign(0.85, round(tall, 2), name, back, ink, power, 1), (x + (0.1 if turn > 0 else -0.1), -0.62, z), turn))
            p.beam((x, 0, z + tall * 0.3), (x, -0.3, z + tall * 0.3), 0.06, metal)
            p.beam((x, 0, z - tall * 0.3), (x, -0.3, z - tall * 0.3), 0.06, metal)
    p.slab(width * 0.2, width * 0.2 + 2.4, 2.0, 4.6, height, height + 2.2, skin, 0.03)
    return [(p.mesh(), (0, 0, 0)), *extra]


def row(at, turn, length, low=9.0, high=20.0, seed=0, country="Japan", glow=1.0):
    """Place a street front of buildings. Fronts face -y before turning."""
    rng = np.random.default_rng(seed)
    base = np.asarray(matrix(at, (0, 0, turn)))
    x, k = 0.0, 0
    out = []
    while x < length:
        w = float(rng.uniform(6.0, 11.5))
        for item in building(w, float(rng.uniform(low, high)), seed=seed * 100 + k, country=country, glow=glow):
            mesh, spot = item[0], np.array([item[1][0] + x, item[1][1], item[1][2], 1.0])
            q = base @ spot
            out.append(place(mesh, tuple(q[:3]), turn + (item[2] if len(item) > 2 else 0)))
        x += w + float(rng.choice([0.05, 0.05, 1.2]))
        k += 1
    return out


def street_lamp(height=7.5, reach=2.2, color="#fff0d8", strength=60.0):
    """A street lamp reaching out along -y."""
    p = Part("street lamp")
    steel = enamel("#6f7478", 0.35, 0.4, metal=0.5)
    p.tube([(0, 0, 0), (0, 0, height * 0.8), (0, -reach * 0.25, height * 0.96), (0, -reach, height)], [0.09, 0.07, 0.055, 0.045], steel, 14)
    p.cylinder(0.14, 0.5, (0, 0, 0.25), steel, segments=16)
    p.pill((0.26, 0.75, 0.1), (0, -reach - 0.2, height), steel, 0.03)
    p.slab(-0.09, 0.09, -reach - 0.5, -reach + 0.1, height - 0.062, height - 0.055, light(color, strength), 0)
    return p


def guard_rail(length, post=2.0, height=0.8, color="#d9dad6"):
    """A pavement guard rail along x."""
    p = Part("guard rail")
    white = enamel(color, 0.3, 0.45)
    for x in np.arange(0, length + 0.01, post):
        p.cylinder(0.045, height, (x, 0, height / 2), white, segments=14)
        p.cylinder(0.05, 0.03, (x, 0, height), white, segments=14)
    for z in (0.72, 0.42):
        p.tube([(0, 0, z * height / 0.8), (length, 0, z * height / 0.8)], 0.03, white, 12)
    return p


@functools.lru_cache(maxsize=None)
def drinks(w=0.94, h=0.95, strength=3.0, seed=0):
    """Rows of cans and bottles behind a lit window."""
    rng = np.random.default_rng(seed)
    k = 640
    W, H = int(w * k), int(h * k)
    im = Image.new("RGB", (W, H), "#eef3f6")
    d = ImageDraw.Draw(im)
    tones = ["#c8281e", "#1d57a8", "#2f8f4e", "#f0b429", "#1e1e20", "#f4f1e6", "#7a3b1c", "#e8741e", "#57b6d8", "#8c1d3a"]
    rows, columns = 3, 10
    for r in range(rows):
        low = H * (r + 1) / rows - H * 0.085
        tall = H * (0.225 if r else 0.24)
        for c in range(columns):
            x = W * (c + 0.5) / columns
            half = W * 0.034
            tone, mark = tones[rng.integers(len(tones))], tones[rng.integers(len(tones))]
            t = tall * (1.0 if rng.random() < 0.5 else 0.72)
            if t == tall:
                d.rounded_rectangle([x - half * 0.45, low - t, x + half * 0.45, low - t * 0.7], 4, fill="#f6f6f4")
                d.rounded_rectangle([x - half, low - t * 0.82, x + half, low], half * 0.5, fill=tone)
            else:
                d.rounded_rectangle([x - half, low - t, x + half, low], half * 0.35, fill=tone)
                d.rectangle([x - half * 0.8, low - t - 3, x + half * 0.8, low - t + 3], fill="#c9ccd0")
            d.ellipse([x - half * 0.7, low - t * 0.52, x + half * 0.7, low - t * 0.52 + half * 1.4], fill=mark)
            d.rectangle([x - half * 0.86, low - t * 0.75, x - half * 0.55, low - 4], fill="#ffffff")
            d.rectangle([x - half, low + H * 0.012, x + half, low + H * 0.04], fill="#ffffff", outline="#8c969c")
            d.ellipse([x - 5, low + H * 0.05, x + 5, low + H * 0.05 + 10], fill="#2f7de0" if rng.random() < 0.85 else "#e03020")
        d.rectangle([0, low, W, low + 4], fill="#a7b2b8")
    return _panel(_screen("drinks", im, w, h, strength), w, h, 0)


def vending(color="#c8281e", strength=3.0, seed=0, words="つめたい"):
    """A drinks machine facing -y with its foot at the origin."""
    p = Part("drinks machine")
    skin, dark = enamel(color, 0.22, 0.15), enamel("#17181a", 0.4, 0.2)
    steel = enamel("#b9bcbd", 0.3, 0.2, metal=0.7)
    p.pill((1.14, 0.7, 1.8), (0, 0.36, 0.95), skin, 0.035, steps=6)
    p.pill((1.0, 0.03, 1.02), (0, 0.005, 1.27), dark, 0.012)
    p.slab(-0.48, 0.48, -0.03, -0.026, 0.79, 1.75, clear_pane(), 0)
    p.pill((0.7, 0.04, 0.2), (-0.1, 0.0, 0.3), dark, 0.018)
    p.pill((0.16, 0.03, 0.32), (0.42, 0.0, 0.56), steel, 0.012)
    p.slab(0.36, 0.48, -0.02, -0.016, 0.6, 0.66, light("#38d05a", 2.0), 0)
    p.pill((1.1, 0.6, 0.08), (0, 0.36, 0.04), dark, 0.01)
    return [(p.mesh(), (0, 0, 0)), (drinks(strength=strength, seed=seed), (0, -0.014, 1.27)), (sign(0.6, 0.09, words, "#1d57a8", "#ffffff", strength * 0.6), (-0.1, -0.02, 0.7))]


def bench(length=1.8, color="#2f6a8c"):
    """A platform bench with moulded seats, facing -y."""
    p = Part("bench")
    seat, steel = enamel(color, 0.25, 0.3), enamel("#8f9496", 0.3, 0.3, metal=0.8)
    count = max(1, round(length / 0.5))
    for k in range(count):
        x = (k - (count - 1) / 2) * length / count
        p.pill((0.44, 0.42, 0.05), (x, 0.0, 0.43), seat, 0.024, (-4, 0, 0), 6)
        p.pill((0.44, 0.05, 0.42), (x, 0.22, 0.68), seat, 0.024, (-12, 0, 0), 6)
    p.beam((-length / 2, 0.02, 0.38), (length / 2, 0.02, 0.38), 0.05, steel)
    for x in (-length * 0.36, length * 0.36):
        p.cylinder(0.03, 0.38, (x, 0.02, 0.19), steel, segments=16)
        p.pill((0.08, 0.4, 0.02), (x, 0.02, 0.01), steel, 0.008)
    return p


__all__ = ["bench", "drinks", "vending", "building", "guard_rail", "interior", "row", "sign", "street_lamp"]
