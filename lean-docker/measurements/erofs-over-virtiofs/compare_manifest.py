#!/usr/bin/env python3
"""Compare a guest manifest directory (find.txt, sha.txt, dev.txt, xattr.txt) with a tar reference manifest.
usage: compare_manifest.py REF.manifest GUESTDIR  -> prints one summary line, exit 0 if identical."""
import sys, os, re
ref = {}
for line in open(sys.argv[1], encoding="utf-8", errors="surrogateescape"):
    p, t, m, u, g, s, x, xa = line.rstrip("\n").split("\t")
    ref[p] = (t, m, u, g, s, x, xa)
gd = sys.argv[2]
def rd(n): return open(os.path.join(gd, n), encoding="utf-8", errors="surrogateescape").read().splitlines()
sha = {}
for l in rd("sha.txt"):
    esc = l.startswith("\\"); l = l[1:] if esc else l
    h, p = l.split("  ", 1); p = p[2:] if p.startswith("./") else p
    if esc: p = p.replace("\\n", "\n").replace("\\\\", "\\")
    sha[p] = h
dev = {}
for l in rd("dev.txt"):
    p, r = l.split("\t"); dev[p[2:] if p.startswith("./") else p] = r
xat = {}; cur = None; norigin = 0
unoct = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s).encode("latin-1", "surrogateescape").decode("utf-8", "surrogateescape") if "\\" in s else s
for l in rd("xattr.txt"):
    if l.startswith("# file: "): cur = unoct(l[8:]); cur = "" if cur == "." else cur
    elif "=" in l and cur is not None:
        k, v = l.split("=", 1)
        if k == "trusted.overlay.origin" and v in ("", "0x"): norigin += 1; continue  # added by mkfs.erofs --aufs on dirs holding whiteouts
        xat.setdefault(cur, {})[k] = v[2:] if v.startswith("0x") else v
got = {}; inode = {}
for l in rd("find.txt"):
    p, t, m, u, g, s, lnk, ino, nl = l.split("\t")
    x = sha.get(p, "") if t == "f" else lnk if t == "l" else dev.get(p, "") if t in "cb" else ""
    xa = ",".join(f"{a}={b}" for a, b in sorted(xat.get(p, {}).items()))
    wh = t == "c" and x == "0,0"
    got[p] = (t, "-" if (t == "l" or wh) else m, u, g, s if t in "fl" else "-", x, xa)
    if t == "f" and int(nl) > 1: inode.setdefault(ino, []).append(p)
missing = [p for p in ref if p not in got]; extra = [p for p in got if p not in ref]
diff = [p for p in ref if p in got and ref[p] != got[p]]
nf = sum(1 for v in ref.values() if v[0] == "f")
print(f"entries ref={len(ref)} guest={len(got)} regular={nf} missing={len(missing)} extra={len(extra)} differing={len(diff)} "
      f"hardlink_groups={len(inode)} whiteouts={sum(1 for v in got.values() if v[0]=='c' and v[5]=='0,0')} "
      f"xattr_paths={sum(1 for v in got.values() if v[6])} empty_overlay_origin={norigin} -> {'IDENTICAL' if not (missing or extra or diff) else 'MISMATCH'}")
for p in (missing[:5]): print("  missing", repr(p))
for p in (extra[:5]): print("  extra", repr(p), got[p])
for p in (diff[:8]): print("  diff", repr(p), "\n    ref  ", ref[p], "\n    guest", got[p])
sys.exit(0 if not (missing or extra or diff) else 1)
