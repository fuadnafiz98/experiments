#!/usr/bin/env bash
# Cross-image duplication: (1) hash-based estimates over layer tars and flattened images,
# (2) one combined EROFS holding all 12 flattened root filesystems, with and without EROFS's own dedup.
set -uo pipefail
. "$(dirname "$0")/00_env.sh"; . "$MDIR/mounts.sh"
python3 -I "$MDIR/dedup.py" layers "$RES/image_layers.csv" "$TARS" > "$RES/dedup_layers.csv"
for name in $(image_names); do mount_image "$name"; done
# shellcheck disable=SC2046
python3 -I "$MDIR/dedup.py" images "$MERGED" $(image_names) > "$RES/dedup_flat.csv"
csv="$RES/combined_erofs.csv"; echo "variant,options,apparent_bytes,allocated_bytes,build_seconds" > "$csv"
while IFS='|' read -r v opts; do
  o="$OUT/combined.$v.erofs"; rm -f "$o"; s=$(date +%s.%N)
  # shellcheck disable=SC2086
  mkfs.erofs --quiet $opts "$o" "$MERGED" > "$OUT/mkfs.log" 2>&1 || { echo "FAILED combined $v: $(tail -1 "$OUT/mkfs.log")" >&2; continue; }
  echo "$v,\"$opts\",$(stat -c %s "$o"),$(allocated "$o"),$(echo "$(date +%s.%N) - $s" | bc)" >> "$csv"; rm -f "$o"
done <<'V'
plain|
chunk4k|--chunksize=4096
chunk64k|--chunksize=65536
zstd3|-zzstd,level=3
zstd3_dedupe|-zzstd,level=3 -Ededupe
zstd3_frag_dedupe|-zzstd,level=3 -Efragments,dedupe
V
umount_all; cat "$RES/dedup_layers.csv" "$RES/dedup_flat.csv" "$csv"
