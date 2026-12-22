#!/usr/bin/env python3
"""Write a synthetic OCI-style layer tar that exercises metadata: many small files, a large file,
symlinks, hard links, non-root owners, setuid/setgid/sticky, xattrs, a file capability, device node,
fifo, AUFS-style whiteouts (.wh.NAME) and an opaque marker (.wh..wh..opq)."""
import io, sys, tarfile, hashlib, random
out = sys.argv[1]
rnd = random.Random(5)
T = 1700000000
def blob(n): return rnd.randbytes(n)
tf = tarfile.open(out, "w", format=tarfile.PAX_FORMAT)
def add(name, typ=tarfile.REGTYPE, data=b"", mode=0o644, uid=0, gid=0, link="", xattrs=None, dev=None):
    ti = tarfile.TarInfo(name); ti.type = typ; ti.mode = mode; ti.uid = uid; ti.gid = gid
    ti.mtime = T; ti.linkname = link; ti.uname = ""; ti.gname = ""
    if dev: ti.devmajor, ti.devminor = dev
    if xattrs:
        ti.pax_headers = {"SCHILY.xattr." + k: v.decode("utf-8", "surrogateescape") for k, v in xattrs.items()}
    if typ == tarfile.REGTYPE:
        ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
    else:
        tf.addfile(ti)
D = tarfile.DIRTYPE
add("data", D, mode=0o755)
add("data/small", D, mode=0o755)
for d in range(50):
    add(f"data/small/d{d:02d}", D, mode=0o755)
    for f in range(100):
        add(f"data/small/d{d:02d}/f{f:03d}", data=blob(rnd.randint(1, 4096)))
add("data/big.bin", data=blob(64 << 20))
add("data/empty", data=b"")
add("data/hl_a", data=blob(10000))
add("data/hl_b", tarfile.LNKTYPE, link="data/hl_a")
add("data/sym", tarfile.SYMTYPE, link="small/d00/f000", mode=0o777)
add("data/dangling", tarfile.SYMTYPE, link="/nonexistent/target", mode=0o777)
add("data/owned_1000", data=b"owned by 1000:1000\n", uid=1000, gid=1000, mode=0o600)
add("data/owned_nobody", data=b"nobody\n", uid=65534, gid=65534, mode=0o640)
add("data/bigid", data=b"large ids\n", uid=100000, gid=200000)
add("data/suid", data=b"#!/bin/sh\nid\n", mode=0o4755)
add("data/sgid_dir", D, mode=0o2775, gid=1000)
add("data/sticky_dir", D, mode=0o1777)
add("data/xattr_user", data=b"x\n", xattrs={"user.test": b"hello", "user.bin": bytes([1, 2, 3, 0xff, 0xfe])})
# VFS_CAP_REVISION_2, cap_net_bind_service (bit 10) permitted, effective flag set
cap = bytes.fromhex("0100000200040000000000000000000000000000")
add("data/capbin", data=b"#!/bin/sh\necho cap\n", mode=0o755, xattrs={"security.capability": cap})
add("data/null", tarfile.CHRTYPE, mode=0o666, dev=(1, 3))
add("data/fifo", tarfile.FIFOTYPE, mode=0o644)
add("data/ünïcødé-名前", data=b"utf8 name\n")
add("data/" + "L" * 250, data=b"long name\n")
p = "data/deep"
add(p, D, mode=0o755)
for i in range(30):
    p += f"/l{i}"; add(p, D, mode=0o755)
add(p + "/leaf", data=b"deep\n")
# whiteouts against python:3.12-slim lower layers
add("etc", D, mode=0o755)
add("etc/.wh.motd")                      # delete a file from layer 1
add("usr", D, mode=0o755); add("usr/share", D, mode=0o755)
add("usr/share/.wh.doc")                 # delete a directory tree from lower layers
add("var", D, mode=0o755); add("var/cache", D, mode=0o755)
add("var/cache/.wh..wh..opq")            # opaque directory
add("var/cache/only-in-l5", data=b"opaque dir content\n")
tf.close()
