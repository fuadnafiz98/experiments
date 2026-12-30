#!/bin/sh
cd "$(dirname "$0")"
export LOCAL=1 LIMIT=100 OUT="${OUT:-$PWD/results/server/local.jsonl}"
for people in 10000 5000; do for mode in nosave parallel first; do node remote.mjs $mode $people 100 10; done; done
for rate in 250 500 1000; do for mode in nosave parallel first; do node remote.mjs $mode 2500 $rate 10; done; done
echo finished
