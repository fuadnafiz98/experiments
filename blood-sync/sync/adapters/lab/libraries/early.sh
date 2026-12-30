#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
export FANOUT=${2:?relay binary}
cd "$(dirname "$0")"
mkdir -p "$out"
small() {
  local file=$1 name=$2
  shift 2
  for try in $(seq 6); do ../quiet.sh; (cd ../systems && env OUT="$out/$file.jsonl" "$@" timeout 170 node run.mjs "$name" 100 10 50 8); [ $? = 3 ] || break; done
}
large() {
  local file=$1
  shift
  for try in $(seq 6); do ../quiet.sh; env STRICT=1 "$@" timeout 60 node run.mjs blood 10000 500 4 2>> "$out/$file.jsonl"; [ $? = 3 ] || break; done
}
for pass in 1 2 3; do
  small parallel blood EARLY=1
  small first blood EARLY=0
  small first-1-worker blood EARLY=0 SHARDS=1
  small first-6-workers blood EARLY=0 SHARDS=6
  for name in yjs tinybase rxdb loro; do small rivals $name X=1; done
  large large-parallel EARLY=1 TLS=
  large large-first EARLY=0 TLS=
done
echo finished
