#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
tempdir=$(mktemp -d)
trap 'rm -rf "$tempdir"' EXIT
node lab/fuzz.mjs 79 1000
node lab/documents.mjs 1 8
node lab/crash.mjs 3
node lab/simulate.mjs 1 4 > "$tempdir/first"
node lab/simulate.mjs 1 4 > "$tempdir/replay"
cmp "$tempdir/first" "$tempdir/replay"
echo 'Verified the same trace and log digests on independent runs'
cat "$tempdir/first"
