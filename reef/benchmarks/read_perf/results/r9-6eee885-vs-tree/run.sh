#!/bin/bash
set -euo pipefail
base=$1 candidate=$2 work=$3 db=$4 out=$5
here=$(cd "$(dirname "$0")" && pwd)
export OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2
mkdir -p "$work" "$out"/{base,candidate,shapes,ingest-numeric,upgrade}

in_rev() {
    local rev=$1
    shift
    (cd "${!rev}" && PYTHONPATH=. "$@")
}

order() {
    if (($1 % 2 == 0)); then echo "base candidate"; else echo "candidate base"; fi
}

echo "== first start on the base's 50,000 documents: 3 rounds, started $(date -u +%FT%TZ)"
for round in 0 1 2; do
    for rev in $(order "$round"); do
        cp "$db" "$work/$rev.db"
        echo "-- round $round $rev"
        in_rev "$rev" python "$here/upgrade.py" "$work/$rev.db" "$out/upgrade/$rev-$round.json" 19583
        rm -f "$work/$rev.db"*
    done
done

echo "== shapes: 3 rounds, up to 30 timed requests or 25 s per shape, started $(date -u +%FT%TZ)"
for rev in base candidate; do cp "$db" "$work/$rev.db"; done
for round in 0 1 2; do
    for rev in $(order "$round"); do
        echo "-- round $round $rev"
        in_rev "$rev" python -m benchmarks.read_perf.shapes measure "$work/$rev.db" \
            "$work/shapes-$rev-$round.json" --port 19581 --max-seconds 25
        cp "$work/shapes-$rev-$round.json" "$out/shapes/$rev-$round.json"
    done
done

echo "== writes with five numeric attributes: 5 rounds, started $(date -u +%FT%TZ)"
for round in 0 1 2 3 4; do
    for rev in $(order "$round"); do
        in_rev "$rev" python "$here/ingest_numeric.py" "$work/ingest-$rev-$round" \
            "$out/ingest-numeric/$rev-$round.json" 19582
        rm -rf "$work/ingest-$rev-$round"
    done
done

echo "== k6: 5 rounds, one valid run per revision per round, started $(date -u +%FT%TZ)"
for round in 0 1 2 3 4; do
    for rev in $(order "$round"); do
        lock=()
        [ "$rev" = base ] && lock=(--lock report)
        echo "-- round $round $rev"
        in_rev "$rev" python -m benchmarks.read_perf.run "${lock[@]}" --runs 1 --out "$work/k6-$rev-$round"
        cp "$work/k6-$rev-$round/run-0.json" "$out/$rev/run-$round.json"
    done
done
(
    cd "$candidate"
    python -m benchmarks.read_perf.compare "$out/base" "$out/candidate" && echo "exit 0" || echo "exit $?"
) | tee "$out/compare-base-vs-candidate.txt"
(cd "$candidate" && python -m benchmarks.read_perf.shapes summary "$out") >"$out/summary.txt"
echo "== done $(date -u +%FT%TZ)"
