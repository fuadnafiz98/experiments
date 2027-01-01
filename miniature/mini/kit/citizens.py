"""Realistic clothed people from the Microsoft Rocketbox library, which has the MIT licence.

The first scene that needs a person downloads them and their recorded movements, puts the two
together and keeps the result. Run `python -m mini.kit.citizens` to prepare all of them at once.
"""

import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import bpy
import numpy as np
from PIL import Image

from ..assets import CACHE, image
from ..materials import Nodes

HOME = CACHE / "people" / "rocketbox"
BAKED = HOME / "baked"
SOURCE = "https://raw.githubusercontent.com/microsoft/Microsoft-Rocketbox/master/Assets/"
CAST = {
    "Adults/Female_Adult_05": ("walk_neutral_01", "gestic_talk_neutral_01"),
    "Professions/Business_Male_02": ("walk_neutral_01", "cell_phone_textmessage"),
    "Adults/Male_Adult_07": ("walk_neutral_02", "gestic_talk_relaxed_01"),
    "Adults/Female_Adult_09": ("walk_neutral_02", "idle_neutral_01"),
    "Adults/Male_Adult_12": ("walk_stroll_01", "gestic_talk_neutral_01"),
    "Professions/Business_Female_02": ("walk_neutral_01", "cell_phone_textmessage"),
    "Adults/Male_Adult_10": ("walk_neutral_01", "idle_neutral_01"),
    "Adults/Female_Adult_07": ("walk_stroll_01", "gestic_talk_relaxed_01"),
    "Professions/Business_Male_06": ("walk_neutral_02", "gestic_talk_neutral_01"),
    "Adults/Female_Adult_14": ("walk_neutral_01", "gestic_talk_neutral_01"),
    "Adults/Male_Adult_02": ("walk_stroll_01", "cell_phone_textmessage"),
    "Professions/Construction_Male_07": ("walk_neutral_01", "idle_neutral_01"),
}
WALK_FRAMES = 36
REST_FRAMES = 150
REST_SECONDS = 10.0
RATE = 30
TEXTURE = 1024


def _fetch(path):
    target = HOME / path
    if not target.exists():
        folder = "Animations/" if path.startswith("all_") else "Avatars/"
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", str(part), SOURCE + folder + path], check=True)
        part.replace(target)
    return target


def _load(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=str(_fetch(path)))
    return [o for o in bpy.data.objects if o not in before]


def _movement(name, frames):
    """Return the world matrices of all bones at evenly spaced times, and the seconds they span."""
    folder = "all_animations_max_motextr_xy" if "walk" in name else "all_animations_max_motextr_static"
    rig = next(o for o in _load(f"{folder}/{name}.max.fbx") if o.type == "ARMATURE")
    first, last = rig.animation_data.action.frame_range
    if "walk" not in name:
        last = min(last, first + REST_SECONDS * RATE)
    scene, poses = bpy.context.scene, []
    for k in range(frames):
        when = first + (last - first) * k / frames
        scene.frame_set(int(when), subframe=when % 1)
        root = np.array(rig.matrix_world)
        poses.append({"": root, **{b.name: root @ np.array(b.matrix) for b in rig.pose.bones}})
    scene.frame_set(int(last))
    end = np.array(rig.matrix_world)
    return poses, end[:3, 3] - poses[0][""][:3, 3], (last - first) / RATE


def _turn(m):
    """Return a matrix without its scale."""
    m = m.copy()
    m[:3, :3] /= np.linalg.norm(m[:3, :3], axis=0)
    return m


def _pose(rig, points, weights, pose, tall):
    """Move the points of a person with the bones of a recorded pose.

    The bones turn as recorded but keep the lengths of the person.
    """
    rest = _turn(np.array(rig.matrix_world))
    placed = {"": _turn(pose[""])}
    placed[""][:3, 3] *= tall
    out = np.zeros_like(points)
    home = np.c_[points, np.ones(len(points))]
    for bone in rig.data.bones:
        above = bone.parent.name if bone.parent else ""
        own = _turn(np.array(rig.matrix_world @ bone.matrix_local))
        up = _turn(np.array(rig.matrix_world @ bone.parent.matrix_local)) if bone.parent else rest
        step = np.linalg.inv(up) @ own
        if bone.name in pose and above in pose:
            step[:3, :3] = (np.linalg.inv(_turn(pose[above])) @ _turn(pose[bone.name]))[:3, :3]
        placed[bone.name] = placed[above] @ step
        if bone.name in weights:
            index, share = weights[bone.name]
            out[index] += share[:, None] * (home[index] @ (placed[bone.name] @ np.linalg.inv(own)).T)[:, :3]
    return out


