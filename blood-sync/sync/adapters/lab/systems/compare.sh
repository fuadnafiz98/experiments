#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
shift
cd "$(dirname "$0")"
mkdir -p "$out"
names=${*:-$(ls servers/*.mjs | xargs -n1 basename -s .mjs)}
for pass in 1 2 3; do
  for name in $names; do
    for try in $(seq 6); do
      ../quiet.sh
      OUT="$out/$pass.jsonl" timeout 170 node run.mjs "$name" 100 10 50 8
      [ $? = 3 ] || break
    done
  done
done
