#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
shift
only=("$@")
mkdir -p "$out"
if [[ "$(cat /sys/class/power_supply/AC*/online 2>/dev/null || echo 1)" == 0 && -z "${ALLOW_BATTERY:-}" ]]; then
  echo "Plug in first, or set ALLOW_BATTERY=1." >&2
  exit 1
fi
work=$(mktemp -d "$HOME/.cache/blood-heavy-XXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/disk"
(cd "$(git rev-parse --show-toplevel)" && git ls-files -z "*.md" | xargs -0 cat) > "$work/corpus"
export CORPUS="$work/corpus"
g++ -std=c++17 -O3 -pthread fanout.cpp -o "$work/fanout" -lssl -lcrypto -lz
g++ -std=c++17 -O3 -pthread crowd.cpp -o "$work/crowd" -lssl -lcrypto -lz
export TMPDIR="$work/disk" LOAD_CORES=4-11 READ_THREADS=8 SPAN=15 TIMEOUT=60000 MEM=1G

once() {
  local name=$1
  shift
  env REGIONS="20,2,0" SHARES=100 "$@" ./internet.sh node heavy.mjs "$work/fanout" "$work/crowd" >> "$out/$name.jsonl" 2>> "$work/log" || {
    echo "{\"failed\":\"$name\"}" >> "$out/$name.jsonl"
    tail -5 "$work/log" >&2
  }
}
show() {
  node -e '
    const rows=require("fs").readFileSync(process.argv[1],"utf8").trim().split("\n").map(l=>JSON.parse(l)),bad=rows.filter(r=>r.failed).length
    const good=rows.filter(r=>!r.failed),span=f=>{const v=good.map(f);return Math.min(...v)+" to "+Math.max(...v)}
    console.log(process.argv[2],bad?bad+" FAILED":"","core%",span(r=>r.corePercent),"idle",span(r=>r.idleMiB),"peak",span(r=>r.peakMiB),"sent MiB/s",span(r=>Math.round(r.wireMiB/r.seconds)))
    for(const k of ["small","large","giant","ack","cursor","back"])console.log("   ",k.padEnd(7),"p50",span(r=>r[k].ms[0]),"p95",span(r=>r[k].ms[1]),"p99",span(r=>r[k].ms[2]),"max",span(r=>r[k].ms[3]))
  ' "$out/$1.jsonl" "$1"
}
run() {
  local name=$1 count=$2
  shift 2
  if ((${#only[@]})) && [[ " ${only[*]} " != *" $name "* ]]; then return; fi
  : > "$out/$name.jsonl"
  : > "$out/$name-uncompressed.jsonl"
  for ((i = 0; i < count; i++)); do
    once "$name" "$@"
    once "$name-uncompressed" "$@" DEFLATE_LEVEL=0
  done
  show "$name"
  show "$name-uncompressed"
}
run calm 3 CORES=2 STORM=0
run one-thread 3 CORES=2
run two-threads 3 CORES=2,3 LANES=2
run double-edits 2 CORES=2,3 LANES=2 PACE=2
run everyone-reconnects 1 CORES=2,3 LANES=2 STORM=10000
run world 2 CORES=2,3 LANES=2 REGIONS="20,2,0 45,5,0.1 70,15,1 150,10,0.3" SHARES=40,30,20,10
run soak 1 CORES=2,3 LANES=2 SPAN=60 TIMEOUT=120000
