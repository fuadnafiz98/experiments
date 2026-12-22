#!/usr/bin/env bash
# Experiment 5: layers created on the host after the guest booted; host-side delete and space release.
# usage: 30_late_layers.sh LABEL
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LABEL="${1:-cache-auto}"; LOG="$HERE/logs/30_late_layers_$LABEL.log"
L="$SHARE/layers"; VP=$(cat "$RUN/vfsd-lp.pid")
alloc() { stat -c '%b*512' "$1" 2>/dev/null | bc; }
vfds() { ls -l /proc/$VP/fd 2>/dev/null | grep -c "$1" ; }
{
cat "$RUN/boot.info"; echo "guest uptime: $(./gx 'cut -d" " -f1 /proc/uptime') s"
echo "## 5a. new layer written in place by the host, guest mounts it at once"
./gx 'ls /lp/layers/late1.erofs /lp/layers/late2.erofs 2>&1'       # prime negative dentries in the guest
t=$(mktemp -d -p "$W"); mkdir "$t/late"; head -c 5000000 /dev/urandom > "$t/late/blob"; echo "late layer 1" > "$t/late/hello"
mkfs.erofs --quiet -b 4096 "$L/late1.erofs" "$t"; hs=$(sha256sum "$t/late/blob" | cut -d' ' -f1)
./gx '. /ctl/lib.sh; att file $L/late1.erofs /m/late1 && cat /m/late1/late/hello && sha256sum /m/late1/late/blob' | tee "$RUN/late1.out"
grep -q "$hs" "$RUN/late1.out" && echo "5a content sha256 matches host: PASS" || echo "5a: FAIL"
echo "## 5b. new layer built under a temporary name, then renamed into place (atomic publish)"
echo "late layer 2" > "$t/late/hello"; mkfs.erofs --quiet -b 4096 "$L/.tmp-late2" "$t"; mv "$L/.tmp-late2" "$L/late2.erofs"
./gx '. /ctl/lib.sh; att file $L/late2.erofs /m/late2 && cat /m/late2/late/hello; att loop $L/late2.erofs /m/late2l && cat /m/late2l/late/hello; det /m/late2l'
echo "## 5c. overlay using a boot-time layer plus the two late layers"
./gx '. /ctl/lib.sh; att file $L/l1.erofs /m/l1; mkdir -p /m/mg; mnt overlay /m/mg overlay ro lowerdir=/m/late2:/m/late1:/m/l1 && cat /m/mg/late/hello && ls /m/mg | tr "\n" " "; echo; umount /m/mg; det /m/l1'
rm -rf "$t"
echo "## 5d. host deletes a layer after the guest unmounted it"
cp "$L/big.zstd.erofs" "$L/del1.erofs"; cp "$L/big.zstd.erofs" "$L/del2.erofs"; sync
./gx '. /ctl/lib.sh; att file $L/del1.erofs /m/d1 && att file $L/del2.erofs /m/d2 && head -c 1000000 /m/d1/big | sha256sum && head -c 1000000 /m/d2/big | sha256sum; det /m/d1; echo "guest unmounted d1 (d2 stays mounted)"'
echo "virtiofsd open fds on del1: $(vfds del1.erofs), on del2: $(vfds del2.erofs)"
u0=$(df -B1 --output=used "$W" | tail -1); echo "host: del1 allocated $(alloc "$L/del1.erofs") bytes; fs used before rm: $u0"
rm "$L/del1.erofs"; sync; u1=$(df -B1 --output=used "$W" | tail -1)
echo "host: after rm del1 (unmounted in guest): fs used $u1, delta $((u1-u0)) bytes; virtiofsd fds on del1: $(vfds del1.erofs)"
echo "## 5e. host deletes a layer that is STILL mounted in the guest"
rm "$L/del2.erofs"; sync; u2=$(df -B1 --output=used "$W" | tail -1)
echo "host: after rm del2 (still mounted): fs used $u2, delta $((u2-u1)) bytes; virtiofsd fds on deleted del2: $(vfds 'del2.erofs (deleted)')"
./gx '. /ctl/lib.sh; drop; sha256sum /m/d2/big; ls -l /lp/layers/del2.erofs 2>&1; det /m/d2; echo unmounted d2'
echo "reference sha256 of big: $(cat "$W/ref/big.sha256")"
sleep 2; sync; u3=$(df -B1 --output=used "$W" | tail -1)
echo "host: after guest unmounted d2: fs used $u3, delta $((u3-u2)) bytes; virtiofsd fds on del2: $(vfds del2.erofs)"
./gx '. /ctl/lib.sh; det /m/late1; det /m/late2; dmesg -c | grep -v "mounted with root\|drop_caches\|capacity change" | tail -5'
rm -f "$L/late1.erofs" "$L/late2.erofs"
} 2>&1 | tee "$LOG"
