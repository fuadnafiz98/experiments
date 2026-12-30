#!/bin/bash
set -eu
out=$(realpath -m "${1:-$HOME/.cache/blood-async/bin}")
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"
mkdir -p "$out"
for name in tasks ring; do (cd $name && BLOOD_DB="$out/.db-$name" blood build --release --lto full "$(sed -n 's/.*entry: "\([^"]*\)".*/\1/p' package.blood)" -o "$out/blood-$name"); done
for name in go go-epoll; do (cd $name && go build -o "$out/$name" .); done
CARGO_TARGET_DIR="$out/.cargo" cargo build --release --quiet --manifest-path rust/Cargo.toml
for name in tasks tuned ring; do cp "$out/.cargo/release/$name" "$out/rust-$name"; done
g++ -O3 -march=native -std=c++20 -pthread load.cpp -o "$out/load"
echo "ready in $out"
