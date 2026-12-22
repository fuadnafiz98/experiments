#!/usr/bin/env bash
# composefs (v1.0.8 built from source): one shared content-addressed object store for all flattened images
# plus one small metadata image (.cfs, EROFS format) per image. Reports cumulative store size after each image.
set -uo pipefail
. "$(dirname "$0")/00_env.sh"; . "$MDIR/mounts.sh"
export LD_LIBRARY_PATH="$TOOLS/lib/x86_64-linux-gnu"
W="$OUT/cfs"; rm -rf "$W"; mkdir -p "$W/objects"
csv="$RES/composefs.csv"; echo "image,cfs_metadata_image_bytes,cfs_metadata_image_alloc,objects_cumulative_apparent,objects_cumulative_alloc,objects_cumulative_count" > "$csv"
for name in $(image_names); do
  mount_image "$name"
  mkcomposefs --digest-store="$W/objects" "$MERGED/$name" "$W/$name.cfs" || echo "mkcomposefs failed: $name" >&2
  echo "$name,$(stat -c %s "$W/$name.cfs"),$(allocated "$W/$name.cfs"),$(find "$W/objects" -type f -printf '%s\n' | awk '{s+=$1}END{print s+0}'),$(allocated "$W/objects"),$(find "$W/objects" -type f | wc -l)" >> "$csv"
done
umount_all; rm -rf "$W"; cat "$csv"
