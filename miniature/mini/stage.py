"""The stage: lens, light, sky, moving objects and the picture finish."""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path as File

import bmesh
import bpy
import mathutils
import numpy as np

from . import assets, materials
from .lamps import Lamp

LENS_SOURCE = File(__file__).with_name("lens.osl")


@dataclass
class Lens:
    """A tilt-shift lens.

    eye and target aim the camera and field is the vertical angle of view in degrees.
    focus is a point that must be sharp. aperture is the lens radius in metres; a radius
    of a metre or more is what makes a full-size place look like a model.
    tilt and swing lean the plane of focus back and sideways in degrees. shift moves the
    picture without turning the camera, which keeps upright walls upright.
    """

    eye: tuple
    target: tuple
    focus: tuple
    field: float = 25.0
    aperture: float = 1.0
    tilt: float = 0.0
    swing: float = 0.0
    roll: float = 0.0
    shift: tuple = (0.0, 0.0)
    ring: float = 0.2
    plain: bool = False

    def basis(self):
        """Return the camera's right, up and forward directions."""
        forward = np.subtract(self.target, self.eye).astype(float)
        forward /= np.linalg.norm(forward)
        right = np.cross(forward, (0, 0, 1.0))
        right /= np.linalg.norm(right)
        up = np.cross(right, forward)
        a = math.radians(self.roll)
        return right * math.cos(a) + up * math.sin(a), up * math.cos(a) - right * math.sin(a), forward

    def plane(self):
        """Return the focus plane as a normal and a distance in camera space."""
        a, b = math.radians(self.tilt), math.radians(self.swing)
        normal = np.array([math.tan(b), math.tan(a), 1.0])
        normal /= np.linalg.norm(normal)
        point = np.array(self.basis()) @ np.subtract(self.focus, self.eye)
        return normal, float(normal @ point)

    def project(self, points, width, height):
        """Return pixel positions, blur radius in pixels and depth for world points."""
        p = np.subtract(points, self.eye) @ np.array(self.basis()).T
        depth = np.maximum(p[:, 2], 0.05)
        half = math.tan(math.radians(self.field / 2))
        aspect = width / height
        x = ((p[:, 0] / depth / half - self.shift[0]) / aspect / 2 + 0.5) * width
        y = (0.5 - (p[:, 1] / depth / half - self.shift[1]) / 2) * height
        normal, distance = self.plane()
        ray = p / depth[:, None]
        blur = self.aperture * np.abs(1 / depth - ray @ normal / distance) / half * height / 2
        return np.stack([x, y], 1), blur, p[:, 2]


    def solve(self, samples, size=(1080, 1920)):
        """Set aperture, focus and tilt together. The samples must not share one flat plane."""
        half = math.tan(math.radians(self.field / 2))
        right, up, forward = self.basis()
        rows = []
        for point, _ in samples:
            d = np.asarray(point, float) - self.eye
            depth = d @ forward
            rows.append([1 / depth, -1.0, -(d @ up) / depth])
        wanted = [pixels * half / size[1] for _, pixels in samples]
        aperture = np.linalg.lstsq(np.array(rows), np.array(wanted), rcond=None)[0][0]
        return self.tune(float(aperture), samples, size)

    def tune(self, aperture, samples, size=(1080, 1920)):
        """Set the focus and tilt from blur sizes read off a reference picture.

        Each sample is (point, pixels): how wide a tiny light at that point should look.
        Use a negative number for points behind the sharp area. Two or more are needed. A
        small aperture gives more tilt, so tall things blur towards their tops. A large one
        gives less tilt, so tall things blur evenly.
        """
        half = math.tan(math.radians(self.field / 2))
        right, up, forward = self.basis()
        rows, wanted = [], []
        for point, pixels in samples:
            d = np.asarray(point, float) - self.eye
            depth = d @ forward
            rows.append([1.0, (d @ up) / depth])
            wanted.append(1 / depth - pixels * half / size[1] / aperture)
        near, slope = np.linalg.lstsq(np.array(rows), np.array(wanted), rcond=None)[0]
        self.aperture, self.tilt, self.swing = aperture, math.degrees(math.atan(slope / near)), 0.0
        self.focus = tuple(np.asarray(self.eye, float) + forward / near)
        return self

    def blur(self, point, size=(1080, 1920)):
        """Return how many pixels wide a tiny light at a point looks. Negative is behind."""
        right, up, forward = self.basis()
        normal, distance = self.plane()
        d = np.asarray(point, float) - self.eye
        depth = d @ forward
        facing = np.array([d @ right / depth, d @ up / depth, 1.0]) @ normal
        return self.aperture * (1 / depth - facing / distance) * size[1] / math.tan(math.radians(self.field / 2))

    def ground(self, x, y, z=0.0, size=(1080, 1920)):
        """Return the world point at height z behind a pixel, for tracing a reference picture."""
        half = math.tan(math.radians(self.field / 2))
        aspect = size[0] / size[1]
        u = ((x / size[0] - 0.5) * 2 * aspect + self.shift[0]) * half
        v = ((0.5 - y / size[1]) * 2 + self.shift[1]) * half
        right, up, forward = self.basis()
        ray = right * u + up * v + forward
        return np.asarray(self.eye, float) + ray * (z - self.eye[2]) / ray[2]

    def at_depth(self, x, y, depth, size=(1080, 1920)):
        """Return the world point at a distance along the view behind a pixel."""
        half = math.tan(math.radians(self.field / 2))
        u = ((x / size[0] - 0.5) * 2 * size[0] / size[1] + self.shift[0]) * half
        v = ((0.5 - y / size[1]) * 2 + self.shift[1]) * half
        right, up, forward = self.basis()
        return np.asarray(self.eye, float) + (right * u + up * v + forward) * depth


