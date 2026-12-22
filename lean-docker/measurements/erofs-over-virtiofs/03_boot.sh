#!/usr/bin/env bash
# Start two virtiofsd instances (share under test + control share) and the QEMU guest.
# usage: 03_boot.sh [cache-mode=auto] [guest-MiB=512] [extra virtiofsd flags for the share under test...]
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
CACHE="${1:-auto}"; MEM="${2:-512}"; shift 2 2>/dev/null || true
rm -rf "$CTL/in" "$CTL/out"; mkdir -p "$CTL/in" "$CTL/out"; rm -f "$RUN"/*.sock "$RUN"/*.pid
VFSD=/usr/libexec/virtiofsd
$VFSD --socket-path="$RUN/lp.sock" --shared-dir="$SHARE" --cache="$CACHE" --xattr --sandbox=chroot "$@" > "$RUN/vfsd-lp.log" 2>&1 &
echo $! > "$RUN/vfsd-lp.pid"
$VFSD --socket-path="$RUN/ctl.sock" --shared-dir="$CTL" --cache=never --sandbox=chroot > "$RUN/vfsd-ctl.log" 2>&1 &
echo $! > "$RUN/vfsd-ctl.pid"
for s in lp ctl; do for i in $(seq 50); do [ -S "$RUN/$s.sock" ] && break; sleep 0.1; done; done
echo "virtiofsd(lp): --cache=$CACHE --xattr --sandbox=chroot $*" > "$RUN/boot.info"
# the same image files are also attached as read-only virtio-blk devices for the block-device comparison
qemu-system-x86_64 -accel "${ACCEL:-tcg,thread=multi}" -cpu max -smp 2 -m "$MEM" \
  -object memory-backend-memfd,id=mem,size="${MEM}M",share=on -numa node,memdev=mem \
  -kernel "$KERN/boot/vmlinuz-$KV" -initrd "$W/initrd.gz" \
  -append "console=ttyS0 panic=-1 quiet loglevel=4 rdinit=/init" -no-reboot \
  -display none -monitor none -serial "file:$RUN/serial.log" \
  -chardev socket,id=c0,path="$RUN/lp.sock" -device vhost-user-fs-pci,chardev=c0,tag=lp \
  -chardev socket,id=c1,path="$RUN/ctl.sock" -device vhost-user-fs-pci,chardev=c1,tag=ctl \
  -drive file="$SHARE/layers/l1.erofs",if=none,format=raw,readonly=on,id=d0 -device virtio-blk-pci,drive=d0 \
  -drive file="$SHARE/layers/big.erofs",if=none,format=raw,readonly=on,id=d1 -device virtio-blk-pci,drive=d1 \
  > "$RUN/qemu.log" 2>&1 &
echo $! > "$RUN/qemu.pid"
t0=$(date +%s)
until [ -f "$CTL/out/ready" ]; do
  kill -0 "$(cat "$RUN/qemu.pid")" 2>/dev/null || { echo "qemu died"; cat "$RUN/qemu.log"; tail -20 "$RUN/serial.log"; exit 1; }
  [ $(( $(date +%s) - t0 )) -gt 600 ] && { echo timeout; tail -20 "$RUN/serial.log"; exit 1; }
  sleep 1
done
echo 0 > "$RUN/seq"
echo "guest ready after $(( $(date +%s) - t0 ))s (cache=$CACHE mem=${MEM}M)"; cat "$RUN/serial.log" | tail -3
