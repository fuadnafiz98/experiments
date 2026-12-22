#!/usr/bin/env python3
"""Join the raw CSVs into per-image tables (results/summary_*.csv and results/summary.md)."""
import csv, os, sys
from collections import defaultdict, OrderedDict
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
def rd(n):
    p = os.path.join(R, n)
    return list(csv.DictReader(open(p))) if os.path.exists(p) else []
layers = {r["layer_digest"]: r for r in rd("layers.csv")}
il = OrderedDict()
for r in rd("image_layers.csv"): il.setdefault(r["image"], []).append(r["layer_digest"])
ev = defaultdict(dict); et = defaultdict(dict)
for r in rd("erofs_layers.csv"):
    ev[r["layer_digest"]][r["variant"]] = (int(r["apparent_bytes"]), int(r["allocated_bytes"])); et[r["layer_digest"]][r["variant"]] = float(r["build_seconds"])
variants = []
for r in rd("erofs_layers.csv"):
    if r["variant"] not in variants: variants.append(r["variant"])
MB = 1e6
out = []; md = []
def table(title, hdr, rows, note=""):
    md.append(f"\n### {title}\n"); 
    if note: md.append(note + "\n")
    md.append("| " + " | ".join(hdr) + " |"); md.append("|" + "|".join(["---"] + ["---:"] * (len(hdr) - 1)) + "|")
    for r in rows: md.append("| " + " | ".join(str(x) for x in r) + " |")
def f(x): return f"{x/MB:,.1f}"
def ratio(a, b): return f"{a/b:.3f}" if b else "n/a"
# ---- per image basics
def agg(ds, key): return sum(int(layers[d][key]) for d in ds)
def eagg(ds, v, i=1):
    try: return sum(ev[d][v][i] for d in ds)
    except KeyError: return None
groups = list(il.items()) + [("TOTAL (sum of images)", [d for ds in il.values() for d in ds]), ("TOTAL (unique layers, as stored)", list(OrderedDict.fromkeys(d for ds in il.values() for d in ds)))]
rows = []; raw = [["image","layers","compressed_blobs","tar","regular_file_bytes","tree_apparent","tree_allocated","blobs_plus_tree_allocated"] + ["erofs_"+v+"_alloc" for v in variants] + ["tarindex_plus_tar"]]
for name, ds in groups:
    a, b, c, ca, reg = agg(ds, "compressed_bytes"), agg(ds, "tar_bytes"), agg(ds, "tree_allocated_bytes"), agg(ds, "tree_apparent_bytes"), agg(ds, "regular_file_bytes")
    rows.append([name, len(ds), f(a), f(b), f(reg), f(ca), f(c), f(a + c), ratio(b, a), ratio(c, b), ratio(a + c, b), ratio(a + c, c)])
    raw.append([name, len(ds), a, b, reg, ca, c, a + c] + [eagg(ds, v) for v in variants] + [(eagg(ds, "tarindex") or 0) + b])
table("A. Baseline per image (MB = 10^6 bytes)", ["image", "layers", "(a) compressed blobs", "(b) uncompressed tar", "regular-file bytes", "(c) tree apparent", "(c) tree allocated (ext4 4K)", "(d)=(a)+(c) alloc", "b/a", "c/b", "d/b", "d/c"], rows,
      "Tree = each layer unpacked on ext4 by this script (guarded tar; see caveats). d/c is the containerd-image-store cost relative to an unpacked-only (overlay2) store.")
csv.writer(open(os.path.join(R, "summary_per_image_bytes.csv"), "w")).writerows(raw)
# ---- erofs per layer variants
for basis, key, label in (("tar", "tar_bytes", "uncompressed tar (b)"), ("blob", "compressed_bytes", "compressed pull size (a)")):
    rows = []
    for name, ds in groups:
        base = agg(ds, key); row = [name]
        for v in variants:
            x = eagg(ds, v)
            if v == "tarindex" and x is not None: x += agg(ds, "tar_bytes")
            row.append(ratio(x, base) if x is not None else "not run")
        rows.append(row)
    table(f"B. One EROFS file per layer: allocated bytes as a ratio of {label}", ["image"] + [("tarindex + tar" if v == "tarindex" else v) for v in variants], rows)
rows = []
for name, ds in groups:
    row = [name]
    for v in variants:
        x = eagg(ds, v); row.append(f(x) if x is not None else "not run")
    row.append(f(eagg(ds, "tarindex", 0)) if eagg(ds, "tarindex") is not None else "")
    rows.append(row)
table("B2. One EROFS file per layer: allocated MB (tarindex column = index only; add (b) for the tar it references)", ["image"] + variants + ["tarindex apparent"], rows)
ds = groups[-1][1]; tarb = agg(ds, "tar_bytes")
rows = [[v, f"{sum(et[d].get(v, 0) for d in ds):,.0f}", f"{tarb/MB/max(sum(et[d].get(v, 0) for d in ds),1e-9):,.0f}"] for v in variants]
table("B3. Build time for all 70 unique layers (6.57 GB of tar), 4 vCPUs, other jobs running at times", ["variant", "seconds", "MB of tar per second"], rows)
# ---- flat images
fl = defaultdict(dict); fmts = []
for r in rd("flat_images.csv"):
    fl[r["image"]][r["format"]] = int(r["allocated_bytes"])
    if r["format"] not in fmts: fmts.append(r["format"])
if fmts:
    rows = []; tot = defaultdict(int); tb = 0
    for name, ds in il.items():
        b = agg(ds, "tar_bytes"); tb += b; row = [name]
        for x in fmts:
            v = fl[name].get(x); row.append(ratio(v, b) if v else "not run"); tot[x] += v or 0
        rows.append(row)
    rows.append(["TOTAL (sum of images)"] + [ratio(tot[x], tb) for x in fmts])
    table("C. One file per whole flattened image: allocated bytes as a ratio of the image's uncompressed tar (b)", ["image"] + fmts, rows)
    rows = [[name] + [f(fl[name].get(x, 0)) for x in fmts] for name in il] + [["TOTAL (sum of images)"] + [f(tot[x]) for x in fmts]]
    table("C2. One file per whole flattened image: allocated MB", ["image"] + fmts, rows)
# ---- engine
for mode in ("ctd", "overlay2", "erofs"):
    e = rd(f"engine_{mode}.csv")
    if not e: continue
    rows = []; prev = None
    for r in e:
        cur = {k: int(r[k]) for k in ("data_root_alloc", "content_blobs_alloc", "snapshots_alloc")}
        if prev is not None and r["step"].startswith("+"):
            rows.append([r["step"][1:], f(cur["content_blobs_alloc"] - prev["content_blobs_alloc"]), f(cur["snapshots_alloc"] - prev["snapshots_alloc"]), f(cur["data_root_alloc"] - prev["data_root_alloc"]), f(int(r["docker_image_size_reported"] or 0))])
        prev = cur
    rows.append(["TOTAL data-root", f(prev["content_blobs_alloc"]), f(prev["snapshots_alloc"]), f(prev["data_root_alloc"]), ""])
    table(f"D. Real engine, mode `{mode}`: marginal allocated MB added by each pull, in pull order (shared layers count once)", ["image", "content blobs", "snapshots", "data-root total", "`docker image inspect` Size"], rows)
open(os.path.join(R, "summary.md"), "w").write("\n".join(md) + "\n")
print("\n".join(md))
