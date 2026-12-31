"""Build an editable Blender scene of a dining hall from measurements of one video frame.

The clip has almost no camera motion, so the camera is solved from the vanishing
point of the room and an assumed eye height of 1.75 m. Everything outside the
frame, and the back of every object, is inferred.
"""

import argparse
import math
import random
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent
FOCAL = 1500
WIDTH, HEIGHT = 1080, 1920
VANISHING = (548, 1185)
EYE = 1.75
LEFT, RIGHT, NEAR, FAR = -6.5, 1.98, -1.5, 15.76
RIDGE_X, RIDGE_Z, EAVE_Z = -0.62, 5.09, 4.11
LEFT_SLOPE = 0.2
RNG = random.Random(7)


def material(name, color, rough=0.6, metal=0.0, glow=0.0, grain=0.0):
    """Create a material, with optional wood grain or emission."""
    result = bpy.data.materials.new(name)
    nodes, links = result.node_tree.nodes, result.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = rough
    shader.inputs["Metallic"].default_value = metal
    if glow:
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = glow
    if grain:
        coordinates = nodes.new("ShaderNodeNewGeometry")
        mapping = nodes.new("ShaderNodeMapping")
        noise = nodes.new("ShaderNodeTexNoise")
        ramp = nodes.new("ShaderNodeValToRGB")
        mapping.inputs["Scale"].default_value = (2, 2, 22)
        noise.inputs["Scale"].default_value = 3
        noise.inputs["Detail"].default_value = 6
        ramp.color_ramp.elements[0].position = 0.3
        ramp.color_ramp.elements[1].position = 0.7
        ramp.color_ramp.elements[0].color = (*(c * (1 - grain) for c in color), 1)
        ramp.color_ramp.elements[1].color = (*color, 1)
        links.new(coordinates.outputs["Position"], mapping.inputs["Vector"])
        links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    return result


