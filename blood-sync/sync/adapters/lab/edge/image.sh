#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
fanout=$(realpath "${2:?fanout binary}")
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
adapters=$(realpath ../..)
root="$out/root"
rm -rf "$root"
mkdir -p "$root"/{bin,dev,proc,sys,tmp,data,etc/ssl,modules,app/lab/edge,app/build,usr/bin}
cp "$busybox" "$root/bin/busybox"
for name in sh mount umount ip insmod nc sleep cat poweroff ls sysctl reboot sync; do ln -s busybox "$root/bin/$name"; done
place() {
  cp -L "$1" "$2"
  ldd "$1" | grep -oE '/[^ ]+' | while read -r library; do
    mkdir -p "$root$(dirname "$library")"
    cp -Ln "$library" "$root$library"
  done
}
place "$(node -p process.execPath)" "$root/usr/bin/node"
place "$(command -v openssl)" "$root/usr/bin/openssl"
place "$fanout" "$root/app/lab/edge/fanout"
place "$adapters/build/worker" "$root/app/build/worker"
cp -L /etc/ssl/openssl.cnf "$root/etc/ssl/"
cp "$adapters"/*.mjs "$adapters/package.json" "$root/app/"
cp -r "$adapters/service" "$adapters/node_modules" "$root/app/"
cp serve.mjs proxy.mjs "$root/app/lab/edge/"
modules=/usr/lib/modules/$(uname -r)/kernel
for module in net/core/failover drivers/net/net_failover drivers/net/virtio_net; do
  zstd -dqf "$modules/$module.ko.zst" -o "$root/modules/$(basename "$module").ko"
done
cat > "$root/serve" <<'S'
#!/bin/sh
ulimit -n 65536
cd /app
exec node --max-old-space-size="${HEAP:-96}" --max-semi-space-size="${SEMI:-4}" lab/edge/serve.mjs /app/lab/edge/fanout
S
cat > "$root/init" <<'S'
#!/bin/sh
export PATH=/bin:/usr/bin HOME=/tmp TMPDIR=/data MALLOC_ARENA_MAX=2
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev 2>/dev/null
mount -t tmpfs tmp /tmp
[ "$DISK" != /dev/vdb ] || for module in failover net_failover virtio_net; do insmod /modules/$module.ko 2>/dev/null; done
case "$DISK" in
  /dev/*) mount -t ext4 -o "$MOUNT" "$DISK" /data ;;
  *) mount -t hostfs -o "$DISK" none /data ;;
esac || poweroff -f
device=eth0
[ -e /sys/class/net/vec0 ] && device=vec0
ip link set lo up
ip addr add 10.9.0.1/16 dev $device
echo 100000 > /sys/class/net/$device/tx_queue_len
ip link set $device up
[ "$DISK" = /dev/vdb ] || echo 2 > /proc/sys/kernel/io_uring_disabled
echo 1048576 > /proc/sys/fs/file-max
nc -l -p 9000 -e /serve
sync
poweroff -f
S
chmod +x "$root/init" "$root/serve"
truncate -s 400M "$out/root.img"
mke2fs -q -F -t ext4 -d "$root" "$out/root.img"
