#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
shift
only=("$@")
work=$(mktemp -d "$HOME/.cache/blood-scenarios-XXXX")
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$work"' EXIT
mkdir -p "$out" "$work/disk"
g++ -std=c++17 -O3 -pthread fanout.cpp -o "$work/fanout" -lssl -lcrypto -lz
g++ -std=c++17 -O3 -pthread clients.cpp -o "$work/clients" -lssl -lcrypto
for supply in /sys/class/power_supply/*; do
  if [[ "$(cat "$supply/type")" == Mains && "$(cat "$supply/online")" == 0 && -z "${ALLOW_BATTERY:-}" ]]; then
    echo "On battery the processor runs at less than half speed under load. Plug in, or set ALLOW_BATTERY=1." >&2
    exit 1
  fi
done
export TMPDIR="$work/disk" TIMEOUT=60000 CORES=2 LOAD_CORES=4-11 READ_THREADS=4 WINDOW=8
world="20,2,0 45,5,0.1 70,15,1 150,10,0.3"

scenario() {
  local name=$1 count=$2 regions=$3 shares=$4
  shift 4
  if ((${#only[@]})) && [[ " ${only[*]} " != *" $name "* ]]; then return; fi
  : > "$out/$name.jsonl"
  for ((i = 0; i < count; i++)); do
    env REGIONS="$regions" SHARES="$shares" "$@" ./internet.sh node drive.mjs "$work/fanout" "$work/clients" >> "$out/$name.jsonl" || echo "{\"failed\":\"$name\"}" >> "$out/$name.jsonl"
  done
  node summary.mjs "$out/$name.jsonl"
}
scenario same-region 3 "20,2,0" 100
scenario same-region-two-threads 3 "20,2,0" 100 CORES=2,3 LANES=2
scenario same-region-two-cores 3 "20,2,0" 100 CORES=0,2 LANES=2
scenario world-local-editors 3 "$world" 40,30,20,10 WRITERS=near
scenario world 3 "$world" 40,30,20,10
scenario world-one-edit-in-flight 3 "$world" 40,30,20,10 WINDOW=1
scenario bad-mobile 3 "100,30,3" 100
scenario world-efficiency-core 3 "$world" 40,30,20,10 CORES=5 LOAD_CORES=0-3,6-11 WRITERS=near
python3 neighbour.py 3 1 &
python3 neighbour.py 2 0.2 &
scenario same-region-noisy 3 "20,2,0" 100
scenario world-noisy 3 "$world" 40,30,20,10 WRITERS=near
