#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
seed=${SEED:-$(node -e "console.log(require('node:crypto').randomInt(1,4000000000))")}
count=${RUNS:-8}
out=${OUT:-lab/run}
mkdir -p "$out"
printf 'SEED=%s RUNS=%s\n' "$seed" "$count" | tee "$out/replay.txt"
node lab/fuzz.mjs "$seed" 5000 > "$out/fuzz.json"
node lab/documents.mjs "$seed" "$count" > "$out/documents.json"
node lab/crash.mjs 5 "$seed" > "$out/crash.json"
SHRINK=1 node lab/simulate.mjs "$seed" "$count" > "$out/actors.json"
node lab/simulate.mjs "$seed" "$count" > "$out/repeated.json"
cmp "$out/actors.json" "$out/repeated.json"
node lab/gateway-clock.mjs "$seed" "$count" > "$out/gateway.json"
node ../../pixelroom/browser-clock.mjs "$count" "$seed" > "$out/browser.json"
node lab/mutate.mjs > "$out/mutation.json"
npm test > "$out/adapters.log"
bash service/check.sh > "$out/gateway.log" 2>&1
echo 'PASS replay, simulation, gateway, Chromium, mutation, fuzz and worker recovery checks'
