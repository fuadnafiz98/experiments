#!/usr/bin/env bash
# Experiment 4: overlayfs over file-backed EROFS lowers on virtiofs, with three kinds of upper.
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; cp guest_workload.py "$CTL/workload.py"
MODE="${1:-file}"; LOG="$HERE/logs/20_overlay_$MODE.log"
rm -f "$SHARE/rw/c1.img"; rm -rf "$SHARE/rw/direct"
./gx > "$LOG" 2>&1 <<EOS
. /ctl/lib.sh; dmesg -c > /dev/null
for i in 1 2 3 4 5; do att $MODE \$L/l\$i.erofs /m/l\$i; done
LOWER=/m/l5:/m/l4:/m/l3:/m/l2:/m/l1
run() { # run LABEL UPPERBASE
  mkdir -p \$2/upper \$2/work /m/merged
  mnt overlay /m/merged overlay "lowerdir=\$LOWER,upperdir=\$2/upper,workdir=\$2/work,redirect_dir=on" || { dmesg -c | tail -12; return 1; }
  grep ' /m/merged ' /proc/mounts | cut -c1-200
  echo "--- workload on \$1"; chroot /m/merged /usr/local/bin/python3 - < /ctl/workload.py
  echo "--- upper artefacts (\$1)"
  find \$2/upper -type c | head -3 | xargs -r stat -c 'whiteout %n rdev=%t,%T'
  getfattr -R -h -d -m 'trusted.overlay' \$2/upper 2>/dev/null | grep -B1 -E 'opaque|redirect' | grep -v '^--' | head -8
  echo "upper size: \$(du -sh \$2/upper | cut -f1)"
  umount /m/merged && echo "umount merged ok"; dmesg -c | grep -v drop_caches | tail -8
}
echo "=== (a) upper on tmpfs"; mkdir -p /up/tmpfs; mount -t tmpfs tmpfs /up/tmpfs; run tmpfs /up/tmpfs; umount /up/tmpfs
echo "=== (b) upper on ext4 in a sparse file on the virtiofs share, loop + discard"
truncate -s 4G /lp/rw/c1.img && mkfs.ext4 -q -E lazy_itable_init=1,nodiscard /lp/rw/c1.img && echo "mkfs ok"
dev=\$(losetup -f --show /lp/rw/c1.img); mkdir -p /up/ext4; mount -t ext4 -o discard \$dev /up/ext4 && grep ' /up/ext4 ' /proc/mounts
cat /sys/block/\${dev#/dev/}/queue/discard_max_bytes
run ext4-on-share /up/ext4; sync; umount /up/ext4; losetup -d \$dev; ls -ls /lp/rw/c1.img
echo "=== (c) upper directly on the virtiofs share"
mkdir -p /lp/rw/direct; run virtiofs-direct /lp/rw/direct
echo "=== (c2) same, with userxattr and without redirect_dir"
mkdir -p /lp/rw/direct2/upper /lp/rw/direct2/work
mnt overlay /m/merged overlay "lowerdir=\$LOWER,upperdir=/lp/rw/direct2/upper,workdir=/lp/rw/direct2/work,userxattr" && { chroot /m/merged /usr/local/bin/python3 - < /ctl/workload.py; umount /m/merged; }
dmesg -c | grep -v drop_caches | tail -8
for i in 1 2 3 4 5; do det /m/l\$i; done; echo "lowers detached"
EOS
cat "$LOG"
