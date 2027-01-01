"""Download and cache CC0 photo textures, skies and scanned models from Poly Haven."""

from __future__ import annotations

import json
import os
import subprocess
import zipfile
from pathlib import Path

import bpy

CACHE = Path(os.environ.get("MINI_ASSETS", Path(__file__).resolve().parent.parent / "assets"))
API = "https://api.polyhaven.com/files/"


def _get(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.{os.getpid()}.part")
        subprocess.run(["curl", "-fsSL", "--retry", "3", "-A", "miniature-kit/1.0", "-o", str(part), url], check=True)
        part.replace(path)
    return path


def files(name):
    """Return the file list of an asset."""
    return json.loads(_get(API + name, CACHE / "index" / f"{name}.json").read_text(encoding="utf-8"))


def texture(name, size="2k"):
    """Return the paths of the colour, roughness and height maps of a texture."""
    listing = files(name)
    wanted = {"color": ("Diffuse", "diffuse", "Color"), "rough": ("Rough", "rough"), "height": ("Displacement", "disp")}
    found = {}
    for key, options in wanted.items():
        for option in options:
            if option in listing:
                sizes = listing[option]
                entry = sizes.get(size) or sizes[sorted(sizes)[0]]
                kind = "jpg" if "jpg" in entry else sorted(entry)[0]
                url = entry[kind]["url"]
                found[key] = _get(url, CACHE / "textures" / name / url.rsplit("/", 1)[1])
                break
    return found


def sky(name, size="2k"):
    """Return the path of a sky photograph."""
    url = files(name)["hdri"][size]["hdr"]["url"]
    return _get(url, CACHE / "skies" / url.rsplit("/", 1)[1])


def model(name, size="1k"):
    """Return the meshes of a scanned model, largest first."""
    entry = files(name)["gltf"][size]["gltf"]
    folder = CACHE / "models" / name
    main = _get(entry["url"], folder / entry["url"].rsplit("/", 1)[1])
    for relative, item in entry.get("include", {}).items():
        _get(item["url"], folder / relative)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(main))
    meshes = []
    for obj in [o for o in bpy.data.objects if o not in before]:
        if obj.type == "MESH":
            mesh = obj.data.copy()
            mesh.transform(obj.matrix_world.to_3x3().to_4x4())
            meshes.append(mesh)
        bpy.data.objects.remove(obj)
    return sorted(meshes, key=lambda m: -len(m.polygons))


def image(path, data=False):
    """Load an image once."""
    loaded = bpy.data.images.load(str(path), check_existing=True)
    if data:
        loaded.colorspace_settings.name = "Non-Color"
    return loaded


def facade(name, size="2K"):
    """Return the maps of a photographed building front from ambientCG, which are CC0."""
    folder = CACHE / "facades" / name
    if not folder.exists():
        archive = _get(f"https://ambientcg.com/get?file={name}_{size}-JPG.zip", CACHE / "facades" / f"{name}.zip")
        folder.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.namelist():
                if item.endswith(".jpg") and "/" not in item:
                    (folder / item).write_bytes(bundle.read(item))
        archive.unlink()
    found = {}
    for key, word in (("color", "_Color"), ("rough", "_Roughness"), ("height", "_Displacement"), ("light", "_Emission"), ("metal", "_Metalness")):
        for path in folder.glob(f"*{word}.jpg"):
            found[key] = path
    return found
