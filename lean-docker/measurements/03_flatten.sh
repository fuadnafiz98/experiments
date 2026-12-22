#!/usr/bin/env bash
# Build the flattened root filesystem of each image by mounting its layer trees with the kernel overlay
# filesystem (read-only, lowerdirs only) and copying the merged view out. Then du the result.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
echo "image,flat_apparent_bytes,flat_allocated_bytes,flat_inodes,flat_regular_files,flat_regular_file_bytes" > "$RES/flat.csv"
mnt="$SCRATCH/mnt"; mkdir -p "$mnt"
for name in $(image_names); do
  if [ ! -d "$FLAT/$name" ]; then
    lower=""; n=0
    for d in $(layers_of "$name"); do lower="$TREES/$d${lower:+:$lower}"; n=$((n+1)); done   # topmost layer first
    mkdir -p "$FLAT/$name"
    if [ "$n" = 1 ]; then cp -a "$TREES/$(layers_of "$name")/." "$FLAT/$name/"
    else
      (cd "$TREES" && mount -t overlay overlay -o "ro,lowerdir=${lower//$TREES\//}" "$mnt")   # relative paths keep the option string short
      cp -a "$mnt/." "$FLAT/$name/"; umount "$mnt"
    fi
  fi
  echo "$name,$(apparent "$FLAT/$name"),$(allocated "$FLAT/$name"),$(find "$FLAT/$name" | wc -l),$(find "$FLAT/$name" -type f | wc -l),$(find "$FLAT/$name" -type f -links 1 -printf '%s\n' | awk '{s+=$1} END{print s+0}')" >> "$RES/flat.csv"
done
cat "$RES/flat.csv"
