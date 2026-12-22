#!/usr/bin/env bash
# Whole flattened image per file, for comparison with the per-layer design:
# EROFS in every variant, squashfs (zstd), and a minimal ext4 image (what Apple `container` keeps per image).
# Source = read-only overlay of the per-layer EROFS mounts (no extraction to disk).
set -uo pipefail
. "$(dirname "$0")/00_env.sh"; . "$MDIR/variants.sh"; . "$MDIR/mounts.sh"
csv="$RES/flat_images.csv"
[ -f "$csv" ] || echo "image,format,options,apparent_bytes,allocated_bytes,build_seconds" > "$csv"
st="$RES/flat.csv"; echo "image,inodes,regular_files,regular_file_bytes_links_once,du_apparent_bytes" > "$st"
rec() { echo "$1,$2,\"$3\",$(stat -c %s "$4"),$(allocated "$4"),$5" >> "$csv"; }
for name in $(image_names); do
  mount_image "$name"; src="$MERGED/$name"
  echo "$name,$(find "$src" | wc -l),$(find "$src" -type f | wc -l),$(find "$src" -type f -printf '%i %s\n' | sort -u | awk '{s+=$2} END{print s+0}'),$(apparent "$src")" >> "$st"
  echo "$EROFS_VARIANTS" | while IFS='|' read -r v opts; do
    grep -q "^$name,erofs_$v," "$csv" && continue
    case " ${SKIP_VARIANTS:-} " in *" $v "*) continue;; esac     # e.g. SKIP_VARIANTS="lzma9_1m_allfrag_dedupe" to save time
    o="$OUT/$name.$v.erofs"; rm -f "$o"; s=$(date +%s.%N)
    # shellcheck disable=SC2086
    mkfs.erofs --quiet $opts "$o" "$src" > "$OUT/mkfs.log" 2>&1 || { echo "FAILED $name $v: $(tail -1 "$OUT/mkfs.log")" >&2; continue; }
    rec "$name" "erofs_$v" "$opts" "$o" "$(echo "$(date +%s.%N) - $s" | bc)"; rm -f "$o"
  done
  if ! grep -q "^$name,squashfs_zstd15_128k," "$csv"; then
    o="$OUT/$name.sqfs"; s=$(date +%s.%N); mksquashfs "$src" "$o" -comp zstd -noappend -quiet -no-progress > /dev/null
    rec "$name" squashfs_zstd15_128k "-comp zstd (defaults: level 15; 128K blocks)" "$o" "$(echo "$(date +%s.%N) - $s" | bc)"; rm -f "$o"
    s=$(date +%s.%N); mksquashfs "$src" "$o" -comp zstd -Xcompression-level 19 -b 1M -noappend -quiet -no-progress > /dev/null
    rec "$name" squashfs_zstd19_1m "-comp zstd -Xcompression-level 19 -b 1M" "$o" "$(echo "$(date +%s.%N) - $s" | bc)"; rm -f "$o"
  fi
  for j in journal nojournal; do
    grep -q "^$name,ext4_min_$j," "$csv" && continue
    o="$OUT/$name.ext4"; rm -f "$o"; s=$(date +%s.%N)
    jo=""; [ $j = nojournal ] && jo="-O ^has_journal"
    # generous sparse size (2x content + 256 MiB), populate with mke2fs -d, then shrink to the minimum with resize2fs -M
    sz=$(( $(apparent "$src") * 2 / 1048576 + 256 ))
    # shellcheck disable=SC2086
    mke2fs -q -F -t ext4 $jo -m 0 -E lazy_itable_init=1,nodiscard -d "$src" "$o" "${sz}M" > "$OUT/mkfs.log" 2>&1 && e2fsck -fyq "$o" >> "$OUT/mkfs.log" 2>&1
    resize2fs -M "$o" >> "$OUT/mkfs.log" 2>&1 || echo "resize failed $name $j" >&2
    rec "$name" "ext4_min_$j" "mke2fs -t ext4 $jo -m 0 -d <rootfs>; resize2fs -M" "$o" "$(echo "$(date +%s.%N) - $s" | bc)"; rm -f "$o"
  done
done
umount_all; echo done
