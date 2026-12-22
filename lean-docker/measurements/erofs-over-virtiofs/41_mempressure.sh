#!/usr/bin/env bash
# Experiment 7 (memory pressure): boot a small guest and read a 700 MiB file through each attach mode.
# usage: 41_mempressure.sh (boot the guest first with: 03_boot.sh auto 256)
. "$(dirname "$0")/00_env.sh"; cd "$HERE"; LOG="$HERE/logs/41_mempressure.log"
{
cat "$RUN/boot.info"; echo "reference sha256: $(cat "$W/ref/big.sha256")"
./gx 'grep MemTotal /proc/meminfo'
for m in "file big" "file-dio big" "loop big" "loop-dio big" "file big.zstd" "file-dio big.zstd"; do set -- $m
  GX_TIMEOUT=1500 ./gx ". /ctl/lib.sh; dmesg -c >/dev/null; att $1 \$L/$2.erofs /m/big >/dev/null; drop; echo \"[$1 $2] before: \$(mem)\"; timeit \"sha256sum $1 $2\" sha256sum /m/big/big; echo \"[$1 $2] after:  \$(mem)\"; det /m/big; dmesg -c | grep -iE 'oom|lockup|error|hung|allocation fail' | cut -c1-160 | head -4"
done
} 2>&1 | tee "$LOG"
