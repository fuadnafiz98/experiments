#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PARENT_NET=$(readlink /proc/self/ns/net)
export XTABLES_LOCKFILE=$(mktemp)
trap 'rm -f "$XTABLES_LOCKFILE"' EXIT
unshare -Urn sh -ec 'ip link set lo up; exec node --max-old-space-size=160 --max-semi-space-size=4 soak.mjs'
