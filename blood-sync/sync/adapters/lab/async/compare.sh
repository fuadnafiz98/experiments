#!/bin/bash
set -u
out=$(realpath -m "${1:?results file}")
cd "$(dirname "$0")"
shift
names=${*:-blood-tasks rust-tasks rust-tuned go go-small go-epoll blood-ring rust-ring}
for name in $names; do
  for load in "10000 50000 2 256 0" "1000 0 2 256 0" "10000 20000 2 256 100"; do
    for try in $(seq 40); do ../quiet.sh; STRICT=1 timeout 40 node run.mjs $name $load 2>> "$out"; [ $? = 3 ] || break; done
  done
done
