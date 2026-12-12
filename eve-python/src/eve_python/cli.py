"""The `eve-python` command.

  eve-python dev [DIR]       serve the agent in DIR from a SQLite file (.eve-python/dev.db)
  eve-python start [DIR]     serve it from Postgres (EVE_DATABASE_URL)
  eve-python migrate         apply database migrations (EVE_DATABASE_URL)
  eve-python info [DIR]      print what was discovered in the agent directory

`EVE_MODEL=scripted` plays a fixed script instead of calling a model, so the
API can be tried without a key.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from eve_python.agent.loader import load_agent


def _model_override() -> object | None:
    if os.environ.get("EVE_MODEL") == "scripted":
        from eve_python.testing import Call, ScriptedModel, Step

        return ScriptedModel(
            [
                Step(calls=[Call("get_weather", {"city": "Oslo"})]),
                Step(text="It is 4 degrees and clear in Oslo.", delay=0.05),
            ]
            * 1000
        )
    return None


def _store(kind: str, directory: Path):
    if kind == "sqlite":
        from eve_python.store.sqlite import SQLiteStore

        data = directory / ".eve-python"
        data.mkdir(exist_ok=True)
        return SQLiteStore(str(data / "dev.db"))
    from eve_python.store.postgres import PostgresStore

    dsn = os.environ.get("EVE_DATABASE_URL")
    if not dsn:
        sys.exit("Set EVE_DATABASE_URL to a Postgres connection string.")
    return PostgresStore(dsn, schema=os.environ.get("EVE_DATABASE_SCHEMA", "eve"))


def _serve(kind: str, directory: Path, host: str, port: int) -> None:
    import uvicorn

    from eve_python.http.app import create_app

    agent = load_agent(directory, model=_model_override())
    store = _store(kind, directory)
    app = create_app(store, agent, local_dev=kind == "sqlite")
    print(f"eve-python: agent {agent.name!r} on http://{host}:{port}  ({kind})", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="warning")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="eve-python")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("dev", "start"):
        s = sub.add_parser(name)
        s.add_argument("dir", nargs="?", default=".")
        s.add_argument("--host", default="127.0.0.1")
        s.add_argument("--port", type=int, default=3000)
    sub.add_parser("migrate")
    i = sub.add_parser("info")
    i.add_argument("dir", nargs="?", default=".")
    args = p.parse_args(argv)

    if args.cmd == "dev":
        _serve("sqlite", Path(args.dir), args.host, args.port)
    elif args.cmd == "start":
        _serve("postgres", Path(args.dir), args.host, args.port)
    elif args.cmd == "migrate":
        store = _store("postgres", Path("."))
        asyncio.run(store.migrate())
        print("migrations applied")
    elif args.cmd == "info":
        agent = load_agent(args.dir, model=_model_override() or "unset")
        print(f"agent: {agent.name}")
        print(f"instructions: {len(agent.instructions)} characters")
        print(f"tools: {', '.join(t.name for t in agent.tools) or '(none)'}")


if __name__ == "__main__":
    main()
