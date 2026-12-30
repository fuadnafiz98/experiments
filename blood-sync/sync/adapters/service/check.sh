#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
for file in *.mjs; do node --check "$file"; done
node integration.test.mjs
node early.test.mjs
node deployment.test.mjs
node remote.test.mjs
node retry.test.mjs
