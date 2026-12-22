#!/usr/bin/env python3
"""Convert AUFS/OCI whiteout files in an unpacked layer tree to overlayfs form, as an overlay snapshotter does:
   .wh.<name>      -> character device 0:0 named <name>
   .wh..wh..opq    -> xattr trusted.overlay.opaque=y on the parent directory"""
import os, sys, stat
root = sys.argv[1]
for d, dirs, files in os.walk(root):
    for f in files:
        if not f.startswith(".wh."):
            continue
        p = os.path.join(d, f)
        os.unlink(p)
        if f == ".wh..wh..opq":
            os.setxattr(d, "trusted.overlay.opaque", b"y")
        else:
            os.mknod(os.path.join(d, f[4:]), stat.S_IFCHR | 0o000, os.makedev(0, 0))
