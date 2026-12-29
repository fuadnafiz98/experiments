#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
g++ -std=c++17 -pthread -Wall -O3 relay.cpp -o "$tmp/relay" -lssl -lcrypto
runner=()
if [[ -n "${PIN:-}" ]]; then runner=(taskset -c 1); fi
MALLOC_ARENA_MAX=2 "${runner[@]}" node burst.mjs "$tmp/relay"
