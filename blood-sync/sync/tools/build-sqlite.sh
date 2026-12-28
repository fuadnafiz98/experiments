#!/bin/sh
# Compile the pinned SQLite amalgamation into a private directory.
set -eu
dest=${1:?pass an installation directory}
archive=${2:-}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [ -z "$archive" ]; then
    archive="$work/sqlite.zip"
    curl -fsSL https://www.sqlite.org/2026/sqlite-amalgamation-3550000.zip -o "$archive"
fi
expected=d1ae05ff834bde94ce8d795034d3727ea12fae09711b96703539ba580b824214
digest=$(openssl dgst -sha3-256 -r "$archive")
[ "${digest%% *}" = "$expected" ] || { echo "Wrong SQLite archive checksum" >&2; exit 1; }
unzip -q "$archive" -d "$work"
src="$work/sqlite-amalgamation-3550000"
"${CC:-cc}" -O2 -fPIC -DSQLITE_THREADSAFE=1 -DSQLITE_OMIT_LOAD_EXTENSION -DSQLITE_DQS=0 \
    -c "$src/sqlite3.c" -o "$work/sqlite3.o"
ar rcs "$work/libsqlite3.a" "$work/sqlite3.o"
mkdir -p "$dest"
cp "$src/sqlite3.h" "$work/libsqlite3.a" "$dest/"
cp "$(dirname "$0")/sqlite-cc" "$dest/sqlite-cc"
chmod +x "$dest/sqlite-cc"
