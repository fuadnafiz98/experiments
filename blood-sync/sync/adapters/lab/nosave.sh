#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
: "${FANOUT:?}"
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
again() { for try in $(seq 8); do "$here/quiet.sh"; (cd "$1" && shift && timeout 170 "$@"); [ $? = 3 ] || break; done; }
page() { again "$here/browser" bash -c 'out=$1; shift; env "$@" >> "$out"' - "$out/chromium.jsonl" NOSAVE=1 taskset -c 4-11 node "$@" 60 250; }
system() { again "$here/systems" env "OUT=$out/systems.jsonl" WARM=10 "$@" 100 10 50 30; }
crowd() { again "$here/libraries" bash -c 'out=$1; shift; STRICT=1 WARM=3 env "$@" 2>> "$out"' - "$out/crowd.jsonl" "$@" 15; }
for pass in $(seq "${2:-5}"); do
  for name in $(shuf -e nosave tinybase yjs); do
    case $name in
      nosave) page blood.mjs ../../../../browser/dist/index.js nosave ;;
      *) page $name.mjs $name ;;
    esac
  done
  for name in $(shuf -e nosave nosave-encrypted tinybase yjs); do
    case $name in
      nosave) system NOSAVE=1 LABEL=$name node run.mjs blood-sdk ;;
      nosave-encrypted) system NOSAVE=1 TLS=1 LABEL=$name node run.mjs blood-sdk ;;
      *) system node run.mjs $name ;;
    esac
  done
  for load in $(shuf -e plain:500 plain:2000 encrypted:500 encrypted:2000); do
    for name in $(shuf -e blood-nosave uwebsockets); do
      [ ${load%:*} = plain ] && tls= || tls=1
      crowd TLS=$tls LABEL=$name-${load%:*} node run.mjs $name 10000 ${load#*:}
    done
  done
done
echo finished
