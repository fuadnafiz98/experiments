#!/usr/bin/env bash
# Experiment 4 (many lowers): 60 distinct tiny EROFS files, then the same files mounted repeatedly to
# reach 200 / 500 / 501 lower layers (also exercises many mounts of one backing file).
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LOG="$HERE/logs/21_many_layers.log"
./gx > "$LOG" 2>&1 <<'EOS'
. /ctl/lib.sh; dmesg -c >/dev/null; mkdir -p /t /mm; cd /
a=$(now); fail=0
for k in $(seq 1 501); do n=$(printf %02d $(( (k-1) % 60 + 1 ))); mkdir -p /t/$k; mnt $L/tiny/t$n.erofs /t/$k erofs ro >/dev/null || fail=$((fail+1)); done
echo "501 file-backed mounts of 60 tiny images: failures=$fail, elapsed $(awk -v a=$a -v b=$(now) 'BEGIN{print b-a}') s, erofs mounts now: $(grep -c ' erofs ' /proc/mounts), loop devices: $(losetup -a | wc -l)"
mem
try() { # try N : overlay with N lowers, /t/N on top
  lower=$(seq $1 -1 1 | sed 's|^|/t/|' | paste -sd:)
  echo "N=$1 option bytes=${#lower}"
  if mnt overlay /mm overlay ro "lowerdir=$lower"; then
    echo "  merged entries: $(ls /mm/tiny | wc -l), common='$(cat /mm/tiny/common)' (top layer is t$(printf %02d $(( ($1-1) % 60 + 1 ))))"; umount /mm
  else dmesg -c | tail -3; fi
}
try 3; try 60; try 200; try 500; try 501
mkdir -p /up; mount -t tmpfs tmpfs /up; mkdir /up/u /up/w
lower=$(seq 60 -1 1 | sed 's|^|/t/|' | paste -sd:)
mnt overlay /mm overlay "lowerdir=$lower,upperdir=/up/u,workdir=/up/w" && { echo x > /mm/tiny/new; rm /mm/tiny/only-07; ls /mm/tiny | wc -l; umount /mm; }
umount /up
a=$(now); for k in $(seq 1 501); do umount /t/$k; done; echo "unmounted all in $(awk -v a=$a -v b=$(now) 'BEGIN{print b-a}') s; erofs mounts left: $(grep -c ' erofs ' /proc/mounts)"
dmesg -c | grep -v "mounted with root" | tail -5
EOS
cat "$LOG"
