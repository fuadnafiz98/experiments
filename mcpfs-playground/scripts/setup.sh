#!/usr/bin/env bash
# Clone mcpfs at the tested revision, build it, and install the web app.
# Needs Linux with /dev/fuse, fusermount3 (fuse3), Rust, a C compiler,
# pkg-config, OpenSSL headers, Python 3.10+, and Node.js 22.18+.
set -euo pipefail

cd "$(dirname -- "$0")/.."
revision=$(cat MCPFS_REVISION)

if [[ ! -d mcpfs/.git ]]; then
    git clone https://github.com/openai/mcpfs mcpfs
fi
git -C mcpfs fetch --quiet origin "$revision" 2>/dev/null || true
git -C mcpfs checkout --quiet "$revision"

for tool in cargo python3 node npm jq fusermount3 mountpoint; do
    command -v "$tool" >/dev/null || { printf 'Missing %s. See README.md.\n' "$tool" >&2; exit 1; }
done
[[ -e /dev/fuse ]] || { printf '/dev/fuse is missing. mcpfs needs FUSE.\n' >&2; exit 1; }

cargo build --manifest-path mcpfs/Cargo.toml --workspace --locked --release
npm ci
printf '\nReady. Run npm run dev and open http://localhost:3000\n'
