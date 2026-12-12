"""Runtime settings for the weather agent. Any provider:model works, for example
anthropic:claude-sonnet-4-5, openai:gpt-5 or ollama:llama3.1. EVE_MODEL overrides it."""

import os

NAME = "weather"
MODEL = os.environ.get("EVE_MODEL", "openai:gpt-5-mini")
IDEMPOTENT = ["get_weather"]
