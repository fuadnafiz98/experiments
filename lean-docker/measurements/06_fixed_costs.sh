#!/usr/bin/env bash
# One-time fixed costs: engine binaries present on this machine (raw, and bundled as EROFS / squashfs),
# and a stock distro kernel + modules (downloaded and measured only, never booted).
set -uo pipefail
. "$(dirname "$0")/00_env.sh"
W="$SCRATCH/fixed"; rm -rf "$W"; mkdir -p "$W/engine" "$W/cli" "$W/kernel"
csv="$RES/fixed_costs.csv"; echo "group,item,apparent_bytes,allocated_bytes,note" > "$csv"
row() { echo "$1,$2,$(apparent "$3"),$(allocated "$3"),\"$4\"" >> "$csv"; }
# --- engine (what must live in the guest) and CLI (what lives on the host)
for b in dockerd containerd containerd-shim-runc-v2 runc docker-proxy docker-init ctr; do
  [ -x "/usr/bin/$b" ] && { cp -L "/usr/bin/$b" "$W/engine/"; row engine "$b" "/usr/bin/$b" "$(/usr/bin/$b --version 2>/dev/null | head -1 | tr ',' ' ')"; }
done
for b in /usr/bin/docker /usr/libexec/docker/cli-plugins/docker-buildx /usr/libexec/docker/cli-plugins/docker-compose; do
  [ -x "$b" ] && { cp -L "$b" "$W/cli/"; row cli "$(basename $b)" "$b" ""; }
done
row engine "TOTAL raw (7 binaries)" "$W/engine" "dockerd embeds BuildKit; no separate buildkitd on this machine"
row engine "TOTAL raw without ctr" <(cat "$W/engine/"{dockerd,containerd,containerd-shim-runc-v2,runc,docker-proxy,docker-init}) "sum of file sizes" 2>/dev/null
row cli "TOTAL raw" "$W/cli" ""
bundle() { # group dir
  local g=$1 d=$2
  mkfs.erofs --quiet "$W/$g.plain.erofs" "$d";                                   row "$g" "bundle erofs uncompressed" "$W/$g.plain.erofs" ""
  mkfs.erofs --quiet -zlz4hc "$W/$g.lz4hc.erofs" "$d";                           row "$g" "bundle erofs lz4hc" "$W/$g.lz4hc.erofs" ""
  mkfs.erofs --quiet -zzstd,level=19 -C1048576 -E48bit "$W/$g.zstd19.erofs" "$d"; row "$g" "bundle erofs zstd19 1M pcluster" "$W/$g.zstd19.erofs" ""
  mkfs.erofs --quiet -zlzma,level=9 -C1048576 -Eall-fragments,dedupe "$W/$g.lzma.erofs" "$d"; row "$g" "bundle erofs lzma9 1M all-fragments" "$W/$g.lzma.erofs" ""
  mksquashfs "$d" "$W/$g.zstd.sqfs" -comp zstd -Xcompression-level 19 -b 1M -noappend -quiet -no-progress >/dev/null; row "$g" "bundle squashfs zstd19 1M" "$W/$g.zstd.sqfs" ""
  mksquashfs "$d" "$W/$g.xz.sqfs" -comp xz -b 1M -noappend -quiet -no-progress >/dev/null; row "$g" "bundle squashfs xz 1M" "$W/$g.xz.sqfs" ""
}
bundle engine "$W/engine"; bundle cli "$W/cli"
# --- stock distro kernel: Ubuntu 24.04 "virtual" flavour (= generic image + base modules, no linux-modules-extra)
cd "$W/kernel"
kpkg=$(apt-cache depends linux-image-virtual | awk '/Depends: linux-image-/{print $2}')
kver=${kpkg#linux-image-}
apt-get download "$kpkg" "linux-modules-$kver" > apt.log 2>&1 || echo "apt download failed" >&2
for deb in *.deb; do row kernel-ubuntu "$deb (package file)" "$deb" "apt-get download"; dpkg-deb -x "$deb" x >> apt.log 2>&1; done
row kernel-ubuntu "vmlinuz-$kver" "x/boot/vmlinuz-$kver" "bzImage as shipped"
row kernel-ubuntu "modules tree (all base modules)" "x/lib/modules" "$(find x/lib/modules -name '*.ko*' | wc -l) modules; a microVM needs only a handful (virtio, overlay, erofs, netfilter)"
mksquashfs x/lib/modules modules.sqfs -comp zstd -Xcompression-level 19 -noappend -quiet -no-progress >/dev/null; row kernel-ubuntu "modules tree as squashfs zstd19" modules.sqfs ""
# --- Alpine linux-virt (kernel built for VMs): one attempt; skipped if the host is not reachable
if curl -fsS --max-time 60 -o APKINDEX.tar.gz https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/APKINDEX.tar.gz 2> curl.log; then
  v=$(zcat APKINDEX.tar.gz | tr -d '\0' | awk -v RS= '/\nP:linux-virt\n/{for(i=1;i<=NF;i++) if($i ~ /^V:/) print substr($i,3)}' | head -1)
  curl -fsS --max-time 300 -o "linux-virt-$v.apk" "https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/linux-virt-$v.apk" 2>> curl.log
  row kernel-alpine "linux-virt-$v.apk (package file)" "linux-virt-$v.apk" "Alpine 3.21"
  mkdir -p a && tar -xzf "linux-virt-$v.apk" -C a 2>/dev/null
  row kernel-alpine "vmlinuz-virt" a/boot/vmlinuz-virt "bzImage as shipped"
  row kernel-alpine "modules tree" a/lib/modules "$(find a/lib/modules -name '*.ko*' | wc -l) modules (already compressed)"
else echo "kernel-alpine,NOT MEASURED,,,\"dl-cdn.alpinelinux.org not reachable: $(tr ',\n' '; ' < curl.log)\"" >> "$csv"; fi
cd /; rm -rf "$W"; cat "$csv"