def bake(who):
    """Put a person and their movements together and keep the shapes."""
    walk, stand = CAST[who]
    name = who.split("/")[1]
    kind = "f_" if "Female" in name else "m_"
    objects = _load(f"{who}/Export/{name}.fbx")
    rig = next(o for o in objects if o.type == "ARMATURE")
    body = max((o for o in objects if o.type == "MESH"), key=lambda o: len(o.data.polygons))
    bpy.context.view_layer.update()
    mesh = body.data
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    points = np.c_[points.reshape(-1, 3), np.ones(len(mesh.vertices))] @ np.array(body.matrix_world).T
    points = points[:, :3]
    total = np.zeros(len(points))
    found = {}
    held = np.array([len(v.groups) > 0 for v in mesh.vertices])
    for vertex in mesh.vertices:
        near = vertex.index if held[vertex.index] else np.flatnonzero(held)[np.linalg.norm(points[held] - points[vertex.index], axis=1).argmin()]
        for g in mesh.vertices[int(near)].groups:
            found.setdefault(body.vertex_groups[g.group].name, []).append((vertex.index, g.weight))
            total[vertex.index] += g.weight
    weights = {}
    for bone, pairs in found.items():
        index = np.array([p[0] for p in pairs])
        weights[bone] = index, np.array([p[1] for p in pairs]) / total[index]
    hips = rig.matrix_world.translation.z
    shapes, facts = {}, {}
    for key, clip, frames in (("walk", walk, WALK_FRAMES), ("stand", stand, REST_FRAMES)):
        poses, travel, seconds = _movement(kind + clip, frames)
        tall = hips / np.mean([p[""][2, 3] for p in poses])
        moved = np.array([_pose(rig, points, weights, p, tall) for p in poses])
        travel = travel * (1, 1, 0) * tall
        start = poses[0][""][:3, 3] * (1, 1, 0) * tall
        moved -= start + travel * (np.arange(frames) / frames)[:, None, None]
        shapes[key] = np.stack((-moved[..., 1], moved[..., 0], moved[..., 2] - moved[..., 2].min()), -1).astype(np.float32)
        facts[key] = float(np.linalg.norm(travel)), seconds
    counts = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", counts)
    slots = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", slots)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers[0].uv.foreach_get("vector", uv)
    BAKED.mkdir(parents=True, exist_ok=True)
    maps = []
    for material in mesh.materials:
        photo = next(k.image for k in material.node_tree.nodes if k.type == "TEX_IMAGE" and "_color" in k.image.filepath)
        path = f"{who}/Textures/" + re.split(r"[\\/]", photo.filepath)[-1]
        small = BAKED / (re.sub(r"\W", "_", name + "_" + material.name.split(".")[0]) + ".png")
        with Image.open(_fetch(path)) as picture:
            picture.resize((TEXTURE, TEXTURE), Image.LANCZOS).save(small)
        maps.append(small.name)
    np.savez(BAKED / f"{name}.npz", counts=counts, slots=slots, corners=corners, uv=uv, maps=maps,
             stride=facts["walk"][0], pace=facts["walk"][1], rest=facts["stand"][1], **shapes)
    print(name, len(points), "points,", {k: tuple(round(v, 2) for v in f) for k, f in facts.items()}, flush=True)


@lru_cache(maxsize=None)
def _cloth(name):
    n = Nodes("citizen " + name)
    photo = n.add("TexImage", image=image(BAKED / name))
    see_through = "opacity" in name
    shader = n.add("BsdfPrincipled", {"Base Color": photo.outputs["Color"], "Roughness": 0.75, "Specular IOR Level": 0.3})
    if see_through:
        n.tree.links.new(photo.outputs["Alpha"], shader.inputs["Alpha"])
    return n.finish(shader.outputs[0])


@lru_cache(maxsize=None)
def facts(seed):
    """Return the recorded data of a person, after preparing it the first time."""
    name = list(CAST)[seed % len(CAST)].split("/")[1]
    if not (BAKED / f"{name}.npz").exists():
        home = Path(__file__).resolve().parent.parent.parent
        subprocess.run([sys.executable, "-m", "mini.kit.citizens", name], check=True, cwd=home)
    with np.load(BAKED / f"{name}.npz") as kept:
        return dict(kept)


def _meshes(seed, key):
    data = facts(seed)
    base = bpy.data.meshes.new("citizen")
    starts = np.concatenate(([0], np.cumsum(data["counts"])[:-1])).astype(np.int32)
    base.vertices.add(data[key].shape[1])
    base.loops.add(len(data["corners"]))
    base.polygons.add(len(starts))
    base.loops.foreach_set("vertex_index", data["corners"])
    base.polygons.foreach_set("loop_start", starts)
    base.polygons.foreach_set("material_index", data["slots"])
    base.polygons.foreach_set("use_smooth", np.ones(len(starts), bool))
    base.uv_layers.new(name="UVMap").uv.foreach_set("vector", data["uv"])
    for name in data["maps"]:
        base.materials.append(_cloth(str(name)))
    base.vertices.foreach_set("co", data[key][0].ravel())
    base.update(calc_edges=True)
    made = []
    for shape in data[key]:
        mesh = base.copy()
        mesh.vertices.foreach_set("co", shape.ravel())
        mesh.update()
        made.append(mesh)
    return made


@lru_cache(maxsize=None)
def strides(seed=0):
    """Return the meshes of one person through two paces, facing +x."""
    return _meshes(seed % len(CAST), "walk")


@lru_cache(maxsize=None)
def rests(seed=0):
    """Return the meshes of one person who stands for a while and back again, facing +x."""
    meshes = _meshes(seed % len(CAST), "stand")
    return meshes + meshes[::-1]


def stride(seed=0):
    """Return how many metres a person walks in two paces."""
    return float(facts(seed % len(CAST))["stride"])


def stand_in(part, seed=0, frame=0):
    """Add a standing person to a part, such as a passenger in a tram."""
    data = facts(seed % len(CAST))
    ends = np.cumsum(data["counts"])
    faces, places = np.split(data["corners"], ends[:-1]), np.split(data["uv"].reshape(-1, 2), ends[:-1])
    points = data["stand"][frame]
    for k, name in enumerate(data["maps"]):
        mine = np.flatnonzero(data["slots"] == k)
        if len(mine):
            part.skins.append((len(part.faces), np.concatenate([places[f] for f in mine])))
            part.raw(points, [faces[f] for f in mine], _cloth(str(name)), True)


if __name__ == "__main__":
    for one in CAST:
        if (not sys.argv[1:] or any(word in one for word in sys.argv[1:])) and not (BAKED / f"{one.split('/')[1]}.npz").exists():
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bake(one)
