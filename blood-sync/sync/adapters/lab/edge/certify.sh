#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
shift
work=$(mktemp -d "$HOME/.cache/blood-certify-XXXX")
trap 'rm -rf "$work"' EXIT
mkdir -p "$out" "$work/disk"
g++ -std=c++17 -O3 -pthread fanout.cpp -o "$work/fanout" -lssl -lcrypto -lz
g++ -std=c++17 -O3 -pthread readers.cpp -o "$work/readers" -lssl -lcrypto
export TMPDIR="$work/disk" TIMEOUT=30000 LOAD_CORES=4-11

profile() {
  local name=$1 count=$2 wrap=$3
  shift 3
  if ((${#only[@]})) && [[ " ${only[*]} " != *" $name "* ]]; then return; fi
  : > "$out/$name.jsonl"
  for ((i = 0; i < count; i++)); do
    env "$@" $wrap node drive.mjs "$work/fanout" "$work/readers" >> "$out/$name.jsonl" || echo "{\"failed\":\"$name\"}" >> "$out/$name.jsonl"
  done
  node -e '
    const rows=require("fs").readFileSync(process.argv[1],"utf8").trim().split("\n").map(JSON.parse)
    const range=f=>{const v=rows.flatMap(f);return Math.min(...v)+" to "+Math.max(...v)}
    if(rows.some(r=>r.failed))console.log(process.argv[2],"FAILED")
    else console.log(rows.every(r=>r.passed)?"PASS":"MISS",process.argv[2],"p95",range(r=>r.bursts.map(b=>b.scheduledMs[1])),"p99 max",Math.max(...rows.map(r=>r.worstP99)),"core ms/round",range(r=>[r.coreMsPerRound]),"memory MiB",range(r=>[r.memoryPeakMiB]))
  ' "$out/$name.jsonl" "$name"
}
only=("$@")
ecore=(CORES=5 LOAD_CORES=0-3,6-11)
profile half-core-128m 3 ./netns.sh CPU=50 MEM=128M HEAP=48 SEMI=2 CORES=2
profile p-core 3 ./netns.sh CORES=2
profile p-core-firewall 3 "" CORES=2
profile e-core 3 ./netns.sh "${ecore[@]}"
profile e-core-firewall 3 "" "${ecore[@]}"
profile two-threads 3 ./netns.sh CORES=2,3 LANES=2
profile four-threads 3 ./netns.sh CORES=0-3 LANES=3 READ_THREADS=4
profile full-machine 3 ./netns.sh LANES=6 LOAD_CORES= READ_THREADS=4 MEM=8G
profile shared-p-core 3 ./netns.sh INSIDE=1 CORES=2
profile shared-p-core-firewall 3 "" INSIDE=1 CORES=2
profile p-core-sustained 1 ./netns.sh CORES=2 GAP=0 BURSTS=10
profile e-core-sustained 1 ./netns.sh "${ecore[@]}" GAP=0 BURSTS=10
