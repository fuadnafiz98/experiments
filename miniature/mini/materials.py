"""Procedural materials. Every colour is an sRGB hex string."""

from __future__ import annotations

import functools
import inspect
import json

import bpy

from . import assets


def rgb(value):
    """Convert an sRGB hex string to linear RGBA."""
    value = value.lstrip("#")
    c = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c) + (1.0,)


def noted(make):
    """Write the settings of a material on it, so that other renderers can read them."""

    @functools.wraps(make)
    def made(*args, **kwargs):
        material = make(*args, **kwargs)
        bound = inspect.signature(make).bind(*args, **kwargs)
        bound.apply_defaults()
        material["facts"] = json.dumps({"kind": make.__name__, **bound.arguments}, default=str)
        return material

    return made


class Nodes:
    """A short way to write shader node trees."""

    def __init__(self, name):
        self.material = bpy.data.materials.new(name)
        self.material.use_nodes = True
        self.tree = self.material.node_tree
        self.tree.nodes.clear()

    def add(self, kind, inputs=None, **settings):
        node = self.tree.nodes.new("ShaderNode" + kind)
        for key, value in settings.items():
            setattr(node, key, value)
        for key, value in (inputs or {}).items():
            socket = node.inputs[key]
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, socket)
            else:
                socket.default_value = value
        return node

    def mix(self, factor, a, b, blend="MIX"):
        node = self.add("Mix", data_type="RGBA", blend_type=blend)
        for index, value in ((0, factor), (6, a), (7, b)):
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, node.inputs[index])
            else:
                node.inputs[index].default_value = value
        return node.outputs[2]

    def noise(self, vector, scale, detail=4.0, roughness=0.55, distortion=0.0):
        inputs = {"Vector": vector, "Scale": scale, "Detail": detail, "Roughness": roughness, "Distortion": distortion}
        return self.add("TexNoise", inputs).outputs[0]

    def ramp(self, factor, low, high):
        node = self.add("MapRange", {"Value": factor, "From Min": low, "From Max": high}, interpolation_type="SMOOTHSTEP")
        return node.outputs[0]

    def math(self, operation, a, b=0.0):
        node = self.add("Math", operation=operation)
        for index, value in enumerate((a, b)):
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, node.inputs[index])
            else:
                node.inputs[index].default_value = value
        return node.outputs[0]

    def quick(self, shader, color, metal=0.0, rough=0.4):
        """Use a plain version of a surface for bounced light, which makes renders much faster."""
        if metal:
            simple = self.add("BsdfAnisotropic", {"Color": color, "Roughness": rough}).outputs[0]
        else:
            simple = self.add("BsdfDiffuse", {"Color": color}).outputs[0]
        seen = self.add("LightPath").outputs["Is Camera Ray"]
        return self.finish(self.add("MixShader", {0: seen, 1: simple, 2: shader}).outputs[0])

    def finish(self, shader):
        output = self.add("OutputMaterial")
        self.tree.links.new(shader, output.inputs[0])
        return self.material


@functools.lru_cache(maxsize=None)
@noted
def paint(color, rough=0.45, metal=0.0, dirt=0.35, dirt_color="#4a4036", size=1.0, bump=0.0, coat=0.0):
    """Painted plastic or metal with uneven colour and a little grime."""
    n = Nodes("paint " + color)
    where = n.add("TexCoord").outputs["Object"]
    broad = n.noise(where, 0.9 / size)
    fine = n.noise(where, 9.0 / size, 5.0, 0.65)
    base = n.mix(n.math("MULTIPLY", n.ramp(broad, 0.35, 0.75), 0.22), rgb(color), (0.0, 0.0, 0.0, 1.0))
    grime = n.math("MULTIPLY", n.ramp(n.math("ADD", n.math("MULTIPLY", broad, 0.55), n.math("MULTIPLY", fine, 0.45)), 0.46, 0.68), dirt)
    base = n.mix(grime, base, rgb(dirt_color))
    shader = n.add("BsdfPrincipled", {"Base Color": base, "Roughness": n.math("ADD", rough, n.math("MULTIPLY", grime, 0.35)), "Metallic": metal, "Coat Weight": coat, "Coat Roughness": 0.12})
    if bump:
        n.tree.links.new(n.add("Bump", {"Height": fine, "Strength": bump, "Distance": 0.03 * size}).outputs[0], shader.inputs["Normal"])
    return n.quick(shader.outputs[0], rgb(color), metal, rough)


