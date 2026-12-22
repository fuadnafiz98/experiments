#!/usr/bin/env python3
"""Reference manifest of a layer tar, as mkfs.erofs --tar=f --aufs should present it.
Output: path \t type \t mode(octal) \t uid \t gid \t size \t sha256|linktarget|rdev \t xattrs(k=hex,..)
Hard links are reported as regular files with the content of their target."""
import sys, tarfile, hashlib, os
tf = tarfile.open(sys.argv[1])
ent = {}
def norm(n): return os.path.normpath(n).lstrip("/")
for ti in tf:
    name = norm(ti.name)
    if name in (".", ""): continue
    base = os.path.basename(name); dirn = os.path.dirname(name)
    xa = {k[len("SCHILY.xattr."):]: v.encode("utf-8", "surrogateescape").hex()
          for k, v in ti.pax_headers.items() if k.startswith("SCHILY.xattr.")}
    if base == ".wh..wh..opq":
        ent.setdefault(dirn, {}).setdefault("xattrs", {})["trusted.overlay.opaque"] = b"y".hex(); continue
    if base.startswith(".wh."):
        ent[os.path.join(dirn, base[4:])] = dict(t="c", mode=None, uid=ti.uid, gid=ti.gid, size=0, x="0,0", xattrs={}); continue
    e = dict(mode=ti.mode & 0o7777, uid=ti.uid, gid=ti.gid, size=0, x="", xattrs=xa)
    if name in ent and "xattrs" in ent[name] and "t" not in ent[name]: e["xattrs"].update(ent[name]["xattrs"])
    if ti.isreg():
        h = hashlib.sha256(); f = tf.extractfile(ti)
        while True:
            b = f.read(1 << 20)
            if not b: break
            h.update(b)
        e.update(t="f", size=ti.size, x=h.hexdigest())
    elif ti.isdir(): e.update(t="d")
    elif ti.issym(): e.update(t="l", x=ti.linkname, mode=None, size=len(ti.linkname.encode()))
    elif ti.islnk():
        tgt = ent[norm(ti.linkname)]; e = dict(tgt)
    elif ti.ischr(): e.update(t="c", x=f"{ti.devmajor:x},{ti.devminor:x}")
    elif ti.isblk(): e.update(t="b", x=f"{ti.devmajor:x},{ti.devminor:x}")
    elif ti.isfifo(): e.update(t="p")
    else: continue
    ent[name] = e
for k in sorted(ent):
    e = ent[k]
    if "t" not in e: continue   # opaque marker for a dir not present in this tar
    m = "-" if e["mode"] is None else "%o" % e["mode"]
    xs = ",".join(f"{a}={b}" for a, b in sorted(e["xattrs"].items()))
    size = e["size"] if e["t"] in "fl" else "-"
    print("\t".join([k, e["t"], m, str(e["uid"]), str(e["gid"]), str(size), e["x"], xs]))
