#!/usr/bin/env bash
# Experiments 2 and 3: attach every layer in every mode, checksum all files and compare metadata with
# the tar-derived reference. Run once per virtiofsd cache mode (the guest must be booted by 03_boot.sh).
# usage: 10_verify.sh LABEL   (LABEL names the virtiofsd configuration, e.g. cache-auto)
. "$(dirname "$0")/00_env.sh"; cd "$HERE"
LABEL="$1"; LOG="$HERE/logs/10_verify_$LABEL.log"; : > "$LOG"
{ cat "$RUN/boot.info"; ./gx 'uname -r; grep -E " /lp " /proc/mounts'; } | tee -a "$LOG"
echo "## image file sha256 read through virtiofs vs host" | tee -a "$LOG"
./gx 'cd /lp/layers && sha256sum l1.erofs l3.zstd.erofs l5.erofs' > "$RUN/img.sha"; 
grep -E " (l1.erofs|l3.zstd.erofs|l5.erofs)$" "$W/ref/images.sha256" | sort -k2 | diff - <(sort -k2 "$RUN/img.sha") && echo "image sha256: IDENTICAL" | tee -a "$LOG"
for mode in file file-dio loop loop-dio; do
  for var in "" .zstd .lz4hc; do
    for i in 1 2 3 4 5; do
      tag="$LABEL/$mode/l$i$var"
      out=$(./gx ". /ctl/lib.sh; dmesg -c >/dev/null; att $mode \$L/l$i$var.erofs /m/v && { grep ' /m/v ' /proc/mounts; losetup -l -n -O NAME,RO,DIO 2>/dev/null | tr -s ' ' | tr '\n' ';'; echo; drop; manifest /m/v /ctl/out/man/$tag; det /m/v; }; dmesg -c | grep -v 'mounted with root\|capacity change\|per-cpu workers'")
      cmp=$(python3 compare_manifest.py "$W/ref/l$i.manifest" "$CTL/out/man/$tag" 2>&1)
      echo "[$tag] $(echo "$out" | tr '\n' '|')" >> "$LOG"; echo "[$tag] $cmp" | tee -a "$LOG"
    done
  done
done
echo "summary: $(grep -c IDENTICAL "$LOG") identical lines, $(grep -c MISMATCH "$LOG") mismatches" | tee -a "$LOG"