@dataclass
class Finish:
    """Colour and texture applied to the rendered light."""

    exposure: float = 0.0
    warmth: float = 0.0
    contrast: float = 1.15
    saturation: float = 1.25
    bloom: float = 0.05
    bloom_level: float = 1.0
    vignette: float = 0.22
    grain: float = 0.008
    sharpen: float = 0.35
    lift: float = 0.0
    clarity: float = 0.25
    roll: float = 0.0

    def apply(self, light, seed=0):
        """Turn linear light into display values between 0 and 1."""
        x = np.maximum(light, 0) * 2.0**self.exposure
        x = x * np.array([1 + self.warmth, 1.0, 1 - self.warmth], np.float32)
        if self.bloom:
            x = x + self.bloom * _glow(np.clip(x - self.bloom_level, 0, 12))
        if self.roll:
            peak = x.max(2, keepdims=True) + 1e-6
            shown = peak / (1 + np.maximum(peak - 0.35, 0) * 0.55)
            pale = np.clip((peak - 9) / 60, 0, 1) ** 0.8 * 0.55
            kept = x / peak * shown
            kept = kept + (shown - kept) * pale
            x = x + (kept - x) * self.roll
        x = x * (0.45 * x + 0.03 * 12) / (x * (0.43 * x + 0.62) + 0.14 * 2.6)
        x = np.clip(x, 0, 1) ** (1 / 2.2)
        x = 0.42 + (x - 0.42) * self.contrast + self.lift
        if self.roll:
            x = np.where(x > 0.78, 0.78 + 0.22 * (1 - np.exp(-(x - 0.78) / 0.22)), x)
        x = np.clip(x, 0, 1)
        if self.clarity:
            wide = _blur(x.mean(2, keepdims=True), x.shape[0] / 90)
            x = np.clip(x + self.clarity * _gentle(x.mean(2, keepdims=True) - wide, 0.1), 0, 1)
        grey = (x @ np.array([0.2126, 0.7152, 0.0722], np.float32))[..., None]
        x = grey + (x - grey) * self.saturation
        if self.sharpen:
            x = x + self.sharpen * _gentle(x - _blur(x, x.shape[0] / 1920), 0.06)
        h, w = x.shape[:2]
        yy, xx = np.mgrid[:h, :w]
        r = np.hypot((xx / w - 0.5), (yy / h - 0.5)) / 0.7071
        x = x * (1 - self.vignette * np.clip(r, 0, 1) ** 2.4)[..., None]
        if self.grain:
            noise = np.random.default_rng(seed).normal(0, self.grain, (h, w, 1))
            x = x + noise
        return np.clip(x, 0, 1).astype(np.float32)


