# Helpers: mount every layer's plain EROFS file (kernel erofs via loop) and stack them with overlayfs.
# This is the proposed design itself: one immutable EROFS file per layer, merged read-only by the kernel.
LM="$SCRATCH/lm"; MERGED="$SCRATCH/merged"
mount_layer() { local d=$1; mkdir -p "$LM/$d"; mountpoint -q "$LM/$d" || mount -t erofs -o loop,ro "$SCRATCH/erofs_plain/$d.erofs" "$LM/$d"; }
mount_image() { # name -> merged read-only rootfs at $MERGED/<name>
  local name=$1 lower="" n=0 d
  mkdir -p "$MERGED/$name"; mountpoint -q "$MERGED/$name" && return
  for d in $(layers_of "$name"); do mount_layer "$d"; lower="$d${lower:+:$lower}"; n=$((n+1)); done   # topmost first
  if [ "$n" = 1 ]; then mount --bind "$LM/$lower" "$MERGED/$name"
  else (cd "$LM" && mount -t overlay overlay -o "ro,lowerdir=$lower" "$MERGED/$name"); fi
}
umount_all() { local m; for m in $(mount | awk '{print $3}' | grep -E "^($MERGED|$LM)/" | sort -r); do umount "$m"; done; }
