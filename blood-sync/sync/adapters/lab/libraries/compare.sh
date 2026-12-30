#!/bin/bash
set -u
out=$(realpath -m "${1:?results file}")
cd "$(dirname "$0")"
shift
names=${*:-blood hocuspocus y-websocket y-sweet centrifugo socket.io uwebsockets}
for load in "2000 500 4 50 256" "2000 2000 4 50 256" "10000 500 4 50 256"; do
  for name in $names; do
    for try in $(seq 40); do ../quiet.sh; STRICT=1 timeout 60 node run.mjs $name $load 2>> "$out"; [ $? = 3 ] || break; done
  done
done