@functools.lru_cache(maxsize=None)
@noted
def glass(color="#0c1318", rough=0.08):
    """Dark window glass."""
    n = Nodes("glass")
    return n.finish(n.add("BsdfPrincipled", {"Base Color": rgb(color), "Roughness": rough, "Specular IOR Level": 0.8}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def light(color, strength):
    """A glowing surface."""
    n = Nodes("light " + color)
    return n.finish(n.add("Emission", {"Color": rgb(color), "Strength": strength}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def lit_windows(wall, glow, strength, width=1.6, height=3.2, share=0.6, gap=0.22):
    """A facade whose window grid is partly lit."""
    n = Nodes("lit windows")
    where = n.add("SeparateXYZ", {"Vector": n.add("TexCoord").outputs["Object"]})
    x, y, z = where.outputs
    across = n.math("DIVIDE", n.math("ADD", x, y), width)
    up = n.math("DIVIDE", z, height)
    cell = n.add("CombineXYZ", {"X": n.math("FLOOR", across), "Y": n.math("FLOOR", up)}).outputs[0]
    chance = n.add("TexWhiteNoise", {"Vector": cell})
    fx, fz = n.math("FRACT", across), n.math("FRACT", up)
    inside = n.math("MULTIPLY", n.math("GREATER_THAN", fx, gap), n.math("GREATER_THAN", fz, gap + 0.12))
    lit = n.math("MULTIPLY", inside, n.math("LESS_THAN", chance.outputs[0], share))
    tint = n.mix(0.35, rgb(glow), chance.outputs[1])
    level = n.math("MULTIPLY", lit, n.math("MULTIPLY", n.math("ADD", chance.outputs[0], 0.35), strength))
    base = n.mix(inside, rgb(wall), (0.01, 0.012, 0.016, 1))
    return n.finish(n.add("BsdfPrincipled", {"Base Color": base, "Roughness": 0.4, "Emission Color": tint, "Emission Strength": level}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def ground(colors, scale=1.0, rough=0.95, bump=0.5, stretch=(1.0, 1.0, 1.0), wet=0.0):
    """Mix two to four colours into soil, sand, gravel, asphalt or concrete."""
    n = Nodes("ground")
    where = n.add("Mapping", {"Vector": n.add("NewGeometry").outputs["Position"], "Scale": stretch}).outputs[0]
    large = n.noise(where, 0.09 / scale, 5.0, 0.6, 0.4)
    middle = n.noise(where, 0.55 / scale, 6.0, 0.65)
    small = n.noise(where, 6.0 / scale, 4.0, 0.7)
    color = n.mix(n.ramp(large, 0.38, 0.62), rgb(colors[0]), rgb(colors[1]))
    if len(colors) > 2:
        color = n.mix(n.ramp(middle, 0.5, 0.72), color, rgb(colors[2]))
    if len(colors) > 3:
        color = n.mix(n.ramp(small, 0.56, 0.7), color, rgb(colors[3]))
    color = n.mix(0.32, color, n.add("CombineColor", {"Red": small, "Green": small, "Blue": small}).outputs[0], "OVERLAY")
    height = n.math("ADD", n.math("MULTIPLY", middle, 0.7), n.math("MULTIPLY", small, 0.3))
    normal = n.add("Bump", {"Height": height, "Strength": bump, "Distance": 0.25 * scale}).outputs[0]
    roughness = rough
    if wet:
        roughness = n.math("SUBTRACT", rough, n.math("MULTIPLY", n.ramp(large, 0.4, 0.6), wet))
    return n.finish(n.add("BsdfPrincipled", {"Base Color": color, "Roughness": roughness, "Normal": normal}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def foliage(colors, translucent=0.35, spread=0.5):
    """Leaves and grass that vary between plants and across a field."""
    n = Nodes("foliage")
    here = n.add("NewGeometry").outputs["Position"]
    patch = n.noise(here, 0.12, 4.0)
    island = n.add("NewGeometry").outputs["Random Per Island"]
    pick = n.math("ADD", n.math("MULTIPLY", patch, 1 - spread * 0.5), n.math("MULTIPLY", island, spread * 0.5))
    color = n.mix(n.ramp(pick, 0.3, 0.72), rgb(colors[0]), rgb(colors[1]))
    if len(colors) > 2:
        color = n.mix(n.ramp(n.math("ADD", n.math("MULTIPLY", island, 0.6), n.math("MULTIPLY", patch, 0.6)), 0.72, 0.95), color, rgb(colors[2]))
    front = n.add("BsdfDiffuse", {"Color": color}).outputs[0]
    back = n.add("BsdfTranslucent", {"Color": color}).outputs[0]
    return n.finish(n.add("MixShader", {0: translucent, 1: front, 2: back}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def stripes(a, b, width=0.6, angle=45.0, rough=0.5):
    """Diagonal warning stripes."""
    n = Nodes("stripes")
    x, y, z = n.add("SeparateXYZ", {"Vector": n.add("TexCoord").outputs["Object"]}).outputs
    along = n.math("DIVIDE", n.math("ADD", n.math("ADD", x, y), z), width)
    return n.finish(n.add("BsdfPrincipled", {"Base Color": n.mix(n.math("GREATER_THAN", n.math("FRACT", along), 0.5), rgb(a), rgb(b)), "Roughness": rough}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def photo(name, size=3.0, tint=None, tint_amount=0.6, brightness=1.0, rough=None, bump=0.6, stain=0.35, stain_color="#3a2f25", stain_size=1.0, wet=0.0, turn=0.0, metal=0.0, contrast=1.0, saturation=1.0):
    """A photographed surface wrapped around any shape.

    size is how many metres one picture covers. tint recolours it, stain adds large dirty
    patches and dark corners, and wet makes puddles.
    """
    n = Nodes("photo " + name)
    maps = assets.texture(name)
    where = n.add("Mapping", {"Vector": n.add("NewGeometry").outputs["Position"], "Scale": (1 / size,) * 3, "Rotation": (0, 0, turn)}).outputs[0]

    def sample(key, scale=1.0, data=False):
        at = n.add("Mapping", {"Vector": where, "Scale": (scale,) * 3, "Location": (scale * 0.37,) * 3}).outputs[0] if scale != 1 else where
        node = n.add("TexImage", {"Vector": at}, projection="BOX", projection_blend=0.2)
        node.image = assets.image(maps[key], data)
        return node.outputs[0]

    world = n.add("NewGeometry").outputs["Position"]
    broad = n.noise(world, 0.16 / stain_size, 6.0, 0.62, 0.3)
    color = n.mix(n.ramp(n.noise(world, 0.5 / size, 3.0), 0.4, 0.6), sample("color"), sample("color", 0.618))
    if contrast != 1 or saturation != 1 or brightness != 1:
        color = n.add("HueSaturation", {"Color": color, "Saturation": saturation, "Value": brightness}).outputs[0]
        color = n.add("BrightContrast", {"Color": color, "Contrast": contrast - 1}).outputs[0]
    if tint:
        grey = n.add("RGBToBW", {"Color": color}).outputs[0]
        shade = n.math("MULTIPLY", grey, 2.4)
        recolor = n.mix(1.0, rgb(tint), n.add("CombineColor", {"Red": shade, "Green": shade, "Blue": shade}).outputs[0], "MULTIPLY")
        color = n.mix(tint_amount, color, recolor)
    detail = n.noise(world, 1.7 / stain_size, 6.0, 0.7)
    patch = n.ramp(n.math("ADD", n.math("MULTIPLY", broad, 0.6), n.math("MULTIPLY", detail, 0.4)), 0.47, 0.66)
    corner = n.math("SUBTRACT", 1.0, n.add("AmbientOcclusion", {"Distance": 0.7 * stain_size}, samples=6).outputs["AO"])
    dirt = n.math("MINIMUM", n.math("ADD", n.math("MULTIPLY", patch, stain), n.math("MULTIPLY", corner, min(1.0, stain * 1.8))), 0.92)
    color = n.mix(dirt, color, n.mix(1.0, color, rgb(stain_color), "MULTIPLY"))
    roughness = sample("rough", 1.0, True) if rough is None and "rough" in maps else (0.8 if rough is None else rough)
    if wet:
        puddle = n.math("MULTIPLY", n.ramp(n.math("ADD", n.math("MULTIPLY", broad, 0.75), n.math("MULTIPLY", detail, 0.25)), 0.4, 0.56), wet)
        roughness = n.math("MAXIMUM", n.math("SUBTRACT", roughness, puddle), 0.06)
        color = n.mix(n.math("MULTIPLY", puddle, 0.55), color, (0.01, 0.01, 0.012, 1))
    inputs = {"Base Color": color, "Roughness": roughness, "Metallic": metal}
    if bump:
        height = sample("height", 1.0, True) if "height" in maps else color
        inputs["Normal"] = n.add("Bump", {"Height": height, "Strength": bump, "Distance": 0.02 * size}).outputs[0]
    plain = n.mix(stain * 0.5, sample("color"), rgb(stain_color), "MULTIPLY")
    if tint:
        plain = n.mix(tint_amount, plain, rgb(tint))
    return n.quick(n.add("BsdfPrincipled", inputs).outputs[0], plain)


@functools.lru_cache(maxsize=None)
@noted
def enamel(color, rough=0.22, dirt=0.35, dirt_color="#3b2f24", streaks=0.35, metal=0.0, coat=0.6, size=1.0):
    """Vehicle paint with clear lacquer, rain streaks, road dust and dark seams."""
    n = Nodes("enamel " + color)
    where = n.add("TexCoord").outputs["Object"]
    broad = n.noise(where, 0.7 / size, 5.0, 0.6)
    run = n.add("Mapping", {"Vector": where, "Scale": (5.0 / size, 5.0 / size, 0.35 / size)}).outputs[0]
    streak = n.math("MULTIPLY", n.ramp(n.noise(run, 1.6, 5.0, 0.65), 0.52, 0.75), streaks)
    corner = n.math("SUBTRACT", 1.0, n.add("AmbientOcclusion", {"Distance": 0.35 * size}, samples=6).outputs["AO"])
    seam = n.math("MULTIPLY", n.ramp(corner, 0.35, 0.9), min(1.0, dirt * 1.6))
    low = n.add("SeparateXYZ", {"Vector": where}).outputs[2]
    dust = n.math("MULTIPLY", n.add("MapRange", {"Value": low, "From Min": 0.0, "From Max": 1.4 * size, "To Min": 1.0, "To Max": 0.0}).outputs[0], n.math("MULTIPLY", broad, dirt * 1.5))
    grime = n.math("MINIMUM", n.math("ADD", n.math("ADD", streak, seam), dust), 0.95)
    base = n.mix(n.math("MULTIPLY", n.ramp(broad, 0.35, 0.7), 0.14), rgb(color), (0, 0, 0, 1))
    base = n.mix(grime, base, rgb(dirt_color))
    roughness = n.math("ADD", rough, n.math("MULTIPLY", grime, 0.5))
    clear = n.math("MULTIPLY", n.math("SUBTRACT", 1.0, grime), coat)
    ripple = n.add("Bump", {"Height": n.noise(where, 1.3 / size, 2.0), "Strength": 0.08, "Distance": 0.05}).outputs[0]
    return n.quick(n.add("BsdfPrincipled", {"Base Color": base, "Roughness": roughness, "Metallic": metal, "Coat Weight": clear, "Coat Roughness": 0.04, "Normal": ripple}).outputs[0], rgb(color), metal, rough)


@functools.lru_cache(maxsize=None)
@noted
def matte(colors, size=20.0, haze=None, haze_amount=0.0):
    """A soft surface without shine, for far hills. haze adds light from the air in between."""
    n = Nodes("matte")
    where = n.add("NewGeometry").outputs["Position"]
    color = n.mix(n.ramp(n.noise(where, 1.0 / size, 7.0, 0.65), 0.35, 0.65), rgb(colors[0]), rgb(colors[1]))
    if len(colors) > 2:
        color = n.mix(n.ramp(n.noise(where, 6.0 / size, 5.0, 0.7), 0.48, 0.66), color, rgb(colors[2]))
    shader = n.add("BsdfDiffuse", {"Color": color}).outputs[0]
    if haze:
        air = n.add("Emission", {"Color": rgb(haze), "Strength": 1.0}).outputs[0]
        mixer = n.tree.nodes.new("ShaderNodeMixShader")
        mixer.inputs[0].default_value = haze_amount
        n.tree.links.new(shader, mixer.inputs[1])
        n.tree.links.new(air, mixer.inputs[2])
        shader = mixer.outputs[0]
    return n.finish(shader)


@functools.lru_cache(maxsize=None)
@noted
def clear_pane(tint="#cfdcdc", gloss=1.8):
    """Thin window glass: see-through from the front and mirror-like at an angle."""
    n = Nodes("pane")
    wave = n.add("Bump", {"Height": n.noise(n.add("NewGeometry").outputs["Position"], 0.8, 2.0), "Strength": 0.03, "Distance": 0.05}).outputs[0]
    edge = n.math("MULTIPLY", n.add("Fresnel", {"IOR": 1.52, "Normal": wave}).outputs[0], gloss)
    through = n.add("BsdfTransparent", {"Color": rgb(tint)}).outputs[0]
    mirror = n.add("BsdfAnisotropic", {"Color": (1, 1, 1, 1), "Roughness": 0.02, "Normal": wave}).outputs[0]
    return n.finish(n.add("MixShader", {0: n.math("MINIMUM", edge, 0.95), 1: through, 2: mirror}).outputs[0])


@functools.lru_cache(maxsize=None)
@noted
def wet_road(name="asphalt_02", size=3.0, puddles=0.5, tint="#3a3b40", patch=3.0, film=1.0):
    """Rain-soaked asphalt: rough stone under a thin film of water that turns to mirror in puddles."""
    n = Nodes("wet road")
    maps = assets.texture(name)
    place = n.add("NewGeometry").outputs["Position"]
    where = n.add("Mapping", {"Vector": place, "Scale": (1 / size,) * 3}).outputs[0]

    def sample(kind):
        node = n.add("TexImage", {"Vector": where})
        node.image = assets.image(maps[kind], kind != "color")
        return node.outputs[0]

    color = n.mix(0.6, sample("color"), rgb(tint), "MULTIPLY")
    height = sample("height") if "height" in maps else n.noise(place, 40.0, 4.0)
    broad = n.noise(place, 1 / patch, 4.0, 0.55, 0.3)
    pool = n.ramp(n.math("SUBTRACT", broad, n.math("MULTIPLY", height, 0.12)), 0.62 - puddles * 0.3, 0.7 - puddles * 0.3)
    ripple = n.add("Bump", {"Height": n.noise(place, 5.0, 3.0), "Strength": 0.05, "Distance": 0.02}).outputs[0]
    grain = n.add("Bump", {"Height": height, "Strength": n.math("SUBTRACT", 0.34, n.math("MULTIPLY", pool, 0.34)), "Distance": 0.012, "Normal": ripple}).outputs[0]
    base = n.add("Bump", {"Height": height, "Strength": 0.8, "Distance": 0.012}).outputs[0]
    shader = n.add("BsdfPrincipled", {"Base Color": n.mix(n.math("MULTIPLY", pool, 0.5), color, (0.0, 0.0, 0.0, 1.0)), "Roughness": 0.55, "Normal": base, "Coat Weight": film, "Coat IOR": 1.5, "Coat Roughness": n.math("SUBTRACT", 0.16, n.math("MULTIPLY", pool, 0.13)), "Coat Normal": grain}).outputs[0]
    return n.finish(shader)
