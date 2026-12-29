#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${1:?output directory}")
export TOOLS=$(realpath "${2:?tools directory}")
shift 2
only=("$@")
mkdir -p "$out"
work=$(mktemp -d "$HOME/.cache/blood-vms-XXXX")
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$work"' EXIT
mkdir "$work/disk"
if [[ "$(cat /sys/class/power_supply/AC*/online 2>/dev/null || echo 1)" == 0 && -z "${ALLOW_BATTERY:-}" ]]; then
  echo "Plug in first, or set ALLOW_BATTERY=1." >&2
  exit 1
fi
g++ -std=c++17 -O3 -pthread fanout.cpp -o "$work/fanout" -lssl -lcrypto -lz
g++ -std=c++17 -O3 -pthread clients.cpp -o "$work/clients" -lssl -lcrypto
BUSYBOX="$TOOLS/tools/usr/bin/busybox" ./image.sh "$work/image" "$work/fanout"
export IMAGE="$work/image" TMPDIR="$work/disk" TIMEOUT=60000 BOOT=60000 LOAD_CORES=4-11 READ_THREADS=4 WINDOW=8 LINGER=4 MEM=1G
near="20,2,0"
world="20,2,0 45,5,0.1 70,15,1 150,10,0.3"

run() {
  local name=$1 count=$2 regions=$3 shares=$4
  shift 4
  if ((${#only[@]})) && [[ " ${only[*]} " != *" $name "* ]]; then return; fi
  : > "$out/$name.jsonl"
  for ((i = 0; i < count; i++)); do
    env REGIONS="$regions" SHARES="$shares" "$@" ./internet.sh node drive.mjs "$work/fanout" "$work/clients" >> "$out/$name.jsonl" 2>> "$work/log" || {
      echo "{\"failed\":\"$name\"}" >> "$out/$name.jsonl"
      tail -5 "$work/log" >&2
    }
  done
  node summary.mjs "$out/$name.jsonl"
}
one="CORES=2 LANES=1"
two="CORES=2,3 LANES=2"
four="CORES=0-3 LANES=3"
shared="VM=gvisor GVISOR_NET=host"
run plain-one-thread 3 "$near" 100 $one
run plain-two-threads 3 "$near" 100 $two
run plain-soak 1 "$near" 100 $one GAP=0 BURSTS=60 TIMEOUT=150000
run gvisor-one-thread 3 "$near" 100 $shared $one
run gvisor-one-thread-5000 3 "$near" 100 $shared $one ROOMS=50
run gvisor-two-threads 3 "$near" 100 $shared $two
run gvisor-two-threads-7500 3 "$near" 100 $shared $two ROOMS=75
run gvisor-four-threads 3 "$near" 100 $shared $four
run gvisor-four-threads-soak 1 "$near" 100 $shared $four GAP=0 BURSTS=60 TIMEOUT=150000
run gvisor-two-threads-own-network 3 "$near" 100 VM=gvisor $two
run gvisor-two-threads-own-network-5000 3 "$near" 100 VM=gvisor $two ROOMS=50
run gvisor-two-threads-512m 3 "$near" 100 $shared $two MEM=512M
run gvisor-world 3 "$world" 40,30,20,10 $shared $two WRITERS=near
run gvisor-bad-mobile 3 "100,30,3" 100 $shared $two
run gvisor-soak 1 "$near" 100 $shared $two GAP=0 BURSTS=60 TIMEOUT=150000
for front in nginx-pass nginx-stream nginx-http haproxy-tcp haproxy-http; do
  run "$front" 3 "$near" 100 $one FRONT=$front
done
run nginx-stream-two-threads 3 "$near" 100 CORES=2,3 FRONT=nginx-stream
if [[ -x $TOOLS/uml/linux ]]; then
  slow="OPENING=10 PATIENCE=9 ROOMS=20"
  run uml-2000 2 "$near" 100 VM=uml $one $slow
  mkdir -p /dev/shm/blood-vms
  run uml-2000-memory-disk 2 "$near" 100 VM=uml $one $slow TMPDIR=/dev/shm/blood-vms
  rm -rf /dev/shm/blood-vms
fi
if [[ -x $TOOLS/tools/usr/bin/qemu-system-x86_64 ]]; then
  run qemu-500 2 "$near" 100 VM=qemu CORES=2,3 LANES=1 OPENING=4 PATIENCE=9 ROOMS=5 MEM=1536M
fi
python3 neighbour.py 3 0.5 &
python3 neighbour.py 2 0.2 &
run gvisor-noisy 3 "$near" 100 $shared $two
