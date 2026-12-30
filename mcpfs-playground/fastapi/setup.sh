#!/usr/bin/env bash
# Create the two Python environments for the FastAPI deep dive.
# Run ../scripts/setup.sh first: it builds mcpfs and installs js-tiktoken.
set -euo pipefail
cd "$(dirname "$0")"

command -v uv >/dev/null || { echo "Install uv: https://docs.astral.sh/uv/"; exit 1; }
[ -x ../mcpfs/target/release/mcpfs-fusefs ] || { echo "Build mcpfs first: ../scripts/setup.sh"; exit 1; }

[ -d .venv ] || uv venv -q --python 3.13 .venv
uv pip install -q --python .venv/bin/python -r requirements.txt

[ -d .venv-fastapi-mcp ] || uv venv -q --python 3.13 .venv-fastapi-mcp
uv pip install -q --python .venv-fastapi-mcp/bin/python -r requirements-fastapi-mcp.txt

echo "Ready. Run: .venv/bin/python -m pytest tests -v && .venv/bin/python report.py"
