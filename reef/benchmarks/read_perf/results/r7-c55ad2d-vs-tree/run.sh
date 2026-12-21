#!/bin/bash
# Alternating base/candidate measurements for r7. Run from the candidate's reef/ directory:
#   benchmarks/read_perf/results/r7-c55ad2d-vs-tree/run.sh <base reef dir> <work dir> <seeded db>
# <base reef dir>: `git archive c55ad2d reef` with this tree's benchmarks/read_perf copied in.
# <seeded db>: `python -m benchmarks.read_perf.shapes seed <db>` (read-only afterwards).
set -euo pipefail
base=$1
work=$2
db=$3
out=benchmarks/read_perf/results/r7-c55ad2d-vs-tree
export OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2
mkdir -p "$out/base" "$out/candidate" "$out/shapes" "$out/ingest"

in_rev() {  # in_rev <base|candidate> <command...>
    local rev=$1
    shift
    if [ "$rev" = base ]; then (cd "$base" && "$@"); else "$@"; fi
}

order() {  # base first in even rounds, candidate first in odd rounds
    if (($1 % 2 == 0)); then echo "base candidate"; else echo "candidate base"; fi
}

echo "== k6: 5 rounds, one valid run per revision per round"
for round in 0 1 2 3 4; do
    for rev in $(order "$round"); do
        lock=()
        [ "$rev" = base ] && lock=(--lock report)
        echo "-- round $round $rev"
        in_rev "$rev" python -m benchmarks.read_perf.run "${lock[@]}" --runs 1 --out "$work/k6-$rev-$round"
        cp "$work/k6-$rev-$round/run-0.json" "$out/$rev/run-$round.json"
    done
done
python -m benchmarks.read_perf.compare "$out/base" "$out/candidate" && echo "exit 0" || echo "exit $?"

echo "== shapes at 50,000 documents: 3 rounds, 5 warm-up + 30 timed requests per shape"
for round in 0 1 2; do
    for rev in $(order "$round"); do
        echo "-- round $round $rev"
        in_rev "$rev" python -m benchmarks.read_perf.shapes measure "$db" "$work/shapes-$rev-$round.json" --port 19581
        cp "$work/shapes-$rev-$round.json" "$out/shapes/$rev-$round.json"
    done
done

echo "== ingest of 20,000 documents: 3 rounds"
for round in 0 1 2; do
    for rev in $(order "$round"); do
        echo "-- round $round $rev"
        rm -rf "$work/ingest-$rev-$round"
        in_rev "$rev" python -m benchmarks.read_perf.shapes ingest "$work/ingest-$rev-$round" "$work/ingest-$rev-$round.json" --port 19582
        cp "$work/ingest-$rev-$round.json" "$out/ingest/$rev-$round.json"
    done
done
