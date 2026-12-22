#!/usr/bin/env bash
# (1) Content check: every layer's plain EROFS image, mounted by the kernel, is compared member-by-member with its tar.
#     The tar-index image of each layer (mounted with -o device=<tar>) gets the same check.
# (2) Rough cold sequential read throughput of one large layer in several variants (page cache dropped first).
set -uo pipefail
. "$(dirname "$0")/00_env.sh"; . "$MDIR/variants.sh"; . "$MDIR/mounts.sh"
csv="$RES/verify.csv"; echo "layer_digest,image_kind,tar_members,file_bytes_compared,mismatches" > "$csv"
T="$SCRATCH/vm"; mkdir -p "$T"
for d in $(tail -n +2 "$RES/layers.csv" | cut -d, -f1); do
  mount_layer "$d"; echo "$d,plain,$(python3 -I "$MDIR/verify_layer.py" "$TARS/$d.tar" "$LM/$d" 2>> "$SCRATCH/verify.err")" >> "$csv"
  lo=$(losetup -f --show -r "$TARS/$d.tar")
  if mount -t erofs -o "loop,ro,device=$lo" "$SCRATCH/erofs_plain/$d.tarindex.erofs" "$T" 2>> "$SCRATCH/verify.err"; then
    echo "$d,tarindex,$(python3 -I "$MDIR/verify_layer.py" "$TARS/$d.tar" "$T" 2>> "$SCRATCH/verify.err")" >> "$csv"; umount "$T"
  else echo "$d,tarindex,MOUNT_FAILED,," >> "$csv"; fi
  losetup -d "$lo"
done
umount_all
awk -F, 'NR>1{n[$2]++; m[$2]+=$5; b[$2]+=$4; if($3=="MOUNT_FAILED")f[$2]++} END{for(k in n) print "# verify", k, "layers="n[k], "bytes_compared="b[k], "mismatches="m[k], "mount_failed="f[k]+0}' "$csv"
# ---- throughput: largest layer
big=$(tail -n +2 "$RES/layers.csv" | sort -t, -k4 -n | tail -1 | cut -d, -f1)
rcsv="$RES/read_throughput.csv"; echo "layer_digest,variant,image_bytes,file_bytes_read,cold_seconds,MB_per_s_uncompressed,warm_seconds" > "$rcsv"
readall() { find "$1" -type f -print0 | xargs -0 cat 2>/dev/null | wc -c; }
bench() { # variant imagefile [mount opts]
  mount -t erofs -o "loop,ro${3:+,$3}" "$2" "$T" || return
  sync; echo 3 > /proc/sys/vm/drop_caches
  local s e n w; s=$(date +%s.%N); n=$(readall "$T"); e=$(date +%s.%N); w=$(date +%s.%N); readall "$T" > /dev/null
  echo "$big,$1,$(stat -c %s "$2"),$n,$(echo "$e - $s" | bc),$(echo "scale=1; $n / 1000000 / ($e - $s)" | bc),$(echo "$(date +%s.%N) - $w" | bc)" >> "$rcsv"; umount "$T"
}
echo "$EROFS_VARIANTS" | while IFS='|' read -r v opts; do
  o="$OUT/bench.$v.erofs"
  # shellcheck disable=SC2086
  mkfs.erofs --quiet --tar=f --aufs $opts "$o" "$TARS/$big.tar" > /dev/null 2>&1 && bench "$v" "$o"; rm -f "$o"
done
lo=$(losetup -f --show -r "$TARS/$big.tar"); bench tarindex "$SCRATCH/erofs_plain/$big.tarindex.erofs" "device=$lo"; losetup -d "$lo"
# reference: the same bytes read straight from the tar on the host ext4, and gunzip of the original blob
sync; echo 3 > /proc/sys/vm/drop_caches; s=$(date +%s.%N); n=$(cat "$TARS/$big.tar" | wc -c); echo "$big,raw_tar_on_ext4,$n,$n,$(echo "$(date +%s.%N) - $s" | bc),$(echo "scale=1; $n/1000000/($(date +%s.%N) - $s)" | bc)," >> "$rcsv"
blob=$(ls "$OCI"/*/blobs/sha256/$big | head -1); sync; echo 3 > /proc/sys/vm/drop_caches; s=$(date +%s.%N); n=$(gzip -dc "$blob" | wc -c); echo "$big,gunzip_of_blob,$(stat -c %s "$blob"),$n,$(echo "$(date +%s.%N) - $s" | bc),$(echo "scale=1; $n/1000000/($(date +%s.%N) - $s)" | bc)," >> "$rcsv"
rmdir "$T"; cat "$rcsv"
