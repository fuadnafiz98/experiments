#!/usr/bin/env python3
"""Duplication estimates.
  dedup.py layers <results/image_layers.csv> <tars dir>   -> across all unique layer tars (per-layer store view)
  dedup.py images <merged dir> <name>...                  -> across flattened images (composefs-style object store view)
Reports total regular-file bytes and bytes left after dedup at: whole file (sha256), fixed 64 KiB chunks and
fixed 4 KiB chunks (both aligned to file start, like EROFS chunk-based files). Allocation is also given rounded up
to 4 KiB per object. Output is CSV on stdout."""
import sys, os, csv, hashlib, tarfile
from collections import defaultdict
def r4(n): return (n + 4095) // 4096 * 4096
class Acc:
    def __init__(s): s.files = {}; s.c64 = {}; s.c4 = {}; s.total = 0; s.total4 = 0; s.n = 0
    def add(s, f, size):
        h = hashlib.sha256(); s.n += 1; s.total += size; s.total4 += r4(size)
        while True:
            b = f.read(65536)
            if not b: break
            h.update(b)
            s.c64.setdefault(hashlib.blake2b(b, digest_size=16).digest(), len(b))
            for i in range(0, len(b), 4096):
                c = b[i:i + 4096]; s.c4.setdefault(hashlib.blake2b(c, digest_size=16).digest(), len(c))
        d = h.digest(); new = d not in s.files; s.files[d] = size; return d
    def row(s, scope):
        u = sum(s.files.values()); u4 = sum(r4(v) for v in s.files.values())
        return [scope, s.n, s.total, s.total4, len(s.files), u, u4, sum(s.c64.values()), sum(r4(v) for v in s.c64.values()), sum(s.c4.values()), len(s.c4) * 4096]
w = csv.writer(sys.stdout)
w.writerow("scope,regular_files,total_bytes,total_bytes_4k_rounded,unique_files,unique_file_bytes,unique_file_bytes_4k_rounded,unique_64k_chunk_bytes,unique_64k_chunk_bytes_4k_rounded,unique_4k_chunk_bytes,unique_4k_chunk_bytes_4k_rounded".split(","))
mode = sys.argv[1]
if mode == "layers":
    allacc = Acc(); perimg = defaultdict(list)
    for r in csv.DictReader(open(sys.argv[2])): perimg[r["image"]].append(r["layer_digest"])
    seen = set()
    for img, ls in perimg.items():
        a = Acc()
        for d in ls:
            with tarfile.open(os.path.join(sys.argv[3], d + ".tar"), "r:") as t:
                for m in t:
                    if m.isreg():
                        if d not in seen: allacc.add(t.extractfile(m), m.size)
                        a.add(t.extractfile(m), m.size)
            seen.add(d)
        w.writerow(a.row("image:" + img)); sys.stdout.flush()
    w.writerow(allacc.row("ALL unique layers"))
else:
    root = sys.argv[2]; allacc = Acc(); small = 0
    for name in sys.argv[3:]:
        a = Acc(); inodes = set()
        for dp, dn, fn in os.walk(os.path.join(root, name)):
            for f in fn:
                p = os.path.join(dp, f); st = os.lstat(p)
                if not os.path.isfile(p) or os.path.islink(p) or (st.st_dev, st.st_ino) in inodes: continue
                inodes.add((st.st_dev, st.st_ino))
                with open(p, "rb") as fh: a.add(fh, st.st_size)
                with open(p, "rb") as fh: allacc.add(fh, st.st_size)
        w.writerow(a.row("image:" + name)); sys.stdout.flush()
    w.writerow(allacc.row("ALL flattened images"))
