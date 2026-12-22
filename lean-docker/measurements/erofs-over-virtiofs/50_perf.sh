#!/usr/bin/env bash
# Experiment 8: relative read performance inside one TCG guest. Guest page cache dropped before every
# measurement; host page cache is warm for all modes (the image files were read on the host first).
# usage: 50_perf.sh LABEL [runs=2]
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LABEL="${1:-cache-auto}"; RUNS="${2:-2}"; LOG="$HERE/logs/50_perf_$LABEL.log"
cat "$SHARE"/layers/l1.erofs "$SHARE"/layers/l5.erofs "$SHARE"/layers/big.erofs > /dev/null; find "$SHARE/tree" -type f -print0 | xargs -0 cat > /dev/null
{
cat "$RUN/boot.info"; ./gx 'grep MemTotal /proc/meminfo; nproc'
for run in $(seq "$RUNS"); do for mode in file file-dio loop loop-dio blk plain; do
GX_TIMEOUT=1800 ./gx <<EOS
. /ctl/lib.sh; mode=$mode; run=$run
blkdev() { for d in /sys/block/vd*; do [ "\$(cat \$d/size)" = "\$(( \$1 / 512 ))" ] && echo /dev/\${d##*/}; done; }
case \$mode in
  blk)   mkdir -p /p/l1 /p/big; mnt \$(blkdev 79634432) /p/l1 erofs ro >/dev/null; mnt \$(blkdev 734007296) /p/big erofs ro >/dev/null; WALK=/p/l1; SEQ=/p/big/big ;;
  plain) WALK=/lp/tree; SEQ=/lp/layers/big.erofs ;;
  *)     att \$mode \$L/l1.erofs /p/l1 >/dev/null; att \$mode \$L/big.erofs /p/big >/dev/null; att \$mode \$L/l5.erofs /p/l5 >/dev/null; WALK=/p/l1; SEQ=/p/big/big ;;
esac
cached() { awk '/^Cached:/{print \$2}' /proc/meminfo; }
t() { drop; c0=\$(cached); a=\$(now); "\$@" > /dev/null 2>&1; b=\$(now); c1=\$(cached); awk -v a=\$a -v b=\$b -v c0=\$c0 -v c1=\$c1 'BEGIN{printf "%.2f s, Cached +%.0f MiB", b-a, (c1-c0)/1024}'; }
walk() { find \$WALK -type f -print0 | xargs -0 cat; }
echo "RESULT run=\$run mode=\$mode walk(l1: 2682 files, 78 MiB): \$(t walk)"
echo "RESULT run=\$run mode=\$mode seq(dd bs=1M, \$(( \$(stat -c %s \$SEQ) >> 20 )) MiB): \$(t dd if=\$SEQ of=/dev/null bs=1M)"
drop; echo "RESULT run=\$run mode=\$mode rand4k: \$(rr \$SEQ 3000)"
if [ -d /p/l5 ]; then echo "RESULT run=\$run mode=\$mode read 64 MiB file (cache growth check): \$(t cat /p/l5/data/big.bin)"; fi
if [ \$mode = plain ]; then echo "RESULT run=\$run mode=\$mode read 76 MiB l5.erofs as plain file (cache growth check): \$(t cat /lp/layers/l5.erofs)"; fi
case \$mode in blk) umount /p/l1 /p/big ;; plain) ;; *) det /p/l1; det /p/big; det /p/l5 ;; esac
dmesg -c | grep -iE 'lockup|error|hung' | cut -c1-140 | head -3
EOS
done; done
} 2>&1 | tee "$LOG"