def _gentle(detail, limit):
    """Hold back strong edges, which would otherwise get a bright outline."""
    return limit * np.tanh(detail / limit)


def _blur(image, sigma):
    radius = max(1, int(sigma * 3))
    k = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in (0, 1):
        pad = [(0, 0)] * 3
        pad[axis] = (radius, radius)
        source = np.pad(image, pad, mode="edge")
        total = 0
        for i, weight in enumerate(k):
            cut = [slice(None)] * 3
            cut[axis] = slice(i, i + image.shape[axis])
            total = total + weight * source[tuple(cut)]
        image = total
    return image


def _glow(image):
    h, w = image.shape[:2]
    q = 4
    small = image[: h // q * q, : w // q * q].reshape(h // q, q, w // q, q, 3).mean((1, 3))
    small = _blur(small, 2.5) + 0.8 * _blur(small, 8)
    yy = np.clip((np.arange(h) + 0.5) / q - 0.5, 0, h // q - 1.001)
    xx = np.clip((np.arange(w) + 0.5) / q - 0.5, 0, w // q - 1.001)
    i, j = yy.astype(int), xx.astype(int)
    u, v = (yy - i)[:, None, None], (xx - j)[None, :, None]
    top = small[i][:, j] * (1 - v) + small[i][:, j + 1] * v
    low = small[i + 1][:, j] * (1 - v) + small[i + 1][:, j + 1] * v
    return top * (1 - u) + low * u


def _turn(turn):
    """Return a heading, or three angles, in radians."""
    return np.radians(np.asarray(turn, float) if np.ndim(turn) else (0.0, 0.0, float(turn)))


@dataclass
class Stage:
    """Everything a shot needs. Scene files receive one and fill it in."""

    lens: Lens | None = None
    finish: Finish = field(default_factory=Finish)
    movers: list = field(default_factory=list)
    actors: list = field(default_factory=list)
    swaying: list = field(default_factory=list)
    flashing: list = field(default_factory=list)
    ticks: list = field(default_factory=list)
    travel: object = None
    time: float = 0.0
    lamps: list = field(default_factory=list)
    sun_direction: np.ndarray | None = None
    floor: float = 0.0
    air: dict | None = None
    mirror: bool = False
    whole: bool = False
    sharp: tuple | None = None
    breeze: float = 1.0
    dim: float = 1.0

    def __post_init__(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        for name, module in list(sys.modules.items()):
            if name.startswith(f"{__package__}."):
                for thing in vars(module).values():
                    if hasattr(thing, "cache_clear"):
                        thing.cache_clear()
        self.scene = bpy.context.scene

    def sun(self, azimuth, height, strength=4.0, color="#fff1dc", softness=0.6):
        """Add the sun. Azimuth is where the light comes from, in degrees from +x."""
        a, h = math.radians(azimuth), math.radians(height)
        toward = mathutils.Vector((math.cos(a) * math.cos(h), math.sin(a) * math.cos(h), math.sin(h)))
        data = bpy.data.lights.new("sun", "SUN")
        data.energy, data.color, data.angle = strength, materials.rgb(color)[:3], math.radians(softness)
        obj = bpy.data.objects.new("sun", data)
        obj.rotation_euler = toward.to_track_quat("Z", "Y").to_euler()
        self.scene.collection.objects.link(obj)
        self.sun_direction = np.array(toward)
        self.sunlight = obj

    def calm(self, objects, softness=20.0, strength=0.5):
        """Light some objects, such as the inside of a train, with a broad and gentle sun of their own.

        Leaves that pass in front of a small sharp sun make it flash. A broad sun only swells and fades.
        softness is its width in degrees and strength its share of the real sun. All else keeps the real sun.
        """
        broad = self.sunlight.copy()
        broad.data = self.sunlight.data.copy()
        broad.data.angle = math.radians(softness)
        broad.data.energy *= strength
        self.scene.collection.objects.link(broad)
        for lamp, state in ((self.sunlight, "EXCLUDE"), (broad, "INCLUDE")):
            group = bpy.data.collections.new("calm")
            lamp.light_linking.receiver_collection = group
            for obj in objects:
                group.objects.link(obj)
            for item in group.collection_objects:
                item.light_linking.link_state = state

    def sky(self, top, horizon, strength=1.0, cloud=None, cover=0.5, cloud_scale=2.2, seen=1.0, drift=0.0, stretch=1.0):
        """Set a sky gradient with optional clouds. seen brightens only what the camera sees.

        drift moves the clouds and stretch draws them out into streaks.
        """
        world = bpy.data.worlds.new("sky")
        self.scene.world = world
        world.use_nodes = True
        tree = world.node_tree
        tree.nodes.clear()
        n = materials.Nodes.__new__(materials.Nodes)
        n.tree = tree
        way = n.add("TexCoord").outputs["Generated"]
        x, y, z = n.add("SeparateXYZ", {"Vector": way}).outputs
        color = n.mix(n.ramp(z, 0.0, 0.42), materials.rgb(horizon), materials.rgb(top))
        if cloud:
            low = n.math("ADD", n.math("MAXIMUM", z, 0.0), 0.16)
            moved = n.math("ADD", n.math("DIVIDE", n.math("DIVIDE", x, low), stretch), 0.0)
            flat = n.add("CombineXYZ", {"X": moved, "Y": n.math("DIVIDE", y, low)}).outputs[0]
            shift = moved.node.inputs[1]
            self.ticks.append(lambda t: setattr(shift, "default_value", -drift * t))
            puff = n.noise(flat, cloud_scale, 7.0, 0.58, 0.5)
            color = n.mix(n.ramp(puff, 0.62 - 0.3 * cover, 0.86 - 0.3 * cover), color, materials.rgb(cloud))
        camera = n.add("LightPath").outputs["Is Camera Ray"]
        level = n.math("MULTIPLY", n.math("ADD", 1.0, n.math("MULTIPLY", camera, seen - 1.0)), strength)
        shader = n.add("Background", {"Color": color, "Strength": level}).outputs[0]
        out = tree.nodes.new("ShaderNodeOutputWorld")
        tree.links.new(shader, out.inputs[0])

    def sky_photo(self, name, strength=1.0, turn=0.0, size="2k", seen=1.0, brightest=4.0):
        """Light the scene with a photographed sky. turn spins it in degrees.

        brightest cuts off the sun in the photograph, so that only stage.sun casts shadows.
        """
        world = bpy.data.worlds.new("sky photo")
        self.scene.world = world
        world.use_nodes = True
        tree = world.node_tree
        tree.nodes.clear()
        n = materials.Nodes.__new__(materials.Nodes)
        n.tree = tree
        way = n.add("Mapping", {"Vector": n.add("TexCoord").outputs["Generated"], "Rotation": (0, 0, math.radians(turn))}).outputs[0]
        picture = n.add("TexEnvironment", {"Vector": way})
        picture.image = assets.image(assets.sky(name, size))
        camera = n.add("LightPath").outputs["Is Camera Ray"]
        level = n.math("MULTIPLY", n.math("ADD", 1.0, n.math("MULTIPLY", camera, seen - 1.0)), strength)
        color = n.mix(1.0, picture.outputs[0], (brightest, brightest, brightest, 1.0), "DARKEN")
        shader = n.add("Background", {"Color": color, "Strength": level}).outputs[0]
        out = tree.nodes.new("ShaderNodeOutputWorld")
        tree.links.new(shader, out.inputs[0])

    def lamp(self, at, color, power=30.0, size=0.25, obj=None, flash=None):
        """Add a small bright lamp that blurs into a clean disc. at is local when obj is given.

        flash makes it an indicator. It runs from 0 to 1 and sets when the lamp goes on.
        """
        self.lamps.append(Lamp(tuple(at), materials.rgb(color), power, size, obj, flash))

    def glow(self, at, color, watts, size=1.0, gloss=True):
        """Add an invisible light that brightens its surroundings."""
        data = bpy.data.lights.new("glow", "POINT")
        data.energy, data.color, data.shadow_soft_size = watts, materials.rgb(color)[:3], size
        obj = bpy.data.objects.new("glow", data)
        obj.location = at
        obj.visible_camera = False
        obj.visible_glossy = gloss
        self.scene.collection.objects.link(obj)
        return obj

    def move(self, obj, motion):
        """Animate an object. motion(t) returns a position and a heading, or None to hide it."""
        self.movers.append((obj, motion))
        return obj

    def act(self, motion, meshes, turn, size=1.0):
        """Animate an object whose shape changes. turn(t) counts how often it went through the meshes."""
        obj = bpy.data.objects.new("actor", meshes[0])
        obj.scale = (size, size, size)
        self.scene.collection.objects.link(obj)
        self.actors.append((obj, meshes, turn))
        return self.move(obj, motion)

    def sway(self, obj, most=2.0):
        """Let the wind move a plant. most is the usual lean in degrees."""
        rest = obj.rotation_euler.to_quaternion()
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = rest
        reach = 0.6 * max(np.ptp(np.array(obj.bound_box), 0)) * obj.scale[0]
        self.swaying.append((obj, rest, most, reach))
        return obj

    def _blow(self, t):
        """Lean the plants. Gusts travel across the ground, so neighbours move one after another."""
        for obj, rest, most, _ in self.swaying:
            x, y, _ = obj.location
            gust = 0.5 + 0.5 * math.sin(0.09 * x - 0.06 * y - 0.8 * t)
            lean = most * (0.5 * gust + (0.35 + 0.65 * gust) * math.sin(0.55 * x + 0.3 * y - 3.4 * t) + 0.25 * math.sin(1.9 * x - 1.3 * y - 7.1 * t))
            across = most * 0.35 * math.sin(0.8 * x - 0.7 * y - 2.6 * t)
            obj.rotation_quaternion = mathutils.Euler((math.radians(across), math.radians(lean), 0.0)).to_quaternion() @ rest

    def run(self, cars, path, start, speed, gap=0.6, reverse=False):
        """Run linked vehicles along a path. cars is a list of (object, length)."""
        offset = 0.0
        for obj, length in cars:
            middle = offset + length / 2
            offset += length + gap

            def motion(t, middle=middle, length=length):
                s = start + speed * t + (middle if reverse else -middle)
                at, heading = path.pose(s, length * 0.7)
                return at, heading + (180 if reverse else 0)

            self.move(obj, motion)

    def rush(self, way, still):
        """Blur the world as it passes. way is how far it moves during one exposure, in metres."""
        kept = {obj.name for obj in still}
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
        for obj in self.scene.objects:
            if obj.type != "MESH" or obj.name in kept:
                continue
            home = np.array(obj.location)
            for frame, step in ((0, -1), (2, 1)):
                obj.location = tuple(home + np.multiply(way, step))
                obj.keyframe_insert("location", frame=frame)
        self.scene.render.use_motion_blur = True
        self.scene.render.motion_blur_shutter = 1.0
        self.scene.frame_set(1)

    def pose(self, t, shutter=0.0):
        """Put every moving object where it belongs at a time in seconds.

        shutter is how long the film is exposed, in seconds. Objects smear by that much movement.
        """
        if shutter:
            bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
            self.scene.render.use_motion_blur = True
            self.scene.render.motion_blur_shutter = 1.0
        self.time = t
        self._blow(t * self.breeze)
        if self.travel:
            self._carry(t, shutter)
        for tick in self.ticks:
            tick(t)
        for obj, meshes, turn in self.actors:
            obj.data = meshes[int(turn(t) * len(meshes)) % len(meshes)]
        for obj, motion in self.movers:
            state = motion(t)
            obj.hide_render = state is None
            if state is None:
                continue
            around = [motion(t - shutter), motion(t + shutter)] if shutter else [None]
            if any(q is None for q in around):
                around = [state, state] if shutter else [state]
            middle = _turn(state[1])
            for frame, (at, turn) in zip((0, 2), around):
                obj.location = at
                obj.rotation_euler = middle + (_turn(turn) - middle + math.pi) % (2 * math.pi) - math.pi
                if shutter:
                    obj.keyframe_insert("location", frame=frame)
                    obj.keyframe_insert("rotation_euler", frame=frame)
        for obj, lamp in self.flashing:
            obj.hide_render = not lamp.lit(t)
        if shutter:
            self.scene.frame_set(1)

    def _carry(self, t, shutter):
        """Move the lens. travel(t) says where the place it is fixed to has gone.

        That is x, y and z in metres, or those and a heading in degrees, for a lens inside a train.
        """
        camera = self.scene.camera
        if not hasattr(self, "home"):
            self.home, self.facing = self.lens, tuple(camera.rotation_euler)

        def ridden(u):
            state = self.travel(u)
            way, turn = state if len(state) == 2 else (state, 0.0)
            a = math.radians(turn)
            spin = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
            return np.asarray(way, float), spin, a

        for frame, u in ((0, t - shutter), (2, t + shutter)) if shutter else ((1, t),):
            way, spin, a = ridden(u)
            camera.location = way + spin @ np.asarray(self.home.eye, float)
            camera.rotation_euler = (self.facing[0], self.facing[1], self.facing[2] + a)
            if shutter:
                camera.keyframe_insert("location", frame=frame)
                camera.keyframe_insert("rotation_euler", frame=frame)
        way, spin, _ = ridden(t)
        self.lens = replace(self.home, **{k: tuple(way + spin @ np.asarray(getattr(self.home, k), float)) for k in ("eye", "target", "focus")})

    def _reflect(self):
        """Let glossy surfaces see the lamps, which are drawn after rendering and would leave no reflection."""
        shapes = {}
        for lamp in self.lamps:
            key = (lamp.color, round(lamp.power, 2), lamp.size)
            if key not in shapes:
                mesh = bpy.data.meshes.new("reflection")
                ball = bmesh.new()
                bmesh.ops.create_icosphere(ball, subdivisions=2, radius=lamp.size / 2)
                ball.to_mesh(mesh)
                ball.free()
                n = materials.Nodes("reflection")
                mesh.materials.append(n.finish(n.add("Emission", {"Color": lamp.color, "Strength": lamp.power}).outputs[0]))
                shapes[key] = mesh
            obj = bpy.data.objects.new("reflection", shapes[key])
            obj.location, obj.parent = lamp.at, lamp.obj
            obj.visible_camera = obj.visible_diffuse = obj.visible_transmission = obj.visible_volume_scatter = obj.visible_shadow = False
            self.scene.collection.objects.link(obj)
            if lamp.flash is not None:
                self.flashing.append((obj, lamp))

    def _haze(self):
        """Fade far surfaces into the colour of the air, as mist does between a lens and a hill."""
        air = {"color": "#a9bccb", "strength": 0.5, "start": 100.0, "reach": 2500.0, **self.air}
        for material in bpy.data.materials:
            if not material.use_nodes or material.name.startswith("cloud"):
                continue
            n = materials.Nodes.__new__(materials.Nodes)
            n.material, n.tree = material, material.node_tree
            for output in [q for q in n.tree.nodes if q.type == "OUTPUT_MATERIAL" and q.inputs[0].links]:
                surface = output.inputs[0].links[0].from_socket
                far = n.math("MAXIMUM", n.math("SUBTRACT", n.add("CameraData").outputs["View Distance"], air["start"]), 0.0)
                share = n.math("SUBTRACT", 1.0, n.math("EXPONENT", n.math("DIVIDE", far, -air["reach"])))
                share = n.math("MULTIPLY", share, n.add("LightPath").outputs["Is Camera Ray"])
                veil = n.add("Emission", {"Color": materials.rgb(air["color"]), "Strength": air["strength"]}).outputs[0]
                n.tree.links.new(n.add("MixShader", {0: share, 1: surface, 2: veil}).outputs[0], output.inputs[0])

    def _portal(self, data):
        """Bend the rays of an ordinary camera into those of the tilt-shift lens.

        This is lens.osl written as a material, because graphics cards other than NVIDIA's cannot run OSL. A pane in
        front of the camera reads from each ray which pixel and which spot on the lens it belongs
        to, and sends it on in the direction the tilted lens would. Returns the pane's dimming.
        """
        lens = self.lens
        right, up, forward = (tuple(float(v) for v in way) for way in lens.basis())
        normal, distance = lens.plane()
        near, focus, small = 1.0, 2.0, 0.1
        data.type, data.sensor_fit, data.lens_unit = "PERSP", "VERTICAL", "MILLIMETERS"
        data.sensor_height = 24.0
        data.lens = 12.0 / math.tan(math.radians(lens.field / 2))
        data.shift_x, data.shift_y = lens.shift[0] / 2, lens.shift[1] / 2
        data.clip_start = 0.01
        data.dof.use_dof, data.dof.focus_distance = True, focus
        data.dof.aperture_fstop, data.dof.aperture_blades = data.lens / 1000 / (2 * small), 0

        n = materials.Nodes("lens")

        def vector(operation, a, b=None, scale=None):
            node = n.add("VectorMath", operation=operation)
            for slot, value in ((0, a), (1, b), (3, scale)):
                if isinstance(value, bpy.types.NodeSocket):
                    n.tree.links.new(value, node.inputs[slot])
                elif value is not None:
                    node.inputs[slot].default_value = value
            return node.outputs["Value" if operation in ("DOT_PRODUCT", "LENGTH") else "Vector"]

        def split(a):
            return n.add("SeparateXYZ", {"Vector": a}).outputs

        def join(x, y, z):
            return n.add("CombineXYZ", {"X": x, "Y": y, "Z": z}).outputs[0]

        def local(a):
            return join(*(vector("DOT_PRODUCT", a, axis) for axis in (right, up, forward)))

        geometry = n.add("NewGeometry").outputs
        hit = local(vector("SUBTRACT", geometry["Position"], tuple(lens.eye)))
        way = local(vector("SCALE", geometry["Incoming"], scale=-1.0))
        way = vector("SCALE", way, scale=n.math("DIVIDE", 1.0, split(way)[2]))
        spot = vector("SUBTRACT", hit, vector("SCALE", way, scale=near))
        pixel = vector("SCALE", vector("ADD", spot, vector("SCALE", way, scale=focus)), scale=1 / focus)
        spot = vector("MULTIPLY", spot, (1 / small, 1 / small, 0.0))
        far = vector("LENGTH", spot)
        spot = vector("SCALE", spot, scale=lens.aperture)
        facing = n.math("DIVIDE", vector("DOT_PRODUCT", pixel, tuple(float(v) for v in normal)), distance)
        bent = vector("SUBTRACT", pixel, vector("SCALE", spot, scale=facing))
        bent = vector("SCALE", bent, scale=n.math("DIVIDE", 1.0, split(bent)[2]))
        start = vector("ADD", spot, vector("SCALE", bent, scale=near + 0.01))

        def world(a):
            x, y, z = split(a)
            return vector("ADD", vector("ADD", vector("SCALE", right, scale=x), vector("SCALE", up, scale=y)), vector("SCALE", forward, scale=z))

        dim = 1 / (1 + lens.ring)
        level = n.math("ADD", (1 - lens.ring) * dim, n.math("MULTIPLY", n.math("MULTIPLY", far, far), 2 * lens.ring * dim))
        color = n.add("CombineColor", {"Red": level, "Green": level, "Blue": level}).outputs[0]
        portal = n.add("BsdfRayPortal", {"Color": color, "Position": vector("ADD", world(start), tuple(lens.eye)), "Direction": vector("NORMALIZE", world(bent))})
        n.finish(portal.outputs[0])
        eye, r, u, f = (np.array(v, float) for v in (lens.eye, right, up, forward))
        mesh = bpy.data.meshes.new("lens")
        mesh.from_pydata([tuple(eye + f * near + r * x + u * y) for x, y in ((-3, -3), (3, -3), (3, 3), (-3, 3))], [], [(0, 1, 2, 3)])
        mesh.materials.append(n.material)
        pane = bpy.data.objects.new("lens pane", mesh)
        pane.visible_diffuse = pane.visible_glossy = pane.visible_transmission = pane.visible_volume_scatter = pane.visible_shadow = False
        pane.hide_viewport = True
        self.scene.collection.objects.link(pane)
        return dim

    def mount(self, width, height, portal=False):
        """Create the Blender camera for the lens. portal makes one that also runs on Apple graphics."""
        self._reflect()
        if self.air:
            self._haze()
        lens = self.lens
        right, up, forward = lens.basis()
        data = bpy.data.cameras.new("lens")
        obj = bpy.data.objects.new("lens", data)
        obj.matrix_world = mathutils.Matrix(np.r_[np.c_[right, up, -forward, lens.eye], [[0, 0, 0, 1]]].tolist())
        self.scene.collection.objects.link(obj)
        self.scene.camera = obj
        data.clip_end = 100000
        self.scene.render.engine = "CYCLES"
        if lens.plain or (portal and not lens.tilt and not lens.swing):
            data.type, data.sensor_fit, data.lens_unit = "PERSP", "VERTICAL", "MILLIMETERS"
            data.sensor_height = 24.0
            data.lens = 12.0 / math.tan(math.radians(lens.field / 2))
            data.shift_x, data.shift_y = lens.shift[0] / 2, lens.shift[1] / 2
            data.dof.use_dof = lens.aperture > 0
            data.dof.focus_distance = float(np.subtract(lens.focus, lens.eye) @ forward)
            data.dof.aperture_fstop = data.lens / 1000 / max(2 * lens.aperture, 1e-6)
            data.dof.aperture_blades = 9
            return data
        if portal:
            self.dim = self._portal(data)
            return data
        data.type = "CUSTOM"
        data.custom_mode = "INTERNAL"
        text = bpy.data.texts.new("lens.osl")
        text.write(LENS_SOURCE.read_text(encoding="utf-8"))
        data.custom_shader = text
        data.clip_end = 100000
        normal, distance = lens.plane()
        self.scene.render.engine = "CYCLES"
        self.scene.cycles.shading_system = True
        values = {"half_height": math.tan(math.radians(lens.field / 2)), "aspect": width / height, "shift_x": lens.shift[0], "shift_y": lens.shift[1], "plane_normal": tuple(normal), "plane_distance": distance, "aperture": lens.aperture, "ring": lens.ring}
        self._compile(data)
        for name, value in values.items():
            data.cycles_custom[name] = value
        data.update_tag()
        return data

    @staticmethod
    def _compile(data):
        import sys

        import cycles.osl

        problems = []
        ok, _, code, digest = cycles.osl.update_internal_script(lambda kind, text: problems.append(text), data.custom_shader)
        if not ok:
            sys.exit("The lens program failed to compile: " + "; ".join(problems))
        data.custom_bytecode, data.custom_bytecode_hash = code, digest

    def moving_region(self, width, height, sharp=None):
        """Return the pixel box that moving objects and their shadows can touch.

        sharp keeps only what blurs by fewer pixels than that.
        """
        bpy.context.view_layer.update()
        corners = []
        for obj, _ in self.movers:
            if obj.hide_render:
                continue
            for part in (obj, *obj.children_recursive):
                if part.type != "MESH" or part.name.startswith("reflection"):
                    continue
                box = np.array([part.matrix_world @ mathutils.Vector(c) for c in part.bound_box])
                if sharp is not None:
                    steps = np.linspace(0, 1, 25)[:, None, None]
                    near, away = box[:4], box[4:]
                    corners.extend(near + (away - near) * steps)
                    continue
                corners.append(box)
                if self.lamps or self.mirror:
                    corners.append(box * (1, 1, -1) + (0, 0, 2 * box[:, 2].min()))
                if self.sun_direction is not None:
                    drop = (box[:, 2:] - self.floor) / max(self.sun_direction[2], 0.05)
                    corners.append(box - np.maximum(drop, 0) * self.sun_direction)
        if self.swaying:
            corners.extend(np.array([obj.location]) + np.array([(a * r, b * r, c * r) for a in (-1, 1) for b in (-1, 1) for c in (0, 1.6)]) for obj, _, _, r in self.swaying)
        if not corners:
            return None
        points = np.concatenate(corners)
        xy, blur, depth = self.lens.project(points, width, height)
        seen = depth > 0.1
        if sharp is not None:
            seen &= blur < sharp
        if not seen.any():
            return None
        margin = blur[seen] + 0.02 * height
        low = (xy[seen] - margin[:, None]).min(0)
        high = (xy[seen] + margin[:, None]).max(0)
        x0, y0 = np.clip(np.floor(low), 0, (width, height)).astype(int)
        x1, y1 = np.clip(np.ceil(high), 0, (width, height)).astype(int)
        return None if x1 - x0 < 4 or y1 - y0 < 4 else (int(x0), int(y0), int(x1), int(y1))
