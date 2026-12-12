# Weather example

The eve-python version of eve's `weather` example agent.

```bash
cd eve-python
EVE_MODEL=anthropic:claude-sonnet-4-5 uv run eve-python dev examples/weather
```

`dev` serves the agent at http://127.0.0.1:3000 from a SQLite file in
`.eve-python/`. Without a model key, `EVE_MODEL=scripted` plays a fixed
script so you can try the API.
