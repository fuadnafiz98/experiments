#!/bin/sh
# rules.sh <folder with the builds> <rounds>: the game alone, no network, on core 2. 2,000 players, 200 ticks, every build in turn.
for turn in $(seq "$2"); do for world in 64 23; do
  for build in "blood sim" "rust-safe sim" "rust sim" "blood fast" "rust-safe fast" "rust fast" "blood-pgo fast" "rust-pgo fast"; do
    set -- "$1" "$2" $build
    echo "{\"build\":\"$3\",\"code\":\"$4\",\"grid\":$world,\"round\":$turn,\"run\":$(taskset -c 2 "$1/arena-$3" "$4" 2000 $world 200 hash)}"
  done
done; done
