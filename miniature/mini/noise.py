"""Clean a linear picture with the Open Image Denoise library that comes with Blender."""

from __future__ import annotations

import ctypes
from pathlib import Path

import bpy
import numpy as np


def _library():
    folder = Path(bpy.__file__).resolve()
    path = next(p / "lib" / "libOpenImageDenoise.so.2" for p in folder.parents if (p / "lib" / "libOpenImageDenoise.so.2").exists())
    lib = ctypes.CDLL(str(path))
    p, size, text = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p
    for name, back, given in (
        ("oidnNewDevice", p, [ctypes.c_int]),
        ("oidnCommitDevice", None, [p]),
        ("oidnNewFilter", p, [p, text]),
        ("oidnSetSharedFilterImage", None, [p, text, p, ctypes.c_int, size, size, size, size, size]),
        ("oidnSetFilterBool", None, [p, text, ctypes.c_bool]),
        ("oidnCommitFilter", None, [p]),
        ("oidnExecuteFilter", None, [p]),
        ("oidnReleaseFilter", None, [p]),
        ("oidnGetDeviceError", ctypes.c_int, [p, ctypes.POINTER(text)]),
    ):
        call = getattr(lib, name)
        call.restype, call.argtypes = back, given
    return lib


def _run(lib, device, pictures, **switches):
    out = np.empty_like(pictures["color" if "color" in pictures else next(iter(pictures))])
    h, w = out.shape[:2]
    task = lib.oidnNewFilter(device, b"RT")
    for name, data in {**pictures, "output": out}.items():
        lib.oidnSetSharedFilterImage(task, name.encode(), data.ctypes.data, 3, w, h, 0, 0, 0)
    for name, value in switches.items():
        lib.oidnSetFilterBool(task, name.encode(), value)
    lib.oidnCommitFilter(task)
    lib.oidnExecuteFilter(task)
    problem = ctypes.c_char_p()
    if lib.oidnGetDeviceError(device, ctypes.byref(problem)):
        raise RuntimeError(problem.value.decode())
    lib.oidnReleaseFilter(task)
    return out


def clean(color, albedo=None, normal=None):
    """Remove the grain of a picture. albedo and normal keep edges and textures sharp."""
    lib = _library()
    device = lib.oidnNewDevice(0)
    lib.oidnCommitDevice(device)
    pictures = {"color": np.ascontiguousarray(color, np.float32)}
    if albedo is not None:
        pictures["albedo"] = _run(lib, device, {"albedo": np.ascontiguousarray(albedo, np.float32)})
    if normal is not None and albedo is not None:
        pictures["normal"] = _run(lib, device, {"normal": np.ascontiguousarray(normal, np.float32)})
    return _run(lib, device, pictures, hdr=True, cleanAux=albedo is not None)
