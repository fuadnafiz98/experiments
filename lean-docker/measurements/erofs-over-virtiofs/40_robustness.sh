#!/usr/bin/env bash
# Experiment 7: remount cycles, same file mounted twice, host mutating a mounted layer file.
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LABEL="${1:-cache-auto}"; LOG="$HERE/logs/40_robustness_$LABEL.log"; R="$SHARE/rw"
{
cat "$RUN/boot.info"
echo "## 7a. 30 mount/read/umount cycles, alternating file / file-dio / loop, page cache dropped each time"
./gx '. /ctl/lib.sh; for k in $(seq 30); do m=$(echo file file-dio loop | cut -d" " -f$((k%3+1))); att $m $L/l3.zstd.erofs /m/c >/dev/null; drop; (cd /m/c && find . -type f | sort | xargs cat | sha256sum | cut -c1-16); det /m/c; done | sort | uniq -c; echo "leftover erofs mounts: $(grep -c " erofs " /proc/mounts) loops: $(losetup -a | wc -l)"'
echo "## 7b. one layer file mounted twice at once (file-backed + file-backed, file-backed + loop)"
./gx '. /ctl/lib.sh; att file $L/l2.erofs /m/a; att file $L/l2.erofs /m/b; att loop $L/l2.erofs /m/c; for d in a b c; do (cd /m/$d && find . -type f | sort | xargs cat | sha256sum | cut -c1-16); done | uniq -c; det /m/a; det /m/b; det /m/c'
for mode in file loop; do
echo "## 7c[$mode]. host replaces the layer by rename while mounted (new inode under the same name)"
cp "$SHARE/layers/l2.erofs" "$R/mut.erofs"
./gx ". /ctl/lib.sh; dmesg -c >/dev/null; att $mode /lp/rw/mut.erofs /m/mut; (cd /m/mut && find . -type f | sort | xargs cat | sha256sum | cut -c1-16)"
cp "$SHARE/layers/l3.erofs" "$R/.new" && mv "$R/.new" "$R/mut.erofs"
./gx '. /ctl/lib.sh; drop; (cd /m/mut && find . -type f | sort | xargs cat | sha256sum | cut -c1-16); echo "^ same digest as before = old inode still served"; mkdir -p /m/mut2; mnt /lp/rw/mut.erofs /m/mut2 erofs ro; ls /m/mut2/usr/local/bin | head -3 | tr "\n" " "; echo "<- second mount of the same NAME shows the new image"; umount /m/mut2; det /m/mut; dmesg -c | grep -v "mounted with\|drop_caches\|capacity" | tail -3'
echo "## 7d[$mode]. host overwrites the mounted file in place with other data (same size)"
cp "$SHARE/layers/l2.erofs" "$R/mut.erofs"
./gx ". /ctl/lib.sh; att $mode /lp/rw/mut.erofs /m/mut; (cd /m/mut && find . -type f | sort | xargs cat | sha256sum | cut -c1-16)"
head -c "$(stat -c %s "$R/mut.erofs")" /dev/urandom | dd of="$R/mut.erofs" conv=notrunc bs=1M status=none
./gx '. /ctl/lib.sh; (cd /m/mut && find . -type f | sort | xargs cat 2>/tmp/err | sha256sum | cut -c1-16); echo "warm-cache read errors: $(wc -l < /tmp/err)"; drop; (cd /m/mut && find . -type f 2>/tmp/err1 | sort | xargs cat 2>/tmp/err | sha256sum | cut -c1-16); echo "cold read: find errors $(wc -l < /tmp/err1), cat errors $(wc -l < /tmp/err); first: $(head -1 /tmp/err1 /tmp/err | grep -v "^==" | head -2 | tr "\n" " ")"; dmesg -c | grep -v "mounted with\|drop_caches\|capacity" | tail -4; det /m/mut && echo "umount ok"'
echo "## 7e[$mode]. host truncates the mounted file to 0"
cp "$SHARE/layers/l2.erofs" "$R/mut.erofs"
./gx ". /ctl/lib.sh; att $mode /lp/rw/mut.erofs /m/mut; ls /m/mut | wc -l"
: > "$R/mut.erofs"
./gx '. /ctl/lib.sh; drop; (cd /m/mut && find . -type f 2>/tmp/err1 | sort | xargs -r cat 2>/tmp/err | sha256sum | cut -c1-16); echo "cold read after truncate: find errors $(wc -l < /tmp/err1), cat errors $(wc -l < /tmp/err); first: $(head -1 /tmp/err1 /tmp/err | grep -v "^==" | head -2 | tr "\n" " ")"; dmesg -c | grep -v "mounted with\|drop_caches" | tail -4; det /m/mut && echo "umount ok"; echo "guest still alive: $(uname -r)"'
done
rm -f "$R/mut.erofs"
} 2>&1 | tee "$LOG"
