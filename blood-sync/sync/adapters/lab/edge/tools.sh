#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
mkdir -p "$out"/{download,tools,gvisor,db}
cd "$out/download"
gpg --dearmor < /usr/share/pacman/keyrings/archlinux.gpg > "$out/arch.gpg"
mapfile -t files < <(pacman -Sp nginx nginx-mod-stream haproxy busybox bc ${QEMU:+qemu-system-x86} | awk -F/ '{print $NF}' | sort -u)
for database in core extra; do bsdtar -xf "/var/lib/pacman/sync/$database.db" -C "$out/db"; done
for file in "${files[@]}"; do
  name=$(sed -E 's/-([0-9]+:)?[^-]+-[0-9.]+-(x86_64|any)\.pkg\.tar\.zst$//' <<< "$file")
  address="https://archive.archlinux.org/packages/${file:0:1}/$name/${file//:/%3A}"
  [[ -f $file ]] || curl -fsS --retry 2 -o "$file" "$address"
  curl -fsS --retry 2 -o "$file.sig" "$address.sig"
  wanted=$(grep -rlxF --include=desc -- "$file" "$out/db" | head -1 | xargs awk '/%SHA256SUM%/{getline;print}')
  echo "$wanted  $file" | sha256sum -c --quiet
  gpgv -q --keyring "$out/arch.gpg" "$file.sig" "$file" 2>/dev/null || { echo "bad signature: $file" >&2; exit 1; }
  bsdtar -xf "$file" -C "$out/tools" --exclude '.[A-Z]*'
done
gvisor=https://storage.googleapis.com/gvisor/releases/release/${GVISOR:-20261228}/x86_64/gvisor.tar.zstd
curl -fsSO "$gvisor"
curl -fsSO "$gvisor.sha512"
sha512sum -c --quiet gvisor.tar.zstd.sha512
bsdtar -xf gvisor.tar.zstd -C "$out/gvisor"
echo "ready in $out"
