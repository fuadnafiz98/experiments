"""Download, inspect and render the Blender scenes released with SceneAnything."""

import argparse
import json
import re
import shutil
import urllib.request
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCENES = ROOT / "scenes"
RENDERS = ROOT / "renders"
DATASET = "https://huggingface.co/datasets/yley/SceneAnything/resolve/main/blend"
TREE = "https://huggingface.co/api/datasets/yley/SceneAnything/tree/main/blend"


def remote_scenes():
    """Return the size in bytes of every released scene, keyed by name."""
    with urllib.request.urlopen(TREE, timeout=60) as response:
        entries = json.load(response)
    return {
        Path(entry["path"]).stem: entry["size"]
        for entry in entries
        if entry["path"].endswith(".blend")
    }


def scene_path(name):
    """Return the local path of a scene, rejecting anything but a plain name."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise SystemExit(f"Invalid scene name: {name}")
    return SCENES / f"{name}.blend"


def fetch(name):
    """Download a scene unless it is already present, and return its path."""
    path = scene_path(name)
    if path.exists():
        return path
    SCENES.mkdir(exist_ok=True)
    partial = path.with_suffix(".part")
    print(f"Downloading {name}")
    with urllib.request.urlopen(f"{DATASET}/{name}.blend", timeout=60) as response:
        with partial.open("wb") as output:
            shutil.copyfileobj(response, output, 1 << 20)
        expected = response.headers.get("Content-Length")
    if expected and partial.stat().st_size != int(expected):
        partial.unlink()
        raise SystemExit(f"Download of {name} was incomplete")
    partial.rename(path)
    return path


def open_scene(name):
    """Open a scene with embedded scripts disabled and return the bpy module."""
    path = fetch(name)
    import bpy

    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    return bpy


def point(text):
    """Parse x,y,z in metres."""
    values = tuple(float(value) for value in text.split(","))
    if len(values) != 3:
        raise argparse.ArgumentTypeError("expected x,y,z")
    return values


def place_camera(bpy, position, target):
    """Point the active camera, or a new one, from a position towards a target."""
    from mathutils import Matrix, Vector

    scene = bpy.context.scene
    if scene.camera is None:
        scene.camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        scene.collection.objects.link(scene.camera)
        scene.camera.data.lens = 24
    camera = scene.camera
    camera.animation_data_clear()
    camera.constraints.clear()
    camera.parent = None
    direction = Vector(target) - Vector(position)
    rotation = direction.to_track_quat("-Z", "Y").to_matrix().to_4x4()
    camera.matrix_world = Matrix.Translation(position) @ rotation


def command_list(args):
    for name, size in sorted(remote_scenes().items(), key=lambda item: item[1]):
        marker = "local" if scene_path(name).exists() else ""
        print(f"{size / 1e6:8.0f} MB  {name}  {marker}")


def command_fetch(args):
    print(fetch(args.scene))


def command_info(args):
    bpy = open_scene(args.scene)
    from mathutils import Vector

    scene = bpy.context.scene
    meshes = [item for item in scene.objects if item.type == "MESH"]
    print(f"Saved with Blender {'.'.join(map(str, bpy.data.version))}")
    print(f"Engine {scene.render.engine}, frames {scene.frame_start}-{scene.frame_end}")
    print(f"Size {scene.render.resolution_x}x{scene.render.resolution_y}")
    for item in scene.objects:
        if item.type == "CAMERA":
            position = ",".join(f"{value:.2f}" for value in item.matrix_world.translation)
            print(f"Camera {item.name} at {position}")
    corners = [i.matrix_world @ Vector(corner) for i in meshes for corner in i.bound_box]
    low, high = (
        ",".join(f"{pick(corner[axis] for corner in corners):.2f}" for axis in range(3))
        for pick in (min, max)
    )
    print(f"Extent {low} to {high}")
    print(f"{len(meshes)} meshes, {sum(len(i.data.polygons) for i in meshes)} faces")
    for item in sorted(meshes, key=lambda item: item.name):
        if fnmatch(item.name, args.match):
            position = ", ".join(f"{value:.2f}" for value in item.matrix_world.translation)
            print(f"  {item.name}  ({position})")


def command_render(args):
    bpy = open_scene(args.scene)
    scene = bpy.context.scene
    if args.camera:
        camera = scene.objects.get(args.camera)
        if camera is None or camera.type != "CAMERA":
            raise SystemExit(f"No camera named {args.camera}")
        scene.camera = camera
    scene.frame_set(scene.frame_start if args.frame is None else args.frame)
    if args.position:
        place_camera(bpy, args.position, args.target)
    if scene.camera is None:
        raise SystemExit("This scene has no active camera; pass --position and --target")
    for pattern in args.remove:
        matches = [i for i in scene.objects if i.type == "MESH" and fnmatch(i.name, pattern)]
        if not matches:
            raise SystemExit(f"No mesh matches {pattern}")
        for item in matches:
            print(f"Removing {item.name}")
            bpy.data.objects.remove(item, do_unlink=True)
    scale = args.width / scene.render.resolution_x
    scene.render.resolution_y = max(1, round(scene.render.resolution_y * scale))
    scene.render.resolution_x = args.width
    scene.render.resolution_percentage = 100
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "PNG"
    output = Path(args.output).resolve() if args.output else RENDERS / f"{args.scene}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(output)
    bpy.ops.render.render(write_still=True)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list released scenes by size").set_defaults(run=command_list)
    download = commands.add_parser("fetch", help="download a scene")
    download.set_defaults(run=command_fetch)
    info = commands.add_parser("info", help="show cameras and labelled objects")
    info.add_argument("--match", default="*", help="only list meshes matching this pattern")
    info.set_defaults(run=command_info)
    render = commands.add_parser("render", help="render a still on the CPU")
    render.add_argument("--camera")
    render.add_argument("--frame", type=int)
    render.add_argument("--position", type=point, help="new camera position as x,y,z")
    render.add_argument("--target", type=point, default=(0, 0, 0), help="point to look at")
    render.add_argument("--width", type=int, default=960)
    render.add_argument("--samples", type=int, default=32)
    render.add_argument("--remove", action="append", default=[], help="mesh name pattern to delete")
    render.add_argument("--output")
    render.set_defaults(run=command_render)
    for command in (download, info, render):
        command.add_argument("scene")
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
