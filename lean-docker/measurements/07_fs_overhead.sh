#!/usr/bin/env bash
# Fixed cost of a writable filesystem stored as one sparse host file (per container / per volume).
# For each filesystem and nominal size: allocated bytes of the backing file right after mkfs, after a loop mount
# has been idle for 20 s (ext4 lazy inode-table init, journals, log writes), after writing 100 MB + sync,
# and after deleting it + sync + fstrim (loop devices turn discard into hole punching in the backing file).
set -uo pipefail
. "$(dirname "$0")/00_env.sh"
W="$SCRATCH/fsov"; mkdir -p "$W/mnt"
csv="$RES/fs_overhead.csv"
echo "fs,variant,nominal,mkfs_options,after_mkfs_alloc,after_mount_idle20s_alloc,after_write100M_alloc,after_delete_fstrim_alloc,after_umount_alloc,fs_reported_used_empty_bytes" > "$csv"
alloc() { sync "$1"; echo $(( $(stat -c %b "$1") * 512 )); }
run() { # fs variant nominal mountopts mkfs-cmd...
  local fs=$1 var=$2 nom=$3 mopts=$4; shift 4
  local img="$W/$fs.$var.$nom.img"; rm -f "$img"; truncate -s "$nom" "$img"
  if ! "$@" "$img" > "$W/mkfs.log" 2>&1; then echo "$fs,$var,$nom,\"$*\",MKFS_FAILED: $(tail -1 "$W/mkfs.log" | tr ',' ';'),,,,," >> "$csv"; rm -f "$img"; return; fi
  local a0 a1 a2 a3 a4 used; a0=$(alloc "$img")
  if mount -o "loop${mopts:+,$mopts}" "$img" "$W/mnt" 2> "$W/mount.log"; then
    sleep 20; sync -f "$W/mnt"; a1=$(alloc "$img")
    used=$(df --output=used -B1 "$W/mnt" | tail -1 | tr -d ' ')
    dd if=/dev/urandom of="$W/mnt/blob" bs=1M count=100 status=none; sync -f "$W/mnt"; a2=$(alloc "$img")
    rm -f "$W/mnt/blob"; sync -f "$W/mnt"; fstrim "$W/mnt" 2>> "$W/mount.log" || echo "fstrim failed: $fs $var" >&2
    sync -f "$W/mnt"; a3=$(alloc "$img"); umount "$W/mnt"; a4=$(alloc "$img")
  else a1="MOUNT_FAILED: $(tr ',\n' '; ' < "$W/mount.log")"; a2=; a3=; a4=; used=; fi
  echo "$fs,$var,$nom,\"$*\",$a0,$a1,$a2,$a3,$a4,$used" >> "$csv"; rm -f "$img"
}
for nom in 1G 64G; do
  run ext4 default            $nom "" mkfs.ext4 -q -F
  run ext4 default_noinit     $nom "noinit_itable" mkfs.ext4 -q -F
  run ext4 lazy_nodiscard     $nom "" mkfs.ext4 -q -F -E lazy_itable_init=1,lazy_journal_init=1,nodiscard
  run ext4 nojournal          $nom "" mkfs.ext4 -q -F -O ^has_journal
  run ext4 nojournal_lazy_nodiscard_noinit $nom "noinit_itable" mkfs.ext4 -q -F -O ^has_journal -E lazy_itable_init=1,nodiscard
  run ext4 nojournal_fewinodes_noinit $nom "noinit_itable" mkfs.ext4 -q -F -O ^has_journal,^resize_inode -m 0 -i 1048576 -E lazy_itable_init=1,nodiscard
  run xfs  default            $nom "" mkfs.xfs -q -f
  run btrfs default           $nom "" mkfs.btrfs -q -f
  run btrfs single_metadata   $nom "" mkfs.btrfs -q -f -m single
  run f2fs default            $nom "" mkfs.f2fs -q -f
done
rmdir "$W/mnt"; rm -rf "$W"
cat "$csv"
