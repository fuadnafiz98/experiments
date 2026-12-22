#!/usr/bin/env bash
# Power the guest off and stop only the processes started by 03_boot.sh.
. "$(dirname "$0")/00_env.sh"
n=$(( $(cat "$RUN/seq") + 1 )); echo 'sync; poweroff -f' > "$CTL/in/$n.sh"; touch "$CTL/in/$n.go"
for i in $(seq 30); do kill -0 "$(cat "$RUN/qemu.pid")" 2>/dev/null || break; sleep 1; done
for p in qemu vfsd-lp vfsd-ctl; do kill "$(cat "$RUN/$p.pid")" 2>/dev/null; done; sleep 1; echo stopped
