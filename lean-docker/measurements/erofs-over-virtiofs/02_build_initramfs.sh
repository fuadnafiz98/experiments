#!/usr/bin/env bash
# Build the diskless guest: busybox-static + a few host (glibc) tools with their libraries + 3 kernel modules.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
R="$W/initramfs"; rm -rf "$R"; mkdir -p "$R"/{bin,sbin,etc,proc,sys,dev,tmp,run,modules,lib,lib64,usr/bin,usr/sbin}
cp /usr/bin/busybox "$R/bin/busybox"
for a in $("$R/bin/busybox" --list); do [ -e "$R/bin/$a" ] || ln -s busybox "$R/bin/$a"; done
gcc -O2 -static -o "$R/bin/rr" "$HERE/rr.c"; gcc -O2 -static -o "$R/bin/mnt" "$HERE/mnt.c"
# GNU tools override busybox applets where option coverage matters
TOOLS="bash awk mount umount losetup fstrim blockdev findmnt mke2fs find stat sha256sum getfattr setfattr getcap dd du df truncate fallocate xargs tar cat ls chown chmod ln mv cp rm mkdir sync chroot blkdiscard lsblk free filefrag fsck.ext4 nsenter unshare"
for t in $TOOLS; do
  p=$(PATH=/usr/sbin:/usr/bin:/sbin:/bin command -v "$t"); rm -f "$R/bin/$t"; cp -L "$p" "$R/bin/$t"
  ldd "$p" 2>/dev/null | grep -o '/[^ ]*' | while read -r l; do mkdir -p "$R$(dirname "$l")"; cp -L --update=none "$l" "$R$l"; done || true
done
ln -sf mke2fs "$R/bin/mkfs.ext4"; cp /etc/mke2fs.conf "$R/etc/"
echo 'root:x:0:0:root:/:/bin/sh' > "$R/etc/passwd"; echo 'root:x:0:' > "$R/etc/group"
for m in fs/fuse/virtiofs fs/erofs/erofs fs/overlayfs/overlay; do
  zstd -dqf "$KERN/lib/modules/$KV/kernel/$m.ko.zst" -o "$R/modules/$(basename $m).ko"
done
cp "$HERE/guest_init.sh" "$R/init"; chmod +x "$R/init"
(cd "$R" && find . | cpio -o -H newc --quiet | gzip -1 > "$W/initrd.gz")
ls -l "$W/initrd.gz"
