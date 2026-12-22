#!/usr/bin/env bash
# For every unique layer: decompress to a tar, verify the diff_id, collect tar statistics,
# unpack to a directory tree on the scratch filesystem (ext4) the way an overlay snapshot stores it, and du it.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
echo "layer_digest,diff_id_ok,compressed_bytes,tar_bytes,tar_entries,regular_files,regular_file_bytes,whiteouts,hardlink_entries,tree_apparent_bytes,tree_allocated_bytes,tree_inodes" > "$RES/layers.csv"
echo "image,layer_index,layer_digest" > "$RES/image_layers.csv"
for name in $(image_names); do
  m=$(jq -r '.manifests[0].digest' "$OCI/$name/index.json" | cut -d: -f2)
  cfg=$(jq -r '.config.digest' "$OCI/$name/blobs/sha256/$m" | cut -d: -f2)
  i=0
  for d in $(layers_of "$name"); do
    echo "$name,$i,$d" >> "$RES/image_layers.csv"
    want=$(jq -r ".rootfs.diff_ids[$i]" "$OCI/$name/blobs/sha256/$cfg" | cut -d: -f2); i=$((i+1))
    grep -q "^$d," "$RES/layers.csv" && continue          # shared layer already measured
    blob="$OCI/$name/blobs/sha256/$d"
    [ -f "$TARS/$d.tar" ] || pigz -dc "$blob" > "$TARS/$d.tar"
    ok=no; [ "$(sha256sum < "$TARS/$d.tar" | cut -d' ' -f1)" = "$want" ] && ok=yes
    if [ ! -d "$TREES/$d" ]; then
      mkdir -p "$TREES/$d"
      tar -xpf "$TARS/$d.tar" --xattrs --xattrs-include='*' --numeric-owner -C "$TREES/$d"
      python3 -I "$MDIR/whiteouts.py" "$TREES/$d"
    fi
    echo "$d,$ok,$(stat -c %s "$blob"),$(stat -c %s "$TARS/$d.tar"),$(python3 -I "$MDIR/tarstat.py" "$TARS/$d.tar"),$(apparent "$TREES/$d"),$(allocated "$TREES/$d"),$(find "$TREES/$d" | wc -l)" >> "$RES/layers.csv"
  done
done
