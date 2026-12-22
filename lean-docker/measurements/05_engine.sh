#!/usr/bin/env bash
# Real-engine check. Starts a private dockerd (own data-root, socket and containerd, all under $SCRATCH/engine),
# pulls the image set by digest, and measures the data-root with du after every pull.
#   usage: 05_engine.sh ctd      -> containerd image store (Engine 29 default): compressed blobs + overlayfs snapshots
#          05_engine.sh overlay2 -> legacy graph driver: unpacked layers only
#          05_engine.sh erofs    -> containerd image store with containerd's EROFS snapshotter (dockerd --storage-driver erofs)
# The daemon is stopped by PID at the end. Data-root is deleted at the end.
set -uo pipefail
. "$(dirname "$0")/00_env.sh"
mode=${1:-ctd}; E="$SCRATCH/engine-$mode"; rm -rf "$E"; mkdir -p "$E/run" "$E/data" "$E/exec"
feat=true; [ "$mode" = overlay2 ] && feat=false
sd=""; [ "$mode" = erofs ] && sd="--storage-driver erofs"
dockerd --data-root "$E/data" --exec-root "$E/exec" -H "unix://$E/run/docker.sock" --pidfile "$E/run/docker.pid" \
        --iptables=false --ip6tables=false --bridge=none --feature containerd-snapshotter=$feat $sd > "$E/dockerd.log" 2>&1 &
pid=$!; D="docker -H unix://$E/run/docker.sock"
for i in $(seq 30); do $D info >/dev/null 2>&1 && break; sleep 1; done
$D info 2>/dev/null | grep -E 'Server Version|Storage Driver|driver-type|Backing Filesystem' | sed 's/^ */# /'
csv="$RES/engine_$mode.csv"
echo "step,data_root_alloc,data_root_apparent,content_blobs_alloc,content_blobs_apparent,snapshots_alloc,snapshots_apparent,metadata_other_alloc,docker_image_size_reported" > "$csv"
# dockerd's managed containerd keeps its root at <data-root>/containerd/daemon
C="$E/data/containerd/daemon/io.containerd.content.v1.content"; Sn="$E/data/containerd/daemon/io.containerd.snapshotter.v1.overlayfs"
[ "$mode" = overlay2 ] && { C="$E/data/nonexistent"; Sn="$E/data/overlay2"; }
[ "$mode" = erofs ] && Sn="$E/data/containerd/daemon/io.containerd.snapshotter.v1.erofs"
sz() { [ -e "$2" ] && du -s $1 --block-size=1 "$2" | cut -f1 || echo 0; }
measure() { sync; local t c s; t=$(sz "" "$E/data"); c=$(sz "" "$C"); s=$(sz "" "$Sn")
  echo "$1,$t,$(sz --apparent-size "$E/data"),$c,$(sz --apparent-size "$C"),$s,$(sz --apparent-size "$Sn"),$((t-c-s)),$2" >> "$csv"; }
measure empty ""
while IFS=, read -r name ref digest rest; do
  [ "$name" = image ] && continue
  r="${ref%:*}@$digest"
  # fall back to the tag when the registry serves a Docker v2 manifest (skopeo converted it to OCI, changing the digest)
  $D pull -q --platform linux/amd64 "$r" > /dev/null 2>> "$E/pull.log" || { r="$ref"; $D pull -q --platform linux/amd64 "$r" > /dev/null 2>> "$E/pull.log" || echo "pull failed: $name" >&2; }
  measure "+$name" "$($D image inspect --format '{{.Size}}' "$r" 2>/dev/null)"
done < "$RES/images.csv"
$D system df > "$RES/engine_${mode}_system_df.txt" 2>&1
$D images --digests --format '{{.Repository}},{{.Size}}' > "$RES/engine_${mode}_images.txt" 2>&1
kill "$pid"; wait "$pid" 2>/dev/null
measure after_daemon_stop ""
mount | grep "$E" | awk '{print $3}' | xargs -r umount 2>/dev/null
find "$E/data" -maxdepth 3 -type d | sed "s#$E/data#data-root#" > "$RES/engine_${mode}_dirs.txt"
[ "${KEEP_ENGINE_DATA:-0}" = 1 ] || rm -rf "$E"; cat "$csv"
