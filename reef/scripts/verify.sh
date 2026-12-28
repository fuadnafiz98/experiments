#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )); then
    printf 'Usage: %s [path-to-pinned-blowfish-checkout]\n' "$0" >&2
    exit 2
fi

reference=
if (( $# == 1 )); then
    reference=$(cd -- "$1" && pwd)
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

python=${PYTHON:-python3.12}
"$python" - <<'PY'
import sys

if sys.version_info[:2] != (3, 12):
    sys.exit("Use Python 3.12")
PY
if [[ $(ruff --version) != 'ruff 0.17.7' ]]; then
    printf 'Install Ruff 0.17.7 before running verification.\n' >&2
    exit 1
fi
if [[ ! -f ${TLA_TOOLS_JAR:-} ]]; then
    printf 'Set TLA_TOOLS_JAR to the path of tla2tools.jar 1.8.0 before running verification.\n' >&2
    exit 1
fi

ruff check .
ruff format --check .
"$python" -m pytest -q
verify_work=$(mktemp -d)
trap 'rm -rf -- "$verify_work"' EXIT
"$python" -m scripts.check_models --export "$verify_work/contract-v1.jsonl"
gzip -cd -- proofs/contract-v1.jsonl.gz | cmp - "$verify_work/contract-v1.jsonl"

if [[ -z $reference ]]; then
    revision=$("$python" -c 'from scripts.compat import REVISION; print(REVISION)')
    reference=$verify_work/reference
    mkdir -- "$reference"
    git -C "$reference" init -q
    git -C "$reference" fetch -q --depth=1 https://github.com/Endgame-Labs/blowfish.git "$revision"
    git -C "$reference" checkout -q --detach FETCH_HEAD
fi
"$python" -m scripts.compat "$reference"
if command -v node >/dev/null && command -v npm >/dev/null; then
    "$python" -m scripts.compat_node "$reference"
else
    printf 'Node SDK compatibility skipped because node or npm is unavailable.\n'
fi
