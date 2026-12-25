#!/usr/bin/env bash
# Every measurement of this directory, one after the other. Run from reef/ on an idle host:
#   docs/reports/r10/baseline/run.sh <work directory> [step ...]
# Results go to <work directory>/raw, databases (about 12 GB at the peak) beside it. k6 must be on PATH.
set -euo pipefail
work=$1; shift
raw=$work/raw
mkdir -p "$raw"
export OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2 PYTHONPATH=.:docs/reports/r10/baseline
steps=("$@")
((${#steps[@]})) || steps=(versions seed k6 big chat-small chat-full abandon sweep-small sweep-full
    interval write-small write-full write-interval interpreter memory connections vectors exact older)

# Share of the host's CPU time that was idle over five seconds, before a step starts.
load() {
    local before after
    before=$(head -1 /proc/stat); sleep 5; after=$(head -1 /proc/stat)
    printf '%s %s: load %s, idle %s\n' "$(date -u +%FT%TZ)" "$1" "$(cut -d' ' -f1-3 /proc/loadavg)" \
        "$(awk -v a="$before" -v b="$after" 'BEGIN {
            n = split(a, x); split(b, y); for (i = 2; i <= n; i++) total += y[i] - x[i]
            printf "%.1f%%", 100 * (y[5] - x[5]) / total }')" | tee -a "$raw/load.txt"
}

shapes() { python -m benchmarks.read_perf.shapes "$@"; }
sweep() { python -m benchmarks.read_perf.sweep "$@"; }

for step in "${steps[@]}"; do
    load "$step"
    case $step in
        versions)
            {
                uname -sr; lscpu | grep -E '^(Model name|CPU\(s\))'; grep MemTotal /proc/meminfo
                python -c 'import sqlite3, sys, numpy, fastapi, uvicorn
print("Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version, "NumPy", numpy.__version__)
print("FastAPI", fastapi.__version__, "Uvicorn", uvicorn.__version__)'
                k6 version | cut -d' ' -f1-2
            } >"$raw/versions.txt" ;;
        seed)
            shapes seed "$work/small.db" --corpus chat --scale small
            shapes seed "$work/full.db" --corpus chat --scale full
            shapes seed "$work/big.db"
            stat -c '%n %s' "$work/small.db" "$work/full.db" "$work/big.db" | sed 's|.*/||' >"$raw/sizes.txt" ;;
        k6) python -m benchmarks.read_perf.run --runs 5 --out "$raw/k6" ;;
        big)
            shapes measure "$work/big.db" "$raw/big-shapes.json" --max-seconds 20
            shapes ingest "$work/ingest" "$raw/big-ingest.json" ;;
        chat-small | chat-full)
            # A round at full scale takes about half an hour; its shapes vary by a few percent.
            scale=${step#chat-}
            for round in $([[ $scale == full ]] && echo 1 || echo 1 2 3); do
                shapes measure "$work/$scale.db" "$raw/chat-$scale-$round.json" --corpus chat --max-seconds 10
            done ;;
        abandon)
            for scale in small full; do
                for count in 1 5; do
                    sweep "$work/$scale.db" "$raw/abandon-$scale-$count.json" --abandon "$count" --repeats 5
                done
            done ;;
        sweep-small | sweep-full) sweep "$work/${step#sweep-}.db" "$raw/$step.json" ;;
        interval)
            for scale in small full; do
                for seconds in 0.005 0.001 0.0001 0.00001; do
                    sweep "$work/$scale.db" "$raw/interval-$scale-$seconds.json" --switch-interval "$seconds" \
                        --limits default --clients 1,4 --shapes newest_in34,bm25_word,group_person_in34,ann_10
                done
            done ;;
        write-small | write-full)
            python -m benchmarks.write_perf "$work/${step#write-}.db" "$raw/$step.json" \
                --workdir "$work/write" --scale "${step#write-}" --repeats 3 ;;
        write-interval)
            BENCHMARK_SWITCH_INTERVAL=0.00001 python -m benchmarks.write_perf "$work/full.db" \
                "$raw/write-full-interval-0.00001.json" --workdir "$work/write" --only batches --repeats 3 ;;
        interpreter) python -m probes interpreter "$raw/interpreter.json" ;;
        memory) python -m probes memory "$work/full.db" "$raw/memory.json" ;;
        connections) python -m probes connections "$work/full.db" "$work" "$raw/connections.json" ;;
        vectors)
            for dims in 384 512; do
                python -m probes vectors "$work" "$raw/vectors-$dims.json" --dims "$dims"
                rm -f -- "$work/vectors-$dims.db" "$work/vectors-$dims.db-wal" "$work/vectors-$dims.db-shm"
            done ;;
        exact) python -m probes exact "$work/full.db" "$raw/exact.json" ;;
        older)
            python -m benchmarks.run --docs 10000 --dims 384 --queries 50 --out "$raw/harness-10k-384.json"
            python -m benchmarks.admission >"$raw/admission.json"
            python -m benchmarks.wal_overlap >"$raw/wal-overlap.json" ;;
        *) echo "unknown step $step" >&2; exit 2 ;;
    esac
done
load end
