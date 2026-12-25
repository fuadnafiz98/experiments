#!/usr/bin/env bash
# Run every fuzzer with many seeds and write a summary; see "Fuzz campaigns" in VERIFICATION.md.
set -uo pipefail

usage() {
    printf 'Usage: %s [first-seed] [seeds] [output-directory]\n' "$0" >&2
    exit 2
}
first=${1:-1000}
seeds=${2:-8}
(( $# <= 3 )) && [[ $first =~ ^[0-9]+$ && $seeds =~ ^[1-9][0-9]*$ ]] || usage
output=${3:-$(mktemp -d "${TMPDIR:-/tmp}/reef-fuzz-XXXXXX")}
mkdir -p -- "$output" && output=$(cd -- "$output" && pwd) || exit 1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." || exit 1

python=${PYTHON:-python3.12}
# Requests per seed and fuzzer.
sequence_steps=${CAMPAIGN_SEQUENCE_STEPS:-4000}
concurrency_rounds=${CAMPAIGN_CONCURRENCY_ROUNDS:-40}
concurrency_steps=${CAMPAIGN_CONCURRENCY_STEPS:-80}
wire_steps=${CAMPAIGN_WIRE_STEPS:-10000}
simulation_steps=${CAMPAIGN_SIMULATION_STEPS:-4096}
# One fuzzer with one seed is stopped after this many seconds.
limit=${CAMPAIGN_RUN_SECONDS:-3600}
only=${CAMPAIGN_FUZZERS:-sequence concurrency wire simulation}
export OPENBLAS_NUM_THREADS=1

summary=$output/summary.md
failed=0
{
    printf '# Fuzz campaign %s\n\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'Commit %s%s, %s, seeds %d to %d.\n\n' "$(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
        "$([[ -z $(git status --porcelain 2>/dev/null) ]] || echo ' with local changes')" \
        "$("$python" --version)" "$first" "$((first + seeds - 1))"
    printf '| Fuzzer | Seed | Result | Seconds | Log |\n| --- | ---: | --- | ---: | --- |\n'
} >"$summary"

# run NAME SEED TEST [VARIABLE=VALUE...]
run() {
    local name=$1 seed=$2 test=$3 log=$1-$2.log started=$SECONDS result code
    [[ " $only " == *" $name "* ]] || return 0
    nice -n 19 timeout --foreground -k 10 "$limit" env "${@:4}" "$python" -m pytest -q -s -p no:cacheprovider "$test" \
        >"$output/$log" 2>&1
    code=$?
    case $code in
        0) result=passed ;;
        86) result='DEADLOCK' ;;
        124 | 137) result="STOPPED after $limit s" ;;
        *) result="FAILED ($code)" ;;
    esac
    ((code == 0)) || failed=$((failed + 1))
    printf '| %s | %d | %s | %d | %s |\n' "$name" "$seed" "$result" "$((SECONDS - started))" "$log" |
        tee -a "$summary"
}

for ((seed = first; seed < first + seeds; seed++)); do
    run sequence "$seed" tests/test_sequence_fuzz.py::test_sequences \
        REEF_SEQ_SEED="$seed" REEF_SEQ_STEPS="$sequence_steps" REEF_SEQ_REDUCE_SECONDS=300
    run concurrency "$seed" tests/test_concurrency_fuzz.py REEF_CONC_SEED="$seed" \
        REEF_CONC_ROUNDS="$concurrency_rounds" REEF_CONC_STEPS="$concurrency_steps"
    run wire "$seed" tests/test_wire_fuzz.py REEF_WIRE_SEED="$seed" REEF_WIRE_STEPS="$wire_steps"
    run simulation "$seed" tests/test_simulation.py \
        REEF_TEST_SEEDS="$seed" REEF_TEST_STEPS="$simulation_steps"
done

printf '\n%d runs did not pass.\n' "$failed" | tee -a "$summary"
printf 'Summary: %s\n' "$summary"
((failed == 0))
