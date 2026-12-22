#!/usr/bin/env python3
"""Print: entries,regular_files,regular_file_bytes,whiteouts,hardlinks for an uncompressed tar."""
import sys, tarfile
n = reg = regbytes = wh = hl = 0
with tarfile.open(sys.argv[1], "r:") as t:
    for m in t:
        n += 1
        base = m.name.rsplit("/", 1)[-1]
        if base.startswith(".wh."):
            wh += 1
        elif m.isreg():
            reg += 1; regbytes += m.size
        elif m.islnk():
            hl += 1
print(f"{n},{reg},{regbytes},{wh},{hl}")
