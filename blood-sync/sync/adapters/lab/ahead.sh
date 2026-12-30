#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
: "${FANOUT:?}" "${OLD_FANOUT:?}" "${OLD_BUNDLE:?}"
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
again() { for try in $(seq 8); do "$here/quiet.sh"; (cd "$1" && shift && timeout 170 "$@"); [ $? = 3 ] || break; done; }
new=(FANOUT="$FANOUT") old=(FANOUT="$OLD_FANOUT" SHARDS=2 LINGER=4 SDK="$OLD_BUNDLE")
page() { again "$here/browser" bash -c 'out=$1; shift; env "$@" >> "$out"' - "$out/chromium.jsonl" "$@"; }
system() { again "$here/systems" env "OUT=$out/systems.jsonl" WARM=10 "$@" node run.mjs blood-sdk 100 10 50 30; }
crowd() { again "$here/libraries" bash -c 'out=$1; shift; STRICT=1 WARM=3 env "$@" 2>> "$out"' - "$out/crowd.jsonl" TLS= "$@" 15; }
for pass in 1 2 3; do
  for name in $(shuf -e before after yjs); do
    case $name in
      before) page "${old[@]}" taskset -c 4-11 node blood.mjs "$OLD_BUNDLE" before 60 250 ;;
      after) page "${new[@]}" taskset -c 4-11 node blood.mjs ../../../../browser/dist/index.js after 60 250 ;;
      yjs) page taskset -c 4-11 node yjs.mjs yjs 60 250 ;;
    esac
  done
  for name in $(shuf -e relay-parallel shipped-parallel shipped-first); do
    for version in $(shuf -e before after); do
      [ $version = before ] && set -- "${old[@]}" || set -- "${new[@]}"
      case $name in
        relay-parallel) system "$@" LABEL=$name-$version EARLY=1 ;;
        shipped-parallel) system "$@" LABEL=$name-$version EARLY=1 STOCK=1 ;;
        shipped-first) system "$@" LABEL=$name-$version EARLY=0 STOCK=1 ;;
      esac
    done
  done
  for name in $(shuf -e before after first-before first-after uwebsockets y-websocket y-sweet before-2000 after-2000); do
    case $name in
      before) crowd "${old[@]}" EARLY=1 LABEL=parallel-before node run.mjs blood 10000 500 ;;
      after) crowd "${new[@]}" EARLY=1 LABEL=parallel-after node run.mjs blood 10000 500 ;;
      before-2000) crowd "${old[@]}" EARLY=1 LABEL=parallel-before node run.mjs blood 10000 2000 ;;
      after-2000) crowd "${new[@]}" EARLY=1 LABEL=parallel-after node run.mjs blood 10000 2000 ;;
      first-before) crowd "${old[@]}" EARLY=0 LABEL=first-before node run.mjs blood 10000 500 ;;
      first-after) crowd "${new[@]}" EARLY=0 LABEL=first-after node run.mjs blood 10000 500 ;;
      *) crowd node run.mjs $name 10000 500 ;;
    esac
  done
done
echo finished