def panel_material():
    """Create the red lamp panel, brightest where the bulb sits behind it."""
    result = material("Red_panel", (0.16, 0.012, 0.012), 0.4)
    nodes, links = result.node_tree.nodes, result.node_tree.links
    shader = nodes["Principled BSDF"]
    coordinates = nodes.new("ShaderNodeTexCoord")
    offset = nodes.new("ShaderNodeVectorMath")
    offset.operation = "DISTANCE"
    offset.inputs[1].default_value = (0.5, 0.5, 0.5)
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.1
    ramp.color_ramp.elements[0].color = (1, 0.12, 0.03, 1)
    ramp.color_ramp.elements[1].position = 0.62
    ramp.color_ramp.elements[1].color = (0.06, 0.003, 0.004, 1)
    links.new(coordinates.outputs["Generated"], offset.inputs[0])
    links.new(offset.outputs["Value"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 1.3
    return result


def add_mesh(name, vertices, faces, surface, smooth=False):
    """Add a mesh object to the scene."""
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.materials.append(surface)
    if smooth:
        data.polygons.foreach_set("use_smooth", [True] * len(data.polygons))
    data.update()
    item = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(item)
    return item


def box(name, low, high, surface):
    """Add an axis-aligned box between two corners."""
    vertices = [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return add_mesh(name, vertices, faces, surface)


def beam(name, start, end, size, surface):
    """Add a square timber between two points."""
    start, end = Vector(start), Vector(end)
    half, length = size / 2, (end - start).length
    item = box(name, (-half, -half, 0), (half, half, length), surface)
    turn = (end - start).to_track_quat("Z", "Y").to_matrix().to_4x4()
    item.matrix_world = Matrix.Translation(start) @ turn
    return item


def lathe(name, profile, surface, origin=(0, 0, 0), steps=32):
    """Spin a radius and height profile around the vertical axis."""
    vertices = [
        (r * math.cos(math.tau * s / steps), r * math.sin(math.tau * s / steps), z)
        for r, z in profile
        for s in range(steps)
    ]
    faces = [
        (i * steps + s, i * steps + (s + 1) % steps, (i + 1) * steps + (s + 1) % steps, (i + 1) * steps + s)
        for i in range(len(profile) - 1)
        for s in range(steps)
    ]
    item = add_mesh(name, vertices, faces, surface, smooth=True)
    item.location = origin
    return item


def duct(name, start, end, radius, surface):
    """Add a spiral duct with a raised seam every 25 cm."""
    start, end = Vector(start), Vector(end)
    length = (end - start).length
    profile = [(0.001, 0)]
    position = 0
    while position < length - 0.25:
        profile += [(radius, position), (radius, position + 0.243), (radius + 0.004, position + 0.247)]
        position += 0.25
    profile += [(radius, length), (0.001, length)]
    item = lathe(name, profile, surface, steps=40)
    item.modifiers.new("Seams", "EDGE_SPLIT").split_angle = math.radians(25)
    turn = (end - start).to_track_quat("Z", "Y").to_matrix().to_4x4()
    item.matrix_world = Matrix.Translation(start) @ turn
    return item


def arch(left, right, bottom, top, rise):
    """Return the outline of an opening with a curved top."""
    middle, half = (left + right) / 2, (right - left) / 2
    curve = [
        (middle + half * math.cos(math.pi * i / 16), top - rise + rise * math.sin(math.pi * i / 16))
        for i in range(17)
    ]
    return [(left, bottom), (right, bottom), *curve]


def slab(name, outlines, matrix, depth, surface):
    """Extrude an outline with holes and place it with a matrix."""
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "2D"
    curve.fill_mode = "BOTH"
    curve.extrude = depth / 2
    for outline in outlines:
        spline = curve.splines.new("POLY")
        spline.points.add(len(outline) - 1)
        for control, (u, v) in zip(spline.points, outline):
            control.co = (u, v, 0, 1)
        spline.use_cyclic_u = True
    temporary = bpy.data.objects.new(name, curve)
    data = bpy.data.meshes.new_from_object(temporary)
    bpy.data.objects.remove(temporary)
    data.materials.clear()
    data.materials.append(surface)
    item = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(item)
    item.matrix_world = matrix
    return item


def end_plane(y):
    """Map outline coordinates to a wall facing the camera."""
    return Matrix.Translation((0, y, 0)) @ Matrix.Rotation(math.pi / 2, 4, "X")


def side_plane(x):
    """Map outline coordinates to a wall along the hall."""
    return Matrix(((0, 0, 1, x), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def window(name, outline, plane, surface, columns, rows):
    """Add a frame and glazing bars that fill an arched opening."""
    us, vs = [p[0] for p in outline], [p[1] for p in outline]
    left, right, low, high = min(us), max(us), min(vs), max(vs)
    middle, centre = (left + right) / 2, (low + high) / 2
    inner = [(middle + (u - middle) * 0.88, centre + (v - centre) * 0.94) for u, v in outline]
    slab(f"{name}_frame", [outline, inner], plane, 0.07, surface)
    for i in range(1, columns):
        u = left + (right - left) * i / columns
        top = high - 0.05
        slab(f"{name}_mullion_{i}", [[(u - 0.015, low), (u + 0.015, low), (u + 0.015, top), (u - 0.015, top)]], plane, 0.04, surface)
    for i in range(1, rows):
        v = low + (high - low) * i / rows
        slab(f"{name}_bar_{i}", [[(left, v - 0.012), (right, v - 0.012), (right, v + 0.012), (left, v + 0.012)]], plane, 0.04, surface)


def chair(name, x, y, facing, mats):
    """Add a shell chair; facing is 1 when the sitter looks down the hall."""
    steps, rows = 28, 7
    vertices = []
    for row in range(rows):
        t = row / (rows - 1)
        for s in range(steps):
            angle = math.tau * s / steps
            back = max(0.0, -math.sin(angle)) ** 0.55
            top = 0.60 + 0.20 * back
            radius = 0.17 + 0.09 * math.sin(t * math.pi / 2)
            vertices.append((radius * 1.02 * math.cos(angle), radius * math.sin(angle), 0.43 + (top - 0.43) * t))
    faces = [
        (r * steps + s, r * steps + (s + 1) % steps, (r + 1) * steps + (s + 1) % steps, (r + 1) * steps + s)
        for r in range(rows - 1)
        for s in range(steps)
    ]
    faces.append(tuple(reversed(range(steps))))
    shell = add_mesh(name, vertices, faces, mats["white"], smooth=True)
    thickness = shell.modifiers.new("Shell", "SOLIDIFY")
    thickness.thickness = 0.012
    shell.location = (x, y, 0)
    shell.rotation_euler.z = (0 if facing > 0 else math.pi) + RNG.uniform(-0.12, 0.12)
    for i, (dx, dy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        leg = beam(f"{name}_leg_{i}", (dx * 0.21, dy * 0.2, 0), (dx * 0.12, dy * 0.12, 0.44), 0.028, mats["oak"])
        leg.parent = shell


def table(name, y, left, right, mats):
    """Add a table with a planked top, trestle legs and a rail."""
    for i in range(4):
        low = y - 0.28 + i * 0.14
        box(f"{name}_top_{i}", (left, low, 0.715), (right, low + 0.138, 0.75), mats["table"])
    for side, x in (("L", left + 0.42), ("R", right - 0.3)):
        for dy in (-0.2, 0.2):
            box(f"{name}_leg_{side}_{'N' if dy < 0 else 'F'}", (x - 0.04, y + dy - 0.03, 0), (x + 0.04, y + dy + 0.03, 0.715), mats["table"])
        box(f"{name}_foot_{side}", (x - 0.03, y - 0.2, 0.55), (x + 0.03, y + 0.2, 0.62), mats["table"])


def poinsettia(name, x, y, petals, mats):
    """Add a potted plant on a runner."""
    box(f"{name}_runner", (x - 0.2, y - 0.14, 0.751), (x + 0.2, y + 0.14, 0.754), mats["runner"])
    rings = [(0.001, 0)] + [(0.062 + 0.004 * (i % 2), i * 0.012) for i in range(11)] + [(0.05, 0.12)]
    lathe(f"{name}_basket", rings, mats["basket"], (x, y, 0.755))
    for part, count, radius, base, surface in (("leaves", 16, 0.10, 0.88, mats["leaf"]), ("petals", 42, 0.085, 0.94, petals)):
        vertices, faces = [], []
        for i in range(count):
            angle, lift = RNG.uniform(0, math.tau), RNG.uniform(-0.2, 0.9)
            distance = RNG.uniform(0, 0.5) * radius
            direction = Vector((math.cos(angle) * math.cos(lift), math.sin(angle) * math.cos(lift), math.sin(lift)))
            across = Vector((-math.sin(angle), math.cos(angle), 0)) * 0.022
            root = Vector((math.cos(angle) * distance, math.sin(angle) * distance, base + RNG.uniform(0, 0.06)))
            middle, tip = root + direction * radius * 0.5, root + direction * radius
            start = len(vertices)
            vertices += [root, middle + across, tip, middle - across]
            faces.append((start, start + 1, start + 2, start + 3))
        item = add_mesh(f"{name}_{part}", vertices, faces, surface)
        item.location = (x, y, 0)


def spray(name, centres, count, length, surface):
    """Add needle foliage around a list of points."""
    vertices, faces = [], []
    for centre, spread in centres:
        for _ in range(count):
            direction = Vector([RNG.gauss(0, 1) for _ in range(3)]).normalized()
            root = Vector(centre) + direction * spread * RNG.random()
            across = direction.orthogonal().normalized() * 0.008
            start = len(vertices)
            vertices += [root - across, root + across, root + direction * length]
            faces.append((start, start + 1, start + 2))
    return add_mesh(name, vertices, faces, surface)


def light(name, kind, position, power, color, size=0.2, rotation=None):
    """Add a light."""
    data = bpy.data.lights.new(name, kind)
    data.energy, data.color = power, color
    if kind == "AREA":
        data.shape, data.size, data.size_y = "RECTANGLE", size, size * 1.6
    else:
        data.shadow_soft_size = size
    item = bpy.data.objects.new(name, data)
    item.location = position
    if rotation:
        item.rotation_euler = rotation
    bpy.context.scene.collection.objects.link(item)


def roof_height(x):
    """Return the ceiling height at a position across the hall."""
    if x > RIDGE_X:
        return RIDGE_Z - (x - RIDGE_X) * (RIDGE_Z - EAVE_Z) / (RIGHT - RIDGE_X)
    return RIDGE_Z - (RIDGE_X - x) * LEFT_SLOPE


def build_shell(mats):
    """Add the floor, walls, windows, door and ceiling."""
    box("Floor", (LEFT, NEAR, -0.1), (RIGHT + 0.4, FAR + 0.3, 0), mats["floor"])
    profile = [(LEFT, 0), (RIGHT, 0), (RIGHT, EAVE_Z), (RIDGE_X, RIDGE_Z), (LEFT, roof_height(LEFT))]
    scale = 1.129
    upper = [arch(l * scale, r * scale, 2.73, 3.82, 0.2) for l, r in ((-3.2, -2.55), (-2.28, -1.69), (-1.49, -0.92), (-0.74, -0.17), (0.03, 0.61))]
    door = arch(-0.47, 0.28, 0.02, 2.0, 0.34)
    slab("Wall_end", [profile, *upper, door], end_plane(FAR + 0.15), 0.3, mats["plaster"])
    for i, outline in enumerate(upper):
        window(f"Window_end_{i}", outline, end_plane(FAR + 0.12), mats["frame"], 3, 3)
    window("Door", door, end_plane(FAR + 0.1), mats["frame"], 3, 4)
    box("Door_panel", (-0.45, FAR + 0.06, 0.02), (0.26, FAR + 0.12, 0.85), mats["frame"])
    box("Door_notice", (-0.28, FAR + 0.03, 0.45), (0.1, FAR + 0.05, 0.75), mats["paper"])
    sides = [arch(l, r, 1.4, 3.54, 0.6) for l, r in ((3.9, 5.15), (7.2, 8.45), (10.4, 11.6), (13.55, 14.8))]
    outline = [(NEAR, 0), (FAR, 0), (FAR, EAVE_Z), (NEAR, EAVE_Z)]
    slab("Wall_right", [outline, *sides], side_plane(RIGHT + 0.2), 0.4, mats["plaster"])
    for i, hole in enumerate(sides):
        window(f"Window_right_{i}", hole, side_plane(RIGHT + 0.3), mats["frame"], 3, 5)
    box("Wall_left", (LEFT - 0.2, NEAR, 0), (LEFT, FAR, roof_height(LEFT)), mats["plaster"])
    slab("Wall_near", [profile], end_plane(NEAR - 0.1), 0.2, mats["plaster"])
    for side, start, end in (("right", RIDGE_X, RIGHT + 0.05), ("left", LEFT, RIDGE_X)):
        count = round((end - start) / 0.11)
        for i in range(count):
            a, b = (start + (end - start) * (i + k) / count for k in (0, 0.955))
            za, zb = roof_height(a), roof_height(b)
            points = [(x, y, z + lift) for lift in (0, 0.03) for x, z in ((a, za), (b, zb)) for y in (NEAR, FAR)]
            faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
            add_mesh(f"Ceiling_{side}_board_{i:02}", points, faces, RNG.choice(mats["boards"]))
        points = [(x, y, roof_height(x) + 0.035) for x in (start, end) for y in (NEAR, FAR)]
        add_mesh(f"Ceiling_{side}_backing", points, [(0, 1, 3, 2)], mats["dark"])
    box("Backdrop_end", (-14, FAR + 7, -1), (12, FAR + 7.1, 2.4), mats["garden"])
    box("Backdrop_right", (RIGHT + 6, -8, -1), (RIGHT + 6.1, 30, 2.2), mats["garden"])


def build_structure(mats):
    """Add the timber frames, ducts and pendant lamps."""
    box("Ridge_beam", (RIDGE_X - 0.09, NEAR, RIDGE_Z - 0.26), (RIDGE_X + 0.09, FAR, RIDGE_Z - 0.03), mats["timber"])
    for i, y in enumerate((6.9, 10.0, 13.2)):
        x = -2.54
        box(f"Post_{i}", (x - 0.09, y - 0.09, 0), (x + 0.09, y + 0.09, roof_height(x)), mats["timber"])
        beam(f"Brace_right_{i}", (x, y, 3.2), (RIDGE_X - 0.12, y, 4.85), 0.13, mats["timber"])
        beam(f"Brace_left_{i}", (x, y, 3.2), (x - 1.2, y, 4.35), 0.12, mats["timber"])
        box(f"Tie_{i}", (-5, y - 0.05, 4.32), (0.15, y + 0.05, 4.47), mats["timber"])
    duct("Duct_right", (1.68, 4.15, 3.78), (1.68, FAR, 3.78), 0.2, mats["steel"])
    duct("Duct_left", (-1.7, 1, 3.9), (-1.7, 12, 3.9), 0.17, mats["steel"])
    duct("Duct_cross", (-5, 4.15, 3.86), (1.88, 4.15, 3.86), 0.19, mats["steel"])
    for i in range(12):
        y = 4.9 + i * 0.9
        vent = box(f"Duct_right_vent_{i}", (-0.208, y, -0.06), (-0.19, y + 0.4, 0.06), mats["dark"])
        vent.location = (1.68, 0, 3.78)
        vent.rotation_euler.y = -math.pi / 4
    for i, (y, lit) in enumerate(((2.56, False), (5.9, True), (8.4, True), (11.2, False), (14.0, True))):
        profile = [(0.02, 0.1), (0.05, 0.09), (0.12, 0.06), (0.19, 0.012), (0.215, 0)]
        lathe(f"Pendant_{i}_shade", profile, mats["shade"], (-0.14, y, 3.9))
        beam(f"Pendant_{i}_cord", (-0.14, y, 4.0), (-0.14, y, roof_height(-0.14)), 0.012, mats["dark"])
        bulb = [(0.001, 0), (0.03, 0.012), (0.04, 0.04), (0.02, 0.08)]
        lathe(f"Pendant_{i}_bulb", bulb, mats["bulb"] if lit else mats["shade"], (-0.14, y, 3.91))
        if lit:
            lathe(f"Pendant_{i}_diffuser", [(0.001, 0), (0.2, 0.004)], mats["bulb"], (-0.14, y, 3.9))
            light(f"Pendant_{i}_light", "POINT", (-0.14, y, 3.8), 45, (1, 0.8, 0.55), 0.15)


def build_right_wall(mats):
    """Add the stepped cladding, lamps and lanterns on the window wall."""
    windows = ((3.9, 5.15), (7.2, 8.45), (10.4, 11.6), (13.55, 14.8))
    for row in range(17):
        low = row * 0.145
        spans = [(NEAR, FAR)]
        if low + 0.14 > 1.38:
            step = (row % 3) * 0.13 + max(0, row - 12) * 0.12
            edges = [NEAR - 1, *[edge for pair in windows for edge in pair], FAR]
            spans = [(a + 0.06 + step, b - 0.06 - step) for a, b in zip(edges[::2], edges[1::2])]
        for part, (start, end) in enumerate(spans):
            position = start
            while position < end - 0.05:
                stop = min(end, position + RNG.uniform(0.9, 2.4))
                depth = RNG.uniform(0.02, 0.045)
                box(f"Cladding_right_{row:02}_{part}_{position:.1f}", (RIGHT - depth, position, low), (RIGHT, stop - 0.006, low + 0.14), RNG.choice(mats["cladding"]))
                position = stop
    for i, y in enumerate((6.1, 9.5, 12.75)):
        box(f"Red_panel_{i}", (RIGHT - 0.14, y - 0.2, 1.42), (RIGHT - 0.12, y + 0.2, 2.15), mats["red_panel"])
        light(f"Red_panel_{i}_light", "POINT", (RIGHT - 0.07, y, 1.8), 5, (1, 0.45, 0.2), 0.04)
    for i, y in enumerate((7.8, 10.95, 14.1)):
        lathe(f"Window_lamp_{i}_shade", [(0.11, 0), (0.1, 0.22)], mats["lamp"], (RIGHT + 0.08, y, 2.02))
        beam(f"Window_lamp_{i}_stem", (RIGHT + 0.08, y, 1.4), (RIGHT + 0.08, y, 2.1), 0.02, mats["steel"])
        light(f"Window_lamp_{i}_light", "POINT", (RIGHT + 0.08, y, 2.13), 8, (1, 0.75, 0.45), 0.06)
        for k in range(4):
            dx, dy = ((-1, -1), (1, -1), (-1, 1), (1, 1))[k]
            base = (RIGHT + 0.06, y - 0.5)
            beam(f"Lantern_{i}_post_{k}", (base[0] + dx * 0.07, base[1] + dy * 0.07, 1.4), (base[0] + dx * 0.07, base[1] + dy * 0.07, 1.7), 0.015, mats["dark"])
        lathe(f"Lantern_{i}_roof", [(0.12, 0), (0.05, 0.08), (0.001, 0.1)], mats["dark"], (*base, 1.7), 4)


def build_end_wall(mats):
    """Add the stepped number plate displays."""
    index = 0
    for row in range(15):
        z = 0.12 + row * 0.155
        for left, right in ((-2.75, -0.62 - row * 0.105), (0.62 + (max(0, row - 3) * 0.16 if row < 8 else 0.62), RIGHT - 0.03)):
            if right - left < 0.2 or (left > 0 and row > 12):
                continue
            right -= RNG.uniform(0, 0.12) if left < 0 else 0
            box(f"Plate_board_{index}", (left, FAR - 0.04, z), (right, FAR, z + 0.148), RNG.choice(mats["cladding"]))
            x = left + RNG.uniform(0.02, 0.1)
            while x + 0.34 < right and row > 1:
                if RNG.random() < 0.95:
                    box(f"Number_plate_{index}_{x:.2f}", (x, FAR - 0.05, z + 0.03), (x + 0.32, FAR - 0.041, z + 0.12), RNG.choice(mats["plates"]))
                    box(f"Number_plate_text_{index}_{x:.2f}", (x + 0.05, FAR - 0.052, z + 0.055), (x + 0.27, FAR - 0.0505, z + 0.095), mats["dark"])
                x += RNG.uniform(0.34, 0.42)
            index += 1
    box("Red_panel_end", (-2.55, FAR - 0.16, 1.45), (-2.15, FAR - 0.14, 2.15), mats["red_panel"])
    light("Red_panel_end_light", "POINT", (-2.35, FAR - 0.09, 1.8), 5, (1, 0.45, 0.2), 0.04)
    box("Exit_sign", (-0.18, FAR - 0.06, 2.32), (0.06, FAR - 0.02, 2.42), mats["exit"])
    box("Notice_end", (0.62, FAR - 0.02, 1.15), (0.95, FAR - 0.005, 1.4), mats["paper"])
    for i, (width, z) in enumerate(((0.36, 0), (0.33, 0.21), (0.28, 0.4))):
        box(f"Suitcase_{i}", (-1.95 - width, 14.7, z), (-1.95 + width, 15.1, z + 0.19), mats["leather"])
    tiers = [((-1.95, 14.9, 0.68 + i * 0.075), 0.27 * (1 - i / 12)) for i in range(12)]
    spray("Christmas_tree", tiers, 260, 0.06, mats["leaf"])


def build_bar(mats):
    """Add the clad bar with its counter, screen, flags and garland."""
    front, near, far = -2.8, 8.5, 13.9
    for row in range(19):
        low = row * 0.147
        if 1.0 < low < 1.17:
            continue
        x = front if low < 1.1 else front - 0.08
        position = near
        while position < far - 0.05:
            stop = min(far, position + RNG.uniform(1, 2.6))
            box(f"Bar_board_{row:02}_{position:.1f}", (x - 0.03, position, low), (x + RNG.uniform(0, 0.012), stop - 0.006, low + 0.142), RNG.choice(mats["cladding"]))
            position = stop
        box(f"Bar_side_{row:02}", (-5.5, near - 0.03, low), (x, near, low + 0.142), RNG.choice(mats["cladding"]))
    box("Bar_body", (-5.5, near, 0), (front - 0.34, far, 2.78), mats["dark"])
    box("Bar_counter", (front - 0.4, near - 0.05, 1.03), (front + 0.12, far, 1.08), mats["counter"])
    box("Bar_screen", (front - 0.09, 9.2, 1.35), (front - 0.04, 10.2, 1.95), mats["dark"])
    light("Bar_light", "POINT", (-3.3, 7.9, 2.6), 40, (1, 0.6, 0.2), 0.1)
    for i in range(24):
        position = (front + 0.03, near + 0.4 + i * 0.22 + RNG.uniform(-0.05, 0.05), 1.08)
        height = RNG.uniform(0.08, 0.2)
        lathe(f"Counter_item_{i}", [(0.001, 0), (0.035, 0), (0.035, height * 0.7), (0.012, height)], RNG.choice(mats["bottles"]), position, 12)
    garland = [((front - 0.05, near + i * 0.108, 2.8 + 0.07 * math.sin(i * 0.9)), 0.06) for i in range(50)]
    spray("Garland", garland, 90, 0.07, mats["leaf"])
    for i in range(0, 50, 3):
        lathe(f"Garland_light_{i:02}", [(0.001, 0), (0.012, 0.012), (0.001, 0.024)], mats["bulb"], (front + 0.01, near + i * 0.108, 2.8), 8)
    for i, y in enumerate((8.0, 8.35)):
        base = Vector((front + 0.05, y, 1.45))
        beam(f"Flag_{i}_pole", base - Vector((0, 0, 0.4)), base + Vector((0.18, 0, 0.42)), 0.012, mats["timber"])
        for band, surface in enumerate((mats["flag_red"], mats["paper"], mats["flag_red"])):
            left = base.x + 0.0 + band * 0.09
            box(f"Flag_{i}_band_{band}", (left, y - 0.004, 1.42), (left + 0.09, y + 0.004, 1.8), surface)
    for i, y in enumerate((9.0, 9.9)):
        box(f"Stocking_{i}_leg", (front + 0.02, y, 0.68), (front + 0.06, y + 0.12, 0.95), mats["flag_red"])
        box(f"Stocking_{i}_foot", (front + 0.02, y - 0.1, 0.6), (front + 0.06, y + 0.12, 0.7), mats["flag_red"])
        box(f"Stocking_{i}_cuff", (front + 0.015, y - 0.01, 0.93), (front + 0.07, y + 0.13, 1.0), mats["paper"])
    box("Plinth", (-2.35, 5.3, 0), (-1.93, 5.7, 0.85), mats["white"])


def build_furniture(mats):
    """Add the rows of tables, chairs, a bench, menus and plants."""
    rows = ((2.91, -0.73), (4.47, -0.74), (5.86, -0.62), (7.1, -0.52), (8.5, -0.5), (10.0, -0.5), (11.5, -0.5), (13.0, -0.5))
    for i, (y, left) in enumerate(rows):
        table(f"Table_{i}", y, left, 1.62, mats)
        for k in range(4):
            x = left + 0.14 + k * 0.55
            chair(f"Chair_{i}_far_{k}", x, y + 0.5, -1, mats)
            if i != 1 and not (i == 0 and k == 0):
                chair(f"Chair_{i}_near_{k}", x + (0.05 if i == 0 else 0), y - (0.38 if i == 0 else 0.5), 1, mats)
        petals = mats["petal_white"] if i in (1, 4) else mats["petal_red"]
        poinsettia(f"Plant_{i}", 0.74 if i == 0 else 0.48, y, petals, mats)
        if i in (1, 2, 4, 5):
            for side in range(3):
                card = box(f"Menu_{i}_{side}", (-0.09, -0.052, 0), (0.09, -0.049, 0.27), mats["menu"])
                card.location = (left + 0.18, y, 0.75)
                card.rotation_euler.z = side * math.tau / 3
    box("Bench_top", (-0.6, 3.98, 0.42), (1.62, 4.2, 0.46), mats["table"])
    for x in (-0.3, 1.3):
        box(f"Bench_leg_{x}", (x - 0.03, 4.0, 0), (x + 0.03, 4.18, 0.42), mats["table"])


def build_materials():
    """Create every material, using colours sampled by eye from the frame."""
    return {
        "floor": material("Floor", (0.075, 0.08, 0.088), 0.32),
        "plaster": material("Plaster", (0.72, 0.67, 0.57), 0.9),
        "timber": material("Timber", (0.6, 0.31, 0.1), 0.6, grain=0.35),
        "table": material("Table", (0.62, 0.36, 0.16), 0.24, grain=0.4),
        "oak": material("Oak", (0.4, 0.22, 0.1), 0.5),
        "steel": material("Steel", (0.55, 0.55, 0.53), 0.32, 0.95),
        "white": material("White_shell", (0.78, 0.79, 0.8), 0.4),
        "shade": material("Lamp_shade", (0.85, 0.83, 0.78), 0.4),
        "bulb": material("Bulb", (1, 0.86, 0.62), glow=9),
        "lamp": material("Window_lamp", (1, 0.72, 0.4), glow=3),
        "frame": material("Window_frame", (0.06, 0.03, 0.022), 0.5),
        "dark": material("Dark", (0.02, 0.02, 0.022), 0.5),
        "counter": material("Counter", (0.12, 0.11, 0.1), 0.35),
        "paper": material("Paper", (0.8, 0.8, 0.77), 0.8),
        "menu": material("Menu", (0.35, 0.33, 0.3), 0.3),
        "exit": material("Exit_sign", (0.4, 0.9, 0.65), glow=2),
        "leather": material("Leather", (0.09, 0.055, 0.035), 0.55),
        "leaf": material("Leaf", (0.025, 0.07, 0.025), 0.6),
        "basket": material("Basket", (0.42, 0.27, 0.13), 0.9),
        "runner": material("Runner", (0.45, 0.06, 0.07), 0.9),
        "petal_red": material("Petal_red", (0.42, 0.01, 0.025), 0.6),
        "petal_white": material("Petal_white", (0.8, 0.77, 0.6), 0.6),
        "flag_red": material("Flag_red", (0.6, 0.02, 0.03), 0.8),
        "red_panel": panel_material(),
        "garden": material("Garden", (0.3, 0.42, 0.22), glow=0.9),
        "boards": [material(f"Ceiling_{i}", (0.68 * k, 0.37 * k, 0.13 * k), 0.55, grain=0.3) for i, k in enumerate((0.85, 1, 1.12))],
        "cladding": [material(f"Cladding_{i}", c, 0.85, grain=0.35) for i, c in enumerate(((0.5, 0.41, 0.31), (0.42, 0.35, 0.28), (0.57, 0.46, 0.34), (0.36, 0.31, 0.26)))],
        "plates": [material(f"Plate_{i}", c, 0.4) for i, c in enumerate(((0.75, 0.75, 0.72), (0.8, 0.8, 0.78), (0.8, 0.55, 0.05), (0.12, 0.13, 0.16)))],
        "bottles": [material(f"Bottle_{i}", c, 0.2) for i, c in enumerate(((0.7, 0.68, 0.6), (0.5, 0.06, 0.04), (0.05, 0.12, 0.05), (0.25, 0.12, 0.04)))],
    }


def build_lighting():
    """Add overcast daylight through the windows and fill from the unseen near end."""
    world = bpy.data.worlds.new("Overcast")
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.82, 0.91, 1, 1)
    background.inputs["Strength"].default_value = 2.2
    bpy.context.scene.world = world
    for i, y in enumerate((4.5, 7.8, 11.0, 14.2)):
        light(f"Daylight_right_{i}", "AREA", (RIGHT + 0.6, y, 2.5), 60, (0.82, 0.91, 1), 1.2, (0, math.pi / 2, 0))
    light("Daylight_end", "AREA", (-0.8, FAR + 0.5, 3.3), 70, (0.82, 0.91, 1), 2, (-math.pi / 2, 0, 0))
    light("Fill_near", "AREA", (-0.5, -0.8, 3.2), 110, (1, 0.88, 0.72), 3, (math.radians(65), 0, 0))


def build_camera():
    """Add the camera solved from the vanishing point."""
    data = bpy.data.cameras.new("Video_camera")
    data.sensor_fit, data.sensor_height = "VERTICAL", 36
    data.lens = FOCAL / HEIGHT * 36
    data.clip_start = 0.05
    camera = bpy.data.objects.new("Video_camera", data)
    pitch = math.atan((VANISHING[1] - HEIGHT / 2) / FOCAL)
    yaw = math.atan((VANISHING[0] - WIDTH / 2) / math.hypot(FOCAL, VANISHING[1] - HEIGHT / 2))
    camera.location = (0, 0, EYE)
    camera.rotation_euler = (math.pi / 2 + pitch, 0, yaw)
    scene = bpy.context.scene
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.resolution_x, scene.render.resolution_y = WIDTH, HEIGHT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "scenes" / "hall.blend")
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mats = build_materials()
    build_shell(mats)
    build_structure(mats)
    build_right_wall(mats)
    build_end_wall(mats)
    build_bar(mats)
    build_furniture(mats)
    build_lighting()
    build_camera()
    bpy.context.scene.render.engine = "CYCLES"
    bpy.context.scene.view_settings.view_transform = "AgX"
    bpy.context.scene.view_settings.look = "AgX - Medium High Contrast"
    bpy.context.scene.view_settings.exposure = 0.75
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output), compress=True)
    print(f"{output}: {len(bpy.context.scene.objects)} objects")


if __name__ == "__main__":
    main()
