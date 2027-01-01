#!/bin/sh
# build.sh <folder>: every build that race.py and rules.sh use. Needs blood, cargo, g++, llvm-profdata and, for Rust's profiles, `rustup component add llvm-tools`.
set -e
cd "$(dirname "$0")"
mkdir -p "$1/profile"
to=$(cd "$1" && pwd)
export BLOOD_CPU=native BLOOD_DB="$to/blood-db" CARGO_TARGET_DIR="$to/rust-target"
g++ -O3 -march=native -std=c++20 -pthread load.cpp -o "$to/arena-load"

cd blood
blood build --release --lto full arena.main -o "$to/arena-blood"
blood build --release --lto full --pgo generate="$to/profile" arena.main -o "$to/profile/blood"
for world in 23 64; do LLVM_PROFILE_FILE="$to/profile/blood-$world.raw" "$to/profile/blood" fast 2000 $world 100; done
llvm-profdata merge -o "$to/profile/blood.data" "$to"/profile/blood-*.raw
blood build --release --lto full --pgo use="$to/profile/blood.data" arena.main -o "$to/arena-blood-pgo"

cd ../rust
rust() { RUSTFLAGS="-C target-cpu=native $1" cargo build --release -q $2; cp "$CARGO_TARGET_DIR/release/arena" "$to/$3"; }
rust "" "" arena-rust-safe
rust "" "--features unchecked" arena-rust
rust "-Cprofile-generate=$to/profile" "--features unchecked" profile/rust
for world in 23 64; do LLVM_PROFILE_FILE="$to/profile/rust-$world.raw" "$to/profile/rust" fast 2000 $world 100; done
"$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | sed -n 's/^host: //p')/bin/llvm-profdata" merge -o "$to/profile/rust.data" "$to"/profile/rust-*.raw
rust "-Cprofile-use=$to/profile/rust.data" "--features unchecked" arena-rust-pgo
