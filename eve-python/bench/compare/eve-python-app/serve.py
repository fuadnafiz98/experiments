"""Serve the benchmark agent with eve-python's own CLI (`dev` for SQLite,
`start` for Postgres), with the directive model in place of a provider model.

usage: uv run --project <eve-python> python serve.py dev|start <agent dir> --port N

It uses only `eve_python.cli.main` and its model hook `_model_override`, the
hook `EVE_MODEL=scripted` uses, so it keeps working while the core changes.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import eve_python.cli as cli  # noqa: E402
from directive_model import DirectiveModel  # noqa: E402

if not hasattr(cli, "_model_override"):
    sys.exit("eve_python.cli has no _model_override hook any more; update bench/compare/eve-python-app/serve.py")
cli._model_override = DirectiveModel
cli.main(sys.argv[1:])
