#!/usr/bin/env bash
# Build EROFS layer images (plain, zstd, lz4hc) from the four python:3.12-slim layer tars plus a
# synthetic fifth layer, 60 tiny layers, and one image holding a single 700 MiB file.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
L="$SHARE/layers"; REF="$W/ref"; mkdir -p "$REF" "$W/tars"
i=0
for h in $PY_LAYERS; do i=$((i+1)); ln -sf "$TARS/$h.tar" "$W/tars/l$i.tar"; done
python3 "$HERE/mklayer5.py" "$W/tars/l5.tar"
for i in 1 2 3 4 5; do
  t="$W/tars/l$i.tar"
  python3 "$HERE/tar_manifest.py" "$t" > "$REF/l$i.manifest"
  mkfs.erofs --quiet -b 4096 --tar=f --aufs "$L/l$i.erofs" "$t"
  mkfs.erofs --quiet -b 4096 -zzstd --tar=f --aufs "$L/l$i.zstd.erofs" "$t"
  mkfs.erofs --quiet -b 4096 -zlz4hc --tar=f --aufs "$L/l$i.lz4hc.erofs" "$t"
done
# 60 tiny layers: each has its own file and overrides tiny/common
mkdir -p "$L/tiny"
for n in $(seq -w 1 60); do
  d=$(mktemp -d); mkdir -p "$d/tiny"; echo "layer $n" > "$d/tiny/only-$n"; echo "$n" > "$d/tiny/common"
  mkfs.erofs --quiet -b 4096 "$L/tiny/t$n.erofs" "$d"; rm -rf "$d"
done
# one large file: 350 MiB random + 350 MiB compressible (repeated layer tar)
d=$(mktemp -d -p "$W")
head -c $((350<<20)) /dev/urandom > "$d/big"
while [ "$(stat -c %s "$d/big")" -lt $((700<<20)) ]; do cat "$W/tars/l1.tar" >> "$d/big"; done
truncate -s $((700<<20)) "$d/big"
sha256sum "$d/big" | cut -d' ' -f1 > "$REF/big.sha256"
mkfs.erofs --quiet -b 4096 "$L/big.erofs" "$d"
mkfs.erofs --quiet -b 4096 -zzstd "$L/big.zstd.erofs" "$d"
rm -rf "$d"
# plain-file tree of layer 1 on the share, for the "plain files over virtiofs" comparison
rm -rf "$SHARE/tree"; mkdir -p "$SHARE/tree"; tar -C "$SHARE/tree" -xf "$W/tars/l1.tar"
(cd "$L" && sha256sum *.erofs > "$REF/images.sha256")
ls -l "$L" | grep -v tiny; du -sh "$L/tiny" "$SHARE/tree"
