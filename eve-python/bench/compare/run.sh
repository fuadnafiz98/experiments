#!/usr/bin/env bash
# Run the eve vs eve-python comparison end to end.
#
#   bench/compare/run.sh                      # every config and scenario (about 1 hour)
#   bench/compare/run.sh --quick              # fewer trials (about 15 minutes)
#   bench/compare/run.sh --configs eve-sqlite,eve-python-sqlite --scenarios latency,throughput
#
# Needs: uv, Docker with a container named "pg" running postgres:16 on
# localhost:5432 (password "pg") for the Postgres configs, and network access
# to nodejs.org and registry.npmjs.org the first time.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export COMPARE_SCRATCH="${COMPARE_SCRATCH:-$HERE/.scratch}"
mkdir -p "$COMPARE_SCRATCH"

# Node 26 (eve 1.11 targets it); downloaded once into the scratch folder.
NODE_VERSION=26.15.0
if ! node -v 2>/dev/null | grep -q '^v26\.'; then
  NODE_DIR="$COMPARE_SCRATCH/node-v$NODE_VERSION-linux-x64"
  if [ ! -x "$NODE_DIR/bin/node" ]; then
    (cd "$COMPARE_SCRATCH" &&
      curl -sSfLO "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz" &&
      curl -sSfL "https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt" | grep " node-v$NODE_VERSION-linux-x64.tar.xz\$" | sha256sum -c - &&
      tar xf "node-v$NODE_VERSION-linux-x64.tar.xz")
  fi
  export PATH="$NODE_DIR/bin:$PATH"
fi

# Dependencies: the eve app, the driver (eve/client), and eve-python itself.
[ -d "$HERE/eve-app/node_modules/eve" ] || (cd "$HERE/eve-app" && npm ci --no-audit --no-fund)
[ -d "$HERE/driver/node_modules/eve" ] || (cd "$HERE/driver" && npm ci --no-audit --no-fund)
(cd "$REPO" && uv sync -q)

# Postgres for the Postgres configs.
if [[ " $* " != *" --configs "* ]] || [[ "$*" == *postgres* ]]; then
  docker info >/dev/null 2>&1 || { echo "Docker is not running; start dockerd first." >&2; exit 1; }
  docker start "${COMPARE_PG_CONTAINER:-pg}" >/dev/null
  until docker exec "${COMPARE_PG_CONTAINER:-pg}" pg_isready -q -U postgres; do sleep 0.5; done
fi

cd "$HERE/driver"
node bench.ts "$@"
if [[ " $* " == *" --quick "* ]]; then Q=--quick; else Q=; fi
node report.ts $Q > "$HERE/results/tables${Q:+.quick}.md"
"$REPO/.venv/bin/python" "$HERE/check_streams.py" "$COMPARE_SCRATCH/streams" "$HERE/results" || true
echo "Tables: $HERE/results/tables${Q:+.quick}.md"
