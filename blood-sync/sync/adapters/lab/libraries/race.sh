#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
cd "$(dirname "$0")"
mkdir -p "$out"
once() {
  local file=$1
  shift
  for try in $(seq 10); do ../quiet.sh; STRICT=1 timeout 60 "$@" 2>> "$out/$file.jsonl"; [ $? = 3 ] || break; done
}
for pass in 1 2 3; do
  names="blood-live uwebsockets"
  [ $pass = 2 ] && names="uwebsockets blood-live"
  for load in "2000 500 3" "2000 2000 3" "2000 6000 3" "2000 9000 3" "10000 500 3" "10000 2000 3"; do
    for name in $names; do
      once encrypted env TLS=1 node run.mjs $name $load
      once plain env TLS= node run.mjs $name $load
    done
  done
done
