#!/usr/bin/env bash
# Experiments 5d/5e (precise) and 6: space release on a dedicated host filesystem mounted at $SHARE/rw
# (host: truncate -s 3G hostfs.img; mkfs.ext4; mount -o loop hostfs.img $SHARE/rw) so that df is exact.
# usage: 31_reclaim.sh LABEL
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LABEL="${1:-cache-auto}"; LOG="$HERE/logs/31_reclaim_$LABEL.log"
R="$SHARE/rw"; VP=$(cat "$RUN/vfsd-lp.pid")
used() { sync -f "$R"; df -B1 --output=used "$R" | tail -1 | tr -d ' '; }
alloc() { echo $(( $(stat -c %b "$1") * 512 )); }
vfds() { ls -l /proc/$VP/fd 2>/dev/null | grep -c "$1"; }
mib() { awk -v b="$1" 'BEGIN{printf "%.1f MiB", b/1048576}'; }
rm -rf "$R"/*.img "$R"/del*.erofs
{
cat "$RUN/boot.info"; findmnt -n -o SOURCE,FSTYPE,SIZE "$R"
echo "## 5d. host rm of a layer the guest has unmounted"
cp "$SHARE/layers/l1.erofs" "$R/del1.erofs"; cp "$SHARE/layers/l1.erofs" "$R/del2.erofs"; u0=$(used); echo "host used with del1+del2: $(mib $u0)"
./gx '. /ctl/lib.sh; att file /lp/rw/del1.erofs /m/d1; att file /lp/rw/del2.erofs /m/d2; cat /m/d1/etc/debian_version /m/d2/etc/debian_version; det /m/d1; echo "d1 unmounted, d2 still mounted"'
echo "virtiofsd fds: del1=$(vfds del1.erofs) del2=$(vfds del2.erofs)"
rm "$R/del1.erofs"; u1=$(used); echo "after host rm del1: used $(mib $u1) (delta $(mib $((u1-u0)))); virtiofsd fds on 'del1.erofs (deleted)': $(vfds 'del1.erofs (deleted)')"
sleep 3; u1b=$(used); echo "3 s later: used $(mib $u1b); fds: $(vfds 'del1.erofs (deleted)')"
./gx 'ls /lp/rw/ >/dev/null; stat /lp/rw/del1.erofs 2>&1 | head -1'
u1c=$(used); echo "after guest re-lookup of the name (ENOENT): used $(mib $u1c); fds: $(vfds 'del1.erofs (deleted)')"
./gx 'echo 2 > /proc/sys/vm/drop_caches; echo "guest dropped dentries/inodes"'; sleep 1
u1d=$(used); echo "after guest drop_caches=2: used $(mib $u1d) (delta vs start $(mib $((u1d-u0)))); fds: $(vfds 'del1.erofs (deleted)')"
echo "## 5e. host rm of a layer still mounted in the guest"
rm "$R/del2.erofs"; u2=$(used); echo "after host rm del2 (mounted): used $(mib $u2); fds deleted-del2: $(vfds 'del2.erofs (deleted)')"
./gx '. /ctl/lib.sh; drop; find /m/d2 -type f | xargs cat | sha256sum; det /m/d2; echo d2 unmounted'; sleep 1
u3=$(used); echo "after guest umount d2: used $(mib $u3); fds: $(vfds 'del2.erofs (deleted)')"
./gx 'echo 2 > /proc/sys/vm/drop_caches'; sleep 1; u4=$(used); echo "after guest drop_caches=2: used $(mib $u4); fds: $(vfds 'del2.erofs (deleted)')"

echo "## 6a. sparse ext4 image on the share, loop WITHOUT discard mount option, then fstrim"
./gx 'truncate -s 2G /lp/rw/c1.img && mkfs.ext4 -q -E nodiscard /lp/rw/c1.img && dev=$(losetup -f --show /lp/rw/c1.img) && echo $dev > /tmp/c1dev && mkdir -p /up/c1 && mount -t ext4 $dev /up/c1 && grep " /up/c1 " /proc/mounts; b=${dev#/dev/}; echo "loop discard_max_bytes=$(cat /sys/block/$b/queue/discard_max_bytes) granularity=$(cat /sys/block/$b/queue/discard_granularity) write_zeroes_max=$(cat /sys/block/$b/queue/write_zeroes_max_bytes)"; sync'
a0=$(alloc "$R/c1.img"); echo "host: c1.img apparent $(mib $(stat -c %s "$R/c1.img")), allocated after mkfs+mount $(mib $a0)"
./gx 'dd if=/dev/urandom of=/up/c1/blob bs=1M count=200 conv=fsync 2>&1 | tail -1; sync'
a1=$(alloc "$R/c1.img"); echo "host: allocated after writing 200 MiB: $(mib $a1)"
./gx 'rm /up/c1/blob; sync; sleep 2; echo "guest deleted blob; guest df used: $(df -m /up/c1 | tail -1 | awk "{print \$3}") MiB"'
a2=$(alloc "$R/c1.img"); echo "host: allocated after guest rm (no discard): $(mib $a2)"
./gx 'dmesg -c >/dev/null; fstrim -v /up/c1; sync; dmesg -c | tail -3'
a3=$(alloc "$R/c1.img"); echo "host: allocated after fstrim: $(mib $a3)  -> reclaimed $(mib $((a2-a3)))"
echo "## 6b. remount with -o discard (online discard)"
./gx 'umount /up/c1 && mount -t ext4 -o discard $(cat /tmp/c1dev) /up/c1 && grep " /up/c1 " /proc/mounts; dd if=/dev/urandom of=/up/c1/blob2 bs=1M count=200 conv=fsync 2>&1 | tail -1; sync'
b1=$(alloc "$R/c1.img"); echo "host: allocated after writing 200 MiB: $(mib $b1)"
./gx 'rm /up/c1/blob2; sync; sleep 6; sync; echo deleted'
b2=$(alloc "$R/c1.img"); echo "host: allocated after guest rm with online discard: $(mib $b2)  -> reclaimed $(mib $((b1-b2)))"
echo "## 6c. direct fallocate(PUNCH_HOLE) and blkdiscard paths"
./gx 'dd if=/dev/urandom of=/lp/rw/plain.bin bs=1M count=64 conv=fsync 2>&1 | tail -1'
p1=$(alloc "$R/plain.bin"); ./gx 'fallocate -p -o 0 -l 32M /lp/rw/plain.bin; echo "fallocate punch rc=$?"; fallocate -z -o 32M -l 16M /lp/rw/plain.bin; echo "fallocate zero-range rc=$?"'
p2=$(alloc "$R/plain.bin"); echo "host: plain file on share allocated $(mib $p1) -> $(mib $p2) after guest fallocate -p 32 MiB (+ zero-range 16 MiB)"
echo "## 6d. delete the whole upper image: from the guest (c1) and from the host (c2)"
./gx 'truncate -s 2G /lp/rw/c2.img && mkfs.ext4 -q /lp/rw/c2.img && dev=$(losetup -f --show /lp/rw/c2.img) && echo $dev > /tmp/c2dev && mkdir -p /up/c2 && mount -t ext4 -o discard $dev /up/c2 && dd if=/dev/urandom of=/up/c2/blob bs=1M count=150 conv=fsync 2>&1 | tail -1; dd if=/dev/urandom of=/up/c1/blob3 bs=1M count=150 conv=fsync 2>&1 | tail -1; sync'
d0=$(used); echo "host used with c1 ($(mib $(alloc "$R/c1.img"))) and c2 ($(mib $(alloc "$R/c2.img"))): $(mib $d0)"
./gx 'umount /up/c1 && losetup -d $(cat /tmp/c1dev) && rm /lp/rw/c1.img && echo "guest: umount + losetup -d + rm c1.img done"'
d1=$(used); echo "host after guest-side rm of c1.img: used $(mib $d1) (delta $(mib $((d1-d0)))); file exists on host: $([ -e "$R/c1.img" ] && echo yes || echo no); virtiofsd fds: $(vfds c1.img)"
./gx 'umount /up/c2 && losetup -d $(cat /tmp/c2dev) && echo "guest: umount + losetup -d c2 done"'
rm "$R/c2.img"; d2=$(used); echo "host after host-side rm of c2.img: used $(mib $d2) (delta $(mib $((d2-d1)))); virtiofsd fds on deleted c2: $(vfds 'c2.img (deleted)')"
./gx 'echo 2 > /proc/sys/vm/drop_caches'; sleep 1; d3=$(used); echo "host after guest drop_caches=2: used $(mib $d3); fds: $(vfds 'c2.img (deleted)')"
rm -f "$R/plain.bin"
./gx 'dmesg | grep -iE "error|warn|bug" | tail -5'
} 2>&1 | tee "$LOG"
