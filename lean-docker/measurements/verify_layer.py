#!/usr/bin/env python3
"""Compare a mounted EROFS layer against the OCI layer tar it was built from.
Checks every tar member: type, mode, uid, gid, size, symlink target, sha256 of regular files (hard links included),
whiteouts (.wh.x -> char device 0:0, .wh..wh..opq -> overlay opaque xattr). Prints: members,checked_bytes,mismatches."""
import sys, tarfile, os, stat, hashlib
tarpath, root = sys.argv[1], sys.argv[2]
def sha(f):
    h = hashlib.sha256()
    for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
members = {}
with tarfile.open(tarpath, "r:") as t:
    for m in t:                       # last entry for a path wins
        members[os.path.normpath(m.name)] = m
    bad = 0; nbytes = 0
    for name, m in members.items():
        d, base = os.path.split(name)
        try:
            if base == ".wh..wh..opq":
                ok = os.getxattr(os.path.join(root, d), "trusted.overlay.opaque") == b"y"
            elif base.startswith(".wh."):
                st = os.lstat(os.path.join(root, d, base[4:])); ok = stat.S_ISCHR(st.st_mode) and st.st_rdev == 0
            else:
                p = os.path.join(root, name); st = os.lstat(p)
                ok = st.st_uid == m.uid and st.st_gid == m.gid and stat.S_IMODE(st.st_mode) == (m.mode & 0o7777 if not m.issym() else stat.S_IMODE(st.st_mode))
                if m.isreg() or m.islnk():
                    src = m if m.isreg() else members[os.path.normpath(m.linkname)]
                    with open(p, "rb") as f, t.extractfile(src) as g:
                        ok = ok and stat.S_ISREG(st.st_mode) and st.st_size == src.size and sha(f) == sha(g)
                    nbytes += src.size
                elif m.issym(): ok = ok and os.readlink(p) == m.linkname
                elif m.isdir(): ok = ok and stat.S_ISDIR(st.st_mode)
        except OSError as e:
            ok = False
        if not ok:
            bad += 1
            if bad <= 5: print("MISMATCH", name, file=sys.stderr)
print(f"{len(members)},{nbytes},{bad}")
